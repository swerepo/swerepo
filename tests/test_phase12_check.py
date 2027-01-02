"""Phase 12's check (ADR-20261208-4d3b, change E; review P12-D07, P12-D10, P12-D24): a Go or Rust root is a root
project, its linters come with its toolchain, its tests are its language's, a Rust test job's toolchains follow the
project, and a Cargo workspace's members are covered by their workspace."""

from pathlib import Path

from repo_helpers import git_init, make

from swerepo import check as check_module
from swerepo.check import MISSING, OK, OUTDATED, UNKNOWN, run_check
from swerepo.init import apply, make_plan

GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'


def _set_up(root: Path, **options) -> dict:
    apply(make_plan(root, only=["ci"], hosts=[], **options), root)
    return {f.item: f for f in run_check(root, only=["ci"]).findings}


def test_a_go_root_is_a_root_project_with_go_tests_and_linters(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), "x.go": "package x\n"})
    found = _set_up(root)
    assert found["ci.workflow"].status == OK  # never "installs the root project" (P12-D07 point 2)
    assert found["ci.linter"].status == OK and found["ci.linter"].message == "linting: gofmt and golangci-lint"
    assert "ci.python-matrix" not in found
    tests = found["ci.tests"]
    assert tests.status == MISSING and not tests.blocking and "go test passes with none" in tests.message
    make(root, {"x_test.go": "package x\n"})
    assert "ci.tests" not in {f.item for f in run_check(root, only=["ci"]).findings}


def test_an_inline_rust_test_is_a_test(tmp_path):
    root = make(git_init(tmp_path), {
        "Cargo.toml": CRATE.format(name="tool"),
        "src/lib.rs": "#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {}\n}\n",
    })  # fmt: skip
    found = _set_up(root)
    assert "ci.tests" not in found
    assert found["ci.linter"].message == "linting: rustfmt and clippy"


def test_a_rust_projects_toolchains_follow_its_rust_version(tmp_path):
    root = make(git_init(tmp_path), {"Cargo.toml": CRATE.format(name="tool") + 'rust-version = "1.75"\n'})
    found = _set_up(root)
    assert found["ci.rust-toolchain"].status == OK and "1.75" in found["ci.rust-toolchain"].message
    path = root / "Cargo.toml"
    path.write_text(path.read_text(encoding="utf-8").replace("1.75", "1.80"), encoding="utf-8")
    finding = next(f for f in run_check(root, only=["ci"]).findings if f.item == "ci.rust-toolchain")
    assert finding.status == OUTDATED and "declares 1.80" in finding.message and "swerepo update" in finding.message


def test_a_cargo_member_is_covered_by_its_workspace(tmp_path):
    root = make(git_init(tmp_path), {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n', "crates/a/Cargo.toml": CRATE.format(name="a"),
        "crates/b/Cargo.toml": CRATE.format(name="b"),
    })  # fmt: skip
    found = _set_up(root, projects=["crates/a"])
    assert "ci.projects:crates/b" not in found  # the workspace's own jobs test it (P12-D10)
    assert found["ci.projects:crates/a"].status == OK


def test_a_virtual_workspace_whose_members_are_all_listed_is_covered(tmp_path):
    root = make(git_init(tmp_path), {
        "cli/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
        "cli/crates/core/Cargo.toml": CRATE.format(name="core"),
        "services/api/go.mod": GO_MOD.format(name="api"), "services/api/api_test.go": "package api\n",
    })  # fmt: skip
    found = _set_up(root, projects=["cli/crates/core", "services/api"])
    assert found["ci.projects:cli"].status == OK and "each member" in found["ci.projects:cli"].message
    assert found["ci.workflow"].status == OK and "ci.linter" not in found  # no root project: each lints its own
    assert "ci.tests.services/api" not in found


def test_go_tools_missing_on_this_machine_are_a_warning(tmp_path, monkeypatch):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x")})
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    monkeypatch.setattr(check_module.shutil, "which", lambda name: None)
    finding = next(f for f in run_check(root, only=["ci"], local=True).findings if f.item == "ci.tools.go")
    assert finding.status == MISSING and not finding.blocking
    assert finding.message.startswith("go and golangci-lint not on this machine's PATH")
    in_ci = {f.item for f in run_check(root, only=["ci"]).findings}  # the governance job runs none of them
    assert "ci.tools.go" not in in_ci and "ci.linter" in in_ci


def test_an_adopter_whose_own_workflow_tests_go_hears_it_can_move(tmp_path):
    root = make(git_init(tmp_path), {
        "pyproject.toml": '[project]\nname = "app"\nrequires-python = ">=3.12"\n', "uv.lock": "version = 1\n",
        "services/api/go.mod": GO_MOD.format(name="api"),
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    path = root / ".swerepo.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[github]\nextra_required_checks = ["go-test"]\n')
    finding = next(f for f in run_check(root, only=["ci"]).findings if f.item == "ci.projects:services/api")
    assert finding.status == UNKNOWN and "from 0.5, --projects services/api gives it jobs" in finding.message
