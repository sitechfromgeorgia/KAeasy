"""Other projects get the learned rules: a host without a live data dir reads the snapshot the repo ships."""
import json
from pathlib import Path

from kaeasy import lint, memory, prompt, teach

LEARNED = Path(lint.__file__).resolve().parent / "data" / "learned"
SHIPPED = LEARNED / "learned_forms.json"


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


# The mistakes memory: the same promise for the writer card and ka_mistakes ---------------------------------------

def _on(tmp_path, monkeypatch):
    monkeypatch.setenv("KAEASY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KAEASY_SHIPPED_LEARNED", "1")


def _write(path, *rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _row(wrong, right, agent="corpus-review", category="lexical", ts=1000, reason="r"):
    return {"ts": ts, "wrong": wrong, "right": right, "reason": reason, "category": category, "agent": agent}


def test_a_host_that_only_pulls_the_repo_shows_its_writers_the_shipped_lessons(tmp_path, monkeypatch):
    monkeypatch.setenv("KAEASY_DATA_DIR", str(tmp_path))
    assert prompt.learned_lessons() == []  # what every writer outside the learning host used to get
    _on(tmp_path, monkeypatch)
    lessons = prompt.learned_lessons()
    assert len(lessons) == 15 and lessons[0]["reason"]
    assert prompt.MISTAKES_HEADER in prompt.writer_card()
    assert memory.top(5)
    assert not (tmp_path / "mistakes.jsonl").exists()  # reading never writes


def test_a_local_correction_stands_next_to_the_shipped_ones(tmp_path, monkeypatch):
    _on(tmp_path, monkeypatch)
    memory.learn("კომპანია გამოაცხადა", "კომპანიამ გამოაცხადა", reason="აორისტი", category="case", agent="human")
    first = prompt.learned_lessons()[0]
    assert (first["wrong"], first["right"]) == ("კომპანია გამოაცხადა", "კომპანიამ გამოაცხადა")
    assert len(prompt.learned_lessons()) == 15


def test_the_learning_host_does_not_count_its_own_rows_twice(tmp_path, monkeypatch):
    """There the snapshot is a copy of the local file."""
    for name in ("mistakes.jsonl", "lessons.jsonl"):
        (tmp_path / name).write_bytes((LEARNED / name).read_bytes())
    monkeypatch.setenv("KAEASY_DATA_DIR", str(tmp_path))
    before, dead, card = memory.top(100), memory.tombstoned_words(), prompt.writer_card()
    _on(tmp_path, monkeypatch)
    assert memory.top(100) == before and memory.tombstoned_words() == dead and prompt.writer_card() == card


def test_a_lesson_retired_on_the_learning_host_is_dead_here_too_until_reopened(tmp_path, monkeypatch):
    _on(tmp_path / "local", monkeypatch)
    snap = tmp_path / "snapshot"
    _write(snap / "mistakes.jsonl", _row("ვადი", "ვადა"), _row("დადასტურა", "დაადასტურა"))
    _write(snap / "lessons.jsonl", {"id": "L1", "ev": "propose", "wrong": "ვადი"}, {"id": "L1", "ev": "retire"})
    monkeypatch.setattr(memory, "_shipped", lambda name: snap / name)
    assert [r["wrong"] for r in memory.top(10)] == ["დადასტურა"]
    _write(tmp_path / "local" / "lessons.jsonl", {"id": "L1", "ev": "propose", "wrong": "ვადი"}, {"id": "L1", "ev": "reopen"})
    assert {r["wrong"] for r in memory.top(10)} == {"დადასტურა", "ვადი"}


def test_a_later_local_correction_of_the_same_form_wins(tmp_path, monkeypatch):
    _on(tmp_path / "local", monkeypatch)
    snap = tmp_path / "snapshot"
    _write(snap / "mistakes.jsonl", _row("ახლოვებს", "უახლოებს"))
    _write(tmp_path / "local" / "mistakes.jsonl", _row("ახლოვებს", "აახლოებს"))  # same second: the local file is read last
    monkeypatch.setattr(memory, "_shipped", lambda name: snap / name)
    assert [(r["wrong"], r["right"]) for r in memory.top(10)] == [("ახლოვებს", "აახლოებს")]


def test_the_teacher_still_imports_only_local_rows(tmp_path, monkeypatch):
    """The shipped words are lessons already, on the host that taught them."""
    _on(tmp_path, monkeypatch)
    assert memory._rows() == [] and len(memory._rows(shipped=True)) > 100
    memory.learn("ვადი", "ვადა", agent="corpus-review")
    plan = teach.do_import_memory()
    assert [x["wrong"] for x in plan["rows"]] == ["ვადი"]
