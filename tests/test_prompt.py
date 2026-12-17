"""The writer card: ten rules + learned pairs, bounded, stable, never raises, usable as a script."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from kaeasy import memory, prompt

ROOT = Path(prompt.__file__).resolve().parent


def _learn(wrong, right, agent="corpus-review", n=1):
    for _ in range(n):
        memory.learn(wrong, right, reason="r", category="lexical", agent=agent)


def test_card_has_the_ten_rules_first():
    card = prompt.writer_card()
    assert card.startswith(prompt.RULES_HEADER)
    assert "Aorist transitive verb" in card and "10. Keep the source's certainty" in card


def test_learned_pairs_follow_the_rules_and_use_the_veasy_filters():
    _learn("დადასტურა", "დაადასტურა", n=3)
    _learn("ვადი", "ვადა", agent="human")
    _learn("შემდეგ", "შედეგად", agent="tt-shorts", n=9)           # context edit lane: never advice
    _learn("ერთი ორი სამი ოთხი ხუთი", "x", agent="corpus-review")   # five words: not a fixed phrase
    card = prompt.writer_card()
    assert card.index(prompt.MISTAKES_HEADER) > card.index(prompt.RULES_HEADER)
    assert "- ❌ დადასტურა → ✅ დაადასტურა" in card and "- ❌ ვადი → ✅ ვადა" in card
    assert card.index("დადასტურა") < card.index("ვადი")            # most frequent first
    assert "შედეგად" not in card and "ხუთი" not in card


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
    monkeypatch.setattr(prompt, "learned_pairs", lambda limit=15: 1 / 0)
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
