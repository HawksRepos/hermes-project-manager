#!/usr/bin/env python3
"""Contract tests for ``GET /projects/{name}/commits/{sha}/diff``.

The router is mounted on a bare ``FastAPI()`` app — no DB, no server.
``plugin_api.get_latest_scan`` is monkey-patched so the endpoint resolves
the project to a throwaway git repo built per test.

Scenarios: full / abbreviated / uppercase ids, unknown id, rejected ids
(no git call at all), blob id, truncation at ``MAX_DIFF_CHARS``, binary
file, read-only guarantee, and the 404 contract for an unknown project.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

_DASHBOARD = os.path.dirname(os.path.abspath(__file__))
if _DASHBOARD not in sys.path:
    sys.path.insert(0, _DASHBOARD)
for mod in ("db", "models", "git_scanner", "cache", "plugin_api"):
    sys.modules.pop(mod, None)

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import plugin_api


def _git(*args: str, cwd: str) -> str:
    return subprocess.run(
        ["git", "-C", cwd, *args], check=True, capture_output=True, text=True
    ).stdout


def _make_repo(tmp_path: Path) -> str:
    """Create a repo on ``main``; HEAD modifies ``a.txt`` and adds ``b.txt``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-b", "main", cwd=str(repo))
    _git("config", "user.email", "test@test.com", cwd=str(repo))
    _git("config", "user.name", "Test", cwd=str(repo))
    (repo / "a.txt").write_text("old\n")
    _git("add", ".", cwd=str(repo))
    _git("commit", "-m", "init", cwd=str(repo))
    (repo / "a.txt").write_text("new\n")
    (repo / "b.txt").write_text("added\n")
    _git("add", ".", cwd=str(repo))
    _git("commit", "-m", "second", cwd=str(repo))
    return str(repo)


def _head(repo: str) -> str:
    return _git("rev-parse", "HEAD", cwd=repo).strip()


def _client(monkeypatch, repo: str | None) -> TestClient:
    """Mount the router with ``get_latest_scan`` pointed at *repo*."""
    row = {"name": "demo", "path": repo} if repo else None
    monkeypatch.setattr(
        plugin_api, "get_latest_scan", lambda project_name=None: row
    )
    app = FastAPI()
    app.include_router(plugin_api.router)
    return TestClient(app)


def _get(client: TestClient, sha: str):
    return client.get(f"/projects/demo/commits/{quote(sha, safe='')}/diff")


def _diff(client: TestClient, sha: str) -> dict:
    resp = _get(client, sha)
    assert resp.status_code == 200, f"expected 200; got {resp.status_code}"
    return resp.json()


def _spy_run_git(monkeypatch) -> list[list[str]]:
    """Record every argv handed to ``plugin_api._run_git``."""
    calls: list[list[str]] = []
    real = plugin_api._run_git

    def _spy(path, argv, *, timeout):
        calls.append(argv)
        return real(path, argv, timeout=timeout)

    monkeypatch.setattr(plugin_api, "_run_git", _spy)
    return calls


def test_commit_diff_happy_path(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    sha = _head(repo)
    calls = _spy_run_git(monkeypatch)
    body = _diff(_client(monkeypatch, repo), sha)

    assert set(body) == {"success", "sha", "diff", "truncated", "message"}, body
    assert body["success"] is True, body
    assert body["sha"] == sha, body
    assert body["truncated"] is False, body
    assert body["message"] == "", body
    stat, _, patch = body["diff"].partition("diff --git")
    assert "a.txt" in stat and "b.txt" in stat, body
    assert "2 files changed" in stat, body
    assert "a/a.txt b/a.txt" in patch, body
    assert "-old" in patch, body
    assert "+new" in patch, body
    assert "+added" in patch, body
    # Proves the spy sees git calls, so "no calls" below is meaningful.
    assert [argv[0] for argv in calls] == ["cat-file", "show"], calls


def test_commit_diff_abbreviated_sha(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    sha = _head(repo)[:7]
    body = _diff(_client(monkeypatch, repo), sha)

    assert body["success"] is True, body
    assert body["sha"] == sha, body
    assert "+new" in body["diff"], body


def test_commit_diff_uppercase_sha(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    sha = _head(repo).upper()
    body = _diff(_client(monkeypatch, repo), sha)

    assert body["success"] is True, body
    assert body["sha"] == sha, body
    assert "+new" in body["diff"], body


def test_commit_diff_unknown_sha(tmp_path, monkeypatch):
    body = _diff(_client(monkeypatch, _make_repo(tmp_path)), "deadbeef" * 5)

    assert body["success"] is False, body
    assert body["diff"] == "", body
    assert body["message"], body


@pytest.mark.parametrize(
    "sha",
    [
        "abcdef",  # 6 chars: too short
        "a" * 41,  # too long
        "HEAD",
        "main",
        "zzzzzzz",
        "--output=pwn_marker",
        "-abcdef1",
        "abc1234;touch pwn_marker",
        "abc1234 --stat",
        " ",
        " abc1234",
        "abc1234 ",
        "abc1234\n",
        "abc1234..def5678",
    ],
)
def test_commit_diff_invalid_sha_never_reaches_git(tmp_path, monkeypatch, sha):
    repo = _make_repo(tmp_path)
    calls = _spy_run_git(monkeypatch)
    body = _diff(_client(monkeypatch, repo), sha)

    assert body["success"] is False, body
    assert body["message"] == "Invalid commit id", body
    assert body["diff"] == "", body
    assert calls == [], calls
    assert not (Path(repo) / "pwn_marker").exists()


@pytest.mark.parametrize(
    "template",
    ["--output={marker}", "abc1234;touch {marker}", "../../etc/passwd", ".."],
)
def test_commit_diff_sha_with_path_parts(tmp_path, monkeypatch, template):
    """An encoded ``/`` is decoded before routing, so these may simply 404."""
    marker = Path(f"/tmp/pwn_marker_{uuid.uuid4().hex}")
    repo = _make_repo(tmp_path)
    calls = _spy_run_git(monkeypatch)
    resp = _get(_client(monkeypatch, repo), template.format(marker=marker))

    assert resp.status_code in (200, 404), resp.text
    if resp.status_code == 200:
        assert resp.json()["success"] is False, resp.text
    assert "root:" not in resp.text, resp.text
    assert calls == [], calls
    assert not marker.exists()


def test_commit_diff_blob_id_rejected(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    blob = _git("rev-parse", "HEAD:a.txt", cwd=repo).strip()
    body = _diff(_client(monkeypatch, repo), blob)

    assert body["success"] is False, body
    assert body["message"] == "Not a commit", body
    assert body["diff"] == "", body


def test_commit_diff_truncated_flag(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    (Path(repo) / "a.txt").write_text("line\n" * 200)
    _git("commit", "-am", "big", cwd=repo)

    monkeypatch.setattr(plugin_api, "MAX_DIFF_CHARS", 100)
    body = _diff(_client(monkeypatch, repo), _head(repo))

    assert body["success"] is True, body
    assert body["truncated"] is True, body
    assert len(body["diff"]) == 100, len(body["diff"])


def test_commit_diff_unknown_project_returns_404_contract(monkeypatch):
    resp = _get(_client(monkeypatch, None), "abc1234")
    assert resp.status_code == 404, resp.text
    body = resp.json()
    assert body["code"] == "PROJECT_NOT_FOUND", body
    assert "detail" not in body, body


def test_commit_diff_is_read_only(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    # Staged, unstaged and untracked changes must all survive.
    (Path(repo) / "a.txt").write_text("staged\n")
    _git("add", "a.txt", cwd=repo)
    (Path(repo) / "b.txt").write_text("unstaged\n")
    (Path(repo) / "c.txt").write_text("untracked\n")

    def _state() -> tuple[str, ...]:
        return (
            _head(repo),
            _git("status", "--porcelain", cwd=repo),
            _git("diff", cwd=repo),
            _git("diff", "--cached", cwd=repo),
        )

    before = _state()
    client = _client(monkeypatch, repo)
    assert _diff(client, _head(repo))["success"] is True
    assert _diff(client, "deadbeef" * 5)["success"] is False
    assert _diff(client, "HEAD")["success"] is False
    assert _state() == before


def test_commit_diff_binary_file(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    (Path(repo) / "blob.bin").write_bytes(bytes(range(256)))
    _git("add", "blob.bin", cwd=repo)
    _git("commit", "-m", "add blob", cwd=repo)
    body = _diff(_client(monkeypatch, repo), _head(repo))

    assert body["success"] is True, body
    assert "blob.bin" in body["diff"], body
    assert "Binary files" in body["diff"], body
