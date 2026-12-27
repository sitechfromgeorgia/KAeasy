"""learned_sync: mirror, version bump, changelog, commit of only its own paths, and a push to a bare remote."""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("learned_sync", ROOT / "scripts" / "learned_sync.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def world(tmp_path, monkeypatch):
    remote, repo, src = tmp_path / "remote.git", tmp_path / "repo", tmp_path / "live"
    sh(tmp_path, "git", "init", "--bare", "-b", "wave-b", str(remote))
    sh(tmp_path, "git", "init", "-b", "wave-b", str(repo))
    (repo / "plugin.yaml").write_text("name: kaeasy\nversion: 0.8.0\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text('[project]\nname = "kaeasy"\nversion = "0.8.0"\n', encoding="utf-8")
    (repo / "other.txt").write_text("keep me\n", encoding="utf-8")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")
    sh(repo, "git", "remote", "add", "origin", str(remote))
    sh(repo, "git", "push", "origin", "wave-b")
    src.mkdir()
    (src / "lessons.jsonl").write_text('{"ev": "propose", "id": "L1"}\n', encoding="utf-8")
    (src / "mistakes.jsonl").write_text('{"wrong": "a"}\n', encoding="utf-8")
    (src / "learned_forms.json").write_text(json.dumps({"error": {"ა": "ბ"}, "warn": {}}), encoding="utf-8")
    (src / "quarantine.jsonl").write_text('{"text": "held and unpublished"}\n', encoding="utf-8")
    monkeypatch.setenv("KAEASY_STATS_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setenv("GITHUB_TOKEN", "unused-for-a-local-remote")
    return repo, src, remote


def test_first_run_commits_bumps_and_logs(world):
    repo, src, _remote = world
    assert sync.run(repo, src, do_push=False, allow_main=False, dry=False) == 0
    assert (repo / "data/learned/lessons.jsonl").exists()
    assert not (repo / "data/learned/quarantine.jsonl").exists()  # held texts are never mirrored
    assert "version: 0.8.1" in (repo / "plugin.yaml").read_text() and 'version = "0.8.1"' in (repo / "pyproject.toml").read_text()
    log = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "- 0.8.1 " in log and "1 enforced" in log
    assert sh(repo, "git", "status", "--porcelain") == ""


def test_second_run_without_change_is_a_noop(world, capsys):
    repo, src, _ = world
    sync.run(repo, src, False, False, False)
    head = sh(repo, "git", "rev-parse", "HEAD")
    sync.run(repo, src, False, False, False)
    assert sh(repo, "git", "rev-parse", "HEAD") == head and "nothing changed" in capsys.readouterr().out


def test_new_events_the_same_day_keep_the_version_and_other_files_out_of_the_commit(world):
    repo, src, _ = world
    sync.run(repo, src, False, False, False)
    first = sh(repo, "git", "rev-parse", "HEAD")
    (repo / "other.txt").write_text("edited, unrelated\n", encoding="utf-8")
    with (src / "lessons.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"ev": "observe", "id": "L1"}\n')
    sync.run(repo, src, False, False, False)
    assert sh(repo, "git", "rev-parse", "HEAD") != first  # the new events are committed
    assert "version: 0.8.1" in (repo / "plugin.yaml").read_text()  # one release per Tbilisi day
    log = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    assert log.count("\n- 0.8.1 ") == 1 and "2 lesson events" in log  # the day's line is refreshed, not repeated
    assert sh(repo, "git", "status", "--porcelain").endswith("M other.txt")  # still uncommitted


def test_the_first_change_of_a_new_day_bumps_the_patch(world):
    repo, src, _ = world
    sync.run(repo, src, False, False, False)
    clog = repo / "CHANGELOG.md"
    clog.write_text(re.sub(r"\(\d{4}-\d{2}-\d{2} ", "(2000-01-01 ", clog.read_text(encoding="utf-8")), encoding="utf-8")
    sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "yesterday's release")
    with (src / "lessons.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"ev": "observe", "id": "L1"}\n')
    sync.run(repo, src, False, False, False)
    assert "version: 0.8.2" in (repo / "plugin.yaml").read_text()
    log = clog.read_text(encoding="utf-8")
    assert "\n- 0.8.2 " in log and "\n- 0.8.1 (2000-01-01 " in log


def test_push_reaches_the_remote_and_reports_the_url(world, capsys):
    repo, src, remote = world
    assert sync.run(repo, src, do_push=True, allow_main=False, dry=False) == 0
    assert sh(repo, "git", "rev-parse", "HEAD") == sh(remote, "git", "rev-parse", "wave-b")
    assert "pushed" in capsys.readouterr().out


def test_main_is_not_pushed_without_the_flag(world, capsys):
    repo, src, _remote = world
    sh(repo, "git", "branch", "-m", "main")
    assert sync.run(repo, src, do_push=True, allow_main=False, dry=False) == 1
    assert "--allow-main" in capsys.readouterr().out


def test_secretish_file_is_not_mirrored(world, capsys):
    repo, src, _ = world
    (src / "mistakes.jsonl").write_text('{"wrong": "mail me at someone@example.com"}\n', encoding="utf-8")
    sync.run(repo, src, False, False, False)
    assert not (repo / "data/learned/mistakes.jsonl").exists()
    assert "refused to mirror mistakes.jsonl" in capsys.readouterr().out


def test_dry_run_changes_nothing(world):
    repo, src, _ = world
    head = sh(repo, "git", "rev-parse", "HEAD")
    assert sync.run(repo, src, False, False, True) == 0
    assert sh(repo, "git", "rev-parse", "HEAD") == head and not (repo / "data/learned").exists()


def test_token_never_reaches_a_command_line():
    env = sync.push_env("ghp_SECRETSECRETSECRET1234")
    assert "ghp_SECRET" not in " ".join(env.keys())
    assert env["GIT_CONFIG_KEY_0"] == "credential.helper" and env["GIT_CONFIG_VALUE_0"] == ""
