"""TypeScript and JavaScript projects as their files describe them (ADR-20261226-1e88, review P14-D, changes A and B).

Read-only and standard library only: `package.json`, the lock files, `.nvmrc`, `tsconfig.json` and the tools' own
settings. Nothing here runs npm or a script. What CI runs is chosen from fixed lists (`CHECKS`), so no text from a
`package.json` reaches a workflow.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from swerepo.detect import NON_PROJECT_DIRS

MANIFEST = "package.json"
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
}
PINNED_BIOME = "pinned:biome-lint"  # no linter of its own: biome at SWERepo's version
CHECKS = {
    **{f"script:{name}": kind for kind in KINDS for name in SCRIPTS[kind]},
    **{token: kind for token, (kind, _) in TOOLS.items()},
    PINNED_BIOME: "lint",
}
TYPE_TOOLS = ("tool:tsc", "tool:tsc-build")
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
    bare = _JSONC.sub(lambda m: m[0] if m[0].startswith('"') else " ", text)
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


def language(root: Path, folder: str = ".") -> str:
    return "TypeScript" if (root / folder / "tsconfig.json").is_file() else "JavaScript"


# --- what counts as a project ----------------------------------------------------------------------------------


def _is_source(name: str) -> bool:
    """A JavaScript or TypeScript file that isn't a tool's settings: `commitlint.config.js` and `.eslintrc.cjs` don't
    make a repository a Node project (review P14-D03)."""
    path = PurePosixPath(name)
    return path.suffix in SOURCES and not path.name.startswith(".") and not path.stem.endswith(".config")


def own_sources(files: Iterable[str], folder: str = ".") -> list[str]:
    """The folder's own source files: none of another project's below it, nor those of tests, scripts or examples."""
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
        if NON_PROJECT_DIRS.intersection(PurePosixPath(name[len(prefix) :]).parts[:-1]):
            continue
        if not any(parent.as_posix() in others for parent in PurePosixPath(name).parents):
            found.append(name)
    return found


def only_tools(root: Path, files: Iterable[str]) -> bool:
    """Whether the root's `package.json` only holds the repository's tools (prettier, commit hooks), so it isn't a
    project: no workspace, nothing to test, start or build, nothing it offers, and no source of its own (P14-D03)."""
    data = manifest(root)
    if data.get("workspaces") or (root / "pnpm-workspace.yaml").is_file():
        return False
    if test_script(data) or {"start", "build"} & scripts(data).keys():
        return False
    if any(data.get(key) for key in ("main", "bin", "exports")) or packages(data) & {"vitest", "jest"}:
        return False
    return not own_sources(files)


def root_project(root: Path, files: Iterable[str]) -> bool:
    """Whether the root holds a Node project CI can run: a `package.json` that isn't tools only, with npm or pnpm."""
    files = list(files)
    if not (root / MANIFEST).is_file() or only_tools(root, files):
        return False
    return read(root, ".", files).manager is not None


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
    git ignores doesn't count."""
    present = set(files)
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
    return (found[0] if found else "npm"), ""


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
    if op == "^" and high != _END:
        return low, (low[0] + 1, 0, 0)  # below 1.0 it is narrower, and no Node line is there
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
    """The Node lines an `engines.node` range allows, oldest first: the supported ones, else the newest ended one it
    allows, else none; None when the range can't be read. A line counts when the range allows any version of it."""
    ranges = []
    for part in declared.split("||"):
        found = _allows(part)
        if found is None:
            return None
        ranges.append(found)

    def fits(line: str) -> bool:
        first, end = (int(line), 0, 0), (int(line) + 1, 0, 0)
        return any(max(low, first) < min(high, end) for low, high in ranges)

    return tuple(line for line in NODE_LINES if fits(line)) or tuple(line for line in _ENDED_LINES if fits(line))[:1]


def _versions(root: Path, folder: str, data: dict[str, Any], present: set[str]) -> tuple[tuple[str, ...], str, str]:
    """(lines, file, note): the file that names one version, else the lines `engines.node` allows, else the pin."""
    for name in NODE_FILES:
        path = _join(folder, name)
        if path in present and _text(root / path).strip():
            return (), path, ""
    declared = _table(data, "engines").get("node")
    if not isinstance(declared, str) or not declared.strip():
        return (NODE_PIN,), "", ""
    found = lines_allowed(declared)
    if found is None:
        return (NODE_PIN,), "", f"can't read its engines.node, so CI tests Node {NODE_PIN}"
    if not found:
        return (NODE_PIN,), "", f"its engines.node allows no Node version SWERepo knows, so CI tests Node {NODE_PIN}"
    if found[0] not in NODE_LINES:
        return found, "", f"its engines.node allows only Node {found[0]}, which no longer gets security fixes"
    return found, "", ""


# --- the checks CI runs (change B.2) ---------------------------------------------------------------------------

_RUNS = re.compile(r"\b(?:npm|pnpm)\s+(?:run|run-script)\s+([\w:.-]+)")


def test_script(data: dict[str, Any]) -> str:
    """The project's own `test` script, or "" for none or the one `npm init` writes, which only fails."""
    text = scripts(data).get("test", "")
    return "" if "no test specified" in text else text


def _expanded(data: dict[str, Any], name: str) -> str:
    """A script's text, followed by those of the scripts it runs with `npm run`."""
    known, found = scripts(data), []
    seen: set[str] = set()
    waiting = [name]
    while waiting:
        current = waiting.pop(0)
        if current in seen or current not in known:
            continue
        seen.add(current)
        found.append(known[current])
        waiting += _RUNS.findall(known[current])
    return " && ".join(found)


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


def _script(data: dict[str, Any], kind: str) -> tuple[str, list[str]]:
    """(the check, notes): the first of the kind's scripts that only checks."""
    notes = []
    for name in SCRIPTS[kind]:
        text = _expanded(data, name)
        if text and not changes_files(text):
            return f"script:{name}", notes
        if text:
            notes.append(f"its {name} script changes files, so CI doesn't run it")
    return "", notes


def choose_checks(root: Path, folder: str) -> tuple[list[str], list[str]]:
    """(checks, notes): what the jobs run, from CHECKS in order: the project's own script for each kind, else the tool
    it has."""
    data = manifest(root, folder)
    has = packages(data)
    biome = BIOME_PACKAGE in has and configured(root, folder, "biome", data)
    found = {"test": "script:test"}  # with no test and no runner it fails, as pytest does (review P14-D03)
    if not test_script(data):
        found["test"] = next((f"tool:{name}" for name in ("vitest", "jest") if name in has), "script:test")

    found["lint"], notes = _script(data, "lint")
    linted = _expanded(data, "lint") if found["lint"] else ""
    if not found["lint"]:
        eslint = "eslint" in has and configured(root, folder, "eslint", data)
        found["lint"] = "tool:biome-lint" if biome else "tool:eslint" if eslint else PINNED_BIOME

    found["format"], said = _script(data, "format")
    notes += said
    if not found["format"]:
        prettier = "prettier" in has and configured(root, folder, "prettier", data)
        if biome and not re.search(r"\bbiome\s+(?:check|ci|format)\b", linted):
            found["format"] = "tool:biome-format"
        elif not biome and prettier and "prettier" not in linted:
            found["format"] = "tool:prettier"

    found["types"], said = _script(data, "types")
    notes += said
    if not found["types"] and (root / folder / "tsconfig.json").is_file():
        other = next((name for name in OTHER_TYPECHECKS if name in has), None)
        if other:
            notes.append(f"it uses {other}, whose files tsc can't read: a typecheck script would have CI check types")
        elif "typescript" not in has:
            notes.append("it has a tsconfig.json but doesn't depend on typescript, so CI doesn't check types")
        else:
            settings = read_jsonc(_text(root / folder / "tsconfig.json"))
            references = isinstance(settings, dict) and settings.get("references")
            found["types"] = "tool:tsc-build" if references else "tool:tsc"
    return [found[kind] for kind in KINDS if found[kind]], notes


def read(root: Path, folder: str, files: Iterable[str]) -> Found:
    """The Node project in `folder` ("." for the root), from disk. `files`: the repository's listing."""
    present = set(files)
    chosen, problem = manager(root, folder, present)
    if chosen is None:
        return Found(None, problem)
    data = manifest(root, folder)
    if not data and _text(root / folder / MANIFEST).strip() != "{}":
        return Found(None, f"{_join(folder, MANIFEST)} can't be read as JSON, so its project gets no jobs")
    lines, file, note = _versions(root, folder, data, present)
    checks, notes = choose_checks(root, folder)
    # npm itself prefers a shrinkwrap when there are both
    locks = [name for name in reversed(LOCKS) if LOCKS[name] == chosen and _join(folder, name) in present]
    return Found(chosen, "", lines, file, locks[0] if locks else "", tuple(checks), (*([note] if note else []), *notes))


def new_notes(root: Path, folder: str, found: Found, files: Iterable[str], ignore: Iterable[str] = ()) -> list[str]:
    """What the plan says once about a project whose jobs it writes: what was left out, no lock file, no tests."""
    where = "" if folder == "." else f"{folder}/: "
    notes = [f"{where}{note}" for note in found.notes]
    if not found.lock:
        name = "pnpm-lock.yaml" if found.manager == "pnpm" else "package-lock.json"
        notes.append(f"{where}no lock file: commit {name}, so CI installs the versions you do")
    data = manifest(root, folder)
    if "script:test" in found.checks and not test_script(data):
        notes.append(f"{where}no test command: its test job fails until package.json has a test script, or vitest or "
                     "jest is a dependency")  # fmt: skip
    elif not has_tests(files, folder, ignore):
        fails = "its test command passes with none, so CI tests nothing until there is one"
        fails = fails if passes_without_tests(data) else "its test job fails until there is one"
        notes.append(f"{where}no tests yet: {fails}")
    return notes


def strict_already(checks: Iterable[str]) -> bool:
    """Whether every check is one the project has already set up, so none starts as advice: it has a linter, and its
    types have a script of their own (or aren't checked)."""
    return not {PINNED_BIOME, *TYPE_TOOLS} & set(checks)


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


def passes_without_tests(data: dict[str, Any]) -> bool:
    """Whether the project's test command passes with no test: Node's own runner, or `--passWithNoTests`."""
    text = _expanded(data, "test")
    return bool(re.search(r"\bnode\b[^&|;]*\s--test\b", text)) or "--passWithNoTests" in text


def uses(root: Path, folder: str, checks: Iterable[str], tool: str) -> bool:
    """Whether the lint or format checks CI runs call `tool` (prettier or biome) with the project's own settings, in a
    script or directly: whether it would read the files SWERepo writes (change B.4)."""
    data = manifest(root, folder)
    for check in checks:
        if check.startswith(f"tool:{tool}"):
            return True
        ours = check.startswith("script:") and CHECKS.get(check) in ("lint", "format")
        if ours and re.search(rf"\b{tool}\b", _expanded(data, check.removeprefix("script:"))):
            return True
    return False


BIOME_SKIPS = ("!!.github/swerepo", "!!.seamspec", "!!tests/seamspec")  # biome 2's `files.includes`


def biome_formats(root: Path, folder: str, checks: Iterable[str]) -> bool:
    """Whether the checks CI runs have biome look at how files are laid out, which it does for JSON too."""
    data = manifest(root, folder)
    texts = [_expanded(data, c.removeprefix("script:")) for c in checks if CHECKS.get(c) in ("lint", "format")]
    return "tool:biome-format" in checks or any(re.search(r"\bbiome\s+(?:check|ci|format)\b", t) for t in texts)


def biome_left(root: Path, checks: Iterable[str]) -> list[str]:
    """What the root's biome settings still have to leave out: SWERepo's and SeamSpec's JSON files. Its settings are
    JSON, so SWERepo has no marked block to add there (review P14-D14)."""
    if not biome_formats(root, ".", checks):
        return []
    text = next((found for name in CONFIGS["biome"] if (found := _text(root / name))), "")
    return [entry for entry in BIOME_SKIPS if entry.lstrip("!") not in text]


# --- the commands ------------------------------------------------------------------------------------------------


def command(token: str, manager: str) -> str:
    """The command a check runs, through the project's manager; never one that downloads a tool the project lacks,
    but for the pinned biome."""
    if token.startswith("script:"):
        name = token.removeprefix("script:")
        return f"{manager} test" if name == "test" else f"{manager} run {name}"
    if token == PINNED_BIOME:
        return f"npx --yes {BIOME_PACKAGE}@{BIOME_PIN} lint"
    return f"{'pnpm exec' if manager == 'pnpm' else 'npx --no-install'} {TOOLS[token][1]}"


def install(manager: str, locked: bool) -> str:
    if manager == "pnpm":
        return "pnpm install --frozen-lockfile" if locked else "pnpm install --no-frozen-lockfile"
    return "npm ci" if locked else "npm install"


def valid_node_file(path: str) -> bool:
    """A recorded `.nvmrc` or `.node-version`, at the root or in a folder below it."""
    folder, _, name = path.rpartition("/")
    parts = folder.split("/") if folder else []
    plain = all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part) for part in parts)
    return name in NODE_FILES and plain and not path.startswith("/")
