"""Changelog fragments, opt-in (ADR-20261207-7a95, change E; review P11-D06)."""

import datetime
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo.changelog import ChangelogError, new_fragment, release, write_release
from swerepo.check import run_check
from swerepo.cli import app
from swerepo.init import UsageError, apply, make_plan
from swerepo.render import TemplateStore

DAY = datetime.date(2026, 12, 7)
CHANGELOG = "# Changelog\n\n## [Unreleased]\n\n## [0.3.0] - 2026-12-01\n\n### Added\n\n- Before.\n"
UNRELEASED = re.compile(r"^##\s*\[Unreleased\]", re.IGNORECASE | re.MULTILINE)  # hygiene/changelog@1's test


def test_a_fragment_is_named_by_date_line_and_type_and_never_replaced(tmp_path: Path):
    first = new_fragment(tmp_path, "Poetry projects get CI", "added", today=DAY)
    assert first.relative_to(tmp_path).as_posix() == "changelog.d/20261207-poetry-projects-get-ci.added.md"
    assert first.read_text() == "Poetry projects get CI\n"
    again = new_fragment(tmp_path, "Poetry projects get CI", "added", today=DAY)
    assert (
        again.name == "20261207-poetry-projects-get-ci-2.added.md" and first.read_text() == "Poetry projects get CI\n"
    )
    with pytest.raises(ChangelogError, match="--type"):
        new_fragment(tmp_path, "x", "improved", today=DAY)
    with pytest.raises(ChangelogError, match="empty"):
        new_fragment(tmp_path, "  ", "fixed", today=DAY)


def test_a_release_compiles_fragments_in_keep_a_changelogs_order(tmp_path: Path):
    by_hand = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- By hand.\n")
    make(tmp_path, {"CHANGELOG.md": by_hand, "changelog.d/README.md": "# Changelog fragments\n"})
    new_fragment(tmp_path, "Rootless monorepos get CI", "added", today=DAY)
    new_fragment(tmp_path, "A slug cut mid-word", "fixed", today=DAY)
    new_fragment(tmp_path, "Python 3.8", "removed", today=DAY)
    found = release(tmp_path, "0.4.0", today=DAY)
    assert found.section == (
        "## [0.4.0] - 2026-12-07\n\n### Added\n\n- Rootless monorepos get CI\n\n### Removed\n\n- Python 3.8\n\n"
        "### Fixed\n\n- By hand.\n- A slug cut mid-word\n"
    )
    assert (tmp_path / "CHANGELOG.md").read_text().count("0.4.0") == 0  # nothing written yet (--dry-run)
    write_release(tmp_path, found)
    text = (tmp_path / "CHANGELOG.md").read_text()
    assert text.startswith("# Changelog\n\n## [Unreleased]\n\n## [0.4.0] - 2026-12-07\n")
    assert text.endswith("## [0.3.0] - 2026-12-01\n\n### Added\n\n- Before.\n") and UNRELEASED.search(text)
    assert sorted(p.name for p in (tmp_path / "changelog.d").iterdir()) == ["README.md"]  # the folder stays


@pytest.mark.parametrize(
    ("version", "changelog", "why"),
    [
        ("not-a-version", CHANGELOG, "isn't a version"),
        ("0.3.0", CHANGELOG, "already has a section for 0.3.0"),
        ("0.4.0", CHANGELOG, "nothing to release"),
        ("0.4.0", "# Changelog\n", "no ## [Unreleased]"),
    ],
)
def test_a_release_that_cant_be_made_is_refused(tmp_path: Path, version: str, changelog: str, why: str):
    make(tmp_path, {"CHANGELOG.md": changelog})
    with pytest.raises(ChangelogError, match=re.escape(why)):
        release(tmp_path, version)


def test_the_commands_write_a_fragment_and_a_release(tmp_path: Path):
    root = make(git_init(tmp_path / "repo"), {"CHANGELOG.md": CHANGELOG})
    done = CliRunner().invoke(app, ["changelog", "new", "--path", str(root), "Type checks", "--type", "added"])
    assert done.exit_code == 0 and "Created changelog.d/" in done.output, done.output
    wrong = CliRunner().invoke(app, ["changelog", "new", "--path", str(root), "x", "--type", "nope"])
    assert wrong.exit_code == 2
    shown = CliRunner().invoke(app, ["changelog", "release", "--path", str(root), "0.4.0", "--dry-run"])
    assert shown.exit_code == 0 and "### Added\n\n- Type checks" in shown.output
    assert "0.4.0" not in (root / "CHANGELOG.md").read_text()
    done = CliRunner().invoke(app, ["changelog", "release", "--path", str(root), "0.4.0"])
    assert done.exit_code == 0 and "## [0.4.0]" in (root / "CHANGELOG.md").read_text()
    again = CliRunner().invoke(app, ["changelog", "release", "--path", str(root), "0.4.0"])
    assert again.exit_code == 2 and "already has a section" in again.output


def test_init_turns_fragments_on_and_needs_the_docs_component(tmp_path: Path):
    root = git_init(tmp_path / "repo")
    apply(make_plan(root, only=["docs"], hosts=[], changelog_fragments=True), root)
    assert tomllib.loads((root / ".swerepo.toml").read_text())["docs"]["changelog"] == "fragments"
    assert "swerepo changelog new" in (root / "changelog.d/README.md").read_text()
    assert UNRELEASED.search((root / "CHANGELOG.md").read_text())  # hygiene/changelog@1 still passes (P11-D06)
    with pytest.raises(UsageError, match="docs component"):
        make_plan(root, only=["ci"], hosts=[], changelog_fragments=True)
    runbook = TemplateStore().latest("agents", "prepare-pr")
    apply(make_plan(root, only=["agents"], hosts=[]), root)
    assert runbook.version >= 6  # @6 brought the fragments' wording
    assert "swerepo changelog new" in (root / "docs/agents/prepare-pr.md").read_text()


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def _feature(tmp_path: Path, fragments: bool = True) -> Path:
    root = git_init(tmp_path / "repo")
    apply(make_plan(root, only=["docs"], hosts=[], changelog_fragments=fragments), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    make(root, {"app.py": "X = 1\n", "docs/progress/20261207-x.md": "# X\n"})
    return root


def test_with_fragments_on_a_pull_request_adds_one(tmp_path: Path):
    root = _feature(tmp_path)
    found = _pr(root)["pr.changelog"]
    assert found.status == "missing" and "swerepo changelog new" in (found.fix or "")
    new_fragment(root, "X is one", "changed")
    assert _pr(root)["pr.changelog"].status == "ok"


def test_no_fragment_with_the_trailer_or_in_the_release_pull_request(tmp_path: Path):
    root = _feature(tmp_path)
    commit(root, "Tidy\n\nChangelog: none")
    assert _pr(root)["pr.changelog"].status == "ok"
    root = _feature(tmp_path / "release")
    changelog = root / "CHANGELOG.md"
    changelog.write_text(changelog.read_text().replace("## [Unreleased]\n", "## [Unreleased]\n\n## [1.0.0] - x\n"))
    assert _pr(root)["pr.changelog"].status == "ok"


def test_without_fragments_there_is_no_changelog_rule(tmp_path: Path):
    assert "pr.changelog" not in _pr(_feature(tmp_path, fragments=False))
