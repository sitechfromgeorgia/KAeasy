"""The writer card: what a model reads before it writes public Georgian.

One place, owned by KAeasy, so every project that writes Georgian gets the same card and a rule added to the skill
or a lesson learned reaches every writer with no copy of it anywhere else.

    card = writer_card()                      # '' on any error, never raises
    python prompt.py --print [--limit 15] [--max-chars 2500]     # for shell, JS or any non-Python consumer

The card is the ten rules of skills/georgian-writing/SKILL.md ("The ten rules broken most often"), then the
learned wrong -> right pairs of the shared mistakes memory. No model call, no network.

Which pairs: only rows a language job produced (LEARNED_AGENTS). The memory also holds hundreds of editor-pass diffs
(agent tt-shorts) that are context edits ("შემდეგ -> შედეგად"); shown as advice they teach a writer to swap a correct
word for an unrelated one. memory.top() already drops those and the retired or rejected lessons.

Order (2026-12-20): explained lessons first, then frequent pairs. The owner's goal for KAeasy is that a mistake
corrected today does not come back tomorrow. Ordered by frequency alone the card was fifteen one-word source typos
(„პოლციიის -> პოლიციის“: all 428 trusted rows were the corpus review's lexical findings), so a grammar correction
learned once, like the owner's „თანხა თაღლითურად დაეფარა -> თანხას თაღლითურად დაეუფლა“, could never reach a writer.
Now a correction by a person or a teacher (TEACHING_AGENTS, any category), or a grammar finding of any trusted lane
(GRAMMAR_KINDS), leads: 1-5 words, newest first, at most LESSON_SLOTS, each with its one-line reason. The frequent
1-4 word pairs fill the rest as before (memory.top: count, then newest). Each pool is grouped among its own lanes,
so a pair an untrusted agent happened to record first cannot hide a later teacher's correction of it.

The card is bounded: the rules always come first and whole, then one line per row while they fit in max_chars.
Order is stable for the same memory, so the same memory gives the same card, which keeps prompt caches warm.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEARNED_AGENTS = frozenset({"corpus-review", "human", "teacher"})
TEACHING_AGENTS = frozenset({"human", "teacher"})  # explained corrections: a person, or a reviewing teacher model
GRAMMAR_KINDS = frozenset({"case", "verb", "agreement", "postposition", "word_order", "calque"})
LESSON_SLOTS = 8         # explained lessons that may lead the card
LESSON_MAX_WORDS = 5     # a grammar lesson needs its governing word, so one more than a plain pair
PAIR_MAX_WORDS = 4
REASON_CHARS = 90
SKILL = HERE / "skills" / "georgian-writing" / "SKILL.md"

RULES_HEADER = "Georgian: the ten rules broken most often (kaeasy):"
MISTAKES_HEADER = "Georgian mistakes other SiTech agents made before (avoid them):"
_RULES = re.compile(r"^## The ten rules broken most often\s*\n(.*?)(?=^## |\Z)", re.DOTALL | re.MULTILINE)


def _memory():
    """memory.py next to this file: as the package's module when imported as one, else loaded by path."""
    if __package__:
        try:
            from . import memory  # type: ignore

            return memory
        except ImportError:
            pass  # loaded by path: fall through to the file next to this one
    spec = importlib.util.spec_from_file_location("kaeasy_prompt_memory", HERE / "memory.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ten_rules() -> str:
    """The 'ten rules broken most often' section of the georgian-writing skill, or ''."""
    try:
        m = _RULES.search(SKILL.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return m.group(1).strip() if m else ""


def _short(text: object, n: int = REASON_CHARS) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (cut or t[:n]) + "…"


def _words(text: str) -> int:
    return len(text.split())


def learned_lessons(limit: int = 15) -> list[dict]:
    """The card's learned rows in order, each {"wrong", "right", "reason", "lesson"}: explained lessons first (newest
    first, at most LESSON_SLOTS, 1-LESSON_MAX_WORDS words, with their reason), then frequent pairs (1-PAIR_MAX_WORDS
    words, memory.top order, no reason). One row per wrong form: a lesson's correction wins over a pair's."""
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        return []
    if not limit:
        return []
    try:
        mem = _memory()
        trusted = tuple(sorted(LEARNED_AGENTS))
        pools = [mem.top(100, agents=tuple(sorted(TEACHING_AGENTS))) or []]
        pools += [mem.top(100, category=kind, agents=trusted) or [] for kind in sorted(GRAMMAR_KINDS)]
        frequent = mem.top(200, agents=trusted) or []
    except Exception:
        return []
    seen: set[str] = set()
    lessons: list[dict] = []
    for pool in pools:
        for r in pool:
            r = r or {}
            wrong, right = str(r.get("wrong") or "").strip(), str(r.get("right") or "").strip()
            if not wrong or not right or not 1 <= _words(wrong) <= LESSON_MAX_WORDS:
                continue
            if wrong.casefold() in seen:
                continue
            seen.add(wrong.casefold())
            lessons.append({"wrong": wrong, "right": right, "reason": _short(r.get("reason")), "lesson": True,
                            "ts": int(r.get("ts") or 0)})
    lessons.sort(key=lambda d: -d["ts"])  # newest first; the sort is stable, so ties keep memory.top's order
    out = [{k: d[k] for k in ("wrong", "right", "reason", "lesson")} for d in lessons[: min(LESSON_SLOTS, limit)]]
    for r in frequent:
        if len(out) >= limit:
            break
        r = r or {}
        wrong, right = str(r.get("wrong") or "").strip(), str(r.get("right") or "").strip()
        if not wrong or not right or not 1 <= _words(wrong) <= PAIR_MAX_WORDS or wrong.casefold() in seen:
            continue
        if str(r.get("agent") or "") not in LEARNED_AGENTS:
            continue
        seen.add(wrong.casefold())
        out.append({"wrong": wrong, "right": right, "reason": "", "lesson": False})
    return out


def learned_pairs(limit: int = 15) -> list[tuple[str, str]]:
    """(wrong, right) in card order (learned_lessons without the reasons); kept for callers of the old API."""
    return [(d["wrong"], d["right"]) for d in learned_lessons(limit)]


def writer_card(limit: int = 15, max_chars: int = 2500) -> str:
    """The card, or '' when there is nothing to show or anything goes wrong. Never raises."""
    try:
        limit = max(0, int(limit))
        max_chars = max(0, int(max_chars))
        rules = ten_rules()
        parts = [RULES_HEADER + "\n" + rules] if rules else []
        card = "\n\n".join(parts)
        lines: list[str] = []
        for row in learned_lessons(limit):
            line = f"- ❌ {row['wrong']} → ✅ {row['right']}" + (f" ({row['reason']})" if row.get("reason") else "")
            candidate = "\n\n".join(parts + [MISTAKES_HEADER + "\n" + "\n".join(lines + [line])])
            if len(candidate) > max_chars:
                break
            lines.append(line)
        if lines:
            card = "\n\n".join(parts + [MISTAKES_HEADER + "\n" + "\n".join(lines)])
        return card if len(card) <= max_chars else ""  # rules alone over budget: no card beats a cut rule
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Print the KAeasy writer card (ten rules + learned mistakes).")
    ap.add_argument("--print", dest="show", action="store_true", help="print the card to stdout")
    ap.add_argument("--limit", type=int, default=15, help="most learned rows to show (default 15)")
    ap.add_argument("--max-chars", type=int, default=2500, help="card size cap (default 2500)")
    args = ap.parse_args(argv)
    card = writer_card(args.limit, args.max_chars)
    if args.show:
        sys.stdout.write(card + ("\n" if card else ""))
    else:
        sys.stdout.write(f"{len(card)}\n")
    return 0 if card else 1


if __name__ == "__main__":
    raise SystemExit(main())
