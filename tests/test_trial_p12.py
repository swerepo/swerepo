"""The blank-repository trials of Phase 12 (2026-12-09): SeamSpec in a repository without a Python project at its root.

`seamspec init` (0.1.3) sets its pytest runner up only for a `pyproject.toml`, `setup.py`, `setup.cfg` or
`requirements*.txt` at the root, and has no option to ask for one; without it, `seamspec propose` refuses every hygiene
rule ("unknown runner 'pytest'"). SWERepo says so once, with the steps that add the runner, instead of four bare
failures and a `check` that suggests the command that just failed.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import cli as cli_module
from swerepo import seamspec_component as ssc
from swerepo.cli import app
from swerepo.init import runner_steps
from swerepo.state import State

SERVICE = '[project]\nname = "api"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
ROOT_PROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
EDIT = "uncomment the [runners.pytest] table"


def run(*args: str, monkeypatch, given: str | None = None):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    return CliRunner().invoke(app, list(args), input=given)


def services_only(root: Path) -> Path:
    """A monorepo of services with nothing at the root, as `init`'s start menu makes one."""
    git_init(root)
    make(root, {"services/api/pyproject.toml": SERVICE, "services/api/uv.lock": "version = 1\n",
                "services/api/tests/test_api.py": "def test_api():\n    assert True\n"})  # fmt: skip
    commit(root, "start")
    return root


def only_git(monkeypatch) -> None:
    """PATH with git's folder only, so no pytest on it (unless it sits beside git, which the test then says)."""
    git = shutil.which("git")
    assert git is not None
    folder = str(Path(git).parent)
    assert shutil.which("pytest", path=folder) is None, f"pytest is beside git in {folder}"
    monkeypatch.setenv("PATH", folder)
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)


def findings(root: Path) -> dict[str, dict]:
    done = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "seamspec", "--json"])
    return {f["item"]: f for f in json.loads(done.output)["findings"]}


class TestNoRunner:
    def test_init_proposes_nothing_says_why_once_and_lists_the_steps(self, tmp_path: Path, monkeypatch):
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = services_only(tmp_path / "mono")
        done = run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        assert fake.ran("init") and not fake.ran("propose") and not fake.ran("verify")
        assert "seamspec propose failed" not in done.output
        said = [line for line in done.output.splitlines() if line.startswith("Not proposed (")]
        assert len(said) == 1, done.output
        assert "hygiene/adr-index" in said[0] and "hygiene/changelog" in said[0]  # the rules docs gives a subject
        assert ssc.NO_RUNNER in said[0] and EDIT in said[0] and "swerepo init --only seamspec" in said[0]
        left = done.output.split("What's left", 1)[1]
        assert "give SeamSpec its pytest runner, then propose its hygiene rules:" in left
        assert EDIT in left and "swerepo init --only seamspec (in a terminal)" in left
        assert "Review the proposed rules now" not in done.output
        state = State.load(root)
        assert state is not None and "seamspec" in state.components  # SeamSpec is set up: only its rules wait

    def test_check_names_the_runner_instead_of_the_command_that_failed(self, tmp_path: Path, monkeypatch):
        FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = services_only(tmp_path / "mono")
        done = run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        found = findings(root)
        rules = [f for item, f in found.items() if item.startswith("seamspec.hygiene.")]
        assert rules and all(f["message"].endswith("not proposed: SeamSpec has no pytest runner") for f in rules)
        assert not any("swerepo init --only seamspec)" in f["message"] for f in rules)
        runner = found["seamspec.runner"]
        assert runner["status"] == "missing" and runner["blocking"] is False
        assert runner["message"].startswith(ssc.NO_RUNNER)
        assert EDIT in runner["message"] and "git switch" not in runner["message"]  # init left it on swerepo-setup
        assert runner["message"].endswith("swerepo init --only seamspec (in a terminal)")

    def test_the_steps_work_once_the_runner_is_on(self, tmp_path: Path, monkeypatch):
        """The steps as check gives them: on swerepo-setup, the runner uncommented, `init --only seamspec` proposes
        every rule, and check no longer names the runner."""
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = services_only(tmp_path / "mono")
        run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch, given="y\ny\n" + "n\n" * 4)
        config = root / ssc.CONFIG
        config.write_text(config.read_text() + '\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n')
        done = run("init", "--path", str(root), "--only", "seamspec", monkeypatch=monkeypatch, given="y\n" + "n\n" * 6)
        assert done.exit_code == 0, done.output
        assert len(fake.ran("propose")) == 2, done.output  # adr-index and changelog
        assert "Not proposed (" not in done.output and "has no pytest runner" not in done.output
        assert "seamspec.runner" not in findings(root)

    def test_steps_switch_to_the_setup_branch_only_when_needed(self, tmp_path: Path, monkeypatch):
        only_git(monkeypatch)
        root = services_only(tmp_path / "mono")
        steps = runner_steps(root)
        assert steps[0] == "git switch -c swerepo-setup" and EDIT in steps[1]
        assert steps[2] == "uv venv" and steps[3].startswith("uv pip install pytest==")
        assert steps[-1] == "swerepo init --only seamspec (in a terminal)"
        subprocess.run(["git", "switch", "-q", "-c", "swerepo-setup"], cwd=root, check=True)
        assert not runner_steps(root)[0].startswith("git switch")  # init carries on there
        fresh = git_init(tmp_path / "fresh")  # no commits: init writes where it is
        assert EDIT in runner_steps(fresh)[0]

    def test_steps_leave_out_the_install_when_pytest_is_there(self, tmp_path: Path, monkeypatch):
        only_git(monkeypatch)
        root = services_only(tmp_path / "mono")
        pytest_bin = root / ".venv/bin/pytest"
        pytest_bin.parent.mkdir(parents=True)
        pytest_bin.write_text("#!/bin/sh\n")
        pytest_bin.chmod(0o755)
        assert not any(step.startswith("uv ") for step in runner_steps(root))

    def test_a_root_python_project_still_proposes(self, tmp_path: Path, monkeypatch):
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT, "uv.lock": "version = 1\n"})
        commit(root, "start")
        done = run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        assert fake.ran("propose") and "Not proposed (" not in done.output
        assert "seamspec.runner" not in findings(root)


class TestSeamspecsReason:
    def test_a_refused_proposal_shows_seamspecs_own_reason(self, tmp_path: Path, monkeypatch):
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        fake.set("propose_says", "harness_code is empty")
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT, "uv.lock": "version = 1\n"})
        commit(root, "start")
        done = run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "hygiene/adr-index: not proposed (seamspec propose failed: harness_code is empty)" in done.output

    def test_left_out_only_without_a_python_project_at_the_root(self, tmp_path: Path):
        """The one case SeamSpec 0.1 skips the runner: elsewhere a config without it is the person's edit, and
        SeamSpec's refusal (with its reason) says so."""
        make(tmp_path, {ssc.CONFIG: 'mode = "enforced"\n'})
        assert ssc.runner_left_out(tmp_path)
        for name in ("pyproject.toml", "setup.py", "setup.cfg", "requirements-dev.txt"):
            (tmp_path / name).write_text("")
            assert not ssc.runner_left_out(tmp_path), name
            (tmp_path / name).unlink()
        (tmp_path / ssc.CONFIG).write_text('mode = "enforced"\n[runners.pytest]\n')
        assert not ssc.runner_left_out(tmp_path)
        (tmp_path / ssc.CONFIG).unlink()
        assert not ssc.runner_left_out(tmp_path)  # SeamSpec not set up: nothing to say yet

    @pytest.mark.parametrize(
        ("stdout", "stderr", "said"),
        [
            ('{"error": "invalid", "message": "unknown runner \'pytest\';\\n configured: none"}', "",
             "unknown runner 'pytest'; configured: none"),
            ("", "Traceback\nseamspec: not a SeamSpec repository\n", "not a SeamSpec repository"),
            ("", "", ""),
        ],
    )  # fmt: skip
    def test_the_reason_is_one_line(self, stdout: str, stderr: str, said: str):
        assert ssc.refused(stdout, stderr) == said

    def test_runner_configured_reads_only_the_table(self, tmp_path: Path):
        config = tmp_path / ssc.CONFIG
        assert ssc.runner_configured(tmp_path)  # no file: SeamSpec says so itself
        make(tmp_path, {ssc.CONFIG: 'mode = "enforced"\n# [runners.pytest]\n# cmd = ["pytest"]\n'})
        assert not ssc.runner_configured(tmp_path)
        config.write_text('mode = "enforced"\n[runners.vitest]\ncmd = ["npx"]\n')
        assert not ssc.runner_configured(tmp_path)
        config.write_text('mode = "enforced"\n[runners.pytest]\ncmd = ["pytest"]\n')
        assert ssc.runner_configured(tmp_path)
        config.write_text("mode = \n")
        assert ssc.runner_configured(tmp_path)  # unreadable: SeamSpec says so itself


@pytest.mark.skipif(shutil.which("seamspec") is None, reason="needs the real seamspec on PATH")
class TestTheRealSeamspec:
    """The fake's runner detection checked against the real SeamSpec: why Phase 12's tests, which use the fake, missed
    the trial's finding. Runs SeamSpec's own `init`, without a terminal, with its machine state kept in tmp_path."""

    def seamspec_init(self, root: Path, home: Path) -> None:
        env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
               "XDG_DATA_HOME": str(home / ".local/share"), "XDG_STATE_HOME": str(home / ".local/state")}  # fmt: skip
        found = shutil.which("seamspec")
        assert found is not None
        done = subprocess.run([found, "init", "--mode", "enforced", "--no-plugin", "--no-ci", "--hosts", "none"],
                              cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=120, check=False)  # fmt: skip
        assert done.returncode == 0, done.stdout + done.stderr

    def test_no_runner_without_a_root_python_project(self, tmp_path: Path):
        root = services_only(tmp_path / "mono")
        self.seamspec_init(root, tmp_path / "home")
        assert not ssc.runner_configured(root)

    def test_a_runner_with_a_root_python_project(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT})
        commit(root, "start")
        self.seamspec_init(root, tmp_path / "home")
        assert ssc.runner_configured(root)
