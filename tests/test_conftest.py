"""The shared test setup (`conftest.py`) does what it says."""

from pathlib import Path

from repo_helpers import commit, git_init, make


def test_a_commit_in_a_test_starts_no_background_maintenance(tmp_path: Path, monkeypatch):
    trace = tmp_path / "trace.txt"
    root = git_init(tmp_path / "app")
    make(root, {"README.md": "# app\n"})
    monkeypatch.setenv("GIT_TRACE", str(trace))
    commit(root, "start")
    assert "commit" in trace.read_text()  # the trace did record the commit
    assert "git maintenance" not in trace.read_text() and "git gc" not in trace.read_text()
