"""The writer card: what a model reads before it writes public Georgian.

One place, owned by KAeasy, so every project that writes Georgian gets the same card and a rule added to the skill
or a lesson learned reaches every writer with no copy of it anywhere else.

    card = writer_card()                      # '' on any error, never raises
    python prompt.py --print [--limit 15] [--max-chars 2500]     # for shell, JS or any non-Python consumer

The card is the ten rules of skills/georgian-writing/SKILL.md ("The ten rules broken most often"), then the
learned wrong -> right pairs of the shared mistakes memory. No model call, no network.

Which pairs: only rows a language job produced (LEARNED_AGENTS) and only 1-4 word pairs, the same filter veasy's
prompt has used since 2026-11. The memory also holds hundreds of editor-pass diffs (agent tt-shorts) that are context
edits ("შემდეგ -> შედეგად"); shown as advice they teach a writer to swap a correct word for an unrelated one.
memory.top() already drops those and the retired or rejected lessons.

The card is bounded: the rules always come first and whole, then pairs one line each while they fit in max_chars.
Order is stable (memory.top: count, then newest), so the same memory gives the same card, which keeps prompt caches warm.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEARNED_AGENTS = frozenset({"corpus-review", "human", "teacher"})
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


def learned_pairs(limit: int = 15) -> list[tuple[str, str]]:
    """(wrong, right) pairs worth showing a writer: language-job rows, 1-4 words, most frequent first."""
    try:
        rows = _memory().top(200) or []
    except Exception:
        return []
    out: list[tuple[str, str]] = []
    for r in rows:
        if len(out) >= limit:
            break
        r = r or {}
        wrong, right = str(r.get("wrong") or "").strip(), str(r.get("right") or "").strip()
        if str(r.get("agent") or "") in LEARNED_AGENTS and wrong and right and 1 <= len(wrong.split()) <= 4:
            out.append((wrong, right))
    return out


def writer_card(limit: int = 15, max_chars: int = 2500) -> str:
    """The card, or '' when there is nothing to show or anything goes wrong. Never raises."""
    try:
        limit = max(0, int(limit))
        max_chars = max(0, int(max_chars))
        rules = ten_rules()
        parts = [RULES_HEADER + "\n" + rules] if rules else []
        card = "\n\n".join(parts)
        lines: list[str] = []
        for wrong, right in learned_pairs(limit):
            line = f"- ❌ {wrong} → ✅ {right}"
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
    ap.add_argument("--limit", type=int, default=15, help="most learned pairs to show (default 15)")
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
