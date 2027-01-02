"""The `ci` component's renders (spec §6.2, §6.3, §11; ADR-20261122-4a06).

What `.github/workflows/swerepo-ci.yml` and SWERepo's settings block in `pyproject.toml` hold, and the values
they are rendered with. Templates hold no logic: the workflow template `ci/workflow@N` has placeholders for the
parts that vary, and its optional parts are templates at the same version number (`ci/lint@N`,
`ci/job-governance@N`, …), so one version names the whole render. This module reads files and runs read-only
git and `seamspec --version` commands; it writes nothing.
"""

from __future__ import annotations

import configparser
import fnmatch
import functools
import json
import re
import subprocess
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

import swerepo
from swerepo import node
from swerepo.blocks import replace_block_content
from swerepo.detect import KNOWN_PYTHONS, Detection, ProjectRoot, cargo_workspace
from swerepo.fingerprint import HASH, BlockError, find_block
from swerepo.globs import Glob
from swerepo.render import Template, TemplateError, TemplateStore

WORKFLOW = "ci/workflow"
PYPROJECT = "ci/pyproject"
LINT_MODES = ("ruff", "kept", "gradual")
DEFAULT_PYTHONS = ("3.11", "3.12", "3.13", "3.14")  # a new project's `requires-python = ">=3.11"` (spec §6.2)
SEAMSPEC_PIN = "0.1.3"  # the SeamSpec CI pins when none is installed or recorded
SWEREPO_FROM_GITHUB = "uvx --from git+https://github.com/swerepo/swerepo@main swerepo"
SWEREPO_OWN_CHECKOUT = "uv run --locked swerepo"
# The jobs `ci-ok` waits for, before the optional ones (governance, then one lint and one test job per project).
BASE_JOBS = ("lint", "test", "test-macos", "workflow-audit", "seamspec", "dependency-review")
SHARED_JOBS = ("workflow-audit", "seamspec", "dependency-review")  # every workflow@5 has these
# names a project's jobs may never take
FIXED_JOBS = frozenset({*BASE_JOBS, "typecheck", "governance", "copilot-review", "charts", "ci-ok"})
# Kept linters in CI, each told to skip locked SeamSpec tests on its command line (spec §6.3).
KEPT_LINT = {
    "black": "black --check --extend-exclude '\\.seamspec' .",
    "isort": "isort --check-only --extend-skip .seamspec .",
    "flake8": "flake8 --extend-exclude .seamspec",
    "pylint": "pylint --recursive=y --ignore=.seamspec .",
}
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")  # branch and folder names written into YAML unquoted
SAFE_NAME = _SAFE_NAME  # for `branches`, which checks GitHub's default branch the same way (review P8-S08)
_VERSION_OUTPUT = re.compile(r"\b(\d+\.\d+(?:\.\d+)?(?:[a-z]+\d+)?)\b")


def released(version: str | None = None) -> bool:
    """Whether this SWERepo (or `version`) is one PyPI can have: not a `.dev` build and not a local version."""
    try:
        parsed = Version(version or swerepo.__version__)
    except InvalidVersion:
        return False
    return not parsed.is_devrelease and parsed.local is None


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def workspace_members(root: Path, folders: list[str]) -> list[str]:
    """The folders that are members of the root's uv workspace (`[tool.uv.workspace] members`, less `exclude`): they
    share the root's `uv.lock` and `.venv`. `uv init` inside a folder below a root project adds it there unasked (the
    trials after PR #41, finding 6). Matched as `workspace_root` matches them, so init, check and CI's lock-file
    detection agree (Copilot on PR #42)."""
    return [folder for folder in folders if workspace_root(root, root / folder) == root]


def workspace_note(folder: str) -> str:
    """What being a workspace member means, said by init and check alike."""
    return (
        f"{folder}/ is a member of the root's uv workspace ([tool.uv.workspace] in pyproject.toml): it shares the "
        "root's uv.lock and .venv, so the root's lock must be current (uv lock) for CI's uv sync --locked"
    )


def own_repository(root: Path) -> bool:
    """Whether this is SWERepo's own repository, which checks itself with its own checkout (spec §15)."""
    project = _read_toml(root / "pyproject.toml").get("project")
    name = project.get("name") if isinstance(project, dict) else None
    return name == "swerepo" and (root / "swerepo" / "__init__.py").is_file()


def swerepo_command(root: Path, *, with_governance: bool) -> tuple[str, str]:
    """The command CI runs SWERepo with, or "" when there is none, and a note for the plan (spec §15)."""
    if own_repository(root):
        return SWEREPO_OWN_CHECKOUT, ""
    if released():
        return f"uvx swerepo=={swerepo.__version__}", ""
    if with_governance:
        return SWEREPO_FROM_GITHUB, "installs SWERepo from its GitHub repository's main branch: pin a release later"
    return "", f"needs a released SWERepo (this is {swerepo.__version__}); --with-governance installs it from GitHub"


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False, timeout=60
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def new_branch(root: Path) -> str:
    """The branch a new repository starts on: the person's own `init.defaultBranch`, else `main`. Without one, git's
    answer depends on who built it (`master` on Linux, `main` in Apple's), so `git_init` names it."""
    name = _git(root, "config", "--get", "init.defaultBranch") or ""
    return name if _SAFE_NAME.fullmatch(name) else "main"


def default_branch(root: Path) -> str:
    """The branch pushes are checked on: the remote's default branch, else `main` or `master` if that is the
    branch checked out, else the first of `main` and `master` the clone has (on `swerepo-setup` or a feature branch
    cut from `master`, review P8-S08), else `main`; before `git init`, the one it will start. Only plain names are
    written into the workflow."""
    if _git(root, "rev-parse", "--git-dir") is None:
        return new_branch(root)
    remote = _git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD") or ""
    if remote.startswith("origin/"):
        name = remote.removeprefix("origin/")
    else:
        current = _git(root, "branch", "--show-current") or ""
        if current in ("main", "master"):
            name = current
        else:
            found = [n for n in ("main", "master") for ref in (f"refs/heads/{n}", f"refs/remotes/origin/{n}")
                     if _git(root, "rev-parse", "--verify", "--quiet", ref) is not None]  # fmt: skip
            name = found[0] if found else "main"
    return name if _SAFE_NAME.fullmatch(name) else "main"


INSTALLS = ("uv sync", "uv sync --locked")
# The package managers CI installs a project with (ADR-20261207-7a95, change B): uv for uv projects, Poetry run through
# uvx at a pinned version, and pip projects through `uv venv` and `uv pip`. uv stays the one installer on the runner.
MANAGERS = ("uv", "poetry", "pip")
POETRY_PIN = "2.5.2"
# Versions CI installs a tool at when the project doesn't (pip projects, type checkers; review P11-D11)
TOOL_PINS = {
    "ruff": "0.17.6", "pytest": "9.2.0", "pytest-xdist": "3.8.0", "mypy": "2.4.1", "pyright": "1.1.414", "ty": "1.3.0",
}  # fmt: skip
TYPECHECKERS = ("ty", "pyright", "mypy")
# The `charts` job's tools: each version SWERepo has pinned, with its Linux download's SHA-256 by processor, the newest
# last (ADR-20261223-8c26, change D.5). A released version stays here: its workflow is rebuilt from it.
CHART_TOOLS = {
    "helm": {
        "3.22.2": {"amd64": "ceb5ab7ba9f8e973a79c23fe68b5932dbf4f943cb2de0679aaf54e68794a9ffd",
                   "arm64": "1206981b10ab2ec836a94c9b9041712baf465d58bf89841d57366d4e04c80e7d"},
        "4.3.3": {"amd64": "6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656",
                  "arm64": "4df87b2eb63600185b960efb3eb16524e4cc50a0165555943639fae4ca462637"},
    },
    "kubeconform": {
        "0.8.0": {"amd64": "9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883",
                  "arm64": "1f53fc8e81258197a35e8603054162a5af1de8c5af13746c71ab680d9534ed87"},
    },
    "kube-linter": {
        "0.8.3": {"amd64": "1a6d8419b11971372971fdbc22682b684ebfb7cf1c39591662d1b6ca736c41df",
                  "arm64": "802e1b09eabd08f6f0a060a6b8ab2bf7bc7e6bf4f673bb2692303704c84b3e22"},
    },
}  # fmt: skip
HELM_MAJORS = ("4", "3")  # `--helm`: the major version that deploys; 4 unless someone says
# A pip project's requirement files CI installs: the runtime one, then the first development one found (P11-D03)
RUNTIME_REQUIREMENTS = "requirements.txt"
DEV_REQUIREMENTS = ("requirements-dev.txt", "dev-requirements.txt", "requirements-test.txt", "requirements/dev.txt")


def workspace_root(root: Path, base: Path) -> Path | None:
    """The uv workspace above `base` (up to the repository root) that has it as a member, if any: `uv sync` in a
    member uses the workspace's lock file, while a project outside every workspace has its own (review P4-F01)."""
    for folder in base.parents:
        if folder != root and root not in folder.parents:
            break
        uv = _tool(_read_toml(folder / "pyproject.toml"), "uv")
        workspace = uv.get("workspace") if isinstance(uv, dict) else None
        if not isinstance(workspace, dict):
            continue
        # matched as text, never through Path.glob, which raises on ".", "" or "/x" (review P4-F10)
        member = base.relative_to(folder).as_posix()
        members, excluded = (
            [g for g in workspace.get(key, []) if isinstance(g, str) and not g.startswith("/")]
            for key in ("members", "exclude")
        )
        inside = any(Glob(g).matches(member) for g in members)
        return folder if inside and not any(Glob(g).matches(member) for g in excluded) else None
    return None


def _uv_locked(root: Path, base: Path, folder: str) -> bool:
    workspace = workspace_root(root, base) if folder != "." else None
    return (base / "uv.lock").is_file() or (workspace is not None and (workspace / "uv.lock").is_file())


def manager(root: Path, folder: str = ".") -> str | None:
    """The package manager the project in `folder` uses, or None when CI can't install it (change B): `uv` with a
    `uv.lock` (its own or its workspace's), `poetry` with a `poetry.lock` or a `[tool.poetry]` table, `uv` with a
    `[project]` table and no other lock, `pip` with a `requirements.txt` or a `setup.py` and no other project."""
    base = root / folder
    data = _read_toml(base / "pyproject.toml")
    if _uv_locked(root, base, folder):
        return "uv" if isinstance(data.get("project"), dict) or (base / "pyproject.toml").is_file() else None
    if (base / "poetry.lock").is_file() or isinstance(_tool(data, "poetry"), dict):
        return "poetry"
    if isinstance(data.get("project"), dict):
        return "uv"
    if (base / RUNTIME_REQUIREMENTS).is_file() or (base / "setup.py").is_file():
        return "pip"
    return None


def requirement_files(root: Path, folder: str = ".") -> list[str]:
    """The requirement files CI installs for a pip project: `requirements.txt`, then the first development one."""
    base = root / folder
    found = [RUNTIME_REQUIREMENTS] if (base / RUNTIME_REQUIREMENTS).is_file() else []
    dev = next((name for name in DEV_REQUIREMENTS if (base / name).is_file()), None)
    return [*found, *([dev] if dev else [])]


def buildable(root: Path, folder: str = ".") -> bool:
    """Whether `uv pip install -e .` can install a pip project itself: a `setup.py`, or a `pyproject.toml` that
    names a build system (review P11-D03 point 3)."""
    base = root / folder
    return (base / "setup.py").is_file() or isinstance(_read_toml(base / "pyproject.toml").get("build-system"), dict)


def install_command(root: Path, folder: str = ".", *, poetry: str = POETRY_PIN) -> tuple[str | None, str]:
    """How CI installs the project in `folder` (one line, its steps joined by ` && `), or None and the reason it can't
    (ADR-20261122-4a06 point 6; ADR-20261207-7a95, change B)."""
    base = root / folder
    where = "" if folder == "." else f"{folder}/"
    found = manager(root, folder)
    if found == "uv":
        if not isinstance(_read_toml(base / "pyproject.toml").get("project"), dict):
            return None, f"{where}pyproject.toml has no [project] table: uv can't install it"
        return ("uv sync --locked" if _uv_locked(root, base, folder) else "uv sync"), ""
    if found == "poetry":
        return f"uv venv && uvx poetry@{poetry} install", ""
    if found == "pip":
        steps = ["uv venv"]
        files = requirement_files(root, folder)
        if files:
            steps.append("uv pip install " + " ".join(f"-r {name}" for name in files))
        if buildable(root, folder):
            steps.append("uv pip install -e .")
        if len(steps) > 1:
            return " && ".join(steps), ""
        return None, f"{where}setup.py can't be read: CI can't install it"  # pragma: no cover - setup.py is buildable
    if (base / "pyproject.toml").is_file():
        return None, f"{where}pyproject.toml has no [project] table: uv can't install it"
    return None, f"no {where}pyproject.toml, poetry.lock or requirements.txt: CI can't install the project"


def with_tools(install: str, tools: list[str], pins: dict[str, str] | None = None) -> str:
    """A pip project's install line with `tools` added at pinned versions, for those its requirements don't list."""
    if not tools:
        return install
    pins = {**TOOL_PINS, **(pins or {})}
    return f"{install} && uv pip install " + " ".join(f"{name}=={pins[name]}" for name in tools)


_POETRY_INSTALL = re.compile(r"^uvx poetry@(?P<pin>[^ ]+) install$")
REQUIREMENT_FILES = frozenset({RUNTIME_REQUIREMENTS, *DEV_REQUIREMENTS})


def valid_install(command: object) -> bool:
    """An install line standard 1 writes, nothing else (review P4-F03): a recorded one is rendered into the
    workflow as it is, so it must be one of these forms, with plain pins and known file names."""
    if command in INSTALLS:
        return True
    if not isinstance(command, str):
        return False
    parts = command.split(" && ")
    if parts[0] != "uv venv" or len(parts) < 2:
        return False
    rest = parts[1:]
    if len(rest) == 1 and (poetry := _POETRY_INSTALL.fullmatch(rest[0])):
        return valid_pin(poetry["pin"])
    installs = False
    if rest and rest[0].startswith("uv pip install -r "):
        words = rest[0].removeprefix("uv pip install ").split(" ")
        if len(words) % 2 or any(w != "-r" for w in words[::2]) or any(f not in REQUIREMENT_FILES for f in words[1::2]):
            return False
        rest, installs = rest[1:], True
    if rest and rest[0] == "uv pip install -e .":
        rest, installs = rest[1:], True
    if installs and rest and rest[0].startswith("uv pip install "):
        for spec in rest[0].removeprefix("uv pip install ").split(" "):
            name, _, version = spec.partition("==")
            if name not in TOOL_PINS or not valid_pin(version):
                return False
        rest = rest[1:]
    return installs and not rest


def manager_of(install: str) -> str:
    """The package manager an install line uses."""
    if install in INSTALLS:
        return "uv"
    return "poetry" if " && uvx poetry@" in install else "pip"


def typecheck_missing_locally(project: Project, checker: str) -> bool:
    """Whether a project's local type check lacks the checker CI adds (review P11-D11 point 2, P11-F05): mypy reads
    the project's own environment wherever it runs; under Poetry or pip, `Type check:` runs any checker from the
    project's environment, which doesn't have it. (uv's runs add it with `uv run --with`.)"""
    return project.typecheck_add and (checker == "mypy" or manager_of(project.install) != "uv")


def run_prefix(install: str) -> str:
    """How a project's tools run, by its install line: `uv run`, `uvx poetry@<pin> run`, or `uv run --no-project`."""
    kind = manager_of(install)
    if kind == "poetry":
        return install.split(" && ", 1)[1].removesuffix(" install") + " run"
    return "uv run" if kind == "uv" else "uv run --no-project"


def pytest_command(install: str) -> str:
    """The test command: through `python -m` for a pip project, so its own code imports (review P11-D03 point 3)."""
    return f"{run_prefix(install)} {'python -m pytest' if manager_of(install) == 'pip' else 'pytest'}"


_PIN = re.compile(r"^[0-9][0-9A-Za-z.+!-]*$")


def valid_pin(version: object) -> bool:
    """A version written into a workflow command: a plain PEP 440 version, nothing else (review P4-F03)."""
    if not isinstance(version, str) or not _PIN.fullmatch(version):
        return False
    try:
        Version(version)
    except InvalidVersion:
        return False
    return True


def valid_swerepo_command(command: object) -> bool:
    """One of the commands standard 1 writes for running SWERepo in CI (review P4-F03)."""
    if command in ("", SWEREPO_OWN_CHECKOUT, SWEREPO_FROM_GITHUB):
        return True
    if not isinstance(command, str) or not command.startswith("uvx swerepo=="):
        return False
    version = command.removeprefix("uvx swerepo==")
    return valid_pin(version) and released(version)


def python_versions(detection: Detection) -> tuple[list[str], str]:
    """The test matrix and a note: from `requires-python` (or classifiers), or 3.11 to 3.14 when none is declared."""
    found = list(detection.python.versions)
    if found:
        return found, ""
    if detection.python.source:
        known = f"{KNOWN_PYTHONS[0]}–{KNOWN_PYTHONS[-1]}"
        return [], f"{detection.python.source} allows none of the Python versions standard 1 knows ({known})"
    return list(DEFAULT_PYTHONS), "no requires-python declared: tests run on 3.11–3.14; declare it in pyproject.toml"


def matrix(versions: list[str]) -> str:
    return "[" + ", ".join(f'"{v}"' for v in versions) + "]"


def seamspec_pin(recorded: str | None) -> str:
    """The SeamSpec version CI pins: the recorded one, else the installed one, else `SEAMSPEC_PIN`. Only a plain
    version is written into the workflow."""
    if valid_pin(recorded):
        return str(recorded)
    from swerepo import seamspec_component  # the one place SWERepo finds SeamSpec (Phase 7 review of the rules)

    command = seamspec_component.command()
    if command:
        try:
            done = subprocess.run([command, "--version"], capture_output=True, text=True, check=False, timeout=60)
            match = _VERSION_OUTPUT.search(done.stdout) if done.returncode == 0 else None
            if match and valid_pin(match[1]):
                return match[1]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return SEAMSPEC_PIN


# --- what the project already configures -----------------------------------------------------------------


def without_block(text: str) -> str:
    """A TOML text without SWERepo's block content, to see what the person configured themselves."""
    try:
        if find_block(text, style=HASH) is None:
            return text
        return replace_block_content(text, "", style=HASH, marker="swerepo")
    except BlockError:
        return text


def _own_pyproject(base: Path) -> dict[str, Any]:
    try:
        text = (base / "pyproject.toml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        return tomllib.loads(without_block(text))
    except tomllib.TOMLDecodeError:
        return {}


def _whole_pyproject(base: Path) -> dict[str, Any]:
    """The whole pyproject.toml, SWERepo's block included: a tool's append can land inside it, and SWERepo never
    writes `[project]` or `[dependency-groups]`. Without the block when the whole file doesn't parse (P8-A04)."""
    try:
        text = (base / "pyproject.toml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return _own_pyproject(base)


# What SWERepo's pyproject.toml block holds: the tables under these roots, and nothing else (spec §6.3)
OWNED_TABLES = ("tool.ruff", "tool.pytest")


def foreign_tables(content: str) -> list[str] | None:
    """Tables inside SWERepo's pyproject.toml block that aren't SWERepo's (outside `tool.ruff` and `tool.pytest`):
    another tool's append, such as uv's `[dependency-groups]`. None when the block isn't valid TOML (P8-A04)."""
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError:
        return None
    found = []
    for key, value in data.items():
        if key != "tool" or not isinstance(value, dict):
            found.append(key)
            continue
        found += [f"tool.{name}" for name in value if f"tool.{name}" not in OWNED_TABLES]
    return found


def foreign_note(content: str) -> str:
    """What to do about a pyproject.toml block holding what isn't SWERepo's, or "" when it holds only its own."""
    tables = foreign_tables(content)
    if tables is None:
        return "SWERepo's block isn't valid TOML: fix it"
    if not tables:
        return ""
    return f"[{'], ['.join(tables)}] inside SWERepo's block: move it above # swerepo:begin"


def _tool(data: dict[str, Any], name: str) -> Any:
    tool = data.get("tool")
    return tool.get(name) if isinstance(tool, dict) else None


def ruff_configured(root: Path, folder: str = ".", *, inherit: bool = True) -> bool:
    """Whether ruff has a configuration of the person's for `folder`: a ruff.toml, or `[tool.ruff]` outside
    SWERepo's block, in the folder or, with `inherit` (ruff looks upwards), the repository root."""
    for base in dict.fromkeys([root / folder, *([root] if inherit else [])]):
        if (base / "ruff.toml").is_file() or (base / ".ruff.toml").is_file():
            return True
        if isinstance(_tool(_own_pyproject(base), "ruff"), dict):
            return True
    return False


# --- keeping ruff off SeamSpec's locked tests (review P8-R, change 3) -------------------------------------------

SEAMSPEC_EXCLUDES = frozenset({".seamspec", ".seamspec/*", ".seamspec/**", "**/.seamspec", "**/.seamspec/**"})
# the order ruff takes them in: `.ruff.toml` over `ruff.toml` over `pyproject.toml` (Copilot on PR #27)
RUFF_FILES = (".ruff.toml", "ruff.toml", "pyproject.toml")
SEAMSPEC_ENTRY = '".seamspec"'
EXCLUDE_LINE = 'extend-exclude = [".seamspec"]  # swerepo: locked SeamSpec tests are never linted or reformatted'
_HEADER = re.compile(r"^\s*\[")
_RUFF_HEADER = re.compile(r"^\[tool\.ruff\][ \t]*(#[^\r\n]*)?\r?\n$")
_KEY = re.compile(r"^[ \t]*extend-exclude[ \t]*=")
_QUOTED_KEY = re.compile(r"""^[ \t]*["']extend-exclude["'][ \t]*=""")
_ONE_LINE = re.compile(r"^([ \t]*extend-exclude[ \t]*=[ \t]*\[)([^\[\]#]*)(\][ \t]*(#[^\r\n]*)?\r?\n?)$")
_OPENING = re.compile(r"^[ \t]*extend-exclude[ \t]*=[ \t]*\[[ \t]*(#[^\r\n]*)?\r?\n$")


def _normal_exclude(entry: str) -> str:
    entry = entry.strip()
    while entry.startswith("./"):
        entry = entry[2:]
    return entry.rstrip("/")


def _ruff_table(data: dict[str, Any], source: str) -> Any:
    if source != "pyproject.toml":
        return data
    tool = data.get("tool")
    return tool.get("ruff") if isinstance(tool, dict) else None


def ruff_seamspec(read: Any) -> tuple[str, str | None]:
    """Whether ruff skips `.seamspec`, from the first of ruff's files that configures it, `read(path)` giving its
    text or None: ("excluded", file), ("missing", file), or ("unknown", None) when no file configures ruff. One
    function for `init` and `check`, so they never disagree (review P8-R03)."""
    for source in RUFF_FILES:
        text = read(source)
        if text is None:
            continue
        try:
            config = _ruff_table(tomllib.loads(text), source)
        except tomllib.TOMLDecodeError:
            continue
        if not isinstance(config, dict):
            continue
        entries = [str(v) for key in ("exclude", "extend-exclude") if isinstance(config.get(key), list)
                   for v in config[key]]  # fmt: skip
        return ("excluded" if any(_normal_exclude(e) in SEAMSPEC_EXCLUDES for e in entries) else "missing"), source
    return "unknown", None


def exclude_seamspec(text: str, source: str) -> str | None:
    """`text` with `".seamspec"` added to ruff's `extend-exclude`, by inserting one line (`EXCLUDE_LINE`, first in
    the table) or one array item, every other byte kept; None when that can't be done that way, and the person adds
    it (review P8-R03). Never edited: a byte-order mark, mixed line endings, a quoted key, an inline table, a
    `[tool.ruff.lint]` with no `[tool.ruff]` header, or an array not written one way this knows. The result must
    parse to exactly the same settings plus that one entry."""
    if text.startswith("\ufeff") or ("\r\n" in text and text.count("\n") != text.count("\r\n")):
        return None
    if "\r" in text.replace("\r\n", ""):  # a bare CR: line endings this doesn't write (review P8-R14)
        return None
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    if source == "pyproject.toml":
        headers = [i for i, line in enumerate(lines) if _RUFF_HEADER.match(line)]
        if len(headers) != 1:
            return None
        start = headers[0] + 1
    else:
        start = 0
    end = next((j for j in range(start, len(lines)) if _HEADER.match(lines[j])), len(lines))
    region = range(start, end)
    if any(_QUOTED_KEY.match(lines[i]) for i in region):
        return None
    keys = [i for i in region if _KEY.match(lines[i])]
    offset = sum(len(line) for line in lines[:start])
    if not keys:
        insert, at = EXCLUDE_LINE + newline, offset
    elif len(keys) == 1:
        k = keys[0]
        before = sum(len(line) for line in lines[:k])
        if one := _ONE_LINE.match(lines[k]):
            inner = one.group(2)
            kept = inner.rstrip()
            item = SEAMSPEC_ENTRY if not kept.strip() else (" " if kept.endswith(",") else ", ") + SEAMSPEC_ENTRY
            if not kept.strip():
                kept = ""
            insert, at = item, before + len(one.group(1)) + len(kept)
        elif _OPENING.match(lines[k]):
            closing = next((j for j in range(k + 1, end) if lines[j].strip().startswith("]")), None)
            if closing is None:
                return None
            items = [j for j in range(k + 1, closing) if lines[j].strip() and not lines[j].strip().startswith("#")]
            if items and not lines[items[-1]].split("#", 1)[0].rstrip().endswith(","):
                return None
            indent = re.match(r"[ \t]*", lines[items[-1]]).group(0) if items else "    "  # type: ignore[union-attr]
            insert, at = f"{indent}{SEAMSPEC_ENTRY},{newline}", sum(len(line) for line in lines[:closing])
        else:
            return None
    else:
        return None
    result = text[:at] + insert + text[at:]
    try:
        before_data, after_data = tomllib.loads(text), tomllib.loads(result)
    except tomllib.TOMLDecodeError:
        return None
    wanted = _ruff_table(before_data, source)
    if not isinstance(wanted, dict):
        return None
    existing = wanted.get("extend-exclude", [])
    if not isinstance(existing, list):
        return None
    wanted["extend-exclude"] = [*existing, ".seamspec"]
    return result if after_data == before_data else None


def pytest_configured(root: Path, folder: str = ".") -> bool:
    """Whether the project in `folder` configures pytest itself (outside SWERepo's block), spec §6.3."""
    base = root / folder
    if (base / "pytest.ini").is_file() or (base / ".pytest.ini").is_file():
        return True
    if isinstance(_tool(_own_pyproject(base), "pytest"), dict):
        return True
    for name, section in (("setup.cfg", "tool:pytest"), ("tox.ini", "pytest")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(base / name, encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            continue
        if parser.has_section(section):
            return True
    return False


def line_length(root: Path, folder: str = ".") -> str | None:
    """The line length the project's black or flake8 uses, for ruff's settings when moving to ruff (spec §6.3)."""
    base = root / folder
    black = _tool(_own_pyproject(base), "black")
    if isinstance(black, dict) and isinstance(black.get("line-length"), int):
        return str(black["line-length"])
    for name in (".flake8", "setup.cfg", "tox.ini"):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(base / name, encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            continue
        value = parser.get("flake8", "max-line-length", fallback="").strip()
        if value.isdigit():
            return value
    return None


# Folders pytest never descends into unless configured otherwise (its `norecursedirs` default): SeamSpec's own
# `.seamspec/` tests among them (review P8-G01).
PYTEST_SKIPS = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")


def pytest_testpaths(root: Path, folder: str = ".") -> list[str] | None:
    """The project's `testpaths`, from the pytest configuration pytest itself would read first (`pytest.ini`, then
    `pyproject.toml`, `tox.ini`, `setup.cfg`); None when it sets none."""
    base = root / folder
    for name, section in (("pytest.ini", "pytest"), (".pytest.ini", "pytest")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            if parser.read(base / name, encoding="utf-8"):
                return _paths(parser.get(section, "testpaths", fallback=""))
        except (configparser.Error, UnicodeDecodeError):
            return None
    # the whole file: pytest reads SWERepo's block too, `testpaths` a person added there included (PR #23 review)
    pytest = _tool(_whole_pyproject(base), "pytest")
    if isinstance(pytest, dict) and isinstance(pytest.get("ini_options"), dict):
        found = pytest["ini_options"].get("testpaths")
        if isinstance(found, list):
            return [str(p) for p in found] or None
        return _paths(found) if isinstance(found, str) else None
    for name, section in (("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(base / name, encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            continue
        if parser.has_section(section):
            return _paths(parser.get(section, "testpaths", fallback=""))
    return None


def _paths(text: str) -> list[str] | None:
    return text.split() or None


def has_tests(files: list[str], folder: str = ".", testpaths: list[str] | None = None) -> bool:
    """Whether pytest would find a test in the project in `folder` (ADR-20261125-5f22): a file named `test_*.py` or
    `*_test.py`, outside the folders pytest skips by default, and under `testpaths` when the project sets them
    (review P8-G01). `files`: repository-relative, as detection lists them."""
    prefix = "" if folder == "." else folder.rstrip("/") + "/"
    roots = [p.strip("./").rstrip("/") for p in testpaths or []]
    for path in files:
        if not path.startswith(prefix):
            continue
        relative = path[len(prefix) :]
        *parents, name = relative.split("/")
        if not (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))):
            continue
        if any(fnmatch.fnmatch(part, skip) for part in parents for skip in PYTEST_SKIPS):
            continue
        if roots and not any(r == "" or relative == r or relative.startswith(r + "/") for r in roots):
            continue
        return True
    return False


def project_has_tests(root: Path, files: list[str], folder: str = ".", ignore: list[str] | None = None) -> bool:
    """`has_tests` with the project's own `testpaths`. `ignore`: the folders its pytest leaves out (`--ignore`, the
    listed projects at the root), whose tests aren't its own (review P10-T05)."""
    left = [f for f in files if not any(f.startswith(f"{other}/") for other in ignore or [])]
    return has_tests(left, folder, pytest_testpaths(root, folder))


def _names(entries: Any) -> set[str]:
    names = set()
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, str):
            try:
                names.add(canonicalize_name(Requirement(entry).name))
            except InvalidRequirement:
                continue
    return names


def poetry_dependencies(data: dict[str, Any], *, groups: bool) -> set[str]:
    """A Poetry project's dependencies (normalised names): `[project] dependencies` and `[tool.poetry.dependencies]`
    other than `python` and entries marked `optional = true` (extras); with `groups`, also each group Poetry installs
    by default (`[tool.poetry.group.<name>.dependencies]`, not `optional = true`) and the older `dev-dependencies`."""
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    found = _names(project.get("dependencies"))
    poetry = _tool(data, "poetry") if isinstance(_tool(data, "poetry"), dict) else {}
    tables = [poetry.get("dependencies")]
    if groups:
        tables.append(poetry.get("dev-dependencies"))
        for group in (poetry.get("group") or {}).values() if isinstance(poetry.get("group"), dict) else []:
            if isinstance(group, dict) and group.get("optional") is not True:
                tables.append(group.get("dependencies"))
    for table in tables:
        for name, spec in table.items() if isinstance(table, dict) else []:
            if name.lower() == "python" or (isinstance(spec, dict) and spec.get("optional") is True):
                continue
            found.add(canonicalize_name(str(name)))
    if groups:  # PEP 735 groups: Poetry 2 installs every one by default (checked with Poetry 2.5.2)
        pep735 = data.get("dependency-groups") if isinstance(data.get("dependency-groups"), dict) else {}
        found |= _group_names(pep735, list(pep735))
    return found


def _group_names(groups: dict[str, Any], chosen: list[str]) -> set[str]:
    """The packages in the chosen PEP 735 groups, with `include-group` followed."""
    found: list[Any] = []
    seen: set[str] = set()
    while chosen:
        group = chosen.pop()
        if group in seen:
            continue
        seen.add(group)
        for entry in groups.get(group, []) if isinstance(groups.get(group), list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("include-group"), str):
                chosen.append(entry["include-group"])
            else:
                found.append(entry)
    return _names(found)


def requirement_names(root: Path, folder: str, files: list[str]) -> set[str]:
    """The packages named in requirement files (normalised): comments, `\\` continuations, options (`-r`, `-c`, `-e`,
    `--…`) and local paths left out, and nothing about a line ever repeated (review P11-D03 point 5)."""
    found: set[str] = set()
    for name in files:
        try:
            text = (root / folder / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in requirement_lines(text):
            try:
                found.add(canonicalize_name(Requirement(line).name))
            except InvalidRequirement:
                continue
    return found


def requirement_lines(text: str) -> list[str]:
    """A requirements file's requirement lines: comments and options dropped, continuations joined."""
    joined = re.sub(r"\\\r?\n", " ", text)
    lines = []
    for raw in joined.splitlines():
        line = re.split(r"(^|\s)#", raw, maxsplit=1)[0]
        line = re.split(r"\s--?[a-z]", line, maxsplit=1)[0].strip()  # options after it: --hash=…
        if not line or line.startswith("-") or line.startswith((".", "/", "~")) or "://" in line.split(";")[0]:
            continue
        lines.append(line)
    return lines


def _lock_closure(lock: dict[str, Any], names: set[str]) -> set[str]:
    """`names` and every package they depend on in a uv or Poetry lock file, followed to the end."""
    graph: dict[str, set[str]] = {}
    for package in lock.get("package", []) if isinstance(lock.get("package"), list) else []:
        if not isinstance(package, dict) or not isinstance(package.get("name"), str):
            continue
        deps = package.get("dependencies")
        if isinstance(deps, list):  # uv.lock: [{ name = "x" }, …]
            found = {canonicalize_name(d["name"]) for d in deps
                     if isinstance(d, dict) and isinstance(d.get("name"), str)}  # fmt: skip
        elif isinstance(deps, dict):  # poetry.lock: [package.dependencies] x = "…"
            found = {canonicalize_name(str(name)) for name in deps}
        else:
            found = set()
        graph.setdefault(canonicalize_name(package["name"]), set()).update(found)
    seen, todo = set(names), list(names)
    while todo:
        for dependency in graph.get(todo.pop(), ()):
            if dependency not in seen:
                seen.add(dependency)
                todo.append(dependency)
    return seen


def installed_dependencies(root: Path, folder: str = ".") -> set[str]:
    """The packages CI's install gives the project in `folder` (normalised names), by its manager, with what they
    depend on in its lock file followed (`uv.lock`, its workspace's, or `poetry.lock`; review P11-D10). A pip project:
    its requirement files. Poetry: its dependencies and the groups it installs. uv: see `_uv_dependencies`."""
    kind = manager(root, folder)
    base = root / folder
    if kind == "pip":
        return requirement_names(root, folder, requirement_files(root, folder))
    if kind == "poetry":
        return _lock_closure(_read_toml(base / "poetry.lock"), poetry_dependencies(_whole_pyproject(base), groups=True))
    declared = _uv_dependencies(root, folder)
    workspace = workspace_root(root, base) if folder != "." else None
    lock = base / "uv.lock" if (base / "uv.lock").is_file() else (workspace / "uv.lock" if workspace else None)
    return _lock_closure(_read_toml(lock), declared) if lock is not None else declared


def _uv_dependencies(root: Path, folder: str = ".") -> set[str]:
    """The packages `uv sync` installs for the project in `folder` (normalised names): its dependencies and its
    default dependency groups (`[tool.uv] default-groups`, else `dev`, which also holds uv's older
    `dev-dependencies`), with `include-group` followed. Extras (`[project.optional-dependencies]`) and other
    groups aren't installed by `uv sync`, so they don't count (review: Copilot on PR #8)."""
    data = _whole_pyproject(root / folder)
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    groups = data.get("dependency-groups") if isinstance(data.get("dependency-groups"), dict) else {}
    uv = _tool(data, "uv") if isinstance(_tool(data, "uv"), dict) else {}
    defaults = uv.get("default-groups", ["dev"])
    if defaults == "all":
        chosen = list(groups)
    else:
        chosen = [g for g in defaults if isinstance(g, str)] if isinstance(defaults, list) else []
    found: list[Any] = list(project.get("dependencies", [])) if isinstance(project.get("dependencies"), list) else []
    if "dev" in chosen and isinstance(uv.get("dev-dependencies"), list):
        found += uv["dev-dependencies"]
    seen: set[str] = set()
    while chosen:
        group = chosen.pop()
        if group in seen:
            continue
        seen.add(group)
        for entry in groups.get(group, []) if isinstance(groups.get(group), list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("include-group"), str):
                chosen.append(entry["include-group"])
            else:
                found.append(entry)
    names = set()
    for entry in found:
        if isinstance(entry, str):
            try:
                names.add(canonicalize_name(Requirement(entry).name))
            except InvalidRequirement:
                continue
    return names


def extras_holding(root: Path, folder: str = ".") -> dict[str, str]:
    """The optional extra each package is declared in (`[project.optional-dependencies]`), by normalised name: `uv
    sync` doesn't install extras, so a tool declared only there doesn't count (ADR-20261125-5f22)."""
    project = _whole_pyproject(root / folder).get("project")
    extras = project.get("optional-dependencies") if isinstance(project, dict) else None
    found: dict[str, str] = {}
    for extra, entries in extras.items() if isinstance(extras, dict) else []:
        for entry in entries if isinstance(entries, list) else []:
            try:
                found.setdefault(canonicalize_name(Requirement(entry).name), str(extra))
            except (InvalidRequirement, TypeError):
                continue
    return found


AGENTS_TOOLS = "AGENTS.md's commands won't run yet: "  # before the tools note, for the agents' commands


def tools_needed(lint: str, linters: list[str]) -> list[str]:
    """The tools a project's CI jobs run through `uv run`: pytest, then ruff (full or gradual) or the kept linters."""
    return ["pytest", *(["ruff"] if lint in ("ruff", "gradual") else [n for n in sorted(linters) if n in KEPT_LINT])]


def missing_tools(root: Path, folder: str, needed: list[str]) -> list[str]:
    """Of `needed`, the tools `uv sync` won't install for the project in `folder`, in order."""
    installed = installed_dependencies(root, folder)
    return [name for name in needed if name not in installed]


# A dependency group's or an extra's name as Python packaging allows it (PEP 685, PEP 735): anything else from the
# project, an address in a quoted TOML key included, is never repeated in output (PR #25 review)
_GROUP_NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")


def install_group(root: Path, folder: str = ".") -> str | None:
    """The dependency group `uv sync` installs that new tools should go to: `dev` when uv installs it (its default,
    `default-groups = "all"`, or `dev` listed), else the first listed group with a valid name; None when the
    groups uv installs hold no valid name, `default-groups = []` included (PR #25 review)."""
    uv = _tool(_whole_pyproject(root / folder), "uv")
    defaults = uv.get("default-groups", ["dev"]) if isinstance(uv, dict) else ["dev"]
    if defaults == "all":
        return "dev"
    names = [g for g in defaults if isinstance(g, str) and _GROUP_NAME.match(g)] if isinstance(defaults, list) else []
    return "dev" if "dev" in names else (names[0] if names else None)


def tools_fix(root: Path, folder: str, missing: list[str]) -> str:
    """The command that adds `missing` to a dependency group `uv sync` installs, runnable as written (review P8-K, PR
    #25 review). With no such group, the dev group, and `dev` to add to `[tool.uv] default-groups`. A Poetry
    project: `poetry add --group dev`; a pip project: its development requirements file (change B)."""
    kind = manager(root, folder)
    if kind == "poetry":
        return f"poetry {'' if folder == '.' else f'-C {folder} '}add --group dev {' '.join(missing)}"
    if kind == "pip":
        files = requirement_files(root, folder)
        dev = next((f for f in files if f != RUNTIME_REQUIREMENTS), DEV_REQUIREMENTS[0])
        return f"add {' '.join(missing)} to {'' if folder == '.' else f'{folder}/'}{dev}"
    where = "" if folder == "." else f"--directory {folder} "
    group = install_group(root, folder)
    to = "--dev" if group in ("dev", None) else f"--group {group}"
    return f"uv add {where}{to} {' '.join(missing)}"


def missing_tools_note(root: Path, folder: str, missing: list[str]) -> str:
    """What `init`'s plan and `check` say about tools `uv sync` won't install: one wording for both (review P8-K).
    Tool names come from a fixed set, folders from `[projects] listed`, and group and extra names only when they are
    valid names; nothing else from the project is repeated (ADR-20261125-5f22, PR #25 review)."""
    where = "the project's" if folder == "." else f"{folder}/'s"
    note = f"not among {where} installed dependencies: {', '.join(missing)} ({tools_fix(root, folder, missing)})"
    if manager(root, folder) == "pip":  # CI adds them at pinned versions (review P11-D, question 2)
        return note + "; CI installs them at SWERepo's pinned versions meanwhile"
    if manager(root, folder) == "poetry":
        return note
    if install_group(root, folder) is None:
        note += '; [tool.uv] default-groups leaves the dev group out: add "dev" there, or uv sync won\'t install it'
    extras = extras_holding(root, folder)
    in_extras = [
        f"{name} is in the optional extra `{extras[name]}`" if _GROUP_NAME.match(extras[name])
        else f"{name} is in an optional extra"
        for name in missing if name in extras
    ]  # fmt: skip
    if in_extras:  # uv sync installs no extras (ADR-20261125-5f22)
        note += f"; {', '.join(in_extras)}, which uv sync doesn't install: move it to a dependency group"
    return note


# --- rendering -------------------------------------------------------------------------------------------


STACKS = ("python", "go", "rust", "node")  # a project's stack (ADR-20261208-4d3b, change A; ADR-20261226-1e88)
KIND_STACKS = {  # what detection calls a project, and the stack whose jobs it gets
    "python": "python", "go": "go", "rust": "rust", "typescript": "node", "javascript": "node",
}  # fmt: skip
STACK_LINT = ("strict", "gradual")  # the other stacks' lint: required, or only what a change touched / advisory
RUST_PIN = "1.100.1"  # the stable Rust CI installs when the project names no toolchain of its own
TOOLCHAIN_FILE = "toolchain-file"  # a Rust job's toolchain: the project's rust-toolchain(.toml)
_RUST_VERSION = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)?$")
_CRATE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")  # a Cargo package name, as Cargo allows it


@dataclass(frozen=True)
class NodeMember:
    """An npm or pnpm workspace's member that isn't listed, with the checks the workspace's jobs run in its folder
    (ADR-20261226-1e88, change C.6). Recorded as one line of plain words, as a chart is."""

    folder: str
    checks: tuple[str, ...]

    @property
    def line(self) -> str:
        return " ".join([self.folder, *self.checks])

    @property
    def job(self) -> str:
        return job_name(self.folder)

    @classmethod
    def from_line(cls, line: str) -> NodeMember:
        """The member from its line. Raises ValueError for one standard 1 doesn't write."""
        folder, *checks = line.split(" ")
        if not node.valid_member(folder) or not node.valid_checks(checks, tests=False):
            raise ValueError("a workspace member's line isn't one standard 1 writes")
        if any(check.startswith("members:") for check in checks):
            raise ValueError("a workspace member has no members of its own")
        return cls(folder, tuple(checks))


def job_name(folder: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", folder.lower()).strip("-")


@dataclass
class Project:
    folder: str
    install: str
    python: list[str]
    lint: str = "ruff"  # "ruff" or "kept"; "gradual" from workflow@5 (review P11-D09); Go and Rust: STACK_LINT
    linters: list[str] = field(default_factory=list)  # kept ones
    typecheck_add: bool = False  # CI adds the type checker: the project doesn't list it (change C)
    typecheck_args: str = ""  # "." for mypy with no files configured (review P11-D11)
    # Go and Rust, from workflow@6 (ADR-20261208-4d3b): recorded only for those stacks
    stack: str = "python"
    msrv: str = ""  # Rust: the `rust-version` its test job also runs
    toolchain_file: bool = False  # Rust: a rust-toolchain(.toml) names the toolchain
    locked: bool = False  # Rust: Cargo.lock committed (`--locked`); Go: go.sum present (setup-go's cache)
    crate: str = ""  # Rust: a listed workspace member's package, run with `-p` from its workspace (P12-D23)
    cargo_root: str = ""  # Rust: that member's workspace folder, "." for the repository's root
    exclude: list[str] = field(default_factory=list)  # Rust: listed members a workspace's own jobs leave out
    fmt_packages: list[str] = field(default_factory=list)  # Rust: what its `cargo fmt` names when it excludes some
    # TypeScript and JavaScript, from workflow@8 (ADR-20261226-1e88): recorded only for the stack `node`
    manager: str = ""  # npm or pnpm
    node: list[str] = field(default_factory=list)  # the Node lines its test job runs, or none with `node_file`
    node_file: str = ""  # its .nvmrc or .node-version, repository-relative
    lock: str = ""  # its committed lock file's name, "" for none
    checks: list[str] = field(default_factory=list)  # what its jobs run, from node.CHECKS
    workspace: str = ""  # a listed workspace member's workspace folder, "." for the repository's root (change C.4)
    builds: list[str] = field(default_factory=list)  # the workspace packages built first, in order (change C.5)
    members: list[str] = field(default_factory=list)  # a workspace with listed members: the others, `NodeMember.line`

    @property
    def lint_runs(self) -> list[str]:
        return lint_runs(self.lint, self.linters, run_prefix(self.install))

    @property
    def inputs(self) -> dict[str, str | list[str]]:
        """What `.swerepo.toml` records for this project (`[projects.inputs."<folder>"]`): what 0.3 recorded, and the
        type checker's settings only when set, so earlier records stay as they were. A Go or Rust project records its
        stack and what its jobs need instead (ADR-20261208-4d3b)."""
        if self.stack == "node":
            node_inputs: dict[str, str | list[str]] = {
                "stack": "node", "lint": self.lint, "manager": self.manager,
                "node": self.node_file or list(self.node), "checks": list(self.checks),
            }  # fmt: skip
            for key, given in (("lock", self.lock), ("workspace", self.workspace),
                               ("builds", list(self.builds)), ("members", list(self.members))):  # fmt: skip
                if given:
                    node_inputs[key] = given
            return node_inputs
        if self.stack != "python":
            found: dict[str, str | list[str]] = {"stack": self.stack, "lint": self.lint}
            for key, value in (("msrv", self.msrv), ("crate", self.crate), ("cargo_root", self.cargo_root)):
                if value:
                    found[key] = value
            for key, flag in (("toolchain_file", self.toolchain_file), ("locked", self.locked)):
                if flag:
                    found[key] = "true"
            for key, names in (("exclude", self.exclude), ("fmt_packages", self.fmt_packages)):
                if names:
                    found[key] = list(names)
            return found
        found = {
            "python": self.python, "install": self.install, "lint": self.lint, "linters": self.linters,
        }  # fmt: skip
        if self.typecheck_add:
            found["typecheck_add"] = "true"
        if self.typecheck_args:
            found["typecheck_args"] = self.typecheck_args
        return found

    @classmethod
    def from_inputs(cls, folder: str, values: dict[str, Any]) -> Project | None:
        """A project from its recorded inputs, or None if they aren't ones standard 1 writes (P4-F03), its folder
        included: a plain relative name, never `..`, an absolute path or a command-line option (review P8-K08)."""
        if not valid_folder(folder) and folder != ".":
            return None
        stack = values.get("stack", "python")
        if stack != "python":
            return cls._stack_from(folder, stack, values)
        if folder == ".":
            return None
        python, install = values.get("python"), values.get("install")
        lint, linters = values.get("lint"), values.get("linters", [])
        add, args = values.get("typecheck_add", "false"), values.get("typecheck_args", "")
        if not (isinstance(python, list) and python and all(v in KNOWN_PYTHONS for v in python)):
            return None
        if not valid_install(install) or lint not in LINT_MODES:
            return None
        if not isinstance(linters, list) or not all(name in KEPT_LINT for name in linters):
            return None
        if (lint == "kept" and not linters) or add not in ("true", "false") or args not in ("", "."):
            return None
        return cls(folder, str(install), [str(v) for v in python], str(lint), [str(n) for n in linters],
                   add == "true", str(args))  # fmt: skip

    @classmethod
    def _stack_from(cls, folder: str, stack: object, values: dict[str, Any]) -> Project | None:
        """A Go or Rust project's recorded inputs, checked as strictly as a Python one's."""
        if stack not in STACKS or values.get("lint") not in STACK_LINT:
            return None
        if stack == "node":
            return cls._node_from(folder, values)
        msrv, crate, cargo_root = (values.get(key, "") for key in ("msrv", "crate", "cargo_root"))
        flags = [values.get(key, "false") for key in ("toolchain_file", "locked")]
        lists = [values.get(key, []) for key in ("exclude", "fmt_packages")]
        if any(flag not in ("true", "false") for flag in flags):
            return None
        if not all(isinstance(names, list) and all(isinstance(n, str) and _CRATE.fullmatch(n) for n in names)
                   for names in lists):  # fmt: skip
            return None
        if stack == "go" and (msrv or crate or cargo_root or flags[0] == "true" or any(lists)):
            return None
        if msrv and not (isinstance(msrv, str) and _RUST_VERSION.fullmatch(msrv)):
            return None
        if crate and not (isinstance(crate, str) and _CRATE.fullmatch(crate)):
            return None
        if bool(crate) != bool(cargo_root) or (cargo_root and cargo_root != "." and not valid_folder(cargo_root)):
            return None
        return cls(folder, "", [], str(values["lint"]), stack=str(stack), msrv=str(msrv),
                   toolchain_file=flags[0] == "true", locked=flags[1] == "true", crate=str(crate),
                   cargo_root=str(cargo_root), exclude=list(lists[0]), fmt_packages=list(lists[1]))  # fmt: skip

    @classmethod
    def _node_from(cls, folder: str, values: dict[str, Any]) -> Project | None:
        """A TypeScript or JavaScript project's recorded inputs: each from a fixed list, or a plain path."""
        manager, tested, checks = values.get("manager"), values.get("node"), values.get("checks")
        lock = values.get("lock", "")
        if manager not in node.MANAGERS or (lock and (not isinstance(lock, str) or node.LOCKS.get(lock) != manager)):
            return None
        file = tested if isinstance(tested, str) else ""
        lines = tested if isinstance(tested, list) else []
        if file and not node.valid_node_file(file):
            return None
        if not file and not (lines and all(node.valid_version(v) for v in lines)):
            return None
        workspace = values.get("workspace", "")
        builds, members = values.get("builds", []), values.get("members", [])
        if not isinstance(workspace, str) or not all(
            isinstance(names, list) and all(isinstance(name, str) for name in names) for names in (builds, members)
        ):
            return None
        if workspace and (
            folder == "." or not (workspace == "." or (valid_folder(workspace) and folder.startswith(f"{workspace}/")))
        ):
            return None  # fmt: skip
        try:
            others = [NodeMember.from_line(line) for line in members]
        except ValueError:
            return None
        base = workspace or folder
        inside = [*builds, *(member.folder for member in others)]
        if not all(node.valid_member(name) and (base == "." or name.startswith(f"{base}/")) for name in inside):
            return None
        if len(set(builds)) != len(builds) or len({m.folder for m in others}) != len(others):
            return None
        if members:  # the workspace's own checks are left out, and it is no member itself (change C.6)
            if workspace or checks != []:
                return None
        elif not node.valid_checks(checks) or (workspace and any(c.startswith("members:") for c in checks)):
            return None
        return cls(folder, "", [], str(values["lint"]), stack="node", manager=str(manager), node=list(lines),
                   node_file=file, lock=str(lock), checks=list(checks), workspace=workspace, builds=list(builds),
                   members=list(members))  # fmt: skip

    @property
    def job(self) -> str:
        return job_name(self.folder)

    @property
    def workdir(self) -> str:
        """Where its jobs run: its folder, or a listed Cargo member's workspace (P12-D23)."""
        return self.cargo_root or self.folder


def chart_tool(name: str, recorded: str | None = None, *, major: str | None = None, newest: bool = False) -> str:
    """A chart tool's version: the recorded one while SWERepo knows it, moved to the newest of its own major by
    `newest` (an update); Helm's `major` when given."""
    known = list(CHART_TOOLS[name])
    if name == "helm":
        wanted = major or (recorded.split(".")[0] if recorded else HELM_MAJORS[0])
        known = [v for v in known if v.split(".")[0] == wanted] or known
    return recorded if recorded in known and not newest else known[-1]


@dataclass(frozen=True)
class ChartCheck:
    """One chart as the `charts` job checks it: its folder, `service` or `cron`, whether its problems fail the job, and
    values files kept outside it. Written into the workflow as one line of plain words."""

    path: str
    kind: str
    enforce: bool
    values: tuple[str, ...] = ()

    @property
    def line(self) -> str:
        return " ".join([self.path, self.kind, "enforce" if self.enforce else "warn", *self.values])

    @classmethod
    def from_line(cls, line: str) -> ChartCheck:
        """The chart from its line. Raises ValueError for one standard 1 doesn't write."""
        path, kind, enforce, *values = line.split(" ")
        if kind not in ("service", "cron") or enforce not in ("enforce", "warn"):
            raise ValueError("a chart's line isn't one standard 1 writes")
        if not all(valid_folder(name) for name in (path, *values)):
            raise ValueError("a chart's path isn't one standard 1 writes")
        return cls(path, kind, enforce == "enforce", tuple(values))


@dataclass(frozen=True)
class NodeInstall:
    """The root package's manager, the Node version (as its jobs', or its `.nvmrc` or `.node-version`), its lock file,
    and the workspace packages others use, built first in this order: a rule may test any of its packages."""

    manager: str
    node: str
    lock: str = ""
    builds: tuple[str, ...] = ()

    @classmethod
    def of(cls, root: Path, files: Iterable[str], skipped: Iterable[str] = ()) -> NodeInstall | None:
        """The root's, from disk; None when CI can't install it (Yarn, or two lock files)."""
        found = node.installs(root, files, skipped)
        if found.manager is None:
            return None
        return cls(found.manager, found.node_file or found.node[-1], found.lock, found.builds)

    @property
    def line(self) -> str:
        return ",".join((self.manager, self.node, self.lock, *self.builds))

    @classmethod
    def from_line(cls, line: str) -> NodeInstall:
        """From its record, checked as strictly as a project's."""
        manager, version, lock, *builds = line.split(",")
        named = node.valid_version(version) or node.valid_node_file(version)
        known = all(node.valid_member(folder) for folder in builds) and len(set(builds)) == len(builds)
        if manager not in node.MANAGERS or not named or not known or (lock and node.LOCKS.get(lock) != manager):
            raise ValueError("what installs the root's package isn't what standard 1 writes")
        return cls(manager, version, lock, tuple(builds))


@dataclass
class Inputs:
    """What swerepo-ci.yml is rendered from (recorded in `.swerepo.toml` so `update` can rebuild it)."""

    default_branch: str
    install: str
    python: list[str]
    lint: str  # one of LINT_MODES
    linters: list[str] = field(default_factory=list)  # kept ones, when lint == "kept"
    swerepo: str = ""  # the governance job's SWERepo command; "" for no governance job
    seamspec: str = SEAMSPEC_PIN
    projects: list[Project] = field(default_factory=list)
    copilot_review: bool = False  # merges wait for Copilot's review (ADR-20261123-a359; from the github component)
    # the protected branches besides the default one (Phase 9): pushes to them run CI, and the Copilot wait reads
    # their rules too (review P9-D, changes 1 and 2)
    protected: list[str] = field(default_factory=list)
    # Copilot's review is advisory (review P10-D, change E): the job waits only while a review is coming, never failing
    copilot_advisory: bool = False
    # From workflow@5 (ADR-20261207-7a95). `root`: the root has a Python project of its own; without one, only the
    # listed projects have jobs (change A).
    root: bool = True
    typecheck: str = ""  # the type checker, one of TYPECHECKERS, or "" for none (change C)
    typecheck_pin: str = ""
    typecheck_advisory: bool = False  # its check doesn't fail the job yet (review P11-D01)
    typecheck_add: bool = False  # the root's: CI adds the checker
    typecheck_args: str = ""
    seamspec_project: str = ""  # the listed project the rootless seamspec job installs (review P11-D13)
    # From workflow@6 (ADR-20261208-4d3b): the root's project when it is Go or Rust, not Python
    root_other: Project | None = None
    # From workflow@7 (ADR-20261223-8c26): the Helm charts checked, and the versions of the tools that check them
    charts: list[ChartCheck] = field(default_factory=list)
    chart_tools: dict[str, str] = field(default_factory=dict)
    # What the seamspec job installs the root's package with, where SeamSpec's vitest runner is on (ADR-20261226-1e88,
    # change H.3): in any version of the workflow, whatever stack the root's own jobs have
    seamspec_node: NodeInstall | None = None

    @property
    def root_project(self) -> Project:
        if self.root_other is not None:
            return self.root_other
        return Project(".", self.install, self.python, self.lint, self.linters, self.typecheck_add, self.typecheck_args)

    @property
    def python_root(self) -> bool:
        """The root has a Python project of its own (not a Go or Rust one, and not none)."""
        return self.root and self.root_other is None

    @property
    def stacks(self) -> set[str]:
        return {p.stack for p in ([self.root_project] if self.root else []) + self.projects}

    @property
    def python_main(self) -> str:
        """The Python the single-version jobs run: the root's newest, else the newest any listed project tests."""
        if self.python_root:
            return self.python[-1]
        tested = {v for project in self.projects for v in project.python}
        return next((v for v in reversed(KNOWN_PYTHONS) if v in tested), DEFAULT_PYTHONS[-1])

    def job_names(self) -> list[str]:
        """Every job workflow@5 writes, in the order `ci-ok` names them."""
        names = [*(["lint", "test", "test-macos"] if self.root else []),
                 *(["typecheck"] if self.python_root and self.typecheck else []), *SHARED_JOBS]  # fmt: skip
        if self.swerepo:
            names.append("governance")
        if self.copilot_review:
            names.append("copilot-review")
        for project in self.projects:
            names += [f"lint-{project.job}", f"test-{project.job}"]
            names += [f"test-macos-{project.job}"] if not self.root else []
            names += [f"typecheck-{project.job}"] if self.typecheck and project.stack == "python" else []
        return [*names, *(["charts"] if self.charts else [])]

    def macos_jobs(self) -> list[str]:
        """The macOS jobs, by name: the root's, or each listed project's without one. Never told by the `test-macos-`
        prefix, which a listed `macos/<name>` project's Linux test job also has (Copilot on PR #46)."""
        if self.root:
            return ["test-macos"]
        return [f"test-macos-{project.job}" for project in self.projects]


# --- Go and Rust projects on disk (ADR-20261208-4d3b, change A) ---------------------------------------------

GOLANGCI_CONFIGS = (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json")
RUST_LINT_CONFIGS = ("rustfmt.toml", ".rustfmt.toml", "clippy.toml", ".clippy.toml")
TOOLCHAIN_FILES = ("rust-toolchain.toml", "rust-toolchain")


PYTHON_GITIGNORE = 2  # the newest .gitignore block a repository without Go or Rust is given (review P12-D11)


def gitignore_version(detection: Detection) -> int:
    """`security/gitignore`'s version for this repository: @3, with Rust's and Go's build output, only when it has a
    Go or Rust project, so a Python repository's block never churns (review P12-D11), and @4, with Node's, only when it
    has a TypeScript or JavaScript one (ADR-20261226-1e88)."""
    stacks = {KIND_STACKS.get(p.kind) for p in detection.projects}
    return 4 if "node" in stacks else 3 if stacks & {"go", "rust"} else PYTHON_GITIGNORE


def stack_of(root: Path, folder: str) -> str | None:
    """The stack of the project in `folder`: Python first (a `pyproject.toml`, or one CI can install), then Go, then
    Rust, as detection orders them; None when it has none of them."""
    base = root / folder
    if (base / "pyproject.toml").is_file() or manager(root, folder) is not None:
        return "python"
    if (base / "go.mod").is_file():
        return "go"
    if (base / "Cargo.toml").is_file():
        return "rust"
    if (base / node.MANIFEST).is_file():
        return "node"
    return None


def workspace_member(root: Path, project: ProjectRoot) -> bool:
    """Whether a project detection found is a member of a Cargo, npm or pnpm workspace: the workspace's jobs cover it
    unless it is listed (review P12-D10; ADR-20261226-1e88, change C.1)."""
    if project.kind == "rust":
        return cargo_workspace(root, project.path) is not None
    return KIND_STACKS.get(project.kind) == "node" and node.workspace_of(root, project.path) is not None


def workspace_kind(
    root: Path, folder: str, listed: list[str], files: Iterable[str], skipped: Iterable[str] = ()
) -> str | None:
    """ "Cargo", "npm" or "pnpm" when `folder` holds a workspace with no work left beside its listed members, so they
    cover it (review P12-D24, P14-D12); None otherwise. `skipped`: the folders recorded as not covered, which an npm or
    pnpm workspace's jobs leave out too (review P14-F03)."""
    files, stack = tuple(files), stack_of(root, folder)
    if stack == "rust" and cargo_members(root, folder, files) and not cargo_has_own_work(root, folder, listed, files):
        return "Cargo"
    if stack == "node" and not node.has_own_work(root, folder, listed, files, skipped):
        return node.manager(root, folder, files)[0] or "npm"
    return None


def root_stack(root: Path, listed: list[str], files: Iterable[str], skipped: Iterable[str] = ()) -> str | None:
    """The stack of the root's own jobs (ADR-20261208-4d3b, change A; ADR-20261226-1e88, change A.3): Python when CI can
    install a project there, else Go with a `go.mod`, else Rust with a `Cargo.toml` that has work of its own (not a
    virtual workspace whose members are all listed, review P12-D24), else Node with a `package.json` that holds more
    than the repository's tools and, as a workspace, has work beside its listed members (`skipped`: those recorded as
    not covered); None without one. One function for init, check, the menu, Helm and the rules."""
    files = tuple(files)
    if install_command(root)[0] is not None:
        return "python"
    if (root / "go.mod").is_file():
        return "go"
    if (root / "Cargo.toml").is_file() and cargo_has_own_work(root, ".", listed, files):
        return "rust"
    return "node" if node.root_project(root, files, listed, skipped) else None


def coverable(root: Path, project: ProjectRoot, files: Iterable[str]) -> bool:
    """Whether `--projects` can give a project detection found jobs of its own: one of a stack SWERepo covers, not a
    workspace's member (its workspace's jobs cover it, review P12-D10), nor a Node project CI can't run."""
    if workspace_member(root, project):
        return False
    if KIND_STACKS.get(project.kind) == "node":
        return node.manager(root, project.path, files)[0] is not None
    return project.kind in KIND_STACKS


def stack_name(root: Path, folder: str, stack: str) -> str:
    """A stack as the plan's messages name it: TypeScript or JavaScript for Node's."""
    return {"python": "Python", "go": "Go", "rust": "Rust"}.get(stack) or node.language(root, folder)


def _join(folder: str, name: str) -> str:
    return name if folder == "." else f"{folder}/{name}"


_RUST_TEST = re.compile(r"#\[(?:[A-Za-z_][\w]*::)*test\b|#\[cfg\(test\)\]")
RUST_SOURCES_READ = 2000  # Rust files read for an inline #[test] before saying "can't find one"


def stack_has_tests(root: Path, files: list[str], folder: str, stack: str, ignore: list[str] | None = None) -> bool:
    """Whether a Go or Rust project has a test: a `*_test.go` file; a `.rs` file in a `tests/` folder, or one with a
    `#[test]` or `#[cfg(test)]` (review P12-D07 point 4). `ignore`: listed projects below it, whose tests are their
    own. `go test` and `cargo test` pass with none, so a project without one tests nothing."""
    if stack == "node":
        return node.has_tests(files, folder, ignore or [])
    prefix = "" if folder == "." else f"{folder}/"
    others = [o for o in ignore or [] if o != folder]  # the listed projects below it, never itself
    mine = [f for f in files if f.startswith(prefix) and not any(f.startswith(f"{o}/") for o in others)]
    if stack == "go":
        return any(f.endswith("_test.go") for f in mine)
    sources = [f for f in mine if f.endswith(".rs")]
    if any(f"/{f[len(prefix) :]}".count("/tests/") for f in sources):
        return True
    for name in sources[:RUST_SOURCES_READ]:
        try:
            if _RUST_TEST.search((root / name).read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            continue
    return False


def crate_name(root: Path, folder: str) -> str:
    """The `[package] name` of the crate in `folder`, or "" when it has none Cargo would take."""
    package = _read_toml(root / folder / "Cargo.toml").get("package")
    name = package.get("name") if isinstance(package, dict) else None
    return name if isinstance(name, str) and _CRATE.fullmatch(name) else ""


def cargo_members(root: Path, workspace: str, files: list[str] | tuple[str, ...]) -> list[str]:
    """The folders of the Cargo workspace's member crates (`workspace` relative to `root`), from the `Cargo.toml`
    files in `files` (the repository's listing), in order."""
    prefix = "" if workspace == "." else workspace + "/"
    folders = sorted({name.rpartition("/")[0] for name in files
                      if name.endswith("/Cargo.toml") and name.startswith(prefix)})  # fmt: skip
    return [folder for folder in folders if cargo_workspace(root, folder) == workspace]


def cargo_has_own_work(root: Path, workspace: str, listed: list[str], files: list[str] | tuple[str, ...]) -> bool:
    """Whether the Cargo workspace in `workspace` has jobs of its own beside its listed members (review P12-D24): a
    `[package]` of its own, or a member that isn't listed. A virtual manifest whose members are all listed has none."""
    if isinstance(_read_toml(root / workspace / "Cargo.toml").get("package"), dict):
        return True
    return any(member not in listed for member in cargo_members(root, workspace, files))


def stack_lint_configured(
    root: Path, folder: str, stack: str, *, listed: Iterable[str] = (), files: Iterable[str] = (),
    skipped: Iterable[str] = (),
) -> bool:  # fmt: skip
    """Whether the project in `folder` configures its linters: golangci-lint's file in its folder or one above it
    (golangci-lint looks there too); rustfmt's or clippy's file, or `[lints]`, in the crate or its workspace; a Node
    project's own linter and typecheck script. Without them, an existing codebase starts on the gradual lint
    (ADR-20261208-4d3b, decision 3; ADR-20261226-1e88, change B.4)."""
    if stack == "node":
        found = node.read(root, folder, files, listed, skipped)
        return node.strict_already([*found.checks, *(check for _, checks in found.members for check in checks)])
    base = (root / folder).resolve()
    if stack == "go":
        folders = [base, *(p for p in base.parents if p == root.resolve() or root.resolve() in p.parents)]
        return any((f / name).is_file() for f in folders for name in GOLANGCI_CONFIGS)
    workspace = cargo_workspace(root, folder)
    places = [folder, *([workspace] if workspace else [])]
    if any((root / place / name).is_file() for place in places for name in RUST_LINT_CONFIGS):
        return True
    manifest = _read_toml(root / folder / "Cargo.toml")
    shared = _read_toml(root / (workspace or folder) / "Cargo.toml").get("workspace")
    return "lints" in manifest or (isinstance(shared, dict) and "lints" in shared)


def _rust_version(manifest: dict[str, Any], workspace: dict[str, Any]) -> str:
    """The MSRV: the crate's `rust-version`, the workspace's when the crate inherits it, or a virtual workspace's
    `[workspace.package]` one; "" when none is a version."""
    shared = workspace.get("workspace")
    shared_package = shared.get("package") if isinstance(shared, dict) else None
    inherited = shared_package.get("rust-version") if isinstance(shared_package, dict) else None
    package = manifest.get("package")
    if isinstance(package, dict):
        own = package.get("rust-version")
        value = inherited if isinstance(own, dict) and own.get("workspace") is True else own
    else:
        value = inherited
    return value if isinstance(value, str) and _RUST_VERSION.fullmatch(value) else ""


def stack_project(
    root: Path, folder: str, stack: str, lint: str, *, listed: list[str], files: list[str] | tuple[str, ...],
    skipped: Iterable[str] = (),
) -> Project:  # fmt: skip
    """The Go, Rust or Node project in `folder` (`.` for the root), as its jobs need it, from disk: `listed` are the
    projects `--projects` lists, `files` the repository's listing (a lock that git ignores isn't one CI has). A listed
    Cargo member runs from its workspace with `-p`; a workspace leaves its listed members out (P12-D23)."""
    present = set(files)
    if stack == "node":
        found = node.read(root, folder, files, listed, skipped)
        members = [NodeMember(member, checks).line for member, checks in found.members]
        return Project(folder, "", [], lint, stack="node", manager=found.manager or "npm", node=list(found.node),
                       node_file=found.node_file, lock=found.lock, checks=list(found.checks),
                       workspace=found.workspace, builds=list(found.builds), members=members)  # fmt: skip
    if stack == "go":
        return Project(folder, "", [], lint, stack="go", locked=_join(folder, "go.sum") in present)
    workspace = cargo_workspace(root, folder)
    workdir = workspace or folder
    manifest = _read_toml(root / folder / "Cargo.toml")
    shared = _read_toml(root / workdir / "Cargo.toml")
    exclude: list[str] = []
    fmt: list[str] = []
    if workspace is None and isinstance(manifest.get("workspace"), dict):
        members = cargo_members(root, folder, files)
        exclude = [name for name in (crate_name(root, m) for m in members if m in listed) if name]
        if exclude:
            own = crate_name(root, folder)
            others = [crate_name(root, m) for m in members if m not in listed]
            fmt = [name for name in [own, *others] if name]
    return Project(
        folder, "", [], lint, stack="rust", msrv=_rust_version(manifest, shared),
        toolchain_file=any((root / workdir / name).is_file() for name in TOOLCHAIN_FILES),
        locked=_join(workdir, "Cargo.lock") in present, crate=crate_name(root, folder) if workspace else "",
        cargo_root=workspace or "", exclude=exclude, fmt_packages=fmt,
    )  # fmt: skip


def root_pytest(projects: list[Project]) -> str:
    """The root's test command: `uv run pytest`, leaving out each listed project's folder, whose own job tests it
    with its own dependencies (from the root they can't import: the services trial, 2026-12-06)."""
    return " ".join(["uv run pytest", *(f"--ignore={project.folder}" for project in projects)])


def lint_runs(lint: str, linters: list[str], run: str = "uv run") -> list[str]:
    """The lint job's commands: ruff's two, or each kept linter's, run through `run` (the project's manager)."""
    if lint == "kept":
        return [f"{run} {KEPT_LINT[name]}" for name in sorted(linters) if name in KEPT_LINT]
    return [f"{run} ruff check .", f"{run} ruff format --check ."]


def _steps(commands: list[str]) -> str:
    return "\n".join(f"      - run: {command}" for command in commands)


def _fragment(store: TemplateStore, name: str, version: int, values: dict[str, str]) -> str:
    return store.get(f"ci/{name}@{version}").render(values).rstrip("\n")


def workflow_template(store: TemplateStore) -> Template:
    return store.latest(*WORKFLOW.split("/"))


PYTHON_WORKFLOW = 5  # the newest workflow a Python-only repository is given (ADR-20261208-4d3b)


def workflow_version(inputs: Inputs) -> int:
    if "node" in inputs.stacks:  # asked first: with charts or not (ADR-20261226-1e88, change D.4)
        return 8
    if inputs.charts:
        return 7
    return 6 if inputs.stacks - {"python"} else PYTHON_WORKFLOW


def render_workflow(store: TemplateStore, inputs: Inputs, version: int | None = None) -> tuple[str, str]:
    """(template id, text) of swerepo-ci.yml: `version`, else the version this shape needs. A Python-only workflow
    stays on workflow@5, so its render never changes; Go and Rust jobs come with workflow@6 (ADR-20261208-4d3b)."""
    if not version:  # the newest the store has, up to what this shape needs
        fits = [v for v in store.versions(*WORKFLOW.split("/")) if v <= workflow_version(inputs)]
        version = fits[-1] if fits else workflow_template(store).version
    template = store.get(f"{WORKFLOW}@{version}")
    if inputs.protected and template.version < 3:
        raise TemplateError(f"{template.id} protects the default branch alone: protected branches come with @3")
    if inputs.charts and template.version < 7:
        raise TemplateError(f"{template.id} has no charts job: it comes with ci/workflow@7")
    if template.version >= 5:
        return template.id, _render_v5(store, template, inputs)
    new_shape = (not inputs.root or inputs.typecheck or inputs.lint not in ("ruff", "kept", "gradual")
                 or any(p.install not in INSTALLS or p.lint == "gradual" for p in [*inputs.projects])
                 or inputs.install not in INSTALLS)  # fmt: skip
    if new_shape:
        raise TemplateError(f"{template.id} has no jobs for this: a root-less, Poetry, pip or type-checked CI "
                            "comes with ci/workflow@5")  # fmt: skip
    main = inputs.python[-1]
    values = {"python_main": main, "install": inputs.install, "root_pytest": root_pytest(inputs.projects)}
    if inputs.lint == "gradual":
        lint_steps = _fragment(store, "lint-gradual", template.version, values)
    else:
        runs = _steps(lint_runs(inputs.lint, inputs.linters))
        lint_steps = _fragment(store, "lint", template.version, {**values, "lint_runs": runs})
    jobs, needs = [], list(BASE_JOBS)
    if inputs.swerepo:
        jobs.append(_fragment(store, "job-governance", template.version, {**values, "swerepo": inputs.swerepo}))
        needs.append("governance")
    if inputs.copilot_review:
        if template.version < 2:
            raise TemplateError(f"{template.id} has no copilot-review job: it comes with ci/workflow@2")
        if inputs.copilot_advisory and template.version < 4:
            raise TemplateError(f"{template.id} has no advisory copilot-review job: it comes with ci/workflow@4")
        if inputs.copilot_advisory:  # its own fragment, its env reading nothing new (P10-D01 point 1)
            jobs.append(_fragment(store, "job-copilot-advisory", template.version, {}))
        else:
            protected = {"protected": " ".join(inputs.protected)} if template.version >= 3 else {}
            jobs.append(_fragment(store, "job-copilot-review", template.version, protected))
        needs.append("copilot-review")
    for project in inputs.projects:
        project_values = {
            "folder": project.folder,
            "job": project.job,
            "install": project.install,
            "python_main": project.python[-1],
            "python_matrix": matrix(project.python),
            "lint_runs": _steps(project.lint_runs),
        }
        jobs.append(_fragment(store, "job-project", template.version, project_values))
        needs += [f"lint-{project.job}", f"test-{project.job}"]
    text = template.render(
        {
            **values,
            "default_branch": inputs.default_branch,
            "push_branches": push_branches(inputs.default_branch, inputs.protected),
            "python_matrix": matrix(inputs.python),
            "lint_steps": lint_steps,
            "seamspec": inputs.seamspec,
            "optional_jobs": ("\n" + "\n\n".join(jobs) + "\n") if jobs else "",
            "ci_ok_needs": "[" + ", ".join(needs) + "]",
        }
    )
    return template.id, text


# --- workflow@5 (ADR-20261207-7a95) ------------------------------------------------------------------------

WORKSPACE = "${{ github.workspace }}"
TYPECHECK_COMMANDS = {"ty": "ty check", "pyright": "pyright", "mypy": "mypy"}


def venv_path(folder: str) -> str:
    """A project's `.venv`, absolute on the runner (review P11-D14 point 3)."""
    return f"{WORKSPACE}/.venv" if folder == "." else f"{WORKSPACE}/{folder}/.venv"


def poetry_env(folder: str) -> dict[str, str]:
    """Poetry installs into the `.venv` `uv venv` made at the job's Python (review P11-D03 point 2)."""
    return {"VIRTUAL_ENV": venv_path(folder), "POETRY_VIRTUALENVS_IN_PROJECT": '"true"'}


def job_settings(folder: str, install: str) -> str:
    """A job's `env:` (Poetry's environment) and `defaults:` (a listed project's folder), each line ending in a
    newline, or "" for neither."""
    lines = []
    if manager_of(install) == "poetry":
        lines += ["    env:", *(f"      {key}: {value}" for key, value in poetry_env(folder).items())]
    if folder != ".":
        lines += ["    defaults:", "      run:", f"        working-directory: {folder}"]
    return "".join(f"{line}\n" for line in lines)


# Where each checker keeps its settings: a pyproject.toml table, or its own files (review P11-D01 point 1)
TYPECHECK_FILES = {"ty": ("ty.toml",), "pyright": ("pyrightconfig.json",), "mypy": ("mypy.ini", ".mypy.ini")}


def _ini_section(path: Path, section: str) -> configparser.SectionProxy | None:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, configparser.Error):
        return None
    return parser[section] if parser.has_section(section) else None


def typecheckers_configured(root: Path, folder: str = ".") -> list[str]:
    """The type checkers the project in `folder` already configures, in TYPECHECKERS order: read only, the checker
    never runs (review P11-D01 point 2)."""
    base = root / folder
    data = _read_toml(base / "pyproject.toml")
    found = []
    for checker in TYPECHECKERS:
        own = any((base / name).is_file() for name in TYPECHECK_FILES[checker])
        in_setup = checker == "mypy" and (base / "setup.cfg").is_file() and _ini_section(base / "setup.cfg", "mypy")
        if own or in_setup or isinstance(_tool(data, checker), dict):
            found.append(checker)
    return found


def typecheck_args(root: Path, folder: str, checker: str) -> str:
    """`.` for mypy when its settings name no `files` or `packages`: with no target it stops (review P11-D11)."""
    if checker != "mypy":
        return ""
    base = root / folder
    table = _tool(_read_toml(base / "pyproject.toml"), "mypy")
    if isinstance(table, dict) and (table.get("files") or table.get("packages")):
        return ""
    for name in (*TYPECHECK_FILES["mypy"], "setup.cfg"):
        section = _ini_section(base / name, "mypy") if (base / name).is_file() else None
        if section is not None and (section.get("files") or section.get("packages")):
            return ""
    return "."


def typecheck_command(checker: str, args: str = "") -> str:
    return TYPECHECK_COMMANDS[checker] + (f" {args}" if args else "")


def typecheck_steps(install: str, checker: str, pin: str, *, add: bool, args: str, advisory: bool) -> str:
    """The type-check job's own steps: adding the checker when the project doesn't list it (through `uv run --with`
    for uv, `uv pip install` into the environment otherwise), then the check; when advisory, the check's failure
    only warns, on its step, so the job still succeeds and `ci-ok` keeps requiring it (review P11-D01 point 3)."""
    command = typecheck_command(checker, args)
    steps = []
    if add and manager_of(install) == "uv":
        run = f"uv run --with {checker}=={pin} {command}"
    else:
        if add:
            steps.append(f"      - run: uv pip install {checker}=={pin}")
        run = f"{run_prefix(install)} {command}"
    if not advisory:
        return "\n".join([*steps, f"      - run: {run}"])
    # no ": " in it: the line is a plain YAML value
    warning = f"{checker} found type errors; advisory until swerepo init --typecheck-enforce"
    return "\n".join([
        *steps,
        f"      - name: {checker} (advisory)",
        "        id: check",
        "        continue-on-error: true",
        f"        run: {run}",
        "      - if: steps.check.outcome == 'failure'",
        f'        run: echo "::warning title={checker}::{warning}"',
    ])  # fmt: skip


def _render_project_jobs(store: TemplateStore, version: int, inputs: Inputs, project: Project, name: str) -> list[str]:
    """One project's jobs (the root's when `project.folder` is "."): lint, test, test-macos at the root or without
    one, and the type checker when chosen. `name` is the job suffix: "" at the root, `-<job>` for a listed one."""
    if project.stack == "go":
        return _go_jobs(store, version, inputs, project, name)
    if project.stack == "rust":
        return _rust_jobs(store, version, inputs, project, name)
    if project.stack == "node":
        return _node_jobs(store, version, inputs, project, name)
    install, folder = project.install, project.folder
    main = project.python[-1] if folder != "." else inputs.python_main
    settings = job_settings(folder, install)
    steps = _steps(install.split(" && "))
    values = {"python_main": main, "install_steps": steps, "run": run_prefix(install), "job_settings": settings}
    if project.lint == "gradual":
        lint_steps = _fragment(store, "lint-gradual", version, values)
    else:
        lint_steps = _fragment(store, "lint", version, {**values, "lint_runs": _steps(project.lint_runs)})
    comment = "" if folder == "." else f"  # The project in {folder} (spec §11).\n"
    pytest = pytest_command(install)
    if folder == ".":
        pytest = " ".join([pytest, *(f"--ignore={other.folder}" for other in inputs.projects)])
    jobs = [
        _fragment(store, "job-lint", version, {**values, "comment": comment, "name": f"lint{name}",
                                               "lint_steps": lint_steps}),
        _fragment(store, "job-test", version, {**values, "name": f"test{name}", "pytest": pytest,
                                               "python_matrix": matrix(project.python)}),
    ]  # fmt: skip
    if folder == "." or not inputs.root:
        jobs.append(_fragment(store, "job-test-macos", version, {**values, "name": f"test-macos{name}",
                                                                 "pytest": pytest}))  # fmt: skip
    if inputs.typecheck:  # Python projects only
        checks = typecheck_steps(install, inputs.typecheck, inputs.typecheck_pin, add=project.typecheck_add,
                                 args=project.typecheck_args, advisory=inputs.typecheck_advisory)  # fmt: skip
        note = ", advisory until `swerepo init --typecheck-enforce`" if inputs.typecheck_advisory else ""
        jobs.append(_fragment(store, "job-typecheck", version, {**values, "name": f"typecheck{name}",
                                                                "checker": inputs.typecheck, "advisory_note": note,
                                                                "check_steps": checks}))  # fmt: skip
    return jobs


# --- Go and Rust jobs, from workflow@6 (ADR-20261208-4d3b, change B) ---------------------------------------------

FETCH_ALL = "          fetch-depth: 0  # to compare with the base branch or the commit before the push\n"
MACOS_COMMENT = "  # macOS minutes cost about ten times more on private repositories: pushes only (spec §6.2).\n"
ON_PUSH = "    if: github.event_name == 'push'\n"


def _defaults(workdir: str) -> str:
    if workdir == ".":
        return ""
    return f"    defaults:\n      run:\n        working-directory: {workdir}\n"


def _job(store: TemplateStore, version: int, name: str, steps: str, *, comment: str = "", head: str = "",
         runner: str = "ubuntu-latest", timeout: int = 15, settings: str = "") -> str:  # fmt: skip
    values = {"comment": comment, "name": name, "head": head, "runner": runner, "timeout": str(timeout),
              "job_settings": settings, "steps": steps}  # fmt: skip
    return _fragment(store, "job", version, values)


def _advisory(step_id: str, title: str, run: str, where: str = "") -> list[str]:
    """A check whose failure only warns, on its step: the job still passes (Rust's gradual lint, P12-D04)."""
    # no ": " and no " #" in the warning: it is a plain YAML value
    warning = (f"{title} found problems; advisory until this project records lint = strict in .swerepo.toml, then "
               "swerepo update --only ci,agents")  # fmt: skip
    return [
        f"      - name: {title} (advisory)",
        f"        id: {step_id}",
        "        continue-on-error: true",
        *([f"        working-directory: {where}"] if where else []),
        f"        run: {run}",
        f"      - if: steps.{step_id}.outcome == 'failure'",
        f'        run: echo "::warning title={title}::{warning}"',
    ]


def _comment(project: Project, kind: str) -> str:
    return "" if project.folder == "." else f"  # The {kind} project in {project.folder} (spec §11).\n"


def _go_jobs(store: TemplateStore, version: int, inputs: Inputs, project: Project, name: str) -> list[str]:
    """A Go project's lint (gofmt and golangci-lint, gradual or strict), test and macOS test jobs (change B)."""
    folder = project.folder
    prefix = "" if folder == "." else f"{folder}/"
    cache = f"          cache-dependency-path: {prefix}go.sum" if project.locked else "          cache: false"
    gradual = project.lint == "gradual"

    def setup(fetch: bool) -> str:
        return _fragment(store, "steps-go", version, {"fetch": FETCH_ALL if fetch else "",
                                                       "go_mod": f"{prefix}go.mod", "go_cache": cache})  # fmt: skip

    lint = _fragment(store, "steps-go-lint-gradual" if gradual else "steps-go-lint", version, {"folder": folder})
    settings = _defaults(folder)
    comment = _comment(project, "Go")
    test_steps = setup(False) + "\n      - run: go test ./..."
    jobs = [
        _job(store, version, f"lint{name}", setup(gradual) + "\n" + lint, comment=comment, timeout=10,
             settings=settings),
        _job(store, version, f"test{name}", test_steps, settings=settings),
    ]  # fmt: skip
    if folder == "." or not inputs.root:
        jobs.append(_job(store, version, f"test-macos{name}", test_steps, comment=MACOS_COMMENT, head=ON_PUSH,
                         runner="macos-latest", settings=settings))  # fmt: skip
    return jobs


def rust_toolchains(project: Project) -> list[str]:
    """The toolchains a Rust project's test job runs: its MSRV when it declares one, then the pinned stable or the
    one its rust-toolchain.toml names (P12-D02, P12-D15)."""
    main = TOOLCHAIN_FILE if project.toolchain_file else RUST_PIN
    return [*([project.msrv] if project.msrv and project.msrv != main else []), main]


def _toolchain_step(rust: str, *, lint: bool) -> list[str]:
    """Installing the toolchain with rustup. A pinned one is set for the job's later steps through RUSTUP_TOOLCHAIN;
    the project's own rust-toolchain.toml is left to rustup, which RUSTUP_TOOLCHAIN would override (P12-D15)."""
    parts = " --component clippy,rustfmt" if lint else ""
    own = ["rustup toolchain install", *(["rustup component add clippy rustfmt"] if lint else [])]
    pinned = [
        f'rustup toolchain install "$RUST" --profile minimal{parts}',
        'echo "RUSTUP_TOOLCHAIN=$RUST" >> "$GITHUB_ENV"',
    ]
    value = rust if rust.startswith("${{") else json.dumps(rust)  # "1.75" stays text, not a YAML number
    head = ["      - name: Rust toolchain", "        env:", f"          RUST: {value}", "        run: |"]
    if rust == TOOLCHAIN_FILE:
        return [head[0], head[3], *(f"          {line}" for line in own)]
    if not rust.startswith("${{"):
        return [*head, *(f"          {line}" for line in pinned)]
    return [*head, f'          if [ "$RUST" = {TOOLCHAIN_FILE} ]; then', *(f"            {line}" for line in own),
            "          else", *(f"            {line}" for line in pinned), "          fi"]  # fmt: skip


def cargo_runs(project: Project) -> dict[str, list[str]]:
    """A Rust project's commands: fmt and clippy (lint), test. A listed workspace member runs with `-p` from its
    workspace; a workspace leaves its listed members out, and names its other packages to `cargo fmt`, which has no
    `--exclude` (P12-D23). The same commands go into AGENTS.md."""
    locked = " --locked" if project.locked else ""
    if project.crate:
        pick, fmt = f" -p {project.crate}", f"cargo fmt --check -p {project.crate}"
    else:
        pick = " --workspace" + "".join(f" --exclude {crate}" for crate in project.exclude)
        named = " ".join(f"-p {crate}" for crate in project.fmt_packages)
        fmt = f"cargo fmt --check {named}" if named else "cargo fmt --all --check"
    return {"lint": [fmt, f"cargo clippy{pick} --all-targets{locked} -- -D warnings"],
            "test": [f"cargo test{pick}{locked}"]}  # fmt: skip


def node_steps(project: Project) -> dict[str, list[tuple[str, str]]]:
    """A Node project's (folder, what runs there) for its install, sibling builds, tests and lint, in the order its
    jobs run them: a check for the last two, a command for the others. A workspace is installed and built from its own
    folder, and each check runs in its project's or member's (ADR-20261226-1e88, change C)."""
    base = project.workspace or project.folder
    checked = [(project.folder, check) for check in project.checks]
    checked += [(member.folder, check) for member in map(NodeMember.from_line, project.members)
                for check in member.checks]  # fmt: skip
    return {
        "install": [(base, node.install(project.manager, bool(project.lock)))],
        "builds": [(folder, node.build(project.manager)) for folder in project.builds],
        "test": [one for one in checked if node.CHECKS[one[1]] == "test"],
        "lint": [one for one in checked if node.CHECKS[one[1]] != "test"],
    }


def pinned_lint(project: Project) -> list[str]:
    """The folders of a Node project, or of the members its jobs check, that SWERepo's pinned biome lints."""
    return [folder for folder, check in node_steps(project)["lint"] if check == node.PINNED_BIOME]


def from_root(folder: str, command: str) -> str:
    """A command as it is run from the repository's root: in a subshell that enters its folder."""
    return command if folder == "." else f"(cd {folder} && {command})"


def stack_runs(project: Project) -> dict[str, list[str]]:
    """A Go, Rust or Node project's install, test and lint commands for AGENTS.md and CONTRIBUTING.md, as its jobs run
    them, from the repository's root (ADR-20261208-4d3b, change E). Go's gradual lint names the base branch as a
    placeholder, and the pinned biome its files, so "What's left" never runs either as written."""
    if project.stack == "node":
        steps = node_steps(project)

        def run(folder: str, check: str) -> str:
            changed = " <changed files>" if project.lint == "gradual" and check == node.PINNED_BIOME else ""
            return from_root(folder, node.command(check, project.manager) + changed)

        return {
            "install": [from_root(*step) for step in (*steps["install"], *steps["builds"])],
            "test": [run(*step) for step in steps["test"]], "lint": [run(*step) for step in steps["lint"]],
        }  # fmt: skip
    if project.stack == "go":
        lint = "golangci-lint run" + (" --new-from-rev=<base branch>" if project.lint == "gradual" else "")
        runs = {"install": ["go mod download"], "test": ["go test ./..."], "lint": ["gofmt -l .", lint]}
    else:
        runs = cargo_runs(project)
        build = runs["test"][0].replace("cargo test", "cargo build", 1)
        runs = {"install": [build], "test": runs["test"], "lint": runs["lint"]}
    return {kind: [from_root(project.workdir, one) for one in runs[kind]] for kind in ("install", "test", "lint")}


def _rust_jobs(store: TemplateStore, version: int, inputs: Inputs, project: Project, name: str) -> list[str]:
    """A Rust project's lint (rustfmt and clippy, required or advisory), test (its MSRV and the pinned stable, or its
    own toolchain) and macOS test jobs (change B)."""
    checkout = _fragment(store, "steps-rust", version, {})
    runs = cargo_runs(project)
    lint_lines = _toolchain_step(TOOLCHAIN_FILE if project.toolchain_file else RUST_PIN, lint=True)
    if project.lint == "gradual":
        lint_lines += [*_advisory("fmt", "rustfmt", runs["lint"][0]), *_advisory("clippy", "clippy", runs["lint"][1])]
    else:
        lint_lines += [f"      - run: {run}" for run in runs["lint"]]
    toolchains = rust_toolchains(project)
    head = ""
    if len(toolchains) > 1:
        head = ("    strategy:\n      fail-fast: false\n      matrix:\n"
                f"        rust: {json.dumps(toolchains)}\n")  # fmt: skip
    test_lines = _toolchain_step("${{ matrix.rust }}" if head else toolchains[0], lint=False)
    test_lines += [f"      - run: {run}" for run in runs["test"]]
    macos_lines = _toolchain_step(toolchains[-1], lint=False) + [f"      - run: {run}" for run in runs["test"]]
    settings = _defaults(project.workdir)
    comment = _comment(project, "Rust")

    def steps(lines: list[str]) -> str:
        return checkout + "\n" + "\n".join(lines)

    jobs = [
        _job(store, version, f"lint{name}", steps(lint_lines), comment=comment, timeout=15, settings=settings),
        _job(store, version, f"test{name}", steps(test_lines), head=head, timeout=30, settings=settings),
    ]
    if project.folder == "." or not inputs.root:
        jobs.append(_job(store, version, f"test-macos{name}", steps(macos_lines), comment=MACOS_COMMENT,
                         head=ON_PUSH, runner="macos-latest", timeout=30, settings=settings))  # fmt: skip
    return jobs


# --- TypeScript and JavaScript jobs, from workflow@8 (ADR-20261226-1e88, change B) --------------------------------


def _node_cache(manager: str, lock: str, folder: str) -> str:
    """setup-node's cache: npm's, by its lock file; off without one, and for pnpm, which it needs installed first."""
    if manager == "npm" and lock:
        return f"          cache: npm\n          cache-dependency-path: {_join(folder, lock)}"
    return "          package-manager-cache: false"


def _node_jobs(store: TemplateStore, version: int, inputs: Inputs, project: Project, name: str) -> list[str]:
    """A Node project's lint (its linter, its format check, then its types, which vitest doesn't check), test (each
    Node line it supports) and macOS test jobs. Every command is its own script, or a tool it installs. A workspace is
    installed at its root, with the packages the checks use built first (change C)."""
    base = project.workspace or project.folder
    runs = node_steps(project)
    cache = _node_cache(project.manager, project.lock, base)
    gradual = project.lint == "gradual"
    fetch = FETCH_ALL if gradual and node.PINNED_BIOME in [check for _, check in runs["lint"]] else ""

    def elsewhere(folder: str) -> str:
        """The folder a step enters, when it isn't its job's own; "" for that one."""
        return folder if folder != project.folder else ""

    def step(folder: str, command: str) -> str:
        where = elsewhere(folder)
        return f"      - run: {command}" + (f"\n        working-directory: {where}" if where else "")

    def fragment(kind: str, folder: str) -> str:
        where = elsewhere(folder)
        return _fragment(store, kind, version, {"where": f"        working-directory: {where}\n" if where else ""})

    def steps(tested: str, lines: list[str], fetch: str = "") -> str:
        version_line = f"node-version-file: {project.node_file}" if project.node_file else f"node-version: {tested}"
        setup = [_fragment(store, "steps-node", version, {"fetch": fetch, "node_version": version_line,
                                                          "node_cache": cache})]  # fmt: skip
        if project.manager == "pnpm":
            setup.append(fragment("steps-node-pnpm", base))
        return "\n".join([*setup, *(step(*one) for one in (*runs["install"], *runs["builds"])), *lines])

    test = [step(folder, node.command(check, project.manager)) for folder, check in runs["test"]]
    lint: list[str] = []
    ids: set[str] = set()

    def types_id(folder: str) -> str:
        """A step's id, its own in the job: `packages/api_web` and `packages/api-web` have the same job name."""
        name = free = f"types-{job_name(folder)}" if elsewhere(folder) else "types"
        number = 1
        while free in ids:
            number += 1
            free = f"{name}-{number}"
        ids.add(free)
        return free

    for folder, check in runs["lint"]:
        command = node.command(check, project.manager)
        if gradual and check == node.PINNED_BIOME:
            lint.append(fragment("steps-node-lint-gradual", folder))
        elif gradual and check in node.TYPE_TOOLS:  # types it never had a script for (change B.4)
            lint += _advisory(types_id(folder), "tsc", command, elsewhere(folder))
        else:
            lint.append(step(folder, command))
    newest = json.dumps(project.node[-1]) if project.node else ""
    head, tested = "", newest
    if len(project.node) > 1:
        head = ("    strategy:\n      fail-fast: false\n      matrix:\n"
                f"        node: {json.dumps(project.node)}\n")  # fmt: skip
        tested = "${{ matrix.node }}"
    settings = _defaults(project.folder)
    jobs = [
        _job(store, version, f"lint{name}", steps(newest, lint, fetch), comment=_comment(project, "Node"),
             settings=settings),
        _job(store, version, f"test{name}", steps(tested, test), head=head, settings=settings),
    ]  # fmt: skip
    if project.folder == "." or not inputs.root:
        jobs.append(_job(store, version, f"test-macos{name}", steps(newest, test), comment=MACOS_COMMENT,
                         head=ON_PUSH, runner="macos-latest", settings=settings))  # fmt: skip
    return jobs


IF_SEAMSPEC = "      - if: steps.setup.outputs.on == 'true'"


def _seamspec_step(command: str, env: dict[str, str] | None = None, *, guard: bool = True) -> str:
    """One install step: in swerepo-ci.yml's `seamspec` job only when SeamSpec is set up (`guard`); always in
    SeamSpec's own `seamspec.yml`, which exists only then."""
    lines = [IF_SEAMSPEC] if guard else []
    if env:
        lines += ["        env:", *(f"          {key}: {value}" for key, value in env.items())]
    lines.append(f"        run: {command}")
    if not guard:  # its first key opens the list item
        lines[0] = "      - " + lines[0].lstrip()
    return "\n".join(lines)


def seamspec_install(store: TemplateStore, inputs: Inputs, *, guard: bool = True) -> str:
    """The seamspec job's install steps for both workflows: SeamSpec's pytest runner's, which SWERepo's own hygiene
    rules use whatever the stack, then its vitest runner's when that is on (ADR-20261226-1e88, change H)."""
    found = inputs.seamspec_node
    return _seamspec_python(inputs, guard=guard) + (
        "\n" + seamspec_node_steps(store, found, guard=guard) if found else ""
    )


def seamspec_node_steps(store: TemplateStore, found: NodeInstall, *, guard: bool) -> str:
    """Node, its package manager, the root's package and its workspace's builds, for SeamSpec's vitest runner."""
    line = f'node-version: "{found.node}"' if node.valid_version(found.node) else f"node-version-file: {found.node}"
    steps = [_fragment(store, "steps-seamspec-node", 1, {
        "guard": f"{IF_SEAMSPEC}\n        " if guard else "      - ", "node_version": line,
        "node_cache": _node_cache(found.manager, found.lock, "."),
    })]  # fmt: skip
    if found.manager == "pnpm":
        where = IF_SEAMSPEC.replace("- ", "  ", 1) + "\n" if guard else ""
        steps.append(_fragment(store, "steps-node-pnpm", 8, {"where": where}))
    steps.append(_seamspec_step(node.install(found.manager, bool(found.lock)), guard=guard))
    for folder in found.builds:
        build = _seamspec_step(node.build(found.manager), guard=guard)
        steps.append(f"{build}\n        working-directory: {folder}")
    return "\n".join(steps)


def _seamspec_python(inputs: Inputs, *, guard: bool) -> str:
    """The seamspec job's install steps, each run only when SeamSpec is set up. With a root project, its own install
    (SeamSpec runs the root's `.venv/bin/pytest`). Without one: a `.venv` at the root, the listed project named by
    `[seamspec] project` installed into it, then pytest and pytest-xdist, last so no sync removes them (review
    P11-D02 point 4, P11-D13); `VIRTUAL_ENV` is never left set, or SeamSpec 0.1.2 skips `.venv`. One function for
    both workflows, so `seamspec.yml` (`guard=False`) runs the same setup as this job (spec §6.8, P11-D13 point 2)."""
    step = functools.partial(_seamspec_step, guard=guard)
    if inputs.python_root:
        env = poetry_env(".") if manager_of(inputs.install) == "poetry" else None
        return "\n".join(step(command, env) for command in inputs.install.split(" && "))
    steps = [step("uv venv")]
    project = next((p for p in inputs.projects if p.folder == inputs.seamspec_project), None)
    if project is not None:
        kind, folder = manager_of(project.install), project.folder
        if kind == "uv":
            steps.append(step(f"{project.install} --inexact --directory {folder}",
                                        {"UV_PROJECT_ENVIRONMENT": venv_path(".")}))  # fmt: skip
        elif kind == "poetry":
            poetry = project.install.split(" && ", 1)[1].removesuffix(" install")
            steps.append(step(f"{poetry} -C {folder} install", {"VIRTUAL_ENV": venv_path(".")}))
        else:
            for command in project.install.split(" && ")[1:]:
                if command.startswith("uv pip install -r "):
                    command = command.replace("-r ", f"-r {folder}/")
                elif command == "uv pip install -e .":
                    command = f"uv pip install -e {folder}"
                else:
                    continue  # its tools: pytest comes next
                steps.append(step(command))
    pins = TOOL_PINS
    steps.append(step(f"uv pip install pytest=={pins['pytest']} pytest-xdist=={pins['pytest-xdist']}"))
    return "\n".join(steps)


def _render_v5(store: TemplateStore, template: Template, inputs: Inputs) -> str:
    version = template.version
    if inputs.typecheck and (inputs.typecheck not in TYPECHECKERS or not valid_pin(inputs.typecheck_pin)):
        raise TemplateError("a type checker needs one of ty, pyright or mypy, and a version")
    if not inputs.root and not inputs.projects:
        raise TemplateError("a workflow without a root project needs listed projects (review P11-D02)")
    if version < 6 and inputs.stacks - {"python"}:
        raise TemplateError(f"{template.id} has no Go or Rust jobs: they come with ci/workflow@6")
    if version < 8 and "node" in inputs.stacks:
        raise TemplateError(f"{template.id} has no TypeScript or JavaScript jobs: they come with ci/workflow@8")
    names = inputs.job_names()
    if len(set(names)) != len(names):
        raise TemplateError("two jobs would have the same name")
    root_jobs = _render_project_jobs(store, version, inputs, inputs.root_project, "") if inputs.root else []
    jobs = []
    if inputs.swerepo:
        jobs.append(_fragment(store, "job-governance", version, {"python_main": inputs.python_main,
                                                                 "swerepo": inputs.swerepo}))  # fmt: skip
    if inputs.copilot_review:
        if inputs.copilot_advisory:
            jobs.append(_fragment(store, "job-copilot-advisory", version, {}))
        else:
            jobs.append(_fragment(store, "job-copilot-review", version, {"protected": " ".join(inputs.protected)}))
    for project in inputs.projects:
        jobs += _render_project_jobs(store, version, inputs, project, f"-{project.job}")
    if inputs.charts:
        jobs.append(_fragment(store, "job-charts", version, _chart_values(inputs)))
    return template.render(
        {
            "default_branch": inputs.default_branch,
            "push_branches": push_branches(inputs.default_branch, inputs.protected),
            "python_main": inputs.python_main,
            "root_jobs": "".join(f"{job}\n\n" for job in root_jobs),
            "seamspec_install": seamspec_install(store, inputs),
            "seamspec": inputs.seamspec,
            "optional_jobs": ("\n" + "\n\n".join(jobs) + "\n") if jobs else "",
            "ci_ok_needs": "[" + ", ".join(names) + "]",
            "macos_jobs": json.dumps(inputs.macos_jobs(), separators=(",", ":")),
        }
    )


def _chart_values(inputs: Inputs) -> dict[str, str]:
    """The `charts` job's values: a line for each chart, and each tool's version and sums."""
    values = {"charts": "\n".join(f"            {chart.line}" for chart in inputs.charts)}
    for tool, versions in CHART_TOOLS.items():
        version, name = inputs.chart_tools.get(tool, ""), tool.replace("-", "_")
        if version not in versions:
            raise TemplateError(f"{tool} {version or '(no version)'}: not one SWERepo has pinned")
        values |= {name: version, f"{name}_amd64": versions[version]["amd64"],
                   f"{name}_arm64": versions[version]["arm64"]}  # fmt: skip
    return values


def settings_version(dropped_errors: bool) -> int:
    """`ci/pyproject@2` also reports errors caught and dropped: only for a project SWERepo starts, so no existing
    project's lint turns red (ADR-20261223-8c26, change C.5)."""
    return 2 if dropped_errors else 1


def settings_block(
    store: TemplateStore, *, ruff: bool, pytest: bool, ruff_line_length: str | None, dropped_errors: bool = False
) -> tuple[str, str] | None:
    """(template id, block content) of SWERepo's settings in a pyproject.toml, or None when it needs none."""
    template = store.get(f"{PYPROJECT}@{settings_version(dropped_errors)}")
    tables = []
    if ruff:
        length = f"line-length = {ruff_line_length}" if ruff_line_length else "# line-length: ruff's default"
        tables.append(_fragment(store, "ruff", template.version, {"ruff_line_length": length}))
    if pytest:
        tables.append(_fragment(store, "pytest", template.version, {}))
    if not tables:
        return None
    return template.id, template.render({"tables": "\n\n".join(tables)})


# plain names YAML reads as something other than text: null, booleans (YAML 1.1's yes/no/on/off/y/n included)
_YAML_WORDS = frozenset({"null", "true", "false", "yes", "no", "on", "off", "y", "n"})


def push_branches(default: str, others: list[str] | tuple[str, ...] = ()) -> str:
    """The branches a workflow runs on when pushed to, for `branches: [...]`: the default one, then the other protected
    ones, each once. A name YAML would read as null, a boolean, a number or a date (`null`, `on`, `1.0`, `2026-12-04`)
    is written in double quotes (PR #33 review); every other one as it is, so the usual `[main, develop]` stays."""
    return ", ".join(_yaml_name(name) for name in dict.fromkeys([default, *others]))


def _yaml_name(name: str) -> str:
    if name.lower() in _YAML_WORDS or name[:1].isdigit() or name[:1] in ".+-":
        return json.dumps(name)
    return name


def valid_folder(folder: str) -> bool:
    """A project folder SWERepo can write into a workflow: plain names, relative, no `..`."""
    parts = folder.split("/")
    return bool(_SAFE_NAME.fullmatch(folder)) and all(p not in ("", ".", "..") for p in parts)
