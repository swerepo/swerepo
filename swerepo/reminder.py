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
from dataclasses import dataclass, field
from typing import Any

GITHUB_STEP = "apply GitHub's settings (rulesets, merge settings, Dependabot and the security settings)"
# what each GitHub change is called in a step, in the order they're applied (review P8-R05; Phase 9)
GITHUB_NAMES = {"ruleset": "the ruleset", "ruleset-release": "the release ruleset", "settings": "merge settings",
                "alerts": "Dependabot alerts", "security_updates": "Dependabot security updates",
                "private_reporting": "private vulnerability reporting", "secret_scanning": "secret scanning",
                "secret_scanning_push_protection": "push protection"}  # fmt: skip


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
                lines.append(f"    {number}. {_command(step, colour)}")
        return lines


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
) -> Reminder:
    """The steps left. `branch`: the branch the files were written on (None: a detached HEAD). `github_waits`:
    GitHub's settings aren't all applied (waiting, held, declined, or `gh` missing). `github_left`: each change not
    applied, "now" or "after" the setup pull request merges; those that can be applied now come first, before the
    pull request runs CI (`dependency-review` needs Dependabot alerts), and only the waiting ruleset comes after
    (review P8-R05). `asides`: lines shown unnumbered before merging (the Copilot note). `protected`: every protected
    branch, none of which takes a commit of its own; `integration`: the one the pull request merges into (Phase 9)."""
    kept = protected or [default_branch]
    reminder = Reminder()
    if not wrote_files:  # nothing to commit, so no commit, push or pull request to suggest (review P8-S11)
        reminder.nothing_written = True
    elif command == "init" and not has_commits:  # a new repository: its first commit goes straight to the branch
        reminder.new_repository = True
        reminder.before.append(f"commit these files on {default_branch} (the one commit straight to it)")
        if github_remote or has_origin:  # an empty repository already set as origin (review P8-S05)
            reminder.before.append(f"push it: git push -u origin {shlex.quote(default_branch)}")
        else:
            reminder.before.append("create the repository and push: gh repo create --source . --push")
    else:
        if branch is None or branch in kept:
            here = branch if branch in kept and branch != default_branch else default_branch or "the default branch"
            reminder.before.append(f"commit on a branch, not on {here}: "
                                   "git switch -c <name>, then git add -A, git commit")  # fmt: skip
        else:
            reminder.before.append(f"review and commit on {branch}: git status, git diff, git add -A, git commit")
        where = branch if branch and branch not in kept else "<name>"
        push = shlex.quote(where) if where != "<name>" else where  # safe to paste (Copilot on PR #26)
        if github_remote and pr_command:  # one ready command, so gh asks nothing (review P8-R, change 7)
            reminder.before.append(f"push and open the pull request: {pr_command}")
        elif github_remote:
            reminder.before.append(f"push and open the pull request: git push -u origin {push}, gh pr create")
        elif has_origin:
            reminder.before.append(f"push it and open a pull request: git push -u origin {push}")
        else:
            reminder.before.append("push it and open a pull request")
    reminder.before += list(dict.fromkeys(before_merge))
    reminder.before += [f"({aside})" for aside in asides]
    how = "swerepo init --only github" if interactive else "swerepo init --only github --yes --apply-github"
    left = github_left or {}
    if github_waits and github_remote and gh_ready and left:
        now = [label for name, label in GITHUB_NAMES.items() if left.get(name) == "now"]
        if now:
            reminder.before.insert(0, f"apply {_listing(now)} on GitHub now: {how}")
        if left.get("ruleset") == "after":
            reminder.after.append(f"apply the ruleset: {how}")
            reminder.after_merge = True
        if left.get("ruleset-release") == "after":  # once swerepo-ci.yml reaches a release branch (review P9-D01)
            first = integration or "the integration branch"
            reminder.after.append(f"once {first} is merged into a release branch, apply the release ruleset: {how}")
            reminder.after_merge = True
    elif github_waits:
        if github_remote and not gh_ready:
            reminder.after.append(f"{GITHUB_STEP}, with gh installed and logged in (gh auth login): "
                                  "swerepo init --only github")  # fmt: skip
        else:
            reminder.after.append(f"{GITHUB_STEP}: {how}")
    reminder.after += [f"by hand: {step}" for step in dict.fromkeys(by_hand)]
    return reminder


def _listing(names: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
