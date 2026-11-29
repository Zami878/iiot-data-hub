"""Vision service: the simulated Line A inspection camera and the defect classifier (ADR-015).

GET  /inspections              recent results, newest first (last 50 kept with images)
GET  /inspections/{id}.png     the inspected image
GET  /stats                    pass/fail counts and defect mix over recent parts
POST /inspect                  inspect an uploaded PNG (max 1 MB, max 2048 x 2048)
GET  /model                    model card (no file hashes)
"""

import asyncio
import contextlib
import io
import logging
from collections import Counter, deque
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response, status
from PIL import Image, UnidentifiedImageError

from iiot_common.storage import InfluxStore, StorageError
from vision_service.config import Settings
from vision_service.generator import SIZE, generate
from vision_service.model import Inspection, VisionModel

log = logging.getLogger("vision_service")
MAX_UPLOAD_BYTES = 1_000_000
MAX_UPLOAD_SIDE = 2048
KEEP = 50


@dataclass
class Record:
    id: str
    ts: str
    source: str  # "camera" (simulated line) or "upload"
    verdict: str
    defect: str
    confidence: float
    bbox: tuple[int, int, int, int] | None
    probabilities: dict[str, float]
    truth: str | None  # the simulator's true label (camera only): lets us measure live accuracy


def to_png(image: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(image, mode="L").save(buffer, format="PNG")
    return buffer.getvalue()


def from_upload(data: bytes) -> np.ndarray:
    """Decode an uploaded PNG safely: size limits before and after decoding, grayscale 128 x 128."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("image larger than 1 MB")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG":
                raise ValueError("only PNG images are accepted")
            if max(img.size) > MAX_UPLOAD_SIDE:  # checked before decoding the pixels
                raise ValueError("image larger than 2048 x 2048")
            return np.asarray(img.convert("L").resize((SIZE, SIZE)), dtype=np.uint8)
    except UnidentifiedImageError as exc:
        raise ValueError("not a readable image") from exc


def inspection_line(record: Record, station: str) -> str:
    """InfluxDB line protocol for one inspection (table `inspections`)."""
    ts_ns = int(datetime.fromisoformat(record.ts).timestamp() * 1e9)
    correct = (
        "" if record.truth is None else f",correct={str(record.truth == record.defect).lower()}"
    )
    return (
        f"inspections,station={station},source={record.source} "
        f'verdict="{record.verdict}",defect="{record.defect}",'
        f"confidence={record.confidence}{correct} {ts_ns}"
    )


class History:
    def __init__(self) -> None:
        self.records: deque[Record] = deque(maxlen=KEEP)
        self.images: dict[str, bytes] = {}
        self.counter = 0

    def add(self, source: str, image: np.ndarray, result: Inspection, truth: str | None) -> Record:
        self.counter += 1
        record = Record(
            id=f"part-{self.counter:06d}",
            ts=datetime.now(UTC).isoformat(timespec="milliseconds"),
            source=source,
            truth=truth,
            **{k: v for k, v in asdict(result).items()},
        )
        if len(self.records) == KEEP:
            self.images.pop(self.records[0].id, None)
        self.records.append(record)
        self.images[record.id] = to_png(image)
        return record


def create_app(settings: Settings) -> FastAPI:
    model = VisionModel.load(settings.model_dir)  # refuses tampered or mismatched models
    store = InfluxStore(
        settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
    )
    history = History()
    rng = np.random.default_rng(settings.seed)
    state = {"database_ok": False}

    async def camera_loop() -> None:
        while True:
            sample = generate(rng, defect_rate=settings.defect_rate)
            result = await asyncio.to_thread(model.inspect, sample.image)
            record = history.add("camera", sample.image, result, sample.label)
            try:
                await store.write_lines([inspection_line(record, settings.station_id)])
                state["database_ok"] = True
            except StorageError as exc:
                state["database_ok"] = False
                log.warning("could not store inspection", extra={"error": str(exc)})
            await asyncio.sleep(settings.interval_s)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(camera_loop(), name="camera")
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await store.close()

    app = FastAPI(title="Vision quality check", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, bool]:
        ok = await store.ping()
        if not ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"database_reachable": ok, "model_loaded": True}

    @app.get("/inspections")
    async def inspections(limit: int = 20) -> list[dict[str, Any]]:
        return [asdict(r) for r in list(history.records)[::-1][: max(1, min(limit, KEEP))]]

    @app.get("/inspections/{record_id}.png")
    async def image(record_id: str) -> Response:
        data = history.images.get(record_id)
        if data is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "image no longer kept (last 50 only)")
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    @app.get("/stats")
    async def stats() -> dict[str, Any]:
        camera = [r for r in history.records if r.source == "camera"]
        judged = [r for r in camera if r.truth is not None]
        return {
            "inspected": len(camera),
            "failed": sum(r.verdict == "fail" for r in camera),
            "defects": dict(Counter(r.defect for r in camera if r.defect != "ok")),
            "agreement_with_simulator": round(
                sum(r.truth == r.defect for r in judged) / len(judged), 4
            )
            if judged
            else None,
            "window": f"last {KEEP} parts",
            "model_version": model.version,
        }

    @app.post("/inspect")
    async def inspect_upload(request: Request) -> dict[str, Any]:
        data = await request.body()
        try:
            image_array = from_upload(data)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        result = await asyncio.to_thread(model.inspect, image_array)
        return asdict(history.add("upload", image_array, result, None))

    @app.get("/model")
    async def model_card() -> dict[str, Any]:
        return {k: v for k, v in model.card.items() if k != "sha256"}

    return app
