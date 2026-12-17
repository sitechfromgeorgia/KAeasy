"""Other projects get the learned rules: a host without a live data dir reads the snapshot the repo ships."""
import json
from pathlib import Path

from kaeasy import lint

SHIPPED = Path(lint.__file__).resolve().parent / "data" / "learned" / "learned_forms.json"


def _a_wrong_form():
    return next(iter(json.loads(SHIPPED.read_text(encoding="utf-8"))["error"]))


def test_an_empty_data_dir_falls_back_to_the_shipped_learned_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("KAEASY_DATA_DIR", str(tmp_path))  # a fresh clone on another host: nothing learned locally
    monkeypatch.setenv("KAEASY_SHIPPED_LEARNED", "1")
    checks = [f.check for f in lint.check_text(f"მთავრობა ამ საკითხს {_a_wrong_form()} დღეს.")]
    assert "learned_form" in checks


def test_a_live_table_wins_over_the_shipped_one(tmp_path, monkeypatch):
    monkeypatch.setenv("KAEASY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KAEASY_SHIPPED_LEARNED", "1")
    (tmp_path / "learned_forms.json").write_text(json.dumps({"error": {}, "warn": {}, "ids": {}}), encoding="utf-8")
    checks = [f.check for f in lint.check_text(f"მთავრობა ამ საკითხს {_a_wrong_form()} დღეს.")]
    assert "learned_form" not in checks
