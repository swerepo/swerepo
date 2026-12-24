"""Phase 12's questions in a terminal and `swerepo add service` (ADR-20261208-4d3b, change F points 18 to 24 and
change I; review P12-D18 to P12-D21)."""

import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from test_phase12_start import staged  # noqa: F401 (the fixture)
from typer.testing import CliRunner

from swerepo import branches, cli, start
from swerepo.cli import app
from swerepo.state import State, StateError

ONLY = ["--only", "docs,agents,ci", "--editors", "none"]


def _state(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text())


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)


def test_the_menu_starts_a_monorepo_and_prints_the_command_it_equals(tmp_path, staged, terminal):  # noqa: F811
    root = tmp_path / "shop"
    root.mkdir()
    # the last Enter before "Apply?": yes to the observability guide (ADR-20261223-8c26)
    answers = "\n".join(["2", "", "orders", "", "pay", "go", "", "", "", "", "y"]) + "\n"
    done = CliRunner().invoke(app, ["init", "--path", str(root), *ONLY], input=answers)
    assert done.exit_code == 0, done.output
    equals = "swerepo init --start services/orders=python --start services/pay=go --go-module shop --service-docs"
    assert "usually the repository's address without https://, such as github.com/<owner>/<repository>" in done.output
    assert f"The start menu's answers as flags: {equals}" in done.output
    last = done.output.rstrip().splitlines()[-1]  # said again at the end, as only the menu's answers (first trial, 2)
    assert last == f"The start menu's answers as flags (later questions are asked each time): {equals}"
    state = _state(root)
    assert state["projects"]["listed"] == ["services/orders", "services/pay"]
    assert state["projects"]["service_docs"] is True and state["projects"]["services_folder"] == "services"
    assert (root / "services/pay/main_test.go").is_file()


def test_the_menu_asks_again_and_refuses_a_missing_tool(tmp_path, staged, terminal, monkeypatch):  # noqa: F811
    monkeypatch.setattr(start, "starter_tool", lambda stack: None if stack == "go" else f"/usr/bin/{stack}")
    root = tmp_path / "tool"
    root.mkdir()
    answers = "\n".join(["4", "1", "go", "java", "rust", "y"]) + "\n"
    done = CliRunner().invoke(app, ["init", "--path", str(root), *ONLY], input=answers)
    assert done.exit_code == 0, done.output
    assert "1, 2 or 3" in done.output and "go (not installed)" in done.output and "go isn't installed" in done.output
    assert "The start menu's answers as flags: swerepo init --start rust" in done.output
    assert (root / "Cargo.toml").is_file()


def test_nothing_yet_starts_nothing_and_a_repository_with_commits_defaults_to_it(tmp_path, staged, terminal):  # noqa: F811
    root = make(git_init(tmp_path / "docs"), {"README.md": "notes\n"})
    commit(root, "notes")
    done = CliRunner().invoke(app, ["init", "--path", str(root), *ONLY], input="\n" * 3 + "n\n")
    assert "What are you starting?" in done.output and "Choose [3]" in done.output
    assert not (root / "pyproject.toml").exists() and "Started" not in done.output
    make(root, {".swerepo.toml": "standard = 1\n"})
    assert not cli._menu_applies(root, ["ci"])  # set up: never asked again (review P12-D19.3)


def test_a_monorepo_without_services_records_where_they_go(tmp_path, staged, terminal):  # noqa: F811
    root = tmp_path / "later"
    root.mkdir()
    done = CliRunner().invoke(app, ["init", "--path", str(root), *ONLY], input="2\n.\n\ny\n")
    assert done.exit_code == 0, done.output
    assert _state(root)["projects"]["services_folder"] == "."
    assert State.load(root).services_folder == "."


def test_services_folder_takes_the_top_level_and_nothing_outside(tmp_path):
    make(tmp_path, {".swerepo.toml": 'standard = 1\n[projects]\nservices_folder = "../x"\n'})
    with pytest.raises(StateError):
        State.load(tmp_path)


# --- swerepo add service ---------------------------------------------------------------------------------------------


def _set_up(root: Path) -> Path:
    make(git_init(root), {"services/api/pyproject.toml": '[project]\nname = "api"\nrequires-python = ">=3.12"\n'})
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--projects", "services/api", "--yes", *ONLY])
    assert done.exit_code == 0, done.output
    commit(root, "set up")
    return root


def test_add_service_starts_lists_and_branches_from_the_default_branch(tmp_path, staged):  # noqa: F811
    root = _set_up(tmp_path / "repo")
    done = CliRunner().invoke(app, ["add", "service", "billing", "--lang", "rust", "--path", str(root), "--yes"])
    assert done.exit_code == 0, done.output
    assert branches.current_branch(root) == "add-service-billing"
    state = _state(root)
    assert state["projects"]["listed"] == ["services/api", "services/billing"]
    assert state["projects"]["services_folder"] == "services"
    assert "  test-services-billing:\n" in (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert 'swerepo adr new "Add the billing service"' in done.output
    commit(root, "billing")
    again = CliRunner().invoke(app, ["add", "service", "billing", "--lang", "rust", "--path", str(root), "--yes"])
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output
    other = CliRunner().invoke(app, ["add", "service", "jobs", "--lang", "go", "--path", str(root), "--yes"])
    assert other.exit_code == 0, other.output
    assert branches.current_branch(root) == "add-service-billing"  # a feature branch already: the work goes on it


def test_add_service_needs_a_set_up_repository_and_its_answers(tmp_path, staged):  # noqa: F811
    runner = CliRunner()
    bare = git_init(tmp_path / "bare")
    refused = runner.invoke(app, ["add", "service", "a", "--lang", "go", "--path", str(bare), "--yes"])
    assert refused.exit_code == 2 and "swerepo init first" in refused.output
    root = _set_up(tmp_path / "repo")
    no_lang = runner.invoke(app, ["add", "service", "a", "--path", str(root), "--yes"])
    assert no_lang.exit_code == 2 and "--lang" in no_lang.output
    clash = runner.invoke(app, ["add", "service", "x", "--folder", "apps/y", "--lang", "go", "--path", str(root)])
    assert clash.exit_code == 2 and "whole folder" in clash.output
    taken = runner.invoke(app, ["add", "service", "api", "--lang", "go", "--path", str(root), "--yes"])
    assert taken.exit_code == 2 and "holds a Python project, not Go" in taken.output


def test_add_service_folder_is_the_whole_path(tmp_path, staged):  # noqa: F811
    root = _set_up(tmp_path / "repo")
    done = CliRunner().invoke(app, ["add", "service", "--folder", "apps/billing", "--lang", "go", "--path", str(root),
                                    "--yes", "--go-module", "example.com/shop"])  # fmt: skip
    assert done.exit_code == 0, done.output
    assert (root / "apps/billing/go.mod").read_text().startswith("module example.com/shop/apps/billing\n")
    assert "services_folder" not in _state(root)["projects"]  # --folder records no services folder


def test_add_service_opens_its_own_pull_request_and_records_before_the_commit(tmp_path, staged):  # noqa: F811
    root = _set_up(tmp_path / "repo")
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "git@github.com:acme/shop.git"], check=True)
    done = CliRunner().invoke(app, ["add", "service", "billing", "--lang", "rust", "--path", str(root), "--yes"])
    assert done.exit_code == 0, done.output
    assert "Title: Add the billing service" in done.output
    assert "This adds the billing service (Rust) in services/billing, on the branch add-service-billing." in done.output
    assert "--title 'Add the billing service'" in done.output and "SWERepo standard" not in done.output
    body = (root / ".git/swerepo/pr-body.md").read_text()  # its own, not init's (the first trial, finding 4)
    assert "- The service: " in body and "file(s) that start it, with a first test." in body
    assert "- SWERepo's files: 3 rewritten." in body and "Editors:" not in body and "SeamSpec set up" not in body
    # no SWERepo template here: still its own headings and its ADR step (review P12-T05)
    assert body.startswith("## What changed\n") and "## What SWERepo set up" not in body
    assert 'Its ADR, still to write before merging: `swerepo adr new "Add the billing service"`' in body
    record = done.output.index('swerepo adr new "Add the billing service"')
    assert record < done.output.index('swerepo progress new "Add the billing service"') < done.output.index(
        "review and commit on add-service-billing")  # fmt: skip
