"""Phase 13, change B (ADR-20261223-8c26): which project uses another's code, and shared packages (`--shared`)."""

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import seamspec_component as ssc
from swerepo.boundaries import Crossing, crossings, go_imports
from swerepo.check import MISSING, OK, UsageError, run_check
from swerepo.cli import app
from swerepo.detect import list_files
from swerepo.init import InitError, apply, make_plan
from swerepo.prrules import _AtBase
from swerepo.render import TemplateStore
from swerepo.state import State

API, BILLING, COMMON = "services/api", "services/billing", "packages/common"


def python(name: str, extra: str = "", dependencies: str = "[]") -> str:
    return f'[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = {dependencies}\n{extra}'


def found(root: Path, projects=(API, BILLING, COMMON), shared=(COMMON,)) -> list[tuple[str, str]]:
    return [(c.project, c.other) for c in crossings(root, projects, shared, list_files(root))]


def layout(tmp_path: Path, **api) -> Path:
    """Two services and a shared package in Python, the API's pyproject.toml as given."""
    return make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": python("api", **api),
        f"{BILLING}/pyproject.toml": python("billing-svc"),
        f"{COMMON}/pyproject.toml": python("common"),
    })  # fmt: skip


# --- Python -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("dependencies", "extra"), [
    ('["billing-svc @ file:../billing"]', ""),
    ('["billing-svc[extra] @ file://${PROJECT_ROOT}/../billing"]', ""),
    ('["billing-svc @ file:///${PROJECT_ROOT}/../billing"]', ""),  # review P13-F03
    ('["billing-svc @ file:///{root:uri}/../billing"]', ""),
    ('["billing_svc>=1"]', '[tool.uv.sources]\nbilling-svc = { path = "../billing", editable = true }\n'),
    ('["billing-svc"]', '[tool.uv.sources]\nbilling-svc = [{ path = "../billing", marker = "os_name" }]\n'),
    ("[]", '[dependency-groups]\ndev = ["billing-svc"]\n[tool.uv.sources]\nbilling-svc = { path = "../billing" }\n'),
    ("[]", '[tool.poetry.group.dev.dependencies]\nbilling-svc = { path = "../billing", develop = true }\n'),
    ("[]", '[tool.poetry.dependencies]\nbilling-svc = [{ path = "../billing" }]\n'),
    ("[]", '[tool.pytest.ini_options]\npythonpath = [".", "../billing/src"]\n'),
    ("[]", '[tool.pytest.ini_options]\npythonpath = "../billing"\n'),
])  # fmt: skip
def test_each_way_python_declares_anothers_code(tmp_path: Path, dependencies: str, extra: str):
    assert found(layout(tmp_path, dependencies=dependencies, extra=extra)) == [(API, BILLING)]


@pytest.mark.parametrize(("dependencies", "extra"), [
    ('["common"]', '[tool.uv.sources]\ncommon = { path = "../../packages/common" }\n'),  # a shared package
    ('["billing-svc>=1"]', ""),  # from an index: another repository's release
    ("[]", '[tool.uv.sources]\nbilling-svc = { path = "../billing" }\n'),  # a source nothing asks for
    ('["requests"]', '[tool.uv.sources]\nrequests = { path = "../../../elsewhere" }\n'),  # out of the repository
    ("[]", '[tool.pytest.ini_options]\npythonpath = ["src"]\n'),
])  # fmt: skip
def test_what_isnt_a_crossing(tmp_path: Path, dependencies: str, extra: str):
    assert found(layout(tmp_path, dependencies=dependencies, extra=extra)) == []


@pytest.mark.parametrize(("name", "line", "crosses"), [
    ("requirements.txt", "-e ../billing", True),
    ("requirements-dev.txt", "--editable=../billing[dev]  # local", True),
    ("requirements/dev.txt", "billing-svc @ file:../billing", True),
    ("requirements.txt", "../billing", True),
    ("requirements.txt", "# -e ../billing", False),
    ("requirements.txt", "-e ../../packages/common", False),
    ("requirements.txt", "billing-svc==1.0 --hash=sha256:00", False),
    ("requirements.txt", "-e git+https://example.com/billing.git#egg=billing-svc", False),
])  # fmt: skip
def test_requirements_files(tmp_path: Path, name: str, line: str, crosses: bool):
    root = make(layout(tmp_path), {f"{API}/{name}": f"{line}\n"})
    assert found(root) == ([(API, BILLING)] if crosses else [])


def test_a_uv_workspace_names_its_members(tmp_path: Path):
    root = layout(tmp_path, dependencies='["billing-svc", "common"]')
    sources = "billing-svc = { workspace = true }\ncommon = { workspace = true }\n"
    make(root, {"pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\n'
                                  f"[tool.uv.sources]\n{sources}"})  # fmt: skip
    assert found(root) == [(API, BILLING)]


def test_pytest_ini_and_a_shared_package_using_a_service(tmp_path: Path):
    root = layout(tmp_path)
    make(root, {f"{COMMON}/pytest.ini": "[pytest]\npythonpath = . ../../services/api\n"})
    assert crossings(root, [API, BILLING, COMMON], [COMMON], list_files(root)) == [
        Crossing(COMMON, API, f"{COMMON}/pytest.ini")
    ]


def test_the_root_counts_when_it_holds_a_project(tmp_path: Path):
    root = make(git_init(tmp_path / "shop"), {
        "pyproject.toml": python("shop"),
        f"{API}/pyproject.toml": python("api", '[tool.uv.sources]\nshop = { path = "../.." }\n', '["shop"]'),
        "libs/unlisted/pyproject.toml": python("unlisted"),
    })  # fmt: skip
    assert found(root, [".", API], []) == [(API, ".")]
    # a project nobody listed is neither the root's nor a crossing: check already asks to list it
    (root / API / "pyproject.toml").write_text(
        python("api", '[tool.uv.sources]\nunlisted = { path = "../../libs/unlisted" }\n', '["unlisted"]')
    )
    assert found(root, [".", API], []) == []


def test_a_broken_manifest_is_nobodys_crossing(tmp_path: Path):
    root = layout(tmp_path)
    make(root, {f"{API}/pyproject.toml": "not = [toml", f"{API}/tox.ini": "no section\n"})
    assert found(root) == []


# --- Go -----------------------------------------------------------------------------------------------------------


def test_go_imports_are_read_whatever_go_mod_says(tmp_path: Path):
    """A root `go.work` lets a module import another with nothing in its go.mod (review P13-D05)."""
    root = make(git_init(tmp_path / "shop"), {
        "go.work": f"go 1.27\nuse (\n\t./{API}\n\t./{BILLING}\n\t./{COMMON}\n)\n",
        f"{API}/go.mod": "module example.com/shop/api\n",
        f"{API}/main.go": 'package main\n\nimport (\n\t"fmt"\n\tc "example.com/shop/common/log"\n)\n',
        f"{BILLING}/go.mod": 'module "example.com/shop/billing"\n',
        f"{BILLING}/billing.go": "package billing\n",
        f"{COMMON}/go.mod": "module example.com/shop/common\n",
        f"{API}/vendor/x/x.go": 'package x\nimport "example.com/shop/billing"\n',
        f"{API}/internal/testdata/x.go": 'package x\nimport "example.com/shop/billing"\n',
    })  # fmt: skip
    assert found(root) == []
    make(root, {f"{API}/internal/pay_test.go": 'package internal\nimport _ "example.com/shop/billing/invoice"\n'})
    assert crossings(root, [API, BILLING, COMMON], [COMMON], list_files(root)) == [
        Crossing(API, BILLING, f"{API}/internal/pay_test.go")
    ]


def test_go_module_paths_match_whole_parts(tmp_path: Path):
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/go.mod": "module example.com/api\n", f"{BILLING}/go.mod": "module example.com/bill\n",
        f"{API}/a.go": 'package a\nimport "example.com/billing"\n',
    })  # fmt: skip
    assert found(root) == []


def test_go_imports_reads_only_imports():
    text = """// import "no/comment"
package main

/*
#include <stdio.h>
import "no/cgo"
*/
import "C"
import (
	"fmt" // a comment
	. "dot/x"
	_ `raw/y`
); import z "after/semicolon"

var s = "no/string"
import "no/late"
"""
    assert list(go_imports(text)) == ["C", "fmt", "dot/x", "raw/y", "after/semicolon"]
    assert list(go_imports("")) == [] and list(go_imports("package x")) == []


# --- Rust ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("dependency", [
    'billing = { path = "../billing" }',
    'pay = { package = "billing", path = "../billing/core" }',
    "billing.workspace = true",
])  # fmt: skip
def test_rust_path_dependencies(tmp_path: Path, dependency: str):
    crate = '[package]\nname = "{}"\nversion = "0.1.0"\n'
    root = make(git_init(tmp_path / "shop"), {
        "Cargo.toml": '[workspace]\nmembers = ["services/*", "packages/*"]\n'
                      '[workspace.dependencies]\nbilling = { path = "services/billing" }\n',
        f"{API}/Cargo.toml": crate.format("api") + f"[target.'cfg(unix)'.dev-dependencies]\n{dependency}\n",
        f"{BILLING}/Cargo.toml": crate.format("billing")
                                 + '[dependencies]\ncommon = { path = "../../packages/common" }\n',
        f"{BILLING}/core/Cargo.toml": crate.format("core"),
        f"{COMMON}/Cargo.toml": crate.format("common"),
    })  # fmt: skip
    assert found(root) == [(API, BILLING)]


# --- check --------------------------------------------------------------------------------------------------------


def _set_up(root: Path, **options) -> None:
    apply(make_plan(root, only=["docs"], hosts=[], **options), root)


def _boundaries(root: Path) -> list:
    return [f for f in run_check(root).findings if f.item.startswith("docs.boundaries")]


def test_check_warns_and_names_both_ways_out(tmp_path: Path):
    root = layout(
        tmp_path, dependencies='["common"]', extra='[tool.uv.sources]\ncommon = { path = "../../packages/common" }\n'
    )
    _set_up(root, projects=[API, BILLING, COMMON])
    (finding,) = _boundaries(root)
    assert finding.item == f"docs.boundaries.{API}" and finding.status == MISSING and not finding.blocking
    assert f"{API} uses the code of {COMMON} ({API}/pyproject.toml)" in finding.message
    assert "move what they share into a shared package" in finding.message
    assert f"swerepo init --shared {COMMON}" in finding.message
    # the command it names settles it
    done = CliRunner().invoke(app, ["init", "--only", "docs", "--shared", COMMON, "--yes", "--path", str(root)])
    assert done.exit_code == 0, done.output
    assert tomllib.loads((root / ".swerepo.toml").read_text())["projects"]["shared"] == [COMMON]
    (finding,) = _boundaries(root)
    assert finding.item == "docs.boundaries" and finding.status == OK


def test_check_says_nothing_with_one_project(tmp_path: Path):
    root = make(git_init(tmp_path / "shop"), {"pyproject.toml": python("shop")})
    _set_up(root)
    assert _boundaries(root) == []


def test_a_shared_package_using_a_service_gets_its_own_advice(tmp_path: Path):
    root = layout(tmp_path)
    make(root, {f"{COMMON}/requirements.txt": "-e ../../services/api\n"})
    _set_up(root, projects=[API, BILLING], shared=[COMMON])
    (finding,) = _boundaries(root)
    assert "is a shared package, and uses services/api" in finding.message and "--shared" not in finding.message


# --- --shared -----------------------------------------------------------------------------------------------------


def test_a_shared_package_is_listed_with_ci_jobs_and_no_docs_of_its_own(tmp_path: Path):
    root = layout(tmp_path)
    plan = make_plan(root, hosts=[], code_owner="@dev", projects=[API, BILLING], shared=[COMMON], service_docs=True)
    apply(plan, root)
    state = State.load(root)
    assert state.projects_listed == [API, BILLING, COMMON] and state.projects_shared == [COMMON]
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert "test-packages-common:" in workflow and COMMON in (root / ".github/dependabot.yml").read_text()
    assert COMMON in (root / "AGENTS.md").read_text()
    assert (root / API / "SPEC.md").is_file()
    assert sorted(p.name for p in (root / COMMON).iterdir()) == ["pyproject.toml"]
    assert f"- `{COMMON}` (shared package)" in (root / "SPEC.md").read_text()
    findings = {f.item: f for f in run_check(root).findings}
    assert f"docs.spec.{API}" in findings and f"docs.spec.{COMMON}" not in findings
    assert findings[f"ci.projects:{COMMON}"].status == OK
    assert not make_plan(root, hosts=[], code_owner="@dev").changes  # a rerun has nothing to do


def test_shared_alone_keeps_the_recorded_projects_and_an_empty_one_clears_it(tmp_path: Path):
    root = layout(tmp_path)
    _set_up(root, projects=[API, BILLING])
    _set_up(root, shared=[f"{COMMON}/"])
    assert State.load(root).projects_listed == [API, BILLING, COMMON]
    _set_up(root, projects=[API, BILLING])  # no longer listed: no longer shared
    assert State.load(root).projects_shared == []
    _set_up(root, shared=[COMMON])
    _set_up(root, shared=[])
    state = State.load(root)
    assert state.projects_shared == [] and COMMON in state.projects_listed
    assert "shared" not in (root / ".swerepo.toml").read_text()


def test_shared_is_refused_where_nothing_takes_it_or_the_folder_holds_no_project(tmp_path: Path):
    root = layout(tmp_path)
    with pytest.raises(UsageError, match="--shared"):
        make_plan(root, only=["security"], shared=[COMMON])
    with pytest.raises(UsageError, match="packages/none"):
        make_plan(root, shared=["packages/none"])
    with pytest.raises(UsageError, match="--service-docs"):
        make_plan(root, shared=[COMMON], projects=[], service_docs=True)
    (root / ".swerepo.toml").write_text('standard = 1\nswerepo = "0.5.1"\n[projects]\nshared = ["../out"]\n')
    with pytest.raises(InitError, match="projects.shared"):
        make_plan(root)


@pytest.mark.parametrize("name", ['[project]\nname = "billing-svc"\n', '[tool.poetry]\nname = "billing_svc"\n'])
def test_a_workspace_member_is_found_by_its_name(tmp_path: Path, name: str):
    source = "[tool.uv.sources]\nbilling-svc = { workspace = true }\n"
    root = layout(tmp_path, dependencies='["billing-svc"]', extra=source)
    make(root, {"pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n', f"{BILLING}/pyproject.toml": name})
    assert found(root) == [(API, BILLING)]


def test_a_folder_started_in_the_same_run_can_be_shared(tmp_path: Path, staged):
    root = git_init(tmp_path / "shop")
    done = CliRunner().invoke(app, [
        "init", "--start", f"{API}=python", "--start", f"{COMMON}=python", "--shared", COMMON, "--service-docs",
        "--yes", "--code-owner", "@dev", "--no-seamspec", "--path", str(root),
    ])  # fmt: skip
    assert done.exit_code == 0, done.output
    state = State.load(root)
    assert state.projects_listed == [API, COMMON] and state.projects_shared == [COMMON]
    assert (root / API / "SPEC.md").is_file() and not (root / COMMON / "SPEC.md").exists()


def test_only_shared_packages_listed_is_refused_before_a_starter_runs(tmp_path: Path, staged):
    """`--service-docs` needs a project that isn't shared: said before the branch and the files (review P13-F01)."""
    root = make(git_init(tmp_path / "shop"), {"README.md": "# shop\n"})
    commit(root, "first")
    done = CliRunner().invoke(app, ["init", "--start", f"{COMMON}=go", "--go-module", "example.com/shop", "--shared",
                                    COMMON, "--service-docs", "--yes", "--path", str(root)])  # fmt: skip
    assert done.exit_code == 2 and "--service-docs gives listed projects" in done.output
    assert not (root / "packages").exists()
    assert git(root, "branch", "--format=%(refname:short)").split() == ["main"]


# --- a shared package and the new-dependency rule -----------------------------------------------------------------


@pytest.fixture
def released(tmp_path: Path) -> Path:
    """The two services and the shared package, set up and committed on main, with a branch `feature` checked out."""
    root = layout(tmp_path)
    apply(make_plan(root, only=["docs", "ci"], projects=[API, BILLING, COMMON], shared=[COMMON]), root)
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    return root


def new_dependencies(root: Path) -> dict[str, str]:
    report = run_check(root, only=["docs"], base="main")
    return {f.item.removeprefix("pr.dependencies."): f.message for f in report.findings
            if f.item.startswith("pr.dependencies") and f.status == MISSING}  # fmt: skip


@pytest.mark.parametrize(("files", "needs"), [
    ({f"{API}/pyproject.toml": python("api", dependencies='["common @ file:../../packages/common"]')}, None),
    ({f"{API}/pyproject.toml": python("api", '[tool.uv.sources]\ncommon = { path = "../../packages/common" }\n',
                                      '["common"]')}, None),
    ({"pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\n',
      f"{API}/pyproject.toml": python("api", "[tool.uv.sources]\ncommon = { workspace = true }\n", '["common"]')},
     None),
    ({f"{API}/pyproject.toml": '[tool.poetry]\nname = "api"\n[tool.poetry.dependencies]\npython = "^3.12"\n'
                               'common = { path = "../../packages/common" }\n'}, None),
    ({f"{API}/requirements.txt": "common @ file:../../packages/common\n"}, None),
    # Poetry 2: the standard table names it, Poetry's own table for the same place says where it is (review P13-F08)
    ({f"{API}/pyproject.toml": python("api", '[tool.poetry.dependencies]\ncommon = { path = "../../packages/common", '
                                      'develop = true }\n', '["common (>=0.1.0,<0.2.0)"]')}, None),
    ({f"{API}/pyproject.toml": python("api", '[dependency-groups]\ndev = ["common"]\n[tool.poetry.dependencies]\n'
                                      'common = { path = "../../packages/common" }\n'
                                      '[tool.poetry.group.dev.dependencies]\n'
                                      'common = { path = "../../packages/common" }\n', '["common"]')}, None),
    # the same name from an index is somebody else's package, for one platform only too
    ({f"{API}/pyproject.toml": python("api", dependencies='["common"]')}, "common"),
    ({f"{API}/pyproject.toml": python("api", '[tool.uv.sources]\ncommon = [{ path = "../../packages/common", marker = '
                                      '"os_name" }, { index = "pypi" }]\n', '["common"]')}, "common"),
    ({f"{API}/pyproject.toml": python("api", dependencies='["common @ file:../../packages/common"]'),
      f"{API}/requirements.txt": "common==1.0\n"}, "common"),
    ({f"{API}/pyproject.toml": python("api", '[tool.poetry.dependencies]\ncommon = [{ path = "../../packages/common", '
                                      'platform = "linux" }, { version = "^1", platform = "darwin" }]\n',
                                      '["common"]')}, "common"),
    # a path in Poetry's dev group says nothing of the runtime dependency, which comes from an index
    ({f"{API}/pyproject.toml": python("api", '[tool.poetry.group.dev.dependencies]\ncommon = { path = '
                                      '"../../packages/common" }\n', '["common"]')}, "common"),
    ({f"{API}/requirements.txt": 'common @ file:../../packages/common ; sys_platform == "linux"\n'
                                 'common==1.0 ; sys_platform == "darwin"\n'}, "common"),  # review P13-F10
    ({f"{API}/requirements.txt": "common @ file:../../packages/common\nCommon[extra] @ https://example.com/c.whl\n"},
     "common"),
    # what isn't a source of that name: an option, a comment, an archive's path or address, another package
    ({f"{API}/requirements.txt": "--index-url https://example.com/common\n# common==1.0\ncommon/dist/other.whl\n"
                                 "common @ file:../../packages/common\n"}, None),
    # another service isn't a shared package, and an outside one still needs its ADR beside a shared one
    ({f"{API}/pyproject.toml": python("api", dependencies='["billing-svc @ file:../billing"]')}, "billing-svc"),
    ({f"{API}/pyproject.toml": python("api", dependencies='["requests", "common @ file:../../packages/common"]')},
     "requests"),
])  # fmt: skip
def test_a_shared_package_needs_no_adr(released: Path, files, needs):
    make(released, files)
    found = new_dependencies(released)
    assert set(found) == ({API} if needs else set()), found
    assert not needs or f"new dependency {needs} in" in found[API]


def test_a_shared_package_replaced_by_one_from_an_index_is_new(released: Path):
    make(released, {f"{API}/pyproject.toml": python("api", dependencies='["common @ file:../../packages/common"]')})
    commit(released, "uses common")
    git(released, "checkout", "-q", "-B", "main")
    git(released, "checkout", "-q", "-b", "later")
    assert new_dependencies(released) == {}
    make(released, {f"{API}/pyproject.toml": python("api", dependencies='["common"]')})
    assert "new dependency common in" in new_dependencies(released)[API]


USES_COMMON = python("api", dependencies='["common @ file:../../packages/common"]')
FROM_INDEX = python("api", dependencies='["common>=2.0"]')


def _on_main(root: Path, files: dict[str, str]) -> None:
    """Commit `files` on `main`, and leave a new branch checked out."""
    make(root, files)
    commit(root, "uses common")
    git(root, "checkout", "-q", "-B", "main")
    git(root, "checkout", "-q", "-b", "later")


def _record(root: Path, projects: list[str], shared: list[str]) -> None:
    apply(make_plan(root, only=["docs", "ci"], projects=projects, shared=shared), root)


def test_a_retired_shared_package_replaced_by_one_from_an_index_is_new(released: Path):
    """What was shared is read at the merge base: the folder and its record can go in the same change (P13-F07)."""
    _on_main(released, {f"{API}/pyproject.toml": USES_COMMON})
    shutil.rmtree(released / COMMON)
    _record(released, [API, BILLING], [])
    make(released, {f"{API}/pyproject.toml": FROM_INDEX})
    assert State.load(released).projects_listed == [API, BILLING]
    assert "new dependency common in" in new_dependencies(released)[API]


def test_a_package_replaced_in_the_change_that_records_it_as_shared_is_new(tmp_path: Path):
    root = layout(tmp_path)
    _record(root, [API, BILLING], [])
    _on_main(root, {f"{API}/pyproject.toml": USES_COMMON})
    _record(root, [API, BILLING, COMMON], [COMMON])
    assert new_dependencies(root) == {}
    make(root, {f"{API}/pyproject.toml": FROM_INDEX})
    assert "new dependency common in" in new_dependencies(root)[API]


@pytest.mark.parametrize("listed", [[API, BILLING, COMMON], [API, BILLING]])
def test_a_package_no_longer_shared_is_no_new_dependency_while_its_the_same_folder(released: Path, listed):
    _on_main(released, {f"{API}/pyproject.toml": USES_COMMON})
    _record(released, listed, [])
    assert State.load(released).projects_shared == []
    assert new_dependencies(released) == {}


def test_the_merge_bases_files_are_its_own_not_the_ones_on_disk(tmp_path: Path):
    make(tmp_path, {"added/pyproject.toml": python("added")})
    base = _AtBase(tmp_path, ["."], ["pyproject.toml", "gone/pyproject.toml"], lambda path: None)
    assert base.owner("gone") is None  # a project nobody listed, there at the merge base only
    assert base.owner("added") == "."


def test_an_absolute_url_is_read_from_the_repository_whatever_the_current_folder(released: Path, monkeypatch, tmp_path):
    uses = python("api", dependencies=f'["common @ {(released / COMMON).as_uri()}"]')
    _on_main(released, {f"{API}/pyproject.toml": uses})
    make(released, {f"{API}/pyproject.toml": FROM_INDEX})
    monkeypatch.chdir(tmp_path)
    assert "new dependency common in" in new_dependencies(released)[API]


def test_a_shared_package_with_only_a_setup_py_needs_no_adr(tmp_path: Path):
    """Its name is only in code, so where the dependency leads is what counts (review P13-F08)."""
    root = layout(tmp_path)
    (root / COMMON / "pyproject.toml").unlink()
    make(root, {f"{COMMON}/setup.py": 'from setuptools import setup\n\nsetup(name="common", version="0.1.0")\n'})
    _record(root, [API, BILLING, COMMON], [COMMON])
    _on_main(root, {})
    make(root, {f"{API}/pyproject.toml": USES_COMMON})
    assert new_dependencies(root) == {}
    make(root, {f"{API}/pyproject.toml": FROM_INDEX})
    assert "new dependency common in" in new_dependencies(root)[API]


def test_a_retired_go_module_replaced_by_a_published_one_is_new(tmp_path: Path):
    needed = "module example.com/shop/api\n\ngo 1.27\n\nrequire example.com/shop/common v1.0.0\n"
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/go.mod": needed + "replace example.com/shop/common => ../../packages/common\n",
        f"{COMMON}/go.mod": "module example.com/shop/common\n\ngo 1.27\n",
    })  # fmt: skip
    _record(root, [API, COMMON], [COMMON])
    _on_main(root, {})
    shutil.rmtree(root / COMMON)
    _record(root, [API], [])
    make(root, {f"{API}/go.mod": needed})
    assert "new dependency example.com/shop/common in" in new_dependencies(root)[API]


def test_a_shared_go_module_needs_no_adr(tmp_path: Path):
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/go.mod": "module example.com/shop/api\n\ngo 1.27\n",
        f"{COMMON}/go.mod": "module example.com/shop/common\n\ngo 1.27\n",
    })  # fmt: skip
    apply(make_plan(root, only=["docs", "ci"], projects=[API, COMMON], shared=[COMMON]), root)
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    needed = "module example.com/shop/api\n\ngo 1.27\n\nrequire example.com/shop/common v0.0.0\n" \
             "replace example.com/shop/common => ../../packages/common\n"  # fmt: skip
    make(root, {f"{API}/go.mod": needed})
    assert new_dependencies(root) == {}
    make(root, {f"{API}/go.mod": needed + "require example.com/other v1.0.0\n"})
    assert "new dependency example.com/other in" in new_dependencies(root)[API]


# --- seamspec/hygiene-adr-index@3 ---------------------------------------------------------------------------------


def _rule_passes(root: Path, version: int) -> bool:
    rule = root / ".seamspec/tests/test_index.py"
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n'})
    rule.parent.mkdir(exist_ok=True)
    rule.write_text(TemplateStore().get(f"seamspec/hygiene-adr-index@{version}").render({}))
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--noconftest", "-p", "no:cacheprovider", str(rule)],
                          cwd=root, capture_output=True, text=True, check=False)  # fmt: skip
    return done.returncode == 0


def test_the_index_rule_leaves_shared_packages_out_and_replaces_the_one_that_doesnt(tmp_path: Path):
    root = layout(tmp_path)
    _set_up(root, projects=[API, BILLING], shared=[COMMON], service_docs=True)
    assert not _rule_passes(root, 2) and _rule_passes(root, 3)
    (root / API / "docs/adr/README.md").unlink()
    assert not _rule_passes(root, 3)  # a service's own index is still asked for
    asks = ssc.outgrown(root, "adr-index", [API, COMMON], [f"{API}/docs/adr"], 2, [COMMON])
    assert asks == f"asks for an ADR index in {COMMON}/, a shared package"
    assert ssc.outgrown(root, "adr-index", [API], [f"{API}/docs/adr"], 2) is None  # @2 still covers it: nothing asked
