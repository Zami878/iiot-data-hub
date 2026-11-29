import json

import pytest

from mcp_server.tools import PERMISSIONS, PlantTools, ToolInputError


async def test_list_motors_uses_the_dashboard_status_rules(tools: PlantTools) -> None:
    motors = {m["motor_id"]: m for m in (await tools.list_motors())["motors"]}
    assert motors["motor-1"]["status"] == "healthy"
    assert motors["motor-2"]["status"] == "act_now"
    assert motors["motor-2"]["fault"] == "bearing_wear"
    assert motors["motor-3"]["status"] == "offline"


async def test_motor_status_includes_readings_and_factors(tools: PlantTools) -> None:
    status = await tools.get_motor_status("motor-2")
    assert status["readings"]["vibration"]["value"] == 7.9
    assert status["prediction"]["top_factors"][0]["factor"] == "Vibration RMS"
    with pytest.raises(ToolInputError, match="not a registered motor"):
        await tools.get_motor_status("motor-9")
    with pytest.raises(ToolInputError, match="motor_id"):
        await tools.get_motor_status("Motor 2; DROP TABLE")


async def test_trend_is_a_compact_summary(tools: PlantTools) -> None:
    trend = await tools.get_trend("motor-2", "vibration", 60)
    assert trend["first"] == 0 and trend["last"] == 59 and trend["change"] == 59
    assert len(trend["sampled_values_oldest_first"]) <= 13
    assert len(json.dumps(trend)) < 600  # small enough to be cheap for the model to read
    with pytest.raises(ToolInputError):
        await tools.get_trend("motor-2", "pressure", 60)
    with pytest.raises(ToolInputError):
        await tools.get_trend("motor-2", "vibration", 5000)


async def test_model_info(tools: PlantTools) -> None:
    info = await tools.get_model_info()
    assert info["version"] == "v1"
    assert "confusion_matrix" not in info["test_metrics"]


def test_only_ticket_tools_can_write() -> None:
    writes = {name for name, level in PERMISSIONS.items() if level == "write"}
    assert writes == {"create_ticket", "schedule_maintenance"}


async def test_quality_summary_lists_recent_failures(tools: PlantTools) -> None:
    summary = await tools.get_quality_summary()
    assert summary["failed"] == 4
    assert len(summary["recent_failures"]) == 4
    assert summary["recent_failures"][0]["defect"] == "spot"
