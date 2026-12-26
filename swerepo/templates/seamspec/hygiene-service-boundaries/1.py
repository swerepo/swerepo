"""Hygiene rule (SWERepo, hygiene/service-boundaries@1): no project of this repository uses another's code, unless that
other is a shared package.

The projects are the folders in `.swerepo.toml`'s `[projects] listed`, and the root when it holds a manifest of its own;
the shared ones are in `[projects] shared`. What counts as using another's code, read from the tracked files:

- Python: a requirement of `pyproject.toml` (its `[project]`, optional and group dependencies, build requirements, uv's
  sources and Poetry's tables) or of a `requirements*.txt` that leads to another project by path, `file:` URL or uv
  workspace, or a pytest `pythonpath` entry that lands in one;
- Go: an import of another project's module, outside `vendor/` and `testdata/`;
- Rust: a `path` dependency on another project, one inherited from a workspace included.

A shared package that uses a project that isn't shared counts too. It can't see a shared database table, or a call to
another service's internal endpoint: those stay with review. Standard library and pytest only.
"""

from __future__ import annotations

import configparser
import os
import re
import subprocess
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}

# --- the reading, the same as SWERepo's own (swerepo/boundaries.py) -------------------------------------------------

MANIFESTS = ("pyproject.toml", "setup.py", "go.mod", "Cargo.toml", "package.json")
PYTEST_FILES = (
    ("pytest.ini", "pytest"),
    (".pytest.ini", "pytest"),
    ("tox.ini", "pytest"),
    ("setup.cfg", "tool:pytest"),
)
CARGO_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:@\s*(\S+))?")
_REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:@\s*(\S+)|(?=[<>=!~(\s]|$))")
_MODULE = re.compile(r'^\s*module\s+"?([^\s"]+)', re.MULTILINE)
_GO_TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"[^"\n]*"|`[^`]*`|\w+|[().;]|\S', re.DOTALL)
_ROOT_VARIABLE = re.compile(r"^/?(?:\$\{PROJECT_ROOT\}|\{root:uri\})/?")


@dataclass(frozen=True, order=True)
class Crossing:
    project: str  # the one using the other's code; "." for the repository's root
    other: str
    where: str  # the file that says so, repository-relative


def crossings(root: Path, projects: Iterable[str], shared: Iterable[str], files: Iterable[str]) -> list[Crossing]:
    """Each project of `projects` ("." for the root's) using another that isn't in `shared`, with the first file that
    says so. `files`: the repository's files, relative to `root`."""
    repo = Repository(root, list(projects), list(files))
    if len(repo.projects) < 2:
        return []
    allowed = set(shared)
    found: dict[tuple[str, str], str] = {}
    for project, other, where in (*repo.python(), *repo.go(), *repo.rust()):
        if other is not None and other != project and other not in allowed:
            found.setdefault((project, other), where)
    return sorted(Crossing(project, other, where) for (project, other), where in found.items())


class Repository:
    def __init__(self, root: Path, projects: list[str], files: list[str]) -> None:
        self.root, self.files = root, sorted(files)
        self.projects = sorted(dict.fromkeys(projects), key=len, reverse=True)  # the deepest first

    def owner(self, path: str) -> str | None:
        """The project `path` (repository-relative) is in: the deepest listed one around it, else the root's when no
        project of its own that nobody listed lies between; None outside the repository, or in no project."""
        if path == ".." or path.startswith(("../", "/")):
            return None
        for project in self.projects:
            if project != "." and (path == project or path.startswith(f"{project}/")):
                return project
        if "." not in self.projects:
            return None
        parts = [] if path in ("", ".") else path.split("/")
        between = ("/".join(parts[:n]) for n in range(1, len(parts) + 1))
        return None if any(self.holds(f"{f}/{name}") for f in between for name in MANIFESTS) else "."

    def holds(self, path: str) -> bool:
        return (self.root / path).is_file()

    def text(self, path: str) -> str:
        try:
            return (self.root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def toml(self, path: str) -> dict[str, Any]:
        try:
            return tomllib.loads(self.text(path))
        except tomllib.TOMLDecodeError:
            return {}

    def leads_to(self, folder: str, target: str) -> str | None:
        """The project a path or `file:` URL written in `folder` leads to."""
        target = _ROOT_VARIABLE.sub("", re.sub(r"^file:(?://(?:localhost)?(?=[/$\{]))?", "", target.strip()))
        if os.path.isabs(target):
            try:
                return self.owner(Path(target).resolve().relative_to(self.root.resolve()).as_posix())
            except ValueError:
                return None
        return self.owner(_join(folder, target))

    # --- Python ----------------------------------------------------------------------------------

    def python(self) -> Iterator[tuple[str, str | None, str]]:
        names = self.package_names()
        for project in self.projects:
            for _, other, where in self.python_declared(project, names):
                yield project, other, where
            for where, path in self._pythonpath(project, self.toml(_join(project, "pyproject.toml"))):
                yield project, self.leads_to(project, path), where

    def package_names(self) -> dict[str, str]:
        """Each project by its Python package's normalised name, Poetry's own table included."""
        names = {}
        for project in self.projects:
            data = self.toml(_join(project, "pyproject.toml"))
            name = _table(data, "project").get("name") or _table(data, "tool", "poetry").get("name")
            if isinstance(name, str):
                names[_normal(name)] = project
        return names

    def python_declared(self, project: str, names: dict[str, str]) -> Iterator[tuple[str, str | None, str]]:
        """(name, the project it comes from, the file that says so) for each source of each dependency `project`
        declares: no project when it comes from an index or from elsewhere, no name when the file gives none."""
        manifest = _join(project, "pyproject.toml")
        data = self.toml(manifest)
        sources = self._uv_sources(project, data)
        for name, url, in_poetry in _python_dependencies(data):
            if url is not None:
                yield name, self.leads_to(project, url) if url.startswith("file:") else None, manifest
                continue
            if in_poetry and name not in sources:
                continue  # Poetry's own table says where it comes from, below
            for folder, source in sources.get(name) or [(project, {})]:
                if isinstance(source.get("path"), str):
                    yield name, self.leads_to(folder, source["path"]), manifest
                else:
                    yield name, names.get(name) if source.get("workspace") is True else None, manifest
        for name, path in _poetry_sources(data):
            yield name, self.leads_to(project, path) if path is not None else None, manifest
        for path in self._requirement_files(project):
            for name, target in _requirement_sources(self.text(path)):  # pip reads a path from where it runs
                yield name, self.leads_to(project, target) if target is not None else None, path

    def _uv_sources(self, project: str, data: dict[str, Any]) -> dict[str, list[tuple[str, dict[str, Any]]]]:
        """uv's sources by package name, each with the folder its path is relative to: the project's own, else those of
        the workspace above it."""
        found: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for folder, manifest in [*self._above(project, "pyproject.toml", _uv_workspace), (project, data)]:
            for name, value in _table(manifest, "tool", "uv", "sources").items():
                entries = value if isinstance(value, list) else [value]
                found[_normal(name)] = [(folder, entry) for entry in entries if isinstance(entry, dict)]
        return found

    def _above(self, project: str, name: str, is_workspace) -> list[tuple[str, dict[str, Any]]]:
        """The nearest folder above `project` whose `name` holds a workspace, with that file's content; or nothing."""
        while project != ".":
            project = project.rpartition("/")[0] or "."
            data = self.toml(_join(project, name))
            if is_workspace(data):
                return [(project, data)]
        return []

    def _requirement_files(self, project: str) -> list[str]:
        prefix = "" if project == "." else f"{project}/"
        pattern = re.compile(re.escape(prefix) + r"(?:requirements[^/]*|[^/]*-requirements|requirements/[^/]+)\.txt")
        return [path for path in self.files if pattern.fullmatch(path)]

    def _pythonpath(self, project: str, data: dict[str, Any]) -> Iterator[tuple[str, str]]:
        """pytest's `pythonpath` entries, each with the file that has it."""
        pytest = _table(data, "tool", "pytest")
        for table in (pytest, _table(pytest, "ini_options")):
            value = table.get("pythonpath")
            for path in value.split() if isinstance(value, str) else value if isinstance(value, list) else []:
                if isinstance(path, str):
                    yield _join(project, "pyproject.toml"), path
        for name, section in PYTEST_FILES:
            where = _join(project, name)
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read_string(self.text(where))
            except configparser.Error:
                continue
            for path in parser.get(section, "pythonpath", fallback="").split():
                yield where, path

    # --- Go --------------------------------------------------------------------------------------

    def modules(self) -> dict[str, str]:
        """Each project by its Go module's path."""
        modules = {}
        for project in self.projects:
            if match := _MODULE.search(self.text(_join(project, "go.mod"))):
                modules[match[1]] = project
        return modules

    def go(self) -> Iterator[tuple[str, str | None, str]]:
        modules = self.modules()
        if len(modules) < 2:
            return
        longest_first = sorted(modules, key=len, reverse=True)
        for path in self.files:
            folders = path.split("/")[:-1]
            if not path.endswith(".go") or {"vendor", "testdata"} & set(folders):
                continue
            project = self.owner("/".join(folders) or ".")
            if project not in modules.values():
                continue
            for name in go_imports(self.text(path)):
                module = next((m for m in longest_first if name == m or name.startswith(f"{m}/")), None)
                if module is not None:
                    yield project, modules[module], path

    # --- Rust ------------------------------------------------------------------------------------

    def rust(self) -> Iterator[tuple[str, str | None, str]]:
        for path in self.files:
            if path.rpartition("/")[2] != "Cargo.toml":
                continue
            crate = path.rpartition("/")[0] or "."
            project = self.owner(crate)  # a workspace's unlisted members count as the listed workspace's
            if project is None:
                continue
            data = self.toml(path)
            above = [(crate, data)] if "workspace" in data else self._above(crate, "Cargo.toml", _cargo_workspace)
            for folder, target in _cargo_paths(data, crate, above):
                yield project, self.leads_to(folder, target), path


def go_imports(text: str) -> Iterator[str]:
    """The import paths of a Go file: literal strings, all before its first declaration."""
    tokens = (token for token in _GO_TOKEN.findall(text) if not token.startswith(("//", "/*")))
    importing = grouped = False
    for token in tokens:
        if token == "package":
            next(tokens, None)
        elif token == "import":
            importing = True
        elif token == "(" and importing:
            grouped = True
        elif token == ")" and grouped:
            importing = grouped = False
        elif importing and token[0] in '"`':
            yield token[1:-1]
            importing = grouped
        elif not importing and token != ";":
            return


def _join(folder: str, path: str) -> str:
    return os.path.normpath(os.path.join(folder, path)).replace(os.sep, "/")


def _table(data: Any, *keys: str) -> dict[str, Any]:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _uv_workspace(data: dict[str, Any]) -> bool:
    return bool(_table(data, "tool", "uv", "workspace"))


def _cargo_workspace(data: dict[str, Any]) -> bool:
    return "workspace" in data


def _python_dependencies(data: dict[str, Any]) -> Iterator[tuple[str, str | None, bool]]:
    """(normalised name, its URL or None, whether Poetry's own table for the same place has it too) for each
    requirement of a pyproject.toml's standard and uv tables. Poetry 2 takes the source of a standard dependency from
    `[tool.poetry.dependencies]`, and that of a group's from the same group's table, never from another's."""
    project = _table(data, "project")
    main = _table(data, "tool", "poetry", "dependencies")
    lists = [(project.get("dependencies"), main), (_table(data, "build-system").get("requires"), {}),
             (_table(data, "tool", "uv").get("dev-dependencies"), {})]  # fmt: skip
    lists += [(entries, main) for entries in _table(project, "optional-dependencies").values()]
    lists += [(entries, _table(data, "tool", "poetry", "group", name, "dependencies"))
              for name, entries in _table(data, "dependency-groups").items()]  # fmt: skip
    for entries, poetry in lists:
        described = {_normal(name) for name in poetry}
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, str) and (match := _NAME.match(entry)):
                yield _normal(match[1]), match[2], _normal(match[1]) in described


def _poetry_sources(data: dict[str, Any]) -> Iterator[tuple[str, str | None]]:
    """(normalised name, its path or None) for each source of each dependency in Poetry's own tables."""
    poetry = _table(data, "tool", "poetry")
    groups = [_table(group, "dependencies") for group in _table(poetry, "group").values()]
    for table in (_table(poetry, "dependencies"), _table(poetry, "dev-dependencies"), *groups):
        for name, value in table.items():
            for entry in value if isinstance(value, list) else [value]:
                path = entry.get("path") if isinstance(entry, dict) else None
                yield _normal(name), path if isinstance(path, str) else None


def _requirement_sources(text: str) -> Iterator[tuple[str, str | None]]:
    """(normalised name or "", the path or `file:` URL, None for an index or another address) for each requirement of a
    requirements file; an address with no name before it is left out."""
    for raw in re.sub(r"\\\r?\n", " ", text).splitlines():
        line = re.split(r"(?:^|\s)#", raw, maxsplit=1)[0].split(";")[0].strip()
        editable = re.match(r"(?:-e|--editable)(?:\s+|=)(.+)", line)
        target = editable[1].strip() if editable else line
        named = _REQUIREMENT.match(target)
        if named and named[2]:
            yield _normal(named[1]), named[2] if named[2].startswith("file:") else None
        elif (
            target.startswith(("./", "../", "/", "file:"))
            or target in (".", "..")
            or (editable and "://" not in target)
        ):
            yield "", re.sub(r"\[[^\]]*\]$", "", target.split()[0])
        elif named:
            yield _normal(named[1]), None


def _cargo_paths(
    data: dict[str, Any], crate: str, above: list[tuple[str, dict[str, Any]]]
) -> Iterator[tuple[str, str]]:
    """(the folder it's relative to, the path) of each path dependency, one taken from the workspace included."""
    tables = [data.get(name) for name in CARGO_TABLES]
    tables += [_table(target).get(name) for target in _table(data, "target").values() for name in CARGO_TABLES]
    where, workspace = above[0] if above else (crate, {})
    inherited = _table(workspace, "workspace", "dependencies")
    for table in tables:
        for key, value in table.items() if isinstance(table, dict) else []:
            folder = crate
            if isinstance(value, dict) and value.get("workspace") is True:
                folder, value = where, inherited.get(key)
            if isinstance(value, dict) and isinstance(value.get("path"), str):
                yield folder, value["path"]


# --- the rule --------------------------------------------------------------------------------------------------------


def _tracked_files(root: Path) -> list[str]:
    """Tracked files. Inside a git checkout ask git; in a copy of the staged tree (no .git) every file is staged."""
    if (root / ".git").exists():
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
        return [name for name in out.stdout.decode("utf-8", errors="surrogateescape").split("\0") if name]
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in SKIP_DIRS]
        found += [(Path(folder) / name).relative_to(root).as_posix() for name in names]
    return found


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _python(folder: Path, *, any_pyproject: bool) -> bool:
    """Whether `folder` holds a Python project: a `[project]` or `[tool.poetry]` table (or, for a listed folder, any
    `pyproject.toml`), a `poetry.lock`, a `requirements.txt` or a `setup.py`."""
    if any_pyproject and (folder / "pyproject.toml").is_file():
        return True
    pyproject = _toml(folder / "pyproject.toml")
    tool = pyproject.get("tool")
    if isinstance(pyproject.get("project"), dict) or (isinstance(tool, dict) and isinstance(tool.get("poetry"), dict)):
        return True
    return any((folder / name).is_file() for name in ("poetry.lock", "requirements.txt", "setup.py"))


def _cargo_members(root: Path) -> list[str]:
    """The folders of the root Cargo workspace's member crates: `[workspace] members` (globs) less `exclude`."""
    workspace = _toml(root / "Cargo.toml").get("workspace")
    if not isinstance(workspace, dict):
        return []

    def folders(key: str) -> set[str]:
        globs = workspace.get(key, [])
        found = set()
        for glob in globs if isinstance(globs, list) else []:
            pattern = glob.strip("/") if isinstance(glob, str) else ""
            if pattern in ("", ".") or ".." in pattern.split("/"):
                continue
            try:
                paths = list(root.glob(pattern))
            except (ValueError, NotImplementedError):  # a pattern Path.glob doesn't take: no member from it
                continue
            for path in paths:
                if (path / "Cargo.toml").is_file() and path != root:
                    found.add(path.relative_to(root).as_posix())
        return found

    return sorted(folders("members") - folders("exclude"))


def _root_project(root: Path, listed: list[str] | None = None) -> str | None:
    """The stack of the project the root holds for CI, or None: a Python project CI installs (a uv workspace's root
    without a `[project]` table holds none), else a Go module, else a Cargo package, or a Cargo workspace with a
    member that isn't listed (a workspace whose members are all listed has no jobs of its own)."""
    if _python(root, any_pyproject=False):
        return "python"
    if (root / "go.mod").is_file():
        return "go"
    manifest = _toml(root / "Cargo.toml")
    if isinstance(manifest.get("package"), dict):
        return "rust"
    if any(member not in (listed or []) for member in _cargo_members(root)):
        return "rust"
    return None


def _names(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _crossings(root: Path) -> list[str]:
    try:
        recorded = tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8")).get("projects")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        recorded = None
    recorded = recorded if isinstance(recorded, dict) else {}
    listed = _names(recorded.get("listed"))
    projects = [*(["."] if _root_project(root, listed) else []), *listed]
    found = crossings(root, projects, _names(recorded.get("shared")), _tracked_files(root))
    return [f"{one.project} uses {one.other} ({one.where})" for one in found]


def test_no_project_uses_anothers_code():
    assert _crossings(ROOT) == []


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


LISTED = '[projects]\nlisted = ["common", "services/api", "services/web"]\n'


def test_python_projects(tmp_path: Path):
    root = _write(tmp_path, {
        ".swerepo.toml": LISTED,
        "common/pyproject.toml": '[project]\nname = "common"\n',
        "services/web/pyproject.toml": '[project]\nname = "web"\n',
        "services/api/pyproject.toml": '[project]\nname = "api"\ndependencies = ["common"]\n'
                                       '[tool.uv.sources]\ncommon = { path = "../../common" }\n',
    })  # fmt: skip
    assert _crossings(root) == ["services/api uses common (services/api/pyproject.toml)"]
    _write(root, {".swerepo.toml": LISTED + 'shared = ["common"]\n'})
    assert _crossings(root) == []
    _write(root, {"services/web/requirements.txt": "-e ../api\n"})
    assert _crossings(root) == ["services/web uses services/api (services/web/requirements.txt)"]


def test_go_modules(tmp_path: Path):
    root = _write(tmp_path, {
        ".swerepo.toml": LISTED,
        "services/api/go.mod": "module example.com/api\n",
        "services/web/go.mod": "module example.com/web\n",
        "services/web/main.go": 'package main\n\nimport "fmt" // example.com/api\n',
    })  # fmt: skip
    assert _crossings(root) == []
    _write(root, {"services/web/main.go": 'package main\n\nimport (\n\tstore "example.com/api/store"\n)\n'})
    assert _crossings(root) == ["services/web uses services/api (services/web/main.go)"]


def test_rust_crates(tmp_path: Path):
    root = _write(tmp_path, {
        ".swerepo.toml": LISTED,
        "Cargo.toml": '[workspace]\nmembers = ["services/*"]\n'
                      '[workspace.dependencies]\napi = { path = "services/api" }\n',
        "services/api/Cargo.toml": '[package]\nname = "api"\n',
        "services/web/Cargo.toml": '[package]\nname = "web"\n',
    })  # fmt: skip
    assert _crossings(root) == []
    _write(root, {"services/web/Cargo.toml": '[package]\nname = "web"\n[dependencies]\napi = { workspace = true }\n'})
    assert _crossings(root) == ["services/web uses services/api (services/web/Cargo.toml)"]
