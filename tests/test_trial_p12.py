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
        again = run("init", "--path", str(root), "--only", "seamspec", "--dry-run", monkeypatch=monkeypatch)
        assert f"{ssc.NO_RUNNER}: nothing is proposed until it has one" in again.output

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
        assert not (root / ssc.PYTEST_INI).exists()  # SeamSpec wrote none without the runner
        preset = '\n[runners.pytest]\nharness_dir = ".seamspec/tests"\nconfig_files = [".seamspec/pytest.ini"]\n'
        config.write_text(config.read_text() + preset)  # the person uncomments SeamSpec's preset
        assert ssc.pytest_ini_missing(root)
        done = run("init", "--path", str(root), "--only", "seamspec", monkeypatch=monkeypatch, given="y\n" + "n\n" * 6)
        assert done.exit_code == 0, done.output
        assert len(fake.ran("init")) == 2, done.output  # rerun, so SeamSpec writes its pytest.ini (review P12-T01)
        assert (root / ssc.PYTEST_INI).is_file() and not ssc.pytest_ini_missing(root)
        assert len(fake.ran("propose")) == 2, done.output  # adr-index and changelog
        assert "Not proposed (" not in done.output and "has no pytest runner" not in done.output
        assert "seamspec.runner" not in findings(root)

    def test_steps_switch_to_the_setup_branch_only_when_needed(self, tmp_path: Path, monkeypatch):
        only_git(monkeypatch)
        root = services_only(tmp_path / "mono")
        steps = runner_steps(root)
        assert steps[0] == "git switch -c swerepo-setup main" and EDIT in steps[1]  # from main, not HEAD (P12-T03)
        assert steps[2] == "uv venv" and steps[3].startswith("uv pip install pytest==")
        assert steps[-1] == "swerepo init --only seamspec (in a terminal)"
        subprocess.run(["git", "switch", "-q", "-c", "swerepo-setup"], cwd=root, check=True)
        assert not runner_steps(root)[0].startswith("git switch")  # init carries on there
        subprocess.run(["git", "switch", "-q", "main"], cwd=root, check=True)
        assert runner_steps(root)[0] == "git switch swerepo-setup"  # it exists: never -c again (review P12-T03)
        subprocess.run(["git", "branch", "-q", "-D", "swerepo-setup"], cwd=root, check=True)
        subprocess.run(["git", "switch", "-q", "-c", "my-work"], cwd=root, check=True)
        assert runner_steps(root)[0] == "git switch -c swerepo-setup main"  # never from my-work
        origin = root / ".git/refs/remotes/origin/main"
        origin.parent.mkdir(parents=True)
        origin.write_text(subprocess.run(["git", "rev-parse", "main"], cwd=root, capture_output=True, text=True,
                                         check=True).stdout)  # fmt: skip
        assert runner_steps(root)[0] == "git switch -c swerepo-setup origin/main"  # as init cuts it, fetched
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
        other = tmp_path / "elsewhere-venv"
        other.mkdir()
        monkeypatch.setenv("VIRTUAL_ENV", str(other))  # another environment activated: SeamSpec skips .venv then
        assert not ssc.pytest_reachable(root)
        assert any(step.startswith("uv ") for step in runner_steps(root))  # so the install stays (Copilot on PR #52)

    def test_add_service_on_its_own_branch_leaves_the_runner_until_it_merges(self, tmp_path: Path, monkeypatch, staged):  # noqa: F811
        """Copilot on PR #52: the steps switched to swerepo-setup over add service's uncommitted files."""
        FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = services_only(tmp_path / "mono")
        done = run("init", "--path", str(root), "--only", "docs,ci,seamspec", "--projects", "services/api",
                   monkeypatch=monkeypatch, given="y\ny\n" + "n\n" * 10)  # fmt: skip
        assert done.exit_code == 0, done.output
        commit(root, "setup")  # with the tests' own identity: CI has none (PR #52's first run)
        for args in (["switch", "-q", "main"], ["merge", "-q", "--ff-only", "swerepo-setup"], ["branch", "-q", "-d",
                     "swerepo-setup"]):  # fmt: skip
            subprocess.run(["git", *args], cwd=root, check=True)
        done = run(
            "add", "service", "billing", "--lang", "python", "--path", str(root), "--yes", monkeypatch=monkeypatch
        )
        assert done.exit_code == 0, done.output
        said = next(line for line in done.output.splitlines() if line.startswith("Not proposed ("))
        assert (
            "Once add-service-billing is merged, to add them: git switch main && git pull && "
            "git switch -c swerepo-setup," in said
        )
        before, after = done.output.split("What's left", 1)[1].split("After merging", 1)
        assert "give SeamSpec its pytest runner" not in before and "git switch swerepo-setup" not in before
        assert "give SeamSpec its pytest runner, then propose its hygiene rules:" in after
        assert "git switch main && git pull" in after and "git switch -c swerepo-setup" in after
        found = findings(root)["seamspec.runner"]["message"]
        assert "need, once add-service-billing is merged: git switch main && git pull" in found
        commit(root, "billing")
        assert runner_steps(root)[0] == "git switch -c swerepo-setup main"  # committed: safe to switch at once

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

    def test_the_reason_prefers_seamspecs_own_line_and_names_no_path(self, tmp_path: Path):
        """Review P12-T06: a config error ends in pydantic's details and a link, and SeamSpec's lines may hold paths."""
        stderr = (f"seamspec: invalid .seamspec/config.toml at {tmp_path}/.seamspec/config.toml: 1 validation error\n"
                  "runners.pytest.cmd\n  Field required\n"
                  "    For further information visit https://errors.pydantic.dev/2/v/missing\n")  # fmt: skip
        said = ssc.refused("", stderr, tmp_path)
        assert said.startswith("invalid .seamspec/config.toml at <folder>/.seamspec/config.toml")
        assert str(tmp_path) not in said and str(Path.home()) not in said
        assert len(ssc.refused(json.dumps({"message": "x" * 500}), "")) == 200

    def test_a_folder_named_requirements_txt_is_no_python_project(self, tmp_path: Path):
        (tmp_path / "requirements.txt").mkdir()
        assert not ssc.python_at_root(tmp_path)
        (tmp_path / "requirements-dev.txt").write_text("pytest\n")
        assert ssc.python_at_root(tmp_path)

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

    @pytest.mark.parametrize("field", ["cmd = 42", "config_files = 42", 'cmd = "pytest -c .seamspec/pytest.ini"'])
    def test_a_field_that_isnt_a_list_is_left_to_seamspec(self, tmp_path: Path, field: str):
        """Copilot on PR #52: `cmd = 42` raised TypeError while init planned, before SeamSpec could say why."""
        make(tmp_path, {ssc.CONFIG: f'mode = "enforced"\n[runners.pytest]\n{field}\n'})
        assert ssc.pytest_ini_missing(tmp_path) is False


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
        assert (root / ssc.PYTEST_INI).is_file() and not ssc.pytest_ini_missing(root)

    def test_uncommenting_the_preset_needs_seamspec_init_again_for_its_pytest_ini(self, tmp_path: Path):
        """Review P12-T01, against the real SeamSpec: the preset names `.seamspec/pytest.ini`, which only
        `seamspec init` writes, so `swerepo init --only seamspec` reruns it."""
        root = services_only(tmp_path / "mono")
        self.seamspec_init(root, tmp_path / "home")
        config = root / ssc.CONFIG
        text = config.read_text()
        start = text.index("# [runners.pytest]")
        end = text.index("\n#\n", start)
        block = "\n".join(line[2:] if line.startswith("# ") else line for line in text[start:end].splitlines())
        config.write_text(text[:start] + block + text[end:])
        assert ssc.runner_configured(root) and ssc.pytest_ini_missing(root)
        self.seamspec_init(root, tmp_path / "home")
        assert not ssc.pytest_ini_missing(root)


class TestAddServicePullRequest:
    def test_the_decisions_section_names_the_adr_as_a_step_still_to_take(self, tmp_path: Path, monkeypatch, staged):  # noqa: F811
        """The first trial, finding 4: with SWERepo's pull-request template, `add service`'s description said
        "Its ADR: `swerepo adr new …`", a command where a record belongs, written before the ADR exists."""
        from fake_gh import FakeGh
        from fake_seamspec import no_seamspec

        no_seamspec(monkeypatch)
        FakeGh(tmp_path / "fake-gh", monkeypatch)  # never the real gh, nor the network
        monkeypatch.setattr(cli_module, "_interactive", lambda: False)
        root = git_init(tmp_path / "shop")
        make(root, {"services/api/pyproject.toml": SERVICE})
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "git@github.com:acme/shop.git"], check=True)
        args = ["--projects", "services/api", "--only", "docs,agents,ci,github", "--editors", "none", "--yes"]
        done = CliRunner().invoke(app, ["init", "--path", str(root), *args])
        assert done.exit_code == 0, done.output
        assert (root / ".github/pull_request_template.md").is_file()
        commit(root, "set up")
        done = CliRunner().invoke(app, ["add", "service", "billing", "--lang", "python", "--path", str(root), "--yes"])
        assert done.exit_code == 0, done.output
        body = (root / ".git/swerepo/pr-body.md").read_text()
        decisions = body.split("## Decisions and spec", 1)[1]
        assert 'Its ADR, still to write before merging: `swerepo adr new "Add the billing service"`' in decisions
        assert "Editors:" not in body and "SeamSpec set up" not in body


class TestOwnBranch:
    def test_init_from_a_branch_of_ones_own_says_that_branch_is_left_behind(self, tmp_path: Path, monkeypatch):
        """The second trial, finding 10: `init` always cuts swerepo-setup from the default branch, so an edit committed
        on the branch checked out was silently left out."""
        from fake_seamspec import no_seamspec

        no_seamspec(monkeypatch)
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT})
        commit(root, "start")
        subprocess.run(["git", "-C", str(root), "switch", "-q", "-c", "my-work"], check=True)
        make(root, {"notes.md": "mine\n"})
        commit(root, "my edit")
        done = run("init", "--path", str(root), "--only", "docs", monkeypatch=monkeypatch, given="y\ny\n" + "n\n" * 4)
        assert done.exit_code == 0, done.output
        assert ("You're on my-work: swerepo-setup is cut from main, never from my-work, so what is committed only on "
                "my-work won't be in it.") in done.output  # fmt: skip
        here = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True)
        assert here.stdout.strip() == "swerepo-setup" and not (root / "notes.md").exists()  # as it says: from main

    def test_from_the_default_branch_it_says_nothing_more(self, tmp_path: Path, monkeypatch):
        from fake_seamspec import no_seamspec

        no_seamspec(monkeypatch)
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": ROOT_PROJECT})
        commit(root, "start")
        done = run("init", "--path", str(root), "--only", "docs", monkeypatch=monkeypatch, given="y\n" + "n\n" * 4)
        assert done.exit_code == 0, done.output
        assert "You're on" not in done.output


class TestWording:
    def test_a_login_for_the_security_contact_is_told_github_is_the_word(self):
        """The first trial, finding 1: a GitHub login was refused without saying `github` is the answer for GitHub's
        private reporting."""
        from swerepo.init import contact_problem

        said = contact_problem("@octocat", False)
        assert said is not None and said.startswith("'@octocat' isn't one of the answers.")
        assert "Give 'github' for GitHub's private vulnerability reporting (the word itself, not a login)" in said
        assert contact_problem("github", False) is None and contact_problem("placeholder", False) is None

    def test_a_private_repository_is_never_told_to_give_github(self):
        """Review P12-T04: on a private repository the refusal suggested 'github', which the next answer refused."""
        from swerepo.init import PRIVATE_GITHUB, contact_problem

        said = contact_problem("@octocat", True)
        assert said is not None and "Give 'github'" not in said
        assert "Give an email address, a link (https://…) or 'placeholder' ('github' is only for public" in said
        assert contact_problem("github", True) == PRIVATE_GITHUB

    def test_the_two_words_in_any_case(self, tmp_path: Path, monkeypatch):
        """Review P12-T04: `GitHub` was refused as not one of the answers."""
        from swerepo.init import contact_problem, contact_word

        assert contact_word("GitHub") == "github" and contact_word("Placeholder") == "placeholder"
        assert contact_word("Security@Example.com") == "Security@Example.com"
        assert contact_problem("GitHub", False) is None and contact_problem("PLACEHOLDER", True) is None
        monkeypatch.setattr(cli_module, "repository_private", lambda root: False)
        monkeypatch.setattr(cli_module.typer, "prompt", lambda *args, **kwargs: "GitHub")
        assert cli_module._ask_contact(git_init(tmp_path / "app")) == "github"  # taken at once, as SECURITY.md reads it


class TestNewRepository:
    def build(self, **given):
        from swerepo import reminder

        values = {"command": "init", "default_branch": "main", "branch": "main", "has_commits": False,
                  "github_remote": False, "gh_ready": True, "github_waits": True, "interactive": True,
                  "before_merge": [], "by_hand": [], "asides": []}  # fmt: skip
        return "\n".join(reminder.build(**{**values, **given}).render())

    def test_the_create_command_runs_as_given(self):
        """The first trial, finding 3: `gh repo create --source . --push` has no visibility, which gh requires once
        it's given flags, so the step failed as written."""
        lines = self.build()
        assert "gh repo create --source . --remote origin --private --push" in lines
        assert "gh repo create --source . --push" not in lines and "--public instead of --private" in lines

    def test_github_s_settings_right_after_the_push_before_dependabot_s_first_pull_requests(self):
        """The second trial, finding 9: Dependabot opened four pull requests about a minute after the first push, and
        each failed dependency-review until `init --only github` turned Dependabot alerts (and the graph) on."""
        lines = self.build(dependency_review=True)
        step = "right after the push, before Dependabot's first pull requests run CI: swerepo init --only github"
        assert step in lines
        assert "if Dependabot opened pull requests before that, their dependency-review failed: re-run" in lines
        assert lines.index("gh repo create") < lines.index("right after the push")
        assert "Dependabot's first pull requests" not in self.build()  # no dependency-review in CI: as before
