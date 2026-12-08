"""What the owner's three trials after PR #41 found (2026-12-07): services with a root project, services without one,
and a plain repository. Each test is one finding, fixed (ADR-20261207-59b5)."""

import json
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import github, reminder
from swerepo.check import run_check
from swerepo.cli import app

ORDERS, PAYMENTS, RECEIPTS = "services/orders", "services/payments", "services/receipts"
PYPROJECT = '[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.12"\ndependencies = []\n'
TEST = "def test_ok():\n    assert True\n"


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


def _service(name: str) -> dict[str, str]:
    return {"pyproject.toml": PYPROJECT.format(name=name), "uv.lock": "version = 1\n", "tests/test_ok.py": TEST}


def _in(folder: str, files: dict[str, str]) -> dict[str, str]:
    return {f"{folder}/{name}": text for name, text in files.items()}


def _findings(root: Path) -> dict[str, dict]:
    done = _cli("check", "--path", str(root), "--json")
    assert done.exit_code in (0, 1), done.output
    return {f["item"]: f for f in json.loads(done.output)["findings"]}


def _left(output: str) -> list[str]:
    return output.split("What's left", 1)[1].splitlines()


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """A root project with a first commit and a service, as trial A started."""
    root = make(git_init(tmp_path / "shop"), {**_service("shop"), **_in(ORDERS, _service("orders"))})
    commit(root, "Start")
    return root


def test_whats_left_adds_then_checks_then_commits(shop: Path):
    """Findings 1, 2 and 10: "What's left" put the tools to add after the commit and the push, never said to run the
    tests or `swerepo check` first, and joined commands with commas a paste carried into the shell."""
    done = _cli("init", "--path", str(shop), "--only", "docs,agents,ci", "--editors", "none", "--projects", ORDERS,
                "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    left = _left(done.output)
    steps = [line.strip() for line in left if line.strip()[:1].isdigit()]
    order = [next(i for i, s in enumerate(steps) if s.split(". ", 1)[1].startswith(start))
             for start in ("add the tools CI runs", "check it works", "review and commit")]  # fmt: skip
    assert order == sorted(order), steps  # add, then check, then commit
    at = next(i for i, line in enumerate(left) if "check it works" in line)
    runs = [line.strip() for line in left[at + 1 :] if line.startswith("       ")][:3]
    assert runs == [f"uv run pytest --ignore={ORDERS}", f"uv run --directory {ORDERS} pytest",
                    f"uv run --directory {ORDERS} ruff check ."]  # fmt: skip
    assert "       swerepo check" in left
    commands = [line.strip() for line in left if line.startswith("       ")]
    assert commands and not [run for run in commands if ", " in run or " then " in run]  # each runs on its own


def test_without_a_github_repository_alerts_come_before_the_first_ci_run():
    """Finding 8: the setup pull request's first run failed `ci-ok`, since dependency-review needs the dependency graph
    and "What's left" turned GitHub's settings on only after the merge. The default branch is pushed first, too: the
    branch pushed first becomes GitHub's default."""
    steps = reminder.build(
        command="init", default_branch="main", branch="swerepo-setup", has_commits=True, github_remote=False,
        gh_ready=True, github_waits=True, interactive=True, before_merge=[], by_hand=[], asides=[],
        dependency_review=True,
    ).before  # fmt: skip
    first = next(i for i, s in enumerate(steps) if s.startswith("put it on GitHub"))
    pushes = steps[first].split(": ", 1)[1].splitlines()
    assert pushes.index("git push -u origin main") < pushes.index("git push -u origin swerepo-setup")
    alerts = next(i for i, s in enumerate(steps) if s.startswith("turn on Dependabot alerts"))
    pull = next(i for i, s in enumerate(steps) if s.startswith("open the pull request"))
    assert first < alerts < pull, steps
    plain = reminder.build(
        command="init", default_branch="main", branch="swerepo-setup", has_commits=True, github_remote=False,
        gh_ready=True, github_waits=True, interactive=True, before_merge=[], by_hand=[], asides=[],
    ).before  # fmt: skip
    assert not [s for s in plain if s.startswith("turn on Dependabot alerts")]  # no dependency-review, no step


def test_cant_tell_says_why(shop: Path, monkeypatch):
    """Finding 3: with gh logged in and no GitHub repository, the "can't tell" lines said "needs gh, logged in"."""
    done = _cli("init", "--path", str(shop), "--only", "github", "--mode", "solo", "--code-owner", "none",
                "--no-copilot-review", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    monkeypatch.setattr(github.GitHub, "connect", classmethod(lambda cls, root: None))
    unknown = [f.message for f in run_check(shop, read_github=True).findings if "can't tell" in f.message]
    assert unknown and all(m.endswith("can't tell (no GitHub repository yet)") for m in unknown), unknown
    git(shop, "remote", "add", "origin", "https://github.com/acme/shop.git")
    unknown = [f.message for f in run_check(shop, read_github=True).findings if "can't tell" in f.message]
    assert unknown and all(m.endswith("can't tell (needs gh, logged in)") for m in unknown), unknown
    unknown = [f.message for f in run_check(shop, read_github=False).findings if "can't tell" in f.message]
    assert unknown and all(m.endswith("can't tell (never read with --ci)") for m in unknown), unknown


def test_check_names_how_to_create_the_repository_default_branch_first(shop: Path):
    """Check's fix for a missing GitHub repository was `gh repo create --source . --push`, which pushes the branch
    checked out: from the setup branch, that branch became GitHub's default."""
    done = _cli("init", "--path", str(shop), "--only", "github", "--mode", "solo", "--code-owner", "none",
                "--no-copilot-review", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    fix = _findings(shop)["github.live"]["fix"]
    assert "gh repo create --source . --remote origin --private && git push -u origin main" in fix


def test_a_repository_set_up_without_ci_is_told_how_to_add_it(tmp_path: Path):
    """Finding 9: with no root project, 0.3 never wrote nor recorded `ci`, and check said `ci – not chosen`, as if
    the person had declined it, never that nothing tests the services on pull requests. From 0.4 the fix writes the
    services' CI (review P11-D02 point 6); a warning, so the upgrade itself fails nothing."""
    files = {**_in(ORDERS, _service("orders")), **_in(PAYMENTS, _service("payments")),
             "services/harness/Cargo.toml": '[package]\nname = "harness"\n'}  # fmt: skip
    root = make(git_init(tmp_path / "rootless"), files)
    setup = ["--path", str(root), "--projects", f"{ORDERS},{PAYMENTS}", "--mode", "solo", "--code-owner", "none",
             "--no-seamspec", "--no-copilot-review", "--yes"]  # fmt: skip
    done = _cli("init", "--only", "docs,agents,github", "--editors", "none", *setup)  # what 0.3 recorded
    assert done.exit_code == 0, done.output
    found = _findings(root)
    assert "ci.chosen" not in found
    workflow = found["ci.workflow"]
    assert workflow["status"] == "missing" and not workflow["blocking"]
    for folder in (ORDERS, PAYMENTS, "services/harness"):
        assert f"{folder}/" in workflow["message"]
    assert workflow["fix"] == "swerepo init --only ci,github"
    done = _cli("init", "--only", "ci,github", *setup)
    assert done.exit_code == 0, done.output
    assert _findings(root)["ci.workflow"]["status"] == "ok"


def test_a_workspace_member_is_named(tmp_path: Path):
    """Finding 6: `uv init` inside services/ made the root a uv workspace with the service a member, so it shared the
    root's lock, which went stale; init and check said nothing."""
    workspace = '\n[tool.uv.workspace]\nmembers = ["services/*"]\nexclude = ["services/payments"]\n'
    services = {**_in(ORDERS, _service("orders")), **_in(PAYMENTS, _service("payments"))}
    files = {"pyproject.toml": PYPROJECT.format(name="shop") + workspace, "uv.lock": "version = 1\n",
             "tests/test_ok.py": TEST, **services}  # fmt: skip
    root = make(git_init(tmp_path / "shop"), files)
    done = _cli("init", "--path", str(root), "--only", "ci", "--projects", f"{ORDERS},{PAYMENTS}", "--yes")
    assert done.exit_code == 0, done.output
    assert f"{ORDERS}/ is a member of the root's uv workspace" in done.output
    assert f"{PAYMENTS}/ is a member" not in done.output  # excluded
    # listed, it is meant: check says nothing more (ADR-20261208-4d3b, "Change E, continued" point 7)
    assert f"ci.workspace:{ORDERS}" not in _findings(root)
    done = _cli("init", "--path", str(root), "--only", "ci", "--projects", PAYMENTS, "--yes")
    assert done.exit_code == 0, done.output
    found = _findings(root)
    member = found[f"ci.workspace:{ORDERS}"]  # not listed: it may have joined unasked
    assert member["status"] == "missing" and not member["blocking"]
    assert f"uv lock --directory {ORDERS}" in member["fix"]
    assert f"ci.workspace:{PAYMENTS}" not in found


def test_a_services_progress_starts_with_its_own_work(tmp_path: Path):
    """Finding 4: a service's starter `docs/PROGRESS.md` copied the root's Now, "Setting up the SWERepo standard",
    which is the root's change and recorded there."""
    root = make(git_init(tmp_path / "shop"), {**_service("shop"), **_in(ORDERS, _service("orders"))})
    done = _cli("init", "--path", str(root), "--only", "docs", "--projects", ORDERS, "--service-docs", "--yes")
    assert done.exit_code == 0, done.output
    assert "- Setting up the SWERepo standard (`swerepo init`)." in (root / "docs/PROGRESS.md").read_text()
    own = (root / ORDERS / "docs/PROGRESS.md").read_text()
    assert "- (what this service is working on)" in own and "Setting up" not in own


@pytest.fixture
def two_services(tmp_path: Path) -> Path:
    """Trial A's start: a root project and two services, set up with service docs and committed; then a third
    service, receipts, added later."""
    files = {**_service("shop"), **_in(ORDERS, _service("orders")), **_in(PAYMENTS, _service("payments"))}
    root = make(git_init(tmp_path / "shop"), files)
    done = _cli("init", "--path", str(root), "--only", "docs,agents", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS}", "--service-docs", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    commit(root, "Set up")
    make(root, _in(RECEIPTS, _service("receipts")))
    return root


def test_adding_a_service_names_contributings_missing_commands(two_services: Path):
    """Finding 5: listing a third service rewrote AGENTS.md and prepare-pr.md, but CONTRIBUTING.md, a starter file, kept
    its old Test step with no word about it."""
    done = _cli("init", "--path", str(two_services), "--only", "docs,agents", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS},{RECEIPTS}", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    note = next(line for line in done.output.splitlines() if "CONTRIBUTING.md is yours, so its Test step" in line)
    assert f"`uv run --directory {RECEIPTS} pytest`" in note
    assert f"`uv run --directory {ORDERS} pytest`" not in note  # it has that one
    again = _cli("init", "--path", str(two_services), "--only", "docs,agents", "--editors", "none", "--dry-run")
    assert "CONTRIBUTING.md is yours, so its Test step" not in again.output  # only when the projects change


def test_adding_a_service_says_to_list_it_in_the_root_spec(two_services: Path):
    """Finding 7: a third service got the note for a single project growing services ("move what each service does
    into its own spec…"), when the root spec already lists its services and only needs the new one added."""
    done = _cli("init", "--path", str(two_services), "--only", "docs", "--projects", f"{ORDERS},{PAYMENTS},{RECEIPTS}",
                "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert f"SPEC.md is yours: add {RECEIPTS} to its Services list" in done.output
    assert f"[`{RECEIPTS}`]({RECEIPTS}/SPEC.md)" in done.output
    assert "move what each service does into its own spec" not in done.output


# Copilot's review of PR #42: one test a finding.


def test_a_workspace_members_folder_is_quoted_in_checks_fix(tmp_path: Path):
    """A detected folder's name isn't checked as `--projects`' are: pasted unquoted, `services/order api` breaks the
    command, and a name with `;` runs another one."""
    odd = "services/order api"
    workspace = '\n[tool.uv.workspace]\nmembers = ["services/*"]\n'
    files = {"pyproject.toml": PYPROJECT.format(name="shop") + workspace, "uv.lock": "version = 1\n",
             "tests/test_ok.py": TEST, **_in(odd, _service("orders"))}  # fmt: skip
    root = make(git_init(tmp_path / "shop"), files)
    assert _cli("init", "--path", str(root), "--only", "ci", "--yes").exit_code == 0
    assert "uv lock --directory 'services/order api'" in _findings(root)[f"ci.workspace:{odd}"]["fix"]


def test_the_first_push_runs_in_the_folder_given_with_path():
    """`init --path target` run from another checkout: creating and pushing the repository from the current folder
    would put the wrong one on GitHub. Each command runs in `target`, in a subshell, so none moves the shell."""
    steps = reminder.build(
        command="init", default_branch="main", branch="swerepo-setup", has_commits=True, github_remote=False,
        gh_ready=True, github_waits=True, interactive=False, before_merge=[], by_hand=[], asides=[],
        dependency_review=True, folder="target dir",
    ).before  # fmt: skip
    first = next(s for s in steps if s.startswith("put it on GitHub"))
    runs = first.split(": ", 1)[1].splitlines()
    assert runs[0] == "(cd 'target dir' && gh repo create --source . --remote origin --private)"
    assert all(run.startswith("(cd 'target dir' && ") and run.endswith(")") for run in runs), runs
    for start in ("turn on Dependabot alerts", "open the pull request", "once CI passes"):
        step = next(s for s in steps if s.startswith(start))
        assert "(cd 'target dir' && " in step, step
    here = reminder.build(
        command="init", default_branch="main", branch="swerepo-setup", has_commits=True, github_remote=False,
        gh_ready=True, github_waits=True, interactive=False, before_merge=[], by_hand=[], asides=[],
    ).before  # fmt: skip
    assert not [s for s in here if "cd " in s]  # run where it is: nothing to move to


def test_the_alerts_step_applies_githubs_settings_without_asking():
    """With `--yes`, `swerepo init --only github --yes` writes nothing to GitHub without `--apply-github`: the alerts,
    and the dependency graph, would stay off for the first CI run."""
    steps = reminder.build(
        command="init", default_branch="main", branch="swerepo-setup", has_commits=True, github_remote=False,
        gh_ready=True, github_waits=True, interactive=False, before_merge=[], by_hand=[], asides=[],
        dependency_review=True,
    ).before  # fmt: skip
    alerts = next(s for s in steps if s.startswith("turn on Dependabot alerts"))
    assert alerts.endswith("swerepo init --only github --yes --apply-github")


def test_a_rootless_repositorys_own_workflow_is_named_not_said_missing(tmp_path: Path):
    """A repository with no root project may test its services with a workflow of its own: check names it and how
    the ruleset can require it, rather than saying nothing tests them."""
    workflow = ("name: test\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
                f"      - uses: actions/checkout@v4\n      - run: uv run --directory {ORDERS} pytest\n")  # fmt: skip
    files = {**_in(ORDERS, _service("orders")), ".github/workflows/test.yml": workflow}
    root = make(git_init(tmp_path / "rootless"), files)
    done = _cli("init", "--path", str(root), "--only", "docs,agents,github", "--projects", ORDERS, "--editors",
                "none", "--mode", "solo", "--code-owner", "none", "--no-seamspec", "--no-copilot-review",
                "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    found = _findings(root)["ci.workflow"]
    assert "test.yml runs tests" in found["message"] and "nothing tests" not in found["message"]
    assert "extra_required_checks" in found["fix"]


@pytest.mark.parametrize(
    ("members", "exclude", "expected"),
    [
        (["services/**/api"], [], ["services/api", "services/group/api"]),  # ** matches no folder, or several
        (["services/*"], [], ["services/api"]),  # * stays within one folder
        (["services/*", "services/group/*"], ["services/group/api"], ["services/api"]),
    ],
)
def test_workspace_members_match_as_uv_and_ci_do(tmp_path: Path, members, exclude, expected):
    """`fnmatch` matched `services/*` across folders and missed `services/**/api` for `services/api`: init and check
    then disagreed with the lock-file detection CI's install command uses."""
    from swerepo import ci

    workspace = f"\n[tool.uv.workspace]\nmembers = {json.dumps(members)}\nexclude = {json.dumps(exclude)}\n"
    make(tmp_path, {"pyproject.toml": PYPROJECT.format(name="shop") + workspace})
    assert ci.workspace_members(tmp_path, ["services/api", "services/group/api"]) == expected


def test_a_service_with_its_own_spec_is_still_named_for_the_services_list(two_services: Path):
    """The Services-list note came only for a spec SWERepo made: a service added with its own SPEC.md was adopted and
    never named for the root spec's list."""
    make(two_services, {f"{RECEIPTS}/SPEC.md": "# Receipts\n\nWhat receipts does.\n"})
    done = _cli("init", "--path", str(two_services), "--only", "docs", "--projects",
                f"{ORDERS},{PAYMENTS},{RECEIPTS}", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert f"SPEC.md is yours: add {RECEIPTS} to its Services list" in done.output
    again = _cli("init", "--path", str(two_services), "--only", "docs", "--dry-run")
    assert "Services list" not in again.output  # only when the listed projects change
