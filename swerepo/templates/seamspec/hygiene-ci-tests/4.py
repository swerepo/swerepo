"""Hygiene rule (SWERepo, hygiene/ci-tests@4): the CI workflow still runs the test suite, and `ci-ok` still depends on
it, so an agent can't quietly weaken CI.

In `.github/workflows/swerepo-ci.yml`: a `test` job when the repository's root holds a project (a Python project CI
installs, a Go module, a Cargo package or workspace with a member that isn't listed, or a Node project) or nothing is
listed, and a `test-<project>` job for every folder in `.swerepo.toml`'s `[projects] listed`. Each runs its project's
test runner, read from the project's files first and `[projects.inputs."<folder>"] stack` second: pytest the way its
package manager does (`uv run [options] pytest`, `uv run --no-project python -m pytest`, `uvx poetry@<version> run
pytest`; options such as `--locked` or `--directory <folder>` allowed), `go test`, or `cargo test` (`cargo
+<toolchain> test` too), as a command of its own at the top of a step's script, not masked (`|| …`, `; …`, `| …`, `…
&`, `--version`, `--help`, `-h`; pytest's `--collect-only`; Go's `-c`, `-n` and `-list`; Cargo's `--no-run`, `--list`
and `--ignored`; `&& …` only as the script's last command; folded `run: >` blocks and lines ending in a backslash are
joined first), and neither the job nor that step is switched off (`if: false`, also quoted or as `${{ false }}`) or
allowed to fail (`continue-on-error: true`, likewise). `ci-ok`'s `needs:` names each of these jobs, and `ci-ok` still
fails when one of them fails: it runs `if: always()` (a skipped required check counts as passed), isn't allowed to
fail, and has a step, neither switched off nor allowed to fail, that reads the jobs' results into a variable (`NEEDS:
${{ toJSON(needs) }}`, then `var=$(… "$NEEDS" …)` with `.result` in the script) and fails on it: `if [ -n "$var" ];
then`, then `exit` with a non-zero number before any other `exit` and before the `fi`. Either step stops at its first
failing command: GitHub's own `bash` or `sh` (not another `shell:`), no `set +e`, and no `exit` before it. Read as
text, not parsed as YAML: action pins, comments and the order of jobs don't matter.

A Node project's job runs `npm test`, `pnpm test` (or `run test`), or vitest or jest through `npx`, `npm exec` or
`pnpm exec`, in the project's folder (`working-directory:` and `cd` are followed). While other members of its workspace
are listed, it does so in each member left that has tests: one tested member doesn't stand for the rest. Every
member's script at once (`--workspaces`, `pnpm -r`) counts only while a member has one, and `--if-present` only there:
anywhere else it would hide a deleted script. Options that run nothing don't count (`--version`, `--help`, `vitest
list`, `jest --listTests`, `--passWithNoTests`). What the project's own `test` script does stays with review. Standard
library and pytest only.
"""

from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
import shlex
import subprocess
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
WORKFLOW = ".github/workflows/swerepo-ci.yml"
JOB = re.compile(r"^  (?P<name>[A-Za-z0-9_-]+):\s*(?:#.*)?$")
OPTIONS = r"(?: (?:--directory|--project|-C) [^\s;&|]+| --?[A-Za-z0-9][\w-]*(?:=[^\s;&|]+)?)*"
RUNNER = rf"(?:uv run{OPTIONS}|uvx poetry(?:@[0-9][\w.+!-]*)?{OPTIONS} run{OPTIONS})"
PYTEST = re.compile(rf"^{RUNNER} (?:python -m )?pytest(?P<rest>(?:\s.*)?)$")
GO_TEST = re.compile(r"^go test(?P<rest>(?:\s.*)?)$")
CARGO_TEST = re.compile(r"^cargo(?: \+[\w.-]+)? test(?P<rest>(?:\s.*)?)$")
MASKED = r"\||;|(?<!&)&(?!&)|(?:^|\s)(?:--version|--help|-h{flags})(?:[\s=]|$)"
# each runner, by stack: its command, and what keeps it from running the tests (listing, compiling only, help)
RUNNERS = {
    "python": ("pytest", PYTEST, re.compile(MASKED.format(flags="|--collect-only|--co"))),
    "go": ("go test", GO_TEST, re.compile(MASKED.format(flags="|--?help|--?c|--?n|--?list"))),
    "rust": ("cargo test", CARGO_TEST, re.compile(MASKED.format(flags="|--no-run|--list|--ignored"))),
}
OFF = re.compile(r"^\s*if:\s*(?:\$\{\{\s*)?[\'\"]?false[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$", re.IGNORECASE)
MAY_FAIL = re.compile(
    r"^\s*continue-on-error:\s*(?:\$\{\{\s*)?[\'\"]?true[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$", re.IGNORECASE
)
ALWAYS = re.compile(r"^    if:\s*(?:\$\{\{\s*)?always\(\)\s*(?:\}\})?\s*(?:#.*)?$")
NEEDS_ENV = re.compile(r"^\s*NEEDS:\s*\$\{\{\s*toJSON\(needs\)\s*\}\}\s*(?:#.*)?$")
EXIT = re.compile(r"^(?:exit|return)\b(?P<code>.*)$")
FAILS = re.compile(r"^\s*[1-9][0-9]*\s*$")  # `exit 1`: a non-zero number
ERREXIT_OFF = re.compile(r"\bset\b[^;&|]*(?:\s\+[A-Za-z]*e|\+o\s+errexit)")  # `set +e`, `set +eu`, `set +o errexit`
SHELL = re.compile(r"^\s*shell:\s*(?P<shell>.*?)\s*(?:#.*)?$")
ASSIGN = re.compile(r"^(?P<var>[A-Za-z_][A-Za-z0-9_]*)=\$\(.*\$\{?NEEDS\b")
OPENS = re.compile(r"^(?:if|for|while|until|case|select)\b|\{$")
CLOSES = re.compile(r"(?:^|;\s*)(?:fi|done|esac|\})$")
NEEDS_INLINE = re.compile(r"^    needs:\s*\[(?P<items>[^\]]*)\]")
NEEDS_BLOCK = re.compile(r"^    needs:\s*(?:#.*)?$")
NEEDS_ITEM = re.compile(r"^      -\s+(?P<name>[A-Za-z0-9_-]+)\s*(?:#.*)?$")
STEP = re.compile(r"^      - ")
WORKDIR = re.compile(r"^\s*working-directory:\s*(?P<folder>.*?)\s*(?:#.*)?$")
CD = re.compile(r"^cd (?P<folder>[\w@./-]+)$")
MASKED_ALONE = r"\||;|(?<!&)&(?!&)"
# what makes `npm test`, vitest or jest run nothing, or pass with nothing: options, spelled `--listTests` or
# `--list-tests`, and a command of theirs in place of `run`
IDLE = {"version", "help", "listtests", "passwithnotests", "showconfig", "init", "clearcache", "standalone", "listtags"}
IDLE_COMMANDS = {"list", "init", "bench", "related", "complete"}
EVERY = {"npm": {"--workspaces", "-ws"}, "pnpm": {"-r", "--recursive"}}  # each workspace member at once
QUIET = {"--silent", "-s", "--include-workspace-root", "-iwr", "--stream", "--parallel", "--aggregate-output"}


# --- the reading, the same as SWERepo's own (swerepo/globs.py, detect.py and node.py) ---------------------------------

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
MANAGERS = ("npm", "pnpm")
UNSUPPORTED_MANAGERS = ("yarn", "bun")
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}  # fmt: skip
SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_PROJECT_FILES = frozenset({MANIFEST, "pyproject.toml", "setup.py", "go.mod", "Cargo.toml"})
_FLOW_ITEM = re.compile(r"""\s*('(?:[^']|'')*'|"[^"\\]*"|[^,'"\[\]{}]+)\s*(?:,|$)""")
_TEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
_TEST_DIRS = frozenset({"test", "tests", "__tests__"})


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


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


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


def can_test(root: Path, member: str, files: Iterable[str]) -> bool:
    """Whether an unlisted workspace member's tests can run: a test script, or test files and a runner it finds."""
    data = manifest(root, member)
    if own_test_script(data):
        return True
    has = packages(data) | packages(manifest(root, workspace_of(root, member) or member))
    return bool(has & {"vitest", "jest"}) and has_tests(files, member)


def valid_member(folder: str) -> bool:
    """A workspace member's folder SWERepo can write into a workflow and a command: plain names, `@scope/` included."""
    plain = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@-]*", folder)
    return bool(plain) and all(part not in ("", ".", "..") for part in folder.split("/"))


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


# --- the rule ---------------------------------------------------------------------------------------------------------


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _jobs(text: str) -> dict[str, list[str]]:
    """Each job's lines, by name: the jobs under `jobs:`, at two spaces."""
    jobs: dict[str, list[str]] = {}
    current, inside = None, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            inside, current = line.rstrip().startswith("jobs:"), None
            continue
        match = JOB.match(line) if inside else None
        if match:
            current = match["name"]
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return jobs


def _defaults(lines: list[str], indent: int) -> list[str]:
    """The lines of a `defaults:` key at `indent` spaces: the workflow's (0) or a job's (4)."""
    found: list[str] = []
    inside = False
    for line in lines:
        if line.strip() and _indent(line) <= indent:
            inside = _indent(line) == indent and line.strip().startswith("defaults:")
        elif inside:
            found.append(line)
    return found


def _job_keys(lines: list[str]) -> list[str]:
    """The job's own keys (four spaces), not those of its steps."""
    return [line for line in lines if _indent(line) == 4]


def _steps(lines: list[str]) -> list[list[str]]:
    """The job's steps: each from its `- ` at six spaces to the next one, or the end of `steps:`."""
    steps: list[list[str]] = []
    inside = False
    for line in lines:
        if _indent(line) <= 4:
            inside = line.strip().startswith("steps:")
            continue
        if inside and STEP.match(line):
            steps.append(["        " + line[8:]])  # `- key: value` read as the step's first key, at eight spaces
        elif inside and steps:
            steps[-1].append(line)
    return steps


def _commands(step: list[str]) -> list[str]:
    """The shell commands a step runs: `run: …`, or a `run: |` block's lines; a folded `run: >` block is one command,
    and a line ending in `\\` goes on with the next."""
    commands: list[str] = []
    for i, line in enumerate(step):
        key = line.strip()
        if _indent(line) != 8 or not key.startswith("run:"):
            continue
        value = key[4:].strip()
        if value and value[0] not in "|>":
            commands.append(value)
            continue
        block = []
        for later in step[i + 1 :]:
            if _indent(later) <= 8:
                break
            block.append(later.strip())
        if value.startswith(">"):
            block = [" ".join(block)]
        joined: list[str] = []
        for text in block:
            if joined and joined[-1].endswith("\\"):
                joined[-1] = joined[-1][:-1].rstrip() + " " + text
            else:
                joined.append(text)
        commands += joined
    return commands


def _shell_ok(lines: list[str]) -> bool:
    """No `shell:` other than GitHub's own `bash` or `sh` (both stop at the first failing command)."""
    return all(m["shell"].strip("'\"") in ("bash", "sh") for line in lines if (m := SHELL.match(line)))


def _script(step: list[str], shell_ok: bool) -> list[tuple[int, str]] | None:
    """The step's commands with their depth (0: the top of the script, 1: inside one `if`, `for` …), comments off;
    None when the step doesn't stop at a failing command: switched off, allowed to fail, another shell or `set +e`."""
    if not shell_ok or not _shell_ok(step):
        return None
    if any(_indent(line) == 8 and (OFF.match(line) or MAY_FAIL.match(line)) for line in step):
        return None
    script, depth = [], 0
    for command in _commands(step):
        line = command.split("#", 1)[0].strip()
        if ERREXIT_OFF.search(line):
            return None
        if not line:
            continue
        closes = bool(CLOSES.search(line))
        if closes and not OPENS.search(line):
            depth = max(depth - 1, 0)
        script.append((depth, line))
        if OPENS.search(line) and not closes:
            depth += 1
    return script


def _runs_the_tests(step: list[str], shell_ok: bool = True, stack: str = "python") -> bool:
    """Whether a failing test fails the step: the stack's runner (pytest through `uv run` or Poetry, `go test`,
    `cargo test`) at the top of the script, not masked, with no `exit` before it, and `&& …` after it only as the
    script's last command."""
    _, command, masked = RUNNERS[stack]
    script = _script(step, shell_ok)
    for i, (depth, line) in enumerate(script or []):
        if depth == 0 and EXIT.match(line):
            return False
        match = command.match(line) if depth == 0 else None
        if match and not masked.search(match["rest"]) and ("&&" not in match["rest"] or i == len(script) - 1):
            return True
    return False


def _folder(lines: list[str], inherited: str = ".") -> str:
    """The folder a step's keys, or a `defaults:`, name with `working-directory:`, from the repository's root."""
    for line in lines:
        if match := WORKDIR.match(line):
            return posixpath.normpath(match["folder"].strip("'\"") or ".")
    return inherited


def _runs_node_tests(command: str, members: bool) -> bool:
    """Whether one command runs a Node project's tests: `npm test`, `pnpm test` or `run test`; vitest or jest through
    `npx`, `npm exec` or `pnpm exec`; or, with `members`, every workspace member's `test` script at once, the only
    place `--if-present` counts: on one project's own it would hide a deleted script. Any other option of npm's or
    pnpm's (`--prefix`, `--version`, a shortened `--if-pres`) and whatever makes the tests' tool run nothing don't."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or words[0] not in ("npm", "pnpm", "npx"):
        return False
    manager, words = words[0], words[1:]
    options: list[str] = []
    while words and words[0].startswith("-"):
        options.append(words.pop(0))
    if manager == "npx" or (words and words[0] in ("exec", "vitest", "jest") and not options):
        if manager != "npx" and (words[0] == "exec" or manager == "npm"):
            if words.pop(0) != "exec":
                return False  # `npm vitest` is no command
            if words[:1] == ["--"]:
                words.pop(0)
        if not {*options} <= {"--no-install", "--no", "--yes", "-y", "--"} or words[:1] not in (["vitest"], ["jest"]):
            return False
        return _tests_something(words[1:])
    if words and words[0] in ("run", "run-script"):
        words.pop(0)
        while words and words[0].startswith("-"):
            options.append(words.pop(0))
    if words[:1] != ["test"]:
        return False
    passed = words[1:]
    if manager == "npm":  # npm takes its own options wherever they are, up to `--`
        end = passed.index("--") if "--" in passed else len(passed)
        options += [word for word in passed[:end] if word.startswith("-")]
        passed = [word for word in passed[:end] if not word.startswith("-")] + passed[end + 1 :]
    every, hidden = EVERY[manager] & {*options}, "--if-present" in options
    if not {*options} <= {*EVERY[manager], *QUIET, "--if-present"} or (every and not members) or (hidden and not every):
        return False
    return _tests_something(passed)


def _tests_something(passed: list[str]) -> bool:
    """Whether what is passed to the tests' tool leaves it running them."""
    names = {word.split("=", 1)[0].replace("-", "").lower() for word in passed if word.startswith("--")}
    return not ({"-v", "-h"} & {*passed} or names & IDLE or (passed and passed[0] in IDLE_COMMANDS))


def _tests_in(step: list[str], shell_ok: bool, start: str) -> list[tuple[str, bool]]:
    """Where a step runs Node tests whose failure fails it: each folder, and whether only every member's at once does
    (as `_runs_the_tests` reads the other stacks: at the top of the script, not masked, no `exit` before it, and in a
    line with `&&` only as the script's last). `start`: the job's own folder; a `cd` before it counts."""
    script, here = _script(step, shell_ok) or [], _folder([line for line in step if _indent(line) == 8], start)
    found = []
    for i, (depth, line) in enumerate(script):
        if depth:
            continue
        if EXIT.match(line):
            break
        parts = [part.strip() for part in line.split("&&")]
        while parts and (match := CD.match(parts[0])):
            here = posixpath.normpath(posixpath.join(here, match["folder"]))
            parts.pop(0)
        if not parts or re.search(MASKED_ALONE, line) or ("&&" in line and i < len(script) - 1):
            continue
        found += [(here, True)] if _runs_node_tests(parts[0], True) else []
        found += [(here, False)] if _runs_node_tests(parts[0], False) else []
    return found


def _judges(step: list[str], shell_ok: bool = True) -> bool:
    """Whether a step fails `ci-ok` when a needed job's result is wrong: it reads the results into a variable, then
    `if [ -n "$var" ]; then` … `exit N` (N not 0) … `fi`, with no `exit` before that one."""
    script = _script(step, shell_ok)
    if script is None or not any(NEEDS_ENV.match(line) for line in step) or ".result" not in str(script):
        return False
    var = None
    for i, (depth, line) in enumerate(script):
        if depth == 0 and (match := ASSIGN.match(line)):
            var = match["var"]
            continue
        exits = EXIT.match(line)
        if exits and (depth == 0 or var is None):
            return False  # nothing after it runs
        if var is None or depth != 0:
            continue
        if re.match(rf"^{var}=", line):
            var = None  # overwritten: no longer the results
        elif re.fullmatch(rf'if \[\[? -n "\$\{{?{var}\}}?" \]\]?; then', line):
            for later_depth, later in script[i + 1 :]:
                if later_depth == 0:
                    return False  # the `fi` came first
                if later_depth == 1 and (code := EXIT.match(later)):
                    return bool(FAILS.match(code["code"])) and later.startswith("exit")
            return False
    return False


def _needs(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if match := NEEDS_INLINE.match(line):
            return [item.strip().strip("'\"") for item in match["items"].split(",") if item.strip()]
        if NEEDS_BLOCK.match(line):
            names = []
            for later in lines[i + 1 :]:  # the list ends where `needs:` ends
                item = NEEDS_ITEM.match(later)
                if item is None:
                    break
                names.append(item["name"])
            return names
    return []


def _job_name(folder: str) -> str:
    return "test-" + re.sub(r"[^a-z0-9-]+", "-", folder.lower()).strip("-")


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


def _names(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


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


def _stack(root: Path, folder: str, recorded: object) -> str:
    """A listed project's stack: from its files first (Python, Go, Rust, then Node, as SWERepo reads them), so editing
    `.swerepo.toml` alone can't change the runner; then the stack recorded for it; else Python."""
    path = root / folder
    if _python(path, any_pyproject=True):
        return "python"
    if (path / "go.mod").is_file():
        return "go"
    if (path / "Cargo.toml").is_file():
        return "rust"
    if (path / MANIFEST).is_file():
        return "node"
    return recorded if isinstance(recorded, str) and recorded in (*RUNNERS, "node") else "python"


def _node_tests(
    root: Path, folder: str, listed: list[str], skipped: list[str], files: list[str]
) -> list[tuple[str, bool]]:
    """The folders a Node project's job must run tests in, each with whether its workspace members' own scripts may
    stand for it. With a member listed, the job is the others': each one that has a test, or, while none has, the
    first, whose `npm test` fails until one does. With nothing left to test it is its own folder's, so that a job that
    checks nothing never passes (review P14-F03)."""
    members = workspace_members(root, folder, files)
    if set(members) & set(listed):
        left = _left(root, folder, listed, files, skipped)
        return [(member, False) for member in [m for m in left if can_test(root, m, files)] or left[:1] or [folder]]
    return [(folder, any(own_test_script(manifest(root, member)) for member in members))]


def _expected(root: Path = ROOT) -> list[tuple]:
    """The test jobs the workflow must have, each with its project's stack, and for Node where it must run tests."""
    projects = _toml(root / ".swerepo.toml").get("projects", {})
    projects = projects if isinstance(projects, dict) else {}
    listed, skipped = _names(projects.get("listed")), _names(projects.get("not_covered"))
    files = _tracked_files(root)
    inputs = projects.get("inputs", {})
    inputs = inputs if isinstance(inputs, dict) else {}

    def recorded(folder: str) -> object:
        values = inputs.get(folder)
        return values.get("stack") if isinstance(values, dict) else None

    def job(name: str, folder: str, stack: str) -> tuple:
        return (name, stack, _node_tests(root, folder, listed, skipped, files)) if stack == "node" else (name, stack)

    stack = _root_project(root, listed, skipped)
    root_job = [job("test", ".", stack or "python")] if stack or not listed else []
    return [*root_job, *(job(_job_name(folder), folder, _stack(root, folder, recorded(folder))) for folder in listed)]


def _problems(text: str, expected: list[str] | list[tuple]) -> list[str]:
    """What's wrong, in order. `expected`: the test jobs, each a name (a Python project's), (name, stack) or, for a
    Node project, (name, "node", where it must run tests)."""
    jobs, top = _jobs(text), _shell_ok(_defaults(text.splitlines(), 0))
    if "ci-ok" not in jobs:
        return ["no ci-ok job"]
    needs, problems = _needs(jobs["ci-ok"]), []
    if any(OFF.match(line) for line in _job_keys(jobs["ci-ok"])):
        problems.append("ci-ok is switched off")
    if any(MAY_FAIL.match(line) for line in _job_keys(jobs["ci-ok"])):
        problems.append("ci-ok is allowed to fail")
    if not any(ALWAYS.match(line) for line in _job_keys(jobs["ci-ok"])):
        problems.append("ci-ok doesn't run when a job fails (if: always())")
    if not any(_judges(step, top and _shell_ok(_defaults(jobs["ci-ok"], 4))) for step in _steps(jobs["ci-ok"])):
        problems.append("ci-ok doesn't fail when a needed job fails")
    for item in expected:
        name, stack, *where = (item, "python") if isinstance(item, str) else item
        lines = jobs.get(name)
        if lines is None:
            problems.append(f"no {name} job")
            continue
        keys = _job_keys(lines)
        if any(OFF.match(line) for line in keys):
            problems.append(f"{name} is switched off")
        if any(MAY_FAIL.match(line) for line in keys):
            problems.append(f"{name} is allowed to fail")
        shell_ok = top and _shell_ok(_defaults(lines, 4))
        if stack == "node":
            start = _folder(_defaults(lines, 4), _folder(_defaults(text.splitlines(), 0)))
            ran = {one for step in _steps(lines) for one in _tests_in(step, shell_ok, start)}
            for folder, members in where[0]:
                if (folder, False) not in ran and not (members and (folder, True) in ran):
                    place = "at the root" if folder == "." else f"in {folder}"
                    problems.append(f"{name} doesn't run npm test, pnpm test, vitest or jest {place}")
        elif not any(_runs_the_tests(step, shell_ok, stack) for step in _steps(lines)):
            problems.append(f"{name} doesn't run {RUNNERS[stack][0]}")
        if name not in needs:
            problems.append(f"ci-ok doesn't need {name}")
    return problems


def test_ci_still_runs_the_tests_and_ci_ok_needs_them():
    workflow = ROOT / WORKFLOW
    assert workflow.is_file(), f"{WORKFLOW} is missing"
    expected = _expected()
    assert expected, "no test job expected"  # never true: without a listed project, the root's test job is
    assert _problems(workflow.read_text(encoding="utf-8", errors="replace"), expected) == []


SAMPLE = """name: swerepo-ci
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@0123456789012345678901234567890123456789  # v9.9.9
        with:
          persist-credentials: false
      - run: uv sync --locked
      - run: uv run pytest
  test-services-api:
    runs-on: ubuntu-latest
    steps:
      - name: tests
        run: |
          uv sync --locked
          uv run --locked pytest -q
  ci-ok:
    if: always()
    needs: [test, test-services-api]
    runs-on: ubuntu-latest
    steps:
      - name: every job passed
        env:
          NEEDS: ${{ toJSON(needs) }}
        run: |
          wrong=$(printf '%s' "$NEEDS" | jq -r 'to_entries[] | select(.value.result != "success") | .key')
          if [ -n "$wrong" ]; then
            exit 1
          fi
"""
BOTH = ["test", "test-services-api"]


def test_the_workflow_is_read_as_text():
    assert _problems(SAMPLE, ["test", _job_name("services/API")]) == []
    assert _problems(SAMPLE.replace("      - run: uv run pytest\n", "      - run: echo skipped\n", 1), ["test"])
    assert _problems(SAMPLE.replace("needs: [test, ", "needs: ["), ["test"]) == ["ci-ok doesn't need test"]
    assert _problems(SAMPLE, ["test", "test-web"]) == ["no test-web job"]
    off = SAMPLE.replace("  test:\n", "  test:\n    if: false\n", 1)
    assert _problems(off, ["test"]) == ["test is switched off"]
    may_fail = SAMPLE.replace("  test:\n", "  test:\n    continue-on-error: true\n", 1)
    assert _problems(may_fail, ["test"]) == ["test is allowed to fail"]


def test_a_test_step_switched_off_or_masked_doesnt_count():
    step = "      - run: uv run pytest\n"
    for weakened in (
        "      - run: uv run pytest\n        if: false\n",
        "      - if: ${{ false }}\n        run: uv run pytest\n",
        "      - run: uv run pytest\n        continue-on-error: true\n",
        "      - run: uv run pytest || true\n",
        "      - run: uv run pytest; true\n",
        "      - run: uv run pytest --version\n",
        "      - run: uv run pytest --collect-only\n",
        "      - run: uv run pytest --help\n",
        "      - run: uv run pytest -h\n",
        "      - run: uv run pytest --co\n",
        "      - run: echo uv run pytest\n",
        "      - run: uv run pytest &\n",
        "      - if: 'false'\n        run: uv run pytest\n",
        "      - if: False\n        run: uv run pytest\n",
        "      - continue-on-error: ${{ true }}\n        run: uv run pytest\n",
        "      - run: >\n          uv run pytest\n          || true\n",
        "      - run: |\n          uv run pytest \\\n            --collect-only\n",
        "      - run: |\n          set +e\n          uv run pytest\n          echo done\n",  # the step goes on
        "      - run: |\n          uv run pytest && echo passed\n          echo finished\n",
        "      - run: uv run pytest | tee pytest.log\n",  # no pipefail: tee's status counts
        "      - run: |\n          exit 0\n          uv run pytest\n",
        "      - run: |\n          if false; then\n            uv run pytest\n          fi\n",
        "      - run: uv run pytest\n        shell: bash {0}\n",  # no -e
        "      - run: uv run python -c pytest\n",
        "      - run: uvx poetry@2.5.2 run pytest --collect-only\n",
        "      - run: uvx poetry@2.5.2 run pytest || true\n",
        "      - run: uv run --directory ; pytest\n",
        "      - run: poetry pytest\n",
    ):
        assert _problems(SAMPLE.replace(step, weakened, 1), ["test"]) == ["test doesn't run pytest"], weakened
    assert _problems(SAMPLE.replace(step, "      - run: uv run --locked pytest -x\n", 1), ["test"]) == []
    joined = "      - run: |\n          uv run pytest \\\n            -q\n"
    assert _problems(SAMPLE.replace(step, joined, 1), ["test"]) == []
    assert _problems(SAMPLE.replace(step, "      - run: uv run pytest && echo done\n", 1), ["test"]) == []
    last = "      - run: |\n          uv sync\n          uv run pytest && echo passed\n"
    assert _problems(SAMPLE.replace(step, last, 1), ["test"]) == []
    assert _problems(SAMPLE.replace(step, "      - run: uv run pytest\n        shell: bash\n", 1), ["test"]) == []


def test_a_shell_set_for_the_job_or_the_workflow_counts():
    no_e = "    defaults:\n      run:\n        shell: bash {0}\n"
    job = SAMPLE.replace("  test:\n    runs-on: ubuntu-latest\n", "  test:\n" + no_e + "    runs-on: ubuntu-latest\n")
    assert _problems(job, ["test"]) == ["test doesn't run pytest"]
    folder = "    defaults:\n      run:\n        working-directory: services/api\n"
    assert _problems(SAMPLE.replace("  test:\n", "  test:\n" + folder, 1), ["test"]) == []
    workflow = SAMPLE.replace("jobs:\n", "defaults:\n  run:\n    shell: bash {0}\njobs:\n")
    assert _problems(workflow, ["test"]) == [
        "ci-ok doesn't fail when a needed job fails",
        "test doesn't run pytest",
    ]


def test_ci_ok_itself_switched_off_or_allowed_to_fail():
    head = "  ci-ok:\n    if: always()\n"
    off = SAMPLE.replace(head, "  ci-ok:\n    if: ${{ false }}\n")
    assert _problems(off, BOTH) == ["ci-ok is switched off", "ci-ok doesn't run when a job fails (if: always())"]
    allowed = "  ci-ok:\n    if: always()\n    continue-on-error: 'true'\n"
    assert _problems(SAMPLE.replace(head, allowed), BOTH) == ["ci-ok is allowed to fail"]
    assert _problems(SAMPLE.replace(head, "  ci-ok:\n    if: ${{ always() }}\n"), BOTH) == []


def test_ci_ok_still_fails_when_a_job_fails():
    gate = "      - name: every job passed\n"
    judge = SAMPLE[SAMPLE.index(gate) :]
    cases = {
        "echo ok": SAMPLE.replace(judge, "      - run: echo ok\n"),
        "no exit": SAMPLE.replace("            exit 1\n", "            echo failed\n"),
        "exit masked": SAMPLE.replace("            exit 1\n", "            echo exit 1\n"),
        "no results": SAMPLE.replace("          NEEDS: ${{ toJSON(needs) }}\n", "          NEEDS: '{}'\n"),
        "step off": SAMPLE.replace(gate, gate + "        if: false\n"),
        "step may fail": SAMPLE.replace(gate, gate + "        continue-on-error: true\n"),
        "never true": SAMPLE.replace('if [ -n "$wrong" ]; then', "if false; then"),
        "exit 0 first": SAMPLE.replace("          wrong=$(", "          exit 0\n          wrong=$("),
        "exit 0 inside": SAMPLE.replace("            exit 1\n", "            exit 0\n            exit 1\n"),
        "overwritten": SAMPLE.replace("          if [ -n", '          wrong=""\n          if [ -n'),
        "errexit off": SAMPLE.replace("          wrong=$(", "          set +e\n          wrong=$("),
        "another shell": SAMPLE.replace(gate, gate + "        shell: python\n"),
    }
    for case, text in cases.items():
        assert _problems(text, BOTH) == ["ci-ok doesn't fail when a needed job fails"], case
    no_always = SAMPLE.replace("  ci-ok:\n    if: always()\n", "  ci-ok:\n")
    assert _problems(no_always, BOTH) == ["ci-ok doesn't run when a job fails (if: always())"]


def test_a_needs_list_ends_where_it_ends():
    listed = "    needs:\n      - test\n      - test-services-api\n"
    assert _problems(SAMPLE.replace("    needs: [test, test-services-api]\n", listed), BOTH) == []
    later = "    needs:\n      - test-services-api\n    runs-on: ubuntu-latest\n    steps:\n      - test\n"
    block = SAMPLE.replace("    needs: [test, test-services-api]\n    runs-on: ubuntu-latest\n    steps:\n", later)
    assert _problems(block, BOTH) == ["ci-ok doesn't need test"]  # `- test` under steps isn't in needs


def test_each_package_managers_test_command_counts():
    step = "      - run: uv run pytest\n"
    for command in (
        "uv run pytest --ignore=services/api",
        "uv run --no-project python -m pytest",
        "uvx poetry@2.5.2 run pytest",
        "uvx poetry run python -m pytest -q",
        "uv run --directory services/api pytest",
        "uv run --locked --directory=services/api python -m pytest",
    ):
        assert _problems(SAMPLE.replace(step, f"      - run: {command}\n", 1), ["test"]) == [], command


def test_a_root_test_job_only_where_the_root_has_a_project(tmp_path: Path):
    api, py = ("test-services-api", "python"), ("test", "python")
    (tmp_path / ".swerepo.toml").write_text('[projects]\nlisted = ["services/api"]\n')
    assert _expected(tmp_path) == [api]  # no project at the root
    (tmp_path / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["services/*"]\n')
    assert _expected(tmp_path) == [api]  # a uv workspace's root without [project]
    (tmp_path / "pyproject.toml").write_text('[tool.poetry]\nname = "app"\n')
    assert _expected(tmp_path) == [py, api]
    (tmp_path / "pyproject.toml").unlink()
    (tmp_path / "requirements.txt").write_text("requests\n")
    assert _expected(tmp_path) == [py, api]
    (tmp_path / "requirements.txt").unlink()
    (tmp_path / ".swerepo.toml").write_text("")
    assert _expected(tmp_path) == [py]  # nothing listed: the root's test job, whatever the root holds
    rootless = SAMPLE.replace("needs: [test, ", "needs: [").replace(
        SAMPLE[SAMPLE.index("  test:\n") : SAMPLE.index("  test-services-api:\n")], ""
    )
    assert _problems(rootless, ["test-services-api"]) == []
    assert _problems(rootless, ["test", "test-services-api"]) == ["no test job"]


def test_each_project_runs_its_own_stacks_runner(tmp_path: Path):
    listed = '[projects]\nlisted = ["cli", "services/api"]\n[projects.inputs."cli"]\nstack = "rust"\n'
    (tmp_path / ".swerepo.toml").write_text(listed)
    assert _expected(tmp_path) == [("test-cli", "rust"), ("test-services-api", "python")]  # the record, then Python
    (tmp_path / "services" / "api").mkdir(parents=True)
    (tmp_path / "services" / "api" / "go.mod").write_text("module example.com/api\n")
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli" / "pyproject.toml").write_text("[tool.ruff]\n")
    assert _expected(tmp_path) == [("test-cli", "python"), ("test-services-api", "go")]  # the files over the record
    (tmp_path / "go.mod").write_text("module example.com/root\n")
    assert _expected(tmp_path)[0] == ("test", "go")
    (tmp_path / "go.mod").unlink()
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "root"\n')
    assert _expected(tmp_path)[0] == ("test", "rust")


def test_a_cargo_workspace_has_a_root_job_while_a_member_isnt_listed(tmp_path: Path):
    (tmp_path / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\nexclude = ["crates/old"]\n')
    for name in ("api", "core", "old"):
        (tmp_path / "crates" / name).mkdir(parents=True)
        (tmp_path / "crates" / name / "Cargo.toml").write_text(f'[package]\nname = "{name}"\n')
    (tmp_path / ".swerepo.toml").write_text('[projects]\nlisted = ["crates/api"]\n')
    assert _expected(tmp_path) == [("test", "rust"), ("test-crates-api", "rust")]  # crates/core isn't listed
    (tmp_path / ".swerepo.toml").write_text('[projects]\nlisted = ["crates/api", "crates/core"]\n')
    assert _expected(tmp_path) == [("test-crates-api", "rust"), ("test-crates-core", "rust")]  # old is excluded


def test_go_and_cargo_test_steps_switched_off_or_masked_dont_count():
    step = "      - run: uv run pytest\n"
    go, cargo = [("test", "go")], [("test", "rust")]
    for good in ("go test ./...", "go test -race -count=1 ./...", "go test -run TestAPI ./..."):
        assert _problems(SAMPLE.replace(step, f"      - run: {good}\n", 1), go) == [], good
    for good in ("cargo test --workspace --locked", "cargo +1.80 test -p api", "cargo test -- --include-ignored"):
        assert _problems(SAMPLE.replace(step, f"      - run: {good}\n", 1), cargo) == [], good
    for weak in (
        "go test -c ./...",
        "go test -list . ./...",
        "go test -list=. ./...",
        "go test -n ./...",
        "go test --help",
        "go test ./... || true",
        "go vet ./...",
        "echo go test ./...",
        "uv run pytest",
    ):
        assert _problems(SAMPLE.replace(step, f"      - run: {weak}\n", 1), go) == ["test doesn't run go test"], weak
    for weak in (
        "cargo test --no-run",
        "cargo test -- --list",
        "cargo test -- --ignored",
        "cargo build",
        "cargo test --locked | tee test.log",
        "cargo test -h",
        "go test ./...",
    ):
        expected = ["test doesn't run cargo test"]
        assert _problems(SAMPLE.replace(step, f"      - run: {weak}\n", 1), cargo) == expected, weak
    off = "      - run: go test ./...\n        continue-on-error: true\n"
    assert _problems(SAMPLE.replace(step, off, 1), go) == ["test doesn't run go test"]


NODE = """name: swerepo-ci
jobs:
  test:
    steps:
      - run: npm ci
      - run: npm test
        working-directory: packages/a
      - run: npx --no-install vitest run
        working-directory: packages/b
  test-services-web:
    defaults:
      run:
        working-directory: services/web
    steps:
      - run: npm ci
        working-directory: .
      - run: npm test
"""
NODE += SAMPLE[SAMPLE.index("  ci-ok:\n") :].replace("test-services-api", "test-services-web")


def _node_problems(command: str, *, members: bool = False, key: str = "") -> list[str]:
    text = NODE.replace("      - run: npm test\n  ci-ok:", f"      - run: {command}\n{key}  ci-ok:")
    assert command == "npm test" or text != NODE
    return _problems(text, [("test-services-web", "node", [("services/web", members)])])


def test_node_test_steps():
    for good in (
        "npm test",
        "npm run test",
        "npm test -- --coverage",
        "npm run -s test",
        "pnpm test",
        "pnpm run test --coverage",
        "npx --no-install vitest run",
        "npx --no-install jest --ci",
        "pnpm exec vitest run --coverage",
        "npm exec -- jest --ci",
        "npm test && echo passed",
        "cd ../web && npm test",
    ):
        assert _node_problems(good) == [], good
    wrong = ["test-services-web doesn't run npm test, pnpm test, vitest or jest in services/web"]
    for weak in (
        "npm test --if-present",
        "npm run --if-pres test",
        "pnpm run --if-present test",
        "npm test --version",
        "npm --help test",
        "npm --prefix ../api test",
        "npm test -w packages/a",
        "npm test -- --passWithNoTests",
        "npm test -- --pass-with-no-tests",
        "npm test -- --version",
        "npm test -- -h",
        "npm test -- list",
        "pnpm test --passWithNoTests",
        "npx --no-install vitest list",
        "npx --no-install vitest run --passWithNoTests=true",
        "npx --no-install jest --listTests",
        "pnpm exec jest --version",
        "npm test || true",
        "npm test | tee test.log",
        "npm test &",
        "npm run build",
        "npm vitest run",
        "echo npm test",
        "npm run lint -- npm test",
        "npx --no-install eslint vitest",
        "cd ../api && npm test",
        "uv run pytest",
    ):
        assert _node_problems(weak) == wrong, weak
    for key in ("if: false", "continue-on-error: true", "shell: bash {0}", "working-directory: ."):
        assert _node_problems("npm test", key=f"        {key}\n") == wrong, key
    never = ("if false; then", "npm test\n          fi")
    for first, then in (("exit 0", "npm test"), ("npm test && echo passed", "echo done"), ("cd ..", "npm test"), never):
        assert _node_problems(f"|\n          {first}\n          {then}") == wrong, first


def test_every_members_tests_at_once_only_while_one_has_some():
    wrong = ["test-services-web doesn't run npm test, pnpm test, vitest or jest in services/web"]
    for command in ("npm run test --workspaces --if-present", "npm test -ws", "pnpm -r run --if-present test"):
        assert _node_problems(command, members=True) == [], command
        assert _node_problems(command) == wrong, command
    assert _node_problems("npm test --if-present", members=True) == wrong


def test_each_other_member_with_a_test_needs_its_own_step(tmp_path: Path):
    def write(name: str, text: str) -> None:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")

    write(".swerepo.toml", '[projects]\nlisted = ["services/web"]\n')
    write("package.json", '{"workspaces": ["services/*", "packages/*"]}')
    for folder in ("services/web", "packages/a", "packages/b", "packages/c"):
        script = "" if folder.endswith("c") else '"scripts": {"test": "vitest run"}'
        write(f"{folder}/package.json", "{" + script + "}")
        write(f"{folder}/src/index.ts", "export const one = 1\n")
    web = ("test-services-web", "node", [("services/web", False)])
    root = ("test", "node", [("packages/a", False), ("packages/b", False)])
    assert _expected(tmp_path) == [root, web]
    assert _problems(NODE, [root, web]) == []
    one = NODE.replace("npx --no-install vitest run\n", "echo skipped\n")
    assert _problems(one, [root]) == ["test doesn't run npm test, pnpm test, vitest or jest in packages/b"]
    write(".swerepo.toml", '[projects]\nlisted = ["services/web"]\nnot_covered = ["packages/a", "packages/b"]\n')
    assert _expected(tmp_path) == [("test", "node", [("packages/c", False)]), web]  # it fails until it has one
    write(".swerepo.toml", "")
    assert _expected(tmp_path) == [("test", "node", [(".", True)])]
