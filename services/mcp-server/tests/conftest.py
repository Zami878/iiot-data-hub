"""Shared fixtures for the MCP server tests: a fake API gateway and ML service."""

from typing import Any

import httpx
import pytest

from mcp_server.tools import PlantTools

NOW = "2026-11-29T10:00:00Z"


def values(vib: float, protocol: str = "mqtt", quality: str = "good") -> list[dict[str, Any]]:
    return [
        {
            "metric": m,
            "value": vib if m == "vibration" else 50.0,
            "unit": "x",
            "quality": quality,
            "source_protocol": protocol,
            "ts": NOW,
            "age_s": 1.0,
        }
        for m in ("temperature", "vibration", "current", "speed", "load")
    ]


def prediction(fault: str = "none", health: float = 95, severity: str = "none") -> dict[str, Any]:
    return {
        "device_id": "x",
        "ts": NOW,
        "age_s": 5,
        "model_version": "v1",
        "anomaly_score": 0.1,
        "fault_class": fault,
        "fault_probability": 0.9,
        "severity": severity,
        "severity_level": 0.0,
        "rul_hours": None if fault == "none" else 0.5,
        "health_score": health,
        "explanation": "",
        "top_factors": [
            {"feature": "vibration_rms", "label": "Vibration RMS", "value": 7.9, "impact": 2.1}
        ],
    }


OVERVIEW = {
    "motors": [
        {"device_id": "motor-1", "values": values(1.5), "prediction": prediction()},
        {
            "device_id": "motor-2",
            "values": values(7.9, "modbus"),
            "prediction": prediction("bearing_wear", 33, "high"),
        },
        {"device_id": "motor-3", "values": values(1.2, "opcua", "stale"), "prediction": None},
    ]
}


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/v1/overview":
        return httpx.Response(200, json=OVERVIEW)
    if request.url.path.endswith("/history"):
        points = [{"t": NOW, "v": float(i)} for i in range(60)]
        return httpx.Response(200, json={"points": points})
    if request.url.path == "/api/v1/vision/stats":
        return httpx.Response(
            200, json={"inspected": 50, "failed": 4, "defects": {"spot": 3, "crack": 1}}
        )
    if request.url.path == "/api/v1/vision/inspections":
        records = [
            {
                "id": f"part-{i:06d}",
                "verdict": "fail" if i < 4 else "pass",
                "defect": "spot" if i < 4 else "ok",
                "confidence": 0.97,
                "ts": NOW,
            }
            for i in range(50)
        ]
        return httpx.Response(200, json=records)
    if request.url.path == "/model":
        return httpx.Response(
            200,
            json={
                "version": "v1",
                "data": {"source": "simulator"},
                "metrics_test": {"fault_class_macro_f1": 0.94, "confusion_matrix": {}},
                "limitations": ["simulated"],
            },
        )
    return httpx.Response(404)


@pytest.fixture
def tools() -> PlantTools:
    transport = httpx.MockTransport(handler)
    return PlantTools(
        httpx.AsyncClient(transport=transport, base_url="http://api"),
        httpx.AsyncClient(transport=transport, base_url="http://ml"),
    )
