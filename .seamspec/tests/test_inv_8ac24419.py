"""Rule (ADR-20261226-1e88): the lint job SWERepo writes for a TypeScript or JavaScript project that already exists
doesn't check the whole codebase for what the project never set up. The jobs as written are checked, and the step that
picks the changed files is run, with a stand-in for biome; never the plan's wording. The test job is no part of this
rule: with no test it fails until there is one, as Python's does."""

import json
import os
import re
import shutil
import subprocess
import textwrap
import tomllib
from pathlib import Path

import pytest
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


SOURCE = {"tsconfig.json": "{}", "src/a.ts": "const x: number = 'text'\n"}
TOOLS = {"vitest": "5", "typescript": "5"}
BIOME = re.compile(r"npx --yes @biomejs/biome@\S+ lint")
TSC = "npx --no-install tsc --noEmit"


def _package(has: dict | None = None, **fields) -> str:
    return json.dumps({"devDependencies": {**TOOLS, **(has or {})}, **fields})


def _written(root: Path) -> tuple[str, str]:
    """The recorded lint choice and the lint job."""
    values = tomllib.loads((root / ".swerepo.toml").read_text())["values"]
    return values["lint"], _job((root / WORKFLOW).read_text(), "lint")


def _set_up(root: Path) -> tuple[str, str]:
    _init(root)
    return _written(root)


def _update(root: Path) -> tuple[str, str]:
    done = CliRunner().invoke(app, ["update", "--path", str(root), "--only", "ci", "--yes"])
    assert done.exit_code == 0, done.output
    return _written(root)


def _gradual(job: str) -> bool:
    """Types only warn, and the linter reads only the files a change touches, and never lays them out."""
    types = job.partition("id: types\n")[2]
    warns = types.startswith("        continue-on-error: true\n") and f"run: {TSC}" in types
    changed = "git diff -z --name-only" in job and "biome format" not in job and "biome check" not in job
    return warns and changed and _runs(job) == ["npm install"]


def _whole(job: str) -> bool:
    install, *checks = _runs(job)
    return "continue-on-error" not in job and len(checks) == 2 and bool(BIOME.fullmatch(checks[0])) and checks[1] == TSC


def test_what_it_never_set_up_doesnt_fail_an_existing_project(tmp_path: Path):
    lint, job = _set_up(_repository(tmp_path / "old", {"package.json": _package(), **SOURCE}))
    assert lint == "gradual" and _gradual(job)


def _commit(root: Path, message: str) -> None:
    subprocess.run([*GIT, "-C", str(root), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-qm", message], check=True)


def _asked(tmp_path: Path, root: Path, job: str, folder: str):
    """The step itself, with an `npx` that writes down what it is asked to lint: (event, base) -> the files, or None
    when biome isn't run at all."""
    step = job.partition("- name: biome lint on the changed files\n")[2].partition("        run: |\n")[2]
    script = textwrap.dedent(re.split(r"^      - ", step, maxsplit=1, flags=re.MULTILINE)[0])
    name = folder.replace("/", "-")
    tools, asked = tmp_path / f"bin{name}", tmp_path / f"asked{name}"
    tools.mkdir()
    (tools / "npx").write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$ASKED"\nexit ${BIOME_FAILS:-0}\n')
    (tools / "xargs").write_text(  # as on CI's Linux: with no input it still runs the command once, unlike macOS's
        '#!/bin/sh\ncat > "$ASKED.in"\n[ -s "$ASKED.in" ] || { shift; exec "$@"; }\n'
        f'exec "{shutil.which("xargs")}" "$@" < "$ASKED.in"\n'
    )
    for tool in ("npx", "xargs"):
        (tools / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "ASKED": str(asked),
           "RUNNER_TEMP": str(tmp_path), "BEFORE": ""}  # fmt: skip

    def linted(event: str, base: str = "") -> list[str] | None:
        asked.unlink(missing_ok=True)
        now = {**env, "EVENT": event, "BASE_REF": base}
        subprocess.run(["bash", "-c", script], cwd=root / folder, env=now, check=True)
        return sorted(asked.read_text().split("--\n", 1)[1].split()) if asked.exists() else None

    return linted


def test_the_linter_is_given_only_the_files_a_change_touches(tmp_path: Path):
    for folder in (".", "web"):  # the root, and a listed project, whose job runs in its folder
        project = {"package.json": _package(), "src/b.ts": "", **SOURCE}
        files = {f"{folder}/{name}": text for name, text in project.items()}
        root = _repository(tmp_path / f"at{folder}", {**files, "other/c.ts": ""})
        text = _init(root, *([] if folder == "." else ["--projects", folder]))
        _commit(root, "the setup")
        subprocess.run([*GIT, "-C", str(root), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        job = _job(text, "lint" if folder == "." else f"lint-{folder}")
        assert _gradual(job)
        linted = _asked(tmp_path, root, job, folder)

        def change(name: str, root: Path = root) -> None:
            (root / name).write_text("export const changed = 1\n")
            _commit(root, name)

        change("notes.md")
        assert linted("push") is linted("pull_request", "main") is None  # with no file named, biome reads them all
        change(f"{folder}/src/b.ts")
        assert linted("push") == ["src/b.ts"]  # never src/a.ts, which was there before
        change(f"{folder}/src/new.ts")
        assert linted("push") == ["src/new.ts"]
        assert linted("pull_request", "main") == ["src/b.ts", "src/new.ts"]  # each commit of the pull request
        if folder != ".":
            change("other/c.ts")
            assert linted("push") is None  # another folder's file is no part of this job


def test_a_new_project_is_checked_whole(tmp_path: Path):
    lint, job = _set_up(_repository(tmp_path / "new", {"package.json": _package(), **SOURCE}, history=False))
    assert lint == "strict" and _whole(job)


def test_what_it_had_set_up_stays_required(tmp_path: Path):
    """Its own scripts, and a tool it installs and configures, script or not: on every file."""
    scripts = {"lint": "eslint .", "format:check": "prettier --check .", "typecheck": "tsc --noEmit"}
    _, job = _set_up(_repository(tmp_path / "scripts", {"package.json": _package(scripts=scripts), **SOURCE}))
    assert _runs(job) == ["npm install", *(f"npm run {name}" for name in scripts)] and "continue-on-error" not in job
    files = {"package.json": _package({"eslint": "10", "prettier": "3"}), "eslint.config.js": "", ".prettierrc": "{}"}
    _, job = _set_up(_repository(tmp_path / "tools", {**files, **SOURCE}))
    assert _runs(job) == ["npm install", "npx --no-install eslint .", "npx --no-install prettier --check ."]
    assert "id: types\n        continue-on-error: true" in job  # no script for its types: they still only warn
    files = {"package.json": _package({"@biomejs/biome": "2"}), "biome.json": "{}"}
    _, job = _set_up(_repository(tmp_path / "biome", {**files, **SOURCE}))
    assert _runs(job) == ["npm install", "npx --no-install biome lint", "npx --no-install biome format"]


def test_update_keeps_the_recorded_choice_where_swerepo_would_choose_the_other(tmp_path: Path):
    for name, history, chosen in (("old", True, "strict"), ("new", False, "gradual")):
        root = _repository(tmp_path / name, {"package.json": _package(), **SOURCE}, history=history)
        before, _ = _set_up(root)
        assert before != chosen
        path = root / ".swerepo.toml"
        path.write_text(path.read_text().replace(f'lint = "{before}"', f'lint = "{chosen}"', 1))
        for _ in range(2):
            lint, job = _update(root)
            assert lint == chosen and (_whole(job) if chosen == "strict" else _gradual(job))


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


SCRIPTS = {"lint": "eslint .", "typecheck": "tsc --noEmit"}


def _by_folder(job: str) -> dict[str, list[str]]:
    """The checks a workspace's lint job runs, by the folder each step names; "" for the root's own."""
    found: dict[str, list[str]] = {}
    for step in re.split(r"^      - ", job, flags=re.MULTILINE)[1:]:
        where = re.search(r"^        working-directory: (\S+)$", step, re.MULTILINE)
        if "run: " in step and "run: echo" not in step:
            found.setdefault(where[1] if where else "", []).append(step)
    return found


def _only_what_it_set_up(job: str, manager: str) -> bool:
    """`ready`, with scripts of its own, has them required; `bare`, with none, is linted where a change touches it and
    its types only warn; the root's own scripts aren't run."""
    steps = _by_folder(job)
    if set(steps) - {"", "packages/ready", "packages/bare"} or f"{manager} run" in "".join(steps[""]):
        return False
    own = [re.search(r"run: (.+)", step)[1] for step in steps["packages/ready"]]
    linted, types = steps["packages/bare"]
    return (
        own == [f"{manager} run lint", f"{manager} run typecheck"]
        and not any("continue-on-error" in step for step in steps["packages/ready"])
        and "git diff -z --name-only" in linted and "biome lint" in linted.splitlines()[0]
        and "continue-on-error: true" in types and "tsc --noEmit" in types
    )  # fmt: skip


def _shop(manager: str) -> dict[str, str]:
    """A workspace whose root has its own lint and type scripts, one package that has too, and two with none."""
    root = {"devDependencies": TOOLS, "scripts": {**SCRIPTS, "lint": "turbo run lint"}}
    files = _workspace(manager, root=root, web={}, bare={}, ready={"scripts": SCRIPTS})
    return {**files, **{f"packages/{name}/tsconfig.json": "{}" for name in ("web", "bare", "ready")}}


def test_each_package_of_a_workspace_keeps_what_it_had_set_up_and_no_more(tmp_path: Path):
    """Whether the package is listed in the first setup, or later, when the root's own scripts had checked them all."""
    for manager in ("npm", "pnpm"):
        for later in (False, True):
            root = _repository(tmp_path / f"{manager}{later}", _shop(manager))
            if later:
                first = _job(_init(root), "lint")
                assert f"{manager} run typecheck" in first and "packages/" not in first
                _commit(root, "the first setup")
            text = _init(root, "--projects", "packages/web")
            assert _only_what_it_set_up(_job(text, "lint"), manager), (manager, later)
            own = _job(text, "lint-packages-web")
            assert "git diff -z --name-only" in own and "continue-on-error: true" in own  # the listed one, the same
            assert _only_what_it_set_up(_update(root)[1], manager)


def test_a_package_that_isnt_listed_is_linted_only_where_a_change_touches_it(tmp_path: Path):
    root = _repository(tmp_path / "ws", _shop("npm"))
    text = _init(root, "--projects", "packages/web")
    _commit(root, "the setup")
    linted = _asked(tmp_path, root, _job(text, "lint"), "packages/bare")
    for name, seen in (("packages/ready/src/a.ts", None), ("packages/bare/src/new.ts", ["src/new.ts"])):
        (root / name).write_text("export const changed = 1\n")
        _commit(root, name)
        assert linted("push") == seen


def test_a_problem_in_a_file_a_change_touches_fails_the_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = _repository(tmp_path / "old", {"package.json": _package(), **SOURCE})
    job = _job(_init(root), "lint")
    _commit(root, "the setup")
    (root / "src/a.ts").write_text("changed\n")
    _commit(root, "a change")
    step = job.partition("- name: biome lint on the changed files\n")[2].partition("\n      - ")[0]
    assert "continue-on-error" not in step
    assert _asked(tmp_path, root, job, ".")("push") == ["src/a.ts"]
    monkeypatch.setenv("BIOME_FAILS", "1")
    (tmp_path / "again").mkdir()
    with pytest.raises(subprocess.CalledProcessError):
        _asked(tmp_path / "again", root, job, ".")("push")


def test_a_linter_and_formatter_set_up_at_the_workspaces_root_are_each_packages_own(tmp_path: Path):
    root = {"devDependencies": {**TOOLS, "eslint": "10", "prettier": "3"}}
    files = {**_workspace(root=root, web={}, bare={}), "eslint.config.js": "", ".prettierrc": "{}"}
    text = _init(_repository(tmp_path, files), "--projects", "packages/web")
    wanted = ["npx --no-install eslint .", "npx --no-install prettier --check ."]
    for job in ("lint", "lint-packages-web"):
        assert _runs(_job(text, job)) == ["npm install", *wanted]


def test_a_new_workspace_is_checked_whole(tmp_path: Path):
    root = _repository(tmp_path / "new", _shop("npm"), history=False)
    _init(root)
    _commit(root, "the first setup")
    job = _job(_init(root, "--projects", "packages/web"), "lint")  # still a new project when a package is listed later
    assert "continue-on-error" not in job and "git diff" not in job and "@biomejs/biome@" in job
