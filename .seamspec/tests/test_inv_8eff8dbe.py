"""Rule (ADR-20261226-1e88): a TypeScript or JavaScript project's test job runs the Node versions the project declares.
The versions are taken from the lines SWERepo supports today, so the rule holds as Node's lines come and go."""

import json
import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo import node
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


OLDEST, *_, NEWEST = node.NODE_LINES


def _package(declared: str | None = None) -> str:
    engines = {"engines": {"node": declared}} if declared else {}
    return json.dumps({"devDependencies": {"vitest": "5"}, **engines})


def _versions(job: str) -> list[str]:
    matrix = re.search(r"^        node: (\[.*\])$", job, re.MULTILINE)
    return json.loads(matrix[1]) if matrix else re.findall(r'^          node-version: "(.+)"$', job, re.MULTILINE)


def test_the_test_job_runs_each_supported_line_engines_allows(tmp_path: Path):
    cases = [
        (f">={OLDEST}", list(node.NODE_LINES)),
        (f">={OLDEST}.1 <{NEWEST}", list(node.NODE_LINES[:-1])),
        (f"^{OLDEST} || ^{NEWEST}", [OLDEST, NEWEST]),
        (f"{NEWEST}.x", [NEWEST]),
        (None, [node.NODE_PIN]),  # it names none: the one SWERepo pins
    ]
    for i, (declared, lines) in enumerate(cases):
        root = _repository(tmp_path / str(i), {"package.json": _package(declared)})
        text = _init(root)
        job = _job(text, "test")
        assert _versions(_job(text, "lint")) == _versions(_job(text, "test-macos")) == lines[-1:], declared
        assert _versions(job) == lines, declared
        assert ("${{ matrix.node }}" in job) is (len(lines) > 1)  # the matrix is used, not only listed


def test_a_version_file_decides_in_every_job_and_only_in_its_own_project(tmp_path: Path):
    for name in (".nvmrc", ".node-version"):
        root = _repository(tmp_path / name.strip("."), {
            "web/package.json": _package(f">={OLDEST}"), f"web/{name}": f"{NEWEST}\n",
            "admin/package.json": _package(f"^{OLDEST}"),
        })  # fmt: skip
        text = _init(root, "--projects", "web,admin")
        for job in ("lint-web", "test-web", "test-macos-web"):
            assert f"node-version-file: web/{name}\n" in _job(text, job) and _versions(_job(text, job)) == []
        for job in ("lint-admin", "test-admin", "test-macos-admin"):
            assert "node-version-file" not in _job(text, job) and _versions(_job(text, job)) == [OLDEST]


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


def test_a_workspace_member_that_names_no_version_takes_its_workspaces(tmp_path: Path):
    tested = {"scripts": {"test": "vitest run"}}
    members = {"web": tested, "own": {**tested, "engines": {"node": f"^{OLDEST}"}}, "file": tested}
    listed = ("--projects", "packages/web,packages/own,packages/file")
    root = {"engines": {"node": f">={OLDEST}"}}
    own_file = {"packages/file/.nvmrc": f"{OLDEST}\n"}
    for manager in ("npm", "pnpm"):  # each names its members in its own way
        files = {**_workspace(manager, root=root, **members), **own_file}
        text = _init(_repository(tmp_path / manager, files), *listed)
        assert _versions(_job(text, "test-packages-web")) == list(node.NODE_LINES)
        assert _versions(_job(text, "test-packages-own")) == [OLDEST]
        for name in (".nvmrc", ".node-version"):
            top = {**files, name: f"{NEWEST}\n"}
            text = _init(_repository(tmp_path / f"{manager}{name}", top), *listed)
            for job in ("lint", "test", "test-macos"):  # every package is listed, so each has a macOS job
                assert f"node-version-file: {name}\n" in _job(text, f"{job}-packages-web")
                assert _versions(_job(text, f"{job}-packages-own")) == [OLDEST]  # what it declares comes first
                assert "node-version-file: packages/file/.nvmrc\n" in _job(text, f"{job}-packages-file")


def test_the_packages_not_listed_are_checked_on_the_workspaces_versions(tmp_path: Path):
    tested = {"scripts": {"test": "vitest run"}}
    members = {"web": tested, "other": {**tested, "engines": {"node": f"^{OLDEST}"}}}
    for manager in ("npm", "pnpm"):
        files = _workspace(manager, root={"engines": {"node": f"^{NEWEST}"}}, **members)
        text = _init(_repository(tmp_path / manager, files), "--projects", "packages/web")
        with_file = {**files, ".nvmrc": f"{NEWEST}\n"}
        named = _init(_repository(tmp_path / f"{manager}file", with_file), "--projects", "packages/web")
        for job in ("lint", "test", "test-macos"):
            assert _versions(_job(text, job)) == [NEWEST]
            assert "node-version-file: .nvmrc\n" in _job(named, job)
