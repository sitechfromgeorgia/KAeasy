"""Gate and review statistics: counted per Tbilisi day, never raising, summarised in Georgian without dashes."""
import json

import pytest
from kaeasy import stats


@pytest.fixture(autouse=True)
def _stats_path(tmp_path, monkeypatch):
    monkeypatch.setenv("KAEASY_STATS_PATH", str(tmp_path / "s.sqlite"))


def test_channel_comes_from_the_running_script():
    assert stats.channel_from_argv("/root/sitech/scripts/tg_news.py") == "telegram"
    assert stats.channel_from_argv("/x/story_threads.py") == "site_thread"
    assert stats.channel_from_argv("/x/some_new_script.py") == "some_new_script"
    assert stats.channel_from_argv("") == "unknown"


def test_gate_outcomes_are_counted_per_channel_and_day():
    assert stats.record_gate("pass", "telegram", day="2026-12-01")
    assert stats.record_gate("fixed", "telegram", day="2026-12-01")
    assert stats.record_gate("held", "telegram", reasons=["dash: x", "learned_form: y"], day="2026-12-01")
    assert stats.record_gate("error", "facebook", reasons=["gate_error: boom"], day="2026-12-01")
    s = stats.summary(3, end="2026-12-02")
    assert s["channels"]["telegram"] == {"checked": 3, "fixed": 1, "held": 1, "errors": 0}
    assert s["channels"]["facebook"] == {"checked": 1, "fixed": 0, "held": 1, "errors": 1}
    assert dict(s["top_reasons"]["telegram"]) == {"dash": 1, "learned_form": 1}


def test_bad_outcome_and_broken_file_never_raise(tmp_path, monkeypatch):
    assert stats.record_gate("nonsense", "x") is False
    monkeypatch.setenv("KAEASY_STATS_PATH", str(tmp_path))  # a directory: sqlite cannot open it
    assert stats.record_gate("pass", "x") is False
    assert stats.record_review("hourly", records=1) is False


def test_review_counters_accumulate():
    stats.record_review("hourly", day="2026-12-01", records=40, calls=1, proposed=3, accepted=2)
    stats.record_review("hourly", day="2026-12-01", records=10, calls=1, failed_runs=1)
    c = stats.summary(1, end="2026-12-01")["lanes"]["hourly"]
    assert (c["runs"], c["records"], c["calls"], c["proposed"], c["accepted"], c["failed_runs"]) == (2, 50, 2, 3, 2, 1)


def test_weekly_text_is_georgian_and_has_no_dash(monkeypatch):
    stats.record_gate("held", "telegram", reasons=["dash: x"], day=stats.today())
    stats.record_review("hourly", records=5, calls=1)
    stats.record_review("reverify", confirmed=100, demoted=1)
    text = stats.weekly_text_ka()
    assert "telegram" in text and "საათობრივი" in text and "ძველი წესების" in text
    assert chr(0x2014) not in text and chr(0x2013) not in text


def test_export_daily_writes_json(tmp_path):
    stats.record_gate("pass", "telegram")
    stats.record_review("daily", records=7)
    dest = tmp_path / "out" / "stats_daily.json"
    assert stats.export_daily(dest)
    data = json.loads(dest.read_text(encoding="utf-8"))
    day = data["days"][stats.today()]
    assert day["gates"]["telegram"]["checked"] == 1 and day["review"]["daily"]["records"] == 7
