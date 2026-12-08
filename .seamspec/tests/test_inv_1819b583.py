"""Rule: `swerepo progress new "Title"` writes this pull request's progress entry and never replaces one
(ADR-20261207-7a95, change D; SWEREPO-SPEC §6.5): `docs/progress/YYYYMMDD-<slug>.md` with today's date, the title on
its first line, and the current branch on its `**Branch:**` line; the same title again the same day gives `-2`,
leaving the first file byte for byte; a long title is cut after the last whole word that fits in 60 characters, never
mid-word; an empty title exits 1 and writes nothing."""

import datetime
import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t",
       "-c", "user.email=t@example.com"]  # fmt: skip
BRANCH = "feature/poetry-ci"
# its words joined by `-` run to 93 characters, and the 60th and 61st fall inside "uv": a plain cut at 60 would end
# in "-through-u"; the whole-word cut ends at "-through"
LONG = "Poetry and pip projects get continuous integration through uv with pinned versions everywhere"


def _new(root: Path, title: str):
    return CliRunner().invoke(app, ["progress", "new", title, "--path", str(root)])


def _files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and ".git" not in p.parts
    }


def _days() -> set[str]:
    """Today, and yesterday too, so a run across midnight still matches the date the entry was written on."""
    today = datetime.date.today()
    return {d.strftime("%Y%m%d") for d in (today - datetime.timedelta(days=1), today)}


def _written(root: Path, before: dict[str, bytes]) -> Path:
    new = sorted(set(_files(root)) - set(before))
    assert len(new) == 1, new
    return root / new[0]


def test_progress_new_writes_a_dated_entry_and_never_replaces_one(tmp_path: Path):
    root = tmp_path / "app"
    (root / "docs/progress").mkdir(parents=True)
    (root / "docs/PROGRESS.md").write_text("# Progress\n")
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    subprocess.run([*GIT, "-C", str(root), "checkout", "-q", "-b", BRANCH], check=True)

    before = _files(root)
    done = _new(root, "Poetry projects get CI")
    assert done.exit_code == 0, done.output
    first = _written(root, before)
    day, _, rest = first.name.partition("-")
    assert first.parent == root / "docs/progress" and day in _days() and rest == "poetry-projects-get-ci.md"
    lines = first.read_text().splitlines()
    assert "Poetry projects get CI" in lines[0]
    branch_lines = [line for line in lines if line.startswith("**Branch:**")]
    assert len(branch_lines) == 1 and BRANCH in branch_lines[0]
    original = first.read_bytes()

    before = _files(root)
    again = _new(root, "Poetry projects get CI")
    assert again.exit_code == 0, again.output
    second = _written(root, before)
    second_day, _, second_rest = second.name.partition("-")
    assert second_day in _days() and second_rest == "poetry-projects-get-ci-2.md"
    assert first.read_bytes() == original  # byte for byte

    words = re.findall(r"[a-z0-9]+", LONG.lower())
    joined = "-".join(words)
    assert len(joined) > 60 and joined[59].isalnum() and joined[60].isalnum()  # the 60-character mark is mid-word
    fits = max(n for n in range(1, len(words) + 1) if len("-".join(words[:n])) <= 60)
    before = _files(root)
    assert _new(root, LONG).exit_code == 0
    slug = _written(root, before).name.split("-", 1)[1].removesuffix(".md")
    assert slug == "-".join(words[:fits])  # every whole word that fits, and no part of the next

    before = _files(root)
    assert _new(root, "   ").exit_code == 1
    assert _files(root) == before
