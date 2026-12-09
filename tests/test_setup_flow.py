"""init's setup flow (review P8-S): the SeamSpec question, the privacy offer for test files, GitHub's settings once
`swerepo-ci.yml` is on the branch, Dependabot's switches, the closing reminder, the setup branch and the one resolver
for the default branch. Git runs for real in throwaway repositories; remotes are local bare repositories, and GitHub
is a fake `gh`, so nothing reaches the network."""

import json
import subprocess
from pathlib import Path

import pytest
from fake_gh import FakeGh
from repo_helpers import GIT, TEST_EMAIL, commit, git, git_init, make, snapshot
from typer.testing import CliRunner

from swerepo import branches, ci, privacy, reminder
from swerepo import cli as cli_module
from swerepo.cli import app
from swerepo.init import APPLY, WRITE_STATE, Action, Plan
from swerepo.state import State

PYPROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
SLUG = "acme/app"
FILES = {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n", "tests/test_app.py": "def test_x(): pass\n"}
# built at run time, so this file holds no key or home path itself
FAKE_KEY = "AKIA" + "Q" * 16
HOME_PATH = "/Users/" + "alice" + "/notes"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Only local remotes: a fetch from github.com fails at once, as offline (review P8-S03)."""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")


def run(*args: str, terminal: bool = False, monkeypatch=None, given: str | None = None):
    if monkeypatch is not None:
        monkeypatch.setattr(cli_module, "_interactive", lambda: terminal)
    return CliRunner().invoke(app, list(args), input=given)


def current(root: Path) -> str:
    return git(root, "branch", "--show-current").strip()


def heads(root: Path) -> list[str]:
    return git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


def outside_git(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def with_remote(tmp_path: Path, *, ahead: bool = False) -> Path:
    """A clone of a bare remote: `main` with the project committed, and `feat` checked out. With `ahead`, the remote's
    `main` has one more commit than `feat` is based on."""
    source = git_init(tmp_path / "source")
    make(source, FILES)
    commit(source, "start")
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(source), str(bare)], check=True)
    root = tmp_path / "app"
    subprocess.run(["git", "clone", "-q", f"file://{bare}", str(root)], check=True)
    git(root, "switch", "-q", "-c", "feat")
    if ahead:
        make(source, {"later.txt": "later\n"})
        commit(source, "later")
        git(source, "push", "-q", f"file://{bare}", "main")
    return root


def local(tmp_path: Path) -> Path:
    root = git_init(tmp_path / "app")
    make(root, FILES)
    commit(root, "start")
    return root


# --- change 6: the setup branch -------------------------------------------------------------------------------------


class TestTheSetupBranch:
    def test_a_new_repository_stays_on_its_branch(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        make(root, FILES)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert heads(root) == [] and "swerepo-setup" not in done.output
        assert "commit these files on main (the one commit straight to it)" in done.output

    def test_yes_cuts_it_from_the_fetched_default_branch(self, tmp_path: Path):
        root = with_remote(tmp_path, ahead=True)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert current(root) == "swerepo-setup" and "On swerepo-setup, from origin/main (fetched)." in done.output
        assert git(root, "rev-parse", "HEAD") == git(root, "rev-parse", "origin/main")
        assert (root / "later.txt").is_file()  # fetched: the remote's newer main, not feat
        assert (root / "docs/PROGRESS.md").is_file()
        assert "review and commit on swerepo-setup" in done.output and "git push -u origin swerepo-setup" in done.output

    def test_on_the_setup_branch_a_later_stage_carries_on(self, tmp_path: Path):
        root = with_remote(tmp_path)
        assert run("init", "--path", str(root), "--only", "docs", "--yes").exit_code == 0
        commit(root, "docs")
        done = run("init", "--path", str(root), "--only", "agents", "--editors", "none", "--yes")
        assert done.exit_code == 0, done.output
        assert current(root) == "swerepo-setup" and "On swerepo-setup" not in done.output

    def test_an_existing_setup_branch_elsewhere_stops(self, tmp_path: Path):
        root = with_remote(tmp_path)
        git(root, "branch", "swerepo-setup")
        before = snapshot(root)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "swerepo-setup already exists" in done.output
        assert snapshot(root) == before and current(root) == "feat"

    def test_uncommitted_changes_stop_and_nothing_is_stashed(self, tmp_path: Path):
        root = with_remote(tmp_path)
        (root / "pyproject.toml").write_text(PYPROJECT + "# mine\n")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "uncommitted changes" in done.output and "stash them yourself" in done.output
        assert current(root) == "feat" and not (root / "docs/PROGRESS.md").exists()
        assert git(root, "stash", "list") == ""

    def test_untracked_files_alone_dont_stop_it(self, tmp_path: Path):
        root = with_remote(tmp_path)
        (root / "notes.txt").write_text("mine\n")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0 and current(root) == "swerepo-setup" and (root / "notes.txt").is_file()

    def test_a_merge_in_progress_in_a_linked_worktree_stops(self, tmp_path: Path):
        root = with_remote(tmp_path)
        make(root, {"a.txt": "feat\n"})
        commit(root, "a on feat")
        linked = tmp_path / "linked"
        git(root, "worktree", "add", "-q", "-b", "other", str(linked), "origin/main")
        make(linked, {"a.txt": "other\n"})
        commit(linked, "a on other")
        # the same identity and settings as every other git call here, so no machine's git config decides it
        merged = subprocess.run([*GIT, "-c", f"user.email={TEST_EMAIL}", "-C", str(linked), "merge", "-q", "feat"],
                                capture_output=True, text=True, check=False)  # fmt: skip
        assert (linked / ".git").is_file()
        merge_head = git(linked, "rev-parse", "--git-path", "MERGE_HEAD").strip()
        assert (linked / merge_head).exists() or Path(merge_head).exists(), merged.stdout + merged.stderr
        git(linked, "add", "-A")  # the conflict marked as resolved, so only the merge in progress is left
        done = run("init", "--path", str(linked), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "in progress" in done.output, done.output

    def test_an_untracked_file_the_base_tracks_stops_with_a_fixed_phrase(self, tmp_path: Path):
        root = with_remote(tmp_path, ahead=True)
        (root / "later.txt").write_text("mine\n")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1, done.output
        # caught before git is asked, for untracked and ignored files alike (Copilot on PR #26)
        assert "a file here that git doesn't track is tracked on origin/main" in done.output
        assert str(tmp_path) not in done.output and "later.txt" not in done.output  # git's own words never shown
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)

    def test_a_shallow_single_branch_clone_gets_origin_main(self, tmp_path: Path):
        full = with_remote(tmp_path)
        bare = tmp_path / "remote.git"
        git(full, "push", "-q", "origin", "feat")
        shallow = tmp_path / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "feat", f"file://{bare}", str(shallow)],
                       check=True)  # fmt: skip
        assert "refs/remotes/origin/main" not in git(shallow, "for-each-ref")
        done = run("init", "--path", str(shallow), "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert current(shallow) == "swerepo-setup" and "from origin/main (fetched)" in done.output

    def test_offline_it_uses_the_local_copy_and_says_so(self, tmp_path: Path):
        root = with_remote(tmp_path)
        git(root, "remote", "set-url", "origin", f"file://{tmp_path}/gone.git")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert current(root) == "swerepo-setup" and "couldn't fetch origin/main: from your local copy" in done.output

    def test_offline_without_a_local_copy_stops(self, tmp_path: Path):
        root = with_remote(tmp_path)
        git(root, "remote", "set-url", "origin", f"file://{tmp_path}/gone.git")
        git(root, "update-ref", "-d", "refs/remotes/origin/main")
        if "main" in heads(root):
            git(root, "branch", "-q", "-D", "main")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "origin/main not found" in done.output and current(root) == "feat"

    def test_with_commits_and_no_remote_from_the_local_default_branch(self, tmp_path: Path):
        root = local(tmp_path)
        git(root, "switch", "-q", "-c", "feat")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0 and current(root) == "swerepo-setup" and "from main." in done.output

    def test_a_no_at_apply_goes_back_and_removes_the_branch(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path, ahead=True)  # origin/main ahead of feat: `git branch -d` would refuse
        before = outside_git(root)
        done = run("init", "--path", str(root), "--only", "docs", terminal=True, monkeypatch=monkeypatch,
                   given="y\nn\n")  # fmt: skip
        assert done.exit_code == 0 and "Nothing applied." in done.output, done.output
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)
        assert "the empty swerepo-setup branch removed" in done.output
        assert outside_git(root) == before

    def test_ctrl_c_at_apply_goes_back_too(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path, ahead=True)
        done = run("init", "--path", str(root), "--only", "docs", terminal=True, monkeypatch=monkeypatch, given="y\n")
        assert done.exit_code != 0  # the prompt read the end of its input: aborted
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)

    def test_a_terminal_no_to_the_switch_writes_here(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path)
        done = run("init", "--path", str(root), "--only", "docs", terminal=True, monkeypatch=monkeypatch,
                   given="n\ny\n")  # fmt: skip
        assert done.exit_code == 0 and current(root) == "feat" and (root / "docs/PROGRESS.md").is_file()

    def test_from_a_detached_head_it_returns_to_the_same_commit(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path, ahead=True)
        git(root, "switch", "-q", "--detach", "HEAD")
        commit_before = git(root, "rev-parse", "HEAD")
        done = run("init", "--path", str(root), "--only", "docs", terminal=True, monkeypatch=monkeypatch,
                   given="y\nn\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert current(root) == "" and git(root, "rev-parse", "HEAD") == commit_before
        assert "swerepo-setup" not in heads(root)

    def test_a_moved_setup_branch_is_never_deleted(self, tmp_path: Path):
        root = with_remote(tmp_path, ahead=True)
        switched = branches.switch(root, branches.base(root, "main"))
        make(root, {"mine.txt": "x\n"})
        commit(root, "mine")
        line = branches.switch_back(root, switched)
        assert "has moved, so it's kept" in line and "swerepo-setup" in heads(root) and current(root) == "feat"

    def test_a_dry_run_names_the_branch_and_leaves_git_alone(self, tmp_path: Path):
        root = with_remote(tmp_path)
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        done = run("init", "--path", str(root), "--only", "docs", "--dry-run")
        assert done.exit_code == 0 and "would write on swerepo-setup, from origin/main" in done.output
        after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert after == before and current(root) == "feat"

    def test_update_never_switches(self, tmp_path: Path):
        root = with_remote(tmp_path)
        assert run("init", "--path", str(root), "--only", "docs", "--yes").exit_code == 0
        commit(root, "docs")
        git(root, "switch", "-q", "feat")
        git(root, "merge", "-q", "swerepo-setup")
        git(root, "branch", "-q", "-D", "swerepo-setup")
        (root / "pyproject.toml").write_text(PYPROJECT + "# mine\n")  # a dirty tree, update's own normal case
        done = run("update", "--path", str(root), "--yes")
        assert done.exit_code == 0, done.output
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)

    def test_what_counts_as_writing(self):
        plan = Plan("app", [], [], False)
        plan.actions = [Action("github", APPLY, None, "ruleset")]
        assert not cli_module._writes(plan)  # GitHub-only: stays where it is
        plan.actions.append(Action("state", WRITE_STATE, ".swerepo.toml", "x"))
        assert cli_module._writes(plan)  # a state change uses the setup branch too (review P8-S03 point 5)


# --- P8-S08: one resolver for the default branch --------------------------------------------------------------------


class TestTheDefaultBranch:
    def test_master_survives_the_switch(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        git(root, "branch", "-m", "master")
        make(root, FILES)
        commit(root, "start")
        git(root, "switch", "-q", "-c", "feat")
        assert ci.default_branch(root) == "master"  # not "main", though feat is checked out
        done = run("init", "--path", str(root), "--only", "ci", "--yes")
        assert done.exit_code == 0, done.output
        assert current(root) == "swerepo-setup"
        assert State.load(root).values["default_branch"] == "master"
        assert "branches: [master]" in (root / ".github/workflows/swerepo-ci.yml").read_text()

    def test_recorded_first_then_github_then_the_clone(self, tmp_path: Path):
        root = local(tmp_path)
        assert branches.default_branch(root, "trunk", "main").name == "trunk"
        assert "GitHub's default branch is main" in branches.default_branch(root, "trunk", "main").note
        assert branches.default_branch(root, None, "trunk").name == "trunk"
        assert branches.default_branch(root, None, "bad name; rm").name == "main"  # never written unchecked
        assert branches.default_branch(root, None, "a/../b").source == "clone"

    def test_github_names_it_when_nothing_is_recorded(self, tmp_path: Path, monkeypatch):
        root = local(tmp_path)
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        fake = FakeGh(tmp_path / "gh", monkeypatch)
        fake.set(f"GET repos/{SLUG}", {"default_branch": "trunk", "owner": {"login": "dev", "type": "User"}})
        assert cli_module._default_branch(root) == "trunk"


# --- change 1: the SeamSpec question --------------------------------------------------------------------------------


def seamspec_project(tmp_path: Path) -> Path:
    """No docs/agents questions to answer: editors recorded as none, only docs, agents and seamspec in the run."""
    root = git_init(tmp_path / "app")
    make(root, FILES)
    return root


SKIP = ("--no-ci", "--no-security", "--no-github", "--editors", "none")


class TestTheSeamSpecQuestion:
    def test_without_a_terminal_the_plan_says_it_is_on_by_default(self, tmp_path: Path):
        root = seamspec_project(tmp_path)
        done = run("init", "--path", str(root), "--dry-run")
        assert "on by default; --no-seamspec leaves it out" in done.output
        assert "Set SeamSpec up too?" not in done.output

    def test_a_no_is_recorded_and_never_asked_again(self, tmp_path: Path, monkeypatch):
        root = seamspec_project(tmp_path)
        first = run("init", "--path", str(root), *SKIP, terminal=True, monkeypatch=monkeypatch, given="n\ny\n")
        assert first.exit_code == 0, first.output
        assert "Set SeamSpec up too?" in first.output and "(not installed" in first.output
        state = State.load(root)
        assert state.seamspec_declined and "seamspec" not in state.components
        second = run("init", "--path", str(root), *SKIP, terminal=True, monkeypatch=monkeypatch, given="y\n")
        assert second.exit_code == 0 and "Set SeamSpec up too?" not in second.output, second.output
        assert "Nothing to do." in second.output and "left out, as you chose" in second.output

    def test_a_no_with_nothing_else_in_the_run_is_still_recorded(self, tmp_path: Path, monkeypatch):
        """SeamSpec the only component, and a no: the state file is written for the answer alone (review P8-S09)."""
        root = seamspec_project(tmp_path)
        others = ("--no-docs", "--no-agents", "--no-ci", "--no-security", "--no-github")
        done = run("init", "--path", str(root), *others, terminal=True, monkeypatch=monkeypatch, given="n\ny\n")
        assert done.exit_code == 0, done.output
        assert State.load(root).seamspec_declined

    def test_only_seamspec_clears_the_no(self, tmp_path: Path, monkeypatch):
        root = seamspec_project(tmp_path)
        assert run("init", "--path", str(root), *SKIP, terminal=True, monkeypatch=monkeypatch, given="n\ny\n")
        assert State.load(root).seamspec_declined
        done = run("init", "--path", str(root), "--only", "seamspec", "--yes")
        assert done.exit_code == 0, done.output
        assert not State.load(root).seamspec_declined

    def test_yes_never_records_a_no(self, tmp_path: Path):
        root = seamspec_project(tmp_path)
        assert run("init", "--path", str(root), *SKIP, "--yes").exit_code == 0
        assert not State.load(root).seamspec_declined


# --- change 2: secrets found only in test files ---------------------------------------------------------------------


class TestThePrivacyOffer:
    def project(self, tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
        root = git_init(tmp_path / "app")
        files = {**FILES, "SECURITY.md": "Report privately.\n", "tests/test_redact.py": f"KEY = '{FAKE_KEY}'\n",
                 "tests/fixtures/s/redact.jsonl": json.dumps({"path": HOME_PATH}) + "\n", **(extra or {})}  # fmt: skip
        make(root, files)
        return root

    def test_test_paths(self):
        assert privacy.test_path("tests/fixtures/x.jsonl") and privacy.test_path("pkg/test/data.json")
        assert privacy.test_path("src/app/test_x.py") and privacy.test_path("x_test.py")
        assert privacy.test_path("conftest.py") and not privacy.test_path("fixtures/x.json")
        assert not privacy.test_path("src/app/config.py") and not privacy.test_path("tests.py")

    def test_literal_paths(self):
        assert privacy.literal_path("tests/fixtures/x.jsonl")
        for path in ("tests/case_?.jsonl", "tests/[v1]/r.jsonl", "tests/a*.json", "tests\\x", "tests/a\nb"):
            assert not privacy.literal_path(path), path
        assert not privacy.literal_path("tests/\udcff.json")

    def test_the_offer_names_files_only_and_a_yes_allows_exactly_them(self, tmp_path: Path, monkeypatch):
        root = self.project(tmp_path)
        done = run("init", "--path", str(root), "--only", "security", terminal=True, monkeypatch=monkeypatch,
                   given="y\ny\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "The privacy scan found 1 home-folder path, 1 AWS access key, all in test files:" in done.output
        assert "  tests/fixtures/s/redact.jsonl" in done.output and "  tests/test_redact.py" in done.output
        for secret in (FAKE_KEY, FAKE_KEY[4:12], "alice", HOME_PATH):
            assert secret not in done.output
        assert State.load(root).privacy_allow_paths == ["tests/fixtures/s/redact.jsonl", "tests/test_redact.py"]
        again = run("init", "--path", str(root), "--only", "security", "--yes")
        assert again.exit_code == 0 and "Nothing to do." in again.output, again.output

    def test_a_no_writes_nothing_and_a_set_up_repository_isnt_asked_again(self, tmp_path: Path, monkeypatch):
        root = self.project(tmp_path)
        done = run("init", "--path", str(root), "--no-ci", "--no-github", "--no-seamspec", "--no-agents", "--no-docs",
                   terminal=True, monkeypatch=monkeypatch, given="n\ny\n")  # fmt: skip
        assert done.exit_code == 0 and State.load(root).privacy_allow_paths == [], done.output
        again = run("init", "--path", str(root), "--no-ci", "--no-github", "--no-seamspec", "--no-agents", "--no-docs",
                    terminal=True, monkeypatch=monkeypatch, given="n\n")  # fmt: skip
        assert "Skip these files" not in again.output and "Nothing to do." in again.output, again.output

    @pytest.mark.parametrize("where", ["src/app/config.py", "tests/case_?.jsonl"])
    def test_no_offer_with_a_hit_outside_a_plain_test_path(self, tmp_path: Path, monkeypatch, where: str):
        root = self.project(tmp_path, {where: f"KEY = '{FAKE_KEY}'\n"})
        done = run("init", "--path", str(root), "--only", "security", terminal=True, monkeypatch=monkeypatch,
                   given="n\n")  # fmt: skip
        assert "Skip these files" not in done.output, done.output

    def test_testpaths_dont_make_source_a_test_path(self, tmp_path: Path, monkeypatch):
        root = self.project(tmp_path, {"pytest.ini": "[pytest]\ntestpaths = .\n", "src/app/c.py": f"K='{FAKE_KEY}'\n"})
        done = run("init", "--path", str(root), "--only", "security", terminal=True, monkeypatch=monkeypatch,
                   given="n\n")  # fmt: skip
        assert "Skip these files" not in done.output

    def test_the_plan_offers_only_with_a_terminal(self, tmp_path: Path):
        from swerepo.init import make_plan

        root = self.project(tmp_path)
        assert make_plan(root, only=["security"], hosts=[], terminal=False).privacy_offer == []
        offered = make_plan(root, only=["security"], hosts=[], terminal=True).privacy_offer
        assert offered == ["tests/fixtures/s/redact.jsonl", "tests/test_redact.py"]

    def test_never_without_a_terminal(self, tmp_path: Path):
        root = self.project(tmp_path)
        done = run("init", "--path", str(root), "--only", "security", "--yes")
        assert "Skip these files" not in done.output and State.load(root).privacy_allow_paths == []


# --- changes 3 and 4: GitHub's settings once swerepo-ci.yml is on the branch, and Dependabot --------------------------


def _on_github(root: Path, tmp_path: Path, monkeypatch, *, admin: bool = True) -> FakeGh:
    git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
    fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}, "allow_merge_commit": True,
                                   "default_branch": "main", "permissions": {"admin": admin}})  # fmt: skip
    fake.set(f"GET repos/{SLUG}/rulesets", [])
    fake.set(f"GET repos/{SLUG}/dependency-graph/sbom", {"sbom": {}})
    fake.set(f"GET repos/{SLUG}/rules/branches/main", [])
    fake.set(f"POST repos/{SLUG}/rulesets", {"id": 9})
    fake.set(f"PATCH repos/{SLUG}", {})
    fake.set(f"PUT repos/{SLUG}/vulnerability-alerts", None)
    fake.set(f"PUT repos/{SLUG}/automated-security-fixes", None)
    return fake


def _changes(fake: FakeGh) -> list[str]:
    """Every `gh api` call that isn't a GET, as "METHOD path"."""
    found = []
    for call in fake.calls():
        args = call["args"]
        if args[:1] != ["api"] or args[1:2] == ["graphql"] or "-X" not in args:
            continue
        method = args[args.index("-X") + 1]
        path = args[args.index("-X") + 2]
        if method != "GET":
            found.append(f"{method} {path}")
    return sorted(found)


def github_project(tmp_path: Path) -> Path:
    root = git_init(tmp_path / "app")
    make(root, FILES)
    return root


# everything but the ruleset: merge settings and Dependabot can't block a pull request (review P8-R, change 1)
NOT_THE_RULESET = sorted([f"PATCH repos/{SLUG}", f"PUT repos/{SLUG}/vulnerability-alerts",
                          f"PUT repos/{SLUG}/automated-security-fixes"])  # fmt: skip


class TestGitHubWaitsForTheWorkflow:
    APPLY = ("init", "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")

    def test_only_the_ruleset_waits_also_with_apply_github(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        assert "waiting: swerepo-ci.yml isn't on main yet" in done.output and _changes(fake) == NOT_THE_RULESET
        assert "apply the ruleset: swerepo init --only github --yes --apply-github" in done.output  # after merging
        again = run("init", "--path", str(root), "--only", "github", "--yes")
        assert "Nothing to do." in again.output and _changes(fake) == NOT_THE_RULESET

    def test_with_ci_ok_on_main_it_applies(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        assert f"PATCH repos/{SLUG}" in _changes(fake) and f"POST repos/{SLUG}/rulesets" in _changes(fake)

    @pytest.mark.parametrize("answer", ["no ci-ok", "a folder", "undecodable", "a 500"])
    def test_anything_but_a_workflow_with_ci_ok_waits(self, tmp_path: Path, monkeypatch, answer: str):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        key = f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml"
        if answer == "no ci-ok":
            fake.workflow_on(SLUG, ci_ok=False)
        elif answer == "a folder":
            fake.set(key, [{"type": "file"}])
        elif answer == "undecodable":
            fake.set(key, {"type": "file", "encoding": "base64", "content": "//79"})
        else:
            fake.fail(key, 500, "Server Error")
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0 and "waiting:" in done.output and _changes(fake) == NOT_THE_RULESET, done.output

    def test_a_ruleset_without_ci_ok_applies_with_nothing_on_main(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        ruleset = json.loads((root / ".github/swerepo/ruleset.json").read_text())
        ruleset["rules"] = [r for r in ruleset["rules"] if r["type"] != "required_status_checks"]
        (root / ".github/swerepo/ruleset.json").write_text(json.dumps(ruleset, indent=2) + "\n")
        done = run("init", "--path", str(root), "--only", "github", "--yes", "--apply-github")
        assert done.exit_code == 0, done.output
        assert f"POST repos/{SLUG}/rulesets" in _changes(fake)

    def test_nothing_records_applied(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        assert run(*self.APPLY, "--path", str(root)).exit_code == 0
        assert "applied" not in State.load(root).github  # review P8-S06


class TestCheckOnGitHub:
    def setup_github(self, tmp_path: Path, monkeypatch, live: bool) -> tuple[Path, FakeGh]:
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        if live:
            fake.set(f"GET repos/{SLUG}/rulesets", [{"id": 9, "name": "swerepo"}])
            fake.set(f"GET repos/{SLUG}/rulesets/9", json.loads((root / ".github/swerepo/ruleset.json").read_text()))
        return root, fake

    def findings(self, root: Path) -> dict[str, dict]:
        done = run("check", "--path", str(root), "--only", "github", "--json")
        return {f["item"]: f for f in json.loads(done.output)["findings"]}

    def test_before_the_ruleset_it_waits(self, tmp_path: Path, monkeypatch):
        root, fake = self.setup_github(tmp_path, monkeypatch, live=False)
        found = self.findings(root)["github.ruleset"]
        assert found["status"] == "missing" and "waits: swerepo-ci.yml isn't on main yet" in found["message"]
        assert found["fix"] == "merge the setup pull request, then swerepo init --only github"
        assert set(fake.methods()) == {"GET"}

    def test_an_active_ruleset_without_ci_ok_on_main_blocks(self, tmp_path: Path, monkeypatch):
        root, _ = self.setup_github(tmp_path, monkeypatch, live=True)
        found = self.findings(root)["github.ruleset.ci-ok"]
        assert found["blocking"] and "is active on GitHub and requires ci-ok" in found["message"]

    def test_cant_tell_never_blocks(self, tmp_path: Path, monkeypatch):
        root, fake = self.setup_github(tmp_path, monkeypatch, live=True)
        fake.fail(f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml", 502, "Bad Gateway")
        done = run("check", "--path", str(root), "--only", "github", "--json")
        found = json.loads(done.output)["findings"]
        ci_ok = [f for f in found if f["item"] == "github.ruleset.ci-ok"]  # its own item, never a second github.ruleset
        assert [f["status"] for f in ci_ok] == ["unknown"]  # review P8-S10, P8-S15
        assert not any(f["blocking"] and f["item"].startswith("github.ruleset") for f in found)

    def test_dependabot_is_a_warning(self, tmp_path: Path, monkeypatch):
        root, fake = self.setup_github(tmp_path, monkeypatch, live=False)
        found = self.findings(root)["github.dependabot-alerts"]
        assert found["status"] == "missing" and not found["blocking"]
        fake.set(f"GET repos/{SLUG}/vulnerability-alerts", None)
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": True, "paused": False})
        assert self.findings(root)["github.dependabot-alerts"]["status"] == "ok"
        assert set(fake.methods()) == {"GET"}

    def test_no_github_repository_yet_without_applied(self, tmp_path: Path):
        root = github_project(tmp_path)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        found = self.findings(root)["github.live"]
        assert "no GitHub repository yet" in found["message"]


class TestDependabot:
    APPLY = ("init", "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")

    def test_both_off_are_turned_on_with_two_puts(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        puts = [c for c in _changes(fake) if c.startswith("PUT")]
        assert puts == [f"PUT repos/{SLUG}/automated-security-fixes", f"PUT repos/{SLUG}/vulnerability-alerts"]
        assert all(c["body"] is None for c in fake.calls() if "PUT" in c["args"])
        assert "Dependabot alerts turned on" in done.output

    def test_already_on_is_not_sent(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        fake.set(f"GET repos/{SLUG}/vulnerability-alerts", None)
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": True, "paused": False})
        assert run(*self.APPLY, "--path", str(root)).exit_code == 0
        assert not [c for c in _changes(fake) if c.startswith("PUT")]

    def test_not_an_admin_is_not_asked_and_the_reminder_names_the_path(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch, admin=False)
        fake.workflow_on(SLUG)
        done = run(*self.APPLY, "--path", str(root))
        assert not [c for c in _changes(fake) if c.startswith("PUT")]
        assert "have an admin turn on Dependabot alerts (Settings → Advanced Security)" in done.output

    @pytest.mark.parametrize(("status", "says"), [(403, "not turned on (GitHub said"), (422, "not turned on"),
                                                  (502, "GitHub didn't answer")])  # fmt: skip
    def test_a_refused_put_doesnt_stop_init(self, tmp_path: Path, monkeypatch, status: int, says: str):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", status, "Refused")
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0 and says in done.output, done.output
        if status != 502:
            assert "by hand: turn on Dependabot alerts (Settings → Advanced Security)" in done.output
        else:
            assert "run swerepo init --only github again" in done.output

    def test_a_terminal_asks_each_after_showing_the_request(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        # Apply? yes; the ruleset no, the merge settings no, Dependabot alerts yes, security updates no
        done = run("init", "--path", str(root), "--only", "github", terminal=True, monkeypatch=monkeypatch,
                   given="y\nn\nn\ny\nn\n")  # fmt: skip
        assert f"PUT repos/{SLUG}/vulnerability-alerts" in done.output, done.output
        assert "Turn on Dependabot alerts?" in done.output and "Turn on Dependabot security updates?" in done.output
        assert [c for c in _changes(fake) if c.startswith("PUT")] == [f"PUT repos/{SLUG}/vulnerability-alerts"]


class TestTheOwnersAnswers:
    """GitHub's answers on a private Free-plan repository, as the owner checked them on 2026-11-27 (review P8-S,
    change 4): alerts off answer "Vulnerability alerts are disabled."; security updates need alerts first (422); the
    dependency graph comes on with the alerts."""

    APPLY = ("init", "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")

    def project(self, tmp_path: Path, monkeypatch, *, admin: bool = True, alerts_first: bool = False):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch, admin=admin)
        fake.workflow_on(SLUG)
        fake.dependabot_off(SLUG, alerts_first=alerts_first)
        return root, fake

    def puts(self, fake: FakeGh) -> list[str]:
        """The PUTs in the order sent (not sorted)."""
        found = []
        for call in fake.calls():
            args = call["args"]
            if args[:1] == ["api"] and "-X" in args and args[args.index("-X") + 1] == "PUT":
                found.append(args[args.index("-X") + 2])
        return found

    def test_alerts_first_then_security_updates_and_the_graph_comes_with_them(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch)
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        assert self.puts(fake) == [f"repos/{SLUG}/vulnerability-alerts", f"repos/{SLUG}/automated-security-fixes"]
        assert "Dependabot alerts turned on, and the dependency graph with them" in done.output
        assert (
            "dependency graph is off: dependency-review needs it; it comes on with the Dependabot alerts planned"
            in done.output
        )
        assert "turn on the dependency graph" not in done.output  # no hand step: the alerts' PUT covers it

    def test_disabled_reads_as_off_without_admin_access(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch, admin=False)
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        assert f"repos/{SLUG}/vulnerability-alerts" in self.puts(fake)  # GitHub's own words say off, whoever asks

    def test_a_no_to_alerts_never_sends_security_updates(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch, alerts_first=True)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        # Apply? yes; the ruleset no, the merge settings no, Dependabot alerts no: security updates aren't asked
        done = run("init", "--path", str(root), "--only", "github", terminal=True, monkeypatch=monkeypatch,
                   given="y\nn\nn\nn\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "Turn on Dependabot security updates?" not in done.output
        assert "need Dependabot alerts on first: not asked" in done.output and self.puts(fake) == []

    def test_alerts_that_dont_come_on_hold_the_security_updates_question_back(self, tmp_path: Path, monkeypatch):
        """Review P10-F03: alerts said yes to but refused (a policy: not a stopping refusal), so security updates
        aren't asked, nor left as a step that can be applied now."""
        root, fake = self.project(tmp_path, monkeypatch, alerts_first=True)
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", 422, "Disabled by policy")
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        # Apply? yes; the ruleset no, the merge settings no, Dependabot alerts yes: then nothing more to answer
        done = run("init", "--path", str(root), "--only", "github", terminal=True, monkeypatch=monkeypatch,
                   given="y\nn\nn\ny\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert self.puts(fake) == [f"repos/{SLUG}/vulnerability-alerts"]
        assert "Turn on Dependabot security updates?" not in done.output
        assert "need Dependabot alerts on first: not asked" in done.output

    def test_a_held_question_leaves_no_step_to_apply_again(self, tmp_path: Path, monkeypatch):
        """Review P10-F08: everything said yes to and alerts refused by a policy: security updates are held back, and
        "What's left" has no "apply GitHub's settings" step, only the alerts' own step by hand."""
        root, fake = self.project(tmp_path, monkeypatch, alerts_first=True)
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", 422, "Disabled by policy")
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        # Apply? yes; the ruleset, the merge settings and Dependabot alerts: yes
        done = run("init", "--path", str(root), "--only", "github", terminal=True, monkeypatch=monkeypatch,
                   given="y\ny\ny\ny\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert "need Dependabot alerts on first: not asked" in done.output
        assert "apply GitHub's settings" not in done.output, done.output
        assert "by hand: turn on Dependabot alerts (Settings → Advanced Security)" in done.output

    def test_refused_alerts_hold_security_updates_back(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch)
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", 403, "Must have admin rights to Repository.")
        done = run(*self.APPLY, "--path", str(root))
        # missing rights: explained, nothing more sent, and the run fails since applying was asked (review P10-D02)
        assert done.exit_code == 1, done.output
        assert self.puts(fake) == [f"repos/{SLUG}/vulnerability-alerts"]  # security updates never sent
        assert "Dependabot alerts not applied: needs a repository admin, or a role that can edit rules" in done.output
        assert "by hand: needs a repository admin, or a role that can edit rules: ask one to run" in done.output
        assert "What's left" in done.output  # the run still ends with the steps (P10-D09 point 1)

    def test_githubs_422_means_alerts_first_not_a_refusal(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch, alerts_first=True)
        fake.set(f"GET repos/{SLUG}/vulnerability-alerts", None)  # alerts read as on, but GitHub says otherwise
        done = run(*self.APPLY, "--path", str(root))
        assert done.exit_code == 0, done.output
        assert self.puts(fake) == [f"repos/{SLUG}/automated-security-fixes"]
        assert "Dependabot security updates not turned on: Dependabot alerts must be on first" in done.output
        assert "GitHub said" not in done.output
        assert "turn on Dependabot alerts, then Dependabot security updates" in done.output

    def test_with_alerts_already_on_the_graph_note_keeps_the_settings_path(self, tmp_path: Path, monkeypatch):
        root, fake = self.project(tmp_path, monkeypatch)
        fake.set(f"GET repos/{SLUG}/vulnerability-alerts", None)
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": True, "paused": False})
        done = run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--dry-run")
        assert "dependency graph is off: dependency-review needs it; turn it on in Settings → Advanced Security" in (
            done.output
        )  # review P8-T, change 5


# --- change 3: the reminder -----------------------------------------------------------------------------------------


class TestTheReminder:
    def build(self, **given) -> reminder.Reminder:
        values = {"command": "init", "default_branch": "main", "branch": "swerepo-setup", "has_commits": True,
                  "github_remote": True, "gh_ready": True, "github_waits": True, "interactive": True,
                  "before_merge": [], "by_hand": [], "asides": []}  # fmt: skip
        return reminder.build(**{**values, **given})

    def test_before_and_after_merging(self):
        lines = self.build(before_merge=["add the tools CI runs: uv add --dev pytest"]).render()
        assert lines[:2] == ["What's left", "  Before merging"]
        # what to add comes first, before the commit (trials after PR #41)
        assert "    1. add the tools CI runs: uv add --dev pytest" in lines and "  After merging" in lines
        # after merging: back to the branch it merged into, up to date, then the command (review P10-D, change B.2)
        assert lines[-1].endswith("security settings): git switch main && git pull && swerepo init --only github")

    def test_the_command_follows_the_run(self):
        assert "--yes --apply-github" in self.build(interactive=False).render()[-1]

    def test_a_new_repository_and_an_empty_github_one(self):
        lines = "\n".join(self.build(has_commits=False, github_remote=False).render())
        assert "  First" in lines and "gh repo create --source . --remote origin --private --push" in lines
        lines = "\n".join(self.build(has_commits=False).render())
        assert "push it: git push -u origin main" in lines and "gh pr create" not in lines

    def test_colour_only_in_a_real_terminal(self, monkeypatch):
        coloured = "\n".join(self.build().render(colour=True))
        command = "\x1b[36mgit switch main && git pull && swerepo init --only github\x1b[0m"
        assert "\x1b[1mWhat's left" in coloured and command in coloured
        assert "\x1b" not in "\n".join(self.build().render(colour=False))

        class Tty:
            def isatty(self) -> bool:
                return True

        monkeypatch.setattr("sys.stdout", Tty())
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("TERM", "xterm")
        assert reminder.colour_ok(as_json=False)
        assert not reminder.colour_ok(as_json=True)
        monkeypatch.setenv("NO_COLOR", "1")
        assert not reminder.colour_ok(as_json=False)
        monkeypatch.delenv("NO_COLOR")
        monkeypatch.setenv("TERM", "dumb")
        assert not reminder.colour_ok(as_json=False)

    def test_json_says_the_same_and_has_no_colour(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        make(root, FILES)
        done = run("init", "--path", str(root), "--only", "docs", "--yes", "--json")
        result = json.loads(done.output)
        assert result["branch"] is None and result["next"]["before_merge"][0].startswith("commit these files on main")
        assert "\x1b" not in done.output


# --- P8-S09: a terminal answer that adds a write takes the branch step ----------------------------------------------


def test_an_answer_that_adds_a_write_takes_the_branch_step(tmp_path: Path, monkeypatch):
    root = with_remote(tmp_path)
    git(root, "switch", "-q", "main")
    assert run("init", "--path", str(root), *SKIP, "--yes").exit_code == 0  # SeamSpec waits: not installed
    commit(root, "set up")
    git(root, "switch", "-q", "main")
    git(root, "merge", "-q", "swerepo-setup")
    git(root, "branch", "-q", "-D", "swerepo-setup")
    main_before = git(root, "rev-parse", "main")
    # every file current: nothing to write until the SeamSpec question is answered no; then the switch, then Apply
    done = run("init", "--path", str(root), *SKIP, terminal=True, monkeypatch=monkeypatch, given="n\ny\ny\n")
    assert done.exit_code == 0, done.output
    assert "Set SeamSpec up too?" in done.output and "Create swerepo-setup from origin/main" in done.output
    assert current(root) == "swerepo-setup" and State.load(root).seamspec_declined
    assert git(root, "rev-parse", "main") == main_before and "declined" not in git(root, "show", "main:.swerepo.toml")


# --- round 3 (code review): P8-S11 to P8-S15 --------------------------------------------------------------------------


def _set_up_on_github(tmp_path: Path, monkeypatch) -> tuple[Path, FakeGh]:
    """A repository whose github files are committed on main, on GitHub with the workflow there: what's left is only
    applying GitHub's settings, and nothing is written locally."""
    root = github_project(tmp_path)
    fake = _on_github(root, tmp_path, monkeypatch)
    fake.workflow_on(SLUG)
    assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
    commit(root, "set up")
    return root, fake


class TestRoundThree:
    def test_p8_s11_a_github_only_run_suggests_no_commit_or_pull_request(self, tmp_path: Path, monkeypatch):
        root, fake = _set_up_on_github(tmp_path, monkeypatch)
        done = run("init", "--path", str(root), "--only", "github", "--yes", "--apply-github")
        assert done.exit_code == 0, done.output
        assert f"POST repos/{SLUG}/rulesets" in _changes(fake)
        assert "What's left" not in done.output, done.output  # everything applied, nothing by hand
        assert "git add -A" not in done.output and "gh pr create" not in done.output

    def test_p8_s11_a_no_to_anything_on_github_keeps_the_step(self, tmp_path: Path, monkeypatch):
        root, _ = _set_up_on_github(tmp_path, monkeypatch)
        # Apply? yes; the ruleset yes, the merge settings no, Dependabot alerts yes, security updates yes
        done = run("init", "--path", str(root), "--only", "github", terminal=True, monkeypatch=monkeypatch,
                   given="y\ny\nn\ny\ny\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        # the merge settings, said no to, can be applied now: the step names them alone (review P8-R05)
        assert "  Now" in done.output and "apply merge settings on GitHub now" in done.output, done.output
        assert done.output.rstrip().endswith("swerepo init --only github")
        assert "git add -A" not in done.output and "gh pr create" not in done.output

    def test_p8_s11_no_answer_from_github_keeps_the_step(self, tmp_path: Path, monkeypatch):
        root, fake = _set_up_on_github(tmp_path, monkeypatch)
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", 502, "Bad Gateway")
        done = run("init", "--path", str(root), "--only", "github", "--yes", "--apply-github")
        assert done.exit_code == 0, done.output
        assert "swerepo init --only github --yes --apply-github" in done.output.split("What's left", 1)[1]

    def test_p8_s12_update_json_has_branch_and_next(self, tmp_path: Path):
        root = git_init(tmp_path / "app")
        make(root, FILES)
        assert run("init", "--path", str(root), "--only", "docs", "--yes").exit_code == 0
        (root / "docs/adr/TEMPLATE.md").unlink()  # something for update to put back
        done = run("update", "--path", str(root), "--yes", "--json")
        assert done.exit_code == 0, done.output
        result = json.loads(done.output)
        assert result["branch"] is None and set(result["next"]) == {"before_merge", "after_merge"}

    def test_p8_s13_the_reminder_uses_the_resolved_default_branch(self, tmp_path: Path):
        root = local(tmp_path)
        git(root, "branch", "-m", "trunk")
        plan = Plan("app", ["docs"], [], False)
        plan.actions = [Action("docs", "create", "x.md", "")]
        plan.command, plan.default_branch, plan.github_live_branch = "update", "trunk", "main"
        lines = cli_module._reminder(plan, root, None, interactive=True, declined=False).before
        assert lines[0].startswith("commit on a branch, not on trunk"), lines

    def test_p8_s13_an_unsafe_github_branch_is_never_repeated(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        unsafe = "bad;rm"
        fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}, "allow_merge_commit": True,
                                       "default_branch": unsafe, "permissions": {"admin": True}})  # fmt: skip
        done = run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")
        # the ruleset waits, never sent; what can't block a pull request is applied (review P8-R, change 1)
        assert done.exit_code == 0 and unsafe not in done.output and _changes(fake) == NOT_THE_RULESET, done.output
        report = run("check", "--path", str(root), "--only", "github", "--json")
        assert unsafe not in report.output

    def test_p8_s13_a_dry_run_names_the_integration_branch(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path)
        monkeypatch.setattr(branches, "integration_branch", lambda default, protected=(): "develop")
        done = run("init", "--path", str(root), "--only", "docs", "--dry-run")
        assert "would write on swerepo-setup, from origin/develop" in done.output

    def test_p8_s15_a_ruleset_not_enforced_yet_waits_rather_than_blocks(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        assert run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes").exit_code == 0
        live = {**json.loads((root / ".github/swerepo/ruleset.json").read_text()), "enforcement": "disabled"}
        fake.set(f"GET repos/{SLUG}/rulesets", [{"id": 9, "name": "swerepo"}])
        fake.set(f"GET repos/{SLUG}/rulesets/9", live)
        found = json.loads(run("check", "--path", str(root), "--only", "github", "--json").output)["findings"]
        assert not [f for f in found if f["item"] == "github.ruleset.ci-ok"]
        assert any("waits: swerepo-ci.yml isn't on main yet" in f["message"] for f in found)

    def test_p8_s15_paused_security_updates_are_not_on(self, tmp_path: Path, monkeypatch):
        from swerepo import github

        fake = FakeGh(tmp_path / "gh", monkeypatch)
        fake.set(f"GET repos/{SLUG}", {"security_and_analysis": {"dependabot_security_updates": {"status": "enabled"}},
                                       "permissions": {"admin": True}})  # fmt: skip
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": True, "paused": True})
        assert github.GitHub(SLUG).dependabot("security_updates") == github.OFF

    def test_p8_s15_a_graph_off_with_alerts_already_on_is_a_step_by_hand(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        fake.set(f"GET repos/{SLUG}/vulnerability-alerts", None)
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": True, "paused": False})
        fake.responses.pop(f"GET repos/{SLUG}/dependency-graph/sbom")
        fake.save()
        done = run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")
        assert "by hand: turn on GitHub's dependency graph (Settings → Advanced Security)" in done.output, done.output


# --- Copilot's review of PR #26 ---------------------------------------------------------------------------------------


def _git_dir_names(root: Path) -> set[str]:
    """The names in the worktree's git folder exactly as stored (this disk may ignore case: compared as written)."""
    import os

    git_dir = Path(git(root, "rev-parse", "--absolute-git-dir").strip())
    return set(os.listdir(git_dir))


class TestCopilotPR26:
    def test_1_an_interactive_rebase_paused_at_edit_stops_it(self, tmp_path: Path):
        root = with_remote(tmp_path)
        make(root, {"a.txt": "1\n"})
        commit(root, "one")
        make(root, {"a.txt": "2\n"})
        commit(root, "two")
        editor = "sed -i.bak '1s/^pick/edit/'"  # the merge backend, paused at the first commit with a clean tree
        subprocess.run([*GIT, "-c", f"user.email={TEST_EMAIL}", "-c", f"sequence.editor={editor}", "-C", str(root),
                        "rebase", "-q", "-i", "HEAD~2"], capture_output=True, check=True)  # fmt: skip
        assert "rebase-merge" in _git_dir_names(root) and git(root, "status", "--porcelain") == ""
        assert {n for n in _git_dir_names(root) if n in branches.IN_PROGRESS} == {"rebase-merge"}
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "in progress" in done.output, done.output

    def test_1_an_apply_backend_rebase_with_a_clean_tree_stops_it(self, tmp_path: Path):
        root = with_remote(tmp_path)
        make(root, {"a.txt": "feat\n"})
        commit(root, "a on feat")
        git(root, "switch", "-q", "-c", "other", "origin/main")
        make(root, {"a.txt": "other\n"})
        commit(root, "a on other")
        subprocess.run([*GIT, "-c", f"user.email={TEST_EMAIL}", "-C", str(root), "rebase", "-q", "--apply", "feat"],
                       capture_output=True, check=False)  # fmt: skip
        git(root, "checkout", "HEAD", "--", "a.txt")  # resolved to HEAD's text: nothing staged, the rebase still open
        assert "rebase-apply" in _git_dir_names(root) and git(root, "status", "--porcelain", "-uno") == ""
        assert {n for n in _git_dir_names(root) if n in branches.IN_PROGRESS} == {"rebase-apply"}
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "in progress" in done.output, done.output

    def test_2_the_repositorys_hooks_never_run(self, tmp_path: Path):
        root = with_remote(tmp_path, ahead=True)
        hooks = tmp_path / "hooks"
        hooks.mkdir()
        marker = tmp_path / "ran"
        for name in ("post-checkout", "reference-transaction"):
            (hooks / name).write_text(f"#!/bin/sh\necho {name} >> '{marker}'\nexit 1\n")
            (hooks / name).chmod(0o755)
        git(root, "config", "core.hooksPath", str(hooks))
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0 and current(root) == "swerepo-setup", done.output
        assert not marker.exists()  # neither the switch nor the fetch ran project code

    def test_2_a_switch_that_fails_after_switching_is_undone(self, tmp_path: Path, monkeypatch):
        root = with_remote(tmp_path, ahead=True)
        real = branches._git

        def failing_after(where, *args, **kwargs):
            done = real(where, *args, **kwargs)
            if args[:1] == ("switch",) and "-c" in args:  # the switch onto swerepo-setup: done, then reported failed
                return subprocess.CompletedProcess(done.args, 1, done.stdout, "error: hook failed")
            return done

        monkeypatch.setattr(branches, "_git", failing_after)
        with pytest.raises(branches.BranchError):
            branches.switch(root, branches.base(root, "main"))
        monkeypatch.setattr(branches, "_git", real)
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)

    def test_3_an_ignored_file_the_base_tracks_stops_it(self, tmp_path: Path):
        root = with_remote(tmp_path, ahead=True)
        make(root, {".gitignore": "config.local\n"})
        commit(root, "ignore it on feat")
        source = tmp_path / "source"
        make(source, {"config.local": "theirs\n"})
        commit(source, "tracked on main")
        git(source, "push", "-q", f"file://{tmp_path}/remote.git", "main")
        (root / "config.local").write_text("mine\n")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 1 and "tracked on origin/main" in done.output, done.output
        assert (root / "config.local").read_text() == "mine\n" and current(root) == "feat"
        assert "swerepo-setup" not in heads(root)

    def test_3_going_back_never_overwrites_an_ignored_file(self, tmp_path: Path):
        root = with_remote(tmp_path)
        source = tmp_path / "source"
        make(source, {".gitignore": "notes.txt\n"})
        commit(source, "main ignores notes.txt")
        git(source, "push", "-q", f"file://{tmp_path}/remote.git", "main")
        make(root, {"notes.txt": "feat's\n"})
        git(root, "add", "-f", "notes.txt")
        commit(root, "feat tracks notes.txt")
        switched = branches.switch(root, branches.base(root, "main"))
        (root / "notes.txt").write_text("written while the prompt waited\n")  # ignored on swerepo-setup
        line = branches.switch_back(root, switched)
        assert "kept" in line and current(root) == "swerepo-setup", line
        assert (root / "notes.txt").read_text() == "written while the prompt waited\n"

    @pytest.mark.parametrize(
        ("workflow", "expected"),
        [
            ("jobs:\n  ci-ok:\n    name: aggregate\n    runs-on: x\n", "no ci-ok"),  # reports "aggregate"
            ("jobs:\n  all:\n    name: ci-ok\n    runs-on: x\n", "ready"),  # reports "ci-ok"
            ("jobs:\n  ci-ok:\n    name: 'ci-ok'\n    runs-on: x\n", "ready"),
            ("jobs:\n  ci-ok:\n    name: ${{ inputs.x }}\n    runs-on: x\n", "can't tell"),
            ("jobs:\n  ci-ok:\n    runs-on: x\n    strategy:\n      matrix:\n        v: [1, 2]\n", "can't tell"),
            ("jobs:\n  ci-ok:\n    runs-on: x\n", "ready"),
        ],
    )
    def test_4_the_check_name_decides(self, tmp_path: Path, monkeypatch, workflow: str, expected: str):
        from swerepo import github

        fake = FakeGh(tmp_path / "gh", monkeypatch)
        fake.workflow_on(SLUG, "name: swerepo-ci\non: [push]\n" + workflow)
        assert github.GitHub(SLUG).workflow_on("main")[0] == expected

    def test_5_security_updates_wait_until_alerts_are_known_on(self, tmp_path: Path, monkeypatch):
        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        fake.workflow_on(SLUG)
        fake.fail(f"GET repos/{SLUG}/vulnerability-alerts", 502, "Bad Gateway")
        fake.set(f"GET repos/{SLUG}/automated-security-fixes", {"enabled": False, "paused": False})
        done = run("init", "--path", str(root), "--only", "github", "--code-owner", "@dev", "--yes", "--apply-github")
        assert done.exit_code == 0, done.output
        assert not [c for c in _changes(fake) if c.startswith("PUT")], done.output
        assert "Dependabot security updates: waits for Dependabot alerts" in done.output

    def test_5_apply_never_sends_security_updates_without_alerts_known_on(self, tmp_path: Path, monkeypatch):
        from swerepo.init import apply_github

        root = github_project(tmp_path)
        fake = _on_github(root, tmp_path, monkeypatch)
        plan = Plan("app", ["github"], [], False)
        plan.github_slug, plan.github_apply = SLUG, {"security_updates": {}}  # alerts neither read as on nor planned
        done = apply_github(plan, root, ["security_updates"])
        assert done == ["Dependabot security updates not turned on: Dependabot alerts must be on first"]
        assert not [c for c in _changes(fake) if c.startswith("PUT")]

    def test_6_a_file_that_appears_while_apply_waits_goes_back_without_losing_it(self, tmp_path: Path, monkeypatch):
        import typer

        root = with_remote(tmp_path)
        real = typer.confirm

        def confirm(text, *args, **kwargs):
            if text == "Apply?":
                (root / "docs").mkdir(exist_ok=True)
                (root / "docs/PROGRESS.md").write_text("mine\n")  # one of the files the plan creates
                return True
            return real(text, *args, **kwargs)

        monkeypatch.setattr(typer, "confirm", confirm)
        done = run("init", "--path", str(root), "--only", "docs", terminal=True, monkeypatch=monkeypatch, given="y\n")
        assert done.exit_code == 1 and "appeared since the plan was made" in done.output, done.output
        assert current(root) == "feat" and "swerepo-setup" not in heads(root)
        assert (root / "docs/PROGRESS.md").read_text() == "mine\n"

    def test_7_push_commands_quote_the_branch(self):
        lines = reminder.build(
            command="update", default_branch="main", branch="topic;id;#", has_commits=True, github_remote=True,
            gh_ready=True, github_waits=False, interactive=True, before_merge=[], by_hand=[], asides=[],
        ).before  # fmt: skip
        assert lines[0].startswith("review and commit on topic;id;#:")  # shown as it is
        assert lines[1].split(": ", 1)[1].splitlines() == ["git push -u origin 'topic;id;#'", "gh pr create"]
        new = reminder.build(
            command="init", default_branch="a;b", branch="a;b", has_commits=False, github_remote=True,
            gh_ready=True, github_waits=False, interactive=True, before_merge=[], by_hand=[], asides=[],
        ).before  # fmt: skip
        assert "git push -u origin 'a;b'" in new[1]
