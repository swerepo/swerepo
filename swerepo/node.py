"""TypeScript and JavaScript projects as their files describe them (ADR-20261226-1e88, review P14-D, changes A to C).

Read-only and standard library only: `package.json`, the lock files, `.nvmrc`, `tsconfig.json` and the tools' own
settings. Nothing here runs npm or a script. What CI runs is chosen from fixed lists (`CHECKS`), so no text from a
`package.json` reaches a workflow.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from swerepo.detect import NON_PROJECT_DIRS
from swerepo.globs import Glob

MANIFEST = "package.json"
PNPM_WORKSPACE = "pnpm-workspace.yaml"
NPMRC = ".npmrc"
MANAGERS = ("npm", "pnpm")
UNSUPPORTED_MANAGERS = ("yarn", "bun")
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}  # fmt: skip

# Node's lines still supported (2026-12-26), and the one a project that names none is tested on: the newest LTS
NODE_LINES = ("22", "24", "26")
NODE_PIN = "26"
_ENDED_LINES = ("25", "23", "21", "20", "19", "18", "17", "16", "14")  # newest first
NODE_FILES = (".nvmrc", ".node-version")

SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_PROJECT_FILES = frozenset({MANIFEST, "pyproject.toml", "setup.py", "go.mod", "Cargo.toml"})
_CODE = ("js", "mjs", "cjs", "ts", "mts", "cts")
CONFIGS = {
    "eslint": (
        *(f"eslint.config.{end}" for end in _CODE),
        *(f".eslintrc{end}" for end in ("", ".js", ".cjs", ".json", ".yml", ".yaml")),
    ),
    "prettier": (
        *(f".prettierrc{end}" for end in ("", ".json", ".json5", ".yml", ".yaml", ".toml")),
        *(f"{name}.{end}" for name in (".prettierrc", "prettier.config") for end in _CODE),
    ),
    "biome": ("biome.json", "biome.jsonc"),
}
_IN_MANIFEST = {"eslint": "eslintConfig", "prettier": "prettier"}  # settings kept in package.json itself
BIOME_PACKAGE = "@biomejs/biome"
BIOME_PIN = "2.6.12"  # the biome for a codebase with no linter; the same as ci/steps-node-lint-gradual's

KINDS = ("test", "lint", "format", "types")
SCRIPTS = {
    "test": ("test",),
    "lint": ("lint",),
    "format": ("format:check", "check:format", "prettier:check"),
    "types": ("typecheck", "type-check", "check-types"),
}
TOOLS = {  # what a job runs when the project has the tool and no script for it
    "tool:vitest": ("test", "vitest run"),
    "tool:jest": ("test", "jest --ci"),
    "tool:biome-lint": ("lint", "biome lint"),
    "tool:eslint": ("lint", "eslint ."),
    "tool:biome-format": ("format", "biome format"),
    "tool:prettier": ("format", "prettier --check ."),
    "tool:tsc": ("types", "tsc --noEmit"),
    "tool:tsc-build": ("types", "tsc -b --noEmit"),  # plain tsc passes on a broken project with references
    "tool:tsc-build-writes": ("types", "tsc -b"),  # before TypeScript 5.6, which refuses --noEmit there
}
PINNED_BIOME = "pinned:biome-lint"  # no linter of its own: biome at SWERepo's version
CHECKS = {
    **{f"script:{name}": kind for kind in KINDS for name in SCRIPTS[kind]},
    **{f"members:{name}": kind for kind in KINDS for name in SCRIPTS[kind]},  # each workspace member that has it
    **{token: kind for token, (kind, _) in TOOLS.items()},
    PINNED_BIOME: "lint",
}
TYPE_TOOLS = ("tool:tsc", "tool:tsc-build", "tool:tsc-build-writes")
OTHER_TYPECHECKS = ("vue", "svelte", "astro")  # plain tsc can't read their files


@dataclass(frozen=True)
class Found:
    """A Node project as its jobs need it. `manager` is None, with the `problem`, when CI can't run it."""

    manager: str | None
    problem: str = ""
    node: tuple[str, ...] = ()  # the lines tested, oldest first; () when `node_file` names one
    node_file: str = ""  # repository-relative: .nvmrc or .node-version
    lock: str = ""  # the committed lock file's name
    checks: tuple[str, ...] = ()  # from CHECKS, in the order the jobs run them
    notes: tuple[str, ...] = ()
    # A workspace (change C): the folder of the one this project is a member of; the packages built before its checks,
    # in order; and, for a workspace with listed members, the others with code, each with its own checks
    workspace: str = ""
    builds: tuple[str, ...] = ()
    members: tuple[tuple[str, tuple[str, ...]], ...] = ()


# --- files ---------------------------------------------------------------------------------------------------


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


def _holds_nothing(text: str) -> bool:
    """Whether a `package.json` is an empty object, however it is laid out."""
    return re.sub(r"\s", "", text) == "{}"


def _join(folder: str, name: str) -> str:
    return name if folder == "." else f"{folder}/{name}"


def _table(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def scripts(data: dict[str, Any]) -> dict[str, str]:
    return {name: text for name, text in _table(data, "scripts").items() if isinstance(text, str) and text.strip()}


def packages(data: dict[str, Any]) -> set[str]:
    """The packages an install of the project brings: its own lists, peers left out."""
    return {name for key in ("dependencies", "devDependencies", "optionalDependencies") for name in _table(data, key)}


def named_packages(data: dict[str, Any]) -> set[str]:
    """Every package `package.json` names, peers included, as SeamSpec looks for vitest."""
    return packages(data) | set(_table(data, "peerDependencies"))


def language(root: Path, folder: str = ".") -> str:
    return "TypeScript" if (root / folder / "tsconfig.json").is_file() else "JavaScript"


# --- what counts as a project ----------------------------------------------------------------------------------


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


# --- workspaces (change C) -------------------------------------------------------------------------------------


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


def _pnpm_major(root: Path, workspace: str) -> int | None:
    """The major version of the pnpm `packageManager` names, or None."""
    named = manifest(root, workspace).get("packageManager")
    version = re.match(r"\s*pnpm@(\d+)", named) if isinstance(named, str) else None
    return int(version[1]) if version else None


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


def workspace_above(root: Path, folder: str) -> tuple[str, bool | None] | None:
    """The npm or pnpm workspace a package started in `folder` would belong to, and whether its patterns take it already
    (None when they can't be read); None without a workspace above, or when it leaves the folder out by name."""
    for parent in PurePosixPath(folder).parents:
        where = parent.as_posix()
        found = patterns(root, where)
        if found == []:
            continue
        member = folder if where == "." else folder[len(where) + 1 :]
        if found is None:
            return where, None
        if _takes(root, where, member):
            return where, True
        out = any(one.startswith("!") and Glob(one[1:]).matches(member) for one in found)
        return None if out else (where, False)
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


def none_left(root: Path, workspace: str, listed: Iterable[str], files: Iterable[str], skipped: Iterable[str]) -> bool:
    """Whether a workspace has no member left for its own jobs once those `listed` have theirs."""
    return not _left(root, workspace, listed, list(files), skipped)


def unwritable(root: Path, listed: Iterable[str], files: Iterable[str], skipped: Iterable[str] = ()) -> list[str]:
    """The packages no job checks because their folder's name can't go into a workflow as it is (a space, say), in the
    workspaces with a listed member: said by init, and by check until renamed or recorded as not covered."""
    files, out = list(files), {*listed, *skipped}
    workspaces = {found for folder in listed if (found := workspace_of(root, folder)) is not None}
    members = [member for workspace in sorted(workspaces) for member in workspace_members(root, workspace, files)]
    return [m for m in members if m not in out and not valid_member(m) and has_code(files, m)]


def has_own_work(
    root: Path, folder: str, listed: Iterable[str], files: Iterable[str], skipped: Iterable[str] = ()
) -> bool:
    """Whether the Node project in `folder` has jobs of its own (review P14-D12): always, but for a workspace with
    listed members, whose jobs are the other members'. One function for CI, Helm and the hygiene rules."""
    files, listed = list(files), list(listed)
    if not set(workspace_members(root, folder, files)) & set(listed):
        return True
    return bool(_left(root, folder, listed, files, skipped))


_LISTS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _siblings(root: Path, workspace: str, folder: str, names: dict[str, str]) -> set[str]:
    """The workspace members a package uses, in any of its four lists: by name, or by a path into its folder."""
    data, found = manifest(root, folder), set()
    for key in _LISTS:
        for name, spec in _table(data, key).items():
            if not isinstance(spec, str):
                continue
            if path := own_path(spec):
                target = posixpath.normpath(posixpath.join(folder, path))
                found |= {target} & set(names.values())
            elif used := own_package(root, workspace, name, spec, names):
                found.add(used)
    return found - {folder}


def build_order(root: Path, workspace: str, targets: Iterable[str], files: Iterable[str]) -> tuple[list[str], bool]:
    """(folders, whether some use each other): the members `targets` use, directly or through another, each after the
    ones it uses itself. A lone target is never among them. Those that use each other come in the order of their
    folders."""
    members, targets = workspace_members(root, workspace, files), list(targets)
    names: dict[str, str] = {}
    for member in members:
        name = manifest(root, member).get("name")
        if isinstance(name, str):
            names.setdefault(name, member)
        names.setdefault(f"./{member}", member)  # one without a name can still be used by its path
    uses = {folder: _siblings(root, workspace, folder, names) for folder in {*members, *targets}}
    alone = set(targets) if len(targets) == 1 else set()

    def reach(folder: str, among: set[str]) -> set[str]:
        found: set[str] = set()
        waiting = [folder]
        while waiting:
            new = (uses[waiting.pop()] & among) - found
            found |= new
            waiting += new
        return found

    waiting = set().union(*(reach(target, set(members)) for target in targets)) - alone
    ordered: list[str] = []
    circular = False
    while waiting:
        # the next is one whose remaining ones all lead back to it: none, unless some use each other
        after = {folder: reach(folder, waiting) for folder in sorted(waiting)}
        folder = next(f for f, more in after.items() if all(f in after[other] for other in more - {f}))
        circular = circular or bool(after[folder])
        ordered.append(folder)
        waiting.discard(folder)
    return ordered, circular


# --- the package manager (change A.4) --------------------------------------------------------------------------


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


# --- Node versions (change A.5) --------------------------------------------------------------------------------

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


def lines_allowed(declared: str) -> tuple[str, ...] | None:
    """The Node versions to test for an `engines.node` range, oldest first: each supported line it allows, else the
    newest ended one it allows, else none; None when the range can't be read. A line is its number ("22", which gives
    its newest version), unless the range stops inside it: then the newest stretch of it the range allows."""
    ranges = []
    for part in declared.split("||"):
        found = _allows(part)
        if found is None:
            return None
        ranges.append(found)

    def within(line: str) -> str | None:
        first, end = (int(line), 0, 0), (int(line) + 1, 0, 0)
        inside = [(max(low, first), min(high, end)) for low, high in ranges if max(low, first) < min(high, end)]
        if not inside:
            return None
        low, high = max(inside, key=lambda one: one[1])
        if high == end:
            return line
        lowest, highest = (".".join(map(str, one)) for one in (low, high))
        return lowest if high == (*low[:2], low[2] + 1) else f">={lowest} <{highest}"

    supported = tuple(found for line in NODE_LINES if (found := within(line)))
    return supported or tuple(found for line in _ENDED_LINES if (found := within(line)))[:1]


def line_of(version: str) -> str:
    """The Node line of one of `lines_allowed`'s versions."""
    return re.split(r"\D", version.removeprefix(">="), maxsplit=1)[0]


def valid_version(text: Any) -> bool:
    """Whether `text` is a Node version as `lines_allowed` writes one."""
    one = r"[0-9]{1,7}\.[0-9]{1,7}\.[0-9]{1,7}"
    return isinstance(text, str) and bool(re.fullmatch(rf"[0-9]{{1,3}}|{one}|>={one} <{one}", text))


def _versions(
    root: Path, folder: str, data: dict[str, Any], present: set[str], workspace: str = ""
) -> tuple[tuple[str, ...], str, str]:
    """(lines, file, note): the file that names one version, else the lines `engines.node` allows, else the pin. The
    project's own come first, then its workspace's."""
    declared = _table(data, "engines").get("node")
    for place in (folder, workspace) if workspace else (folder,):
        for name in NODE_FILES:
            path = _join(place, name)
            if path in present and _text(root / path).strip():
                return (), path, ""
        if isinstance(declared, str) and declared.strip():
            break  # its own range, before its workspace's file
        declared = _table(manifest(root, place), "engines").get("node")
    if not isinstance(declared, str) or not declared.strip():
        return (NODE_PIN,), "", ""
    found = lines_allowed(declared)
    if found is None:
        return (NODE_PIN,), "", f"can't read its engines.node, so CI tests Node {NODE_PIN}"
    if not found:
        return (NODE_PIN,), "", f"its engines.node allows no Node version SWERepo knows, so CI tests Node {NODE_PIN}"
    if line_of(found[0]) not in NODE_LINES:
        return found, "", f"its engines.node allows only Node {line_of(found[0])}, which no longer gets security fixes"
    return found, "", ""


# --- the checks CI runs (change B.2) ---------------------------------------------------------------------------

# what runs another script: `npm run`, and pnpm also without the word `run` (review P14-F05)
_QUIET = r"(?:\s+(?:-s|--silent))*"
_RUN = r"\s+run(?:-script)?"
_RUNS = re.compile(rf"(?<![\w./-])(?:npm{_QUIET}{_RUN}|pnpm{_QUIET}(?:{_RUN})?){_QUIET}\s+([\w:.-]+)")


def own_test_script(data: dict[str, Any]) -> str:
    """The project's own `test` script, or "" for none or the one `npm init` writes, which only fails."""
    text = scripts(data).get("test", "")
    return "" if "no test specified" in text else text


_HOOKS = re.compile(r"^\s*(?:enable-pre-post-scripts\s*=|enablePrePostScripts:)\s*['\"]?(\w+)", re.MULTILINE)
_NO_HOOKS = re.compile(r"^\s*ignore-scripts\s*(?:=\s*['\"]?(\w+))?", re.MULTILINE)


def runs_hooks(root: Path, workspace: str) -> bool:
    """Whether running a script runs its `pre` and `post` scripts too: with npm unless `ignore-scripts` is on; with
    pnpm from version 9 on, or as its own setting says (tried with npm 11 and pnpm 12)."""
    if not _uses_pnpm(root, workspace):
        said = _NO_HOOKS.findall(_text(root / workspace / NPMRC))
        return not said or said[-1] not in ("", "true")
    major = _pnpm_major(root, workspace)
    said = _HOOKS.findall(_text(root / workspace / PNPM_WORKSPACE))
    if not said and major is not None and major < 11:  # from 11 on, `.npmrc` only holds what signs in
        said = _HOOKS.findall(_text(root / workspace / NPMRC))
    return said[-1] == "true" if said else major is None or major >= 9


def _expanded(root: Path, folder: str, name: str) -> str:
    """The text of a script of the package in `folder`, with those it runs: through npm or pnpm, and as its hooks."""
    known, found = scripts(manifest(root, folder)), []
    around = ("pre", "post") if runs_hooks(root, workspace_of(root, folder) or folder) else ()
    seen: set[str] = set()
    waiting = [name] if name in known else []  # a hook alone runs nothing
    while waiting:
        current = waiting.pop(0)
        if current in seen or current not in known:
            continue
        seen.add(current)
        found.append(known[current])
        waiting += [*_RUNS.findall(known[current]), *(f"{hook}{current}" for hook in around)]
    return " && ".join(found)


def test_command(root: Path, folder: str = ".") -> str:
    """What the project's `test` script runs, the scripts it calls included."""
    return _expanded(root, folder, "test")


def changes_files(text: str) -> bool:
    """Whether a script repairs what it finds, so it would pass in CI. `-w` counts only after prettier: after
    `npm run` it names a workspace (review P14-D06)."""
    for one in re.split(r"[;|&]+", text):
        words = one.split()
        if any(re.fullmatch(r"--(?:fix|write|apply|apply-unsafe)(?:=true)?", word) for word in words):
            return True
        if "-w" in words and any(word.rpartition("/")[2] == "prettier" for word in words):
            return True
    return False


def configured(root: Path, folder: str, tool: str, data: dict[str, Any]) -> bool:
    """Whether the project configures `tool`, in its folder or one above it, where the tools look too."""
    if _IN_MANIFEST.get(tool) in data:
        return True
    parts = [] if folder == "." else folder.split("/")
    folders = ["/".join(parts[:n]) or "." for n in range(len(parts), -1, -1)]
    return any((root / place / name).is_file() for place in folders for name in CONFIGS[tool])


def _members_script(root: Path, members: Iterable[str], kind: str) -> tuple[str, list[str]]:
    """(the check, notes): the kind's script run in each workspace member that has it, all at once."""
    notes = []
    for name in SCRIPTS[kind]:
        having = [member for member in members if name in scripts(manifest(root, member))]
        if name == "test":
            dead = [member for member in having if not own_test_script(manifest(root, member))]
            if dead and len(dead) < len(having):
                notes.append(f"{', '.join(dead)}: npm's placeholder test script fails the test job: remove it")
            having = [] if len(dead) == len(having) else having
        changing = [m for m in having if changes_files(_expanded(root, m, name)) and name != "test"]
        if changing:
            notes.append(f"the {name} script of {', '.join(changing)} changes files, so CI doesn't run the members'")
        elif having:
            return f"members:{name}", notes
    return "", notes


def _script(root: Path, folder: str, kind: str) -> tuple[str, list[str]]:
    """(the check, notes): the first of the kind's scripts that only checks."""
    notes = []
    for name in SCRIPTS[kind]:
        text = _expanded(root, folder, name)
        if text and not changes_files(text):
            return f"script:{name}", notes
        if text:
            notes.append(f"its {name} script changes files, so CI doesn't run it")
    return "", notes


def choose_checks(root: Path, folder: str, members: Iterable[str] = ()) -> tuple[list[str], list[str]]:
    """(checks, notes): what the jobs run, from CHECKS in order: the project's own script for each kind, else its
    workspace `members`' scripts, else the tool it has. A member has its workspace's tools too: they are installed
    together, and its commands find them (change C.4)."""
    data, members = manifest(root, folder), list(members)
    has = packages(data) | packages(manifest(root, workspace_of(root, folder) or folder))
    biome = BIOME_PACKAGE in has and configured(root, folder, "biome", data)
    notes: list[str] = []
    found: dict[str, str] = {}

    def script(kind: str) -> str:
        own, said = _script(root, folder, kind)
        theirs, more = ("", []) if own else _members_script(root, members, kind)
        notes.extend([*said, *more])
        return own or theirs

    if own_test_script(data):
        found["test"] = "script:test"
    else:
        theirs, said = _members_script(root, members, "test")
        notes += said
        tool = next((f"tool:{name}" for name in ("vitest", "jest") if name in has), "")
        # with no test and no runner it fails, as pytest does (review P14-D03)
        found["test"] = theirs or tool or "script:test"

    found["lint"] = script("lint")
    linted = _expanded(root, folder, "lint") if found["lint"] == "script:lint" else ""
    if not found["lint"]:
        eslint = "eslint" in has and configured(root, folder, "eslint", data)
        found["lint"] = "tool:biome-lint" if biome else "tool:eslint" if eslint else PINNED_BIOME

    found["format"] = script("format")
    if not found["format"]:
        prettier = "prettier" in has and configured(root, folder, "prettier", data)
        if biome and not re.search(r"\bbiome\s+(?:check|ci|format)\b", linted):
            found["format"] = "tool:biome-format"
        elif not biome and prettier and "prettier" not in linted:
            found["format"] = "tool:prettier"

    found["types"] = script("types")
    if not found["types"] and (root / folder / "tsconfig.json").is_file():
        other = next((name for name in OTHER_TYPECHECKS if name in has), None)
        if other:
            notes.append(f"it uses {other}, whose files tsc can't read: a typecheck script would have CI check types")
        elif "typescript" not in has:
            notes.append("it has a tsconfig.json but doesn't depend on typescript, so CI doesn't check types")
        else:
            settings = read_jsonc(_text(root / folder / "tsconfig.json"))
            references = isinstance(settings, dict) and settings.get("references")
            build = "tool:tsc-build-writes" if _old_typescript(root, folder) else "tool:tsc-build"
            found["types"] = build if references else "tool:tsc"
    elif not found["types"] and any((root / member / "tsconfig.json").is_file() for member in members):
        notes.append("its members' types aren't checked: a typecheck script in them, or at the workspace's root, "
                     "would have CI check them")  # fmt: skip
    return [found[kind] for kind in KINDS if found[kind]], notes


def _old_typescript(root: Path, folder: str) -> bool:
    """Whether the project's TypeScript is older than 5.6, whose `tsc -b` refuses `--noEmit`: the one in the lock file
    that its range allows, else the newest its range allows."""
    base = workspace_of(root, folder) or folder
    listed = [_table(manifest(root, where), key).get("typescript") for where in (folder, base) for key in _LISTS]
    wanted = next((spec for spec in listed if isinstance(spec, str)), "")
    ranges = [_allows(part) for part in wanted.split("||")]
    locked: list[str] = []
    for name in LOCKS:
        text = _text(root / base / name)
        locked += re.findall(r"^[ \t]+['\"]?/?typescript@(\d+\.\d+\.\d+)\b", text, re.MULTILINE)  # pnpm's
        locked += re.findall(r'node_modules/typescript": \{\s*"version": "(\d+\.\d+\.\d+)"', text)
    if fitting := [one for one in locked if _meets(one, wanted, pnpm=True)]:
        return all(tuple(map(int, one.split("."))) < (5, 6, 0) for one in fitting)
    return all(one is not None and one[1] <= (5, 6, 0) for one in ranges)


def can_test(root: Path, member: str, files: Iterable[str]) -> bool:
    """Whether an unlisted workspace member's tests can run: a test script, or test files and a runner it finds."""
    data = manifest(root, member)
    if own_test_script(data):
        return True
    has = packages(data) | packages(manifest(root, workspace_of(root, member) or member))
    return bool(has & {"vitest", "jest"}) and has_tests(files, member)


def _member_checks(
    root: Path, members: list[str], files: list[str]
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], list[str]]:
    """(each unlisted member with its checks, notes) for the jobs of a workspace with listed members (change C.6). One
    with nothing to test has no test step, unless none has: the first one's `npm test` then fails."""
    found, notes = [], []
    with_tests = {member for member in members if can_test(root, member, files)}
    for member in members:
        checks, said = choose_checks(root, member)
        notes += [f"{member}: {note}" for note in said]
        if member not in with_tests:
            checks = [check for check in checks if CHECKS[check] != "test"]
            if not with_tests and member == members[0]:
                checks = ["script:test", *checks]
        found.append((member, tuple(checks)))
    if without := [member for member in members if member not in with_tests]:
        notes.append(untested_note(without, bool(with_tests)))
    return tuple(found), notes


def untested_note(members: list[str], others: bool) -> str:
    """The workspace members the jobs test nothing of, said by init and check alike."""
    names = ", ".join(members)
    if others:
        return f"no tests in {names}: its jobs test the other members only"
    return (f"no tests in {names}: the test job fails until one has a test script, or is recorded under [projects] "
            "not_covered in .swerepo.toml")  # fmt: skip


_TASK_RUNNERS = frozenset({"turbo", "nx", "lerna", "lage", "wireit"})
_TAKES_VALUE = frozenset({"--filter", "-F", "--dir", "-C", "--workspace", "-w", "--prefix"})  # of npm's and pnpm's


def _builds(text: str) -> bool:
    """Whether a script runs a build: a task runner, or a `build` script through npm or pnpm. Only the command counts,
    never a word among its arguments (`vitest run tests/build.test.ts`)."""
    for one in re.split(r"[;|&\n]+", text):
        words = [word for word in one.split() if not re.match(r"\w+=", word)]  # without NODE_ENV=test
        while words and (words[0] in ("npx", "cross-env", "exec") or words[0].startswith("-")):
            words.pop(0)
        if not words:
            continue
        command = words[0].rpartition("/")[2]
        if command in _TASK_RUNNERS:
            return True
        if command not in MANAGERS:
            continue
        rest = iter(words[1:])
        named = []
        for word in rest:
            if word == "--":
                break
            if word in _TAKES_VALUE and not (word == "-w" and command == "pnpm"):  # there, the workspace's root
                next(rest, None)
            elif not word.startswith("-"):
                named.append(word)
        ran = named[1:] if named[:1] in (["run"], ["run-script"], ["exec"]) else named if command == "pnpm" else []
        if ran and (re.fullmatch(r"build(?::.+)?", ran[0]) or ran[0] in _TASK_RUNNERS):
            return True
    return False


def _needs_builds(root: Path, folder: str, checks: Iterable[str]) -> bool:
    """Whether a workspace's own checks need its packages built first: those that aren't a script of the root's which
    builds them (`turbo run test`), and that read code beyond one file."""
    for check in checks:
        if check == PINNED_BIOME or CHECKS[check] == "format":
            continue
        if not (check.startswith("script:") and _builds(_expanded(root, folder, check.removeprefix("script:")))):
            return True
    return False


def valid_member(folder: str) -> bool:
    """A workspace member's folder SWERepo can write into a workflow and a command: plain names, `@scope/` included."""
    plain = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@-]*", folder)
    return bool(plain) and all(part not in ("", ".", "..") for part in folder.split("/"))


def _lock(chosen: str, folder: str, present: set[str]) -> str:
    """The manager's committed lock file in `folder`, or "": npm itself prefers a shrinkwrap when there are both."""
    return next((n for n in reversed(LOCKS) if LOCKS[n] == chosen and _join(folder, n) in present), "")


def installs(root: Path, files: Iterable[str], skipped: Iterable[str] = ()) -> Found:
    """What installs the root's package, whether or not it has jobs of its own: its manager, Node version and lock, and
    the packages of its workspace that it or another package uses, in the order to build them. Those recorded as not
    covered (`skipped`) are built only where a covered one uses them (review P14-T02)."""
    files, out = list(files), set(skipped)
    present = set(files)
    chosen, problem = manager(root, ".", present)
    if chosen is None:
        return Found(None, problem)
    lines, file, _ = _versions(root, ".", manifest(root), present)
    targets = [".", *(member for member in workspace_members(root, ".", files) if member not in out)]
    builds, _ = build_order(root, ".", targets, files)
    return Found(chosen, "", lines, file, _lock(chosen, ".", present),
                 builds=tuple(member for member in builds if valid_member(member)))  # fmt: skip


def read(
    root: Path, folder: str, files: Iterable[str], listed: Iterable[str] = (), skipped: Iterable[str] = ()
) -> Found:
    """The Node project in `folder` ("." for the root), from disk. `files`: the repository's listing; `listed` and
    `skipped`: the projects `--projects` lists, and those recorded as not covered, for a workspace's own jobs."""
    files, listed = list(files), list(listed)
    present = set(files)
    chosen, problem = manager(root, folder, present)
    if chosen is None:
        return Found(None, problem)
    data = manifest(root, folder)
    if not data and not _holds_nothing(_text(root / folder / MANIFEST)):
        return Found(None, f"{_join(folder, MANIFEST)} can't be read as JSON, so its project gets no jobs")
    workspace = workspace_of(root, folder) or ""
    lines, file, note = _versions(root, folder, data, present, workspace)
    notes = [note] if note else []
    if patterns(root, folder) is None:
        where = PNPM_WORKSPACE if _uses_pnpm(root, folder) else "package.json's workspaces"
        notes.append(f"can't read the members {where} lists, so CI runs only the root's own checks")
    inside = workspace_members(root, folder, files)
    checks: list[str] = []
    members: tuple[tuple[str, tuple[str, ...]], ...] = ()
    if set(inside) & set(listed):
        left = _left(root, folder, listed, files, skipped)
        members, said = _member_checks(root, left, files)
        targets = left
    else:
        checks, said = choose_checks(root, folder, inside)
        targets = [folder] if workspace else [folder, *inside] if _needs_builds(root, folder, checks) else []
    notes += said
    builds, circular = build_order(root, workspace or folder, targets, files) if targets else ([], False)
    if circular:
        notes.append("packages of its workspace use each other, so CI builds those in the order of their folders")
    if odd := [member for member in builds if not valid_member(member)]:
        notes.append(f"can't write {', '.join(odd)} into a workflow, so CI doesn't build it first")
    return Found(
        chosen, "", lines, file, _lock(chosen, workspace or folder, present), tuple(checks), tuple(notes), workspace,
        tuple(member for member in builds if member not in odd), members,
    )  # fmt: skip


def new_notes(root: Path, folder: str, found: Found, files: Iterable[str], ignore: Iterable[str] = ()) -> list[str]:
    """What the plan says once about a project whose jobs it writes: what was left out, no lock file, no tests."""
    where = "" if folder == "." else f"{folder}/: "
    notes = [f"{where}{note}" for note in found.notes]
    if not found.lock:
        name = "pnpm-lock.yaml" if found.manager == "pnpm" else "package-lock.json"
        at = f" at {'the root' if found.workspace == '.' else found.workspace + '/'}" if found.workspace else ""
        notes.append(f"{where}no lock file: commit {name}{at}, so CI installs the versions you do")
    if found.members:
        names = ", ".join(member for member, _ in found.members)
        notes.append(f"{where}the workspace's own scripts and tools are left out, since they would run the listed "
                     f"projects' checks again: its jobs check {names}, each in its folder")  # fmt: skip
        if own_sources(files, folder):
            notes.append(f"{where}the code beside the workspace's packages gets no jobs: move it into a package")
        return notes
    data = manifest(root, folder)
    if "script:test" in found.checks and not own_test_script(data):
        notes.append(f"{where}no test command: its test job fails until package.json has a test script, or vitest or "
                     "jest is a dependency")  # fmt: skip
    elif not has_tests(files, folder, ignore):
        fails = "its test command passes with none, so CI tests nothing until there is one"
        fails = fails if passes_without_tests(root, folder) else "its test job fails until there is one"
        notes.append(f"{where}no tests yet: {fails}")
    return notes


def strict_already(checks: Iterable[str]) -> bool:
    """Whether every check is one the project has already set up, so none starts as advice: it has a linter, and its
    types have a script of their own (or aren't checked)."""
    return not {PINNED_BIOME, *TYPE_TOOLS} & set(checks)


# --- what ships with a project (change E) ------------------------------------------------------------------------

_RUNTIME = ("dependencies", "optionalDependencies", "peerDependencies")
_PACKAGE = re.compile(r"(?:@[A-Za-z0-9~_-][A-Za-z0-9._~-]*/)?[A-Za-z0-9~_-][A-Za-z0-9._~-]*")
READ_FOR_RUNTIME = (MANIFEST, PNPM_WORKSPACE, NPMRC, *LOCKS)  # the files `runtime` reads, by name


@dataclass(frozen=True)
class Runtime:
    """A project's runtime dependencies from outside the repository, and what of its manifests can't be read."""

    outside: frozenset[str] = frozenset()
    bad: tuple[str, ...] = ()


def _inside(folder: str, path: str) -> bool:
    """Whether a `file:` or `link:` path, from `folder`, stays inside the repository."""
    if path.startswith(("/", "~")):
        return False
    return posixpath.normpath(posixpath.join(folder, path)).split("/")[0] != ".."


def _from_outside(root: Path, workspace: str, folder: str, names: dict[str, str], bad: list[str]) -> set[str]:
    """What one manifest's runtime lists take from outside the repository. An alias (`"x": "npm:real@^1"`) counts by
    its real name; `names`, the workspace's packages, are the repository's own with a plain version too, where the
    manager takes them from there. What can't be read is named by its place, never its text (`inv_ab57c6ff`)."""
    data, outside = manifest(root, folder), set()
    where = _join(folder, MANIFEST)
    for key in _RUNTIME:
        if key in data and not isinstance(data[key], dict):
            bad.append(f"{key} of {where} isn't a table")
        for number, (name, spec) in enumerate(_table(data, key).items(), start=1):
            alias = re.fullmatch(r"npm:(@?[^@]+)(?:@.*)?", spec) if isinstance(spec, str) else None
            real = alias[1] if alias else name
            if not isinstance(spec, str) or not _PACKAGE.fullmatch(real):
                bad.append(f"entry {number} of {key} in {where} isn't a package and a version")
            elif alias:
                outside.add(real)
            elif spec.startswith("workspace:"):
                continue
            elif path := re.fullmatch(r"(?:(?:file|link):)?((?:\.{1,2}(?:/.*)?|~?/.*))|(?:file|link):(.+)", spec):
                outside |= set() if _inside(folder, path[1] or path[2]) else {name}
            elif own_package(root, workspace, name, spec, names) is None:
                outside.add(name)
    return outside


def runtime(root: Path, folder: str, files: Iterable[str], listed: Iterable[str]) -> Runtime:
    """What the project in `folder` ships with (change E): its own runtime lists and, for a workspace, those of each
    member that isn't listed, as a listed one has a rule of its own."""
    files, listed = list(files), set(listed)
    workspace = workspace_of(root, folder) or folder
    inside = workspace_members(root, workspace, files)
    names = {name: one for one in reversed(inside) if isinstance(name := manifest(root, one).get("name"), str)}
    outside: set[str] = set()
    bad: list[str] = []
    for one in [folder, *(inside if workspace == folder else [])]:
        if one != folder and one in listed:
            continue
        text = _text(root / one / MANIFEST)
        data = manifest(root, one)
        if not data and text.strip() and not _holds_nothing(text):
            bad.append(f"{_join(one, MANIFEST)} isn't a valid package.json")
        outside |= _from_outside(root, workspace, one, names, bad)
    return Runtime(frozenset(outside), tuple(bad))


# --- tests and tools --------------------------------------------------------------------------------------------

_TEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
_TEST_DIRS = frozenset({"test", "tests", "__tests__"})


def has_tests(files: Iterable[str], folder: str = ".", ignore: Iterable[str] = ()) -> bool:
    """Whether the project has a test file: `*.test.*`, `*.spec.*`, or source under `test/`, `tests/` or `__tests__/`.
    SeamSpec's rules (`tests/seamspec/`) aren't the project's tests; `ignore`: the listed projects below it."""
    prefix = "" if folder == "." else f"{folder}/"
    others = [f"{other}/" for other in ignore if other != folder]
    for name in files:
        if not name.startswith(prefix) or any(name.startswith(other) for other in others):
            continue
        inner = PurePosixPath(name[len(prefix) :])
        if "node_modules" in inner.parts or inner.parts[:2] == ("tests", "seamspec"):
            continue
        if _TEST_FILE.search(inner.name) or (_TEST_DIRS.intersection(inner.parts[:-1]) and _is_source(inner.name)):
            return True
    return False


def passes_without_tests(root: Path, folder: str = ".") -> bool:
    """Whether the project's test command passes with no test: Node's own runner, or `--passWithNoTests`."""
    text = _expanded(root, folder, "test")
    return bool(re.search(r"\bnode\b[^&|;]*\s--test\b", text)) or "--passWithNoTests" in text


def uses(root: Path, folder: str, checks: Iterable[str], tool: str) -> bool:
    """Whether the lint or format checks CI runs call `tool` (prettier or biome) with the project's own settings, in a
    script or directly: whether it would read the files SWERepo writes (change B.4)."""
    for check in checks:
        if check.startswith(f"tool:{tool}"):
            return True
        ours = check.startswith("script:") and CHECKS.get(check) in ("lint", "format")
        if ours and re.search(rf"\b{tool}\b", _expanded(root, folder, check.removeprefix("script:"))):
            return True
    return False


BIOME_SKIPS = ("!!.github/swerepo", "!!.seamspec", "!!tests/seamspec")  # biome 2's `files.includes`
# biome 2.6 checks Markdown and YAML too: SWERepo's own files are laid out otherwise, and a Helm chart's templates
# aren't YAML yet (found with the real biome)
BIOME_CODE_ONLY = "!**/*.{md,yml,yaml}"
LOCKED = (".seamspec", "tests/seamspec")  # SeamSpec's rules: their files are locked by their hash


def biome_formats(root: Path, folder: str, checks: Iterable[str]) -> bool:
    """Whether the checks CI runs have biome look at how files are laid out, which it does for JSON too."""
    texts = [_expanded(root, folder, c.removeprefix("script:")) for c in checks if CHECKS.get(c) in ("lint", "format")]
    return "tool:biome-format" in checks or any(re.search(r"\bbiome\s+(?:check|ci|format)\b", t) for t in texts)


def _biome_settings(root: Path, folder: str) -> tuple[str, str, bool]:
    """The biome settings a run in `folder` uses, its own or the nearest above it: (their folder, the file's name,
    whether they are biome 1's, which has `files.include` and `files.ignore` for biome 2's `files.includes`)."""
    places = [folder, *(str(p) for p in PurePosixPath(folder).parents)]
    found = [(place, name) for place in places for name in CONFIGS["biome"] if (root / place / name).is_file()]
    place, name = found[0] if found else (folder, CONFIGS["biome"][0])
    read = read_jsonc(_text(root / place / name))
    read = read if isinstance(read, dict) else {}
    files = _table(read, "files")
    if {"includes", "include", "ignore"} & set(files):  # each version refuses the other's words
        return place, name, "includes" not in files
    version = re.search(r"/schemas/(\d+)\.", str(read.get("$schema")))
    listed = [_table(manifest(root, where), key).get(BIOME_PACKAGE) for where in places for key in _LISTS]
    named = (re.match(r"[\^~>=\s]*(\d+)", spec) for spec in listed if isinstance(spec, str))
    version = version or next((match for match in named if match), None)
    return place, name, version is not None and version[1] == "1"


def _biome_1_reads(files: dict[str, Any], path: str) -> bool:
    """Whether biome 1's `files.include` and `files.ignore` let it read `path`; its patterns match at any depth."""

    def named(key: str) -> bool:
        globs = [entry.removeprefix("./") for entry in files.get(key) or [] if isinstance(entry, str)]
        return any(Glob(g).matches(path, contents=True) for one in globs for g in (one, f"**/{one}"))

    return (not files.get("include") or named("include")) and not named("ignore")


def _biome_matches(pattern: str, path: str) -> bool:
    """Whether one of biome 2's patterns matches `path` itself, as biome 2.6.12 does: a folder's name doesn't match
    what the folder holds, `api/**` doesn't match `api` but after `!!`, and one that ends in "/", or has "./" after its
    "!", matches nothing."""
    text = pattern.lstrip("!") if pattern.startswith("!") else pattern.removeprefix("./")
    if text.startswith("./") or text.endswith("/"):
        return False
    inside = "" if pattern.startswith("!!") else "/*"
    return any(Glob(f"{g}{inside}" if g.endswith("/**") else g).matches(path) for g in _braces(text))


def _biome_reads(files: dict[str, Any], path: str) -> bool:
    """Whether biome 2's `files.includes` lets it read the file `path`: the last pattern that matches decides, `!!`
    always leaves out, and nothing is read in a folder left out. Without a list, it reads everything."""
    includes = files.get("includes")
    if not isinstance(includes, list):
        return True
    reads = False
    for pattern in (entry for entry in includes if isinstance(entry, str) and _biome_matches(entry, path)):
        if pattern.startswith("!!"):
            return False
        reads = not pattern.startswith("!")
    return reads and not _biome_skips(files, str(PurePosixPath(path).parent))


def _biome_skips(files: dict[str, Any], path: str) -> bool:
    """Whether biome 2's `files.includes` leaves out the folder `path`, or one above it. Only then does a run above
    never open it, settings inside it included: a list that just doesn't mention it, or leaves out what the folder
    holds (`!api/**`), isn't enough (review P14-T03)."""
    includes = [entry for entry in files.get("includes") or [] if isinstance(entry, str)]
    for place in [path, *map(str, PurePosixPath(path).parents)][:-1]:
        matched = [pattern for pattern in includes if _biome_matches(pattern, place)]
        if matched and (matched[-1].startswith("!") or any(one.startswith("!!") for one in matched)):
            return True
    return False


def biome_apart(root: Path, folder: str) -> bool:
    """Whether `folder` needs biome settings that stand on their own, not ones that say `"root": false`: those above
    name it as left out, which would leave it out of its own runs too, or are biome 1's, which biome 2 refuses."""
    place, name, old = _biome_settings(root, str(PurePosixPath(folder).parent))
    read = read_jsonc(_text(root / place / name))
    above = _table(read, "files") if isinstance(read, dict) else {}
    return old or _biome_skips(above, folder if place == "." else folder.removeprefix(f"{place}/"))


def _named(files: dict[str, Any], old: bool) -> set[str]:
    """What the settings leave out by name, whatever its glob matches here."""
    entries = [entry for entry in files.get("ignore" if old else "includes") or [] if isinstance(entry, str)]
    return {entry.removeprefix("./") if old else entry.lstrip("!") for entry in entries if old or entry[0:1] == "!"}


def biome_left(root: Path, folder: str, checks: Iterable[str], names: Iterable[str]) -> tuple[str, list[str]]:
    """(the settings file, what it still has to leave out, in its version's words) so biome's format check passes over
    `names`, the files and folders (ending in "/") in `folder` that SWERepo and SeamSpec write. Nothing where CI doesn't
    run that check, or where the settings pass over them already."""
    place, name, old = _biome_settings(root, folder)
    settings = _join(place, name)
    if not biome_formats(root, folder, checks):
        return settings, []
    text = _text(root / settings)
    read = read_jsonc(text)
    files = _table(read, "files") if isinstance(read, dict) else {}
    reads = _biome_1_reads if old else _biome_reads
    below = "" if place == folder else f"{folder.removeprefix(f'{place}/')}/"
    left = []
    for one in names:
        entry = next((skip for skip in BIOME_SKIPS if one.rstrip("/") == skip.lstrip("!")), BIOME_CODE_ONLY)
        ending = "json" if entry in BIOME_SKIPS else "yaml" if one.endswith("/templates/") else "md"
        path = f"{below}{one}x.{ending}" if one.endswith("/") else below + one  # any file in the folder
        if entry in left or (old and entry == BIOME_CODE_ONLY):  # biome 1 reads no Markdown or YAML
            continue
        if entry.lstrip("!") not in _named(files, old) and reads(files, path):
            left.append(entry)
    order = (*BIOME_SKIPS, BIOME_CODE_ONLY)
    left.sort(key=order.index)
    return settings, [entry.lstrip("!") for entry in left] if old else left


def pinned_unread(root: Path, folder: str, files: Iterable[str]) -> str | None:
    """Why the biome SWERepo pins for a project with no linter finds nothing to lint in `folder`, or won't start: the
    nearest settings are those of a folder above, which leave it out or are biome 1's (found by the trial on GitHub).
    None when it reads the project's code, or there is none."""
    place, name, old = _biome_settings(root, folder)
    settings = _join(place, name)
    sources = own_sources(files, folder) or own_sources(files, folder, tests=True)
    if place == folder or not sources:
        return None
    read = read_jsonc(_text(root / settings))
    above = _table(read, "files") if isinstance(read, dict) else {}
    prefix = "" if place == "." else f"{place}/"
    if old:
        why = f"{settings} is biome 1's, and CI's biome {BIOME_PIN} refuses it"
    elif not any(_biome_reads(above, source.removeprefix(prefix)) for source in sources):
        why = f"{settings} leaves it out, so its lint job checks nothing"
    else:
        return None
    fix = f"add {folder}/biome.json with {{}} in it"
    below = folder.removeprefix(prefix)
    if not old and not _biome_skips(above, below):  # or biome stops above, at settings that say they are the root's
        fix += f', and "!{below}" at the end of files.includes in {settings}'
    return f"{why}: {fix}"


def biome_add(settings: str, left: list[str]) -> str:
    """What to add to the settings, from what `biome_left` gives: only biome 2's entries start with "!"."""
    key = "files.includes" if left[0].startswith("!") else "files.ignore"
    return f"add {', '.join(json.dumps(entry) for entry in left)} to {key} in {settings}"


def reads_locked(root: Path, checks: Iterable[str], files: Iterable[str]) -> list[tuple[str, str]]:
    """(tool, what to do) for each of the root's tools whose settings don't pass over the locked rules it can read:
    run by hand to fix files, it would rewrite them. Only for the tools CI's checks run."""
    checks, held = list(checks), [f for f in files if f.startswith(tuple(f"{folder}/" for folder in LOCKED))]
    found = []
    folders = [folder for folder in LOCKED if any(f.startswith(f"{folder}/") for f in held)]
    settings, left = biome_left(root, ".", checks, [f"{folder}/" for folder in folders])
    if left:
        found.append(("biome", biome_add(settings, left)))
    ignored = _text(root / ".prettierignore")
    missing = [f"{folder}/" for folder in folders if folder not in ignored]
    if missing and uses(root, ".", checks, "prettier"):
        found.append(("prettier", f"add {' and '.join(missing)} to .prettierignore"))
    code = any(f.startswith("tests/seamspec/") and f.endswith(SOURCES) for f in held)
    if code and uses(root, ".", checks, "eslint"):
        names = [name for name in CONFIGS["eslint"] if (root / name).is_file()]
        texts = [_text(root / name) for name in (*names, ".eslintignore")]
        texts.append(json.dumps(manifest(root).get(_IN_MANIFEST["eslint"])))
        if not any("tests/seamspec" in text for text in texts):
            flat = bool(names) and names[0].startswith("eslint.config")
            what = '{ ignores: ["tests/seamspec/**"] }' if flat else '"ignorePatterns": ["tests/seamspec/"]'
            found.append(("eslint", f"add {what} to {names[0] if names else 'its settings'}"))
    return found


# --- the commands ------------------------------------------------------------------------------------------------


def command(token: str, manager: str) -> str:
    """The command a check runs, through the project's manager; never one that downloads a tool the project lacks,
    but for the pinned biome."""
    if token.startswith("script:"):
        name = token.removeprefix("script:")
        return f"{manager} test" if name == "test" else f"{manager} run {name}"
    if token.startswith("members:"):  # a member without the script would fail the run, but for --if-present
        name = token.removeprefix("members:")
        return f"pnpm -r run --if-present {name}" if manager == "pnpm" else f"npm run {name} --workspaces --if-present"
    if token == PINNED_BIOME:
        return f"npx --yes {BIOME_PACKAGE}@{BIOME_PIN} lint"
    return f"{'pnpm exec' if manager == 'pnpm' else 'npx --no-install'} {TOOLS[token][1]}"


def install(manager: str, locked: bool) -> str:
    if manager == "pnpm":
        return "pnpm install --frozen-lockfile" if locked else "pnpm install --no-frozen-lockfile"
    return "npm ci" if locked else "npm install"


def build(manager: str) -> str:
    """Builds the package of the folder it runs in, when it has a `build` script."""
    return "pnpm run --if-present build" if manager == "pnpm" else "npm run build --if-present"


def valid_checks(checks: Any, *, tests: bool = True) -> bool:
    """Whether recorded checks are ones standard 1 writes: from CHECKS, one of each kind at most, in order, with a
    linter and, but for a workspace's untested member, tests."""
    if not isinstance(checks, list) or not all(isinstance(check, str) and check in CHECKS for check in checks):
        return False
    kinds = [CHECKS[check] for check in checks]
    return kinds == [kind for kind in KINDS if kind in kinds] and {"lint", *(["test"] if tests else [])} <= set(kinds)


def valid_node_file(path: str) -> bool:
    """A recorded `.nvmrc` or `.node-version`, at the root or in a folder below it."""
    folder, _, name = path.rpartition("/")
    parts = folder.split("/") if folder else []
    plain = all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part) for part in parts)
    return name in NODE_FILES and plain and not path.startswith("/")
