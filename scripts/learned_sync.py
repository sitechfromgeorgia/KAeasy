#!/usr/bin/env python3
"""Mirror what KAeasy has learned into this repo, commit it, and push it to GitHub.

The live learned data lives next to the plugin (`$KAEASY_DATA_DIR`, usually `<hermes>/shared-knowledge/kaeasy`)
because every consumer reads it from there and it changes all day. This script keeps a versioned copy in
`data/learned/`:

    lessons.jsonl        the append-only event log of every learned word (the source of truth)
    learned_forms.json   the compiled table the linter reads
    mistakes.jsonl       the shared mistakes memory
    reverify.jsonl       the re-verification log
    stats_daily.json     per-day gate and review counters (the SQLite file stays local)

NOT mirrored, on purpose: `quarantine.jsonl` (texts that were held and never published) and `firings/` (snippets).
The repo is public, so a file that matches a secret or an email pattern is never copied.

When the mirror changed, the script commits only its own paths and, with `--push`, pushes the current branch over
HTTPS. One release per Tbilisi day: the day's first data change bumps the patch version (`plugin.yaml`,
`pyproject.toml`) and adds a line to `CHANGELOG.md`; later changes that day keep the version and refresh that line. The token comes
from `$GITHUB_TOKEN` (or the profile `.env` named by `$KAEASY_ENV_FILE`) and travels in git's environment config,
never on a command line and never printed. Pushing `main` needs `--allow-main`. Exit 0 = nothing to do or done,
1 = a step failed (the commit, if any, is kept and the next run pushes it), 2 = bad usage.

    python scripts/learned_sync.py --dry-run
    python scripts/learned_sync.py --push
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TBILISI = timezone(timedelta(hours=4))
MIRROR = ("lessons.jsonl", "learned_forms.json", "mistakes.jsonl", "reverify.jsonl")
SECRETISH = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?:sk|gho|ghp|github_pat|xox)[-_][A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}")
AUTHOR = ("KAeasy learner", "kaeasy-learner@users.noreply.github.com")
DEFAULT_ENV_FILE = "/root/.hermes/profiles/tbilisi/.env"


def say(msg: str) -> None:
    print(msg, flush=True)


def git(repo: Path, *args: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    full = {**os.environ, **(env or {})}
    r = subprocess.run(["git", "-C", str(repo), "-c", f"user.name={AUTHOR[0]}", "-c", f"user.email={AUTHOR[1]}",
                        *args], capture_output=True, text=True, env=full, timeout=180, check=False)
    if check and r.returncode != 0:
        # git's own error text can carry the remote URL; it never carries the header, which is in the env
        raise RuntimeError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def data_dir() -> Path:
    env = os.environ.get("KAEASY_DATA_DIR")
    if env:
        return Path(env)
    sys.path.insert(0, str(REPO.parent))
    from kaeasy.memory import data_dir as dd  # type: ignore
    return dd()


def token() -> str | None:
    t = os.environ.get("GITHUB_TOKEN")
    if t:
        return t.strip()
    p = Path(os.environ.get("KAEASY_ENV_FILE") or DEFAULT_ENV_FILE)
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            line = line.removeprefix("export ")
            if line.startswith("GITHUB_TOKEN="):
                return line.split("=", 1)[1].strip().strip("'\"") or None
    except OSError:
        pass
    return None


def push_env(tok: str) -> dict:
    """git reads this config from the environment: the credential is never an argument and never a file."""
    basic = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "http.extraHeader", "GIT_CONFIG_VALUE_1": f"Authorization: Basic {basic}",
            "GIT_TERMINAL_PROMPT": "0"}


def mirror(src: Path, dest: Path, dry: bool) -> tuple[list[str], list[str]]:
    """Copy the mirrored files whose bytes differ. Returns (changed names, refused names)."""
    changed, refused = [], []
    for name in MIRROR:
        f = src / name
        if not f.exists():
            continue
        data = f.read_bytes()
        if SECRETISH.search(data.decode("utf-8", "replace")):
            refused.append(name)
            continue
        target = dest / name
        if target.exists() and target.read_bytes() == data:
            continue
        changed.append(name)
        if not dry:
            dest.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{name}.tmp")
            shutil.copyfile(f, tmp)
            os.replace(tmp, target)
    return changed, refused


def export_stats(dest: Path, dry: bool) -> bool:
    """stats_daily.json from the SQLite file; True when its content (apart from the stamp) changed."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("kaeasy_stats", REPO / "stats.py")
        mod = ilu.module_from_spec(spec)
        sys.modules.setdefault("kaeasy_stats", mod)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception as e:
        say(f"stats: not exported ({type(e).__name__}: {str(e)[:100]})")
        return False
    target = dest / "stats_daily.json"
    tmp = Path(tempfile.mkdtemp(prefix="ka_stats_")) / "stats_daily.json"
    if not mod.export_daily(tmp):
        return False
    try:
        new = json.loads(tmp.read_text(encoding="utf-8"))
        old = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
        same = new.get("days") == old.get("days")
        if not same and not dry:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tmp, target)
        return not same
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


YML_VERSION = r"^(version:\s*)(\d+\.\d+\.\d+)"
PYP_VERSION = r'^(version\s*=\s*")(\d+\.\d+\.\d+)'


def cur_version(text: str, pattern: str) -> str:
    m = re.search(pattern, text, re.MULTILINE)
    if not m:
        raise RuntimeError(f"no version in {pattern!r}")
    return m.group(2)


def bump_patch(text: str, pattern: str) -> tuple[str, str]:
    m = re.search(pattern, text, re.MULTILINE)
    if not m:
        raise RuntimeError(f"no version in {pattern!r}")
    a, b, c = (int(x) for x in m.group(2).split("."))
    new = f"{a}.{b}.{c + 1}"
    return text[:m.start(2)] + new + text[m.end(2):], new


def counts(dest: Path) -> dict:
    out = {"events": 0, "mistakes": 0, "enforced": 0, "warn": 0}
    try:
        out["events"] = sum(1 for _ in (dest / "lessons.jsonl").open(encoding="utf-8"))
        out["mistakes"] = sum(1 for _ in (dest / "mistakes.jsonl").open(encoding="utf-8"))
        t = json.loads((dest / "learned_forms.json").read_text(encoding="utf-8"))
        out["enforced"], out["warn"] = len(t.get("error") or {}), len(t.get("warn") or {})
    except (OSError, ValueError):
        pass
    return out


def remote_commit_url(repo: Path, sha: str) -> str | None:
    r = git(repo, "remote", "get-url", "origin", check=False)
    m = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", r.stdout.strip())
    return f"https://github.com/{m.group(1)}/commit/{sha}" if m else None


def ahead_of_remote(repo: Path, branch: str) -> bool:
    r = git(repo, "rev-list", "--count", f"origin/{branch}..HEAD", check=False)
    if r.returncode != 0:  # the branch is not on the remote yet
        return True
    return int((r.stdout or "0").strip() or 0) > 0


def push(repo: Path, branch: str, allow_main: bool) -> tuple[bool, str]:
    if branch in ("main", "master") and not allow_main:
        return False, f"refusing to push {branch} without --allow-main"
    tok = token()
    if not tok:
        return False, "no GITHUB_TOKEN"
    env = push_env(tok)
    r = git(repo, "push", "origin", f"HEAD:refs/heads/{branch}", env=env, check=False)
    if r.returncode != 0 and re.search(r"non-fast-forward|rejected|fetch first", r.stderr or ""):
        f = git(repo, "fetch", "origin", branch, env=env, check=False)
        if f.returncode == 0:
            rb = git(repo, "rebase", f"origin/{branch}", check=False)
            if rb.returncode != 0:
                git(repo, "rebase", "--abort", check=False)
                return False, "the remote moved and the rebase conflicted; nothing was forced"
            r = git(repo, "push", "origin", f"HEAD:refs/heads/{branch}", env=env, check=False)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip().replace(tok, "***")
        return False, f"push failed: {msg[:200]}"
    return True, "pushed"


def run(repo: Path, src: Path, do_push: bool, allow_main: bool, dry: bool, branch: str | None = None) -> int:
    dest = repo / "data" / "learned"
    lock = None
    if not dry:
        try:
            import fcntl
            lock = open(src / ".learned_sync.lock", "w")  # noqa: SIM115 - held open until the process ends
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("another learned_sync run holds the lock; skipping")
            return 0
        except ImportError:
            pass
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    branch = branch or cur
    if cur != branch:
        say(f"the repo is on {cur}, not {branch}; refusing to commit there")
        return 1
    changed, refused = mirror(src, dest, dry)
    for n in refused:
        say(f"refused to mirror {n}: it matches a secret or email pattern")
    os.environ.setdefault("KAEASY_DATA_DIR", str(src))  # stats.py, loaded by path, finds its SQLite file here
    stats_changed = export_stats(dest, dry)
    if stats_changed:
        changed.append("stats_daily.json")
    sha = None
    if changed:
        if dry:
            say("dry run, would commit: " + ", ".join(changed))
            return 0
        before = counts(dest)  # after the copy: the new totals
        pyp, ymlp, clog = repo / "pyproject.toml", repo / "plugin.yaml", repo / "CHANGELOG.md"
        now_dt = datetime.now(TBILISI)
        now = now_dt.strftime("%Y-%m-%d %H:%M")
        head = "# Changelog of learned data\n\nOne line per automatic data release (`scripts/learned_sync.py`). Code changes are in git history.\n\n"
        old = clog.read_text(encoding="utf-8") if clog.exists() else head
        if not old.startswith("# Changelog of learned data"):
            old = head + old
        i = old.find("\n- ")
        top_end = old.find("\n", i + 1) if i >= 0 else -1
        top = old[i + 1:top_end] if top_end > i >= 0 else ""
        # One release per Tbilisi day: the day's first data change bumps the patch version and adds a changelog
        # line; later changes that day are committed under the same version and refresh that line's totals.
        same_day = f"({now_dt:%Y-%m-%d} " in top
        ytxt0, ptxt0 = ymlp.read_text(encoding="utf-8"), pyp.read_text(encoding="utf-8")
        if same_day:
            ytxt, ver = ytxt0, cur_version(ytxt0, YML_VERSION)
            ptxt, ver2 = ptxt0, cur_version(ptxt0, PYP_VERSION)
        else:
            ytxt, ver = bump_patch(ytxt0, YML_VERSION)
            ptxt, ver2 = bump_patch(ptxt0, PYP_VERSION)
        if ver != ver2:
            say(f"plugin.yaml says {ver}, pyproject.toml says {ver2}: align them before a data release")
            return 1
        ymlp.write_text(ytxt, encoding="utf-8")
        pyp.write_text(ptxt, encoding="utf-8")
        line = (f"- {ver} ({now} Tbilisi): data, {', '.join(sorted(changed))}; {before['events']} lesson events, "
                f"{before['enforced']} enforced and {before['warn']} warning forms, {before['mistakes']} mistakes\n")
        if same_day:
            new = old[:i + 1] + line + old[top_end + 1:]
        elif i >= 0:
            new = old[:i + 1] + line + old[i + 1:]
        else:
            new = old.rstrip("\n") + "\n" + line
        clog.write_text(new, encoding="utf-8")
        paths = ["data/learned", "CHANGELOG.md", "plugin.yaml", "pyproject.toml"]
        git(repo, "add", "--", *paths)
        git(repo, "commit", "-m", f"data(learned): {ver}, {', '.join(sorted(changed))}", "--", *paths)
        sha = git(repo, "rev-parse", "HEAD").stdout.strip()
        say(f"committed {sha[:10]} as version {ver}")
    else:
        say("nothing changed in the learned data")
    if do_push and not dry:
        if sha or ahead_of_remote(repo, branch):
            ok, msg = push(repo, branch, allow_main)
            say(msg)
            if not ok:
                return 1
            sha = git(repo, "rev-parse", "HEAD").stdout.strip()
            url = remote_commit_url(repo, sha)
            if url:
                say(f"commit: {url}")
        else:
            say("the remote already has everything")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--data", default=None, help="the live learned-data directory (default: KAEASY_DATA_DIR)")
    ap.add_argument("--branch", default=None, help="the branch to commit and push (default: the current one)")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--allow-main", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    if not (repo / ".git").exists():
        say(f"{repo} is not a git checkout")
        return 2
    src = Path(a.data) if a.data else data_dir()
    try:
        return run(repo, src, a.push, a.allow_main, a.dry_run, a.branch)
    except RuntimeError as e:
        say(str(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
