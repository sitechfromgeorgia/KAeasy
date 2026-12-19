"""The writer card: ten rules + learned pairs, bounded, stable, never raises, usable as a script."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from kaeasy import memory, prompt

ROOT = Path(prompt.__file__).resolve().parent


def _learn(wrong, right, agent="corpus-review", n=1):
    for _ in range(n):
        memory.learn(wrong, right, reason="r", category="lexical", agent=agent)


def _row(wrong, right, agent, category, ts, reason="r"):
    """A memory row with an explicit time (memory.learn stamps whole seconds, so ordering tests write their own)."""
    with memory._path().open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": ts, "wrong": wrong, "right": right, "reason": reason, "category": category,
                             "agent": agent}, ensure_ascii=False) + "\n")


def test_card_has_the_ten_rules_first():
    card = prompt.writer_card()
    assert card.startswith(prompt.RULES_HEADER)
    assert "Aorist transitive verb" in card and "10. Keep the source's certainty" in card


def test_learned_pairs_follow_the_rules_and_use_the_veasy_filters():
    _learn("დადასტურა", "დაადასტურა", n=3)
    _learn("ვადი", "ვადა")
    _learn("შემდეგ", "შედეგად", agent="tt-shorts", n=9)           # context edit lane: never advice
    _learn("ერთი ორი სამი ოთხი ხუთი", "x", agent="corpus-review")   # five words: not a fixed phrase
    card = prompt.writer_card()
    assert card.index(prompt.MISTAKES_HEADER) > card.index(prompt.RULES_HEADER)
    assert "- ❌ დადასტურა → ✅ დაადასტურა\n" in card and card.endswith("- ❌ ვადი → ✅ ვადა")  # plain pairs: no reason
    assert card.index("დადასტურა") < card.index("ვადი")            # among plain pairs, most frequent first
    assert "შედეგად" not in card and "ხუთი" not in card


def test_explained_lessons_lead_newest_first_with_their_reason():
    """The owner's goal: a mistake corrected today must reach tomorrow's writer. A frequent typo pair used to fill
    every slot, and a correction learned once never showed (2026-12-20: 428 trusted rows, all lexical typos)."""
    _learn("დადასტურა", "დაადასტურა", n=5)                                     # frequent typo: still shown, after
    _row("სლოვაკეთმაც დათანხმდა", "სლოვაკეთიც დათანხმდა", "teacher", "case", 1000,
         "გარდაუვალ ზმნას ქვემდებარე სახელობითში აქვს")
    _row("თანხა თაღლითურად დაეფარა", "თანხას თაღლითურად დაეუფლა", "human", "lexical", 2000,
         "თანხის მითვისება არის „დაეუფლა“")
    _row("მან ოჯახებს გაეცნო", "ის ოჯახებს გაეცნო", "corpus-review", "verb", 1500)   # a grammar finding
    _row("მოსახლეობის", "მოსახლეობას", "corpus-review", "lexical", 3000)            # newest, but a plain pair
    card = prompt.writer_card()
    human = card.index("- ❌ თანხა თაღლითურად დაეფარა → ✅ თანხას თაღლითურად დაეუფლა (თანხის მითვისება არის „დაეუფლა“)")
    grammar = card.index("- ❌ მან ოჯახებს გაეცნო → ✅ ის ოჯახებს გაეცნო (r)")
    teacher = card.index("სლოვაკეთიც დათანხმდა (გარდაუვალ ზმნას ქვემდებარე სახელობითში აქვს)")
    assert human < grammar < teacher < card.index("დაადასტურა") < card.index("მოსახლეობას")
    assert [d["lesson"] for d in prompt.learned_lessons()] == [True, True, True, False, False]
    assert prompt.learned_pairs()[0] == ("თანხა თაღლითურად დაეფარა", "თანხას თაღლითურად დაეუფლა")


def test_a_teachers_correction_shows_even_when_another_agent_recorded_the_pair_first():
    """memory.top groups a pair under its first row's agent, so before 2026-12-20 a pair any untrusted agent had
    recorded first (an agent's own ka_learn) stayed out of the card even after a teacher learned it too."""
    _row("უკრაინამ დახურვა გეგმავს", "უკრაინა დახურვას გეგმავს", "tbilisi", "case", 100)
    assert "დახურვას გეგმავს" not in prompt.writer_card()     # an agent's own note is not advice by itself
    _row("უკრაინამ დახურვა გეგმავს", "უკრაინა დახურვას გეგმავს", "teacher", "case", 200)
    assert "- ❌ უკრაინამ დახურვა გეგმავს → ✅ უკრაინა დახურვას გეგმავს (r)" in prompt.writer_card()


def test_lessons_are_capped_take_five_words_and_win_over_a_pair_for_the_same_form():
    for i in range(prompt.LESSON_SLOTS + 4):
        _row(f"ერთი ორი სამი ოთხი ხუთი{i}", f"სწორი{i}", "teacher", "case", 100 + i)
    _learn("ვადი", "ვადა", n=3)
    _row("ვადი", "ვადაა", "human", "lexical", 50)          # the teacher's form beats the frequent pair's
    rows = prompt.learned_lessons(15)
    lessons = [d for d in rows if d["lesson"]]
    assert len(lessons) == prompt.LESSON_SLOTS
    assert lessons[0]["wrong"].endswith(f"ხუთი{prompt.LESSON_SLOTS + 3}")      # newest first
    assert [d["right"] for d in rows if d["wrong"] == "ვადი"] in ([], ["ვადაა"])  # never the contradicting pair
    assert prompt.learned_lessons(3) == rows[:3] and prompt.learned_lessons(0) == []


def test_a_long_reason_is_cut_on_a_word():
    _row("ა ბ", "გ დ", "teacher", "case", 1, "სიტყვა " * 40)
    reason = prompt.learned_lessons()[0]["reason"]
    assert len(reason) <= prompt.REASON_CHARS + 1 and reason.endswith("სიტყვა…")


def test_no_learned_rows_still_gives_the_rules():
    card = prompt.writer_card()
    assert prompt.MISTAKES_HEADER not in card and prompt.RULES_HEADER in card


def test_stable_and_bounded():
    for i in range(30):
        _learn(f"სიტყვა{i}", f"სიტყვაა{i}")
    a, b = prompt.writer_card(), prompt.writer_card()
    assert a == b
    assert len(a) <= 2500
    assert a.count("- ❌") <= 15
    small = prompt.writer_card(limit=3)
    assert small.count("- ❌") == 3
    rules_only = prompt.writer_card(limit=0)
    assert prompt.MISTAKES_HEADER not in rules_only
    tight = prompt.writer_card(max_chars=len(rules_only) + len(prompt.MISTAKES_HEADER) + 60)
    assert len(tight) <= len(rules_only) + len(prompt.MISTAKES_HEADER) + 60


def test_a_budget_smaller_than_the_rules_gives_nothing_not_a_cut_rule():
    assert prompt.writer_card(max_chars=100) == ""


def test_never_raises(monkeypatch):
    monkeypatch.setattr(prompt, "_memory", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert prompt.RULES_HEADER in prompt.writer_card()          # memory down: rules only
    monkeypatch.setattr(prompt, "SKILL", ROOT / "no-such-skill.md")
    monkeypatch.setattr(prompt, "learned_lessons", lambda limit=15: 1 / 0)
    assert prompt.writer_card() == ""
    assert prompt.writer_card(limit="x") == ""


def test_loads_standalone_by_file_path_like_veasy_does(tmp_path):
    spec = importlib.util.spec_from_file_location("kaeasy_prompt_standalone", ROOT / "prompt.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _learn("ვადი", "ვადა")
    card = mod.writer_card()
    assert mod.RULES_HEADER in card and "- ❌ ვადი → ✅ ვადა" in card


def test_cli_prints_the_card(tmp_path):
    env = {"KAEASY_DATA_DIR": str(tmp_path / "d"), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-I", str(ROOT / "prompt.py"), "--print"], capture_output=True,
                         text=True, env=env, check=True).stdout
    assert out.startswith(prompt.RULES_HEADER) and out.endswith("\n")
    n = subprocess.run([sys.executable, "-I", str(ROOT / "prompt.py")], capture_output=True, text=True,
                       env=env, check=False).stdout.strip()
    assert n.isdigit() and int(n) == len(out.rstrip("\n"))
