"""`swerepo check`: what a repository meets, misses, or has changed (SWEREPO-SPEC §15; ADR-20261120-fc5a).

Read-only. Findings are computed first, then printed as text or JSON, so both say the same thing.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from swerepo import (
    __version__,
    boundaries,
    branches,
    ci,
    deploy,
    github,
    merge,
    node,
    privacy,
    rebuild,
    reminder,
    standard,
)
from swerepo import seamspec_component as ssc
from swerepo import spec as specs
from swerepo.blocks import file_fingerprint, inside
from swerepo.commands import uv_run_tools
from swerepo.detect import Detection, ProjectRoot, detect
from swerepo.fingerprint import HASH, HTML, BlockError, comment_style, find_block, fingerprint
from swerepo.render import TemplateError, TemplateStore, parse_id
from swerepo.state import COMPONENTS, FILE_NAME, OPT_IN, Chart, Record, State, StateError

OK, MISSING, CHANGED, OUTDATED, UNKNOWN, NOT_CHOSEN = "ok", "missing", "changed", "outdated", "unknown", "not-chosen"
SYMBOL = {OK: "✓", MISSING: "✗", CHANGED: "~", OUTDATED: "↑", UNKNOWN: "?", NOT_CHOSEN: "–"}
GROUPS = ("repository", "state", *COMPONENTS, "pr")  # the order findings are printed in

_UNRELEASED = re.compile(r"^## \[Unreleased\](?:\([^)\n]+\))?[ \t]*$", re.MULTILINE)
_ADR_ID = re.compile(r"ADR-\d{8}-[0-9a-f]{4}")
_NOREPLY = ("users.noreply.github.com", "noreply.github.com")


class UsageError(ValueError):
    """Wrong usage: an unknown component, an unknown --skip value, a --base git can't resolve."""


INIT, APPLY = "init", "apply-github"  # what fixes a finding: `swerepo init`, or applying GitHub's settings
TYPECHECK_ENFORCE = "swerepo init --typecheck-enforce"  # what makes an advisory type check fail the job


@dataclass(frozen=True)
class Finding:
    component: str
    item: str
    status: str
    message: str
    path: str | None = None
    blocking: bool = False  # a missing item that fails `check`; a warning is missing but doesn't block
    # what fixes it (ADR-20261125-5f22 point 5): "init" (a file or block SWERepo writes), "apply-github" (GitHub's
    # settings), or a short fixed step in plain words or a command, never the finding's own text (review P8-A05)
    fix: str = INIT


@dataclass
class Report:
    folder: str
    mode: str | None
    has_state: bool
    components: list[str]
    findings: list[Finding] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 1 if any(f.blocking for f in self.findings) else 0

    def count(self, status: str) -> int:
        return sum(1 for f in self.findings if f.status == status)

    def next_step(self) -> str | None:
        """What fixes the blocking gaps: `init` for the first group of components it can fix, then each other step
        once, in the order found (ADR-20261125-5f22 point 5)."""
        blocking = [f for f in self.findings if f.blocking]
        gaps = {f.component for f in blocking if f.fix == INIT}
        steps = []
        for group in standard.RECOMMENDED_ORDER:
            chosen = [c for c in group if c in gaps]
            if chosen:
                steps.append(f"swerepo init --only {','.join(chosen)}")
                break
        github_step = self._github_step(blocking)
        for finding in blocking:
            # GitHub's settings: one step, said once (review P8-R, change 4)
            step = github_step if finding.fix in (APPLY, RULESET_WAITS) else finding.fix
            if finding.fix != INIT and step and step not in steps:
                steps.append(step)
        return "; ".join(steps) or None

    def _github_step(self, blocking: list[Finding]) -> str | None:
        """The one step for GitHub's settings: what can be applied now, and the ruleset once the setup pull request
        merges when it waits for swerepo-ci.yml (review P8-R04, P8-R05). Dependabot is named only beside a blocking
        GitHub finding, so a passing report still has no next step."""
        waits = any(f.fix == RULESET_WAITS for f in blocking)
        applies = any(f.fix == APPLY for f in blocking)
        now = [label for item, label in (("github.ruleset", "the ruleset"), ("github.merge-settings", "merge settings"))
               if any(f.item == item and f.fix == APPLY for f in blocking)]  # fmt: skip
        if waits and any(f.item == "github.dependabot-alerts" and f.status == MISSING for f in self.findings):
            now.append("Dependabot")
        if waits and (now or applies):
            named = ", ".join(now) or "GitHub's settings"
            again = "and again once the setup pull request merges (the ruleset)"
            return f"swerepo init --only github now ({named}), {again}"
        if waits:
            return RULESET_WAITS
        return APPLY_GITHUB if applies else None

    def summary(self) -> str:
        parts = [
            f"{self.count(MISSING)} missing",
            f"{self.count(CHANGED)} changed by you",
            f"{self.count(OUTDATED)} outdated",
            f"{self.count(UNKNOWN)} can't tell",
        ]
        step = self.next_step()
        return ", ".join(parts) + "." + (f" Next: {step}" if step else "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "standard": standard.STANDARD,
            "swerepo": __version__,
            "folder": self.folder,
            "mode": self.mode,
            "state_file": self.has_state,
            "components": self.components,
            "findings": [asdict(f) for f in self.findings],
            "summary": {status: self.count(status) for status in SYMBOL},
            "next": self.next_step(),
            "exit_code": self.exit_code,
        }

    def render_text(self) -> str:
        """Plain lines, no styling or wrapping (ADR-20261120-fc5a point 6)."""
        no_mode = "no mode set" if self.has_state else f"no {FILE_NAME} yet"
        note = f"mode: {self.mode}" if self.mode else no_mode
        lines = [f"SWERepo · check · {self.folder} (standard {standard.STANDARD}, {note})"]
        for group in GROUPS:
            for index, finding in enumerate(f for f in self.findings if f.component == group):
                label = group if index == 0 else ""
                warning = " (warning)" if finding.status == MISSING and not finding.blocking else ""
                lines.append(f"  {label:<9} {SYMBOL[finding.status]} {finding.message}{warning}")
        lines.append(self.summary())
        return "\n".join(one_line(line) for line in lines)

    def annotations(self) -> list[str]:
        """GitHub Actions annotation lines for missing items: errors when blocking, else warnings.
        Values are escaped as the runner expects, so a message can't end or add a workflow command."""
        out = []
        for f in self.findings:
            if f.status != MISSING:
                continue
            params = ([f"file={_escape(f.path, prop=True)}"] if f.path else []) + ["title=swerepo check"]
            kind = "error" if f.blocking else "warning"
            out.append(f"::{kind} {','.join(params)}::{_escape(f'{f.component}: {f.message}')}")
        return out


def one_line(text: str) -> str:
    """Text with CR and LF shown as `\\r` and `\\n`, so a value from a file (a mode, a folder or file
    name) can't start a new output line, which GitHub Actions would read as a workflow command."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


def _escape(value: str, *, prop: bool = False) -> str:
    """Escape a workflow-command value (`%`, CR, LF; also `:` and `,` in a property)."""
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return value.replace(":", "%3A").replace(",", "%2C") if prop else value


# --- context ---------------------------------------------------------------------------------------


@dataclass
class Context:
    root: Path
    detection: Detection
    state: State | None
    hub: github.GitHub | None = None  # GitHub through gh, when asked for and reachable (never with --ci)
    local: bool = False  # run on a person's machine, not in CI: local git hooks are worth reporting
    store: TemplateStore | None = None  # the templates, to tell Dependabot's newer pins from a person's edit
    checking: tuple[str, ...] = ()  # the components this run checks
    reads_github: bool = False  # asked to read GitHub (never with --ci): why a GitHub item can't be told

    def cant_tell(self, what: str) -> str:
        """`<what>: can't tell (<why>)`, with the real reason: no GitHub repository yet, `--ci` (which never reads
        GitHub), or gh missing or logged out (finding 3 of the trials after PR #41)."""
        if github.repository(self.root) is None:
            why = "no GitHub repository yet"
        elif not self.reads_github:
            why = "never read with --ci"
        else:
            why = "needs gh, logged in"
        return f"{what}: can't tell ({why})"

    def exists(self, path: str) -> bool:
        return (self.root / path).is_file()

    def folder_has_files(self, folder: str) -> bool:
        base = self.root / folder
        return base.is_dir() and any(p.is_file() for p in base.rglob("*"))

    def read(self, path: str) -> str | None:
        try:
            return (self.root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    @property
    def adopted(self) -> dict[str, Any]:
        return self.state.adopted if self.state else {}

    def git(self, *args: str, index: Path | None = None) -> str | None:
        """Run a git command that reads only; its output as UTF-8 text (undecodable bytes replaced, never
        the locale's encoding). `index` points git at another index file (GIT_INDEX_FILE), for commands
        such as `git diff` that refresh the index they use."""
        out = self.git_bytes(*args, index=index)
        return None if out is None else out.decode("utf-8", errors="replace").replace("\r\n", "\n")

    def git_bytes(self, *args: str, index: Path | None = None) -> bytes | None:
        """Run a git command that reads only; its output as bytes (file contents, which may be binary)."""
        env = None if index is None else {**os.environ, "GIT_INDEX_FILE": str(index)}
        try:
            done = subprocess.run(
                ["git", "-C", str(self.root), *args], capture_output=True, check=False, timeout=60, env=env
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout if done.returncode == 0 else None

    def read_bytes(self, path: str) -> bytes | None:
        try:
            return (self.root / path).read_bytes()
        except OSError:
            return None


def _ok(component: str, item: str, message: str, path: str | None = None) -> Finding:
    return Finding(component, item, OK, message, path)


def _missing(
    component: str, item: str, message: str, path: str | None = None, *, blocking: bool = True, fix: str = INIT
) -> Finding:
    return Finding(component, item, MISSING, message, path, blocking, fix)


def _present(ctx: Context, component: str, item: str, path: str, what: str | None = None) -> Finding:
    if ctx.exists(path):
        return _ok(component, item, f"{what} ({path})" if what else path, path)
    return _missing(component, item, f"{what} missing ({path})" if what else f"{path} missing", path)


# --- components ------------------------------------------------------------------------------------


def _spec(ctx: Context) -> Finding:
    """The spec exists: only that, with no rule on pull requests (ADR-20261124-4d76 points 4 and 5)."""
    c, found = "docs", specs.find(ctx.root, ctx.adopted.get("spec"), list(ctx.detection.files) or None)
    if found.several:
        return _missing(c, "docs.spec", specs.how_to_choose(found.several), fix="choose the project's spec")
    if found.path is None:
        return _missing(c, "docs.spec", f"{specs.DEFAULT} missing (what the project does and is for)", specs.DEFAULT)
    if not specs.within(ctx.root, found.path):  # missing, or a link out of the repository (review P8-F01)
        where = "leads out of the repository" if (ctx.root / found.path).exists() else "missing"
        message = f"{found.path} {where} (`[adopted] spec` names it)"
        return _missing(c, "docs.spec", message, found.path, fix="fix [adopted] spec in .swerepo.toml")
    return _ok(c, "docs.spec", f"spec ({'adopted: ' if found.adopted else ''}{found.path})", found.path)


def _docs(ctx: Context) -> list[Finding]:
    c, d = "docs", ctx.detection
    found: list[Finding] = []
    readme = d.documents.get("readme")
    if readme:
        found.append(_ok(c, "docs.readme", readme, readme))
    else:
        found.append(_missing(c, "docs.readme", "README missing", "README.md"))

    adopted_dir = ctx.adopted.get("adr_dir")
    detected = {a.path: a.count for a in d.adr_dirs}
    adr_dir = adopted_dir or next(iter(detected), standard.ADR_DIR)
    if adopted_dir and adopted_dir not in detected and (ctx.root / adopted_dir).is_dir():
        records = [p for p in (ctx.root / adopted_dir).glob("*.md") if p.name.lower() not in standard.NOT_ADRS]
        detected[adopted_dir] = len(records)  # detection looks in the usual folders only
    if adr_dir in detected:
        how = "adopted: " if adopted_dir else ""
        found.append(_ok(c, "docs.adr", f"ADRs ({how}{adr_dir}, {detected[adr_dir]} files)", adr_dir))
    else:
        found.append(_missing(c, "docs.adr", f"ADR folder missing ({adr_dir})", adr_dir))
    if adr_dir == standard.ADR_DIR and not adopted_dir:
        for name in ("README.md", "TEMPLATE.md"):
            path = f"{adr_dir}/{name}"
            if not ctx.exists(path):
                found.append(_missing(c, f"docs.adr-{name.lower()}", f"{path} missing", path))
        found.extend(_adr_index(ctx, adr_dir))

    found.append(_present(ctx, c, "docs.progress", standard.PROGRESS_FILE))
    progress_dir = ctx.adopted.get("progress_dir") or standard.PROGRESS_DIR
    if ctx.folder_has_files(progress_dir):
        found.append(_ok(c, "docs.progress-entries", f"progress entries in {progress_dir}/", progress_dir))
    else:
        found.append(_missing(c, "docs.progress-entries", f"{progress_dir}/ missing (one entry per PR)", progress_dir))

    found.append(_spec(ctx))
    found.extend(_service_docs(ctx))
    found.extend(_grown_services(ctx))
    found.extend(_boundaries(ctx))
    if ctx.state is not None and ctx.state.observability:
        found.append(_present(ctx, c, "docs.observability", standard.OBSERVABILITY))

    changelog = d.documents.get("changelog")
    if not changelog:
        found.append(_missing(c, "docs.changelog", "CHANGELOG.md missing", "CHANGELOG.md"))
    elif _UNRELEASED.search(ctx.read(changelog) or ""):
        found.append(_ok(c, "docs.changelog", f"{changelog} has [Unreleased]", changelog))
    else:
        message = f"{changelog} has no [Unreleased] section"
        found.append(
            _missing(c, "docs.changelog", message, changelog, fix="add an [Unreleased] section to the changelog")
        )

    contributing = d.documents.get("contributing")
    if contributing:
        found.append(_ok(c, "docs.contributing", contributing, contributing))
    else:
        found.append(_missing(c, "docs.contributing", "CONTRIBUTING.md missing", "CONTRIBUTING.md"))
    license_file = d.documents.get("license")
    if license_file:
        found.append(_ok(c, "docs.license", license_file, license_file))
    else:
        found.append(Finding(c, "docs.license", NOT_CHOSEN, "no license chosen (SWERepo never picks one)"))
    return found


def _service_docs(ctx: Context) -> list[Finding]:
    """With service docs on, each listed project's ADR folder, its index and its spec, like the root's (review P10-D,
    change A). Off: nothing asked, whatever stays on disk (P10-D03 point 1)."""
    c, found = "docs", []
    services = ctx.state.service_adr_dirs() if ctx.state else {}
    adopted = ctx.state.project_adopted if ctx.state else {}
    for project, adr_dir in services.items():
        own = adopted.get(project, {})
        if not inside(ctx.root, ctx.root / adr_dir):
            found.append(_missing(c, f"docs.adr.{project}", f"{adr_dir} leads out of the repository", adr_dir,
                                  fix=f'fix [projects.adopted."{project}"] adr_dir in .swerepo.toml'))  # fmt: skip
            continue
        if (ctx.root / adr_dir).is_dir():
            pattern = "*.md" if own.get("adr_dir") else "ADR-*.md"  # its own folder: its own names (review P10-F02)
            records = [p for p in (ctx.root / adr_dir).glob(pattern)
                       if p.is_file() and p.name.lower() not in standard.NOT_ADRS]  # fmt: skip
            count = len(records)
            found.append(_ok(c, f"docs.adr.{project}", f"{project}'s ADRs ({adr_dir}, {count} files)", adr_dir))
            if not own.get("adr_dir"):
                found.extend(_adr_index(ctx, adr_dir, f"docs.adr-index.{project}", f"{project}'s "))
        else:
            message = f"{project}'s ADR folder missing ({adr_dir})"
            found.append(_missing(c, f"docs.adr.{project}", message, adr_dir, fix="swerepo init --only docs"))
        spec = specs.find_in(ctx.root, project, own.get("spec"), list(ctx.detection.files))
        item = f"docs.spec.{project}"
        if spec.several:
            found.append(_missing(c, item, specs.how_to_choose(spec.several, project), fix="choose the project's spec"))
        elif spec.path is None:
            path = f"{project}/{specs.DEFAULT}"
            message = f"{path} missing (what {project} does)"
            found.append(_missing(c, item, message, path, fix="swerepo init --only docs"))
        elif not specs.within(ctx.root, f"{project}/{spec.path}"):
            path = f"{project}/{spec.path}"
            message = f'{path} missing or outside the repository (`[projects.adopted."{project}"] spec` names it)'
            found.append(_missing(c, item, message, path, fix=f'fix [projects.adopted."{project}"] spec'))
        else:
            path = f"{project}/{spec.path}"
            found.append(_ok(c, item, f"{project}'s spec ({'adopted: ' if spec.adopted else ''}{path})", path))
        progress, _ = standard.service_progress(ctx.root, project, adr_dir)  # its own Now and Next (ADR-20261207-b1dd)
        if not inside(ctx.root, ctx.root / progress):  # a link out of the repository, as the ADRs' (review P10-T11)
            message, fix = f"{progress} leads out of the repository", "make it a file in the repository"
            found.append(_missing(c, f"docs.progress.{project}", message, progress, fix=fix))
        elif ctx.exists(progress):
            found.append(_ok(c, f"docs.progress.{project}", f"{project}'s progress ({progress})", progress))
        else:
            message = f"{progress} missing (what {project} is working on)"
            found.append(_missing(c, f"docs.progress.{project}", message, progress, fix="swerepo init --only docs"))
    return found


def _adr_index(ctx: Context, adr_dir: str, item: str = "docs.adr-index", whose: str = "") -> list[Finding]:
    """Whether the ADR index in `adr_dir` lists every ADR file there and nothing else; `whose`: a listed project's
    name for the message, so each project's line says which it is (the services trial)."""
    readme = f"{adr_dir}/README.md"
    text = ctx.read(readme)
    if text is None:
        return []
    try:
        block = find_block(text, style=HTML, marker="swerepo:adr-index")
    except BlockError as error:
        message = f"{readme}: ADR index markers are broken ({error})"
        return [_missing("docs", item, message, readme, fix="fix the ADR index markers")]
    if block is None:
        # init adopts a folder of the person's own, but keeps a README it wrote and the person edited (P8-A09)
        recorded = ctx.state is not None and readme in ctx.state.files()
        fix = "put the ADR index markers back in the ADR README, then swerepo adr index" if recorded else INIT
        return [_missing("docs", item, f"{readme} has no generated ADR index", readme, fix=fix)]
    on_disk = {m.group(0) for p in (ctx.root / adr_dir).glob("ADR-*.md") if (m := _ADR_ID.match(p.name))}
    listed = set(_ADR_ID.findall(block.content))
    unlisted, stale = sorted(on_disk - listed), sorted(listed - on_disk)
    if not unlisted and not stale:
        return [_ok("docs", item, f"{whose}ADR index matches ({len(on_disk)} ADRs)", readme)]
    problems = []
    if unlisted:
        problems.append("not listed: " + ", ".join(unlisted))
    if stale:
        problems.append("listed without a file: " + ", ".join(stale))
    message = f"{whose}ADR index out of date ({'; '.join(problems)})"  # whose, as when current (review P10-T07)
    return [_missing("docs", item, message, readme, fix="swerepo adr index")]


MARKERS = "fix the broken SWERepo block markers"


def _block_finding(component: str, item: str, path: str, text: str) -> Finding:
    try:
        block = find_block(text, style=comment_style(path))
    except BlockError as error:
        return _missing(component, item, f"{path}: SWERepo block markers are broken ({error})", path, fix=MARKERS)
    if block is None:
        return _missing(component, item, f"{path} has no SWERepo block", path)
    return _ok(component, item, f"{path} has the SWERepo block", path)


def _agents(ctx: Context) -> list[Finding]:
    c = "agents"
    found: list[Finding] = []
    hosts = ctx.state.hosts if ctx.state and ctx.state.hosts_chosen else list(ctx.detection.hosts)
    text = ctx.read("AGENTS.md")
    if text is None:
        found.append(_missing(c, "agents.block", "AGENTS.md missing", "AGENTS.md"))
    else:
        found.append(_block_finding(c, "agents.block", "AGENTS.md", text))
    if "claude" in hosts:
        claude = ctx.read("CLAUDE.md")
        if claude is None:
            found.append(_missing(c, "agents.claude", "CLAUDE.md missing (Claude Code is in use)", "CLAUDE.md"))
        elif any(line.strip() == "@AGENTS.md" for line in claude.splitlines()):
            found.append(_ok(c, "agents.claude", "CLAUDE.md imports AGENTS.md", "CLAUDE.md"))
        else:
            found.append(_missing(c, "agents.claude", "CLAUDE.md doesn't import AGENTS.md (@AGENTS.md)", "CLAUDE.md"))
    if "antigravity" in hosts or "gemini" in hosts:
        gemini = ctx.read("GEMINI.md")
        if gemini is not None and "AGENTS.md" in gemini:
            found.append(_ok(c, "agents.gemini", "GEMINI.md points to AGENTS.md", "GEMINI.md"))
        else:
            found.append(_missing(c, "agents.gemini", "GEMINI.md missing or doesn't point to AGENTS.md", "GEMINI.md"))
    found.extend(_agents_tools(ctx))
    observability = bool(ctx.state and ctx.state.observability)
    absent = [path for path in standard.runbooks(observability) if not ctx.exists(path)]
    if absent:
        names = ", ".join(Path(p).name for p in absent)
        found.append(_missing(c, "agents.runbooks", f"docs/agents/ runbooks missing: {names}", "docs/agents"))
    else:
        found.append(_ok(c, "agents.runbooks", "docs/agents/ runbooks", "docs/agents"))
    found.extend(_editor_commands(ctx, hosts))
    return found


def _editor_commands(ctx: Context, hosts: list[str]) -> list[Finding]:
    """The chosen editors' commands for the runbooks (v0.4): starter files, so only whether they exist, and never
    blocking, since a repository set up before v0.4 has none until `init` writes them (review P11-D07)."""
    commands = standard.editor_commands(hosts, bool(ctx.state and ctx.state.observability))
    if not commands:
        return []
    absent = [path for _, _, path in commands if not ctx.exists(path)]
    if not absent:
        return [_ok("agents", "agents.commands", "editor commands for the runbooks", None)]
    if len(absent) <= 4:  # one editor's worth: the paths themselves
        message = f"editor commands for the runbooks missing: {', '.join(absent)}"
    else:  # more, grouped by editor, so the fix isn't buried (review P11-F09)
        counts = {host: sum(1 for h, _, p in commands if h == host and p in absent) for host, _, _ in commands}
        named = [f"{standard.HOST_NAMES.get(h, h)} ({n})" for h, n in counts.items() if n]
        message = f"editor commands for the runbooks missing: {', '.join(named)}"
    return [_missing("agents", "agents.commands", message, None, blocking=False, fix="swerepo init --only agents")]


def _ci_unchanged(ctx: Context) -> Record | None:
    return _unchanged(ctx, standard.CI_WORKFLOW)


def _unchanged(ctx: Context, path: str) -> Record | None:
    """A workflow's record while the file is as SWERepo wrote it, or differs only by newer action pins
    (Dependabot's, review P8-K06); None otherwise: an edited workflow may install differently, so what it runs
    can't be told (review P8-K)."""
    record = ctx.state.files().get(path) if ctx.state else None
    text = ctx.read(path) if record is not None else None
    if record is None or text is None:
        return None
    # as rendered, not merged: after `update --merge` the record's `written` holds the person's edits (PR #25 review)
    if record.written == record.rendered and file_fingerprint(text, record.template) == record.written:
        return record
    return record if ctx.store is not None and _only_newer_pins(ctx.store, record, text) else None


def _ci_projects(ctx: Context, record: Record) -> list[tuple[str, str, list[str]]]:
    """(folder, lint, kept linters) for each project the recorded workflow runs: the root, then each listed one. From
    the workflow's recorded inputs; for an older record without them, from `[values] lint`, `[adopted] linters` and
    `[projects.inputs]`, as `init` reads them."""
    try:
        inputs = rebuild.workflow_from(record.inputs) if record.inputs is not None else None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        inputs = None
    if inputs is not None:
        listed = [(p.folder, p.lint, list(p.linters)) for p in inputs.projects]
        return [*([(".", inputs.lint, list(inputs.linters))] if inputs.root else []), *listed]
    state = ctx.state
    assert state is not None  # a record comes from the state file
    recorded = state.values.get("lint")
    adopted = [str(name) for name in state.adopted.get("linters") or [] if name in ci.KEPT_LINT]
    lint = str(recorded) if recorded in ("ruff", "gradual") else "kept" if adopted else "ruff"
    found = [(".", lint, adopted if lint == "kept" else [])]
    for folder, values in state.project_inputs.items():
        project = ci.Project.from_inputs(folder, values)
        if project is not None:
            found.append((folder, project.lint, list(project.linters)))
    return found


def _typecheck(ctx: Context) -> list[Finding]:
    """The type check the recorded workflow runs, while it is as SWERepo wrote it (v0.4, change C): `↑` while it only
    warns, with the command that makes it fail the job, and a warning for each project whose local `Type check:` won't
    find the checker, as init's plan says (review P11-D11 point 2, P11-F05)."""
    record = _ci_unchanged(ctx)
    try:
        inputs = rebuild.workflow_from(record.inputs) if record is not None and record.inputs is not None else None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        inputs = None
    if inputs is None or not inputs.typecheck:
        return []
    checker, found = inputs.typecheck, []
    if inputs.typecheck_advisory:
        message = (f"type check: {checker} only warns; once its errors are fixed, swerepo init --typecheck-enforce "
                   "makes it fail the job")  # fmt: skip
        found.append(Finding("ci", "ci.typecheck", OUTDATED, message, standard.CI_WORKFLOW, fix=TYPECHECK_ENFORCE))
    else:
        found.append(_ok("ci", "ci.typecheck", f"type check: {checker}", standard.CI_WORKFLOW))
    for project in ([inputs.root_project] if inputs.root else []) + inputs.projects:
        if ci.typecheck_missing_locally(project, checker):  # as init's plan says (P11-F05)
            where = "the project's" if project.folder == "." else f"{project.folder}/'s"
            message = f"{checker} isn't among {where} installed dependencies: CI adds it; add it to run it locally too"
            fix = ci.tools_fix(ctx.root, project.folder, [checker])
            item = f"ci.typecheck.{checker}" + ("" if project.folder == "." else f".{project.folder}")
            found.append(_missing("ci", item, message, project.folder, blocking=False, fix=fix))
    return found


def _ci_tools(ctx: Context) -> list[Finding]:
    """The tools each project's CI jobs run that `uv sync` won't install: a warning, never blocking (review P8-K):
    CI fails without them anyway, and the names read are declared ones, so a tool installed through another (pytest
    through pytest-cov) would be reported though CI runs it. The same text as `init`'s plan note."""
    record = _ci_unchanged(ctx)
    if record is None:
        return []
    found = []
    for folder, lint, linters in _ci_projects(ctx, record):
        if folder != "." and not inside(ctx.root, ctx.root / folder):  # never read through a link out (P8-K08)
            continue
        if ci.install_command(ctx.root, folder)[0] is None:  # nothing CI can install there: no advice to give
            continue
        missing = ci.missing_tools(ctx.root, folder, ci.tools_needed(lint, linters))
        if missing:
            # never pyproject.toml's path, which would stand in for a record finding on it (review P8-K04)
            item, path = ("ci.tools", None) if folder == "." else (f"ci.tools.{folder}", folder)
            message = ci.missing_tools_note(ctx.root, folder, missing)
            fix = ci.tools_fix(ctx.root, folder, missing)
            found.append(_missing("ci", item, message, path, blocking=False, fix=fix))
    return found + _stack_tools(ctx, record)


_STACK_TOOLS = {"go": ("go", "golangci-lint"), "rust": ("cargo",), "node": ("node", "npm")}


def _stack_tools(ctx: Context, record: Record) -> list[Finding]:
    """Go's, Rust's and Node's tools that AGENTS.md's commands run and this machine doesn't have on its PATH: a
    warning, never blocking, as Python's are (ADR-20261208-4d3b, change E.4). CI installs its own, job by job: its
    governance job isn't asked (found by the trial on GitHub, where every pull request was warned of pnpm)."""
    if not ctx.local:
        return []
    try:
        inputs = rebuild.workflow_from(record.inputs) if record.inputs is not None else None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        inputs = None
    stacks = inputs.stacks if inputs is not None else set()
    found = []
    projects = [*([inputs.root_other] if inputs.root_other else []), *inputs.projects] if inputs is not None else []
    pnpm = ("pnpm",) if any(p.manager == "pnpm" for p in projects) else ()
    for stack, tools in _STACK_TOOLS.items():
        needed = (*tools, *(pnpm if stack == "node" else ()))
        missing = [tool for tool in needed if stack in stacks and shutil.which(tool) is None]
        if missing:
            name = {"go": "Go", "rust": "Rust", "node": "Node"}[stack]
            them = "them" if len(missing) > 1 else "it"
            message = f"{' and '.join(missing)} not on this machine's PATH: AGENTS.md's {name} commands need {them}"
            fix = {"go": "install Go and golangci-lint", "rust": "install Rust with rustup",
                   "node": f"install {' and '.join(missing)}"}[stack]  # fmt: skip
            found.append(_missing("ci", f"ci.tools.{stack}", message, blocking=False, fix=fix))
    return found


_COMMANDS_LINE = re.compile(r"^- (Test|Lint): (.*)$", re.MULTILINE)


def _agents_tools(ctx: Context) -> list[Finding]:
    """The tools `AGENTS.md`'s test and lint commands run through `uv run` that `uv sync` won't install: a warning, as
    `init`'s plan says it (ADR-20261125-5f22 point 5). Read from the block itself, and only while it is as SWERepo
    wrote it, so the commands are the verified ones, never `[values]` edited apart from it (review P8-K09). Left out
    when `ci.tools` speaks for the same project in this run (review P8-K06); a Makefile target or Poetry runs its own
    tools."""
    record = ctx.state.blocks().get("AGENTS.md") if ctx.state else None
    text = ctx.read("AGENTS.md") if record is not None else None
    if record is None or text is None or ci.install_command(ctx.root)[0] is None:
        return []
    try:
        block = find_block(text, style=HTML)
    except BlockError:
        return []
    if block is None or record.written != record.rendered or fingerprint(block.content) != record.written:
        return []  # edited, or merged with the person's edits: the commands may install differently (PR #25 review)
    lines = {kind.lower(): re.findall(r"`([^`]+)`", rest) for kind, rest in _COMMANDS_LINE.findall(block.content)}
    needed = uv_run_tools({"test": lines.get("test", []), "lint": lines.get("lint", [])})
    ci_record = _ci_unchanged(ctx) if "ci" in ctx.checking else None
    if ci_record is not None:  # ci.tools speaks for the root's CI tools; AGENTS.md's others are said here (PR #25)
        root = next(((lint, kept) for folder, lint, kept in _ci_projects(ctx, ci_record) if folder == "."), None)
        covered = set(ci.tools_needed(*root)) if root is not None else set()
        needed = [tool for tool in needed if tool not in covered]
    missing = ci.missing_tools(ctx.root, ".", needed)
    if not missing:
        return []
    message = ci.AGENTS_TOOLS + ci.missing_tools_note(ctx.root, ".", missing)  # init's words (review P8-K)
    return [_missing("agents", "agents.tools", message, blocking=False, fix=ci.tools_fix(ctx.root, ".", missing))]


# How GitHub's settings get applied: in a terminal, shown and asked first; otherwise by name (ADR-20261125-5f22)
APPLY_GITHUB = "swerepo init --only github (in a terminal), or with --yes --apply-github"
RULESET_WAITS = "merge the setup pull request, then swerepo init --only github"


def _ci_fix(ctx: Context) -> str:
    """`init` writes the CI and ruff's settings only for a project uv installs with a Python version standard 1
    knows; otherwise its plan says why, and that is the person's to change (review P8-A09)."""
    if ci.install_command(ctx.root)[0] is not None and ci.python_versions(ctx.detection)[0]:
        return INIT
    if _root_stack(ctx) in ("go", "rust", "node"):  # init writes their root's jobs too (review P12-F05)
        return INIT
    return "make the project one CI can install: swerepo init --only ci --dry-run says why it can't"


def _root_stack(ctx: Context) -> str | None:
    """The stack of the root's own jobs, as `init` gives them; None without one."""
    listed, skipped = (ctx.state.projects_listed, ctx.state.projects_not_covered) if ctx.state else ([], [])
    return ci.root_stack(ctx.root, listed, ctx.detection.files, skipped)


def _covered_below(ctx: Context, skipped: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The projects below the root that `--projects` can list, a workspace's members left out."""
    return [p.path for p in ctx.detection.projects
            if p.path not in (".", *skipped) and ci.coverable(ctx.root, p, ctx.detection.files)]  # fmt: skip


def _rootless(ctx: Context) -> bool:
    """A set-up repository with no root project of a stack SWERepo covers, no project of another
    kind there, and projects below it: swerepo-ci.yml covers the listed projects only (ADR-20261207-7a95, change A).
    A root with a project of another kind isn't: its CI fails as before (review P10-T12)."""
    if ctx.state is None or _root_stack(ctx) is not None:
        return False
    projects = ctx.detection.projects
    files = ctx.detection.files
    other = any(p.path == "." and not ci.coverable(ctx.root, p, files) for p in projects)
    return not other and any(p.path != "." and p.kind in ci.KIND_STACKS for p in projects)


def _rootless_written(ctx: Context) -> bool:
    """swerepo-ci.yml was written for a repository without a root project (recorded with `root = "false"`), not for a
    root project that has gone since (review P11-F06)."""
    record = ctx.state.files().get(standard.CI_WORKFLOW) if ctx.state else None
    return record is not None and (record.inputs or {}).get("root") == "false"


def _rootless_fix(ctx: Context) -> str:
    """How a repository without a root project gets swerepo-ci.yml: its listed projects' jobs and, with the github
    component, a ruleset requiring ci-ok again (review P11-D02 point 6)."""
    listed = ctx.state.projects_listed if ctx.state else []
    skipped = ctx.state.projects_not_covered if ctx.state else []
    projects = "" if listed else f" --projects {','.join(_covered_below(ctx, skipped))}"
    return f"swerepo init --only ci,github{projects}"


def _workspace(ctx: Context) -> list[Finding]:
    """A Python project below the root that is a member of the root's uv workspace: a warning, since it may be meant,
    with how to take it out (finding 6 of the trials after PR #41: `uv init` added one unasked)."""
    listed = ctx.state.projects_listed if ctx.state else []  # listing a member says it's meant ("Change E, cont.")
    below = [p.path for p in ctx.detection.projects if p.path != "." and p.kind == "python" and p.path not in listed]
    found = []
    for folder in ci.workspace_members(ctx.root, below):
        # a detected folder's name isn't checked as --projects' are: quoted, so it's safe to paste (Copilot on PR #42)
        fix = (f"to make it stand on its own, take it out of [tool.uv.workspace] members, then run uv lock and uv lock "
               f"--directory {shlex.quote(folder)}; if it's meant, run uv lock after changing members")  # fmt: skip
        item = f"ci.workspace:{folder}"
        found.append(_missing("ci", item, ci.workspace_note(folder), folder, blocking=False, fix=fix))
    return found


def _ci_never_written(ctx: Context) -> Finding:
    """`ci` was never set up because 0.3 had no CI without a root project (trial B after PR #41): said as missing,
    with how to add it, never as "not chosen", which reads as the person's choice. A workflow of the repository's own
    that runs pytest may test the projects already: named too (Copilot on PR #42). A warning: a repository set up
    with 0.3 doesn't start failing when SWERepo is upgraded (review P11-D02 point 6)."""
    found = sorted(p.path for p in ctx.detection.projects if p.path != ".")
    names = ", ".join(f"{path}/" for path in found)
    own = sorted(w.path.rsplit("/", 1)[-1] for w in ctx.detection.workflows if _runs_tests(w))
    message = "no swerepo-ci.yml: without a root project, it covers the projects --projects lists"
    fix = _rootless_fix(ctx)
    if own:
        message += f"; your own {', '.join(own)} runs tests"
        fix += ", or name your own workflow's checks under [github] extra_required_checks"
    else:
        message += f", and no workflow runs pytest, so nothing tests {names} on pull requests"
    return _missing("ci", "ci.workflow", message, blocking=False, fix=fix)


def _runs_tests(workflow) -> bool:
    return workflow.runs_pytest or workflow.runs_go_test or workflow.runs_cargo_test or workflow.runs_node_test


def _ci(ctx: Context) -> list[Finding]:
    c, d = "ci", ctx.detection
    found: list[Finding] = []
    text = ctx.read(standard.CI_WORKFLOW)
    rootless = _rootless(ctx)
    waiting = rootless and text is None  # a warning while it is missing (review P10-T08, P11-D02 point 6)
    if waiting:
        # once SWERepo wrote it for the listed projects, the ruleset requires ci-ok: deleting it fails (P11-F06)
        written = _rootless_written(ctx)
        message = "swerepo-ci.yml missing: without a root project, it covers the projects --projects lists"
        if written:
            message = "swerepo-ci.yml removed (SWERepo wrote it for the projects --projects lists): ci-ok never runs"
        fix = _rootless_fix(ctx)
        found.append(_missing(c, "ci.workflow", message, standard.CI_WORKFLOW, blocking=written, fix=fix))
    elif text is None:
        others = [w.path.rsplit("/", 1)[-1] for w in d.workflows if _runs_tests(w)]
        note = f" (you run tests in {', '.join(others)}: kept)" if others else ""
        found.append(
            _missing(c, "ci.workflow", f"swerepo-ci.yml missing{note}", standard.CI_WORKFLOW, fix=_ci_fix(ctx))
        )
    else:
        _, why = ci.install_command(ctx.root)
        stack = _root_stack(ctx)
        if stack is None and "test" in workflow_jobs(text) and _ci_unchanged(ctx) is not None:
            # the root's jobs install a project that is gone: moved into services/, say (ADR-20261207-b1dd); only
            # while the workflow is SWERepo's, since an edited one may install elsewhere now (Copilot on PR #41)
            message = f"swerepo-ci.yml installs the root project ({why.split(':')[0]} now): every pull request fails"
            fix = (
                "give the root a project again (a pyproject.toml with a [project] table, and a first test), or "
                f"rewrite swerepo-ci.yml for the projects below it: {_rootless_fix(ctx)}"
            )
            found.append(_missing(c, "ci.workflow", message, standard.CI_WORKFLOW, fix=fix))
        else:
            found.append(_ok(c, "ci.workflow", "swerepo-ci.yml", standard.CI_WORKFLOW))
        found.append(_ci_ok(text))
        root_jobs = "test" in workflow_jobs(text) or not rootless  # without a root project, only the listed ones'
        found.extend(_python_matrix(ctx, text, root=root_jobs and stack == "python"))
        found.extend(_rust_toolchains(ctx))
        files = list(ctx.detection.files)
        listed = ctx.state.projects_listed if ctx.state else []  # the root's pytest leaves them out (P10-T05)
        found.extend(_node_projects(ctx))
        if root_jobs and stack == "node":
            found.extend(_node_tests(ctx, ".", listed))
        elif root_jobs and stack in ("go", "rust"):  # Go's and Rust's test commands pass with none (P12-D07 point 4)
            if not ci.stack_has_tests(ctx.root, files, ".", stack, ignore=listed):
                message = f"no tests yet: {_STACK_TEST[stack]} passes with none, so CI tests nothing: write a real one"
                found.append(_missing(c, "ci.tests", message, blocking=False))
        elif root_jobs and not ci.project_has_tests(ctx.root, files, ignore=listed):  # the test job fails (5f22)
            message = "no tests yet: the test job fails until there is one (a real test: docs/agents/prepare-pr.md)"
            found.append(_missing(c, "ci.tests", message, blocking=False))
        for folder in listed:  # each listed project's own job (P8-G01)
            kind = ci.stack_of(ctx.root, folder)
            if kind == "node":
                found.extend(_node_tests(ctx, folder, listed))
            elif kind in ("go", "rust"):
                if not ci.stack_has_tests(ctx.root, files, folder, kind, ignore=listed):
                    message = f"{folder}/: no tests yet: {_STACK_TEST[kind]} passes with none, so CI tests nothing"
                    found.append(_missing(c, f"ci.tests.{folder}", message, folder, blocking=False))
            elif not ci.project_has_tests(ctx.root, files, folder):
                message = f"{folder}/: no tests yet: its test job fails until there is one"
                found.append(_missing(c, f"ci.tests.{folder}", message, folder, blocking=False))
        found.extend(_ci_tools(ctx))
        found.extend(_typecheck(ctx))
        found.extend(_workspace(ctx))

    detected = {linter.name for linter in d.linters}
    kept = [str(name) for name in ctx.adopted.get("linters", [])]
    unfound = [name for name in kept if name not in detected]
    root_stack = _root_stack(ctx)
    if rootless:
        pass  # nothing at the root to lint: each listed project has its own lint job (ci.projects)
    elif root_stack == "node":
        found.append(_node_linter(ctx))
    elif root_stack in ("go", "rust"):  # their linters come with the toolchain and CI (P12-D07 point 3)
        found.append(_ok(c, "ci.linter", f"linting: {_STACK_LINTERS[root_stack]}"))
    elif "ruff" in detected:
        found.append(_ok(c, "ci.linter", "linting: ruff"))
    elif kept and unfound:
        message = f"linting: {', '.join(unfound)} kept, but no configuration found (pyproject, own files, pre-commit)"
        found.append(Finding(c, "ci.linter", UNKNOWN, message))
    elif kept or detected:
        found.append(_ok(c, "ci.linter", f"linting: {', '.join(kept or sorted(detected))} (kept)"))
    else:
        message = "no linter or formatter configured (ruff, or the project's own)"
        found.append(_missing(c, "ci.linter", message, fix=_ci_fix(ctx)))
    if d.seamspec:
        found.append(_seamspec_excluded(ctx, detected))
    if d.is_monorepo or (ctx.state is not None and ctx.state.projects_listed):
        found.extend(_projects_covered(ctx, text or "", waiting))
    if text is not None and "dependency-review:" in text:
        found.append(_dependency_graph(ctx))
    # The wait belongs to the github component: without it, a ruleset is the person's own (review P5-F10).
    github_chosen = ctx.state is not None and "github" in ctx.state.components
    committed = _read_json(ctx, github.RULESET_FILE) if github_chosen and ctx.exists(github.RULESET_FILE) else None
    # advisory: recorded so, with no Copilot rule in the committed ruleset (review P10-D01 point 3)
    advisory = github_chosen and ctx.state.github.get("copilot_advisory") is True
    if text is not None and committed is not None:  # the committed ruleset decides
        rule = github.has_copilot_review(committed)
        found.append(_copilot_wait(rule or advisory, text, advisory and not rule))
    elif text is not None and github_chosen and "copilot_review" in ctx.state.github:
        on = ctx.state.github["copilot_review"] is True
        found.append(_copilot_wait(on, text, on and advisory))
    return found


_JOB = re.compile(r"^  (?P<job>[A-Za-z_][\w-]*):\s*(?:#.*)?$")
_NEEDS_INLINE = re.compile(r"^    needs:\s*(?P<value>[^#]*?)\s*(?:#.*)?$")
_LIST_ITEM = re.compile(r"^      -\s*(?P<item>[\w-]+)\s*(?:#.*)?$")
_MATRIX = re.compile(r"^ +python:\s*\[(?P<items>[^\]]*)\]\s*(?:#.*)?$")


def workflow_jobs(text: str) -> dict[str, list[str]]:
    """The jobs of a workflow SWERepo wrote, each with its `needs:`, read from the text (two-space indents)."""
    jobs: dict[str, list[str]] = {}
    current: str | None = None
    in_jobs = in_needs_list = False
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue  # a comment, even at column 0, doesn't end `jobs:` (review: Copilot on PR #8)
        if not line.startswith(" ") and line.strip():
            in_jobs, current = line.split("#", 1)[0].strip() == "jobs:", None
            continue
        if not in_jobs:
            continue
        if job := _JOB.match(line):
            current, in_needs_list = job["job"], False
            jobs[current] = []
            continue
        if current is None:
            continue
        if needs := _NEEDS_INLINE.match(line):
            value = needs["value"].strip()
            in_needs_list = not value
            jobs[current] = [n.strip() for n in value.strip("[]").split(",") if n.strip()] if value else []
        elif in_needs_list and (item := _LIST_ITEM.match(line)):
            jobs[current].append(item["item"])
        elif line.strip() and not line.startswith("      "):
            in_needs_list = False
    return jobs


ADVISORY_STEP = "wait for Copilot's review while one is coming"  # the advisory job's own step (ci/job-copilot-advisory)


def _copilot_wait(review_on: bool, text: str, advisory: bool = False) -> Finding:
    """swerepo-ci.yml waits for Copilot's review exactly when the github component turned it on (ADR-a359, P5-F01),
    with the job for the kind chosen: required or advisory (review P10-D01 point 3)."""
    c, item = "ci", "ci.copilot-review"
    waits = "copilot-review" in workflow_jobs(text).get("ci-ok", [])
    job_advisory = waits and ADVISORY_STEP in job_blocks(text).get("copilot-review", "")
    if review_on and waits and job_advisory and not advisory:
        message = ("swerepo-ci.yml's copilot-review is advisory, but the ruleset requires Copilot's review: pull "
                   "requests could merge without it")  # fmt: skip
        return _missing(c, item, message, standard.CI_WORKFLOW, fix="swerepo init --only github,ci")
    if review_on and waits and advisory and not job_advisory:
        message = "swerepo-ci.yml's copilot-review isn't the advisory one recorded in .swerepo.toml"
        return _missing(c, item, message, standard.CI_WORKFLOW, blocking=False, fix="swerepo init --only github,ci")
    if review_on and not waits:
        message = "swerepo-ci.yml doesn't wait for the Copilot review the ruleset requests: swerepo init --only github"
        return _missing(c, item, message, standard.CI_WORKFLOW, fix="swerepo init --only github")
    if waits and not review_on:
        message = "swerepo-ci.yml waits for a Copilot review the ruleset doesn't request: every pull request would fail"
        fix = "make swerepo-ci.yml and the ruleset agree on Copilot's review"
        return _missing(c, item, message, standard.CI_WORKFLOW, fix=fix)
    message = "waits for Copilot's review" if waits else "no Copilot review to wait for"
    if waits and job_advisory:
        message = "waits for Copilot's review while one is coming (advisory)"
    return _ok(c, item, message, standard.CI_WORKFLOW)


def _dependency_graph(ctx: Context) -> Finding:
    """Dependency review fails ci-ok while GitHub's dependency graph is off (PR #9; ADR-20261123-4e40 point 8)."""
    c, item = "ci", "ci.dependency-graph"
    if ctx.hub is None:
        return Finding(c, item, UNKNOWN, ctx.cant_tell("dependency graph"))
    try:
        if ctx.hub.repo().get("private") is True:  # dependency-review is skipped by design there (P5-F06)
            return _ok(c, item, "dependency graph: not needed (private repository: dependency-review is skipped)")
        if ctx.hub.dependency_graph():
            return _ok(c, item, "GitHub's dependency graph is on (dependency-review needs it)")
    except github.GitHubError as error:
        return Finding(c, item, UNKNOWN, f"dependency graph: can't read GitHub ({github.explain(error).text()})")
    message = "GitHub's dependency graph is off: dependency-review fails ci-ok (Settings → Advanced Security)"
    return _missing(c, item, message, fix="turn on GitHub's dependency graph (Settings → Advanced Security)")


CI_OK = "make ci-ok in swerepo-ci.yml wait for every job"


def _ci_ok(text: str) -> Finding:
    """`ci-ok` waits for every other job (spec §6.2): the ruleset requires only it."""
    c, item = "ci", "ci.ci-ok"
    jobs = workflow_jobs(text)
    if "ci-ok" not in jobs:
        return _missing(c, item, "swerepo-ci.yml has no ci-ok job", standard.CI_WORKFLOW, fix=CI_OK)
    left_out = [job for job in jobs if job != "ci-ok" and job not in jobs["ci-ok"]]
    if left_out:
        message = f"ci-ok doesn't wait for {', '.join(left_out)}: a failure there wouldn't block a merge"
        return _missing(c, item, message, standard.CI_WORKFLOW, fix=CI_OK)
    return _ok(c, item, "ci-ok waits for every job", standard.CI_WORKFLOW)


def _versions(items: list[str]) -> str:
    return f"{items[0]}–{items[-1]}" if len(items) > 1 else (items[0] if items else "none")


def job_blocks(text: str) -> dict[str, str]:
    """Each job's lines (two-space indents), by job name; comment lines left out."""
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    in_jobs = False
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if not line.startswith(" ") and line.strip():
            in_jobs, current = line.split("#", 1)[0].strip() == "jobs:", None
            continue
        if in_jobs and (job := _JOB.match(line)):
            current = job["job"]
            blocks[current] = []
        elif in_jobs and current is not None:
            blocks[current].append(line)
    return {name: "\n".join(lines) for name, lines in blocks.items()}


def _node_tests(ctx: Context, folder: str, listed: list[str]) -> list[Finding]:
    """A Node project without a test file: its test job fails, or tests nothing when its command passes with none. A
    workspace with listed members is its other members: each one nothing tests is named (review P14-D12)."""
    files, item = ctx.detection.files, "ci.tests" if folder == "." else f"ci.tests.{folder}"
    where = "" if folder == "." else f"{folder}/: "
    skipped = ctx.state.projects_not_covered if ctx.state else []
    members = [member for member, _ in node.read(ctx.root, folder, files, listed, skipped).members]
    if members:
        without = [member for member in members if not node.can_test(ctx.root, member, files)]
        message = f"{where}{node.untested_note(without, len(without) < len(members))}"
        return [_missing("ci", item, message, blocking=False)] if without else []
    if node.has_tests(files, folder, listed):
        return []
    message = f"{where}no tests yet: its test job fails until there is one"
    if node.passes_without_tests(node.manifest(ctx.root, folder)):
        message = f"{where}no tests yet: its test command passes with none, so CI tests nothing: write a real one"
    return [_missing("ci", item, message, None if folder == "." else folder, blocking=False)]


def _node_linter(ctx: Context) -> Finding:
    """What lints the root's Node project, or its workspace's members, as its jobs run it."""
    listed, skipped = (ctx.state.projects_listed, ctx.state.projects_not_covered) if ctx.state else ([], [])
    found = node.read(ctx.root, ".", ctx.detection.files, listed, skipped)
    used: dict[str, list[str]] = {}  # each linter, with the folders it runs in
    for folder, checks in [(".", found.checks), *found.members]:
        for check in (check for check in checks if node.CHECKS[check] == "lint"):
            own = check != node.PINNED_BIOME
            run = node.command(check, found.manager or "npm") if own else "biome, at SWERepo's version"
            used.setdefault(run, []).append(folder)
    said = [run if folders == ["."] else f"{run} in {', '.join(folders)}" for run, folders in used.items()]
    return _ok("ci", "ci.linter", f"linting: {'; '.join(said)}")


def _node_jobs(ctx: Context, project: ci.Project, now: ci.Project) -> list[Finding]:
    """A Node project's jobs, as recorded, still match its files: the manager, the lock file, the Node versions and the
    scripts or tools they run (change I.2). A missing lock file is a warning: CI installs whatever is newest."""
    name, where = ("", "") if project.folder == "." else (f":{project.folder}", f"{project.folder}/: ")
    lock = "pnpm-lock.yaml" if now.manager == "pnpm" else "package-lock.json"
    at = f" at {'the root' if now.workspace == '.' else now.workspace + '/'}" if now.workspace else ""
    found = []
    if not now.lock:
        message = f"{where}no lock file: commit {lock}{at}, so CI installs the versions you do"
        found.append(_missing("ci", f"ci.node-lock{name}", message, blocking=False))
    versions = now.node_file or ", ".join(now.node)
    changed = []
    if project.manager != now.manager:
        changed.append(f"the package manager (now {now.manager})")
    if project.lock != now.lock:
        changed.append(f"the lock file (now {now.lock or 'none'})")
    if (project.node_file, project.node) != (now.node_file, now.node):
        changed.append(f"the Node versions (now {versions})")
    if project.checks != now.checks:
        runs = ", ".join(node.command(check, now.manager) for check in now.checks)
        changed.append(f"what its jobs run (now {runs or 'its members only'})")
    if changed:
        message = f"{where}swerepo-ci.yml is behind the project: {'; '.join(changed)} changed: swerepo update"
        found.append(Finding("ci", f"ci.node{name}", OUTDATED, message, standard.CI_WORKFLOW))
    else:
        message = f"{where}tests Node {versions} with {now.manager}"
        found.append(_ok("ci", f"ci.node{name}", message, standard.CI_WORKFLOW))
    return found


def _node_projects(ctx: Context) -> list[Finding]:
    """Each Node project, as recorded, still matches its files: what its jobs run (`_node_jobs`), and its workspace: the
    packages built before its checks, and the members its jobs check (ADR-20261226-1e88, changes C and I.2). Only while
    the workflow is SWERepo's."""
    record = _ci_unchanged(ctx)
    try:
        inputs = rebuild.workflow_from(record.inputs) if record is not None and record.inputs is not None else None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        inputs = None
    if inputs is None:
        return []
    listed = [p.folder for p in inputs.projects]
    skipped = ctx.state.projects_not_covered if ctx.state else []
    found = []
    for project in ([inputs.root_other] if inputs.root_other else []) + inputs.projects:
        if project.stack != "node" or not (ctx.root / project.folder / node.MANIFEST).is_file():
            continue
        manager, problem = node.manager(ctx.root, project.folder, ctx.detection.files)
        if manager is None:  # its jobs run as recorded, with a manager the files no longer name
            item = "ci.node" if project.folder == "." else f"ci.node:{project.folder}"
            found.append(_missing("ci", item, problem, standard.CI_WORKFLOW, blocking=False))
            continue
        now = ci.stack_project(ctx.root, project.folder, "node", project.lint, listed=listed,
                               files=ctx.detection.files, skipped=skipped)  # fmt: skip
        found.extend(_node_jobs(ctx, project, now))
        for folder in ci.pinned_lint(now):
            if why := node.pinned_unread(ctx.root, folder, ctx.detection.files):
                found.append(_missing("ci", f"ci.node-lint:{folder}", f"{folder}/: {why}", blocking=False))
        if project.folder == "." and ctx.detection.seamspec:
            # with a member listed its jobs check the others in their folders, but its tools still run at the root
            checks = project.checks or node.choose_checks(ctx.root, ".")[0]
            for tool, line in node.reads_locked(ctx.root, checks, ctx.detection.files):
                message = f"{tool} would touch locked SeamSpec rules when run locally: {line}"
                found.append(_missing("ci", f"ci.seamspec-excluded:{tool}", message, blocking=False, fix=line))
        if not any((project.workspace, project.builds, project.members, now.workspace, now.builds, now.members)):
            continue
        item = "ci.node-workspace" if project.folder == "." else f"ci.node-workspace:{project.folder}"
        where = "" if project.folder == "." else f"{project.folder}/: "
        changed = []
        if project.workspace != now.workspace:
            changed.append("which workspace it is a member of")
        if project.builds != now.builds:
            changed.append(f"the packages to build first (now {', '.join(now.builds) or 'none'})")
        if project.members != now.members:
            names = ", ".join(ci.NodeMember.from_line(line).folder for line in now.members)
            changed.append(f"the members its jobs check, or how (now {names or 'none'})")
        if changed:
            message = f"{where}swerepo-ci.yml is behind the workspace: {'; '.join(changed)} changed: swerepo update"
            found.append(Finding("ci", item, OUTDATED, message, standard.CI_WORKFLOW))
        else:
            built = f"builds {', '.join(now.builds)} first" if now.builds else "no package to build first"
            found.append(_ok("ci", item, f"{where}workspace: {built}", standard.CI_WORKFLOW))
    return found


def _python_matrix(ctx: Context, text: str, *, root: bool = True) -> list[Finding]:
    """Each test job's matrix matches what its project declares (spec §6.2): the root's `test` job (when there is a
    root project), and each listed project's `test-<name>` job against that project's own `requires-python`
    (review: Copilot on PR #8, P11-D02 point 5)."""
    c = "ci"
    blocks = job_blocks(text)
    listed = ctx.state.projects_listed if ctx.state else []
    found: list[Finding] = []
    # Python's jobs only (P12-D07)
    python = [f for f in listed if ci.stack_of(ctx.root, f) not in ("go", "rust", "node")]
    jobs = [*([(".", "test")] if root else []), *((f, "test-" + ci.Project(f, "", []).job) for f in python)]
    for folder, job in jobs:
        item = "ci.python-matrix" if folder == "." else f"ci.python-matrix:{folder}"
        where = "" if folder == "." else f"{folder}/: "
        match = next((m for line in blocks.get(job, "").splitlines() if (m := _MATRIX.match(line))), None)
        if match is None:
            message = f"{where}can't find the Python versions of the {job} job in swerepo-ci.yml"
            found.append(Finding(c, item, UNKNOWN, message, standard.CI_WORKFLOW))
            continue
        tested = [v.strip().strip("'\"") for v in match["items"].split(",") if v.strip()]
        detection = ctx.detection if folder == "." else detect(ctx.root / folder)
        declared, _ = ci.python_versions(detection)
        if not declared:
            message = f"{where}requires-python allows no Python version standard 1 knows"
            found.append(Finding(c, item, UNKNOWN, message))
        elif tested == declared:
            message = f"{where}tests Python {_versions(tested)}, as the project declares"
            found.append(_ok(c, item, message, standard.CI_WORKFLOW))
        else:
            message = (
                f"{where}tests Python {_versions(tested)}; the project declares {_versions(declared)}: swerepo update"
            )
            found.append(Finding(c, item, OUTDATED, message, standard.CI_WORKFLOW))
    return found


_STACK_TEST = {"go": "go test", "rust": "cargo test"}
_STACK_LINTERS = {"go": "gofmt and golangci-lint", "rust": "rustfmt and clippy"}


def _rust_toolchains(ctx: Context) -> list[Finding]:
    """Each Rust project's test toolchains, as recorded, match what it declares now: its `rust-version` (the MSRV
    leg) and its rust-toolchain file (review P12-D07 point 1). Only while the workflow is SWERepo's."""
    record = _ci_unchanged(ctx)
    try:
        inputs = rebuild.workflow_from(record.inputs) if record is not None and record.inputs is not None else None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        inputs = None
    if inputs is None:
        return []
    listed = [p.folder for p in inputs.projects]
    found = []
    for project in ([inputs.root_other] if inputs.root_other else []) + inputs.projects:
        if project.stack != "rust" or not (ctx.root / project.folder / "Cargo.toml").is_file():
            continue
        now = ci.stack_project(ctx.root, project.folder, "rust", project.lint, listed=listed,
                               files=ctx.detection.files)  # fmt: skip
        item = "ci.rust-toolchain" if project.folder == "." else f"ci.rust-toolchain:{project.folder}"
        where = "" if project.folder == "." else f"{project.folder}/: "
        tested, declared = ci.rust_toolchains(project), ci.rust_toolchains(now)
        if tested == declared:
            found.append(_ok("ci", item, f"{where}tests Rust {', '.join(tested)}", standard.CI_WORKFLOW))
        else:
            message = f"{where}tests Rust {', '.join(tested)}; the project declares {', '.join(declared)}"
            message += ": swerepo update"
            found.append(Finding("ci", item, OUTDATED, message, standard.CI_WORKFLOW))
    return found


def _projects_covered(ctx: Context, text: str, waiting: bool = False) -> list[Finding]:
    """Every project root covered by a SWERepo job or recorded as not covered (spec §11)."""
    c = "ci"
    listed = ctx.state.projects_listed if ctx.state else []
    skipped = ctx.state.projects_not_covered if ctx.state else []
    github = ctx.state.doc.get("github") if ctx.state else None
    extra = list(github.get("extra_required_checks", [])) if github is not None else []
    jobs = workflow_jobs(text)
    found: list[Finding] = []
    # every project root detection found, and every listed folder, also those it skips (`tools/`; P4-F06)
    found_here = [
        p.path for p in ctx.detection.projects if p.path != "." and not ci.workspace_member(ctx.root, p)
    ]  # its workspace covers it (P12-D10)
    folders = dict.fromkeys([*found_here, *listed])
    kinds = {p.path: p.kind for p in ctx.detection.projects}
    for folder in folders:
        item = f"ci.projects:{folder}"
        kind = ci.workspace_kind(ctx.root, folder, listed, ctx.detection.files, skipped)
        if kind is not None and folder in listed:  # its last other member went, or isn't covered now (review P14-F03)
            command = f"swerepo init --projects {','.join(one for one in listed if one != folder)}"
            message = f"{folder}/ is listed, but its {kind} workspace has nothing left to check: {command}"
            found.append(_missing(c, item, message, folder, blocking=False, fix=command))
            continue
        if kind is not None:  # a workspace whose members are all listed (review P12-D24, P14-D12)
            others = " or is recorded as not covered" if kind != "Cargo" and skipped else ""
            message = f"{folder}/: each member of its {kind} workspace has jobs of its own{others}"
            found.append(_ok(c, item, message, folder))
            continue
        job = ci.Project(folder, "", []).job
        if folder in listed and f"lint-{job}" in jobs and f"test-{job}" in jobs:
            found.append(_ok(c, item, f"{folder}/ has its own jobs in swerepo-ci.yml", folder))
        elif folder in listed and waiting:  # its jobs come with swerepo-ci.yml (review P10-T08, P11-D02)
            message = f"{folder}/ is listed; its CI jobs come with swerepo-ci.yml"
            found.append(_missing(c, item, message, folder, blocking=False, fix=_rootless_fix(ctx)))
        elif folder in listed:
            command = f"swerepo init --only ci --projects {','.join(listed)}"
            message = f"{folder}/ is listed, but swerepo-ci.yml lacks its lint or test job: {command}"
            found.append(_missing(c, item, message, folder, fix=command))
        elif folder in skipped:
            found.append(_ok(c, item, f"{folder}/ recorded as not covered", folder))
        elif extra:
            message = f"{folder}/: whether [github] extra_required_checks cover it can't be told from files"
            since = {"go": "0.5", "rust": "0.5", "typescript": "0.7", "javascript": "0.7"}.get(kinds.get(folder, ""))
            here = ProjectRoot(folder, kinds.get(folder, "python"))
            if since and ci.coverable(ctx.root, here, ctx.detection.files):  # not listable before (review P12-D07)
                message += (f"; from {since}, --projects {folder} gives it jobs in swerepo-ci.yml, and its own "
                            "workflow's checks can then leave extra_required_checks")  # fmt: skip
            found.append(Finding(c, item, UNKNOWN, message, folder))
        elif not ci.coverable(ctx.root, ProjectRoot(folder, kinds.get(folder, "python")), ctx.detection.files):
            fix = f"record {folder} under [projects] not_covered, or its checks in [github] extra_required_checks"
            message = f"{folder}/ ({kinds[folder]}) not covered by any required check"
            found.append(_missing(c, item, message, folder, fix=fix))
        else:  # the whole command, every project named (a repository that grew services, ADR-20261207-b1dd)
            command = f"swerepo init --projects {','.join(dict.fromkeys([*listed, *_covered_below(ctx, skipped)]))}"
            fix = f"{command} gives it CI jobs, or record it under [projects] not_covered"
            message = f"{folder}/ not covered by any required check"
            found.append(_missing(c, item, message, folder, fix=fix))  # until listed or recorded (review P10-T12)
    for folder in node.unwritable(ctx.root, listed, ctx.detection.files, skipped):
        fix = f"rename {folder}, or record it under [projects] not_covered"
        message = f"{folder}/ gets no jobs: its name can't go into a workflow"
        found.append(_missing(c, f"ci.projects:{folder}", message, folder, fix=fix))
    return found


def _grown_services(ctx: Context) -> list[Finding]:
    """A repository that grew Python projects of its own (code moved into `services/`, a new service) while nobody
    has said whether they keep their own ADRs, spec and progress: `init --projects … --service-docs` says how; a
    warning, never a failure, and `--no-service-docs` answers it (ADR-20261207-b1dd)."""
    state = ctx.state
    if state is None or "docs" not in state.components or state.service_docs_recorded is not None:
        return []
    # Go and Rust too (ADR-20261208-4d3b); a shared package has no docs of its own (ADR-20261223-8c26)
    python = _covered_below(ctx, [*state.projects_not_covered, *state.projects_shared])
    if not python:
        return []
    projects = ",".join(dict.fromkeys([*state.projects_listed, *python]))
    fix = f"swerepo init --projects {projects} --service-docs"
    what = "is a project of its own" if len(python) == 1 else "are projects of their own"
    message = (f"{', '.join(python)} {what}: {fix} gives each its own ADRs, spec and progress "
               "(swerepo init --only docs --no-service-docs if they share the root's)")  # fmt: skip
    return [_missing("docs", "docs.services", message, blocking=False, fix=fix)]


def _boundaries(ctx: Context) -> list[Finding]:
    """Rule 14 where files can tell: which listed project (or the root's) uses another's code, declared in a manifest
    or a Go import (ADR-20261223-8c26, change B). A warning, never a failure: `hygiene/service-boundaries` is there for
    a team that wants it enforced."""
    c, state = "docs", ctx.state
    if state is None:
        return []
    listed, shared = state.projects_listed, state.projects_shared
    at_root = deploy.root_is_project(ctx.root, listed, ctx.detection.files, state.projects_not_covered)
    projects = [*(["."] if at_root else []), *listed]
    if len(projects) < 2:
        return []
    crossings = boundaries.crossings(ctx.root, projects, shared, ctx.detection.files)
    if not crossings:
        return [_ok(c, "docs.boundaries", f"no project uses another's code ({len(projects)} projects)"
                                          if not shared else "projects use only shared packages' code")]  # fmt: skip
    found = []
    for project in dict.fromkeys(crossing.project for crossing in crossings):
        own = [crossing for crossing in crossings if crossing.project == project]
        others = ", ".join("the root's project" if x.other == "." else x.other for x in own)
        name = "the root's project" if project == "." else project
        if project in shared:
            fix = f"move what {name} needs of {others} into a shared package"
            message = f"{name} is a shared package, and uses {others} ({own[0].where})"
        else:
            fix = "move what they share into a shared package"
            message = f"{name} uses the code of {others} ({own[0].where})"
            record = [x.other for x in own if x.other != "."]
            if record:
                fix += f", or if {' and '.join(record)} is one, record it: swerepo init --shared "
                fix += ",".join(dict.fromkeys([*shared, *record]))
        item = "docs.boundaries" if project == "." else f"docs.boundaries.{project}"
        found.append(_missing(c, item, f"{message}: {fix}", own[0].where, blocking=False, fix=fix))
    return found


def _seamspec_excluded(ctx: Context, linters: set[str]) -> Finding:
    """Locked SeamSpec tests must never be reformatted (SeamSpec ADR-20261013-c3f7, spec §6.3)."""
    c, item = "ci", "ci.seamspec-excluded"
    if "ruff" not in linters:
        if not linters and not _covers_python(ctx):  # gofmt, golangci-lint, rustfmt and clippy never read .py files
            return _ok(c, item, "no project here is Python: no linter here reads .seamspec's Python tests")
        listed = ctx.state.projects_listed if ctx.state else []
        # Python at the root whether or not CI can install it, such as with a Pipfile (Copilot on PR #63)
        root_python = any(p.path == "." and p.kind == "python" for p in ctx.detection.projects)
        if not linters and listed and not root_python and _root_stack(ctx) != "python":
            # only services are Python: their linters run with the service as their folder (the third trial, finding c)
            return _ok(c, item, "each project's linter runs in its own folder: none reads the root's .seamspec")
        if not linters:
            return Finding(c, item, UNKNOWN, "no linter found to check for .seamspec")
        touching = [name for name in sorted(linters) if not _settings_mention_seamspec(ctx, name)]
        if not touching:
            verb = "skips" if len(linters) == 1 else "skip"
            return _ok(c, item, f"{', '.join(sorted(linters))} {verb} .seamspec (their own settings)")
        message = (f"{', '.join(touching)} would touch locked SeamSpec tests when run locally: exclude .seamspec in "
                   "their settings (swerepo-ci.yml's lint job already does)")  # fmt: skip
        return Finding(c, item, CHANGED, message)
    status, source = ci.ruff_seamspec(ctx.read)  # the same reading as init's (review P8-R03)
    if status == "excluded":
        return _ok(c, item, f"ruff skips .seamspec ({source})", source)
    if status == "missing":
        message = f'ruff would lint and reformat locked SeamSpec tests: add ".seamspec" to extend-exclude in {source}'
        return _missing(c, item, message, source, fix='add ".seamspec" to ruff\'s extend-exclude')
    return Finding(c, item, UNKNOWN, "can't find ruff's configuration to see whether it skips .seamspec")


def _covers_python(ctx: Context) -> bool:
    """Whether the root or a listed project is Python, or nothing here is Go, Rust or Node (review P12-D01.3)."""
    listed = ctx.state.projects_listed if ctx.state else []
    return any(ci.stack_of(ctx.root, folder) == "python" for folder in (".", *listed)) or not any(
        ci.KIND_STACKS.get(p.kind, "python") != "python" for p in ctx.detection.projects
    )


def _settings_mention_seamspec(ctx: Context, linter: str) -> bool:
    """Whether a kept linter's own settings name `.seamspec` (spec §6.3), in every place it is configured."""
    places = next((found.configured_in for found in ctx.detection.linters if found.name == linter), ())
    for place in places:
        name, _, section = place.partition(" ")
        text = ctx.read(name) or ""
        if name == "pyproject.toml":
            try:
                tool = tomllib.loads(text).get("tool", {})
            except tomllib.TOMLDecodeError:
                return False
            text = repr(tool.get(linter, {})) if isinstance(tool, dict) else ""
        elif section:
            wanted = section.strip("[]")
            text = "\n".join(_ini_section(text, wanted))
        if ".seamspec" not in text:  # pre-commit too: its hooks take an `exclude:` (review P4-F06)
            return False
    return bool(places)


def _ini_section(text: str, wanted: str) -> list[str]:
    lines, inside_section = [], False
    for line in text.splitlines():
        if heading := re.match(r"^\[(?P<name>[^\]]+)\]", line.strip()):
            inside_section = heading["name"].split(".")[0] == wanted
        elif inside_section:
            lines.append(line)
    return lines


def _secret_scanning(ctx: Context) -> list[Finding]:
    """GitHub's secret scanning and push protection (spec §6.4), when gh can read them."""
    c, item = "security", "security.secret-scanning"
    if ctx.hub is None:
        return [Finding(c, item, UNKNOWN, ctx.cant_tell("secret scanning"))]
    try:
        analysis = ctx.hub.repo().get("security_and_analysis") or {}
    except github.GitHubError as error:
        return [Finding(c, item, UNKNOWN, f"secret scanning: can't read GitHub ({github.explain(error).text()})")]
    keys = ("secret_scanning", "secret_scanning_push_protection")
    states = {key: (analysis.get(key) or {}).get("status") for key in keys}
    if None in states.values():
        return [Finding(c, item, UNKNOWN, "secret scanning: GitHub doesn't show it to this login (admins only)")]
    off = [key.replace("_", " ") for key, status in states.items() if status != "enabled"]
    if off:  # init asks to turn them on through the API (review P9-D, change 5; P9-D04 point 3)
        message = f"{' and '.join(off)} off on GitHub"
        return [_missing(c, item, message, blocking=False, fix="swerepo init --only github")]
    return [_ok(c, item, "secret scanning and push protection on")]


# What SECURITY.md says when it sends reports to GitHub's private vulnerability reporting (review P9-D13)
GITHUB_REPORTING = ("Report a vulnerability", "/security/advisories")


def _private_reporting(ctx: Context) -> list[Finding]:
    """Private vulnerability reporting on a public repository whose SECURITY.md sends reports to GitHub (review P9-D,
    change 5; P9-D13): a warning, never blocking. Not reported where reports go elsewhere. GET only."""
    c, item = "security", "security.private-reporting"
    if ctx.hub is None:
        return []
    path = ctx.detection.documents.get("security") or "SECURITY.md"
    text = ctx.read(path) if ctx.exists(path) else None
    if text is not None and not any(sign in text for sign in GITHUB_REPORTING):
        return []
    try:
        if ctx.hub.repo().get("private") is not False:
            return []
        answer = ctx.hub.get(f"repos/{ctx.hub.slug}/private-vulnerability-reporting")
    except github.GitHubError:
        return []
    enabled = answer.get("enabled") if isinstance(answer, dict) else None
    if enabled is False:
        message = "private vulnerability reporting off on GitHub, where SECURITY.md sends reports"
        return [_missing(c, item, message, path, blocking=False, fix="swerepo init --only github")]
    return [_ok(c, item, "private vulnerability reporting on")] if enabled is True else []


def _pre_push_hook(ctx: Context) -> Finding:
    """The local pre-push privacy hook (ADR-20261123-24e0): reported on a person's machine, never in CI, and never
    blocking. Reads the hooks folder only."""
    from swerepo import hook

    c, item = "security", "security.pre-push-hook"
    try:
        found = hook.status(ctx.root)
    except hook.HookError:
        return Finding(c, item, UNKNOWN, "pre-push privacy hook: can't tell (git didn't answer)")
    if found == "installed":
        return _ok(c, item, "pre-push privacy hook installed")
    if found == "not executable":  # git skips it without a word (review H55-F01)
        return _missing(c, item, "pre-push privacy hook isn't executable, so git skips it (swerepo hook install)",
                        blocking=False)  # fmt: skip
    if found == "other":
        line = 'swerepo privacy --pre-push --remote "${1:-}"'  # the remote, too (review H55-F03)
        return _missing(c, item, f"a pre-push hook of your own: add `{line}` to it to scan pushes", blocking=False)
    return _missing(c, item, "pre-push privacy hook not installed (swerepo hook install)", blocking=False)


def _security(ctx: Context) -> list[Finding]:
    c = "security"
    policy = ctx.detection.documents.get("security") or ("SECURITY.md" if ctx.exists("SECURITY.md") else None)
    if policy:
        found = [_ok(c, "security.policy", policy, policy)]
    else:
        found = [_missing(c, "security.policy", "SECURITY.md missing", "SECURITY.md")]
    if ctx.exists(standard.PRIVACY_WORKFLOW):
        message = f"privacy workflow ({standard.PRIVACY_WORKFLOW})"
        found.append(_ok(c, "security.workflow", message, standard.PRIVACY_WORKFLOW))
    else:
        released = ci.released()
        how = "" if released else ": needs a released SWERepo, or swerepo init --with-governance"
        message = f"privacy workflow missing ({standard.PRIVACY_WORKFLOW}){how}"
        fix = INIT if released else "wait for a released SWERepo, or swerepo init --only security --with-governance"
        found.append(_missing(c, "security.workflow", message, standard.PRIVACY_WORKFLOW, fix=fix))
    text = ctx.read(".gitignore")
    if text is None:
        found.append(_missing(c, "security.gitignore", ".gitignore missing", ".gitignore"))
    else:
        found.append(_block_finding(c, "security.gitignore", ".gitignore", text))
    found.extend(_secret_scanning(ctx))
    found.extend(_private_reporting(ctx))
    if ctx.local:
        found.append(_pre_push_hook(ctx))
    hits = privacy.scan(ctx.root, ctx.state.privacy_allow_paths if ctx.state else [])
    if hits:
        fix = "clear the privacy findings (swerepo privacy)"
        found.append(_missing(c, "security.privacy-scan", privacy.summary(hits), hits[0].path, fix=fix))
    else:
        found.append(_ok(c, "security.privacy-scan", "privacy scan: nothing found"))
    return found


def _github(ctx: Context) -> list[Finding]:
    c, d = "github", ctx.detection
    found = [_present(ctx, c, f"github.{Path(path).stem}", path, what) for path, what in standard.GITHUB_FILES]
    template = d.documents.get("pr_template")
    if template:
        found.append(_ok(c, "github.pr-template", f"PR template ({template})", template))
    else:
        message = "PR template missing (.github/pull_request_template.md)"
        found.append(_missing(c, "github.pr-template", message, ".github/pull_request_template.md"))
    if ctx.folder_has_files(".github/ISSUE_TEMPLATE"):
        found.append(_ok(c, "github.issue-templates", "issue templates", ".github/ISSUE_TEMPLATE"))
    else:
        message = "issue templates missing (.github/ISSUE_TEMPLATE/)"
        found.append(_missing(c, "github.issue-templates", message, ".github/ISSUE_TEMPLATE"))
    found.append(_codeowners(ctx, d.documents.get("codeowners")))
    found.extend(_code_owner_live(ctx, d.documents.get("codeowners")))
    found.extend(_commit_email(ctx))
    found.extend(_release_ruleset(ctx))
    found.extend(_github_live(ctx))
    found.extend(_copilot_on_push(ctx))
    found.append(_dependabot(ctx))
    return found


def _protected(ctx: Context) -> tuple[str, list[str]]:
    """The default branch (recorded, else the clone's) and `[github] protected_branches` as recorded."""
    recorded = ctx.state.github.get("protected_branches") if ctx.state else None
    default = branches.default_branch(ctx.root, ctx.state.values.get("default_branch") if ctx.state else None).name
    return default, [str(name) for name in recorded] if isinstance(recorded, list) else []


def _release_ruleset(ctx: Context) -> list[Finding]:
    """`ruleset-release.json` against the release branches `.swerepo.toml` names (review P9-F02), offline too: missing
    while some are named; kept with none named, a warning (init keeps it and never applies it, P9-D08 point 3); and
    naming a branch `ruleset.json` names too, which init refuses to apply."""
    c, item, path = "github", "github.ruleset-release", github.RELEASE_RULESET_FILE
    default, protected = _protected(ctx)
    named = bool(branches.roles(default, protected).merge)
    if not ctx.exists(path):
        if named:
            return [_missing(c, item, f"release ruleset missing ({path})", path)]
        return []
    if not named:
        message = (f"{path} is kept, but no release branches are named now: swerepo init doesn't apply it; delete it "
                   "if you don't need it")  # fmt: skip
        return [_missing(c, item + ".unused", message, path, blocking=False, fix=f"delete {path}")]
    release = _read_json(ctx, path)
    squash = _read_json(ctx, github.RULESET_FILE) if ctx.exists(github.RULESET_FILE) else None
    twice = github.overlap(squash, release, default) if release is not None and squash is not None else []
    if not twice:
        return []
    message = (f"{path} and {github.RULESET_FILE} both name {', '.join(twice)}: no merge method would be left there, "
               "so swerepo init won't apply the release ruleset")  # fmt: skip
    return [_missing(c, item + ".overlap", message, path, fix="name each branch in one of the two rulesets")]


def _copilot_on_push(ctx: Context) -> list[Finding]:
    """Another ruleset (an organisation's, say) has Copilot review every push on a protected branch while the committed
    ruleset says not (review P9-D, change 3; P9-D09): a warning. CI waits for each push's review all the same, since it
    reads the live rules; a difference in SWERepo's own ruleset is `github.ruleset`'s. GET only, never with --ci."""
    if ctx.hub is None:
        return []
    committed = _read_json(ctx, github.RULESET_FILE) if ctx.exists(github.RULESET_FILE) else None
    rules = [r for r in (committed or {}).get("rules") or [] if isinstance(r, dict)]
    own = next((r for r in rules if r.get("type") == "copilot_code_review"), None)
    if own is None or (own.get("parameters") or {}).get("review_on_push") is True:
        return []
    recorded = ctx.state.github.get("protected_branches") if ctx.state else None
    try:
        default = str(ctx.hub.repo().get("default_branch") or "")
        mine = ctx.hub.find_ruleset()
        names = branches.protected_branches(default, [str(n) for n in recorded] if isinstance(recorded, list) else [])
        others = [rule for name in names if ci.valid_folder(name) for rule in ctx.hub.branch_rules(name)
                  if rule.get("ruleset_id") != (mine or {}).get("id")]  # fmt: skip
    except github.GitHubError:
        return []
    if not any(r.get("type") == "copilot_code_review" and (r.get("parameters") or {}).get("review_on_push") is True
               for r in others):  # fmt: skip
        return []
    message = ("another ruleset has Copilot review every push here, while ruleset.json says not: CI waits for each "
               "push's review all the same")  # fmt: skip
    fix = "swerepo init --only github --copilot-review-on-push"
    return [_missing("github", "github.copilot-on-push", message, github.RULESET_FILE, blocking=False, fix=fix)]


def _read_json(ctx: Context, path: str) -> dict[str, Any] | None:
    try:
        data = json.loads(ctx.read(path) or "")
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _github_live(ctx: Context) -> list[Finding]:
    """The live ruleset and merge settings against the committed files (spec §12), read through gh with GET
    requests only, and never with --ci (ADR-20261123-4e40 point 7)."""
    c = "github"
    if ctx.hub is None:
        # `[github] applied` is no longer read or written (review P8-S06): the component set up, and no GitHub remote
        set_up = ctx.state is not None and "github" in ctx.state.components
        if set_up and github.repository(ctx.root) is None:
            # its default branch pushed first: the branch pushed first becomes GitHub's default (trials after PR #41)
            default = shlex.quote(_protected(ctx)[0])
            fix = (f"create the GitHub repository, its default branch first (gh repo create --source . --remote origin "
                   f"--private && git push -u origin {default})")  # fmt: skip
            if branches.never_committed(ctx.root):  # nothing to push yet: commit first (trial 3, d)
                fix = (f"commit on {default} first (git add -A && git commit), then create the GitHub repository and "
                       f"push it ({reminder.PUBLIC_ON_FREE}): {reminder.NEW_REPOSITORY}")  # fmt: skip
            return [_missing(c, "github.live", "ruleset not applied (no GitHub repository yet)", fix=fix)]
        return [Finding(c, "github.live", UNKNOWN, ctx.cant_tell("ruleset, merge settings and code owner on GitHub"))]
    found: list[Finding] = []
    pairs = (("github.ruleset", github.RULESET_FILE, "ruleset"),
             ("github.ruleset-release", github.RELEASE_RULESET_FILE, "ruleset-release"),
             ("github.merge-settings", github.SETTINGS_FILE, None))  # fmt: skip
    default, protected = _protected(ctx)
    swerepo_live: object = None  # the `swerepo` ruleset on GitHub, read first: the release ruleset's wait (P10-D B.5)
    for item, path, kind in pairs:
        if kind == "ruleset-release" and not branches.roles(default, protected).merge:
            found.extend(_release_left(ctx, item, path))  # never applied with no release branches named (P9-F02)
            continue
        if not ctx.exists(path):
            continue  # already reported missing by its own finding (P5-F02)
        committed = _read_json(ctx, path)
        if committed is None:
            found.append(Finding(c, item, UNKNOWN, f"can't compare with GitHub: {path} isn't readable JSON", path))
            continue
        problem = github.not_applicable(kind or "repo-settings", committed)
        if problem:  # init refuses to apply it, so it never matches GitHub (PR #10 review)
            fix = "fix the settings file SWERepo won't apply"
            found.append(_missing(c, item, f"{path}: {problem}: swerepo init won't apply it", path, fix=fix))
            continue
        if kind == "ruleset-release" and any(f.item == item + ".overlap" for f in _release_ruleset(ctx)):
            continue  # init never applies it: `github.ruleset-release.overlap` says why (review P9-F02)
        try:
            live = ctx.hub.find_ruleset(github.RULESETS[kind][0]) if kind else ctx.hub.repo()
        except github.GitHubError as error:
            found.append(Finding(c, item, UNKNOWN, f"can't read GitHub ({github.explain(error).text()})", path))
            continue
        label = f'ruleset "{github.RULESETS[kind][0]}"' if kind else "merge settings"
        if kind == "ruleset":
            swerepo_live = live
        if kind and github.requires_ci_ok(committed):  # each branch waits for ci-ok there (P8-S05, P9-D01)
            ready, waits, branch, waiting_refs = _ruleset_ready(ctx, item, path, committed)
            if ready is None:
                found.append(waits[0])
                continue
            if any(w.status == UNKNOWN for w in waits):
                found += waits  # init holds the ruleset then: no comparison, so can't tell never blocks (P9-F01)
                continue
            # one GitHub already protects (its patterns included) can't merge while live requires ci-ok (P9-F01); the
            # others wait, a warning once another branch is protected (P9-D answer 5)
            kept = github.kept_refs(waiting_refs, live, branch)
            if kept is None:  # init holds the ruleset then: no comparison (PR #33 review)
                message = f"{label} on GitHub: can't tell which branches it protects now"
                found.append(Finding(c, item + ".ci-ok", UNKNOWN, message, path))
                continue
            if not ready:  # init holds the whole ruleset, so nothing to compare yet (PR #33 review)
                if kept and _enforced(live):
                    found += _kept_findings(item, path, live, label, waits, waiting_refs, kept, branch)
                else:
                    roles = branches.roles(default, protected)
                    if kind == "ruleset-release" and isinstance(swerepo_live, dict) and roles.merge:
                        found.append(_release_waits(item, path, label, waits, roles.integration, roles.merge[0]))
                    else:
                        found.append(_ruleset_waits(item, path, label, waits))
                continue
            found += _kept_findings(item, path, live, label, waits, waiting_refs, kept, branch)
            committed = github.narrowed(committed, ready + kept)
        if live is None:
            found.append(_missing(c, item, f"{label} not applied on GitHub: {APPLY_GITHUB}", path, fix=APPLY))
            continue
        compare = github.ruleset_differences if kind else github.settings_differences
        differences = compare(committed, live)
        if differences:
            verb = "differs" if kind else "differ"
            message = f"{label} on GitHub {verb} from {path} ({', '.join(differences)}): {APPLY_GITHUB}"
            found.append(_missing(c, item, message, path, fix=APPLY))
        else:
            found.append(_ok(c, item, f"{label} on GitHub {'matches' if kind else 'match'} {path}", path))
    found += _organisation(ctx, default, protected)
    return found


def _organisation(ctx: Context, default: str, protected: list[str]) -> list[Finding]:
    """The organisation's rules on each protected branch (review P10-D, change D.2): shown as information, never as
    missing or drift; a ruleset of SWERepo's that leaves a branch no merge method beside them fails
    (`github.ruleset.clash`); and a rule that requires CodeQL with nothing running it warns (`github.codeql`, change
    D.3). GET only, one per branch; a branch that can't be read says nothing (P10-D02 point 3)."""
    assert ctx.hub is not None
    c, found, every = "github", [], []
    roles = branches.roles(default, protected)
    for kind, names in (("ruleset", roles.squash), ("ruleset-release", roles.merge)):
        name, path = github.RULESETS[kind]
        committed = _read_json(ctx, path) if ctx.exists(path) else None
        for branch in names:
            try:
                rules = ctx.hub.branch_rules(branch)
            except github.GitHubError:
                continue
            every += rules
            theirs = github.organisation_rules(rules)
            if theirs and not any(f.item == f"github.organisation.{branch}" for f in found):
                message = f"organisation rules on {branch}: {github.describe_rules(theirs)} (shown, not managed)"
                found.append(_ok(c, f"github.organisation.{branch}", message))
            if not isinstance(committed, dict):
                continue
            allowed, mine = github.organisation_methods(rules), github.ruleset_methods(committed)
            if allowed & mine:
                continue
            ours, theirs_text = " or ".join(sorted(mine)), " or ".join(sorted(allowed)) or "no method"
            message = (f'ruleset "{name}" allows {ours} on {branch}, and the organisation allows only {theirs_text}: '
                       "no merge method would be left")  # fmt: skip
            fix = f"set allowed_merge_methods in {path} to a method the organisation allows; swerepo init --only github"
            found.append(_missing(c, "github.ruleset.clash", message, path, fix=fix))
    found += _codeql(ctx, every)
    return found


def _codeql(ctx: Context, rules: list[dict[str, Any]]) -> list[Finding]:
    """CodeQL where a rule requires it (change D.3; P10-D05 point 3): a warning while nothing runs it."""
    if ctx.hub is None or not github.requires_codeql(rules):
        return []
    c, item = "github", "github.codeql"
    if github.runs_codeql(ctx.root):
        return [_ok(c, item, "a rule requires CodeQL; a workflow of the repository's runs it")]
    try:
        state = ctx.hub.codeql_setup().get("state")
    except github.GitHubError:
        return [Finding(c, item, UNKNOWN, "a rule requires CodeQL: can't tell whether its default setup is on")]
    if state == "configured":
        return [_ok(c, item, "a rule requires CodeQL; its default setup is on")]
    message = "a rule requires CodeQL code scanning and nothing runs it"
    fix = "swerepo init --only github (offers CodeQL's default setup)"
    return [_missing(c, item, message, blocking=False, fix=fix)]


def _release_left(ctx: Context, item: str, path: str) -> list[Finding]:
    """A live `swerepo-release` ruleset while no release branches are named (review P9-F02): a warning, since init
    never deletes one. GET only."""
    assert ctx.hub is not None
    try:
        live = ctx.hub.find_ruleset(github.RELEASE_RULESET_NAME)
    except github.GitHubError as error:
        return [Finding("github", item + ".live", UNKNOWN, f"can't read GitHub ({github.explain(error).text()})", path)]
    if live is None:
        return []
    message = (f'ruleset "{github.RELEASE_RULESET_NAME}" is still on GitHub, but no release branches are named now: '
               "delete it on GitHub if you don't need it")  # fmt: skip
    fix = f'delete the "{github.RELEASE_RULESET_NAME}" ruleset in the repository\'s settings'
    return [_missing("github", item + ".live", message, path, blocking=False, fix=fix)]


def _ruleset_ready(
    ctx: Context, item: str, path: str, committed: dict[str, Any]
) -> tuple[list[str] | None, list[Finding], str, list[tuple[str, str, str]]]:
    """The committed ruleset's ready refs, a finding for each branch still waiting (review P9-D01: a warning, or `?`
    when its state can't be read, never blocking), GitHub's default branch, and the waiting refs as
    `GitHub.readiness` gives them. (None, [a `?`], "", []) when GitHub's default branch can't be read."""
    assert ctx.hub is not None
    try:
        branch = str(ctx.hub.repo().get("default_branch") or "")
    except github.GitHubError as error:
        message = f"can't read GitHub ({github.explain(error).text()})"
        return None, [Finding("github", item + ".ci-ok", UNKNOWN, message, path)], "", []
    if not ci.valid_folder(branch):  # never repeated unchecked, in a message or a fix (review P8-S13)
        unknown = Finding("github", item + ".ci-ok", UNKNOWN, "GitHub's default branch isn't a plain name", path)
        return None, [unknown], "", []
    ready, waiting = ctx.hub.readiness(committed, branch)
    found = []
    for ref, status, why in waiting:
        name = github.ref_branch(ref, branch) or ref
        if status == github.CANT_TELL:
            found.append(Finding("github", item + ".ci-ok", UNKNOWN, f"ruleset and ci-ok on {name}: {why}", path))
        else:
            message = f"{name} is protected once swerepo-ci.yml is there ({why})"
            fix = f"merge into {name}, then swerepo init --only github"
            found.append(_missing("github", item + ".waiting", message, path, blocking=False, fix=fix))
    return ready, found, branch, waiting


def _kept_findings(
    item: str,
    path: str,
    live: object,
    label: str,
    waits: list[Finding],
    waiting: list[tuple[str, str, str]],
    kept: list[str],
    default: str,
) -> list[Finding]:
    """The waiting branches' findings once another branch is ready (review P9-F01): a branch GitHub already protects,
    while the live ruleset is active and requires `ci-ok`, is blocking (its pull requests can't merge); the others
    stay warnings."""
    blocking = _enforced(live)
    found = []
    for finding, (ref, _, why) in zip(waits, waiting, strict=True):
        if not (blocking and ref in kept):
            found.append(finding)
            continue
        name = github.ref_branch(ref, default) or ref
        fix = f"restore swerepo-ci.yml's ci-ok job on {name}, or change the ruleset"
        message = f"{label} is active on GitHub and requires ci-ok on {name}, but {why}: pull requests can't merge"
        found.append(_missing("github", item + ".ci-ok", message, path, fix=fix))
    return found


def _enforced(live: object) -> bool:
    """Whether GitHub's live ruleset is active and requires `ci-ok`: pull requests to a branch it protects can't merge
    until the check reports there."""
    return isinstance(live, dict) and live.get("enforcement") == "active" and github.requires_ci_ok(live)


def _ruleset_waits(item: str, path: str, label: str, waits: list[Finding]) -> Finding:
    """While `swerepo-ci.yml` with its `ci-ok` job is on none of the ruleset's branches and GitHub enforces `ci-ok` on
    none of them (review P8-S, change 3; P8-S05, P8-S10; P9-D01; PR #33 review): applying the committed ruleset waits.
    The branches GitHub already protects are `_kept_findings`'."""
    why = _why(waits[0]) if waits else "it names no branch"
    return _missing("github", item, f"{label} waits: {why}", path, fix=RULESET_WAITS)  # init's words (P8-R, change 4)


def _release_waits(item: str, path: str, label: str, waits: list[Finding], integration: str, release: str) -> Finding:
    """The release ruleset waiting while `swerepo` is applied (review P10-D, change B.5): the normal state until the
    first merge into the release branch, so a warning, like a single branch waiting (spec §15)."""
    why = _why(waits[0]) if waits else "it names no branch"
    fix = (f"once {integration} is merged into {release}: git switch {shlex.quote(integration)} && git pull && "
           "swerepo init --only github")  # fmt: skip
    return _missing("github", item + ".waiting", f"{label} waits for the first merge into {release}: {why}", path,
                    blocking=False, fix=fix)  # fmt: skip


def _why(finding: Finding) -> str:
    """The reason in a waiting finding: what `GitHub.workflow_on` said, inside the brackets or after the colon."""
    text = finding.message
    if text.endswith(")") and " (" in text:
        return text[text.index(" (") + 2 : -1]
    return text.split(": ", 1)[-1]


def _dependabot(ctx: Context) -> Finding:
    """Dependabot alerts and security updates on GitHub (review P8-S, change 4): a warning that never fails, like
    secret scanning. GET only, and never with `--ci`."""
    c, item = "github", "github.dependabot-alerts"  # not github.dependabot: that is the file
    if ctx.hub is None:
        return Finding(c, item, UNKNOWN, ctx.cant_tell("Dependabot alerts"))
    try:
        states = {name: ctx.hub.dependabot(name) for name in github.DEPENDABOT_NAMES}
    except github.GitHubError as error:
        return Finding(c, item, UNKNOWN, f"Dependabot alerts: can't read GitHub ({github.explain(error).text()})")
    off = [github.DEPENDABOT_NAMES[n] for n, state in states.items() if state == github.OFF]
    unknown = [github.DEPENDABOT_NAMES[n] for n, state in states.items() if state == github.UNKNOWN]
    if off:
        message = f"{' and '.join(off)} off on GitHub: swerepo init --only github turns them on"
        return _missing(c, item, message, blocking=False, fix="swerepo init --only github")
    if unknown:
        return Finding(c, item, UNKNOWN, f"{' and '.join(unknown)}: can't tell (needs admin access)")
    return _ok(c, item, "Dependabot alerts and security updates on")


def _codeowners(ctx: Context, path: str | None) -> Finding:
    c, item = "github", "github.codeowners"
    if path is None:
        recorded = ctx.state.values.get("code_owner") if ctx.state else None
        if ctx.state is not None and "github" in ctx.state.components and not github.valid_owner(recorded):
            # init leaves CODEOWNERS out when nobody is named; that's a choice, not a failure (review P5-F03)
            message = "no CODEOWNERS: no code owner named (swerepo init --only github --code-owner …)"
            return _missing(c, item, message, ".github/CODEOWNERS", blocking=False)
        if github.example_owner(recorded):  # init writes nothing from the question's example: name an owner (P8-K10)
            message = (
                f"CODEOWNERS missing, and the recorded code owner {str(recorded).lower()} is the question's example"
            )
            return _missing(c, item, message, ".github/CODEOWNERS", fix=OWNER_FIX)
        return _missing(c, item, "CODEOWNERS missing (.github/CODEOWNERS)", ".github/CODEOWNERS")
    text = ctx.read(path) or ""
    try:
        block = find_block(text, style=HASH)
    except BlockError as error:
        return _missing(c, item, f"{path}: SWERepo block markers are broken ({error})", path, fix=MARKERS)
    if block is None:
        return _missing(c, item, f"{path} has no SWERepo block (governance owners)", path)
    problem = _block_owner_problem(block.content)  # the block first: never masked by the lines after it (P8-K03)
    if problem:
        return _missing(c, item, f"{path}: {problem}", path, fix=OWNER_FIX)
    # the same line breaks find_block counts: CR, LF, CRLF; not U+2028 or form feeds (review P5-F08)
    rest = re.split(r"\r\n|\r|\n", text)[block.end_line :]
    after = [line for line in rest if line.strip() and not line.lstrip().startswith("#")]
    if after:
        # path patterns only, never owners: a malformed line may start with an @handle or an email address
        patterns = ", ".join(token for line in after if "@" not in (token := line.split()[0]))
        named = f" ({patterns})" if patterns else ""
        message = f"{path}: rules after the SWERepo block can override governance owners{named}"
        return Finding(c, item, CHANGED, message, path)
    return _ok(c, item, f"{path}: governance block last", path)


OWNER_FIX = "name a code owner GitHub knows, with write access: swerepo init --only github --code-owner …"


def _block_owner_problem(content: str) -> str | None:
    """What's wrong with the owners in SWERepo's CODEOWNERS block, read offline, or None (review P8-K, P8-K03). A token
    GitHub can't read is named by its rule's place, never printed: it may be an address with a typo (inv_5e3b5ef3)."""
    rules = github.codeowners_rules(content)
    if not rules:
        return "SWERepo's block has no rules: the governance paths have no code owner"
    for number, (_, owners) in enumerate(rules, start=1):
        if not owners:
            return f"rule {number} of SWERepo's block names no owner: GitHub leaves that path unowned"
        for owner in owners:
            if github.example_owner(owner):
                return f"names {owner.lower()}, the code-owner question's example, not an owner"
            if not github.readable_owner(owner):
                return f"rule {number} of SWERepo's block names an owner GitHub can't read"
    return None


def _code_owner_live(ctx: Context, path: str | None) -> list[Finding]:
    """The owners in SWERepo's CODEOWNERS block, looked up on GitHub: they exist and can own files here (review P8-K).
    Read only, through gh with GET requests, never with --ci (ADR-20261123-4e40 point 7). An email owner isn't looked
    up or printed, and the prompt's examples are reported offline by `github.codeowners`."""
    text = ctx.read(path) if ctx.hub is not None and path is not None else None
    try:
        block = find_block(text, style=HASH) if text is not None else None
    except BlockError:
        return []
    if block is None:
        return []
    owners: list[str] = []
    for _, names in github.codeowners_rules(block.content):
        for owner in names:
            looked_up = github.valid_owner(owner) and not github.example_owner(owner)
            if looked_up and owner.lower() not in (o.lower() for o in owners):
                owners.append(owner)
    if not owners:
        return []
    c, item, found = "github", "github.code-owner", []
    for owner in owners:
        verdict, reason = ctx.hub.owner_verdict(owner)  # type: ignore[union-attr]
        if verdict in (github.OWNER_WRONG, github.OWNER_ACCESS):
            found.append(_missing(c, item, f"{path}: code owner {owner}: {reason}", path, fix=OWNER_FIX))
        elif verdict == github.OWNER_UNKNOWN:
            found.append(Finding(c, item, UNKNOWN, f"{path}: code owner {owner}: {reason}", path))
    if not found:
        named = ", ".join(owners)
        found.append(_ok(c, item, f"code owner{'s' if len(owners) > 1 else ''} on GitHub ({named})", path))
    return found


def _personal(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower()
    if any(domain == n or domain.endswith("." + n) for n in _NOREPLY):
        return False
    return not re.search(r"(^|\.)example(\.(com|org|net))?$", domain)


def _commit_email(ctx: Context) -> list[Finding]:
    """Commits under a noreply address (spec §6.1). Counts the addresses, never prints them
    (ADR-20261120-fc5a point 7). Warnings: past commits can't be fixed without rewriting history."""
    c = "github"
    if not ctx.detection.git.is_work_tree:
        return []
    found: list[Finding] = []
    configured = (ctx.git("config", "user.email") or "").strip()
    if configured and _personal(configured):
        found.append(_missing(c, "github.email", "git user.email isn't a noreply address", blocking=False))
    recent = [e for e in (ctx.git("log", "-20", "--format=%ae") or "").splitlines() if e]
    personal = sum(1 for e in recent if _personal(e))
    if personal:
        message = f"{personal} of the last {len(recent)} commits use an address that isn't a noreply one"
        found.append(_missing(c, "github.commit-email", message, blocking=False))
    elif recent:
        found.append(_ok(c, "github.commit-email", "recent commits use a noreply address"))
    return found


def _seamspec(ctx: Context) -> list[Finding]:
    c = "seamspec"
    config = ctx.read(".seamspec/config.toml")
    if config is None:
        return [_missing(c, "seamspec.setup", "SeamSpec not set up", ".seamspec")]
    found = [_ok(c, "seamspec.setup", "SeamSpec set up", ".seamspec/config.toml")]
    try:
        mode = tomllib.loads(config).get("mode")
    except tomllib.TOMLDecodeError:
        mode = None
    if mode in ("enforced", "strict"):
        found.append(_ok(c, "seamspec.mode", f"mode: {mode}", ".seamspec/config.toml"))
    else:
        message = f"mode: {mode or 'unknown'} (locked rules don't block)"
        fix = "set SeamSpec's mode to enforced or strict (seamspec init)"
        found.append(_missing(c, "seamspec.mode", message, ".seamspec/config.toml", fix=fix))
    found.append(_present(ctx, c, "seamspec.earned-spec", standard.EARNED_SPEC))
    runners = [
        w.path for w in ctx.detection.workflows if any(_runs_seamspec_verify(r) for r in _runs(ctx.read(w.path)))
    ]
    if runners:
        found.append(_ok(c, "seamspec.ci", f"CI runs the locked rules ({', '.join(Path(p).name for p in runners)})"))
    else:
        found.append(_missing(c, "seamspec.ci", "no workflow runs `seamspec verify`"))
    return found + _seamspec_rules(ctx) + _seamspec_workflows(ctx, mode) + _seamspec_vitest(ctx) + _seamspec_local(ctx)


def _seamspec_rules(ctx: Context) -> list[Finding]:
    """The hygiene rules (ADR-20261124-cd64 points 5 and 6) and the proposals waiting for review, from SeamSpec's own
    files. A rule not yet approved only warns: approving is the person's call."""
    c, ledger = "seamspec", ssc.Ledger.read(ctx.root)
    chosen = set(ctx.state.components) if ctx.state else set()
    adopted = ctx.state.seamspec_adopted if ctx.state else {}
    found = []
    adr_dir = str(ctx.adopted.get("adr_dir") or "docs/adr")
    no_runner = ssc.runner_left_out(ctx.root)  # the trial of 2026-12-09
    for rule in ssc.HYGIENE.values():
        status, rule_id = ledger.hygiene(rule.name, adopted)
        services = (ssc.indexed_services(ctx.root, list(ctx.state.service_adr_dirs().values()),
                                         ctx.state.own_service_adr_dirs()) if ctx.state else [])  # fmt: skip
        if rule.component not in chosen or (
            status == "missing" and not ssc.applies(ctx.root, rule.name, adr_dir, services, ctx.detection.files)
        ):
            continue  # no subject here yet: init wouldn't propose it either (review P7-F06)
        item, label = f"seamspec.hygiene.{rule.name}", f"hygiene/{rule.name}"
        listed = ctx.state.projects_listed if ctx.state else []
        older = ledger.older(rule) if status == "locked" else None
        shared = ctx.state.projects_shared if ctx.state and ctx.state.service_docs else []
        files, skipped = ctx.detection.files, ctx.state.projects_not_covered if ctx.state else []
        why = ssc.outgrown(ctx.root, rule.name, listed, services, older[2], shared, files, skipped) if older else None
        if older and why and (older[1] is None or older[1].status == "PROPOSED"):  # PR #40; P11-D05; P12-D14
            then = (f"@{rule.version} ({older[1].id}) waiting for seamspec review to replace it" if older[1] else
                    f"swerepo init --only seamspec proposes @{rule.version} to replace it")  # fmt: skip
            message = f"{label}: the locked rule ({older[0]}) {why}: {then}"
            found.append(_missing(c, item, message, blocking=False))
        elif status in ("locked", "adopted", "declined"):
            word = {"locked": "locked", "adopted": "adopted", "declined": "declined by you"}[status]
            found.append(_ok(c, item, f"{label}: {word} ({rule_id})"))
        elif status == "proposed":
            message = f"{label}: proposed ({rule_id}), waiting for seamspec review"
            found.append(_missing(c, item, message, blocking=False))
        elif status == "adopted-not-locked":
            message = f"{label}: [seamspec.adopted] names {rule_id}, which isn't locked here"
            found.append(_missing(c, item, message, fix="name a locked rule under [seamspec.adopted]"))
        elif no_runner:  # `init --only seamspec` would fail again: the steps are in seamspec.runner, said once
            found.append(_missing(c, item, f"{label}: not proposed: SeamSpec has no pytest runner", blocking=False))
        else:
            message = f"{label}: not proposed yet (swerepo init --only seamspec)"
            found.append(_missing(c, item, message, blocking=False))
    if no_runner and any(f.message.endswith("not proposed: SeamSpec has no pytest runner") for f in found):
        from swerepo.init import joined, runner_steps, runner_waits  # init imports check

        steps = joined(runner_steps(ctx.root))
        waits = runner_waits(ctx.root)
        later = f", once {waits} is merged" if waits else ""
        message = f"{ssc.NO_RUNNER}, which SWERepo's hygiene rules need{later}: {steps}"
        found.append(_missing(c, "seamspec.runner", message, blocking=False, fix=steps))
    waiting = ledger.waiting()
    if waiting:
        # the earned spec is refreshed after the review, or CI's spec check fails (review P8-T, change 2)
        message = (
            f"{len(waiting)} proposal(s) waiting for your review: seamspec review && seamspec spec --out "
            f"{ssc.EARNED_SPEC}"
        )
        found.append(_missing(c, "seamspec.waiting", message, blocking=False))
    return found


def _seamspec_workflows(ctx: Context, mode: object) -> list[Finding]:
    """SeamSpec's own workflow, unpinned, in any mode (review P7-F06), and strict mode's CODEOWNERS block
    (ADR-20261124-cd64 points 3 and 4)."""
    c, found = "seamspec", []
    workflow = ctx.read(ssc.WORKFLOW)
    if workflow is not None and ssc.unpinned(workflow):
        how = "pin them, or delete it and run swerepo init --only seamspec"  # init keeps a file it finds (P8-A09)
        message = f"{ssc.WORKFLOW}: actions not pinned to commits, so the workflow audit fails ({how})"
        found.append(_missing(c, "seamspec.workflow", message, ssc.WORKFLOW, fix=f"{ssc.WORKFLOW}: {how}"))
    if mode != "strict":
        return found
    owners = ctx.read(github.CODEOWNERS)
    team = bool(ctx.state and ctx.state.mode == "team")
    for problem in ssc.codeowners_problems(owners or ""):
        message = f"{github.CODEOWNERS}: {problem}"
        fix = "fix CODEOWNERS for SeamSpec's strict mode"
        found.append(_missing(c, "seamspec.codeowners", message, github.CODEOWNERS, blocking=team, fix=fix))
    return found


def _seamspec_vitest(ctx: Context) -> list[Finding]:
    """SeamSpec's rules in TypeScript (ADR-20261226-1e88, change H): each workflow of SWERepo's that runs the locked
    rules installs the root's package as it is now, and the project's own tests leave the rules out."""
    c, found = "seamspec", []
    on = ssc.vitest_on(ctx.root)
    skipped = ctx.state.projects_not_covered if ctx.state else []
    wanted = ci.NodeInstall.of(ctx.root, ctx.detection.files, skipped) if on else None
    for path in (standard.CI_WORKFLOW, ssc.WORKFLOW) if ctx.store is not None else ():
        record = _unchanged(ctx, path)
        if record is None or record.inputs is None:
            continue
        if path == standard.CI_WORKFLOW:
            behind = record.inputs.get("seamspec_node", "") != (wanted.line if wanted else "")
        else:  # its install steps are recorded as they are
            now = ci.seamspec_node_steps(ctx.store, wanted, guard=False) if wanted else ""
            steps = record.inputs.get("seamspec_install", "")
            behind = not steps.endswith(now) if now else "actions/setup-node@" in steps
        if behind:
            what = "doesn't set Node up as SeamSpec's rules in TypeScript need"
            message = f"{path}: its SeamSpec job {what if wanted else 'sets Node up, and no rule runs with vitest'}"
            found.append(Finding(c, "seamspec.vitest", OUTDATED, f"{message}: swerepo update", path))
    rules = any(name.startswith(f"{ssc.VITEST_RULES}/") and ".test." in name for name in ctx.detection.files)
    if on and rules and ssc.vitest_takes_rules(ctx.root):
        fix = f"leave {ssc.VITEST_RULES}/ out of package.json's test script"
        message = f"the project's own tests run SeamSpec's rules too: vitest run --exclude '{ssc.VITEST_RULES}/**'"
        found.append(_missing(c, "seamspec.vitest-tests", message, "package.json", blocking=False, fix=fix))
    return found


RUNNER_CHECK = "runner config"  # what `seamspec doctor` calls its check of a runner's files


def _seamspec_local(ctx: Context) -> list[Finding]:
    """On a person's machine only (never with --ci): the installed SeamSpec against the CI pin, `seamspec doctor`,
    and whether the earned spec is current. Each of these commands only reads (ADR-20261124-cd64 point 9)."""
    if not ctx.local or ssc.command() is None:
        return []
    c, found = "seamspec", []
    pinned = ctx.state.tools.get("seamspec") if ctx.state else None
    installed = ssc.installed_version(ctx.root)
    if ssc.newer(installed, pinned):
        message = f"SeamSpec {installed} installed, CI pins {pinned}: swerepo -u --seamspec"
        found.append(Finding(c, "seamspec.pin", OUTDATED, message))
    elif installed:
        found.append(_ok(c, "seamspec.pin", f"SeamSpec {installed} installed; CI pins {pinned or 'none recorded'}"))
    doctor = ssc.doctor(ctx.root)
    if doctor is not None:
        errors, warnings = doctor
        if RUNNER_CHECK in errors and ssc.pytest_ini_missing(ctx.root):
            # the runner was just turned on by hand, and one command of SWERepo's finishes it (the third trial, e)
            errors = [name for name in errors if name != RUNNER_CHECK]
            step = "swerepo init --only seamspec (in a terminal)"
            message = f"{ssc.PYTEST_INI}, which SeamSpec's pytest runner reads, isn't there yet: {step} writes it"
            found.append(_missing(c, "seamspec.pytest-ini", message, ssc.PYTEST_INI, fix=step))
            if not errors and not warnings:
                doctor = None  # nothing else to report, and not healthy yet
    if doctor is not None:
        # the checks' names only: SeamSpec's own messages can name machine paths, which check never prints
        if errors:
            message = f"seamspec doctor: error in {', '.join(errors)} (seamspec doctor --json shows why)"
            found.append(_missing(c, "seamspec.doctor", message, fix="fix what seamspec doctor reports"))
        elif warnings:
            message = f"seamspec doctor: warning in {', '.join(warnings)} (seamspec doctor --json shows why)"
            found.append(_missing(c, "seamspec.doctor", message, blocking=False))
        else:
            found.append(_ok(c, "seamspec.doctor", "seamspec doctor: healthy"))
    if ctx.exists(ssc.EARNED_SPEC):
        current = ssc.run_read(["spec", "--check", ssc.EARNED_SPEC], ctx.root)
        if current is not None and current.returncode != 0:
            command = f"seamspec spec --out {ssc.EARNED_SPEC}"
            message = f"{ssc.EARNED_SPEC} is out of date: {command}"
            found.append(_missing(c, "seamspec.earned-spec-current", message, ssc.EARNED_SPEC, fix=command))
    return found


_STEPS_KEY = re.compile(r"^ *steps:\s*(?:#.*)?$")
_ITEM = re.compile(r"^(?P<dash> *-\s+)(?P<rest>.*)$")
_KEY = re.compile(r"^(?P<key>[A-Za-z_][\w-]*):(?:\s+(?P<value>.*?))?\s*$")
# uv and uvx options that take a value, so the value isn't read as the command
_OPTIONS_WITH_VALUES = frozenset({
    "--from", "--with", "--with-requirements", "--with-editable", "--python", "-p", "--project", "--directory",
    "--extra", "--group", "--env-file", "--package",
})  # fmt: skip


def _runs(text: str | None) -> list[str]:
    """The shell commands of a workflow's steps: the `run` key of each item of a `steps:` list, one line or
    a block (`|`, `>`). Step names, other keys, `env` values (even one named `run`) and comments never
    count (Copilot's review of PR #3 and #4)."""
    lines, runs, index = (text or "").splitlines(), [], 0
    steps_indent: int | None = None  # column of the current `steps:` key
    step_dash: int | None = None  # column of the dash that starts each step
    step_col: int | None = None  # column of the current step's keys
    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = _indent(line)
        # a line at or left of `steps:` ends the list, except a dash at its column (a list YAML doesn't indent)
        dash_at_steps = indent == steps_indent and line.lstrip().startswith("-")
        if steps_indent is not None and indent <= steps_indent and not dash_at_steps:
            steps_indent = step_dash = step_col = None
        if steps_indent is None and _STEPS_KEY.match(line):  # a `steps:` inside a step is an argument
            steps_indent, step_dash, step_col = indent, None, None
            continue
        if steps_indent is None:
            continue
        body, col = line[indent:], indent
        item = _ITEM.match(line)
        if item:
            if step_dash is None:
                step_dash = indent
            if indent != step_dash:
                continue  # a list inside a step (`with:` arguments), not a step
            body, col = item.group("rest"), len(item.group("dash"))
            step_col = col
        key = _KEY.match(body)
        if key is None or key.group("key") != "run" or col != step_col:
            continue
        value = _without_comments(key.group("value") or "").strip()
        if value[:1] in ("|", ">"):
            block = []
            while index < len(lines) and (not lines[index].strip() or _indent(lines[index]) > col):
                block.append(lines[index].strip())
                index += 1
            runs.append((" " if value.startswith(">") else "\n").join(b for b in block if b))
        else:
            runs.append(value.strip("'\""))
    return runs


def _runs_seamspec_verify(command: str) -> bool:
    """Whether a shell command runs `seamspec verify` as a command, directly or through `uv run`, `uvx`,
    `uv tool run` or `python -m`; not as an argument (`echo seamspec verify`) or in a comment."""
    script = command.replace("\\\n", " ")
    for segment in re.split(r"&&|\|\||[;|&\n]", script):
        try:
            words = shlex.split(segment, comments=True)
        except ValueError:
            continue
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
            words = words[1:]  # VAR=value before the command
        while True:
            if words[:2] == ["uv", "run"]:
                words = _skip_options(words[2:])
            elif words[:3] == ["uv", "tool", "run"]:
                words = _skip_options(words[3:])
            elif words[:1] == ["uvx"]:
                words = _skip_options(words[1:])
            elif len(words) > 2 and re.fullmatch(r"python[\d.]*", words[0]) and words[1] == "-m":
                words = words[2:]
            else:
                break
        if words and re.fullmatch(r"seamspec(?:==\S+)?", words[0]) and words[1:2] == ["verify"]:
            return True
    return False


def _skip_options(words: list[str]) -> list[str]:
    while words and words[0].startswith("-"):
        words = words[2:] if words[0] in _OPTIONS_WITH_VALUES else words[1:]
    return words


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _without_comments(text: str | None) -> str:
    """YAML text without comment lines and trailing ` # comments` (a `#` inside a string may be cut too,
    which can only turn a ✓ into a ✗, never the reverse)."""
    lines = []
    for line in (text or "").splitlines():
        code = re.split(r"(?:^|\s)#", line, maxsplit=1)[0]
        lines.append(code)
    return "\n".join(lines)


def _charts_job(ctx: Context, charts: dict[str, Chart]) -> Finding:
    """The `charts` job is in swerepo-ci.yml, `ci-ok` waits for it, and it checks each recorded chart as recorded."""
    c, item, path = "deploy", "deploy.job", standard.CI_WORKFLOW
    fix = "swerepo update --only ci,deploy"
    text = ctx.read(path)
    if text is None:
        message = f"nothing checks the charts: {path} is missing"
        return _missing(c, item, message, path, fix="swerepo init --only ci,deploy")
    jobs = workflow_jobs(text)
    if "charts" not in jobs:
        return _missing(c, item, f"{path} has no charts job: nothing checks the charts ({fix})", path, fix=fix)
    if "charts" not in jobs.get("ci-ok", []):
        return _missing(
            c, item, "ci-ok doesn't wait for charts: a broken chart wouldn't block a merge", path, fix=CI_OK
        )
    lines = {line.strip() for line in job_blocks(text)["charts"].splitlines()}
    behind = [check.path for check in deploy.checks(charts) if check.line not in lines]
    if behind:
        message = f"the charts job doesn't check {', '.join(behind)} as {FILE_NAME} records ({fix})"
        return _missing(c, item, message, path, fix=fix)
    return _ok(c, item, "the charts job checks every chart", path)


def _deploy(ctx: Context) -> list[Finding]:
    """What is deployed with Helm (ADR-20261223-8c26, change D.7): each chart is there, every project is deployed or
    recorded as not, and which charts' problems still only warn. A chart's content is the `charts` job's work."""
    c, state = "deploy", ctx.state
    charts = state.charts if state else {}
    listed, shared = (state.projects_listed, state.projects_shared) if state else ([], [])
    skipped = state.projects_not_covered if state else []
    deployable = deploy.projects(ctx.root, listed, shared, ctx.detection.files, skipped)
    found = []
    for project, chart in charts.items():
        item = "deploy.chart" if project == "." else f"deploy.chart.{project}"
        name = deploy.named(project)
        if why := deploy.problem(ctx.root, project, chart):
            fix = f"correct its path under [deploy.charts] in {FILE_NAME}"
            found.append(_missing(c, item, why, FILE_NAME, fix=fix))
        elif project not in deployable:
            fix = "swerepo init --only deploy"
            message = f"{name} has a chart recorded, and isn't a listed project any more ({fix})"
            found.append(_missing(c, item, message, chart.path, blocking=False, fix=fix))
        elif missing := deploy.missing_files(ctx.root, chart):
            fix = f"restore {', '.join(missing)}, or correct {name}'s entry under [deploy.charts] in {FILE_NAME}"
            found.append(_missing(c, item, f"the chart of {name}: {', '.join(missing)} missing", missing[0], fix=fix))
        else:
            found.append(_ok(c, item, f"{chart.path} ({name}, {chart.kind})", f"{chart.path}/Chart.yaml"))
    not_deployed = state.not_deployed if state else []
    undecided = [p for p in deployable if p not in charts and p not in not_deployed]
    if undecided:
        fix = f"swerepo init --charts {','.join(undecided)} for those deployed"
        message = (f"deployed or not? {', '.join(deploy.named(p) for p in undecided)}: {fix}, or add them to "
                   f"not_deployed under [deploy] in {FILE_NAME}")  # fmt: skip
        found.append(_missing(c, "deploy.undecided", message, FILE_NAME, blocking=False, fix=fix))
    elif not charts:
        found.append(_ok(c, "deploy.undecided", "every project is recorded as not deployed", FILE_NAME))
    if charts:
        found.append(_charts_job(ctx, charts))
        # the job reads it, recorded or not (review P13-F02)
        found.append(_present(ctx, c, "deploy.kube-linter", deploy.KUBE_LINTER, "kube-linter settings"))
    lacking = [tool for tool in deploy.TOOLS if charts and ctx.local and shutil.which(tool) is None]
    if lacking:
        found.append(_ok(c, "deploy.tools", "CI checks the charts; to run AGENTS.md's chart commands on this machine "
                                            f"too: install {' and '.join(lacking)}"))  # fmt: skip
    warning = [p for p, chart in charts.items() if not chart.enforce]
    if warning:
        fix = (f"once the charts job shows no problem, set enforce = true in {FILE_NAME}, then run swerepo update "
               "--only ci,deploy")  # fmt: skip
        message = f"chart problems only warn for {', '.join(deploy.named(p) for p in warning)}: {fix}"
        found.append(_missing(c, "deploy.enforce", message, FILE_NAME, blocking=False, fix=fix))
    return found


CHECKERS = {
    "docs": _docs,
    "agents": _agents,
    "ci": _ci,
    "security": _security,
    "github": _github,
    "seamspec": _seamspec,
    "deploy": _deploy,
}


# --- records in .swerepo.toml ----------------------------------------------------------------------


def _record_findings(ctx: Context, chosen: list[str], store: TemplateStore) -> list[Finding]:
    assert ctx.state is not None
    found: list[Finding] = []
    hosts = ctx.state.hosts if ctx.state.hosts_chosen else list(ctx.detection.hosts)
    for kind, records in (("file", ctx.state.files()), ("block", ctx.state.blocks())):
        for path, record in sorted(records.items()):
            component = record.template.split("/", 1)[0]
            if component == "agents" and path in standard.EDITOR_FILES and not standard.editor_chosen(path, hosts):
                continue  # an editor dropped: its file is the person's now (review P8-A01)
            if component in chosen:
                found.append(_record(ctx, kind, path, record, component, store))
    return found


def _record(ctx: Context, kind: str, path: str, record: Record, component: str, store: TemplateStore) -> Finding:
    item = f"{component}.{kind}:{path}"
    text = ctx.read(path)
    if text is None and component == "ci" and path in ("pyproject.toml", standard.CI_WORKFLOW) and _rootless(ctx):
        if (record.inputs or {}).get("root") == "false":  # written without a root project: removed (P11-F06)
            message = f"{path} removed (SWERepo wrote it for the projects --projects lists)"
            return _missing(component, item, message, path, fix=_rootless_fix(ctx))
        message = f"{path} gone with the root project (SWERepo wrote it)"  # review P10-T08
        return _missing(component, item, message, path, blocking=False, fix=_rootless_fix(ctx))
    if text is None:
        fix = _ci_fix(ctx) if component == "ci" else INIT  # no CI for a project init can't install (P10-T12)
        return _missing(component, item, f"{path} removed (SWERepo wrote it)", path, fix=fix)
    label = path if kind == "file" else f"{path} (SWERepo block)"
    if kind == "block":
        try:
            block = find_block(text, style=comment_style(path))
        except BlockError as error:
            return _missing(component, item, f"{path}: SWERepo block markers are broken ({error})", path, fix=MARKERS)
        if block is None:
            return _missing(component, item, f"{path}: SWERepo block removed", path)
        text = block.content
    seen = file_fingerprint(text, record.template) if kind == "file" else fingerprint(text)
    pins = ""
    if seen != record.written:
        if not (kind == "file" and path.startswith(".github/workflows/") and _only_newer_pins(store, record, text)):
            foreign = ci.foreign_note(text) if kind == "block" and Path(path).name == "pyproject.toml" else ""
            if foreign:  # another tool's table appended inside the block (review P8-A04)
                return Finding(component, item, CHANGED, f"{label}: {foreign}", path)
            return Finding(component, item, CHANGED, f"{label} changed by you (kept)", path)
        pins = ", newer action pins"
    try:
        _, name, version = parse_id(record.template)
        if github.is_builder(record.template):  # JSON built in Python, versioned like a template (ADR-4e40)
            latest = [int(github.latest(name).rsplit("@", 1)[1])]
        else:
            latest = _applicable(store, component, name, record, ctx)
    except TemplateError:
        latest = []
    if not latest:
        return Finding(component, item, UNKNOWN, f"{label}: template {record.template} isn't in this SWERepo", path)
    if latest[-1] > version:
        message = f"{label}: {record.template} → @{latest[-1]} available (swerepo update)"
        return Finding(component, item, OUTDATED, message, path)
    return _ok(component, item, f"{label} (current{pins})", path)


def _applicable(store: TemplateStore, component: str, name: str, record: Record, ctx: Context) -> list[int]:
    """The template's versions up to the newest that fits what the record was rendered for: a Python-only workflow's
    newest is workflow@5, and a Python repository's .gitignore block @2, whatever newer one Go and Rust brought
    (ADR-20261208-4d3b, review P12-D11)."""
    versions = store.versions(component, name)
    if f"{component}/{name}" == "security/gitignore":
        return [v for v in versions if v <= ci.gitignore_version(ctx.detection)]
    if f"{component}/{name}" == ci.PYPROJECT:  # @2 only where SWERepo started the project (ADR-20261223-8c26)
        strict = (record.inputs or {}).get("dropped_errors") == "true"
        return [v for v in versions if v <= ci.settings_version(strict)]
    if f"{component}/{name}" == ci.WORKFLOW and record.inputs is not None:
        try:
            newest = ci.workflow_version(rebuild.workflow_from(record.inputs))
        except (KeyError, ValueError, TypeError):
            return versions
        return [v for v in versions if v <= newest]
    return versions


def _only_newer_pins(store: TemplateStore, record: Record, text: str) -> bool:
    """Whether the workflow differs from SWERepo's render only by action pins moved to newer versions (Dependabot's;
    ADR-20261123-f571 point 3): the render rebuilt exactly from the record's inputs, with update's own code. Also
    after an `update` kept a newer pin, where `written` differs from `rendered` (P6-F03): any edit of the person's
    beyond pins still counts. Reads nothing but the templates."""
    if record.inputs is None:
        return False
    base = rebuild.rebuild(store, record.template, record.inputs)
    return (
        base is not None
        and file_fingerprint(base, record.template) == record.rendered
        and merge.pins_only_newer(base, text)
    )


def _without_repeats(findings: list[Finding], records: list[Finding]) -> list[Finding]:
    """Record findings, minus a ✓ or ✗ for a path the component already reported as ✓ or ✗: one line,
    and one count, per missing file. Changed, outdated and unknown records always show, and a warning never hides
    a blocking record finding (review P8-K04)."""

    def covers(f: Finding, r: Finding) -> bool:
        same = bool(f.path) and (f.component, f.path) == (r.component, r.path)
        return same and (f.status == OK or (f.status == MISSING and (f.blocking or not r.blocking)))

    return [r for r in records if r.status not in (OK, MISSING) or not any(covers(f, r) for f in findings)]


# --- running ---------------------------------------------------------------------------------------


def chosen_components(state: State | None, detection: Detection) -> list[str]:
    if state is not None and state.components_chosen:  # an empty list chooses nothing (ADR-fc5a point 2)
        chosen = set(state.components)
    else:
        chosen = set(standard.DEFAULT_COMPONENTS)
    return [c for c in COMPONENTS if c in chosen]


def run_check(
    root: Path,
    *,
    only: list[str] | None = None,
    base: str | None = None,
    author: str | None = None,
    skip: tuple[str, ...] = (),
    store: TemplateStore | None = None,
    exclude: tuple[str, ...] = (),
    read_github: bool = False,
    local: bool = False,
    labels: tuple[str, ...] = (),
) -> Report:
    """Check the repository at `root`. `exclude`: components to leave out (`--no-<component>`), from `only`
    or, without it, from the chosen ones. `labels`: the pull request's, for `[pr] skip_progress_label`. Raises
    UsageError for wrong usage (exit 2)."""
    if only is not None and not only:
        raise UsageError(f"--only needs at least one component (known: {', '.join(COMPONENTS)})")
    unknown = [c for c in [*(only or []), *exclude] if c not in COMPONENTS]
    if unknown:
        raise UsageError(f"unknown component {', '.join(unknown)} (known: {', '.join(COMPONENTS)})")
    bad_skip = [s for s in skip if s != "progress"]
    if bad_skip:
        raise UsageError(f"--skip takes 'progress', not {', '.join(bad_skip)}")
    root = root.resolve()
    if not root.is_dir():
        raise UsageError(f"{root.name}: not a folder")
    findings: list[Finding] = []

    state: State | None = None
    try:
        state = State.load(root)
    except StateError as error:
        findings.append(_missing("state", "state.read", str(error), FILE_NAME, fix=f"fix {FILE_NAME}"))
    newer = state.written_by_newer() if state else None
    if newer:
        findings.append(Finding("state", "state.newer", UNKNOWN, f"{FILE_NAME}: {newer}; upgrade SWERepo", FILE_NAME))

    detection = detect(root, ignore=state.project_ignore if state else ())
    if not detection.git.is_work_tree:
        message = "not a git repository: commit and pull-request checks skipped"
        if detection.git.nested_repos:
            message = f"this folder holds other repositories ({', '.join(detection.git.nested_repos)}): check one"
        findings.append(Finding("repository", "repository.git", UNKNOWN, message))
    elif not detection.git.is_toplevel:
        message = "a folder inside a git repository: files are looked for here, not at the repository's top"
        findings.append(Finding("repository", "repository.git", UNKNOWN, message))
    hub = github.GitHub.connect(root) if read_github else None  # read-only GET requests (ADR-20261123-4e40)
    chosen = chosen_components(state, detection)
    checking = tuple(c for c in COMPONENTS if c not in exclude and (c in only if only is not None else c in chosen))
    ctx = Context(root=root, detection=detection, state=state, hub=hub, local=local and detection.git.is_work_tree,
                  store=store or TemplateStore(), checking=checking, reads_github=read_github)  # fmt: skip
    for component in COMPONENTS:
        if component in exclude or (only is not None and component not in only):
            continue
        if component not in chosen and only is None:
            if component in OPT_IN:  # not even "not chosen": nothing changes without it (ADR-20261223-8c26)
                continue
            if component == "ci" and _rootless(ctx) and not ctx.exists(standard.CI_WORKFLOW):  # set up with 0.3
                findings.append(_ci_never_written(ctx))
                continue
            findings.append(Finding(component, f"{component}.chosen", NOT_CHOSEN, "not chosen"))
            continue
        findings.extend(CHECKERS[component](ctx))
    checked = [c for c in COMPONENTS if c in (chosen if only is None else only) and c not in exclude]
    if state is not None and not newer:
        findings.extend(_without_repeats(findings, _record_findings(ctx, checked, ctx.store or TemplateStore())))
    if base is not None:
        from swerepo.prrules import pr_findings  # needs git history; kept apart from the file checks

        label = state.skip_progress_label if state else None
        by_label = label if label is not None and label in labels else None  # review P11-D04
        findings.extend(pr_findings(ctx, base=base, author=author, skip_progress="progress" in skip,
                                    skip_label=by_label))  # fmt: skip
    return Report(folder=root.name, mode=state.mode if state else None, has_state=state is not None,
                  components=checked, findings=findings)  # fmt: skip


def in_github_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def pull_request_labels() -> tuple[str, ...]:
    """The pull request's labels, from the event payload GitHub Actions names in `GITHUB_EVENT_PATH` (review P11-D04,
    P11-D14): nothing from them reaches a shell. Unset, unreadable or not a pull request's payload: no labels,
    silently, and the path is never printed."""
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return ()
    try:
        event = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ()
    pull = event.get("pull_request") if isinstance(event, dict) else None
    labels = pull.get("labels") if isinstance(pull, dict) else None
    if not isinstance(labels, list):
        return ()
    return tuple(label["name"] for label in labels if isinstance(label, dict) and isinstance(label.get("name"), str))
