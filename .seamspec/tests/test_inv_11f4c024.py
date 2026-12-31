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


def _workspace(manager: str = "npm", root: dict | None = None, **members: dict) -> dict[str, str]:
    """An npm or pnpm workspace whose packages are in `packages/`, each named after its folder and with code."""
    patterns = {"workspaces": ["packages/*"]} if manager == "npm" else {"packageManager": "pnpm@11.2.0"}
    files = {"package.json": json.dumps({**patterns, **(root or {})})}
    if manager == "pnpm":
        files["pnpm-workspace.yaml"] = "packages:\n  - packages/*\n"
    for name, fields in members.items():
        files[f"packages/{name}/package.json"] = json.dumps({"name": name, **fields})
        files[f"packages/{name}/src/a.ts"] = "export {}\n"
    return files


def _steps(job: str) -> list[tuple[str, str]]:
    """(folder, command) of each one-line step; the job's own folder when a step names none."""
    own = re.search(r"^        working-directory: (\S+)$", job.partition("    steps:")[0], re.MULTILINE)
    found = []
    for step in re.split(r"^      - ", job, flags=re.MULTILINE)[1:]:
        run = re.search(r"^(?: {8})?run: ([^|\n]+)$", step, re.MULTILINE)
        where = re.search(r"^        working-directory: (\S+)$", step, re.MULTILINE)
        if run:
            found.append((where[1] if where else own[1] if own else ".", run[1]))
    return found


INSTALL = {"npm": "npm install", "pnpm": "pnpm install --no-frozen-lockfile"}
TOOL = {"npm": "npx --no-install", "pnpm": "pnpm exec"}


def test_a_workspace_with_a_listed_package_checks_each_other_one_as_its_own_project(tmp_path: Path):
    has = {"vitest": "5", "eslint": "10", "prettier": "3", "typescript": "5"}
    root = {"scripts": {"test": "turbo run test", "lint": "turbo run lint"}, "devDependencies": has}
    own = {"test": "node --test", "lint": "x", "format:check": "y", "typecheck": "z"}
    members = {"web": {"scripts": {"test": "vitest run"}}, "ui": {"scripts": own}, "lib": {}, "untested": {},
               "settings": {}, "left-out": {"scripts": own}}  # fmt: skip
    for manager in ("npm", "pnpm"):
        files = {**_workspace(manager, root=root, **members), "eslint.config.js": "", ".prettierrc": "{}",
                 "packages/lib/src/a.test.ts": "", "packages/lib/tsconfig.json": "{}"}  # fmt: skip
        del files["packages/settings/src/a.ts"]  # no code: nothing to check
        repository = _repository(tmp_path / manager, files)
        text = _init(repository)  # none listed: one project, with the root's own scripts
        assert _steps(_job(text, "test"))[-1] == (".", f"{manager} test")
        assert (".", f"{manager} run lint") in _steps(_job(text, "lint"))
        state = repository / ".swerepo.toml"
        state.write_text(state.read_text() + '\n[projects]\nnot_covered = ["packages/left-out"]\n')
        text = _init(repository, "--projects", "packages/web")
        tool, lib, ui = TOOL[manager], "packages/lib", "packages/ui"
        # the workspace's tools and settings are its packages' too; the root's own scripts would run web's checks again
        test = [(".", INSTALL[manager]), (lib, f"{tool} vitest run"), (ui, f"{manager} test")]
        assert _steps(_job(text, "test")) == _steps(_job(text, "test-macos")) == test
        lint = _job(text, "lint")
        linted = [folder for folder, run in _steps(lint) if not run.startswith("echo ")]
        assert linted == [".", *[lib] * 3, *[ui] * 3, *["packages/untested"] * 2]  # and nothing at the root
        assert _steps(lint)[:3] == [test[0], (lib, f"{tool} eslint ."), (lib, f"{tool} prettier --check .")]
        assert f"        working-directory: {lib}\n        run: {tool} tsc --noEmit\n" in lint  # no script: it warns
        assert [step for step in _steps(lint) if step[0] == ui] == [
            (ui, f"{manager} run {name}") for name in ("lint", "format:check", "typecheck")]  # fmt: skip
        assert _steps(_job(text, "lint-packages-web"))[-2:] == [
            ("packages/web", f"{tool} eslint ."), ("packages/web", f"{tool} prettier --check .")]  # fmt: skip


def test_with_no_test_in_any_other_package_the_test_job_fails_on_the_first(tmp_path: Path):
    files = _workspace(web={"scripts": {"test": "node --test"}}, a={}, b={})
    text = _init(_repository(tmp_path, {**files, "package-lock.json": "{}"}), "--projects", "packages/web")
    # `npm test` in a package without a test script exits with an error
    assert _steps(_job(text, "test")) == [(".", "npm ci"), ("packages/a", "npm test")]
    assert _steps(_job(text, "test-packages-web")) == [(".", "npm ci"), ("packages/web", "npm test")]


def test_what_no_job_checks_is_said(tmp_path: Path):
    tested = {"scripts": {"test": "node --test"}}
    for name, others in (("alone", {}), ("beside", {"a": tested})):
        files = _workspace(web=tested, **others, **{"my lib": tested})
        root = _repository(tmp_path / name, {**files, "src/own.ts": "export {}\n"})
        args = ["init", "--path", str(root), "--only", "ci", "--yes", "--projects", "packages/web"]
        done = CliRunner().invoke(app, args)
        said, text = " ".join(done.output.split()), (root / WORKFLOW).read_text()
        assert done.exit_code == 0 and "packages/my lib/ gets no jobs" in said and "my lib" not in text
        assert ("\n  test:\n" in text) is bool(others)  # never a job that only installs
        assert ("the code beside the workspace's packages gets no jobs" in said) is bool(others)
        check = CliRunner().invoke(app, ["check", "--path", str(root), "--only", "ci"])
        assert check.exit_code != 0 and "packages/my lib/ gets no jobs" in " ".join(check.output.split())


def test_a_workspace_with_none_listed_runs_its_packages_scripts_before_its_own_tools(tmp_path: Path):
    root = {"devDependencies": {"vitest": "5", "eslint": "10", "prettier": "3"}}
    members = {"a": {"scripts": {"test": "node --test", "lint": "x"}}, "b": {}}
    every = {"npm": "npm run {} --workspaces --if-present", "pnpm": "pnpm -r run --if-present {}"}
    for manager in ("npm", "pnpm"):
        files = {**_workspace(manager, root=root, **members), "eslint.config.js": "", ".prettierrc": "{}"}
        text = _init(_repository(tmp_path / manager, files))
        assert _steps(_job(text, "test")) == [(".", INSTALL[manager]), (".", every[manager].format("test"))]
        checks = [(".", every[manager].format("lint")), (".", f"{TOOL[manager]} prettier --check .")]
        assert _steps(_job(text, "lint")) == [(".", INSTALL[manager]), *checks]  # no package has a format script


def test_a_format_or_type_script_that_changes_files_is_passed_over(tmp_path: Path):
    scripts = {"test": "node --test", "lint": "x", "format:check": "prettier --write .", "typecheck": "eslint --fix ."}
    text = _init(_repository(tmp_path, {"package.json": json.dumps({"scripts": scripts}), "a.js": ""}))
    assert _steps(_job(text, "lint")) == [(".", "npm install"), (".", "npm run lint")]
