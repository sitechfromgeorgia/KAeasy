"""Gate and review statistics: one small SQLite file that a weekly Georgian summary reads.

Two kinds of numbers, both counted per Tbilisi day:

    gate_daily    per channel (telegram, facebook, site_summary, site_thread, ...): how many texts the gate
                  checked, how many `ka_fix` changed, how many were held, how many were held because KAeasy
                  itself could not run (`errors`)
    review_daily  per lane (hourly, daily, reverify): what the model reader looked at and what came of it

Nothing here may break the thing it counts: every writer swallows its own errors and returns False. A gate
that fails closed must not fail because its counter could not be written. No network, no model calls.

The file lives in the learned-data directory (`$KAEASY_STATS_PATH` overrides it). It is not mirrored to git as
a database; `export_daily()` writes the last days as `stats_daily.json`, which is.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:  # as part of the kaeasy package
    from .memory import data_dir
except ImportError:  # loaded standalone by file path (scripts/learned_sync.py does this)
    try:
        from kaeasy.memory import data_dir  # type: ignore
    except ImportError:
        def data_dir() -> Path:  # type: ignore[misc]
            return Path(os.environ.get("KAEASY_DATA_DIR") or ".")

TBILISI = timezone(timedelta(hours=4))
OUTCOMES = ("pass", "fixed", "held", "error")

# The top-level script decides the channel when the caller does not say. This is deliberate: the existing
# gates (tg_news, fb_news, summary_extractive, the video lanes) already call the one shared guard, and
# naming the channel there would mean editing every caller. An unknown script is counted under its own name.
CHANNEL_BY_SCRIPT = {
    "tg_news": "telegram",
    "fb_news": "facebook",
    "summary_extractive": "site_summary",
    "story_threads": "site_thread",
    "story_topic_build": "site_topic",
    "story_topics_run": "site_topic",
    "publish_piece": "site_analysis",
    "facebook_top": "facebook_video",
    "telegram_top": "telegram_video",
    "tg_channel": "telegram_analysis",
    "gen_tt_brief": "site_brief",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gate_daily (
  day TEXT NOT NULL, channel TEXT NOT NULL,
  checked INTEGER NOT NULL DEFAULT 0, fixed INTEGER NOT NULL DEFAULT 0,
  held INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, channel));
CREATE TABLE IF NOT EXISTS gate_reasons (
  day TEXT NOT NULL, channel TEXT NOT NULL, reason TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, channel, reason));
CREATE TABLE IF NOT EXISTS review_daily (
  day TEXT NOT NULL, lane TEXT NOT NULL,
  runs INTEGER NOT NULL DEFAULT 0, failed_runs INTEGER NOT NULL DEFAULT 0,
  records INTEGER NOT NULL DEFAULT 0, chars INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0,
  proposed INTEGER NOT NULL DEFAULT 0, accepted INTEGER NOT NULL DEFAULT 0, refused INTEGER NOT NULL DEFAULT 0,
  demoted INTEGER NOT NULL DEFAULT 0, retired INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, lane));
"""
_REVIEW_FIELDS = ("runs", "failed_runs", "records", "chars", "calls", "proposed", "accepted", "refused",
                  "demoted", "retired", "confirmed")


def path() -> Path:
    env = os.environ.get("KAEASY_STATS_PATH")
    return Path(env) if env else data_dir() / "stats.sqlite"


def today() -> str:
    return datetime.now(TBILISI).strftime("%Y-%m-%d")


def _connect() -> sqlite3.Connection:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=15)
    con.executescript(_SCHEMA)
    return con


def channel_from_argv(argv0: str | None = None) -> str:
    """The gate's channel for the running script, e.g. /root/sitech/scripts/tg_news.py -> telegram."""
    name = Path(argv0 if argv0 is not None else (sys.argv[0] if sys.argv else "")).stem
    if name == "__main__" or not name:
        name = "unknown"
    return CHANNEL_BY_SCRIPT.get(name, name)


def _suppressed() -> bool:
    """A test run that did not name its own stats file must not write into the live one."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) and not os.environ.get("KAEASY_STATS_PATH")


def record_gate(outcome: str, channel: str | None = None, reasons: list[str] | None = None,
                day: str | None = None) -> bool:
    """Count one gate decision. outcome: pass | fixed (ka_fix changed it, then it passed) | held | error
    (KAeasy could not run: also held). `reasons` are short check names, counted per channel and day."""
    if outcome not in OUTCOMES or _suppressed():
        return False
    ch = channel or channel_from_argv()
    d = day or today()
    try:
        with _connect() as con:
            con.execute("INSERT OR IGNORE INTO gate_daily(day, channel) VALUES (?, ?)", (d, ch))
            con.execute("UPDATE gate_daily SET checked = checked + 1, fixed = fixed + ?, held = held + ?, "
                        "errors = errors + ? WHERE day = ? AND channel = ?",
                        (outcome == "fixed", outcome in ("held", "error"), outcome == "error", d, ch))
            for r in (reasons or [])[:6]:
                reason = str(r).split(":", 1)[0].strip()[:60] or "unknown"
                con.execute("INSERT OR IGNORE INTO gate_reasons(day, channel, reason) VALUES (?, ?, ?)",
                            (d, ch, reason))
                con.execute("UPDATE gate_reasons SET n = n + 1 WHERE day = ? AND channel = ? AND reason = ?",
                            (d, ch, reason))
        return True
    except Exception:
        return False


def record_review(lane: str, day: str | None = None, **counts: int) -> bool:
    """Add to a review lane's counters for the day. Unknown fields are ignored; `runs` defaults to 1."""
    if _suppressed():
        return False
    d = day or today()
    vals = {k: int(counts.get(k) or 0) for k in _REVIEW_FIELDS}
    if "runs" not in counts:
        vals["runs"] = 1
    try:
        with _connect() as con:
            con.execute("INSERT OR IGNORE INTO review_daily(day, lane) VALUES (?, ?)", (d, lane))
            sets = ", ".join(f"{k} = {k} + ?" for k in _REVIEW_FIELDS)
            con.execute(f"UPDATE review_daily SET {sets} WHERE day = ? AND lane = ?",
                        [vals[k] for k in _REVIEW_FIELDS] + [d, lane])
        return True
    except Exception:
        return False


def _rows(con: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    cur = con.execute(sql, args)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def days_back(n: int, end: str | None = None) -> list[str]:
    last = datetime.strptime(end, "%Y-%m-%d") if end else datetime.now(TBILISI).replace(tzinfo=None)
    return [(last - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n - 1, -1, -1)]


def _firings(window: list[str]) -> tuple[int, int]:
    """Learned forms that fired on our own texts on the given Tbilisi days: (firings, distinct lessons).

    `firings/<YYYY-MM>.jsonl` is written by the gate when a learned lesson matches a text we were about to
    publish, so a falling count is the evidence that a lesson stopped coming back."""
    days, n, ids = set(window), 0, set()
    for month in sorted({d[:7] for d in window}):
        try:
            fh = (data_dir() / "firings" / f"{month}.jsonl").open(encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    j = json.loads(line)
                    ts = str(j.get("ts") or "")
                    day = datetime.fromisoformat(ts).astimezone(TBILISI).strftime("%Y-%m-%d")
                except (ValueError, AttributeError, TypeError):
                    continue
                if day in days:
                    n += 1
                    ids.add(j.get("id"))
    return n, len(ids)


def summary(days: int = 7, end: str | None = None) -> dict:
    """Totals over the last `days` days (ending `end`, default today), per channel and per lane."""
    window = days_back(days, end)
    out: dict = {"from": window[0], "to": window[-1], "channels": {}, "lanes": {}, "top_reasons": {}}
    try:
        before = (datetime.strptime(window[0], "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        n, forms = _firings(window)
        prev, _ = _firings(days_back(days, before))
        out["repeats"] = {"firings": n, "forms": forms, "prev_firings": prev}
    except Exception as e:  # statistics never raise
        out["repeats"] = {"firings": 0, "forms": 0, "prev_firings": 0, "error": f"{type(e).__name__}"}
    try:
        with _connect() as con:
            q = ",".join("?" * len(window))
            for r in _rows(con, f"SELECT channel, SUM(checked) checked, SUM(fixed) fixed, SUM(held) held, "
                                f"SUM(errors) errors FROM gate_daily WHERE day IN ({q}) GROUP BY channel", tuple(window)):
                name = r.pop("channel")
                out["channels"][name] = {k: int(v or 0) for k, v in r.items()}
            sums = ", ".join(f"SUM({k}) {k}" for k in _REVIEW_FIELDS)
            for r in _rows(con, f"SELECT lane, {sums} FROM review_daily WHERE day IN ({q}) GROUP BY lane", tuple(window)):
                name = r.pop("lane")
                out["lanes"][name] = {k: int(v or 0) for k, v in r.items()}
            for r in _rows(con, f"SELECT channel, reason, SUM(n) n FROM gate_reasons WHERE day IN ({q}) "
                                f"GROUP BY channel, reason ORDER BY n DESC", tuple(window)):
                out["top_reasons"].setdefault(r["channel"], []).append([r["reason"], int(r["n"])])
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    for ch in out["top_reasons"]:
        out["top_reasons"][ch] = out["top_reasons"][ch][:3]
    return out


def weekly_text_ka(days: int = 7, end: str | None = None) -> str:
    """The weekly summary in Georgian, plain text, no dashes. The caller sends it; this only writes it."""
    s = summary(days, end)
    lines = [f"KAeasy კვირის შეჯამება: {s['from']}-დან {s['to']}-მდე"]
    ch = s["channels"]
    if ch:
        lines.append("გამოსაქვეყნებელი ტექსტების შემოწმება არხების მიხედვით:")
        for name in sorted(ch):
            c = ch[name]
            line = f"{name}: შემოწმდა {c['checked']}, ავტომატურად გასწორდა {c['fixed']}, დაიჭირა {c['held']}"
            if c["errors"]:
                line += f" (აქედან KAeasy-ს გაშვების შეცდომა: {c['errors']})"
            top = s["top_reasons"].get(name)
            if top:
                line += ". მიზეზები: " + ", ".join(f"{r} ({n})" for r, n in top)
            lines.append(line)
    else:
        lines.append("ამ პერიოდში არც ერთი ტექსტი არ შემოწმებულა.")
    r = s.get("repeats") or {}
    if r.get("firings"):
        lines.append(f"ნასწავლი შეცდომა ჩვენს ტექსტებში {r['firings']}-ჯერ განმეორდა ({r['forms']} ფორმა). "
                     f"წინა {days} დღეში: {r.get('prev_firings', 0)}.")
    else:
        lines.append(f"ნასწავლი შეცდომა ჩვენს ტექსტებში არ განმეორებულა. წინა {days} დღეში: {r.get('prev_firings', 0)}.")
    ln = s["lanes"]
    for lane, label in (("hourly", "საათობრივი წაკითხვა"), ("daily", "დღიური წაკითხვა"), ("reverify", "ძველი წესების გადამოწმება")):
        if lane in ln:
            c = ln[lane]
            line = (f"{label}: {c['runs']} გაშვება ({c['failed_runs']} ჩავარდა), ნაკითხია {c['records']} ტექსტი, "
                    f"agy-ს გამოძახება {c['calls']}, შემოთავაზებულია {c['proposed']}, მიღებულია {c['accepted']}, "
                    f"უარყოფილია {c['refused']}")
            if lane == "reverify":
                line = (f"{label}: {c['runs']} გაშვება, დადასტურდა {c['confirmed']}, გაფრთხილებამდე ჩამოვიდა "
                        f"{c['demoted']}, წაიშალა {c['retired']}")
            lines.append(line)
    return "\n".join(lines)


def export_daily(dest: str | os.PathLike, days: int = 60) -> bool:
    """Write the last `days` days as JSON ({"days": {day: {"gates": {...}, "review": {...}}}}), atomically."""
    window = days_back(days)
    out: dict = {"updated": datetime.now(TBILISI).isoformat(timespec="seconds"), "days": {}}
    try:
        with _connect() as con:
            q = ",".join("?" * len(window))
            for r in _rows(con, f"SELECT * FROM gate_daily WHERE day IN ({q})", tuple(window)):
                day, ch = r.pop("day"), r.pop("channel")
                out["days"].setdefault(day, {"gates": {}, "review": {}})["gates"][ch] = r
            for r in _rows(con, f"SELECT * FROM review_daily WHERE day IN ({q})", tuple(window)):
                day, lane = r.pop("day"), r.pop("lane")
                out["days"].setdefault(day, {"gates": {}, "review": {}})["review"][lane] = r
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, dest)
        return True
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="KAeasy gate and review statistics")
    ap.add_argument("what", choices=("weekly", "json", "export"))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--end", default=None)
    ap.add_argument("--dest", default=None)
    a = ap.parse_args(argv)
    if a.what == "weekly":
        print(weekly_text_ka(a.days, a.end))
    elif a.what == "json":
        print(json.dumps(summary(a.days, a.end), ensure_ascii=False, indent=1))
    else:
        if not a.dest:
            print("export needs --dest", file=sys.stderr)
            return 2
        return 0 if export_daily(a.dest, a.days) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
