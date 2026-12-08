"""Rule: CI installs and tests each kind of Python project with uv as the only installer (ADR-20261207-7a95, change B;
SWEREPO-SPEC §6.2), wherever the project sits: at the root, or listed below it with or without a root project. uv
projects with `uv sync --locked` and `uv run pytest`; Poetry projects with a pinned `uvx poetry@<version>` in the
project's own `.venv` (an absolute `VIRTUAL_ENV`); pip projects with `uv venv` and `uv pip install -r`, tested as
`uv run --no-project python -m pytest`, with pytest added at a pinned version when the requirements don't list it. No
command in any workflow `init` writes (type check, governance and the locked rules' job included) installs packages
any other way. Read from the text."""

import re
import subprocess
from pathlib import Path

import pytest

from swerepo.init import apply, make_plan

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
WORKFLOW = ".github/workflows/swerepo-ci.yml"
POETRY = '[tool.poetry]\nname = "x"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.12"\n'
UV = '[project]\nname = "x"\nrequires-python = ">=3.12"\n'
PIP = {"requirements.txt": "requests==2.32.0\n", "setup.cfg": "[options]\npython_requires = >=3.12\n"}
PIN = r"[0-9][0-9A-Za-z.+!-]*"
# pip in any spelling (pip, pip3, pip3.12, python3.12 -m pip, options before `install`), pipx, poetry, brew, apt
OTHER_INSTALLERS = re.compile(
    r"^(?:sudo\s+)?(?:pip[0-9.]*|pipx|python[0-9.]*\s+-m\s+pip|poetry|brew|apt(?:-get)?)(?:\s+-\S+)*\s+install\b"
)
UV_JOB = ([r"uv sync --locked(?: --directory \S+)?"], r"uv run(?: --directory \S+)? pytest")
POETRY_JOB = ([r"uv venv", rf"uvx poetry@{PIN} install"], rf"uvx poetry@{PIN} run pytest")
PIP_JOB = (
    [r"uv venv", r"uv pip install -r requirements\.txt", rf"uv pip install pytest=={PIN}(?: [\w-]+=={PIN})*"],
    r"uv run --no-project python -m pytest",
)


def _other_installs(text: str) -> list[str]:
    """Each shell command in the workflow (a `run:` line's, or a line of a `run: |` script, split at `&&`, `||`, `;`
    and `|`) that installs packages with something other than uv."""
    found = []
    for line in text.splitlines():
        command = re.sub(r"^\s*(?:- )?(?:run:\s*)?", "", line)
        found += [part.strip() for part in re.split(r"&&|\|\||;|\|", command) if OTHER_INSTALLERS.match(part.strip())]
    return found


def _block(text: str, name: str) -> str:
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(r"^  [A-Za-z_][\w-]*:\s*$", line):
            inside = line.strip() == f"{name}:"
            continue
        if inside:
            lines.append(line)
    return "\n".join(lines)


def _write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content)


def _workflow(root: Path, files: dict[str, str], **options) -> str:
    _write(root, files)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    apply(make_plan(root, only=["ci"], hosts=[], **options), root)
    return (root / WORKFLOW).read_text()


def _job_holds(text: str, job: str, install: list[str], test: str, venv: str | None = None) -> None:
    block = _block(text, job)
    assert block, f"no {job} job"
    runs = [m.group(1).strip() for m in re.finditer(r"^\s+(?:- )?run: (.+)$", block, re.MULTILINE)]
    for expected in install:
        assert any(re.fullmatch(expected, run) for run in runs), (job, expected, runs)
    assert any(re.fullmatch(test, run) for run in runs), (job, test, runs)
    if venv is not None:  # Poetry's: the project's own .venv, as an absolute path
        line = rf"VIRTUAL_ENV: \$\{{\{{ github\.workspace \}}\}}/{re.escape(venv)}\.venv\s*$"
        assert re.search(line, block, re.MULTILINE), (job, block)


def _in(folder: str, files: dict[str, str]) -> dict[str, str]:
    return {f"{folder}/{name}": text for name, text in files.items()}


@pytest.mark.parametrize(
    ("files", "job", "expected", "venv"),
    [
        ({"pyproject.toml": UV, "uv.lock": "version = 1\n"}, "test", UV_JOB, None),
        ({"pyproject.toml": POETRY, "poetry.lock": ""}, "test", POETRY_JOB, ""),
        (PIP, "test", PIP_JOB, None),
    ],
)  # fmt: skip
def test_a_root_project_installs_and_tests_with_uv_only(tmp_path: Path, files, job, expected, venv):
    text = _workflow(tmp_path, files)
    _job_holds(text, job, *expected, venv=venv)
    assert _other_installs(text) == []


def test_listed_projects_of_each_kind_install_and_test_with_uv_only(tmp_path: Path):
    """With a root project and without one: each listed uv, Poetry and pip project's own test job."""
    listed = {
        **_in("services/api", {"pyproject.toml": UV, "uv.lock": "version = 1\n"}),
        **_in("services/web", {"pyproject.toml": POETRY, "poetry.lock": ""}),
        **_in("tools/etl", PIP),
    }
    projects = ["services/api", "services/web", "tools/etl"]
    for root, files in (
        (tmp_path / "rooted", {"pyproject.toml": UV, "uv.lock": "version = 1\n", **listed}),
        (tmp_path / "rootless", listed),
    ):
        text = _workflow(root, files, projects=projects)
        _job_holds(text, "test-services-api", *UV_JOB)
        _job_holds(text, "test-services-web", *POETRY_JOB, venv="services/web/")
        _job_holds(text, "test-tools-etl", *PIP_JOB)
        assert _other_installs(text) == [], root.name


@pytest.mark.parametrize("checker", ["ty", "pyright", "mypy"])
def test_every_job_of_every_shape_installs_with_uv_only(tmp_path: Path, checker: str):
    """The type check on Poetry and pip projects (which add the checker), the governance job, and the locked rules'
    job of a repository without a root project, installing a Poetry service into its root .venv."""
    root = tmp_path / "repo"
    files = {
        **_in("services/web", {"pyproject.toml": POETRY, "poetry.lock": ""}),
        **_in("tools/etl", PIP),
        **_in("services/api", {"pyproject.toml": UV, "uv.lock": "version = 1\n"}),
    }
    text = _workflow(root, files, projects=["services/web", "tools/etl", "services/api"], typecheck=checker,
                     with_governance=True)  # fmt: skip
    for job in ("typecheck-services-web", "typecheck-tools-etl", "governance", "seamspec"):
        assert _block(text, job), f"no {job} job"
    assert _other_installs(text) == []
    state = root / ".swerepo.toml"
    state.write_text(state.read_text() + '\n[seamspec]\nproject = "services/web"\n')
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    text = (root / WORKFLOW).read_text()
    assert re.search(rf"uvx poetry@{PIN} (?:-C services/web )?install", _block(text, "seamspec"))
    assert _other_installs(text) == []


def test_another_installer_is_seen():
    script = (
        "      - run: uv venv && pip install poetry\n          pipx install x\n"
        "          python3.12 -m pip install y || pip3.12 --quiet install z\n          sudo apt-get install jq\n"
        "          poetry install\n"
    )
    assert _other_installs(script) == [
        "pip install poetry",
        "pipx install x",
        "python3.12 -m pip install y",
        "pip3.12 --quiet install z",
        "sudo apt-get install jq",
        "poetry install",
    ]
    uv_only = "      - run: uv pip install -r requirements.txt\n          uvx poetry@2.5.2 install\n"
    assert _other_installs(uv_only) == []
