"""Code review P11-F, round 1 (ADR-20261207-7a95): what each fix promises, one test or more per finding."""

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import tomlkit
from repo_helpers import commit, git_init, make

from swerepo import ci
from swerepo.changelog import ChangelogError, new_fragment, release, write_release
from swerepo.check import UNKNOWN, run_check
from swerepo.init import apply, make_plan
from swerepo.state import FILE_NAME, State, StateError

WORKFLOW = ".github/workflows/swerepo-ci.yml"
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
POETRY = '[tool.poetry]\nname = "{name}"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.12"\n'
PIP = {"requirements.txt": "requests==2.32.0\n", "setup.cfg": "[options]\npython_requires = >=3.12\n",
       "setup.py": "from setuptools import setup\nsetup()\n"}  # fmt: skip
TEST = "def test_it():\n    assert True\n"
API, ETL = "services/api", "tools/etl"


# --- P11-F01: a pip project without pyproject.toml gets starter ruff.toml and pytest.ini, never a pyproject.toml ----


def test_a_pip_project_without_pyproject_gets_starter_settings_not_a_pyproject(tmp_path: Path):
    files = {**PIP, "app.py": "VALUE = 1\n", "tests/test_app.py": "from app import VALUE\n\n\ndef test_it():\n"
             "    assert VALUE == 1\n"}  # fmt: skip
    root = make(git_init(tmp_path / "tool"), files)
    plan = make_plan(root, only=["ci"], hosts=[])
    apply(plan, root)
    assert not (root / "pyproject.toml").exists()  # a setup.py build stays as it was
    ruff = (root / "ruff.toml").read_text()
    assert 'extend-exclude = [".seamspec"]' in ruff and "[tool.ruff]" not in ruff
    assert tomllib.loads(ruff)["extend-exclude"] == [".seamspec"]
    pytest_ini = (root / "pytest.ini").read_text()
    assert "[pytest]\n" in pytest_ini and "addopts = -ra\n" in pytest_ini and "pythonpath = .\n" in pytest_ini
    # pytest itself, not `python -m pytest`, finds the project's own module through pythonpath
    runner = Path(sys.executable).parent / "pytest"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run([str(runner), "-q", "-p", "no:cacheprovider", "-p", "no:randomly"], cwd=root, env=env,
                          capture_output=True, text=True, check=False)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    again = make_plan(root, only=["ci"], hosts=[])  # starter files: the person's now, never rewritten
    assert {a.verb for a in again.actions if a.path in ("ruff.toml", "pytest.ini")} <= {"keep"}
    assert not (root / "pyproject.toml").exists()


def test_a_gradual_pip_project_gets_its_line_length_in_ruff_toml(tmp_path: Path):
    setup_cfg = "[options]\npython_requires = >=3.12\n\n[flake8]\nmax-line-length = 100\n"
    root = make(git_init(tmp_path / "tool"), {**PIP, "setup.cfg": setup_cfg, "tests/test_x.py": TEST})
    apply(make_plan(root, only=["ci"], hosts=[], lint="gradual"), root)
    assert tomllib.loads((root / "ruff.toml").read_text())["line-length"] == 100


def test_a_listed_pip_project_gets_its_own_starter_settings(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {
        f"{API}/pyproject.toml": UV.format(name="api"), f"{API}/uv.lock": "version = 1\n",
        f"{API}/tests/test_a.py": TEST,
        **{f"{ETL}/{name}": text for name, text in PIP.items()}, f"{ETL}/tests/test_e.py": TEST,
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API, ETL]), root)
    assert not (root / ETL / "pyproject.toml").exists()
    assert (root / ETL / "ruff.toml").is_file() and (root / ETL / "pytest.ini").is_file()
    assert "# swerepo:begin" in (root / API / "pyproject.toml").read_text()  # a uv project keeps its block


def test_a_pip_project_with_a_pyproject_of_its_own_keeps_the_block(tmp_path: Path):
    root = make(git_init(tmp_path / "tool"), {**PIP, "pyproject.toml": "[tool.black]\nline-length = 100\n",
                                              "tests/test_x.py": TEST})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    assert "# swerepo:begin" in (root / "pyproject.toml").read_text()
    assert not (root / "ruff.toml").exists() and not (root / "pytest.ini").exists()


# --- P11-F02: requirements.txt continuations, and `pkg @ url` by its name ----------------------------------------


def _branch_with(tmp_path: Path, files: dict[str, str]) -> Path:
    root = make(git_init(tmp_path / "repo"), files)
    apply(make_plan(root, only=["docs"], hosts=[]), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    return root


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def test_continued_requirement_lines_are_one_requirement(tmp_path: Path):
    root = _branch_with(tmp_path, {"requirements.txt": "requests==2.32.0\n"})
    (root / "requirements.txt").write_text(
        "requests==2.32.0 \\\n    --hash=sha256:abc \\\n    --hash=sha256:def\n"
        "httpx==0.28.1 \\\n    --hash=sha256:abc\n"
        "git+https://example.com/repo.git\nhttps://example.com/x.whl\nfile:../local\n"
        "bad line!\n"
    )
    found = _pr(root)
    assert found["pr.dependencies"].message == "new dependency httpx needs an ADR"  # no --hash, no URL, no path
    unread = [f.message for f in run_check(root, only=["docs"], base="main").findings if f.status == UNKNOWN]
    assert "can't read dependencies: line 9 of requirements.txt isn't a valid requirement" in unread


# --- P11-F03: --typecheck and --changelog-fragments rewrite AGENTS.md's unchanged block ---------------------------


def test_asking_for_a_type_check_rewrites_agents_md(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    apply(make_plan(root, only=["ci", "agents"], hosts=[]), root)
    assert "Type check:" not in (root / "AGENTS.md").read_text()
    apply(make_plan(root, only=["ci", "agents"], hosts=[], typecheck="ty"), root)
    assert "- Type check: `uv run --with ty==" in (root / "AGENTS.md").read_text()  # the root's own line too
    apply(make_plan(root, only=["ci", "agents"], hosts=[], typecheck="none"), root)
    assert "Type check:" not in (root / "AGENTS.md").read_text()


def test_asking_for_changelog_fragments_rewrites_agents_md(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    apply(make_plan(root, only=["docs", "agents"], hosts=[]), root)
    assert "swerepo changelog new" not in (root / "AGENTS.md").read_text()
    apply(make_plan(root, only=["docs", "agents"], hosts=[], changelog_fragments=True), root)
    assert "swerepo changelog new" in (root / "AGENTS.md").read_text()
    assert "swerepo changelog new" in (root / "docs/agents/prepare-pr.md").read_text()


# --- P11-F05: a checker the local type check won't find is named, under any manager -------------------------------


@pytest.mark.parametrize(
    ("files", "checker", "fix"),
    [
        ({"pyproject.toml": POETRY.format(name="web"), "poetry.lock": ""}, "ty", "poetry add --group dev ty"),
        ({"pyproject.toml": POETRY.format(name="web"), "poetry.lock": ""}, "pyright", "poetry add --group dev pyright"),
        (PIP, "pyright", "add pyright to requirements-dev.txt"),
        ({"pyproject.toml": UV.format(name="x")}, "mypy", "uv add --dev mypy"),
    ],
)
def test_a_checker_the_project_lacks_is_named_by_the_plan_and_check(tmp_path: Path, files, checker, fix):
    root = make(git_init(tmp_path / "repo"), {**files, "tests/test_x.py": TEST})
    plan = make_plan(root, only=["ci"], hosts=[], typecheck=checker)
    said = [a.note for a in plan.actions if a.note and a.note.startswith(f"{checker} isn't among the project's")]
    assert said and fix in said[0] and f"{checker}=={ci.TOOL_PINS[checker]}" in said[0]
    apply(plan, root)
    found = [f for f in run_check(root, only=["ci"]).findings if f.item == f"ci.typecheck.{checker}"]
    assert found and not found[0].blocking and fix in found[0].fix


def test_a_uv_project_runs_ty_without_a_note(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    plan = make_plan(root, only=["ci"], hosts=[], typecheck="ty")
    assert not [a for a in plan.actions if a.note and "isn't among" in a.note and "ty" in a.note]  # uv run --with


# --- P11-F06: a rootless swerepo-ci.yml SWERepo wrote, deleted, fails check ----------------------------------------


def _rootless(root: Path) -> Path:
    make(git_init(root), {f"{API}/pyproject.toml": UV.format(name="api"), f"{API}/uv.lock": "version = 1\n",
                          f"{API}/tests/test_api.py": TEST})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API]), root)
    return root


def test_deleting_a_rootless_workflow_swerepo_wrote_fails_check(tmp_path: Path):
    root = _rootless(tmp_path / "repo")
    assert tomllib.loads((root / FILE_NAME).read_text())["files"][WORKFLOW]["inputs"]["root"] == "false"
    (root / WORKFLOW).unlink()
    findings = run_check(root, only=["ci"]).findings
    workflow = next(f for f in findings if f.item == "ci.workflow")
    assert workflow.blocking and "swerepo init --only ci,github" in workflow.fix
    said = [f for f in findings if f.path == WORKFLOW]
    assert said and all(f.blocking and "gone with the root project" not in f.message for f in said)


def test_a_0_3_rootless_repository_without_the_workflow_only_warns(tmp_path: Path):
    root = _rootless(tmp_path / "repo")
    state = root / FILE_NAME
    doc = tomlkit.parse(state.read_text())
    del doc["files"][WORKFLOW]  # as 0.3 left it: no workflow written, so none recorded
    state.write_text(tomlkit.dumps(doc))
    (root / WORKFLOW).unlink()
    found = [f for f in run_check(root, only=["ci"]).findings if f.item == "ci.workflow"]
    assert found and not found[0].blocking


# --- P11-F07: changelog with a relative root, a broken link, and CRLF ----------------------------------------------


def test_changelog_takes_a_relative_root(tmp_path: Path, monkeypatch):
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n")
    monkeypatch.chdir(tmp_path)
    path = new_fragment(Path("."), "Relative roots work", "fixed")
    assert path.is_file() and path.parent.name == "changelog.d"
    found = release(Path("."), "1.0.0")
    write_release(Path("."), found)
    assert "### Fixed\n\n- Relative roots work\n" in (tmp_path / "CHANGELOG.md").read_text()


def test_a_broken_changelog_link_is_refused(tmp_path: Path):
    (tmp_path / "changelog.d").symlink_to(tmp_path.parent / "nowhere-at-all")
    with pytest.raises(ChangelogError, match="leads out of the repository"):
        new_fragment(tmp_path, "A change", "added")
    (tmp_path / "changelog.d").unlink()
    (tmp_path / "changelog.d").symlink_to(tmp_path / "missing")
    with pytest.raises(ChangelogError, match="broken link"):
        new_fragment(tmp_path, "A change", "added")


def test_a_crlf_changelog_keeps_its_line_endings(tmp_path: Path):
    text = "# Changelog\r\n\r\n## [Unreleased]\r\n\r\n### Added\r\n\r\n- One.\r\n\r\n## [0.1.0] - 2026-01-01\r\n"
    (tmp_path / "CHANGELOG.md").write_bytes(text.encode())
    write_release(tmp_path, release(tmp_path, "0.2.0"))
    written = (tmp_path / "CHANGELOG.md").read_bytes().decode()
    assert "## [0.2.0]" in written and "\n" not in written.replace("\r\n", "")


# --- P11-F08: a newer SWERepo's checker or changelog mode still loads ---------------------------------------------


def test_a_newer_swerepos_choices_still_load(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="x")})
    apply(make_plan(root, only=["docs"], hosts=[]), root)
    text = (root / FILE_NAME).read_text()
    newer = text + '\n[ci]\ntypecheck = "basedpyright"\n\n[docs]\nchangelog = "towncrier"\n'
    with pytest.raises(StateError, match="ci.typecheck"):
        State.parse(newer)
    version = tomllib.loads(text)["swerepo"]
    state = State.parse(newer.replace(f'swerepo = "{version}"', 'swerepo = "99.0.0"', 1))
    assert state.written_by_newer() is not None  # check says to upgrade


# --- P11-F09: missing editor commands, grouped by editor past four -------------------------------------------------


def test_missing_editor_commands_are_grouped_by_editor_past_four(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="x")})
    apply(make_plan(root, only=["agents"], hosts=["claude", "antigravity"]), root)
    shutil.rmtree(root / ".claude" / "commands")
    found = next(f for f in run_check(root, only=["agents"]).findings if f.item == "agents.commands")
    assert ".claude/commands/swerepo/prepare-pr.md" in found.message  # four or fewer: the paths
    shutil.rmtree(root / ".agents" / "skills")
    found = next(f for f in run_check(root, only=["agents"]).findings if f.item == "agents.commands")
    assert found.message == "editor commands for the runbooks missing: Claude Code (4), Antigravity (4)"
    assert not found.blocking and found.fix == "swerepo init --only agents"
