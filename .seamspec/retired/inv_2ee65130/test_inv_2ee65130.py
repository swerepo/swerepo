"""Rule (ADR-20261226-1e88): a TypeScript or JavaScript project's jobs run its own scripts or the tools it installs. Two
things only are downloaded besides Node and its dependencies: pnpm, for a project that uses it, and SWERepo's biome,
for one with no linter set up."""

import json
import re
import subprocess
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


def _init(root: Path, *args: str) -> str:
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--yes", *args])
    assert done.exit_code == 0, done.output
    return (root / WORKFLOW).read_text()


def _job(text: str, name: str) -> str:
    rest = text[text.index(f"\n  {name}:\n") + 1 :]
    end = rest.find("\n\n  ")
    return rest[:end] if end > 0 else rest


def _runs(job: str) -> list[str]:
    """The one-line steps: each fails the job when its command does (an advisory one is written another way)."""
    return re.findall(r"^      - run: (.+)$", job, re.MULTILINE)


FETCHES = re.compile(r"\b(?:npx|bunx|pnpx|uvx|corepack|curl|wget|dlx)\b|\bnpm exec\b"
                     r"|\b(?:npm|pnpm) (?:install|i|add)\b")
TOOLS = {"jest": "30", "eslint": "10", "prettier": "3", "typescript": "5"}
CONFIGS = {"tsconfig.json": "{}", ".prettierrc": "{}", "eslint.config.js": "", "src/a.ts": ""}
BIOME = re.compile(r"npx --yes @biomejs/biome@\d+\.\d+\.\d+ lint")
PNPM = 'npm install --global "pnpm@$version"'


def _jobs(
    root: Path, named: str, *, has: dict | None = None, scripts: dict | None = None, history: bool = False,
    files: dict[str, str] = CONFIGS,
):  # fmt: skip
    package = {"packageManager": named, "devDependencies": has or {}, "scripts": scripts or {}}
    text = _init(_repository(root, {"package.json": json.dumps(package), **files}, history=history))
    jobs = {name: _job(text, name) for name in ("lint", "test", "test-macos")}
    # what a step of several lines fetches: comments left out, one-line steps are compared whole by each test
    inside = [line.strip() for job in jobs.values() for line in job.splitlines()
              if FETCHES.search(line) and not line.lstrip().startswith(("#", "- run:"))]  # fmt: skip
    return jobs, inside


def _pnpm(jobs: int, named: str) -> list[str]:
    return [PNPM] * jobs if named.startswith("pnpm") else []  # pnpm itself, once a job


MANAGERS = (  # as named in package.json, its lock file, how it installs with one and without, how it runs a tool
    ("npm@11.0.0", "package-lock.json", "npm ci", "npm install", "npx --no-install"),
    ("pnpm@10.6.0", "pnpm-lock.yaml", "pnpm install --frozen-lockfile", "pnpm install --no-frozen-lockfile",
     "pnpm exec"),
)


def test_the_projects_own_scripts_run(tmp_path: Path):
    scripts = {"test": "jest", "lint": "eslint .", "format:check": "prettier --check .", "typecheck": "tsc --noEmit"}
    for named, lock, locked, _, _ in MANAGERS:
        jobs, inside = _jobs(tmp_path / named, named, has=TOOLS, scripts=scripts, files={**CONFIGS, lock: ""})
        cli = named.partition("@")[0]
        assert _runs(jobs["lint"]) == [locked, *(f"{cli} run {name}" for name in ("lint", "format:check", "typecheck"))]
        assert _runs(jobs["test"]) == _runs(jobs["test-macos"]) == [locked, f"{cli} test"]
        assert inside == _pnpm(3, named)


def test_a_script_that_changes_files_gives_way_to_the_tool(tmp_path: Path):
    """It repairs what it finds, so it would always pass."""
    jobs, inside = _jobs(tmp_path / "x", "npm@11.0.0", has=TOOLS, scripts={"test": "jest", "lint": "eslint . --fix"})
    assert "npx --no-install eslint ." in _runs(jobs["lint"]) and "npm run lint" not in _runs(jobs["lint"])
    assert inside == []


def test_the_tools_it_installs_run_without_a_download(tmp_path: Path):
    for named, _, _, install, run in MANAGERS:
        jobs, inside = _jobs(tmp_path / named, named, has=TOOLS)
        assert _runs(jobs["lint"]) == [install, f"{run} eslint .", f"{run} prettier --check .", f"{run} tsc --noEmit"]
        assert _runs(jobs["test"]) == _runs(jobs["test-macos"]) == [install, f"{run} jest --ci"]
        assert inside == _pnpm(3, named)
        own = {"vitest": "5", "@biomejs/biome": "2"}
        jobs, inside = _jobs(tmp_path / f"own-{named}", named, has=own, files={"biome.json": "{}", "src/a.js": ""})
        assert _runs(jobs["lint"]) == [install, f"{run} biome lint", f"{run} biome format"]  # its own, not SWERepo's
        assert _runs(jobs["test"]) == [install, f"{run} vitest run"] and inside == _pnpm(3, named)


def test_a_tool_it_lacks_isnt_run_and_only_biome_stands_in(tmp_path: Path):
    for named, _, _, install, _ in MANAGERS:
        jobs, inside = _jobs(tmp_path / f"new-{named}", named)  # their settings are there, the tools aren't
        first, *rest = _runs(jobs["lint"])
        assert first == install and len(rest) == 1 and BIOME.fullmatch(rest[0])
        assert _runs(jobs["test"]) == [install, f"{named.partition('@')[0]} test"] and inside == _pnpm(3, named)
        jobs, inside = _jobs(tmp_path / f"old-{named}", named, history=True)  # on the changed files only
        assert _runs(jobs["lint"]) == [install]
        assert len(inside) == 1 + len(_pnpm(3, named)) and sum(bool(BIOME.search(line)) for line in inside) == 1


def test_a_linter_with_no_settings_isnt_set_up(tmp_path: Path):
    """eslint stops without its settings file, so biome stands in."""
    jobs, inside = _jobs(tmp_path / "x", "npm@11.0.0", has={"eslint": "10", "jest": "30"}, files={"src/a.js": ""})
    _, *rest = _runs(jobs["lint"])
    assert len(rest) == 1 and BIOME.fullmatch(rest[0]) and inside == []
