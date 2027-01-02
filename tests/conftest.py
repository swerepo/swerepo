"""Shared test setup."""

from pathlib import Path

import pytest
from fake_seamspec import no_seamspec
from repo_helpers import CRATE, UV, make

from swerepo import start


@pytest.fixture(autouse=True, scope="session")
def _no_background_git_maintenance():
    """A commit starts `git maintenance run --auto --detach`, whose `.git/objects/maintenance.lock` comes and goes while
    a test lists the repository's files: `snapshot` then failed on macOS in CI. No test's git starts it."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_COUNT", "1")
        patch.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
        patch.setenv("GIT_CONFIG_VALUE_0", "false")
        yield


@pytest.fixture(autouse=True)
def _no_real_seamspec(monkeypatch):
    """No test reaches a real `seamspec` on PATH (its answers depend on the machine); the SeamSpec tests use
    `FakeSeamspec` instead (ADR-20261124-cd64)."""
    no_seamspec(monkeypatch)


@pytest.fixture(autouse=True)
def _not_in_github_actions(monkeypatch):
    """The suite runs the same on a person's machine and in SWERepo's own CI: no `GITHUB_*` variable of the runner's
    (its pull request's labels among them) reaches `check --ci` (review P11-D14). Tests of that case set their own."""
    for name in ("GITHUB_ACTIONS", "GITHUB_EVENT_PATH", "GITHUB_EVENT_NAME"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def unreleased(monkeypatch):
    """SWERepo as an unreleased build, whatever version the package is now: no `governance` job, no privacy workflow
    without `--with-governance`. Tests of that case ask for it, so a release changes no test (review P8-D03)."""
    import swerepo

    monkeypatch.setattr(swerepo, "__version__", "0.1.0.dev0")


@pytest.fixture
def staged(monkeypatch):
    """Every starter staged without its tools: the files `uv init` and `uv add` would leave, or Go's, or Cargo's, or
    SWERepo's own for TypeScript."""

    def stage(root: Path, step: start.Step, staging: Path) -> None:
        module = start._module_name(step.name)
        if step.start.stack == "python":
            make(staging, {"pyproject.toml": UV.format(name=step.name) + '[dependency-groups]\ndev = ["pytest"]\n',
                           f"src/{module}/__init__.py": "def main():\n    print('hi')\n",
                           f"tests/test_{module}.py": start.PYTHON_TEST.format(module=module)})  # fmt: skip
            if not step.join:
                make(staging, {"uv.lock": "version = 1\n"})
        elif step.start.stack == "go":
            make(staging, {"go.mod": f"module {step.module}\n\ngo 1.24\n", "main.go": "package main\n",
                           "main_test.go": start.GO_TEST})  # fmt: skip
        elif step.start.stack == "typescript":
            make(staging, start.node_files(step))
            if not step.join:
                make(staging, {"package-lock.json": '{"lockfileVersion": 3}\n'})
        else:
            make(staging, {"Cargo.toml": CRATE.format(name=step.name), "src/main.rs": start.RUST_MAIN})
            if not step.join:
                make(staging, {"Cargo.lock": "version = 4\n"})

    monkeypatch.setattr(start, "_stage", stage)
    monkeypatch.setattr(start, "_settle", lambda root, step: None)
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    return stage
