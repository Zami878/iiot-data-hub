"""All InfluxDB access goes through this module (ADR-005).

Keeping the database behind three small functions means that switching to InfluxDB 2.x
or another store only changes this file.

Concepts:
- **Line protocol** is InfluxDB's text format for writes, one point per line:
  `table,tag1=a,tag2=b field1=1.5,field2="x" <timestamp-ns>`.
  *Tags* are indexed labels you filter by (device, metric); *fields* are the values.
- Queries use **SQL** over the HTTP API, with *parameters* (`$device_id`) instead of string
  formatting, so a malicious ID can never change the query (SQL injection).
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any, Self

import httpx

from iiot_common.messages import FeatureVector, Prediction
from iiot_common.reading import Reading

READINGS_TABLE = "readings"
FEATURES_TABLE = "features"
PREDICTIONS_TABLE = "predictions"


def _escape_tag(value: str) -> str:
    """Tags and table names can't contain unescaped commas, spaces or equals signs."""
    return value.replace("\\", "\\\\").replace(",", r"\,").replace(" ", r"\ ").replace("=", r"\=")


def _escape_string_field(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', r"\"")


def _to_ns(ts: datetime) -> int:
    # Integer arithmetic so nanoseconds don't lose precision through float conversion.
    delta = ts - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86_400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1_000


def to_line_protocol(reading: Reading) -> str:
    tags = ",".join(
        f"{key}={_escape_tag(val)}"
        for key, val in (
            ("device_id", reading.device_id),
            ("metric", reading.metric.value),
            ("source_protocol", reading.source_protocol.value),
        )
    )
    fields = (
        f"value={reading.value!r},"
        f'unit="{_escape_string_field(reading.unit)}",'
        f'quality="{_escape_string_field(reading.quality.value)}",'
        f"schema_version={reading.schema_version}i"
    )
    return f"{READINGS_TABLE},{tags} {fields} {_to_ns(reading.ts)}"


def feature_line(fv: FeatureVector) -> str:
    """One row per window: one field per feature, timestamped at the window end."""
    fields = ",".join(f"{name}={value!r}" for name, value in sorted(fv.features.items()))
    return (
        f"{FEATURES_TABLE},device_id={_escape_tag(fv.device_id)} "
        f"{fields},n_samples={fv.n_samples}i,schema_version={fv.schema_version}i "
        f"{_to_ns(fv.window_end)}"
    )


def prediction_line(p: Prediction) -> str:
    fields = [
        f"anomaly_score={p.anomaly_score!r}",
        f'fault_class="{_escape_string_field(p.fault_class.value)}"',
        f"fault_probability={p.fault_probability!r}",
        f'severity="{_escape_string_field(p.severity.value)}"',
        f"severity_level={p.severity_level!r}",
        f"health_score={p.health_score!r}",
        f'explanation="{_escape_string_field(p.explanation)}"',
        f'model_version="{_escape_string_field(p.model_version)}"',
        f"schema_version={p.schema_version}i",
    ]
    if p.rul_hours is not None:  # line protocol has no null: omit the field instead
        fields.append(f"rul_hours={p.rul_hours!r}")
    tags = f"{PREDICTIONS_TABLE},device_id={_escape_tag(p.device_id)}"
    return f"{tags} {','.join(fields)} {_to_ns(p.ts)}"


class StorageError(Exception):
    """The database refused or could not be reached. Callers decide whether to retry."""


class InfluxStore:
    """Async client for the InfluxDB 3 HTTP API."""

    def __init__(self, url: str, token: str, database: str, timeout_s: float = 5.0) -> None:
        self._database = database
        self._client = httpx.AsyncClient(
            base_url=url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout_s,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def ping(self) -> bool:
        """True if the server answers its health check with our token."""
        try:
            response = await self._client.get("/health")
        except httpx.HTTPError:
            return False
        return response.status_code == httpx.codes.OK

    async def write_readings(self, readings: Iterable[Reading]) -> int:
        return await self.write_lines([to_line_protocol(r) for r in readings])

    async def write_features(self, vectors: Iterable[FeatureVector]) -> int:
        return await self.write_lines([feature_line(v) for v in vectors])

    async def write_predictions(self, predictions: Iterable[Prediction]) -> int:
        return await self.write_lines([prediction_line(p) for p in predictions])

    async def write_lines(self, lines: list[str]) -> int:
        if not lines:
            return 0
        try:
            response = await self._client.post(
                "/api/v3/write_lp",
                params={"db": self._database, "precision": "nanosecond"},
                content="\n".join(lines).encode(),
            )
        except httpx.HTTPError as exc:
            raise StorageError(f"write failed: {exc!r}") from exc
        if response.status_code >= 300:
            raise StorageError(f"write rejected ({response.status_code}): {response.text[:300]}")
        return len(lines)

    async def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        try:
            response = await self._client.post(
                "/api/v3/query_sql",
                json={"db": self._database, "q": sql, "format": "json", "params": params or {}},
            )
        except httpx.HTTPError as exc:
            raise StorageError(f"query failed: {exc!r}") from exc
        if response.status_code == httpx.codes.NOT_FOUND and "not found" in response.text.lower():
            return []  # database or table doesn't exist yet: nothing written so far
        if response.status_code >= 300:
            raise StorageError(f"query rejected ({response.status_code}): {response.text[:300]}")
        rows: list[dict[str, Any]] = response.json()
        return rows

    async def latest_readings(
        self, device_id: str, lookback_s: int = 300
    ) -> Sequence[dict[str, Any]]:
        """The most recent value of each metric for one device, within the lookback window."""
        rows = await self.query(
            f"SELECT time, metric, value, unit, quality, source_protocol "  # noqa: S608
            f"FROM {READINGS_TABLE} "
            f"WHERE device_id = $device_id AND time > now() - INTERVAL '{int(lookback_s)} seconds' "
            f"ORDER BY time DESC",
            {"device_id": device_id},
        )
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:  # rows are newest first, so the first one per metric wins
            latest.setdefault(row["metric"], row)
        return sorted(latest.values(), key=lambda r: r["metric"])

    async def device_ids(self, lookback_s: int = 3600) -> list[str]:
        rows = await self.query(
            f"SELECT DISTINCT device_id FROM {READINGS_TABLE} "  # noqa: S608
            f"WHERE time > now() - INTERVAL '{int(lookback_s)} seconds' ORDER BY device_id"
        )
        return [row["device_id"] for row in rows]
