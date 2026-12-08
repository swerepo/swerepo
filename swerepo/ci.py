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
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

import swerepo
from swerepo.blocks import replace_block_content
from swerepo.detect import KNOWN_PYTHONS, Detection
from swerepo.fingerprint import HASH, BlockError, find_block
from swerepo.globs import Glob
from swerepo.render import Template, TemplateError, TemplateStore

WORKFLOW = "ci/workflow"
PYPROJECT = "ci/pyproject"
LINT_MODES = ("ruff", "kept", "gradual")
DEFAULT_PYTHONS = ("3.11", "3.12", "3.13", "3.14")  # a new project's `requires-python = ">=3.11"` (spec §6.2)
SEAMSPEC_PIN = "0.1.2"  # the SeamSpec standard 1 was built with, when none is installed or recorded
SWEREPO_FROM_GITHUB = "uvx --from git+https://github.com/swerepo/swerepo@main swerepo"
SWEREPO_OWN_CHECKOUT = "uv run --locked swerepo"
# The jobs `ci-ok` waits for, before the optional ones (governance, then one lint and one test job per project).
BASE_JOBS = ("lint", "test", "test-macos", "workflow-audit", "seamspec", "dependency-review")
FIXED_JOBS = frozenset({*BASE_JOBS, "governance", "copilot-review", "ci-ok"})  # names a project's jobs may never take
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
    """The folders that are members of the root's uv workspace (`[tool.uv.workspace] members`, glob patterns, less
    `exclude`): they share the root's `uv.lock` and `.venv`. `uv init` inside a folder below a root project adds it
    there unasked (the trials after PR #41, finding 6)."""
    tool = _read_toml(root / "pyproject.toml").get("tool")
    uv = tool.get("uv") if isinstance(tool, dict) else None
    workspace = uv.get("workspace") if isinstance(uv, dict) else None
    if not isinstance(workspace, dict):
        return []
    members = [m.strip("/") for m in workspace.get("members") or [] if isinstance(m, str)]
    excluded = [m.strip("/") for m in workspace.get("exclude") or [] if isinstance(m, str)]
    return [folder for folder in folders
            if any(fnmatch.fnmatchcase(folder, m) for m in members)
            and not any(fnmatch.fnmatchcase(folder, m) for m in excluded)]  # fmt: skip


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


def default_branch(root: Path) -> str:
    """The branch pushes are checked on: the remote's default branch, else `main` or `master` if that is the
    branch checked out, else the first of `main` and `master` the clone has (on `swerepo-setup` or a feature branch
    cut from `master`, review P8-S08), else `main`. Only plain names are written into the workflow."""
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


def install_command(root: Path, folder: str = ".") -> tuple[str | None, str]:
    """How CI installs the project in `folder`, or None and the reason it can't (ADR-20261122-4a06 point 6)."""
    base = root / folder
    where = "" if folder == "." else f"{folder}/"
    data = _read_toml(base / "pyproject.toml")
    if not (base / "pyproject.toml").is_file():
        return None, f"no {where}pyproject.toml: swerepo-ci.yml installs the project with uv"
    if not isinstance(data.get("project"), dict):
        return None, f"{where}pyproject.toml has no [project] table: uv can't install it"
    workspace = workspace_root(root, base) if folder != "." else None
    locked = (base / "uv.lock").is_file() or (workspace is not None and (workspace / "uv.lock").is_file())
    if (base / "poetry.lock").is_file() and not locked:
        return None, f"{where}poetry.lock: swerepo-ci.yml installs with uv; Poetry projects come in a later version"
    return ("uv sync --locked" if locked else "uv sync"), ""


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
    """The SeamSpec version CI pins: the recorded one, else the installed one, else standard 1's. Only a plain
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


def installed_dependencies(root: Path, folder: str = ".") -> set[str]:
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
    #25 review). With no such group, the dev group, and `dev` to add to `[tool.uv] default-groups`."""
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


@dataclass
class Project:
    folder: str
    install: str
    python: list[str]
    lint: str = "ruff"  # "ruff" or "kept"
    linters: list[str] = field(default_factory=list)  # kept ones

    @property
    def lint_runs(self) -> list[str]:
        return lint_runs(self.lint, self.linters)

    @property
    def inputs(self) -> dict[str, str | list[str]]:
        """What `.swerepo.toml` records for this project (`[projects.inputs."<folder>"]`)."""
        return {"python": self.python, "install": self.install, "lint": self.lint, "linters": self.linters}

    @classmethod
    def from_inputs(cls, folder: str, values: dict[str, Any]) -> Project | None:
        """A project from its recorded inputs, or None if they aren't ones standard 1 writes (P4-F03), its folder
        included: a plain relative name, never `..`, an absolute path or a command-line option (review P8-K08)."""
        if not valid_folder(folder):
            return None
        python, install = values.get("python"), values.get("install")
        lint, linters = values.get("lint"), values.get("linters", [])
        if not (isinstance(python, list) and python and all(v in KNOWN_PYTHONS for v in python)):
            return None
        if install not in INSTALLS or lint not in ("ruff", "kept"):
            return None
        if not isinstance(linters, list) or not all(name in KEPT_LINT for name in linters):
            return None
        if lint == "kept" and not linters:
            return None
        return cls(folder, str(install), [str(v) for v in python], str(lint), [str(n) for n in linters])

    @property
    def job(self) -> str:
        return re.sub(r"[^a-z0-9-]+", "-", self.folder.lower()).strip("-")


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


def root_pytest(projects: list[Project]) -> str:
    """The root's test command: `uv run pytest`, leaving out each listed project's folder, whose own job tests it
    with its own dependencies (from the root they can't import: the services trial, 2026-12-06)."""
    return " ".join(["uv run pytest", *(f"--ignore={project.folder}" for project in projects)])


def lint_runs(lint: str, linters: list[str]) -> list[str]:
    """The lint job's commands: ruff's two, or each kept linter's."""
    if lint == "kept":
        return [f"uv run {KEPT_LINT[name]}" for name in sorted(linters) if name in KEPT_LINT]
    return ["uv run ruff check .", "uv run ruff format --check ."]


def _steps(commands: list[str]) -> str:
    return "\n".join(f"      - run: {command}" for command in commands)


def _fragment(store: TemplateStore, name: str, version: int, values: dict[str, str]) -> str:
    return store.get(f"ci/{name}@{version}").render(values).rstrip("\n")


def workflow_template(store: TemplateStore) -> Template:
    return store.latest(*WORKFLOW.split("/"))


def render_workflow(store: TemplateStore, inputs: Inputs, version: int | None = None) -> tuple[str, str]:
    """(template id, text) of swerepo-ci.yml."""
    template = store.get(f"{WORKFLOW}@{version}") if version else workflow_template(store)
    if inputs.protected and template.version < 3:
        raise TemplateError(f"{template.id} protects the default branch alone: protected branches come with @3")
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


def settings_block(
    store: TemplateStore, *, ruff: bool, pytest: bool, ruff_line_length: str | None, version: int | None = None
) -> tuple[str, str] | None:
    """(template id, block content) of SWERepo's settings in a pyproject.toml, or None when it needs none."""
    template = store.get(f"{PYPROJECT}@{version}") if version else store.latest(*PYPROJECT.split("/"))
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
