"""Phase 12's init (ADR-20261208-4d3b, change A): Go and Rust projects read from disk, at the root or listed with
`--projects`, a Cargo workspace's members included (review P12-D10, P12-D23, P12-D24)."""

import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import ci, rebuild
from swerepo.detect import cargo_workspace, detect
from swerepo.init import NOTE, UsageError, apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
WORKSPACE = '[workspace]\nmembers = ["crates/*", "services/billing"]\nresolver = "2"\n'


def _rust_workspace(root: Path, extra: str = "") -> Path:
    """A virtual Cargo workspace at the root: `crates/api` and `services/billing` (whose package is `billing-svc`)."""
    return make(git_init(root), {
        "Cargo.toml": WORKSPACE + extra, "Cargo.lock": "version = 4\n",
        "crates/api/Cargo.toml": CRATE.format(name="api"), "crates/api/src/lib.rs": "",
        "services/billing/Cargo.toml": CRATE.format(name="billing-svc"), "services/billing/src/main.rs": "",
    })  # fmt: skip


def _state(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8"))


def _notes(plan) -> list[str]:
    return [a.note for a in plan.actions if a.verb == NOTE]


def _rebuilt(root: Path) -> str:
    record = _state(root)["files"][WORKFLOW]
    inputs = rebuild.workflow_from(record["inputs"])
    return ci.render_workflow(TemplateStore(), inputs, int(record["template"].split("@")[1]))[1]


# --- detection --------------------------------------------------------------------------------------------------


def test_a_cargo_workspaces_members_are_its_own_not_a_monorepo(tmp_path):
    root = _rust_workspace(tmp_path)
    assert cargo_workspace(root, "crates/api") == "."
    assert cargo_workspace(root, "services/billing") == "."
    assert cargo_workspace(root, ".") is None
    assert not detect(root).is_monorepo


def test_a_crate_outside_members_or_excluded_is_a_project_of_its_own(tmp_path):
    root = _rust_workspace(tmp_path, 'exclude = ["crates/old"]\n')
    make(root, {"crates/old/Cargo.toml": CRATE.format(name="old"), "tools/gen/Cargo.toml": CRATE.format(name="gen")})
    assert cargo_workspace(root, "crates/old") is None
    assert cargo_workspace(root, "tools/gen") is None
    assert detect(root).is_monorepo


def test_a_nested_workspace_is_found_from_its_member(tmp_path):
    make(git_init(tmp_path), {
        "cli/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
        "cli/crates/core/Cargo.toml": CRATE.format(name="core"),
    })  # fmt: skip
    assert cargo_workspace(tmp_path, "cli/crates/core") == "cli"
    assert cargo_workspace(tmp_path, "cli") is None


# --- a Go or Rust root ------------------------------------------------------------------------------------------


def test_a_new_go_root_gets_strict_go_jobs_on_workflow_6(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), "go.sum": "", "x.go": "package x\n"})
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any("Go at the root; lint: strict" in (a.note or "") for a in plan.actions)
    apply(plan, root)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    state = _state(root)
    assert state["files"][WORKFLOW]["template"] == "ci/workflow@6"
    assert "go-version-file: go.mod" in text and "uv sync" not in text
    assert state["values"]["lint"] == "strict"
    assert "python" not in state["values"] and "ci_install" not in state["values"]
    assert _rebuilt(root) == text  # the record alone rebuilds it (inv_7bc9c95a)
    again = make_plan(root, only=["ci"], hosts=[])
    assert [a.verb for a in again.actions if a.path == WORKFLOW] == ["current"]


def test_an_existing_go_codebase_without_lint_settings_starts_gradual(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), "x.go": "package x\n"})
    commit(root)
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any('set lint = "strict" under [values]' in note for note in _notes(plan))
    apply(plan, root)
    assert _state(root)["values"]["lint"] == "gradual"
    assert "steps.changed.outputs.base" in (root / WORKFLOW).read_text(encoding="utf-8")


def test_an_existing_go_codebase_with_golangci_settings_is_strict(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), ".golangci.yml": 'version: "2"\n'})
    commit(root)
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    assert _state(root)["values"]["lint"] == "strict"


def test_a_recorded_strict_lint_is_kept(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), "x.go": "package x\n"})
    commit(root)
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    path = root / ".swerepo.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('lint = "gradual"', 'lint = "strict"'), encoding="utf-8")
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    assert "steps.changed.outputs.base" not in (root / WORKFLOW).read_text(encoding="utf-8")


def test_a_rust_root_reads_its_msrv_toolchain_and_lock(tmp_path):
    root = make(git_init(tmp_path), {
        "Cargo.toml": CRATE.format(name="tool") + 'rust-version = "1.75"\n', "Cargo.lock": "version = 4\n",
        "rust-toolchain.toml": '[toolchain]\nchannel = "1.90"\n', "src/main.rs": "fn main() {}\n",
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    project = rebuild.workflow_from(_state(root)["files"][WORKFLOW]["inputs"]).root_other
    assert project is not None
    assert (project.stack, project.msrv, project.toolchain_file, project.locked) == ("rust", "1.75", True, True)


def test_a_lock_git_ignores_isnt_one_ci_has(tmp_path):
    root = make(git_init(tmp_path), {
        "Cargo.toml": CRATE.format(name="lib"), "Cargo.lock": "version = 4\n", ".gitignore": "Cargo.lock\n",
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    assert "--locked" not in (root / WORKFLOW).read_text(encoding="utf-8")


def test_a_python_root_keeps_the_root_beside_a_go_module(tmp_path):
    root = make(git_init(tmp_path), {
        "pyproject.toml": UV.format(name="both"), "uv.lock": "version = 1\n", "go.mod": GO_MOD.format(name="both"),
    })  # fmt: skip
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any("the root's go.mod get no jobs: its Python project" in note for note in _notes(plan))
    apply(plan, root)
    assert _state(root)["files"][WORKFLOW]["template"] == "ci/workflow@5"


# --- listed Go and Rust projects ---------------------------------------------------------------------------------


def test_a_listed_member_runs_from_its_workspace_and_the_workspace_leaves_it_out(tmp_path):
    root = _rust_workspace(tmp_path)
    plan = make_plan(root, only=["ci"], hosts=[], projects=["services/billing"])
    assert not any("crates/api" in note for note in _notes(plan))  # its workspace's jobs cover it (P12-D10)
    apply(plan, root)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    assert "cargo test -p billing-svc --locked" in text
    assert "cargo test --workspace --exclude billing-svc --locked" in text
    assert "cargo fmt --check -p api\n" in text  # cargo fmt has no --exclude (P12-D23)
    state = _state(root)
    assert state["projects"]["inputs"]["services/billing"] == {
        "stack": "rust", "lint": "strict", "crate": "billing-svc", "cargo_root": ".", "locked": "true",
    }  # fmt: skip
    assert _rebuilt(root) == text


def test_a_root_workspace_whose_members_are_all_listed_has_no_jobs_of_its_own(tmp_path):
    root = _rust_workspace(tmp_path)
    plan = make_plan(root, only=["ci"], hosts=[], projects=["crates/api", "services/billing"])
    assert any("the root's Cargo workspace gets no jobs of its own" in note for note in _notes(plan))
    apply(plan, root)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    assert "\n  test:\n" not in text
    assert "\n  test-crates-api:\n" in text and "\n  test-macos-services-billing:\n" in text


def test_listing_a_virtual_workspace_and_all_its_members_is_refused(tmp_path):
    make(git_init(tmp_path), {
        "cli/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
        "cli/crates/core/Cargo.toml": CRATE.format(name="core"),
    })  # fmt: skip
    with pytest.raises(UsageError, match="members are all listed"):
        make_plan(tmp_path, only=["ci"], hosts=[], projects=["cli", "cli/crates/core"])


def test_a_member_without_a_package_name_is_refused(tmp_path):
    root = _rust_workspace(tmp_path)
    make(root, {"crates/bad/Cargo.toml": '[package]\nversion = "0.1.0"\n'})
    with pytest.raises(UsageError, match="names no package"):
        make_plan(root, only=["ci"], hosts=[], projects=["crates/bad"])


def test_a_python_root_with_a_listed_go_service(tmp_path):
    root = make(git_init(tmp_path), {
        "pyproject.toml": UV.format(name="app"), "uv.lock": "version = 1\n",
        "tests/test_app.py": "def test_x(): pass\n",
        "services/gosvc/go.mod": GO_MOD.format(name="gosvc"), "services/gosvc/go.sum": "",
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=["services/gosvc"], typecheck="ty"), root)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    assert "\n  lint-services-gosvc:\n" in text and "go-version-file: services/gosvc/go.mod" in text
    assert "typecheck-services-gosvc" not in text  # a type checker is Python's
    assert "uv run pytest --ignore=services/gosvc" in text
    assert _state(root)["projects"]["inputs"]["services/gosvc"] == {"stack": "go", "lint": "strict", "locked": "true"}


def test_a_listed_rust_project_is_read_again_on_update(tmp_path):
    root = make(git_init(tmp_path), {"tools/gen/Cargo.toml": CRATE.format(name="gen")})
    apply(make_plan(root, only=["ci"], hosts=[], projects=["tools/gen"]), root)
    assert "locked" not in _state(root)["projects"]["inputs"]["tools/gen"]
    make(root, {"tools/gen/Cargo.lock": "version = 4\n"})
    apply(make_plan(root, only=["ci"], hosts=[]), root)  # a plain run keeps what's recorded
    assert "locked" not in _state(root)["projects"]["inputs"]["tools/gen"]
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    assert _state(root)["projects"]["inputs"]["tools/gen"]["locked"] == "true"


def test_another_languages_project_is_still_refused_with_its_reason(tmp_path):
    make(git_init(tmp_path), {"legacy/pom.xml": "<project/>\n"})
    with pytest.raises(UsageError, match="legacy is a java project, and --projects lists Python, Go, Rust"):
        make_plan(tmp_path, only=["ci"], hosts=[], projects=["legacy"])


# --- the commands AGENTS.md lists (change E) ---------------------------------------------------------------------


def _commands(root: Path) -> list[str]:
    text = (root / "AGENTS.md").read_text(encoding="utf-8")
    return [line for line in text.split("## Commands\n", 1)[1].split("\n## ", 1)[0].splitlines() if line]


def test_a_go_root_lists_go_commands_and_a_gradual_lint_isnt_run_as_written(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="example"), "x.go": "package x\n"})
    commit(root)
    apply(make_plan(root, only=["ci", "agents", "docs"], hosts=[]), root)
    assert _commands(root)[:3] == [
        "- Install: `go mod download`", "- Test: `go test ./...`",
        "- Lint: `gofmt -l .` and `golangci-lint run --new-from-rev=<base branch>`",
    ]  # fmt: skip
    assert "uv " not in (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "# example" in (root / "README.md").read_text(encoding="utf-8")  # the module path's last element


def test_listed_go_and_rust_projects_run_where_their_jobs_run(tmp_path):
    root = make(git_init(tmp_path), {
        "services/api/go.mod": GO_MOD.format(name="api"),
        "cli/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
        "cli/crates/core/Cargo.toml": CRATE.format(name="core"), "cli/crates/io/Cargo.toml": CRATE.format(name="io"),
    })  # fmt: skip
    apply(make_plan(root, only=["ci", "agents"], hosts=[], projects=["services/api", "cli/crates/core"]), root)
    lines = _commands(root)
    api = next(line for line in lines if line.startswith("- In `services/api`"))
    core = next(line for line in lines if line.startswith("- In `cli/crates/core`"))
    assert "`(cd services/api && go test ./...)`" in api
    assert "`(cd cli && cargo test -p core)`" in core and "`(cd cli && cargo fmt --check -p core)`" in core
    workflow = (root / WORKFLOW).read_text(encoding="utf-8")
    assert "cargo test -p core" in workflow  # the same command CI runs


def test_a_crates_name_names_the_project_and_the_spec_leaves_members_out(tmp_path):
    root = make(git_init(tmp_path), {
        "Cargo.toml": CRATE.format(name="toolbox") + '\n[workspace]\nmembers = ["crates/*"]\n',
        "crates/a/Cargo.toml": CRATE.format(name="a"), "tools/gen/Cargo.toml": CRATE.format(name="gen"),
    })  # fmt: skip
    apply(make_plan(root, only=["docs"], hosts=[], projects=["tools/gen"], service_docs=True), root)
    assert "# toolbox" in (root / "README.md").read_text(encoding="utf-8")
    spec = next(p for p in ("SPEC.md", "docs/SPEC.md") if (root / p).is_file())
    assert "crates/a" not in (root / spec).read_text(encoding="utf-8")
