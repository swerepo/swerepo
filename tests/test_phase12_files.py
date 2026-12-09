"""Phase 12's files beside CI (ADR-20261208-4d3b, change C; review P12-D11, P12-D13, P12-D18 point 3, P12-D24 point 3):
Dependabot's @4, with Go's and Rust's entries, and the .gitignore block's @3, with their build output, each given only
to a repository with a Go or Rust project, so a Python repository's files never churn."""

import tomllib
from pathlib import Path

from repo_helpers import git_init, make

from swerepo import github, rebuild
from swerepo.check import OUTDATED, run_check
from swerepo.init import REWRITE, apply, make_plan

DEPENDABOT = ".github/dependabot.yml"
GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'


def _record(root: Path, path: str) -> dict:
    state = tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8"))
    return state["files"].get(path) or state["blocks"][path]


def _setup(root: Path, **options) -> None:
    apply(make_plan(root, only=["security", "github"], hosts=[], **options), root)


def _ecosystems(root: Path) -> list[str]:
    lines = (root / DEPENDABOT).read_text(encoding="utf-8").splitlines()
    return [line.split(": ", 1)[1] for line in lines if line.startswith("  - package-ecosystem: ")]


# --- Dependabot ----------------------------------------------------------------------------------------------------


def test_a_python_repository_keeps_dependabot_2_and_gitignore_2(tmp_path):
    root = make(git_init(tmp_path), {"pyproject.toml": UV.format(name="app"), "uv.lock": "version = 1\n"})
    _setup(root)
    assert _record(root, DEPENDABOT)["template"] == "github/dependabot@2"
    assert _record(root, ".gitignore")["template"] == "security/gitignore@2"
    assert "target/" not in (root / ".gitignore").read_text(encoding="utf-8")
    assert not [f for f in run_check(root).findings if f.status == OUTDATED]


def test_a_go_root_gets_gomod_and_no_python_entry(tmp_path):
    root = make(git_init(tmp_path), {"go.mod": GO_MOD.format(name="x"), "go.sum": ""})
    _setup(root)
    assert _record(root, DEPENDABOT)["template"] == github.DEPENDABOT_V4
    assert _ecosystems(root) == ["github-actions", "gomod"]
    text = (root / DEPENDABOT).read_text(encoding="utf-8")
    assert "each project's dependencies" in text and text.count("default-days: 7") == 2  # inv_abcc9759's cooldown


def test_a_root_with_python_and_rust_gets_both_on_the_root(tmp_path):
    root = make(git_init(tmp_path), {
        "pyproject.toml": UV.format(name="app"), "uv.lock": "version = 1\n", "Cargo.toml": CRATE.format(name="ext"),
    })  # fmt: skip
    _setup(root)
    assert _ecosystems(root) == ["github-actions", "uv", "cargo"]
    assert (root / DEPENDABOT).read_text(encoding="utf-8").count("directory: /\n") == 3


def test_a_cargo_workspaces_listed_members_are_one_entry_for_its_folder(tmp_path):
    root = make(git_init(tmp_path), {
        "cli/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n', "cli/Cargo.lock": "version = 4\n",
        "cli/crates/core/Cargo.toml": CRATE.format(name="core"), "cli/crates/io/Cargo.toml": CRATE.format(name="io"),
        "services/api/go.mod": GO_MOD.format(name="api"),
    })  # fmt: skip
    _setup(root, projects=["cli/crates/core", "cli/crates/io", "services/api"])
    folders = rebuild.dependabot_from(_record(root, DEPENDABOT)["inputs"])
    assert folders == {"uv": [], "pip": [], "gomod": ["/services/api"], "cargo": ["/cli"]}


def test_a_listed_uv_member_is_its_workspaces_folder(tmp_path):
    root = make(git_init(tmp_path), {
        "platform/pyproject.toml": UV.format(name="platform") + '\n[tool.uv.workspace]\nmembers = ["svc/*"]\n',
        "platform/uv.lock": "version = 1\n", "platform/svc/a/pyproject.toml": UV.format(name="a"),
        "tools/gen/Cargo.toml": CRATE.format(name="gen"),
    })  # fmt: skip
    _setup(root, projects=["platform/svc/a", "tools/gen"])
    folders = rebuild.dependabot_from(_record(root, DEPENDABOT)["inputs"])
    assert folders["uv"] == ["/platform"] and folders["pip"] == [] and folders["cargo"] == ["/tools/gen"]


def test_dependabot_4_rebuilds_from_its_record_and_3s_records_read_as_before():
    folders = {"uv": ["/"], "pip": [], "gomod": ["/api"], "cargo": []}
    inputs = rebuild.dependabot_inputs(folders, every=True)
    assert rebuild.rebuild(None, github.DEPENDABOT_V4, inputs) == github.dependabot_v4(folders)  # type: ignore[arg-type]
    older = rebuild.dependabot_inputs({"uv": ["/", "/svc"]})
    assert set(older) == {"uv", "pip"}
    rebuilt = rebuild.rebuild(None, github.DEPENDABOT_V3, older)  # type: ignore[arg-type]
    assert rebuilt == github.dependabot_v3({"uv": ["/", "/svc"]})


# --- .gitignore ----------------------------------------------------------------------------------------------------


def test_a_rust_repository_ignores_its_build_folder(tmp_path):
    root = make(git_init(tmp_path), {"Cargo.toml": CRATE.format(name="tool")})
    _setup(root)
    assert _record(root, ".gitignore")["template"] == "security/gitignore@3"
    text = (root / ".gitignore").read_text(encoding="utf-8")
    assert "target/\n" in text and "*.test\n" in text and "coverage.out\n" in text and "__pycache__/\n" in text


def test_listing_a_first_go_service_moves_both_files_on(tmp_path):
    root = make(git_init(tmp_path), {"pyproject.toml": UV.format(name="app"), "uv.lock": "version = 1\n"})
    _setup(root)
    make(root, {"services/api/go.mod": GO_MOD.format(name="api")})
    report = run_check(root)
    assert any(f.status == OUTDATED and "security/gitignore@2 → @3" in f.message for f in report.findings)
    plan = make_plan(root, only=["security", "github"], hosts=[], projects=["services/api"])
    assert {a.path for a in plan.actions if a.verb == REWRITE} >= {".gitignore", DEPENDABOT}  # review P12-D18.3
    apply(plan, root)
    assert _record(root, ".gitignore")["template"] == "security/gitignore@3"
    assert _ecosystems(root) == ["github-actions", "uv", "gomod"]
