"""Rule: `swerepo progress new "Title"` writes this pull request's progress entry and never replaces one
(ADR-20261207-7a95, change D; SWEREPO-SPEC §6.5): `docs/progress/YYYYMMDD-<slug>.md` with today's date, the title,
and the current branch on its Branch line; the same title again the same day gives `-2`, leaving the first file as
it was; a long title is cut at a word boundary (at most 60 characters, never mid-word); an empty title exits 1 and
writes nothing."""

import datetime
import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t",
       "-c", "user.email=t@example.com"]  # fmt: skip


def _new(root: Path, title: str):
    return CliRunner().invoke(app, ["progress", "new", title, "--path", str(root)])


def _files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and ".git" not in p.parts
    }


def test_progress_new_writes_a_dated_entry_and_never_replaces_one(tmp_path: Path):
    root = tmp_path / "app"
    (root / "docs/progress").mkdir(parents=True)
    (root / "docs/PROGRESS.md").write_text("# Progress\n")
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    subprocess.run([*GIT, "-C", str(root), "checkout", "-q", "-b", "feature/poetry-ci"], check=True)
    today = datetime.date.today().strftime("%Y%m%d")

    done = _new(root, "Poetry projects get CI")
    assert done.exit_code == 0, done.output
    first = root / f"docs/progress/{today}-poetry-projects-get-ci.md"
    text = first.read_text()
    assert "Poetry projects get CI" in text.splitlines()[0] and "`feature/poetry-ci`" in text
    again = _new(root, "Poetry projects get CI")
    assert again.exit_code == 0 and first.read_text() == text
    assert (root / f"docs/progress/{today}-poetry-projects-get-ci-2.md").is_file()

    long = "Monorepos without a root project get each service's jobs and a required ci-ok check again"
    assert _new(root, long).exit_code == 0
    name = max((p.name for p in (root / "docs/progress").iterdir()), key=len)
    slug = name.removeprefix(f"{today}-").removesuffix(".md")
    assert len(slug) <= 60 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug)
    words = re.findall(r"[a-z0-9]+", long.lower())
    assert slug.split("-") == words[: len(slug.split("-"))]  # whole words only

    before = _files(root)
    assert _new(root, "   ").exit_code == 1
    assert _files(root) == before
