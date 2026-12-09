"""Rule: `swerepo init` never replaces or edits a file it didn't write: a person's file is either left
byte for byte, or keeps its whole text byte for byte, blank lines at its end included, followed only by the
line breaks that make one blank line and SWERepo's marked block, in the file's own line endings. One exception,
one entry: where SeamSpec is set up, the ruff settings ruff reads (`ruff.toml`, `.ruff.toml`, or `[tool.ruff]` in
`pyproject.toml`) gain `.seamspec` in `extend-exclude`, as exactly one inserted line or one inserted array item,
every other byte kept (and a `pyproject.toml` may gain SWERepo's block at its end too); a settings file it can't
edit that way is left as it is, and without SeamSpec set up nothing is added. A file or block a person changed after
init is left alone by the next run. A file or block that appears between the plan and applying it stops init with
nothing written (ADR-20261121-6c3d, ADR-20261201-dc05; SWEREPO-SPEC §5 principles 2, 3; §6.3). Replaces inv_8314036c,
which allowed no edit inside a person's file, so ruff was left to lint and reformat locked SeamSpec tests."""

import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swerepo.cli import app
from swerepo.init import InitError, apply, make_plan

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
OUR_ADR = "docs/adr/ADR-20260101-abcd-ours.md"
THEIRS = {
    "README.md": "# Ours\n\nOur words.\n",
    "AGENTS.md": "# Our rules\r\n\r\nBe kind.\r\n\r\n\r\n",  # CRLF, ending in two blank lines
    "CLAUDE.md": "Use tabs.",  # no final newline
    "CONTRIBUTING.md": "# Help\n",
    "CHANGELOG.md": "# Changes\n",
    "docs/PROGRESS.md": "# Where we are\n",
    OUR_ADR: "---\ntitle: Use Postgres\nstatus: ACCEPTED\n---\n\nOurs.\n",
}


def _repo(root: Path) -> Path:
    for name, text in THEIRS.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode())
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "add", "-A"], check=True)
    subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "commit", "-qm", "x"], check=True)
    return root


def _init(root: Path) -> None:
    result = CliRunner().invoke(app, ["init", "--path", str(root), "--yes"])
    assert result.exit_code == 0, result.output


def _snapshot(root: Path) -> dict[str, bytes | None]:
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def test_existing_text_is_kept_exactly_and_only_gains_a_block(tmp_path: Path):
    _init(_repo(tmp_path))
    changed = set()
    for name, text in THEIRS.items():
        now = (tmp_path / name).read_bytes().decode()  # as on disk: every byte counts
        if now == text:
            continue
        changed.add(name)
        nl = "\r\n" if "\r\n" in text else "\n"
        assert now.startswith(text), name  # the whole text, blank lines at its end included
        rest = now[len(text) :]
        gap = re.match(r"(?:\r\n|\n)*", rest).group(0)
        block = rest[len(gap) :]
        assert (text + gap).endswith(nl + nl) and len(gap) <= 2 * len(nl), name  # one blank line, no more added
        assert block.startswith("<!-- swerepo:begin -->" + nl) and block.endswith("<!-- swerepo:end -->" + nl), name
        assert block.count("<!-- swerepo:begin -->") == 1 and (nl == "\n" or "\n" not in block.replace("\r\n", "")), (
            name
        )
    assert changed == {"AGENTS.md", "CLAUDE.md"}  # both gained a block; the CRLF and no-final-newline cases ran
    index = (tmp_path / "docs/adr/README.md").read_text()  # created by init, listing the person's own ADR
    assert "| [ADR-20260101-abcd](ADR-20260101-abcd-ours.md) | Use Postgres | ACCEPTED |" in index


def test_what_a_person_changed_after_init_is_left_alone(tmp_path: Path):
    _init(_repo(tmp_path))
    agents = (tmp_path / "AGENTS.md").read_text().replace("## Commands", "## Our commands")
    (tmp_path / "AGENTS.md").write_text(agents)
    (tmp_path / "docs/agents/prepare-pr.md").write_text("# Our way\n")
    _init(tmp_path)
    assert (tmp_path / "AGENTS.md").read_text() == agents
    assert (tmp_path / "docs/agents/prepare-pr.md").read_text() == "# Our way\n"


def test_a_file_that_appears_after_the_plan_stops_init_with_nothing_written(tmp_path: Path):
    plan = make_plan(_repo(tmp_path), hosts=["claude"])
    assert any(a.path == "docs/agents/record-adr.md" and a.verb == "create" for a in plan.actions)
    (tmp_path / "docs/agents").mkdir(parents=True)
    (tmp_path / "docs/agents/record-adr.md").write_text("# Written meanwhile\n")
    meanwhile = _snapshot(tmp_path)
    with pytest.raises(InitError):
        apply(plan, tmp_path)
    assert _snapshot(tmp_path) == meanwhile  # not replaced, and no other file or block written either


def test_a_block_that_appears_after_the_plan_stops_init_with_nothing_written(tmp_path: Path):
    plan = make_plan(_repo(tmp_path), hosts=["claude"])
    assert any(a.path == "CLAUDE.md" and a.verb == "add block" for a in plan.actions)
    (tmp_path / "CLAUDE.md").write_text("Use tabs.\n<!-- swerepo:begin -->\nours\n<!-- swerepo:end -->\n")
    meanwhile = _snapshot(tmp_path)
    with pytest.raises(InitError):
        apply(plan, tmp_path)
    assert _snapshot(tmp_path) == meanwhile  # not doubled, and nothing else written either


LINE = 'extend-exclude = [".seamspec"]  # swerepo: locked SeamSpec tests are never linted or reformatted'
PROJECT = (
    '[project]\nname = "app"\nrequires-python = ">=3.12"\n\n[tool.ruff]\nline-length = 100\n\n'
    '[tool.ruff.lint]\nselect = ["E"]\n'
)


def _with(root: Path, files: dict[str, str], seamspec: bool = True) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode())
    if seamspec:  # SeamSpec set up, as its own init leaves it
        (root / ".seamspec").mkdir()
        (root / ".seamspec/config.toml").write_text('mode = "enforced"\n')
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "add", "-A"], check=True)
    subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "commit", "-qm", "x"], check=True)
    return root


def _init_without_seamspec_runs(root: Path) -> None:
    """`init` for every component but seamspec, so no SeamSpec command runs here; SeamSpec is set up all the same."""
    result = CliRunner().invoke(app, ["init", "--path", str(root), "--no-seamspec", "--yes"])
    assert result.exit_code == 0, result.output


def _block_at_end(text: str, now: str) -> str:
    """`now` is `text` followed only by one blank line and one `# swerepo` block (or nothing): returns `text`'s part."""
    begin = now.find("# swerepo:begin")
    if begin < 0:
        return now
    head, block = now[:begin], now[begin:]
    nl = "\r\n" if "\r\n" in text else "\n"
    assert block.endswith("# swerepo:end" + nl) and block.count("# swerepo:begin") == 1, block
    assert head.endswith(nl + nl) and not head.endswith(nl + nl + nl), repr(head[-6:])
    return head[: -len(nl)]


@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_a_persons_ruff_table_gains_only_the_seamspec_line(tmp_path: Path, nl: str):
    text = PROJECT.replace("\n", nl)
    root = _with(tmp_path, {"pyproject.toml": text})
    _init_without_seamspec_runs(root)
    now = (root / "pyproject.toml").read_bytes().decode()
    mine = _block_at_end(text, now)  # SWERepo's pytest block may follow at the end, nothing more
    expected = text.replace("[tool.ruff]" + nl, "[tool.ruff]" + nl + LINE + nl, 1)
    assert mine == expected  # exactly one line inserted, first in [tool.ruff], every other byte kept
    assert "# swerepo:begin" in now  # the block ran too: both in one run


def test_an_existing_array_gains_only_the_one_item(tmp_path: Path):
    text = PROJECT.replace("line-length = 100\n", 'line-length = 100\nextend-exclude = ["build"]  # ours\n')
    root = _with(tmp_path, {"pyproject.toml": text})
    _init_without_seamspec_runs(root)
    mine = _block_at_end(text, (root / "pyproject.toml").read_text())
    assert mine == text.replace('["build"]  # ours', '["build", ".seamspec"]  # ours')


@pytest.mark.parametrize("name", ["ruff.toml", ".ruff.toml"])
def test_ruffs_own_file_gains_the_line_at_its_top(tmp_path: Path, name: str):
    text = 'line-length = 100\n\n[lint]\nselect = ["E"]\n'
    root = _with(tmp_path, {"pyproject.toml": '[project]\nname = "app"\n', name: text})
    _init_without_seamspec_runs(root)
    assert (root / name).read_text() == LINE + "\n" + text


@pytest.mark.parametrize(
    "text",
    [
        '[project]\nname = "app"\n\n[tool.ruff.lint]\nselect = ["E"]\n',  # no [tool.ruff] header
        '[project]\nname = "app"\n\n[tool]\nruff = { line-length = 100 }\n',  # an inline table
        "\ufeff" + PROJECT,  # a byte-order mark
        PROJECT.replace("line-length = 100\n", 'extend-exclude = [\n  "build"\n]\n'),  # no trailing comma
    ],
)
def test_ruff_settings_it_cant_edit_that_way_are_left_as_they_are(tmp_path: Path, text: str):
    root = _with(tmp_path, {"pyproject.toml": text})
    _init_without_seamspec_runs(root)
    assert _block_at_end(text, (root / "pyproject.toml").read_bytes().decode()) == text


def test_without_seamspec_set_up_ruff_settings_gain_nothing(tmp_path: Path):
    root = _with(tmp_path, {"pyproject.toml": PROJECT}, seamspec=False)
    _init_without_seamspec_runs(root)
    assert _block_at_end(PROJECT, (root / "pyproject.toml").read_text()) == PROJECT


def test_without_ci_in_the_run_ruff_settings_gain_nothing(tmp_path: Path):
    root = _with(tmp_path, {"pyproject.toml": PROJECT})
    result = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "docs", "--yes"])
    assert result.exit_code == 0, result.output
    assert (root / "pyproject.toml").read_text() == PROJECT


def test_ruff_settings_edited_after_the_plan_stop_init_with_nothing_written(tmp_path: Path):
    root = _with(tmp_path, {"pyproject.toml": PROJECT})
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any(a.path == "pyproject.toml" and a.verb == "exclude" for a in plan.actions)
    (root / "pyproject.toml").write_text(PROJECT + "# mine\n")
    meanwhile = _snapshot(root)
    with pytest.raises(InitError):
        apply(plan, root)
    assert _snapshot(root) == meanwhile  # nothing written, the ruff entry included


def test_only_the_file_ruff_reads_gains_the_line(tmp_path: Path):
    """ruff reads `ruff.toml` before `pyproject.toml`: only it is edited (SeamSpec's reviewer)."""
    text = "line-length = 100\n"
    root = _with(tmp_path, {"pyproject.toml": PROJECT, "ruff.toml": text})
    _init_without_seamspec_runs(root)
    assert (root / "ruff.toml").read_text() == LINE + "\n" + text
    assert _block_at_end(PROJECT, (root / "pyproject.toml").read_text()) == PROJECT


def test_crlf_stays_crlf_for_an_array_item_and_in_ruffs_own_file(tmp_path: Path):
    listed = PROJECT.replace("line-length = 100\n", 'line-length = 100\nextend-exclude = ["build"]\n')
    listed = listed.replace("\n", "\r\n")
    (tmp_path / "a").mkdir()
    root = _with(tmp_path / "a", {"pyproject.toml": listed})
    _init_without_seamspec_runs(root)
    mine = _block_at_end(listed, (root / "pyproject.toml").read_bytes().decode())
    assert mine == listed.replace('["build"]', '["build", ".seamspec"]')
    own = 'line-length = 100\r\n\r\n[lint]\r\nselect = ["E"]\r\n'
    (tmp_path / "b").mkdir()
    root = _with(tmp_path / "b", {"pyproject.toml": '[project]\r\nname = "app"\r\n', "ruff.toml": own})
    _init_without_seamspec_runs(root)
    assert (root / "ruff.toml").read_bytes().decode() == LINE + "\r\n" + own


FAKE_SEAMSPEC = """#!{python}
import json, sys
from pathlib import Path
args = sys.argv[1:]
if args == ["--version"]:
    print("seamspec 0.1.2")
elif args[:1] == ["init"]:
    Path(".seamspec").mkdir(exist_ok=True)
    Path(".seamspec/config.toml").write_text('mode = "enforced"\\\\n')
elif args[:1] == ["propose"]:
    sys.stdin.read()
    print(json.dumps({{"id": "inv_00000000"}}))
elif args[:1] == ["spec"] and "--out" in args:
    Path(args[args.index("--out") + 1]).write_text("# Earned spec\\\\n")
elif args[:1] == ["doctor"]:
    print(json.dumps({{"findings": []}}))
"""


def test_when_seamspec_is_set_up_in_the_same_run_the_line_follows_it(tmp_path: Path, monkeypatch):
    """The path a person takes: SeamSpec isn't set up yet; `init` sets it up in their terminal (a fake `seamspec`), and
    only then adds the one line (SeamSpec's reviewer)."""
    import os
    import stat
    import sys

    from swerepo import cli

    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "seamspec").write_text(FAKE_SEAMSPEC.format(python=sys.executable))
    (fake / "seamspec").chmod((fake / "seamspec").stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    (tmp_path / "app").mkdir()
    root = _with(tmp_path / "app", {"pyproject.toml": PROJECT}, seamspec=False)
    # in a terminal, as a person runs it (`--yes` counts as no terminal, where SeamSpec waits): the setup branch yes,
    # "Apply?" yes, then no to reviewing the proposals now
    command = ["init", "--path", str(root), "--only", "ci,seamspec"]
    result = CliRunner().invoke(app, command, input="y\ny\n" + "n\n" * 3)
    assert result.exit_code == 0, result.output
    assert (root / ".seamspec/config.toml").is_file(), result.output  # set up in this run, before the line
    mine = _block_at_end(PROJECT, (root / "pyproject.toml").read_text())
    assert mine == PROJECT.replace("[tool.ruff]\n", "[tool.ruff]\n" + LINE + "\n", 1)
