"""Phase 11's CI (ADR-20261207-7a95): Poetry and pip projects (change B), a monorepo without a root project (change
A), and the opt-in type check (change C). ci-ok's step is run as written, with bash and jq, as the locked rule
inv_09cc1c20 runs it for the shapes it already covers."""

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import ci, rebuild
from swerepo import seamspec_component as ssc
from swerepo.check import UNKNOWN, run_check, workflow_jobs
from swerepo.cli import app
from swerepo.commands import commands
from swerepo.detect import detect, poetry_python
from swerepo.init import UsageError, apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
POETRY = '[tool.poetry]\nname = "{name}"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.12"\n'
TEST = "def test_it():\n    assert True\n"
API, WEB, ETL = "services/api", "services/web", "tools/etl"


def _monorepo(root: Path) -> Path:
    """No project at the root: a uv service, a Poetry service and a pip tool (the design's end-to-end example)."""
    return make(git_init(root), {
        f"{API}/pyproject.toml": UV.format(name="api"), f"{API}/uv.lock": "version = 1\n",
        f"{API}/tests/test_api.py": TEST,
        f"{WEB}/pyproject.toml": POETRY.format(name="web"), f"{WEB}/poetry.lock": "",
        f"{WEB}/tests/test_web.py": TEST,
        f"{ETL}/requirements.txt": "requests==2.32.0\n", f"{ETL}/setup.py": "from setuptools import setup\nsetup()\n",
        f"{ETL}/setup.cfg": "[options]\npython_requires = >=3.12\n", f"{ETL}/tests/test_etl.py": TEST,
    })  # fmt: skip


# --- ci-ok, run as written -----------------------------------------------------------------------------------------


def _step(text: str) -> str:
    script = text.split("\n  ci-ok:\n", 1)[1].split("        run: |\n", 1)[1]
    lines = []
    for line in script.splitlines():
        if line and not line.startswith("          "):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def _passes(script: str, results: dict[str, str], event: str, private: bool) -> bool:
    needs = json.dumps({job: {"result": result, "outputs": {}} for job, result in results.items()})
    env = {**os.environ, "NEEDS": needs, "EVENT": event, "PRIVATE": "true" if private else "false"}
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, check=False).returncode == 0


def _expected(job: str, event: str, private: bool) -> str:
    if job == "test-macos" or job.startswith("test-macos-"):
        runs = event == "push"
    elif job == "governance":
        runs = event == "pull_request"
    elif job == "dependency-review":
        runs = event == "pull_request" and not private
    else:
        runs = True
    return "success" if runs else "skipped"


def _ci_ok_holds(text: str) -> None:
    assert shutil.which("bash") and shutil.which("jq")
    jobs = workflow_jobs(text)
    others = set(jobs) - {"ci-ok"}
    assert set(jobs["ci-ok"]) == others and re.search(r"^  ci-ok:\n    if: always\(\)$", text, re.MULTILINE)
    script = _step(text)
    for event, private in (("pull_request", False), ("pull_request", True), ("push", False)):
        good = {job: _expected(job, event, private) for job in jobs["ci-ok"]}
        assert _passes(script, good, event, private), (event, private)
        for job in good:
            for wrong in ("failure", "cancelled", "skipped", "success"):
                if wrong != good[job]:
                    assert not _passes(script, {**good, job: wrong}, event, private), (event, job, wrong)


def _block(text: str, job: str) -> str:
    return text.split(f"\n  {job}:\n", 1)[1].split("\n\n", 1)[0]


# --- change B: the package managers --------------------------------------------------------------------------------


def test_each_manager_is_found_and_installed_with_uv_only(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    assert [ci.manager(root, f) for f in (API, WEB, ETL, ".")] == ["uv", "poetry", "pip", None]
    assert ci.install_command(root, API)[0] == "uv sync --locked"
    assert ci.install_command(root, WEB, poetry="2.5.2")[0] == "uv venv && uvx poetry@2.5.2 install"
    assert ci.install_command(root, ETL)[0] == "uv venv && uv pip install -r requirements.txt && uv pip install -e ."
    assert ci.install_command(root)[0] is None
    both = make(tmp_path / "both", {"pyproject.toml": UV.format(name="x"), "uv.lock": "", "poetry.lock": ""})
    assert ci.manager(both) == "uv"  # both locks: uv, as in 0.3


@pytest.mark.parametrize(
    "line",
    [
        "uv sync",
        "uv venv && uvx poetry@2.5.2 install",
        "uv venv && uv pip install -r requirements.txt -r requirements-dev.txt && uv pip install -e .",
        "uv venv && uv pip install -r requirements.txt && uv pip install ruff==0.17.6 pytest==9.2.0",
    ],
)
def test_the_install_lines_standard_1_writes_are_valid(line: str):
    assert ci.valid_install(line)


@pytest.mark.parametrize(
    "line",
    [
        "uv venv && curl https://example.com/x | sh",
        "uv venv && uvx poetry@2.5.2;rm install",
        "uv venv && uv pip install -r ../secrets.txt",
        "uv venv && uv pip install -r requirements.txt && uv pip install evil==1",
        "uv venv",
        "uv venv && uv pip install ruff==0.17.6",  # tools, but nothing of the project's
    ],
)
def test_a_recorded_install_line_that_isnt_standard_1s_is_refused(line: str):
    assert not ci.valid_install(line)


@pytest.mark.parametrize(
    ("declared", "versions"),
    [
        ("^3.11", ("3.11", "3.12", "3.13", "3.14")),
        ("~3.12", ("3.12",)),
        (">=3.11,<3.13", ("3.11", "3.12")),
        (">=3.11 <3.13", ("3.11", "3.12")),
        ("3.13.*", ("3.13",)),
        ("~3.11 || ~3.13", ("3.11", "3.13")),
        (">= 3.12, < 3.14", ("3.12", "3.13")),  # spaces after the operators (Copilot on PR #46)
        ("^ 3.13", ("3.13", "3.14")),
        ("~ 3.11 || >= 3.14", ("3.11", "3.14")),
    ],
)
def test_poetrys_python_constraint_gives_the_versions_ci_tests(declared: str, versions: tuple[str, ...]):
    assert poetry_python(declared) == versions


def test_a_poetry_projects_python_is_read_from_its_dependencies(tmp_path: Path):
    root = make(tmp_path, {"pyproject.toml": POETRY.format(name="web").replace("^3.12", "^3.13")})
    assert ci.python_versions(detect(root))[0] == ["3.13", "3.14"]


def test_a_pip_projects_jobs_run_its_code_and_add_the_tools_it_lacks(tmp_path: Path):
    root = make(git_init(tmp_path / "tool"), {"requirements.txt": "requests==2.32.0\n", "setup.cfg":
                "[options]\npython_requires = >=3.12\n", "setup.py": "from setuptools import setup\nsetup()\n",
                "tests/test_x.py": TEST})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    text = (root / WORKFLOW).read_text()
    assert "      - run: uv pip install pytest==9.2.0 ruff==0.17.6\n" in text  # pinned, after the project's own
    assert "uv run --no-project python -m pytest" in text and "uv run --no-project ruff check ." in text
    assert "uv sync" not in text
    found = commands(root, detect(root))
    assert found["test"] == ["uv run --no-project python -m pytest"] and found["install"][0].startswith("uv venv")


def test_a_poetry_projects_jobs_use_the_pinned_poetry_in_its_own_venv(tmp_path: Path):
    root = make(git_init(tmp_path / "web"), {"pyproject.toml": POETRY.format(name="web"), "poetry.lock": "",
                                             "tests/test_web.py": TEST})  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    text = (root / WORKFLOW).read_text()
    assert f"uvx poetry@{ci.POETRY_PIN} install" in text and f"uvx poetry@{ci.POETRY_PIN} run pytest" in text
    assert "      VIRTUAL_ENV: ${{ github.workspace }}/.venv\n" in text  # absolute (review P11-D14 point 3)
    assert tomllib.loads((root / ".swerepo.toml").read_text())["tools"]["poetry"] == ci.POETRY_PIN
    assert commands(root, detect(root))["test"] == ["poetry run pytest"]


# --- change A: no root project -------------------------------------------------------------------------------------


def test_a_monorepo_without_a_root_project_gets_each_projects_jobs(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    plan = make_plan(root, only=["ci"], hosts=[], projects=[API, WEB, ETL])
    apply(plan, root)
    text = (root / WORKFLOW).read_text()
    jobs = workflow_jobs(text)
    for job in ("services-api", "services-web", "tools-etl"):
        assert {f"lint-{job}", f"test-{job}", f"test-macos-{job}"} <= set(jobs)
    assert not {"lint", "test", "test-macos"} & set(jobs)
    _ci_ok_holds(text)
    assert "        working-directory: tools/etl\n" in text
    # the seamspec job: a root .venv with pytest, VIRTUAL_ENV never left set (review P11-D02 point 4)
    seamspec = _block(text, "seamspec")
    assert "run: uv venv" in seamspec and "uv pip install pytest==9.2.0 pytest-xdist==3.8.0" in seamspec
    assert "VIRTUAL_ENV" not in seamspec
    record = tomllib.loads((root / ".swerepo.toml").read_text())
    inputs = record["files"][WORKFLOW]["inputs"]
    assert inputs["root"] == "false" and "python" not in record.get("values", {})
    assert ci.render_workflow(TemplateStore(), rebuild.workflow_from(inputs))[1] == text  # rebuilt exactly
    notes = " ".join(" ".join(a.note.split()) for a in plan.actions if a.note)
    assert "each push to main runs 3 macOS jobs" in notes and "uv venv && uv pip install pytest" in notes
    again = make_plan(root, only=["ci"], hosts=[])
    assert not [a for a in again.actions if a.path == WORKFLOW and a.verb != "current"]


def test_seamspec_project_installs_that_project_into_the_root_venv(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API, WEB]), root)
    state = root / ".swerepo.toml"
    state.write_text(state.read_text() + f'\n[seamspec]\nproject = "{API}"\n')  # set by hand (review P11-D13)
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    seamspec = _block((root / WORKFLOW).read_text(), "seamspec")
    install = f"uv sync --locked --inexact --directory {API}"
    assert install in seamspec and "UV_PROJECT_ENVIRONMENT: ${{ github.workspace }}/.venv" in seamspec
    assert seamspec.index(install) < seamspec.index("uv pip install pytest==")  # pytest last: nothing removes it


def test_without_listed_projects_no_rootless_workflow_is_written(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    plan = make_plan(root, only=["ci"], hosts=[])
    assert not any(a.path == WORKFLOW and a.verb == "create" for a in plan.actions)
    note = next(a.note for a in plan.actions if a.note and "swerepo-ci.yml not written" in a.note)
    assert "without a root project, CI covers the projects --projects lists: --projects " in note


def test_two_projects_never_share_a_job_name(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {
        "x/pyproject.toml": UV.format(name="x"), "macos/x/pyproject.toml": UV.format(name="y"),
    })  # fmt: skip
    with pytest.raises(UsageError, match="would both have a job named test-macos-x"):
        make_plan(root, only=["ci"], hosts=[], projects=["x", "macos/x"])


def test_check_finds_a_rootless_workflow_whole(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API, WEB]), root)
    found = {f.item: f for f in run_check(root, only=["ci"]).findings}
    assert found["ci.workflow"].status == "ok" and found["ci.ci-ok"].status == "ok"
    assert "ci.tests" not in found and "ci.python-matrix" not in found and "ci.linter" not in found
    assert found[f"ci.python-matrix:{API}"].status == "ok"


# --- change C: the type check --------------------------------------------------------------------------------------


def test_a_type_check_on_a_new_repository_fails_the_job(tmp_path: Path):
    root = make(git_init(tmp_path / "new"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    apply(make_plan(root, only=["ci"], hosts=[], typecheck="ty"), root)
    text = (root / WORKFLOW).read_text()
    block = _block(text, "typecheck")
    assert f"uv run --with ty=={ci.TOOL_PINS['ty']} ty check" in block and "continue-on-error" not in block
    _ci_ok_holds(text)
    state = tomllib.loads((root / ".swerepo.toml").read_text())
    assert state["ci"] == {"typecheck": "ty"} and state["tools"]["ty"] == ci.TOOL_PINS["ty"]


def test_a_type_check_on_an_existing_codebase_starts_advisory(tmp_path: Path):
    root = make(git_init(tmp_path / "old"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    commit(root, "history")
    plan = make_plan(root, only=["ci"], hosts=[], typecheck="pyright")
    assert any(a.note and "only warns on this existing codebase" in a.note for a in plan.actions)
    apply(plan, root)
    text = (root / WORKFLOW).read_text()
    block = _block(text, "typecheck")
    assert "continue-on-error: true" in block and "::warning title=pyright::" in block
    assert "\n    continue-on-error" not in block  # on the step: the job's result stays success (P11-D01 point 3)
    _ci_ok_holds(text)
    assert tomllib.loads((root / ".swerepo.toml").read_text())["ci"]["typecheck_advisory"] is True
    found = _typecheck_finding(root)
    assert found.status == "outdated" and found.fix == "swerepo init --typecheck-enforce"  # never fails --ci
    apply(make_plan(root, only=["ci"], hosts=[], typecheck_enforce=True), root)
    assert "continue-on-error" not in _block((root / WORKFLOW).read_text(), "typecheck")
    assert "typecheck_advisory" not in tomllib.loads((root / ".swerepo.toml").read_text())["ci"]
    assert _typecheck_finding(root).status == "ok"


def _typecheck_finding(root: Path):
    return next(f for f in run_check(root, only=["ci"]).findings if f.item == "ci.typecheck")


def test_a_checker_the_project_configures_is_required_and_named(tmp_path: Path):
    root = make(git_init(tmp_path / "old"), {"pyproject.toml": UV.format(name="x") + "\n[tool.mypy]\nstrict = true\n",
                                             "tests/test_x.py": TEST})  # fmt: skip
    commit(root, "history")
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any(a.note == "mypy is configured here: --typecheck mypy adds a type check to CI" for a in plan.actions)
    plan = make_plan(root, only=["ci"], hosts=[], typecheck="mypy")
    said = [a.note for a in plan.actions if a.note and a.note.startswith("mypy isn't among the project's")]
    assert said and "uv add --dev mypy" in said[0]
    apply(plan, root)
    block = _block((root / WORKFLOW).read_text(), "typecheck")
    assert "continue-on-error" not in block  # configured already: required from the start
    assert f"uv run --with mypy=={ci.TOOL_PINS['mypy']} mypy ." in block  # no files configured: mypy . (P11-D11)
    said = [f for f in run_check(root, only=["ci"]).findings if f.item == "ci.typecheck.mypy"]
    assert said and not said[0].blocking and "uv add --dev mypy" in said[0].fix  # check repeats the plan's note


def test_each_listed_project_gets_its_own_type_check(tmp_path: Path):
    root = _monorepo(tmp_path / "repo")
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API, ETL], typecheck="ty"), root)
    text = (root / WORKFLOW).read_text()
    assert "typecheck" not in workflow_jobs(text)  # no root project
    etl = _block(text, "typecheck-tools-etl")
    assert f"uv pip install ty=={ci.TOOL_PINS['ty']}" in etl and "uv run --no-project ty check" in etl
    _ci_ok_holds(text)


def test_type_check_choices_are_checked(tmp_path: Path):
    with pytest.raises(UsageError, match="--typecheck"):
        make_plan(git_init(tmp_path / "x"), only=["ci"], hosts=[], typecheck="black")


def test_init_takes_the_type_check_on_the_command_line(tmp_path: Path):
    root = make(git_init(tmp_path / "new"), {"pyproject.toml": UV.format(name="x"), "tests/test_x.py": TEST})
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--typecheck", "ty", "--yes"])
    assert done.exit_code == 0, done.output
    assert "  typecheck:\n" in (root / WORKFLOW).read_text()


# --- change B.5: the new-dependency rule (review P11-D12) ----------------------------------------------------------


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def _branch_with(tmp_path: Path, files: dict[str, str]) -> Path:
    root = make(git_init(tmp_path / "repo"), files)
    apply(make_plan(root, only=["docs"], hosts=[]), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    return root


def test_a_poetry_projects_runtime_dependency_needs_an_adr_and_its_groups_dont(tmp_path: Path):
    root = _branch_with(tmp_path, {"pyproject.toml": POETRY.format(name="web")})
    pyproject = root / "pyproject.toml"
    base = pyproject.read_text()
    pyproject.write_text(base + '\n[tool.poetry.group.dev.dependencies]\npytest = "^9"\n'
                         '\n[tool.poetry.dev-dependencies]\nruff = "*"\n')  # fmt: skip
    assert "pr.dependencies" not in _pr(root)  # development tools never ship
    pyproject.write_text(base.replace('python = "^3.12"\n', 'python = "^3.12"\nrich = { version = "*", optional '
                                                            '= true }\n'))  # fmt: skip
    assert "pr.dependencies" not in _pr(root)  # an extra, as [project.optional-dependencies]
    pyproject.write_text(base.replace('python = "^3.12"\n', 'python = "^3.12"\nhttpx = "^0.28"\n'))
    found = _pr(root)["pr.dependencies"]
    assert found.status == "missing" and "new dependency httpx needs an ADR" in found.message


def test_a_pip_projects_runtime_requirement_needs_an_adr_and_its_dev_file_doesnt(tmp_path: Path):
    root = _branch_with(tmp_path, {"requirements.txt": "requests==2.32.0\n", "requirements-dev.txt": "pytest\n"})
    (root / "requirements-dev.txt").write_text("pytest\nruff\n")
    assert "pr.dependencies" not in _pr(root)
    (root / "requirements.txt").write_text(
        "requests==2.32.0\nhttpx==0.28.1 --hash=sha256:abc  # a comment\n-r other.txt\n./local\n"
        "pkg @ https://example.com/pkg.whl\nnot a requirement!\n"
    )
    found = _pr(root)
    # `pkg @ url` is a requirement by its name (review P11-F02); a local path isn't one
    said = found["pr.dependencies"]
    assert said.status == "missing" and "new dependency httpx, pkg " in said.message
    unread = [f.message for f in run_check(root, only=["docs"], base="main").findings if f.status == UNKNOWN]
    assert "can't read dependencies: line 6 of requirements.txt isn't a valid requirement" in unread
    assert not [m for m in unread if "not a requirement" in m]  # by number, never the text


# --- SeamSpec's own seamspec.yml: the same setup as swerepo-ci.yml's job (review P11-D13 point 2) --------------------


@pytest.mark.parametrize(
    ("files", "expected", "unexpected"),
    [
        ({"pyproject.toml": POETRY.format(name="web"), "poetry.lock": ""},
         ["          VIRTUAL_ENV: ${{ github.workspace }}/.venv\n",
          f"        run: uvx poetry@{ci.POETRY_PIN} install\n"],
         []),
        ({"requirements.txt": "requests==2.32.0\n", "setup.cfg": "[options]\npython_requires = >=3.12\n"},
         ["      - run: uv pip install -r requirements.txt\n", "      - run: uv pip install pytest==9.2.0\n"], []),
        ({f"{API}/pyproject.toml": UV.format(name="api")},
         ["      - run: uv venv\n", "      - run: uv pip install pytest==9.2.0 pytest-xdist==3.8.0\n"], ["uv sync"]),
    ],
)  # fmt: skip
def test_seamspecs_own_workflow_installs_as_the_ci_job_does(tmp_path: Path, monkeypatch, files, expected, unexpected):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), files)
    plan = make_plan(root, only=["docs", "seamspec"], hosts=[], terminal=True)
    workflow = next(a for a in plan.actions if a.path == ".github/workflows/seamspec.yml")
    assert workflow.verb == "create", workflow.note
    text = workflow.content or ""
    assert all(line in text for line in expected), text
    assert not [word for word in unexpected if word in text] and "steps.setup" not in text
    verify = text.split("verify --all --ci", 1)[0].rsplit("\n      - ", 1)[1]
    assert "VIRTUAL_ENV" not in verify  # SeamSpec 0.1.2 finds .venv/bin/pytest only without it


def test_a_locked_ci_tests_at_1_is_replaced_by_2_where_it_no_longer_fits(tmp_path: Path, monkeypatch):
    """Review P11-D05: ci-tests@1 asks for a root test job running `uv run pytest`. Without a root project, init
    proposes @2 and asks SeamSpec to supersede @1 (the person approves the swap); check says why meanwhile. @1's own
    test is never touched."""
    fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = _monorepo(tmp_path / "repo")
    apply(make_plan(root, only=["ci"], hosts=[], projects=[API, WEB, ETL]), root)
    old = {"id": "inv_0002bbbb", "status": "LOCKED", "title": "CI runs the tests (1)",
           "origin": {"type": "manual", "text": "", "ref": "swerepo:hygiene/ci-tests@1"}}  # fmt: skip
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\ncmd = ["pytest"]\n',
                ".seamspec/invariants/inv_0002bbbb.json": json.dumps(old),
                ".seamspec/tests/test_inv_0002bbbb.py": "def test_x(): pass\n"})  # fmt: skip
    found = make_plan(root, only=["ci", "seamspec"], hosts=[])
    assert found.seamspec_replace["ci-tests"] == (
        "inv_0002bbbb",
        "the locked one asks for a root test job, and this repository has no root project",
    )
    apply(found, root)
    warned = [f for f in run_check(root).findings if f.item == "seamspec.hygiene.ci-tests"]
    assert warned and not warned[0].blocking and "has no root project" in warned[0].message
    current = ssc.HYGIENE["ci-tests"].version  # @2 in Phase 11; @3, its Go and Rust successor, since 0.5
    assert f"init --only seamspec proposes @{current}" in warned[0].message
    assert fake.ran("supersede") == []  # asked only when the person applies SeamSpec's steps
    assert (root / ".seamspec/tests/test_inv_0002bbbb.py").read_text() == "def test_x(): pass\n"


def test_a_poetry_root_outgrows_ci_tests_at_1(tmp_path: Path):
    root = make(tmp_path / "repo", {"pyproject.toml": POETRY.format(name="web"), "poetry.lock": ""})
    assert ssc.outgrown(root, "ci-tests", [], []) == (
        "accepts only `uv run pytest`, and Poetry or pip runs the tests of the root"
    )
    uv = make(tmp_path / "uv", {"pyproject.toml": UV.format(name="app"), "uv.lock": "version = 1\n"})
    assert ssc.outgrown(uv, "ci-tests", [], []) is None


def _labelled(tmp_path: Path, monkeypatch, payload: str | None) -> CliRunner:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    if payload is not None:
        event = tmp_path / "event.json"
        event.write_text(payload)
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    return CliRunner()


def test_the_skip_progress_label_on_the_pull_request_skips_progress_in_ci(tmp_path: Path, monkeypatch):
    """Review P11-D04, P11-D14: `check --ci` on GitHub Actions reads the labels from the event payload and compares
    them with `[pr] skip_progress_label`, at run time; nothing from a label reaches a shell."""
    root = _branch_with(tmp_path, {"pyproject.toml": UV.format(name="app")})
    state = root / ".swerepo.toml"
    state.write_text(state.read_text().replace("[pr]\n", '[pr]\nskip_progress_label = "no progress"\n', 1))
    commit(root, "Label")
    make(root, {"app.py": "x = 1\n"})
    commit(root, "Change")
    args = ["check", "--path", str(root), "--only", "docs", "--base", "main", "--ci", "--json"]

    def progress(runner: CliRunner) -> dict:
        done = runner.invoke(app, args)
        return next(f for f in json.loads(done.stdout)["findings"] if f["item"] == "pr.progress")

    labels = json.dumps({"pull_request": {"labels": [{"name": "docs"}, {"name": "no progress"}]}})
    found = progress(_labelled(tmp_path, monkeypatch, labels))
    assert found["status"] == "ok" and "progress skipped by the label no progress" in found["message"]
    other = json.dumps({"pull_request": {"labels": [{"name": "no-progress"}]}})
    assert progress(_labelled(tmp_path, monkeypatch, other))["status"] == "missing"
    for broken in ("{not json", '["a list"]', '{"pull_request": {"labels": "no progress"}}', "\udcff"):
        runner = _labelled(tmp_path, monkeypatch, None)
        event = tmp_path / "event.json"
        event.write_bytes(broken.encode("utf-8", "surrogateescape"))
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
        done = runner.invoke(app, args[:-1])  # as text, annotations and all
        assert "missing" in done.stdout.lower() and str(tmp_path) not in done.stdout and "event.json" not in done.stdout
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "gone.json"))
    assert progress(CliRunner())["status"] == "missing"
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    (tmp_path / "event.json").write_text(labels)
    assert progress(CliRunner())["status"] == "missing"  # off GitHub Actions, never read
