"""`swerepo init` for the `docs` and `agents` components (spec §5, §6.5, §6.6, §7, §10; ADR-20261121-6c3d).

Two steps. `make_plan` reads the repository and decides, file by file, what to create, which marked block to
add, and what to leave alone; it writes nothing, and builds the new `.swerepo.toml` in memory. `apply` writes
exactly that plan. Existing files are never replaced: SWERepo only creates missing files and adds its own
marked block to an existing one (principles 2 and 3).

Two kinds of files:
- **managed** (recorded in `.swerepo.toml`, kept current by `swerepo update`): the ADR README and TEMPLATE,
  the `docs/agents/` runbooks, and SWERepo's blocks in AGENTS.md, CLAUDE.md and GEMINI.md;
- **starter** (written once, the person's from then on, never recorded): README.md, docs/PROGRESS.md,
  CHANGELOG.md, CONTRIBUTING.md and the first progress entry.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import difflib
import json
import posixpath
import re
import shlex
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from swerepo import __version__, branches, ci, deploy, github, merge, node, privacy, rebuild, standard
from swerepo import seamspec_component as ssc
from swerepo import spec as specs
from swerepo.adr import AdrError, list_adrs, with_index
from swerepo.blocks import ADR_INDEX, append_block, file_fingerprint, inside, read_exact, replace_block_content, wrap
from swerepo.check import _UNRELEASED, UsageError, one_line
from swerepo.commands import commands, make_targets, uv_run_tools
from swerepo.detect import KNOWN_PYTHONS, Detection, adr_dirs_in, detect
from swerepo.fingerprint import HTML, BlockError, comment_style, find_block, fingerprint
from swerepo.render import TemplateError, TemplateStore, parse_id
from swerepo.state import COMPONENTS, FILE_NAME, OPT_IN, TYPECHECK_CHOICES, Chart, Record, State, StateError

HOSTS = ("claude", "cursor", "vscode", "antigravity", "gemini")
HOST_NAMES = standard.HOST_NAMES  # shared with check (review P11-F09)
RECORDED_VALUES = ("project", "adr_dir", "progress_dir", "commands", "test_inline")  # managed templates use these
# What `update` takes from the project as it is now, not from `[values]`: each record keeps the values its own render
# used, so moving these on never loses an earlier render (ADR-20261124-7afa point 10).
REFRESHED_VALUES = ("commands", "test_inline")
# The file each refreshed value is rendered into: the value moves on only when that file takes the new render, so a
# person's kept edits still show as stale commands (PR #23 review)
REFRESHED_IN = {"commands": "AGENTS.md", "test_inline": "docs/agents/prepare-pr.md"}
SPEC_NAMED_BY = ("docs", "agents", "github")  # components whose files name the spec (ADR-20261124-4d76)
DEPENDENCY_GRAPH_NOTE = "dependency-review needs GitHub's dependency graph turned on (Settings → Advanced Security)"

CREATE, ADD_BLOCK, GIT_INIT, WRITE_STATE, REWRITE = "create", "add block", "git init", "write", "rewrite"
APPLY, WAITING = "apply", "waiting"  # GitHub settings, applied through gh after the files (ADR-20261123-4e40)
KEEP, CURRENT, CHANGED, OUTDATED = "keep", "current", "changed", "outdated"
ADOPT, NOTE = "adopt", "note"
MERGE, CONFLICT, CANT_MERGE = "merge", "conflict", "can't merge"  # update (ADR-20261124-7afa)
RUN, PROPOSE = "run", "propose"  # SeamSpec's own commands, after the files (ADR-20261124-cd64)
EXCLUDE = "exclude"  # `.seamspec` added to the project's own ruff settings, after SeamSpec's setup (review P8-R)
CHANGING = (CREATE, ADD_BLOCK, GIT_INIT, WRITE_STATE, REWRITE, APPLY, MERGE, RUN, PROPOSE, EXCLUDE)
WRITES = (CREATE, ADD_BLOCK, REWRITE, MERGE)  # verbs that write a file and record it


class InitError(RuntimeError):
    """init can't go on: an unreadable or newer `.swerepo.toml`, a folder of repositories, a failed write."""


@dataclass
class Action:
    component: str
    verb: str
    path: str | None = None
    note: str = ""
    content: str | None = None  # the whole file (create) or the block's content (add block)
    record: Record | None = None  # what `.swerepo.toml` records; None for starter files
    kind: str | None = None  # "file" or "block" when recorded
    expect: str | None = None  # rewrite, merge: the fingerprint the file must still have when written
    inputs: dict[str, str] | None = None  # the inputs this run's render used (recorded with what it writes)
    backfill: bool = False  # update: record the inputs that rebuild an older record's render (nothing written)
    diff: str | None = None  # update: the change, as a unified diff (`swerepo diff` and the plan)

    @property
    def changes(self) -> bool:
        return self.verb in CHANGING

    def to_dict(self) -> dict[str, Any]:
        return {"component": self.component, "action": self.verb, "path": self.path, "note": self.note}


@dataclass
class _Deploy:
    """The projects deployed with Helm after this run (ADR-20261223-8c26, change D)."""

    charts: dict[str, Chart]
    not_deployed: list[str]
    starters: list[str] = field(default_factory=list)  # projects whose chart SWERepo writes in this run
    actions: list[Action] = field(default_factory=list)
    ask: dict[str, tuple[str, deploy.Found]] = field(default_factory=dict)  # `Plan.deploy_ask`
    undecided: list[str] = field(default_factory=list)  # neither deployed nor recorded as not


@dataclass
class Plan:
    folder: str
    components: list[str]
    hosts: list[str]
    hosts_recorded: bool
    hosts_given: bool = False  # chosen on the command line (`--editors`): recorded, replacing what was (ADR-5f22)
    actions: list[Action] = field(default_factory=list)
    state_text: str | None = None  # the new .swerepo.toml, or None if it doesn't change
    state_before: str | None = None  # .swerepo.toml as the plan read it (None: there was none)
    lint_question: bool = False  # other linters found and nothing recorded: keep them, or move to ruff gradually
    contact_question: bool = False  # SECURITY.md to create: who to report vulnerabilities to
    github_question: bool = False  # the github component with its mode or code owner neither given nor recorded
    github_ask: dict[str, str] = field(default_factory=dict)  # what to ask ("mode", "code_owner") and its default
    github_apply: dict[str, dict[str, Any]] = field(default_factory=dict)  # "ruleset", "settings": JSON to apply
    github_slug: str | None = None  # owner/name, when the repository is on GitHub and gh is logged in
    github_remote: str | None = None  # owner/name of the github.com remote, with or without gh (PR #10 review)
    # GitHub read and compared: None when it couldn't be read; False when read but a settings file couldn't be
    # compared (missing, not JSON, or not applicable); True when both files were compared (PR #10 review)
    github_compared: bool | None = None
    github_held: bool = False  # GitHub differs from the files, held for `--apply-github` (ADR-20261125-5f22)
    # the committed ruleset requests Copilot's review and GitHub's `swerepo` ruleset doesn't yet, so CI's
    # copilot-review passes without waiting until it is applied (ADR-20261126-c228)
    copilot_unrequested: bool = False
    # an active rule (an organisation's) already asks Copilot on the first release branch, so its first pull request
    # gets the review without asking by hand (review P10-D06 point 2)
    copilot_on_release: bool = False
    # Copilot's review asked in a terminal: the kind a yes takes, and the line said before the question (P10-D01)
    copilot_advisory_default: bool = False
    copilot_ask_note: str = ""
    # Phase 10, change A: each listed project's own ADRs and spec (review P10-D03)
    service_docs: bool | None = None  # to record as `[projects] service_docs`: given, or answered in a terminal
    services_folder: str | None = None  # to record as `[projects] services_folder` (change F, point 21)
    changelog_fragments: bool | None = None  # to record as `[docs] changelog` (change E): given with the flag
    service_docs_question: bool = False  # asked in a terminal: --projects lists two or more, nothing given or recorded
    service_adopt: dict[str, str] = field(default_factory=dict)  # a project's own spec to record, relative to it
    service_adopt_adr: dict[str, str] = field(default_factory=dict)  # its own ADR folder, likewise (P10-F02)
    observability: bool | None = None  # to record as `[docs] observability` (ADR-20261223-8c26, change C)
    # what the deploy component records, and in a terminal the projects to ask about: (the kind Enter takes, the
    # charts each could have) (ADR-20261223-8c26, change D)
    deploy: _Deploy | None = None
    deploy_ask: dict[str, tuple[str, deploy.Found]] = field(default_factory=dict)
    offers: list[str] = field(default_factory=list)  # in a terminal: the flags of what wasn't asked about (`_offers`)
    projects_shared: list[str] | None = None  # to record as `[projects] shared` (ADR-20261223-8c26, change B)
    projects_listed: list[str] | None = None  # --projects, recorded as `[projects] listed` whichever component runs
    # GitHub's first refusal, in plain words (`github.Explained`, review P10-D02, P10-D09): read when the plan was made,
    # or a write in this run. `github_stopped`: the run sent no more GitHub writes after it
    github_refused: Any = None
    github_stopped: bool = False
    github_write_refused: bool = False  # a write in this run was refused (exit 1, P10-D02 point 2)
    not_admin: bool = False  # GitHub says the person isn't an admin: a warning before asking, never a block (P10-D02)
    github_hub: Any = field(default=None, repr=False, compare=False)  # the one connection, for writes item by item
    command: str = "init"  # or "update": named in the plan's first line
    # SeamSpec, run after the files are written (ADR-20261124-cd64): `seamspec init`'s arguments when it runs in the
    # person's terminal; the hygiene rules to propose; those to ask about adopting, with the locked rules to offer;
    # and whether to write the earned spec
    seamspec_run: list[str] | None = None
    seamspec_hosts: list[str] = field(default_factory=list)  # the editors `seamspec_run` sets up (its --hosts)
    seamspec_propose: list[str] = field(default_factory=list)
    seamspec_ask: list[str] = field(default_factory=list)
    seamspec_no_runner: list[str] = field(default_factory=list)  # those that wait for its pytest runner (P14-T01)
    # hygiene rule -> (the older locked rule it replaces, why the older one no longer covers the repository)
    seamspec_replace: dict[str, tuple[str, str]] = field(default_factory=dict)
    seamspec_locked: list[tuple[str, str]] = field(default_factory=list)
    seamspec_spec: bool = False
    seamspec_set_up: bool = False  # SeamSpec was set up when the plan was made
    seamspec_pin_written: str | None = None  # the SeamSpec version SWERepo's seamspec.yml pins after this run
    seamspec_installed: str | None = None  # the SeamSpec version on this machine, when it could be read
    seamspec_doctor: bool = False  # update: report `seamspec doctor` after applying (ADR-20261124-cd64 point 8)
    spec_adopt: str | None = None  # an existing spec to record as `[adopted] spec` (ADR-20261124-4d76)
    dependency_graph_read: bool = False  # github read the graph's state, so ci's general note isn't repeated
    default_branch: str = ""  # the default branch the plan used (review P8-S08)
    seamspec_question: bool = False  # a terminal asks "Set SeamSpec up too?" (review P8-S, change 1)
    seamspec_declined: bool | None = None  # record `[seamspec] declined` (True), clear it (False), or leave it (None)
    # change 2: test files holding every privacy finding, offered for `[privacy] allow_paths` in a terminal, with the
    # count of each kind found (never what was found)
    privacy_offer: list[str] = field(default_factory=list)
    privacy_kinds: str = ""
    privacy_allowed: list[str] = field(default_factory=list)  # added to `[privacy] allow_paths` by this run
    # change 3: why GitHub's settings wait for swerepo-ci.yml on the default branch, or "" (review P8-S, P8-S05)
    github_wait: str = ""
    github_live_branch: str = ""  # GitHub's default branch, when read
    # change 4: Dependabot's switches to turn on ("alerts", "security_updates"), and those it can't tell about
    dependabot_apply: list[str] = field(default_factory=list)
    dependabot_unknown: list[str] = field(default_factory=list)
    # what the closing reminder lists (review P8-S, change 3): fixed phrases, never a finding's text
    before_merge: list[str] = field(default_factory=list)
    # (the root spec, the lines to add to its Services list): the person's file, so a step (the third trial, g)
    spec_list: tuple[str, list[str]] | None = None
    # the commands that check the setup before it's committed: the tests and full lint AGENTS.md lists, each project's
    # too (finding 10 of the trials after PR #41)
    verify: list[str] = field(default_factory=list)
    by_hand: list[str] = field(default_factory=list)
    dependabot_alerts_on: bool = False  # GitHub said Dependabot alerts are on (only then may updates go without them)
    github_incomplete: bool = False  # a GitHub change said no to, skipped or not answered: the step stays (P8-S11)
    # each GitHub change not applied by this run, and when it can be: "now", or "after" the setup pull request merges
    # (the ruleset alone, while swerepo-ci.yml isn't on the branch); the reminder places them (review P8-R05)
    github_left: dict[str, str] = field(default_factory=dict)
    github_done: list[str] = field(default_factory=list)  # GitHub changes GitHub accepted in this run (PR #27)
    # change 3 (review P8-R): the ruff file to add `.seamspec` to after SeamSpec's setup, if still needed, or None
    ruff_exclusion: str | None = None
    ruff_before: str | None = None  # that file as the plan read it: applied only to these bytes (review P8-R14)
    # SECURITY.md written in this run: its contact ("github", an address or "placeholder"), for GitHub's own answer on
    # private vulnerability reporting to replace the note written without it (review P8-T05)
    security_contact: str | None = None
    # Phase 9: the integration branch (where pull requests merge) and every protected branch, the default one first
    integration_branch: str = ""
    release_branches: list[str] = field(default_factory=list)  # swerepo-release's, in order (P10-D06)
    protected: list[str] = field(default_factory=list)
    github_wait_release: str = ""  # why the release ruleset waits, or "" (review P9-D01)
    secret_scanning_on: bool = False  # GitHub said secret scanning is on (push protection needs it; P9-D04)

    @property
    def changes(self) -> list[Action]:
        return [a for a in self.actions if a.changes]

    def to_dict(self, *, applied: bool) -> dict[str, Any]:
        return {
            "swerepo": __version__,
            "folder": self.folder,
            "components": self.components,
            "editors": self.hosts,
            "actions": [a.to_dict() for a in self.actions],
            "changes": len(self.changes),
            "applied": applied,
        }

    def render_text(self) -> str:
        editors = ", ".join(HOST_NAMES.get(h, h) for h in self.hosts) or "none"
        how = "" if self.hosts_recorded else " (detected)"
        lines = [f"SWERepo · {self.command} · {self.folder} (editors: {editors}{how})"]
        for group in ("repository", *COMPONENTS, "state"):
            for index, action in enumerate(a for a in self.actions if a.component == group):
                label = group if index == 0 else ""
                target = action.path or ""
                note = f" ({action.note})" if action.note and target else action.note
                lines.append(f"  {label:<10} {action.verb:<9} {target}{note}".rstrip())
        count = len(self.changes)
        if count:
            lines.append(f"{count} change{'' if count == 1 else 's'}.")
        elif self.github_refused is not None and self.github_refused.failure:  # never "Nothing to do." (change C.3)
            lines.append(f"Nothing applied: {self.github_refused.text()}")
        else:
            lines.append("Nothing to do.")
        return "\n".join(one_line(line) for line in lines)


# --- values and commands ------------------------------------------------------------------------------


def _project_name(root: Path) -> str:
    """The project's name for the starter files: `[project] name`, a crate's `[package] name`, or the last element of
    a Go module's path; the folder's name otherwise (review P12-D12)."""
    try:
        data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        data = {}
    project = data.get("project")
    name = project.get("name") if isinstance(project, dict) else None
    if not (isinstance(name, str) and name.strip()):
        name = ci.crate_name(root, ".") or _go_module_name(root)
    return name if isinstance(name, str) and name.strip() else root.name


def _go_module_name(root: Path) -> str:
    try:
        text = (root / "go.mod").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    for line in text.splitlines():
        words = line.split("//", 1)[0].split()
        if len(words) == 2 and words[0] == "module":
            return _last_of_module(words[1].strip('"`'))
    return ""


def _last_of_module(module: str) -> str:
    name = module.rstrip("/").rsplit("/", 1)[-1]
    return name if re.fullmatch(r"[A-Za-z0-9._-]+", name) else ""


def check_chart_places(root: Path, started: dict[str, tuple[str, str | None]], charts: dict[str, str],
                       listed: list[str], shared: list[str]) -> None:  # fmt: skip
    """`_deploy_choice`'s refusal of a starter chart, said before anything starts: `started` has each new project's
    name and Go module, `listed` the projects once they are there. Found as it finds them: a project's own chart is
    adopted, and one that a started project claims is no longer another's (review P13-R03)."""
    try:
        state = State.load(root)
    except StateError:
        return  # the plan made before anything starts says it
    files = detect(root).files
    deployable = deploy.projects(root, listed, shared, files, state.projects_not_covered if state else [])
    repository = _project_name(root)
    if "." in started:
        name, module = started["."]
        deployable = list(dict.fromkeys([".", *deployable]))
        repository = (_last_of_module(module) if module else name) or root.name
    recorded = state.charts if state else {}
    found = deploy.find(deploy.chart_folders(root, files), deployable, repository, [c.path for c in recorded.values()])
    for project in charts:
        if project in recorded or found[project].one or found[project].unclear:
            continue
        if why := deploy.in_the_way(root, project):
            raise UsageError(why)


def _code(items: list[str]) -> str:
    quoted = [f"`{item}`" for item in items]
    if len(quoted) < 2:
        return "".join(quoted)  # none: "" (review P10-T01)
    return ", ".join(quoted[:-1]) + " and " + quoted[-1]


def compute_values(
    root: Path,
    detection: Detection,
    adr_dir: str,
    progress_dir: str,
    adopted_linters: list[str] | None = None,
    lint_mode: str | None = None,
    spec: str = specs.DEFAULT,
    projects: list[str] | None = None,
    stack_projects: dict[str, ci.Project] | None = None,
) -> dict[str, str]:
    """The values the agents' and contributors' files name. With listed projects (spec §11): the root's tests leave
    their folders out, each gets a line of its own commands, run from the root, and a repository with no project at
    its root lists only theirs (the services trial, 2026-12-06): the listed ones, else each Python project found, so
    every file names the same commands (review P10-T02). `stack_projects`: the other stacks' projects, the root's (".")
    and the listed ones, as their jobs run them (ADR-20261208-4d3b, change E)."""
    stack_projects = stack_projects or {}
    found = commands(root, detection, adopted_linters, lint_mode)
    if "." in stack_projects:  # a Go, Rust or Node root: its own commands, a Makefile's targets still first
        runs = ci.stack_runs(stack_projects["."])
        targets = make_targets(root)
        own_runs = {kind: [f"make {kind}"] if kind in targets else runs[kind] for kind in _KINDS}
        found = {**own_runs, "check": found["check"]}
    projects = list(projects or [])
    at_root = root_project(root, detection) or "." in stack_projects
    if projects and found["test"][0].endswith(" pytest"):  # their own jobs test them: from here they can't import
        found["test"] = [" ".join([found["test"][0], *(f"--ignore={folder}" for folder in projects)])]
    found_here = [
        p.path for p in detection.projects if p.path != "." and (p.kind == "python" or p.path in stack_projects)
    ]  # a rootless repository's Go and Rust projects too (review P12-F05)
    own = _project_commands(root, projects or ([] if at_root else found_here), stack_projects)
    root_lines = at_root or not own  # with nothing better, the root's commands, as before (review P10-T01)
    listed = [
        *([f"- Install: {_code(found['install'])}"] if found["install"] and root_lines else []),
        *([f"- Test: {_code(found['test'])}"] if found["test"] and root_lines else []),
        *([f"- Lint: {_code(found['lint'])}"] if found["lint"] and root_lines else []),
        *(f"- In `{folder}`: {_code([run for key in _KINDS for run in runs[key]])}" for folder, runs in own.items()),
        f"- Check the standard: {_code(found['check'])}",
    ]
    # README, CONTRIBUTING and prepare-pr.md name every command in one place: the root's (when it has a project),
    # then each project's, so following them tests the projects the root's pytest leaves out (Copilot on PR #41)
    every = {
        kind: [*(found[kind] if root_lines else []), *(run for runs in own.values() for run in runs[kind])]
        for kind in _KINDS
    }
    return {
        "project": _project_name(root),
        "adr_dir": adr_dir,
        "progress_dir": progress_dir,
        "spec": spec,  # the spec the agents' rule names (ADR-20261124-4d76)
        "commands": "\n".join(listed),
        "test_inline": _code(every["test"] + every["lint"]),
        "install": "\n".join(every["install"]),
        "test_lines": "\n".join(every["test"] + every["lint"]),
        # what "What's left" says to run before committing: a lint over changed files only names a placeholder
        "verify": "\n".join([*every["test"], *(run for run in every["lint"] if "<" not in run)]),
    }


def typecheck_runs(root: Path, folders: list[str], checker: str, pin: str) -> list[str]:
    """The type check each project runs, from the repository's root, as its CI job runs it (change C): through the
    project's own runner, with the pinned checker added for a uv project that doesn't list it."""
    runs = []
    for folder in folders:
        install, _ = ci.install_command(root, folder)
        if install is None or (folder != "." and not ci.valid_folder(folder)):  # the root's too (P11-F03 tests)
            continue
        command = ci.typecheck_command(checker, ci.typecheck_args(root, folder, checker))
        prefix = ci.run_prefix(install)
        if ci.manager_of(install) == "uv":
            where = "" if folder == "." else f" --directory {folder}"
            added = f" --with {checker}=={pin}" if checker not in ci.installed_dependencies(root, folder) else ""
            runs.append(f"uv run{where}{added} {command}")
        elif ci.manager_of(install) == "poetry":
            runs.append(f"poetry run {command}" if folder == "." else f"(cd {folder} && poetry run {command})")
        else:
            runs.append(f"{prefix} {command}" if folder == "." else f"(cd {folder} && {prefix} {command})")
    return runs


def with_typecheck(listed: str, runs: list[str]) -> str:
    """AGENTS.md's commands with a `Type check:` line before the check of the standard (agents/block@6)."""
    if not runs:
        return listed
    lines = listed.splitlines()
    at = next((i for i, line in enumerate(lines) if line.startswith("- Check the standard")), len(lines))
    return "\n".join([*lines[:at], f"- Type check: {_code(runs)}", *lines[at:]])


def with_charts(listed: str, charts: dict[str, Chart]) -> str:
    """AGENTS.md's commands with a line for each chart before the check of the standard (ADR-20261223-8c26)."""
    lines = listed.splitlines()
    at = next((i for i, line in enumerate(lines) if line.startswith("- Check the standard")), len(lines))
    found = [f"- Chart `{path}`: {_code(runs)}" for path, runs in deploy.commands(charts)]
    return "\n".join([*lines[:at], *found, *lines[at:]])


def root_project(root: Path, detection: Detection) -> bool:
    """Whether the repository's root is a Python project of its own, or has a Makefile whose targets the commands
    use: a root `Cargo.toml` or `package.json` isn't one (review P10-T02)."""
    python = any(project.path == "." and project.kind == "python" for project in detection.projects)
    return python or bool(make_targets(root))


def project_lint(root: Path, folder: str) -> tuple[str, list[str]]:
    """A listed project's lint, as its CI job runs it: ruff, unless it keeps black, isort, flake8 or pylint and has
    no ruff of its own; a root [tool.ruff] doesn't make a black project a ruff one (P4-F04)."""
    names = {linter.name for linter in detect(root / folder).linters}
    others = sorted(name for name in names if name in ci.KEPT_LINT)
    own_ruff = "ruff" in names or ci.ruff_configured(root, folder, inherit=False)
    return ("ruff", []) if own_ruff or not others else ("kept", others)


_KINDS = ("install", "test", "lint")


def _project_commands(
    root: Path, projects: list[str], stack_projects: dict[str, ci.Project] | None = None
) -> dict[str, dict[str, list[str]]]:
    """Each listed project's install, test and lint commands, run from the repository's root with `--directory`: what
    its jobs run in its folder. A project uv doesn't install (Poetry's, or one with no `[project]`) gets what it uses,
    in a subshell that enters its folder, so the next command still starts at the root (review P10-T01; Copilot on PR
    #41). A folder whose name isn't a plain one (`ci.valid_folder`: no spaces, `;` or `..`) gets none: its name would
    run as a command of its own (Copilot on PR #41); `--projects` refuses it, and detection can find it."""
    own: dict[str, dict[str, list[str]]] = {}
    for folder in projects:
        if not ci.valid_folder(folder):
            continue
        if folder in (stack_projects or {}):  # the other stacks: where their jobs run
            own[folder] = ci.stack_runs((stack_projects or {})[folder])
            continue
        install, _ = ci.install_command(root, folder)
        if install is None or not install.startswith("uv sync"):
            theirs = commands(root / folder, detect(root / folder))
            own[folder] = {kind: [f"(cd {folder} && {run})" for run in theirs[kind]] for kind in _KINDS}
            continue
        where = f"--directory {folder}"
        lint, linters = project_lint(root, folder)
        runs = [run.replace("uv run ", f"uv run {where} ", 1) for run in ci.lint_runs(lint, linters)]
        own[folder] = {"install": [f"uv sync {where}"], "test": [f"uv run {where} pytest"], "lint": runs}
    return own


# --- planning -----------------------------------------------------------------------------------------


def resolve_components(
    only: list[str] | None, skip: list[str] | tuple[str, ...] = (), recorded: list[str] | tuple[str, ...] = ()
) -> list[str]:
    """The components this run is about: `only`, or every component; minus `skip`. An opt-in one (`deploy`) counts
    among "every" once it is `recorded` (ADR-20261223-8c26). Wrong names are usage errors."""
    unknown = [c for c in [*(only or []), *skip] if c not in COMPONENTS]
    if unknown:
        raise UsageError(f"unknown component {', '.join(unknown)} (known: {', '.join(COMPONENTS)})")
    if only is not None and not only:
        raise UsageError(f"--only needs at least one component (known: {', '.join(COMPONENTS)})")
    chosen = list(only) if only is not None else [c for c in COMPONENTS if c not in OPT_IN or c in recorded]
    return [c for c in COMPONENTS if c in chosen and c not in skip]


@dataclass
class _Context:
    root: Path
    detection: Detection
    state: State | None
    store: TemplateStore
    values: dict[str, str]
    today: datetime.date
    update: bool = False  # plan as `swerepo update`: rewrite outdated items, merge changed ones (ADR-20261124-7afa)
    merge_ok: bool = False  # merges into a person's edits may be applied (a terminal's yes, or --merge)
    enforce_pr_rules: bool = False  # update --enforce-pr-rules: the pull-request rules fail, not warn (spec §10)
    before: dict[str, str] = field(default_factory=dict)  # update: `[values]` as recorded before this run
    read_github: bool = True  # False for `diff` and `status`: they show files only, so they never call gh (P6-F07)
    terminal: bool = False  # a person at a terminal: SeamSpec's own setup may run there (ADR-20261124-cd64)
    # GitHub's settings may be planned for applying: asked for by name (`--apply-github`) or asked in a terminal;
    # otherwise they wait, so `--yes` alone never changes GitHub (ADR-20261125-5f22 point 5)
    apply_github: bool = False
    adopt: dict[str, str] = field(default_factory=dict)  # hygiene rule -> a locked rule of the repository's own
    seamspec_pin: str | None = None  # update: the installed SeamSpec, newer than the pin (ADR-20261124-cd64 point 8)
    # the default branch, from one resolver for every workflow and the setup branch (review P8-S08); "" until set
    default_branch: str = ""
    allow_privacy: list[str] = field(default_factory=list)  # test files the person allowed in this run (change 2)
    # Phase 9: `--protected-branches` (given in this run, else recorded), and whether it was given now (P9-D11)
    protected: list[str] = field(default_factory=list)
    protected_given: bool = False
    skip: list[str] = field(default_factory=list)  # the components left out on the command line (`--no-…`; P9-D13)
    listed: list[str] = field(default_factory=list)  # the listed projects: given in this run, else recorded (Phase 10)
    shared: list[str] = field(default_factory=list)  # those of them any project may use (`--shared`, Phase 13)
    service_docs_given: bool = False  # --service-docs or its --no-: the agents' files say where decisions go (Phase 10)
    projects_changed: bool = False  # --projects lists others than recorded: the commands move with them (P10-T03)
    typecheck: str | None = None  # --typecheck given in this run (ADR-20261207-7a95, change C)
    typecheck_enforce: bool = False  # --typecheck-enforce: the type check fails the job (review P11-D01)
    changelog_fragments: bool = False  # given or recorded: changelog.d/ and its README (change E)
    observability: bool = False  # given or recorded: docs/OBSERVABILITY.md and the debugging runbook (Phase 13)
    observability_changed: bool = False  # given, and not what was recorded: the agents' files move with it
    started: list[str] = field(default_factory=list)  # the projects SWERepo started in this run
    # the deployed projects' charts after this run, whether that changes what the agents' files say, whether the
    # component runs, and `--helm` (ADR-20261223-8c26, change D)
    charts: dict[str, Chart] = field(default_factory=dict)
    charts_changed: bool = False
    undecided: list[str] = field(default_factory=list)  # the projects neither deployed nor recorded as not
    deploying: bool = False
    charts_update: bool = False  # an update brought ci along: the chart tools' pins move, and nothing else of ci
    helm: str | None = None
    changelog_fragments_given: bool = False  # --changelog-fragments or its --no-: the agents' files say so (P11-F03)

    def exists(self, path: str) -> bool:
        return (self.root / path).is_file()

    def read(self, path: str) -> str:
        try:
            return read_exact(self.root / path, errors="surrogateescape")
        except OSError as error:  # the reason only: the error's own text names the absolute path
            raise InitError(f"{path}: can't read it ({error.strerror or type(error).__name__})") from error

    @property
    def not_covered(self) -> list[str]:
        """The projects recorded under `[projects] not_covered`."""
        return self.state.projects_not_covered if self.state else []


def _managed_file(
    ctx: _Context,
    component: str,
    path: str,
    template: str,
    render: tuple[str, str] | None = None,
    inputs: dict[str, str] | None = None,
    legacy: dict[str, str] | None = None,
) -> Action:
    """A file SWERepo keeps current: created when missing, otherwise compared with its record. `render`:
    (template id, text) rendered by the component itself, for files built from several templates, with the
    `inputs` it was rendered from (ADR-20261124-7afa point 10). `legacy`: update only, the inputs the file was
    built from as recorded before this run, for an older record without inputs of its own (PR #18 review)."""
    if not inside(ctx.root, ctx.root / path):
        return Action(component, KEEP, path, _OUTSIDE)
    if render is None:
        latest = ctx.store.latest(*template.split("/"))
        template_id, text = latest.id, latest.render(ctx.values)
        inputs = rebuild.used(latest, ctx.values)
    else:
        template_id, text = render
    rendered = file_fingerprint(text, template_id)
    record = ctx.state.files().get(path) if ctx.state else None
    if not ctx.exists(path):
        if template_id.startswith("docs/adr-readme@"):
            try:
                text = with_index(text, list_adrs(ctx.root / path.rsplit("/", 1)[0]))
            except AdrError as error:
                raise InitError(f"{path.rsplit('/', 1)[0]}/{error}") from error
        record = Record(template_id, rendered, rendered, inputs)
        return Action(component, CREATE, path, content=text, record=record, kind="file", inputs=inputs)
    if record is None:
        return Action(component, KEEP, path, "yours: SWERepo didn't write it")
    current = ctx.read(path)
    if file_fingerprint(current, record.template) != record.written:
        action = Action(component, CHANGED, path, "changed by you: kept", inputs=inputs)
    elif record.template == template_id and record.rendered == rendered:
        action = Action(component, CURRENT, path, inputs=inputs)
    else:
        action = Action(component, OUTDATED, path, f"{template_id} renders differently now: swerepo update",
                        inputs=inputs)  # fmt: skip
    if ctx.update:
        return _for_update(ctx, action, record, (template_id, text), current, "file", legacy)
    return action


_OUTSIDE = "a link out of the repository: SWERepo doesn't write there"


def _managed_block(
    ctx: _Context,
    component: str,
    path: str,
    template: str,
    heading: str = "",
    render: tuple[str, str] | None = None,
    inputs: dict[str, str] | None = None,
) -> Action:
    """SWERepo's marked block in a file: added when missing, otherwise compared with its record. `render`:
    (template id, block content) rendered by the component itself, with the `inputs` it was rendered from."""
    if not inside(ctx.root, ctx.root / path):
        return Action(component, KEEP, path, _OUTSIDE)
    if render is None:
        latest = ctx.store.latest(*template.split("/"))
        template_id, content = latest.id, latest.render(ctx.values)
        inputs = rebuild.used(latest, ctx.values)
    else:
        template_id, content = render
    rendered = fingerprint(content)
    record = ctx.state.blocks().get(path) if ctx.state else None
    new_record = Record(template_id, rendered, rendered, inputs)
    if not ctx.exists(path):
        whole = heading + wrap(content, path)
        return Action(component, CREATE, path, "SWERepo block", content=whole, record=new_record, kind="block",
                      inputs=inputs)  # fmt: skip
    text = ctx.read(path)
    try:
        block = find_block(text, style=comment_style(path))
    except BlockError as error:
        return Action(component, KEEP, path, f"SWERepo block markers are broken ({error}): fix them first")
    if block is None:
        if path == "CLAUDE.md" and any(line.strip() == "@AGENTS.md" for line in text.splitlines()):
            return Action(component, KEEP, path, "already imports AGENTS.md")
        if path == "GEMINI.md" and "AGENTS.md" in text:  # what check accepts (spec §6.6: points to AGENTS.md)
            return Action(component, KEEP, path, "already points to AGENTS.md")
        if not _block_findable(text, content, path):
            return Action(component, KEEP, path, "ends inside an unclosed code fence: close it, then run init again")
        return Action(component, ADD_BLOCK, path, content=content, record=new_record, kind="block")
    if record is None and path in standard.EDITOR_FILES and fingerprint(block.content) == rendered:
        # an editor chosen again, its block as SWERepo wrote it: recorded again, nothing written (review P8-A01)
        return Action(component, ADOPT, path, "SWERepo block, unchanged: managed again", record=new_record,
                      kind="block", inputs=inputs, backfill=True)  # fmt: skip
    if record is None:
        return Action(component, KEEP, path, "has a SWERepo block SWERepo didn't record: kept")
    if fingerprint(block.content) != record.written:
        action = Action(component, CHANGED, path, "block changed by you: kept", inputs=inputs)
    elif record.template == template_id and record.rendered == rendered:
        action = Action(component, CURRENT, path, "SWERepo block", inputs=inputs)
    else:
        action = Action(component, OUTDATED, path, f"{template_id} renders differently now: swerepo update",
                        inputs=inputs)  # fmt: skip
    if ctx.update:
        return _for_update(ctx, action, record, (template_id, content), block.content, "block")
    return action


def _earlier_render(
    ctx: _Context,
    record: Record,
    inputs: dict[str, str] | None,
    mark: Callable[[str, str], str],
    legacy: dict[str, str] | None = None,
):
    """The record's earlier render and the inputs that rebuild it: (inputs, text, trusted). From the record's own
    inputs; for an older record without them, from this run's inputs, the component's inputs as recorded before
    this run (`legacy`, for a file built from several inputs), or, for a plain template, the values recorded
    before this run (the owner's backfill, ADR-20261124-7afa point 10). Trusted only when the rebuild's
    fingerprint is the record's `rendered`."""
    if record.inputs is not None:
        candidates = [record.inputs]
    else:
        candidates = [found for found in (inputs, legacy) if found is not None]
        with contextlib.suppress(TemplateError, KeyError, ValueError):  # a file built in code: this run's only
            candidates.append(rebuild.used(ctx.store.get(record.template), ctx.before))
    text = None
    for found in candidates:
        text = rebuild.rebuild(ctx.store, record.template, found)
        if text is not None and mark(text, record.template) == record.rendered:
            return found, text, True
    return (candidates[0] if candidates else None), text, False


def _diff(before: str, after: str, path: str, labels: tuple[str, str] = ("yours", "after update")) -> str:
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 f"{path} ({labels[0]})", f"{path} ({labels[1]})")  # fmt: skip
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


WORKFLOWS = ".github/workflows/"


def _for_update(
    ctx: _Context,
    action: Action,
    record: Record,
    new: tuple[str, str],
    current: str,
    kind: str,
    legacy: dict[str, str] | None = None,
) -> Action:
    """What `update` does with a managed file or block SWERepo recorded (ADR-20261124-7afa point 2): rewrite it
    when nobody changed it, merge it from the rebuilt earlier render when the person did, and backfill the inputs
    of an older record whose earlier render they rebuild (point 10). `current`: the file, or the block's content."""
    template_id, text = new

    def mark(content: str, template: str) -> str:
        return file_fingerprint(content, template) if kind == "file" else fingerprint(content)

    c, path, inputs = action.component, action.path or "", action.inputs
    indexed = kind == "file" and template_id.startswith("docs/adr-readme@")  # its ADR index is filled in (P6-F02)
    if indexed:
        text = _with_adrs(ctx, path, text)
    # Rewritten outright only when what SWERepo wrote was its render alone; after a merge (`written` != `rendered`)
    # the file holds the person's edits or kept pins, so it goes through the merge and its consent (PR #18 review)
    if action.verb == OUTDATED and record.written == record.rendered:
        if problem := _unparseable(ctx, path, kind, text):
            note = f"SWERepo's new version {problem}: kept; update it by hand"
            return Action(c, CANT_MERGE, path, note, inputs=inputs, diff=_diff(current, text, path))
        rendered = mark(text, template_id)
        note = f"unchanged since SWERepo wrote it: updated to {template_id}"
        return Action(c, REWRITE, path, note, content=text, record=Record(template_id, rendered, rendered, inputs),
                      kind=kind, expect=record.written, inputs=inputs, diff=_diff(current, text, path))  # fmt: skip
    base_inputs, base, trusted = _earlier_render(ctx, record, inputs, mark, legacy)
    backfill = trusted and record.inputs is None
    kept = Record(record.template, record.rendered, record.written, base_inputs) if backfill else None
    # Dependabot's newer pins in a workflow, and nothing else, aren't the person's edit (ADR-20261123-f571; P6-F03)
    pins_only = (kind == "file" and path.startswith(WORKFLOWS) and trusted and base is not None
                 and merge.pins_only_newer(base, current))  # fmt: skip
    if action.verb == CURRENT or (record.template == template_id and record.rendered == mark(text, template_id)):
        # nothing to update (the template didn't change): only, for an older record, the inputs it was built from
        verb, note = action.verb, action.note
        if verb == CHANGED and pins_only:
            verb, note = CURRENT, "newer action pins"
        return Action(c, verb, path, note, record=kept, kind=kind, inputs=inputs, backfill=backfill)
    if not trusted or base is None:
        note = "changed by you: can't merge (the earlier render can't be rebuilt): kept; update it by hand"
        return Action(c, CANT_MERGE, path, note, inputs=inputs, diff=_diff(current, text, path, _BY_HAND))
    if indexed:
        base, current = _with_adrs(ctx, path, base), _with_adrs(ctx, path, current, strict=False)
    result = merge.merge3(base, current, text)
    template_change = _diff(base, text, path, ("SWERepo's earlier version", "SWERepo's new version"))
    problem = _unparseable(ctx, path, kind, result.text) if result.text is not None else None
    if result.text is None or problem:
        why = f"the merge {problem}" if problem else "changed by you where the template changed too"
        note = f"{why}: kept; swerepo diff shows the change to make"
        return Action(c, CONFLICT, path, note, record=kept, kind=kind, inputs=inputs, backfill=backfill,
                      diff=template_change)  # fmt: skip
    change = _diff(current, result.text, path)
    if result.text == current:
        # the person's file already is the update (an edit the new template now makes itself, P8-R04): no file
        # changes, so nothing needs their yes; only the record moves to the new template
        rendered = mark(text, template_id)
        record = Record(template_id, rendered, mark(current, template_id), inputs)
        return Action(c, CURRENT, path, f"already matches {template_id}: recorded", record=record, kind=kind,
                      inputs=inputs, backfill=True)  # fmt: skip
    if not (ctx.merge_ok or pins_only):
        note = "changed by you: a clean merge waits for your yes in a terminal, or --yes --merge"
        return Action(c, KEEP, path, note, record=kept, kind=kind, inputs=inputs, backfill=backfill, diff=change)
    rendered = mark(text, template_id)
    note = "newer action pins kept, updated around them" if pins_only else "changed by you: merged with the update"
    return Action(c, MERGE, path, note, content=result.text,
                  record=Record(template_id, rendered, mark(result.text, template_id), inputs), kind=kind,
                  expect=mark(current, record.template), inputs=inputs, diff=change)  # fmt: skip


_BY_HAND = ("yours", "SWERepo's new version")


def _with_adrs(ctx: _Context, path: str, text: str, *, strict: bool = True) -> str:
    """The ADR folder's README with its index filled in, as `init` creates it and `swerepo adr index` keeps it
    (P6-F02). `strict=False`: the person's file is left as it is when its index markers are broken."""
    try:
        return with_index(text, list_adrs(ctx.root / path.rsplit("/", 1)[0]))
    except AdrError as error:
        if not strict:
            return text
        raise InitError(f"{path.rsplit('/', 1)[0]}/{error}") from error


def _unparseable(ctx: _Context, path: str, kind: str, content: str) -> str | None:
    """Why a JSON or TOML file would no longer parse with `content` written (a whole file, or a block's content),
    or None. A text merge can be clean and still break the file's syntax (P6-F01); YAML isn't checked here (no
    parser in SWERepo's dependencies): CI's workflow audit reads it."""
    suffix = path.rsplit(".", 1)[-1].lower()
    if suffix not in ("json", "toml"):
        return None
    try:
        if kind == "block":
            content = replace_block_content(ctx.read(path), content, style=comment_style(path), marker="swerepo")
        if suffix == "json":
            json.loads(content)
        else:
            tomllib.loads(content)
    except (ValueError, BlockError, tomllib.TOMLDecodeError):  # JSONDecodeError is a ValueError
        return f"would leave {path} unparseable as {suffix.upper()}"
    return None


def _block_findable(text: str, content: str, path: str) -> bool:
    """Whether the block, once appended, can be found again: not if the text ends inside an unclosed Markdown
    fence, where every later run would append another copy (review: Copilot on PR #6)."""
    try:
        return find_block(append_block(text, content, path), style=comment_style(path)) is not None
    except BlockError:
        return False


def _starter(ctx: _Context, component: str, path: str, template: str, values: dict[str, str]) -> Action:
    if not inside(ctx.root, ctx.root / path):
        return Action(component, KEEP, path, _OUTSIDE)
    if ctx.exists(path):
        return Action(component, KEEP, path, "yours")
    if (ctx.root / path).is_symlink():  # a link to nothing: never written through (review P8-F01)
        return Action(component, KEEP, path, "a link to a file that isn't there: fix it or remove it")
    text = ctx.store.latest(*template.split("/")).render(values)
    return Action(component, CREATE, path, content=text)


def _contributing_behind(ctx: _Context, path: str) -> list[Action]:
    """A note when the listed projects change and `CONTRIBUTING.md`, a starter file that is the person's and never
    rewritten, misses a test command the others now name (finding 5 of the trials after PR #41)."""
    text = ctx.read(path) if ctx.projects_changed and ctx.exists(path) else None
    missing = [run for run in ctx.values.get("test_lines", "").splitlines() if text is not None and run not in text]
    if not missing:
        return []
    runs = ", ".join(f"`{run}`" for run in missing)
    return [Action("docs", NOTE, None, f"{path} is yours, so its Test step keeps the commands it had: add {runs}")]


def _contributing(ctx: _Context, components: list[str]) -> dict[str, str]:
    """`CONTRIBUTING.md`'s values (`docs/contributing@3`, review P10-D, change C.2; P10-D07): the steps after cloning
    (the pre-push privacy hook, which git doesn't clone; SeamSpec's tool and trust only where SeamSpec is set up), and
    the branch rule naming the protected branches. A starter file: written once, never updated (ADR-20261204-8a90)."""
    recorded = list(ctx.state.components) if ctx.state else []
    chosen = {*components, *recorded}
    steps = []
    if "security" in chosen:
        steps.append("- `swerepo hook install`: the privacy check before each push (git doesn't clone hooks).")
    if "seamspec" in chosen or (ctx.root / ".seamspec" / "config.toml").is_file():
        pin = ctx.seamspec_pin or ci.seamspec_pin(ctx.state.tools.get("seamspec") if ctx.state else None)
        steps.append(f"- `uv tool install seamspec=={pin}`, then `seamspec trust`: the locked rules run before each "
                     "commit.")  # fmt: skip
    if not steps:
        steps.append("- Nothing beyond installing the project.")
    protected = branches.protected_branches(ctx.default_branch, ctx.protected) if ctx.default_branch else []
    if len(protected) > 1:
        start = branches.integration_branch(ctx.default_branch, ctx.protected)
        names = ", ".join(f"`{name}`" for name in protected)
        rule = (f"Never commit to a protected branch ({names}): branch from `{start}`, one branch and one pull "
                "request per piece of work.")  # fmt: skip
    else:
        rule = "Never commit to the default branch: one branch and one pull request per piece of work."
    return {**ctx.values, "after_cloning": "\n".join(steps), "branch_rule": rule}


def _adr_dir(ctx: _Context) -> tuple[str, bool]:
    """The ADR folder, and whether it is an existing one SWERepo adopts instead of its own."""
    adopted = ctx.state.adopted.get("adr_dir") if ctx.state else None
    if adopted:
        return str(adopted), True
    found = [a.path for a in ctx.detection.adr_dirs]
    if not found:
        return standard.ADR_DIR, False
    if standard.ADR_DIR not in found:
        return found[0], True
    readme = f"{standard.ADR_DIR}/README.md"
    recorded = ctx.state is not None and readme in ctx.state.files()
    if ctx.exists(readme) and not recorded and not _has_index_markers(ctx.read(readme)):
        return standard.ADR_DIR, True  # a person's own ADR folder: follow it, add nothing (spec §6.5, §10)
    return standard.ADR_DIR, False


def _has_index_markers(text: str) -> bool:
    try:
        return find_block(text, style=HTML, marker=ADR_INDEX) is not None
    except BlockError:
        return True  # markers are there, broken: check reports them; don't treat the folder as foreign


def _progress_link(progress_dir: str) -> str:
    """The progress folder as a link from docs/PROGRESS.md."""
    return progress_dir.removeprefix("docs/") if progress_dir.startswith("docs/") else f"../{progress_dir}"


def _spec(ctx: _Context, found: specs.Found, services: list[str] | None = None) -> Action:
    """The spec: followed when there is one, written as a starter when there is none, never guessed between several
    (ADR-20261124-4d76 point 2). `services`: with service docs on, the starter is the system's spec, listing them
    (`docs/spec-system`, review P10-D, change A)."""
    c = "docs"
    if found.several:
        return Action(c, NOTE, None, specs.how_to_choose(found.several))
    if found.path is None and services:
        return _starter(ctx, c, specs.DEFAULT, "docs/spec-system", {**ctx.values, "services": _services(ctx, services)})
    if found.path is None:
        return _starter(ctx, c, specs.DEFAULT, "docs/spec", ctx.values)
    if found.adopted:
        if not inside(ctx.root, ctx.root / found.path):
            return Action(c, KEEP, found.path, _OUTSIDE)  # `[adopted] spec` through a link out (review P8-F01)
        if ctx.exists(found.path):
            return Action(c, KEEP, found.path, "your spec (`[adopted] spec`)")
        return Action(c, NOTE, None, f"{found.path}: `[adopted] spec` names it, but it isn't there")
    if found.adopt:
        return Action(c, ADOPT, found.path, "your spec: followed, recorded as `[adopted] spec`")
    return Action(c, KEEP, found.path, "yours")


def _docs(
    ctx: _Context,
    adr_dir: str,
    adopted: bool,
    found_spec: specs.Found,
    components: list[str] | None = None,
    services: list[str] | None = None,
) -> list[Action]:
    c, d = "docs", ctx.detection
    actions: list[Action] = []
    readme = d.documents.get("readme")
    if readme:
        actions.append(Action(c, KEEP, readme, "yours"))
    else:
        actions.append(_starter(ctx, c, "README.md", "docs/project-readme", ctx.values))
    if adopted:
        count = len([p for p in (ctx.root / adr_dir).glob("*.md") if p.name.lower() not in standard.NOT_ADRS])
        files = f"{count} file{'' if count == 1 else 's'}"
        actions.append(Action(c, ADOPT, adr_dir, f"your ADR folder, {files}: followed, nothing added to it"))
    else:
        actions.append(_managed_file(ctx, c, f"{adr_dir}/README.md", "docs/adr-readme"))
        actions.append(_managed_file(ctx, c, f"{adr_dir}/TEMPLATE.md", "docs/adr-template"))
    progress = d.documents.get("progress")
    if progress and progress != standard.PROGRESS_FILE:
        actions.append(Action(c, KEEP, progress, f"yours; standard 1 expects {standard.PROGRESS_FILE}"))
    else:
        values = {**ctx.values, "progress_link": _progress_link(ctx.values["progress_dir"]), "now": SETTING_UP}
        actions.append(_starter(ctx, c, standard.PROGRESS_FILE, "docs/progress-index", values))
    changelog = d.documents.get("changelog")
    if changelog is None:
        actions.append(_starter(ctx, c, "CHANGELOG.md", "docs/changelog", ctx.values))
    elif not _UNRELEASED.search(ctx.read(changelog)):
        actions.append(Action(c, KEEP, changelog, "yours; add an `## [Unreleased]` section (check asks for one)"))
    else:
        actions.append(Action(c, KEEP, changelog, "yours"))
    contributing = d.documents.get("contributing")
    if contributing:
        actions.append(Action(c, KEEP, contributing, "yours"))
    else:
        actions.append(_starter(ctx, c, "CONTRIBUTING.md", "docs/contributing", _contributing(ctx, components or [])))
    actions += _contributing_behind(ctx, contributing or "CONTRIBUTING.md")
    actions.append(_spec(ctx, found_spec, services or []))
    if ctx.changelog_fragments:  # change E: what the folder is for, and it stays in git (review P11-D06 point 2)
        actions.append(_starter(ctx, c, "changelog.d/README.md", "docs/changelog-fragments", ctx.values))
    if ctx.observability:  # the team's from then on (ADR-20261223-8c26, change C)
        actions.append(_starter(ctx, c, standard.OBSERVABILITY, "docs/observability", _telemetry(ctx)))
    if not d.documents.get("license"):
        actions.append(Action(c, NOTE, None, "no LICENSE: init never picks one; add the license you choose"))
    return actions


# OpenTelemetry's own status per language (opentelemetry.io, 2026-12-31), with where to start
TELEMETRY_LANGUAGES = {
    "python": "| Python | stable | stable | development | [Python](https://opentelemetry.io/docs/languages/python/) |",
    "go": "| Go | stable | stable | stable | [Go](https://opentelemetry.io/docs/languages/go/) |",
    "rust": "| Rust | beta | stable | stable | [Rust](https://opentelemetry.io/docs/languages/rust/) |",
    "node": "| JavaScript, TypeScript | stable | stable | development | "
    "[JavaScript](https://opentelemetry.io/docs/languages/js/) |",
}


def _telemetry_names(ctx: _Context) -> dict[str, str]:
    """Each project's `OTEL_SERVICE_NAME`, the same in `docs/OBSERVABILITY.md` and in its chart (review P13-D07)."""
    projects = [p for p in ctx.listed if p not in ctx.shared]
    if deploy.root_is_project(ctx.root, ctx.listed, ctx.detection.files, ctx.not_covered):
        projects.insert(0, ".")
    return standard.telemetry_names(ctx.values["project"], projects)


def _telemetry(ctx: _Context) -> dict[str, str]:
    """`docs/OBSERVABILITY.md`'s values: the languages here, and each project's `OTEL_SERVICE_NAME`."""
    names = _telemetry_names(ctx)
    projects = list(names)
    kinds = {ci.stack_of(ctx.root, project) for project in projects}
    languages = [row for kind, row in TELEMETRY_LANGUAGES.items() if kind in kinds]
    listed = [f"- `{name}`: {'the root' if project == '.' else f'`{project}`'}" for project, name in names.items()]
    return {**ctx.values, "languages": "\n".join(languages or TELEMETRY_LANGUAGES.values()),
            "names": "\n".join(listed) or "- (service name): (its folder)"}  # fmt: skip


def _project_adr_dir(ctx: _Context, project: str) -> tuple[str, bool]:
    """A listed project's ADR folder, repository-relative, and whether it is the project's own one SWERepo follows
    (`[projects.adopted."<project>"] adr_dir`, relative to the project; review P10-D03 point 3). Found as the root's
    is (`_adr_dir`): an existing folder elsewhere (`doc/decisions`, ...) is followed, and so is a `docs/adr` whose
    README has no index of SWERepo's (review P10-F02)."""
    own = (ctx.state.project_adopted.get(project, {}) if ctx.state else {}).get("adr_dir")
    if own:
        return f"{project}/{own}", True
    prefix = f"{project}/"
    found = [a.path for a in adr_dirs_in([f[len(prefix) :] for f in ctx.detection.files if f.startswith(prefix)])]
    if found and standard.ADR_DIR not in found:
        return f"{project}/{found[0]}", True
    folder = f"{project}/{standard.ADR_DIR}"
    readme = f"{folder}/README.md"
    recorded = ctx.state is not None and readme in ctx.state.files()
    if ctx.exists(readme) and not recorded and not _has_index_markers(ctx.read(readme)):
        return folder, True  # the project's own ADR folder: followed, nothing added (as the root's, spec §6.5)
    return folder, False


def _project_spec(ctx: _Context, project: str) -> specs.Found:
    """A listed project's spec, found as the root's is, relative to the project (review P10-D03 point 3)."""
    own = (ctx.state.project_adopted.get(project, {}) if ctx.state else {}).get("spec")
    return specs.find_in(ctx.root, project, own, list(ctx.detection.files))


def _services(ctx: _Context, services: list[str]) -> str:
    """The system spec's list of services, each linked to its own spec, then each other project found (another
    language's, which SWERepo doesn't list yet: the services trial), unlinked."""
    lines = []
    shared = [f"- `{project}` (shared package): (what it holds, in one line)" for project in ctx.shared]
    for project in services:
        found = _project_spec(ctx, project)
        lines.append(f"- [`{project}`]({project}/{found.path or specs.DEFAULT}): (what it does, in one line)")
    for project in ctx.detection.projects:
        member = ci.workspace_member(ctx.root, project)  # its workspace's (P12-D10)
        if project.path in (".", *services, *ctx.shared) or project.kind == "python" or member:
            continue
        lines.append(f"- `{project.path}` ({project.kind}): (what it does, in one line)")
    return "\n".join([*lines, *shared])


SETTING_UP = "Setting up the SWERepo standard (`swerepo init`)."  # the root's first Now (docs/progress-index@1)


def _service_docs(ctx: _Context, plan: Plan, listed: list[str]) -> tuple[list[Action], dict[str, str], dict[str, str]]:
    """Each listed project's own ADR folder and spec, with service docs on (review P10-D, change A): written once, as
    the root's are; a project's own ones are followed. Also the specs and the ADR folders to record under
    `[projects.adopted]`, relative to the project (review P10-F02)."""
    c = "docs"
    actions: list[Action] = []
    adopt: dict[str, str] = {}
    adopt_adr: dict[str, str] = {}
    new_specs: list[str] = []
    for project in listed:
        folder, own = _project_adr_dir(ctx, project)
        if not inside(ctx.root, ctx.root / folder):
            actions.append(Action(c, KEEP, folder, _OUTSIDE))
        elif own:
            adopt_adr[project] = folder[len(project) + 1 :]
            actions.append(Action(c, ADOPT, folder, f"{project}'s own ADR folder: followed, nothing added to it"))
        else:
            # the service's own name in its README, not the root project's (the services trial)
            readme, values = ctx.store.latest("docs", "adr-readme"), {**ctx.values, "project": project}
            render, inputs = (readme.id, readme.render(values)), rebuild.used(readme, values)
            actions.append(_managed_file(ctx, c, f"{folder}/README.md", "docs/adr-readme", render, inputs))
            actions.append(_managed_file(ctx, c, f"{folder}/TEMPLATE.md", "docs/adr-template"))
        found = _project_spec(ctx, project)
        path = f"{project}/{found.path}" if found.path else None
        if found.several:
            actions.append(Action(c, NOTE, None, specs.how_to_choose(found.several, project)))
        elif path is None:
            values = {**ctx.values, "project": project}
            actions.append(_starter(ctx, c, f"{project}/{specs.DEFAULT}", "docs/spec", values))
            if actions[-1].verb == CREATE:
                new_specs.append(project)
        elif not inside(ctx.root, ctx.root / path):
            actions.append(Action(c, KEEP, path, _OUTSIDE))
        elif found.adopted and not ctx.exists(path):
            note = f'{path}: `[projects.adopted."{project}"] spec` names it, but it isn\'t there'
            actions.append(Action(c, NOTE, None, note))
        elif found.adopt:
            adopt[project] = found.adopt
            note = f'{project}\'s spec: followed, recorded under `[projects.adopted."{project}"]`'
            actions.append(Action(c, ADOPT, path, note))
        else:
            actions.append(Action(c, KEEP, path, "yours"))
        # its own progress: Now and Next, and one entry per change that stays inside it (ADR-20261207-b1dd)
        progress, _ = standard.service_progress(ctx.root, project, folder)
        if not inside(ctx.root, ctx.root / progress):
            actions.append(Action(c, KEEP, progress, _OUTSIDE))
        elif ctx.exists(progress):
            actions.append(Action(c, KEEP, progress, "yours"))
        else:
            # setting up is the root's change, recorded there: a service starts with its own work (trials after #41)
            values = {**ctx.values, "progress_link": "progress", "now": "(what this service is working on)"}
            actions.append(_starter(ctx, c, progress, "docs/progress-index", values))
    # a repository that grew services: its spec still describes what was one project (ADR-20261207-b1dd)
    root_spec = ctx.values.get("spec") or specs.DEFAULT
    text = ctx.read(root_spec) if ctx.exists(root_spec) else None
    start = posixpath.dirname(root_spec) or "."  # a link starts from the spec's own folder (Copilot on PR #63)
    unlisted = [p for p in listed if f"]({posixpath.relpath(p, start)}/" not in (text or "")]
    grown = [project for project in new_specs if text is not None and project in unlisted]
    listing = text is not None and re.search(r"^## Services\s*$", text, re.MULTILINE)
    if listing:
        # a spec that already lists its services (`docs/spec-system`): each newly listed one joins the list, its spec
        # made now or already its own (trials after #41; Copilot on PR #42)
        before = set(ctx.state.projects_listed) if ctx.state else set()
        newly = [p for p in listed if p not in before] if ctx.projects_changed else []
        grown = [p for p in dict.fromkeys([*grown, *newly]) if p in unlisted]
    if grown and listing:
        targets = {p: f"{p}/{_project_spec(ctx, p).path or specs.DEFAULT}" for p in grown}
        lines = [f"- [`{p}`]({posixpath.relpath(target, start)})" for p, target in targets.items()]
        plan.spec_list = (root_spec, lines)
        note = (f"{root_spec} is yours: add {', '.join(grown)} to its Services list, a line each such as {lines[0]}: "
                "(what it does, in one line)")  # fmt: skip
        actions.append(Action(c, NOTE, None, note))
    elif grown:
        note = (f"{root_spec} is yours and stays as it is: move what each service does into its own spec "
                f"({', '.join(f'{p}/{specs.DEFAULT}' for p in grown)}), keep what spans them, and their "
                "contracts, there; earlier ADRs stay at the root as the history they are")  # fmt: skip
        actions.append(Action(c, NOTE, None, note))
    return actions, adopt, adopt_adr


def _agents(ctx: _Context, hosts: list[str]) -> list[Action]:
    c = "agents"
    # AGENTS.md's block and the runbooks name the protected branches: rewritten with them when they're given, as the
    # workflows and settings are (review P9-F06)
    block = _managed_block(ctx, c, "AGENTS.md", "agents/block", "# Agent instructions\n\n")
    # ... and the type check and changelog fragments they name, when given (review P11-F03)
    asked = (ctx.protected_given or ctx.service_docs_given or ctx.projects_changed or ctx.typecheck is not None
             or ctx.changelog_fragments_given)  # fmt: skip
    moved = asked or ctx.observability_changed or ctx.charts_changed  # the runbooks there are, the charts' commands
    actions = [_rewrite_block_if_asked(ctx, block, _latest(ctx, "agents/block"), moved)]
    if standard.editor_chosen("CLAUDE.md", hosts):
        actions.append(_managed_block(ctx, c, "CLAUDE.md", "agents/claude"))
    if standard.editor_chosen("GEMINI.md", hosts):
        actions.append(_managed_block(ctx, c, "GEMINI.md", "agents/gemini"))
    for path in standard.runbooks(ctx.observability):
        template = f"agents/{Path(path).stem}"
        action = _managed_file(ctx, c, path, template)
        actions.append(_rewrite_if_asked(ctx, action, _latest(ctx, template), asked))
    for host, runbook, path in standard.editor_commands(
        hosts, ctx.observability
    ):  # starter files: written when missing, never changed
        name = Path(runbook).stem  # (review P11-D07)
        values = {"name": name, "runbook": runbook, "description": standard.COMMAND_DESCRIPTIONS[name]}
        actions.append(_starter(ctx, c, path, f"agents/command-{host}", values))
    return actions


def _agents_along(ctx: _Context, hosts: list[str]) -> list[Action]:
    """What the agents component has to change when it isn't asked for itself, and nothing else of its own: the block,
    for a new `--observability` answer or other charts, and for the first the debugging runbook with its commands
    (review P13-D09)."""
    mine = {"AGENTS.md"}
    if ctx.observability_changed:
        commands = standard.editor_commands(hosts, True)
        mine |= {standard.TRACE_RUNBOOK, *(path for _, book, path in commands if book == standard.TRACE_RUNBOOK)}
    return [a for a in _agents(dataclasses.replace(ctx, update=False), hosts) if a.path in mine]


def _service_wording(on: bool, spec: str) -> dict[str, str]:
    """What the agents' files say about where a decision, a spec change or a progress entry goes, and what to read
    first in a service (review P10-D, change A.5; ADR-20261207-b1dd): nothing more without service docs."""
    if not on:
        return {"adr_where": "", "spec_where": "", "read_where": "", "progress_where": ""}
    return {
        "read_where": (" Working in a listed service, also read its own progress, its spec and its ADR index "
                       "(`swerepo progress --scope <service>` shows its progress and where it is)."),
        "progress_where": (" A change that stays inside one listed service adds its entry in that service's own "
                           "progress folder (`docs/progress/`, or `progress/` beside its own `PROGRESS.md`; "
                           "`swerepo progress --scope <service>` says which); one that crosses services adds it "
                           "here."),
        "adr_where": (" In a listed service, a decision that stays inside it goes in that service's own ADR folder "
                      '(`swerepo adr new --scope <service> "Title"`); one that crosses services stays here.'),
        "spec_where": (" A change inside one listed service updates that service's own spec; one that crosses "
                       f"services, or changes a contract between them, updates `{spec}`."),
    }  # fmt: skip


def _several_projects(root: Path, detection: Detection, listed: list[str], skipped: list[str]) -> bool:
    """Whether the repository has two or more projects: the listed ones, and the root when it holds one, never only a
    workspace's manifest (review P13-D08, P13-D15, P13-F04)."""
    return len(listed) + deploy.root_is_project(root, listed, detection.files, skipped) > 1


def _design_wording(several: bool, spec: str, observability: bool) -> dict[str, str]:
    """What the agents' block (@8) and Copilot's instructions (@3) say only where it applies: services using one
    another with several projects (review P13-D, change A), and for the agents, the telemetry contract where the
    repository keeps one (ADR-20261226-c09a). The block's rules number on from 13."""
    rules, review = [], ""
    if several:
        rules.append(f"A service uses another only through its contract in `{spec}`: never its code, its tables or its "
                     "internal endpoints. What several services need goes in a shared package.")  # fmt: skip
        review = ("\n- one service reaching into another's code, tables or internal endpoints instead of using its "
                  "contract;")  # fmt: skip
    if observability:
        rules.append("When you build a service, or add an endpoint, a queue consumer, a scheduled job or a call to "
                     f"another service, wire in the telemetry `{standard.OBSERVABILITY}` describes in the same pull "
                     "request, and log nothing it forbids.")  # fmt: skip
    numbered = "".join(f"\n{number}. {rule}" for number, rule in enumerate(rules, 14))
    return {"services_rule": numbered, "services_review": review}


def _offers(ctx: _Context, components: list[str], skip: list[str], observability: bool | None) -> list[str]:
    """The flags of the opt-in parts a whole `init` can add and nobody has said yes or no to (ADR-20261226-c3bb).
    Helm only with a project to deploy."""
    state, offers = ctx.state, []
    if "docs" in components and observability is None and (state is None or state.observability is None):
        offers.append("--observability")
    decided = "deploy" in [*components, *skip] or (state is not None and bool(state.charts or state.not_deployed))
    if (
        not decided
        and "ci" in components
        and deploy.projects(ctx.root, ctx.listed, ctx.shared, ctx.detection.files, ctx.not_covered)
    ):
        offers.append("--deploy")
    return offers


def _latest(ctx: _Context, template: str) -> tuple[str, str]:
    """A template's latest version rendered with this run's values: (template id, text)."""
    latest = ctx.store.latest(*template.split("/"))
    return latest.id, latest.render(ctx.values)


# --- ci and security (ADR-20261122-4a06, ADR-20261122-a48e) -------------------------------------------------


@dataclass
class _Workflows:
    """What the `ci` and `security` workflows share: the default branch and Python versions, from `[values]` once
    recorded (renders stay stable; changes are `update`'s, Phase 6), else from the repository; and the command CI
    would run SWERepo with now (each workflow records its own, P4-F02)."""

    default_branch: str
    python: list[str]  # what the project declares now; each workflow keeps its own recorded snapshot
    python_note: str
    swerepo: str  # the command CI would run SWERepo with; "" for none
    swerepo_note: str
    with_governance: bool
    protected: list[str] = field(default_factory=list)  # the other protected branches, pushed to like the default

    @property
    def push_branches(self) -> str:
        """The branches each workflow runs on when pushed to: the default one, then the other protected ones."""
        return ci.push_branches(self.default_branch, self.protected)


def _workflows(ctx: _Context, *, with_governance: bool) -> _Workflows:
    branch = ctx.default_branch or ci.default_branch(ctx.root)  # recorded first (make_plan's resolver, P8-S08)
    python, python_note = ci.python_versions(ctx.detection)
    command, note = ci.swerepo_command(ctx.root, with_governance=with_governance)
    others = branches.roles(str(branch), ctx.protected).others
    return _Workflows(str(branch), [str(v) for v in python], python_note, command, note, with_governance, others)


def _recorded(ctx: _Context, path: str, name: str) -> object:
    """A workflow's own recorded input: only while that workflow is recorded, so one workflow's snapshot never
    decides another's first render (review: Copilot on PR #8)."""
    if ctx.state is None or path not in ctx.state.files():
        return None
    return ctx.state.values.get(name)


def _valid_python(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) and v in KNOWN_PYTHONS for v in value)


def _command(ctx: _Context, shared: _Workflows, name: str) -> tuple[str, str]:
    """The SWERepo command for one workflow: its recorded one (a valid one; P4-F03), unless none was recorded or
    `--with-governance` asks for one where there was none."""
    recorded = ctx.state.values.get(name) if ctx.state else None
    if ctx.update and shared.swerepo:  # update moves the pin to this release; never to "" (review P6-F06)
        return shared.swerepo, ""
    if ci.valid_swerepo_command(recorded) and (recorded or not shared.with_governance):
        return str(recorded), ("" if recorded else shared.swerepo_note)
    return shared.swerepo, shared.swerepo_note


# templates whose later versions follow what a repository holds (the `charts` job, a Go project, one SWERepo started)
# rather than improve on this one, the newest that every repository is given
_EVERY_REPOSITORY = {ci.WORKFLOW: ci.PYTHON_WORKFLOW, ci.PYPROJECT: ci.settings_version(dropped_errors=False),
                     "security/gitignore": ci.PYTHON_GITIGNORE,
                     github.DEPENDABOT_TEMPLATE: github.PYTHON_DEPENDABOT}  # fmt: skip


def _newer_text(record: Record, template_id: str) -> str:
    """What a rewrite brings besides what was asked for: the text of a newer template (the owner's walkthrough of
    0.6). A version that only follows the repository's contents, up or down, isn't newer text (PR #66)."""
    (*_, before), (component, name, after) = parse_id(record.template), parse_id(template_id)
    newer = before < min(after, _EVERY_REPOSITORY.get(f"{component}/{name}", after))
    return ", and with this version's newer text" if newer else ""


def _rewrite_if_asked(ctx: _Context, action: Action, render: tuple[str, str], asked: bool) -> Action:
    """A managed file whose render changed because the person asked for it in this run (`--projects`,
    `--with-governance`) is rewritten, if SWERepo wrote it and nobody changed it since (review P4-F02). Anything
    else stays `outdated` for `update` (Phase 6)."""
    record = ctx.state.files().get(action.path or "") if ctx.state else None
    if not asked or action.verb != OUTDATED or record is None or record.written != record.rendered:
        return action  # after a merge the file holds the person's edits: update merges it (PR #18 review)
    template_id, text = render
    rendered = file_fingerprint(text, template_id)
    note = "unchanged since SWERepo wrote it: rewritten with what you asked for" + _newer_text(record, template_id)
    return Action(action.component, REWRITE, action.path, note, content=text,
                  record=Record(template_id, rendered, rendered, action.inputs), kind="file", expect=record.written,
                  inputs=action.inputs)  # fmt: skip


def _rewrite_block_if_asked(ctx: _Context, action: Action, render: tuple[str, str], asked: bool) -> Action:
    """SWERepo's block, rewritten in place when the person asked for its new content in this run (`--code-owner`)
    and nobody changed the block since SWERepo wrote it (review P5-F10). Anything else stays as it is."""
    record = ctx.state.blocks().get(action.path or "") if ctx.state else None
    if not asked or action.verb != OUTDATED or record is None or record.written != record.rendered:
        return action  # after a merge the block holds the person's edits: update merges it (PR #18 review)
    template_id, content = render
    rendered = fingerprint(content)
    note = ("SWERepo block unchanged since it was written: rewritten with what you asked for"
            + _newer_text(record, template_id))  # fmt: skip
    return Action(action.component, REWRITE, action.path, note, content=content,
                  record=Record(template_id, rendered, rendered, action.inputs), kind="block",
                  expect=record.written, inputs=action.inputs)  # fmt: skip


WRITTEN = (CREATE, REWRITE, MERGE, CURRENT)  # a workflow's recorded inputs match it after this run


@dataclass
class _CiResult:
    actions: list[Action]
    inputs: ci.Inputs | None  # None: no workflow can be written yet
    written: bool  # the workflow is created, rewritten or current: its inputs may be recorded
    before_merge: list[str] = field(default_factory=list)  # the reminder's steps before merging (change 3)


def _existing_codebase(ctx: _Context) -> bool:
    """Whether this is an existing codebase rather than a new project (ADR-20261125-5f22): as SWERepo's first run here
    recorded it (`State.started_new`), so a new repository set up in stages stays new (review P8-G05); before any
    record, whether the repository has commits, as for the pull-request rules (spec §10)."""
    if ctx.state is not None and "pr" in ctx.state.doc:
        return not ctx.state.started_new
    return _has_commits(ctx.root)


def _lint_mode(ctx: _Context, choice: str | None) -> tuple[str, list[str], bool]:
    """(mode, kept linters, whether the person has a choice to make) for the root project (spec §6.3). Recorded
    choices are used again; kept linters only if standard 1 knows how to run them (P4-F03)."""
    recorded = ctx.state.values.get("lint") if ctx.state else None
    adopted = [str(n) for n in (ctx.state.adopted.get("linters") or []) if n in ci.KEPT_LINT] if ctx.state else []
    if recorded in ("ruff", "gradual"):
        return str(recorded), [], False
    if adopted:
        return "kept", adopted, False
    names = {linter.name for linter in ctx.detection.linters}
    others = sorted(name for name in names if name in ci.KEPT_LINT)
    if "ruff" in names:
        return "ruff", [], False
    if not others:  # never linted: an existing codebase moves to ruff gradually, not red on day one (ADR-20261125-5f22)
        return ("gradual" if _existing_codebase(ctx) else "ruff"), [], False
    mode = "gradual" if choice == "gradual" else "kept"
    return mode, others if mode == "kept" else [], True


def _toml_problem(text: str, content: str, path: str, ruff: bool, pytest: bool) -> str | None:
    """Why SWERepo's settings block can't be added to this pyproject.toml, or None: the result must be valid TOML
    holding every one of the person's values unchanged (ADR-20261122-4a06 point 8)."""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return "isn't valid TOML: fix it, then run init again"
    try:
        after = tomllib.loads(append_block(text, content, path))
    except tomllib.TOMLDecodeError:
        return "SWERepo's [tool.ruff] or [tool.pytest] settings would clash with its own: add them yourself"
    tool = after.get("tool", {})
    if ruff:
        tool.pop("ruff", None)
    if pytest and isinstance(tool.get("pytest"), dict):
        tool["pytest"].pop("ini_options", None)
        if not tool["pytest"] and "pytest" not in before.get("tool", {}):
            tool.pop("pytest")
    if not tool and "tool" not in before:
        after.pop("tool", None)
    return None if after == before else "SWERepo's settings would change its values: add them yourself"


def _settings(ctx: _Context, folder: str, lint: str) -> list[Action]:
    """SWERepo's ruff and pytest settings, as a marked block at the end of the project's pyproject.toml; for a pip
    project without one, starter `ruff.toml` and `pytest.ini` instead (review P11-F01)."""
    path = "pyproject.toml" if folder == "." else f"{folder}/pyproject.toml"
    ruff = lint in ("ruff", "gradual") and not ci.ruff_configured(ctx.root, folder)
    pytest = not ci.pytest_configured(ctx.root, folder)
    length = ci.line_length(ctx.root, folder) if lint == "gradual" else None
    if ci.manager(ctx.root, folder) == "pip" and not ctx.exists(path) and not (ctx.root / path).is_symlink():
        return _pip_settings(ctx, folder, ruff=ruff, pytest=pytest, length=length)
    record = ctx.state.blocks().get(path) if ctx.state else None
    # errors caught and dropped are reported in a project SWERepo starts, and stay so (ADR-20261223-8c26, change C.5)
    strict = ruff and (folder in ctx.started or bool(record and (record.inputs or {}).get("dropped_errors") == "true"))
    return [_settings_block(ctx, path, ruff=ruff, pytest=pytest, length=length, dropped_errors=strict)]


def _pip_settings(ctx: _Context, folder: str, *, ruff: bool, pytest: bool, length: str | None) -> list[Action]:
    """A pip project with no pyproject.toml gets none: one would switch a setup.py build to PEP 517's isolated build,
    and tools would read a pyproject.toml without `[project]` (review P11-F01). Starter files instead, written once
    and never changed: `ruff.toml` keeping ruff off `.seamspec/`, and `pytest.ini` with `pythonpath = .`, as nothing
    installs a requirements.txt project's own modules."""
    where = "" if folder == "." else f"{folder}/"
    actions = []
    if ruff:
        line = f"line-length = {length}" if length else "# line-length: ruff's default"
        actions.append(_starter(ctx, "ci", f"{where}ruff.toml", "ci/ruff-starter", {"ruff_line_length": line}))
    if pytest:
        actions.append(_starter(ctx, "ci", f"{where}pytest.ini", "ci/pytest-ini", {}))
    return actions  # both configured already: nothing to say, as no file of SWERepo's is involved


def _settings_block(
    ctx: _Context, path: str, *, ruff: bool, pytest: bool, length: str | None, dropped_errors: bool = False
) -> Action:
    c = "ci"
    render = ci.settings_block(
        ctx.store, ruff=ruff, pytest=pytest, ruff_line_length=length, dropped_errors=dropped_errors
    )
    if render is None:
        return Action(c, KEEP, path, "ruff and pytest settings: yours")
    foreign = _foreign_in_block(ctx, path)
    if foreign:  # left byte for byte: never merged, rewritten or offered for deletion (review P8-A04)
        return Action(c, CHANGED, path, foreign)
    action = _managed_block(
        ctx,
        c,
        path,
        render[0],
        render=render,
        inputs=rebuild.settings_block_inputs(
            ruff=ruff, pytest=pytest, ruff_line_length=length, dropped_errors=dropped_errors
        ),
    )
    if action.verb == ADD_BLOCK:
        problem = _toml_problem(ctx.read(path), action.content or "", path, ruff, pytest)
        if problem:
            return Action(c, KEEP, path, problem)
    if action.verb in (ADD_BLOCK, CREATE):
        tables = [name for name, on in (("[tool.ruff]", ruff), ("[tool.pytest.ini_options]", pytest)) if on]
        action.note = ", ".join(tables)
    return action


def _foreign_in_block(ctx: _Context, path: str) -> str:
    """When SWERepo's recorded pyproject.toml block holds a table that isn't SWERepo's (another tool's append), what
    to do about it; otherwise ""."""
    record = ctx.state.blocks().get(path) if ctx.state else None
    text = ctx.read(path) if record is not None and ctx.exists(path) else None
    if text is None:
        return ""
    try:
        block = find_block(text, style=comment_style(path))
    except BlockError:
        return ""  # _managed_block reports broken markers
    if block is None or fingerprint(block.content) == record.written:
        return ""
    return ci.foreign_note(block.content)


def _missing_tools(ctx: _Context, folder: str, lint: str, linters: list[str], needed: list[str] | None = None) -> str:
    """A note naming the tools a project's jobs run (or `needed`) that `uv sync` there won't install, or "": the
    same text `check` reports as `ci.tools` (review P8-K)."""
    missing = ci.missing_tools(ctx.root, folder, ci.tools_needed(lint, linters) if needed is None else needed)
    return ci.missing_tools_note(ctx.root, folder, missing) if missing else ""


def _agents_tools(ctx: _Context, lint: str, linters: list[str]) -> str:
    """The tools AGENTS.md's commands run through `uv run` that `uv sync` won't install, or "": only for a project
    uv installs; a Makefile target or Poetry runs its own (review P8-A02)."""
    if ci.install_command(ctx.root, ".")[0] is None:
        return ""
    listed = commands(ctx.root, ctx.detection, linters or None, lint)
    return _missing_tools(ctx, ".", lint, linters, needed=uv_run_tools(listed))


def _poetry_pin(ctx: _Context) -> str:
    """The Poetry CI runs through `uvx`: `[tools] poetry` when recorded, else SWERepo's (review P11-D11)."""
    recorded = ctx.state.tools.get("poetry") if ctx.state else None
    return recorded if recorded and ci.valid_pin(recorded) else ci.POETRY_PIN


def _pip_tools(ctx: _Context, folder: str, install: str, lint: str, linters: list[str]) -> str:
    """A pip project's install line with the tools its jobs run and its requirements don't list, at SWERepo's pins
    (change B.2): only for tools SWERepo pins, so a kept linter it doesn't know stays the project's to list."""
    if ci.manager_of(install) != "pip":
        return install
    needed = ci.missing_tools(ctx.root, folder, ci.tools_needed(lint, linters))
    return ci.with_tools(install, [name for name in needed if name in ci.TOOL_PINS])


def _project_inputs(ctx: _Context, folders: list[str], typecheck: str = "") -> tuple[list[Action], list[ci.Project]]:
    """Jobs and settings for the projects listed with `--projects` (spec §11): uv, Poetry or pip (change B). A
    project's recorded inputs are used while the workflow is recorded, so its jobs rebuild as written (review: Copilot
    on PR #8); `typecheck` is the checker this run chose, whose settings are each project's own (change C)."""
    actions: list[Action] = []
    projects: list[ci.Project] = []
    recorded = ctx.state.project_inputs if ctx.state and standard.CI_WORKFLOW in ctx.state.files() else {}
    for folder in folders:
        project = ci.Project.from_inputs(folder, recorded[folder]) if folder in recorded else None
        stack = ci.stack_of(ctx.root, folder)
        if stack in _STACKS:  # ADR-20261208-4d3b, change A; ADR-20261226-1e88
            stack_actions, project = _stack_project(ctx, folder, str(stack), project, folders)
            actions += stack_actions
            projects += [project] if project is not None else []
            continue
        if project is not None and project.stack != "python":  # it became a Python project: read it afresh
            project = None
        if project is not None and ctx.update:  # update: the project's requires-python as it is now (P6-F06)
            python, _ = ci.python_versions(detect(ctx.root / folder))
            if python:
                project = dataclasses.replace(project, python=[str(v) for v in python])
        fresh = project is None
        if project is None:
            install, note = ci.install_command(ctx.root, folder, poetry=_poetry_pin(ctx))
            found = detect(ctx.root / folder)
            python, python_note = ci.python_versions(found)
            if install is None or not python:
                actions.append(Action("ci", NOTE, None, f"{folder}/ gets no jobs: {note or python_note}"))
                continue
            lint, others = project_lint(ctx.root, folder)
            own_ruff = lint == "ruff" and ("ruff" in {linter.name for linter in found.linters}
                                           or ci.ruff_configured(ctx.root, folder, inherit=False))  # fmt: skip
            if lint == "ruff" and not own_ruff and _existing_codebase(ctx):  # review P11-D09; ADR-20261125-5f22
                lint = "gradual"
                note = (f"{folder}/: never linted, so ruff checks only the files each change touches there; to check "
                        f"every file, fix it in one pull request, then set lint = \"ruff\" under "
                        f"[projects.inputs.\"{folder}\"] in .swerepo.toml and run swerepo update --only "
                        f"ci,agents")  # fmt: skip
                actions.append(Action("ci", NOTE, None, note))
            project = ci.Project(folder, _pip_tools(ctx, folder, install, lint, others), python, lint, others)
            note = _missing_tools(ctx, folder, project.lint, project.linters)  # each project installs on its own
            if note:
                actions.append(Action("ci", NOTE, None, note))
        if typecheck:  # the checker's settings follow the project as it is now
            add = typecheck not in ci.installed_dependencies(ctx.root, folder)
            project = dataclasses.replace(project, typecheck_add=add,
                                          typecheck_args=ci.typecheck_args(ctx.root, folder, typecheck))  # fmt: skip
        elif project.typecheck_add or project.typecheck_args:
            project = dataclasses.replace(project, typecheck_add=False, typecheck_args="")
        if fresh:
            if not ci.project_has_tests(ctx.root, list(ctx.detection.files), folder):  # review P8-G01
                note = f"{folder}/: no tests yet: its test-{project.job} job fails until there is one"
                actions.append(Action("ci", NOTE, None, note))
            if ci.workspace_members(ctx.root, [folder]):  # `uv init` adds one unasked (trials after PR #41)
                actions.append(Action("ci", NOTE, None, ci.workspace_note(folder)))
        projects.append(project)
        actions += _settings(ctx, folder, project.lint)
    return actions, projects


def _stack_lint(ctx: _Context, folder: str, stack: str) -> str:
    """A Go, Rust or Node project's lint when nothing is recorded: gradual on an existing codebase that configures no
    linter (Node: or whose types have no script), so it isn't red on day one (`inv_197d9002`'s principle); strict
    otherwise (ADR-20261208-4d3b)."""
    configured = ci.stack_lint_configured(
        ctx.root, folder, stack, listed=ctx.listed, files=ctx.detection.files, skipped=ctx.not_covered
    )
    return "gradual" if not configured and _existing_codebase(ctx) else "strict"


def _node_lint_checks(project: ci.Project) -> dict[str, list[str]]:
    """Each folder a Node project's lint job checks, with its checks."""
    found: dict[str, list[str]] = {}
    for folder, check in ci.node_steps(project)["lint"]:
        found.setdefault(folder, []).append(check)
    return found


def _kept_lint(ctx: _Context, recorded: ci.Project | None, fresh: ci.Project) -> str:
    """The lint a recorded project keeps: its own, but for a Node workspace whose jobs start checking packages of its
    own because `--projects` changed. A "strict" recorded while everything it checked was already set up says nothing
    about those, so it is chosen again; one that checked more was the person's choice, or a new repository's."""
    if not (ctx.projects_changed and fresh.members and fresh.lint == "strict"):
        return fresh.lint
    if recorded is None or recorded.stack != "node":
        return fresh.lint
    before, now = _node_lint_checks(recorded), _node_lint_checks(fresh)
    if set(now) <= set(before) or not all(node.strict_already(checks) for checks in before.values()):
        return fresh.lint
    return _stack_lint(ctx, fresh.folder, fresh.stack)


def _recorded_root(ctx: _Context) -> ci.Project | None:
    """The root's Go, Rust or Node project as the recorded workflow holds it."""
    record = ctx.state.files().get(standard.CI_WORKFLOW) if ctx.state else None
    try:
        return rebuild.workflow_from(record.inputs).root_other if record is not None and record.inputs else None
    except (KeyError, ValueError, TypeError):
        return None


_STACKS = ("go", "rust", "node")  # the stacks besides Python


def _gradual_note(ctx: _Context, project: ci.Project) -> str:
    """How a project of another stack on the gradual lint moves to the strict one, said once when its jobs are
    written."""
    folder, stack = project.folder, project.stack
    checks = {check for _, check in ci.node_steps(project)["lint"]} if stack == "node" else set()
    where = "[values]" if folder == "." else f'[projects.inputs."{folder}"]'
    what = "golangci-lint and gofmt check only what each change touches" if stack == "go" else (
        "cargo fmt and clippy only warn")  # fmt: skip
    subject = "this codebase" if folder == "." else f"{folder}/"
    if stack == "node":
        parts = []
        if node.PINNED_BIOME in checks:
            parts.append("has no linter, so biome checks only the files each change touches")
        if set(node.TYPE_TOOLS) & checks:
            parts.append("has no typecheck script, so tsc only warns")
        return (f'lint: {subject} {" and ".join(parts)}; once it is clean, set lint = "strict" under {where} in '
                ".swerepo.toml and run swerepo update --only ci,agents")  # fmt: skip
    name = ci.stack_name(ctx.root, folder, stack)
    return (f"lint: {subject} has no {name} lint settings, so {what}; once it is clean, set lint = "
            f'"strict" under {where} in .swerepo.toml and run swerepo update --only ci,agents')  # fmt: skip


def _stack_project(
    ctx: _Context, folder: str, stack: str, recorded: ci.Project | None, listed: list[str]
) -> tuple[list[Action], ci.Project | None]:
    """A Go, Rust or Node project's jobs (ADR-20261208-4d3b, change A; ADR-20261226-1e88): read from disk, with the
    lint it recorded. What the files say (the MSRV, a toolchain file, a committed lock, the members a workspace leaves
    out, Node's versions and checks) is read again on `update` or when the listed projects change, and kept as recorded
    otherwise, as a Python project's are. None, with the reason, for a Node project CI can't run."""
    keep = recorded is not None and recorded.stack == stack
    found = node.read(ctx.root, folder, ctx.detection.files, listed, ctx.not_covered) if stack == "node" else None
    if found is not None and found.manager is None and not (keep and not (ctx.update or ctx.projects_changed)):
        return [Action("ci", NOTE, None, found.problem)], None
    lint = recorded.lint if keep and recorded is not None else _stack_lint(ctx, folder, stack)
    files = ctx.detection.files
    fresh = ci.stack_project(ctx.root, folder, stack, lint, listed=listed, files=files, skipped=ctx.not_covered)
    if keep and recorded is not None and not (ctx.update or ctx.projects_changed):
        return [], recorded
    fresh.lint = _kept_lint(ctx, recorded if keep else None, fresh)
    notes = [_gradual_note(ctx, fresh)] if fresh.lint == "gradual" and (not keep or lint == "strict") else []
    if found is not None and (not keep or (recorded is not None and fresh.members and not recorded.members)):
        notes += node.new_notes(ctx.root, folder, found, ctx.detection.files, listed)
    return [Action("ci", NOTE, None, note) for note in notes], fresh


def _listed_projects(ctx: _Context, projects: list[str] | None) -> list[str]:
    """`--projects`, else `[projects] listed`: each a repository folder with a Python project (uv, Poetry or pip;
    spec §11, change B), a Go module, a Rust crate or workspace (ADR-20261208-4d3b, change A), or a TypeScript or
    JavaScript project with npm or pnpm (ADR-20261226-1e88)."""
    folders = projects if projects is not None else (ctx.state.projects_listed if ctx.state else [])
    checked: list[str] = []
    for given in folders:
        folder = given.strip().strip("/")
        if not ci.valid_folder(folder):
            raise UsageError("--projects: each project is a folder inside the repository, written with '/'")
        stack = ci.stack_of(ctx.root, folder) if inside(ctx.root, ctx.root / folder) else None
        if stack is None:
            kind = next((p.kind for p in ctx.detection.projects if p.path == folder), None)
            if kind is not None:  # the services trial: say why, and what to do instead
                raise UsageError(f"--projects: {folder} is a {kind} project, and --projects lists Python, Go, Rust, "
                                 f"TypeScript and JavaScript projects; record it under [projects] not_covered in "
                                 f".swerepo.toml, or name its own workflow's checks under [github] "
                                 f"extra_required_checks")  # fmt: skip
            raise UsageError(f"--projects: {folder} has no pyproject.toml, requirements.txt, setup.py, go.mod, "
                             "Cargo.toml or package.json")  # fmt: skip
        if stack == "node" and projects is not None:  # one recorded before is said in the plan instead
            problem = node.read(ctx.root, folder, ctx.detection.files).problem
            if problem:
                raise UsageError(f"--projects: {problem}")
        if stack == "rust" and ci.cargo_workspace(ctx.root, folder) and not ci.crate_name(ctx.root, folder):
            raise UsageError(f"--projects: {folder}/Cargo.toml names no package, so its jobs can't pick it with -p")
        if folder not in checked:
            checked.append(folder)
    for folder in checked:  # review P12-D24 point 2, P14-D12: with its members all listed, a workspace has no work
        kind = ci.workspace_kind(ctx.root, folder, checked, ctx.detection.files, ctx.not_covered)
        if kind is not None:
            which = "members are all listed" + ("" if kind == "Cargo" else " or not covered")
            raise UsageError(f"--projects: {folder} is a {kind} workspace whose {which}, so it has no jobs of its "
                             f"own: leave {folder} out")  # fmt: skip
    jobs = [ci.Project(f, "", []).job for f in checked]
    if len(set(jobs)) != len(jobs):
        raise UsageError("--projects: two folders would give jobs the same name")
    for folder, job in zip(checked, jobs, strict=True):
        taken = {f"lint-{job}", f"test-{job}"} & ci.FIXED_JOBS  # `macos` would make a second test-macos
        if taken:
            raise UsageError(f"--projects: {folder} would give a job the name {', '.join(sorted(taken))}, "
                             "which swerepo-ci.yml already uses")  # fmt: skip
    return checked


def _coverage_notes(ctx: _Context, listed: list[str]) -> list[Action]:
    """Every project root no SWERepo job covers, named (spec §11)."""
    skipped = set(ctx.state.projects_not_covered) if ctx.state else set()
    notes = []
    for project in ctx.detection.projects:
        if project.path == "." or project.path in listed or project.path in skipped:
            continue
        if ci.workspace_member(ctx.root, project):  # its workspace's jobs (P12-D10)
            continue
        if ci.workspace_kind(ctx.root, project.path, listed, ctx.detection.files, skipped) not in (None, "Cargo"):
            continue  # its members are all listed, or not covered (review P14-D12, P14-F03)
        if ci.KIND_STACKS.get(project.kind) == "node" and not ci.coverable(ctx.root, project, ctx.detection.files):
            notes.append(Action("ci", NOTE, None, node.manager(ctx.root, project.path, ctx.detection.files)[1]))
            continue
        if project.kind in ci.KIND_STACKS:
            how = f"--projects {project.path} gives it jobs"
        else:
            how = f"a {project.kind} project: name its own workflow's checks under [github] extra_required_checks"
        notes.append(Action("ci", NOTE, None, f"{project.path}/ isn't covered by ci-ok: {how}, or list it "
                                              "under [projects] not_covered"))  # fmt: skip
    for folder in node.unwritable(ctx.root, listed, ctx.detection.files, skipped):
        why = "its name can't go into a workflow: rename the folder, or list it under [projects] not_covered"
        notes.append(Action("ci", NOTE, None, f"{folder}/ gets no jobs: {why}"))
    return notes


def _typecheck(ctx: _Context, folders: list[str]) -> tuple[str, str, bool, list[str]]:
    """(checker, pin, advisory, notes) for CI's type check (ADR-20261207-7a95, change C): `--typecheck`, else `[ci]
    typecheck`. A new choice starts advisory on an existing codebase unless every project it covers (`folders`)
    already configures that checker or `--typecheck-enforce` is given; required on a new one. The checker never runs
    here (review P11-D01)."""
    recorded = ctx.state.typecheck if ctx.state else None
    chosen = ctx.typecheck if ctx.typecheck is not None else recorded
    if chosen in (None, "none"):
        notes = []
        if ctx.typecheck_enforce:
            notes.append("--typecheck-enforce: no type checker is chosen; --typecheck ty, pyright or mypy adds one")
        configured = {name for folder in folders for name in ci.typecheckers_configured(ctx.root, folder)}
        if chosen is None and configured:
            name = next(n for n in ci.TYPECHECKERS if n in configured)
            notes.append(f"{name} is configured here: --typecheck {name} adds a type check to CI")
        return "", "", False, notes
    pin = ctx.state.tools.get(chosen) if ctx.state else None
    pin = pin if pin and ci.valid_pin(pin) else ci.TOOL_PINS[chosen]
    if ctx.typecheck_enforce:
        advisory = False
    elif chosen == recorded and ctx.state is not None:
        advisory = ctx.state.typecheck_advisory
    else:
        configured = all(chosen in ci.typecheckers_configured(ctx.root, folder) for folder in folders)
        advisory = _existing_codebase(ctx) and not configured
    return chosen, pin, advisory, []


def _typecheck_notes(ctx: _Context, inputs: ci.Inputs) -> list[Action]:
    """What the plan says about a chosen type checker: advisory, and a checker the local `Type check:` won't find."""
    notes = []
    checker = inputs.typecheck
    if inputs.typecheck_advisory:
        notes.append(f"type check: {checker} only warns on this existing codebase; once its errors are fixed, "
                     "swerepo init --typecheck-enforce makes it fail the job")  # fmt: skip
    for project in ([inputs.root_project] if inputs.root else []) + inputs.projects:
        if project.stack != "python":  # a type checker is Python's (ADR-20261208-4d3b)
            continue
        if checker and ci.typecheck_missing_locally(project, checker):  # review P11-D11 point 2, P11-F05
            where = "the project's" if project.folder == "." else f"{project.folder}/'s"
            fix = ci.tools_fix(ctx.root, project.folder, [checker])
            pinned = f"{checker}=={inputs.typecheck_pin}"
            notes.append(f"{checker} isn't among {where} installed dependencies: CI adds {pinned} for its type check; "
                         f"add it to run it locally too ({fix})")  # fmt: skip
    return [Action("ci", NOTE, None, note) for note in notes]


def _check_job_names(inputs: ci.Inputs) -> None:
    """Every job name in swerepo-ci.yml is its own: two listed projects never share one, nor one of the fixed jobs
    (review P11-D02 point 2). Refused with both named."""
    taken = {name: f"swerepo-ci.yml's own {name} job" for name in ci.FIXED_JOBS}
    for project in inputs.projects:
        mine = [f"lint-{project.job}", f"test-{project.job}"]
        mine += [f"test-macos-{project.job}"] if not inputs.root else []
        mine += [f"typecheck-{project.job}"] if inputs.typecheck and project.stack == "python" else []
        for name in mine:
            if name in taken:
                raise UsageError(f"--projects: {project.folder} and {taken[name]} would both have a job named {name}")
            taken[name] = project.folder


def _stack_projects(ctx: _Context) -> dict[str, ci.Project]:
    """The Go, Rust and Node projects, the root's (".") and each listed one, as `_ci` gives them jobs: the commands
    AGENTS.md lists are the ones CI runs (ADR-20261208-4d3b, change E)."""
    found: dict[str, ci.Project] = {}
    install = ci.install_command(ctx.root)[0]
    root, _ = _root_other(ctx, install, ctx.listed)
    if root is not None:
        found["."] = root
    recorded = ctx.state.project_inputs if ctx.state else {}
    folders = ctx.listed or (_found_stack_folders(ctx) if root is None and install is None else [])
    for folder in folders:
        stack = ci.stack_of(ctx.root, folder)
        if stack in _STACKS:
            old = ci.Project.from_inputs(folder, recorded[folder]) if folder in recorded else None
            project = _stack_project(ctx, folder, str(stack), old, ctx.listed)[1]
            if project is not None:
                found[folder] = project
    return found


def _found_stack_folders(ctx: _Context) -> list[str]:
    """With no root project and none listed, the Go, Rust and Node projects detection finds, for the commands AGENTS.md
    lists, as a Python one's are (review P12-F05): a Cargo workspace's member is left to its workspace."""
    return [p.path for p in ctx.detection.projects if p.path != "." and p.kind != "python"
            and ci.valid_folder(p.path) and ci.coverable(ctx.root, p, ctx.detection.files)]  # fmt: skip


_ROOT_MANIFESTS = {"go.mod": "go", "Cargo.toml": "rust", node.MANIFEST: "node"}  # in the order they take the root


def _root_other(ctx: _Context, install: str | None, listed: list[str]) -> tuple[ci.Project | None, list[Action]]:
    """The root's Go, Rust or Node project, when it has no Python one CI can install (ADR-20261208-4d3b, change A.3;
    ADR-20261226-1e88), and what the plan says about it: a Python root keeps the root, then Go, Rust and Node in that
    order, the others named; a Cargo workspace whose members are all listed has no jobs of its own (review P12-D24),
    nor a package.json that only holds the repository's tools (review P14-D03)."""
    files, notes = ctx.detection.files, []
    others = [name for name in _ROOT_MANIFESTS if (ctx.root / name).is_file()]
    if node.MANIFEST in others and node.only_tools(ctx.root, files):
        others.remove(node.MANIFEST)
        notes.append(Action("ci", NOTE, None, "the root's package.json only holds the repository's tools: not a "
                                              "project, so it gets no jobs"))  # fmt: skip
    if others[:1] == ["Cargo.toml"] and install is None and not ci.cargo_has_own_work(ctx.root, ".", listed, files):
        others.remove("Cargo.toml")  # a package.json beside it has the root then (`ci.root_stack`)
        notes.append(Action("ci", NOTE, None, "the root's Cargo workspace gets no jobs of its own: each of its "
                                              "members is listed, with jobs of its own"))  # fmt: skip
    if not others:
        return None, notes
    if install is not None:
        names = ", ".join(others[:-1]) + f" and {others[-1]}" if len(others) > 1 else others[0]
        return None, [*notes, Action("ci", NOTE, None, f"the root's {names} get no jobs: its Python project "
                                                       "keeps the root's lint and test jobs")]  # fmt: skip
    stack = _ROOT_MANIFESTS[others[0]]
    for name in others[1:]:
        kept = {"go": "its Go module keeps", "rust": "its Rust project keeps"}[stack]
        notes.append(Action("ci", NOTE, None, f"the root's {name} gets no jobs: {kept} the root's lint and test jobs"))
    if stack == "node" and not node.has_own_work(ctx.root, ".", listed, files, ctx.not_covered):
        notes.append(Action("ci", NOTE, None, "the root's workspace gets no jobs of its own: each of its "
                                              "packages with code is listed, or named as not covered"))  # fmt: skip
        return None, notes
    recorded = _recorded(ctx, standard.CI_WORKFLOW, "lint")
    lint = str(recorded) if recorded in ci.STACK_LINT else _stack_lint(ctx, ".", stack)
    if stack == "node":
        found = node.read(ctx.root, ".", files, listed, ctx.not_covered)
        if found.manager is None:
            return None, [*notes, Action("ci", NOTE, None, found.problem)]
        fresh = standard.CI_WORKFLOW not in (ctx.state.files() if ctx.state else {})
        if fresh or (ctx.projects_changed and found.members):  # listing a member leaves the root's own scripts out
            said = node.new_notes(ctx.root, ".", found, files, listed)
            notes += [Action("ci", NOTE, None, note) for note in said]
    project = ci.stack_project(ctx.root, ".", stack, lint, listed=listed, files=files, skipped=ctx.not_covered)
    project.lint = _kept_lint(ctx, _recorded_root(ctx), project)
    if project.lint != lint:
        notes.append(Action("ci", NOTE, None, _gradual_note(ctx, project)))
    return project, notes


def _ci(
    ctx: _Context,
    shared: _Workflows,
    lint_mode: tuple[str, list[str]],
    projects: list[str] | None,
    copilot: bool = False,
    *,
    asked: bool = False,
    advisory: bool = False,
) -> _CiResult:
    """`asked`: the github component runs now, so its Copilot wait may rewrite an unchanged workflow. `advisory`: the
    wait is advisory (review P10-D, change E)."""
    c = "ci"
    actions: list[Action] = []
    install, install_note = ci.install_command(ctx.root, poetry=_poetry_pin(ctx))
    listed = _listed_projects(ctx, projects)
    root_other, other_notes = _root_other(ctx, install, listed)
    actions += other_notes
    recorded_python = _recorded(ctx, standard.CI_WORKFLOW, "python")
    keep = _valid_python(recorded_python) and not (ctx.update and shared.python)  # update: requires-python
    python = [str(v) for v in recorded_python] if keep else shared.python  # type: ignore[union-attr]
    python_note = "" if python is not shared.python else shared.python_note
    # no Python project CI can install at the root (no pyproject.toml, or one without a project, a virtual uv workspace
    # included) and no Go, Rust or Node one: the listed projects' jobs only (ADR-20261207-7a95, change A)
    rootless = install is None and root_other is None
    python_root = install is not None
    root_node = any(p.path == "." and ci.KIND_STACKS.get(p.kind) == "node" for p in ctx.detection.projects)
    if rootless and not listed:
        sub = [p.path for p in ctx.detection.projects
               if p.path != "." and ci.coverable(ctx.root, p, ctx.detection.files)]  # fmt: skip
        # the root's own Node project has said why above
        reason = "the root's project gets no jobs" if root_node else install_note
        if sub:  # the services trial: say what to run (review P11-D02 point 1)
            reason += (f"; without a root project, CI covers the projects --projects lists: --projects {','.join(sub)} "
                       "gives them jobs and Dependabot, and --service-docs their own ADRs and spec")  # fmt: skip
        actions.append(Action(c, NOTE, None, f"{standard.CI_WORKFLOW} not written: {reason}"))
        return _CiResult(actions, None, False)
    if python_root and not python:
        actions.append(Action(c, NOTE, None, f"{standard.CI_WORKFLOW} not written: {install_note or python_note}"))
        return _CiResult(actions, None, False)
    lint, linters = lint_mode
    recorded_install = _recorded(ctx, standard.CI_WORKFLOW, "ci_install")
    if rootless:
        install, python, lint, linters, python_note = "", [], "ruff", [], ""
    elif root_other is not None:  # a Go, Rust or Node root (ADR-20261208-4d3b): its lint is its own
        install, python, lint, linters, python_note = "", [], root_other.lint, [], ""
    elif ci.valid_install(recorded_install) and ci.manager_of(str(recorded_install)) == ci.manager_of(str(install)):
        install = str(recorded_install)  # only the commands standard 1 writes (P4-F03), for the same manager
    else:
        install = _pip_tools(ctx, ".", str(install), lint, linters)
    python_listed = [p for p in listed if ci.stack_of(ctx.root, p) == "python"]
    checker, checker_pin, advisory_check, check_notes = _typecheck(ctx, (["."] if python_root else []) + python_listed)
    recorded_copilot = _recorded(ctx, standard.CI_WORKFLOW, "ci_copilot_review")
    recorded_wait = recorded_copilot == "true"  # a version 1 workflow recorded none: it doesn't wait
    recorded_advisory = recorded_wait and _recorded(ctx, standard.CI_WORKFLOW, "ci_copilot_advisory") == "true"
    if not asked and recorded_copilot in ("true", "false"):  # its own recorded flag: renders stay the recorded ones
        copilot, advisory = recorded_wait, recorded_advisory
    advisory = advisory and copilot
    # the github component asks for a rewrite only when the wait itself changes (review P5-F12): on, off or advisory
    changed = (copilot, advisory) != (recorded_wait, recorded_advisory)
    asked = asked and (changed or standard.CI_WORKFLOW not in (ctx.state.files() if ctx.state else {}))
    asked = asked or ctx.protected_given  # the branches it runs on and reads the rules of (Phase 9)
    asked = asked or ctx.typecheck is not None or ctx.typecheck_enforce  # change C
    project_actions, project_inputs = _project_inputs(ctx, listed, checker)
    if rootless and not project_inputs:  # no listed project gets jobs: nothing for ci-ok to wait for
        note = f"{standard.CI_WORKFLOW} not written: the root has no Python project, and no listed project gets jobs"
        return _CiResult([*project_actions, Action(c, NOTE, None, note)], None, False)
    seamspec = ctx.seamspec_pin or ci.seamspec_pin(ctx.state.tools.get("seamspec") if ctx.state else None)
    governance, governance_note = _command(ctx, shared, "governance_command")
    seamspec_project = (ctx.state.seamspec_project if ctx.state else None) or ""
    if seamspec_project and (python_root or seamspec_project not in python_listed):
        if not python_root and seamspec_project in listed:  # only a Python project installs (review P12-D01)
            kind = ci.stack_of(ctx.root, seamspec_project)
            stack = ci.stack_name(ctx.root, seamspec_project, kind) if kind else "not a Python"
            note = (f"[seamspec] project is {seamspec_project}, a {stack} project: the seamspec job installs only a "
                    "Python project, so it installs none")  # fmt: skip
            actions.append(Action(c, NOTE, None, note))
        elif not python_root:  # the root's own install serves SeamSpec when there is a root project
            actions.append(Action(c, NOTE, None, f"[seamspec] project is {seamspec_project}, which --projects doesn't "
                                                 "list: the seamspec job installs no project"))  # fmt: skip
        seamspec_project = ""
    inputs = ci.Inputs(shared.default_branch, install, python, lint, linters, governance, seamspec,
                       project_inputs, copilot, shared.protected, advisory, not rootless, checker, checker_pin,
                       advisory_check, seamspec_project=seamspec_project, root_other=root_other,
                       seamspec_node=_seamspec_node(ctx))  # fmt: skip
    if ctx.charts:
        pins = ctx.state.tools if ctx.state else {}
        inputs.charts = deploy.checks(ctx.charts)
        inputs.chart_tools = {
            tool: ci.chart_tool(tool, pins.get(tool), major=ctx.helm if tool == "helm" else None,
                                newest=ctx.update or ctx.charts_update)
            for tool in ci.CHART_TOOLS
        }  # fmt: skip
    checked = rebuild.workflow_inputs(inputs)
    before_run = (ctx.state.files().get(standard.CI_WORKFLOW) if ctx.state else None) or Record("", "", "")
    was = before_run.inputs or {}
    asked = asked or (ctx.deploying and any(was.get(k) != checked.get(k) for k in ("charts", *ci.CHART_TOOLS)))
    if checker and python_root:
        inputs.typecheck_add = checker not in ci.installed_dependencies(ctx.root, ".")
        inputs.typecheck_args = ci.typecheck_args(ctx.root, ".", checker)
    _check_job_names(inputs)
    render = ci.render_workflow(ctx.store, inputs)
    legacy = None
    if ctx.update and python_root:  # the workflow as recorded before this run, for an older record without inputs
        before = dataclasses.replace(ctx, update=False)
        old_python = [str(v) for v in recorded_python] if _valid_python(recorded_python) else python  # type: ignore[union-attr]
        _, old_projects = _project_inputs(before, listed)
        old_governance, _ = _command(before, shared, "governance_command")
        old_wait = recorded_wait if recorded_copilot in ("true", "false") else copilot
        old_advisory = recorded_advisory if recorded_copilot in ("true", "false") else advisory
        legacy = rebuild.workflow_inputs(ci.Inputs(shared.default_branch, install, old_python, lint, linters,
                                                   old_governance, seamspec, old_projects, old_wait,
                                                   copilot_advisory=old_advisory))  # fmt: skip
    workflow = _managed_file(
        ctx, c, standard.CI_WORKFLOW, ci.WORKFLOW, render=render, inputs=rebuild.workflow_inputs(inputs), legacy=legacy
    )
    workflow = _rewrite_if_asked(ctx, workflow, render, projects is not None or shared.with_governance or asked)
    if workflow.verb == CREATE and rootless:
        workflow.note = f"no root project: jobs for {', '.join(p.folder for p in project_inputs)}"
    elif workflow.verb == CREATE and root_other is not None:
        workflow.note = f"{ci.stack_name(ctx.root, '.', root_other.stack)} at the root; lint: {root_other.lint}"
    elif workflow.verb == CREATE:
        versions = f"{python[0]}–{python[-1]}" if len(python) > 1 else python[0]
        how = {"ruff": "ruff", "kept": ", ".join(linters) + " (kept)", "gradual": "ruff on changed files"}[lint]
        workflow.note = f"Python {versions}; lint: {how}"
    elif workflow.verb in (OUTDATED, CHANGED) and (projects is not None or shared.with_governance or asked):
        workflow.note += "; what you asked for (--projects, --with-governance, --typecheck) waits for it"
        if ctx.charts:
            workflow.note += ", and so do the charts' checks: swerepo update --only ci,deploy"
    actions.append(workflow)
    if python_root:
        actions += _settings(ctx, ".", lint)
    actions += project_actions
    for note in (python_note, f"governance job: {governance_note}" if governance_note else "", *check_notes):
        if note:
            actions.append(Action(c, NOTE, None, note))
    if checker and workflow.verb in WRITTEN:
        actions += _typecheck_notes(ctx, inputs)
    macos = [] if inputs.root else inputs.macos_jobs()  # each listed project's (Copilot on PR #46)
    if workflow.verb == CREATE and len(macos) > 2:  # review P11-D02 point 3
        actions.append(Action(c, NOTE, None, f"each push to {shared.default_branch} runs {len(macos)} macOS jobs, "
                                             "one per listed project"))  # fmt: skip
    missing = _missing_tools(ctx, ".", lint, linters) if python_root else ""
    before: list[str] = []
    adds: list[str] = []  # one step, one command a line: the root's, then each project's (trials after PR #41)
    if missing and workflow.verb == CREATE:
        actions.append(Action(c, NOTE, None, missing))
        adds.append(ci.tools_fix(ctx.root, ".", ci.missing_tools(ctx.root, ".", ci.tools_needed(lint, linters))))
    for project in project_inputs if workflow.verb == CREATE else []:  # each project's own jobs too (services trial)
        if project.stack != "python":  # the other stacks' tools come with their toolchains or package.json, not uv
            continue
        needed = ci.missing_tools(ctx.root, project.folder, ci.tools_needed(project.lint, project.linters))
        if needed:
            adds.append(ci.tools_fix(ctx.root, project.folder, needed))
    if adds:
        before.append("add the tools CI runs: " + "\n".join(adds))
    if workflow.verb == CREATE and root_other is not None and root_other.lint == "gradual":
        actions.append(Action(c, NOTE, None, _gradual_note(ctx, root_other)))
    elif workflow.verb == CREATE and python_root and lint == "gradual" and not ctx.detection.linters:
        note = ("lint: this codebase has never been linted, so ruff checks only the files each change touches; to "
                "check every file, fix the codebase in one pull request, then set lint = \"ruff\" under [values] in "
                ".swerepo.toml and run swerepo update --only ci,agents")  # fmt: skip
        actions.append(Action(c, NOTE, None, note))
    if workflow.verb == CREATE and rootless:  # locally, the locked rules need a root .venv with pytest (change A.7)
        actions.append(Action(c, NOTE, None, "no root project: run the locked rules locally with `uv venv && uv pip "
                                             "install pytest pytest-xdist`, then `seamspec verify --all`"))  # fmt: skip
    elif (workflow.verb == CREATE and python_root
          and not ci.project_has_tests(ctx.root, list(ctx.detection.files), ignore=ctx.listed)):  # fmt: skip
        note = ("no tests yet: the test job fails until there is one (pytest exits 5 when it collects none); write a "
                "real first test, never mask the job (docs/agents/prepare-pr.md)")  # fmt: skip
        actions.append(Action(c, NOTE, None, note))
        before.append("write a first test: the test job fails until there is one")
    if workflow.verb == CREATE and root_other is not None and _node_untested(ctx, root_other):
        before.append("write a first test: the test job fails until there is one")
    others = [w.path for w in ctx.detection.workflows if w.path != standard.CI_WORKFLOW]
    if workflow.verb == CREATE:  # the gap PR #9 found (ADR-20261123-4e40 point 8)
        actions.append(Action(c, NOTE, None, DEPENDENCY_GRAPH_NOTE))
    if others and workflow.verb == CREATE:
        audit = "uvx zizmor==1.32.0 --offline .github/workflows"
        note = f"workflow-audit also audits {', '.join(others)}: run `{audit}` before merging"
        actions.append(Action(c, NOTE, None, note))
    actions += _coverage_notes(ctx, listed)
    return _CiResult(actions, inputs, workflow.verb in WRITTEN, before)


def _node_untested(ctx: _Context, project: ci.Project) -> bool:
    """Whether the root's Node project's test job fails until somebody writes a test."""
    if project.stack != "node":
        return False
    files = ctx.detection.files
    if project.members:
        return not any(node.can_test(ctx.root, ci.NodeMember.from_line(m).folder, files) for m in project.members)
    return not node.passes_without_tests(ctx.root) and not node.has_tests(files, ignore=ctx.listed)


def _ci_pin_only(ctx: _Context) -> _CiResult | None:
    """ci brought along by the SeamSpec pin (ADR-20261124-cd64 point 8): the recorded workflow rebuilt from its recorded
    template and inputs with only `seamspec` moved, nothing else of ci (PR #20 review). None when no workflow is
    recorded, so none pins SeamSpec for SWERepo."""
    c, path = "ci", standard.CI_WORKFLOW
    record = ctx.state.files().get(path) if ctx.state else None
    if record is None or ctx.seamspec_pin is None:
        return None
    inputs = {**record.inputs, "seamspec": ctx.seamspec_pin} if record.inputs else None
    text = rebuild.rebuild(ctx.store, record.template, inputs) if inputs else None
    try:
        workflow = rebuild.workflow_from(inputs) if inputs and text is not None else None
    except (KeyError, ValueError, TypeError):
        workflow = None
    if inputs is None or text is None or workflow is None:
        note = f"{path}: its record can't rebuild it with the new SeamSpec pin; run `swerepo update --only ci` first"
        return _CiResult([Action(c, NOTE, None, note)], None, False)
    action = _managed_file(ctx, c, path, ci.WORKFLOW, render=(record.template, text), inputs=inputs)
    return _CiResult([action], workflow, action.verb in WRITTEN)


CONTACTS = ("github", "placeholder")  # or an email address the person types
_CONTACT_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def has_github_remote(root: Path) -> bool:
    """Whether `origin` is on github.com itself (the same anchored test as the github component; P5-F06)."""
    return github.repository(root) is not None


# a page on the web that says how to report one (an internal page, the organisation's policy): https only, nothing that
# would break the Markdown link or a terminal (ADR-20261204-6fe7)
_CONTACT_LINK = re.compile(r"^https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:[/?#][^\s<>()\[\]\"'`\\]*)?$")
CONTACT_HELP = (
    "SECURITY.md says how to report a vulnerability privately: 'github' (GitHub's private vulnerability reporting, "
    "no address published; public repositories only), an email address, a link to your organisation's page "
    "(https://…), or 'placeholder' to decide later."
)
PRIVATE_GITHUB = (
    "GitHub's private vulnerability reporting is only for public repositories, and this one is private: give an "
    "email address, a link (https://…), or 'placeholder'"
)


def contact_text(contact: str) -> str:
    """The reporting paragraph of SECURITY.md (ADR-20261122-a48e point 1, ADR-20261204-6fe7: a link too)."""
    if contact == "github":
        return (
            "Please report it privately through GitHub: on this repository's **Security** tab, choose "
            "**Report a vulnerability**."
        )
    if _CONTACT_LINK.fullmatch(contact):  # first: a link may hold an address (`?contact=security@example.com`, PR #37)
        return f"Please report it privately as described at <{contact}>."
    if _CONTACT_EMAIL.fullmatch(contact):
        return f"Please email {contact}."
    return (
        "_How to report a vulnerability privately is still to be decided: give an email address or a link here, or "
        "turn on GitHub's private vulnerability reporting (public repositories) and point to it._"
    )


def contact_problem(contact: str, private: bool | None) -> str | None:
    """Why an answer to the security contact question can't be used, or None: it must be `github`, `placeholder`, an
    email address or an https link, and `github` only where GitHub's private reporting exists (a public repository).
    The two words are taken in any case (`contact_word`)."""
    contact = contact_word(contact)
    if contact == "github":
        return PRIVATE_GITHUB if private is True else None
    if contact == "placeholder" or _CONTACT_EMAIL.fullmatch(contact) or _CONTACT_LINK.fullmatch(contact):
        return None
    if private is True:  # never suggest the answer the next line refuses (review P12-T04)
        return (f"'{contact}' isn't one of the answers. Give an email address, a link (https://…) or 'placeholder' "
                "('github' is only for public repositories)")  # fmt: skip
    login = " (the word itself, not a login)" if contact.lstrip("@") and " " not in contact else ""
    return (
        f"'{contact}' isn't one of the answers. Give 'github' for GitHub's private vulnerability reporting{login}, "
        "an email address, a link (https://…) or 'placeholder'"
    )  # the first trial (2026-12-09), finding 1


def contact_word(contact: str) -> str:
    """`github` and `placeholder` in any case (`GitHub`), as SECURITY.md takes them; anything else unchanged."""
    return contact.lower() if contact.lower() in ("github", "placeholder") else contact


def repository_private(root: Path) -> bool | None:
    """Whether the repository on GitHub is private: True, False, or None without a github.com remote, `gh`, a login,
    or an answer. GET only."""
    hub = github.GitHub.connect(root) if has_github_remote(root) else None
    if hub is None:
        return None
    try:
        private = hub.repo().get("private")
    except github.GitHubError:
        return None
    return private if isinstance(private, bool) else None


def contact_default(root: Path, private: bool | None) -> str:
    """The security contact when none is given: GitHub's private reporting on a public GitHub repository (or one whose
    visibility can't be read), else a placeholder (ADR-20261204-6fe7: never pointing a private repository at a form that
    doesn't exist there)."""
    return "github" if has_github_remote(root) and private is not True else "placeholder"


def _security(
    ctx: _Context, plan: Plan, shared: _Workflows, contact: str | None
) -> tuple[list[Action], tuple[str, str] | None]:
    """The component's actions, and the privacy workflow's SWERepo command and Python version when it is created,
    rewritten or current (to record), else None."""
    c = "security"
    actions: list[Action] = []
    policy = ctx.detection.documents.get("security")
    if policy or ctx.exists("SECURITY.md"):
        actions.append(Action(c, KEEP, policy or "SECURITY.md", "yours"))
    else:
        private = repository_private(ctx.root) if ctx.read_github and has_github_remote(ctx.root) else None
        chosen = contact if contact and not contact_problem(contact, private) else contact_default(ctx.root, private)
        action = _starter(ctx, c, "SECURITY.md", "security/policy", {**ctx.values, "contact": contact_text(chosen)})
        actions.append(action)
        if action.verb == CREATE:
            plan.security_contact = chosen
        if action.verb == CREATE and chosen == "github":  # until GitHub says otherwise (_github_apply, P8-T05)
            actions.append(Action(c, NOTE, None, PVR_NOTE))
            plan.by_hand.append(PVR_STEP)
    command, note = _command(ctx, shared, "privacy_command")
    written: tuple[str, str] | None = None
    if command:
        template = ctx.store.latest("security", "privacy-workflow")
        recorded_python = _recorded(ctx, standard.PRIVACY_WORKFLOW, "privacy_python")
        keep = recorded_python in KNOWN_PYTHONS and not (ctx.update and shared.python)  # P6-F06
        main = str(recorded_python) if keep else (shared.python or ci.DEFAULT_PYTHONS)[-1]
        values = {"default_branch": shared.default_branch, "push_branches": shared.push_branches, "python_main": main,
                  "swerepo": command}  # fmt: skip
        render = (template.id, template.render(values))
        legacy = None
        if ctx.update and recorded_python in KNOWN_PYTHONS:  # as recorded before this run (PR #18 review)
            old_command, _ = _command(dataclasses.replace(ctx, update=False), shared, "privacy_command")
            old = {"default_branch": shared.default_branch, "push_branches": shared.push_branches,
                   "python_main": str(recorded_python), "swerepo": old_command}  # fmt: skip
            legacy = rebuild.used(template, old)
        workflow = _managed_file(
            ctx,
            c,
            standard.PRIVACY_WORKFLOW,
            "security/privacy-workflow",
            render=render,
            inputs=rebuild.used(template, values),
            legacy=legacy,
        )
        workflow = _rewrite_if_asked(ctx, workflow, render, shared.with_governance or ctx.protected_given)
        actions.append(workflow)
        written = (command, main) if workflow.verb in WRITTEN else None
    else:
        actions.append(Action(c, NOTE, None, f"{standard.PRIVACY_WORKFLOW} not written: {note}"))
    fits = [v for v in ctx.store.versions("security", "gitignore") if v <= ci.gitignore_version(ctx.detection)]
    ignore = ctx.store.get(f"security/gitignore@{fits[-1]}") if fits else ctx.store.latest("security", "gitignore")
    ignore_render = (ignore.id, ignore.render(ctx.values))
    ignored = _managed_block(ctx, c, ".gitignore", "security/gitignore", render=ignore_render,
                             inputs=rebuild.used(ignore, ctx.values))  # fmt: skip
    actions.append(_rewrite_block_if_asked(ctx, ignored, ignore_render, ctx.projects_changed))  # review P12-D18.3
    recorded = ctx.state.privacy_allow_paths if ctx.state else []
    allowed = [path for path in ctx.allow_privacy if path not in recorded]  # what this run adds (change 2)
    # the .gitignore written here ignores Cargo's target/ from @3, and npm's node_modules/ from @4, so their untracked
    # files won't be committed (P12-D09)
    building = {"target", "node_modules"} & {line.rstrip("/") for line in ignore_render[1].splitlines()}
    hits = privacy.scan(ctx.root, [*recorded, *allowed], skip_untracked=frozenset(building))
    plan.privacy_allowed = allowed
    if hits:
        hint = privacy.how_to_clear(hits)
        message = f"privacy scan: {privacy.summary(hits)}: fix them before committing" + (f" ({hint})" if hint else "")
        plan.before_merge.append("clear the privacy findings: swerepo privacy")
        files = list(dict.fromkeys(hit.path for hit in hits))
        # offered in a terminal only when every finding is in a test file SWERepo can list as written (P8-S04)
        if ctx.terminal and all(privacy.test_path(f) and privacy.literal_path(f) for f in files):
            plan.privacy_offer, plan.privacy_kinds = files, privacy.kinds(hits)
    elif allowed:
        message = f"privacy scan: nothing found outside the {_count(len(allowed), 'file')} you allowed"
    else:
        message = "privacy scan: nothing found"
    actions.append(Action(c, NOTE, None, message))
    return actions, written


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


# --- github (ADR-20261123-4e40) --------------------------------------------------------------------------


MODE_MEANING = {
    "solo": "pull requests only, ci-ok required, Copilot review, threads resolved; no approval needed",
    "team": "solo's rules, plus one approval, stale approvals dismissed and code-owner review",
}


@dataclass
class _GitHubChoice:
    settings: github.Settings
    hub: github.GitHub | None
    ask_mode: bool  # neither given nor recorded: a terminal asks, with `settings.mode` as the default
    ask_owner: bool  # likewise for the code owner, with `settings.code_owner` (or none) as the default
    owner_none: bool = False  # the person said "none": no CODEOWNERS, and the repository owner isn't proposed
    owner_given: bool = False  # --code-owner (or its question) answered in this run
    owner_default: str = github.NO_OWNER  # what the code-owner question offers
    owner_note: str = ""  # what GitHub said about the owner given in this run, or that it couldn't be checked (P8-K)
    # the recorded owner is the question's example: nothing is written from it; the ruleset keeps its render (P8-K05)
    owner_example: bool = False
    ask_copilot: bool = False  # Copilot's review neither given nor recorded, before ruleset.json exists (change 4)
    copilot_note: str = ""  # what GitHub showed about Copilot code review, said in the plan (review P9-D, change 4)
    on_push_note: str = ""  # where Copilot's review on every push came from (review P9-D, change 3)


# What the plan says about Copilot code review when it was neither given nor recorded (review P9-D, change 4;
# P9-D07, P9-D12): found, not found, or GitHub couldn't tell
COPILOT_FOUND = "Copilot's review: on (Copilot code review is in use here; --no-copilot-review turns it off)"
COPILOT_NOT_FOUND = ("Copilot's review: off (no sign of Copilot code review here: no rule requests it and it reviewed "
                     "none of the last 30 pull requests; --copilot-review turns it on)")  # fmt: skip
COPILOT_UNKNOWN = ("Copilot's review: on (couldn't read GitHub to tell whether Copilot code review is available; "
                   "--no-copilot-review if your account or organisation doesn't have it)")  # fmt: skip
# Copilot reviewed recent pull requests, and nothing requests it (review P10-D, change E; P10-D01 point 5)
COPILOT_ADVISORY = (
    "Copilot reviewed recent pull requests but no rule asks for it: CI will wait only while a review is coming "
    "(advisory). --no-copilot-advisory makes every pull request wait for one."
)
COPILOT_ADVISORY_OFF = (  # the same detection with --no-copilot-advisory given (review P10-F06)
    "Copilot reviewed recent pull requests but no rule asks for it: with --no-copilot-advisory, every pull request "
    "waits for its review."
)


def _detect_copilot(hub: github.GitHub | None, protected: list[str]) -> tuple[bool, bool, str]:
    """Copilot's review when nothing gave or recorded it, before `ruleset.json` exists, as (on, advisory, note): the
    owner's four cases (review P10-D, change E; answer 7). Required with a rule or the settings read, and when GitHub
    couldn't tell (P9-D07 point 3, P9-D12); advisory when Copilot only reviewed; off when GitHub showed none."""
    kind = hub.copilot_kind(protected, own_ruleset=False) if hub is not None else None
    if kind == "advisory":
        return True, True, COPILOT_ADVISORY
    if kind == "off":
        return False, False, COPILOT_NOT_FOUND
    return True, False, COPILOT_FOUND if kind == "required" else COPILOT_UNKNOWN


def _review_on_push(
    ctx: _Context, hub: github.GitHub | None, mode: str, given: bool | None, roles: branches.Roles
) -> tuple[bool, str]:
    """Whether Copilot reviews every push (review P9-D, change 3; P9-D09): `--copilot-review-on-push` or its `--no-`,
    else what `.swerepo.toml` recorded from the committed ruleset, else the live rules on the protected branches when
    `ruleset.json` is first written (or `update` rebuilds one), else the mode: on in `team`, off in `solo`."""
    if given is not None:
        return given, ""
    recorded = ctx.state.github.get("copilot_review_on_push") if ctx.state else None
    if isinstance(recorded, bool):
        return recorded, ""
    if hub is not None and (ctx.update or not ctx.exists(github.RULESET_FILE)):
        try:
            if hub.copilot_on_push(roles.protected):
                return True, "Copilot reviews every push: on, as GitHub's rules here already ask"
        except github.GitHubError:
            pass
    return mode == "team", ""


def _github_choice(
    ctx: _Context,
    mode: str | None,
    code_owner: str | None,
    copilot_review: bool | None,
    review_on_push: bool | None = None,
    copilot_advisory: bool | None = None,
) -> _GitHubChoice:
    """The mode, code owner, Copilot review and the branches each ruleset protects: given now, else recorded, else
    the defaults (spec §12; Phase 9)."""
    state = ctx.state
    hub = github.GitHub.connect(ctx.root) if ctx.read_github else None
    owner_login, owner_type = ("", "")
    if hub is not None:
        try:
            owner_login, owner_type = hub.owner_login()
        except github.GitHubError:
            hub = None
    recorded_mode = state.mode if state else None
    chosen = mode or recorded_mode or ("team" if owner_type == "Organization" else "solo")
    if chosen not in ("solo", "team"):
        raise UsageError(f"--mode {chosen}: solo or team")
    refusal, owner_note = owner_check(hub, code_owner) if code_owner is not None else (None, "")
    if refusal:
        raise UsageError(f"--code-owner {code_owner}: {refusal}")
    recorded_owner = state.values.get("code_owner") if state else None
    owner_example = code_owner is None and github.example_owner(recorded_owner)
    given = code_owner if code_owner is not None else recorded_owner
    owner_none = given == github.NO_OWNER  # said once, kept: never replaced by the repository owner (P5-F04)
    owner = given if github.valid_owner(given) else None
    proposed = f"@{owner_login}" if owner_type == "User" and github.valid_owner(f"@{owner_login}") else None
    if owner is None and not owner_none and proposed:
        owner = proposed
    recorded_copilot = state.github.get("copilot_review") if state else None
    roles = branches.roles(ctx.default_branch, ctx.protected)
    if copilot_advisory and copilot_review is False:
        raise UsageError("--copilot-advisory needs Copilot's review: drop --no-copilot-review")
    recorded_advisory = state.github.get("copilot_advisory") is True if state else False
    ask_copilot, copilot_note = False, ""
    advisory = recorded_advisory  # what `.swerepo.toml` says; the committed ruleset decides later (P10-D01 point 3)
    if copilot_review is not None or copilot_advisory:
        copilot = copilot_review is not False  # --copilot-advisory alone turns Copilot's review on, advisory
    elif isinstance(recorded_copilot, bool) or ctx.exists(github.RULESET_FILE) or not ctx.read_github:
        copilot = recorded_copilot is not False  # once ruleset.json exists, it decides (P5-F10)
    else:
        copilot, advisory, copilot_note = _detect_copilot(hub, roles.protected)
        ask_copilot = True
    if copilot_advisory is not None:
        advisory = copilot_advisory
    advisory = advisory and copilot  # never advisory with Copilot's review off
    if copilot_note == COPILOT_ADVISORY and not advisory:
        copilot_note = COPILOT_ADVISORY_OFF
    extra = tuple(str(c) for c in (state.github.get("extra_required_checks") or [])) if state else ()
    ask_mode = mode is None and recorded_mode is None
    ask_owner = code_owner is None and (recorded_owner is None or owner_example)  # an example is asked again (P8-K05)
    on_push, on_push_note = _review_on_push(ctx, hub, chosen, review_on_push, roles)
    squash = tuple(github.ref(name, ctx.default_branch) for name in roles.squash)
    merge = tuple(github.ref(name, ctx.default_branch) for name in roles.merge)
    settings = github.Settings(chosen, owner, copilot, extra, ("squash", "merge") if merge else ("squash",),
                               delete_branch_on_merge=_delete_branch(ctx, hub), squash_refs=squash, merge_refs=merge,
                               review_on_push=on_push, copilot_advisory=advisory)  # fmt: skip
    default = (proposed or github.NO_OWNER) if owner_example else (settings.code_owner or github.NO_OWNER)
    return _GitHubChoice(settings, hub, ask_mode, ask_owner, owner_none, code_owner is not None, default, owner_note,
                         owner_example, ask_copilot, copilot_note, on_push_note)  # fmt: skip


def _delete_branch(ctx: _Context, hub: github.GitHub | None) -> bool:
    """Whether merged branches are deleted (review P8-R, change 2): the committed repo-settings.json's own value when
    it has one, else the live repository's, else GitHub's `false` for a new repository. The committed file stays the
    source of truth: the live setting is never read into it again (P8-R04)."""
    text = _kept_text(ctx, github.SETTINGS_FILE)
    if text is not None:
        try:
            committed = json.loads(text)
        except json.JSONDecodeError:
            committed = None
        value = committed.get("delete_branch_on_merge") if isinstance(committed, dict) else None
        return value if isinstance(value, bool) else False
    if hub is None:
        return False
    try:
        live = hub.repo().get("delete_branch_on_merge")
    except github.GitHubError:
        return False
    return live if isinstance(live, bool) else False


def owner_check(hub: github.GitHub | None, owner: str) -> tuple[str | None, str]:
    """(why the code owner given is refused, or None; a note for the plan, or "") for `--code-owner` and the terminal's
    answer (review P8-K): wrong syntax or the question's example always; with `gh`, an owner GitHub says can't be
    one. An owner without access yet, or one that couldn't be checked, is accepted with a note: offline, `check`
    looks it up once it can. Reads only."""
    if owner == github.NO_OWNER:
        return None, ""
    if not github.valid_owner(owner):
        return "a GitHub @login or @org/team, or none", ""
    if github.example_owner(owner):
        return "that's the question's example, not an owner: your GitHub @login, or an @org/team", ""
    if hub is None:
        return None, f"code owner {owner} not checked on GitHub (needs gh, logged in); swerepo check does once it can"
    verdict, reason = hub.owner_verdict(owner)
    if verdict == github.OWNER_WRONG:
        return reason, ""
    if verdict == github.OWNER_ACCESS:
        return None, f"code owner {owner}: {reason}"
    if verdict == github.OWNER_UNKNOWN:
        return None, f"code owner {owner} not checked on GitHub ({reason})"
    return None, ""


def code_owner_refusal(root: Path, owner: str) -> str | None:
    """Why the terminal's code-owner answer is refused, or None: `owner_check` with the repository's GitHub, so the
    question is asked again (review P8-K)."""
    hub = github.GitHub.connect(root)
    return owner_check(hub, owner.strip())[0]


@dataclass
class _SettingsFiles:
    """`ruleset.json` and `repo-settings.json` as this run leaves them, decided before the CI workflow so the
    workflow follows the ruleset (review P5-F10)."""

    actions: list[Action]
    rendered: dict[str, dict[str, Any] | None]  # what is applied: the committed file, or this run's build
    ruleset_verb: str  # CREATE, REWRITE or CURRENT: the ruleset holds this run's settings
    refused: set[str] = field(default_factory=set)  # files read but never applied (github.not_applicable)
    # Copilot's review is advisory: chosen or recorded so, and the ruleset as applied has no Copilot rule (P10-D01)
    advisory_chosen: bool = False

    @property
    def applicable(self) -> dict[str, dict[str, Any] | None]:
        """What may be sent to GitHub: the rendered files, without the refused ones."""
        return {name: None if name in self.refused else data for name, data in self.rendered.items()}

    @property
    def copilot_review(self) -> bool | None:
        """Whether Copilot reviews here, as the committed ruleset says: its Copilot rule means required; none, with
        advisory chosen or recorded, means advisory; none otherwise means off (review P10-D01 point 3)."""
        ruleset = self.rendered.get("ruleset")
        return github.has_copilot_review(ruleset) or self.advisory_chosen if isinstance(ruleset, dict) else None

    @property
    def copilot_advisory(self) -> bool | None:
        """Whether Copilot's review is advisory, as the committed ruleset and the choice say (P10-D01 point 3)."""
        ruleset = self.rendered.get("ruleset")
        return self.advisory_chosen and not github.has_copilot_review(ruleset) if isinstance(ruleset, dict) else None

    @property
    def mode(self) -> str | None:
        """The mode the ruleset applied in this run is in (review P5-F14)."""
        ruleset = self.rendered.get("ruleset")
        return github.ruleset_mode(ruleset) if isinstance(ruleset, dict) else None


def _flag(name: str, value: Any) -> str:
    """The flag a choice was given with: `--no-copilot-review` for Copilot review turned off (PR #11 review)."""
    if name in ("copilot_review", "copilot_review_on_push", "copilot_advisory"):
        flag = name.replace("_", "-")
        return f"--{flag}" if value else f"--no-{flag}"
    return f"--{name.replace('_', '-')}"


def _not_held(ruleset: object, settings: github.Settings, given: dict[str, Any]) -> list[str]:
    """The choices given in this run that a kept ruleset doesn't hold, as their flags: the plan asks the person to
    edit it only for those (found by dogfooding, ADR-20261123-4e40 point 6)."""
    if not isinstance(ruleset, dict):
        return [_flag(name, value) for name, value in given.items() if value is not None]
    lacking = []
    if given.get("mode") is not None and github.ruleset_mode(ruleset) != settings.mode:
        lacking.append("--mode")
    if given.get("copilot_review") is not None and github.has_copilot_review(ruleset) != settings.copilot_review:
        lacking.append(_flag("copilot_review", settings.copilot_review))
    advisory_given = given.get("copilot_advisory") is not None and settings.copilot_review
    if advisory_given and github.has_copilot_review(ruleset) != settings.copilot_rule:
        lacking.append(_flag("copilot_advisory", settings.copilot_advisory))
    on_push_given = given.get("copilot_review_on_push") is not None and settings.copilot_review
    if on_push_given and (_on_push(ruleset) is True) != settings.review_on_push:
        lacking.append(_flag("copilot_review_on_push", settings.review_on_push))
    if given.get("protected_branches") is not None and github.included(ruleset) != list(settings.squash_refs):
        lacking.append("--protected-branches")
    if given.get("code_owner") is not None:
        # The ruleset asks for code-owner review only in team mode, with a code owner named ("none" names nobody).
        # The mode is the one given, else the kept ruleset's own (PR #11 review).
        mode = settings.mode if given.get("mode") is not None else github.ruleset_mode(ruleset) or settings.mode
        wanted = mode == "team" and settings.code_owner is not None
        rules = [r for r in ruleset.get("rules") or [] if isinstance(r, dict) and r.get("type") == "pull_request"]
        held = bool(rules) and (rules[0].get("parameters") or {}).get("require_code_owner_review") is True
        if held != wanted:
            lacking.append("--code-owner")
    return lacking


def _kept_text(ctx: _Context, path: str) -> str | None:
    """A kept file's text, or None when it can't be read here: a link out of the repository is never read, and a
    missing or unreadable file has nothing to compare (PR #11 review)."""
    if not inside(ctx.root, ctx.root / path) or not ctx.exists(path):
        return None
    try:
        return ctx.read(path)
    except InitError:
        return None


def _owner_in_block(ctx: _Context, path: str, owner: str | None) -> bool:
    """Whether SWERepo's block in CODEOWNERS already names this owner on every governance line."""
    try:
        block = find_block(_kept_text(ctx, path) or "", style=comment_style(path))
    except BlockError:
        return False
    lines = [line.split() for line in (block.content if block else "").splitlines()]
    rules = [words for words in lines if words and not words[0].startswith("#")]
    return bool(owner) and bool(rules) and all(words[1:] == [owner] for words in rules)


def _settings_files(ctx: _Context, choice: _GitHubChoice, given: dict[str, Any]) -> _SettingsFiles:
    """The settings files: created when missing; an unchanged ruleset.json SWERepo wrote is rewritten when the person
    gives --mode, --code-owner or --copilot-review in this run (review P5-F10); otherwise the committed file is the
    source of truth and is what gets applied (P5-F02)."""
    c, actions = "github", []
    rendered: dict[str, dict[str, Any] | None] = {}
    refused: set[str] = set()
    ruleset_verb = KEEP
    release = bool(choice.settings.merge_refs)
    recorded = ctx.state.files() if ctx.state else {}
    names = [("ruleset", github.RULESET_FILE)]
    if release or ctx.exists(github.RELEASE_RULESET_FILE) or github.RELEASE_RULESET_FILE in recorded:
        names.append(("ruleset-release", github.RELEASE_RULESET_FILE))
    names.append(("repo-settings", github.SETTINGS_FILE))
    for name, path in names:
        if name == "ruleset-release" and not release:
            # its branches no longer named: kept, never applied or removed (review P9-D08 point 3)
            note = (f'no release branches now: kept and not applied; delete it, and the "{github.RELEASE_RULESET_NAME}"'
                    " ruleset on GitHub, by hand if you don't need them")  # fmt: skip
            actions.append(Action(c, KEEP, path, note))
            continue
        render = github.render(name, choice.settings)
        action = _managed_file(ctx, c, path, render[0], render=render, inputs=rebuild.github_inputs(choice.settings))
        if name == "repo-settings":  # merge commits allowed once there is a release branch (review P9-D, change 1)
            action = _rewrite_if_asked(ctx, action, render, ctx.protected_given)
        if name in github.RULESETS:
            explicit = any(value is not None for value in given.values())
            # ci-ok required again once swerepo-ci.yml can exist, or no longer (ADR-20261206-408d; review P10-T04)
            before = recorded.get(path)
            was = (before.inputs or {}).get("ci_ok", "true") if before is not None else None
            moved = was is not None and (was == "true") != choice.settings.ci_ok
            action = _rewrite_if_asked(ctx, action, render, explicit or moved)
            if moved and action.verb in (CHANGED, KEEP):
                action.note += f"; ci-ok {'can be required now' if choice.settings.ci_ok else 'has no workflow now'}: "
                action.note += "swerepo update brings it in"
            if name == "ruleset":
                ruleset_verb = action.verb
            if name == "ruleset" and action.verb in (CHANGED, KEEP, OUTDATED) and explicit and action.note != _OUTSIDE:
                try:
                    kept = json.loads(_kept_text(ctx, path) or "")
                except json.JSONDecodeError:
                    kept = None
                if lacking := _not_held(kept, choice.settings, given):
                    action.note += f"; what you gave ({', '.join(lacking)}) isn't in it: edit it yourself"
        actions.append(action)
        if action.verb in (CREATE, REWRITE):
            rendered[name] = json.loads(render[1])
            continue
        # update's merge is what gets written, compared and applied (P6-F01); otherwise the committed file
        text = action.content if action.verb == MERGE else (ctx.read(path) if ctx.exists(path) else None)
        try:
            committed = json.loads(text) if text is not None else None
        except json.JSONDecodeError:
            committed = None
        rendered[name] = committed if isinstance(committed, dict) else None
        if rendered[name] is None:
            actions.append(Action(c, NOTE, None, f"{path} isn't a JSON object: nothing applied from it"))
        elif problem := github.not_applicable(name, rendered[name]):
            refused.add(name)  # never sent: a renamed ruleset, or settings beyond merging (PR #10 review)
            actions.append(Action(c, NOTE, None, f"{path}: {problem}: nothing applied from it"))
    both = rendered.get("ruleset"), rendered.get("ruleset-release")
    if all(isinstance(data, dict) for data in both) and (twice := github.overlap(*both, ctx.default_branch)):
        # squash only and merge commits only leave GitHub no merge method there (P9-D08 point 3, P9-D11 point 1)
        refused.add("ruleset-release")
        note = (
            f"{github.RELEASE_RULESET_FILE} and {github.RULESET_FILE} both name {', '.join(twice)}: no merge "
            "method would be left there, so the release ruleset isn't applied; name each branch in one of them"
        )
        actions.append(Action(c, NOTE, None, note))
    return _SettingsFiles(actions, rendered, ruleset_verb, refused, choice.settings.copilot_advisory)


def _ci_workflow_here(ctx: _Context) -> bool:
    """Whether the repository has `swerepo-ci.yml`, or can have it (as `_ci` decides), whichever components this run
    applies: a project at its root CI installs, with Python versions to test, or, without one, a listed project that
    gets jobs (change A). Only a repository that can't gets a ruleset without `ci-ok`; any other waits for the
    workflow before its ruleset is applied (P8-S05)."""
    if ctx.exists(standard.CI_WORKFLOW):
        return True  # a record alone isn't: the workflow may be gone with the root project (review P10-T04)
    if ci.install_command(ctx.root, ".")[0] is None:  # a Go, Rust or Node root has jobs too (review P12-F01)
        root_other = _root_other(ctx, None, ctx.listed)[0] is not None
        return root_other or any(_gets_jobs(ctx, folder) for folder in ctx.listed)
    recorded = _recorded(ctx, standard.CI_WORKFLOW, "python")
    return bool(ci.python_versions(ctx.detection)[0] or _valid_python(recorded))


def _gets_jobs(ctx: _Context, folder: str) -> bool:
    """Whether a listed project gets CI jobs, as `_project_inputs` decides: its recorded inputs while the workflow is
    recorded, else CI can install it and it names Python versions to test."""
    if not ci.valid_folder(folder) or not inside(ctx.root, ctx.root / folder):
        return False
    recorded = ctx.state.project_inputs if ctx.state and standard.CI_WORKFLOW in ctx.state.files() else {}
    if folder in recorded and ci.Project.from_inputs(folder, recorded[folder]) is not None:
        return True
    stack = ci.stack_of(ctx.root, folder)
    if stack in ("go", "rust"):  # `_project_inputs` gives each its jobs (review P12-F01)
        return True
    if stack == "node":
        return node.read(ctx.root, folder, ctx.detection.files).manager is not None
    python = ci.python_versions(detect(ctx.root / folder))[0]
    return ci.install_command(ctx.root, folder)[0] is not None and bool(python)


def _copilot_instructions(ctx: _Context) -> Action:
    """What Copilot looks for in a review: it moves with the listed projects and with the charts."""
    path, template = ".github/copilot-instructions.md", "github/copilot-instructions"
    asked, render = ctx.projects_changed or ctx.charts_changed, _latest(ctx, template)
    if ctx.exists(path) and not (ctx.state and path in ctx.state.files()):
        return _rewrite_block_if_asked(ctx, _managed_block(ctx, "github", path, template), render, asked)
    return _rewrite_if_asked(ctx, _managed_file(ctx, "github", path, template), render, asked)


def _github(ctx: _Context, choice: _GitHubChoice, plan: Plan, files: _SettingsFiles) -> list[Action]:
    c, settings = "github", choice.settings
    shown = files.mode if files.ruleset_verb not in (CREATE, REWRITE) and files.mode else settings.mode
    source = " (from the committed ruleset.json)" if shown != settings.mode or files.ruleset_verb == KEEP else ""
    meaning = MODE_MEANING[shown]
    ruleset = files.applicable.get("ruleset")  # the ruleset as applied says what is required (review P10-T04)
    checks = github.required_checks(ruleset) if isinstance(ruleset, dict) else None
    if checks is None:
        checks = [*(["ci-ok"] if settings.ci_ok else []), *settings.extra_checks]
    if "ci-ok" not in checks:
        why = "since there's no swerepo-ci.yml" if not settings.ci_ok else "as the committed ruleset has it"
        said = f"{', '.join(checks)} required, no ci-ok {why}" if checks else f"no required check, {why}"
        meaning = meaning.replace("ci-ok required", said)
    note = f"mode: {shown} ({meaning}){source}"
    actions = [Action(c, NOTE, None, note), *files.actions]
    settings_file = next((a for a in files.actions if a.path == github.SETTINGS_FILE), None)
    if settings_file is not None and settings_file.verb == CREATE:  # adopted from GitHub (review P8-R, change 2)
        source = "as GitHub has it now" if choice.hub is not None else "GitHub's default for a new repository"
        if settings.delete_branch_on_merge:
            why = f"merge settings delete a pull request's branch once it merges, {source}; to keep them"
        else:
            why = f"merge settings keep a pull request's branch once it merges, {source}; to delete them"
        value = "false" if settings.delete_branch_on_merge else "true"
        actions.append(Action(c, NOTE, None, f'{why}, set "delete_branch_on_merge": {value} in {github.SETTINGS_FILE}'))
    rendered = files.applicable
    actions.append(_copilot_instructions(ctx))
    # other projects listed than recorded: Dependabot and the template's test command move with them (P10-T09)
    render, dependabot_inputs = _dependabot_file(ctx)
    dependabot = _managed_file(ctx, c, ".github/dependabot.yml", "github/dependabot", render=render,
                               inputs=dependabot_inputs)  # fmt: skip
    actions.append(_rewrite_if_asked(ctx, dependabot, render, ctx.projects_changed))
    existing_template = ctx.detection.documents.get("pr_template")
    if existing_template and not (ctx.state and existing_template in ctx.state.files()):  # SWERepo's own: compared
        actions.append(Action(c, KEEP, existing_template, "yours"))
    else:
        test = (ctx.values.get("test_lines") or "uv run pytest").splitlines()[0]  # never empty (review P10-T01)
        values = {**ctx.values, "test_command": test}
        template = ctx.store.latest("github", "pr-template")
        render = (template.id, template.render(values))
        path, inputs = ".github/pull_request_template.md", rebuild.used(template, values)
        action = _managed_file(ctx, c, path, "github/pr-template", render=render, inputs=inputs)
        actions.append(_rewrite_if_asked(ctx, action, render, ctx.projects_changed))
    if any(p.is_file() for p in (ctx.root / ".github/ISSUE_TEMPLATE").glob("*")):
        actions.append(Action(c, KEEP, ".github/ISSUE_TEMPLATE", "yours"))
    else:
        for name, kind in (("bug", "issue-bug"), ("feature", "issue-feature")):
            actions.append(_starter(ctx, c, f".github/ISSUE_TEMPLATE/{name}.md", f"github/{kind}", ctx.values))
    if choice.owner_note:
        actions.append(Action(c, NOTE, None, choice.owner_note))
    for note in (choice.copilot_note, choice.on_push_note):  # review P9-D, changes 3 and 4
        if note and files.ruleset_verb in (CREATE, REWRITE):
            actions.append(Action(c, NOTE, None, note))
    if choice.owner_example and settings.code_owner:  # nothing written from the question's example (P8-K05)
        note = (f"the recorded code owner {settings.code_owner} is the code-owner question's example, not an owner: "
                "swerepo init --only github --code-owner …")  # fmt: skip
        actions.append(Action(c, NOTE, None, note))
    elif settings.code_owner:
        path = ctx.detection.documents.get("codeowners") or github.CODEOWNERS
        template = ctx.store.latest("github", "codeowners")
        lines = github.codeowners_lines(settings.code_owner)
        render = (template.id, template.render({"lines": lines}))
        block = _managed_block(ctx, c, path, "github/codeowners", render=render, inputs={"lines": lines})
        block = _rewrite_block_if_asked(ctx, block, render, choice.owner_given)
        kept = block.verb in (CHANGED, KEEP, OUTDATED)
        kept = kept and block.note != _OUTSIDE  # a link out of the repository is kept, never read (PR #11 review)
        if kept and choice.owner_given and not _owner_in_block(ctx, path, settings.code_owner):
            block.note += "; the code owner you gave isn't in it: edit it yourself"
        actions.append(block)
    elif choice.owner_none:
        actions.append(Action(c, NOTE, None, "CODEOWNERS not written: no code owner, as you chose"))
    else:
        note = "CODEOWNERS not written: name the code owner (--code-owner @login or @org/team)"
        actions.append(Action(c, NOTE, None, note))
    actions += _github_apply(ctx, choice, rendered, plan)
    return actions


def _where(kind: str, wanted: dict[str, Any], default: str) -> str:
    """Where a ruleset applies, for the plan: "the default branch" as v0.1 said it, else its branches by name."""
    refs = github.included(wanted)
    if kind == "ruleset" and refs == [github.DEFAULT_REF]:
        return "the default branch"
    names = [github.ref_branch(name, default) or name for name in refs]
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else (names[0] if names else "no branch")


def _ruleset_apply(
    ctx: _Context,
    plan: Plan,
    hub: github.GitHub,
    kind: str,
    wanted: dict[str, Any] | None,
    live: dict[str, Any] | None,
    live_branch: str,
) -> list[Action]:
    """One ruleset, `swerepo` or `swerepo-release`, compared with GitHub's and planned (review P9-D01). One that
    requires `ci-ok` protects only the branches `swerepo-ci.yml` with its `ci-ok` job is on: it waits while none is
    ready, and is sent with its branches cut to the ready ones while some still wait. The default branch waiting
    while another is protected is a note, not a step: in some teams' flow nothing merges into it (P9-D answer 5). Never
    cut, though (review P9-F01): a branch whose state can't be read holds the whole ruleset, and a branch GitHub
    already protects stays in it."""
    c, name = "github", github.RULESETS[kind][0]
    if wanted is None:
        return []
    actions: list[Action] = []
    sent, wait = wanted, ""
    if github.requires_ci_ok(wanted):  # only a ruleset that needs ci-ok waits (P8-S05)
        ready, waiting = hub.readiness(wanted, live_branch)
        unknown = [why for _, status, why in waiting if status == github.CANT_TELL]
        kept = github.kept_refs(waiting, live, live_branch) if ready and waiting else []
        if unknown:
            wait = unknown[0]
        elif not ready:
            wait = waiting[0][2] if waiting else "it names no branch"
        elif kept is None:  # a pattern on GitHub that can't be read: never narrowed away from a branch (PR #33 review)
            wait = f'can\'t tell which branches the "{name}" ruleset on GitHub protects now'
        elif waiting:
            sent = github.narrowed(wanted, ready + kept)
            for ref, _, why in waiting:
                branch = github.ref_branch(ref, live_branch) or ref
                if ref in kept:
                    note = (f'ruleset "{name}" keeps protecting {branch}, where pull requests can\'t merge until '
                            f"swerepo-ci.yml's ci-ok job is back ({why})")  # fmt: skip
                else:
                    note = f'ruleset "{name}" protects {branch} once swerepo-ci.yml is there ({why})'
                actions.append(Action(c, NOTE, None, note))
    if kind == "ruleset":
        plan.github_wait = wait
    else:
        plan.github_wait_release = wait
    changes = github.ruleset_differences(sent, live) if live else ["new"]
    where = _where(kind, sent if not wait else wanted, live_branch)
    if changes:
        what = "create" if live is None else "update: " + ", ".join(github.ruleset_changes(changes))
        actions.append(_held(ctx, plan, kind, sent, f'ruleset "{name}" on {where} ({what})', wait=wait))
    else:
        actions.append(Action(c, CURRENT, None, f'ruleset "{name}" on GitHub'))
    return actions


def _github_apply(
    ctx: _Context, choice: _GitHubChoice, rendered: dict[str, dict[str, Any] | None], plan: Plan
) -> list[Action]:
    """The ruleset, merge settings and Dependabot's switches to apply through gh, compared with what GitHub has now
    (read-only). The ruleset alone waits while it requires `ci-ok` and `swerepo-ci.yml` with its `ci-ok` job isn't on
    the branch yet: applied before, it would lock every pull request (review P8-S, changes 3 and 7). Merge settings
    and Dependabot can't block a pull request, so they are offered in the same run (review P8-R, change 1)."""
    c, hub = "github", choice.hub
    plan.github_remote = hub.slug if hub is not None else github.repository(ctx.root)
    if hub is None:
        if plan.github_remote is None:
            note = "ruleset and merge settings: waiting: no GitHub repository yet"
        else:  # on GitHub, but gh is missing or not logged in (PR #10 review)
            note = "ruleset and merge settings: waiting: gh isn't installed or logged in (gh auth login)"
        return [Action(c, WAITING, None, note)]
    plan.github_slug = hub.slug
    actions = []
    roles = branches.roles(ctx.default_branch, ctx.protected)
    try:
        live_rulesets = {kind: hub.find_ruleset(github.RULESETS[kind][0]) for kind in github.RULESETS
                         if kind == "ruleset" or kind in rendered}  # fmt: skip
        live_repo = hub.repo()
    except github.GitHubError as error:
        explained = github.explain(error)
        plan.github_refused = explained
        return [Action(c, NOTE, None, f"can't read GitHub's settings ({explained.text()}): nothing applied")]
    live_ruleset = live_rulesets["ruleset"]
    wanted, settings = rendered["ruleset"], rendered["repo-settings"]
    plan.github_compared = wanted is not None and settings is not None
    live_branch = str(live_repo.get("default_branch") or "")
    if not branches.plain(live_branch):  # never used unchecked, in a request or a message (review P8-S13)
        live_branch = ""
    plan.github_live_branch = live_branch
    plan.not_admin = (live_repo.get("permissions") or {}).get("admin") is False
    recorded = ctx.state.values.get("default_branch") if ctx.state else None
    if mismatch := branches.default_branch(ctx.root, recorded, live_branch).note:  # review P8-S08
        actions.append(Action(c, NOTE, None, mismatch))
    # what CI's copilot-review asks: the active rules of every protected branch, which leave out a disabled or
    # evaluate-only ruleset (review P8-C07) and one that excludes the branch (PR #24 review); if GitHub won't say, the
    # ruleset's own answer
    try:
        live_copilot = any(hub.branch_requests_copilot(name) for name in [live_branch, *roles.others])
    except github.GitHubError:
        active = isinstance(live_ruleset, dict) and live_ruleset.get("enforcement") == "active"
        live_copilot = active and github.has_copilot_review(live_ruleset)
    plan.copilot_unrequested = wanted is not None and github.has_copilot_review(wanted) and not live_copilot
    if roles.merge:
        try:
            plan.copilot_on_release = hub.branch_requests_copilot(roles.merge[0])
        except github.GitHubError:
            plan.copilot_on_release = False  # can't tell: the step to ask by hand stays, harmless if not needed
    organisation, clashes, org_rules = _organisation(plan, hub, roles, rendered)
    actions += organisation
    for kind in [kind for kind in github.RULESETS if kind in rendered]:
        if kind in clashes:  # never asked about or sent: no merge method would be left (change D.2)
            plan.github_left.pop(kind, None)
            continue
        actions += _ruleset_apply(ctx, plan, hub, kind, rendered[kind], live_rulesets.get(kind), live_branch)
    settings_changes = github.settings_differences(settings, live_repo) if settings is not None else []
    if settings_changes and settings is not None:
        actions.append(_held(ctx, plan, "settings", settings, "merge settings (" + ", ".join(settings_changes) + ")"))
    elif settings is not None:
        actions.append(Action(c, CURRENT, None, "merge settings on GitHub"))
    actions += _dependabot(ctx, plan, hub)
    actions += _security_settings(ctx, plan, hub, live_repo)
    actions += _codeql(ctx, plan, hub, org_rules)
    try:
        graph = live_repo.get("private") is True or hub.dependency_graph()
        plan.dependency_graph_read = True
    except github.GitHubError:
        graph = True  # can't tell: check says so; the plan doesn't guess
    if not graph:
        # Dependabot alerts turn the graph on with them (the owner's check, 2026-11-27): said so when they're planned
        alerts = any(a.component == c and "Dependabot alerts: turn on" in (a.note or "") for a in actions)
        planned = "it comes on with the Dependabot alerts planned above"  # review P8-T, change 5
        how = planned if alerts else "turn it on in Settings → Advanced Security"
        actions.append(Action(c, NOTE, None, f"GitHub's dependency graph is off: dependency-review needs it; {how}"))
        if not alerts:  # nothing in this run turns it on: the person's step (review P8-S15)
            plan.by_hand.append("turn on GitHub's dependency graph (Settings → Advanced Security)")
    if plan.not_admin and (plan.github_apply or plan.github_held):  # a role may still allow it (P10-D02 point 1)
        actions.append(Action(c, NOTE, None, NOT_ADMIN))
    return actions


def _organisation(
    plan: Plan, hub: github.GitHub, roles: branches.Roles, rendered: dict[str, Any]
) -> tuple[list[Action], set[str], list[dict[str, Any]]]:
    """The organisation's rules on each protected branch, read with `rules/branches/<branch>` (cached, one GET per
    branch; review P10-D, change D.2): shown, never managed. A ruleset of SWERepo's that would leave one of its
    branches with no merge method beside the organisation's is refused before asking (`github.ruleset.clash`). Also
    returns every active rule read, for CodeQL. A branch whose rules can't be read shows nothing (P10-D02 point 3)."""
    c = "github"
    actions: list[Action] = []
    targets = {"ruleset": list(roles.squash), "ruleset-release": list(roles.merge)}
    read: dict[str, list[dict[str, Any]]] = {}
    for branch in dict.fromkeys(name for names in targets.values() for name in names):
        try:
            read[branch] = hub.branch_rules(branch)
        except github.GitHubError:
            read[branch] = []
    for branch, rules in read.items():
        theirs = github.organisation_rules(rules)
        if not theirs:
            continue
        actions.append(Action(c, NOTE, None, f"organisation rules on {branch}: {github.describe_rules(theirs)} "
                                             "(shown, not managed)"))  # fmt: skip
        approvals = max((int((r.get("parameters") or {}).get("required_approving_review_count") or 0)
                         for r in theirs if r.get("type") == "pull_request"), default=0)  # fmt: skip
        mode = github.ruleset_mode(rendered["ruleset"]) if isinstance(rendered.get("ruleset"), dict) else None
        if approvals and mode == "solo":
            actions.append(Action(c, NOTE, None, f"the organisation requires {approvals} approval(s) on {branch}: it "
                                                 "applies in solo mode too"))  # fmt: skip
    clashes: set[str] = set()
    for kind, names in targets.items():
        wanted = rendered.get(kind)
        if not isinstance(wanted, dict):
            continue
        mine = github.ruleset_methods(wanted)
        for branch in names:
            theirs = github.organisation_methods(read.get(branch, []))
            if theirs & mine:
                continue
            name, path = github.RULESETS[kind]
            cause = (f'ruleset "{name}" allows {" or ".join(sorted(mine))} on {branch}, and the organisation allows '
                     f"only {' or '.join(sorted(theirs)) or 'no method'}: no merge method would be left")  # fmt: skip
            step = (f"set allowed_merge_methods in {path} to a method the organisation allows, in a pull request, "
                    "then run swerepo init --only github")  # fmt: skip
            actions.append(Action(c, NOTE, None, f"{cause}: not applied; {step}"))
            if plan.github_refused is None:
                plan.github_refused = github.Explained("clash", cause, step, False)
            plan.by_hand.append(step)
            clashes.add(kind)
            break
    return actions, clashes, [rule for rules in read.values() for rule in rules]


def _codeql(ctx: _Context, plan: Plan, hub: github.GitHub, rules: list[dict[str, Any]]) -> list[Action]:
    """CodeQL's default setup, offered after its own yes (review P10-D, change D.3; P10-D05 point 3) only when an
    active rule on a protected branch requires CodeQL, no workflow runs `codeql-action` already, and GitHub says the
    default setup isn't configured and has a language to scan. Can't tell offers nothing."""
    if not github.requires_codeql(rules) or github.runs_codeql(ctx.root):
        return []
    try:
        setup = hub.codeql_setup()
    except github.GitHubError:
        return []
    if setup.get("state") != "not-configured" or not setup.get("languages"):
        return []
    what = f"CodeQL's default setup: turn on (PATCH repos/{hub.slug}/code-scanning/default-setup; a rule requires it)"
    return [_held(ctx, plan, "codeql", {"state": "configured"}, what)]


NOT_ADMIN = ("GitHub says you're not an admin here: it may refuse these settings (a repository admin, or a role that "
             "can edit rules, can apply them)")  # fmt: skip


PVR_NOTE = "turn on GitHub's private vulnerability reporting in the repository's security settings"
PVR_STEP = "turn on private vulnerability reporting (Settings → Advanced Security)"


# What SECURITY.md says when it sends reports to GitHub's private vulnerability reporting (review P9-D13)
GITHUB_REPORTING = ("Report a vulnerability", "/security/advisories")


def _reports_to_github(ctx: _Context, plan: Plan) -> bool:
    """Whether vulnerabilities are reported through GitHub here (review P9-D13 point 2): the contact SECURITY.md was
    written with in this run, else what SECURITY.md on disk points to, else (no SECURITY.md yet) yes."""
    if plan.security_contact is not None:
        return plan.security_contact == "github"
    path = ctx.detection.documents.get("security") or "SECURITY.md"
    text = _kept_text(ctx, path)
    if text is None:
        return not ctx.exists(path)
    return any(sign in text for sign in GITHUB_REPORTING)


def _security_on(ctx: _Context, plan: Plan) -> bool:
    """Whether the security component's settings on GitHub are read and asked about: when this run sets up `security`,
    or `.swerepo.toml` records it and `--no-security` doesn't leave it out (review P9-D13 point 1, P9-F04). So
    `swerepo init --only github` asks on a repository set up with `security`, and never on one set up without it."""
    if "security" in plan.components:
        return True
    return ctx.state is not None and "security" in ctx.state.components and "security" not in ctx.skip


def _security_settings(ctx: _Context, plan: Plan, hub: github.GitHub, live_repo: dict[str, Any]) -> list[Action]:
    """Private vulnerability reporting, and secret scanning with push protection: read from GitHub, and each one that
    is off asked like Dependabot's switches (review P9-D, change 5; P9-D04, P9-D13). Push protection only once secret
    scanning is on or planned. GitHub's answer replaces the note `_security` wrote without it; can't tell leaves things
    as they were."""
    if not _security_on(ctx, plan):
        return []
    actions: list[Action] = []
    pvr: bool | None = None  # whether it is off: None when GitHub can't say or it doesn't apply here
    if live_repo.get("private") is True:
        pvr = False  # a public-repository feature: nothing to turn on
    elif not _reports_to_github(ctx, plan):
        pvr = None  # SECURITY.md names another contact: never turned on unasked (P9-D13)
    else:
        try:
            answer = hub.get(f"repos/{hub.slug}/private-vulnerability-reporting")
            enabled = answer.get("enabled") if isinstance(answer, dict) else None
            pvr = (not enabled) if isinstance(enabled, bool) else None
        except github.GitHubError:
            pvr = None
    if pvr is not None:  # GitHub's answer replaces the note written without it
        # in place: the caller is in the middle of `plan.actions += …` (a new list would be lost)
        plan.actions[:] = [a for a in plan.actions if not (a.verb == NOTE and a.note == PVR_NOTE)]
        plan.by_hand[:] = [step for step in plan.by_hand if step != PVR_STEP]
        if pvr:
            what = f"private vulnerability reporting: turn on (PUT repos/{hub.slug}/private-vulnerability-reporting)"
            actions.append(_held(ctx, plan, "private_reporting", {}, what, component="security"))
    analysis = live_repo.get("security_and_analysis") or {}
    keys = tuple(github.SECRET_SCANNING)
    states = {key: (analysis.get(key) or {}).get("status") for key in keys} if isinstance(analysis, dict) else {}
    if not states or None in states.values():  # only an admin is shown them
        return actions
    plan.secret_scanning_on = states["secret_scanning"] == "enabled"
    for key, label in github.SECRET_SCANNING.items():
        if states[key] == "enabled":
            continue
        if key == "secret_scanning_push_protection" and not (
            plan.secret_scanning_on or "secret_scanning" in plan.github_apply or "secret_scanning" in plan.github_left
        ):
            continue  # nothing to protect pushes with: never sent on its own (P9-D04 point 1)
        what = f"{label}: turn on (PATCH repos/{hub.slug}, security_and_analysis.{key})"
        actions.append(_held(ctx, plan, key, {}, what, component="security"))
    return actions


_PIP_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile")


def _pip_files(folder: Path) -> bool:
    return any((folder / name).is_file() for name in _PIP_FILES) or any(folder.glob("requirements*.txt"))


def _dependabot_folders(ctx: _Context) -> dict[str, list[str]]:
    """Each ecosystem's folders for Dependabot (review P10-D03 point 2, P10-D13 point 2; ADR-20261208-4d3b, change C).
    Python: with no listed project, what 0.2.0 wrote, `uv` with a root `uv.lock`, else `pip`, on `/` (a root with Go
    or Rust and no Python file gets none); with listed projects, a folder with a `uv.lock` is `uv`, a member of a uv
    workspace is its workspace's folder, and one with Python's other files (`pyproject.toml`, `setup.py`,
    `setup.cfg`, `Pipfile`, `requirements*.txt`) is `pip`; `/` only when the root has that ecosystem's files. Go:
    each module, the root's and each listed one. Rust: the root with a `Cargo.toml`, and each listed crate, a Cargo
    workspace's member as its workspace's folder (one `Cargo.lock`), each folder once (review P12-D24 point 3). npm and
    pnpm: the same, a workspace once at its root, with or without a lock file; yarn and bun get none, and nor does a
    root `package.json` that only holds tools (ADR-20261226-1e88, change D)."""
    root, files = ctx.root, ctx.detection.files
    folders: dict[str, list[str]] = {name: [] for name in github.ALL_ECOSYSTEMS}

    def add(ecosystem: str, folder: str) -> None:
        where = "/" if folder == "." else f"/{folder}"
        if where not in folders[ecosystem]:
            folders[ecosystem].append(where)

    root_uv = (root / "uv.lock").is_file()
    other = [name for name in ("go.mod", "Cargo.toml") if (root / name).is_file()]
    if (root / node.MANIFEST).is_file() and not node.only_tools(root, files):
        other.append(node.MANIFEST)
    if root_uv:
        add("uv", ".")
    elif _pip_files(root) or not (other or ctx.listed):  # no manifest at all: pip on `/`, as 0.2.0 wrote
        add("pip", ".")
    if "go.mod" in other:
        add("gomod", ".")
    if "Cargo.toml" in other:
        add("cargo", ".")
    if node.MANIFEST in other and node.manager(root, ".", files)[0] is not None:
        add("npm", ".")
    for project in ctx.listed:
        folder = root / project
        stack = ci.stack_of(root, project)
        if stack == "go":
            add("gomod", project)
        elif stack == "rust":
            add("cargo", ci.cargo_workspace(root, project) or project)
        elif stack == "node":
            if node.manager(root, project, files)[0] is not None:
                add("npm", node.workspace_of(root, project) or project)
        elif (folder / "uv.lock").is_file():
            add("uv", project)
        elif (workspace := ci.workspace_root(root, folder)) is not None and (workspace / "uv.lock").is_file():
            add("uv", workspace.relative_to(root).as_posix() or ".")  # its workspace's lock (P10-F04)
        elif _pip_files(folder):
            add("pip", project)
    return folders


def _dependabot_file(ctx: _Context) -> tuple[tuple[str, str], dict[str, str]]:
    """`.github/dependabot.yml`'s render and inputs: `github/dependabot@2` while one Python entry on `/` says it all,
    as 0.2.0 wrote it (so a single project's file never churns), `github/dependabot@3` built in code for Python's
    other shapes, `@4` only with a Go or Rust folder (ADR-20261208-4d3b, change C), and `@5` only with an npm or pnpm
    one (ADR-20261226-1e88, change D)."""
    folders = _dependabot_folders(ctx)
    if folders["npm"]:
        return (github.DEPENDABOT_V5, github.dependabot_v5(folders)), rebuild.dependabot_inputs(folders, npm=True)
    if folders["gomod"] or folders["cargo"]:
        return (github.DEPENDABOT_V4, github.dependabot_v4(folders)), rebuild.dependabot_inputs(folders, every=True)
    python = [(name, listed) for name, listed in folders.items() if listed]
    if len(python) == 1 and python[0][1] == ["/"]:
        template = ctx.store.get(f"{github.DEPENDABOT_TEMPLATE}@{github.PYTHON_DEPENDABOT}")
        inputs = {"python_ecosystem": python[0][0]}
        return (template.id, template.render(inputs)), inputs
    return (github.DEPENDABOT_V3, github.dependabot_v3(folders)), rebuild.dependabot_inputs(folders)


def _dependabot(ctx: _Context, plan: Plan, hub: github.GitHub) -> list[Action]:
    """Dependabot alerts and security updates (review P8-S, change 4): read first, and each one that is off is shown
    and asked like the ruleset. One GitHub can't say about (a 404 to someone who isn't an admin) is a note, and the
    reminder names the Settings path."""
    actions = []
    alerts = github.UNKNOWN
    for name, label in github.DEPENDABOT_NAMES.items():  # alerts first: security updates need them on
        try:
            now = hub.dependabot(name)
        except github.GitHubError:
            now = github.UNKNOWN
        if name == "alerts":
            alerts = now
            plan.dependabot_alerts_on = now == github.ON
        if now == github.ON:
            actions.append(Action("github", CURRENT, None, f"{label} on GitHub"))
        elif name == "security_updates" and now == github.OFF and alerts == github.UNKNOWN:
            # GitHub refuses them while alerts are off, and whether they are on can't be told: they wait for the
            # alerts, never sent on a guess (Copilot on PR #26)
            note = f"{label}: waits for Dependabot alerts (can't tell whether they're on)"
            actions.append(Action("github", WAITING, None, note))
        elif now == github.OFF:
            what = f"{label}: turn on (PUT repos/{hub.slug}/{github.DEPENDABOT[name]})"
            actions.append(_held(ctx, plan, name, {}, what))
        else:
            plan.dependabot_unknown.append(name)
            note = f"{label}: can't tell (needs admin access): an admin turns it on in {github.DEPENDABOT_SETTINGS}"
            actions.append(Action("github", NOTE, None, note))
            plan.by_hand.append(f"have an admin turn on {label} ({github.DEPENDABOT_SETTINGS})")
    return actions


HELD = "needs --apply-github, or a terminal: swerepo init --only github"


def _held(
    ctx: _Context, plan: Plan, name: str, data: dict[str, Any], what: str, *, wait: str = "", component: str = "github"
) -> Action:
    """A GitHub change: the ruleset waits while `swerepo-ci.yml` isn't on the branch (`--apply-github` included,
    review P8-S change 3; only the ruleset, review P8-R change 1); otherwise planned for applying when asked for
    (`--apply-github`, or a terminal that shows it and asks first), else held, so `--yes` alone never changes GitHub
    (ADR-20261125-5f22 point 5)."""
    if wait:  # a ruleset while swerepo-ci.yml with ci-ok is on none of its branches (review P9-D01)
        plan.github_left[name] = "after"
        return Action(component, WAITING, None, f"{what}: waiting: {wait}")
    if ctx.apply_github:
        plan.github_apply[name] = data
        return Action(component, APPLY, None, what)
    plan.github_held = True
    plan.github_left[name] = "now"
    return Action(component, WAITING, None, f"{what}: {HELD}")


def apply_github(plan: Plan, root: Path, which: list[str]) -> list[str]:
    """Apply the GitHub changes the person said yes to ("ruleset", "settings", "alerts", "security_updates"). Returns
    what was done, one line each. Called once per yes (review P10-D09 point 2), in GitHub's order. A refusal is
    explained (`github.explain`) and recorded on the plan; after one that would refuse the rest too (rights, GitHub
    Free, single sign-on) nothing more is sent in this run (`github_stopped`), and the run still ends with the pull
    request's command and "What's left" (P10-D09 point 1). Nothing is recorded: `[github] applied` is no longer
    written (review P8-S06)."""
    hub = plan.github_hub or github.GitHub.connect(root)
    if hub is None or hub.slug != plan.github_slug:
        raise InitError("GitHub isn't reachable as it was when the plan was made: nothing applied; run init again")
    plan.github_hub = hub
    done: list[str] = []
    if plan.github_stopped:
        for name in which:
            if name in plan.github_apply:
                plan.github_left[name] = "now"
        return done
    for kind, (name, _) in github.RULESETS.items():
        if kind in which and kind in plan.github_apply:
            try:
                how = hub.apply_ruleset(plan.github_apply[kind], kind)
            except github.GitHubError as error:
                done.append(_refused(plan, kind, f'ruleset "{name}"', error))
                if plan.github_stopped:
                    return done
                continue
            done.append(f'ruleset "{name}" {how}')
            plan.github_done.append(kind)
            sent = plan.github_apply[kind]
            if isinstance(sent, dict) and sent.get("enforcement") == "active" and github.has_copilot_review(sent):
                plan.copilot_unrequested = False  # the rule is on GitHub now: no note (review P10-D, change B.4)
    if "settings" in which and "settings" in plan.github_apply:
        try:
            hub.apply_settings(plan.github_apply["settings"])
            done.append("merge settings applied")
            plan.github_done.append("settings")
        except github.GitHubError as error:
            done.append(_refused(plan, "settings", "merge settings", error))
            if plan.github_stopped:
                return done
    # Alerts first, then security updates: GitHub refuses security updates while alerts are off (422 "Vulnerability
    # alerts must be enabled …"), and turns the dependency graph on with the alerts (the owner's check, 2026-11-27)
    alerts_on = plan.dependabot_alerts_on  # read as on when the plan was made, or turned on below (Copilot on PR #26)
    for name, label in github.DEPENDABOT_NAMES.items():
        if name not in which or name not in plan.github_apply:
            continue
        if name == "security_updates" and not alerts_on:  # never sent: GitHub would refuse it (422)
            done.append(f"{label} not turned on: Dependabot alerts must be on first")
            plan.by_hand.append(f"turn on Dependabot alerts, then {label} ({github.DEPENDABOT_SETTINGS})")
            continue
        try:
            hub.enable_dependabot(name)
            done.append(f"{label} turned on" + (", and the dependency graph with them" if name == "alerts" else ""))
            plan.github_done.append(name)
            alerts_on = alerts_on or name == "alerts"
            plan.dependabot_alerts_on = alerts_on  # the next yes, sent on its own, knows (P10-D09 point 2)
        except github.GitHubError as error:
            if error.status == 422 and github.ALERTS_FIRST in str(error):  # alerts first, not a refusal
                done.append(f"{label} not turned on: Dependabot alerts must be on first")
                plan.by_hand.append(f"turn on Dependabot alerts, then {label} ({github.DEPENDABOT_SETTINGS})")
            elif _stops(plan, error):
                done.append(_refused(plan, name, label, error))
                return done
            elif error.status in (403, 404, 422):  # a policy, a plan or a permission: the person's step now
                done.append(f"{label} not turned on (GitHub said: {error})")
                plan.by_hand.append(f"turn on {label} ({github.DEPENDABOT_SETTINGS})")
            else:  # no answer, or a 5xx: not a refusal (review P8-S, Gemini's answer 3)
                done.append(f"GitHub didn't answer turning on {label} ({error}): run swerepo init --only github again")
                plan.github_incomplete = True  # the reminder keeps the GitHub step (review P8-S11)
                plan.github_left[name] = "now"
    done += _apply_security(plan, hub, which)
    if "codeql" in which and "codeql" in plan.github_apply and not plan.github_stopped:
        try:
            hub.enable_codeql()
            done.append("CodeQL's default setup: GitHub started turning it on")
            plan.github_done.append("codeql")
        except github.GitHubError as error:
            done.append(_refused(plan, "codeql", "CodeQL's default setup", error))
    return done


def _stops(plan: Plan, error: github.GitHubError) -> bool:
    """Whether a Dependabot or security refusal would refuse every other write too: GitHub Free, single sign-on, or
    missing rights (never "Not Found" alone, which GitHub also answers for a feature the plan lacks)."""
    explained = github.explain(error)
    return explained.stops and not plan.github_stopped


def _refused(plan: Plan, name: str, label: str, error: github.GitHubError) -> str:
    """A refused or unanswered GitHub write, in plain words (review P10-D09 point 1): recorded for the exit code and
    "What's left", never raised past the pull request's command."""
    if error.status not in (403, 404, 422) and github.FREE not in str(error) and "saml" not in str(error).lower():
        plan.github_incomplete = True  # no answer, or a 5xx: not a refusal; another run may go through
        plan.github_left[name] = "now"
        return f"GitHub didn't answer applying {label} ({error}): run swerepo init --only github again"
    explained = github.explain(error, write=True)
    if explained.kind == "organisation":
        return f"{label}: {explained.text()}"
    if plan.github_refused is None:
        plan.github_refused = explained
    plan.github_write_refused = True
    if explained.stops:
        plan.github_stopped = True
    plan.by_hand.append(explained.text())
    return f"{label} not applied: {explained.text()}"


SECURITY_SWITCHES = {"private_reporting": "private vulnerability reporting", **github.SECRET_SCANNING}
SECURITY_SETTINGS = "Settings → Advanced Security"


def _apply_security(plan: Plan, hub: github.GitHub, which: list[str]) -> list[str]:
    """Private vulnerability reporting, secret scanning, then push protection, each said yes to (review P9-D, change
    5): push protection only once secret scanning is on. A 403, 404 or 422 (a plan, a policy, a permission) is the
    person's step; no answer or a 5xx keeps the GitHub step for another run (P9-D04 point 2)."""
    done: list[str] = []
    scanning = plan.secret_scanning_on
    for name, label in SECURITY_SWITCHES.items():
        if name not in which or name not in plan.github_apply:
            continue
        if name == "secret_scanning_push_protection" and not scanning:  # never sent: GitHub would refuse it
            done.append(f"{label} not turned on: secret scanning must be on first")
            plan.by_hand.append(f"turn on secret scanning, then {label} ({SECURITY_SETTINGS})")
            continue
        try:
            if name == "private_reporting":
                hub.enable_private_reporting()
            else:
                hub.enable_security(name)
            done.append(f"{label} turned on")
            plan.github_done.append(name)
            scanning = scanning or name == "secret_scanning"
            plan.secret_scanning_on = scanning
        except github.GitHubError as error:
            if _stops(plan, error):
                done.append(_refused(plan, name, label, error))
                return done
            if github.explain(error, write=True).kind == "organisation":  # a note, never a failure (change D.1)
                done.append(f"{label}: set by your organisation: nothing to do here")
            elif error.status in (403, 404, 422):
                done.append(f"{label} not turned on (GitHub said: {error})")
                plan.by_hand.append(f"turn on {label} ({SECURITY_SETTINGS})")
            else:
                done.append(f"GitHub didn't answer turning on {label} ({error}): run swerepo init --only github again")
                plan.github_incomplete = True
                plan.github_left[name] = "now"
    return done


def _load_quietly(root: Path) -> State | None:
    """`.swerepo.toml`, or None when there is none or it can't be read (make_plan reports that itself)."""
    try:
        return State.load(root.resolve())
    except StateError:
        return None


def _has_commits(root: Path) -> bool:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", "HEAD"],
            capture_output=True, check=False, timeout=60,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


# --- seamspec (ADR-20261124-cd64) ----------------------------------------------------------------------


def _seamspec_basis(ctx: _Context) -> list[str]:
    """The editors SeamSpec was set up with: `[seamspec] hosts` once recorded; before that, the editors recorded for
    `agents`, or else those detected, as `seamspec init` was given them."""
    assert ctx.state is not None
    if ctx.state.seamspec_hosts is not None:
        return ctx.state.seamspec_hosts
    return ssc.own_hosts(ctx.state.hosts if ctx.state.hosts_chosen else list(ctx.detection.hosts))


def _seamspec(
    ctx: _Context, plan: Plan, components: list[str], shared: _Workflows | None, hosts: list[str], adr_dir: str
) -> list[Action]:
    """SeamSpec set up through its own command in the person's terminal, its own workflow when one is needed, and the
    hygiene rules proposed or adopted. Runs nothing: `apply_seamspec` does, after the files are written."""
    c, ledger = "seamspec", ssc.Ledger.read(ctx.root)
    plan.seamspec_set_up = ledger.set_up
    chosen = {*components, *(ctx.state.components if ctx.state else [])}
    for name, rule_id in ctx.adopt.items():
        if name not in ssc.HYGIENE:
            raise UsageError(f"--adopt {name}: not a hygiene rule ({', '.join(ssc.HYGIENE)})")
        rule = ledger.rules.get(rule_id)
        if rule is None or rule.status != "LOCKED":
            raise UsageError(f"--adopt {name}={rule_id}: not a locked SeamSpec rule here")
    found = ssc.command()
    installed = ssc.installed_version(ctx.root) if found else None
    plan.seamspec_installed = installed
    pin = ctx.seamspec_pin or ci.seamspec_pin(ctx.state.tools.get("seamspec") if ctx.state else None)
    actions: list[Action] = []
    run_args = None
    if not ledger.set_up:
        run_args = ssc.init_args(first=True, ci="ci" in chosen, hosts=hosts)
    elif ctx.update and ctx.state is not None and ssc.newer(installed, ctx.state.seamspec_initialised):
        # a newer SeamSpec than `seamspec init` last ran with: refresh its blocks, plugin and host files, also when an
        # earlier `update --yes` already moved the CI pin (review P7-F07)
        run_args = ssc.init_args(first=False, ci="ci" in chosen, hosts=hosts)
    elif ctx.state is not None and set(ssc.own_hosts(hosts)) - set(_seamspec_basis(ctx)):
        # an editor SeamSpec hasn't set up yet (--editors): it sets it up too (P8-A01, P8-A08, PR #23 review)
        run_args = ssc.init_args(first=False, ci="ci" in chosen, hosts=hosts)
    elif ssc.pytest_ini_missing(ctx.root):
        # the runner turned on by hand (ADR-20261208-445f's steps): only `seamspec init` writes the pytest.ini its
        # command reads (review P12-T01)
        run_args = ssc.init_args(first=False, ci="ci" in chosen, hosts=hosts)
    if not ledger.set_up:
        actions += [Action(c, NOTE, None, note) for note in _vitest_notes(ctx)]
    if run_args is not None:
        plan.seamspec_hosts = ssc.own_hosts(hosts)
        shown = " ".join(["seamspec", *run_args])
        if found is None:
            note = f"SeamSpec isn't installed: uv tool install seamspec=={pin}, then run swerepo init again"
            actions.append(Action(c, WAITING, None, note))
        elif ctx.terminal:
            plan.seamspec_run = run_args
            actions.append(Action(c, RUN, None, f"{shown} (in this terminal: SeamSpec asks its own questions)"))
        else:
            actions.append(Action(c, WAITING, None, f"run it in a terminal: {shown} (SeamSpec asks for your consent)"))
    elif ledger.set_up and found is None:
        note = f"SeamSpec isn't installed on this machine: uv tool install seamspec=={pin} (its steps wait)"
        actions.append(Action(c, WAITING, None, note))
    set_up = ledger.set_up or plan.seamspec_run is not None  # SeamSpec there, or set up in this run
    ready = (ledger.set_up and found is not None) or plan.seamspec_run is not None  # its commands can run too
    recorded = ctx.state is not None and ssc.WORKFLOW in ctx.state.files()  # written before: kept up to date (PR #20)
    if set_up and ("ci" not in chosen or ledger.mode == "strict" or recorded):  # nothing else runs the rules, or ...
        actions += _seamspec_workflow(ctx, plan, shared)
    elif ctx.exists(ssc.WORKFLOW) and ssc.unpinned(ctx.read(ssc.WORKFLOW)):  # SeamSpec's own, from `--ci` (P7-F06)
        note = f"{ssc.WORKFLOW}: actions not pinned to commits, so the workflow audit fails; pin them, or delete it"
        actions.append(Action(c, NOTE, None, note))
    if ledger.mode == "strict" and ctx.exists(github.CODEOWNERS):
        team = bool(ctx.state and ctx.state.mode == "team")
        for problem in ssc.codeowners_problems(ctx.read(github.CODEOWNERS)):
            why = " (in team mode this blocks merges)" if team else ""
            actions.append(Action(c, NOTE, None, f"{github.CODEOWNERS}: {problem}{why}"))
    adopted = {**(ctx.state.seamspec_adopted if ctx.state else {}), **ctx.adopt}
    no_runner = ready and ssc.runner_left_out(ctx.root)
    when = None  # what a rule waits for before it can be proposed
    if not ready:
        when = "seamspec is installed here" if ledger.set_up else "SeamSpec is set up"
    elif no_runner:
        when = "SeamSpec has a pytest runner"
    for rule in ssc.HYGIENE.values():
        if rule.component not in chosen or not _hygiene_applies(ctx, plan, rule.name, adr_dir):
            continue
        status, rule_id = ledger.hygiene(rule.name, adopted)
        label = f"hygiene/{rule.name}"
        older = ledger.older(rule) if status == "locked" else None
        why = _outgrown(ctx, plan, rule.name, older[2]) if older else None
        if older and why and older[1] is not None and older[1].status == "PROPOSED":
            note = f"{label}: @{rule.version} ({older[1].id}) waiting for your review, to replace {older[0]} ({why})"
            actions.append(Action(c, KEEP, None, note))
        elif older and why and older[1] is None and when is None:  # PR #40 review: a supersede the person approves
            plan.seamspec_propose.append(rule.name)
            plan.seamspec_replace[rule.name] = (older[0], why)
            actions.append(Action(c, PROPOSE, None, f"{label}@{rule.version}: to replace {older[0]} ({why})"))
        elif older and why and older[1] is None:
            plan.seamspec_no_runner += [rule.name] if no_runner else []
            actions.append(Action(c, WAITING, None, f"{label}@{rule.version}: to replace {older[0]} once {when}"))
        elif status in ("locked", "adopted"):
            verb = ADOPT if rule.name in ctx.adopt else CURRENT
            actions.append(Action(c, verb, None, f"{label}: {status} ({rule_id})"))
        elif status == "proposed":
            actions.append(Action(c, KEEP, None, f"{label}: proposed ({rule_id}), waiting for your review"))
        elif status == "declined":
            actions.append(Action(c, KEEP, None, f"{label}: you declined it ({rule_id}): not proposed again"))
        elif status == "adopted-not-locked":
            note = f"{label}: [seamspec.adopted] names {rule_id}, which isn't a locked rule here"
            actions.append(Action(c, NOTE, None, note))
        elif when is not None:
            plan.seamspec_no_runner += [rule.name] if no_runner else []
            actions.append(Action(c, WAITING, None, f"{label}: proposed once {when}"))
        else:
            plan.seamspec_propose.append(rule.name)
            if ctx.terminal and ledger.locked():
                plan.seamspec_ask.append(rule.name)  # does a locked rule of the repository's own cover it?
            actions.append(Action(c, PROPOSE, None, f"{label}: {rule.title}"))
    if plan.seamspec_no_runner:  # the plan promised them (Phase 14's trial on GitHub)
        actions.append(Action(c, NOTE, None, f"{ssc.NO_RUNNER}: nothing is proposed until it has one"))
    plan.seamspec_locked = [(rule.id, rule.title) for rule in ledger.locked()]
    if ready and not ssc.safe_target(ctx.root, ssc.EARNED_SPEC):
        actions.append(Action(c, NOTE, ssc.EARNED_SPEC, "a link, or out of the repository: SWERepo doesn't write it"))
    elif ready and ledger.set_up and not plan.seamspec_propose and plan.seamspec_run is None:
        current = ssc.run_read(["spec", "--check", ssc.EARNED_SPEC], ctx.root)
        if not ctx.exists(ssc.EARNED_SPEC) or (current is not None and current.returncode != 0):
            plan.seamspec_spec = True
            actions.append(Action(c, RUN, ssc.EARNED_SPEC, "seamspec spec --out: the rules approved so far"))
    elif ready:
        plan.seamspec_spec = True  # written after the proposals, and after the review if the person takes it
    if ctx.update and ledger.set_up and installed:  # what `-u --seamspec` reports (ADR-20261124-cd64 point 8)
        actions.append(Action(c, NOTE, None, f"SeamSpec {installed} installed; CI pins {pin}; to upgrade it yourself: "
                                             "uv tool install seamspec@latest"))  # fmt: skip
        plan.seamspec_doctor = True
    return actions


def _deploy_choice(
    ctx: _Context, charts: dict[str, str] | None, paths: dict[str, str], not_deployed: list[str], alone: bool = False
) -> _Deploy:
    """Which projects are deployed after this run, and with which chart (ADR-20261223-8c26, change D.2 to D.4): the
    recorded ones, those `--charts` or a terminal named, and outside `update` those whose chart is there to be found.
    With an answer given, the rest are recorded as not deployed, unless one has a chart nobody named; `alone`: the
    answer is only about the projects it names (`add service`), and the rest stay as they are."""
    c, state = "deploy", ctx.state
    deployable = deploy.projects(ctx.root, ctx.listed, ctx.shared, ctx.detection.files, ctx.not_covered)
    for project in charts or {}:
        if project in ctx.shared:
            raise UsageError(f"--charts: {project} is a shared package, which its services deploy with them")
        if project not in deployable:
            why = "the root has no project of its own" if project == "." else f"{project} isn't a listed project"
            raise UsageError(f"--charts: {why}" + ("" if project == "." else ": name it in --projects too"))
    recorded = state.charts if state else {}
    kept = {project: chart for project, chart in recorded.items() if project in deployable}
    result = _Deploy(dict(kept), [p for p in (state.not_deployed if state else []) if p not in (charts or {})])
    for project in recorded:
        if project not in kept:
            result.actions.append(Action(c, NOTE, None, f"{deploy.named(project)} is no longer a listed project: its "
                                                        "chart is no longer recorded (the files stay)"))  # fmt: skip
    for project, chart in kept.items():
        if why := deploy.problem(ctx.root, project, chart):
            raise InitError(f"{FILE_NAME}: {why}")
    folders = deploy.chart_folders(ctx.root, ctx.detection.files)
    found = deploy.find(folders, deployable, _project_name(ctx.root), [chart.path for chart in recorded.values()])
    unclear = []
    for project, kind in (charts or {}).items():
        if project in kept:
            result.charts[project] = dataclasses.replace(kept[project], kind=kind)
            continue
        path = paths.get(project) or found[project].one
        new = deploy.starter_folder(project)
        if path in folders:
            result.charts[project] = _adopted(result, project, str(path), kind)
        elif found[project].unclear and path != new:
            unclear.append(project)
        elif why := deploy.in_the_way(ctx.root, project):  # a library chart, one among tests: never written into
            raise UsageError(why)
        else:
            result.charts[project] = Chart(new, kind, True)
            result.starters.append(project)
    result.not_deployed += [p for p in not_deployed if p in deployable and p not in result.not_deployed]
    left = [p for p in deployable if p not in result.charts and p not in result.not_deployed and p not in unclear]
    if (
        ctx.terminal and not paths
    ):  # --charts in a terminal: only which chart is a project's own, where that isn't clear
        result.ask = {p: ((charts or {})[p], found[p]) for p in unclear}
    if charts is not None and not alone:
        rest = [p for p in left if not found[p].matches]
        result.not_deployed += rest
        if rest:
            names = ", ".join(deploy.named(p) for p in rest)
            result.actions.append(Action(c, NOTE, None, f"recorded as not deployed: {names}"))
    elif not ctx.update and not alone:
        if ctx.terminal:
            result.ask = {p: (_asked_kind(ctx, p, found[p], deployable), found[p]) for p in left}
        for project in left:
            if path := found[project].one:
                result.charts[project] = _adopted(result, project, path, deploy.kind_of(ctx.root, path))
    for project in deployable:
        if project not in result.charts and project not in result.not_deployed:
            result.undecided.append(project)
            result.actions.append(Action(c, NOTE, None, _undecided(project, found[project])))
    return result


def _usable_charts(ctx: _Context, recorded: dict[str, Chart]) -> dict[str, Chart]:
    """The recorded charts, for a run without the deploy component: what it renders (CI, AGENTS.md) names them too."""
    for project, chart in recorded.items():
        if why := deploy.problem(ctx.root, project, chart):
            raise InitError(f"{FILE_NAME}: {why}")
    return dict(recorded)


def _asked_kind(ctx: _Context, project: str, found: deploy.Found, deployable: list[str]) -> str:
    """What Enter answers for a project: its own chart's kind; a service; and nothing for a root beside services."""
    if found.one:
        return deploy.kind_of(ctx.root, found.one)
    return "none" if project == "." and len(deployable) > 1 and not found.matches else deploy.kind_by_name(project)


def _adopted(result: _Deploy, project: str, path: str, kind: str) -> Chart:
    note = f"the chart of {deploy.named(project)} ({kind}); its problems are warnings until enforce = true"
    result.actions.append(Action("deploy", ADOPT, path, note))
    return Chart(path, kind, False)


def _undecided(project: str, found: deploy.Found) -> str:
    """How to say whether a project is deployed, or which chart is its own."""
    if found.unclear:
        could = ", ".join(found.matches or found.others)
        line = f'[deploy.charts."{project}"] with path = "<folder>" and kind = "service" or "cron"'
        return (f"{deploy.named(project)}: which chart is its own ({could})? Run swerepo init --only deploy in a "
                f"terminal, or record it in {FILE_NAME}: {line}")  # fmt: skip
    return (f"{deploy.named(project)}: deployed or not? swerepo init --charts {project} (or {project}=cron for a "
            f"scheduled job), or add it to not_deployed under [deploy] in {FILE_NAME}")  # fmt: skip


def _deploy(ctx: _Context, plan: Plan, chosen: _Deploy) -> list[Action]:
    """The starter charts, the team's from then on, and what was adopted (ADR-20261223-8c26, change D.4)."""
    c, actions = "deploy", list(chosen.actions)
    if chosen.charts:
        actions.append(_managed_file(ctx, c, deploy.KUBE_LINTER, "deploy/kube-linter"))
    names = _telemetry_names(ctx)
    for project in chosen.starters:
        chart = chosen.charts[project]
        service_name = names.get(project) or ctx.values["project"]
        chart_name = deploy.chart_name(service_name)
        title = f"The {chart_name} {'scheduled job' if chart.kind == deploy.CRON else 'service'}"
        values = {"chart": chart_name, "title": title, "service_name": json.dumps(service_name)}
        for name, template in deploy.STARTER_FILES[chart.kind]:
            actions.append(_starter(ctx, c, f"{chart.path}/{name}", template, values))
    if chosen.starters:
        files = ", ".join(f"{chosen.charts[project].path}/values.yaml" for project in chosen.starters)
        kinds = {chosen.charts[project].kind for project in chosen.starters}
        what = ["the image", *(["a service's port and health paths"] if deploy.SERVICE in kinds else []),
                *(["a scheduled job's schedule"] if deploy.CRON in kinds else [])]  # fmt: skip
        plan.before_merge.append(f'set what only you know in each new chart, marked "change me" ({", ".join(what)}): '
                                 f"{files}")  # fmt: skip
    return actions


def _readable(root: Path, path: str) -> str | None:
    """A file of the person's, as written (line endings kept), or None: missing, a link, out of the repository, or
    unreadable. Never read through a link (review P8-R03)."""
    target = root / path
    if target.is_symlink() or not inside(root, target) or not target.is_file():
        return None
    try:
        return read_exact(target, errors="surrogateescape")
    except OSError:
        return None


def _ruff_exclusion(ctx: _Context, plan: Plan) -> list[Action]:
    """Change 3 (review P8-R, P8-R03): where SeamSpec is set up, or is set up in this run, and the project's own ruff
    settings don't skip `.seamspec`, the exclusion is planned, never asked; it runs after SeamSpec's setup, only if
    still needed (`apply_exclusion`). One that can't be added by one inserted line or item is the person's to add."""
    if ctx.update or not ((ctx.root / ssc.CONFIG).is_file() or plan.seamspec_run is not None):
        return []
    status, source = ci.ruff_seamspec(lambda path: _readable(ctx.root, path))
    if status != "missing" or source is None:
        return []
    text = _readable(ctx.root, source)
    where = "[tool.ruff]" if source == "pyproject.toml" else source
    if text is None or ci.exclude_seamspec(text, source) is None:
        note = f"{source}: ruff would touch locked SeamSpec tests: add {ci.SEAMSPEC_ENTRY} to extend-exclude in {where}"
        plan.by_hand.append(f"add {ci.SEAMSPEC_ENTRY} to ruff's extend-exclude ({source})")
        return [Action("ci", NOTE, None, note)]
    plan.ruff_exclusion, plan.ruff_before = source, text
    note = f".seamspec added to {where}'s extend-exclude after SeamSpec's setup, if it's still needed"
    return [Action("ci", EXCLUDE, source, note)]


def apply_exclusion(plan: Plan, root: Path) -> list[str]:
    """Change 3: after SeamSpec's setup, `.seamspec` added to the project's own ruff settings by one inserted line or
    item, every other byte kept (review P8-R03), only where SeamSpec is set up and ruff still doesn't skip it
    (SeamSpec may add it itself). Read again here: SWERepo's own block may have been added to the same file."""
    if plan.ruff_exclusion is None:
        return []
    root, source = root.resolve(), plan.ruff_exclusion
    entry = f"add {ci.SEAMSPEC_ENTRY} to ruff's extend-exclude ({source}) yourself"
    if not (root / ssc.CONFIG).is_file():
        return ["ruff: .seamspec not excluded, since SeamSpec isn't set up (swerepo init again once it is)"]
    status, found = ci.ruff_seamspec(lambda path: _readable(root, path))
    if status == "excluded":
        return [f"ruff already skips .seamspec ({found})"]
    if status != "missing" or found != source:
        return [f"ruff: {entry}"]
    text = _readable(root, source)
    # only the bytes the plan read, or those with this run's own block appended at the end (review P8-R14)
    block = next((a for a in plan.actions if a.path == source and a.verb == ADD_BLOCK and a.content), None)
    expected = {plan.ruff_before}
    if plan.ruff_before is not None and block is not None:
        expected.add(append_block(plan.ruff_before, block.content or "", source))
    if text is None or text not in expected:
        return [f"ruff: {source} changed while init ran: {entry}"]
    edited = ci.exclude_seamspec(text, source)
    if edited is None:
        return [f"ruff: {entry}"]
    try:
        with (root / source).open("w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
            handle.write(edited)
    except OSError as error:
        return [f"ruff: {source} not written ({error.strerror or type(error).__name__}): {entry}"]
    return [f"ruff now skips .seamspec ({source}, extend-exclude)"]


def _indexed_services(ctx: _Context, plan: Plan) -> list[str]:
    """The listed projects' ADR folders the adr-index rule covers as this run leaves them (P10-D11): a project's own
    folder only with an index (P10-F02)."""
    services = list(_service_adr_dirs(ctx, plan).values())
    own = {folder for project in ctx.listed for folder, is_own in [_project_adr_dir(ctx, project)] if is_own}
    return ssc.indexed_services(ctx.root, services, own)


def _outgrown(ctx: _Context, plan: Plan, name: str, locked: int) -> str | None:
    """Why an earlier version of a locked hygiene rule (`locked`, its version) no longer covers this repository, or
    None while it still does (PR #40 review; review P11-D05, P12-D14)."""
    shared = ctx.shared if _service_docs_on(ctx, plan) else []
    services, files = _indexed_services(ctx, plan), ctx.detection.files
    why = ssc.outgrown(ctx.root, name, list(ctx.listed), services, locked, shared, files, ctx.not_covered)
    return f"the locked one {why}" if why else None


def _hygiene_applies(ctx: _Context, plan: Plan, name: str, adr_dir: str) -> bool:
    """Whether a hygiene rule's subject is there, or this plan creates it (ADR-20261124-cd64 point 5; P7-F06)."""
    created = {a.path for a in plan.actions if a.verb == CREATE}
    if name == "adr-index":  # the root's index, and each listed project's with service docs (review P10-D11)
        services = _indexed_services(ctx, plan)
        return all(f"{folder}/README.md" in created or ssc.index_intact(ctx.root, folder)
                   for folder in (adr_dir, *services))  # fmt: skip
    subject = {"changelog": "CHANGELOG.md", "ci-tests": standard.CI_WORKFLOW}
    if name in subject and subject[name] in created:
        return True
    if name == "service-boundaries":  # Phase 13's two as this run leaves things, not as the files are now
        return ssc.boundaries_hold(ctx.root, ctx.listed, ctx.shared, ctx.detection.files, ctx.not_covered)
    if name == "charts":
        ours = next((a for a in plan.actions if a.path == standard.CI_WORKFLOW and a.content is not None), None)
        workflow = (
            ours.content if ours else ctx.read(standard.CI_WORKFLOW) if ctx.exists(standard.CI_WORKFLOW) else None
        )
        linter = None
        if ctx.exists(deploy.KUBE_LINTER):
            linter = ctx.read(deploy.KUBE_LINTER)
        elif ctx.deploying:  # written after SeamSpec's part of the plan
            linter = ctx.store.latest("deploy", "kube-linter").render(ctx.values)
        return not ctx.undecided and ssc.charts_hold(ctx.charts, workflow, linter)
    return ssc.applies(ctx.root, name, adr_dir)


def _service_adr_dirs(ctx: _Context, plan: Plan) -> dict[str, str]:
    """Each listed project's ADR folder while service docs are on, as this run leaves them (P10-D11)."""
    services = [project for project in ctx.listed if project not in ctx.shared]
    return {project: _project_adr_dir(ctx, project)[0] for project in services} if _service_docs_on(ctx, plan) else {}


def _service_docs_on(ctx: _Context, plan: Plan) -> bool:
    return plan.service_docs if plan.service_docs is not None else bool(ctx.state and ctx.state.service_docs)


def _seamspec_project(ctx: _Context, folder: str) -> ci.Project | None:
    """The listed project `[seamspec] project` names, as its own jobs install it, or None if CI can't."""
    install, _ = ci.install_command(ctx.root, folder, poetry=_poetry_pin(ctx))
    python, _ = ci.python_versions(detect(ctx.root / folder))
    return ci.Project(folder, install, python) if install and python else None


def _seamspec_node(ctx: _Context) -> ci.NodeInstall | None:
    """What installs the root's package in the seamspec job, for SeamSpec's rules in TypeScript (ADR-20261226-1e88,
    change H.3): only where its vitest runner is on."""
    return ci.NodeInstall.of(ctx.root, ctx.detection.files, ctx.not_covered) if ssc.vitest_on(ctx.root) else None


def _vitest_notes(ctx: _Context) -> list[str]:
    """What to know about SeamSpec's rules in TypeScript, on the run that sets SeamSpec up (change H.3 to H.5)."""
    if ssc.vitest_on(ctx.root):
        found = node.installs(ctx.root, ctx.detection.files)
        notes = [] if found.manager else [f"SeamSpec's rules in TypeScript don't run in CI: {found.problem}"]
        return notes + ([VITEST_TAKES_RULES] if ssc.vitest_takes_rules(ctx.root) else [])
    below = [f for f in ctx.listed if ci.stack_of(ctx.root, f) == "node" and
             "vitest" in node.named_packages(node.manifest(ctx.root, f))]  # fmt: skip
    if not below:
        return []
    return [f"SeamSpec looks for vitest only in a package.json at the root, so rules for {', '.join(below)} can't be "
            "written in TypeScript yet: write them in Python"]  # fmt: skip


VITEST_TAKES_RULES = (
    f"the project's own vitest run would run SeamSpec's rules ({ssc.VITEST_RULES}/) too: leave them out in "
    f"package.json's test script: vitest run --exclude '{ssc.VITEST_RULES}/**'"
)


def _seamspec_workflow(ctx: _Context, plan: Plan, shared: _Workflows | None) -> list[Action]:
    """SWERepo's own `seamspec.yml`, with actions pinned to commits (ADR-20261124-cd64 point 3)."""
    c = "seamspec"
    install, note = ci.install_command(ctx.root, poetry=_poetry_pin(ctx))
    # without a Python project CI installs at the root, a root .venv with pytest: under Go and Rust too (P12-D01)
    below = any(p.path != "." and p.kind in ci.KIND_STACKS for p in ctx.detection.projects)
    at_root = any((ctx.root / name).is_file() for name in ("go.mod", "Cargo.toml"))
    at_root = at_root or node.root_project(ctx.root, ctx.detection.files)
    rootless = install is None and (below or at_root)
    if install is None and not rootless:
        return [Action(c, NOTE, None, f"{ssc.WORKFLOW} not written: {note}")]
    python, python_note = ci.python_versions(ctx.detection) if shared is None else (shared.python, shared.python_note)
    if not python and not rootless:  # requires-python allows no version standard 1 knows: no guessing (PR #20 review)
        return [Action(c, NOTE, None, f"{ssc.WORKFLOW} not written: {python_note}")]
    branch = shared.default_branch if shared is not None else ctx.default_branch or ci.default_branch(ctx.root)
    pin = ctx.seamspec_pin or ci.seamspec_pin(ctx.state.tools.get("seamspec") if ctx.state else None)
    if rootless:  # a root .venv with pytest, and the `[seamspec] project` (ADR-20261207-7a95; review P11-D13)
        chosen = (ctx.state.seamspec_project if ctx.state else None) or ""
        python = chosen in ctx.listed and ci.stack_of(ctx.root, chosen) == "python"
        project = _seamspec_project(ctx, chosen) if python else None
        inputs = ci.Inputs(branch, "", [], "ruff", projects=[project] if project else [], root=False,
                           seamspec_project=project.folder if project else "")  # fmt: skip
    else:
        needed = ci.missing_tools(ctx.root, ".", ["pytest"]) if ci.manager_of(str(install)) == "pip" else []
        inputs = ci.Inputs(branch, ci.with_tools(str(install), needed), python, "ruff")
    inputs.seamspec_node = _seamspec_node(ctx)
    template = ctx.store.latest("seamspec", "workflow")
    push = ci.push_branches(branch, branches.roles(branch, ctx.protected).others)
    values = {"default_branch": branch, "push_branches": push, "python_main": inputs.python_main,
              "install": inputs.install, "seamspec": pin}  # fmt: skip
    if template.version >= 3:  # one setup for both workflows (spec §6.8)
        values["seamspec_install"] = ci.seamspec_install(ctx.store, inputs, guard=False)
    render = (template.id, template.render(values))
    inputs = rebuild.used(template, values)
    action = _managed_file(ctx, c, ssc.WORKFLOW, "seamspec/workflow", render=render, inputs=inputs)
    action = _rewrite_if_asked(ctx, action, render, ctx.protected_given)
    yours = action.verb == KEEP and action.note != _OUTSIDE and ctx.exists(ssc.WORKFLOW)
    if yours and ssc.unpinned(ctx.read(ssc.WORKFLOW)):
        action.note = (
            "SeamSpec's own: its actions aren't pinned to commits, so the workflow audit fails; delete it and run "
            "swerepo init --only seamspec, or pin them"
        )
    if action.verb in WRITTEN:
        plan.seamspec_pin_written = pin
    return [action]


def make_plan(
    root: Path,
    *,
    only: list[str] | None = None,
    skip: list[str] | tuple[str, ...] = (),
    hosts: list[str] | None = None,
    store: TemplateStore | None = None,
    today: datetime.date | None = None,
    with_governance: bool = False,
    projects: list[str] | None = None,
    lint: str | None = None,
    contact: str | None = None,
    mode: str | None = None,
    code_owner: str | None = None,
    copilot_review: bool | None = None,
    update: bool = False,
    merge: bool = False,
    enforce_pr_rules: bool = False,
    read_github: bool = True,
    adopt: dict[str, str] | None = None,
    terminal: bool = False,
    hold_pin: bool = False,
    apply_github: bool = False,
    default_branch: str | None = None,
    seamspec_declined: bool | None = None,
    allow_privacy: list[str] | None = None,
    protected_branches: list[str] | None = None,
    copilot_review_on_push: bool | None = None,
    copilot_advisory: bool | None = None,
    service_docs: bool | None = None,
    services_folder: str | None = None,
    typecheck: str | None = None,
    typecheck_enforce: bool = False,
    changelog_fragments: bool | None = None,
    shared: list[str] | None = None,
    observability: bool | None = None,
    started: list[str] | None = None,
    charts: dict[str, str] | None = None,
    chart_paths: dict[str, str] | None = None,
    not_deployed: list[str] | None = None,
    helm: str | None = None,
    deploy_alone: bool = False,
) -> Plan:
    """What `swerepo init` would do. Writes nothing. `lint`: "kept" or "gradual" when other linters are found
    (spec §6.3); `contact`: "github", "placeholder" or an email address for SECURITY.md (ADR-20261122-a48e).
    `update`: plan as `swerepo update` (ADR-20261124-7afa), with `merge` allowing merges into a person's edits (a
    terminal's yes, or --merge) and `enforce_pr_rules` switching the pull-request rules from warnings to failures
    (spec §10). `read_github=False`: GitHub isn't read (its settings show as waiting), for `diff` and `status`.
    `adopt`: hygiene rules a locked rule of the repository's own covers, by name (`--adopt`); `terminal`: a person
    is at a terminal, so SeamSpec's own setup may run there (ADR-20261124-cd64). `hold_pin`: plan without moving the
    SeamSpec pin, when a workflow pinning it can't take a new one (review P7-F01). `apply_github`: GitHub's
    settings may be applied (`--apply-github`, or a terminal that asks first); otherwise they wait.
    `default_branch`: the default branch as `branches.default_branch` resolved it, GitHub's answer included (review
    P8-S08); else the recorded one, else the clone's. `seamspec_declined`: the terminal's answer to "Set SeamSpec up
    too?" (True for no), recorded as `[seamspec] declined` (review P8-S02). `allow_privacy`: test files the person
    allowed in the privacy scan, added to `[privacy] allow_paths` (review P8-S, change 2). `protected_branches`: the
    integration branch, then any release branches (`--protected-branches`, Phase 9), recorded in `[github]` whatever
    `--only` says (P9-D11); `copilot_review_on_push`: whether Copilot reviews every push (review P9-D, change 3);
    `copilot_advisory`: CI waits for Copilot's review only while one is coming, and no rule requests it (review P10-D,
    change E); `service_docs`: each listed project keeps its own ADRs and spec (`--service-docs`, change A).
    `typecheck`: the type checker CI runs (`ty`, `pyright`, `mypy`, or `none`), and `typecheck_enforce` makes its
    check fail the job (ADR-20261207-7a95, change C); `changelog_fragments`: entries in `changelog.d/`, compiled at
    release (change E). `shared`: the listed projects any other may use (`--shared`), listed too when they aren't yet
    (ADR-20261223-8c26, change B); `observability`: the telemetry contract and the debugging runbook
    (`--observability`, change C); `started`: the projects SWERepo started in this run; `charts`: the projects
    deployed with Helm, each `service` or `cron` (`--charts`, change D), the rest recorded as not deployed;
    `chart_paths` and `not_deployed`: a terminal's answers, the folder of a project's chart and what isn't deployed;
    `helm`: the major version of Helm CI renders the charts with, `4` or `3` (`--helm`); `deploy_alone`: those answers
    are only about the projects they name."""
    call = dict(locals())
    state_for_seamspec = _load_quietly(root)
    recorded_components = state_for_seamspec.components if state_for_seamspec else []
    if charts is not None:
        if "deploy" in skip:
            raise UsageError("--charts names what is deployed: it needs the deploy component, which --no-deploy skips")
        only = [*only, "deploy"] if only is not None and "deploy" not in only else only
    components = resolve_components(only, skip, [*recorded_components, *(["deploy"] if charts is not None else [])])
    deploy_left_out = False
    if "deploy" in components and "ci" not in components and ("ci" in skip or "ci" not in recorded_components):
        if only is not None or charts is not None:
            raise UsageError("deploy needs the ci component, where its charts are checked: choose it too "
                             "(swerepo init --only ci,deploy), or set it up first")  # fmt: skip
        components, deploy_left_out = [c for c in components if c != "deploy"], True
    if helm is not None:
        if helm not in ci.HELM_MAJORS:
            raise UsageError(f"--helm: one of {', '.join(ci.HELM_MAJORS)}")
        if "deploy" not in components:
            raise UsageError("--helm says which Helm checks the charts: it needs the deploy component")
    declined_recorded = bool(state_for_seamspec and state_for_seamspec.seamspec_declined)
    declined = seamspec_declined if seamspec_declined is not None else declined_recorded
    left_out = only is None and not update and declined and "seamspec" in components  # P8-S02
    if left_out:
        components = [c for c in components if c != "seamspec"]
    if (projects is not None or shared is not None) and not set(components) & {"ci", "docs", "agents", "github"}:
        flag = "--projects" if projects is not None else "--shared"  # P10-D03 point 1
        raise UsageError(f"{flag} lists projects: it needs ci, docs, agents or github")
    if lint is not None and lint not in ("kept", "gradual"):
        raise UsageError(f"lint choice {lint!r}: kept or gradual")
    if typecheck is not None and typecheck not in TYPECHECK_CHOICES:
        raise UsageError(f"--typecheck: one of {', '.join(TYPECHECK_CHOICES)}")
    if (typecheck is not None or typecheck_enforce) and "ci" not in components:
        raise UsageError("--typecheck and --typecheck-enforce change swerepo-ci.yml: they need the ci component")
    if changelog_fragments is not None and "docs" not in components:
        raise UsageError("--changelog-fragments changes how CHANGELOG.md is kept: it needs the docs component")
    if observability is not None and "docs" not in components:
        flag = "--observability" if observability else "--no-observability"
        raise UsageError(f"{flag} decides whether docs/OBSERVABILITY.md is kept: it needs the docs component")
    unknown_hosts = [h for h in hosts or [] if h not in HOSTS]
    if unknown_hosts:
        raise UsageError(f"unknown editor {', '.join(unknown_hosts)} (known: {', '.join(HOSTS)})")
    root = root.resolve()
    if not root.is_dir():
        raise UsageError(f"{root.name}: not a folder")
    try:
        state = State.load(root)
    except StateError as error:
        raise InitError(f"{error}. Fix or remove it first.") from error
    newer = state.written_by_newer() if state else None
    if newer:
        raise InitError(f"{FILE_NAME}: {newer}. Upgrade SWERepo.")
    detection = detect(root, ignore=state.project_ignore if state else ())
    if not detection.git.is_work_tree and detection.git.nested_repos:
        names = ", ".join(detection.git.nested_repos)
        raise InitError(f"this folder holds other repositories ({names}): run init in one of them")
    if detection.git.is_work_tree and not detection.git.is_toplevel:
        raise InitError("this folder is inside a git repository: run init at the repository's top level (spec §11)")

    recorded = state.values if state else {}
    ctx = _Context(root, detection, state, store or TemplateStore(), {}, today or datetime.date.today(), update,
                   merge, enforce_pr_rules, read_github=read_github, terminal=terminal,
                   adopt=dict(adopt or {}), apply_github=apply_github)  # fmt: skip
    ctx.default_branch = default_branch or branches.default_branch(root, recorded.get("default_branch")).name
    ctx.allow_privacy = list(dict.fromkeys(allow_privacy or []))
    ctx.skip = list(skip)
    ctx.started = list(started or [])
    ctx.deploying, ctx.helm = "deploy" in components, helm
    told = state.observability if state else None
    ctx.observability = observability if observability is not None else bool(told)
    ctx.observability_changed = observability is not None and observability != bool(told)
    ctx.typecheck, ctx.typecheck_enforce = typecheck, typecheck_enforce
    if protected_branches is not None:
        if problem := branches.protected_problem(protected_branches):
            raise UsageError(f"--protected-branches: {problem}")
        ctx.protected, ctx.protected_given = list(protected_branches), True
    elif state is not None and "protected_branches" in state.github:
        kept = [str(name) for name in state.github["protected_branches"]]
        if problem := branches.protected_problem(kept):
            raise InitError(f"{FILE_NAME}: [github] protected_branches: {problem}")
        ctx.protected = kept
    adr_dir, adopted = _adr_dir(ctx)
    progress_dir = str((state.adopted.get("progress_dir") if state else None) or standard.PROGRESS_DIR)
    # The lint choice first, so the commands the agents block lists match the CI it gets (P4-F07).
    lint_mode, kept, lint_question = _lint_mode(ctx, lint)
    found_spec = specs.find(root, state.adopted.get("spec") if state else None, list(detection.files) or None)
    docs_on = service_docs if service_docs is not None else bool(state and state.service_docs)
    ctx.service_docs_given = service_docs is not None

    # Phase 10, change A: the listed projects, and whether each keeps its own ADRs and spec (review P10-D03 point 1)
    # (review P10-F05) both flags need docs, whose files and agents' wording they change; the recorded projects are
    # read as they are, a deleted one left out, so a run without --projects never fails on a flag it wasn't given
    if service_docs is not None and "docs" not in components:
        flag = "--service-docs" if service_docs else "--no-service-docs"
        raise UsageError(f"{flag} changes each listed project's ADRs and spec: it needs the docs component")
    if shared is not None:  # a shared package is a listed project too (ADR-20261223-8c26)
        shared = list(dict.fromkeys(folder.strip().strip("/") for folder in shared))
        base = projects if projects is not None else (state.projects_listed if state else [])
        projects = list(dict.fromkeys([*(folder.strip().strip("/") for folder in base), *shared]))
    if projects is not None:
        listed = _listed_projects(ctx, projects)
    else:
        listed = [p for p in (state.projects_listed if state else []) if (root / p).is_dir()] if docs_on else []
    ctx.shared = [p for p in (shared if shared is not None else state.projects_shared if state else []) if p in listed]
    services = [p for p in listed if p not in ctx.shared]
    if service_docs and not services:
        raise UsageError("--service-docs gives listed projects their own ADRs and spec: list them with --projects")
    # `--projects ''` lists none, on purpose: only an omitted flag keeps the recorded ones (Copilot on PR #41)
    recorded_projects = [p for p in (state.projects_listed if state else []) if (root / p).is_dir()]
    ctx.listed = listed if projects is not None else (listed or recorded_projects)
    if projects is None:
        ctx.shared = [p for p in (state.projects_shared if state else []) if p in ctx.listed]
    ctx.projects_changed = projects is not None and set(listed) != set(state.projects_listed if state else [])
    # the commands once the listed projects are known: each one's own, and the root's tests without them (the
    # services trial, 2026-12-06)
    computed = compute_values(root, detection, adr_dir, progress_dir, kept, lint_mode, found_spec.name, ctx.listed,
                              _stack_projects(ctx))  # fmt: skip
    computed.update(branches.wording(ctx.default_branch, ctx.protected))  # every render has them (P9-D05 point 1)
    computed.update(_service_wording(docs_on, found_spec.name))  # review P10-D, change A.5
    several = _several_projects(root, detection, ctx.listed, ctx.not_covered)
    computed.update(_design_wording(several, found_spec.name, ctx.observability))  # P13-D, change A
    computed["runbooks"] = ", ".join(f"`{Path(runbook).name}`" for runbook in standard.runbooks(ctx.observability))
    chosen_deploy = (
        _deploy_choice(ctx, charts, chart_paths or {}, not_deployed or [], deploy_alone) if ctx.deploying else None
    )
    recorded_charts = state.charts if state and "deploy" in state.components else {}
    ctx.charts = chosen_deploy.charts if chosen_deploy else _usable_charts(ctx, recorded_charts)
    if chosen_deploy is not None:
        ctx.undecided = chosen_deploy.undecided
    elif recorded_charts and state is not None:
        projects_now = deploy.projects(ctx.root, ctx.listed, ctx.shared, ctx.detection.files, ctx.not_covered)
        ctx.undecided = [p for p in projects_now if p not in recorded_charts and p not in state.not_deployed]
    ctx.charts_changed = deploy.commands(ctx.charts) != deploy.commands(recorded_charts)
    computed["commands"] = with_charts(computed["commands"], ctx.charts)
    computed["deploy_review"] = (
        f"\n- a chart value that turns on stored state (a volume, a database, a queue) without an ADR in `{adr_dir}/`;"
        if ctx.charts
        else ""
    )
    checker = typecheck if typecheck is not None else (state.typecheck if state else None)
    if checker in ci.TYPECHECKERS:  # the type check CI runs, for agents too (change C)
        pinned = state.tools.get(checker) if state else None
        pin = pinned if pinned and ci.valid_pin(pinned) else ci.TOOL_PINS[checker]
        folders = ([] if ci.install_command(root)[0] is None else ["."]) + list(ctx.listed)
        computed["commands"] = with_typecheck(computed["commands"], typecheck_runs(root, folders, checker, pin))
    fragments = changelog_fragments if changelog_fragments is not None else bool(state and state.changelog_fragments)
    ctx.changelog_fragments = fragments
    ctx.changelog_fragments_given = changelog_fragments is not None
    computed["changelog_where"] = (  # change E: where a pull request's changelog line goes
        ' A change people would notice adds a changelog fragment: `swerepo changelog new "Line" --type <type>` '
        "(added, changed, fixed, removed, deprecated or security)."
        if fragments
        else ""
    )
    ctx.before = {**computed, **{k: str(recorded[k]) for k in RECORDED_VALUES if isinstance(recorded.get(k), str)}}
    # update brings the project's commands as they are now, and so does init when it lists other projects: AGENTS.md
    # and prepare-pr.md move with swerepo-ci.yml (review P10-T03)
    # a new type check is a new command, and so is a chart's
    refresh = update or ctx.projects_changed or typecheck is not None or ctx.charts_changed
    ctx.values = {**ctx.before, **({k: computed[k] for k in REFRESHED_VALUES} if refresh else {})}

    hosts_recorded = bool(state and state.hosts_chosen)
    chosen_hosts = hosts if hosts is not None else (state.hosts if hosts_recorded else list(detection.hosts))
    plan = Plan(root.name, components, chosen_hosts, hosts_recorded or hosts is not None, hosts_given=hosts is not None)
    if hosts is not None and hosts_recorded and state is not None and set(hosts) != set(state.hosts):
        before = ", ".join(state.hosts) or "none"
        note = f"editors: {before} → {', '.join(hosts) or 'none'} (--editors; recorded in .swerepo.toml)"
        plan.actions.append(Action("agents", NOTE, None, note))
    plan.command = "update" if update else "init"
    if deploy_left_out:
        plan.actions.append(Action("deploy", NOTE, None, "left out: its charts are checked in ci, which --no-ci skips"))
    plan.state_before = _state_text(root)
    plan.service_docs = service_docs
    plan.services_folder = services_folder
    plan.changelog_fragments = changelog_fragments
    plan.observability = observability
    if terminal and not update and only is None:
        plan.offers = _offers(ctx, components, list(skip or []), observability)
    if chosen_deploy is not None:
        plan.deploy, plan.deploy_ask = chosen_deploy, chosen_deploy.ask
        for project in chosen_deploy.undecided if deploy_alone else []:  # `add service` without an answer (E.1)
            plan.before_merge.append(f"say whether {project} is deployed: swerepo init --charts {project} (or "
                                     f"{project}=cron), or not_deployed under [deploy] in {FILE_NAME}")  # fmt: skip
    plan.projects_listed = listed if projects is not None else None
    plan.projects_shared = ctx.shared if projects is not None else None
    recorded_docs = state.service_docs_recorded if state else None
    plan.service_docs_question = (terminal and "docs" in components and projects is not None and len(services) > 1
                                  and service_docs is None and recorded_docs is None)  # fmt: skip

    if not detection.git.is_work_tree:
        plan.actions.append(Action("repository", GIT_INIT, None, "not a git repository yet: git init"))
    if "ci" in components and state is None and not detection.projects and not ctx.listed:  # change F, question 6
        note = ("no project here yet: --start python, go, rust or typescript starts one at the root, and --start "
                "<folder>=<stack> one in a folder (for example swerepo init --start python --yes)")  # fmt: skip
        plan.actions.append(Action("repository", NOTE, None, note))
    plan.default_branch = ctx.default_branch
    plan.verify = [run for run in computed["verify"].splitlines() if run]
    plan.integration_branch = branches.integration_branch(ctx.default_branch, ctx.protected)
    plan.protected = branches.protected_branches(ctx.default_branch, ctx.protected)
    plan.release_branches = list(branches.roles(ctx.default_branch, ctx.protected).merge)
    if left_out:
        note = "left out, as you chose (swerepo init --only seamspec sets it up)"
        plan.actions.append(Action("seamspec", NOTE, None, note))
        plan.seamspec_declined = True if not declined_recorded else None  # recorded once
    elif "seamspec" in components and declined_recorded and only is not None:
        plan.seamspec_declined = False  # named again (--only seamspec): set up, and no longer declined
    # asked in a terminal only when SeamSpec comes in by default and isn't set up, chosen or declined (change 1)
    by_default = (only is None and not update and "seamspec" in components and not ssc.Ledger.read(root).set_up
                  and not (state is not None and "seamspec" in state.components))  # fmt: skip
    plan.seamspec_question = by_default and seamspec_declined is None
    if by_default and not terminal:  # no question without a terminal: today's default, said so (change 1)
        plan.actions.append(Action("seamspec", NOTE, None, "on by default; --no-seamspec leaves it out"))
    choice = (_github_choice(ctx, mode, code_owner, copilot_review, copilot_review_on_push, copilot_advisory)
              if "github" in components else None)  # fmt: skip
    if choice is not None and not _ci_workflow_here(ctx):  # no ci-ok to require (the services trial)
        choice.settings = dataclasses.replace(choice.settings, ci_ok=False)
    # Merges wait for Copilot's review where the github component turns it on (ADR-20261123-a359). Applying
    # github alone also brings a recorded, unchanged swerepo-ci.yml along (review P5-F01).
    given = {"mode": mode, "code_owner": code_owner, "copilot_review": copilot_review,
             "copilot_review_on_push": copilot_review_on_push, "protected_branches": protected_branches,
             "copilot_advisory": copilot_advisory}  # fmt: skip
    files = _settings_files(ctx, choice, given) if choice is not None else None
    if choice is not None and files is not None:
        if choice.ask_mode:  # a kept ruleset's own mode is the default, not the owner-type guess (P5-F14)
            from_file = files.ruleset_verb not in (CREATE, REWRITE) and files.mode is not None
            plan.github_ask["mode"] = files.mode if from_file and files.mode else choice.settings.mode
        if choice.ask_owner:
            plan.github_ask["code_owner"] = choice.owner_default
        if choice.ask_copilot and files.ruleset_verb == CREATE:  # change 4: asked once, before ruleset.json exists
            plan.github_ask["copilot_review"] = "yes" if choice.settings.copilot_review else "no"
            # a yes takes the kind GitHub showed, said on the line before the question (P10-D01 point 5)
            plan.copilot_advisory_default = choice.settings.copilot_advisory
            plan.copilot_ask_note = choice.copilot_note
        plan.github_question = bool(plan.github_ask)
    if files is not None and files.copilot_review is not None:
        copilot = files.copilot_review  # the ruleset the repository commits decides (P5-F10)
        advisory = bool(files.copilot_advisory)
    elif choice is not None:
        copilot, advisory = choice.settings.copilot_review, choice.settings.copilot_advisory
    else:
        copilot = bool(state and state.github.get("copilot_review"))
        advisory = copilot and bool(state and state.github.get("copilot_advisory"))
    # deploy alone brings it along too, for the charts job (ADR-20261223-8c26, change D.2)
    ci_along = ((choice is not None or ctx.deploying) and "ci" not in components and "ci" not in skip
                and state is not None and "ci" in state.components)  # fmt: skip
    # update: a newer SeamSpec installed moves the pin forward, never back; ci comes along for the pin only
    # (ADR-20261124-cd64 point 8)
    pin_along = False
    if update and not hold_pin and "seamspec" in components and state is not None and (root / ssc.CONFIG).is_file():
        installed = ssc.installed_version(root)
        if ssc.newer(installed, state.tools.get("seamspec")):
            ctx.seamspec_pin = installed
            pin_along = "ci" not in components and "ci" not in skip and "ci" in state.components
    if ci_along or pin_along:
        components = [c for c in COMPONENTS if c in {*components, "ci"}]
    shared = _workflows(ctx, with_governance=with_governance) if {"ci", "security"} & set(components) else None
    ci_result: _CiResult | None = None
    agents_write = False  # agents writes AGENTS.md's block in this run
    privacy: tuple[str, str] | None = None  # the privacy workflow's command and Python version, when written
    for component in components:
        if component == "ci" and shared is not None:
            # ci brought along by github alone changes only for the Copilot wait, as init does: never for ci's own
            # updates, which the person didn't ask for (review P6-F08)
            if pin_along:  # the pin alone: the recorded workflow, rebuilt with only it moved (PR #20 review)
                ci_result = _ci_pin_only(ctx)
                plan.actions += ci_result.actions if ci_result else []
                continue
            ci_ctx = dataclasses.replace(ctx, update=False, charts_update=update) if ci_along else ctx
            ci_result = _ci(ci_ctx, shared, (lint_mode, kept), projects, copilot, asked=choice is not None,
                            advisory=advisory)  # fmt: skip
            plan.actions += ci_result.actions
            plan.before_merge += ci_result.before_merge
            plan.lint_question = lint_question and ci_result.inputs is not None
        elif component == "security" and shared is not None:
            security_actions, privacy = _security(ctx, plan, shared, contact)
            plan.actions += security_actions
            plan.contact_question = any(a.path == "SECURITY.md" and a.verb == CREATE for a in plan.actions)
        elif component == "github" and choice is not None and files is not None:
            plan.actions += _github(ctx, choice, plan, files)
        elif component == "docs":
            plan.actions += _docs(ctx, adr_dir, adopted, found_spec, plan.components, services if docs_on else [])
            if docs_on:
                service_actions, plan.service_adopt, plan.service_adopt_adr = _service_docs(ctx, plan, services)
                plan.actions += service_actions
        elif component == "agents":
            agents_actions = _agents(ctx, chosen_hosts)
            plan.actions += agents_actions
            for path in standard.EDITOR_FILES:  # an editor dropped: SWERepo stops managing its file (review P8-A01)
                if state is not None and path in state.blocks() and not standard.editor_chosen(path, chosen_hosts):
                    plan.actions.append(Action("agents", KEEP, path, "yours now: its editor isn't chosen"))
            agents_write = agents_actions[0].changes
            moved = isinstance(recorded.get("commands"), str) and recorded["commands"] != computed["commands"]
            # init --projects brought them only where it wrote AGENTS.md: an edited block waits (review P10-T09)
            if moved and not (update or ((ctx.projects_changed or ctx.charts_changed) and agents_write)):
                note = "the project's commands changed since they were recorded: `swerepo update` brings them in"
                plan.actions.append(Action("agents", NOTE, None, note))
        elif component == "seamspec":
            plan.actions += _seamspec(ctx, plan, components, shared, chosen_hosts, adr_dir)
        elif component == "deploy" and plan.deploy is not None:
            plan.actions += _deploy(ctx, plan, plan.deploy)
    along = [c for c in state.components if c not in [*components, *skip]] if state else []
    if (ctx.observability_changed or ctx.charts_changed) and "agents" in along:
        plan.actions += _agents_along(ctx, chosen_hosts)
    if ctx.charts_changed and "github" in along:  # what Copilot looks for in a review of a chart
        plan.actions += [_copilot_instructions(dataclasses.replace(ctx, update=False))]
    services = [p for p in ctx.listed if p not in ctx.shared]
    owners = next((a for a in plan.actions if a.component == "github" and a.path == (
        detection.documents.get("codeowners") or github.CODEOWNERS)), None)  # fmt: skip
    if services and owners is not None and owners.verb in (CREATE, ADD_BLOCK):  # review P10-D, change A.6
        example = f"{services[0]}/ @org/team"
        note = (f"CODEOWNERS: SWERepo's block covers governance files only; to give a service to its team, add your "
                f"own line outside the block, such as `{example}`")  # fmt: skip
        plan.actions.append(Action("github", NOTE, None, note))
    # once per run, only where ci was asked for and ruff is the linter (review P8-R13)
    if "ci" in components and not ci_along and not pin_along and lint_mode in ("ruff", "gradual"):
        plan.actions += _ruff_exclusion(ctx, plan)

    if ctx.seamspec_pin is not None:
        # the pin moves only when every workflow pinning SeamSpec takes it; otherwise it stays everywhere (P7-F01)
        ss = next((a for a in plan.actions if a.path == ssc.WORKFLOW), None)
        recorded = state.files() if state else {}  # a recorded workflow ci doesn't plan (--no-ci) can't take it
        ci_took = ci_result.written if ci_result is not None else standard.CI_WORKFLOW not in recorded
        ss_took = ss.verb in WRITTEN if ss is not None else ssc.WORKFLOW not in recorded
        stuck = [path for path, took in ((standard.CI_WORKFLOW, ci_took), (ssc.WORKFLOW, ss_took)) if not took]
        if stuck:
            held, kept = make_plan(**{**call, "hold_pin": True}), state.tools.get("seamspec") if state else None
            note = f"the SeamSpec pin stays at {kept}: {', '.join(stuck)} can't take {ctx.seamspec_pin} yet"
            held.actions.append(Action("seamspec", NOTE, None, note))
            return held
    named_by = [c for c in components if c in SPEC_NAMED_BY]
    if found_spec.several and named_by and "docs" not in components:  # docs says so itself (Copilot on PR #22)
        plan.actions.append(Action(named_by[0], NOTE, None, specs.how_to_choose(found_spec.several)))
    if found_spec.adopt and named_by:
        plan.spec_adopt = found_spec.adopt
        if "docs" not in components:  # docs says so itself; otherwise say it here (review P8-F02)
            note = "your spec, named in its files: recorded as `[adopted] spec`"
            plan.actions.append(Action(named_by[0], ADOPT, found_spec.adopt, note))
    if "agents" in components and agents_write:  # after the loop: ci is planned after agents (review P8-A07)
        missing = _agents_tools(ctx, lint_mode, kept)
        ci_said = any(a.component == "ci" and a.verb == NOTE and a.note == _missing_tools(ctx, ".", lint_mode, kept)
                      for a in plan.actions)  # fmt: skip
        if missing and not ci_said:  # the commands agents are told to run must run (ADR-20261125-5f22)
            plan.actions.append(Action("agents", NOTE, None, ci.AGENTS_TOOLS + missing))
    if plan.dependency_graph_read:  # github said whether it's on: ci's general note would repeat it (ADR-20261125-5f22)
        plan.actions = [a for a in plan.actions if not (a.verb == NOTE and a.note == DEPENDENCY_GRAPH_NOTE)]
    ci_here = ci_result is not None and ci_result.inputs is not None
    if "ci" not in skip and (ci_here or (state is not None and standard.CI_WORKFLOW in state.files())):
        plan.actions += _prettier_ignores(ctx, plan) + _biome_notes(ctx, plan) + _unread_notes(ctx, plan)
    if ctx.update and state is not None:
        plan.actions += _dropped(ctx, components, plan.actions)
    # A component counts as applied when init could write it: ci without a workflow isn't recorded as chosen.
    # seamspec counts once SeamSpec is set up; until then it waits (ADR-20261124-cd64 point 1)
    applied = [
        c
        for c in components
        if not (c == "ci" and (ci_result is None or not ci_result.inputs))
        and not (c == "seamspec" and not plan.seamspec_set_up)
        # deploy without an answer yet: nothing to record (ADR-20261223-8c26)
        and not (c == "deploy" and not (plan.deploy and (plan.deploy.charts or plan.deploy.not_deployed)))
    ]
    plan.state_text = _new_state(ctx, plan, applied, adr_dir if adopted else None, shared, ci_result, privacy, choice,
                                 files)  # fmt: skip
    # init's own progress entry: an update's comes with the person's pull request (ADR-20261124-7afa)
    if "docs" in applied and not ctx.update and any(a.changes for a in plan.actions):  # writing .swerepo.toml counts
        _progress_entry(ctx, plan, applied, progress_dir)
    return plan


DROPPED = "no longer in the standard: kept (delete it yourself if you don't need it)"


PRETTIER_READS = (".md", ".mdc", ".json", ".yml", ".yaml")  # of what SWERepo writes


def _laid_out(ctx: _Context, plan: Plan) -> list[str]:
    """What a formatter has to leave alone: SWERepo's files, the folders (each ending in "/") it adds ADRs and progress
    entries to, SeamSpec's rules and the charts' templates, which aren't YAML yet; never a whole folder of the
    person's."""
    recorded = {**ctx.state.files(), **ctx.state.blocks()} if ctx.state else {}
    written = {path: record.template for path, record in recorded.items()}
    written |= {a.path: a.record.template for a in plan.actions if a.path and a.record is not None}
    folders = {path.rpartition("/")[0] for path, template in written.items() if template.startswith("docs/adr-readme@")}
    if written and "docs" in {*plan.components, *(ctx.state.components if ctx.state else [])}:
        own = not (ctx.state and ctx.state.adopted.get("progress_dir"))
        folders |= {ctx.values["progress_dir"]} if own else set()
        if _service_docs_on(ctx, plan):
            folders |= {f"{p}/{standard.PROGRESS_DIR}" for p in ctx.listed if p not in ctx.shared}
    folders |= {*node.LOCKED, posixpath.dirname(github.RULESET_FILE)}
    folders |= {f"{chart.path}/templates" for chart in (ctx.charts or {}).values()}
    files = {p for p in written if p.endswith(PRETTIER_READS) and not any(p.startswith(f"{f}/") for f in folders)}
    files.add(ssc.EARNED_SPEC)  # written later, and CI compares it byte for byte (review P14-F07)
    return sorted(files | {f"{folder}/" for folder in folders})


def _formatted(ctx: _Context) -> list[tuple[str, list[str], str, str]]:
    """(folder, checks, manager, who runs them) for each Node project whose formatter may read SWERepo's files: the
    checks CI runs, and a workspace's own scripts where its packages have the jobs instead, since the team still runs
    those by hand (found by the trial on GitHub), wherever the workspace is (Copilot on PR #73)."""
    found = [(p.folder, p.checks, p.manager, "CI") for p in _stack_projects(ctx).values() if p.stack == "node"]
    workspaces = {at for folder in ctx.listed if (at := node.workspace_of(ctx.root, folder)) is not None}
    for at in sorted(workspaces, reverse=True):
        manager = node.manager(ctx.root, at, set(ctx.detection.files))[0]
        own = [check for check in node.choose_checks(ctx.root, at)[0] if check.startswith("script:")]
        if manager:
            who = f"{'the root' if at == '.' else at}'s own script"
            found = [(at, own, manager, who), *(one for one in found if one[0] != at)]
    return found


def _biome_notes(ctx: _Context, plan: Plan) -> list[Action]:
    """Where CI runs biome's format check, what its settings still have to leave out: said when this run writes a file
    biome would check. Its settings are JSON, so there is no block of SWERepo's to add (review P14-D14)."""
    names = _laid_out(ctx, plan)
    created = [a.path for a in plan.actions if a.verb == CREATE and a.path and a.path.endswith(PRETTIER_READS)]
    wanted: dict[str, list[str]] = {}  # a service without settings of its own uses those above it
    by: dict[str, str] = {}
    for folder, checks, _, who in _formatted(ctx):
        prefix = "" if folder == "." else f"{folder}/"
        if not any(path.startswith(prefix) for path in created):
            continue
        inside_it = [name.removeprefix(prefix) for name in names if name.startswith(prefix)]
        settings, left = node.biome_left(ctx.root, folder, checks, inside_it)
        known = wanted.setdefault(settings, [])
        known += [entry for entry in left if entry not in known]
        if left and by.get(settings) != "CI":
            by[settings] = who
    actions = []
    for settings, left in wanted.items():
        if left:
            note = f"leave the files SWERepo and SeamSpec write out of biome: {node.biome_add(settings, left)}"
            actions.append(Action("ci", NOTE, None, f"{note}, or the format check in {by[settings]} fails on them"))
            new = ' (with "**" first, if it has no files.includes)' if "files.includes" in note else ""
            plan.before_merge.append(note + new)
    return actions


def _unread_notes(ctx: _Context, plan: Plan) -> list[Action]:
    """Where the pinned biome would lint nothing, because settings above the project leave it out: said when this run
    writes the workflow, and by `check` from then on."""
    if not any(a.path == standard.CI_WORKFLOW and a.changes for a in plan.actions):
        return []
    actions = []
    for folder in (f for p in _stack_projects(ctx).values() if p.stack == "node" for f in ci.pinned_lint(p)):
        if why := node.pinned_unread(ctx.root, folder, ctx.detection.files):
            actions.append(Action("ci", NOTE, None, f"{folder}/ has no linter of its own, and {why}"))
            plan.before_merge.append(f"lint {folder}/: {why}")
    return actions


def _prettier_ignores(ctx: _Context, plan: Plan) -> list[Action]:
    """The marked block in `.prettierignore` where CI runs Prettier (ADR-20261226-1e88, change B.4): its check fails on
    files SWERepo writes, so the setup pull request would turn a passing project red. Prettier reads the file
    only from the folder it runs in, so each such project has its own. Planned last, whichever component runs, so a
    file added later is named too."""
    names = _laid_out(ctx, plan)
    actions = []
    for folder, checks, manager, who in _formatted(ctx):
        if not node.uses(ctx.root, folder, checks, "prettier"):
            continue
        prefix = "" if folder == "." else f"{folder}/"
        inside_it = [name.removeprefix(prefix) for name in names if name.startswith(prefix)]
        if not inside_it:
            continue
        template = ctx.store.latest("ci", "prettierignore")
        inputs = {"paths": "\n".join(f"/{name}" for name in inside_it)}  # from its own folder, at no other depth
        render = (template.id, template.render(inputs))
        path = prefix + PRETTIER_IGNORE
        block = _managed_block(ctx, "ci", path, "ci/prettierignore", render=render, inputs=inputs)
        block = _rewrite_block_if_asked(ctx, block, render, True)
        if block.verb == REWRITE:
            block.note = "SWERepo block unchanged since it was written: names the files SWERepo writes now"
        actions.append(block)
        # the files it starts for the team are the team's to lay out (review P14-F07)
        started = [a.path.removeprefix(prefix) for a in plan.actions
                   if a.verb == CREATE and a.path and a.path.startswith(prefix)
                   and a.path.endswith(PRETTIER_READS)
                   and not any(a.path.startswith(prefix + name) for name in inside_it)]  # fmt: skip
        if started:
            tool = "pnpm exec" if manager == "pnpm" else "npx --no-install"
            command = ci.from_root(folder, f"{tool} prettier --write {' '.join(started)}")
            plan.before_merge.append(f"format the new files SWERepo leaves to you, as {who} checks them too: {command}")
    return actions


PRETTIER_IGNORE = ".prettierignore"


def _dropped(ctx: _Context, components: list[str], actions: list[Action]) -> list[Action]:
    """update: recorded items of this run's components whose template this SWERepo no longer has. Reported, never
    deleted, and their records stay (ADR-20261124-7afa point 5). An item a component didn't plan for another reason
    (a file it couldn't read, an editor no longer chosen) isn't reported as dropped (review P6 question 4)."""
    assert ctx.state is not None
    planned = {a.path for a in actions if a.path}
    found = []
    for path, record in sorted({**ctx.state.files(), **ctx.state.blocks()}.items()):
        component = record.template.split("/", 1)[0]
        if component in components and path not in planned and not _shipped(ctx.store, record.template):
            found.append(Action(component, KEEP, path, DROPPED))
    return found


def _shipped(store: TemplateStore, template_id: str) -> bool:
    """Whether this SWERepo still has the template's family (any version), or builds it in code."""
    try:
        component, name, _ = parse_id(template_id)
    except TemplateError:
        return False
    return github.is_builder(template_id) or bool(store.versions(component, name))


def _progress_entry(ctx: _Context, plan: Plan, applied: list[str], progress_dir: str) -> None:
    """The progress entry for the pull request that adds SWERepo, so its own PR rule passes (spec §6.5)."""
    path = f"{progress_dir}/{ctx.today:%Y%m%d}-swerepo-init.md"
    created = [a.path for a in plan.actions if a.verb == CREATE and a.path]
    blocks = [a.path for a in plan.actions if a.verb == ADD_BLOCK and a.path]
    parts = []
    if created:
        parts.append("created " + ", ".join(f"`{p}`" for p in [*created, path]))
    if blocks:
        parts.append("added SWERepo's block to " + ", ".join(f"`{p}`" for p in blocks))
    values = {**ctx.values, "date": f"{ctx.today:%Y-%m-%d}", "components": ", ".join(applied)}
    values["summary"] = "; ".join(parts) or "recorded the components in `.swerepo.toml`"
    plan.actions.append(_starter(ctx, "docs", path, "docs/progress-entry", values))


def _new_state(
    ctx: _Context,
    plan: Plan,
    applied: list[str],
    adopted_adr_dir: str | None,
    shared: _Workflows | None = None,
    ci_result: _CiResult | None = None,
    privacy: tuple[str, str] | None = None,
    choice: _GitHubChoice | None = None,
    files: _SettingsFiles | None = None,
) -> str | None:
    """The `.swerepo.toml` after this run, or None when it wouldn't change. A workflow's inputs are recorded only
    when it is created, rewritten or current, so they always rebuild what was written (P4-F02)."""
    # a file SWERepo writes is recorded, also before its component counts as applied: SWERepo's seamspec.yml is
    # written before `seamspec init` runs (review P7-F02)
    answered = plan.seamspec_declined is not None or bool(plan.privacy_allowed)  # a terminal's answer (P8-S09)
    answered = answered or (
        ctx.protected_given and (ctx.state is None or ctx.state.github.get("protected_branches") != ctx.protected)
    )  # recorded whatever --only says (P9-D11)
    recorded_docs = ctx.state.service_docs_recorded if ctx.state else None
    answered = answered or (plan.service_docs is not None and plan.service_docs != recorded_docs)  # change A
    recorded_folder = ctx.state.services_folder if ctx.state else None
    answered = answered or (plan.services_folder is not None and plan.services_folder != recorded_folder)  # change F
    ci_written = bool(ci_result and ci_result.written)  # swerepo-ci.yml written: its jobs record the projects
    answered = answered or (not ci_written and plan.projects_listed is not None
                            and plan.projects_listed != (ctx.state.projects_listed if ctx.state else []))  # fmt: skip
    answered = answered or (plan.projects_shared is not None
                            and plan.projects_shared != (ctx.state.projects_shared if ctx.state else []))  # fmt: skip
    if not applied and not answered and not any(a.verb in WRITES and a.record is not None for a in plan.actions):
        return None
    before = ctx.state.dumps() if ctx.state else None
    state = State.parse(before) if before is not None else State.new()
    state.set_components([c for c in COMPONENTS if c in {*state.components, *applied}])
    for name in RECORDED_VALUES:
        if name in REFRESHED_VALUES and name in state.values and not _takes_render(plan, REFRESHED_IN[name]):
            continue  # recorded only when the file naming it is written (review P8-G02, PR #23 review)
        if state.values.get(name) != ctx.values[name]:
            state.set_value(name, ctx.values[name])
    moving = "agents" in applied and (not state.hosts_chosen or set(state.hosts) != set(plan.hosts))
    if moving and ctx.state is not None and state.seamspec_hosts is None and ssc.Ledger.read(ctx.root).set_up:
        # what SeamSpec was set up with, kept before `[agents] hosts` moves on, so an editor added while
        # `seamspec init` waits is still set up later (PR #23 review)
        state.set_seamspec_hosts(_seamspec_basis(ctx))
    if "agents" in applied:  # only when the editors' files are written (review P8-A01)
        if not state.hosts_chosen or set(state.hosts) != set(plan.hosts):
            state.set_hosts(plan.hosts)
        for path in standard.EDITOR_FILES:  # an editor no longer chosen: its file stays, SWERepo's record of it goes
            if not standard.editor_chosen(path, plan.hosts):
                state.remove_block(path)
    if adopted_adr_dir and state.adopted.get("adr_dir") != adopted_adr_dir:
        state.set_adopted("adr_dir", adopted_adr_dir)
    # recorded whenever a component naming the spec runs, so what its files name stays put (review P8-F02); by
    # `update` too, so a repository set up before Phase 8 adopts its spec
    if plan.spec_adopt and set(SPEC_NAMED_BY) & set(applied) and state.adopted.get("spec") != plan.spec_adopt:
        state.set_adopted("spec", plan.spec_adopt)
    # Phase 10, change A: the listed projects whichever component takes --projects, and service docs with docs.
    # When this run writes swerepo-ci.yml, its jobs record them below; when it doesn't (no root project, or a
    # workflow kept as it is), docs, agents and github still do (review P10-F01). ci alone never does (P4-F02).
    taking = set(applied) & {"docs", "agents", "github"} and not ci_written
    if plan.projects_listed is not None and taking and plan.projects_listed != state.projects_listed:
        state.set_projects_listed(plan.projects_listed)
    if plan.services_folder is not None and state.services_folder != plan.services_folder:
        state.set_services_folder(plan.services_folder)
    if "docs" in applied:
        if plan.service_docs is not None and state.service_docs_recorded != plan.service_docs:
            state.set_service_docs(plan.service_docs)
        if plan.changelog_fragments is not None and state.changelog_fragments != plan.changelog_fragments:
            state.set_changelog_fragments(plan.changelog_fragments)
        if plan.observability is not None and state.observability != plan.observability:
            state.set_observability(plan.observability)
            if not plan.observability:  # the runbook stays, the team's from now on
                state.remove_file(standard.TRACE_RUNBOOK)
        for name, adopt in (("spec", plan.service_adopt), ("adr_dir", plan.service_adopt_adr)):
            for project, value in adopt.items():
                if state.project_adopted.get(project, {}).get(name) != value:
                    state.set_project_adopted(project, name, value)
    inputs = ci_result.inputs if ci_result and ci_result.written else None
    values: dict[str, str | list[str]] = {}
    if shared is not None and (inputs is not None or privacy is not None):
        values["default_branch"] = shared.default_branch
    if privacy is not None:
        values.update(privacy_command=privacy[0], privacy_python=privacy[1])
    if inputs is not None:  # each workflow's own snapshot (review: Copilot on PR #8)
        if inputs.python_root:  # without a root project, nothing of the root's is recorded (change A)
            values.update(python=inputs.python, ci_install=inputs.install, lint=inputs.lint)
        elif inputs.root:  # a Go or Rust root records its lint (ADR-20261208-4d3b)
            values["lint"] = inputs.lint
        values.update(governance_command=inputs.swerepo,
                      ci_copilot_review="true" if inputs.copilot_review else "false")  # fmt: skip
        if inputs.copilot_advisory or "ci_copilot_advisory" in state.values:  # from Phase 10, once advisory (P10-D08)
            values["ci_copilot_advisory"] = "true" if inputs.copilot_advisory else "false"
    for name, value in values.items():
        if state.values.get(name) != value:
            state.set_value(name, value)
    if inputs is not None:
        if inputs.lint == "kept" and state.adopted.get("linters") != inputs.linters:
            state.set_adopted_linters(inputs.linters)
        listed = [project.folder for project in inputs.projects]
        if listed != state.projects_listed and (listed or state.projects_listed):
            state.set_projects_listed(listed)
        project_inputs = {project.folder: project.inputs for project in inputs.projects}
        if project_inputs != state.project_inputs and (project_inputs or state.project_inputs):
            state.set_project_inputs(project_inputs)
        if state.tools.get("seamspec") != inputs.seamspec:
            state.set_tool("seamspec", inputs.seamspec)
        installs = [inputs.install] if inputs.root else []
        poetry = [i for i in installs + [p.install for p in inputs.projects] if ci.manager_of(i) == "poetry"]
        if poetry:  # the Poetry pin, moved by update like the others (review P11-D11)
            pin = ci.run_prefix(poetry[0]).split("@", 1)[1].removesuffix(" run")
            if state.tools.get("poetry") != pin:
                state.set_tool("poetry", pin)
        for tool, version in inputs.chart_tools.items():
            if state.tools.get(tool) != version:
                state.set_tool(tool, version)
        if inputs.typecheck and state.tools.get(inputs.typecheck) != inputs.typecheck_pin:
            state.set_tool(inputs.typecheck, inputs.typecheck_pin)
        checker = inputs.typecheck or ("none" if ctx.typecheck == "none" else None)
        if checker and (state.typecheck, state.typecheck_advisory) != (checker, inputs.typecheck_advisory):
            state.set_typecheck(checker, inputs.typecheck_advisory)
    elif plan.seamspec_pin_written and state.tools.get("seamspec") != plan.seamspec_pin_written:
        state.set_tool("seamspec", plan.seamspec_pin_written)  # no swerepo-ci.yml: SWERepo's seamspec.yml pins it
    # beside the listed projects, once they are recorded above (ADR-20261223-8c26, change B)
    packages = plan.projects_shared
    if packages is not None and packages != state.projects_shared and set(packages) <= set(state.projects_listed):
        state.set_projects_shared(packages)
    if "deploy" in applied and plan.deploy is not None:
        state.set_deploy(plan.deploy.charts, plan.deploy.not_deployed)  # writes only what changes
    if "seamspec" in applied:
        for name, rule_id in ctx.adopt.items():
            if state.seamspec_adopted.get(name) != rule_id:
                state.set_seamspec_adopted(name, rule_id)
        if state.seamspec_initialised is None and ssc.released(plan.seamspec_installed):
            state.set_seamspec_initialised(str(plan.seamspec_installed))  # adopted as it is (review P7-F07)
    if choice is not None and "github" in applied:
        settings = choice.settings
        # The choices are recorded only where the files carry them: the mode and Copilot review when ruleset.json
        # was written with them (or nothing is recorded yet), the code owner when CODEOWNERS was. Copilot review is
        # what the committed ruleset says (review P5-F10).
        written = files is not None and files.ruleset_verb in (CREATE, REWRITE, CURRENT)
        mode_now = settings.mode if written else (files.mode if files is not None and files.mode else None)
        if mode_now is None and state.mode is None:
            mode_now = settings.mode
        if mode_now and state.mode != mode_now:
            state.set_mode(mode_now)
        owner = settings.code_owner or (github.NO_OWNER if choice.owner_none else None)
        path = ctx.detection.documents.get("codeowners") or github.CODEOWNERS  # by path: kind is set on writes only
        codeowners = [a for a in plan.actions if a.component == "github" and a.path == path]
        owner_written = not codeowners or codeowners[0].verb in (CREATE, ADD_BLOCK, CURRENT, REWRITE, MERGE)
        if owner and state.values.get("code_owner") != owner and (owner_written or "code_owner" not in state.values):
            state.set_value("code_owner", owner)
        copilot = files.copilot_review if files is not None and files.copilot_review is not None else None
        if copilot is None:
            copilot = settings.copilot_review
        if state.github.get("copilot_review") != copilot:
            state.set_github("copilot_review", copilot)
        advisory = files.copilot_advisory if files is not None and files.copilot_advisory is not None else None
        if advisory is None:
            advisory = settings.copilot_advisory
        advisory = advisory and copilot  # cleared with Copilot's review off (P10-D01 point 4)
        # written once advisory, so earlier records stay as they were
        if (advisory or "copilot_advisory" in state.github) and state.github.get("copilot_advisory") != advisory:
            state.set_github("copilot_advisory", advisory)
        on_push = _on_push(files.rendered.get("ruleset") if files is not None else None)
        if on_push is not None and state.github.get("copilot_review_on_push") != on_push:
            state.set_github("copilot_review_on_push", on_push)  # what the committed ruleset says (change 3)
        # `[github] applied` is no longer written: GitHub's own answer says what is applied, and the step after the
        # setup pull request merges then leaves the default branch clean (review P8-S06). One already recorded is kept
        # as it is and ignored.
    if ctx.protected_given and state.github.get("protected_branches") != ctx.protected:
        state.set_github("protected_branches", ctx.protected)  # whatever --only says (review P9-D11 point 3)
    if plan.seamspec_declined is not None:  # a terminal's no, or SeamSpec named again (review P8-S02)
        state.set_seamspec_declined(plan.seamspec_declined)
    if plan.privacy_allowed:  # test files the person allowed in a terminal (review P8-S, change 2)
        kept = state.privacy_allow_paths
        state.set_privacy_allow_paths([*kept, *(path for path in plan.privacy_allowed if path not in kept)])
    if ctx.state is None:  # spec §10: an existing repository starts with warn-only pull-request rules
        if _has_commits(ctx.root):
            state.set_pr_rules(enforce=False, warn_since=ctx.today)
        else:
            state.set_pr_rules(enforce=True)
    if ctx.enforce_pr_rules and not state.pr_enforce:
        state.set_pr_rules(enforce=True)
    for action in plan.actions:
        if (action.verb in WRITES or action.backfill) and action.record is not None and action.path:
            (state.set_file if action.kind == "file" else state.set_block)(action.path, action.record)
    if ctx.update:
        _backfill_all(ctx, state)
    after = state.dumps()
    if after == before:
        return None
    named = "components: " + ", ".join(state.components)
    if plan.seamspec_run is not None and "seamspec" not in state.components:  # recorded after its setup (finding b)
        named += f"{', and' if state.components else ''} seamspec once it is set up"
    plan.actions.append(Action("state", WRITE_STATE, FILE_NAME, named))
    return after


def _on_push(ruleset: object) -> bool | None:
    """Whether a ruleset has Copilot review every push, or None when it requests no Copilot review."""
    rules = ruleset.get("rules") if isinstance(ruleset, dict) else None
    for rule in rules or []:
        if isinstance(rule, dict) and rule.get("type") == "copilot_code_review":
            value = (rule.get("parameters") or {}).get("review_on_push")
            return value if isinstance(value, bool) else None
    return None


def _takes_render(plan: Plan, path: str) -> bool:
    """Whether the agents' file at `path` takes this run's render: written, merged, or already current. Kept as the
    person edited it (or a conflict), it doesn't."""
    return any(a.component == "agents" and a.path == path and a.verb in (*WRITES, CURRENT) for a in plan.actions)


def _backfill_all(ctx: _Context, state: State) -> None:
    """update: every older record without inputs, of any component, gets the values that rebuild its render from
    `[values]` as recorded before this run, before this run moves `[values]` on. A partial run (`--only docs`)
    could otherwise refresh `commands` and strand another component's record (review P6-F04)."""
    for kind, records in (("file", state.files()), ("block", state.blocks())):
        for path, record in records.items():
            if record.inputs is not None:
                continue
            try:
                inputs = rebuild.used(ctx.store.get(record.template), ctx.before)
            except TemplateError:
                continue  # built in code: its own component's run backfills it
            text = rebuild.rebuild(ctx.store, record.template, inputs)
            if text is None:
                continue
            mark = file_fingerprint(text, record.template) if kind == "file" else fingerprint(text)
            if mark == record.rendered:
                with_inputs = Record(record.template, record.rendered, record.written, inputs)
                (state.set_file if kind == "file" else state.set_block)(path, with_inputs)


# --- applying -----------------------------------------------------------------------------------------


def _state_text(root: Path) -> str | None:
    """`.swerepo.toml` as it is now, or None when there is none."""
    path = root / FILE_NAME
    if not path.exists() and not path.is_symlink():
        return None
    try:
        return read_exact(path, errors="surrogateescape")
    except OSError as error:
        raise InitError(f"{FILE_NAME}: can't read it ({error.strerror or type(error).__name__})") from error


def _check_target(action: Action, root: Path) -> None:
    """One target, as it is now: inside the repository, its folders still folders, still missing (create) or
    still without a block, and with a block that can be found once added (add block)."""
    path = action.path or ""
    target = root / path
    if not inside(root, target):
        raise InitError(f"{path} leads out of the repository: nothing written")
    if action.verb in (REWRITE, MERGE):
        _check_unchanged(action, target)
        return
    if action.verb == CREATE:
        for folder in target.relative_to(root).parents:
            if folder != Path(".") and (root / folder).exists() and not (root / folder).is_dir():
                raise InitError(f"{folder.as_posix()} isn't a folder any more: nothing written; run init again")
        if target.exists() or target.is_symlink():
            raise InitError(f"{path} appeared since the plan was made: nothing written; run init again")
        return
    try:
        text = read_exact(target, errors="surrogateescape")
        found = find_block(text, style=comment_style(path))
    except OSError as error:
        raise InitError(f"{path}: can't read it ({error.strerror or type(error).__name__})") from error
    except BlockError as error:
        raise InitError(f"{path}: SWERepo block markers are broken ({error}); nothing written") from error
    if found is not None:
        raise InitError(f"{path} got a SWERepo block since the plan was made: nothing written; run init again")
    if not _block_findable(text, action.content or "", path):
        raise InitError(f"{path} ends inside an unclosed code fence: nothing written; close it, then run init again")


def _check_unchanged(action: Action, target: Path) -> None:
    """A file to rewrite must still be what SWERepo wrote: a person's edit since the plan stops the run."""
    try:
        text = read_exact(target, errors="surrogateescape")
    except OSError as error:
        raise InitError(f"{action.path}: can't read it ({error.strerror or type(error).__name__})") from error
    if action.kind == "block":
        try:
            block = find_block(text, style=comment_style(action.path or ""))
        except BlockError:
            block = None
        seen = fingerprint(block.content) if block is not None else None
    else:
        seen = file_fingerprint(text, action.record.template if action.record else "")
    if target.is_symlink() or seen != action.expect:
        raise InitError(f"{action.path} changed since the plan was made: nothing written; run init again")


def _check_targets(plan: Plan, root: Path) -> None:
    """Before anything is written: every target as `_check_target` wants it, and `.swerepo.toml` exactly as the
    plan read it (a person may edit it while init waits at `Apply?`). A conflict stops the run with nothing
    written, so no SWERepo content is left behind unrecorded and no one's edit is lost."""
    for action in plan.actions:
        if action.path is not None and action.verb in WRITES:
            _check_target(action, root)
    if plan.ruff_exclusion is not None and _readable(root, plan.ruff_exclusion) != plan.ruff_before:
        raise InitError(f"{plan.ruff_exclusion} changed since the plan was made: nothing written; run init again")
    if _state_text(root) != plan.state_before:
        raise InitError(f"{FILE_NAME} changed since the plan was made: nothing written; run init again")


def git_init(root: Path, branch: str = "") -> None:
    """`git init` in `root`, on `branch` (the one the plan's files name) or `ci.new_branch`'s; the error names neither
    the folder nor git's output, which hold the absolute path."""
    start = f"init.defaultBranch={branch or ci.new_branch(root)}"
    try:
        done = subprocess.run(["git", "-c", start, "init", "-q", str(root)], check=False, capture_output=True,
                              timeout=60)  # fmt: skip
    except (OSError, subprocess.SubprocessError) as error:
        reason = error.strerror if isinstance(error, OSError) and error.strerror else type(error).__name__
        raise InitError(f"git init failed ({reason})") from error
    if done.returncode != 0:
        raise InitError(f"git init failed (exit status {done.returncode})")


def apply(plan: Plan, root: Path, *, writing: Callable[[], None] | None = None) -> None:
    """Write the plan. Every target is checked first, so a conflict writes nothing; each write checks again
    (exclusive creation, a re-read before a block), so a file that appears even then is never replaced. `writing` is
    called once every target passed, just before the first write (Copilot on PR #26)."""
    root = root.resolve()
    _check_targets(plan, root)
    if writing is not None:
        writing()
    for action in plan.actions:
        if action.verb == GIT_INIT:
            git_init(root, plan.default_branch)
    for action in plan.actions:
        if action.verb not in WRITES or action.path is None or action.content is None:
            continue
        target = root / action.path
        if not inside(root, target):
            raise InitError(f"{action.path} leads out of the repository: run init again")
        try:
            if action.verb == CREATE:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("x", encoding="utf-8", newline="", errors="surrogateescape") as handle:
                    handle.write(action.content)
            elif action.verb in (REWRITE, MERGE):
                _check_unchanged(action, target)  # again, just before writing
                if action.kind == "block":  # only the block's lines change; the person's text stays byte for byte
                    text = read_exact(target, errors="surrogateescape")
                    style = comment_style(action.path)
                    updated = replace_block_content(text, action.content, style=style, marker="swerepo")
                    target.write_text(updated, encoding="utf-8", newline="", errors="surrogateescape")
                else:
                    target.write_text(action.content, encoding="utf-8", newline="", errors="surrogateescape")
            else:
                text = read_exact(target, errors="surrogateescape")
                try:
                    found = find_block(text, style=comment_style(action.path))
                except BlockError as error:
                    raise InitError(f"{action.path}: SWERepo block markers are broken ({error})") from error
                if found is not None:
                    raise InitError(f"{action.path} got a SWERepo block since the plan was made: run init again")
                if not _block_findable(text, action.content, action.path):
                    raise InitError(f"{action.path} ends inside an unclosed code fence: close it, then run init again")
                updated = append_block(text, action.content, action.path)
                target.write_text(updated, encoding="utf-8", newline="", errors="surrogateescape")
        except FileExistsError as error:
            raise InitError(f"{action.path} appeared since the plan was made: run init again") from error
        except OSError as error:
            raise InitError(f"{action.path}: can't write it ({error.strerror or type(error).__name__})") from error
    if plan.state_text is not None:
        if _state_text(root) != plan.state_before:
            raise InitError(f"{FILE_NAME} changed while init was writing: not saved; run init again")
        try:
            State.parse(plan.state_text).save(root)
        except StateError as error:
            raise InitError(str(error)) from error


# --- seamspec, after the files (ADR-20261124-cd64) ---------------------------------------------------


def _seamspec_run(args: list[str], root: Path, *, text: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """A SeamSpec command whose output SWERepo reads (`propose`, `verify`, `spec --out`), or None when it can't run."""
    found = ssc.command()
    if found is None:
        return None
    try:
        return subprocess.run([found, *args], cwd=root, input=text, capture_output=True, text=True, check=False,
                              timeout=ssc.TIMEOUT)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None


def apply_seamspec(plan: Plan, root: Path, store: TemplateStore | None = None) -> tuple[list[str], list[str]]:
    """Run the plan's SeamSpec steps, after the files are written: `seamspec init` attached to the person's terminal
    (only when the plan holds it, which it does only with a terminal), then the hygiene proposals, verified where
    this clone is trusted. Returns (lines to show, the ids proposed). Never approves anything."""
    root, lines, ids = root.resolve(), [], []
    found = ssc.command()
    if plan.seamspec_run is not None:
        if found is None:
            return ["SeamSpec isn't installed: nothing run"], []
        try:  # attached: SeamSpec asks the person its own questions, its consent screen included
            done = subprocess.run([found, *plan.seamspec_run], cwd=root, check=False)
        except OSError as error:
            return [f"seamspec init didn't run ({error.strerror or type(error).__name__})"], []
        if done.returncode != 0 or not (root / ssc.CONFIG).is_file():
            return [f"seamspec init didn't finish (exit status {done.returncode}): nothing proposed; run "
                    "swerepo init --only seamspec again"], []  # fmt: skip
        state = State.load(root)
        if state is None:  # the first .swerepo.toml: an existing repository's pull-request rules start warn-only
            state = State.new()  # (spec §10, as `_new_state` does; review P7-F09)
            if _has_commits(root):
                state.set_pr_rules(enforce=False, warn_since=datetime.date.today())
            else:
                state.set_pr_rules(enforce=True)
        if "seamspec" not in state.components:
            state.set_components([c for c in COMPONENTS if c in {*state.components, "seamspec"}])
        if state.seamspec_hosts != plan.seamspec_hosts:  # the editors it has now set up (PR #23 review)
            state.set_seamspec_hosts(plan.seamspec_hosts)
        version = ssc.installed_version(root)
        if ssc.released(version) and state.seamspec_initialised != version:
            state.set_seamspec_initialised(str(version))  # what `seamspec init` last ran with (review P7-F07)
        state.save(root)
        lines.append("SeamSpec set up." if not plan.seamspec_set_up else "SeamSpec's own files refreshed.")
    store = store or TemplateStore()
    state = State.load(root)
    adr_dir = str((state.adopted.get("adr_dir") if state else None) or "docs/adr")
    if (plan.seamspec_propose or plan.seamspec_no_runner) and ssc.runner_left_out(root):
        # SeamSpec would refuse each one (the trial of 2026-12-09): said once, with the way to add them
        names = ", ".join(f"hygiene/{name}" for name in [*plan.seamspec_propose, *plan.seamspec_no_runner])
        steps = joined(runner_steps(root))
        return [*lines, f"Not proposed ({names}): {ssc.NO_RUNNER}. {runner_note(root)}: {steps}"], []
    for name in plan.seamspec_propose:
        rule = ssc.HYGIENE[name]
        harness = store.get(rule.template).render({})
        data = ssc.proposal(rule, harness, adr_dir=adr_dir)
        done = _seamspec_run(["propose", "--json", "-"], root, text=json.dumps(data))
        try:
            rule_id = json.loads(done.stdout).get("id") if done is not None and done.returncode == 0 else None
        except ValueError:
            rule_id = None
        if not isinstance(rule_id, str):
            why = ssc.refused(done.stdout, done.stderr, root) if done is not None else "SeamSpec didn't run"
            lines.append(f"hygiene/{name}: not proposed (seamspec propose failed{': ' + why if why else ''})")
            continue
        ids.append(rule_id)
        lines.append(f"hygiene/{name}: proposed as {rule_id}")
        if name in plan.seamspec_replace:  # only asked: the person approves the swap (PR #40 review)
            old, why = plan.seamspec_replace[name]
            reason = f"SWERepo's hygiene/{name}@{rule.version}: {why}"
            asked = _seamspec_run(["supersede", old, "--request", "--replacement", rule_id, "--reason", reason], root)
            if asked is not None and asked.returncode == 0:
                lines.append(f"hygiene/{name}: asked SeamSpec to replace {old} with {rule_id} (seamspec review)")
            else:
                lines.append(f"hygiene/{name}: the request to replace {old} didn't go through: "
                             f"seamspec supersede {old} --request --replacement {rule_id}")  # fmt: skip
    if ids and not ssc.runner_found(root):  # nothing can run SeamSpec's tests yet: never a false "fails" (P8-T)
        lines.append(f"Not verified here: SeamSpec's tests need pytest, which isn't installed here yet: "
                     f"{joined(seamspec_steps(root))}")  # fmt: skip
    elif ids:
        done = _seamspec_run(["verify", *[arg for rule_id in ids for arg in ("--proposed", rule_id)]], root)
        said = (done.stdout + done.stderr).lower() if done is not None else ""
        if done is not None and done.returncode == 0:
            lines.append("Verified: each proposed rule passes here.")
        elif "trust" in said or "isn't set up for this clone" in said:
            lines.append("Not verified here: this clone isn't trusted for test runs (seamspec trust); seamspec review "
                         "runs each rule before you approve it")  # fmt: skip
        elif "since it was last confirmed" in said and not re.search(r"\brules? fails?\b|^failed:", said, re.MULTILINE):
            lines.append("No rule fails here: SeamSpec's settings for running tests changed, and seamspec review asks "
                         "you to confirm them first")  # fmt: skip
        else:
            lines.append("A proposed rule fails here: seamspec verify --proposed <id> shows which; reject it in "
                         "seamspec review, or fix what it found")  # fmt: skip
    return lines, ids


EARNED = f"seamspec spec --out {ssc.EARNED_SPEC}"


def install_runner(root: Path) -> list[str]:
    """What installs `pytest` for SeamSpec here (review P8-T02), one step a line, into the root's `.venv` where
    SeamSpec runs it: for a uv project, `uv add --dev pytest` first when `uv sync` won't install it, then `uv sync`;
    for Poetry, its environment kept in the project (`.venv`); for a pip project, CI's own install; with no project
    at the root, a `.venv` with pytest, as CI's seamspec job makes (ADR-20261207-7a95, changes A and B)."""
    command, _ = ci.install_command(root)
    if command is None and not _pip_files(root):  # no project at the root, as in a monorepo of services (P10-F06)
        pins = ci.TOOL_PINS
        return ["uv venv", f"uv pip install pytest=={pins['pytest']} pytest-xdist=={pins['pytest-xdist']}"]
    if command is None:
        return ["install the project's dev dependencies (with pytest)"]
    kind = ci.manager(root)
    missing = ci.missing_tools(root, ".", ["pytest"])
    if kind == "poetry":
        add = [ci.tools_fix(root, ".", ["pytest"])] if missing else []
        return [*add, "poetry config virtualenvs.in-project true --local", "poetry install"]
    if kind == "pip":
        return [*command.split(" && "), *(["uv pip install pytest"] if missing else [])]
    # `[tool.uv] default-groups = []` leaves the dev group out of uv sync: said as check says it (Copilot on PR #29)
    groups = ['add "dev" to [tool.uv] default-groups'] if ci.install_group(root, ".") is None else []
    if ci.missing_tools(root, ".", ["pytest"]):
        return [ci.tools_fix(root, ".", ["pytest"]), *groups, "uv sync"]
    return ["uv sync"]


def _integration(root: Path) -> tuple[str, list[str]]:
    """The integration branch, and every branch that takes no commit of its own (the default branch and
    `protected_branches`), as `.swerepo.toml` records them, else the clone's default branch. Reads only."""
    try:
        state = State.load(root)
    except StateError:
        state = None
    recorded = state.values.get("default_branch") if state else None
    protected = [str(name) for name in (state.github.get("protected_branches") or [])] if state else []
    default = branches.default_branch(root, recorded).name
    return branches.integration_branch(default, protected), branches.protected_branches(default, protected)


def runner_waits(root: Path) -> str | None:
    """The branch of the person's own with uncommitted work on it (`add service`'s, or `update` run on one), when the
    runner's steps must wait for it to merge: they switch to `swerepo-setup`, and git would carry those files across
    (Copilot on PR #52). None on `swerepo-setup`, on a protected branch, with nothing uncommitted (the switch is safe
    then), or in a new repository."""
    here = branches.current_branch(root)
    if not _has_commits(root) or here is None or here == branches.SETUP_BRANCH or here in _integration(root)[1]:
        return None
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=False)
    return here if status.returncode != 0 or status.stdout.strip() else None


def _setup_switch(root: Path) -> list[str]:
    """The step onto `swerepo-setup` as `init` would make it, read without fetching (review P12-T03): none when it is
    checked out; `git switch` when it exists; else cut from the integration branch (`origin/<it>` when the clone has
    that ref), never from the branch checked out. On a branch of the person's own (`runner_waits`), the steps start
    once it is merged: back to the integration branch, up to date, then `swerepo-setup` from there."""
    setup = branches.SETUP_BRANCH
    if branches.current_branch(root) == setup:
        return []
    integration = _integration(root)[0]
    if runner_waits(root):
        back = f"git switch {shlex.quote(integration)} && git pull"
        return [back, f"git switch {setup}" if branches.branch_exists(root, setup) else f"git switch -c {setup}"]
    if branches.branch_exists(root, setup):
        return [f"git switch {setup}"]
    remote = f"origin/{integration}"
    known = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}^{{commit}}"], cwd=root,
                           capture_output=True, check=False).returncode == 0  # fmt: skip
    return [f"git switch -c {setup} {shlex.quote(remote if known else integration)}"]


def runner_steps(root: Path, *, table: bool = False) -> list[str]:
    """What gives SeamSpec its pytest runner when `seamspec init` set none up (no Python project at the root), then
    proposes the hygiene rules, one step a line (the trial of 2026-12-09). `init` writes on `swerepo-setup` in a
    repository with commits and carries on there, so the edit is made on that branch first; a new repository
    writes where it is. `seamspec init`, which `init --only seamspec` reruns in a terminal, then adds
    `.seamspec/pytest.ini`, and `seamspec review` asks the person to approve the runner. On a branch of the person's
    own, they start once it is merged (`runner_waits`). Beside `[runners.vitest]` the config has no table to uncomment:
    the person adds it (ADR-20261226-1e88, change H.6), its lines in `table`'s step, on lines of their own."""
    switch = [] if not _has_commits(root) else _setup_switch(root)
    edit = f"in {ssc.CONFIG}, uncomment the {ssc.RUNNER_TABLE} table (remove the '# ' at the start of its lines)"
    if not ssc.preset_in_config(root):
        edit = f"in {ssc.CONFIG}, add the {ssc.RUNNER_TABLE} table below and keep every other"
        edit = f"{edit}:\n{ssc.PYTEST_PRESET}" if table else f"{edit.replace(' below', '')} (swerepo init prints it)"
    install = [] if ssc.pytest_reachable(root) else install_runner(root)
    return [*switch, edit, *install, "swerepo init --only seamspec (in a terminal)"]


def runner_note(root: Path) -> str:
    """How `init` and `check` introduce the runner's steps: at once, or once the branch checked out is merged."""
    waits = runner_waits(root)
    return f"Once {waits} is merged, to add them" if waits else "To add them"


def seamspec_steps(root: Path) -> list[str]:
    """The steps that approve the proposed rules and refresh the earned spec (review P8-T, changes 1 and 2), one a
    line: the runner installed first when SeamSpec can't find it."""
    steps = ["seamspec review", EARNED]
    return steps if ssc.runner_found(root) else [*install_runner(root), *steps]


_COMMANDS = ("uv ", "seamspec ", "git ", "swerepo ", "pip ", "poetry ")


def joined(steps: list[str]) -> str:
    """Steps on one line, for a note: commands joined with ` && `, so a paste runs them in turn and stops at a
    failure, never with a comma a paste carries into the shell (finding 1 of the trials after PR #41); a step in words
    is followed by ", then"."""
    out = steps[0] if steps else ""
    for before, step in zip(steps, steps[1:], strict=False):
        both = before.startswith(_COMMANDS) and step.startswith(_COMMANDS)
        out += (" && " if both else ", then ") + step
    return out


def write_earned_spec(root: Path) -> str | None:
    """`docs/EARNED_SPEC.md` from the approved rules (spec §13), when SeamSpec is set up and the file is missing or out
    of date. Returns a line to show, or None when nothing was written."""
    root = root.resolve()
    if not (root / ssc.CONFIG).is_file():
        return None
    if not ssc.safe_target(root, ssc.EARNED_SPEC):  # a link could lead SeamSpec's write out of the repository (P7-F03)
        return f"{ssc.EARNED_SPEC}: a link, or out of the repository: not written"
    if (root / ssc.EARNED_SPEC).is_file():
        current = _seamspec_run(["spec", "--check", ssc.EARNED_SPEC], root)
        if current is not None and current.returncode == 0:
            return None
    done = _seamspec_run(["spec", "--out", ssc.EARNED_SPEC], root)
    if done is None or done.returncode != 0:
        return f"{ssc.EARNED_SPEC}: not written (seamspec spec --out failed)"
    return f"{ssc.EARNED_SPEC}: written from the rules approved so far"


def noreply_warning(root: Path) -> str | None:
    """A warning when this repository's git email isn't a noreply address (spec §6.1). Never prints it."""
    from swerepo.check import _personal

    try:
        done = subprocess.run(
            ["git", "-C", str(root), "config", "user.email"], capture_output=True, text=True, check=False, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    email = done.stdout.strip()
    if done.returncode != 0 or not email or not _personal(email):
        return None
    return (
        "Your git user.email isn't a noreply address. Before the first commit, set one for this repository:\n"
        "  git config user.email ID+USERNAME@users.noreply.github.com   (from github.com/settings/emails)"
    )
