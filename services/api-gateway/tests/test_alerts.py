from datetime import UTC, datetime, timedelta
from typing import Any

from api_gateway.alerts import alert_episodes

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def p(
    device: str,
    s_ago: float,
    fault: str = "bearing_wear",
    severity: str = "low",
    health: float = 90.0,
) -> dict[str, Any]:
    return {
        "device_id": device,
        "ts": NOW - timedelta(seconds=s_ago),
        "fault_class": fault,
        "severity": severity,
        "health_score": health,
    }


def test_flicker_within_a_minute_is_one_episode() -> None:
    rows = [p("motor-1", s) for s in (600, 590, 560, 530, 500)]  # 30 s gaps: same episode
    [episode] = alert_episodes(rows, NOW)
    assert episode.predictions == 5
    assert episode.started == NOW - timedelta(seconds=600)
    assert not episode.ongoing


def test_a_long_gap_starts_a_new_episode_newest_first() -> None:
    rows = [p("motor-1", s, severity="high") for s in (900, 890)] + [
        p("motor-1", s, severity="high") for s in (100, 90)
    ]
    episodes = alert_episodes(rows, NOW)
    assert [e.started for e in episodes] == [
        NOW - timedelta(seconds=100),
        NOW - timedelta(seconds=900),
    ]


def test_short_low_blips_are_dropped_but_serious_ones_kept() -> None:
    rows = [p("motor-1", 900), p("motor-1", 890)]  # low, 10 s: noise
    rows += [p("motor-2", 900, severity="high", health=20), p("motor-2", 890, severity="medium")]
    [episode] = alert_episodes(rows, NOW)
    assert episode.device_id == "motor-2"
    assert episode.peak_severity == "high"
    assert episode.min_health == 20


def test_recent_episode_is_ongoing_even_if_short_and_low() -> None:
    [episode] = alert_episodes([p("motor-3", 15), p("motor-3", 5)], NOW)
    assert episode.ongoing


def test_most_common_fault_names_the_episode() -> None:
    rows = [p("motor-1", 300, "imbalance")] + [
        p("motor-1", s, "bearing_wear", "medium") for s in (290, 280, 270)
    ]
    assert alert_episodes(rows, NOW)[0].fault_class == "bearing_wear"


def test_no_predictions_no_alerts() -> None:
    assert alert_episodes([], NOW) == []
