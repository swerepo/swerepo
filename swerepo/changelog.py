"""Changelog fragments, opt-in (ADR-20261207-7a95, change E; review P11-D06): each pull request adds a file to
`changelog.d/` instead of editing `CHANGELOG.md`, so two pull requests never edit the same lines, and `swerepo
changelog release <version>` compiles them into a Keep a Changelog section. No towncrier: twenty lines of code, and no
second place to configure."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path

from packaging.version import InvalidVersion, Version

from swerepo.adr import slug
from swerepo.blocks import inside

FOLDER = "changelog.d"
README = "README.md"  # what the folder is for; kept, so git keeps the folder (P11-D06 point 2)
CHANGELOG = "CHANGELOG.md"
# Keep a Changelog's sections, in its order
TYPES = ("added", "changed", "deprecated", "removed", "fixed", "security")
_FRAGMENT = re.compile(r"^\d{8}-[a-z0-9-]+\.(?P<type>" + "|".join(TYPES) + r")\.md$")
_UNRELEASED = re.compile(r"^## \[Unreleased\][ \t]*$", re.MULTILINE | re.IGNORECASE)
_HEADING = re.compile(r"^## ", re.MULTILINE)
_SUBHEADING = re.compile(r"^### (?P<name>.+?)\s*$")


class ChangelogError(Exception):
    """A fragment or a release that can't be written; the message says why."""


def fragment_type(name: str) -> str | None:
    """The type of a fragment file named as `new_fragment` names them, or None for anything else (the README)."""
    match = _FRAGMENT.fullmatch(name)
    return match["type"] if match else None


def new_fragment(root: Path, line: str, kind: str, *, today: datetime.date | None = None) -> Path:
    """Write `changelog.d/YYYYMMDD-<slug>.<type>.md` holding `line`, never replacing a file: `-2`, `-3` on a clash."""
    text = " ".join(line.split())
    if not text:
        raise ChangelogError("the changelog line is empty")
    if kind not in TYPES:
        raise ChangelogError(f"--type: one of {', '.join(TYPES)}")
    root = root.resolve()  # inside() compares resolved paths (review P11-F07)
    folder = root / FOLDER
    if not inside(root, folder):  # a broken link too, which exists() calls missing
        raise ChangelogError(f"{FOLDER}/ leads out of the repository")
    if folder.is_symlink() and not folder.exists():
        raise ChangelogError(f"{FOLDER}/ is a broken link")
    folder.mkdir(exist_ok=True)
    stem = f"{(today or datetime.date.today()).strftime('%Y%m%d')}-{slug(text, fallback='change')}"
    for number in range(1, 1000):
        path = folder / (f"{stem}.{kind}.md" if number == 1 else f"{stem}-{number}.{kind}.md")
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except FileExistsError:
            continue
        return path
    raise ChangelogError(f"too many fragments named {stem}")  # pragma: no cover


@dataclass
class Release:
    version: str
    section: str  # the new `## [<version>] - <date>` section
    changelog: str  # CHANGELOG.md as it will read
    fragments: list[Path]  # the files the release removes
    # each file's bytes as `release` read them: `write_release` refuses when one changed since (Copilot on PR #46)
    read: dict[Path, bytes] = field(default_factory=dict)


def _bullet(line: str) -> str:
    line = line.strip()
    return line if line.startswith(("- ", "* ")) else f"- {line}"


def release(root: Path, version: str, *, today: datetime.date | None = None) -> Release:
    """What `changelog release` writes (review P11-D06 point 4): every fragment, and the lines already under
    `## [Unreleased]`, in a new section under it, which stays, empty. Refused for a version `packaging` can't read,
    a section that exists already, or nothing to release."""
    try:
        Version(version)
    except InvalidVersion as error:
        raise ChangelogError(f"{version!r} isn't a version") from error
    root = root.resolve()  # inside() compares resolved paths (review P11-F07)
    path = root / CHANGELOG
    if not inside(root, path):
        raise ChangelogError(f"{CHANGELOG} leads out of the repository")
    try:
        original = path.read_bytes()
    except FileNotFoundError as error:
        raise ChangelogError(f"no {CHANGELOG}: swerepo init --only docs writes one") from error
    read = {path: original}
    exact = original.decode("utf-8")  # its line endings as they are, as read_exact gives them
    crlf = "\r\n" in exact  # kept as it is: the new section gets the file's own line endings (P11-F07)
    text = exact.replace("\r\n", "\n")
    if re.search(rf"^## \[{re.escape(version)}\]", text, re.MULTILINE):
        raise ChangelogError(f"{CHANGELOG} already has a section for {version}")
    unreleased = _UNRELEASED.search(text)
    if unreleased is None:
        raise ChangelogError(f"{CHANGELOG} has no ## [Unreleased] heading")
    start = unreleased.end()
    after = _HEADING.search(text, start)
    end = after.start() if after else len(text)
    sections: dict[str, list[str]] = {kind: [] for kind in TYPES}
    loose: list[str] = []
    current: str | None = None
    for line in text[start:end].splitlines():
        heading = _SUBHEADING.match(line)
        if heading:
            name = heading["name"].lower()
            current = name if name in sections else None
            if current is None:
                loose.append(line)
        else:  # blank lines too: a paragraph break or a code example's stays (Copilot on PR #46)
            (sections[current] if current else loose).append(line.rstrip())
    folder = root / FOLDER
    fragments = sorted(p for p in folder.glob("*.md") if fragment_type(p.name)) if folder.is_dir() else []
    for fragment in fragments:
        if not inside(root, fragment):
            raise ChangelogError(f"{FOLDER}/{fragment.name} leads out of the repository")
        kind = fragment_type(fragment.name) or "changed"
        content = fragment.read_bytes()
        read[fragment] = content
        lines = content.decode("utf-8").splitlines()
        sections[kind] = [*_trimmed(sections[kind]), *(_bullet(line) for line in lines if line.strip())]
    loose = _trimmed(loose)
    sections = {kind: _trimmed(lines) for kind, lines in sections.items()}
    if not loose and not any(sections.values()):
        raise ChangelogError(f"nothing to release: no fragments in {FOLDER}/ and nothing under ## [Unreleased]")
    date = (today or datetime.date.today()).isoformat()
    parts = [f"## [{version}] - {date}", *(["", *loose] if loose else [])]
    for kind in TYPES:
        if sections[kind]:
            parts += ["", f"### {kind.capitalize()}", "", *sections[kind]]
    section = "\n".join(parts) + "\n"
    changelog = text[:start] + "\n\n" + section + ("\n" + text[end:] if after else "")
    if crlf:
        changelog = changelog.replace("\n", "\r\n")
    return Release(version, section, changelog, fragments, read)


def _trimmed(lines: list[str]) -> list[str]:
    """Without the blank lines at either end: the section's own spacing is SWERepo's, the lines between are kept."""
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def write_release(root: Path, found: Release) -> None:
    """Write the release into CHANGELOG.md and remove its fragments; the folder's README stays. Refused, with
    nothing written, when CHANGELOG.md or a fragment changed or went since `release` read it: an edit made meanwhile
    is never overwritten or deleted (Copilot on PR #46)."""
    path = root.resolve() / CHANGELOG
    for file, content in found.read.items():
        try:
            now = file.read_bytes()
        except OSError:
            now = None
        if now != content:
            name = CHANGELOG if file == path else f"{FOLDER}/{file.name}"
            raise ChangelogError(f"{name} changed since the release was prepared: run changelog release again")
    path.write_text(found.changelog, encoding="utf-8", newline="")
    for fragment in found.fragments:
        fragment.unlink()
