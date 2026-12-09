"""Rule: SWERepo starts a project only when asked, never under --dry-run, and a second run has nothing to do
(ADR-20261208-4d3b, change F; SWEREPO-SPEC §7, §10). In a git repository with no project, `init --yes` starts none and
says how (`--start`); `init --dry-run --start …` and `init --start …` without a terminal and without `--yes` change
nothing (names, sizes, modification times and contents, `.git` included), the latter exiting 2. `init --yes --start
services/billing=rust` starts the service and lists it, and the ruleset it writes requires ci-ok; then `init --yes`,
and the same `--start` again, say "Nothing to do." and change nothing, and a start naming another stack there is
refused (exit 2) with nothing changed. Every component but SeamSpec runs, github and security included (review
P12-F07). The starters' tools are stood in for by the files they leave, and `gh` by one that always fails, so no
network is needed."""

import json
import os
import subprocess
import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swerepo import start
from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
ONLY = ["--only", "docs,agents,ci,security,github", "--editors", "none", "--code-owner", "none", "--no-copilot-review"]
MANIFESTS = ("pyproject.toml", "go.mod", "Cargo.toml")


@pytest.fixture
def no_tools(monkeypatch, tmp_path_factory):
    stub = tmp_path_factory.mktemp("bin")  # no GitHub here: gh always fails, offline
    (stub / "gh").write_text("#!/bin/sh\nexit 1\n")
    (stub / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ.get('PATH', '')}")

    def stage(root: Path, step, staging: Path) -> None:
        name = step.start.folder.rsplit("/", 1)[-1]
        files = {"Cargo.toml": f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n',
                 "src/main.rs": "fn main() {}\n#[test]\nfn works() {}\n", "Cargo.lock": "version = 4\n"}  # fmt: skip
        if step.start.stack == "go":
            files = {"go.mod": f"module {step.module}\n\ngo 1.24\n", "main_test.go": "package main\n"}
        for rel, text in files.items():
            (staging / rel).parent.mkdir(parents=True, exist_ok=True)
            (staging / rel).write_text(text)

    monkeypatch.setattr(start, "_stage", stage)
    monkeypatch.setattr(start, "_settle", lambda root, step: None)
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{stack}")


def _snapshot(root: Path) -> dict[str, tuple]:
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes() if p.is_file()
            else None) for p in root.rglob("*")}  # fmt: skip


def _init(root: Path, *args: str):
    return CliRunner().invoke(app, ["init", "--path", str(root), *args, *ONLY])


def test_a_project_is_started_only_when_asked_and_never_twice(tmp_path: Path, no_tools):
    root = tmp_path / "shop"
    root.mkdir()
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    before = _snapshot(root)
    no_terminal = "nothing started: run it in a terminal to answer, or with --yes"
    for args, code, says in ((["--dry-run", "--start", "services/billing=rust"], 0, "start services/billing (Rust)"),
                             (["--start", "rust"], 2, no_terminal)):  # fmt: skip
        done = _init(root, *args)
        assert done.exit_code == code and says in done.output, (args, done.output)
        assert _snapshot(root) == before, args
    done = _init(root, "--yes")
    assert done.exit_code == 0, done.output
    assert "--start" in done.output
    assert not any(p.name in MANIFESTS for p in root.rglob("*"))
    done = _init(root, "--yes", "--start", "services/billing=rust")
    assert done.exit_code == 0, done.output
    assert (root / "services/billing/Cargo.toml").is_file()
    state = tomllib.loads((root / ".swerepo.toml").read_text())
    assert state["projects"]["listed"] == ["services/billing"]
    ruleset = json.loads((root / ".github/swerepo/ruleset.json").read_text())
    checks = [r for r in ruleset["rules"] if r["type"] == "required_status_checks"]
    assert len(checks) == 1  # one rule of required checks, holding ci-ok alone
    assert [c["context"] for c in checks[0]["parameters"]["required_status_checks"]] == ["ci-ok"]
    after = _snapshot(root)
    for args in (["--yes"], ["--yes", "--start", "services/billing=rust"]):
        done = _init(root, *args)
        assert done.exit_code == 0 and "Nothing to do." in done.output, (args, done.output)
        assert _snapshot(root) == after, args
    done = _init(root, "--yes", "--start", "services/billing=go")
    assert done.exit_code == 2 and "services/billing holds a Rust project, not Go" in done.output, done.output
    assert _snapshot(root) == after
