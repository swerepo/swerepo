"""The `swerepo` command line.

`check`, `init`, `update`, `diff`, `status`, `progress`, `adr`, `threads`, `privacy` and `hook`, for standard 1's six
components (SWEREPO-SPEC §7).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer

from swerepo import __version__, branches, ci, deploy, github, node, pullrequest, standard
from swerepo import reminder as reminders
from swerepo import seamspec_component as ssc
from swerepo import start as starting
from swerepo.adr import AdrError, new_adr, write_index
from swerepo.blocks import inside
from swerepo.check import UsageError, in_github_actions, job_blocks, one_line, pull_request_labels, run_check
from swerepo.detect import detect
from swerepo.init import (
    APPLY,
    CANT_MERGE,
    CHANGED,
    CONFLICT,
    CONTACT_HELP,
    CURRENT,
    HOST_NAMES,
    HOSTS,
    MERGE,
    MODE_MEANING,
    NOTE,
    REWRITE,
    WAITING,
    Action,
    InitError,
    apply,
    apply_exclusion,
    apply_github,
    apply_seamspec,
    check_chart_places,
    code_owner_refusal,
    contact_default,
    contact_problem,
    contact_word,
    git_init,
    joined,
    make_plan,
    noreply_warning,
    repository_private,
    resolve_components,
    runner_note,
    runner_steps,
    runner_waits,
    seamspec_steps,
    write_earned_spec,
)
from swerepo.progress import ProgressError, new_entry, report
from swerepo.reminder import colour_ok
from swerepo.state import COMPONENTS, State, StateError

app = typer.Typer(
    name="swerepo",
    help="Set up a repository the way an AI-assisted team should work, and keep it that way.",
    add_completion=False,
    no_args_is_help=True,
)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"swerepo {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False, "--version", callback=_show_version, is_eager=True, help="Show the version and exit."
    ),
) -> None:
    """SWERepo. See SWEREPO-SPEC.md for what each command will do."""


# `--docs` is `--only docs`, `--no-docs` skips docs, and so for every component (spec §7). Read from the extra
# arguments rather than declared one by one, and checked: anything else is wrong usage.
EXTRA_ARGS = {"allow_extra_args": True, "ignore_unknown_options": True}
SHORTHAND = "Shorthand: --docs is --only docs, --no-docs skips docs; likewise for every component."


def _selection(only: str | None, extra: list[str]) -> tuple[list[str] | None, list[str]]:
    """(`--only` list or None, skipped components) from `--only` and the shorthand flags."""
    chosen = [c.strip() for c in only.split(",") if c.strip()] if only is not None else None
    skip: list[str] = []
    for arg in extra:
        name = arg.removeprefix("--no-") if arg.startswith("--no-") else arg.removeprefix("--")
        if not arg.startswith("--") or name not in COMPONENTS:
            raise UsageError(f"unknown option or argument {arg!r} ({SHORTHAND.lower()})")
        if arg.startswith("--no-"):
            skip.append(name)
        else:
            chosen = [*(chosen or []), name]
    return chosen, skip


def _fail(error: Exception, code: int, prefix: str) -> typer.Exit:
    typer.echo(one_line(f"swerepo {prefix}: {error}"), err=True)
    return typer.Exit(code)


@app.command(context_settings=EXTRA_ARGS, epilog=SHORTHAND)
def check(
    ctx: typer.Context,
    only: Annotated[str | None, typer.Option("--only", help="Check only these components, comma-separated.")] = None,
    base: Annotated[str | None, typer.Option("--base", help="Also check pull-request rules against this ref.")] = None,
    author: Annotated[str | None, typer.Option("--author", help="The pull request's author (bot exemptions).")] = None,
    skip: Annotated[list[str] | None, typer.Option("--skip", help="Skip a pull-request rule: progress.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    ci: Annotated[bool, typer.Option("--ci", help="For workflows: never call GitHub; annotate on Actions.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository to check.")] = Path("."),
) -> None:
    """Report what the repository meets, misses or has changed. Changes nothing."""
    try:
        components, skipped = _selection(only, ctx.args)
        if components is not None and components and not [c for c in components if c not in skipped]:
            raise UsageError("nothing left to check after the --no- flags")
        result = run_check(
            path, only=components, base=base, author=author, skip=tuple(skip or ()), exclude=tuple(skipped),
            read_github=not ci,  # CI never needs GitHub access (spec §15)
            local=not ci,  # local git hooks exist only on a person's machine (ADR-20261123-24e0)
            labels=pull_request_labels() if ci and in_github_actions() else (),  # review P11-D04
        )  # fmt: skip
    except UsageError as error:
        raise _fail(error, 2, "check") from error
    if as_json:
        typer.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        typer.echo(result.render_text())
    if ci and in_github_actions() and not as_json:  # --json prints one JSON value and nothing else
        for line in result.annotations():
            typer.echo(line)
    raise typer.Exit(result.exit_code)


EDITORS_HELP = (
    "agents: the editors in use, comma-separated (claude, cursor, vscode, antigravity, gemini), all, or none; "
    "replaces the recorded ones"
)


APPLY_GITHUB_HELP = (
    "github: with --yes, also apply the ruleset and merge settings on GitHub (in a terminal you're shown each and "
    "asked; --yes alone never changes GitHub)"
)


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _editor_names(text: str, given: str) -> list[str]:
    """Editor names from a comma- or space-separated list, without repeats; [] for `none` (review P8-A01), every
    editor for `all` (review P8-R, change 5)."""
    names = list(dict.fromkeys(h.strip().lower() for h in text.replace(" ", ",").split(",") if h.strip()))
    if not names:
        raise UsageError(f"{given}: name the editors ({', '.join(HOSTS)}), all, or none")
    for word, meaning in (("none", "no editor"), ("all", "every editor")):
        if word in names and len(names) > 1:
            raise UsageError(f"{given}: {word} means {meaning}; it can't go with others")
    if names == ["all"]:
        return list(HOSTS)
    return [] if names == ["none"] else names


def _parse_editors(text: str | None, components: list[str]) -> list[str] | None:
    """`--editors claude,antigravity` (or `none`): the editors to set up and record; None when not given. Only with
    `agents`, which writes and records them, so they're never shown as recorded when they aren't (P8-A01, P8-A08)."""
    if text is None:
        return None
    if "agents" not in components:
        raise UsageError("--editors sets up and records the editors' files: it needs the agents component")
    return _editor_names(text, "--editors")


def _ask_hosts(detected: list[str]) -> list[str]:
    """Which editors the project uses (spec §6.6), pre-filled from what detection found; each shown by its real name
    with the word to type (review P8-R, change 5)."""
    listed = ", ".join(f"{HOST_NAMES[h]} ({h})" for h in HOSTS)
    while True:
        answer = typer.prompt(
            f"Editors in use: {listed}. Type all, none, or a list", default=", ".join(detected) or "none"
        )
        try:
            names = _editor_names(answer, "editors")
        except UsageError as error:
            typer.echo(str(error))
            continue
        unknown = [h for h in names if h not in HOSTS]
        if not unknown:
            return names
        typer.echo(f"unknown editor {', '.join(unknown)} (known: {', '.join(HOSTS)})")


def _ask_lint() -> str:
    """Keep the project's linters, or move to ruff gradually (spec §6.3)."""
    typer.echo(
        "Linters other than ruff were found. Keep them (CI runs them), or move to ruff gradually "
        "(ruff checks only the files each change touches)?"
    )
    answer = typer.prompt("Linters (keep, gradual)", default="keep").strip().lower()
    return "gradual" if answer.startswith("g") else "kept"


def _ask_contact(root: Path) -> str:
    """Who to report vulnerabilities to, for SECURITY.md (ADR-20261122-a48e point 1): asked again until the answer is
    one SECURITY.md can use, and never `github` on a private repository (ADR-20261204-6fe7)."""
    private = repository_private(root)
    default = contact_default(root, private)
    typer.echo(CONTACT_HELP)
    while True:
        answer = contact_word(typer.prompt("Security contact", default=default).strip())  # GitHub: github (P12-T04)
        problem = contact_problem(answer, private)
        if problem is None:
            return answer
        typer.echo(problem)


GO_MODULE_ASK = (
    "Go names a module by where its code lives: usually the repository's address without https://, "
    "such as github.com/<owner>/<repository>. With no GitHub remote yet, the default is this folder's "
    "name, which builds and tests the same but can't be fetched by others; change it in go.mod later."
)
PROTECTED_HELP = ("github: the branch pull requests merge into, then release branches, comma-separated "
                  "(develop,release), or none for the default branch alone; each is protected once swerepo-ci.yml "
                  "is on it.")  # fmt: skip
ON_PUSH_HELP = "github: Copilot reviews every push, and merges wait for its review of the latest commit."
SERVICE_DOCS_HELP = "docs: each listed project keeps its own ADRs (docs/adr/) and SPEC.md."
SHARED_HELP = ("Monorepo: packages any project may use, comma-separated: listed like --projects, with no ADRs or spec "
               "of their own.")  # fmt: skip
OBSERVABILITY_HELP = ("docs: docs/OBSERVABILITY.md, how every service reports traces, metrics and logs, and a runbook "
                      "for debugging with them.")  # fmt: skip
CHART_HELP = "With the deploy component: service or cron (a scheduled job) gives it a Helm chart; none: not deployed."
CHART_ANSWERS = ("service", "cron", "none")
CHARTS_HELP = ("deploy: the projects deployed with Helm, comma-separated: FOLDER, or FOLDER=cron for a scheduled job; "
               ". is the root. Each gets a starter chart unless it has one; the others are recorded as not "
               "deployed.")  # fmt: skip
HELM_HELP = (
    "deploy: the major version of Helm CI checks the charts with, the one you deploy with: 4 (the default) or 3."
)
START_HELP = (f"Start a project first: {starting.CHOICES} at the root, or FOLDER=STACK in a folder (repeatable), "
              "or none.")  # fmt: skip
GO_MODULE_HELP = "With --start: the Go module path of the root, or the prefix of the Go folders started."
TYPECHECK_HELP = ("ci: the type checker CI runs, ty, pyright or mypy (none by default); it only warns on an existing "
                  "codebase until --typecheck-enforce.")  # fmt: skip
TYPECHECK_ENFORCE_HELP = "ci: the type check fails the job, once its errors are fixed."
FRAGMENTS_HELP = ("docs: changelog entries go in changelog.d/ and swerepo changelog release compiles them; "
                  "--no-changelog-fragments edits CHANGELOG.md directly.")  # fmt: skip
ADVISORY_HELP = ("github: CI waits for Copilot's review only while one is coming, and no rule requests it; "
                 "--no-copilot-advisory makes every pull request wait for one.")  # fmt: skip


def _parse_protected(text: str | None) -> list[str] | None:
    """`--protected-branches develop,release` as a list, in order; empty names kept, for make_plan to refuse. `none` is
    the default branch alone, and goes with no other name (review P9-F05)."""
    if text is None:
        return None
    names = [name.strip() for name in text.split(",")]
    if "none" in names:
        if len(names) > 1:
            raise UsageError("--protected-branches: none means the default branch alone; it can't go with others")
        return []
    return names


def _recorded_protected(path: Path) -> list[str]:
    """`[github] protected_branches` as recorded, or none (make_plan reports an unreadable `.swerepo.toml`)."""
    try:
        state = State.load(path.resolve())
    except StateError:
        return []
    found = state.github.get("protected_branches") if state else None
    return [str(name) for name in found] if isinstance(found, list) else []


def _ask_github(
    ask: dict[str, str], refuse_owner: Callable[[str], str | None] | None = None, teams: list[str] | None = None
) -> dict[str, object]:
    """The mode and the code owner (spec §12), each only when neither given nor recorded, with the default init
    detected (`team` for an organisation's repository, the owner's login for a user's; review P5-F04). `teams`: an
    organisation's teams with write access, named in the question (review P8-R, change 6)."""
    answers: dict[str, object] = {}
    if "mode" in ask:
        typer.echo("Mode for the ruleset:")
        for mode, meaning in MODE_MEANING.items():
            typer.echo(f"  {mode}: {meaning}")
        typer.echo("Nobody can approve their own pull request, so team mode needs a second person or identity.")
        answers["mode"] = typer.prompt("Mode (solo, team)", default=ask["mode"]).strip().lower()
    if "code_owner" in ask:
        listed = f"; teams with write access: {', '.join(teams[:5])}" if teams else ""
        prompt = f"Code owner for governance files ({' or '.join(github.OWNER_EXAMPLES)}, or none{listed})"
        while True:  # asked again until GitHub doesn't refuse it; offline, any well-formed owner (review P8-K)
            answer = typer.prompt(prompt, default=ask["code_owner"]).strip()
            refusal = refuse_owner(answer) if refuse_owner is not None else None
            if not refusal:
                break
            typer.echo(f"{answer}: {refusal}")
        answers["code_owner"] = answer
    if "copilot_review" in ask:  # review P9-D, change 4: what GitHub showed is the default
        if ask.get("copilot_note"):  # the evidence, and what a yes means (review P10-D01 point 5)
            typer.echo(ask["copilot_note"])
        answers["copilot_review"] = typer.confirm("Copilot reviews pull requests here?",
                                                  default=ask["copilot_review"] == "yes")  # fmt: skip
    return answers


def _owner_default(path: Path, ask: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """The code-owner question's default for an organisation's repository, where init has none to propose: its one
    admin or maintain team, else the `gh` login with write access (review P8-R, change 6). Read here, once, only
    when the question is asked in a terminal, never while planning (P8-R07)."""
    if ask.get("code_owner") != github.NO_OWNER:
        return ask, []
    hub = github.GitHub.connect(path.resolve())
    if hub is None:
        return ask, []
    teams, default = hub.code_owner_suggestions()
    return ({**ask, "code_owner": default} if default else ask), teams


def _ask_adopt(names: list[str], locked: list[tuple[str, str]]) -> dict[str, str]:
    """For each hygiene rule SWERepo would propose, whether a locked rule of the repository's own already covers it
    (ADR-20261124-cd64 point 6). Enter proposes SWERepo's."""
    ids = {rule_id for rule_id, _ in locked}
    typer.echo("Locked rules here:")
    for rule_id, title in locked:
        typer.echo(f"  {rule_id}  {one_line(title)}")
    answers: dict[str, str] = {}
    for name in names:
        while True:
            given = typer.prompt(f"A locked rule that covers hygiene/{name} (its id, or Enter to propose SWERepo's)",
                                 default="", show_default=False).strip()  # fmt: skip
            if not given or given in ids:
                break
            typer.echo(f"{given}: not one of the locked rules above")
        if given:
            answers[name] = given
    return answers


def _parse_adopt(given: list[str] | None) -> dict[str, str]:
    adopt: dict[str, str] = {}
    for item in given or []:
        name, sep, rule_id = item.partition("=")
        if not sep or not name.strip() or not rule_id.strip():
            raise UsageError(f"--adopt {item}: NAME=ID, for example privacy=inv_62d51113")
        adopt[name.strip()] = rule_id.strip()
    return adopt


def _seamspec_after(plan, path: Path, interactive: bool) -> list[str]:
    """SeamSpec's steps after the files: its own setup in this terminal, the hygiene proposals, the review if the
    person takes it now, then the earned spec (spec §13)."""
    waiting = plan.seamspec_propose or plan.seamspec_no_runner
    if not (plan.seamspec_run or waiting or plan.seamspec_spec or plan.seamspec_doctor):
        return []
    lines, ids = apply_seamspec(plan, path)
    if interactive:  # shown before the question about reviewing them; otherwise returned, so --json stays one object
        for line in lines:
            typer.echo(one_line(line))
        lines = []
    runner = ssc.runner_found(path.resolve())  # without it, a review can approve nothing (review P8-T, change 1)
    if ids and runner and interactive and typer.confirm("Review the proposed rules now (seamspec review)?",
                                                        default=True):  # fmt: skip
        found = ssc.command()
        if found:
            subprocess.run([found, "review"], cwd=path.resolve(), check=False)  # the person decides there
    elif ids and runner:  # without the runner, apply_seamspec's own line already said what to run (P8-T03)
        steps = joined(seamspec_steps(path.resolve()))
        lines.append(f"Next: {steps}, to approve or reject each proposed rule (SWERepo never approves)")
    written = write_earned_spec(path) if plan.seamspec_spec else None  # only when the plan holds it (review P7-F08)
    if written:
        lines.append(written)
    if plan.seamspec_doctor:  # update reports SeamSpec's own health last (ADR-20261124-cd64 point 8)
        doctor = ssc.doctor(path.resolve())
        if doctor is not None:
            errors, warnings = doctor
            said = (f"error in {', '.join(errors)}" if errors else f"warning in {', '.join(warnings)}" if warnings
                    else "healthy")  # fmt: skip
            lines.append(f"seamspec doctor: {said}")
    return lines


COPILOT_NOTE = (
    "Until a ruleset requests Copilot's review on the default branch, CI's copilot-review passes without "
    "waiting. To have Copilot review a pull request anyway: gh pr edit <number> --add-reviewer @copilot"
)
COPILOT_NOTE_PROTECTED = COPILOT_NOTE.replace("on the default branch", "on a protected branch")  # review P9-F06


COPILOT_NOTE_OLD_JOB = (
    "swerepo-ci.yml's copilot-review still waits for Copilot's review on every pull request: run swerepo update "
    "--only ci and merge it. Until then, ask Copilot on each pull request: gh pr edit <number> --add-reviewer @copilot"
)


def _security_body(name: str) -> str:
    """The body `PATCH repos/{r}` sends to turn one security setting on, as shown before asking (review P9-F03)."""
    return json.dumps({"security_and_analysis": {name: {"status": "enabled"}}})


def _copilot_wait(path: Path) -> bool:
    """Whether CI waits for Copilot's review on every pull request, as recorded: not when advisory (P10-D06 point 2:
    the first release pull request asks it)."""
    try:
        state = State.load(path)
    except StateError:
        return False
    if state is None or state.values.get("ci_copilot_review") != "true":
        return False
    return state.values.get("ci_copilot_advisory") != "true"


def _copilot_note(plan, path: Path, declined: bool) -> list[str]:
    """The note that CI doesn't wait for Copilot yet: where init or update leaves the ruleset unapplied (held for
    --apply-github, said no to in a terminal, or gh missing or logged out) and the workflow waits for Copilot's review
    (ADR-20261126-c228). Never under --no-copilot-review, and not before there is a GitHub repository."""
    try:
        state = State.load(path)
    except StateError:
        return []
    if state is None or state.values.get("ci_copilot_review") != "true":
        return []
    if state.values.get("ci_copilot_advisory") == "true":
        return []  # advisory: nothing waits for a rule (P10-D06 point 3)
    waiting = any(a.verb == "waiting" and a.component == "github" for a in plan.actions)
    logged_out = waiting and plan.github_remote is not None and plan.github_slug is None
    waits = bool(plan.github_wait or plan.github_wait_release)  # either ruleset (review P9-F06)
    left = (plan.github_held or declined or waits) and plan.copilot_unrequested
    if not (left or logged_out):
        return []
    try:
        text = (path / standard.CI_WORKFLOW).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    # the pass is promised only where the job on disk reads the rules; an older one still waits (PR #24 review)
    if "rules/branches/" not in job_blocks(text).get("copilot-review", ""):
        return [COPILOT_NOTE_OLD_JOB]
    return [COPILOT_NOTE if len(plan.protected) < 2 else COPILOT_NOTE_PROTECTED]


def _apply_github(plan, path: Path, yes: bool) -> tuple[list[str], bool]:
    """Show each GitHub change as JSON and apply what the person says yes to (all of them with --yes). Also returns
    whether the person said no to the ruleset (for the Copilot note). Anything not applied, said no to or skipped,
    is marked on the plan (`github_incomplete`), so the reminder keeps the GitHub step (review P8-S11)."""
    only_default = len(plan.protected) <= 1
    labels = {
        "ruleset": 'Apply ruleset "swerepo"' + (" on the default branch?" if only_default else "?"),
        "ruleset-release": f'Apply ruleset "{github.RELEASE_RULESET_NAME}" on the release branches?',
        "settings": "Apply merge settings?",
        "alerts": "Turn on Dependabot alerts?",
        "security_updates": "Turn on Dependabot security updates?",
        "private_reporting": "Turn on private vulnerability reporting?",
        "secret_scanning": "Turn on secret scanning?",
        "secret_scanning_push_protection": "Turn on push protection?",
        "codeql": "Turn on CodeQL's default setup?",
    }
    slug = plan.github_slug
    requests = {  # no body of SWERepo's own to show: the request itself is what's shown (review P8-S, P9-D change 5)
        "alerts": f"PUT repos/{slug}/{github.DEPENDABOT['alerts']}   (Dependabot alerts, and the dependency graph "
        "with them)",
        "security_updates": f"PUT repos/{slug}/{github.DEPENDABOT['security_updates']}   (Dependabot opens pull "
        "requests that fix vulnerable dependencies)",
        "private_reporting": f"PUT repos/{slug}/private-vulnerability-reporting   (people report vulnerabilities "
        "privately on the Security tab)",
        "secret_scanning": f"PATCH repos/{slug}  {_security_body('secret_scanning')}   (GitHub flags secrets "
        "committed here)",
        "secret_scanning_push_protection": f"PATCH repos/{slug}  {_security_body('secret_scanning_push_protection')}"
        "   (pushes holding a secret are blocked)",
        "codeql": f'PATCH repos/{slug}/code-scanning/default-setup  {{"state": "configured"}}   (GitHub runs CodeQL on '
        "pushes and pull requests; a rule here requires code scanning)",
    }
    chosen: list[str] = []
    done: list[str] = []
    held: set[str] = set()  # held back because the setting it needs was said yes to and didn't come on
    for name, data in plan.github_apply.items():
        # GitHub refuses security updates while alerts are off (422; the owner's check, 2026-11-27), and push
        # protection while secret scanning is off (P9-D04 point 1): not asked when the one they need was said no to,
        # or was sent and didn't come on (review P10-F03)
        needs = {"security_updates": ("alerts", plan.dependabot_alerts_on, "Dependabot security updates need "
                                      "Dependabot alerts on first"),
                 "secret_scanning_push_protection": ("secret_scanning", plan.secret_scanning_on, "Push protection "
                                                     "needs secret scanning on first")}.get(name)  # fmt: skip
        if needs is not None and needs[0] in plan.github_apply and not needs[1]:
            typer.echo(f"{needs[2]}: {'not sent' if yes else 'not asked'}")
            if needs[0] in chosen:
                held.add(name)
            continue
        if not yes:
            if name in requests:
                typer.echo(requests[name])
            else:
                typer.echo(json.dumps(data, indent=2))
            if not typer.confirm(labels[name], default=False):
                continue
        chosen.append(name)
        # sent as soon as it's said yes to, so a refusal ends the questions (review P10-D09 point 2)
        done += apply_github(plan, path, [name])
        if plan.github_stopped:
            break
    declined = any(name in plan.github_apply and name not in chosen for name in ("ruleset", "ruleset-release"))
    if not plan.github_stopped:  # after a refusal the step is the admin's, said in "What's left" (P10-D02, P10-F03)
        # said no to or not asked: can be applied now (P8-R05); one held back waits for the one it needs, which is
        # already a step of its own, or set by the organisation with nothing left to do (review P10-F08)
        remaining = set(plan.github_apply) - set(chosen) - held
        if remaining:
            plan.github_incomplete = True
        for name in remaining:
            plan.github_left[name] = "now"
    if not chosen:
        return ["GitHub: nothing applied (run `swerepo init --only github` again to apply)"], declined
    return [f"GitHub: {line}" for line in done], declined


@app.command(context_settings=EXTRA_ARGS, epilog=SHORTHAND)
def init(
    ctx: typer.Context,
    only: Annotated[str | None, typer.Option("--only", help="Apply only these components, comma-separated.")] = None,
    projects: Annotated[
        str | None, typer.Option("--projects", help="Monorepo: project folders with CI jobs, comma-separated.")
    ] = None,
    shared: Annotated[str | None, typer.Option("--shared", help=SHARED_HELP)] = None,
    charts: Annotated[str | None, typer.Option("--charts", help=CHARTS_HELP)] = None,
    start_specs: Annotated[list[str] | None, typer.Option("--start", help=START_HELP)] = None,
    go_module: Annotated[str | None, typer.Option("--go-module", help=GO_MODULE_HELP)] = None,
    with_governance: Annotated[
        bool, typer.Option("--with-governance", help="Add the governance CI job even from an unreleased SWERepo.")
    ] = False,
    mode: Annotated[str | None, typer.Option("--mode", help="github: solo or team (spec §12).")] = None,
    code_owner: Annotated[
        str | None,
        typer.Option(
            "--code-owner", help=f"github: governance files' code owner, {' or '.join(github.OWNER_EXAMPLES)}."
        ),
    ] = None,
    copilot_review: Annotated[
        bool | None,
        typer.Option("--copilot-review/--no-copilot-review", help="github: request Copilot's review, and wait for it."),
    ] = None,
    copilot_review_on_push: Annotated[
        bool | None, typer.Option("--copilot-review-on-push/--no-copilot-review-on-push", help=ON_PUSH_HELP)
    ] = None,
    copilot_advisory: Annotated[
        bool | None, typer.Option("--copilot-advisory/--no-copilot-advisory", help=ADVISORY_HELP)
    ] = None,
    service_docs: Annotated[
        bool | None, typer.Option("--service-docs/--no-service-docs", help=SERVICE_DOCS_HELP)
    ] = None,
    typecheck: Annotated[str | None, typer.Option("--typecheck", help=TYPECHECK_HELP)] = None,
    typecheck_enforce: Annotated[bool, typer.Option("--typecheck-enforce", help=TYPECHECK_ENFORCE_HELP)] = False,
    changelog_fragments: Annotated[
        bool | None, typer.Option("--changelog-fragments/--no-changelog-fragments", help=FRAGMENTS_HELP)
    ] = None,
    observability: Annotated[
        bool | None, typer.Option("--observability/--no-observability", help=OBSERVABILITY_HELP)
    ] = None,
    helm: Annotated[str | None, typer.Option("--helm", help=HELM_HELP)] = None,
    protected_branches: Annotated[str | None, typer.Option("--protected-branches", help=PROTECTED_HELP)] = None,
    adopt: Annotated[
        list[str] | None,
        typer.Option("--adopt", help="seamspec: NAME=ID, a locked rule of yours covering a hygiene rule."),
    ] = None,
    editors: Annotated[str | None, typer.Option("--editors", help=EDITORS_HELP)] = None,
    apply_github: Annotated[bool, typer.Option("--apply-github", help=APPLY_GITHUB_HELP)] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan and stop.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Apply without asking (for scripts).")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository to set up.")] = Path("."),
) -> None:
    """Set the repository up to the standard: print the plan, then apply it. Never replaces your files.
    The components are `docs`, `agents`, `ci`, `security`, `github` and `seamspec`, and `deploy` when asked for."""
    _init(
        ctx.args,
        only=only,
        projects=projects,
        shared=shared,
        charts=charts,
        helm=helm,
        start_specs=start_specs,
        go_module=go_module,
        with_governance=with_governance,
        mode=mode,
        code_owner=code_owner,
        copilot_review=copilot_review,
        copilot_review_on_push=copilot_review_on_push,
        copilot_advisory=copilot_advisory,
        service_docs=service_docs,
        typecheck=typecheck,
        typecheck_enforce=typecheck_enforce,
        changelog_fragments=changelog_fragments,
        observability=observability,
        protected_branches=protected_branches,
        adopt=adopt,
        editors=editors,
        apply_github=apply_github,
        dry_run=dry_run,
        yes=yes,
        as_json=as_json,
        path=path,
    )


def _init(
    extra: list[str],
    *,
    only: Any,
    projects: Any,
    start_specs: Any,
    go_module: Any,
    with_governance: Any,
    mode: Any,
    code_owner: Any,
    copilot_review: Any,
    copilot_review_on_push: Any,
    copilot_advisory: Any,
    service_docs: Any,
    typecheck: Any,
    typecheck_enforce: Any,
    changelog_fragments: Any,
    protected_branches: Any,
    adopt: Any,
    editors: Any,
    apply_github: Any,
    dry_run: Any,
    yes: Any,
    as_json: Any,
    path: Any,
    branch: str = branches.SETUP_BRANCH,
    only_from: list[str] | None = None,
    after: list[str] | None = None,
    menu: bool = True,
    services_folder: str | None = None,
    command: str = "init",
    service: _Service | None = None,
    shared: str | None = None,
    observability: bool | None = None,
    charts: str | None = None,
    helm: str | None = None,
    chart: tuple[str, str | None] | None = None,
) -> None:
    """`init`, and `add service` with its own branch (`branch`, offered only from `only_from`), its own pull request
    and records (`service`); `after`: lines printed after the summary."""
    interactive = _interactive() and not as_json and not yes
    acting = (interactive or yes) and not dry_run  # files may be written in this run
    setup: _Setup | None = None
    try:
        components, skipped = _selection(only, extra)
        # each as `init._listed_projects` reads it: `core/` is `core` (review P12-F12)
        listed = [p.strip().strip("/") for p in projects.split(",") if p.strip()] if projects is not None else None
        packages = [p.strip().strip("/") for p in shared.split(",") if p.strip()] if shared is not None else None
        chosen = resolve_components(components, skipped)
        wanted = _parse_charts(charts, skipped)
        if helm not in (None, *ci.HELM_MAJORS):  # before anything starts
            raise UsageError(f"--helm: one of {', '.join(ci.HELM_MAJORS)}")
        asked_none = not start_specs and not listed and not packages
        no_helm = False  # the start menu's answer
        if menu and interactive and not dry_run and asked_none and _menu_applies(path, chosen):
            # change F, points 18 to 24: the answers become flags; Helm only where nobody chose components (Phase 13)
            asks_deploy = components is None and "deploy" not in skipped and wanted is None
            answers = _start_menu(path, asks_docs="docs" in chosen, asks_deploy=asks_deploy)
            if answers is not None:
                start_specs, service_docs, go_module, services_folder, menu_charts, equals = answers
                wanted = _parse_charts(menu_charts, skipped) if menu_charts else wanted
                no_helm = menu_charts == ""
                typer.echo(f"The start menu's answers as flags: {equals}")
                # said again at the end, as what it is: only the menu's answers (the first trial, finding 2)
                after = [*(after or []), f"The start menu's answers as flags (later questions are asked each time): "
                                         f"{equals}"]  # fmt: skip
        steps = _plan_starts(path, start_specs, go_module, resolve_components(components, skipped))
        to_start = [step for step in steps if not step.exists]
        new = {step.start.folder for step in to_start}
        listed, listed_after = _start_listed(path, listed, steps)
        if listed_after is not None:  # a shared package is listed too (ADR-20261223-8c26)
            listed_after = list(dict.fromkeys([*listed_after, *(packages or [])]))
        if to_start:  # before any branch or starter: what `init` would refuse once they exist (review P12-F02)
            _check_started(path, steps, listed_after, packages, service_docs, resolve_components(components, skipped))
            _check_charts(path, wanted or _service_chart(chart).get("charts"), steps, listed_after, packages)
        options: dict[str, Any] = {
            "only": components,
            "skip": skipped,
            "with_governance": with_governance,
            "projects": listed,
            "shared": [p for p in packages if p not in new] if packages is not None else None,  # those there already
            "mode": mode,
            "code_owner": code_owner,
            "copilot_review": copilot_review,
            "copilot_review_on_push": copilot_review_on_push,
            "copilot_advisory": copilot_advisory,
            "service_docs": None if to_start else service_docs,  # for the plan made once they exist (point 16)
            "services_folder": services_folder,
            "typecheck": typecheck,
            "typecheck_enforce": typecheck_enforce,
            "changelog_fragments": changelog_fragments,
            "observability": observability,
            "helm": helm,
            # those there already; the started ones' once they exist. Empty is an answer too: nothing else is deployed
            "charts": {p: kind for p, kind in wanted.items() if p not in new} if wanted is not None else None,
            "protected_branches": _parse_protected(protected_branches),
            "adopt": _parse_adopt(adopt),
            "terminal": interactive and not dry_run,
            "hosts": _parse_editors(editors, resolve_components(components, skipped)),
            "apply_github": apply_github or interactive,  # a terminal shows each change and asks first
            "default_branch": _default_branch(path),  # one resolver for every workflow and the setup branch (P8-S08)
        }
        plan = make_plan(path, **options)
        given = options["protected_branches"]
        protected = given if given is not None else _recorded_protected(path)
        integration = branches.integration_branch(options["default_branch"], protected)
        named = integration != options["default_branch"]
        setup = _Setup(path, interactive=interactive, as_json=as_json, default=integration, named=named,
                       branch=branch, only_from=only_from)  # fmt: skip
        if dry_run and _writes(plan):
            plan.actions.append(Action("repository", NOTE, None, setup.would(plan)))
        if acting and (to_start or _writes(plan)) and setup.step(plan):  # the setup branch first (change 6)
            plan = make_plan(path, **options)
        if interactive and not dry_run:
            asked: dict[str, object] = {}
            if "agents" in plan.components and not plan.hosts_recorded:
                asked["hosts"] = _ask_hosts(plan.hosts)
            if plan.lint_question:
                asked["lint"] = _ask_lint()
            if plan.contact_question:
                asked["contact"] = _ask_contact(path.resolve())
            services_after = [p for p in listed_after or [] if p not in _shared_after(path, packages)]
            if _docs_question(path, plan, to_start, services_after, service_docs):
                service_docs = typer.confirm("Give each service its own ADRs and spec?", default=False)
            elif plan.service_docs_question:  # review P10-D, change A: asked once, default no
                asked["service_docs"] = typer.confirm("Give each service its own ADRs and spec?", default=False)
            docs_on = asked.get("service_docs", service_docs)
            if observability is None and _observability_question(path, plan, docs_on):
                asked["observability"] = typer.confirm(OBSERVABILITY_ASK, default=True)
            if plan.deploy_ask:
                answered = _ask_deploy(plan.deploy_ask)
                named = {p: kind for p, kind in (options["charts"] or {}).items() if p not in plan.deploy_ask}
                asked.update({**answered, "charts": {**named, **answered["charts"]}})  # type: ignore[dict-item]
            if plan.github_question:
                refuse = lambda owner: code_owner_refusal(path, owner)  # noqa: E731
                ask, teams = _owner_default(path, plan.github_ask)
                if plan.copilot_ask_note:
                    ask = {**ask, "copilot_note": plan.copilot_ask_note}
                asked.update(_ask_github(ask, refuse, teams))  # asks only what no flag or record decided
                if asked.get("copilot_review") is True and copilot_advisory is None:
                    asked["copilot_advisory"] = plan.copilot_advisory_default  # a yes takes the kind GitHub showed
            declined = plan.seamspec_question and not _ask_seamspec()  # change 1
            if plan.seamspec_question:
                asked["seamspec_declined"] = declined
            if plan.seamspec_ask and not declined:
                asked["adopt"] = {**options["adopt"], **_ask_adopt(plan.seamspec_ask, plan.seamspec_locked)}
            if plan.privacy_offer and _offer_privacy(plan, path, components):  # change 2
                asked["allow_privacy"] = plan.privacy_offer
            if asked:
                options = {**options, **asked}
                plan = make_plan(path, **options)
            # an answer that adds a write after a plan with nothing to write takes the branch step now (P8-S09)
            if not setup.decided and _writes(plan) and setup.step(plan):
                plan = make_plan(path, **options)
        started: list[starting.Started] = []
        if to_start:  # change F: the starters under the one yes, then the plan against the projects they made
            options["service_docs"], options["shared"] = service_docs, packages
            if wanted is not None:  # a terminal's answers about those there already stay (review P13-F01)
                options["charts"] = {**options["charts"], **{p: k for p, k in wanted.items() if p in new}}
            options["helm"] = helm
            options |= _service_chart(chart)
            options["started"] = [step.start.folder for step in to_start if step.start.stack == "python"]
            plan, started = _start_projects(path, steps, options, listed_after, setup, interactive=interactive,
                                            yes=yes, dry_run=dry_run, as_json=as_json)  # fmt: skip
        if not as_json:
            typer.echo(plan.render_text())
            if plan.changes and command == "init":
                _say_offers([flag for flag in plan.offers if not (no_helm and flag == "--deploy")])
        if dry_run or not plan.changes:
            if as_json:
                typer.echo(json.dumps(plan.to_dict(applied=False), indent=2, ensure_ascii=False))
            else:
                _say_runner(plan, path)
            raise typer.Exit(0 if dry_run else _refused_exit(plan, apply_github))
        if not yes and not interactive:
            if as_json:
                typer.echo(json.dumps(plan.to_dict(applied=False), indent=2, ensure_ascii=False))
            typer.echo("swerepo init: nothing applied: run it in a terminal to answer, or with --yes", err=True)
            raise typer.Exit(2)
        if not yes and not started and not typer.confirm("Apply?", default=False):
            typer.echo("Nothing applied.")
            raise typer.Exit(0)
        # from the first write on, nothing is undone (SWERepo never deletes what it wrote); a check that stops before
        # it still goes back (Copilot on PR #26)
        apply(plan, path, writing=setup.started_writing)
        github_lines, declined_github = _apply_github(plan, path, yes) if plan.github_apply else ([], False)
        seamspec_lines = _seamspec_after(plan, path, interactive)
        seamspec_lines += apply_exclusion(plan, path)  # after SeamSpec's setup, only if still needed (P8-R03)
    except UsageError as error:
        raise _fail(error, 2, command) from error
    except (InitError, branches.BranchError) as error:
        raise _fail(error, 1, command) from error
    finally:
        if setup is not None:
            setup.leave()
    pull = _pull_request(plan, path, service, started=sum(len(done.files) for done in started))
    reminder = _reminder(plan, path, setup, interactive=interactive, declined=declined_github,
                         pr_command=pull["command"] if pull else None,
                         record=service.record() if service and "docs" in plan.components else None)  # fmt: skip
    if as_json:
        result = {
            **plan.to_dict(applied=True),
            "github": github_lines,
            "seamspec": seamspec_lines,
            "branch": setup.switched.to_dict() if setup.switched else None,
            "started": [
                {"folder": s.step.start.folder, "stack": s.step.start.stack, "files": s.files, "note": s.note}
                for s in started
            ],  # fmt: skip
            "pull_request": pull,
            "next": reminder.to_dict(),
        }
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
        raise typer.Exit(_refused_exit(plan, apply_github))
    created = sum(1 for a in plan.changes if a.verb == "create")
    blocks = sum(1 for a in plan.changes if a.verb == "add block")
    rewritten = sum(1 for a in plan.changes if a.verb == "rewrite")
    again = f", {rewritten} rewritten" if rewritten else ""
    if _nothing_applied(plan):
        typer.echo(f"Nothing applied: {plan.github_refused.text()}")
    else:
        typer.echo(f"Applied: {created} file(s) created, {blocks} block(s) added{again}.")
    for line in [*github_lines, *seamspec_lines]:
        typer.echo(one_line(line))
    for done in started:
        where = "the root" if done.step.start.folder == "." else done.step.start.folder
        typer.echo(f"Started {where} ({starting.NAMES[done.step.start.stack]}): {len(done.files)} file(s).")
        if done.note:
            typer.echo(f"  {one_line(done.note)}")
    if pull:  # the title and the description's start, never asked for (review P8-R, change 7)
        if not pull["body_file"]:
            prefilled = "(the description couldn't be written: the pull request opens without one)"
        elif pull["template"]:
            prefilled = "(description prefilled from a template)"
        else:  # no template in the repository: SWERepo's own section alone (SeamSpec's reviewer)
            prefilled = "(description prefilled)"
        typer.echo("Pull request")
        typer.echo(f"  Title: {pull['title']}")
        typer.echo(f"  {pull['summary']} {prefilled}")
    for line in reminder.render(colour=colour_ok(as_json=as_json)):
        typer.echo(one_line(line))
    for line in after or []:
        typer.echo(line)
    warning = noreply_warning(path.resolve())
    if warning:
        typer.echo(warning)
    if code := _refused_exit(plan, apply_github):
        raise typer.Exit(code)


_SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")  # a folder CI can name (P12-F02)


def _menu_applies(path: Path, components: list[str]) -> bool:
    """The start menu: before the repository is set up (no `.swerepo.toml`), with ci in the run, and no project in any
    language detection knows (review P12-D19.3)."""
    root = path.resolve()
    if "ci" not in components or (root / ".swerepo.toml").exists() or not root.is_dir():
        return False
    return not detect(root).projects


def _ask_language(path: Path, folder: str) -> str:
    """`Language [python/go/rust/typescript] (python):`, a missing tool shown and refused, never failing halfway (point
    22). `folder` is where it starts: inside a pnpm workspace TypeScript needs pnpm, not npm."""
    root = path.resolve()
    tools = {stack: starting.tool_for(root, folder, stack) for stack in starting.STACKS}
    shown = "/".join(s if starting.starter_tool(tool) else f"{s} (not installed)" for s, tool in tools.items())
    while True:
        answer = typer.prompt(f"Language [{shown}]", default="python").strip().lower()
        if answer not in starting.STACKS:
            typer.echo(f"one of {', '.join(starting.STACKS)}")
        elif starting.starter_tool(tool := tools[answer]) is None:
            typer.echo(f"{starting.TOOLS[tool]} isn't installed: {starting.INSTALL[tool]}; choose another")
        else:
            return answer


def _ask_services_folder() -> str:
    while True:
        answer = typer.prompt("Folder for services", default="services").strip().rstrip("/") or "services"
        try:
            return answer if answer == "." else starting.parse([f"{answer}=python"])[0].folder
        except starting.StartError:
            typer.echo("a folder inside the repository, such as services, or . for the top level")


def _ask_service(path: Path, folder: str, number: int, taken: list[str]) -> tuple[str, str] | None:
    """One service's name and language, asked again at once for a bad name, a repeated one or a taken folder."""
    while True:
        name = typer.prompt(f"Service {number} name (blank when done)", default="", show_default=False).strip()
        if not name:
            return None
        target = name if folder == "." else f"{folder}/{name}"
        if not _SERVICE_NAME.match(name):
            typer.echo("one folder name: letters, digits, - and _")
            continue
        if target in taken:
            typer.echo(f"{name} is named already")
            continue
        stack = _ask_language(path, target)
        try:
            (step,) = starting.plan_starts(path, [starting.Start(target, stack)])
        except starting.StartError as error:
            typer.echo(str(error))
            continue
        if step.exists:
            typer.echo(f"{target} holds a project already: name another service")
            continue
        return target, stack


def _parse_charts(text: str | None, skipped: list[str]) -> dict[str, str] | None:
    """`--charts` as {project: kind}, or None when it isn't given (ADR-20261223-8c26, change D.2)."""
    if text is None:
        return None
    if "deploy" in skipped:
        raise UsageError("--charts names what is deployed: it needs the deploy component, which --no-deploy skips")
    try:
        return deploy.parse(text)
    except ValueError as error:
        raise UsageError(str(error)) from error


def _service_chart(chart: tuple[str, str | None] | None) -> dict[str, Any]:
    """`add service`'s answer for its new service, as `make_plan` takes it: only that service's (change E.1)."""
    if chart is None:
        return {}
    project, kind = chart
    return {"deploy_alone": True, "charts": {project: kind} if kind in ("service", "cron") else None,
            "not_deployed": [project] if kind == "none" else None}  # fmt: skip


def _check_charts(
    path: Path, wanted: dict[str, str] | None, steps: list, listed_after: list[str] | None, packages: list[str] | None
) -> None:
    """`--charts` beside `--start`, checked before any branch or starter as `init` will check it after them."""
    if not wanted:
        return
    root = path.resolve()
    shared = _shared_after(path, packages)
    listed = _listed_then(root, listed_after)
    for project in wanted:
        if project in shared:
            raise UsageError(f"--charts: {project} is a shared package, which its services deploy with them")
        if project == "." and not _root_has_jobs(root, steps, listed, detect(root).files):
            raise UsageError("--charts: the root has no project of its own")
        if project != "." and project not in listed:
            raise UsageError(f"--charts: {project} isn't a listed project: name it in --projects or --start too")
    new = {step.start.folder: (step.name, step.module) for step in steps if not step.exists}
    check_chart_places(root, new, wanted, listed, shared)


def _ask_deploy(ask: dict[str, tuple[str, deploy.Found]]) -> dict[str, object]:
    """What each project not decided yet is: a service, a scheduled job or not deployed, and which chart is its own
    when that isn't clear. As `make_plan`'s arguments (ADR-20261223-8c26, change D.2)."""
    _say_kinds("How does each project run? SWERepo adds a Helm chart for each one you deploy, or uses the one it has.")
    charts: dict[str, str] = {}
    paths: dict[str, str] = {}
    none: list[str] = []
    for project, (default, found) in ask.items():
        kind = _ask_one(f"  {deploy.named(project)}", ("service", "cron", "none"), default)
        if kind == "none":
            none.append(project)
            continue
        charts[project] = kind
        if found.unclear:
            new = deploy.starter_folder(project)
            could = (*(found.matches or found.others), new)
            default = found.matches[0] if found.matches else new  # Enter never takes a chart nobody claimed
            paths[project] = _ask_one(f"    its chart ({new} makes a new one)", could, default)
    return {"charts": charts, "chart_paths": paths, "not_deployed": none}


def _say_kinds(question: str, none: bool = True) -> None:
    """The question about how a project runs, with what each answer does (the owner's walkthrough of 0.6)."""
    kinds = {"service": "runs all the time: an API, a web server, a queue worker",
             "cron": "runs on a schedule, then stops: a nightly job",
             "none": "not deployed with Helm: no chart"}  # fmt: skip
    typer.echo("\n".join([question, *(f"  {k:<8} {what}" for k, what in kinds.items() if none or k != "none")]))


def _ask_one(label: str, choices: tuple[str, ...], default: str) -> str:
    """`<label>: a, b or c (Enter = a):`, asked until the answer is one of them."""
    *first, last = dict.fromkeys(choices)
    shown = f"{', '.join(first)} or {last}" if first else last
    while True:
        answer = typer.prompt(f"{label}: {shown} (Enter = {default})", default=default, show_default=False).strip()
        if answer in choices:
            return answer
        typer.echo(f"one of {', '.join([*first, last])}")


def _start_menu(
    path: Path, asks_docs: bool = True, asks_deploy: bool = False
) -> tuple[list[str], bool | None, str | None, str | None, str | None, str] | None:
    """Point 19: what to start, as `--start` values, the service-docs answer, the Go module (asked once without
    `origin`), the services folder, `--charts`' value (ADR-20261223-8c26; "" for a no), and the command they equal
    (point 24).
    None for "nothing yet"."""
    root = path.resolve()
    typer.echo("No project here yet. What are you starting?\n  1) one project\n  2) a monorepo with services\n"
               "  3) nothing yet (docs only)")  # fmt: skip
    default = "3" if branches.has_commits(root) else "1"  # Enter changes nothing in a repository with commits
    choice = ""
    while choice not in ("1", "2", "3"):
        choice = typer.prompt("Choose", default=default).strip()
        if choice not in ("1", "2", "3"):
            typer.echo("1, 2 or 3")
    if choice == "3":
        return None
    docs: bool | None = None
    folder: str | None = None
    charts: str | None = None
    if choice == "1":
        specs = [_ask_language(root, ".")]
    else:
        folder = _ask_services_folder()
        services: list[tuple[str, str]] = []
        while (service := _ask_service(root, folder, len(services) + 1, [t for t, _ in services])) is not None:
            services.append(service)
        specs = [f"{target}={stack}" for target, stack in services]
        if services and asks_docs:  # only with the docs component, whose files it changes (review P12-F08)
            docs = typer.confirm("Give each service its own ADRs and spec?", default=True)
        if services and asks_deploy:
            kinds: dict[str, str] = {}
            if typer.confirm("Deploy them with Helm?", default=False):
                _say_kinds("How does each one run? SWERepo adds a Helm chart for it.", none=False)
                kinds = {t: _ask_one(f"  {t}", ("service", "cron"), deploy.kind_by_name(t)) for t, _ in services}
            charts = ",".join(target if kind == "service" else f"{target}={kind}" for target, kind in kinds.items())
    go_module = None
    if any(spec.rpartition("=")[2] == "go" for spec in specs) and github.repository(root) is None:
        label = "Go module path" if choice == "1" else "Go module prefix (each service's is <prefix>/<folder>)"
        typer.echo(GO_MODULE_ASK)  # the second trial, finding 8: what to type, and what the default means
        while go_module is None:
            answer = typer.prompt(label, default=starting.default_module_prefix(root)).strip().rstrip("/")
            go_module = answer if starting.valid_module(answer) else None
            if go_module is None:
                typer.echo("letters, digits, . - _ ~ in parts joined by /, such as example.com/shop")
    equals = " ".join(["swerepo init", *(f"--start {spec}" for spec in specs),
                       *([f"--go-module {go_module}"] if go_module else []),
                       *(["--service-docs"] if docs else []), *([f"--charts {charts}"] if charts else [])])  # fmt: skip
    return specs, docs, go_module, folder, charts, equals


def _plan_starts(path: Path, specs: list[str] | None, go_module: str | None, components: list[str]) -> list:
    """`--start` and `--go-module`, checked against the repository (change F); reads only."""
    try:
        starts = starting.parse(list(specs or []))
        if go_module is not None and not any(s.stack == "go" for s in starts):
            raise starting.StartError("--go-module names the module path of a Go project --start starts")
        if starts and "ci" not in components:
            raise starting.StartError("--start makes projects for CI to test: it needs the ci component")
        return starting.plan_starts(path, starts, go_module)
    except starting.StartError as error:
        raise UsageError(str(error)) from error


def _check_started(
    path: Path, steps: list, listed_after: list[str] | None, packages: list[str] | None, service_docs: bool | None,
    components: list[str],
) -> None:  # fmt: skip
    """The listed projects once the starters have run, checked as `init` will check them, before any branch or
    starter: `--service-docs` (review P12-F08), job names (P12-F09), and a Cargo workspace a start joins that would
    have all its members listed beside itself (review P12-D24, P12-F02)."""
    root = path.resolve()
    if service_docs is not None and "docs" not in components:  # as make_plan says it, once they exist
        flag = "--service-docs" if service_docs else "--no-service-docs"
        raise UsageError(f"{flag} changes each listed project's ADRs and spec: it needs the docs component")
    listed_after = _listed_then(root, listed_after)
    shared = _shared_after(path, packages)
    if service_docs and all(p in shared for p in listed_after):  # a shared package has none of its own (P13-F01)
        raise UsageError("--service-docs gives listed projects their own ADRs and spec: list them with --projects")
    files = detect(root).files
    try:
        starting.check_jobs(listed_after, root_has_jobs=_root_has_jobs(root, steps, listed_after, files))
    except starting.StartError as error:
        raise UsageError(f"--start: {error}") from error
    for step in steps:
        join = step.join
        if join is None or join.folder not in listed_after:
            continue
        if join.kind in ("npm", "pnpm"):
            alone = node.none_left(root, join.folder, listed_after, files, _not_covered(root))
        else:
            alone = join.kind == "cargo" and not ci.cargo_has_own_work(root, join.folder, listed_after, files)
        if alone:
            kind = "Cargo" if join.kind == "cargo" else join.kind
            raise UsageError(f"--start {step.start.spec}: {join.folder} is a {kind} workspace whose members would all "
                             f"be listed, so they cover it: leave {join.folder} out of --projects")  # fmt: skip


def _listed_then(root: Path, listed_after: list[str] | None) -> list[str]:
    """The projects listed once the starters have run: with no --projects and no started folder, those recorded."""
    if listed_after is not None:
        return listed_after
    try:
        state = State.load(root)
    except StateError:
        state = None
    return [p for p in (state.projects_listed if state else []) if (root / p).is_dir()]


def _root_has_jobs(root: Path, steps: list, listed: list[str], files) -> bool:
    """Whether the root will have jobs of its own once the starters run, as `init` gives them: a start there, a
    Python project CI installs, a go.mod, a Cargo.toml with work of its own, or a Node project (its macOS job is then
    `test-macos`, and a listed project's has none; review P12-F09)."""
    if any(step.start.folder == "." for step in steps) or (root / "go.mod").is_file():
        return True
    if ci.install_command(root)[0] is not None and ci.python_versions(detect(root))[0]:
        return True
    if (root / "Cargo.toml").is_file() and ci.cargo_has_own_work(root, ".", listed, files):
        return True
    return node.root_project(root, files, listed, _not_covered(root))


def _not_covered(root: Path) -> list[str]:
    try:
        state = State.load(root)
    except StateError:
        return []
    return state.projects_not_covered if state else []


def _start_listed(path: Path, listed: list[str] | None, steps: list) -> tuple[list[str] | None, list[str] | None]:
    """The projects to list before the starters run (those there already), and after (each started folder too):
    merged with `--projects` when given, else with what's recorded (point 13)."""
    folders = [step.start.folder for step in steps if step.start.folder != "."]
    if not folders:
        return listed, listed
    try:
        state = State.load(path.resolve())
    except StateError:
        state = None
    base = list(listed) if listed is not None else list(state.projects_listed if state else [])
    there = [step.start.folder for step in steps if step.exists and step.start.folder != "."]
    before = list(dict.fromkeys([*base, *there]))
    after = list(dict.fromkeys([*before, *folders]))
    return (before if listed is not None or there else None), after


def _shared_after(path: Path, packages: list[str] | None) -> list[str]:
    """The shared packages after this run: `--shared`'s, an empty one included, else those recorded."""
    if packages is not None:
        return packages
    try:
        state = State.load(path.resolve())
    except StateError:
        return []
    return state.projects_shared if state else []


OFFERS = {"--observability": "a telemetry guide for agents, with a runbook for debugging by trace",
          "--deploy": "Helm: CI checks each chart, with a starter chart where there is none"}  # fmt: skip
OBSERVABILITY_ASK = "Add an OpenTelemetry guide for the services, with a runbook for debugging by trace?"


def _say_offers(flags: list[str]) -> None:
    """What this repository could also have, which `init` didn't ask about (ADR-20261226-c3bb)."""
    if flags:
        typer.echo("\n".join(["Also available, once this is applied:",
                              *(f"  swerepo init {flag:<16} {OFFERS[flag]}" for flag in flags)]))  # fmt: skip


def _observability_question(path: Path, plan, service_docs: object) -> bool:
    """Whether to offer observability: once, with service docs on or being turned on (ADR-20261223-8c26, change C)."""
    try:
        state = State.load(path.resolve())
    except StateError:
        return False
    if "docs" not in plan.components or (state is not None and state.observability is not None):
        return False
    return bool(service_docs if service_docs is not None else state is not None and state.service_docs)


def _docs_question(path: Path, plan, to_start: list, listed_after: list[str] | None, given: bool | None) -> bool:
    """Starting services: "Give each service its own ADRs and spec?" once two or more are listed and nothing is
    recorded (point 16)."""
    if not to_start or given is not None or "docs" not in plan.components or len(listed_after or []) < 2:
        return False
    try:
        state = State.load(path.resolve())
    except StateError:
        return False
    return state is None or state.service_docs_recorded is None


def _start_projects(
    path: Path, steps: list, options: dict[str, Any], listed_after: list[str] | None, setup: _Setup, *,
    interactive: bool, yes: bool, dry_run: bool, as_json: bool,
) -> tuple[Any, list[starting.Started]]:  # fmt: skip
    """Change F, points 15 and 23: the starters after the one yes (git init first when needed), then SWERepo's plan made
    against the projects they made. A starter that fails stops there; what the earlier ones made is kept and named."""
    new_git = not (path / ".git").exists()
    lines = [*(["git init (not a git repository yet)"] if new_git else []), *(step.line for step in steps)]
    then = "then SWERepo's plan for them, made once they exist"
    if dry_run:
        if as_json:
            typer.echo(json.dumps({"start": lines, "then": then, "applied": False}, indent=2, ensure_ascii=False))
        else:
            typer.echo("\n".join(["Start", *(f"  {line}" for line in lines), f"  ({then})"]))
        raise typer.Exit(0)
    if not yes and not interactive:
        typer.echo("swerepo init: nothing started: run it in a terminal to answer, or with --yes", err=True)
        raise typer.Exit(2)
    for step in steps:
        if step.tool_missing and not step.exists:  # refused before anything runs, never halfway (point 22)
            raise InitError(f"{starting.TOOLS[step.tool]} isn't installed, so {step.start.flag} can't run: install it "
                            f"({starting.INSTALL[step.tool]}), then run the same command again")  # fmt: skip
    if not as_json:
        typer.echo("\n".join(["Start", *(f"  {line}" for line in lines), f"  ({then})"]))
    if not yes and not typer.confirm("Apply?", default=False):
        typer.echo("Nothing applied.")
        raise typer.Exit(0)
    setup.started_writing()  # from here on nothing goes back (review P12-D19.1)
    if new_git:
        git_init(path.resolve(), options["default_branch"])  # the one the plan's files will name
    started: list[starting.Started] = []
    for step in steps:
        try:
            started.append(starting.run(path, step))
        except starting.StartError as error:
            kept = [s.step.start.folder for s in started if s.files]
            made = f"; kept what was started: {', '.join(kept)}" if kept else ""
            raise InitError(f"{error}{made}; run the same command again") from error
    if listed_after is not None:
        options["projects"] = listed_after
    return make_plan(path, **options), started


def _refused_exit(plan, asked: bool) -> int:
    """1 when GitHub refused what the person asked to apply (review P10-D02 point 2): a write refused in this run (asked
    with --apply-github or a terminal's yes), or a refusal on reading with --apply-github. Never for an organisation's
    enforced setting, for --yes alone, or while a ruleset waits."""
    refused = plan.github_refused
    if refused is None or not refused.failure:
        return 0
    return 1 if plan.github_write_refused or asked else 0


def _nothing_applied(plan) -> bool:
    """Neither a file nor a GitHub setting was applied, and GitHub refused: "Nothing applied: <cause>" (P10-D09)."""
    return (plan.github_refused is not None and plan.github_refused.failure and not _writes(plan)
            and not plan.github_done)  # fmt: skip


def _say_runner(plan, path: Path) -> None:
    """The steps that give SeamSpec its pytest runner, after a run that changes nothing: it cuts no branch and asks
    nothing, and the reminder that has them otherwise isn't shown (review P14-T01)."""
    if plan.seamspec_no_runner:
        root = path.resolve()
        typer.echo(f"{runner_note(root)}:")
        for line in "\n".join(runner_steps(root, table=True)).splitlines():
            typer.echo(f"  {line}")


def _writes(plan) -> bool:
    """The plan writes in the repository: any change but applying on GitHub (review P8-S03 point 5)."""
    return any(a.verb != APPLY for a in plan.changes)


def _default_branch(path: Path) -> str:
    """The default branch, from the one resolver (review P8-S08): with no commit yet the branch checked out; else
    recorded first, else GitHub's when `gh` can read it (asked only then), else the clone's."""
    try:
        state = State.load(path.resolve())
    except StateError:
        state = None
    recorded = state.values.get("default_branch") if state else None
    if branches.plain(recorded) and not branches.never_committed(path.resolve()):  # none yet: the branch it's on
        return str(recorded)
    hub = github.GitHub.connect(path.resolve())
    name = None
    if hub is not None:
        try:
            name = hub.repo().get("default_branch")
        except github.GitHubError:
            name = None
    return branches.default_branch(path.resolve(), recorded, name).name


class _Setup:
    """The setup branch for one `init` run (review P8-S, change 6): decided once, before anything is written; left,
    and removed while still empty, when the run ends before writing (review P8-S03 point 2)."""

    def __init__(
        self, path: Path, *, interactive: bool, as_json: bool, default: str, named: bool = False,
        branch: str = branches.SETUP_BRANCH, only_from: list[str] | None = None,
    ) -> None:  # fmt: skip
        self.root = path.resolve()
        self.branch, self.only_from = branch, only_from  # `add service`'s own branch (review P12-D19.2)
        self.named = named  # `default` is a protected branch the person named, not the default branch (Phase 9)
        self.interactive = interactive
        self.as_json = as_json
        self.default = default
        self.decided = False
        self.writing = False
        self.switched: branches.Switched | None = None

    def would(self, plan) -> str:
        """What a dry run says about the branch it would write on."""
        decision = branches.decide(self.root, self.branch, only_from=self.only_from)
        if decision.kind == "stop":
            return f"init would stop: {decision.message}"
        if decision.kind == "offer":
            integration = branches.integration_branch(self.default)  # as `step` cuts it (review P8-S13)
            where = f"origin/{integration}" if branches.has_remote(self.root) else integration
            return f"would write on {self.branch}, from {where}"
        return "writes on the branch checked out"

    def step(self, plan) -> bool:
        """The branch rules, once: True when it switched (the plan is then made again on the new tree)."""
        self.decided = True
        decision = branches.decide(self.root, self.branch, only_from=self.only_from)
        if decision.kind == "stop":
            raise branches.BranchError(decision.message)
        if decision.kind != "offer":
            return False
        integration = branches.integration_branch(self.default)
        where = f"origin/{integration}" if branches.has_remote(self.root) else integration
        question = f"Create {self.branch} from {where} and switch to it?"
        here = branches.current_branch(self.root)
        if here and here not in (integration, self.default, self.branch):  # the second trial, finding 10
            typer.echo(f"You're on {here}: {self.branch} is cut from {where}, never from {here}, so what is committed "
                       f"only on {here} won't be in it.", err=self.as_json)  # fmt: skip
        if self.interactive and not typer.confirm(question, default=True):
            return False
        cut_from = branches.base(self.root, integration, named=self.named)
        self.switched = branches.switch(self.root, cut_from, self.branch)
        fetched = " (fetched)" if cut_from.fetched else ""
        typer.echo(f"On {self.branch}, from {cut_from.ref}{fetched}.", err=self.as_json)
        if cut_from.note:
            typer.echo(cut_from.note, err=self.as_json)
        return True

    def started_writing(self) -> None:
        self.writing = True

    def leave(self) -> None:
        """Back where the person was, before anything is written: a no at "Apply?", nothing to do, Ctrl-C, an error."""
        if self.switched is None or self.writing:
            return
        line = branches.switch_back(self.root, self.switched)
        self.switched = None
        typer.echo(line, err=self.as_json)


def _ask_seamspec() -> bool:
    """Change 1: SeamSpec in or out, asked once; a no is recorded (`[seamspec] declined`, review P8-S02)."""
    note = "" if ssc.command() else f" (not installed: uv tool install seamspec=={ci.seamspec_pin(None)} first)"
    question = ("Set SeamSpec up too? It locks rules you approve with tests that CI runs (seamspec init asks its "
                f"own questions){note}")  # fmt: skip
    return typer.confirm(question, default=True)


def _offer_privacy(plan, path: Path, only: list[str] | None) -> bool:
    """Change 2: skip the test files holding every privacy finding? Files and counts by kind only, never what was found
    (spec §6.4). Asked when security is set up in this run, named, or other changes are there anyway, so a second run
    with nothing to do still says "Nothing to do." (review P8-S09)."""
    try:
        state = State.load(path.resolve())
    except StateError:
        state = None
    first = state is None or "security" not in state.components
    if not (first or (only is not None and "security" in only) or plan.changes):
        return False
    typer.echo(f"The privacy scan found {plan.privacy_kinds}, all in test files:")
    for path in plan.privacy_offer:
        typer.echo(f"  {one_line(path)}")
    typer.echo("If they're fake (test data), SWERepo can skip these files from now on, by listing them under")
    typer.echo("[privacy] allow_paths in .swerepo.toml. A real key in them would then go unnoticed: if one is real,")
    typer.echo("say no and revoke it.")
    return typer.confirm("Skip these files in the privacy scan?", default=False)


def _elsewhere(path: Path) -> str | None:
    """`--path` as given, when it isn't where the command was run: the ready command goes there first (PR #27)."""
    try:
        return str(path) if path.resolve() != Path.cwd().resolve() else None
    except OSError:
        return str(path)


def _update_command(plan, path: Path) -> str | None:
    """`update`'s ready pull-request command (review P8-T, change 3; P8-T04): as `init`'s, gated the same way (files
    written, commits, a GitHub remote), with the title and a fixed description on the command line."""
    root = path.resolve()
    if plan.command != "update" or not _writes(plan) or not branches.has_commits(root) or not plan.default_branch:
        return None
    slug = plan.github_remote or github.repository(root)
    if slug is None:
        return None
    branch = branches.current_branch(root)
    on_branch = branch if branch and branch not in (plan.protected or [plan.default_branch]) else None
    base = plan.integration_branch or plan.default_branch  # pull requests merge into it (Phase 9)
    return pullrequest.command(slug=slug, default_branch=base, branch=on_branch, body_file=None,
                               folder=_elsewhere(path), title=pullrequest.UPDATE_TITLE,
                               body=pullrequest.update_body(standard.STANDARD))  # fmt: skip


@dataclass(frozen=True)
class _Service:
    """What `add service` changes, for its pull request and its records (found trying Go on 2026-12-08)."""

    title: str  # the pull request's, the ADR's and the progress entry's: "Add the billing service"
    lead: str  # the description's first sentence

    def record(self) -> list[str]:
        return [f'swerepo adr new "{self.title}"', f'swerepo progress new "{self.title}"']


def _pull_request(plan, path: Path, service: _Service | None = None, started: int = 0) -> dict[str, Any] | None:
    """Change 7 (review P8-R, option C; P8-R11): after `init` wrote files in a repository with commits and a GitHub
    remote, the pull request's description is written into git's own folder and one ready command opens it, so `gh`
    asks nothing. SWERepo never commits, pushes or opens it itself (ADR-20261201-8142)."""
    root = path.resolve()
    if plan.command != "init" or not _writes(plan) or not branches.has_commits(root):
        return None
    slug = plan.github_remote or github.repository(root)
    if slug is None or not plan.default_branch:
        return None
    branch = branches.current_branch(root)
    on_branch = branch if branch and branch not in (plan.protected or [plan.default_branch]) else None
    labels = reminders.GITHUB_NAMES
    try:
        state = State.load(root)
    except StateError:
        state = None
    recorded = state.files() if state else {}
    # the components this run set up: recorded now, and SeamSpec only once its own setup ran (review P8-R16)
    applied = [c for c in plan.components if state is not None and c in state.components]
    if "seamspec" in applied and not (root / ".seamspec/config.toml").is_file():
        applied.remove("seamspec")
    summary = pullrequest.Summary(
        branch=on_branch,
        components=applied,
        created=sum(1 for a in plan.changes if a.verb == "create"),
        blocks=sum(1 for a in plan.changes if a.verb == "add block"),
        editors=[HOST_NAMES.get(h, h) for h in plan.hosts] if "agents" in applied else [],
        seamspec="seamspec" in applied,
        # what GitHub accepted, not what was planned: a refusal or a skip is still to do (Copilot on PR #27)
        github_applied=[labels[n] for n in labels if n in plan.github_done],
        github_left=[
            labels[n] for n in labels if n not in plan.github_done and (n in plan.github_left or n in plan.github_apply)
        ],  # fmt: skip
        lead=service.lead if service else None,
        started=started if service else 0,
        rewritten=sum(1 for a in plan.changes if a.verb in ("rewrite", "merge")) if service else 0,  # P12-T05
        decisions=(  # written before the ADR is: a step, never a command posing as the record (the first trial, 4)
            f"Its ADR, still to write before merging: `{service.record()[0]}`, then name it here."
            if service and "docs" in plan.components  # review P12-F06
            else "None recorded here."
            if service
            else "None beyond adopting the SWERepo standard."
        ),
    )
    template = pullrequest.template_path(root)
    written = pullrequest.write_body(root, pullrequest.body(root, summary, template, template in recorded))
    body_file = pullrequest.body_path(root) if written else None
    title = service.title if service else pullrequest.TITLE
    ready = pullrequest.command(slug=slug, default_branch=plan.integration_branch or plan.default_branch,
                                branch=on_branch, body_file=body_file, folder=_elsewhere(path),
                                title=title)  # fmt: skip
    return {"title": title, "summary": summary.sentences(), "body_file": body_file, "command": ready,
            "template": template}  # fmt: skip


def _reminder(
    plan,
    path: Path,
    setup: _Setup | None,
    *,
    interactive: bool,
    declined: bool,
    pr_command: str | None = None,
    record: list[str] | None = None,
) -> reminders.Reminder:
    """What's left, before and after merging (review P8-S, change 3)."""
    root = path.resolve()
    github_waits = "github" in plan.components and (
        plan.github_held or declined or plan.github_incomplete or bool(plan.github_wait or plan.github_wait_release)
        # security updates waiting on alerts an admin turns on are a step by hand already, not GitHub's step (P8-R15)
        or any(a.verb == WAITING and a.component == "github" and "waits for Dependabot alerts" not in a.note
               for a in plan.actions)
    )  # fmt: skip
    # a run without the github component (`--only seamspec`) hasn't looked, but before the first push GitHub's settings
    # can't all be applied: this list is the latest, so it keeps the step (the third trial, finding f)
    github_waits = github_waits or ("github" not in plan.components and _github_unpushed(root))
    reminder = reminders.build(
        command=plan.command,
        default_branch=plan.default_branch,  # the one resolver's, checked (review P8-S13)
        protected=plan.protected,
        integration=plan.integration_branch,
        wrote_files=_writes(plan),
        branch=branches.current_branch(root),
        has_commits=branches.has_commits(root),
        github_remote=plan.github_remote is not None or github.repository(root) is not None,
        has_origin=branches.has_remote(root),
        gh_ready=plan.github_slug is not None or "github" not in plan.components,
        github_waits=github_waits,
        github_left=plan.github_left,
        pr_command=pr_command,
        interactive=interactive,
        before_merge=plan.before_merge,
        by_hand=plan.by_hand,
        asides=_copilot_note(plan, path, declined),
        slug=plan.github_slug or plan.github_remote or github.repository(root),
        folder=_elsewhere(path),
        release=plan.release_branches,
        ask_copilot_release=_copilot_wait(path) and not plan.copilot_on_release,
        # rules SeamSpec still holds as proposed, in a run that set SeamSpec up or proposed them: approved, and the
        # earned spec refreshed, before the commit, so CI's spec check passes (review P8-T, change 2; P8-T03)
        approve=seamspec_steps(root)
        if "seamspec" in plan.components and (root / ssc.CONFIG).is_file() and ssc.Ledger.read(root).waiting()
        else None,
        runner=runner_steps(root, table=True)  # SeamSpec has no pytest runner: no rule yet (trial of 2026-12-09)
        if (plan.seamspec_propose or plan.seamspec_no_runner) and ssc.runner_left_out(root)
        else None,
        runner_after=runner_waits(root) is not None,  # on a branch of the person's own: once it merges (PR #52)
        verify=plan.verify if {"ci", "agents"} & set(plan.components) else None,  # trials after PR #41, finding 10
        dependency_review=(root / standard.CI_WORKFLOW).is_file()  # finding 8; without ci in the run too (finding f)
        and ("ci" in plan.components or "github" not in plan.components),
        record=record,
        spec_list=plan.spec_list,
    )
    return reminder


def _github_unpushed(root: Path) -> bool:
    """The github component is recorded and the repository isn't on GitHub yet: no remote at all, or a GitHub one with
    nothing committed to push. Its rulesets wait then, whatever this run did. Another host's remote never counts."""
    try:
        state = State.load(root)
    except StateError:
        return False
    if state is None or "github" not in state.components:
        return False
    if github.repository(root) is not None:
        return not branches.has_commits(root)
    return not branches.has_remote(root)


def _update_plan(
    path: Path,
    components: list[str] | None,
    skipped: list[str],
    command: str,
    editors: str | None = None,
    **options: Any,
):
    """The update plan for the components SWERepo set up here (all of them, or those asked for)."""
    _, state = _repository(path, command)
    if state is None:
        raise UsageError("SWERepo hasn't set this repository up yet: run swerepo init")
    chosen = components if components is not None else list(state.components)
    resolve_components(components, skipped)  # a name no component has is wrong usage first (SeamSpec's reviewer)
    missing = [c for c in chosen if c not in state.components]
    if missing:
        raise UsageError(f"not set up here: {', '.join(missing)} (swerepo init --only {','.join(missing)})")
    hosts = _parse_editors(editors, [c for c in resolve_components(chosen, skipped) if c in state.components])
    return make_plan(path, only=chosen, skip=skipped, update=True, hosts=hosts, **options)


@app.command(context_settings=EXTRA_ARGS, epilog=SHORTHAND)
def update(
    ctx: typer.Context,
    only: Annotated[str | None, typer.Option("--only", help="Update only these components, comma-separated.")] = None,
    enforce_pr_rules: Annotated[
        bool, typer.Option("--enforce-pr-rules", help="Make the pull-request rules fail, not warn (spec §10).")
    ] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan and stop.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Apply without asking (for scripts).")] = False,
    merge: Annotated[
        bool, typer.Option("--merge", help="With --yes: also merge the update into files you edited.")
    ] = False,
    editors: Annotated[str | None, typer.Option("--editors", help=EDITORS_HELP)] = None,
    apply_github: Annotated[bool, typer.Option("--apply-github", help=APPLY_GITHUB_HELP)] = False,
    protected_branches: Annotated[str | None, typer.Option("--protected-branches", help=PROTECTED_HELP)] = None,
    copilot_review_on_push: Annotated[
        bool | None, typer.Option("--copilot-review-on-push/--no-copilot-review-on-push", help=ON_PUSH_HELP)
    ] = None,
    copilot_advisory: Annotated[
        bool | None, typer.Option("--copilot-advisory/--no-copilot-advisory", help=ADVISORY_HELP)
    ] = None,
    service_docs: Annotated[
        bool | None, typer.Option("--service-docs/--no-service-docs", help=SERVICE_DOCS_HELP)
    ] = None,
    typecheck: Annotated[str | None, typer.Option("--typecheck", help=TYPECHECK_HELP)] = None,
    typecheck_enforce: Annotated[bool, typer.Option("--typecheck-enforce", help=TYPECHECK_ENFORCE_HELP)] = False,
    changelog_fragments: Annotated[
        bool | None, typer.Option("--changelog-fragments/--no-changelog-fragments", help=FRAGMENTS_HELP)
    ] = None,
    observability: Annotated[
        bool | None, typer.Option("--observability/--no-observability", help=OBSERVABILITY_HELP)
    ] = None,
    helm: Annotated[str | None, typer.Option("--helm", help=HELM_HELP)] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository to update.")] = Path("."),
) -> None:
    """Bring what SWERepo manages up to the current templates: replace what nobody changed, merge the update into
    your edits (shown first), and report conflicts. Never touches your own files, never deletes one."""
    interactive = _interactive() and not as_json and not yes
    try:
        components, skipped = _selection(only, ctx.args)
        plan = _update_plan(path, components, skipped, "update", merge=merge or interactive,
                            enforce_pr_rules=enforce_pr_rules, terminal=interactive and not dry_run,
                            editors=editors, apply_github=apply_github or interactive,
                            default_branch=_default_branch(path),  # one resolver, as init (review P8-T04)
                            protected_branches=_parse_protected(protected_branches),
                            copilot_review_on_push=copilot_review_on_push,  # P9-D06 point 6
                            copilot_advisory=copilot_advisory,  # review P10-D, change E
                            service_docs=service_docs,  # change A
                            typecheck=typecheck, typecheck_enforce=typecheck_enforce,  # ADR-20261207-7a95
                            changelog_fragments=changelog_fragments,
                            observability=observability, helm=helm)  # fmt: skip
    except UsageError as error:
        raise _fail(error, 2, "update") from error
    except InitError as error:
        raise _fail(error, 1, "update") from error
    if not as_json:
        typer.echo(plan.render_text())
        for action in plan.actions:
            if action.verb == MERGE and action.diff:  # a merge into a person's file is always shown first
                typer.echo("\n" + "\n".join(one_line(line) for line in action.diff.splitlines()))
    if dry_run or not plan.changes:
        if as_json:
            typer.echo(json.dumps(plan.to_dict(applied=False), indent=2, ensure_ascii=False))
        else:
            _say_runner(plan, path)
        raise typer.Exit(0 if dry_run else _refused_exit(plan, apply_github))
    if not yes and not interactive:
        if as_json:
            typer.echo(json.dumps(plan.to_dict(applied=False), indent=2, ensure_ascii=False))
        typer.echo("swerepo update: nothing applied: run it in a terminal to answer, or with --yes", err=True)
        raise typer.Exit(2)
    if not yes and not typer.confirm("Apply?", default=False):
        typer.echo("Nothing applied.")
        raise typer.Exit(0)
    try:
        apply(plan, path)
        github_lines, declined = _apply_github(plan, path, yes) if plan.github_apply else ([], False)
        seamspec_lines = _seamspec_after(plan, path, interactive)
    except InitError as error:
        raise _fail(error, 1, "update") from error
    # update stays on the branch checked out (the owner's choice, 2026-11-26); the reminder says to commit on a branch
    reminder = _reminder(plan, path, None, interactive=interactive, declined=declined,
                         pr_command=_update_command(plan, path))  # fmt: skip
    if as_json:  # the same keys as init's (review P8-S12); update never makes a setup branch
        result = {**plan.to_dict(applied=True), "github": github_lines, "seamspec": seamspec_lines, "branch": None,
                  "next": reminder.to_dict()}  # fmt: skip
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
        raise typer.Exit(_refused_exit(plan, apply_github))
    counts = {verb: sum(1 for a in plan.changes if a.verb == verb) for verb in (REWRITE, MERGE, "create", "add block")}
    if _nothing_applied(plan):
        typer.echo(f"Nothing applied: {plan.github_refused.text()}")
    else:
        typer.echo(f"Applied: {counts[REWRITE]} updated, {counts[MERGE]} merged, "
                   f"{counts['create'] + counts['add block']} added.")  # fmt: skip
    for line in [*github_lines, *seamspec_lines]:
        typer.echo(one_line(line))
    left = sum(1 for a in plan.actions if a.verb in (CONFLICT, CANT_MERGE))
    if left:
        typer.echo(f"{left} file(s) left as they are: swerepo diff shows the change to make by hand.")
    for line in reminder.render(colour=colour_ok(as_json=as_json)):
        typer.echo(one_line(line))
    if code := _refused_exit(plan, apply_github):
        raise typer.Exit(code)


@app.command()
def diff(
    files: Annotated[list[str] | None, typer.Argument(help="Only these files (default: all).")] = None,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """What `update` would change in files you edited, and, where your edits conflict with the update, the
    change to make by hand. Changes nothing."""
    try:
        plan = _update_plan(path, None, [], "diff", merge=True, read_github=False)
    except UsageError as error:
        raise _fail(error, 2, "diff") from error
    except InitError as error:
        raise _fail(error, 1, "diff") from error
    wanted = {f.replace("\\", "/").removeprefix("./") for f in files or []}  # as the plan names them (P6-F07)
    kinds = {
        MERGE: "merged into your edits",
        CONFLICT: "conflicts with your edits: make this change by hand",
        CANT_MERGE: "can't be merged (the earlier render can't be rebuilt): SWERepo's new version against yours",
    }
    shown = [a for a in plan.actions if a.verb in kinds and a.diff and (not wanted or a.path in wanted)]
    for action in shown:
        typer.echo(f"{action.path}: {kinds[action.verb]}")
        typer.echo("\n".join(one_line(line) for line in (action.diff or "").splitlines()))
    if not shown:
        typer.echo("Nothing to show: update changes no file you edited.")


@app.command()
def status(
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """What SWERepo set up here, and what `update` would do: components, mode, versions, and how many managed
    files are current, outdated, edited or in conflict. Changes nothing."""
    try:
        _, state = _repository(path, "status")
        if state is None:
            raise UsageError("SWERepo hasn't set this repository up yet: run swerepo init")
        plan = _update_plan(path, None, [], "status", merge=True, read_github=False)
    except UsageError as error:
        raise _fail(error, 2, "status") from error
    except InitError as error:
        raise _fail(error, 1, "status") from error
    kinds = {CURRENT: "current", REWRITE: "outdated", MERGE: "edited, update merges cleanly",
             CONFLICT: "edited, conflicts with the update", CANT_MERGE: "edited, can't merge",
             CHANGED: "edited, nothing to update"}  # fmt: skip
    counts = {label: sum(1 for a in plan.actions if a.verb == verb and a.path) for verb, label in kinds.items()}
    result = {
        "components": list(state.components),
        "mode": state.mode,
        "standard": state.standard,
        "swerepo": {"recorded": state.swerepo_version, "running": __version__},
        "tools": dict(state.tools),
        "pr_rules": "enforced" if state.pr_enforce else "warnings",
        "files": counts,
    }
    if as_json:
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
        return
    typer.echo(f"SWERepo · status · {path.resolve().name}")
    typer.echo(f"  components  {', '.join(result['components'])}")
    typer.echo(f"  mode        {state.mode or 'not chosen'}")
    typer.echo(f"  standard    {state.standard} · SWERepo {state.swerepo_version} recorded, {__version__} running")
    if state.tools:
        typer.echo("  tools       " + ", ".join(f"{name} {version}" for name, version in sorted(state.tools.items())))
    typer.echo(f"  PR rules    {result['pr_rules']}")
    for label, count in counts.items():
        if count:
            typer.echo(f"  {count:>3}  {label}")
    if counts[kinds[REWRITE]] or counts[kinds[MERGE]]:
        typer.echo("Next: swerepo update")


add_app = typer.Typer(help="Add to a repository SWERepo has set up: a service (change I).")
app.add_typer(add_app, name="add")


@add_app.command("service")
def add_service(
    name: Annotated[str | None, typer.Argument(help="The service's name: one folder name.")] = None,
    lang: Annotated[str | None, typer.Option("--lang", help=f"{starting.CHOICES}.")] = None,
    folder: Annotated[
        str | None, typer.Option("--folder", help="The service's whole folder, such as apps/billing.")
    ] = None,
    service_docs: Annotated[
        bool | None, typer.Option("--service-docs/--no-service-docs", help=SERVICE_DOCS_HELP)
    ] = None,
    go_module: Annotated[str | None, typer.Option("--go-module", help=GO_MODULE_HELP)] = None,
    chart: Annotated[str | None, typer.Option("--chart", help=CHART_HELP)] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan and stop.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Apply without asking (for scripts).")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Start a service and set it up as `init --start <folder>=<stack>` would: CI jobs, Dependabot, the commands, and
    with service docs its own ADRs and spec. On the default branch, it offers a branch of its own first."""
    interactive = _interactive() and not as_json and not yes
    try:
        state = State.load(path.resolve())
        if state is None:
            raise UsageError("no .swerepo.toml here: set the repository up with swerepo init first")
        target, name, recorded_folder = _service_folder(state, name, folder, interactive)
        if lang is None and not interactive:
            raise UsageError(f"give the service's language with --lang {starting.CHOICES} (no terminal to ask)")
        stack = (lang or _ask_language(path, target)).strip().lower()
        if stack not in starting.STACKS:
            raise UsageError(f"--lang {lang}: one of {', '.join(starting.STACKS)}")
        asks = "docs" in state.components and service_docs is None and state.service_docs_recorded is None
        if asks and interactive and not dry_run:  # only with docs, whose files it changes (review P12-F08)
            service_docs = typer.confirm("Give each service its own ADRs and spec?", default=True)  # P12-D18.2
        deploys = "deploy" in state.components
        if chart is not None and chart not in CHART_ANSWERS:
            raise UsageError(f"--chart {chart}: one of {', '.join(CHART_ANSWERS)}")
        if chart is not None and not deploys:
            raise UsageError("--chart needs the deploy component, which this repository doesn't have: "
                             f"swerepo init --charts {target} once the service is there")  # fmt: skip
        if deploys and chart is None and interactive and not dry_run:
            _say_kinds("How does the new service run? SWERepo adds a Helm chart for it if you deploy it.")
            chart = _ask_one(f"  {target}", CHART_ANSWERS, deploy.kind_by_name(target))
        default = _default_branch(path)
        protected = branches.protected_branches(default, _recorded_protected(path))
    except (UsageError, starting.StartError) as error:
        raise _fail(error, 2, "add service") from error
    except StateError as error:
        raise _fail(error, 1, "add service") from error
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "service"
    lead = f"This adds the {name} service ({starting.NAMES[stack]}) in {target}"
    service = _Service(title=f"Add the {name} service", lead=lead)
    _init(
        [], only=",".join(state.components), projects=None, start_specs=[f"{target}={stack}"], go_module=go_module,
        with_governance=False, mode=None, code_owner=None, copilot_review=None, copilot_review_on_push=None,
        copilot_advisory=None, service_docs=service_docs, typecheck=None, typecheck_enforce=False,
        changelog_fragments=None, protected_branches=None, adopt=None, editors=None, apply_github=False,
        dry_run=dry_run, yes=yes, as_json=as_json, path=path, branch=f"add-service-{slug}", only_from=protected,
        menu=False, services_folder=recorded_folder, command="add service", service=service, chart=(target, chart),
    )  # fmt: skip


def _service_folder(
    state: State, name: str | None, folder: str | None, interactive: bool
) -> tuple[str, str, str | None]:
    """(the service's folder, its name, the services folder to record when none was): `--folder` is the whole path
    and its last part the name; else NAME in `[projects] services_folder`, asked once in a terminal, else `services`
    (review P12-D20.1)."""
    if folder is not None:
        whole = starting.parse([f"{folder.strip().rstrip('/')}=python"])[0].folder
        last = whole.rsplit("/", 1)[-1]
        if name is not None and name != last:
            raise UsageError(f"--folder takes the service's whole folder (--folder {folder}/{name}): give NAME or "
                             "--folder, or both naming the same service")  # fmt: skip
        return whole, last, None
    if name is None:
        if not interactive:
            raise UsageError("give the service's NAME (or its --folder) and --lang (no terminal to ask)")
        while not (name := typer.prompt("Service name").strip()) or not _SERVICE_NAME.match(name):
            typer.echo("one folder name: letters, digits, - and _")
    if not _SERVICE_NAME.match(name):
        raise UsageError(f"{name}: a service's name is one folder name (letters, digits, - and _)")
    recorded = state.services_folder
    chosen = recorded if recorded is not None else (_ask_services_folder() if interactive else "services")
    return (name if chosen == "." else f"{chosen}/{name}"), name, (chosen if recorded is None else None)


adr_app = typer.Typer(help="Architecture decision records: a new one from the template, or the index.")
app.add_typer(adr_app, name="adr")


def _repository(path: Path, command: str) -> tuple[Path, State | None]:
    """The repository folder and its state, for commands without a plan: a missing folder is wrong usage."""
    root = path.resolve()
    if not root.is_dir():
        raise _fail(UsageError(f"{root.name}: not a folder"), 2, command)
    try:
        return root, State.load(root)
    except StateError as error:
        raise _fail(error, 1, command) from error


def _adr_folders(
    path: Path, command: str, scope: str | None = None, *, root_only: bool = False
) -> list[tuple[Path, str]]:
    """The ADR folders, each with its repository-relative name for messages: the root's, then each listed project's
    while service docs are on (review P10-D, change A); `scope`: one project's only; `root_only`: the root's only
    (`adr new` without `--scope`, so a service's folder it won't write is never checked: PR #40 review). A folder or
    README that is a link out of the repository is refused: the ADR commands never write outside it (review: Copilot
    on PR #6)."""
    root, state = _repository(path, command)
    services = state.service_adr_dirs() if state else {}
    if scope is not None:
        project = scope.strip().strip("/")
        if state is None or not state.service_docs:
            raise _fail(UsageError("--scope: service docs are off here (swerepo init --service-docs)"), 2, command)
        if project not in services:
            listed = ", ".join(services) or "none"
            raise _fail(UsageError(f"--scope: not a listed project (listed: {listed})"), 2, command)
        folders = [services[project]]
    else:
        root_folder = str((state.adopted.get("adr_dir") if state else None) or standard.ADR_DIR)
        folders = [root_folder] if root_only else [root_folder, *services.values()]
    for folder in folders:
        for target in (root / folder, root / folder / "README.md"):
            if not inside(root, target):
                error = AdrError(f"{target.relative_to(root).as_posix()} leads out of the repository")
                raise _fail(error, 1, command)
    return [(root / folder, folder) for folder in folders]


SCOPE_HELP = "A listed project's own ADR folder (with --service-docs), instead of the root's."


@adr_app.command("new")
def adr_new(
    title: Annotated[str, typer.Argument(help="One line that states the decision.")],
    scope: Annotated[str | None, typer.Option("--scope", help=SCOPE_HELP)] = None,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Create an ADR from the template, with a fresh ADR-YYYYMMDD-xxxx name, and update the index."""
    folder, label = _adr_folders(path, "adr new", scope, root_only=scope is None)[0]
    try:
        created = new_adr(folder, title, label=label)
    except AdrError as error:
        raise _fail(error, 1, "adr new") from error
    typer.echo(one_line(f"Created {label}/{created.name}"))
    try:
        if write_index(folder, label=label):
            typer.echo("Index updated.")
    except AdrError as error:
        typer.echo(one_line(f"Index not updated: {error}"))


@adr_app.command("index")
def adr_index(
    scope: Annotated[str | None, typer.Option("--scope", help="Only this listed project's index.")] = None,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Regenerate the ADR index in each ADR folder's README.md: the root's, and each listed project's with service
    docs (rerun it after a merge conflict there)."""
    folders = _adr_folders(path, "adr index", scope)
    if len(folders) == 1:
        folder, label = folders[0]
        try:
            changed = write_index(folder, label=label)
        except AdrError as error:
            raise _fail(error, 1, "adr index") from error
        typer.echo("Index updated." if changed else "Index already current.")
        return
    failed = False
    root, state = _repository(path, "adr index")
    own = state.own_service_adr_dirs() if state else set()
    if state and state.adopted.get("adr_dir"):  # the root's own folder too (review P10-F09)
        own.add(str(state.adopted["adr_dir"]))
    for folder, label in folders:  # each on its own: one broken index never stops the others
        if label in own and not ssc.index_intact(root, label):
            typer.echo(one_line(f"{label}: its own ADR folder, with no SWERepo index: kept as it is"))
            continue  # review P10-F02
        try:
            changed = write_index(folder, label=label)
        except AdrError as error:
            failed = True
            typer.echo(one_line(f"{label}: {error}"), err=True)
            continue
        typer.echo(one_line(f"{label}: {'index updated' if changed else 'index already current'}"))
    if failed:
        raise typer.Exit(1)


progress_app = typer.Typer(
    help="Now, Next and the latest progress entries (changes nothing), or a new entry (progress new).",
    invoke_without_command=True,
)
app.add_typer(progress_app, name="progress")
PROGRESS_SCOPE_HELP = "A listed project's own progress (with --service-docs)."


@progress_app.callback()
def progress(
    context: typer.Context,
    count: Annotated[int, typer.Option("-n", help="How many of the latest progress entries to show.")] = 3,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
    scope: Annotated[str | None, typer.Option("--scope", help=PROGRESS_SCOPE_HELP)] = None,
) -> None:
    """Now, Next and the latest progress entries, for people and agents. Changes nothing."""
    if context.invoked_subcommand is not None:  # `progress --path B new`: the subcommand takes them (PR #46)
        if count != 3:
            raise _fail(UsageError(f"-n shows entries: it does nothing with {context.invoked_subcommand}"), 2,
                        "progress")  # fmt: skip
        context.obj = {"path": path, "scope": scope}
        return
    root, file, entries = _progress_place(path, "progress", scope)
    typer.echo(_progress_report(root, progress_dir=entries, count=count, progress_file=file), nl=False)


def _progress_place(path: Path, command: str, scope: str | None) -> tuple[Path, str | None, str | None]:
    """The repository, and its progress file and entries folder: a listed service's own with `--scope`
    (ADR-20261207-b1dd, refused as `adr --scope` refuses), the root's (`[adopted] progress_dir`, or None for
    the standard's) otherwise."""
    if scope is not None:
        _adr_folders(path, command, scope)  # a listed project with service docs, or exit 2
        root, state = _repository(path, command)
        project = scope.strip().strip("/")
        file, entries = standard.service_progress(root, project, state.service_adr_dirs()[project] if state else "")
        return root, file, entries
    root, state = _repository(path, command)
    adopted = state.adopted.get("progress_dir") if state else None
    return root, None, str(adopted) if adopted else None


_NOT_A_FEATURE_BRANCH = ("main", "master", "develop", "release")


def _with_parent_options(
    context: typer.Context, path: Path, scope: str | None, command: str
) -> tuple[Path, str | None]:
    """`--path` and `--scope` given before the subcommand (`progress --path B new "Title"`) count as given after it;
    never silently dropped, and refused when both places name different ones (Copilot on PR #46)."""
    parent = context.obj or {}
    given_path, given_scope = parent.get("path", Path(".")), parent.get("scope")
    if path != Path(".") and given_path != Path(".") and path != given_path:
        raise _fail(UsageError("--path given twice, before and after the subcommand, with different folders"), 2,
                    command)  # fmt: skip
    if scope is not None and given_scope is not None and scope != given_scope:
        raise _fail(UsageError("--scope given twice, before and after the subcommand, with different projects"), 2,
                    command)  # fmt: skip
    return (path if path != Path(".") else given_path), (scope if scope is not None else given_scope)


@progress_app.command("new")
def progress_new(
    context: typer.Context,
    title: Annotated[str, typer.Argument(help="What the pull request does, in one line.")],
    scope: Annotated[str | None, typer.Option("--scope", help=PROGRESS_SCOPE_HELP)] = None,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Create this pull request's progress entry, YYYYMMDD-<title>.md, from the template, with the branch filled in."""
    path, scope = _with_parent_options(context, path, scope, "progress new")
    root, _, entries = _progress_place(path, "progress new", scope)
    folder = entries or standard.PROGRESS_DIR
    branch = branches.current_branch(root) if (root / ".git").exists() else None
    protected = branch is None or branch in _NOT_A_FEATURE_BRANCH or branch == ci.default_branch(root)
    try:
        created = new_entry(root, folder, title, branch=None if protected else branch)
    except ProgressError as error:
        raise _fail(UsageError(str(error)), 1, "progress new") from error
    typer.echo(one_line(f"Created {folder}/{created.name}"))
    if protected:
        where = f"on {branch}" if branch else "not on a branch"
        typer.echo(one_line(f"You're {where}: fill in its Branch line, and commit it on the pull request's branch."))


changelog_app = typer.Typer(help="Changelog fragments (changelog.d/): add one, or compile them into a release.")
app.add_typer(changelog_app, name="changelog")


@changelog_app.command("new")
def changelog_new(
    line: Annotated[str, typer.Argument(help="The changelog line, as a person using it would read it.")],
    kind: Annotated[str, typer.Option("--type", help="added, changed, deprecated, removed, fixed or security.")],
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Add a changelog fragment, changelog.d/YYYYMMDD-<line>.<type>.md: one per entry, so pull requests never
    edit the same lines of CHANGELOG.md."""
    from swerepo.changelog import FOLDER, ChangelogError, new_fragment

    root, _ = _repository(path, "changelog new")
    try:
        created = new_fragment(root, line, kind)
    except ChangelogError as error:
        raise _fail(UsageError(str(error)), 2 if str(error).startswith("--type") else 1, "changelog new") from error
    typer.echo(one_line(f"Created {FOLDER}/{created.name}"))


@changelog_app.command("release")
def changelog_release(
    version: Annotated[str, typer.Argument(help="The version being released, e.g. 1.4.0.")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the new section and change nothing.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """Move every fragment, and what is under ## [Unreleased], into a new ## [<version>] section of CHANGELOG.md,
    and remove the fragments. Never commits."""
    from swerepo.changelog import ChangelogError, release, write_release

    root, _ = _repository(path, "changelog release")
    try:
        found = release(root, version)
    except ChangelogError as error:
        raise _fail(UsageError(str(error)), 2, "changelog release") from error
    typer.echo(found.section, nl=False)
    if dry_run:
        return
    write_release(root, found)
    typer.echo(one_line(f"CHANGELOG.md: {version} added; {len(found.fragments)} fragment(s) removed."))


def _progress_report(root: Path, **options: Any) -> str:
    """`report`, refused with exit 1 when the progress file, its folder or an entry it would show leads out of the
    repository (review P10-T11; Copilot on PR #41: an entry linked out of it too)."""
    try:
        return report(root, **options)
    except ProgressError as error:
        raise _fail(UsageError(str(error)), 1, "progress") from error


@app.command()
def threads(
    number: Annotated[int, typer.Argument(help="The pull request's number.")],
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON result instead of text.")] = False,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """The open review threads of a pull request, through gh. Only reads: never replies or resolves."""
    from swerepo.github import GitHub, GitHubError
    from swerepo.threads import open_threads, render_text, to_dict

    if number < 1:
        raise _fail(UsageError("a pull request's number is 1 or more"), 2, "threads")
    root, _ = _repository(path, "threads")
    hub = GitHub.connect(root)
    if hub is None:
        raise _fail(UsageError("needs a GitHub remote (origin) and gh, logged in"), 2, "threads")
    try:
        found = open_threads(hub, number)
    except GitHubError as error:
        raise _fail(error, 1, "threads") from error
    if as_json:
        typer.echo(json.dumps(to_dict(number, found), indent=2, ensure_ascii=False))
    else:
        typer.echo("\n".join(one_line(line) for line in render_text(number, found).splitlines()))


@app.command()
def privacy(
    pre_push: Annotated[
        bool, typer.Option("--pre-push", help="Scan the commits git is about to push (refs on standard input).")
    ] = False,
    remote: Annotated[
        str | None, typer.Option("--remote", help="With --pre-push: the remote git is pushing to (the hook passes it).")
    ] = None,
    path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path("."),
) -> None:
    """The privacy scan: keys, personal email addresses and home-folder paths, by kind and place, never what.
    Exit 1 when something is found."""
    from swerepo import hook
    from swerepo import privacy as scan

    root, state = _repository(path, "privacy")
    allow = state.privacy_allow_paths if state else []
    if not pre_push:
        found = scan.scan(root, allow)
        if found:
            typer.echo(f"swerepo privacy: {one_line(scan.summary(found))}", err=True)
            raise typer.Exit(1)
        typer.echo("swerepo privacy: nothing found")
        return
    try:
        hits = hook.pushed_hits(root, hook.parse_updates(sys.stdin.read()), allow, remote or None)
    except hook.HookError as error:
        raise _fail(error, 1, "privacy") from error
    if hits:
        where = scan.summary(hits, place="the commits being pushed")
        typer.echo(f"swerepo: push refused: {one_line(where)}", err=True)
        advice = (
            "swerepo: remove it from those commits (amend or rebase), or mark a line meant to be published with "
            f"'{scan.MARKER}'; git push --no-verify skips this check once."
        )
        typer.echo(advice, err=True)
        raise typer.Exit(1)


hook_app = typer.Typer(help="Local git hooks: the pre-push privacy scan (ADR-20261123-24e0).")
app.add_typer(hook_app, name="hook")


@hook_app.command("install")
def hook_install(path: Annotated[Path, typer.Option("--path", help="The repository.")] = Path(".")) -> None:
    """Install the pre-push hook that refuses a push adding a key, a personal email address or a home-folder path.
    Never replaces a pre-push hook of your own."""
    from swerepo import hook

    root, state = _repository(path, "hook install")
    try:
        done, message = hook.install(root, state.values.get("privacy_command") if state else None)
    except hook.HookError as error:
        raise _fail(error, 1, "hook install") from error
    typer.echo(message)
    if not done:
        raise typer.Exit(1)


def main() -> None:
    if sys.argv[1:2] == ["-u"]:  # `swerepo -u` is `swerepo update` (spec §7)
        sys.argv[1] = "update"
    app()
