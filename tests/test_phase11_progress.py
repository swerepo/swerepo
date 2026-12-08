"""`swerepo progress new` and word-boundary file names (ADR-20261207-7a95, change D; review P11-D08)."""

import datetime
from pathlib import Path

import pytest
from repo_helpers import git, git_init, make
from typer.testing import CliRunner

from swerepo.adr import new_adr, slug
from swerepo.cli import app
from swerepo.progress import ProgressError, new_entry

DAY = datetime.date(2026, 12, 8)
LONG = "Add the orders API: idempotent retries for payments that time out, and more"
ORDERS = "services/orders"


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Use uv!", "use-uv"),
        (LONG, "add-the-orders-api-idempotent-retries-for-payments-that-time"),  # not "-that-time-o"
        ("a" * 80, "a" * 60),  # one word longer than the limit is cut at it
        ("x " + "b" * 70, "x"),
        ("word " * 12, "word-word-word-word-word-word-word-word-word-word-word-word"),  # 59: whole
    ],
)
def test_slug_cuts_after_a_whole_word(title: str, expected: str):
    assert slug(title) == expected and len(slug(title)) <= 60


def test_a_new_adr_ends_on_a_whole_word(tmp_path: Path):
    created = new_adr(tmp_path, "v0.3 is Phase 10 and the trial findings; Phases 11 and 12 move to v0.4", today=DAY)
    assert created.name.endswith("-v0-3-is-phase-10-and-the-trial-findings-phases-11-and-12.md")


def test_new_entry_fills_the_branch_and_never_replaces_a_file(tmp_path: Path):
    (tmp_path / "docs/progress").mkdir(parents=True)
    first = new_entry(tmp_path, "docs/progress", LONG, branch="feature/orders", today=DAY)
    assert first.name == "20261208-add-the-orders-api-idempotent-retries-for-payments-that-time.md"
    text = first.read_text()
    assert text.startswith(f"# 2026-12-08 · {LONG}\n\n**Branch:** `feature/orders`\n")
    assert "## Done" in text and "## Next" in text
    second = new_entry(tmp_path, "docs/progress", LONG, branch=None, today=DAY)
    assert second.name == first.name.replace(".md", "-2.md")
    assert "**Branch:** (branch name)" in second.read_text() and first.read_text() == text


def test_new_entry_refuses_what_it_cant_write(tmp_path: Path):
    with pytest.raises(ProgressError, match="empty"):
        new_entry(tmp_path, "docs/progress", "  ", branch=None)
    with pytest.raises(ProgressError, match="swerepo init --only docs"):
        new_entry(tmp_path, "docs/progress", "Title", branch=None)  # no docs/ at all
    (tmp_path / "docs").mkdir()
    assert new_entry(tmp_path, "docs/progress", "Title", branch=None, today=DAY).name == "20261208-title.md"
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (tmp_path / "linked").symlink_to(outside)
    with pytest.raises(ProgressError, match="leads out of the repository"):
        new_entry(tmp_path, "linked", "Title", branch=None)
    assert list(outside.iterdir()) == []


def test_progress_new_names_the_branch_only_on_a_feature_branch(tmp_path: Path):
    root = git_init(tmp_path / "repo")
    make(root, {"docs/progress/.keep": ""})
    done = _cli("progress", "new", "First change", "--path", str(root))
    assert done.exit_code == 0, done.output
    assert "You're on main: fill in its Branch line" in done.output
    (entry,) = [p for p in (root / "docs/progress").glob("*-first-change.md")]
    assert "**Branch:** (branch name)" in entry.read_text()
    git(root, "checkout", "-q", "-b", "feature/x")
    done = _cli("progress", "new", "Second change", "--path", str(root))
    assert done.exit_code == 0 and "fill in" not in done.output
    (entry,) = [p for p in (root / "docs/progress").glob("*-second-change.md")]
    assert "**Branch:** `feature/x`" in entry.read_text()
    shown = _cli("progress", "--path", str(root), "-n", "1")  # the report is unchanged
    assert shown.exit_code == 0 and "## Latest entries in docs/progress/" in shown.output


def test_progress_new_follows_an_adopted_folder_and_a_services_own(tmp_path: Path):
    root = git_init(tmp_path / "shop")
    pyproject = '[project]\nname = "{}"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n'
    make(root, {"pyproject.toml": pyproject.format("shop"), f"{ORDERS}/pyproject.toml": pyproject.format("orders")})
    done = _cli("init", "--path", str(root), "--only", "docs", "--projects", ORDERS, "--service-docs", "--yes")
    assert done.exit_code == 0, done.output
    git(root, "checkout", "-q", "-b", "orders/refunds")
    done = _cli("progress", "new", "Refunds", "--scope", ORDERS, "--path", str(root))
    assert done.exit_code == 0, done.output
    assert [p.name for p in (root / ORDERS / "docs/progress").glob("*-refunds.md")]
    assert not list((root / "docs/progress").glob("*-refunds.md"))
    assert _cli("progress", "new", "X", "--scope", "services/unknown", "--path", str(root)).exit_code == 2
    state = (root / ".swerepo.toml").read_text()
    (root / "doc/log").mkdir(parents=True)
    (root / ".swerepo.toml").write_text(state + '\n[adopted]\nprogress_dir = "doc/log"\n')
    done = _cli("progress", "new", "Adopted", "--path", str(root))
    assert done.exit_code == 0, done.output
    assert [p.name for p in (root / "doc/log").glob("*-adopted.md")]
