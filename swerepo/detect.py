"""What a repository already has, before any plan (spec §10, §11; ADR-20261120-25b5).

Read-only: reads files and runs `git ls-files`, never writes, installs or uses the network. Problems
with the repository's own files (invalid TOML, an unreadable `requires-python`) are reported in
`Detection.errors`, never raised.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import subprocess
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from swerepo.globs import Glob

# Python minor versions standard 1 knows, oldest first.
KNOWN_PYTHONS = ("3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14")

# Folders that hold fixtures, examples or tooling, never shipped projects (ADR-20261120-25b5).
NON_PROJECT_DIRS = frozenset(
    {
        "tests",
        "test",
        "testing",
        "fixtures",
        "examples",
        "example",
        "docs",
        "doc",
        "tools",
        "scripts",
        "vendor",
        "third_party",
    }
)
# Never walked when git can't list the files.
SKIP_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", ".venv", "venv", ".tox", ".nox", "node_modules", "__pycache__",
        ".pytest_cache", ".ruff_cache", ".mypy_cache", "build", "dist", ".eggs", "site-packages",
    }
)  # fmt: skip

# Files that make their folder a project (ADR-20261120-25b5, review finding P1-F01).
PYTHON_MANIFESTS = frozenset({"pyproject.toml", "setup.py", "Pipfile"})
# setup.cfg and requirements*.txt make a sub-folder a Python project only beside Python source: on their
# own they are often just configuration (`ci/requirements.txt`). At the repository root they always count.
# A package.json with a tsconfig.json beside it is TypeScript; a tsconfig.json alone (`tests/tsconfig.json`) is no
# project (ADR-20261226-1e88, change A.2).
OTHER_MANIFESTS = {
    "package.json": "javascript", "go.mod": "go", "Cargo.toml": "rust",
    "pom.xml": "java", "build.gradle": "java", "build.gradle.kts": "java", "Gemfile": "ruby",
}  # fmt: skip
# When a folder has manifests of several kinds, the first in this order names it. Node comes after Go and Rust: their
# projects often keep a package.json for prettier or commit hooks (ADR-20261226-1e88, change A.3).
KIND_ORDER = ("python", "go", "rust", "typescript", "javascript", "java", "ruby")
LANGUAGE_MARKERS = {
    "pyproject.toml": "python", "setup.py": "python", "setup.cfg": "python", "uv.lock": "python",
    "poetry.lock": "python", "Pipfile": "python", "requirements.txt": "python",
    "package.json": "javascript", "tsconfig.json": "typescript", "go.mod": "go", "Cargo.toml": "rust",
    "pom.xml": "java", "build.gradle": "java", "build.gradle.kts": "java", "Gemfile": "ruby",
}  # fmt: skip
ADR_DIRS = ("docs/adr", "doc/adr", "docs/decisions", "doc/decisions", "docs/architecture/decisions", "adr")
NOT_ADRS = frozenset({"readme.md", "template.md", "index.md"})
DOCUMENTS = {
    "readme": ("README.md", "README.rst", "README.txt", "README"),
    "changelog": ("CHANGELOG.md", "CHANGES.md", "HISTORY.md", "NEWS.md", "CHANGELOG.rst", "CHANGES.rst"),
    "contributing": ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md", "CONTRIBUTING.rst"),
    "security": ("SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md"),
    "license": ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"),
    "codeowners": (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"),
    "progress": ("docs/PROGRESS.md", "PROGRESS.md"),
    "pr_template": (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md", "pull_request_template.md"),
}
AGENT_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".github/copilot-instructions.md")
OTHER_CI = (
    ".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile", ".travis.yml",
    "bitbucket-pipelines.yml",
)  # fmt: skip
LINTERS = ("ruff", "black", "isort", "flake8", "pylint")
_PRE_COMMIT_ID = re.compile(r"^\s*(?:-\s*)?id:\s*['\"]?(ruff|ruff-format|ruff-check|black|isort|flake8|pylint)\b", re.M)
_CLASSIFIER = re.compile(r"^Programming Language :: Python :: (3\.\d+)$")


@dataclass(frozen=True)
class GitInfo:
    is_work_tree: bool  # inside a git work tree
    is_toplevel: bool  # the folder is the work tree's top level
    nested_repos: tuple[str, ...]  # other repositories inside the folder (up to two levels down)
    listed_by: str  # "git" or "walk"


@dataclass(frozen=True)
class PythonInfo:
    versions: tuple[str, ...]  # supported minor versions, from KNOWN_PYTHONS
    source: str | None  # where they were read, e.g. "pyproject.toml [project] requires-python"
    declared: str | None  # the declaration as written


@dataclass(frozen=True)
class ProjectRoot:
    path: str  # "." for the repository root
    kind: str  # one of KIND_ORDER


@dataclass(frozen=True)
class SkippedProject:
    path: str
    reason: str


@dataclass(frozen=True)
class Workflow:
    path: str
    runs_pytest: bool
    runs_ruff: bool
    runs_go_test: bool = False  # Phase 12 (review P12-D07): a workflow of the person's own testing Go or Rust
    runs_cargo_test: bool = False
    runs_node_test: bool = False  # Phase 14: npm test, pnpm test, vitest or jest


@dataclass(frozen=True)
class AdrDir:
    path: str
    count: int


@dataclass(frozen=True)
class Linter:
    name: str
    configured_in: tuple[str, ...]


@dataclass(frozen=True)
class Detection:
    git: GitInfo
    languages: tuple[str, ...]
    python: PythonInfo
    projects: tuple[ProjectRoot, ...]  # the repository root first, when it is a project
    skipped_projects: tuple[SkippedProject, ...]
    is_monorepo: bool
    workflows: tuple[Workflow, ...]
    other_ci: tuple[str, ...]
    documents: dict[str, str]  # kind -> path, for each kind found
    adr_dirs: tuple[AdrDir, ...]
    agent_files: tuple[str, ...]
    hosts: tuple[str, ...]  # editors in use: claude, cursor, vscode, antigravity
    linters: tuple[Linter, ...]
    pytest_configured: bool
    seamspec: bool
    errors: tuple[str, ...]
    # every file listed, repository-relative, so callers reuse the listing instead of asking git again (P8-G06)
    files: tuple[str, ...] = field(default=(), repr=False)

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON data (lists, not tuples) for `--json`; holds only repository-relative paths, not the listing."""
        data = asdict(self)
        data.pop("files")
        return json.loads(json.dumps(data))


def detect(root: Path, *, ignore: tuple[str, ...] | list[str] = ()) -> Detection:
    """Detect what the repository at `root` has. `ignore`: extra folders that are not projects
    (`[projects] ignore` in `.swerepo.toml`)."""
    root = root.resolve()
    errors: list[str] = []
    git = _git_info(root)
    files = _git_files(root) if git.is_work_tree else None
    if files is None:  # not a work tree, or git couldn't list the files
        files = _walk_files(root)
        git = replace(git, listed_by="walk")
    present = set(files)

    pyproject = _read_toml(root, "pyproject.toml", errors) if "pyproject.toml" in present else {}
    setup_cfg = _read_ini(root, "setup.cfg", errors) if "setup.cfg" in present else None
    tox_ini = _read_ini(root, "tox.ini", errors) if "tox.ini" in present else None

    projects, skipped = _projects(files, ignore)
    if any(p.path == "." and p.kind in ("typescript", "javascript") for p in projects):
        from swerepo import node  # it reads this module's folder names

        if node.only_tools(root, files):  # prettier or commit hooks, not a project (ADR-20261226-1e88)
            projects = tuple(p for p in projects if p.path != ".")
            skipped = (SkippedProject(".", "its package.json only holds the repository's tools"), *skipped)
    return Detection(
        git=git,
        languages=_languages(files, projects),
        python=_python(pyproject, setup_cfg, errors),
        projects=projects,
        skipped_projects=skipped,
        is_monorepo=any(p.path != "." and not _member(root, p) for p in projects),
        workflows=_workflows(root, files),
        other_ci=tuple(path for path in OTHER_CI if path in present),
        documents={
            kind: next(p for p in paths if p in present) for kind, paths in DOCUMENTS.items() if present & set(paths)
        },
        adr_dirs=_adr_dirs(files),
        agent_files=_agent_files(present, files),
        hosts=_hosts(root, files),
        linters=_linters(root, present, pyproject, setup_cfg, tox_ini),
        pytest_configured=_pytest_configured(present, pyproject, setup_cfg, tox_ini),
        seamspec=(root / ".seamspec" / "config.toml").is_file(),
        errors=tuple(errors),
        files=tuple(files),
    )


def _member(root: Path, project: ProjectRoot) -> bool:
    """A Cargo, npm or pnpm workspace's member is its own, not a project beside it (review P12-D10)."""
    if project.kind == "rust":
        return cargo_workspace(root, project.path) is not None
    if project.kind not in ("typescript", "javascript"):
        return False
    from swerepo import node  # it reads this module's folder names

    return node.workspace_of(root, project.path) is not None


# --- listing files -------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            capture_output=True, text=True, check=False, timeout=60,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None


def _git_info(root: Path) -> GitInfo:
    nested = _nested_repos(root)
    result = _git(root, "rev-parse", "--show-toplevel")
    if result is None or result.returncode != 0:
        return GitInfo(is_work_tree=False, is_toplevel=False, nested_repos=nested, listed_by="walk")
    toplevel = Path(result.stdout.strip()).resolve()
    return GitInfo(is_work_tree=True, is_toplevel=toplevel == root, nested_repos=nested, listed_by="git")


def _git_files(root: Path) -> list[str] | None:
    """Tracked files plus untracked files that aren't ignored, that exist on disk, relative to root, outside any
    node_modules/; None if git couldn't list them."""
    result = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if result is None or result.returncode != 0:
        return None
    # npm's installed packages are never the repository's own, even before a .gitignore says so: the start of a
    # TypeScript project installs them before SWERepo's plan is made (ADR-20261226-1e88, change G.3)
    names = [n for n in result.stdout.split("\0") if n and "node_modules" not in n.split("/")]
    return sorted({name for name in names if (root / name).is_file()})


def list_files(root: Path) -> list[str]:
    """The files detection reads, relative to `root`: git's (tracked, and untracked but not ignored) where git can
    list them, else every file under `root` but the usual tool folders. Read-only."""
    root = root.resolve()
    files = _git_files(root)
    return files if files is not None else _walk_files(root)


def _walk_files(root: Path) -> list[str]:
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        base = Path(folder).relative_to(root)
        found.extend((base / name).as_posix() for name in names)
    return sorted(found)


def _nested_repos(root: Path, depth: int = 2) -> tuple[str, ...]:
    found: list[str] = []

    def visit(folder: Path, level: int) -> None:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False) or entry.name in SKIP_DIRS:
                continue
            path = Path(entry.path)
            if (path / ".git").exists():
                found.append(path.relative_to(root).as_posix())
            elif level < depth:
                visit(path, level + 1)

    visit(root, 1)
    return tuple(found)


# --- reading project files -----------------------------------------------------------------------


def _toml_file(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _paths(table: dict[str, Any], key: str) -> list[str]:
    found = table.get(key, [])
    return (
        [g.strip("/") for g in found if isinstance(g, str) and g.strip("/") and not g.startswith("/")]
        if isinstance(found, list)
        else []
    )


def cargo_workspace(root: Path, folder: str) -> str | None:
    """The folder of the Cargo workspace that has the crate in `folder` as a member, relative to `root` ("." for the
    root), or None (review P12-D10): the nearest folder above it, up to the repository's root, whose `Cargo.toml`
    has `[workspace]`, as Cargo finds it, when its `members` take the crate, or a member's path dependency leads to it
    (Copilot on PR #51), and its `exclude` doesn't. A crate whose
    own `Cargo.toml` has `[workspace]` is a workspace's root, never a member. Matched as text, never through
    Path.glob (review P4-F10)."""
    root = root.resolve()
    base = root / folder
    if folder in ("", ".") or "workspace" in _toml_file(base / "Cargo.toml"):
        return None
    for parent in base.parents:
        if parent != root and root not in parent.parents:
            break
        workspace = _toml_file(parent / "Cargo.toml").get("workspace")
        if not isinstance(workspace, dict):
            continue
        member = base.relative_to(parent).as_posix()
        where = parent.relative_to(root).as_posix() if parent != root else ""
        if _excluded(workspace, member):
            return None
        if any(Glob(g).matches(member) for g in _paths(workspace, "members")):
            return where or "."
        crates = _crates_below(root, parent)  # a path dependency of a member's (Copilot on PR #51)
        implicit = cargo_member_folders(lambda rel: _text_at(root / rel), where, workspace, crates)
        return (where or ".") if base.relative_to(root).as_posix() in implicit else None
    return None


def _excluded(workspace: dict[str, Any], member: str) -> bool:
    excluded = _paths(workspace, "exclude")
    return any(member == e or member.startswith(e + "/") or Glob(e).matches(member) for e in excluded)


def _text_at(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _crates_below(root: Path, folder: Path) -> list[str]:
    """The folders below `folder` with a Cargo.toml, relative to `root`, outside tool and build folders."""
    found = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and d != "target")
        if "Cargo.toml" in filenames and Path(dirpath) != folder:
            found.append(Path(dirpath).relative_to(root).as_posix())
    return found


_DEPENDENCY_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def _path_dependencies(manifest: dict[str, Any], crate: str, where: str, shared: Any) -> list[str]:
    """The folders, relative to the repository's root, of a crate's path dependencies, `[target.'…']` ones included:
    its own `path`, or its workspace's (`where`) for one it inherits (`dep.workspace = true`)."""
    tables = [manifest.get(name) for name in _DEPENDENCY_TABLES]
    target = manifest.get("target")
    for table in target.values() if isinstance(target, dict) else []:
        if isinstance(table, dict):
            tables += [table.get(name) for name in _DEPENDENCY_TABLES]
    found = []
    for table in tables:
        for key, value in table.items() if isinstance(table, dict) else []:
            base = crate
            if isinstance(value, dict) and value.get("workspace") is True:
                value, base = (shared.get(key) if isinstance(shared, dict) else None), where
            path = value.get("path") if isinstance(value, dict) else None
            if isinstance(path, str) and path.strip():
                found.append(os.path.normpath(os.path.join(base or ".", path)).replace(os.sep, "/"))
    return found


def cargo_member_folders(read, where: str, workspace: dict[str, Any], crates) -> set[str]:
    """The member folders of the Cargo workspace at `where` ("" or "." for the root), relative to the repository's
    root, as Cargo counts them: the crates (`crates`, the folders with a Cargo.toml) its `members` take and its
    `exclude` doesn't, and every path dependency of its own package or of a member, theirs too, that lies inside its
    folder, isn't excluded and is a crate of its own (Cargo: path dependencies in the workspace's folder are members;
    Copilot on PR #51). `read` gives a file's text, by its path from the repository's root, or None."""
    where = "" if where in ("", ".") else where
    prefix = where + "/" if where else ""

    def manifest(folder: str) -> dict[str, Any] | None:
        text = read(f"{folder}/Cargo.toml" if folder else "Cargo.toml")
        try:
            return None if text is None else tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return None

    members = _paths(workspace, "members")
    found = {crate for crate in crates if crate.startswith(prefix) and crate != where
             and any(Glob(g).matches(crate[len(prefix):]) for g in members)
             and not _excluded(workspace, crate[len(prefix):])}  # fmt: skip
    own = manifest(where) or {}
    queue = sorted(found) + ([where] if isinstance(own.get("package"), dict) else [])
    seen = set(queue)
    while queue:
        crate = queue.pop()
        crate_manifest = manifest(crate)
        for dep in _path_dependencies(crate_manifest or {}, crate, where, workspace.get("dependencies")):
            if dep in seen or dep == where or not (dep.startswith(prefix) if where else not dep.startswith("..")):
                continue
            seen.add(dep)
            dep_manifest = manifest(dep)
            if dep_manifest is None or "workspace" in dep_manifest or _excluded(workspace, dep[len(prefix) :]):
                continue
            found.add(dep)
            queue.append(dep)
    return found


def _read_toml(root: Path, name: str, errors: list[str]) -> dict[str, Any]:
    try:
        return tomllib.loads((root / name).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        errors.append(f"{name}: can't read it: {error}")
        return {}


def _read_ini(root: Path, name: str, errors: list[str]) -> configparser.ConfigParser | None:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string((root / name).read_text(encoding="utf-8"), source=name)
    except (OSError, UnicodeDecodeError, configparser.Error) as error:
        errors.append(f"{name}: can't read it: {error}")
        return None
    return parser


# Patch releases probed per minor version: enough for pins (==3.11.4) and patch ranges (>=3.12.1,<3.12.8).
_PATCHES = (*range(30), 99)


def _supported(specifier: SpecifierSet) -> tuple[str, ...]:
    """Minor versions the specifier allows at least one patch release of."""
    return tuple(v for v in KNOWN_PYTHONS if any(specifier.contains(f"{v}.{patch}") for patch in _PATCHES))


_POETRY_PART = re.compile(r"^(?P<op>\^|~(?!=)|)(?P<version>\d+(?:\.\d+){0,2})$")


def _poetry_one(constraint: str) -> str:
    """One Poetry constraint as a PEP 440 specifier: `^3.10` is `>=3.10,<4.0`, `~3.10` is `>=3.10,<3.11`, `3.10.*`
    and the operators stay, a bare version is exact, `*` allows any."""
    if constraint == "*":
        return ""
    if re.fullmatch(r"\d+(\.\d+)*\.\*", constraint):
        return f"=={constraint}"
    match = _POETRY_PART.fullmatch(constraint)
    if match is None:
        return constraint  # >=3.10, <4, !=3.11.*, ==3.12.*, ~=3.10: PEP 440 already
    parts = [int(n) for n in match["version"].split(".")]
    if match["op"] == "":
        return f"=={match['version']}"
    # ^: the first number that isn't 0 stays; ~3.10 and ~3.10.2 keep the minor, ~3 the major
    caret = next((i for i, n in enumerate(parts) if n), len(parts) - 1)
    bump = caret if match["op"] == "^" else min(1, len(parts) - 1)
    upper = [*parts[:bump], parts[bump] + 1]
    return f">={match['version']},<{'.'.join(map(str, upper))}"


def poetry_python(declared: str) -> tuple[str, ...]:
    """The minor versions a Poetry `python` constraint allows (`^3.10`, `>=3.10,<3.13`, `3.11.*`, `~3.11 || ~3.13`),
    in KNOWN_PYTHONS order (change B). Raises InvalidSpecifier when a part can't be read."""
    found: set[str] = set()
    for alternative in declared.split("||"):
        # `>= 3.12, < 3.14`: an operator keeps its version, whatever the spaces between (Copilot on PR #46)
        joined = re.sub(r"(\^|~=?|[<>]=?|==|!=)\s+", r"\1", alternative.strip())
        pieces = [piece.strip() for piece in re.split(r",|\s+(?=[\^~<>=!*\d])", joined) if piece.strip()]
        found.update(_supported(SpecifierSet(",".join(filter(None, map(_poetry_one, pieces))))))
    return tuple(v for v in KNOWN_PYTHONS if v in found)


def _python(pyproject: dict[str, Any], setup_cfg: configparser.ConfigParser | None, errors: list[str]) -> PythonInfo:
    project = pyproject.get("project", {}) if isinstance(pyproject.get("project"), dict) else {}
    tool = pyproject.get("tool", {}) if isinstance(pyproject.get("tool"), dict) else {}
    poetry = tool.get("poetry", {}) if isinstance(tool.get("poetry"), dict) else {}
    declarations: list[tuple[str, str]] = []
    if isinstance(project.get("requires-python"), str):
        declarations.append(("pyproject.toml [project] requires-python", project["requires-python"]))
    if setup_cfg is not None and setup_cfg.has_option("options", "python_requires"):
        declarations.append(("setup.cfg [options] python_requires", setup_cfg.get("options", "python_requires")))
    for source, declared in declarations:
        try:
            return PythonInfo(versions=_supported(SpecifierSet(declared.strip())), source=source, declared=declared)
        except InvalidSpecifier:
            errors.append(f"{source}: {declared!r} is not a version specifier")
    dependencies = poetry.get("dependencies", {}) if isinstance(poetry.get("dependencies"), dict) else {}
    if isinstance(dependencies.get("python"), str):  # a Poetry project without [project] (change B)
        source, declared = "pyproject.toml [tool.poetry.dependencies] python", dependencies["python"]
        try:
            return PythonInfo(versions=poetry_python(declared), source=source, declared=declared)
        except InvalidSpecifier:
            errors.append(f"{source}: {declared!r} is not a version constraint")
    classifiers = project.get("classifiers", poetry.get("classifiers", []))
    if isinstance(classifiers, list):
        versions = {m[1] for c in classifiers if isinstance(c, str) and (m := _CLASSIFIER.fullmatch(c.strip()))}
        if versions:
            ordered = tuple(v for v in KNOWN_PYTHONS if v in versions)
            return PythonInfo(
                versions=ordered, source="pyproject.toml classifiers", declared=", ".join(sorted(versions))
            )
    return PythonInfo(versions=(), source=None, declared=None)


# --- projects and languages ----------------------------------------------------------------------


def _under(path: PurePosixPath, folder: str) -> bool:
    folder_parts = PurePosixPath(folder).parts
    if not folder_parts:  # "" or ".": never "everything"
        return False
    return path.parts[: len(folder_parts)] == folder_parts


def _projects(
    files: list[str], ignore: tuple[str, ...] | list[str]
) -> tuple[tuple[ProjectRoot, ...], tuple[SkippedProject, ...]]:
    # Folders with Python source anywhere below them (package and src/ layouts, review finding P1-F08),
    # not counting source under conventional non-project folders (ci/scripts/lint.py doesn't make ci/ one).
    python_source = {
        parent.as_posix()
        for name in files
        if name.endswith(".py") and not NON_PROJECT_DIRS.intersection(PurePosixPath(name).parts)
        for parent in PurePosixPath(name).parents
    }
    kinds: dict[str, set[str]] = {}
    skipped: dict[str, str] = {}
    for name in files:
        path = PurePosixPath(name)
        folder = path.parent
        key = folder.as_posix()
        kind = _manifest_kind(path.name, beside_python=key == "." or key in python_source)
        if kind is None:
            continue
        conventional = next((part for part in folder.parts if part in NON_PROJECT_DIRS), None)
        listed = next((f for f in ignore if _under(folder, f)), None)
        if key != "." and conventional:
            skipped[key] = f"under {conventional}/"
        elif key != "." and listed:
            skipped[key] = f"listed in [projects] ignore ({listed})"
        else:
            kinds.setdefault(key, set()).add(kind)
    ordered = sorted(kinds.items(), key=lambda item: (item[0] != ".", item[0]))
    present = set(files)
    for key, found in ordered:
        if "javascript" in found and ("tsconfig.json" if key == "." else f"{key}/tsconfig.json") in present:
            found.add("typescript")
    projects = tuple(ProjectRoot(path=path, kind=next(k for k in KIND_ORDER if k in found)) for path, found in ordered)
    return projects, tuple(SkippedProject(path=p, reason=r) for p, r in sorted(skipped.items()))


def _manifest_kind(name: str, *, beside_python: bool) -> str | None:
    if name in PYTHON_MANIFESTS:
        return "python"
    if name == "setup.cfg" or (name.startswith("requirements") and name.endswith(".txt")):
        return "python" if beside_python else None
    return OTHER_MANIFESTS.get(name)


def _languages(files: list[str], projects: tuple[ProjectRoot, ...]) -> tuple[str, ...]:
    folders = {p.path for p in projects} | {"."}
    found = set()
    for name in files:
        path = PurePosixPath(name)
        language = LANGUAGE_MARKERS.get(path.name)
        if path.name.startswith("requirements") and path.suffix == ".txt":
            language = "python"
        if language and path.parent.as_posix() in folders:
            found.add(language)
    return tuple(sorted(found))


# --- CI, documents, agents -----------------------------------------------------------------------


def _workflows(root: Path, files: list[str]) -> tuple[Workflow, ...]:
    found = []
    for name in files:
        path = PurePosixPath(name)
        if path.parent.as_posix() == ".github/workflows" and path.suffix in (".yml", ".yaml"):
            try:
                text = (root / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            found.append(
                Workflow(
                    name,
                    bool(re.search(r"\bpytest\b", text)),
                    bool(re.search(r"\bruff\b", text)),
                    bool(re.search(r"\bgo test\b", text)),
                    bool(re.search(r"\bcargo test\b", text)),
                    bool(re.search(r"\b(?:npm|pnpm|yarn|bun)(?: run)? test\b|\b(?:vitest|jest)\b", text)),
                )
            )
    return tuple(found)


def adr_dirs_in(files: list[str]) -> tuple[AdrDir, ...]:
    """The ADR folders among `files`, relative to the folder they were listed from (a listed project's own, review
    P10-F02), found as the root's are."""
    return _adr_dirs(files)


def _adr_dirs(files: list[str]) -> tuple[AdrDir, ...]:
    found = []
    for folder in ADR_DIRS:
        count = sum(
            1
            for name in files
            if PurePosixPath(name).parent.as_posix() == folder
            and name.endswith(".md")
            and PurePosixPath(name).name.lower() not in NOT_ADRS
        )
        if count or any(_under(PurePosixPath(name), folder) for name in files):
            found.append(AdrDir(path=folder, count=count))
    return tuple(found)


def _agent_files(present: set[str], files: list[str]) -> tuple[str, ...]:
    found = [name for name in AGENT_FILES if name in present]
    if any(name.startswith(".cursor/rules/") for name in files):
        found.append(".cursor/rules")
    return tuple(found)


def _hosts(root: Path, files: list[str]) -> tuple[str, ...]:
    def has(name: str) -> bool:
        return name in files or (root / name).exists()

    hosts = []
    if has("CLAUDE.md") or (root / ".claude").is_dir():
        hosts.append("claude")
    if has(".cursorrules") or (root / ".cursor").is_dir():
        hosts.append("cursor")
    # Not .github/copilot-instructions.md: SWERepo writes it for Copilot review on GitHub, whatever the
    # editor (review finding P1-F05).
    if (root / ".vscode").is_dir() or any(name.startswith(".vscode/") for name in files):
        hosts.append("vscode")
    if has("GEMINI.md") or (root / ".agents").is_dir() or (root / ".agent").is_dir():
        hosts.append("antigravity")
    if (root / ".gemini").is_dir() or any(name.startswith(".gemini/") for name in files):  # review P11-D07
        hosts.append("gemini")
    return tuple(hosts)


# --- linters and pytest --------------------------------------------------------------------------


def _tool(pyproject: dict[str, Any], name: str) -> bool:
    tool = pyproject.get("tool")
    return isinstance(tool, dict) and name in tool


def _linters(
    root: Path,
    present: set[str],
    pyproject: dict[str, Any],
    setup_cfg: configparser.ConfigParser | None,
    tox_ini: configparser.ConfigParser | None,
) -> tuple[Linter, ...]:
    where: dict[str, list[str]] = {name: [] for name in LINTERS}
    for name in LINTERS:
        if _tool(pyproject, name):
            where[name].append(f"pyproject.toml [tool.{name}]")
    for file_name, linter in (
        ("ruff.toml", "ruff"), (".ruff.toml", "ruff"), (".isort.cfg", "isort"), (".flake8", "flake8"),
        (".pylintrc", "pylint"), ("pylintrc", "pylint"),
    ):  # fmt: skip
        if file_name in present:
            where[linter].append(file_name)
    for parser, file_name in ((setup_cfg, "setup.cfg"), (tox_ini, "tox.ini")):
        for section in parser.sections() if parser is not None else ():
            linter = _INI_SECTIONS.get(section) or ("pylint" if section.startswith("pylint.") else None)
            if linter and f"{file_name} [{section.split('.')[0]}]" not in where[linter]:
                where[linter].append(f"{file_name} [{section.split('.')[0]}]")
    if ".pre-commit-config.yaml" in present:
        try:
            text = (root / ".pre-commit-config.yaml").read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for hook in sorted(set(_PRE_COMMIT_ID.findall(text))):
            linter = "ruff" if hook.startswith("ruff") else hook
            if ".pre-commit-config.yaml" not in where[linter]:
                where[linter].append(".pre-commit-config.yaml")
    return tuple(Linter(name, tuple(places)) for name, places in where.items() if places)


_INI_SECTIONS = {"flake8": "flake8", "isort": "isort", "tool:isort": "isort", "pylint": "pylint"}


def _pytest_configured(
    present: set[str],
    pyproject: dict[str, Any],
    setup_cfg: configparser.ConfigParser | None,
    tox_ini: configparser.ConfigParser | None,
) -> bool:
    tool = pyproject.get("tool")
    in_pyproject = isinstance(tool, dict) and isinstance(tool.get("pytest"), dict)
    return (
        "pytest.ini" in present
        or ".pytest.ini" in present
        or in_pyproject
        or (setup_cfg is not None and setup_cfg.has_section("tool:pytest"))
        or (tox_ini is not None and tox_ini.has_section("pytest"))
    )
