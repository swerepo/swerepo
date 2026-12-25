"""Standard 1: the components and their files (SWEREPO-SPEC §6, §8).

`check` reads this; `init` uses the same names to know what to create (ADR-20261120-fc5a).
"""

from __future__ import annotations

from pathlib import Path

from swerepo.state import COMPONENTS, OPT_IN

STANDARD = 1

# Checked when no `.swerepo.toml` says otherwise: all six (ADR-20261124-152d); never `deploy` (ADR-20261223-8c26).
DEFAULT_COMPONENTS = tuple(c for c in COMPONENTS if c not in OPT_IN)

# Spec §10's recommended order, one pull request per group; `check` suggests the first group with gaps.
RECOMMENDED_ORDER = (("docs", "agents"), ("ci", "security"), ("seamspec",), ("github",))

ADR_DIR = "docs/adr"
PROGRESS_FILE = "docs/PROGRESS.md"
PROGRESS_DIR = "docs/progress"


def service_progress(root: Path, project: str, adr_dir: str) -> tuple[str, str]:
    """A listed project's progress file and entries folder, repository-relative, with service docs on
    (ADR-20261207-b1dd): an existing `docs/PROGRESS.md` or `PROGRESS.md` of its own, else `docs/PROGRESS.md`; and
    `progress/` beside it. A project that keeps its ADRs outside `docs/` (`adr_dir`, repository-relative) keeps its
    own layout: SWERepo adds no `docs/` folder to it, so its progress starts at its root (locked rule inv_9f582759)."""
    standard_file, own_file = f"{project}/{PROGRESS_FILE}", f"{project}/PROGRESS.md"
    if (root / standard_file).is_file():
        file = standard_file
    elif (root / own_file).is_file() or not adr_dir.startswith(f"{project}/docs/"):
        file = own_file
    else:
        file = standard_file
    return file, f"{file.rsplit('/', 1)[0]}/progress"


RUNBOOKS = (
    "docs/agents/prepare-pr.md",
    "docs/agents/address-review.md",
    "docs/agents/record-adr.md",
    "docs/agents/update-spec.md",
)
OBSERVABILITY = "docs/OBSERVABILITY.md"  # the telemetry contract, a starter (ADR-20261223-8c26, change C)
TRACE_RUNBOOK = "docs/agents/debug-and-trace.md"  # with `[docs] observability` only


def runbooks(observability: bool) -> tuple[str, ...]:
    """The runbooks a repository has: debugging by trace only where it keeps the telemetry contract."""
    return (*RUNBOOKS, TRACE_RUNBOOK) if observability else RUNBOOKS


def telemetry_names(repository: str, projects: list[str]) -> dict[str, str]:
    """Each project's `OTEL_SERVICE_NAME`: the last part of its folder, with the parts before it added while two would
    share a name as written (`services/foo-bar` and `a/foo/bar`; Copilot on PR #64); the repository's name for the
    root (`.`). Two whole paths that still read the same get a number. The charts use the same (review P13-D07)."""
    parts = {project: [repository] if project == "." else project.split("/") for project in projects}
    length = dict.fromkeys(parts, 1)
    while True:
        names = {project: "-".join(own[-length[project] :]) for project, own in parts.items()}
        used = list(names.values())
        longer = [p for p, name in names.items() if used.count(name) > 1 and length[p] < len(parts[p])]
        if not longer:
            break
        for project in longer:
            length[project] += 1
    for project in sorted(names):
        base, number = names[project], 2
        while any(names[other] == names[project] for other in names if other < project):
            names[project] = f"{base}-{number}"
            number += 1
    return names


# Each editor's name, as init's plan and check's findings say it
HOST_NAMES = {
    "claude": "Claude Code", "cursor": "Cursor", "vscode": "VS Code Copilot", "antigravity": "Antigravity",
    "gemini": "Gemini CLI",
}  # fmt: skip
# Each editor's command for each runbook (spec §6.6, v0.4; ADR-20261207-7a95): starter files that only point to the
# runbook, so the steps stay in one place. The formats were checked against each editor's documentation (the ADR names
# the sources); `{name}` is the runbook's name.
EDITOR_COMMANDS = {
    "claude": ".claude/commands/swerepo/{name}.md",
    "gemini": ".gemini/commands/swerepo/{name}.toml",
    "cursor": ".cursor/commands/swerepo-{name}.md",
    "vscode": ".github/prompts/swerepo-{name}.prompt.md",
    "antigravity": ".agents/skills/swerepo-{name}/SKILL.md",
}
COMMAND_DESCRIPTIONS = {
    "prepare-pr": "Prepare this change for a pull request, as the prepare-pr runbook says",
    "address-review": "Answer every review thread on the pull request, as the address-review runbook says",
    "record-adr": "Record a decision as an ADR, as the record-adr runbook says",
    "update-spec": "Update the spec for a change to behaviour, as the update-spec runbook says",
    "debug-and-trace": "Find the cause of a failure across functions or services, as the debug-and-trace runbook says",
}


def editor_commands(hosts: list[str], observability: bool = False) -> list[tuple[str, str, str]]:
    """(host, runbook path, command path) for each chosen editor's command for each runbook, in the editors' order."""
    return [(host, runbook, EDITOR_COMMANDS[host].format(name=Path(runbook).stem))
            for host in EDITOR_COMMANDS if host in hosts for runbook in runbooks(observability)]  # fmt: skip


CI_WORKFLOW = ".github/workflows/swerepo-ci.yml"
PRIVACY_WORKFLOW = ".github/workflows/swerepo-privacy.yml"
EARNED_SPEC = "docs/EARNED_SPEC.md"
GITHUB_FILES = (
    (".github/swerepo/ruleset.json", "ruleset as code"),
    (".github/swerepo/repo-settings.json", "merge settings as code"),
    (".github/copilot-instructions.md", "Copilot review instructions"),
    (".github/dependabot.yml", "Dependabot"),
)

# Markdown files in an ADR folder that aren't decisions (lower-cased names).
NOT_ADRS = frozenset({"readme.md", "template.md", "index.md"})

# Each editor's own file, written by the agents component when one of its editors is chosen (spec §6.6)
EDITOR_FILES = {"CLAUDE.md": ("claude",), "GEMINI.md": ("antigravity", "gemini")}


def editor_chosen(path: str, hosts: list[str]) -> bool:
    """Whether the editor file at `path` belongs to an editor in `hosts`."""
    return bool(set(EDITOR_FILES[path]) & set(hosts))
