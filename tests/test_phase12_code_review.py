"""Gemini's code review of Phase 12, round 1 (P12-F01 to P12-F06): each fix, as the person meets it."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from test_phase12_dependencies import CRATE, GO_MOD, _append, _branch_with, _pr, _unread
from test_phase12_start import staged  # noqa: F401 (the fixture)
from typer.testing import CliRunner

from swerepo import start
from swerepo.cli import app
from swerepo.init import NOTE, make_plan

FULL = ["--yes", "--no-seamspec", "--code-owner", "none", "--no-copilot-review", "--editors", "none"]


def _init(root: Path, *args: str):
    return CliRunner().invoke(app, ["init", "--path", str(root), *args])


def _committed(root: Path, files: dict[str, str]) -> Path:
    make(git_init(root), files)
    commit(root, "first")
    return root


# --- P12-F01: a Go or Rust repository's ruleset requires ci-ok -----------------------------------------------------


@pytest.mark.parametrize(
    "files, projects",
    [
        ({"go.mod": GO_MOD, "main.go": "package main\n"}, []),
        ({"Cargo.toml": CRATE.format(name="tool"), "src/main.rs": "fn main() {}\n"}, []),
        ({"services/api/go.mod": GO_MOD}, ["--projects", "services/api"]),
        ({"services/pay/Cargo.toml": CRATE.format(name="pay"), "services/pay/src/main.rs": "fn main() {}\n"},
         ["--projects", "services/pay"]),
    ],
    ids=["go-root", "rust-root", "go-service", "rust-service"],
)  # fmt: skip
def test_a_go_or_rust_repository_requires_ci_ok_from_the_first_run(tmp_path, files, projects):
    root = make(git_init(tmp_path / "repo"), files)
    first = _init(root, *FULL, *projects)
    assert first.exit_code == 0, first.output
    ruleset = json.loads((root / ".github/swerepo/ruleset.json").read_text())
    checks = [rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks"]
    assert [c["context"] for c in checks[0]["parameters"]["required_status_checks"]] == ["ci-ok"]
    again = _init(root, *FULL, *projects)
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output


# --- P12-F02: a start init would refuse is refused before anything runs ---------------------------------------------


@pytest.mark.parametrize(
    "specs, says",
    [
        (["macos=go"], "test-macos, which swerepo-ci.yml already uses"),
        (["a~b=go"], "name the folder with letters"),
        (["my service=rust"], "name the folder with letters"),
        (["services/a-b=go", "services/a_b=go"], "would both have the jobs lint-services-a-b"),
    ],
)
def test_a_start_init_would_refuse_changes_nothing(tmp_path, specs, says, monkeypatch):
    root = _committed(tmp_path / "repo", {"README.md": "# Repo\n"})
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    monkeypatch.setattr(start, "_stage", lambda *a: pytest.fail("a starter ran"))
    starts = [arg for spec in specs for arg in ("--start", spec)]
    done = _init(root, *starts, "--only", "ci", "--yes", "--editors", "none")
    assert done.exit_code == 2 and says in done.output, done.output
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True)
    assert status.stdout == ""
    branch = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True)
    assert branch.stdout.strip() == "main"  # no setup branch either


def test_a_start_that_would_leave_its_workspace_all_listed_is_refused_first(tmp_path, monkeypatch):
    root = make(git_init(tmp_path / "repo"), {"cli/Cargo.toml": '[workspace]\nmembers = ["*"]\n'})
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    monkeypatch.setattr(start, "_stage", lambda *a: pytest.fail("a starter ran"))
    done = _init(root, "--projects", "cli", "--start", "cli/a=rust", "--only", "ci", "--yes", "--editors", "none")
    assert done.exit_code == 2 and "members would all be listed" in done.output, done.output
    assert not (root / "cli/a").exists()


# --- P12-F03: a starter's failure names no path of the machine's -----------------------------------------------------


def _fails_with(text: str) -> list[str]:
    return [sys.executable, "-c", f"import sys; sys.stderr.write({text!r}); sys.exit(3)"]


def test_a_failing_tool_s_line_has_no_path_of_the_machine_s(tmp_path):
    root, staging = tmp_path / "repo", tmp_path / "staging"
    root.mkdir()
    staging.mkdir()
    line = f"error: {staging}/Cargo.toml in {root} cached under {Path.home()}/.cargo and /Users/me/x\n"
    with pytest.raises(start.StartError) as error:
        start._run(_fails_with(line), staging, "cargo init", root)
    message = str(error.value)
    assert message.startswith("cargo init failed (exit status 3): error: <folder>/Cargo.toml in <folder>")
    for leak in (str(tmp_path), str(Path.home()), "/Users/me"):
        assert leak not in message


def test_init_json_names_no_path_when_a_starter_fails(tmp_path, monkeypatch):
    root = git_init(tmp_path / "repo")
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")

    def stage(repository: Path, step: start.Step, staging: Path) -> None:
        start._run(_fails_with(f"failed to read {staging}/Cargo.toml under {repository.resolve()}\n"), staging,
                   "cargo init", repository)  # fmt: skip

    monkeypatch.setattr(start, "_stage", stage)
    done = _init(root, "--start", "rust", "--only", "ci", "--yes", "--json")
    assert done.exit_code == 1 and "cargo init failed" in done.output, done.output
    assert str(tmp_path) not in done.output and str(tmp_path.resolve()) not in done.output
    assert not (root / "Cargo.toml").exists()


# --- P12-F04: the dependency rule's three false alarms --------------------------------------------------------------


def test_an_internal_path_crate_with_a_version_for_publishing_is_internal(tmp_path):
    root = _branch_with(tmp_path, {"Cargo.toml": CRATE.format(name="tool")})
    _append(root, "Cargo.toml", '\n[dependencies]\ncommon = { path = "crates/common", version = "0.1.0" }\n')
    assert "pr.dependencies" not in _pr(root)


def test_go_mod_with_tabs_and_empty_blocks_reads_as_go_does(tmp_path):
    root = _branch_with(tmp_path, {"go.mod": GO_MOD})
    _append(root, "go.mod", "\nrequire ()\nretract ()\nrequire\t(\n\tgithub.com/a/b\tv1.0.0\n)\ntoolchain\tgo1.24.1\n")
    assert _unread(root) == []
    assert _pr(root)["pr.dependencies"].message == "new dependency github.com/a/b needs an ADR"


def test_a_member_renamed_with_its_dependency_adds_nothing(tmp_path):
    workspace = '[workspace]\nmembers = ["crates/*"]\n'
    old = CRATE.format(name="old") + '\n[dependencies]\nserde = "1"\n'
    root = _branch_with(tmp_path, {"Cargo.toml": workspace, "crates/old/Cargo.toml": old})
    subprocess.run(["git", "-C", str(root), "mv", "crates/old", "crates/new"], check=True)
    text = (root / "crates/new/Cargo.toml").read_text().replace('name = "old"', 'name = "new"')
    (root / "crates/new/Cargo.toml").write_text(text)
    commit(root, "Rename the crate")
    assert "pr.dependencies" not in _pr(root)  # serde was the workspace's at the merge base too


# --- P12-F05: check, AGENTS.md and the gradual note know Go and Rust -------------------------------------------------


def test_check_sends_a_go_root_without_ci_to_init(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"go.mod": GO_MOD})
    assert _init(root, "--only", "docs,agents", "--yes", "--editors", "none").exit_code == 0
    done = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "ci"])
    assert "Next: swerepo init --only ci" in done.output, done.output


def test_a_rootless_go_repository_lists_go_commands_not_uv(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"services/api/go.mod": GO_MOD})
    assert _init(root, "--only", "docs,agents", "--yes", "--editors", "none").exit_code == 0
    agents = (root / "AGENTS.md").read_text()
    assert "- In `services/api`: `(cd services/api && go mod download)`" in agents
    assert "uv sync" not in agents and "uv run pytest" not in agents


def test_the_gradual_lint_note_updates_the_agents_commands_too(tmp_path):
    root = _committed(tmp_path / "repo", {"go.mod": GO_MOD})
    plan = make_plan(root, only=["ci"], hosts=[])
    notes = [a.note for a in plan.actions if a.verb == NOTE and a.note]
    assert any('set lint = "strict"' in note and "swerepo update --only ci,agents" in note for note in notes), notes


# --- P12-F06: add service without docs, and a go.work's version ----------------------------------------------------


def test_add_service_without_docs_names_no_adr_or_progress_command(tmp_path, staged):  # noqa: F811
    root = make(git_init(tmp_path / "repo"), {"services/api/go.mod": GO_MOD})
    assert _init(root, "--projects", "services/api", "--only", "agents,ci", "--yes", "--editors", "none").exit_code == 0
    commit(root, "set up")
    done = CliRunner().invoke(app, ["add", "service", "billing", "--lang", "rust", "--path", str(root), "--yes"])
    assert done.exit_code == 0, done.output
    assert "adr new" not in done.output and "progress new" not in done.output


@pytest.mark.parametrize("work, edited", [("1.24", True), ("1.27", False), ("1.26", False)])
def test_a_module_joining_a_go_work_lowers_its_go_line_never_raises_it(tmp_path, monkeypatch, work, edited):
    root = make(tmp_path / "repo", {"go.work": f"go {work}\n\nuse ./api\n", "api/go.mod": GO_MOD})
    runs: list[list[str]] = []

    def run(args, cwd, what, repository=None):
        runs.append(args)
        if args[:3] == ["go", "mod", "init"]:
            (cwd / "go.mod").write_text(f"module {args[3]}\n\ngo 1.26\n")

    monkeypatch.setattr(start, "_run", run)
    step = start.plan_starts(root, start.parse(["pay=go"]), "example.com/shop")[0]
    staging = tmp_path / "staging"
    staging.mkdir()
    start._stage(root, step, staging)
    assert (["go", "mod", "edit", f"-go={work}"] in runs) is edited


# --- answer 4 to "Not verified": a uv workspace settles from the cache first --------------------------------------


@pytest.mark.parametrize(
    "offline_works, calls", [(True, ["uv lock --offline"]), (False, ["uv lock --offline", "uv lock"])]
)
def test_a_uv_workspace_locks_from_the_cache_before_the_network(tmp_path, monkeypatch, offline_works, calls):
    workspace = '[project]\nname = "shop"\nversion = "0.1.0"\n\n[tool.uv.workspace]\nmembers = ["services/*"]\n'
    root = make(tmp_path / "repo", {"pyproject.toml": workspace, "uv.lock": "version = 1\n"})
    step = start.plan_starts(root, start.parse(["services/pay=python"]), None)[0]
    assert step.join is not None and step.join.lock == "uv.lock"
    ran: list[str] = []

    def run(args, cwd, what, repository=None):
        ran.append(" ".join(args))
        if args == ["uv", "lock", "--offline"] and not offline_works:
            raise start.StartError("uv lock --offline failed (exit status 2): no cache")

    monkeypatch.setattr(start, "_run", run)
    assert start._settle(root, step) is None
    assert ran == calls
