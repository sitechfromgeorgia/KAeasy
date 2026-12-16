"""Re-verification: old lessons are re-read against evidence; only evidence removes or demotes one."""
from datetime import datetime, timedelta, timezone

import pytest
from kaeasy import lessons

TZ = timezone(timedelta(hours=4))
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=TZ)
OK = (5, 4)  # attested: 5 articles in 4 outlets


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(lessons, "_now", lambda: T0)


def lesson(wrong, right, state):
    """A lesson in `state`, written with raw events so the intake refusals do not matter."""
    lid = lessons.lesson_id(wrong)
    lessons._append({"ev": "propose", "id": lid, "wrong": wrong, "right": right, "kind": "nonword",
                     "category": "lexical", "actor": "edo", "reader": "agy", "quote": f"{wrong} ტესტი"})
    if state in ("shadow", "enforced"):
        lessons._append({"ev": "promote", "id": lid, "to": "shadow", "actor": "auto"})
    if state == "enforced":
        lessons._append({"ev": "promote", "id": lid, "to": "enforced", "actor": "tick"})
    return lid


def state(lid):
    return lessons.fold()[lid].state


def test_no_index_changes_nothing():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    out = lessons.reverify(None)
    assert out["error"] and state(lid) == "enforced"


def test_supported_lesson_is_confirmed_and_stamped():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    out = lessons.reverify({"მამაკაცი": OK})
    assert [r["id"] for r in out["confirmed"]] == [lid] and state(lid) == "enforced"
    assert lessons.fold()[lid].attest["at"].startswith("2026-12-01")
    assert "confirmed" in lessons.reverify_log_path().read_text(encoding="utf-8")


def test_recently_checked_lesson_is_skipped_unless_forced():
    lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    idx = {"მამაკაცი": OK}
    lessons.reverify(idx)
    assert lessons.reverify(idx)["skipped_recent"] == 1
    assert lessons.reverify(idx, force=True)["checked"] == 1


def test_attested_wrong_form_is_retired_when_enforced_and_rejected_when_shadow():
    a, b = lesson("ბლაბლუკა", "მამაკაცი", "enforced"), lesson("ფლუფლუკა", "მამაკაცი", "shadow")
    out = lessons.reverify({"ბლაბლუკა": (9, 5), "ფლუფლუკა": (3, 3), "მამაკაცი": OK})
    assert state(a) == "retired" and state(b) == "rejected"
    assert len(out["retired"]) == 1 and len(out["rejected"]) == 1
    assert lessons.fold()[a].reason == "false_positive"
    table, _ = lessons.build_table()
    assert "ბლაბლუკა" not in table["error"] and "ფლუფლუკა" not in table["warn"]


def test_rare_or_unsupported_enforced_lesson_is_demoted_to_a_warning_not_removed():
    rare, unsupported = lesson("ბლაბლუკა", "მამაკაცი", "enforced"), lesson("ფლუფლუკა", "მამაკაცი", "enforced")
    # the second one's right form is unattested: nothing supports it
    lessons.reverify({"ბლაბლუკა": (1, 1), "მამაკაცი": OK})
    assert state(rare) == "shadow"
    assert state(unsupported) == "enforced"  # its right form is attested and the wrong form is absent: confirmed
    out2 = lessons.reverify({"ბლაბლუკა": (1, 1)}, force=True)
    assert state(unsupported) == "shadow" and {r["id"] for r in out2["demoted"]} == {unsupported}


def test_dry_run_writes_nothing():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    out = lessons.reverify({"ბლაბლუკა": (9, 5)}, dry=True)
    assert len(out["retired"]) == 1 and state(lid) == "enforced"
    assert not lessons.reverify_log_path().exists()


def test_official_list_removes_a_lesson_whose_wrong_form_is_a_real_word():
    # a word the lexicon holds is never an error, whatever the index says
    word = min(w for w in lessons.allow_lists()["lexicon"] if len(w) > 5)
    lid = lesson(word, "მამაკაცი", "enforced")
    lessons.reverify({"მამაკაცი": OK})
    assert state(lid) == "retired"


def test_external_source_can_only_demote():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    lessons.reverify({"მამაკაცი": OK}, external=lambda w: {"listed": True, "source": "a dictionary"})
    assert state(lid) == "shadow"
    # and a reader that blows up is no evidence
    lid2 = lesson("ფლუფლუკა", "მამაკაცი", "enforced")
    lessons.reverify({"მამაკაცი": OK}, external=lambda w: 1 / 0)
    assert state(lid2) == "enforced"


def test_canon_is_reported_never_changed():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "enforced")
    lessons._append({"ev": "graduate", "id": lid, "actor": "edo"})
    out = lessons.reverify({"ბლაბლუკა": (9, 5)})
    assert state(lid) == "canon" and out["flagged"] and not out["retired"]


def test_confirming_keeps_the_clean_replay_stamp_promotion_waits_for():
    lid = lesson("ბლაბლუკა", "მამაკაცი", "shadow")
    lessons._append({"ev": "attest", "id": lid, "clean_replay_at": "2026-11-30T00:00:00+04:00"})
    lessons.reverify({"მამაკაცი": OK})
    assert lessons.fold()[lid].attest["clean_replay_at"].startswith("2026-11-30")


def test_phrase_is_unverifiable_by_a_word_index():
    lid = lessons.lesson_id("მკვლელობა დაიწყო")
    lessons._append({"ev": "propose", "id": lid, "wrong": "მკვლელობა დაიწყო", "right": "საქმე აღიძრა",
                     "kind": "nonword", "category": "lexical", "actor": "corpus-review"})
    lessons._append({"ev": "promote", "id": lid, "to": "shadow", "actor": "auto"})
    out = lessons.reverify({})
    assert [r["id"] for r in out["unverifiable"]] == [lid]
