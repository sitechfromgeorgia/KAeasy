"""A long-running process must see learned data written by another process: no restart, no stale table."""
import json
import os

from kaeasy import lessons, lint


def _write_table(error):
    p = lessons.table_path()
    tmp = p.with_name("tmp.json")
    tmp.write_text(json.dumps({"error": error, "warn": {}, "ids": {}}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)  # a new inode each time, as compile() does


def test_linter_follows_the_compiled_table_within_one_process():
    word, other = "ბლაბლუკა", "ფლუფლუკა"
    _write_table({word: "მამაკაცი"})
    assert word in lint.learned_tables()["error"]
    _write_table({other: "მამაკაცი"})  # same size class, replaced atomically
    t = lint.learned_tables()
    assert other in t["error"] and word not in t["error"]


def test_lesson_log_cache_sees_an_append_from_elsewhere():
    assert lessons.read_events() == []
    lessons.log_path().write_text('{"ev": "observe", "id": "L00000000"}\n', encoding="utf-8")
    assert len(lessons.read_events()) == 1
    with lessons.log_path().open("a", encoding="utf-8") as f:  # another process appends
        f.write('{"ev": "observe", "id": "L00000001"}\n')
    assert len(lessons.read_events()) == 2
