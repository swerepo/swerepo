"""Hygiene rule (SWERepo, hygiene/service-boundaries@2): no project of this repository uses another's code, unless that
other is a shared package.

The projects are the folders in `.swerepo.toml`'s `[projects] listed`, and the root when it holds a project of its own;
the shared ones are in `[projects] shared`. What counts as using another's code, read from the tracked files:

- Python: a requirement of `pyproject.toml` (its `[project]`, optional and group dependencies, build requirements, uv's
  sources and Poetry's tables) or of a `requirements*.txt` that leads to another project by path, `file:` URL or uv
  workspace, or a pytest `pythonpath` entry that lands in one;
- Go: an import of another project's module, outside `vendor/` and `testdata/`;
- Rust: a `path` dependency on another project, one inherited from a workspace included;
- TypeScript and JavaScript: a dependency in `package.json` on another project's package of the same npm or pnpm
  workspace, or by a path; a `tsconfig*.json` whose `paths`, `references` or `extends` lead into another project; an
  import, `export ... from`, `import()` or `require()` by a path into one.

A member of a Cargo, uv, npm or pnpm workspace that isn't listed counts as its workspace's: what it uses is checked,
and the workspace's other members may use it. A shared package that uses a project that isn't shared counts too. It
can't see a shared database table, a call to another service's internal endpoint, or an import by an alias or a package
name that no `package.json` declares: those stay with review. Standard library and pytest only.
"""

from __future__ import annotations

import configparser
import fnmatch
import functools
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}

# --- the reading, the same as SWERepo's own (swerepo/globs.py, detect.py, node.py and boundaries.py) ----------------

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
MANIFEST = "package.json"
PNPM_WORKSPACE = "pnpm-workspace.yaml"
NPMRC = ".npmrc"
MANAGERS = ("npm", "pnpm")
UNSUPPORTED_MANAGERS = ("yarn", "bun")
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}  # fmt: skip
SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_PROJECT_FILES = frozenset({MANIFEST, "pyproject.toml", "setup.py", "go.mod", "Cargo.toml"})


@dataclass(frozen=True)
class Glob:
    text: str
    parts: tuple[str, ...] = field(init=False)
    segments: tuple[re.Pattern[str] | None, ...] = field(init=False)  # None for `**`

    def __post_init__(self) -> None:
        parts: list[str] = []
        for part in self.text.replace("\\", "/").split("/"):
            if part in ("", "."):
                continue
            if part == "**" and parts and parts[-1] == "**":
                continue  # `**/**` is `**`
            parts.append(part)
        object.__setattr__(self, "parts", tuple(parts))
        # one folder name each: fnmatch's own translation (atomic, so no backtracking), never across a `/`
        segments = tuple(None if p == "**" else re.compile(fnmatch.translate(p)) for p in parts)
        object.__setattr__(self, "segments", segments)

    def _closure(self, states: set[int]) -> set[int]:
        done = set(states)
        for state in sorted(states):
            while state < len(self.parts) and self.parts[state] == "**":
                state += 1
                done.add(state)
        return done

    def matches(self, path: str, *, contents: bool = False) -> bool:
        """Whether `path` (repository-relative, `/`-separated) matches. `contents`: a glob naming a folder also
        matches everything inside it, as `[privacy] allow_paths` reads it."""
        if not self.parts:
            return False
        end = len(self.parts)
        states = self._closure({0})
        for name in [p for p in path.split("/") if p not in ("", ".")]:
            if contents and end in states:
                return True
            moved: set[int] = set()
            for state in states:
                if state == end:
                    continue
                pattern = self.segments[state]
                if pattern is None:
                    moved.add(state)  # `**` takes this folder and stays
                elif pattern.fullmatch(name):
                    moved.add(state + 1)
            states = self._closure(moved)
            if not states:
                return False
        return end in states


def _paths(table: dict[str, Any], key: str) -> list[str]:
    found = table.get(key, [])
    return (
        [g.strip("/") for g in found if isinstance(g, str) and g.strip("/") and not g.startswith("/")]
        if isinstance(found, list)
        else []
    )


def _excluded(workspace: dict[str, Any], member: str) -> bool:
    excluded = _paths(workspace, "exclude")
    return any(member == e or member.startswith(e + "/") or Glob(e).matches(member) for e in excluded)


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


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


_JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', re.DOTALL)
_TRAILING_COMMA = re.compile(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', re.DOTALL)


def read_jsonc(text: str) -> Any:
    """JSON with comments and trailing commas, as `tsconfig.json` allows; None when it still isn't JSON. Strings are
    taken whole first: `"@orders/*"` holds what looks like the start of a comment (review P14-D04)."""
    bare = _JSONC.sub(lambda m: m[0] if m[0].startswith('"') else " ", text.removeprefix("\ufeff"))
    try:
        return json.loads(_TRAILING_COMMA.sub(lambda m: m[1] or "", bare))
    except ValueError:
        return None


def manifest(root: Path, folder: str = ".") -> dict[str, Any]:
    """The folder's `package.json`, or {} when it has none that holds an object."""
    try:
        data = json.loads(_text(root / folder / MANIFEST))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def scripts(data: dict[str, Any]) -> dict[str, str]:
    return {name: text for name, text in _table(data, "scripts").items() if isinstance(text, str) and text.strip()}


def packages(data: dict[str, Any]) -> set[str]:
    """The packages an install of the project brings: its own lists, peers left out."""
    return {name for key in ("dependencies", "devDependencies", "optionalDependencies") for name in _table(data, key)}


def _is_source(name: str) -> bool:
    """A JavaScript or TypeScript file that isn't a tool's settings: `commitlint.config.js` and `.eslintrc.cjs` don't
    make a repository a Node project (review P14-D03)."""
    path = PurePosixPath(name)
    return path.suffix in SOURCES and not path.name.startswith(".") and not path.stem.endswith(".config")


def own_sources(files: Iterable[str], folder: str = ".", tests: bool = False) -> list[str]:
    """The folder's own source files: none of another project's below it, nor those of scripts, examples or, unless
    asked for, `tests`."""
    beside = NON_PROJECT_DIRS - {"test", "tests"} if tests else NON_PROJECT_DIRS
    files = list(files)
    prefix = "" if folder == "." else f"{folder}/"
    others = {
        PurePosixPath(name).parent.as_posix()
        for name in files
        if name.startswith(prefix) and PurePosixPath(name).name in _PROJECT_FILES
    } - {folder}
    found = []
    for name in files:
        if not name.startswith(prefix) or not _is_source(name):
            continue
        if beside.intersection(PurePosixPath(name[len(prefix) :]).parts[:-1]):
            continue
        if not any(parent.as_posix() in others for parent in PurePosixPath(name).parents):
            found.append(name)
    return found


def only_tools(root: Path, files: Iterable[str]) -> bool:
    """Whether the root's `package.json` only holds the repository's tools (prettier, commit hooks), so it isn't a
    project: no workspace, nothing to test, start or build, nothing it offers, and no source of its own (P14-D03)."""
    data = manifest(root)
    if patterns(root, ".") != []:  # a workspace, or one that can't be read
        return False
    if own_test_script(data) or {"start", "build"} & scripts(data).keys():
        return False
    if any(data.get(key) for key in ("main", "bin", "exports")) or packages(data) & {"vitest", "jest"}:
        return False
    return not own_sources(files)


def root_project(root: Path, files: Iterable[str], listed: Iterable[str] = (), skipped: Iterable[str] = ()) -> bool:
    """Whether the root holds a Node project CI can run: a `package.json` that isn't tools only, with npm or pnpm, and
    work of its own beside its workspace's listed members."""
    files = list(files)
    if not (root / MANIFEST).is_file() or only_tools(root, files) or manager(root, ".", files)[0] is None:
        return False
    return has_own_work(root, ".", listed, files, skipped)


def _scalar(text: str) -> str | None:
    """One YAML string on its line, quoted or not, a comment after it left out; None for anything else."""
    text = text.strip()
    if quoted := re.fullmatch(r"'((?:[^']|'')*)'\s*(?:#.*)?", text):
        return quoted[1].replace("''", "'")
    if quoted := re.fullmatch(r'"([^"\\]*)"\s*(?:#.*)?', text):
        return quoted[1]
    bare = re.split(r"\s#", text, maxsplit=1)[0].strip()
    # YAML's own marks (a tag, an alias, a list, a map) aren't plain strings: `- !**/test/**` must be quoted
    return bare if bare and bare[0] not in "'\"!&*[]{}|>%@`#," and ": " not in bare and bare[-1] != ":" else None


_FLOW_ITEM = re.compile(r"""\s*('(?:[^']|'')*'|"[^"\\]*"|[^,'"\[\]{}]+)\s*(?:,|$)""")


def pnpm_packages(text: str) -> list[str] | None:
    """`packages:` of a `pnpm-workspace.yaml`: a list of strings, one a line or `[...]` on one. [] without the key,
    None when it holds anything else. Every other key is passed over (SWERepo has no YAML parser)."""
    lines = iter(text.splitlines())
    for line in lines:
        if key := re.match(r"""(?:packages|'packages'|"packages")\s*:(?=\s|$)(.*)""", line):
            break
    else:
        return []
    found: list[str] = []
    rest = "" if key[1].strip().startswith("#") else key[1].strip()
    if rest:
        flow = re.fullmatch(r"\[(.*)\]\s*(?:#.*)?", rest)
        at, inner = 0, flow[1].strip() if flow else ""
        while flow and at < len(inner):
            item = _FLOW_ITEM.match(inner, at)
            value = _scalar(item[1]) if item else None
            if item is None or value is None:
                return None
            found.append(value)
            at = item.end()
        return found if flow else None
    for line in lines:
        bare = line.strip()
        if not bare or bare.startswith("#"):
            continue
        if item := re.match(r"\s*-\s+(.*)", line):
            value = _scalar(item[1])
            if value is None:
                return None
            found.append(value)
        elif line[0].isspace() or bare == "-":
            return None
        else:
            break  # the next key
    return found


def _uses_pnpm(root: Path, folder: str) -> bool:
    """Whether `folder` would be pnpm's workspace, where only `pnpm-workspace.yaml` names members, or npm's."""
    named = _named_manager(manifest(root, folder))
    if named is not None:
        return named == "pnpm"
    base = root / folder
    if (base / "pnpm-lock.yaml").is_file():
        return True
    return (base / PNPM_WORKSPACE).is_file() and not any((base / name).is_file() for name in LOCKS)


_LINKS = re.compile(r"^\s*(?:link-workspace-packages\s*=|linkWorkspacePackages:)\s*['\"]?(\w+)", re.MULTILINE)


_Version = tuple[int, int, int]
_END: _Version = (10**6, 0, 0)
_PART = r"(\d+|[xX*])"
_PARTIAL = rf"[vV=]?\s*{_PART}(?:\.{_PART})?(?:\.{_PART})?(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
_COMPARATOR = re.compile(rf"(\^|~>?|>=|<=|>|<|)\s*{_PARTIAL}(?=\s|$)")
_HYPHEN = re.compile(rf"{_PARTIAL}\s+-\s+{_PARTIAL}")


def _bounds(parts: Iterable[str | None]) -> tuple[_Version, _Version]:
    """The first version a partial one covers, and the first after it: `22.4` is 22.4.0 up to 22.5.0."""
    numbers: list[int] = []
    for part in parts:
        if part is None or not part.isdigit():
            break
        numbers.append(int(part))
    if not numbers:
        return (0, 0, 0), _END
    low = [*numbers, 0, 0]
    high = [*numbers[:-1], numbers[-1] + 1, 0, 0]
    return (low[0], low[1], low[2]), (high[0], high[1], high[2])


def _comparator(op: str, parts: tuple[str | None, ...]) -> tuple[_Version, _Version]:
    low, high = _bounds(parts)
    if op == ">=":
        return low, _END
    if op == ">":
        return high, _END
    if op == "<":
        return (0, 0, 0), low
    if op == "<=":
        return (0, 0, 0), high
    if op == "^" and high != _END:  # up to the next of its first part above 0, or of the last one given
        first = next((i for i, number in enumerate(low) if number), None)
        return low, high if first is None else _bounds([str(number) for number in low[: first + 1]])[1]
    if op.startswith("~") and high != _END:
        return low, _bounds(parts[:2])[1]
    return low, high


def _allows(alternative: str) -> tuple[_Version, _Version] | None:
    """What one side of `||` allows, as [first, end); None when it can't be read."""
    text = alternative.strip()
    if hyphen := _HYPHEN.fullmatch(text):
        return _bounds(hyphen.groups()[:3])[0], _bounds(hyphen.groups()[3:])[1]
    low, high, at = (0, 0, 0), _END, 0
    while at < len(text):
        match = _COMPARATOR.match(text, at)
        if match is None:
            return None
        one = _comparator(match[1], match.groups()[1:])
        low, high = max(low, one[0]), min(high, one[1])
        at = match.end()
        while at < len(text) and text[at].isspace():
            at += 1
    return low, high


def _pnpm_major(root: Path, workspace: str) -> int | None:
    """The major version of the pnpm `packageManager` names, or None."""
    named = manifest(root, workspace).get("packageManager")
    version = re.match(r"\s*pnpm@(\d+)", named) if isinstance(named, str) else None
    return int(version[1]) if version else None


def _meets(version: Any, wanted: str, pnpm: bool) -> bool:
    """Whether a workspace's package at `version` is one a plain `wanted` asks for, as npm and pnpm decide it (tried
    with npm 11 and pnpm 12): any for none or `*`; for a tag such as `latest`, pnpm's own and never npm's; else one in
    the range, a pre-release only where the range names one of the same version."""
    wanted = wanted.strip()
    if wanted in ("", "*") or wanted.startswith("catalog:"):
        return True
    ranges = [_allows(part) for part in wanted.split("||")]
    if None in ranges:
        return pnpm
    own = re.fullmatch(r"[v=\s]*(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?(?:\+\S*)?\s*", str(version))
    if own is None or (own[4] and f"{own[1]}.{own[2]}.{own[3]}-" not in wanted):
        return False
    number = (int(own[1]), int(own[2]), int(own[3]))
    return any(low <= number < high for low, high in filter(None, ranges))


def own_package(root: Path, workspace: str, name: str, spec: str, names: dict[str, str]) -> str | None:
    """The folder of the workspace's package (`names`: each one's folder, by name) that a dependency without a path is
    on, or None for one from elsewhere. One function for the builds, the new-dependency rule and the boundaries."""
    alias = re.fullmatch(r"workspace:(@?[^@]+)@.*", spec)
    folder = names.get(alias[1] if alias else name)
    if folder is None or spec.startswith("workspace:"):
        return folder
    if re.search(r"[:/]", spec.removeprefix("catalog:")) or not links_members(root, workspace):
        return None
    return folder if _meets(manifest(root, folder).get("version"), spec, _uses_pnpm(root, workspace)) else None


def own_path(spec: str) -> str | None:
    """The path a dependency is on, relative to its package, or None: `../ui` is one without `file:` too."""
    path = re.fullmatch(r"(?:(?:file|link|workspace):)?(\.{1,2}(?:/.*)?|/.*)|(?:file|link):(.+)", spec)
    return (path[1] or path[2]) if path else None


def links_members(root: Path, workspace: str) -> bool:
    """Whether a member's name with a plain version is the workspace's own package: always with npm; with pnpm only when
    its settings say so, or before pnpm 9. Else it comes from the registry (review P14-F04). From pnpm 11 on, `.npmrc`
    only holds what signs in."""
    if not _uses_pnpm(root, workspace):
        return True
    major = _pnpm_major(root, workspace)
    for name in (PNPM_WORKSPACE, NPMRC) if major is None or major < 11 else (PNPM_WORKSPACE,):
        if said := _LINKS.findall(_text(root / workspace / name)):
            return said[-1] in ("true", "deep")
    return major is not None and major < 9


def _braces(pattern: str) -> list[str]:
    """`{apps,packages}/*` as one pattern for each."""
    group = re.search(r"\{([^{}]*)\}", pattern)
    if group is None:
        return [pattern]
    ends = _braces(pattern[group.end() :])
    return [pattern[: group.start()] + one + end for one in group[1].split(",") for end in ends]


def patterns(root: Path, folder: str) -> list[str] | None:
    """The member patterns of the workspace in `folder`, exclusions (`!…`) included: [] when it holds none, None when
    they can't be read (anything but a list of plain patterns inside the folder)."""
    if _uses_pnpm(root, folder):
        found: Any = pnpm_packages(_text(root / folder / PNPM_WORKSPACE))
    else:
        found = manifest(root, folder).get("workspaces", [])
        found = found.get("packages", []) if isinstance(found, dict) else found
    if not isinstance(found, list) or not all(isinstance(one, str) for one in found):
        return None
    read: list[str] = []
    for one in found:
        mark, bare = ("!", one[1:]) if one.startswith("!") else ("", one)
        if bare.startswith("/") or ".." in bare.split("/") or re.search(r"[()\\]", bare):
            return None
        read += [mark + plain for plain in _braces(bare)]
    return read


def _takes(root: Path, workspace: str, member: str) -> bool:
    """Whether the workspace's patterns take `member` (a folder below it). npm reads them in order, the last one that
    matches deciding; pnpm leaves out whatever any exclusion names."""
    parts = member.split("/")
    if "node_modules" in parts:
        return False
    pnpm, taken = _uses_pnpm(root, workspace), False
    for one in patterns(root, workspace) or []:
        glob = Glob(one.removeprefix("!"))
        hidden = any(part.startswith(".") for part in parts) and not any(p.startswith(".") for p in glob.parts)
        if hidden or not glob.matches(member):
            continue
        if one.startswith("!") and pnpm:
            return False
        taken = not one.startswith("!")
    return taken


def workspace_of(root: Path, folder: str) -> str | None:
    """The folder of the npm or pnpm workspace that has the package in `folder` as a member ("." for the root), or
    None: the nearest one above it decides, and a workspace's own root is never a member."""
    if folder in ("", ".") or not (root / folder / MANIFEST).is_file() or patterns(root, folder):
        return None
    for parent in PurePosixPath(folder).parents:
        where = parent.as_posix()
        if patterns(root, where):
            member = folder if where == "." else folder[len(where) + 1 :]
            return where if _takes(root, where, member) else None
    return None


def workspace_members(root: Path, workspace: str, files: Iterable[str]) -> list[str]:
    """The folders of the workspace's members, in order, from the repository's listing."""
    if not patterns(root, workspace):
        return []
    prefix = "" if workspace == "." else f"{workspace}/"
    folders = {name.rpartition("/")[0] for name in files if name.startswith(prefix) and name.endswith(f"/{MANIFEST}")}
    return [folder for folder in sorted(folders - {workspace}) if workspace_of(root, folder) == workspace]


def has_code(files: Iterable[str], folder: str) -> bool:
    """Whether a member has JavaScript or TypeScript to check, tests alone included: shared settings, or types alone,
    aren't."""
    return any(not re.search(r"\.d\.[cm]?ts$", name) for name in own_sources(files, folder, tests=True))


def _left(root: Path, workspace: str, listed: Iterable[str], files: list[str], skipped: Iterable[str]) -> list[str]:
    """The members the workspace's own jobs check once others are listed: neither listed nor recorded as not covered,
    with code, and in a folder a workflow can name (`unwritable` has the others)."""
    out = {*listed, *skipped}
    members = workspace_members(root, workspace, files)
    return [m for m in members if m not in out and valid_member(m) and has_code(files, m)]


def has_own_work(
    root: Path, folder: str, listed: Iterable[str], files: Iterable[str], skipped: Iterable[str] = ()
) -> bool:
    """Whether the Node project in `folder` has jobs of its own (review P14-D12): always, but for a workspace with
    listed members, whose jobs are the other members'. One function for CI, Helm and the hygiene rules."""
    files, listed = list(files), list(listed)
    if not set(workspace_members(root, folder, files)) & set(listed):
        return True
    return bool(_left(root, folder, listed, files, skipped))


def _named_manager(data: dict[str, Any]) -> str | None:
    """The manager `packageManager` or `devEngines.packageManager` names; the first one when it lists several."""
    named = data.get("packageManager")
    if isinstance(named, str) and named.strip():
        return named.partition("@")[0].strip()
    wanted = _table(data, "devEngines").get("packageManager")
    for entry in wanted if isinstance(wanted, list) else [wanted]:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            return entry["name"]
    return None


def _unsupported(folder: str, name: str) -> str:
    shown = name if name in UNSUPPORTED_MANAGERS else "another package manager"  # never the file's own text
    subject = "the root's package.json" if folder == "." else f"{folder}/"
    return (f"{subject} uses {shown}, and SWERepo supports npm and pnpm, so it gets no jobs: record it under "
            "[projects] not_covered in .swerepo.toml, or name its own workflow's checks under [github] "
            "extra_required_checks")  # fmt: skip


def manager(root: Path, folder: str, files: Iterable[str]) -> tuple[str | None, str]:
    """(npm or pnpm, ""), or (None, why CI can't run the project). `files`: the repository's listing, so a lock file
    git ignores doesn't count. A workspace member's is its workspace's, which installs them all."""
    present = set(files)
    folder = workspace_of(root, folder) or folder
    named = _named_manager(manifest(root, folder))
    if named is not None:
        return (named, "") if named in MANAGERS else (None, _unsupported(folder, named))
    locks = [name for name in LOCKS if _join(folder, name) in present]
    found = list(dict.fromkeys(LOCKS[name] for name in locks))
    if len(found) > 1:
        where = "the root" if folder == "." else f"{folder}/"
        return None, (f"{where} has {' and '.join(locks)}, so it gets no jobs: remove the one its package manager "
                      "doesn't write, or name the manager in package.json's packageManager")  # fmt: skip
    if found and found[0] not in MANAGERS:
        return None, _unsupported(folder, found[0])
    # with no lock file yet, a pnpm-workspace.yaml says pnpm: npm can't install a `workspace:` package
    return (found[0] if found else "pnpm" if _uses_pnpm(root, folder) else "npm"), ""


def own_test_script(data: dict[str, Any]) -> str:
    """The project's own `test` script, or "" for none or the one `npm init` writes, which only fails."""
    text = scripts(data).get("test", "")
    return "" if "no test specified" in text else text


def valid_member(folder: str) -> bool:
    """A workspace member's folder SWERepo can write into a workflow and a command: plain names, `@scope/` included."""
    plain = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@-]*", folder)
    return bool(plain) and all(part not in ("", ".", "..") for part in folder.split("/"))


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
        for path in kept:
            folder, _, name = path.rpartition("/")
            folder = folder or "."
            if name == "package.json":
                paths = _node_dependencies(self.root, homes[folder], folder, names.get(homes[folder], {}))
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


def _node_dependencies(root: Path, home: str, folder: str, names: dict[str, str]) -> Iterator[tuple[str, str]]:
    """(the folder it's relative to, the path) of each dependency of a `package.json`, in any of its lists, on a
    package of its workspace (`home`, with its packages' `names`) or by a path."""
    data = manifest(root, folder)
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, spec in _table(data, key).items():
            if not isinstance(spec, str):
                continue
            if path := own_path(spec):
                yield folder, path
            elif used := own_package(root, home, name, spec, names):
                yield ".", used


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


def _root_project(root: Path, listed: list[str] | None = None, skipped: list[str] | None = None) -> str | None:
    """The stack of the project the root holds for CI, or None: a Python project CI installs (a uv workspace's root
    without a `[project]` table holds none), else a Go module, else a Cargo package, or a Cargo workspace with a
    member that isn't listed (a workspace whose members are all listed has no jobs of its own), else a Node project
    with npm or pnpm that holds more than the repository's tools and, as a workspace, has work beside its listed
    members and those recorded as not covered (`skipped`)."""
    if _python(root, any_pyproject=False):
        return "python"
    if (root / "go.mod").is_file():
        return "go"
    manifest = _toml(root / "Cargo.toml")
    if isinstance(manifest.get("package"), dict):
        return "rust"
    if any(member not in (listed or []) for member in _cargo_members(root)):
        return "rust"
    return "node" if root_project(root, _tracked_files(root), listed or [], skipped or []) else None


def _names(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _crossings(root: Path) -> list[str]:
    try:
        recorded = tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8")).get("projects")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        recorded = None
    recorded = recorded if isinstance(recorded, dict) else {}
    listed = _names(recorded.get("listed"))
    projects = [*(["."] if _root_project(root, listed, _names(recorded.get("not_covered"))) else []), *listed]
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


NODE = {
    ".swerepo.toml": '[projects]\nlisted = ["services/api", "services/web"]\n',
    "package.json": '{"workspaces": ["services/*", "packages/*"]}',
    "services/api/package.json": '{"name": "@shop/api"}',
    "services/web/package.json": '{"name": "@shop/web"}',
    "packages/common/package.json": '{"name": "@shop/common"}',
}


@pytest.mark.parametrize(("name", "text"), [
    ("package.json", '{"name": "@shop/web", "dependencies": {"@shop/api": "*"}}'),
    ("package.json", '{"devDependencies": {"api": "file:../api"}}'),
    ("tsconfig.json", '{"compilerOptions": {"paths": {"@api/*": ["../api/src/*"]}}, /* all */ }'),
    ("tsconfig.json", '{"references": [{"path": "../api"}]}'),
    ("tsconfig.json", '{"extends": "../api/tsconfig.json"}'),
    ("src/a.ts", 'import type { Order } from "../../api/src/order"\n'),
    ("src/a.js", "const load = () => import('../../api/src/order.js')\n"),
])  # fmt: skip
def test_node_projects(tmp_path: Path, name: str, text: str):
    assert _crossings(_write(tmp_path, NODE)) == []
    _write(tmp_path, {f"services/web/{name}": text})
    assert _crossings(tmp_path) == [f"services/web uses services/api (services/web/{name})"]


def test_a_member_nobody_listed(tmp_path: Path):
    root = _write(tmp_path, {**NODE, "services/web/src/a.ts": 'import "../../../packages/common/src/b"\n'})
    assert _crossings(root) == []  # what the workspace is for
    _write(root, {"packages/common/src/b.ts": '// import "../../../services/web"\nimport "../../../services/api/x"\n'})
    assert _crossings(root) == [". uses services/api (packages/common/src/b.ts)"]
