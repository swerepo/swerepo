"""The third blank-repository trial (2026-12-09, a monorepo of Python, Go and Rust services with nothing at the root):
steps `init` took or left without saying so, and findings `check` gave that nobody could act on."""

import json
import subprocess
from pathlib import Path

import pytest
from fake_gh import FakeGh
from fake_seamspec import FakeSeamspec, no_seamspec
from repo_helpers import commit, git_init, make
from test_phase12_start import staged  # noqa: F401 (the fixture: starters without uv, go or cargo)
from test_trial_p12 import ROOT_PROJECT, SERVICE, findings, run, services_only
from typer.testing import CliRunner

from swerepo import cli as cli_module
from swerepo import seamspec_component as ssc
from swerepo.cli import app
from swerepo.state import State

PRESET = '\n[runners.pytest]\nharness_dir = ".seamspec/tests"\nconfig_files = [".seamspec/pytest.ini"]\n'
RUNNER_ERROR = {"ok": False, "findings": [{"check": "runner config", "level": "error", "message": "missing"}]}
SETTINGS_STEP = "apply GitHub's settings (rulesets, merge settings, Dependabot and the security settings)"


def left(output: str) -> str:
    return output.split("What's left", 1)[1]


class TestGitInitIsInThePlan:
    """Finding a: the start path ran `git init` after "Apply?" without having listed it."""

    ARGS = ("--only", "docs,ci", "--start", "services/api=python")

    def test_the_start_lines_name_it_first(self, tmp_path: Path, monkeypatch, staged):  # noqa: F811
        no_seamspec(monkeypatch)
        root = tmp_path / "shop"
        root.mkdir()
        done = run("init", "--path", str(root), *self.ARGS, monkeypatch=monkeypatch, given="n\n" * 4)
        assert done.exit_code == 0, done.output
        lines = done.output.splitlines()
        assert lines[lines.index("Start") + 1].strip().startswith("git init"), done.output
        assert "Nothing applied." in done.output and not (root / ".git").exists()

    def test_dry_run_names_it_in_text_and_json(self, tmp_path: Path, monkeypatch, staged):  # noqa: F811
        no_seamspec(monkeypatch)
        root = tmp_path / "shop"
        root.mkdir()
        args = ["init", "--path", str(root), *self.ARGS, "--dry-run"]
        assert "  git init" in CliRunner().invoke(app, args).output
        said = json.loads(CliRunner().invoke(app, [*args, "--json"]).output)
        assert said["start"][0].startswith("git init") and len(said["start"]) == 2
        assert list(root.iterdir()) == []

    def test_a_git_repository_is_not_told_so(self, tmp_path: Path, monkeypatch, staged):  # noqa: F811
        no_seamspec(monkeypatch)
        root = git_init(tmp_path / "shop")
        done = CliRunner().invoke(app, ["init", "--path", str(root), *self.ARGS, "--dry-run"])
        assert done.exit_code == 0 and "git init" not in done.output


class TestThePlansStateLine:
    """Finding b: the plan listed the components without SeamSpec, and .swerepo.toml then recorded it."""

    def state_line(self, output: str) -> str:
        return next(line for line in output.splitlines() if "components: " in line)

    def test_it_says_seamspec_is_recorded_once_set_up(self, tmp_path: Path, monkeypatch):
        FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = services_only(tmp_path / "mono")
        done = run("init", "--path", str(root), "--only", "docs,seamspec", monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        assert self.state_line(done.output).endswith("(components: docs, and seamspec once it is set up)")
        assert State.load(root).components == ["docs", "seamspec"]

    def test_without_seamspec_the_line_is_as_before(self, tmp_path: Path, monkeypatch):
        no_seamspec(monkeypatch)
        root = services_only(tmp_path / "mono")
        done = run("init", "--path", str(root), "--only", "docs", monkeypatch=monkeypatch, given="y\n" + "n\n" * 4)
        assert done.exit_code == 0, done.output
        assert self.state_line(done.output).endswith("(components: docs)")


class TestSeamspecsTestsWithoutARootProject:
    """Finding c: "? no linter found to check for .seamspec", which nobody could resolve: each service's linter runs in
    the service's own folder and never reads the root's .seamspec."""

    def excluded(self, root: Path) -> dict:
        done = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "ci", "--json"])
        return {f["item"]: f for f in json.loads(done.output)["findings"]}["ci.seamspec-excluded"]

    def set_up(self, root: Path, monkeypatch, *args: str) -> None:
        no_seamspec(monkeypatch)
        done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--yes", *args])
        assert done.exit_code == 0, done.output
        make(root, {ssc.CONFIG: 'mode = "enforced"\n'})

    def test_listed_python_services_only(self, tmp_path: Path, monkeypatch):
        root = services_only(tmp_path / "mono")
        self.set_up(root, monkeypatch, "--projects", "services/api")
        found = self.excluded(root)
        assert found["status"] == "ok" and "own folder" in found["message"], found

    def test_a_root_linter_that_would_read_it_is_still_named(self, tmp_path: Path, monkeypatch):
        root = services_only(tmp_path / "mono")
        make(root, {"ruff.toml": "line-length = 100\n"})
        self.set_up(root, monkeypatch, "--projects", "services/api")
        assert self.excluded(root)["status"] == "missing"

    def test_a_root_python_project_without_a_linter_is_still_a_question(self, tmp_path: Path, monkeypatch):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT, "services/api/pyproject.toml": SERVICE})
        commit(root, "start")
        self.set_up(root, monkeypatch, "--projects", "services/api")
        make(root, {"pyproject.toml": ROOT_PROJECT})  # without the ruff settings init added
        assert self.excluded(root)["status"] != "ok"

    def test_a_root_python_project_ci_cant_install_is_still_a_question(self, tmp_path: Path, monkeypatch):
        """Copilot on PR #63: a Pipfile makes the root a Python project, though CI gives it no jobs of its own."""
        root = services_only(tmp_path / "mono")
        make(root, {"Pipfile": "[packages]\n", "app.py": "print('hi')\n"})
        self.set_up(root, monkeypatch, "--projects", "services/api")
        assert self.excluded(root)["status"] == "unknown"


class TestTheRunnersMissingFile:
    """Finding e: with the runner uncommented, `check` said "fix what seamspec doctor reports", although the one fix is
    a SWERepo command."""

    def with_runner(self, tmp_path: Path, monkeypatch, doctor: dict) -> Path:
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        fake.set("doctor", doctor)
        root = services_only(tmp_path / "mono")
        make(root, {ssc.CONFIG: 'mode = "enforced"\n' + PRESET})
        return root

    def test_check_names_the_command_that_writes_it(self, tmp_path: Path, monkeypatch):
        root = self.with_runner(tmp_path, monkeypatch, RUNNER_ERROR)
        found = findings(root)
        assert ssc.PYTEST_INI in found["seamspec.pytest-ini"]["message"]
        assert "swerepo init --only seamspec" in found["seamspec.pytest-ini"]["message"]
        assert found["seamspec.pytest-ini"]["blocking"] is True  # as the doctor's error was
        assert "seamspec.doctor" not in found
        text = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "seamspec"]).output
        assert "fix what seamspec doctor reports" not in text

    def test_the_doctors_other_errors_are_still_named(self, tmp_path: Path, monkeypatch):
        also = {"check": "ledger", "level": "error", "message": "broken"}
        doctor = {"ok": False, "findings": [*RUNNER_ERROR["findings"], also]}
        found = findings(self.with_runner(tmp_path, monkeypatch, doctor))
        assert "seamspec.pytest-ini" in found
        assert "error in ledger" in found["seamspec.doctor"]["message"]
        assert "runner config" not in found["seamspec.doctor"]["message"]

    def test_another_runner_error_stays_seamspecs_to_explain(self, tmp_path: Path, monkeypatch):
        root = self.with_runner(tmp_path, monkeypatch, RUNNER_ERROR)
        make(root, {ssc.PYTEST_INI: "[pytest]\n"})
        found = findings(root)
        assert "error in runner config" in found["seamspec.doctor"]["message"] and "seamspec.pytest-ini" not in found


class TestGithubsStepAfterOnlySeamspec:
    """Finding f: What's left after `init --only seamspec` left out GitHub's settings, so following the latest list
    alone skipped the rulesets."""

    def set_up(self, root: Path, monkeypatch, components: str) -> str:
        done = run("init", "--path", str(root), "--only", components, "--yes",
                   monkeypatch=monkeypatch)  # fmt: skip
        assert done.exit_code == 0, done.output
        done = run("init", "--path", str(root), "--only", "seamspec", monkeypatch=monkeypatch, given="y\n" + "n\n" * 8)
        assert done.exit_code == 0, done.output
        return left(done.output)

    def new_repository(self, tmp_path: Path) -> Path:
        return make(git_init(tmp_path / "app"), {"pyproject.toml": ROOT_PROJECT})

    def test_a_new_repository_is_told_to_apply_them_after_the_push(self, tmp_path: Path, monkeypatch):
        FakeGh(tmp_path / "fake-gh", monkeypatch)  # never the real gh, nor the network
        FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        said = self.set_up(self.new_repository(tmp_path), monkeypatch, "docs,ci,github")
        assert f"{SETTINGS_STEP}, right after the push" in said, said
        assert said.index("gh repo create") < said.index(SETTINGS_STEP)

    def test_a_repository_without_the_github_component_is_not(self, tmp_path: Path, monkeypatch):
        FakeGh(tmp_path / "fake-gh", monkeypatch)  # never the real gh, nor the network
        FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        assert SETTINGS_STEP not in self.set_up(self.new_repository(tmp_path), monkeypatch, "docs,ci")

    def test_one_already_on_github_is_left_to_check(self, tmp_path: Path, monkeypatch):
        """Pushed, its settings may be applied: a run without the github component hasn't looked, so it doesn't say."""
        FakeGh(tmp_path / "fake-gh", monkeypatch)
        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = self.new_repository(tmp_path)
        monkeypatch.setattr(cli_module, "_interactive", lambda: False)
        done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "docs,ci,github",
                                        "--yes"])  # fmt: skip
        assert done.exit_code == 0, done.output
        commit(root, "set up")
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "git@github.com:acme/app.git"], check=True)
        done = run(
            "init", "--path", str(root), "--only", "seamspec", monkeypatch=monkeypatch, given="y\ny\n" + "n\n" * 8
        )
        assert done.exit_code == 0, done.output
        assert fake.ran("init") and SETTINGS_STEP not in done.output, done.output


class TestTheSpecsServicesList:
    """Finding g: `add service` said the root spec needs the new service in its Services list only as a note in the
    plan, so it was missed."""

    @pytest.mark.parametrize("as_json", [False, True])
    def test_whats_left_asks_for_the_line(self, tmp_path: Path, monkeypatch, staged, as_json: bool):  # noqa: F811
        no_seamspec(monkeypatch)
        monkeypatch.setattr(cli_module, "_interactive", lambda: False)
        root = services_only(tmp_path / "mono")
        done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "docs,ci",
                                        "--projects", "services/api", "--service-docs", "--yes"])  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "Services list" not in left(done.output)  # the spec init writes lists it already
        commit(root, "set up")
        args = ["add", "service", "gateway", "--lang", "python", "--path", str(root), "--yes"]
        done = CliRunner().invoke(app, [*args, "--json"] if as_json else args)
        assert done.exit_code == 0, done.output
        if as_json:
            steps = json.loads(done.output)["next"]["before_merge"]
        else:
            steps = [line.strip() for line in left(done.output).splitlines()]
        (step,) = [s for s in steps if "Services list" in s]
        assert "SPEC.md" in step and step.endswith("- [`services/gateway`](services/gateway/SPEC.md)")

    @pytest.mark.parametrize("listed", [False, True])
    def test_the_link_starts_from_the_specs_own_folder(self, tmp_path: Path, monkeypatch, staged, listed: bool):  # noqa: F811
        """Copilot on PR #63: from docs/SPEC.md, `services/gateway/SPEC.md` leads to docs/services/gateway/SPEC.md. A
        link that is right from there also counts as listed."""
        no_seamspec(monkeypatch)
        monkeypatch.setattr(cli_module, "_interactive", lambda: False)
        root = services_only(tmp_path / "mono")
        line = "- [`services/gateway`](../services/gateway/SPEC.md)"
        make(root, {"docs/SPEC.md": f"# Shop\n\n## Services\n\n{line + ': the gateway' if listed else ''}\n"})
        args = ["--only", "docs,ci", "--projects", "services/api", "--service-docs", "--yes"]
        done = CliRunner().invoke(app, ["init", "--path", str(root), *args])
        assert done.exit_code == 0, done.output
        assert State.load(root).adopted["spec"] == "docs/SPEC.md"
        commit(root, "set up")
        done = CliRunner().invoke(app, ["add", "service", "gateway", "--lang", "python", "--path", str(root), "--yes"])
        assert done.exit_code == 0, done.output
        steps = [s.strip() for s in left(done.output).splitlines() if "Services list" in s]
        assert steps == [] if listed else (len(steps) == 1 and steps[0].endswith(line)), steps
        if not listed:
            assert (
                root / "docs" / line.split("](")[1].rstrip(")")
            ).resolve() == root.resolve() / "services/gateway/SPEC.md"
