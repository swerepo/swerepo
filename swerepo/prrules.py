"""Pull-request rules for `swerepo check --base REF` (SWEREPO-SPEC §6.5, §15; ADR-20261120-5e21).

The diff is the working tree (plus untracked files) against the merge base of REF and HEAD. The ADR
index rule needs no diff: the `docs` component checks it on every run.
"""

from __future__ import annotations

import functools
import re
import shutil
import tempfile
import tomllib
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from swerepo import deploy, node, standard
from swerepo.boundaries import Repository
from swerepo.check import MISSING, NOT_CHOSEN, OK, UNKNOWN, Finding, UsageError
from swerepo.detect import cargo_member_folders
from swerepo.fingerprint import fingerprint
from swerepo.state import DEFAULT_EXEMPT_AUTHORS, FILE_NAME, Chart, State, StateError

if TYPE_CHECKING:
    from swerepo.check import Context

LOCKFILES = frozenset({
    "uv.lock", "poetry.lock", "Pipfile.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "Cargo.lock", "go.sum", "Gemfile.lock",
})  # fmt: skip
_TRAILER = re.compile(r"^\s*progress:\s*none\s*$", re.IGNORECASE | re.MULTILINE)

# What fixes a pull-request rule: the person's step, never `init` (ADR-20261125-5f22 point 5, review P8-A09)
PROGRESS = "add a progress entry, or the commit trailer Progress: none"
_CHANGELOG_TRAILER = re.compile(r"^\s*changelog:\s*none\s*$", re.IGNORECASE | re.MULTILINE)
_RELEASE_HEADING = re.compile(r"^## \[(?!unreleased\])([^\]]+)\]", re.IGNORECASE | re.MULTILINE)
CHANGELOG_FIX = ('add a changelog fragment (swerepo changelog new "Line" --type <type>), or the commit trailer '
                 "Changelog: none")  # fmt: skip
ADR = "record an ADR (swerepo adr new)"


def _worktree_diff(ctx: Context, merge_base: str) -> str | None:
    """`git diff --name-status` of the working tree against the merge base, run on a copy of the index;
    None when git or the copy fails (never an empty diff that would read as "no changes").

    `git diff` refreshes the index it reads and writes it back when file times are out of date, even
    with `--no-optional-locks`; on a copy, `.git/index` stays as it was (check changes nothing).
    """
    found = (ctx.git("rev-parse", "--git-path", "index") or "").strip()
    real = ctx.root / found if found else None
    with tempfile.TemporaryDirectory(prefix="swerepo-") as scratch:
        copy = Path(scratch) / "index"
        if real is not None and real.exists():
            try:
                shutil.copyfile(real, copy)
            except OSError:
                return None  # an empty index would show every tracked file as deleted
        return ctx.git("diff", "--name-status", "--no-renames", "-z", merge_base, index=copy)


def _changes(ctx: Context, merge_base: str) -> list[tuple[str, str]] | None:
    """(status letter, path) for every change against the merge base; untracked files count as added,
    except a file the merge base has (untracked with `git rm --cached`): changed if its text differs."""
    diff = _worktree_diff(ctx, merge_base)
    untracked = ctx.git("ls-files", "--others", "--exclude-standard", "-z")
    if diff is None or untracked is None:
        return None
    parts = [p for p in diff.split("\0") if p]
    changes = {path: status[0] for status, path in zip(parts[0::2], parts[1::2], strict=False)}
    for path in (p for p in untracked.split("\0") if p):
        if changes.get(path) != "D":
            changes[path] = "A"
        elif ctx.git_bytes("show", f"{merge_base}:{path}") == ctx.read_bytes(path):  # bytes: may be binary
            del changes[path]  # same text, just no longer tracked
        else:
            changes[path] = "M"
    return [(status, path) for path, status in changes.items()]


_NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")


def _poetry_runtime(data: dict) -> tuple[set[str], list[str]] | None:
    """A Poetry project's runtime dependencies (review P11-D12): the keys of `[tool.poetry.dependencies]` but
    `python` and the optional ones; groups and `dev-dependencies` never ship. None when there's no such table."""
    tool = data.get("tool")
    poetry = tool.get("poetry") if isinstance(tool, dict) else None
    deps = poetry.get("dependencies") if isinstance(poetry, dict) else None
    if not isinstance(deps, dict):
        return None
    names, bad = set(), []
    for number, (name, value) in enumerate(deps.items(), start=1):
        if not _NAME.fullmatch(name):  # by position, never the text
            bad.append(f"key {number} of [tool.poetry.dependencies] isn't a valid name")
        elif name.lower() != "python" and not (isinstance(value, dict) and value.get("optional") is True):
            names.add(canonicalize_name(name))
    return names, bad


_BARE_REFERENCE = re.compile(r"^(?:[a-z][a-z0-9+.-]*://|(?:git|hg|svn|bzr)\+|file:)", re.IGNORECASE)


def _requirement_lines(text: str) -> list[tuple[int, str]]:
    """A requirements file's logical lines, each with the number of the physical line it starts on: a line ending in
    `\\` goes on with the next (`pip-compile --generate-hashes`), as pip reads it (review P11-F02)."""
    lines: list[tuple[int, str]] = []
    start, parts = 0, []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not parts:
            start = number
        if raw.endswith("\\"):
            parts.append(raw[:-1])
            continue
        lines.append((start, " ".join([*parts, raw])))
        parts = []
    if parts:
        lines.append((start, " ".join(parts)))
    return lines


def _requirements(text: str | None, name: str = "requirements.txt") -> tuple[set[str], list[str]]:
    """PEP 503-normalised names in a pip project's runtime requirements file (review P11-D12, P11-F02): options
    (`-r`, `-e`, `--hash`), local paths and bare URLs left out, a named direct reference (`pkg @ https://…`) read by
    its name; a line that can't be read is named by its number only."""
    if text is None:
        return set(), []
    names, bad = set(), []
    for number, raw in _requirement_lines(text):
        line = re.split(r"(?:^|\s)#", raw, maxsplit=1)[0].strip()
        line = re.split(r"\s+--?[A-Za-z]", f" {line}", maxsplit=1)[0].strip() if not line.startswith("-") else ""
        if not line or line.startswith((".", "/", "~")) or _BARE_REFERENCE.match(line):
            continue  # an option, a local path, or a URL with no name before it
        try:
            names.add(canonicalize_name(Requirement(line).name))
        except InvalidRequirement:
            bad.append(f"line {number} of {name} isn't a valid requirement")
    return names, bad


def _dependencies(text: str | None) -> tuple[set[str], list[str]]:
    """PEP 503-normalised names in [project].dependencies (or a Poetry project's runtime ones), and what can't be read
    (never the values)."""
    if text is None:
        return set(), []
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return set(), ["pyproject.toml isn't valid TOML"]
    project = data.get("project", {})
    if not isinstance(project, dict):
        return set(), ["[project] isn't a table"]
    if "dependencies" not in project and (poetry := _poetry_runtime(data)) is not None:
        return poetry
    deps = project.get("dependencies", [])
    if not isinstance(deps, list):
        return set(), ["[project].dependencies isn't a list"]
    names, bad = set(), []
    for number, entry in enumerate(deps, start=1):
        try:
            names.add(canonicalize_name(Requirement(str(entry)).name))
        except InvalidRequirement:
            # by position, never the text: an invalid entry may be a local path or a URL with an address
            bad.append(f"entry {number} of [project].dependencies isn't a valid requirement")
    return names, bad


# --- Go and Rust (ADR-20261208-4d3b, change D; review P12-D05, P12-D25) ------------------------------------------

_GO_VERBS = frozenset({"module", "go", "toolchain", "require", "replace", "exclude", "retract", "tool", "godebug",
                       "ignore"})  # fmt: skip
_GO_INDIRECT = re.compile(r"^\s*indirect\b")


def _go_requires(text: str | None) -> tuple[set[str], list[str]]:
    """The module paths go.mod requires directly: single-line and parenthesised `require`, quoted paths unquoted,
    `// indirect` left out (what Go resolves, not what the team chose); `tool` and the other directives ignored. A
    line it can't read is named by its number only, never its text (`inv_ab57c6ff`)."""
    if text is None:
        return set(), []
    names: set[str] = set()
    bad: list[str] = []
    block = ""
    for number, raw in enumerate(text.splitlines(), start=1):
        code, _, comment = raw.partition("//")
        code = code.strip()
        if not code:
            continue
        if block:
            if code == ")":
                block = ""
            elif block == "require":
                _go_require(code, comment, number, names, bad)
            continue
        verb, rest = (code.split(None, 1) + [""])[:2]  # a tab separates as a space does (review P12-F04)
        rest = rest.strip()
        if verb not in _GO_VERBS:
            bad.append(f"line {number} of go.mod isn't a directive SWERepo reads")
        elif re.fullmatch(r"\(\s*\)", rest):  # an empty block: `require ()`
            continue
        elif rest == "(":
            block = verb
        elif verb == "require":
            _go_require(rest, comment, number, names, bad)
    return names, bad


def _go_require(entry: str, comment: str, number: int, names: set[str], bad: list[str]) -> None:
    parts = entry.split()
    if len(parts) != 2:
        bad.append(f"line {number} of go.mod isn't a module path and a version")
    elif not _GO_INDIRECT.match(comment):
        names.add(parts[0].strip('"`'))


def _crate(key: str, value: object, shared: dict | None) -> str | None:
    """A dependency's crates.io name, or None for an internal one: `package = …` names the real crate, a `path`
    entry with no `git` or `registry` is the repository's own (a `version` beside it is for publishing; review
    P12-F04), and `{ workspace = true }` is what the
    workspace's `[workspace.dependencies]` says (review P12-D25 point 2)."""
    if isinstance(value, dict) and value.get("workspace") is True:
        value = shared.get(key, value) if shared else value
    if isinstance(value, dict):
        if "path" in value and not any(k in value for k in ("git", "registry")):
            return None
        name = value.get("package", key)
    else:
        name = key
    return str(name).lower().replace("_", "-")


def _cargo_dependencies(manifest: dict, shared: dict | None) -> set[str]:
    """The external crates a manifest's runtime and build sections name, `[target.'…']` ones included; never
    `[dev-dependencies]` (spec §6.5)."""
    sections = [manifest.get("dependencies"), manifest.get("build-dependencies")]
    target = manifest.get("target")
    for table in target.values() if isinstance(target, dict) else []:
        if isinstance(table, dict):
            sections += [table.get("dependencies"), table.get("build-dependencies")]
    names = {_crate(str(key), value, shared) for section in sections if isinstance(section, dict)
             for key, value in section.items()}  # fmt: skip
    return {name for name in names if name}


def _toml(text: str | None) -> dict | None:
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder not in ("", ".") else name


def _cargo_crates(files: list[str]) -> list[str]:
    return [name.rpartition("/")[0] for name in files if name.endswith("/Cargo.toml")]


def _cargo_members_at(table: dict, folder: str, files: list[str], read=lambda path: None) -> list[str]:
    """A workspace's member folders at one revision: the folders in that revision's file list with a Cargo.toml that
    its `members` take and its `exclude` doesn't, as Cargo matches them (review P12-F04), and the path dependencies
    Cargo counts as members too, read there through `read` (Copilot on PR #51); never the workspace's own folder."""
    where = "" if folder in ("", ".") else folder
    return sorted(cargo_member_folders(read, where, table, _cargo_crates(files)) - {where})


def _cargo_workspace_at(read, folder: str, files: list[str]) -> str | None:
    """The folder of the Cargo workspace that has the crate in `folder` as a member at one revision ("" for the
    root), as `detect.cargo_workspace` finds it on disk: the nearest folder above with `[workspace]`, when the crate
    is one of its members there, a path dependency Cargo counts included (review P12-F10, Copilot on PR #51)."""
    if folder in ("", ".") or "workspace" in (_toml(read(_join(folder, "Cargo.toml"))) or {}):
        return None
    path = PurePosixPath(folder)
    for parent in path.parents:
        where = "" if str(parent) == "." else parent.as_posix()
        table = (_toml(read(_join(where, "Cargo.toml"))) or {}).get("workspace")
        if not isinstance(table, dict):
            continue
        return where if folder in cargo_member_folders(read, where, table, _cargo_crates(files)) else None
    return None


def _cargo_names(
    ctx: Context, read, folder: str, listed: list[str], files: list[str] | None = None
) -> tuple[set[str], list[str]]:
    """The external crates the Rust project in `folder` ("" for the root) depends on at one revision (`read` gives a
    file's text there): a workspace member's own, with its inherited entries resolved; a crate's or workspace's own
    and `[workspace.dependencies]`, with every member that isn't listed (a listed one has a rule of its own; review
    P12-D25 point 1), read from that revision's manifest and file list (`files`). What can't be read is named by
    its file only."""
    path = _join(folder, "Cargo.toml")
    manifest = _toml(read(path))
    if manifest is None:
        return set(), [f"{path} isn't valid TOML"]
    files = list(ctx.detection.files) if files is None else files
    workspace = _cargo_workspace_at(read, folder, files)  # at this revision, never the working tree's (review P12-F10)
    if workspace is not None:
        shared = _toml(read(_join(workspace, "Cargo.toml"))) or {}
        table = shared.get("workspace", {}).get("dependencies") if isinstance(shared.get("workspace"), dict) else None
        return _cargo_dependencies(manifest, table if isinstance(table, dict) else None), []
    own = manifest.get("workspace")
    table = own.get("dependencies") if isinstance(own, dict) else None
    table = table if isinstance(table, dict) else None
    names = _cargo_dependencies(manifest, table) | _cargo_dependencies({"dependencies": table or {}}, None)
    bad: list[str] = []
    if isinstance(own, dict):
        for member in _cargo_members_at(own, folder, files, read):
            # a crate is its nearest workspace's only, never an outer one's whose globs span a nested one (P12-F13)
            if member in listed or _cargo_workspace_at(read, member, files) != (folder if folder != "." else ""):
                continue
            found = _toml(read(_join(member, "Cargo.toml")))
            if found is None:
                bad.append(f"{member}/Cargo.toml isn't valid TOML")
            else:
                names |= _cargo_dependencies(found, table)
    return names, bad


def _state_at(ctx: Context, merge_base: str) -> State | None:
    """SWERepo's record as it was at the merge base; None when there was none, or it can't be read."""
    try:
        return State.parse(ctx.git("show", f"{merge_base}:{FILE_NAME}") or "")
    except StateError:
        return None


class _AtBase(Repository):
    """The repository as it was at the merge base: its files and what they held, never the working tree's."""

    def __init__(self, root: Path, projects: list[str], files: list[str], before) -> None:
        super().__init__(root, projects, files)
        self.before, self.held = before, frozenset(files)

    def text(self, path: str) -> str:
        return self.before(path) or ""

    def holds(self, path: str) -> bool:
        return path in self.held


class _Base:
    """The merge base as the new-dependency rule reads it, and which dependencies are the repository's own shared
    packages, there and now."""

    def __init__(self, ctx: Context, merge_base: str) -> None:
        self.read = functools.cache(lambda path: ctx.git("show", f"{merge_base}:{path}"))  # each project asks again
        listing = ctx.git("ls-tree", "-r", "-z", "--name-only", merge_base) or ""
        self.files = [name for name in listing.split("\0") if name]  # as git writes names, never quoted (PR #51)
        state = _state_at(ctx, merge_base)
        listed = ctx.state.projects_listed if ctx.state else []
        self.listed = listed
        self.shared = ctx.state.projects_shared if ctx.state else []
        # shared now or then: a package can be retired, or recorded, in the change that replaces it (review P13-F07)
        self.ever = list(dict.fromkeys([*self.shared, *(state.projects_shared if state else [])]))
        projects = [".", *dict.fromkeys([*listed, *(state.projects_listed if state else [])])]
        self.then = _AtBase(ctx.root, projects, self.files, self.read)
        self.still = Repository(ctx.root, projects, list(ctx.detection.files))
        self.now = Repository(ctx.root, [".", *listed], list(ctx.detection.files))

    @functools.cached_property
    def runtimes(self) -> dict[str, node.Runtime]:
        """What each Node project shipped with there, "." for the root's: its manifests, with their workspaces', put in
        a folder outside the repository and read as today's are."""
        names = [name for name in self.files if name.rpartition("/")[2] in node.READ_FOR_RUNTIME]
        names = [name for name in names if "node_modules" not in name.split("/")]
        with tempfile.TemporaryDirectory(prefix="swerepo-") as scratch:
            root = Path(scratch)
            for name in names:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                held = name.rpartition("/")[2] in (
                    node.MANIFEST,
                    node.PNPM_WORKSPACE,
                    node.NPMRC,
                )  # of a lock, only that it's there
                (root / name).write_text((self.read(name) or "") if held else "", encoding="utf-8")
            return {folder: node.runtime(root, folder, names, self.listed) for folder in [".", *self.listed]}

    def outside(self, project: str, path: str, old: set[str], new: set[str]) -> tuple[set[str], set[str]]:
        """`old` and `new`, what `path` depends on then and now, without the shared packages. One that came from a
        shared folder and now comes from elsewhere is new; one that still comes from there isn't, shared or not."""
        both = old & new
        if self.ever and both:
            moved = _from_shared(self.then, project, path, self.ever, both)
            old = old - (moved - _from_shared(self.still, project, path, self.ever, moved))
        return old, new - _from_shared(self.now, project, path, self.shared, new)


def _from_shared(repo: Repository, project: str, path: str, shared: list[str], candidates: set[str]) -> set[str]:
    """The dependencies `path`, a manifest of `project`'s, names that are the repository's own shared packages (review
    P13-F, spec §6.5): a Go module by its path; a Python one only where every source it has there leads into the shared
    folder, as one with the same name from an index is somebody else's. Its own name isn't asked for: a `setup.py`
    has it in code (review P13-F08)."""
    if not shared or not candidates:
        return set()
    if path.endswith("go.mod"):
        return {name for name in candidates if repo.modules().get(name) in shared}
    sources: dict[str, list[bool]] = {}
    for name, other, where in repo.python_declared(project or ".", repo.package_names()):
        if where == path:
            sources.setdefault(name, []).append(other in shared)
    return {name for name in candidates if all(sources.get(name) or [False])}


def _new_dependencies(
    ctx: Context, base: _Base, project: str, adr: bool, ok, missing, scoped: bool = False
) -> list[Finding]:
    """New runtime dependencies of the project in `project` ("" for the root), each needing an ADR (spec §6.5): in
    its pyproject.toml and pip's requirements.txt, its go.mod's direct requires, and its Cargo.toml's runtime and build
    dependencies, a workspace's unlisted members included (ADR-20261208-4d3b, change D), and its package.json's but
    `devDependencies`, the same way (ADR-20261226-1e88, change E); never the repository's own
    shared packages (ADR-20261223-8c26)."""
    c = "pr"
    item = f"pr.dependencies.{project}" if project else "pr.dependencies"
    listed = ctx.state.projects_listed if ctx.state else []
    found: list[Finding] = []
    added: set[str] = set()
    path = ""
    readers = [
        ("pyproject.toml", _dependencies), ("requirements.txt", _requirements), ("go.mod", _go_requires),
    ]  # fmt: skip
    for name, reader in readers:  # pip's runtime file (P11-D12)
        where = _join(project, name)
        old, _ = reader(base.read(where))
        new, bad = reader(ctx.read(where))
        found += [Finding(c, item, UNKNOWN, f"can't read dependencies: {e}", where) for e in bad]
        old, new = base.outside(project, where, old, new)
        if new - old and not path:
            path = where
        added |= new - old
    if ctx.exists(_join(project, "Cargo.toml")):
        old, _ = _cargo_names(ctx, base.read, project, listed, base.files)
        new, bad = _cargo_names(ctx, ctx.read, project, listed)
        found += [Finding(c, item, UNKNOWN, f"can't read dependencies: {e}", _join(project, "Cargo.toml"))
                  for e in bad]  # fmt: skip
        if new - old and not path:
            path = _join(project, "Cargo.toml")
        added |= new - old
    if ctx.exists(where := _join(project, node.MANIFEST)):
        now = node.runtime(ctx.root, project or ".", ctx.detection.files, listed)
        found += [Finding(c, item, UNKNOWN, f"can't read dependencies: {e}", where) for e in now.bad]
        if new := set(now.outside - base.runtimes.get(project or ".", node.Runtime()).outside):
            path = path or where
            added |= new
    if added:
        names = ", ".join(sorted(added))
        where = f" in {project}" if project else ""
        if adr:
            found.append(ok(item, f"new dependency {names}{where} with an ADR", path))
        else:
            fix = f"record an ADR (swerepo adr new, or swerepo adr new --scope {project})" if scoped else ADR
            found.append(missing(item, f"new dependency {names}{where} needs an ADR", path, fix))
    return found


def _changelog(ctx: Context, merge_base: str, changes, messages: str, skip_progress: bool, ok, missing) -> Finding:
    """With fragments on, a pull request adds one to `changelog.d/`. None is needed where progress is skipped, with
    the trailer `Changelog: none`, or in the release pull request (it adds a `## [<version>]` section)."""
    from swerepo.changelog import CHANGELOG, FOLDER, fragment_type

    added = [p for s, p in changes if s == "A" and p.startswith(f"{FOLDER}/") and fragment_type(p[len(FOLDER) + 1 :])]
    if added:
        return ok("pr.changelog", f"changelog fragment added ({added[0]})", added[0])
    if skip_progress or _TRAILER.search(messages) or _CHANGELOG_TRAILER.search(messages):
        return ok("pr.changelog", "no changelog fragment needed (progress skipped, or Changelog: none)")
    before = _release_versions(ctx.git("show", f"{merge_base}:{CHANGELOG}") or "")
    if _release_versions(ctx.read(CHANGELOG) or "") - before:
        return ok("pr.changelog", "a release: CHANGELOG.md gains a version's section", CHANGELOG)
    return missing("pr.changelog", f"no changelog fragment added in {FOLDER}/", FOLDER, CHANGELOG_FIX)


def _release_versions(text: str) -> set[str]:
    """The versions CHANGELOG.md has sections for: a bracketed heading counts only when `packaging` reads it as a
    version, so `## [Notes]` never passes for a release (Copilot on PR #46)."""
    found = set()
    for name in _RELEASE_HEADING.findall(text):
        try:
            Version(name)
        except InvalidVersion:
            continue
        found.add(name)
    return found


def _pull_request_head(ctx: Context, base: str) -> str:
    """The pull request's own tip. In CI the checkout is GitHub's merge of the pull request into its base (first
    parent the base, second the pull request): that merge is GitHub's, not a commit on the pull request."""
    parents = (ctx.git("rev-list", "--parents", "-n", "1", "HEAD") or "").split()
    base_commit = (ctx.git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") or "").strip()
    return parents[2] if len(parents) == 3 and base_commit and parents[1] == base_commit else "HEAD"


def _only_commits_by(ctx: Context, merge_base: str, base: str, author: str) -> bool:
    """Whether every commit on the pull request, merges included, was authored by `author`, as git records a bot's
    name (`dependabot[bot]`): a person's merge on the bot's branch counts, and can carry changes of its own
    (Copilot on PR #16). Read-only; a git error counts as no, so the rules apply (review DB-F02)."""
    names = ctx.git("log", "--format=%an", f"{merge_base}..{_pull_request_head(ctx, base)}")
    return names is not None and all(name == author for name in names.splitlines() if name)


def _renamed_from(ctx: Context, merge_base: str, listing: list[str], path: str, retired: list[Chart]) -> list[Chart]:
    """The retired charts that `path`, new since the merge base, may be under another name: a file they kept state in is
    at the same place in `path`, whole or in part (`_alike`; with none in the chart, its values files say so). None
    when they kept no state, so the new chart's counts."""
    if f"{path}/Chart.yaml" in listing:
        return []
    found = []
    for chart in retired:
        kept = {name: text for name in deploy.chart_texts(listing, chart.path, chart.values)
                if deploy.needs_adr([text := ctx.git("show", f"{merge_base}:{name}") or ""])}  # fmt: skip
        inside = {name: text for name, text in kept.items() if name.startswith(f"{chart.path}/")}
        if any(_alike(text, ctx.read(path + name.removeprefix(chart.path)) or "") for name, text in inside.items()) or (
            kept and not inside and all(_alike(text, ctx.read(name) or "") for name, text in kept.items())
        ):
            found.append(chart)
    return found


def _alike(before: str, now: str) -> bool:
    """Whether half the shorter one's lines are the other's too: a file split over charts is a part of what it was."""
    then, lines = before.splitlines(), now.splitlines()
    same = sum(block.size for block in SequenceMatcher(None, then, lines, autojunk=False).get_matching_blocks())
    return same > 0 and same >= min(len(then), len(lines)) / 2


def _unaccounted(needs: dict[str, int], sources: dict[str, list[str]], held: dict[str, int]) -> set[str]:
    """The charts for which what their sources held is not enough, given out as well as it can be: a chart takes from
    another of its sources when that leaves one for a chart with no other (Copilot on PR #67)."""
    given: dict[str, list[str]] = {}

    def take(chart: str, tried: set[str]) -> bool:
        for source in sources.get(chart, []):
            if source in tried:
                continue
            tried.add(source)
            takers = given.setdefault(source, [])
            if len(takers) < held.get(source, 0):
                takers.append(chart)
                return True
            for number, other in enumerate(takers):
                if take(other, tried):
                    takers[number] = chart
                    return True
        return False

    return {chart for chart, count in needs.items() for _ in range(count) if not take(chart, set())}


def _charts(ctx: Context, merge_base: str, changes, adr: bool, adr_in, ok, missing) -> list[Finding]:
    """A chart that starts to keep state, or opts out of a check, needs an ADR (ADR-20261223-8c26, change D.8): each
    recorded chart now against what was recorded at the merge base, its values files included, so registering one that
    was there already counts (Copilot on PR #64). The root's ADR folder satisfies any; a service's own only a chart
    that service alone uses. A change of what kube-linter requires, other than SWERepo's own, too."""
    state = ctx.state
    if state is None:
        return []
    found = []
    services = state.service_adr_dirs()
    users: dict[str, list[str]] = {}
    for project, chart in state.charts.items():
        users.setdefault(chart.path, []).append(project)
    recorded = _state_at(ctx, merge_base) if users else None
    earlier = recorded.charts if recorded else {}
    listing = (ctx.git("ls-tree", "-r", "-z", "--name-only", merge_base) or "").split("\0") if users else []
    there = set(ctx.detection.files)
    # the charts of projects no longer there, gone with them: a renamed service's is one (review P13-R02)
    retired = [chart for project, chart in earlier.items() if project not in state.charts and chart.path not in users
               and f"{chart.path}/Chart.yaml" not in there]  # fmt: skip
    # each chart as it was then: this one as recorded, by whichever project; else, moved, its projects' own, unless that
    # one is still deployed; else, renamed with its project, those it may have been; else, just adopted, as now
    before = {
        path: [chart for chart in earlier.values() if chart.path == path]
        or [earlier[p] for p in projects if p in earlier and earlier[p].path not in users]
        or _renamed_from(ctx, merge_base, listing, path, retired)
        or [state.charts[project] for project in projects]
        for path, projects in users.items()
    }
    needs: dict[str, dict[str, int]] = {}  # what each chart keeps that no values file elsewhere accounts for
    held: dict[str, dict[str, int]] = {}  # what each chart then, in its folder, accounts for: as much, once (P13-R06)
    for path, projects in users.items():
        old = before[path]
        values = {name for project in projects for name in state.charts[project].values}
        old_values = {name for chart in old for name in chart.values}
        folders = tuple({f"{chart.path}/" for chart in old})
        same = values == old_values and all(chart.path == path for chart in old)
        if same and not any(p.startswith((f"{path}/", *folders)) or p in values for _, p in changes):
            continue
        then = {name for chart in old for name in deploy.chart_texts(listing, chart.path, chart.values)}
        texts = {name: ctx.git("show", f"{merge_base}:{name}") or "" for name in sorted(then)}
        for folder in folders:
            held[folder] = deploy.needs_adr([text for name, text in texts.items() if name.startswith(folder)])
        # a values file elsewhere is still there for each chart that uses it (review P13-R07)
        elsewhere = [deploy.needs_adr([text]) for name, text in texts.items() if not name.startswith(folders)]
        now = [ctx.read(name) or "" for name in deploy.chart_texts(ctx.detection.files, path, values)]
        needs[path] = {what: max(0, count - sum(found.get(what, 0) for found in elsewhere))
                       for what, count in deploy.needs_adr(now).items()}  # fmt: skip
    sources = {path: list(dict.fromkeys(f"{chart.path}/" for chart in before[path])) for path in needs}
    short = {what: _unaccounted({path: counts.get(what, 0) for path, counts in needs.items()}, sources,
                                {folder: counts.get(what, 0) for folder, counts in held.items()})
             for what in dict.fromkeys(what for counts in needs.values() for what in counts)}  # fmt: skip
    for path, counts in needs.items():
        projects, new = users[path], [what for what in counts if path in short[what]]
        if not new:
            continue
        project = projects[0]
        item = "pr.deploy" if project == "." else f"pr.deploy.{project}"
        scoped = len(projects) == 1 and project in services
        message = f"{path} now has {', '.join(new)}"
        if adr or (scoped and adr_in(services[project])):
            found.append(ok(item, f"{message}, with an ADR", path))
        else:
            fix = f"record an ADR (swerepo adr new, or swerepo adr new --scope {project})" if scoped else ADR
            found.append(missing(item, f"{message}: it needs an ADR", path, fix))
    record = state.files().get(deploy.KUBE_LINTER)
    changed = {p: status for status, p in changes}.get(deploy.KUBE_LINTER)
    # a file kept from before SWERepo has no record, and counts once it changes; one just added has nothing to compare
    if changed and (record is not None or ("deploy" in state.components and changed != "A")):
        text = ctx.read(deploy.KUBE_LINTER)
        if text is None or record is None or fingerprint(text) != record.written:  # SWERepo's own change isn't one
            item, message = "pr.deploy.checks", f"what every chart must have changed ({deploy.KUBE_LINTER})"
            found.append(ok(item, f"{message}, with an ADR", deploy.KUBE_LINTER) if adr else
                         missing(item, f"{message}: it needs an ADR", deploy.KUBE_LINTER, ADR))  # fmt: skip
    return found


def pr_findings(
    ctx: Context, *, base: str, author: str | None, skip_progress: bool, skip_label: str | None = None
) -> list[Finding]:
    """The pull-request rules. `skip_label`: the pull request carries `[pr] skip_progress_label`, so progress is
    skipped as with `--skip progress`, and said so (review P11-D04)."""
    skip_progress = skip_progress or skip_label is not None
    c = "pr"
    if not ctx.detection.git.is_work_tree:
        raise UsageError("--base needs a git repository")
    if not ctx.detection.git.is_toplevel:
        raise UsageError("--base compares the whole repository: run it at the repository's top level")
    merge_base = (ctx.git("merge-base", base, "HEAD") or "").strip()
    if not merge_base:
        raise UsageError(f"--base {base}: git can't find a merge base with HEAD (fetch it, or check the name)")
    state = ctx.state
    enforce = state.pr_enforce if state else True
    exempt = state.exempt_authors if state else list(DEFAULT_EXEMPT_AUTHORS)
    # an exempt bot, alone on its branch: someone else's commit on it means the rules apply (review DB-F02)
    if author and author in exempt and _only_commits_by(ctx, merge_base, base, author):
        return [Finding(c, "pr.skipped", NOT_CHOSEN, f"pull-request rules skipped: {author} is an exempt author")]
    changes = _changes(ctx, merge_base)
    if changes is None:
        return [Finding(c, "pr.changes", UNKNOWN, f"git couldn't list the changes against {base}")]
    if not changes:
        return [Finding(c, "pr.changes", OK, f"no changes against {base}")]
    if all(PurePosixPath(path).name in LOCKFILES for _, path in changes):
        return [Finding(c, "pr.skipped", NOT_CHOSEN, "pull-request rules skipped: only lockfiles changed")]

    def ok(item: str, message: str, path: str | None = None) -> Finding:
        return Finding(c, item, OK, message, path)

    def missing(item: str, message: str, path: str | None, fix: str) -> Finding:
        return Finding(c, item, MISSING, message, path, blocking=enforce, fix=fix)  # never init's (review P8-A09)

    found: list[Finding] = []
    progress_dir = str(ctx.adopted.get("progress_dir") or standard.PROGRESS_DIR).rstrip("/")
    # with service docs on, an entry in the own progress folder of a listed project the change touches counts too
    # (ADR-20261207-b1dd); an entry is a Markdown file right in the folder, as `swerepo progress` reads them (P10-T10)
    services = ctx.state.service_adr_dirs() if ctx.state else {}
    own = {project: standard.service_progress(ctx.root, project, adr)[1] for project, adr in services.items()}
    # touched: changed outside its progress folder, or every change is inside it (a backfilled entry: P10-T13)
    touched = [project for project, entries in own.items()
               if any(p.startswith(f"{project}/") and not p.startswith(f"{entries}/") for _, p in changes)
               or all(p.startswith(f"{project}/") for _, p in changes)]  # fmt: skip
    folders = [progress_dir, *(own[project] for project in touched)]
    added_progress = [p for s, p in changes
                      if s == "A" and p.endswith(".md") and PurePosixPath(p).parent.as_posix() in folders]  # fmt: skip
    messages = ctx.git("log", "--format=%B", f"{merge_base}..HEAD") or ""
    if added_progress:
        found.append(ok("pr.progress", f"progress entry added ({added_progress[0]})", added_progress[0]))
    elif skip_progress or _TRAILER.search(messages):
        why = "--skip progress" if skip_progress else "Progress: none"
        if skip_label is not None:
            why = f"progress skipped by the label {skip_label}"
        found.append(ok("pr.progress", f"no progress entry needed ({why})"))
    else:
        where = " or ".join(f"{folder}/" for folder in folders)
        found.append(missing("pr.progress", f"no progress entry added in {where}", progress_dir, PROGRESS))

    if state is not None and state.changelog_fragments:  # ADR-20261207-7a95, change E; review P11-D06
        found.append(_changelog(ctx, merge_base, changes, messages, skip_progress, ok, missing))

    def adr_in(folder: str) -> bool:
        folder = folder.rstrip("/")
        return any(
            s in ("A", "M")
            and PurePosixPath(p).parent.as_posix() == folder
            and p.endswith(".md")
            and PurePosixPath(p).name.lower() not in standard.NOT_ADRS
            for s, p in changes
        )

    adr_changed = adr_in(str(ctx.adopted.get("adr_dir") or standard.ADR_DIR))

    at_base = _Base(ctx, merge_base)
    found.extend(_new_dependencies(ctx, at_base, "", adr_changed, ok, missing))
    # each listed project's own pyproject.toml, on its own: the root's ADR folder satisfies any project; a project's
    # own folder only that project, and only while service docs are on (review P10-D03 point 4)
    services = state.service_adr_dirs() if state else {}
    for project in state.projects_listed if state else []:
        own = project in services and adr_in(services[project])
        found.extend(_new_dependencies(ctx, at_base, project, adr_changed or own, ok, missing, project in services))

    found.extend(_charts(ctx, merge_base, changes, adr_changed, adr_in, ok, missing))

    recorded = state.files() if state else {}
    workflows = []
    for status, path in changes:
        if not path.startswith(".github/workflows/"):
            continue
        record = recorded.get(path)
        if status in ("A", "M") and record is not None and fingerprint(ctx.read(path) or "") == record.written:
            continue  # SWERepo's own change (swerepo init or update)
        workflows.append(path)
    if workflows:
        names = ", ".join(workflows)
        if adr_changed:
            found.append(ok("pr.workflows", f"workflow change ({names}) with an ADR"))
        else:
            found.append(missing("pr.workflows", f"workflow change ({names}) needs an ADR", workflows[0], ADR))
    return found
