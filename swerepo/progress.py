"""`swerepo progress`: Now, Next and the latest progress entries, for people and agents (spec §6.5).

`swerepo progress` is read-only. `docs/PROGRESS.md` holds Now and Next; `docs/progress/` (or `[adopted]
progress_dir`) holds one entry per pull request, named `YYYYMMDD-<slug>.md`, so the newest sort last by name.
`swerepo progress new` writes a new entry with that name (ADR-20261207-7a95, change D).
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

from swerepo import standard
from swerepo.adr import slug
from swerepo.blocks import inside
from swerepo.render import TemplateStore

NEW_ENTRY_TEMPLATE = "docs/progress-new"
NO_BRANCH = "(branch name)"


class ProgressError(ValueError):
    """A progress file or entry that leads out of the repository: never read (review: Copilot on PR #41)."""


_SECTION = re.compile(r"^##\s+(?P<name>.+?)\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def sections(text: str, names: tuple[str, ...] = ("Now", "Next")) -> list[tuple[str, str]]:
    """The `## <name>` sections of a Markdown text, in file order, each up to the next `## ` heading."""
    found: list[tuple[str, str]] = []
    current: str | None = None
    lines: list[str] = []
    fence: str | None = None
    for line in re.split(r"\r\n|\r|\n", text):
        opening = _FENCE.match(line)
        rest = line[opening.end() :] if opening else ""
        was_fenced = fence is not None
        if opening and fence is None and not (opening[1][0] == "`" and "`" in rest):
            fence = opening[1]  # CommonMark, as fingerprint.find_block: a backtick fence's info has no backticks
        elif (
            opening and fence and opening[1][0] == fence[0] and len(opening[1]) >= len(fence) and not rest.strip(" \t")
        ):
            fence = None  # a closing fence: the same character, at least as long, then only spaces or tabs
        heading = None if was_fenced or fence is not None else _SECTION.match(line)
        if heading is None:
            if current is not None:
                lines.append(line)
            continue
        if current is not None:
            found.append((current, "\n".join(lines).strip()))
        current, lines = (heading["name"] if heading["name"] in names else None), []
    if current is not None:
        found.append((current, "\n".join(lines).strip()))
    return found


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def latest_entries(folder: Path, count: int) -> list[Path]:
    if count <= 0 or not folder.is_dir():
        return []
    entries = sorted(p for p in folder.glob("*.md") if p.is_file())
    return list(reversed(entries[-count:]))


def report(root: Path, *, progress_dir: str | None = None, count: int = 3, progress_file: str | None = None) -> str:
    """The text `swerepo progress` prints. `progress_file` and `progress_dir`: a listed service's own, with `--scope`
    (ADR-20261207-b1dd); the root's by default. Raises ProgressError, reading nothing, when the file, the folder or a
    chosen entry leads out of the repository, through a link of its own or of a folder."""
    out: list[str] = []
    root = root.resolve()
    name_shown = progress_file or standard.PROGRESS_FILE
    file = root / name_shown
    folder = progress_dir or standard.PROGRESS_DIR
    for name in (name_shown, folder):  # never read out of the repository (review P10-T11)
        if not inside(root, root / name):
            raise ProgressError(f"{name} leads out of the repository")
    entries = latest_entries(root / folder, count)
    for entry in entries:  # an entry linked out of it, too (Copilot on PR #41): checked before any is read
        if not inside(root, entry):
            raise ProgressError(f"{folder}/{entry.name} leads out of the repository")
    text = _read(file) if file.is_file() else None
    if text is not None:
        for name, body in sections(text):
            out += [f"## {name}", "", body or "(empty)", ""]
    elif file.is_file():
        out += [f"({name_shown} can't be read)", ""]
    else:
        out += [f"({name_shown} is missing: swerepo init --only docs creates it)", ""]
    if entries:
        out += [f"## Latest entries in {folder}/", ""]
        for entry in entries:
            body = _read(entry)
            out += [f"### {entry.name}", "", body.strip() if body is not None else "(can't be read)", ""]
    else:
        out += [f"(no entries in {folder}/ yet)", ""]
    return "\n".join(out).rstrip() + "\n"


def entry_name(folder: Path, title: str, day: datetime.date) -> str:
    """`YYYYMMDD-<slug>.md`, with `-2`, `-3` … before `.md` when the name is taken in `folder`."""
    stem = f"{day:%Y%m%d}-{slug(title, fallback='change')}"
    name, number = f"{stem}.md", 2
    while (folder / name).exists() or (folder / name).is_symlink():  # a link to nothing takes the name too (PR #46)
        name, number = f"{stem}-{number}.md", number + 1
    return name


def new_entry(
    root: Path,
    folder: str,
    title: str,
    *,
    branch: str | None,
    today: datetime.date | None = None,
    store: TemplateStore | None = None,
) -> Path:
    """Write a new progress entry in `folder` (repository-relative) from `docs/progress-new`, never replacing a file.
    `branch`: the branch it belongs to, or None to leave the line for the person to fill in. Raises ProgressError
    when the title is empty, the folder is missing, or it leads out of the repository."""
    root = root.resolve()
    title = " ".join(title.split())
    if not title:
        raise ProgressError("the title is empty")
    target_folder = root / folder
    if not inside(root, target_folder):
        raise ProgressError(f"{folder} leads out of the repository")
    if not target_folder.is_dir():
        if not target_folder.parent.is_dir():  # the entries folder alone is made: a service's first entry
            raise ProgressError(f"{folder}/ doesn't exist (swerepo init --only docs creates it)")
        try:
            target_folder.mkdir()
        except OSError as error:
            raise ProgressError(f"{folder}/: can't create it ({error.strerror or type(error).__name__})") from error
    day = today or datetime.date.today()
    template = (store or TemplateStore()).latest(*NEW_ENTRY_TEMPLATE.split("/"))
    text = template.render(
        {"date": f"{day:%Y-%m-%d}", "title": title, "branch": f"`{branch}`" if branch else NO_BRANCH}
    )
    for _ in range(100):  # a name taken between the check and the write: the next one
        target = target_folder / entry_name(target_folder, title, day)
        try:
            with target.open("x", encoding="utf-8", newline="") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        except OSError as error:
            why = error.strerror or type(error).__name__  # never the absolute path
            raise ProgressError(f"{folder}/{target.name}: can't write it ({why})") from error
        return target
    raise ProgressError("couldn't find a free name")  # pragma: no cover
