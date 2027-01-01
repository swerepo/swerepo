"""Which projects of a repository use another's code (ADR-20261223-8c26, review P13-D, change B; ADR-20261226-1e88,
change F).

In CI each project is installed and tested on its own, so what it uses of another has to be declared where a file says
so: a manifest in Python and Rust, an import in Go (a `go.work` lets a module use another with nothing in its
`go.mod`), and in TypeScript and JavaScript a manifest, a `tsconfig.json` or an import by path. A use of a shared
package (`[projects] shared`) is fine; a shared package using a service isn't. A shared table, or a call to an internal
endpoint, can't be read from files: that stays with the working rules and review.

The hygiene rule `hygiene/service-boundaries@2` carries this reading, and what it takes from `node`, `detect` and
`globs`, word for word: nothing here may need more than the standard library. Only reads.
"""

from __future__ import annotations

import configparser
import functools
import os
import re
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swerepo.detect import cargo_member_folders
from swerepo.globs import Glob
from swerepo.node import SOURCES, links_members, manifest, read_jsonc, workspace_of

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
_BUILT = frozenset({"node_modules", "dist", "build", "coverage"})
# a string that could be an import by path, and the pieces of a source file
_RELATIVE = re.compile(r"""["'`](\.{1,2}(?:/[^"'`\n]*)?)["'`]""")
_NODE_TOKEN = re.compile(
    r"""\s+|//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|\.?[\w$]+|.""", re.DOTALL
)
_NODE_REGEX = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/\w*")
_SETTINGS = re.compile(r"^\.|\.(?:config|base|shared|preset|setup|workspace|json)(?:\.|$)")
_ROOT_VARIABLE = re.compile(r"^/?(?:\$\{PROJECT_ROOT\}|\{root:uri\})/?")
_RULES = (".seamspec/", "tests/seamspec/")  # SeamSpec's rules, kept at the root whatever project they test


@dataclass(frozen=True, order=True)
class Crossing:
    project: str  # the one using the other's code; "." for the repository's root
    other: str
    where: str  # the file that says so, repository-relative


def crossings(root: Path, projects: Iterable[str], shared: Iterable[str], files: Iterable[str]) -> list[Crossing]:
    """Each project of `projects` ("." for the root's) using another that isn't in `shared`, with the first file that
    says so. `files`: the repository's files, relative to `root`."""
    repo = Uses(root, list(projects), list(files))
    if len(repo.projects) < 2:
        return []
    allowed = set(shared)
    found: dict[tuple[str, str], str] = {}
    for project, other, where in (*repo.python(), *repo.go(), *repo.rust(), *repo.node()):
        if other is not None and other != project and other not in allowed:
            found.setdefault((project, other), where)
    return sorted(Crossing(project, other, where) for (project, other), where in found.items())


def unread_before(root: Path, listed: Iterable[str], files: Iterable[str]) -> list[str]:
    """The workspaces' members nobody listed that `hygiene/service-boundaries@1` never read: those in no listed
    project's folder, and every Python one."""
    repo = Uses(root, list(listed), list(files))
    return [f for f in repo.unlisted if repo.owner(f) is None or repo.holds(f"{f}/pyproject.toml")]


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

    def resolve(self, folder: str, target: str) -> str | None:
        """Where a path or `file:` URL written in `folder` leads, repository-relative; None outside the repository."""
        target = _ROOT_VARIABLE.sub("", re.sub(r"^file:(?://(?:localhost)?(?=[/$\{]))?", "", target.strip()))
        if os.path.isabs(target):
            try:
                return Path(target).resolve().relative_to(self.root.resolve()).as_posix()
            except ValueError:
                return None
        return _join(folder, target)

    def leads_to(self, folder: str, target: str) -> str | None:
        """The project a path or `file:` URL written in `folder` leads to."""
        path = self.resolve(folder, target)
        return None if path is None else self.owner(path)

    # --- Python ----------------------------------------------------------------------------------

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
        for folder, held in [*self._above(project, "pyproject.toml", _uv_workspace), (project, data)]:
            for name, value in _table(held, "tool", "uv", "sources").items():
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


class Uses(Repository):
    """The repository read for `crossings`, with its workspaces (Cargo, uv, npm and pnpm). What a member nobody listed
    uses counts as its workspace's; using one from the same workspace is what the workspace is for (review P14-D04)."""

    @functools.cached_property
    def workspaces(self) -> dict[str, set[str]]:
        """The workspaces each member's folder is in, listed or not: found from the files, as a workspace may be no
        project itself (review P14-D13)."""
        found: dict[str, set[str]] = {}
        crates = [path.rpartition("/")[0] for path in self.files if path.endswith("/Cargo.toml")]
        cargo: dict[str, set[str]] = {}
        for path in self.files:
            folder, _, name = path.rpartition("/")
            workspace = None
            if not folder or "node_modules" in folder.split("/"):
                continue
            if name == "package.json":
                workspace = workspace_of(self.root, folder)
            elif name == "pyproject.toml":
                for above, data in self._above(folder, name, _uv_workspace):
                    workspace = above if _uv_takes(data, os.path.relpath(folder, above).replace(os.sep, "/")) else None
            elif name == "Cargo.toml" and "workspace" not in self.toml(path):
                for above, data in self._above(folder, name, _cargo_workspace):
                    if above not in cargo:
                        cargo[above] = cargo_member_folders(self._read, above, _table(data, "workspace"), crates)
                    workspace = above if folder in cargo[above] else None
            if workspace is not None:
                found.setdefault(folder, set()).add(workspace)
        return found

    def holds(self, path: str) -> bool:
        if path not in self._held:  # asked again for every import in a folder
            self._held[path] = super().holds(path)
        return self._held[path]

    @functools.cached_property
    def _held(self) -> dict[str, bool]:
        return {}

    def _read(self, path: str) -> str | None:
        return self.text(path) if self.holds(path) else None

    @functools.cached_property
    def unlisted(self) -> list[str]:
        """The workspaces' members that are no project of their own here."""
        return [folder for folder in sorted(self.workspaces) if folder not in self.projects]

    def package(self, path: str) -> str:
        """The folder of the package `path` is in: the nearest one around it with a manifest, else the root."""
        while path not in ("", "."):
            if any(self.holds(f"{path}/{name}") for name in MANIFESTS):
                return path
            path = path.rpartition("/")[0]
        return "."

    def user(self, folder: str) -> str | None:
        """The project that what's in `folder` counts as: its own; for a workspace's member nobody listed, the
        workspace's, or the member's own folder when the workspace is no project; else None."""
        owner = self.owner(folder)
        if owner is not None:
            return owner
        package = self.package(folder)
        around = sorted(self.workspaces.get(package, ()))
        return next((workspace for workspace in around if workspace in self.projects), package) if around else None

    def leads_to(self, folder: str, target: str) -> str | None:
        path = self.resolve(folder, target)
        if path is None or path == ".." or path.startswith("../"):
            return None
        owner, package = self.owner(path), self.package(path)
        if owner is not None and package not in self.projects:
            mine = self.package(folder)  # a member nobody listed: its own workspace's packages may use it
            if owner in self.workspaces.get(package, set()) & {mine, *self.workspaces.get(mine, ())}:
                return None
        return owner

    # --- Python ----------------------------------------------------------------------------------

    def python(self) -> Iterator[tuple[str, str | None, str]]:
        names = self.package_names()
        for folder in [*self.projects, *(f for f in self.unlisted if self.holds(f"{f}/pyproject.toml"))]:
            project = self.user(folder)
            if project is None:
                continue
            for _, other, where in self.python_declared(folder, names):
                yield project, other, where
            for where, path in self._pythonpath(folder, self.toml(_join(folder, "pyproject.toml"))):
                yield project, self.leads_to(folder, path), where

    # --- Go --------------------------------------------------------------------------------------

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
            project = self.user(crate)
            if project is None:
                continue
            data = self.toml(path)
            above = [(crate, data)] if "workspace" in data else self._above(crate, "Cargo.toml", _cargo_workspace)
            for folder, target in _cargo_paths(data, crate, above):
                yield project, self.leads_to(folder, target), path

    # --- TypeScript and JavaScript ---------------------------------------------------------------

    def node(self) -> Iterator[tuple[str, str | None, str]]:
        """By a `package.json`, a `tsconfig*.json` or an import (ADR-20261226-1e88, change F); installed and built
        folders are passed over, and so are SeamSpec's rules."""
        kept = [path for path in self.files if not (path.startswith(_RULES) or _BUILT & set(path.split("/")[:-1]))]
        homes, names = {}, {}  # each package's workspace, or its own folder; and each one's packages by name
        for path in kept:
            folder, _, name = path.rpartition("/")
            if name == "package.json":
                homes[folder or "."] = home = workspace_of(self.root, folder or ".") or folder or "."
                known = manifest(self.root, folder or ".").get("name")
                if isinstance(known, str):
                    names.setdefault(home, {}).setdefault(known, folder or ".")
        linked = {home for home in {*homes.values()} if links_members(self.root, home)}
        for path in kept:
            folder, _, name = path.rpartition("/")
            folder = folder or "."
            if name == "package.json":
                home, data = homes[folder], manifest(self.root, folder)
                paths = _node_dependencies(data, folder, names.get(home, {}), home in linked)
                read = (self.leads_to(where, target) for where, target in paths)
            elif re.fullmatch(r"tsconfig.*\.json", name):
                read = self._tsconfig(folder, read_jsonc(self.text(path)))
            elif name.endswith(SOURCES):
                read = self._imports(path, folder)
            else:
                continue
            project = self.user(folder)
            if project is not None:
                for other in read:
                    yield project, other, path

    def _tsconfig(self, folder: str, data: Any) -> Iterator[str | None]:
        """Where a tsconfig's `extends`, `references` and `paths` lead. The settings of a folder around this one are
        for all it holds; a workspace's own tsconfig, or one with no files but references into its folder, only lists
        projects; and a member may use its workspace's root (review P14-F06)."""
        extends = data.get("extends") if isinstance(data, dict) else None
        for target in extends if isinstance(extends, list) else [extends]:
            if isinstance(target, str) and target.startswith((".", "/")):
                other = self.leads_to(folder, target)
                if other is not None and not _around(other, folder):
                    yield other
        options = _table(data, "compilerOptions")
        base = options.get("baseUrl") if isinstance(options.get("baseUrl"), str) else "."
        targets = [os.path.join(base, target.partition("*")[0]) for listed in _table(options, "paths").values()
                   for target in (listed if isinstance(listed, list) else []) if isinstance(target, str)]  # fmt: skip
        references = data.get("references") if isinstance(data, dict) else None
        lists = isinstance(data, dict) and data.get("files") == [] and not data.get("include")
        for entry in references if isinstance(references, list) else []:
            target = entry.get("path") if isinstance(entry, dict) else None
            if isinstance(target, str) and not (lists and _around(folder, self.resolve(folder, target) or "..")):
                targets.append(target)
        for target in targets:
            path = self.resolve(folder, target)
            if path is None or folder in self.workspaces.get(self.package(path), ()):
                continue
            above = path not in self.projects or path in self.workspaces.get(self.package(folder), ())
            if not (_around(path, folder) and above):
                yield self.leads_to(folder, target)

    def _imports(self, path: str, folder: str) -> Iterator[str | None]:
        """Where a source file's imports by path lead, the file read in pieces only when a string in it leads into
        another project. Settings kept in a folder around this one (`../../eslint.config.js`) are for all it holds."""

        def other(target: str) -> str | None:
            found = self.leads_to(folder, target)
            if found is None or found == self.owner(folder):
                return None
            kept, _, name = (self.resolve(folder, target) or "").rpartition("/")
            return None if _around(kept or ".", folder) and _SETTINGS.search(name) else found

        text = self.text(path)
        if any(other(target) for target in _RELATIVE.findall(text)):
            yield from (other(target) for target in node_imports(text) if re.match(r"\.{1,2}(?:/|$)", target))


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


def node_imports(text: str) -> Iterator[str]:
    """What a TypeScript or JavaScript file imports: `import`, `export … from`, `import()` and `require()` of a literal
    string. Read in pieces, so one in a comment, a string or a regular expression doesn't count."""
    before, last, at = "", "", 0  # the two pieces before this one
    while at < len(text):
        piece = _NODE_TOKEN.match(text, at)
        if piece[0] == "/" and _starts_value(last):
            piece = _NODE_REGEX.match(text, at) or piece
        at, token = piece.end(), piece[0]
        if token.isspace() or token.startswith(("//", "/*")):
            continue
        if token[0] in "'\"`" and len(token) > 1 and "${" not in token:
            called = last == "(" and before in ("import", "require")
            if called or last in ("from", "import"):
                yield token[1:-1]
        before, last = last, token


def _starts_value(last: str) -> bool:
    """Whether a `/` after this piece starts a regular expression rather than divides."""
    return last == "" or last in "(,=:[!&|?{;+-*%>~^" or last in ("return", "typeof", "case", "of", "in")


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


def _uv_takes(data: dict[str, Any], member: str) -> bool:
    """Whether a uv workspace's `members` take a folder below it, and its `exclude` doesn't."""
    workspace = _table(data, "tool", "uv", "workspace")

    def named(key: str) -> bool:
        globs = workspace.get(key)
        globs = [g for g in globs if isinstance(g, str)] if isinstance(globs, list) else []
        return any(Glob(g).matches(member) for g in globs if not g.startswith("/"))

    return named("members") and not named("exclude")


def _cargo_workspace(data: dict[str, Any]) -> bool:
    return "workspace" in data


def _around(outer: str, folder: str) -> bool:
    """Whether `folder` is in `outer`, or is it."""
    return outer == "." or folder == outer or folder.startswith(f"{outer}/")


def _node_dependencies(
    data: dict[str, Any], folder: str, names: dict[str, str], linked: bool
) -> Iterator[tuple[str, str]]:
    """(the folder it's relative to, the path) of each dependency of a `package.json`, in any of its lists, on a
    package of its workspace (`names`) or by a path. A plain version is one of them only where the workspace's members
    are `linked`: pnpm takes it from the registry, unless told otherwise."""
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, spec in _table(data, key).items():
            if not isinstance(spec, str):
                continue
            alias = re.fullmatch(r"workspace:(@?[^@]+)@.*", spec)
            if path := re.fullmatch(r"(?:(?:file|link|workspace):)?(\.{1,2}(?:/.*)?|/.*)|(?:file|link):(.+)", spec):
                yield folder, path[1] or path[2]
            elif alias and alias[1] in names:
                yield ".", names[alias[1]]
            elif name in names and (spec.startswith("workspace:") or (linked and not re.search(r"[:/]", spec))):
                yield ".", names[name]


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
