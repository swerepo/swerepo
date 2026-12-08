"""Copilot's review of PR #46 (Phase 11): one test or more per finding."""

import datetime
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo.changelog import ChangelogError, release, write_release
from swerepo.check import run_check, workflow_jobs
from swerepo.cli import app
from swerepo.init import apply, make_plan

WORKFLOW = ".github/workflows/swerepo-ci.yml"
UV = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
TEST = "def test_it():\n    assert True\n"


# --- ci-ok knows the macOS jobs by name, not by the `test-macos-` prefix ------------------------------------------


def _step(text: str) -> str:
    script = text.split("\n  ci-ok:\n", 1)[1].split("        run: |\n", 1)[1]
    lines = []
    for line in script.splitlines():
        if line and not line.startswith("          "):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def _passes(script: str, results: dict[str, str], event: str) -> bool:
    needs = json.dumps({job: {"result": result, "outputs": {}} for job, result in results.items()})
    env = {**os.environ, "NEEDS": needs, "EVENT": event, "PRIVATE": "true"}
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, check=False).returncode == 0


@pytest.mark.parametrize("root_project", [True, False])
def test_a_listed_macos_folders_linux_job_is_not_taken_for_a_macos_job(tmp_path: Path, root_project: bool):
    assert shutil.which("bash") and shutil.which("jq")
    files = {"macos/tool/pyproject.toml": UV.format(name="tool"), "macos/tool/uv.lock": "version = 1\n",
             "macos/tool/tests/test_t.py": TEST}  # fmt: skip
    if root_project:
        files |= {"pyproject.toml": UV.format(name="x"), "uv.lock": "version = 1\n", "tests/test_x.py": TEST}
    root = make(git_init(tmp_path / "repo"), files)
    apply(make_plan(root, only=["ci"], hosts=[], projects=["macos/tool"]), root)
    text = (root / WORKFLOW).read_text()
    jobs = [j for j in workflow_jobs(text) if j != "ci-ok"]
    macos = {"test-macos"} if root_project else {"test-macos-macos-tool"}
    assert "test-macos-tool" in jobs and macos <= set(jobs)  # the Linux test job only looks like a macOS one
    by_design = {"governance": "pull_request", "copilot-review": "pull_request", "dependency-review": None}
    script = _step(text)
    for event in ("pull_request", "push"):
        good = {}
        for job in jobs:
            if job in macos:
                good[job] = "success" if event == "push" else "skipped"
            elif job in by_design:  # dependency-review: off on a private repository
                good[job] = "success" if by_design[job] == event else "skipped"
            else:
                good[job] = "success"
        assert _passes(script, good, event), (event, good)
        assert not _passes(script, {**good, "test-macos-tool": "skipped"}, event)  # it must run, on both events


# --- progress: --path and --scope before `new` count ---------------------------------------------------------------


def test_progress_options_before_new_are_used_not_dropped(tmp_path: Path, monkeypatch):
    here, there = git_init(tmp_path / "here"), git_init(tmp_path / "there")
    for root in (here, there):
        apply(make_plan(root, only=["docs"], hosts=[]), root)
    monkeypatch.chdir(here)
    done = CliRunner().invoke(app, ["progress", "--path", str(there), "new", "In there"])
    assert done.exit_code == 0, done.output
    assert list((there / "docs/progress").glob("*-in-there.md")) and not list((here / "docs/progress").glob("*-in-*"))
    twice = CliRunner().invoke(app, ["progress", "--path", str(there), "new", "X", "--path", str(here)])
    assert twice.exit_code == 2 and "--path given twice" in twice.output
    count = CliRunner().invoke(app, ["progress", "-n", "5", "new", "X", "--path", str(there)])
    assert count.exit_code == 2


# --- changelog release: a stale release is refused; blank lines stay -----------------------------------------------


def _fragments(root: Path) -> Path:
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n")
    (root / "changelog.d").mkdir()
    fragment = root / "changelog.d/20261208-a.added.md"
    fragment.write_text("A\n")
    return fragment


def test_a_release_prepared_before_an_edit_is_refused_and_writes_nothing(tmp_path: Path):
    fragment = _fragments(tmp_path)
    found = release(tmp_path, "1.0.0")
    fragment.write_text("A, reworded\n")  # another agent edits it meanwhile
    with pytest.raises(ChangelogError, match="changelog.d/20261208-a.added.md changed since"):
        write_release(tmp_path, found)
    assert fragment.read_text() == "A, reworded\n" and "1.0.0" not in (tmp_path / "CHANGELOG.md").read_text()
    found = release(tmp_path, "1.0.0")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n\n- Edited by hand.\n")
    with pytest.raises(ChangelogError, match="CHANGELOG.md changed since"):
        write_release(tmp_path, found)
    assert fragment.exists()
    write_release(tmp_path, release(tmp_path, "1.0.0"))  # prepared again: written
    assert "- Edited by hand." in (tmp_path / "CHANGELOG.md").read_text() and not fragment.exists()


def test_blank_lines_inside_unreleased_sections_stay(tmp_path: Path):
    text = ("# Changelog\n\n## [Unreleased]\n\n### Changed\n\nFirst paragraph.\n\nSecond paragraph.\n\n"
            "```\nline one\n\nline three\n```\n\n## [0.1.0] - 2026-01-01\n")  # fmt: skip
    (tmp_path / "CHANGELOG.md").write_text(text)
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d/20261208-b.changed.md").write_text("From a fragment\n")
    section = release(tmp_path, "0.2.0", today=datetime.date(2026, 12, 8)).section
    assert "### Changed\n\nFirst paragraph.\n\nSecond paragraph.\n\n```\nline one\n\nline three\n```\n" in section
    assert section.endswith("```\n- From a fragment\n")


# --- progress new: a link to nothing takes its name ----------------------------------------------------------------


def test_a_dangling_link_takes_the_entrys_name(tmp_path: Path):
    root = git_init(tmp_path / "repo")
    apply(make_plan(root, only=["docs"], hosts=[]), root)
    today = datetime.date.today().strftime("%Y%m%d")
    (root / f"docs/progress/{today}-title.md").symlink_to(root / "nowhere.md")
    done = CliRunner().invoke(app, ["progress", "new", "Title", "--path", str(root)])
    assert done.exit_code == 0, done.output
    assert (root / f"docs/progress/{today}-title-2.md").is_file()


# --- pr.changelog: only a version's new section makes a release ----------------------------------------------------


def test_a_bracketed_heading_that_isnt_a_version_is_no_release(tmp_path: Path):
    root = git_init(tmp_path / "repo")
    apply(make_plan(root, only=["docs"], hosts=[], changelog_fragments=True), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    make(root, {"app.py": "X = 1\n", "docs/progress/20261208-x.md": "# X\n"})
    changelog = root / "CHANGELOG.md"
    base = changelog.read_text()
    changelog.write_text(base.replace("## [Unreleased]\n", "## [Unreleased]\n\n## [Notes]\n"))
    found = {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}
    assert found["pr.changelog"].status == "missing"
    changelog.write_text(base.replace("## [Unreleased]\n", "## [Unreleased]\n\n## [1.0.0] - 2026-12-08\n"))
    found = {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}
    assert found["pr.changelog"].status == "ok"
