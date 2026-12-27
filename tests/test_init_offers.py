"""In a terminal, a whole `init` names the opt-in parts it didn't ask about (ADR-20261226-c3bb): observability and
Helm, only where nobody has said yes or no, and only with a plan that has something to do."""

from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import cli
from swerepo.cli import app
from swerepo.init import apply, make_plan

API, WEB = "services/api", "services/web"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
HEADING = "Also available, once this is applied:"
DECIDED = ("--code-owner", "none", "--mode", "solo", "--no-copilot-review", "--no-seamspec")
NO_QUESTIONS = (*DECIDED, "--editors", "none", "--no-security")  # so that a menu's next question is "Apply?"
ENTER = "\n" * 20  # every question's default: "Apply?" is a no


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)


@pytest.fixture
def one(tmp_path: Path) -> Path:
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one")})
    commit(root, "start")
    return root


@pytest.fixture
def services(tmp_path: Path) -> Path:
    files = {f"{folder}/pyproject.toml": PYPROJECT.format(Path(folder).name) for folder in (API, WEB)}
    root = make(git_init(tmp_path / "shop"), files)
    commit(root, "start")
    return root


def run(root: Path, *args: str, given: str = ENTER) -> str:
    return CliRunner().invoke(app, ["init", *args, "--path", str(root)], input=given).output


def offered(output: str) -> list[str]:
    """The flags named under the heading, which comes after the plan and before "Apply?"."""
    if HEADING not in output:
        return []
    before, after = output.split(HEADING)
    assert "Apply?" not in before and "Apply?" in after
    return [line.split()[2] for line in after.splitlines() if line.startswith("  swerepo init --")]


def test_one_project_hears_of_both(one: Path, terminal):
    assert offered(run(one)) == ["--observability", "--deploy"]


def test_what_it_names_works_once_the_setup_is_applied(one: Path, terminal, monkeypatch):
    flags = offered(run(one, *NO_QUESTIONS, given="y\ny\n"))  # the branch, then "Apply?"
    assert flags == ["--observability", "--deploy"] and (one / ".swerepo.toml").is_file()
    asked = run(one, "--deploy")  # in a terminal it asks how the project runs
    assert "deploy needs the ci component" not in asked and "Helm" in asked, asked
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    for flag, answer in (("--observability", "docs/OBSERVABILITY.md"), ("--deploy", "swerepo init --charts .")):
        done = CliRunner().invoke(app, ["init", flag, "--dry-run", "--path", str(one)])
        assert done.exit_code == 0 and answer in done.output, done.output


def test_services_hear_of_both_when_the_questions_never_came(services: Path, terminal):
    output = run(services, "--projects", f"{API},{WEB}")  # Enter: no service docs, so no question about telemetry
    assert cli.OBSERVABILITY_ASK not in output and offered(output) == ["--observability", "--deploy"]


@pytest.mark.parametrize(("flags", "left"), [
    (["--observability"], ["--deploy"]), (["--no-observability"], ["--deploy"]), (["--no-deploy"], ["--observability"]),
    (["--charts", "."], ["--observability"]), (["--no-docs"], ["--deploy"]), (["--only", "docs"], []),
])  # fmt: skip
def test_only_what_nobody_decided_is_named(one: Path, terminal, flags, left):
    assert offered(run(one, *flags)) == left


@pytest.mark.parametrize("answer", ["y", "n"])
def test_an_answered_question_isnt_offered_again(services: Path, monkeypatch, terminal, answer):
    monkeypatch.setattr(cli, "_ask_hosts", lambda default: [])
    monkeypatch.setattr(cli, "_ask_contact", lambda root: "placeholder")
    output = run(services, "--projects", f"{API},{WEB}", "--service-docs", given=f"{answer}\n" + ENTER)
    assert cli.OBSERVABILITY_ASK in output and offered(output) == ["--deploy"]


def test_a_recorded_answer_isnt_offered_again(one: Path, terminal):
    apply(make_plan(one, only=["docs"], hosts=[], observability=False), one)
    assert offered(run(one)) == ["--deploy"]


@pytest.mark.parametrize("helm", ["n", ""])
def test_the_start_menus_no_to_helm_is_an_answer(tmp_path: Path, terminal, staged, helm):
    menu = "\n".join(["2", "", "orders", "", "", "n", helm, "y"]) + "\n"  # no service docs, no Helm; start them
    output = run(git_init(tmp_path / "new"), *NO_QUESTIONS, given=menu + ENTER)
    assert "Deploy them with Helm? [y/N]" in output and HEADING in output, output
    assert "swerepo init --deploy" not in output and "swerepo init --observability" in output


def test_the_start_menus_one_project_hears_of_both(tmp_path: Path, terminal, staged):
    output = run(git_init(tmp_path / "new"), *NO_QUESTIONS, given="1\n\ny\n" + ENTER)
    assert "Deploy them with Helm?" not in output
    assert "swerepo init --deploy" in output and "swerepo init --observability" in output


def test_a_folder_with_no_project_hears_nothing_of_helm(tmp_path: Path, terminal):
    assert offered(run(git_init(tmp_path / "empty"), given="3\n" + ENTER)) == ["--observability"]


def test_scripts_and_a_repository_with_nothing_to_do_hear_nothing(one: Path, monkeypatch):
    assert HEADING not in run(one, "--dry-run") and HEADING not in run(one, "--yes", *DECIDED)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    assert HEADING not in run(one, "--dry-run")
    output = run(one, "--no-seamspec")
    assert "Nothing to do." in output and HEADING not in output
