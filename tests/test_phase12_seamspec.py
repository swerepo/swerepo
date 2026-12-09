"""Phase 12's SeamSpec without a Python project (ADR-20261208-4d3b, change G): `hygiene/ci-tests@3` runs each
project's own test runner, `hygiene/privacy@2` allows a crate's published authors, a locked earlier version is
outgrown only for its own reasons, and `seamspec.yml` sets up a root `.venv` (review P12-D01, P12-D09, P12-D14)."""

import json
import subprocess
import sys
from pathlib import Path

from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make

from swerepo import privacy
from swerepo import seamspec_component as ssc
from swerepo.check import run_check
from swerepo.init import NOTE, apply, make_plan
from swerepo.render import TemplateStore

GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
TEST = ".seamspec/tests/test_ci.py"
AT = "@"  # assembled at run time, so this file holds no address literally


def _ci_tests_pass(root: Path) -> subprocess.CompletedProcess[str]:
    """`hygiene/ci-tests@3`'s test, run in `root` as SeamSpec would run it once locked."""
    code = TemplateStore().get(ssc.HYGIENE["ci-tests"].template).render({})
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n', TEST: code})
    args = [sys.executable, "-m", "pytest", "-q", "--noconftest", "-p", "no:cacheprovider", str(root / TEST)]
    return subprocess.run(args, cwd=root, capture_output=True, text=True, check=False)


def test_the_current_rules_are_ci_tests_3_and_privacy_2():
    assert ssc.HYGIENE["ci-tests"].template == "seamspec/hygiene-ci-tests@3"
    assert ssc.HYGIENE["privacy"].template == "seamspec/hygiene-privacy@2"
    assert {"go.mod", "Cargo.toml"} <= set(ssc.HYGIENE["ci-tests"].scope_paths)


def test_ci_tests_3_passes_on_a_go_root_init_set_up(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"go.mod": GO_MOD.format(name="app"), "main.go": "package main\n",
                                              "main_test.go": "package main\n"})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    done = _ci_tests_pass(root)
    assert done.returncode == 0, done.stdout
    text = (root / ".github/workflows/swerepo-ci.yml").read_text()
    (root / ".github/workflows/swerepo-ci.yml").write_text(text.replace("run: go test ./...", "run: go test -c ./..."))
    done = _ci_tests_pass(root)
    assert done.returncode != 0 and "test doesn't run go test" in done.stdout


def test_ci_tests_3_passes_on_a_rust_cli_with_a_go_service(tmp_path):
    """The design's end to end: `cli/` a Cargo workspace with its lock, `services/api/` a Go module, no root project."""
    root = make(git_init(tmp_path / "repo"), {
        "cli/Cargo.toml": '[workspace]\nmembers = ["app"]\nresolver = "2"\n', "cli/Cargo.lock": "version = 4\n",
        "cli/app/Cargo.toml": CRATE.format(name="app"), "cli/app/src/main.rs": "",
        "services/api/go.mod": GO_MOD.format(name="api"), "services/api/main.go": "package main\n",
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=["cli", "services/api"]), root)
    done = _ci_tests_pass(root)
    assert done.returncode == 0, done.stdout


def test_ci_tests_3_passes_where_a_cargo_workspace_leaves_a_listed_member_to_its_own_jobs(tmp_path):
    root = make(git_init(tmp_path / "repo"), {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n', "Cargo.lock": "version = 4\n",
        "crates/api/Cargo.toml": CRATE.format(name="api"), "crates/api/src/lib.rs": "",
        "crates/billing/Cargo.toml": CRATE.format(name="billing"), "crates/billing/src/lib.rs": "",
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=["crates/billing"]), root)
    done = _ci_tests_pass(root)
    assert done.returncode == 0, done.stdout


# --- a locked earlier version, outgrown only for its own reasons (review P12-D14) ---------------------------------


def test_ci_tests_2_is_outgrown_only_when_a_covered_project_is_go_or_rust(tmp_path):
    rootless = make(tmp_path / "rootless", {"services/api/pyproject.toml": UV.format(name="api")})
    assert ssc.outgrown(rootless, "ci-tests", ["services/api"], [], 2) is None  # @1's reason isn't @2's
    assert "no root project" in (ssc.outgrown(rootless, "ci-tests", ["services/api"], [], 1) or "")
    make(rootless, {"services/go/go.mod": GO_MOD.format(name="go")})
    why = ssc.outgrown(rootless, "ci-tests", ["services/api", "services/go"], [], 2)
    assert why == "accepts only pytest, and Go or Rust runs the tests of services/go/"
    assert ssc.outgrown(rootless, "ci-tests", ["services/api", "services/go"], [], 3) is None
    rust = make(tmp_path / "rust", {"Cargo.toml": CRATE.format(name="cli")})
    assert ssc.outgrown(rust, "ci-tests", [], [], 2) == "accepts only pytest, and Go or Rust runs the tests of the root"
    python = make(tmp_path / "python", {"pyproject.toml": UV.format(name="app"), "go.mod": GO_MOD.format(name="x")})
    assert ssc.outgrown(python, "ci-tests", [], [], 2) is None  # the Python root keeps the root's jobs


def test_privacy_1_is_outgrown_only_where_a_cargo_toml_declares_authors(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"Cargo.toml": CRATE.format(name="cli")})
    assert ssc.outgrown(root, "privacy", [], [], 1) is None
    authors = '[package]\nname = "cli"\nauthors = ["Alice <alice' + AT + 'mail.test.com>"]\n'
    make(root, {"Cargo.toml": authors})
    assert ssc.outgrown(root, "privacy", [], [], 1) == "doesn't allow the authors a Cargo.toml declares"
    assert ssc.outgrown(root, "privacy", [], [], 2) is None


def test_the_ledger_says_which_version_is_locked(tmp_path):
    rule = {"id": "inv_0003cccc", "status": "LOCKED", "title": "CI runs the tests (2)",
            "origin": {"type": "manual", "text": "", "ref": "swerepo:hygiene/ci-tests@2"}}  # fmt: skip
    make(tmp_path, {".seamspec/config.toml": 'mode = "enforced"\n',
                    ".seamspec/invariants/inv_0003cccc.json": json.dumps(rule)})  # fmt: skip
    assert ssc.Ledger.read(tmp_path).older(ssc.HYGIENE["ci-tests"]) == ("inv_0003cccc", None, 2)


def test_a_python_repository_with_ci_tests_2_locked_hears_nothing_new(tmp_path, monkeypatch):
    """A Phase 11 repository keeps its locked @2: no supersede proposed, check quiet about it."""
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), {"services/api/pyproject.toml": UV.format(name="api")})
    apply(make_plan(root, only=["ci"], hosts=[], projects=["services/api"]), root)
    rule = {"id": "inv_0003cccc", "status": "LOCKED", "title": "CI runs the tests (2)",
            "origin": {"type": "manual", "text": "", "ref": "swerepo:hygiene/ci-tests@2"}}  # fmt: skip
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n', ".seamspec/invariants/inv_0003cccc.json":
                json.dumps(rule), ".seamspec/tests/test_inv_0003cccc.py": "def test_x(): pass\n"})  # fmt: skip
    plan = make_plan(root, only=["ci", "seamspec"], hosts=[], terminal=True)
    assert "ci-tests" not in plan.seamspec_replace and "ci-tests" not in plan.seamspec_propose
    apply(plan, root)
    found = [f for f in run_check(root).findings if f.item == "seamspec.hygiene.ci-tests"]
    assert found and found[0].status == "ok" and "inv_0003cccc" in found[0].message


# --- privacy@2: a crate's authors, Go's test files, Cargo's target/ (review P12-D09) ------------------------------


def test_a_crates_published_authors_are_declared_and_others_still_found(tmp_path):
    manifest = ('[package]\nname = "cli"\nauthors = ["Alice <alice' + AT + 'mail.test.com>", "bob' + AT +
                'mail.test.com"]\n[workspace.package]\nauthors = ["Dan <dan' + AT + 'mail.test.com>"]\n')  # fmt: skip
    root = make(git_init(tmp_path / "repo"), {
        "Cargo.toml": manifest,
        "README.md": "alice" + AT + "mail.test.com, bob" + AT + "mail.test.com, dan" + AT + "mail.test.com\n",
        "NOTES.md": "eve" + AT + "mail.test.com\n",
    })  # fmt: skip
    assert [hit.where for hit in privacy.scan(root)] == ["NOTES.md:1"]


def test_go_test_files_are_test_files():
    assert privacy.test_path("internal/api/handler_test.go")
    assert not privacy.test_path("internal/api/handler.go")


def test_cargos_untracked_build_folder_is_left_out_when_gitignore_will_ignore_it(tmp_path):
    root = make(git_init(tmp_path / "repo"), {
        "Cargo.toml": CRATE.format(name="cli"), "src/main.rs": "",
        "target/debug/cli.d": "/" + "Users/alice/cli/target/debug/cli: /" + "Users/alice/cli/src/main.rs\n",
    })  # fmt: skip
    assert [hit.path for hit in privacy.scan(root)] == ["target/debug/cli.d", "target/debug/cli.d"]
    assert privacy.scan(root, skip_untracked=frozenset({"target"})) == []
    assert "target" in privacy.SKIP_DIRS
    plan = make_plan(root, only=["security"], hosts=[])
    assert "privacy scan: nothing found" in [a.note for a in plan.actions if a.verb == NOTE]
    commit(root, "track the build folder")  # tracked, it is scanned whatever .gitignore says
    assert privacy.scan(root, skip_untracked=frozenset({"target"}))


# --- seamspec.yml and the .seamspec exclusion without a Python project (review P12-D01) ---------------------------


def test_seamspecs_workflow_uses_a_root_venv_in_a_go_repository(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), {"go.mod": GO_MOD.format(name="app"), "main.go": "package main\n"})
    plan = make_plan(root, only=["docs", "seamspec"], hosts=[], terminal=True)
    workflow = next(a for a in plan.actions if a.path == ".github/workflows/seamspec.yml")
    assert workflow.verb == "create", workflow.note
    assert "      - run: uv venv\n" in (workflow.content or "")
    assert "uv pip install pytest==9.2.0 pytest-xdist==3.8.0" in (workflow.content or "")


def test_the_seamspec_project_must_be_python(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), {"services/api/go.mod": GO_MOD.format(name="api"),
                                              "services/web/pyproject.toml": UV.format(name="web")})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=["services/api", "services/web"]), root)
    state = (root / ".swerepo.toml").read_text()
    (root / ".swerepo.toml").write_text(state + '\n[seamspec]\nproject = "services/api"\n')
    plan = make_plan(root, only=["ci", "seamspec"], hosts=[], terminal=True)
    notes = [a.note for a in plan.actions if a.verb == NOTE]
    assert any("[seamspec] project is services/api, a Go project" in note for note in notes), notes
    workflow = next(a for a in plan.actions if a.path == ".github/workflows/swerepo-ci.yml")
    assert workflow.verb == "current"  # its seamspec job still installs no project


def test_no_python_linter_to_check_for_seamspec_in_a_go_repository_is_fine(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"go.mod": GO_MOD.format(name="app"), "main.go": "package main\n",
                                              ".seamspec/config.toml": 'mode = "enforced"\n'})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    found = next(f for f in run_check(root).findings if f.item == "ci.seamspec-excluded")
    assert found.status == "ok" and "no project here is Python" in found.message
