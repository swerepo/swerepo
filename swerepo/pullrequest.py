"""The setup pull request, prefilled (review P8-R, change 7, option C): `init` writes the description from the
repository's pull-request template and what it did, into git's own folder (never tracked), and gives one ready
command that opens the pull request without a prompt. SWERepo itself never commits, pushes or opens it (spec §5
Principle 4; ADR-20261201-8142).

Like the closing reminder, the description holds fixed phrases and values SWERepo chose (component and editor
names, branch names, counts), never a finding's own text (spec §6.4).
"""

from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from swerepo import detect
from swerepo.blocks import inside, read_exact

TITLE = "Set the repository up to the SWERepo standard"
BODY = "swerepo/pr-body.md"  # inside git's own folder, at `git rev-parse --git-path`
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass
class Summary:
    """What `init` did, in values SWERepo chose."""

    branch: str | None  # None: the files are on the default branch, and go on a branch of the person's naming
    components: list[str]
    created: int
    blocks: int
    editors: list[str] = field(default_factory=list)
    seamspec: bool = False
    github_applied: list[str] = field(default_factory=list)
    github_left: list[str] = field(default_factory=list)
    lead: str | None = None  # `add service`: what the change is, instead of setting the repository up
    started: int = 0  # `add service`: the files that start the service, beside SWERepo's own (the first trial, 4)
    rewritten: int = 0  # `add service`: SWERepo's files rewritten to take the service in (CI, Dependabot)
    decisions: str = "None beyond adopting the SWERepo standard."

    def sentences(self) -> str:
        """The description's first two sentences, as shown before the ready command."""
        if len(self.components) > 1:
            parts = ", ".join(self.components[:-1]) + " and " + self.components[-1]
        else:
            parts = self.components[0] if self.components else "nothing"
        where = f"on the branch {self.branch}" if self.branch else "on a branch of its own"
        if self.lead:
            return f"{self.lead}, {where}. SWERepo's {parts} files take it in."
        return f"This sets the repository up to the SWERepo standard with one swerepo init, {where}. It adds {parts}."

    def what_changed(self) -> str:
        if self.lead:  # `add service`: the service's own files, then SWERepo's; editors and SeamSpec were already set
            lines = [self.sentences(), ""]
            if self.started:
                lines.append(f"- The service: {self.started} file(s) that start it, with a first test.")
            counts = [(self.created, "created"), (self.rewritten, "rewritten"), (self.blocks, "block(s) added")]
            done = [f"{n} {what}" for n, what in counts if n]
            if done:
                lines.append(f"- SWERepo's files: {', '.join(done)}.")
            lines.append("- Merge it with **Squash and merge**.")
            return "\n".join(lines)
        lines = [self.sentences(), "", f"- {self.created} file(s) created and {self.blocks} block(s) added."]
        if self.editors:
            lines.append(f"- Editors: {', '.join(self.editors)}.")
        if self.seamspec:
            lines.append("- SeamSpec set up, with SWERepo's hygiene rules (`seamspec status` shows which are locked).")
        if self.github_applied:
            lines.append(f"- GitHub: {', '.join(self.github_applied)} applied.")
        if self.github_left:
            lines.append(f"- GitHub, still to apply: {', '.join(self.github_left)} (`swerepo init --only github`).")
        # GitHub's button offers a merge commit first, or the method used last (review P10-D, change B.1)
        lines.append("- Merge it with **Squash and merge**.")
        return "\n".join(lines)


def template_path(root: Path) -> str | None:
    """The repository's pull-request template, wherever GitHub reads one (`detect`'s places, in its order), or None.
    Never read through a link or out of the repository (review P8-R16)."""
    for path in detect.DOCUMENTS["pr_template"]:
        target = root / path
        try:  # the name exactly as on disk: a case-insensitive filesystem matches either spelling
            exact = target.name in {child.name for child in target.parent.iterdir()}
        except OSError:
            exact = False
        if exact and target.is_file() and not target.is_symlink() and inside(root, target):
            return path
    return None


def _fill(section: str, text: str) -> str:
    """The section's first comment replaced by `text`, or `text` added after it when it has none; only within the
    section, up to the next heading (review P8-R16)."""
    head, mark, rest = section.partition("\n## ")
    filled = _COMMENT.sub(lambda _: text, head, count=1)
    if filled == head:
        filled = head.rstrip("\n") + "\n\n" + text + "\n\n"
    return filled + mark + rest


def body(root: Path, summary: Summary, template: str | None, managed: bool) -> str:
    """The description. With SWERepo's own template (`managed`: recorded as SWERepo's), its two first sections are
    filled in; with the person's, their text comes first, unchanged, followed by a section of SWERepo's; without a
    template, SWERepo's section alone (review P8-R16)."""
    text = None
    if template is not None:
        try:
            text = read_exact(root / template, errors="replace")
        except OSError:
            text = None
    if text and managed and "## What changed" in text and "## Decisions and spec" in text:
        head, rest = text.split("## What changed", 1)
        changed, after = rest.split("## Decisions and spec", 1)
        decisions = summary.decisions
        return head + "## What changed" + _fill(changed, summary.what_changed()) + "## Decisions and spec" + _fill(
            after, decisions)  # fmt: skip
    if summary.lead:  # `add service`: the service's change and its ADR, without SWERepo's template too (P12-T05)
        section = f"## What changed\n\n{summary.what_changed()}\n\n## Decisions and spec\n\n{summary.decisions}\n"
    else:
        section = f"## What SWERepo set up\n\n{summary.what_changed()}\n"
    return (text.rstrip("\n") + "\n\n" + section) if text else section


def write_body(root: Path, text: str) -> bool:
    """Write the description inside git's own folder (never tracked or pushed). False when it can't be written, or
    only through a link: the command then goes without it (review P8-R11)."""
    try:
        done = subprocess.run(["git", "rev-parse", "--git-path", BODY], cwd=root, capture_output=True, text=True,
                              check=False, timeout=60)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return False
    if done.returncode != 0 or not done.stdout.strip():
        return False
    target = root / done.stdout.strip()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.parent.is_symlink():
            return False
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError:
        return False
    return True


def body_path(root: Path) -> str:
    """How the command names the file: `.git/swerepo/pr-body.md` in an ordinary clone; git's own answer, asked when
    the command runs, in a linked worktree, so no machine path is ever printed (review P8-R06)."""
    if (root / ".git").is_dir():
        return f".git/{BODY}"
    return f'"$(git rev-parse --git-path {BODY})"'


UPDATE_TITLE = "Bring the files SWERepo manages up to date"  # no apostrophe: one clean quoted string (P8-T06)


def update_body(standard: int | str) -> str:
    """`update`'s description, a fixed phrase given on the command line (review P8-T, change 3): `update` writes
    nothing inside `.git` (P8-R11)."""
    return (f"Brings the files SWERepo manages up to date with swerepo update (standard {standard}). The diff shows "
            "each change.")  # fmt: skip


def command(
    *,
    slug: str,
    default_branch: str,
    branch: str | None,
    body_file: str | None,
    folder: str | None = None,
    title: str = TITLE,
    body: str | None = None,
) -> str:
    """The one ready command: push, then open the pull request with its title and description, so `gh` asks
    nothing. `branch` None (the files are on the default branch): `<name>`, after the reminder's branch step.
    `folder`: the repository as `--path` named it, when that isn't where `init` was run: the command goes there first,
    so the push and the description's path are the repository's (Copilot on PR #27)."""
    head = shlex.quote(branch) if branch else "<name>"
    if body is not None:  # update's: the description itself, quoted (review P8-T, change 3)
        text = f"--body {shlex.quote(body)}"
    else:
        text = f"--body-file {body_file}" if body_file else '--body ""'
    there = f"cd {shlex.quote(folder)} && " if folder else ""
    return (f"{there}git push -u origin {head} && gh pr create --repo {shlex.quote(slug)} --base "
            f"{shlex.quote(default_branch)} --head {head} --title {shlex.quote(title)} {text}")  # fmt: skip
