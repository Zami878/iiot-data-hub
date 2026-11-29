import io
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vision_service.app import create_app, from_upload, inspection_line, to_png
from vision_service.config import Settings
from vision_service.features import FEATURE_NAMES, extract, largest_region
from vision_service.generator import CLASSES, generate
from vision_service.model import ModelIntegrityError, VisionModel

MODEL_DIR = Path(__file__).resolve().parents[3] / "ml" / "models" / "vision-v1"


@pytest.fixture(scope="module")
def model() -> VisionModel:
    return VisionModel.load(MODEL_DIR)


def test_generator_is_reproducible_and_labels_are_consistent() -> None:
    a = generate(np.random.default_rng(1), "scratch")
    b = generate(np.random.default_rng(1), "scratch")
    assert np.array_equal(a.image, b.image)
    assert a.image.shape == (128, 128) and a.image.dtype == np.uint8
    assert a.bbox is not None
    assert generate(np.random.default_rng(1), "ok").bbox is None


def test_largest_region_ignores_isolated_noise() -> None:
    mask = np.zeros((10, 10), dtype=bool)
    mask[2:5, 2:5] = True  # a 3x3 blob
    mask[9, 9] = True  # isolated pixel
    region = largest_region(mask)
    assert region.sum() == 9 and not region[9, 9]


def test_features_have_a_fixed_shape() -> None:
    features, _ = extract(generate(np.random.default_rng(2), "spot").image)
    assert len(features) == len(FEATURE_NAMES)


@pytest.mark.parametrize("label", CLASSES)
def test_each_class_is_recognised_and_defects_are_boxed(model: VisionModel, label: str) -> None:
    rng = np.random.default_rng(99)
    results = [model.inspect(s.image) for s in (generate(rng, label) for _ in range(20))]  # type: ignore[arg-type]
    assert sum(r.defect == label for r in results) >= 18
    for r in results:
        assert (r.bbox is None) == (r.defect == "ok")
        assert (r.verdict == "pass") == (r.defect == "ok")


def test_tampered_model_is_refused(tmp_path: Path) -> None:
    for name in ("classifier.txt", "model_card.json"):
        (tmp_path / name).write_bytes((MODEL_DIR / name).read_bytes())
    with (tmp_path / "classifier.txt").open("a") as f:
        f.write("\n")
    with pytest.raises(ModelIntegrityError):
        VisionModel.load(tmp_path)


def test_upload_decoding_enforces_format_and_size() -> None:
    image = generate(np.random.default_rng(3), "ok").image
    assert from_upload(to_png(image)).shape == (128, 128)
    jpeg = io.BytesIO()
    Image.fromarray(image).save(jpeg, format="JPEG")
    with pytest.raises(ValueError, match="PNG"):
        from_upload(jpeg.getvalue())
    with pytest.raises(ValueError, match="readable"):
        from_upload(b"not an image")
    huge = io.BytesIO()
    Image.new("L", (3000, 10)).save(huge, format="PNG")
    with pytest.raises(ValueError, match="2048"):
        from_upload(huge.getvalue())


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(
        model_dir=MODEL_DIR, influx_url="http://127.0.0.1:1", influx_token="x", interval_s=0.05
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_camera_runs_and_api_serves_results(client: TestClient) -> None:
    import time

    time.sleep(0.5)  # let the simulated camera inspect a few parts
    records = client.get("/inspections").json()
    assert records and records[0]["source"] == "camera"
    png = client.get(f"/inspections/{records[0]['id']}.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    stats = client.get("/stats").json()
    assert stats["inspected"] >= 1 and stats["model_version"] == "vision-v1"
    assert "sha256" not in client.get("/model").json()


def test_upload_endpoint(client: TestClient) -> None:
    png = to_png(generate(np.random.default_rng(4), "crack").image)
    result = client.post("/inspect", content=png, headers={"Content-Type": "image/png"}).json()
    assert (
        result["defect"] == "crack" and result["verdict"] == "fail" and result["source"] == "upload"
    )
    assert client.post("/inspect", content=b"junk").status_code == 422


def test_line_protocol_records_correctness_only_for_camera_parts() -> None:
    from vision_service.app import Record

    record = Record(
        "part-000001",
        "2026-11-29T10:00:00+00:00",
        "camera",
        "fail",
        "spot",
        0.98,
        (1, 2, 3, 4),
        {},
        "spot",
    )
    line = inspection_line(record, "line-a-camera")
    assert line.startswith("inspections,station=line-a-camera,source=camera ")
    assert "correct=true" in line
    upload = Record(
        "part-000002", "2026-11-29T10:00:00+00:00", "upload", "pass", "ok", 0.99, None, {}, None
    )
    assert "correct" not in inspection_line(upload, "x")
