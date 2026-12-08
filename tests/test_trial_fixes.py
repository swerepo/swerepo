"""Review P8-T (CODE_REVIEW.md): five fixes found by setting up a fresh repository end to end."""

import datetime
import json
import stat
from pathlib import Path

import pytest
from fake_gh import FakeGh
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import cli as cli_module
from swerepo import pullrequest
from swerepo import seamspec_component as ssc
from swerepo.check import run_check
from swerepo.cli import app
from swerepo.init import NOTE, PVR_NOTE, PVR_STEP, install_runner, make_plan, seamspec_steps

TODAY = datetime.date(2026, 12, 2)
PYPROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
SLUG = "acme/app"
RUNNER = '[runners.pytest]\ncmd = ["pytest", "-q"]\n'


def run(*args: str, terminal: bool = False, monkeypatch=None, given: str | None = None):
    if monkeypatch is not None:
        monkeypatch.setattr(cli_module, "_interactive", lambda: terminal)
    return CliRunner().invoke(app, list(args), input=given)


def executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class TestChange1TheRunner:
    def seamspec(self, root: Path, runners: str = RUNNER) -> Path:
        make(root, {".seamspec/config.toml": 'mode = "enforced"\n' + runners})
        return root

    def test_no_pytest_runner_table_means_seamspec_says_so_itself(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        assert ssc.runner_found(self.seamspec(tmp_path, ""))

    def test_found_in_the_projects_venv_without_path(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        monkeypatch.delenv("VIRTUAL_ENV", raising=False)
        root = self.seamspec(tmp_path)
        assert not ssc.runner_found(root)
        executable(root / ".venv/bin/pytest")
        assert ssc.runner_found(root)

    def test_an_activated_virtualenv_hides_the_projects_venv(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "elsewhere"))
        root = self.seamspec(tmp_path / "app")
        executable(root / ".venv/bin/pytest")
        assert not ssc.runner_found(root)  # as SeamSpec 0.1.2 looks: the activated one's PATH, not .venv

    def test_an_empty_virtual_env_in_the_runners_env_turns_an_activated_one_off(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "elsewhere"))  # inherited, as SeamSpec would see it
        root = self.seamspec(tmp_path / "app", RUNNER + '[runners.pytest.env]\nVIRTUAL_ENV = ""\n')
        executable(root / ".venv/bin/pytest")
        assert ssc.runner_found(root)  # SeamSpec merges the runner's env over the inherited one (Copilot on PR #29)

    def test_on_path(self, tmp_path: Path, monkeypatch):
        executable(tmp_path / "bin/pytest")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert ssc.runner_found(self.seamspec(tmp_path / "app"))

    def test_a_command_with_a_path_is_read_from_the_root(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        root = self.seamspec(tmp_path, '[runners.pytest]\ncmd = ["tools/pytest"]\n')
        assert not ssc.runner_found(root)
        executable(root / "tools/pytest")
        assert ssc.runner_found(root)

    def test_other_runners_are_never_looked_at(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        monkeypatch.delenv("VIRTUAL_ENV", raising=False)
        root = self.seamspec(tmp_path, RUNNER + '[runners.vitest]\ncmd = ["npx", "vitest"]\n')
        executable(root / ".venv/bin/pytest")
        assert ssc.runner_found(root)

    @pytest.mark.parametrize(
        ("files", "said"),
        [
            ({"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n"}, ["uv sync"]),
            ({"pyproject.toml": PYPROJECT}, ["uv sync"]),  # a uv project before its first lock
            (
                {"pyproject.toml": '[project]\nname = "app"\n', "uv.lock": "version = 1\n"},
                ["uv add --dev pytest", "uv sync"],
            ),
            # a pip project: CI's own install, then pytest (ADR-20261207-7a95, change B)
            ({"setup.py": "\n"}, ["uv venv", "uv pip install -e .", "uv pip install pytest"]),
            (  # a monorepo of services with nothing at the root (review P10-F06): a .venv as CI's seamspec job makes
                {"services/a/pyproject.toml": PYPROJECT},
                ["uv venv", "uv pip install pytest==9.2.0 pytest-xdist==3.8.0"],
            ),
            (  # Poetry: its environment kept in the project, where SeamSpec looks
                {"pyproject.toml": "[tool.poetry]\nname = 'app'\n", "poetry.lock": ""},
                [
                    "poetry add --group dev pytest",
                    "poetry config virtualenvs.in-project true --local",
                    "poetry install",
                ],
            ),
            (  # uv sync leaves the dev group out (Copilot on PR #29)
                {"pyproject.toml": PYPROJECT + "[tool.uv]\ndefault-groups = []\n", "uv.lock": "version = 1\n"},
                ["uv add --dev pytest", 'add "dev" to [tool.uv] default-groups', "uv sync"],
            ),
        ],
    )
    def test_what_installs_pytest(self, tmp_path: Path, files: dict[str, str], said: list[str]):
        make(tmp_path, files)
        assert install_runner(tmp_path) == said

    def test_without_the_runner_no_verify_and_no_review(self, tmp_path: Path, monkeypatch):
        from fake_seamspec import FakeSeamspec

        fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n"})
        commit(root, "start")
        monkeypatch.setattr(ssc, "runner_found", lambda root: False)
        done = run("init", "--path", str(root), "--only", "docs,seamspec", terminal=True, monkeypatch=monkeypatch,
                   given="y\ny\n" + "n\n" * 4)  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "Review the proposed rules now" not in done.output
        assert not fake.ran("verify") and not fake.ran("review")
        assert ("Not verified here: SeamSpec's tests need pytest, which isn't installed here yet: uv sync && "
                "seamspec review && seamspec spec --out docs/EARNED_SPEC.md") in done.output  # fmt: skip
        left = done.output.split("What's left", 1)[1]
        assert (
            "1. approve SeamSpec's rules, then refresh the earned spec:\n       uv sync\n       seamspec review\n"
            "       seamspec spec --out docs/EARNED_SPEC.md"
        ) in left  # one command a line (trials after #41)
        assert left.count("seamspec review") == 1  # said once, never twice (P8-T03)


class TestChange2TheEarnedSpec:
    def proposed(self, root: Path) -> None:
        rule = json.dumps({"id": "inv_00000001", "status": "PROPOSED", "title": "x"})
        make(root, {".seamspec/config.toml": 'mode = "enforced"\n', ".seamspec/invariants/inv_00000001.json": rule})

    def test_check_says_to_refresh_the_earned_spec_after_the_review(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        self.proposed(root)
        found = {f.item: f for f in run_check(root, only=["seamspec"]).findings}["seamspec.waiting"]
        assert found.message == (
            "1 proposal(s) waiting for your review: seamspec review && seamspec spec --out docs/EARNED_SPEC.md"
        )

    def test_a_github_only_run_never_adds_the_seamspec_step(self, tmp_path: Path):
        from swerepo.init import Plan

        root = git_init(tmp_path / "app")
        self.proposed(root)
        plan = Plan("app", ["github"], [], False)
        lines = cli_module._reminder(plan, root, None, interactive=True, declined=False).before
        assert not [line for line in lines if "seamspec" in line]
        plan.components = ["seamspec"]
        lines = cli_module._reminder(plan, root, None, interactive=True, declined=False).before
        assert lines[0].startswith("approve SeamSpec's rules, then refresh the earned spec: ")

    def test_the_steps_name_the_install_only_without_the_runner(self, tmp_path: Path, monkeypatch):
        make(tmp_path, {"pyproject.toml": PYPROJECT})
        monkeypatch.setattr(ssc, "runner_found", lambda root: True)
        assert seamspec_steps(tmp_path) == ["seamspec review", "seamspec spec --out docs/EARNED_SPEC.md"]
        monkeypatch.setattr(ssc, "runner_found", lambda root: False)
        assert seamspec_steps(tmp_path)[:2] == ["uv sync", "seamspec review"]


class TestChange3UpdatesReadyCommand:
    @pytest.fixture(autouse=True)
    def _offline(self, monkeypatch):
        monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")

    def set_up(self, tmp_path: Path, monkeypatch, default: str = "trunk") -> Path:
        root = git_init(tmp_path / "app")
        git(root, "branch", "-m", default)
        make(root, {"pyproject.toml": PYPROJECT, "tests/test_app.py": "def test(): pass\n"})
        commit(root, "start")
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
        fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}, "default_branch": default})
        monkeypatch.chdir(root)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")  # writes on swerepo-setup
        assert done.exit_code == 0, done.output
        git(root, "add", "-A")
        commit(root, "set up")
        (root / "docs/adr/TEMPLATE.md").unlink()  # something for update to put back
        return root

    def test_on_a_feature_branch_the_base_is_githubs_default_branch(self, tmp_path: Path, monkeypatch):
        root = self.set_up(tmp_path, monkeypatch)
        git(root, "switch", "-q", "-c", "refresh")
        for left in (root / ".git/swerepo").iterdir():  # init's description, from setting the test up
            left.unlink()
        (root / ".git/swerepo").rmdir()
        done = run("update", "--path", str(root), "--yes")
        assert done.exit_code == 0, done.output
        assert (f"push and open the pull request: git push -u origin refresh && gh pr create --repo {SLUG} --base "
                "trunk --head refresh --title 'Bring the files SWERepo manages up to date' --body 'Brings the files "
                "SWERepo manages up to date with swerepo update (standard 1). The diff shows each change.'"
                ) in done.output  # fmt: skip
        assert not (root / ".git/swerepo").exists()  # update writes nothing inside .git

    def test_on_the_default_branch_it_says_to_branch_first(self, tmp_path: Path, monkeypatch):
        root = self.set_up(tmp_path, monkeypatch)
        git(root, "switch", "-q", "trunk")
        git(root, "merge", "-q", "swerepo-setup")
        (root / "docs/adr/TEMPLATE.md").unlink()
        done = run("update", "--path", str(root), "--yes")
        assert done.exit_code == 0, done.output
        assert "commit on a branch, not on trunk" in done.output and "--base trunk --head <name>" in done.output

    def test_the_title_quotes_as_one_string(self):
        made = pullrequest.command(slug=SLUG, default_branch="main", branch="x", body_file=None,
                                   title=pullrequest.UPDATE_TITLE, body="b")  # fmt: skip
        assert "--title 'Bring the files SWERepo manages up to date' --body b" in made


class TestChange4SecuritySettings:
    def plan(self, tmp_path: Path, monkeypatch, *, private: bool = False, pvr=None, analysis=None):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT})
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
        repo = {"owner": {"login": "dev", "type": "User"}, "default_branch": "main", "private": private,
                "permissions": {"admin": True}}  # fmt: skip
        if analysis is not None:
            repo["security_and_analysis"] = analysis
        fake.set(f"GET repos/{SLUG}", repo)
        fake.set(f"GET repos/{SLUG}/rulesets", [])
        if isinstance(pvr, int) and not isinstance(pvr, bool):
            fake.fail(f"GET repos/{SLUG}/private-vulnerability-reporting", pvr, "Not Found")
        elif pvr is not None:
            fake.set(f"GET repos/{SLUG}/private-vulnerability-reporting", {"enabled": pvr})
        found = make_plan(root, today=TODAY, only=["security", "github"], hosts=[], code_owner="@dev",
                          contact="github")  # fmt: skip
        changes = [c for c in fake.calls() if "-X" in c["args"] and c["args"][c["args"].index("-X") + 1] != "GET"]
        assert changes == []  # GET only
        return found

    def notes(self, found) -> list[str]:
        return [a.note for a in found.actions if a.verb == NOTE]

    def test_off_on_a_public_repository_is_offered_through_the_api(self, tmp_path: Path, monkeypatch):
        found = self.plan(tmp_path, monkeypatch, pvr=False)  # a step by hand only once GitHub refuses (review P9-D)
        assert PVR_STEP not in found.by_hand and found.github_left.get("private_reporting") == "now"
        assert any(a.note.startswith("private vulnerability reporting: turn on (PUT ") for a in found.actions)
        assert PVR_NOTE not in self.notes(found)

    def test_on_needs_nothing(self, tmp_path: Path, monkeypatch):
        found = self.plan(tmp_path, monkeypatch, pvr=True)
        assert PVR_STEP not in found.by_hand and PVR_NOTE not in self.notes(found)

    def test_a_private_repository_isnt_asked(self, tmp_path: Path, monkeypatch):
        found = self.plan(tmp_path, monkeypatch, private=True, pvr=False)
        assert PVR_STEP not in found.by_hand

    def test_cant_tell_keeps_the_note_written_without_github(self, tmp_path: Path, monkeypatch):
        found = self.plan(tmp_path, monkeypatch, pvr=404)
        assert found.by_hand.count(PVR_STEP) == 1 and PVR_NOTE in self.notes(found)

    def test_without_github_the_note_stays(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT})
        found = make_plan(root, today=TODAY, only=["security"], hosts=[], contact="github")
        assert found.by_hand == [PVR_STEP]

    @pytest.mark.parametrize(
        ("scanning", "protection", "offered"),
        [
            ("disabled", "disabled", ["secret_scanning", "secret_scanning_push_protection"]),
            ("enabled", "disabled", ["secret_scanning_push_protection"]),
            ("enabled", "enabled", []),
        ],
    )
    def test_secret_scanning_offers_only_what_is_off(self, tmp_path: Path, monkeypatch, scanning, protection, offered):
        analysis = {"secret_scanning": {"status": scanning}, "secret_scanning_push_protection": {"status": protection}}
        found = self.plan(tmp_path, monkeypatch, pvr=True, analysis=analysis)
        assert [name for name in found.github_left if name.startswith("secret_scanning")] == offered
        assert not [s for s in found.by_hand if "secret scanning" in s]  # by hand only once GitHub refuses (P9-D)

    def test_not_shown_to_this_login_says_nothing(self, tmp_path: Path, monkeypatch):
        found = self.plan(tmp_path, monkeypatch, pvr=True, analysis=None)
        assert not [s for s in found.by_hand if "secret scanning" in s]


class TestChange5Wording:
    def test_the_seamspec_line_stays_true(self):
        line = pullrequest.Summary("x", ["seamspec"], 1, 0, seamspec=True).what_changed()
        assert "SeamSpec set up, with SWERepo's hygiene rules (`seamspec status` shows which are locked)." in line
        assert "proposed for review" not in line
