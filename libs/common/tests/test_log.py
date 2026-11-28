import json
import logging

from iiot_common.log import JsonFormatter


def test_json_formatter_includes_extra_fields() -> None:
    record = logging.makeLogRecord(
        {"name": "t", "levelname": "WARNING", "msg": "hello %s", "args": ("x",), "device_id": "m-1"}
    )
    entry = json.loads(JsonFormatter("svc").format(record))
    assert entry["msg"] == "hello x"
    assert entry["level"] == "warning"
    assert entry["service"] == "svc"
    assert entry["device_id"] == "m-1"
