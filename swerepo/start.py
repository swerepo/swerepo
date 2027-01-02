"""Starting projects (ADR-20261208-4d3b, change F): `swerepo init --start <stack>` at the root, or
`--start <folder>=<stack>` in a folder, before SWERepo's plan is made against the projects that then exist.

Planning (`plan_starts`) only reads. Starting (`run`) stages each starter whole in a temporary folder outside the
repository and moves its files in only once every step passed and none of them exists there (review P12-D17.1): a
failure leaves nothing in the folder. Inside a Cargo, uv or npm workspace or a `go.work` that existed before the run,
SWERepo itself inserts the one `members` item (or `workspaces` item, or `use` line), every other byte kept, and updates
an existing lock without upgrading anything (P12-D17.2, P12-D22). No tool writes a TypeScript project that passes its
own checks, so SWERepo writes that one's files itself (ADR-20261226-1e88, change G).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from swerepo import ci, github, node, privacy
from swerepo.blocks import inside
from swerepo.detect import detect
from swerepo.globs import Glob

STACKS = ("python", "go", "rust", "typescript")
CHOICES = "python, go, rust or typescript"  # as help and messages list them
NAMES = {"python": "Python", "go": "Go", "rust": "Rust", "typescript": "TypeScript"}
# what each starter runs; "pnpm" is TypeScript's inside a pnpm workspace, where npm isn't needed (change G.5)
TOOLS = {"python": "uv", "go": "go", "rust": "cargo", "typescript": "npm", "pnpm": "pnpm"}
INSTALL = {
    "python": "https://docs.astral.sh/uv/getting-started/installation/",
    "go": "https://go.dev/doc/install",
    "rust": "https://rustup.rs",
    "typescript": "https://nodejs.org/en/download",
    "pnpm": "https://pnpm.io/installation",
}
NODE_PACKAGES = ("typescript", "vitest", "@biomejs/biome", "@types/node")
_SAFE_NAME = re.compile(r"[^a-z0-9._~-]+")
_ELEMENT = r"[A-Za-z0-9_~-](?:[A-Za-z0-9._~-]*[A-Za-z0-9_~-])?"
_MODULE = re.compile(rf"^{_ELEMENT}(?:/{_ELEMENT})*$")
TIMEOUT = 600  # seconds for one starter command: `uv add` reaches the network
_GIVEN: ContextVar[tuple[Path, ...]] = ContextVar("_GIVEN", default=())  # the repository's path as given, while running


class StartError(Exception):
    """A start that can't be planned or run; the message names what to do."""


@dataclass(frozen=True)
class Start:
    folder: str  # "." for the root
    stack: str

    @property
    def spec(self) -> str:
        return self.stack if self.folder == "." else f"{self.folder}={self.stack}"

    @property
    def flag(self) -> str:
        return f"--start {self.spec}"


@dataclass(frozen=True)
class Join:
    """A workspace that existed before the run and takes the started project as a member."""

    kind: str  # "cargo", "uv", "go.work", "npm" or "pnpm"
    folder: str  # the workspace's folder, relative to the repository ("." for the root)
    file: str  # the manifest SWERepo edits, relative to the repository
    member: str  # the entry, relative to the workspace's folder
    covered: bool  # its members already take the folder: nothing to insert
    lock: str | None  # the lock file updated afterwards, when it exists


@dataclass(frozen=True)
class Around:
    """What a TypeScript start finds around it, so neither project's checks fall over the other's."""

    nested: bool = False  # biome settings above that read this folder: its own have to say they aren't the root's
    biome: tuple[str, ...] = ()  # folders below with biome settings of their own, which biome refuses to meet
    tests: tuple[str, ...] = ()  # Node projects below, whose tests need their own dependencies


@dataclass
class Step:
    start: Start
    name: str  # the package, crate or module's last part
    exists: bool  # a project of this stack is there already: listed as it is, nothing to start
    commands: list[str] = field(default_factory=list)  # what runs, as shown in the plan
    module: str | None = None  # Go's module path
    join: Join | None = None
    tool_missing: bool = False
    around: Around = Around()

    @property
    def tool(self) -> str:
        """The starter's tool, as `TOOLS` and `INSTALL` name it."""
        return "pnpm" if self.join is not None and self.join.kind == "pnpm" else self.start.stack

    @property
    def line(self) -> str:
        where = "the root" if self.start.folder == "." else self.start.folder
        stack = NAMES[self.start.stack]
        if self.exists:
            return f"{where}: a {stack} project is there already: listed as it is"
        missing = f" ({TOOLS[self.tool]} isn't installed: {INSTALL[self.tool]})" if self.tool_missing else ""
        return f"start {where} ({stack}): {'; '.join(self.commands)}{missing}"


def starter_tool(stack: str) -> str | None:
    """The starter's tool on the PATH (`uv`, `go`, `cargo`, `npm` or `pnpm`), or None: the one place tests stub (review
    P12-D21)."""
    return shutil.which(TOOLS[stack])


def tool_for(root: Path, folder: str, stack: str) -> str:
    """What starting `stack` in `folder` runs, as `TOOLS` names it: pnpm inside a pnpm workspace (change G.5)."""
    try:
        join = _node_join(root, Start(folder, stack)) if stack == "typescript" and folder != "." else None
    except StartError:  # said when the start is planned
        join = None
    return "pnpm" if join is not None and join.kind == "pnpm" else stack


def parse(specs: list[str]) -> list[Start]:
    """`--start` values: `<stack>` for the root (at most one), `<folder>=<stack>`, or `none` alone (nothing)."""
    if not specs:
        return []
    if "none" in specs:
        if len(specs) > 1:
            raise StartError("--start none starts nothing: give it on its own")
        return []
    starts: list[Start] = []
    for spec in specs:
        folder, _, stack = spec.rpartition("=") if "=" in spec else (".", "", spec)
        stack = stack.strip().lower()
        if stack not in STACKS:
            raise StartError(f"--start {spec}: the stack is one of {', '.join(STACKS)} (or none on its own)")
        starts.append(Start(_folder(folder.strip(), spec), stack))
    if len([s for s in starts if s.folder == "."]) > 1:
        raise StartError("--start names the root's stack once (--start <folder>=<stack> for a folder)")
    folders = [s.folder for s in starts]
    if len(set(folders)) != len(folders):
        raise StartError("--start names each folder once")
    return starts


def _folder(folder: str, spec: str) -> str:
    if folder == ".":
        return "."
    path = PurePosixPath(folder.replace("\\", "/"))
    if not folder or path.is_absolute() or ".." in path.parts or str(path) in ("", "."):
        raise StartError(f"--start {spec}: the folder is relative, inside the repository and not . (the root is "
                         "--start <stack>)")  # fmt: skip
    if any(part.startswith(".") for part in path.parts):
        raise StartError(f"--start {spec}: a folder starting with . is hidden: name another one")
    if not ci.valid_folder(path.as_posix()):  # its jobs name it unquoted (review P12-F02)
        raise StartError(f"--start {spec}: name the folder with letters, digits, '.', '_', '-' and '/', starting "
                         "with a letter or a digit")  # fmt: skip
    return path.as_posix()


def safe_name(text: str) -> str:
    """`text` made safe for a package name and `go mod init`: lower case; letters, digits, `.`, `-`, `_`, `~`."""
    name = _SAFE_NAME.sub("-", text.lower()).strip(".-_~")
    return name or "app"


def _package_name(root: Path, start: Start, taken: Iterable[str] = ()) -> str:
    """The last folder's name made safe; the whole folder's when `taken` has it (npm refuses a workspace with two
    packages of one name), and no start when it has both."""
    taken, tried = set(taken), []
    last = root.name if start.folder == "." else PurePosixPath(start.folder).name
    for text in (last, start.folder.replace("/", "-")):
        name = safe_name(text).replace(".", "-").replace("~", "-")
        # a crate's or package's name starts with a letter, and a package can't install one of its own name
        name = f"app-{name}" if name[0].isdigit() or name in NODE_PACKAGES else name
        if name not in taken:
            return name
        tried.append(name)
    both = " and one named ".join(dict.fromkeys(tried))
    raise StartError(f"{start.flag}: its workspace already has a package named {both}, and npm takes each name once: "
                     "start it in another folder")  # fmt: skip


def _module_name(name: str) -> str:
    """The Python package's import name, as `uv init` makes it."""
    return re.sub(r"[^a-z0-9_]", "_", name)


def valid_module(path: str) -> bool:
    """A Go module path `go mod init` takes: elements of letters, digits, `.`, `-`, `_`, `~`, not starting or ending
    with a dot, joined by single slashes."""
    return bool(_MODULE.match(path))


def module_prefix(root: Path, go_module: str | None) -> str:
    """The module path of the root, or the prefix of Go folders started (`<prefix>/<folder>`): `--go-module`, else
    `github.com/<owner>/<repo>` from `origin`, else the repository folder's name made safe (review P12-D20)."""
    if go_module:
        return go_module.rstrip("/")
    slug = github.repository(root)
    return f"github.com/{slug}" if slug else safe_name(root.resolve().name)


def default_module_prefix(root: Path) -> str:
    """The answer a terminal offers for `--go-module` without `origin`: an existing Go project's module path, when
    it ends with the project's folder (its prefix), else the repository folder's name made safe."""
    for go_mod in sorted(root.rglob("go.mod")):
        folder = go_mod.parent.relative_to(root).as_posix()
        if folder == "." or any(part.startswith(".") for part in PurePosixPath(folder).parts):
            continue
        match = re.search(r"^module\s+(\S+)", go_mod.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        if match and match[1].endswith("/" + folder):
            return match[1][: -len(folder) - 1]
    return safe_name(root.resolve().name)


def _conflicts(stack: str, module: str) -> list[str]:
    """What the starter creates, so one already there refuses the start (point 11)."""
    if stack == "python":
        return ["pyproject.toml", "uv.lock", "src", f"tests/test_{module}.py"]
    if stack == "go":
        return ["go.mod", "go.sum", "main.go", "main_test.go"]
    if stack == "typescript":
        return [node.MANIFEST, *node.LOCKS, node.PNPM_WORKSPACE, "tsconfig.json", *node.CONFIGS["biome"], "src",
                "tests/greeting.test.ts"]  # fmt: skip
    return ["Cargo.toml", "Cargo.lock", "src"]


def plan_starts(root: Path, starts: list[Start], go_module: str | None = None) -> list[Step]:
    """Each start checked against what's there; reads only. A project of the named stack is listed as it is; one of
    another stack, a file the starter would create, or a link refuses the start (point 11)."""
    root = root.resolve()
    if go_module is not None and not valid_module(go_module.rstrip("/")):
        raise StartError(f"--go-module {go_module}: not a module path go mod init takes")
    steps: list[Step] = []
    # read only where a package.json is, or will be: no other start's plan depends on the listing
    files = detect(root).files if _reads_node(root, starts) else ()
    for start in starts:
        base = root / start.folder
        if not inside(root, base) or any(p.is_symlink() for p in (base, *base.parents) if root in p.parents):
            raise StartError(f"{start.flag}: the folder leads out of the repository or through a link")
        if base.exists() and not base.is_dir():
            raise StartError(f"{start.flag}: a file is there, not a folder")
        found = ci.stack_of(root, start.folder) if base.is_dir() else None
        if start.folder == "." and found == "python" and ci.install_command(root)[0] is None:
            found = None  # a pyproject.toml without a project, such as a uv workspace's root
        if found == "node":
            if start.folder == "." and node.only_tools(root, files):
                found = None  # a package.json for the repository's tools alone isn't a project (change A.3)
            elif node.language(root, start.folder) == NAMES["typescript"]:
                found = "typescript"
        name = _package_name(root, start)
        if found == start.stack:
            steps.append(Step(start, name, exists=True))
            continue
        where = "the root" if start.folder == "." else start.folder
        if found is not None:
            holds = NAMES.get(found) or ci.stack_name(root, start.folder, found)
            raise StartError(f"{start.flag}: {where} holds a {holds} project, not {NAMES[start.stack]}")
        module = _module_name(name)
        for item in _conflicts(start.stack, module):
            if (base / item).exists() or (base / item).is_symlink():
                shown = item if start.folder == "." else f"{start.folder}/{item}"
                raise StartError(f"{start.flag}: {shown} is there already, and the starter would create it")
        step = Step(start, name, exists=False)
        step.join = _join(root, start)
        step.tool_missing = starter_tool(step.tool) is None
        if start.stack == "typescript":
            step.around = _around(root, start, starts, files)
            if step.join is not None:
                step.name = _package_name(root, start, _names_in(root, step.join.folder, files, steps))
        if start.stack == "go":
            prefix = module_prefix(root, go_module)
            step.module = prefix if start.folder == "." else f"{prefix}/{start.folder}"
            if not valid_module(step.module):
                raise StartError(f"the Go module path {step.module} isn't one go mod init takes: give --go-module")
        step.commands = _commands(step, module)
        steps.append(step)
    return steps


def check_jobs(folders: list[str], *, root_has_jobs: bool) -> None:
    """The listed folders' job names, once the starters have run, checked before any of them runs: none may be one
    of swerepo-ci.yml's own jobs, nor another folder's, macOS jobs included when the root has none of its own (as
    `init._check_job_names` checks them once they exist; review P12-F02, P12-F09)."""
    taken: dict[str, str | None] = dict.fromkeys(ci.FIXED_JOBS)
    for folder in folders:
        job = re.sub(r"[^a-z0-9-]+", "-", folder.lower()).strip("-")
        mine = [f"lint-{job}", f"test-{job}", *([] if root_has_jobs else [f"test-macos-{job}"])]
        for name in mine:
            if name not in taken:
                continue
            other = taken[name]
            if other is None:
                raise StartError(f"{folder} would give a job the name {name}, which swerepo-ci.yml already uses: "
                                 "name the folder another way")  # fmt: skip
            raise StartError(f"{other} and {folder} would both have a job named {name}: name one of them another way")
        taken.update(dict.fromkeys(mine, folder))


def _reads_node(root: Path, starts: list[Start]) -> bool:
    return any(s.stack == "typescript" or (root / s.folder / node.MANIFEST).is_file() for s in starts)


def _names_in(root: Path, workspace: str, files: Iterable[str], steps: list[Step]) -> set[str]:
    """The packages' names in a workspace: its members' on disk, and those started before in this run."""
    names = {node.manifest(root, m).get("name") for m in [workspace, *node.workspace_members(root, workspace, files)]}
    started = {s.name for s in steps if not s.exists and s.join is not None and s.join.folder == workspace}
    return {name for name in names if isinstance(name, str)} | started


def _around(root: Path, start: Start, starts: list[Start], files: Iterable[str]) -> Around:
    """The biome settings and Node projects above and below a TypeScript start, those of the same run included."""
    files = list(files)
    here = PurePosixPath(start.folder)
    others = [s.folder for s in starts if s.stack == "typescript" and s != start and not
              (root / s.folder / node.MANIFEST).is_file()]  # fmt: skip
    above = {parent.as_posix() for parent in here.parents} if start.folder != "." else set()
    names = node.CONFIGS["biome"]
    there = any((root / place / name).is_file() for place in above for name in names)
    nested = bool(above & {*others}) or (there and not node.biome_apart(root, start.folder))

    def below(folders: Iterable[str]) -> tuple[str, ...]:
        """Relative to the start's folder, none inside another; one whose name can't go in a pattern is left."""
        kept: list[str] = []
        for folder in sorted({f for f in folders if here in PurePosixPath(f).parents and ci.valid_folder(f)}):
            if not any(folder.startswith(f"{one}/") for one in kept):
                kept.append(folder)
        return tuple(PurePosixPath(folder).relative_to(here).as_posix() for folder in kept)

    def is_root(path: str) -> bool:
        data = node.read_jsonc((root / path).read_text(encoding="utf-8-sig", errors="replace"))
        return not (isinstance(data, dict) and data.get("root") is False)

    configs = [f for f in files if PurePosixPath(f).name in names and (root / f).is_file()]
    projects = [PurePosixPath(f).parent.as_posix() for f in files if PurePosixPath(f).name == node.MANIFEST]
    return Around(nested, below(PurePosixPath(f).parent.as_posix() for f in configs if is_root(f)),
                  below([*projects, *others]))  # fmt: skip


def _commands(step: Step, module: str) -> list[str]:
    stack, name, join = step.start.stack, step.name, step.join
    if stack == "python":
        add = "uv add --frozen --dev pytest ruff" if join else "uv add --no-sync --dev pytest ruff"
        runs = [f"uv init --package --name {name} --no-readme --vcs none --no-workspace", add,
                f"tests/test_{module}.py"]  # fmt: skip
        if join is None:
            runs.append("uv sync --locked")
        elif join.lock:
            runs.append(f"uv lock in {join.folder}")
    elif stack == "go":
        runs = [f"go mod init {step.module}", "main.go and main_test.go"]
        if join is not None and join.kind == "go.work":
            runs.insert(1, f"go mod edit -go=<{join.file}'s go version>")
    elif stack == "typescript":
        runs = ["package.json, tsconfig.json, biome.json, src and tests", " ".join(_node_add(step))]
        if join is None:
            runs.append("npm ci")
        elif join.lock:
            runs.append(f"{' '.join(_node_lock(join))} in {join.folder}")
    else:
        runs = [f"cargo init --vcs none --name {name}", "a test in src/main.rs"]
        if join is None:
            runs.append("cargo generate-lockfile")
        elif join.lock:
            runs.append(f"cargo update --workspace --offline in {join.folder}")
    if join and not join.covered:
        what = {"go.work": f"use ./{join.member} added to", "npm": f"{join.member} added to the workspaces in"}.get(
            join.kind, f"{join.member} added to the members in"
        )
        runs.append(f"{what} {join.file}")
    return runs


def _node_add(step: Step) -> list[str]:
    """What records the starter's tools and their versions, with nothing installed (change G.3)."""
    if step.tool == "pnpm":
        return ["pnpm", "add", "--save-dev", "--lockfile-only", *NODE_PACKAGES]
    return ["npm", "install", "--package-lock-only", "--save-dev", *NODE_PACKAGES]


def _node_lock(join: Join) -> list[str]:
    """What brings the workspace's lock file along, or CI's install fails; versions it has stay (change G.6)."""
    return ["pnpm", "install", "--lockfile-only"] if join.kind == "pnpm" else ["npm", "install", "--package-lock-only"]


def _toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _globs(table: dict[str, Any], key: str) -> list[str]:
    values = table.get(key, [])
    return [g for g in values if isinstance(g, str) and g and not g.startswith("/")] if isinstance(values, list) else []


def _join(root: Path, start: Start) -> Join | None:
    """The workspace above the folder, up to the repository's root, that would take it as a member (P12-D22.2)."""
    if start.folder == ".":
        return None
    if start.stack == "typescript":
        return _node_join(root, start)
    base = root / start.folder
    for parent in base.parents:
        if parent != root and root not in parent.parents:
            break
        rel = parent.relative_to(root).as_posix() or "."
        member = base.relative_to(parent).as_posix()
        if start.stack == "go":
            if (parent / "go.work").is_file():
                text = (parent / "go.work").read_text(encoding="utf-8", errors="replace")
                covered = any(use.removeprefix("./").rstrip("/") == member for use in _go_work_uses(text))
                return Join("go.work", rel, _rel(rel, "go.work"), member, covered, None)
            continue
        if start.stack == "rust":
            table = _toml(parent / "Cargo.toml").get("workspace")
            manifest, lock, kind = "Cargo.toml", "Cargo.lock", "cargo"
        else:
            tool = _toml(parent / "pyproject.toml").get("tool")
            uv = tool.get("uv") if isinstance(tool, dict) else None
            table = uv.get("workspace") if isinstance(uv, dict) else None
            manifest, lock, kind = "pyproject.toml", "uv.lock", "uv"
        if not isinstance(table, dict):
            continue
        excluded = any(member == e or member.startswith(e + "/") or Glob(e).matches(member)
                       for e in _globs(table, "exclude"))  # fmt: skip
        if excluded:
            return None  # left out of the workspace on purpose: a project of its own
        covered = any(Glob(g).matches(member) for g in _globs(table, "members"))
        return Join(kind, rel, _rel(rel, manifest), member, covered,
                    _rel(rel, lock) if (parent / lock).is_file() else None)  # fmt: skip
    return None


def _node_join(root: Path, start: Start) -> Join | None:
    """The npm or pnpm workspace above the folder (change G.6); one SWERepo can't add to refuses the start here, before
    anything runs."""
    found = node.workspace_above(root, start.folder)
    if found is None:
        return None
    workspace, takes = found
    where = "the root" if workspace == "." else f"{workspace}/"
    locks = [_rel(workspace, name) for name in node.LOCKS if (root / workspace / name).is_file()]
    kind, problem = node.manager(root, workspace, locks)
    if kind is None:
        raise StartError(f"{start.flag}: the folder is inside the workspace at {where}: {problem}")
    file = _rel(workspace, node.PNPM_WORKSPACE if kind == "pnpm" else node.MANIFEST)
    member = start.folder if workspace == "." else start.folder[len(workspace) + 1 :]
    if takes is None:
        raise StartError(f"{start.flag}: SWERepo can't read which packages {file} names, so it can't tell whether "
                         f"{member} would be one of them")  # fmt: skip
    if not takes and kind == "pnpm":  # YAML, which SWERepo never edits
        raise StartError(f"{start.flag}: {file} doesn't name {member}: add this line under its packages, then run the "
                         f'same command again:   - "{member}"')  # fmt: skip
    return Join(kind, workspace, file, member, takes, locks[0] if locks else None)


def _rel(folder: str, name: str) -> str:
    return name if folder == "." else f"{folder}/{name}"


def _go_work_uses(text: str) -> list[str]:
    uses, block = [], False
    for line in text.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if block:
            if stripped == ")":
                block = False
            elif stripped:
                uses.append(stripped)
        elif stripped == "use (":
            block = True
        elif stripped.startswith("use "):
            uses.append(stripped[4:].strip())
    return uses


# --- the one edit SWERepo makes to a workspace that existed before the run (P12-D17.2, P12-D22.3) -----------------


def insert_member(text: str, kind: str, member: str) -> str | None:
    """`text` with `member` added to the workspace's members, every other byte kept; None when the file's shape isn't
    one SWERepo edits that way (the start is then refused, with nothing written)."""
    if kind == "go.work":
        return _insert_use(text, member)
    if kind == "npm":
        return _insert_workspace(text, member)
    header = "[workspace]" if kind == "cargo" else "[tool.uv.workspace]"
    lines = text.splitlines(keepends=True)
    heads = [i for i, line in enumerate(lines) if line.split("#", 1)[0].strip() == header]
    if len(heads) != 1:
        return None
    first = heads[0] + 1
    end = next((i for i in range(first, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    item = f'"{member}"'
    newline = "\r\n" if lines[heads[0]].endswith("\r\n") else "\n"
    key = next((i for i in range(first, end) if re.match(r"\s*members\s*=", lines[i])), None)
    if key is None:
        lines.insert(first, f"members = [{item}]{newline}")
    elif "]" in lines[key].split("#", 1)[0]:  # one line: `members = ["a", "b"]`
        head, _, tail = lines[key].rpartition("]")
        before = head.rstrip()
        sep = "" if before.endswith("[") else (" " if before.endswith(",") else ", ")
        lines[key] = f"{before}{sep}{item}]{tail}"
    else:  # several lines: the item goes before the closing bracket
        close = next((i for i in range(key + 1, end) if lines[i].split("#", 1)[0].strip().startswith("]")), None)
        if close is None:
            return None
        last = next((i for i in range(close - 1, key, -1) if lines[i].split("#", 1)[0].strip()), None)
        indent = "    "
        if last is not None:
            body = lines[last].split("#", 1)[0].rstrip()
            if not body.endswith(","):
                lines[last] = lines[last][: len(body)] + "," + lines[last][len(body) :]
            indent = re.match(r"\s*", lines[last])[0]  # type: ignore[index]
        lines.insert(close, f"{indent}{item},{newline}")
    edited = "".join(lines)
    return edited if _only_member_added(text, edited, kind, member) else None


def _members(text: str, kind: str) -> tuple[dict[str, Any], list[Any]] | None:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    if kind == "cargo":
        table = data.get("workspace")
    else:
        tool = data.get("tool")
        uv = tool.get("uv") if isinstance(tool, dict) else None
        table = uv.get("workspace") if isinstance(uv, dict) else None
    if not isinstance(table, dict):
        return None
    members = table.pop("members", [])
    return data, members if isinstance(members, list) else [members]


def _only_member_added(before: str, after: str, kind: str, member: str) -> bool:
    """`tomllib` reads the same data before and after, apart from the one new item (as `ci.exclude_seamspec` checks)."""
    old, new = _members(before, kind), _members(after, kind)
    return old is not None and new is not None and old[0] == new[0] and new[1] == [*old[1], member]


_JSON_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[{}\[\]:,]|[^\s{}\[\]:,"]+')


def _insert_workspace(text: str, member: str) -> str | None:
    """`package.json`'s `workspaces`, a list or `{"packages": [...]}`, with one more item after the last, laid out as
    that one is."""
    tokens = list(_JSON_TOKEN.finditer(text))
    around: list[str | None] = []  # the key each open object or list is the value of
    key: str | None = None
    for i, token in enumerate(tokens):
        mark = token[0]
        if mark == "[" and [*around[1:], key] in (["workspaces"], ["workspaces", "packages"]):
            close = next((j for j in range(i + 1, len(tokens)) if tokens[j][0] == "]"), None)
            if close is None or close == i + 1:
                return None
            last = tokens[close - 1]
            gap = text[tokens[close - 2].end() : last.start()]
            if close == i + 2 and not gap:
                gap = " "  # `["a"]`: nothing to copy the space from
            edited = f"{text[: last.end()]},{gap}{json.dumps(member)}{text[last.end() :]}"
            return edited if _only_workspace_added(text, edited, member) else None
        if mark in ("{", "["):
            around.append(key)
            key = None
        elif mark in ("}", "]"):
            around = around[:-1]
            key = None
        elif mark == ",":
            key = None
        elif mark.startswith('"') and i + 1 < len(tokens) and tokens[i + 1][0] == ":":
            key = json.loads(mark, strict=False)
    return None


def _only_workspace_added(before: str, after: str, member: str) -> bool:
    """The same data before and after, apart from the one new item, as `_only_member_added` checks TOML's."""

    def split(text: str) -> tuple[Any, Any]:
        data = json.loads(text.removeprefix("\ufeff"))
        found = data.pop("workspaces")
        items = found.pop("packages") if isinstance(found, dict) else found
        return (data, found if isinstance(found, dict) else None), items

    try:
        (old, items), (new, more) = split(before), split(after)
    except (ValueError, KeyError, AttributeError):
        return False
    return old == new and more == [*items, member]


def _insert_use(text: str, member: str) -> str | None:
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    entry = f"./{member}"
    block = next((i for i, line in enumerate(lines) if line.split("//", 1)[0].strip() == "use ("), None)
    if block is not None:
        close = next((i for i in range(block + 1, len(lines)) if lines[i].split("//", 1)[0].strip() == ")"), None)
        if close is None:
            return None
        lines.insert(close, f"\t{entry}{newline}")
    else:
        single = [i for i, line in enumerate(lines) if line.split("//", 1)[0].strip().startswith("use ")]
        at = single[-1] + 1 if single else len(lines)
        if lines and at == len(lines) and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        lines.insert(at, f"use {entry}{newline}")
    edited = "".join(lines)
    return edited if _go_work_uses(edited) == [*_go_work_uses(text), entry] else None


# --- running a start ----------------------------------------------------------------------------------------------

PYTHON_TEST = """from {module} import main


def test_main_prints_a_greeting(capsys):
    main()
    assert capsys.readouterr().out
"""
GO_MAIN = """package main

import "fmt"

func greeting() string {{
\treturn "Hello from {name}!"
}}

func main() {{
\tfmt.Println(greeting())
}}
"""
GO_TEST = """package main

import "testing"

func TestGreeting(t *testing.T) {
\tif greeting() == "" {
\t\tt.Fatal("the greeting is empty")
\t}
}
"""
RUST_MAIN = """fn greeting() -> &'static str {{
    "Hello from {name}!"
}}

fn main() {{
    println!("{{}}", greeting());
}}

#[cfg(test)]
mod tests {{
    #[test]
    fn greets() {{
        assert!(!super::greeting().is_empty());
    }}
}}
"""
NODE_SCRIPTS = {"start": "node src/index.ts", "lint": "biome lint", "format:check": "biome format", "typecheck": "tsc"}
TSCONFIG = """{
  "compilerOptions": {
    "target": "esnext",
    "module": "nodenext",
    "types": ["node"],
    "strict": true,
    "noEmit": true,
    "erasableSyntaxOnly": true,
    "verbatimModuleSyntax": true,
    "allowImportingTsExtensions": true
  },
  "include": ["src", "tests"],
  "exclude": ["tests/seamspec"]
}
"""
TS_GREETING = """export function greeting(name: string): string {
  return `Hello from ${name}!`;
}
"""
TS_MAIN = """import {{ greeting }} from "./greeting.ts";

console.log(greeting("{name}"));
"""
TS_TEST = """import {{ expect, test }} from "vitest";
import {{ greeting }} from "../src/greeting.ts";

test("greets by name", () => {{
  expect(greeting("{name}")).toBe("Hello from {name}!");
}});
"""


def node_files(step: Step) -> dict[str, str]:
    """A TypeScript project Node runs as it is, with no build (ADR-20261226-1e88, change G.2). SeamSpec's rules in
    tests/seamspec/ are left out of its own checks: they are locked by their hash, and SeamSpec runs them. That is
    said on vitest's command line, since in vitest's settings it would hide them from SeamSpec too."""
    out = " ".join(f'--exclude "{folder}/**"' for folder in ("tests/seamspec", *step.around.tests))
    package = {
        "name": step.name, "version": "0.1.0", "private": True, "type": "module",
        "engines": {"node": ">=22.18"},  # the first Node that runs TypeScript without a flag
        "scripts": {"start": NODE_SCRIPTS["start"], "test": f"vitest run {out}", **NODE_SCRIPTS},
    }  # fmt: skip
    return {
        node.MANIFEST: json.dumps(package, indent=2) + "\n", "tsconfig.json": TSCONFIG,
        "biome.json": _biome_settings(step.around), "src/greeting.ts": TS_GREETING,
        "src/index.ts": TS_MAIN.format(name=step.name), "tests/greeting.test.ts": TS_TEST.format(name=step.name),
    }  # fmt: skip


def _biome_settings(around: Around) -> str:
    """Laid out as biome itself would, since it checks this file too. Below other biome settings it says it isn't the
    root's, or the project above can't lint; without any above, or where those leave its folder out, it can't say so,
    or biome checks nothing in it (tried with biome 2.6.12)."""
    entries = ["**", *node.BIOME_SKIPS, node.BIOME_CODE_ONLY, *(f"!!{folder}" for folder in around.biome)]
    settings = {**({"root": False} if around.nested else {}), "files": {"includes": entries},
                "formatter": {"indentStyle": "space"}}  # fmt: skip
    return json.dumps(settings, indent=2) + "\n"  # a list this long goes one item to a line, as json writes it


@dataclass
class Started:
    step: Step
    files: list[str]  # what was moved in, relative to the repository
    note: str | None = None  # a lock or sync left to do, with the command


def _run(args: list[str], cwd: Path, what: str, root: Path | None = None) -> None:
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise StartError(f"{what} failed ({type(error).__name__})") from error
    if done.returncode != 0:
        said = _error_line(done.stderr.strip() or done.stdout.strip())
        raise StartError(f"{what} failed (exit status {done.returncode}): {_scrub(said, cwd, root)[:200]}")


def _error_line(text: str) -> str:
    """The line that says what went wrong: the last one, but npm ends with where its log is, after its error, a stack
    and advice, so there the first that isn't a code."""
    lines = text.splitlines()
    npm = [line.removeprefix("npm error").strip() for line in lines if line.startswith("npm error")]
    told = [line for line in npm if line and not re.match(r"(?:code|errno|syscall|path|type|method|attempts)\s", line)]
    return told[0] if told else (lines[-1] if lines else "")


def _scrub(text: str, *places: Path | None) -> str:
    """A tool's line with no machine path in it: the repository, the folder it ran in, the temporary folder and any
    home folder each replaced by a placeholder (spec §10; review P12-F03)."""
    found: dict[str, str] = {}
    for place, mark in ((p, "<folder>") for p in (*places, *_GIVEN.get()) if p is not None):
        for form in {str(place), str(place.resolve())}:
            found[form] = mark
    temporary = Path(tempfile.gettempdir())
    for form in {str(temporary), str(temporary.resolve())}:
        found[form] = "<temporary folder>"
    home = Path.home()
    for form in {str(home), str(home.resolve())}:
        found[form] = "~"
    for form in sorted(found, key=len, reverse=True):  # the longest first: a folder inside another
        if len(form) > 1:
            text = text.replace(form, found[form])
    return privacy.HOME.sub("<home>", text)


def _python_version(root: Path) -> str | None:
    pinned = root / ".python-version"
    if not pinned.is_file():
        return None
    first = pinned.read_text(encoding="utf-8", errors="replace").strip().splitlines()[:1]
    return first[0].strip() if first and re.fullmatch(r"[\w.+-]+", first[0].strip()) else None


_GO_LINE = re.compile(r"^go[ \t]+([0-9][0-9A-Za-z.]*)[ \t]*(?://.*)?$", re.MULTILINE)


def _version_key(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def _go_version(go_mod: Path) -> tuple[int, ...]:
    """The `go` line of a go.mod as numbers, () when it has none."""
    try:
        found = _GO_LINE.search(go_mod.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ()
    return _version_key(found.group(1)) if found else ()


def _go_work_version(root: Path, join: Join | None) -> str | None:
    """The `go` version of the go.work a Go start joins, or None (not joining one, or it names none)."""
    if join is None or join.kind != "go.work":
        return None
    try:
        text = (root / join.file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = _GO_LINE.search(text)
    return found.group(1) if found else None


def _stage(root: Path, step: Step, staging: Path) -> None:
    """Every step of the starter, in `staging` (outside the repository)."""
    stack, name, module = step.start.stack, step.name, _module_name(step.name)
    if stack == "python":
        version = _python_version(root)  # the repository's own pin, kept as the one pin (review P12-D17)
        pin = ["--python", version, "--no-pin-python"] if version else []
        _run(["uv", "init", "--package", "--name", name, "--no-readme", "--vcs", "none", "--no-workspace", *pin,
              str(staging)], staging, "uv init", root)  # fmt: skip
        mode = "--frozen" if step.join else "--no-sync"
        _run(["uv", "add", "--directory", str(staging), mode, "--dev", "pytest", "ruff"], staging, "uv add", root)
        (staging / "tests").mkdir(exist_ok=True)
        (staging / "tests" / f"test_{module}.py").write_text(PYTHON_TEST.format(module=module), encoding="utf-8")
        if step.join:  # the workspace's own lock and Python pin apply
            for own in ("uv.lock", ".python-version"):
                (staging / own).unlink(missing_ok=True)
    elif stack == "go":
        _run(["go", "mod", "init", str(step.module)], staging, "go mod init", root)
        version = _go_work_version(root, step.join)
        if version and _go_version(staging / "go.mod") > _version_key(version):  # lowered, never raised (P12-F06)
            _run(["go", "mod", "edit", f"-go={version}"], staging, "go mod edit", root)
        (staging / "main.go").write_text(GO_MAIN.format(name=name), encoding="utf-8")
        (staging / "main_test.go").write_text(GO_TEST, encoding="utf-8")
    elif stack == "typescript":
        for rel, text in node_files(step).items():
            (staging / rel).parent.mkdir(parents=True, exist_ok=True)
            (staging / rel).write_text(text, encoding="utf-8")
        add = _node_add(step)
        _run(add, staging, " ".join(add[:2]), root)
        shutil.rmtree(staging / "node_modules", ignore_errors=True)  # none with these flags; never moved in
        if step.join:  # the workspace's own lock and settings apply
            for own in (*node.LOCKS, node.PNPM_WORKSPACE):
                (staging / own).unlink(missing_ok=True)
    else:
        _run(["cargo", "init", "--vcs", "none", "--name", name, str(staging)], staging, "cargo init", root)
        (staging / "src" / "main.rs").write_text(RUST_MAIN.format(name=name), encoding="utf-8")
        if not step.join:
            _run(["cargo", "generate-lockfile"], staging, "cargo generate-lockfile", root)


def _staged_files(staging: Path) -> list[str]:
    return sorted(p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file() and not p.is_symlink())


def run(root: Path, step: Step) -> Started:
    """Start one project: staged whole outside the repository, then moved in (P12-D17.1). A failure before the move
    leaves nothing in the folder; after it, only the lock or the sync is left, named in the note. The repository's
    path as given, before its links are resolved, is kept out of a tool's error too (review P12-F11)."""
    token = _GIVEN.set((root.absolute(),))
    try:
        return _start(root.resolve(), step)
    finally:
        _GIVEN.reset(token)


def _start(root: Path, step: Step) -> Started:
    if step.exists:
        return Started(step, [])
    if starter_tool(step.tool) is None:
        raise StartError(f"{TOOLS[step.tool]} isn't installed, so {step.start.flag} can't run: {INSTALL[step.tool]}")
    base = root / step.start.folder
    edited, original = None, b""
    if step.join and not step.join.covered:  # computed and checked before anything moves (P12-D22.3)
        original = (root / step.join.file).read_bytes()  # bytes: its own line endings are kept
        try:
            edited = insert_member(original.decode("utf-8"), step.join.kind, step.join.member)
        except UnicodeDecodeError:  # written back, its other bytes would change
            edited = None
        if edited is None:
            raise StartError(f"{step.join.file}: SWERepo can't add {step.join.member} to its members by itself; add "
                             "it, then run the same command again")  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="swerepo-start-") as scratch:
        staging = Path(scratch).resolve() / step.name
        staging.mkdir()
        if inside(root, staging):
            raise StartError("the temporary folder is inside the repository: set TMPDIR to a folder outside it")
        _stage(root, step, staging)
        files = _staged_files(staging)
        there = [f for f in files if (base / f).exists() or (base / f).is_symlink()]
        if there:
            shown = there[0] if step.start.folder == "." else f"{step.start.folder}/{there[0]}"
            raise StartError(f"{shown} appeared while starting: nothing moved in; run the same command again")
        if edited is not None and step.join is not None and (root / step.join.file).read_bytes() != original:
            raise StartError(f"{step.join.file} changed while starting: nothing moved in; run the same command again")
        for name in files:
            target = base / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / name, target)
    moved = [name if step.start.folder == "." else f"{step.start.folder}/{name}" for name in files]
    if edited is not None and step.join is not None:
        (root / step.join.file).write_text(edited, encoding="utf-8", newline="")
    notes = [note for note in (_settle(root, step), _runs_its_tests(root, step)) if note]
    return Started(step, moved, "; ".join(notes) or None)


def _runs_its_tests(root: Path, step: Step) -> str | None:
    """A Node project above, not a workspace with this one, whose vitest would run this project's tests too: without
    its dependencies there, they fail as soon as it has one."""
    if step.start.stack != "typescript" or step.join is not None or step.start.folder == ".":
        return None
    here = PurePosixPath(step.start.folder)
    for parent in here.parents:
        script = node.test_command(root, parent.as_posix())
        inner = here.relative_to(parent).as_posix()
        if re.search(r"\bvitest\b", script) and not re.search(rf"{re.escape(inner)}/|\s--dir\b", script):
            whose = "the root's" if parent.as_posix() == "." else f"{parent.as_posix()}'s"
            return (f'{whose} own tests would run {here}\'s too: add --exclude "{inner}/**" to the test script in its '
                    "package.json")  # fmt: skip
    return None


def _settle(root: Path, step: Step) -> str | None:
    """The lock and the environment after the move; a failure (offline, say) is a note with the command to finish."""
    join, folder = step.join, step.start.folder
    if step.start.stack == "python" and join is None:
        command, args, cwd = f"uv sync --locked in {folder}", ["uv", "sync", "--locked"], root / folder
    elif join is not None and join.lock and join.kind == "uv":
        command, args, cwd = f"uv lock in {join.folder}", ["uv", "lock"], root / join.folder
    elif join is not None and join.lock and join.kind == "cargo":
        command = f"cargo update --workspace --offline in {join.folder}"
        args, cwd = ["cargo", "update", "--workspace", "--offline"], root / join.folder
    elif step.start.stack == "typescript" and join is None:
        command, args, cwd = f"npm ci in {folder}", ["npm", "ci"], root / folder
    elif join is not None and join.lock and join.kind in ("npm", "pnpm"):
        args, cwd = _node_lock(join), root / join.folder
        command = f"{' '.join(args)} in {join.folder}"
    else:
        return None
    if args == ["uv", "lock"]:  # the cache first: pytest and ruff are there from staging (review P12-F, answer 4)
        try:
            _run(["uv", "lock", "--offline"], cwd, "uv lock --offline", root)
            return None
        except StartError:
            pass
    try:
        _run(args, cwd, command.split(" in ")[0], root)
    except StartError as error:
        return f"{error}: the files are in place; run {command} to finish"
    return None
