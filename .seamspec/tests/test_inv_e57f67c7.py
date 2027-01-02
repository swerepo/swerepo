"""Rule (ADR-20261226-1e88): where a TypeScript or JavaScript project's CI runs Prettier, the files SWERepo writes don't
turn it red. `prettier --check .` fails on them, so they are in a marked block in the project's `.prettierignore`."""

import json
import subprocess
import tomllib
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t",
       "-c", "user.email=t@example.com"]  # fmt: skip
WORKFLOW = ".github/workflows/swerepo-ci.yml"


def _repository(root: Path, files: dict[str, str], *, history: bool = True) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    if history:
        subprocess.run([*GIT, "-C", str(root), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(root), "commit", "-qm", "work"], check=True)
    return root


READ = (".md", ".mdc", ".json", ".yml", ".yaml")  # what Prettier reads, of the files SWERepo writes
RUNS_IT = {  # the ways CI comes to run Prettier: a lint script, a format script, the tool itself
    "lint": {"scripts": {"lint": "prettier --check ."}},
    "format": {"scripts": {"format:check": "prettier --check ."}},
    "tool": {"prettier": {}},
}


def _swerepo(root: Path, *args: str) -> None:
    done = CliRunner().invoke(app, [args[0], "--path", str(root), *args[1:], "--yes"])
    assert done.exit_code == 0, done.output


def _project(folder: str = "", **fields) -> dict[str, str]:
    package = json.dumps({"devDependencies": {"prettier": "3", "vitest": "5"}, **fields})
    return {f"{folder}package.json": package, f"{folder}src/a.js": ""}


def _block(path: Path) -> tuple[str, set[str]]:
    """(the person's lines, the names in SWERepo's block)."""
    mine, _, block = path.read_text().partition("# swerepo:begin\n")
    assert block.rstrip().endswith("# swerepo:end")
    return mine.strip(), {line.strip("/") for line in block.splitlines() if not line.startswith("#")}


def _kept(root: Path) -> set[str]:
    """The files SWERepo keeps current that Prettier reads."""
    records = tomllib.loads((root / ".swerepo.toml").read_text())
    return {path for path in {*records["files"], *records["blocks"]} if path.endswith(READ)}


def _covered(paths: set[str], names: set[str]) -> bool:
    return all(path in names or any(path.startswith(f"{name}/") for name in names) for path in paths)


def test_each_file_swerepo_keeps_current_is_named(tmp_path: Path):
    for way, fields in RUNS_IT.items():
        root = _repository(tmp_path / way, {**_project(**fields), ".prettierignore": "dist/\n"})
        _swerepo(root, "init", "--only", "ci,docs,agents")
        mine, names = _block(root / ".prettierignore")
        kept = _kept(root)
        assert mine == "dist/" and {WORKFLOW, "AGENTS.md"} <= kept and _covered(kept, names), way
        assert not {"docs", ".github", "src"} & names  # never a whole folder of the person's


def test_a_part_added_later_is_named_too(tmp_path: Path):
    root = _repository(tmp_path / "stages", _project(**RUNS_IT["lint"]))
    _swerepo(root, "init", "--only", "ci")
    assert "AGENTS.md" not in _block(root / ".prettierignore")[1]
    _swerepo(root, "init", "--only", "agents")
    assert "AGENTS.md" in _kept(root) and _covered(_kept(root), _block(root / ".prettierignore")[1])


def test_only_a_project_whose_ci_runs_prettier_gets_the_block(tmp_path: Path):
    """Prettier reads the file of the folder it runs in: a listed project has its own."""
    files = {**_project("web/", **RUNS_IT["lint"]), **_project("admin/", scripts={"lint": "eslint ."})}
    root = _repository(tmp_path / "x", files)
    _swerepo(root, "init", "--only", "ci,docs", "--projects", "web,admin", "--service-docs")
    here = {path.removeprefix("web/") for path in _kept(root) if path.startswith("web/")}
    assert here and _covered(here, _block(root / "web" / ".prettierignore")[1])
    assert not (root / "admin" / ".prettierignore").exists() and not (root / ".prettierignore").exists()
