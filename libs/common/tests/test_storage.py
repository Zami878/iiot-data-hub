from datetime import UTC, datetime

from iiot_common.reading import Reading
from iiot_common.storage import _escape_string_field, _escape_tag, _to_ns, to_line_protocol


def test_line_protocol_format() -> None:
    reading = Reading(
        device_id="motor-1",
        metric="vibration",
        value=2.25,
        unit="mm/s",
        ts=datetime(2026, 11, 29, 10, 0, 0, 123456, tzinfo=UTC),
        source_protocol="mqtt",
    )
    assert to_line_protocol(reading) == (
        "readings,device_id=motor-1,metric=vibration,source_protocol=mqtt "
        'value=2.25,unit="mm/s",quality="good",schema_version=1i '
        "1795946400123456000"
    )


def test_nanosecond_conversion_is_exact() -> None:
    assert _to_ns(datetime(1970, 1, 1, tzinfo=UTC)) == 0
    assert _to_ns(datetime(1970, 1, 1, 0, 0, 1, 1, tzinfo=UTC)) == 1_000_001_000


def test_tag_escaping() -> None:
    assert _escape_tag("a,b c=d") == r"a\,b\ c\=d"


def test_string_field_escaping() -> None:
    assert _escape_string_field('say "hi" \\') == r"say \"hi\" \\"
