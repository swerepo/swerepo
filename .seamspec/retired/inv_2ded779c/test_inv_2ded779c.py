"""Rule: CI installs and tests each kind of Python project with uv as the only installer (ADR-20261207-7a95, change B;
SWEREPO-SPEC §6.2): uv projects with `uv sync --locked` and `uv run pytest`; Poetry projects with a pinned
`uvx poetry@<version>` in the project's own `.venv` (an absolute `VIRTUAL_ENV`); pip projects with `uv venv` and
`uv pip install -r`, tested as `uv run --no-project python -m pytest`, with pytest added at a pinned version when the
requirements don't list it. No job installs Poetry or pip packages any other way. Read from the text."""

import re
import subprocess
from pathlib import Path

import pytest

from swerepo.init import apply, make_plan

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
WORKFLOW = ".github/workflows/swerepo-ci.yml"
POETRY = '[tool.poetry]\nname = "x"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.12"\n'
UV = '[project]\nname = "x"\nrequires-python = ">=3.12"\n'
PIN = r"[0-9][0-9A-Za-z.+!-]*"
OTHER_INSTALLERS = re.compile(r"^(?:sudo\s+)?(?:pip3?|pipx|python3? -m pip|poetry|brew|apt(?:-get)?)\s+install\b")


def _other_installs(text: str) -> list[str]:
    """Each shell command in the workflow (a `run:` line's, split at `&&`, `;` and `|`) that installs packages with
    something other than uv."""
    found = []
    for line in text.splitlines():
        command = re.sub(r"^\s*(?:- )?(?:run:\s*)?", "", line)
        found += [part.strip() for part in re.split(r"&&|;|\|", command) if OTHER_INSTALLERS.match(part.strip())]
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


def _workflow(root: Path, files: dict[str, str], **options) -> str:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    apply(make_plan(root, only=["ci"], hosts=[], **options), root)
    return (root / WORKFLOW).read_text()


@pytest.mark.parametrize(
    ("files", "job", "install", "test"),
    [
        ({"pyproject.toml": UV, "uv.lock": "version = 1\n"}, "test", [r"uv sync --locked"], r"uv run pytest"),
        ({"pyproject.toml": POETRY, "poetry.lock": ""}, "test", [r"uv venv", rf"uvx poetry@{PIN} install"],
         rf"uvx poetry@{PIN} run pytest"),
        ({"requirements.txt": "requests==2.32.0\n", "setup.cfg": "[options]\npython_requires = >=3.12\n"}, "test",
         [r"uv venv", r"uv pip install -r requirements\.txt", rf"uv pip install pytest=={PIN}(?: [\w-]+=={PIN})*"],
         r"uv run --no-project python -m pytest"),
        ({"services/web/pyproject.toml": POETRY, "services/web/poetry.lock": ""}, "test-services-web",
         [r"uv venv", rf"uvx poetry@{PIN} install"], rf"uvx poetry@{PIN} run pytest"),
    ],
)  # fmt: skip
def test_each_manager_installs_and_tests_with_uv_only(tmp_path: Path, files, job, install, test):
    options = {"projects": ["services/web"]} if job != "test" else {}
    text = _workflow(tmp_path, files, **options)
    block = _block(text, job)
    runs = [m.group(1).strip() for m in re.finditer(r"^\s+(?:- )?run: (.+)$", block, re.MULTILINE)]
    for expected in install:
        assert any(re.fullmatch(expected, run) for run in runs), (expected, runs)
    assert any(re.fullmatch(test, run) for run in runs), (test, runs)
    if "poetry" in test:  # the project's own .venv, as an absolute path
        assert re.search(r"VIRTUAL_ENV: \$\{\{ github\.workspace \}\}/(?:services/web/)?\.venv\s*$", block, re.M)
    assert _other_installs(text) == []


def test_another_installer_is_seen():
    assert _other_installs("      - run: uv venv && pip install poetry\n          pipx install x\n") == [
        "pip install poetry",
        "pipx install x",
    ]
    assert _other_installs("      - run: uv pip install -r requirements.txt\n") == []
