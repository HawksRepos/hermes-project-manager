#!/usr/bin/env python3
"""Contract tests for ``GET /activity``.

The router is mounted on a bare ``FastAPI()`` app — no DB, no server.
``plugin_api.list_all_latest_scans`` is monkey-patched to point at throwaway
git repos built per test, with fixed commit dates so order is deterministic.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_DASHBOARD = os.path.dirname(os.path.abspath(__file__))
if _DASHBOARD not in sys.path:
    sys.path.insert(0, _DASHBOARD)
for mod in ("db", "models", "git_scanner", "cache", "plugin_api"):
    sys.modules.pop(mod, None)

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import plugin_api


def _git(*args: str, cwd: str, date: str | None = None) -> str:
    env = dict(os.environ)
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(
        ["git", "-C", cwd, *args], check=True, capture_output=True, text=True, env=env
    ).stdout


def _make_repo(tmp_path: Path, name: str, commits: list[tuple[str, str]]) -> str:
    """Create a repo on ``main`` with one empty commit per (date, subject)."""
    path = tmp_path / name
    path.mkdir()
    repo = str(path)
    _git("init", "-b", "main", cwd=repo)
    _git("config", "user.email", "test@test.com", cwd=repo)
    _git("config", "user.name", "Test", cwd=repo)
    for date, subject in commits:
        _commit(repo, date, subject)
    return repo


def _commit(repo: str, date: str, subject: str) -> None:
    _git("commit", "--allow-empty", "-m", subject, cwd=repo, date=date)


def _day(day: int) -> str:
    return f"2026-01-{day:02d}T12:00:00+00:00"


def _client(monkeypatch, projects: dict[str, str | None]) -> TestClient:
    """Mount the router with the project list replaced by *projects*."""
    rows = [{"project_name": n, "path": p} for n, p in projects.items()]
    monkeypatch.setattr(plugin_api, "list_all_latest_scans", lambda: rows)
    app = FastAPI()
    app.include_router(plugin_api.router)
    return TestClient(app)


def _get(client: TestClient, **params) -> dict:
    resp = client.get("/activity", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _subjects(body: dict) -> list[str]:
    return [c["subject"] for c in body["commits"]]


def _spy_run_git(monkeypatch) -> list[list[str]]:
    """Record every argv handed to ``plugin_api._run_git``."""
    calls: list[list[str]] = []
    real = plugin_api._run_git

    def _spy(path, argv, **kw):
        calls.append(argv)
        return real(path, argv, **kw)

    monkeypatch.setattr(plugin_api, "_run_git", _spy)
    return calls


@pytest.fixture
def two_repos(tmp_path) -> dict[str, str]:
    return {
        "beta": _make_repo(
            tmp_path, "beta", [(_day(2), "fix: b2"), (_day(4), "Merge pull request #1")]
        ),
        "alpha": _make_repo(
            tmp_path, "alpha", [(_day(1), "feat: a1"), (_day(3), "wip: a3")]
        ),
    }


def test_merges_repos_newest_first(two_repos, monkeypatch):
    body = _get(_client(monkeypatch, two_repos))

    assert set(body) == {"commits", "repos", "failed", "skipped", "limit"}
    assert _subjects(body) == ["Merge pull request #1", "wip: a3", "fix: b2", "feat: a1"]
    assert body["repos"] == ["alpha", "beta"]
    assert body["failed"] == []
    assert body["skipped"] == 0
    assert body["limit"] == 50

    sha = _git("rev-parse", "HEAD~1", cwd=two_repos["beta"]).strip()
    date = _git("log", "-1", "--format=%cI", sha, cwd=two_repos["beta"]).strip()
    assert body["commits"][2] == {
        "repo": "beta",
        "hash": sha,
        "short": sha[:7],
        "subject": "fix: b2",
        "author": "Test",
        "date": date,
        "type": "fix",
    }


def test_dates_compare_as_instants_not_strings(tmp_path, monkeypatch):
    # As text "...T14" > "...T13", but 14:00+05:00 is the earlier instant.
    projects = {
        "a": _make_repo(tmp_path, "a", [("2026-01-01T14:00:00+05:00", "early")]),
        "b": _make_repo(tmp_path, "b", [("2026-01-01T13:00:00+00:00", "late")]),
    }
    assert _subjects(_get(_client(monkeypatch, projects))) == ["late", "early"]


def test_equal_dates_tie_break_on_repo_then_hash(tmp_path, monkeypatch):
    commits = [(_day(1), "one"), (_day(1), "two")]
    projects = {n: _make_repo(tmp_path, n, commits) for n in ("b", "a")}
    # Same content gives the same hashes in both repos.
    got = [(c["repo"], c["hash"]) for c in _get(_client(monkeypatch, projects))["commits"]]
    assert len(got) == 4
    assert got == sorted(got)


def test_unparseable_date_sorts_last(tmp_path, monkeypatch):
    out = f"{'a' * 40}\x1fT\x1fgarbage\x1fbad\nmalformed\n{'b' * 40}\x1fT\x1f{_day(1)}\x1fgood\n"
    monkeypatch.setattr(
        plugin_api,
        "_run_git",
        lambda path, argv, **kw: subprocess.CompletedProcess(argv, 0, out, ""),
    )
    client = _client(monkeypatch, {"a": str(tmp_path)})
    assert _subjects(_get(client)) == ["good", "bad"]
    assert _subjects(_get(client, since=_day(1))) == ["good"]


def test_non_head_branch_commits_appear(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path, "a", [(_day(1), "init: a")])
    _git("checkout", "-b", "side", cwd=repo)
    _commit(repo, _day(2), "feat: side")
    _git("checkout", "main", cwd=repo)

    assert _subjects(_get(_client(monkeypatch, {"a": repo}))) == ["feat: side", "init: a"]


@pytest.mark.parametrize(
    "subject, expected",
    [
        ("feat(scope)!: x", "feat"),
        ("feat(scope): x", "feat"),
        ("Fix: x", "fix"),
        ("  docs: x", "docs"),
        ("request: x", "request"),
        ("system: x", "system"),
        ("routine: x", "routine"),
        ("init: x", "init"),
        ("Merge pull request #1 from a/fix", None),
        ("wip: x", None),
        ("fix the thing", None),
        ("", None),
    ],
)
def test_commit_type(subject, expected):
    assert plugin_api._commit_type(subject) == expected


@pytest.mark.parametrize(
    "types, expected",
    [
        ("fix", ["fix: b2"]),
        ("fix,feat", ["fix: b2", "feat: a1"]),
        ("other", ["Merge pull request #1", "wip: a3"]),
        ("feat, other", ["Merge pull request #1", "wip: a3", "feat: a1"]),
        ("wip", []),
    ],
)
def test_type_filter(two_repos, monkeypatch, types, expected):
    body = _get(_client(monkeypatch, two_repos), type=types)
    assert _subjects(body) == expected
    assert body["repos"] == ["alpha", "beta"]


def _minute(n: int) -> str:
    return f"2026-01-01T12:{n:02d}:00+00:00"


def test_rare_type_behind_more_than_limit_newer_commits_is_found(tmp_path, monkeypatch):
    """The type filter runs before the per-repo cap, not after it."""
    busy = [(_minute(0), "request: the one agent change")]
    busy += [(_minute(n), f"routine: tick {n}") for n in range(1, 13)]
    projects = {
        "busy": _make_repo(tmp_path, "busy", busy),
        "quiet": _make_repo(tmp_path, "quiet", [(_day(1), "feat: quiet one")]),
    }
    client = _client(monkeypatch, projects)

    # Without a filter the 5 newest are all timer commits.
    assert {c["type"] for c in _get(client, limit=5)["commits"]} == {"routine"}
    # With one, the old request is still returned although 12 newer commits sit on it.
    assert _subjects(_get(client, limit=5, type="request")) == ["request: the one agent change"]
    # The quiet repo is also found through the repo filter.
    assert _subjects(_get(client, limit=5, repo="quiet")) == ["feat: quiet one"]
    # The cap counts matching commits: 5 of the 12 timer commits, newest first.
    got = _subjects(_get(client, limit=5, type="routine"))
    assert got == [f"routine: tick {n}" for n in range(12, 7, -1)]


def test_other_type_behind_more_than_limit_typed_commits_is_found(tmp_path, monkeypatch):
    commits = [(_minute(0), "Merge branch main")]
    commits += [(_minute(n), f"fix: f{n}") for n in range(1, 8)]
    client = _client(monkeypatch, {"r": _make_repo(tmp_path, "r", commits)})

    assert _subjects(_get(client, limit=3, type="other")) == ["Merge branch main"]
    both = _subjects(_get(client, limit=3, type="other,fix"))
    assert both == ["fix: f7", "fix: f6", "fix: f5"]


def test_type_filter_matches_scope_bang_and_case(tmp_path, monkeypatch):
    commits = [
        (_minute(1), "Fix(core)!: breaking"),
        (_minute(2), "fix: plain"),
        (_minute(3), "fixes: not a type"),
        (_minute(4), "feat: other type"),
    ]
    client = _client(monkeypatch, {"r": _make_repo(tmp_path, "r", commits)})

    assert _subjects(_get(client, type="fix")) == ["fix: plain", "Fix(core)!: breaking"]


def test_type_filter_ignores_a_matching_body_line(tmp_path, monkeypatch):
    """git --grep also sees body lines; they must not count as the type."""
    repo = _make_repo(tmp_path, "r", [(_minute(1), "request: real")])
    for n in range(2, 6):
        _git("commit", "--allow-empty", "-m", f"wip: w{n}", "-m", "request: only in the body",
             cwd=repo, date=_minute(n))
    client = _client(monkeypatch, {"r": repo})

    assert _subjects(_get(client, limit=2, type="request")) == ["request: real"]


def test_type_filter_passes_only_vocabulary_names_to_git(two_repos, monkeypatch):
    calls = _spy_run_git(monkeypatch)
    body = _get(_client(monkeypatch, two_repos), type="fix,.*,--output=x")

    assert _subjects(body) == ["fix: b2"]
    patterns = [a for argv in calls for a in argv if a.startswith("--grep=")]
    assert patterns and all(".*" not in p and "output" not in p for p in patterns), patterns
    assert all("-E" in argv and "-i" in argv for argv in calls)


def test_unfiltered_scan_still_uses_the_plain_limit(two_repos, monkeypatch):
    calls = _spy_run_git(monkeypatch)
    _get(_client(monkeypatch, two_repos), limit=7)

    assert all(argv[argv.index("-n") + 1] == "7" for argv in calls)
    assert not any(a.startswith("--grep=") for argv in calls for a in argv)


@pytest.mark.parametrize(
    "repo, expected",
    [
        ("alpha", {"alpha"}),
        ("alpha,beta", {"alpha", "beta"}),
        ("alpha,nope", {"alpha"}),
        ("nope", set()),
    ],
)
def test_repo_filter(two_repos, monkeypatch, repo, expected):
    body = _get(_client(monkeypatch, two_repos), repo=repo)
    assert {c["repo"] for c in body["commits"]} == expected
    assert body["repos"] == ["alpha", "beta"]
    assert body["failed"] == []


@pytest.mark.parametrize(
    "since", ["2026-01-03T12:00:00Z", "2026-01-03T12:00:00", "2026-01-03T14:00:00+02:00"]
)
def test_since_filter_is_inclusive_and_reserialised(two_repos, monkeypatch, since):
    calls = _spy_run_git(monkeypatch)
    body = _get(_client(monkeypatch, two_repos), since=since)

    assert _subjects(body) == ["Merge pull request #1", "wip: a3"]
    assert len(calls) == 2
    assert all("--since=2026-01-03T12:00:00+00:00" in argv for argv in calls), calls


def test_since_quiet_repo_and_empty_repo_are_not_failed(tmp_path, monkeypatch):
    projects = {
        "quiet": _make_repo(tmp_path, "quiet", [(_day(1), "old")]),
        "empty": _make_repo(tmp_path, "empty", []),
    }
    body = _get(_client(monkeypatch, projects), since=_day(5))
    assert body["commits"] == []
    assert body["repos"] == ["empty", "quiet"]
    assert body["failed"] == []


@pytest.mark.parametrize(
    "since", ["", "yesterday", "2026-13-01", "--output=x", "0001-01-01T00:00:00+14:00"]
)
def test_invalid_since_is_400_without_git(two_repos, monkeypatch, since):
    calls = _spy_run_git(monkeypatch)
    resp = _client(monkeypatch, two_repos).get("/activity", params={"since": since})
    assert resp.status_code == 400, resp.text
    assert "since" in resp.json()["detail"]
    assert calls == []


@pytest.mark.parametrize("limit, effective", [(0, 1), (-5, 1), (3, 3), (9999, 200)])
def test_limit_clamped_and_caps_merged_list(two_repos, monkeypatch, limit, effective):
    body = _get(_client(monkeypatch, two_repos), limit=limit)
    assert body["limit"] == effective
    newest = ["Merge pull request #1", "wip: a3", "fix: b2", "feat: a1"]
    assert _subjects(body) == newest[:effective]


def test_unreadable_repos_are_reported_not_fatal(tmp_path, monkeypatch):
    (tmp_path / "plain").mkdir()
    # Stop git from finding a repo above the temp dir.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    projects = {
        "ok": _make_repo(tmp_path, "ok", [(_day(1), "feat: ok")]),
        "missing": str(tmp_path / "missing"),
        "empty": _make_repo(tmp_path, "empty", []),
        "plain": str(tmp_path / "plain"),
        "nopath": None,
        "blank": "",
    }
    body = _get(_client(monkeypatch, projects))
    assert _subjects(body) == ["feat: ok"]
    assert body["failed"] == ["blank", "missing", "nopath", "plain"]
    assert body["repos"] == sorted(projects)


def test_timeout_in_one_repo_does_not_fail_request(two_repos, monkeypatch):
    real = plugin_api._run_git

    def _fake(path, argv, **kw):
        if path == two_repos["beta"]:
            raise subprocess.TimeoutExpired("git", kw["timeout"])
        return real(path, argv, **kw)

    monkeypatch.setattr(plugin_api, "_run_git", _fake)
    body = _get(_client(monkeypatch, two_repos))
    assert _subjects(body) == ["wip: a3", "feat: a1"]
    assert body["failed"] == ["beta"]


def test_repo_cap_reports_skipped(two_repos, monkeypatch):
    monkeypatch.setattr(plugin_api, "ACTIVITY_MAX_REPOS", 1)
    body = _get(_client(monkeypatch, two_repos))
    assert body["skipped"] == 1
    assert body["repos"] == ["beta"]
    assert body["failed"] == []
    assert {c["repo"] for c in body["commits"]} == {"beta"}


def test_unexpected_error_is_500(monkeypatch):
    client = _client(monkeypatch, {})

    def _boom():
        raise RuntimeError("secret")

    monkeypatch.setattr(plugin_api, "list_all_latest_scans", _boom)
    resp = client.get("/activity")
    assert resp.status_code == 500
    assert resp.json()["detail"] == "Unexpected error: RuntimeError"


def test_is_read_only(two_repos, monkeypatch):
    repo = Path(two_repos["alpha"])
    (repo / "staged.txt").write_text("staged\n")
    _git("add", "staged.txt", cwd=str(repo))
    (repo / "untracked.txt").write_text("untracked\n")

    def _state() -> list[str]:
        return [
            out
            for path in two_repos.values()
            for out in (
                _git("rev-parse", "HEAD", cwd=path),
                _git("for-each-ref", cwd=path),
                _git("status", "--porcelain", cwd=path),
            )
        ]

    before = _state()
    calls = _spy_run_git(monkeypatch)
    client = _client(monkeypatch, two_repos)
    _get(client)
    _get(client, since=_day(20), type="fix", repo="alpha")

    assert _state() == before
    assert calls and {argv[0] for argv in calls} == {"log"}, calls


def test_timeout_never_removes_a_live_index_lock(two_repos, monkeypatch):
    """A read-only log that times out must leave a lock another git holds."""
    lock = Path(two_repos["alpha"]) / ".git" / "index.lock"
    lock.write_text("")
    monkeypatch.setattr(plugin_api, "ACTIVITY_GIT_TIMEOUT", 0.0001)
    body = _get(_client(monkeypatch, two_repos))
    assert lock.exists(), "the activity feed deleted an index.lock"
    # Whatever timed out is reported, not fatal.
    assert set(body["failed"]) <= {"alpha", "beta"}
