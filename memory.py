"""Shared mistakes memory: corrections that agents (or Edo) made, fed back to every writer.

A JSONL file, one correction per line. Agents add a line with ka_learn when a human or a review fixes their
Georgian; ka_mistakes returns the most frequent ones so a writer reads them before drafting.

Location: $KAEASY_DATA_DIR/mistakes.jsonl. Point every profile at the same directory to share learning across the
fleet (for example /root/.hermes/shared-knowledge/kaeasy). Without the variable it uses the fleet's shared
directory when the plugin is installed as <hermes>/shared-plugins/kaeasy and <hermes>/shared-knowledge/kaeasy
exists (the gateway does not pass a profile's .env to plugin code), then the Hermes per-plugin data dir, then
./data next to this file (tests, local use).

What another host learned is read too: the repo carries that host's memory in data/learned/ (scripts/learned_sync.py),
so a host that only pulls the repo shows its writers those lessons next to its own. Reading only; learn() always
writes to the local file.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

CATEGORIES = ("case", "verb", "agreement", "postposition", "word_order", "calque", "lexical",
              "names", "numbers", "punctuation", "style", "speech", "other")

_lock = threading.Lock()
_SECRETISH = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d\s-]{8,}\d|(?:sk|gho|ghp|xox)[-_][A-Za-z0-9_-]{8,}")


def data_dir() -> Path:
    env = os.environ.get("KAEASY_DATA_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent  # symlinks resolved: <hermes>/shared-plugins/kaeasy
    shared = here.parent.parent / "shared-knowledge" / "kaeasy"
    if here.parent.name == "shared-plugins" and shared.is_dir():
        return shared
    try:
        from plugins.plugin_storage import plugin_data_dir  # Hermes host API

        return Path(plugin_data_dir("kaeasy"))
    except Exception:
        return Path(__file__).resolve().parent / "data"


def _path() -> Path:
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "mistakes.jsonl"


def _clean(s: str, limit: int) -> str:
    s = unicodedata.normalize("NFC", (s or "").strip())
    s = _SECRETISH.sub("[masked]", s)
    return s[:limit]


def learn(wrong: str, right: str, reason: str = "", category: str = "other", agent: str = "") -> dict:
    wrong, right = _clean(wrong, 300), _clean(right, 300)
    if not wrong or not right or wrong == right:
        raise ValueError("wrong and right must be non-empty and different")
    if category not in CATEGORIES:
        category = "other"
    row = {"ts": int(time.time()), "wrong": wrong, "right": right, "reason": _clean(reason, 200),
           "category": category, "agent": _clean(agent, 40)}
    with _lock, _path().open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _shipped(name: str) -> Path | None:
    """A file of the snapshot in data/learned/, or None. The switch is the one the linter uses for its table."""
    if os.environ.get("KAEASY_SHIPPED_LEARNED", "1") == "0":
        return None
    p = Path(__file__).resolve().parent / "data" / "learned" / name
    return p if p.is_file() else None


def _json_lines(p: Path | None) -> list[dict]:
    if p is None or not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _key(row: dict) -> tuple:
    return row.get("ts"), row.get("wrong"), row.get("right"), row.get("agent")


def _rows(shipped: bool = False) -> list[dict]:
    """Every remembered row, in file order, each stamped with its position as `_seq`.

    `_seq` is what breaks a tie when two learns land in the same whole second, which is common: the file
    is append-only, so a later line is a later correction.

    With `shipped`, the snapshot's rows come first and the local ones after them. On the host that learns the
    snapshot is a copy of the local file, so a row that is already there is not counted a second time.
    """
    local = _json_lines(_path())
    rows = local
    if shipped and (extra := _json_lines(_shipped("mistakes.jsonl"))):
        have = {_key(r) for r in local}
        rows = [r for r in extra if _key(r) not in have] + local
    for seq, row in enumerate(rows):
        row["_seq"] = seq
    return rows


_EDGE = re.compile(r"^[\W_]+|[\W_]+$")


def normalise(word: str) -> str:
    """NFC, casefold (Mtavruli becomes Mkhedruli), inner whitespace collapsed, edge punctuation stripped. The
    lessons log derives its ids from this form."""
    s = unicodedata.normalize("NFC", word or "").casefold()
    return _EDGE.sub("", " ".join(s.split()))


def tombstoned_words() -> set[str]:
    """Normalised wrong words whose lesson is retired or rejected in $KAEASY_DATA_DIR/lessons.jsonl or in the
    snapshot (read first: the local log is the later word, and on the learning host it repeats the snapshot).

    A plain scan, so it also works when this file is loaded on its own (veasy loads it by path): a lesson is dead
    after a retire or reject event and alive again after a reopen. lessons.py only writes those events where the
    state machine allows them, so this agrees with lessons.fold() (a test keeps the two equal)."""
    words: dict[str, str] = {}
    dead: dict[str, bool] = {}
    for ev in _json_lines(_shipped("lessons.jsonl")) + _json_lines(data_dir() / "lessons.jsonl"):
        if not ev.get("id"):
            continue
        lid, kind = ev["id"], ev.get("ev")
        if kind == "propose" and lid not in words and ev.get("wrong"):
            words[lid] = normalise(ev["wrong"])
        elif kind in ("retire", "reject") and lid in words:
            dead[lid] = True
        elif kind == "reopen" and lid in words:
            dead[lid] = False
    return {words[lid] for lid, d in dead.items() if d}


# Agents whose rows are context edits, not language lessons. tt-shorts records the diff of an editor pass
# ("შემდეგ -> შედეგად", "ითვალისწინებს -> ითვალისწინებენ"), which are rewrites of correct words and cannot
# be shown to a writer as "this is wrong". veasy already filters them out of its own prompt for that reason;
# ka_mistakes must not hand them to every other agent either (442 such rows on 2026-11-19 against 4 real ones).
CONTEXT_EDIT_AGENTS = ("tt-shorts",)


def top(limit: int = 20, category: str | None = None, agents: tuple[str, ...] | None = None,
        exclude_agents: tuple[str, ...] | None = None) -> list[dict]:
    """Most frequent (wrong → right) pairs, newest first among equals. A pair whose wrong word is a retired or
    rejected lesson is left out, so a tombstoned lesson stops reaching writers' prompts too.

    `agents` keeps only those sources, and an explicit allowlist wins over the default exclusion. When neither is
    given, the context-edit lanes are dropped: a lane that records whole-sentence rewrites must never masquerade
    as a language rule.
    """
    if agents is not None:
        exclude = tuple(exclude_agents or ())
    elif exclude_agents is not None:
        exclude = tuple(exclude_agents)
    else:
        exclude = CONTEXT_EDIT_AGENTS
    try:
        dead = tombstoned_words()
    except Exception:  # a broken lessons log must not take the prompt memory down with it
        dead = set()
    groups: dict[tuple[str, str], dict] = {}
    for r in _rows(shipped=True):
        if category and r.get("category") != category:
            continue
        who = str(r.get("agent") or "")
        if agents is not None and who not in agents:
            continue
        if exclude and who in exclude:
            continue
        if dead and normalise(r.get("wrong", "")) in dead:
            continue
        key = (r["wrong"].casefold(), r["right"].casefold())
        g = groups.setdefault(key, {**r, "count": 0})
        g["count"] += 1
        if r["ts"] >= g["ts"]:
            g.update({k: r[k] for k in ("ts", "reason", "category") if k in r})
    ranked = sorted(groups.values(), key=lambda g: (-g["count"], -g["ts"]))
    # One wrong form, one correction. A form can be learned twice with different right values, and then
    # the prompt showed a writer two contradictory fixes for the same word ("ახლოვებს -> აახლოებს" next
    # to "ახლოვებს -> უახლოებს", found 2026-11-20). That is worse than either alone: it teaches the
    # reader that the rule is negotiable. The newest correction wins, because a later learn() is how a
    # lane supersedes an earlier one, and the losing form never reaches a prompt.
    by_wrong: dict[str, dict] = {}
    for g in ranked:
        key = g["wrong"].casefold()
        seen = by_wrong.get(key)
        # `ts` is whole seconds, so two learns in the same second tie and `ranked` cannot break it (it
        # sorts by count first). `seq` is where the row sits in the file, which is the real "learned
        # later", so it decides a tie and nothing else.
        if seen is None:
            by_wrong[key] = dict(g)
        elif (g["ts"], g.get("_seq", 0)) > (seen["ts"], seen.get("_seq", 0)):
            g = dict(g)
            g["count"] += seen["count"]
            by_wrong[key] = g
        else:
            seen["count"] += g["count"]  # the firings still happened; only the correction is stale
    ranked = sorted(by_wrong.values(), key=lambda g: (-g["count"], -g["ts"]))
    for g in ranked:
        g.pop("_seq", None)
    return ranked[: max(1, min(limit, 100))]


def as_markdown(rows: list[dict]) -> str:
    if not rows:
        return "ჯერ შეცდომები არ დაგროვილა."
    lines = []
    for r in rows:
        why = f": {r['reason']}" if r.get("reason") else ""
        lines.append(f"- ❌ {r['wrong']} → ✅ {r['right']} ({r['category']}, ×{r['count']}){why}")
    return "\n".join(lines)
