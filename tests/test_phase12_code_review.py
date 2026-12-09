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

from swerepo import cli, prrules, start
from swerepo.cli import app
from swerepo.init import NOTE, make_plan

FULL = ["--yes", "--no-seamspec", "--code-owner", "none", "--no-copilot-review", "--editors", "none"]


def _init(root: Path, *args: str, input: str | None = None):
    return CliRunner().invoke(app, ["init", "--path", str(root), *args], input=input)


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
        (["services/a-b=go", "services/a_b=go"], "would both have a job named lint-services-a-b"),
        (["api=go", "macos-api=go"], "api and macos-api would both have a job named test-macos-api"),  # P12-F09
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


# --- code round 2 ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args, says",
    [
        (["--start", "go", "--service-docs", "--only", "docs,ci"], "list them with --projects"),
        (["--start", "services/api=go", "--service-docs", "--only", "ci"], "it needs the docs component"),
        (["--start", "services/api=go", "--no-service-docs", "--only", "ci"], "it needs the docs component"),
    ],
)
def test_a_service_docs_flag_init_would_refuse_changes_nothing(tmp_path, monkeypatch, args, says):  # P12-F08
    root = _committed(tmp_path / "repo", {"README.md": "# Repo\n"})
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    monkeypatch.setattr(start, "_stage", lambda *a: pytest.fail("a starter ran"))
    done = _init(root, *args, "--go-module", "example.com/a", "--yes")
    assert done.exit_code == 2 and says in done.output, done.output
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True)
    branch = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True)
    assert status.stdout == "" and branch.stdout.strip() == "main"


def test_the_menu_without_docs_never_asks_about_service_docs(tmp_path, staged, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    root = tmp_path / "shop"
    root.mkdir()
    answers = "\n".join(["2", "", "orders", "", "pay", "go", "", "", "y"]) + "\n"
    done = _init(root, "--only", "agents,ci", "--editors", "none", input=answers)
    assert done.exit_code == 0, done.output
    assert "Give each service its own ADRs and spec?" not in done.output
    assert (root / "services/pay/main_test.go").is_file()


def test_add_service_without_docs_never_asks_about_service_docs(tmp_path, staged, monkeypatch):  # noqa: F811
    root = make(git_init(tmp_path / "repo"), {"services/api/go.mod": GO_MOD})
    assert _init(root, "--projects", "services/api", "--only", "agents,ci", "--yes", "--editors", "none").exit_code == 0
    commit(root, "set up")
    monkeypatch.setattr(cli, "_interactive", lambda: True)  # a terminal: what isn't given is asked, then Apply?
    args = ["add", "service", "billing", "--lang", "rust", "--path", str(root)]
    done = CliRunner().invoke(app, args, input="\ny\ny\n")  # the folder, the branch, Apply?
    assert done.exit_code == 0, done.output
    assert "Give each service its own ADRs and spec?" not in done.output and (root / "services/billing").is_dir()


def test_a_root_with_jobs_leaves_macos_names_free(tmp_path, staged):  # noqa: F811 (P12-F09)
    root = _committed(tmp_path / "repo", {"README.md": "# Repo\n"})
    done = _init(root, "--start", "go", "--start", "api=go", "--start", "macos-api=go", "--go-module", "example.com/a",
                 "--only", "ci", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output


def test_a_listed_crate_leaving_its_workspace_resolves_the_base_from_the_base(tmp_path):  # P12-F10
    workspace = (
        '[workspace]\nmembers = ["crates/*"]\n\n[workspace.dependencies]\n'
        'http = { package = "reqwest", version = "0.12" }\ncommon = { path = "crates/common" }\n'
    )
    api = CRATE.format(name="api") + "\n[dependencies]\nhttp.workspace = true\ncommon.workspace = true\n"
    files = {"Cargo.toml": workspace, "crates/common/Cargo.toml": CRATE.format(name="common"),
             "crates/api/Cargo.toml": api}  # fmt: skip
    root = _branch_with(tmp_path, files, projects=["crates/api"], service_docs=True)
    (root / "Cargo.toml").write_text(workspace.replace('members = ["crates/*"]', 'members = ["crates/common"]'))
    detached = CRATE.format(name="api") + '\n[dependencies]\nreqwest = "0.12"\ncommon = { path = "../common" }\n'
    (root / "crates/api/Cargo.toml").write_text(detached)
    commit(root, "Detach the api crate")
    found = _pr(root)
    assert "pr.dependencies.crates/api" not in found and "pr.dependencies" not in found, found


def test_a_workspace_s_own_manifest_is_never_its_member():  # P12-F10
    files = ["cli/Cargo.toml", "cli/a/Cargo.toml", "cli/b/Cargo.toml"]
    assert prrules._cargo_members_at({"members": ["**"]}, "cli", files) == ["cli/a", "cli/b"]


def test_the_path_as_given_is_kept_out_of_a_tool_s_error(tmp_path, monkeypatch):  # P12-F11
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    seen: list[tuple[Path, ...]] = []
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")

    def stage(repository: Path, step: start.Step, staging: Path) -> None:
        seen.append(start._GIVEN.get())
        raise start.StartError("stop")

    monkeypatch.setattr(start, "_stage", stage)
    step = start.plan_starts(link, start.parse(["rust"]), None)[0]
    with pytest.raises(start.StartError):
        start.run(link, step)
    assert seen == [(link.absolute(),)] and start._GIVEN.get() == ()
    token = start._GIVEN.set((Path("/opt/link-to-repo"),))
    try:
        assert start._scrub("error: /opt/link-to-repo/Cargo.toml") == "error: <folder>/Cargo.toml"
    finally:
        start._GIVEN.reset(token)


# --- code round 3 ---------------------------------------------------------------------------------------------------


def test_a_trailing_slash_on_projects_reads_as_init_reads_it(tmp_path, monkeypatch):  # P12-F12
    files = {"Cargo.toml": '[workspace]\nmembers = ["*"]\n', "core/Cargo.toml": CRATE.format(name="core"),
             "core/src/lib.rs": "\n"}  # fmt: skip
    root = _committed(tmp_path / "repo", files)
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    monkeypatch.setattr(start, "_stage", lambda *a: pytest.fail("a starter ran"))
    done = _init(root, "--projects", "core/", "--start", "api=rust", "--start", "macos-api=rust", "--only", "ci",
                 "--yes")  # fmt: skip
    assert done.exit_code == 2 and "would both have a job named test-macos-api" in done.output, done.output
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True)
    assert status.stdout == ""


def test_a_trailing_slash_on_a_started_folder_listed_too_is_one_project(tmp_path, staged):  # noqa: F811 (P12-F12)
    root = _committed(tmp_path / "repo", {"services/api/go.mod": GO_MOD})
    done = _init(root, "--projects", "services/api/", "--start", "services/api=go", "--start", "services/pay=go",
                 "--go-module", "example.com/a", "--only", "ci", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert workflow.count("  test-services-api:\n") == 1 and "  test-services-pay:\n" in workflow


def test_a_nested_workspace_s_member_is_never_the_outer_workspace_s(tmp_path):  # P12-F13
    outer = '[workspace]\nmembers = ["crates/*", "examples/**"]\n'
    inner = CRATE.format(name="inner")
    files = {"Cargo.toml": outer, "examples/subws/Cargo.toml": '[workspace]\nmembers = ["inner"]\n',
             "examples/subws/inner/Cargo.toml": inner}  # fmt: skip
    root = _branch_with(tmp_path, files)
    _append(root, "examples/subws/inner/Cargo.toml", '\n[dependencies]\nserde = "1"\n')
    assert "pr.dependencies" not in _pr(root)  # the nested workspace's crate, not the root's


# --- Copilot on PR #51 ----------------------------------------------------------------------------------------------

IMPLICIT = {
    "Cargo.toml": '[workspace]\nmembers = ["api"]\nexclude = ["tools"]\n',
    "api/Cargo.toml": CRATE.format(name="api") + '\n[dependencies]\ncore = { path = "../core" }\n'
    'tool = { path = "../tools/tool" }\n',
    "api/src/main.rs": "fn main() {}\n",
    "core/Cargo.toml": CRATE.format(name="core") + '\n[dependencies]\nbase = { path = "../base" }\n',
    "core/src/lib.rs": "\n",
    "base/Cargo.toml": CRATE.format(name="base"),
    "base/src/lib.rs": "\n",
    "tools/tool/Cargo.toml": CRATE.format(name="tool"),
    "tools/tool/src/lib.rs": "\n",
}


def test_a_member_s_path_dependencies_inside_the_workspace_are_members_too(tmp_path):
    """Cargo makes every path dependency inside the workspace's folder a member, through members' own path
    dependencies too, unless `exclude` names it: listing `api` alone leaves the root's jobs for `core` and `base`."""
    from swerepo import ci
    from swerepo.detect import detect

    root = _committed(tmp_path / "repo", IMPLICIT)
    files = detect(root).files
    assert ci.cargo_members(root, ".", files) == ["api", "base", "core"]
    assert ci.cargo_workspace(root, "core") == "." and ci.cargo_workspace(root, "tools/tool") is None
    assert ci.cargo_has_own_work(root, ".", ["api"], files)
    done = _init(root, "--projects", "api", "--only", "ci", "--yes")
    assert done.exit_code == 0, done.output
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert "cargo test --workspace --exclude api" in workflow, workflow


def test_a_new_dependency_of_an_implicit_member_needs_an_adr(tmp_path):
    root = _branch_with(tmp_path, IMPLICIT, projects=["api"], service_docs=True)
    _append(root, "core/Cargo.toml", 'serde = "1"\n')
    assert "pr.dependencies" in _pr(root)  # core is the root workspace's, through api's path dependency


def test_a_member_in_a_non_ascii_folder_adds_no_dependency(tmp_path):
    files = {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
             "crates/é/Cargo.toml": CRATE.format(name="e") + '\n[dependencies]\nserde = "1"\n'}  # fmt: skip
    root = _branch_with(tmp_path, files)
    _append(root, "README.md", "More.\n")
    assert "pr.dependencies" not in _pr(root)  # git's file list read as git writes it, unquoted


def _privacy_2_in(copy: Path) -> list[str]:
    """`hygiene/privacy@2`'s scan in a copy of the staged tree (no `.git`), as SeamSpec's commit check runs it."""
    import importlib.util

    from swerepo import seamspec_component as ssc
    from swerepo.render import TemplateStore

    code = TemplateStore().get(ssc.HYGIENE["privacy"].template).render({})
    make(copy, {".seamspec/config.toml": 'mode = "enforced"\n', ".seamspec/tests/test_privacy.py": code})
    spec = importlib.util.spec_from_file_location("privacy_2", copy / ".seamspec/tests/test_privacy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._findings()


def test_privacy_2_scans_a_staged_target_folder_and_skips_cargo_s_build_output(tmp_path):
    at = "@"
    make(tmp_path / "copy", {"target/notes.txt": "alice" + at + "mail.test.com\n"})
    assert _privacy_2_in(tmp_path / "copy") == ["target/notes.txt:1: email address"]
    built = {"target/CACHEDIR.TAG": "Signature: 8a477f597d28d172789f06886806bc55\n",
             "target/debug/app.d": "/" + "Users/alice/.cargo/registry/src/lib.rs\n"}  # fmt: skip
    make(tmp_path / "built", built)
    assert _privacy_2_in(tmp_path / "built") == []  # Cargo's own build folder, made by a rule run in the copy
