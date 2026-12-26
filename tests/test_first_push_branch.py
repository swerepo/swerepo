"""The first push of a new repository (the work repository trial, 2026-12-09).

An empty repository on GitHub reports its organisation's default branch name, such as `master`, before any branch
exists, while `git init` here made `main`. SWERepo took GitHub's name: What's left said to commit on `master` and to
`git push -u origin master`, which failed ("src refspec master does not match any"), and `swerepo-ci.yml` would have
checked pushes to `master`. With no commit yet, the branch checked out is the one the first push creates, and so
GitHub's default: SWERepo uses it, and says so when GitHub's name differs.
"""

from pathlib import Path

import pytest
from fake_gh import FakeGh
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import branches
from swerepo import cli as cli_module
from swerepo.cli import app
from swerepo.state import State

PYPROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
SLUG = "acme/app"


def project(root: Path, branch: str = "main") -> Path:
    git_init(root)
    if branch != "main":
        git(root, "symbolic-ref", "HEAD", f"refs/heads/{branch}")  # git init made with another default
    return make(
        root, {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n", "tests/test_app.py": "def test_x(): pass\n"}
    )


def on_github(root: Path, tmp_path: Path, monkeypatch, default: str) -> FakeGh:
    """An empty repository on GitHub whose organisation names new repositories' default branch `default`."""
    git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
    fake.set(f"GET repos/{SLUG}", {"owner": {"login": "acme", "type": "Organization"}, "default_branch": default,
                                   "allow_merge_commit": True, "allow_squash_merge": True, "allow_rebase_merge": True,
                                   "delete_branch_on_merge": False, "allow_auto_merge": False, "private": True,
                                   "permissions": {"admin": True}})  # fmt: skip
    fake.set(f"GET repos/{SLUG}/rulesets", [])
    fake.set("GET orgs/acme", {"login": "acme"})
    return fake


def init(root: Path, monkeypatch, *args: str):
    monkeypatch.setattr(cli_module, "_interactive", lambda: False)
    return CliRunner().invoke(app, ["init", "--path", str(root), "--only", "docs,ci,github", "--yes", *args])


class TestTheResolver:
    def test_with_no_commit_yet_the_branch_checked_out_wins(self, tmp_path: Path):
        root = project(tmp_path / "app")
        found = branches.default_branch(root, None, "master")
        assert found.name == "main" and found.source == "clone"
        assert found.note == (
            "GitHub's default branch is master, and this repository has no commit yet, on main: "
            "SWERepo uses main, which the first push to an empty repository makes GitHub's default"
        )
        recorded = branches.default_branch(root, "master", None)
        assert recorded.name == "main" and recorded.note.startswith("master is recorded in .swerepo.toml")
        assert branches.default_branch(root, "main", "main").note == ""  # the same name: nothing to say

    def test_the_other_way_round_too(self, tmp_path: Path):
        root = project(tmp_path / "app", branch="master")
        assert branches.default_branch(root, None, "main").name == "master"

    def test_once_there_is_a_commit_nothing_changes(self, tmp_path: Path):
        root = project(tmp_path / "app")
        commit(root, "start")
        assert branches.default_branch(root, "trunk", "master").name == "trunk"  # recorded first, as before
        assert branches.default_branch(root, None, "master").name == "master"  # then GitHub's
        assert branches.default_branch(root, None, None).name == "main"  # then the clone's

    def test_an_orphan_branch_beside_commits_is_not_a_new_repository(self, tmp_path: Path):
        """Copilot on PR #54: HEAD alone has no commit on an orphan branch, though `main` has; the default stays."""
        root = project(tmp_path / "app")
        commit(root, "start")
        git(root, "switch", "-q", "--orphan", "docs")
        assert not branches.has_commits(root) and not branches.never_committed(root)
        assert branches.default_branch(root, "main", "main") == branches.DefaultBranch("main", "recorded")
        assert branches.default_branch(root, None, "main").name == "main"  # GitHub's, not docs


class TestInitOnAnEmptyRepository:
    def test_master_on_github_main_here(self, tmp_path: Path, monkeypatch):
        root = project(tmp_path / "app")
        on_github(root, tmp_path, monkeypatch, "master")
        done = init(root, monkeypatch)
        assert done.exit_code == 0, done.output
        assert "this repository has no commit yet, on main: SWERepo uses main" in done.output
        workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
        assert "branches: [main]" in workflow and "master" not in workflow
        assert State.load(root).values.get("default_branch") == "main"
        left = done.output.split("What's left", 1)[1]
        assert "commit these files on main" in left and "git push -u origin main" in left
        assert "master" not in left  # neither the commit nor the push names a branch that doesn't exist

    def test_main_on_github_master_here(self, tmp_path: Path, monkeypatch):
        root = project(tmp_path / "app", branch="master")
        on_github(root, tmp_path, monkeypatch, "main")
        done = init(root, monkeypatch)
        assert done.exit_code == 0, done.output
        assert "branches: [master]" in (root / ".github/workflows/swerepo-ci.yml").read_text()
        assert "git push -u origin master" in done.output.split("What's left", 1)[1]


class TestChecksNextBeforeTheFirstCommit:
    def test_it_commits_before_creating_and_pushing(self, tmp_path: Path, monkeypatch):
        """The third blank-repository trial, finding d: with nothing committed, `check`'s Next said `gh repo create …
        && git push -u origin main`, a push that fails with no commit, unlike What's left (commit, then create with
        `--push`)."""
        root = project(tmp_path / "app")
        assert init(root, monkeypatch).exit_code == 0
        done = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "github"])
        assert (
            "commit on main first (git add -A && git commit), then create the GitHub repository and push it "
            "(--public instead of --private on GitHub Free, where rulesets need a public repository): "
            "gh repo create --source . --remote origin --private --push"
        ) in done.output
        assert "&& git push -u origin main" not in done.output
        commit(root, "start")  # once there is a commit: the default branch pushed first, as before
        done = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "github"])
        assert "gh repo create --source . --remote origin --private && git push -u origin main" in done.output


class TestGitInitByInit:
    """`swerepo init` in a folder that isn't a repository yet: the branch `git init` starts is the one its files name
    (CI on PR #64: git's own answer is `master` on Linux and `main` in Apple's git)."""

    @pytest.mark.parametrize(("configured", "branch"), [(None, "main"), ("master", "master"), ("trunk", "trunk"),
                                                        ("two words", "main")])  # fmt: skip
    def test_the_files_and_the_branch_agree(self, tmp_path: Path, monkeypatch, configured, branch):
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        config = tmp_path / "gitconfig"
        config.write_text(f'[init]\n\tdefaultBranch = "{configured}"\n' if configured else "")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
        root = make(tmp_path / "app", {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n"})
        done = init(root, monkeypatch, "--code-owner", "@dev")
        assert done.exit_code == 0, done.output
        assert git(root, "branch", "--show-current").strip() == branch
        assert State.load(root).values["default_branch"] == branch
        workflow = root / ".github/workflows/swerepo-ci.yml"
        written = workflow.read_bytes()
        assert f"branches: [{branch}]" in written.decode()
        assert CliRunner().invoke(app, ["update", "--yes", "--path", str(root)]).exit_code == 0
        assert workflow.read_bytes() == written

    @pytest.mark.parametrize("start", [False, True])
    def test_a_recorded_branch_is_the_one_started(self, tmp_path: Path, monkeypatch, staged, start):
        """With `--start` too, whose `git init` runs before the starters (Copilot's second review of PR #64)."""
        files = {".swerepo.toml": 'standard = 1\nswerepo = "0.5.1"\n[values]\ndefault_branch = "trunk"\n'}
        if not start:
            files |= {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n"}
        root = make(tmp_path / "app", files)
        flags = ["--start", "go", "--go-module", "example.com/app"] if start else []
        done = init(root, monkeypatch, "--code-owner", "@dev", *flags)
        assert done.exit_code == 0, done.output
        assert git(root, "branch", "--show-current").strip() == "trunk"
        assert "branches: [trunk]" in (root / ".github/workflows/swerepo-ci.yml").read_text()
