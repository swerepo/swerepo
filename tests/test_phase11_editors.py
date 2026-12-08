"""Editor commands for the runbooks, starter files (ADR-20261207-7a95, change G; review P11-D07, P11-D14)."""

import re
import tomllib
from pathlib import Path

from repo_helpers import git_init, make
from typer.testing import CliRunner

from swerepo import standard
from swerepo.check import run_check
from swerepo.cli import app
from swerepo.detect import detect
from swerepo.init import make_plan

PYPROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n'
ALL = ["claude", "cursor", "vscode", "antigravity", "gemini"]
PLAIN = re.compile(r"^[A-Za-z][^:#\n]*$")  # a YAML plain scalar with nothing YAML would read another way


def _init(root: Path, *args: str) -> str:
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--yes", "--code-owner", "@dev", *args])
    assert done.exit_code == 0, done.output
    return done.output


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    """A Markdown file's YAML frontmatter, read strictly: only `key: plain value` lines."""
    assert text.startswith("---\n"), text
    head, body = text[4:].split("\n---\n", 1)
    fields = {}
    for line in head.splitlines():
        key, value = line.split(": ", 1)
        assert re.fullmatch(r"[a-z]+", key) and PLAIN.match(value), line
        fields[key] = value
    return fields, body


def _commands(root: Path):
    report = run_check(root, only=["agents"])
    return report, next(f for f in report.findings if f.item == "agents.commands")


def _points_to_runbook(text: str, runbook: str) -> None:
    assert f"`{runbook}`" in text and "@@" not in text


def test_init_writes_each_chosen_editors_command_for_each_runbook_and_each_parses(tmp_path: Path):
    root = git_init(make(tmp_path / "app", {"pyproject.toml": PYPROJECT}))
    _init(root, "--editors", ",".join(ALL))
    commands = standard.editor_commands(ALL)
    assert len(commands) == 20
    for host, runbook, path in commands:
        text = (root / path).read_text()
        _points_to_runbook(text, runbook)
        name = Path(runbook).stem
        if host == "gemini":
            data = tomllib.loads(text)
            assert set(data) == {"description", "prompt"} and runbook in data["prompt"], path
        elif host == "cursor":
            assert text.startswith("# ") and "---" not in text
        else:
            fields, body = _frontmatter(text)
            assert fields["description"] == standard.COMMAND_DESCRIPTIONS[name]
            assert set(fields) == ({"name", "description"} if host == "antigravity" else {"description"})
            if host == "antigravity":
                assert fields["name"] == f"swerepo-{name}" == Path(path).parent.name
            _points_to_runbook(body, runbook)
    assert (root / ".claude/commands/swerepo/prepare-pr.md").is_file()
    assert (root / ".github/prompts/swerepo-update-spec.prompt.md").is_file()
    assert _commands(root)[1].status == "ok"


def test_only_the_chosen_editors_get_commands(tmp_path: Path):
    root = git_init(make(tmp_path / "app", {"pyproject.toml": PYPROJECT}))
    _init(root, "--editors", "claude")
    assert sorted(p.name for p in (root / ".claude/commands/swerepo").iterdir()) == [
        "address-review.md", "prepare-pr.md", "record-adr.md", "update-spec.md",
    ]  # fmt: skip
    for folder in (".gemini", ".cursor", ".github/prompts", ".agents"):
        assert not (root / folder).exists(), folder


def test_commands_are_the_persons_own_once_written_and_written_again_when_missing(tmp_path: Path):
    root = git_init(make(tmp_path / "app", {"pyproject.toml": PYPROJECT}))
    mine = "---\ndescription: My own words\n---\n\nDo it my way.\n"
    make(root, {".claude/commands/swerepo/prepare-pr.md": mine})
    _init(root, "--editors", "claude")
    assert (root / ".claude/commands/swerepo/prepare-pr.md").read_text() == mine
    edited = root / ".claude/commands/swerepo/record-adr.md"
    edited.write_text("---\ndescription: Edited\n---\n\nMine now.\n")
    again = CliRunner().invoke(app, ["update", "--path", str(root), "--yes"])
    assert again.exit_code == 0, again.output
    assert edited.read_text().endswith("Mine now.\n")  # update never changes a starter
    edited.unlink()
    CliRunner().invoke(app, ["update", "--path", str(root), "--yes"])
    assert "`docs/agents/record-adr.md`" in edited.read_text()  # a missing one is written again, as any starter


def test_a_missing_command_is_a_warning_for_the_chosen_editors_only(tmp_path: Path):
    root = git_init(make(tmp_path / "app", {"pyproject.toml": PYPROJECT}))
    _init(root, "--editors", "claude")
    (root / ".claude/commands/swerepo/update-spec.md").unlink()
    (root / ".gemini").mkdir()  # detected, but the recorded editors are what count
    report, found = _commands(root)
    assert found.status == "missing" and not found.blocking and found.fix == "swerepo init --only agents"
    assert found.message.endswith(".claude/commands/swerepo/update-spec.md")
    assert report.exit_code == 0  # a repository set up before v0.4 still passes
    _init(root, "--only", "agents")
    assert _commands(root)[1].status == "ok"


def test_a_gemini_folder_means_gemini_cli(tmp_path: Path):
    root = make(tmp_path / "app", {".gemini/settings.json": "{}\n"})
    assert "gemini" in detect(root).hosts


def test_an_editor_added_later_gets_its_commands(tmp_path: Path):
    root = git_init(make(tmp_path / "app", {"pyproject.toml": PYPROJECT}))
    _init(root, "--editors", "claude")
    done = CliRunner().invoke(app, ["update", "--path", str(root), "--editors", "claude,gemini", "--yes"])
    assert done.exit_code == 0, done.output
    assert (root / ".gemini/commands/swerepo/record-adr.toml").is_file()
    assert not make_plan(root, only=["agents"], hosts=["gemini", "claude"]).changes
