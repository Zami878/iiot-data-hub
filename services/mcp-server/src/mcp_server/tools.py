"""The plant tools, as plain async functions over the API (easy to test without MCP).

Read tools use the API gateway. The two WRITE tools (create_ticket, schedule_maintenance) call the
CMMS; the agent only ever runs them after a person approved the exact call (ADR-014).

Inputs are validated here as well as by the MCP schema, because the caller is an AI model and its
arguments are untrusted. Outputs are compact summaries: the
model reads every token we return, so a trend is a dozen numbers, not 180 raw points.
"""

import re
from typing import Any, Literal

import httpx

from iiot_common.reading import ID_PATTERN

MetricName = Literal["temperature", "vibration", "current", "speed", "load"]
UNITS = {
    "temperature": "degC",
    "vibration": "mm/s",
    "current": "A",
    "speed": "rpm",
    "load": "percent",
}

# Permission level per tool. The agent only offers tools whose level it allows (ADR-013).
PERMISSIONS: dict[str, Literal["read", "write"]] = {
    "list_motors": "read",
    "get_motor_status": "read",
    "get_trend": "read",
    "get_model_info": "read",
    "get_prescription": "read",
    "check_parts": "read",
    "list_tickets": "read",
    "get_quality_summary": "read",
    "create_ticket": "write",
    "schedule_maintenance": "write",
}
Priority = Literal["low", "medium", "high", "urgent"]


class ToolInputError(ValueError):
    """The arguments are invalid; the message is safe to show the model."""


def check_motor_id(motor_id: str) -> str:
    if not re.fullmatch(ID_PATTERN, motor_id):
        raise ToolInputError(
            "motor_id must look like 'motor-2' (lowercase letters, digits, dashes)"
        )
    return motor_id


def _status(motor: dict[str, Any]) -> str:
    """The same rule the dashboard uses (frontend/src/lib/format.ts)."""
    if not any(v["quality"] == "good" for v in motor["values"]):
        return "offline"
    p = motor.get("prediction")
    if not p or p["age_s"] > 120:
        return "waiting_for_model"
    if p["health_score"] < 50 or (p["fault_class"] != "none" and p["severity"] == "high"):
        return "act_now"
    if p["fault_class"] != "none" or p["health_score"] < 70:
        return "watch"
    return "healthy"


def _prediction_summary(p: dict[str, Any] | None) -> dict[str, Any] | None:
    if p is None:
        return None
    return {
        "fault": p["fault_class"],
        "fault_probability": p["fault_probability"],
        "severity": p["severity"],
        "health_score": p["health_score"],
        "time_to_failure_hours": p["rul_hours"],
        "anomaly_score": p["anomaly_score"],
        "top_factors": [
            {"factor": f["label"], "value": f["value"], "impact": f["impact"]}
            for f in p["top_factors"]
        ],
        "model_version": p["model_version"],
        "age_seconds": p["age_s"],
    }


class PlantTools:
    def __init__(
        self, api: httpx.AsyncClient, ml: httpx.AsyncClient, cmms: httpx.AsyncClient | None = None
    ) -> None:
        self._api = api
        self._ml = ml
        self._cmms = cmms

    async def _get(self, client: httpx.AsyncClient, path: str, **params: Any) -> Any:
        response = await client.get(path, params=params or None)
        if response.status_code == httpx.codes.NOT_FOUND:
            raise ToolInputError(
                "no recent data for that motor (check the motor_id with list_motors)"
            )
        response.raise_for_status()
        return response.json()

    async def list_motors(self) -> dict[str, Any]:
        overview = await self._get(self._api, "/api/v1/overview")
        motors = []
        for m in overview["motors"]:
            p = m.get("prediction")
            motors.append(
                {
                    "motor_id": m["device_id"],
                    "protocol": m["values"][0]["source_protocol"] if m["values"] else None,
                    "status": _status(m),
                    "health_score": p["health_score"] if p else None,
                    "fault": p["fault_class"] if p else None,
                    "time_to_failure_hours": p["rul_hours"] if p else None,
                }
            )
        return {"line": "Plant 1 / Line A", "motors": motors}

    async def get_motor_status(self, motor_id: str) -> dict[str, Any]:
        check_motor_id(motor_id)
        overview = await self._get(self._api, "/api/v1/overview")
        motor = next((m for m in overview["motors"] if m["device_id"] == motor_id), None)
        if motor is None:
            raise ToolInputError(f"{motor_id} is not a registered motor (see list_motors)")
        return {
            "motor_id": motor_id,
            "status": _status(motor),
            "readings": {
                v["metric"]: {
                    "value": v["value"],
                    "unit": v["unit"],
                    "quality": v["quality"],
                    "age_seconds": v["age_s"],
                }
                for v in motor["values"]
            },
            "prediction": _prediction_summary(motor.get("prediction")),
        }

    async def get_trend(self, motor_id: str, metric: str, minutes: int = 60) -> dict[str, Any]:
        check_motor_id(motor_id)
        if metric not in UNITS:
            raise ToolInputError(f"metric must be one of {sorted(UNITS)}")
        if not 1 <= minutes <= 1440:
            raise ToolInputError("minutes must be between 1 and 1440 (24 hours)")
        history = await self._get(
            self._api, f"/api/v1/motors/{motor_id}/history", metric=metric, minutes=minutes
        )
        values = [p["v"] for p in history["points"]]
        if not values:
            return {"motor_id": motor_id, "metric": metric, "minutes": minutes, "points": 0}
        step = max(1, len(values) // 12)
        return {
            "motor_id": motor_id,
            "metric": metric,
            "unit": UNITS[metric],
            "minutes": minutes,
            "points": len(values),
            "first": round(values[0], 3),
            "last": round(values[-1], 3),
            "min": round(min(values), 3),
            "max": round(max(values), 3),
            "mean": round(sum(values) / len(values), 3),
            "change": round(values[-1] - values[0], 3),
            "sampled_values_oldest_first": [round(v, 3) for v in values[::step]],
        }

    async def get_model_info(self) -> dict[str, Any]:
        card = await self._get(self._ml, "/model")
        return {
            "version": card["version"],
            "trained_on": card["data"]["source"],
            "test_metrics": {
                k: v for k, v in card["metrics_test"].items() if k != "confusion_matrix"
            },
            "limitations": card["limitations"],
        }

    async def get_prescription(self, motor_id: str) -> dict[str, Any]:
        check_motor_id(motor_id)
        result: dict[str, Any] = await self._get(
            self._api, f"/api/v1/motors/{motor_id}/prescription"
        )
        return result

    async def check_parts(self) -> dict[str, Any]:
        return {"parts": await self._get(self._api, "/api/v1/parts")}

    async def list_tickets(self, motor_id: str | None = None) -> dict[str, Any]:
        params = {"motor_id": check_motor_id(motor_id)} if motor_id else {}
        tickets = await self._get(self._api, "/api/v1/tickets", **params)
        return {
            "tickets": [
                {
                    k: t[k]
                    for k in (
                        "id",
                        "motor_id",
                        "title",
                        "priority",
                        "status",
                        "scheduled_start",
                        "created_at",
                    )
                }
                for t in tickets[:20]
            ]
        }

    async def _write(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if self._cmms is None:
            raise ToolInputError("writing to the CMMS is not configured")
        response = await self._cmms.post(path, json=body)
        if response.status_code in (404, 409, 422):
            raise ToolInputError(f"the CMMS refused: {response.json().get('detail')}")
        response.raise_for_status()
        result: dict[str, Any] = response.json()
        return result

    async def create_ticket(
        self,
        motor_id: str,
        title: str,
        description: str,
        priority: str,
        parts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        check_motor_id(motor_id)
        if priority not in ("low", "medium", "high", "urgent"):
            raise ToolInputError("priority must be low, medium, high or urgent")
        ticket = await self._write(
            "/tickets",
            {
                "motor_id": motor_id,
                "title": title,
                "description": description,
                "priority": priority,
                "parts": parts or [],
                "created_by": "assistant (approved by a person)",
            },
        )
        return {
            "created": ticket["id"],
            "status": ticket["status"],
            "reserved_parts": ticket["reserved"],
        }

    async def schedule_maintenance(self, ticket_id: str, start: str) -> dict[str, Any]:
        if not re.fullmatch(r"T-\d{4,}", ticket_id):
            raise ToolInputError("ticket_id must look like T-0001")
        ticket = await self._write(f"/tickets/{ticket_id}/schedule", {"start": start})
        return {
            "ticket": ticket["id"],
            "status": ticket["status"],
            "scheduled_start": ticket["scheduled_start"],
        }

    async def get_quality_summary(self) -> dict[str, Any]:
        stats = await self._get(self._api, "/api/v1/vision/stats")
        recent = await self._get(self._api, "/api/v1/vision/inspections", limit=50)
        fails = [
            {"part": r["id"], "defect": r["defect"], "confidence": r["confidence"], "time": r["ts"]}
            for r in recent
            if r["verdict"] == "fail"
        ][:10]
        return {"station": "Line A inspection camera", **stats, "recent_failures": fails}
