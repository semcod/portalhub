"""The thumbnail cache is bounded: age retention, size limit and a visible report."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from portalhub import server


def _seed(tmp_path: Path, *, count: int = 3, size: int = 1024, age_days: float = 0.0,
          offset: int = 0) -> list[Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    now = time.time()
    made = []
    for index in range(offset, offset + count):
        path = tmp_path / f"{index:016x}.png"
        path.write_bytes(b"x" * size)
        stamp = now - age_days * 86400.0 - index
        os.utime(path, (stamp, stamp))
        made.append(path)
    return made


def test_stats_report_the_directory_the_service_actually_uses(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path)
    _seed(tmp_path, count=3, size=2048, age_days=1.0)
    stats = server.thumb_cache_stats()
    assert stats["files"] == 3
    assert stats["bytes"] == 3 * 2048
    assert stats["dir"] == str(tmp_path)
    assert stats["oldestAgeSeconds"] >= 86400.0
    assert stats["retentionDays"] == server.THUMB_RETENTION_DAYS
    assert stats["limitMegabytes"] == server.THUMB_CACHE_MAX_MB


def test_files_past_their_retention_are_removed_and_fresh_ones_survive(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path)
    monkeypatch.setattr(server, "THUMB_RETENTION_DAYS", 7.0)
    old = _seed(tmp_path, count=2, age_days=30.0)
    fresh = _seed(tmp_path, count=2, age_days=0.0, offset=100)
    result = server.thumb_prune()
    assert result["removed"] == 2
    assert result["reasons"] == ["age"]
    assert all(not path.exists() for path in old)
    assert all(path.exists() for path in fresh)
    assert result["keptFiles"] == 2


def test_the_size_limit_removes_the_oldest_files_first(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path)
    monkeypatch.setattr(server, "THUMB_RETENTION_DAYS", 7.0)
    monkeypatch.setattr(server, "THUMB_CACHE_MAX_MB", 0.003)  # ~3 KiB
    made = _seed(tmp_path, count=6, size=1024, age_days=0.0)
    result = server.thumb_prune()
    remaining = sorted(path.name for path in tmp_path.glob("*.png"))
    assert result["removed"] == 3
    assert "size" in result["reasons"]
    # _seed gives a higher index an older mtime, so the three oldest must be gone
    assert remaining == sorted(path.name for path in made[:3])


def test_pruning_never_touches_anything_but_png_files(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path)
    monkeypatch.setattr(server, "THUMB_RETENTION_DAYS", 1.0)
    keep = tmp_path / "notes.txt"
    keep.write_text("not a thumbnail")
    old = tmp_path / "deadbeefdeadbeef.png"
    old.write_bytes(b"x" * 10)
    os.utime(old, (time.time() - 90 * 86400, time.time() - 90 * 86400))
    server.thumb_prune()
    assert not old.exists()
    assert keep.exists()


def test_a_missing_directory_is_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path / "absent")
    stats = server.thumb_cache_stats()
    assert stats["files"] == 0 and stats["bytes"] == 0 and stats["oldestAgeSeconds"] is None
    assert server.thumb_prune()["removed"] == 0


def test_the_snapshot_reports_the_cache_and_prunes_at_most_once_per_interval(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path)
    monkeypatch.setattr(server, "THUMB_ENABLED", False)
    monkeypatch.setattr(server, "THUMB_RETENTION_DAYS", 7.0)
    monkeypatch.setattr(server, "THUMB_PRUNE_INTERVAL", 300.0)
    monkeypatch.setattr(server, "_THUMB_PRUNE_STATE", {"at": 0.0, "result": None})
    _seed(tmp_path, count=1, age_days=40.0)
    first = server.thumbs_snapshot(urls=[], capture=False)
    assert first["cache"]["files"] == 0
    assert first["prune"] is not None and first["prune"]["removed"] == 1
    second = server.thumbs_snapshot(urls=[], capture=False)
    assert second["prune"] is None  # throttled, no second scan of the directory
    assert set(second["cache"]) >= {"files", "bytes", "megabytes", "retentionDays", "limitMegabytes"}

def _fake_chrome(monkeypatch, tmp_path, script):
    chrome = tmp_path / "bin" / "google-chrome"
    chrome.parent.mkdir()
    chrome.write_text("#!/bin/sh\n" + script)
    chrome.chmod(0o755)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("PATH", f"{chrome.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(server.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(server, "THUMB_DIR", tmp_path / "thumbs")
    return scratch


FIND_ARGUMENTS = """
for argument in "$@"; do case "$argument" in
  --user-data-dir=*) profile="${argument#*=}";;
  --screenshot=*) target="${argument#*=}";;
esac; done
"""


def test_a_capture_uses_its_own_profile_and_leaves_nothing_behind(monkeypatch, tmp_path):
    scratch = _fake_chrome(monkeypatch, tmp_path, FIND_ARGUMENTS + """
test -d "$profile" || exit 1
mkdir "$profile/Default"
printf "%s" "$profile" > "$target"
""")
    url = "http://127.0.0.1:1/"
    server._capture_thumb(url)
    profile = Path(server.thumb_path(server.thumb_key(url)).read_text())
    assert profile.parent == scratch
    assert list(scratch.iterdir()) == []


def test_a_failed_capture_leaves_no_profile_and_no_thumbnail(monkeypatch, tmp_path):
    scratch = _fake_chrome(monkeypatch, tmp_path, FIND_ARGUMENTS + 'touch "$profile/x" "$target"; exit 1\n')
    url = "http://127.0.0.1:1/"
    server._capture_thumb(url)
    assert not server.thumb_path(server.thumb_key(url)).exists()
    assert list(scratch.iterdir()) == []


def test_a_timeout_stops_the_helper_processes_too(tmp_path):
    pid_file = tmp_path / "pid"
    with pytest.raises(subprocess.TimeoutExpired):
        server._run_chrome(["sh", "-c", f"sleep 60 & echo $! > {pid_file}; wait"], timeout=1)
    helper = int(pid_file.read_text())
    for _ in range(50):
        try:
            state = Path(f"/proc/{helper}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            return
        if state == "Z":
            return
        time.sleep(0.05)
    raise AssertionError("the helper process is still running")
