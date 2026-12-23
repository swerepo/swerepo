"""What's left after `init` or `update` (review P8-S, change 3): the person's steps before the setup pull request
merges, and after, with the exact commands. One function builds it; the text and `--json` say the same.

Each step is a fixed phrase with values SWERepo chose (branch names, commands, tool names), never a finding's own
text, so no address or path found in the repository is repeated here. Colour only in a real terminal, never with
`NO_COLOR`, `--json` or without a terminal: logs and agents read plain text (ADR-20261120-fc5a point 6).
"""

from __future__ import annotations

import os
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

GITHUB_STEP = "apply GitHub's settings (rulesets, merge settings, Dependabot and the security settings)"
# a new repository on GitHub, as `gh` takes it from a script: --source needs a visibility (the first trial, finding 3)
NEW_REPOSITORY = "gh repo create --source . --remote origin --private --push"
PUBLIC_ON_FREE = "--public instead of --private on GitHub Free, where rulesets need a public repository"
RERUN = "re-run their failed jobs (each pull request's Checks tab, or gh run rerun <run-id> --failed)"
# what each GitHub change is called in a step, in the order they're applied (review P8-R05; Phase 9)
GITHUB_NAMES = {"ruleset": "the ruleset", "ruleset-release": "the release ruleset", "settings": "merge settings",
                "alerts": "Dependabot alerts", "security_updates": "Dependabot security updates",
                "private_reporting": "private vulnerability reporting", "secret_scanning": "secret scanning",
                "secret_scanning_push_protection": "push protection", "codeql": "CodeQL's default setup"}  # fmt: skip


@dataclass
class Reminder:
    before: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    new_repository: bool = False  # first-commit steps: "First" and "Then", no pull request
    nothing_written: bool = False  # nothing to commit (a GitHub-only run): "Now" and "Then", no pull request (P8-S11)
    # what's after waits for the setup pull request to merge (the ruleset), whatever was written (review P8-R15)
    after_merge: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"before_merge": list(self.before), "after_merge": list(self.after)}

    def render(self, *, colour: bool = False) -> list[str]:
        if not self.before and not self.after:
            return []
        lines = [_style("What's left", colour, bold=True)]
        if self.nothing_written:
            headings = ("Now", "After merging" if self.after_merge else ("Then" if self.before else "Now"))
        elif self.new_repository:
            headings = ("First", "Then")
        else:
            headings = ("Before merging", "After merging")
        number = 0
        for heading, steps in zip(headings, (self.before, self.after), strict=True):
            if not steps:
                continue
            lines.append("  " + _style(heading, colour, bold=True))
            for step in steps:
                if step.startswith("("):  # an aside, unnumbered
                    lines.append(f"    {step}")
                    continue
                number += 1
                first, *more = step.split("\n")
                if not more:
                    lines.append(f"    {number}. {_command(step, colour)}")
                    continue
                head, _, command = first.rpartition(": ")  # one command a line, under the step (see `commands`)
                lines.append(f"    {number}. {head}:")
                lines += [f"       {_style(run, colour)}" for run in (command, *more)]
        return lines


def commands(label: str, runs: list[str]) -> str:
    """A step whose commands each get a line of their own, so each is copied whole: never joined with a comma or a
    "then", which a paste carries into the shell (findings 1 and 10 of the trials after PR #41). `--json` keeps the
    step as one string, its commands after the label's ': ', one a line."""
    return f"{label}: " + "\n".join(runs)


def colour_ok(*, as_json: bool) -> bool:
    """A real terminal that takes colour: stdout is a TTY, `NO_COLOR` unset or empty, `TERM` not `dumb`."""
    if as_json or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def _style(text: str, colour: bool, *, bold: bool = False) -> str:
    if not colour:
        return text
    return f"\x1b[1m{text}\x1b[0m" if bold else f"\x1b[36m{text}\x1b[0m"


def _command(step: str, colour: bool) -> str:
    """The step, with the command after its last ': ' in colour."""
    head, sep, command = step.rpartition(": ")
    return f"{head}{sep}{_style(command, colour)}" if sep and colour else step


def build(
    *,
    command: str,
    default_branch: str,
    branch: str | None,
    has_commits: bool,
    github_remote: bool,
    wrote_files: bool = True,
    has_origin: bool = False,
    gh_ready: bool,
    github_waits: bool,
    interactive: bool,
    before_merge: list[str],
    github_left: dict[str, str] | None = None,
    pr_command: str | None = None,
    by_hand: list[str],
    asides: list[str],
    protected: list[str] | None = None,
    integration: str = "",
    slug: str | None = None,
    folder: str | None = None,
    release: list[str] | None = None,
    ask_copilot_release: bool = False,
    approve: list[str] | None = None,
    runner: list[str] | None = None,
    runner_after: bool = False,
    verify: list[str] | None = None,
    dependency_review: bool = False,
    record: list[str] | None = None,
    spec_list: tuple[str, list[str]] | None = None,
) -> Reminder:
    """The steps left. `branch`: the branch the files were written on (None: a detached HEAD). `github_waits`:
    GitHub's settings aren't all applied (waiting, held, declined, or `gh` missing). `github_left`: each change not
    applied, "now" or "after" the setup pull request merges; those that can be applied now come first, before the
    pull request runs CI (`dependency-review` needs Dependabot alerts), and only the waiting ruleset comes after
    (review P8-R05). `asides`: lines shown unnumbered before merging (the Copilot note). `protected`: every protected
    branch, none of which takes a commit of its own; `integration`: the one the pull request merges into (Phase 9).
    `slug` and `folder`: the repository on GitHub and where to `cd` first, for the merge commands; `release`: the
    release branches, in order; `ask_copilot_release`: Copilot is required and no active rule asks for it on the
    first release branch yet, so its first pull request needs the review asked by hand (review P10-D, change B.3).
    `approve`: SeamSpec's steps for the rules it still holds as proposed; `runner`: the steps that give SeamSpec its
    pytest runner and then propose the hygiene rules, when it has none (no Python project at the root), after the
    pull request merges when `runner_after` (a branch of the person's own); `verify`: the
    commands that check the setup, `swerepo check` added last; `dependency_review`: CI runs dependency-review, which
    needs GitHub's dependency graph, on before the pull request's first run; `record`: the change's own ADR and
    progress entry (`add service`); `spec_list`: the root spec and the lines its Services list lacks.
    In order (the trials after PR #41): what to add (the tools CI runs), the change's records, SeamSpec's rules, the
    check, then the commit, push and pull request."""
    kept = protected or [default_branch]
    reminder = Reminder()
    there = f"cd {shlex.quote(folder)} && " if folder else ""
    repo = f" --repo {shlex.quote(slug)}" if slug else ""
    back = ""  # after a pull request merges: back to the branch it merged into, up to date (change B.2)
    prep = list(dict.fromkeys(before_merge))  # what to add first: the tools CI runs, a first test (finding 2)
    if record and wrote_files:
        prep.append(commands("record the change: its ADR and its progress entry", record))
    if spec_list and wrote_files:  # the person's file, so never SWERepo's edit (the third trial, finding g)
        spec, lines = spec_list
        prep.append(commands(f"add to {spec}'s Services list, with a line on what each does", lines))
    if runner and not runner_after:  # the trial of 2026-12-09: SeamSpec sets a runner up only for a root Python project
        prep.append(commands("give SeamSpec its pytest runner, then propose its hygiene rules", [*runner]))
    if approve:
        prep.append(commands("approve SeamSpec's rules, then refresh the earned spec", [*approve]))
    if verify and wrote_files:
        label = "check it works, with the commands AGENTS.md lists (swerepo check: what waits for GitHub shows until "
        label += "its step)"
        prep.append(commands(label, [*verify, "swerepo check"]))
    if not wrote_files:  # nothing to commit, so no commit, push or pull request to suggest (review P8-S11)
        reminder.nothing_written = True
    elif command == "init" and not has_commits:  # a new repository: its first commit goes straight to the branch
        reminder.new_repository = True
        reminder.before += prep
        reminder.before.append(commands(f"commit these files on {default_branch} (the one commit straight to it)",
                                        ["git add -A", "git commit"]))  # fmt: skip
        if github_remote or has_origin:  # an empty repository already set as origin (review P8-S05)
            reminder.before.append(f"push it: git push -u origin {shlex.quote(default_branch)}")
        else:
            # gh needs a visibility once --source is given (the first trial, finding 3)
            reminder.before.append(f"create the repository and push it ({PUBLIC_ON_FREE}): {NEW_REPOSITORY}")
    else:
        reminder.before += prep
        if branch is None or branch in kept:
            here = branch if branch in kept and branch != default_branch else default_branch or "the default branch"
            reminder.before.append(commands(f"commit on a branch, not on {here}",
                                            ["git switch -c <name>", "git add -A", "git commit"]))  # fmt: skip
        else:
            reminder.before.append(commands(f"review and commit on {branch}",
                                            ["git status", "git diff", "git add -A", "git commit"]))  # fmt: skip
        where = branch if branch and branch not in kept else "<name>"
        push = shlex.quote(where) if where != "<name>" else where  # safe to paste (Copilot on PR #26)
        target = shlex.quote(integration or default_branch)
        if github_remote and pr_command:  # one ready command, so gh asks nothing (review P8-R, change 7)
            reminder.before.append(f"push and open the pull request: {pr_command}")
        elif github_remote:
            reminder.before.append(commands("push and open the pull request",
                                            [f"git push -u origin {push}", "gh pr create"]))  # fmt: skip
        elif has_origin:
            reminder.before.append(f"push it and open a pull request: git push -u origin {push}")
        else:  # no GitHub repository yet: its default branch first, then what CI needs before the first run
            # with --path, each command runs in that folder, in a subshell, so none moves the shell (Copilot on #42)
            def inside(run: str) -> str:
                return f"({there}{run})" if folder else run

            reminder.before += _first_push(default_branch, integration, push, target, inside)
            if dependency_review and github_waits:  # finding 8: the setup pull request's first run failed ci-ok
                # GitHub's settings are written only with --apply-github when nothing asks (Copilot on PR #42)
                how_now = "swerepo init --only github" + ("" if interactive else " --yes --apply-github")
                reminder.before.append(f"turn on Dependabot alerts, and with them the dependency graph CI's "
                                       f"dependency-review needs, before CI runs: {inside(how_now)}")  # fmt: skip
            opening = inside(f"gh pr create --base {target} --head {push} --fill")
            reminder.before.append(f"open the pull request: {opening}")
            merging = inside(f"gh pr merge {push} --squash")
            reminder.before.append(f"once CI passes, merge it with Squash and merge: {merging}")
        if github_remote and pr_command:
            # the merge method, before the ruleset limits it: GitHub offers a merge commit first (change B.1)
            reminder.before.append(f"once CI passes, merge it with Squash and merge: {there}gh pr merge {push}{repo} "
                                   "--squash")  # fmt: skip
        back = f"{there}git switch {shlex.quote(integration or default_branch)} && git pull && "
    if not wrote_files:
        reminder.before += prep
    reminder.before += [f"({aside})" for aside in asides]
    how = "swerepo init --only github" if interactive else "swerepo init --only github --yes --apply-github"
    left = github_left or {}
    if github_waits and github_remote and gh_ready and left:
        now = [label for name, label in GITHUB_NAMES.items() if left.get(name) == "now"]
        if now:
            reminder.before.insert(0, f"apply {_listing(now)} on GitHub now: {how}")
        if left.get("ruleset") == "after":
            reminder.after.append(f"apply the ruleset: {back}{how}")
            reminder.after_merge = True
        if left.get("ruleset-release") == "after":  # once swerepo-ci.yml reaches a release branch (review P9-D01)
            reminder.after += _release_steps(integration or default_branch, release or [], how, there, repo,
                                             ask_copilot=ask_copilot_release)  # fmt: skip
            reminder.after_merge = True
    elif github_waits:
        if github_remote and not gh_ready:
            reminder.after.append(f"{GITHUB_STEP}, with gh installed and logged in (gh auth login): "
                                  "swerepo init --only github")  # fmt: skip
        elif reminder.new_repository and dependency_review:
            # Dependabot's first pull requests open within minutes of the first push, and their dependency-review
            # fails until Dependabot alerts turn the dependency graph on (the second trial, finding 9)
            reminder.after.append(f"{GITHUB_STEP}, right after the push, before Dependabot's first pull requests run "
                                  f"CI: {how}")  # fmt: skip
            reminder.after.append(f"if Dependabot opened pull requests before that, their dependency-review failed: "
                                  f"{RERUN}")  # fmt: skip
        else:
            reminder.after.append(f"{GITHUB_STEP}: {back}{how}")
    reminder.after += [f"by hand: {step}" for step in dict.fromkeys(by_hand)]
    if runner and runner_after:  # its steps switch branches: after this branch merges (Copilot on PR #52)
        reminder.after.append(commands("give SeamSpec its pytest runner, then propose its hygiene rules", [*runner]))
        reminder.after_merge = True
    return reminder


def _first_push(default_branch: str, integration: str, push: str, target: str,
                inside: Callable[[str], str]) -> list[str]:  # fmt: skip
    """Putting a repository on GitHub for its setup pull request: the default branch pushed first, so GitHub keeps it
    as the default (the branch pushed first becomes it), then the integration branch, then this one. Private by
    default; a public repository, or a paid plan, takes rulesets (spec §12)."""
    default = shlex.quote(default_branch)
    runs = ["gh repo create --source . --remote origin --private", f"git push -u origin {default}"]
    if integration and integration != default_branch:
        runs.append(f"git push -u origin {target}")
    runs.append(f"git push -u origin {push}")
    runs = [inside(run) for run in runs]
    label = f"put it on GitHub, {default_branch} first so it stays the default branch ({PUBLIC_ON_FREE})"
    return [commands(label, runs)]


def _release_steps(integration: str, release: list[str], how: str, there: str, repo: str, *,
                   ask_copilot: bool) -> list[str]:  # fmt: skip
    """The first pull request into the release branch, step by step (change B.3): `swerepo-release` can't exist
    before it, so GitHub asks Copilot on it only through a rule already there; CI's job reads every protected branch's
    rules whatever the base (ADR-20261126-c228), so where Copilot is required the review is asked by hand, once."""
    if not release:
        return [f"once {integration} is merged into a release branch, apply the release ruleset: {there}{how}"]
    first, base = shlex.quote(release[0]), shlex.quote(integration)
    steps = [f"open the pull request from {integration} into {release[0]}: {there}gh pr create{repo} --base {first} "
             f"--head {base} --fill"]  # fmt: skip
    if ask_copilot:
        steps.append(f"ask Copilot to review it: {there}gh pr edit <number>{repo} --add-reviewer @copilot")
    steps.append(f"once CI passes, merge it with Create a merge commit: {there}gh pr merge <number>{repo} --merge")
    steps.append(f"apply the release ruleset: {there}git switch {base} && git pull && {how}")
    return steps


def _listing(names: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
