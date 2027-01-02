"""Phase 14's SeamSpec for Node projects (ADR-20261226-1e88, change H): `hygiene/ci-tests@4` holds a Node project's own
test command, the seamspec job sets Node up where SeamSpec's vitest runner is on, and `[runners.pytest]` is added beside
it, never in its place."""

import importlib.util
import json
import re
import subprocess
import tomllib
from importlib.resources import files as resources
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import ci, rebuild
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OUTDATED, run_check
from swerepo.cli import app
from swerepo.init import NOTE, VITEST_TAKES_RULES, apply, make_plan, runner_steps
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
STORE = TemplateStore()
GO_MOD = "module example.com/app\n\ngo 1.24\n"
CRATE = '[package]\nname = "{}"\nversion = "0.1.0"\nedition = "2021"\n'
PYTHON = {"pyproject.toml": '[project]\nname = "app"\nrequires-python = ">=3.13"\n'}
CODE = "export const one = 1;\n"
CONFIG = 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n'
VITEST = '\n[runners.vitest]\nharness_dir = "tests/seamspec"\n'


def _package(test: str = "", **fields) -> str:
    return json.dumps({"name": "app", **({"scripts": {"test": test}} if test else {}), **fields}) + "\n"


def _app(test: str = "vitest run", lock: str = "package-lock.json", **fields) -> dict[str, str]:
    fields = {"devDependencies": {"vitest": "5.1.2"}, **fields}
    return {"package.json": _package(test, **fields), "src/index.ts": CODE, **({lock: "{}\n"} if lock else {})}


def _member(folder: str, test: str = "vitest run", **fields) -> dict[str, str]:
    fields = {"name": f"@shop/{folder.rpartition('/')[2]}", **fields}
    return {f"{folder}/package.json": _package(test, **fields), f"{folder}/src/index.ts": CODE}


SPACE = {"package.json": _package(workspaces=["apps/*", "packages/*"]), "package-lock.json": "{}\n",
         **_member("apps/web"), **_member("packages/a"), **_member("packages/b")}  # fmt: skip


def _repo(folder: Path, files: dict[str, str], **options) -> Path:
    root = make(git_init(folder), files)
    commit(root)
    apply(make_plan(root, hosts=[], **{"only": ["ci"], **options}), root)
    return root


def _rule(root: Path, name: str = "ci-tests"):
    """The rule's test as a module that reads `root`, where SeamSpec keeps it once locked."""
    import sys

    path = f".seamspec/tests/test_{name.replace('-', '_')}.py"
    code = STORE.get(ssc.HYGIENE[name].template).render({})
    make(root, {path: code, **({} if (root / ssc.CONFIG).is_file() else {ssc.CONFIG: CONFIG})})
    spec = importlib.util.spec_from_file_location("rule_under_test", root / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["rule_under_test"] = module
    spec.loader.exec_module(module)
    return module


def _said(root: Path) -> list[str]:
    """What the locked rule would say of the repository as it is."""
    commit(root, "as it is")
    module = _rule(root)
    return module._problems((root / WORKFLOW).read_text(), module._expected(root))


def _edit(root: Path, old: str, new: str, path: str = WORKFLOW) -> None:
    text = (root / path).read_text()
    assert old in text, old
    (root / path).write_text(text.replace(old, new))


def _job(text: str, name: str = "seamspec") -> str:
    found = re.search(rf"^  {name}:\n(?:(?:    .*)?\n)+", text, re.MULTILINE)
    assert found, name
    return found[0]


def _notes(plan) -> list[str]:
    return [a.note for a in plan.actions if a.verb == NOTE]


# --- hygiene/ci-tests@4 passes on what init writes, and fails once a project's tests stop running --------------------


@pytest.mark.parametrize(("files", "projects", "jobs"), [
    (_app(), [], ["test"]),
    (_app("node --test"), [], ["test"]),
    (_app("", devDependencies={"jest": "30.0.0"}), [], ["test"]),  # no script: the tool itself
    (_app("", devDependencies={}, scripts={"start": "node ."}), [], ["test"]),  # `npm test` fails until it has one
    (_app(lock="pnpm-lock.yaml"), [], ["test"]),
    (SPACE, [], ["test"]),
    ({**SPACE, "package.json": _package(), "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - apps/*\n",
      "package-lock.json": "", "pnpm-lock.yaml": "lock\n"}, ["apps/web"], ["test", "test-apps-web"]),
    (SPACE, ["apps/web"], ["test", "test-apps-web"]),
    (SPACE, ["apps/web", "packages/a", "packages/b"], ["test-apps-web", "test-packages-a", "test-packages-b"]),
    ({**SPACE, **_member("packages/b", "", devDependencies={"vitest": "5.1.2"}), "packages/b/src/b.test.ts": CODE},
     ["apps/web"], ["test", "test-apps-web"]),
    ({**SPACE, **_member("packages/a", ""), **_member("packages/b", "")}, ["apps/web"], ["test", "test-apps-web"]),
    ({f"web/{name}": text for name, text in SPACE.items()}, ["web", "web/apps/web"], ["test-web", "test-web-apps-web"]),
    ({**PYTHON, **_member("web")}, ["web"], ["test", "test-web"]),
    ({**PYTHON, **_app()}, [], ["test"]),  # Python keeps the root
    ({"go.mod": GO_MOD, "main.go": "package main\n", **_member("web")}, ["web"], ["test", "test-web"]),
    ({"package.json": _package(devDependencies={"prettier": "3"}), **_member("web")}, ["web"], ["test-web"]),
])  # fmt: skip
def test_ci_tests_4_passes_on_what_init_writes(tmp_path, files, projects, jobs):
    root = _repo(tmp_path / "repo", {k: v for k, v in files.items() if v}, projects=projects)
    assert [name for name, *_ in _rule(root)._expected(root)] == jobs
    assert _said(root) == []
    text = (root / WORKFLOW).read_text()
    tests = r"run: (?:pnpm test|npm test|npm run test .*|npx --no-install (?:vitest|jest) .*)$"
    (root / WORKFLOW).write_text(re.sub(rf"(?m){tests}", "run: npm run build", text))
    ran = {name for name, stack, *_ in _rule(root)._expected(root) if stack == "node"}
    assert {said.split()[0] for said in _said(root)} == ran  # each job's tests really are what it reads


def test_one_tested_member_doesnt_stand_for_the_rest(tmp_path):
    root = _repo(tmp_path / "repo", SPACE, projects=["apps/web"])
    step = "      - run: npm test\n        working-directory: packages/b\n"
    _edit(root, step, "")
    assert _said(root) == ["test doesn't run npm test, pnpm test, vitest or jest in packages/b"]
    make(root, {"packages/b/package.json": _package(name="@shop/b")})  # with no test, nothing asks for it
    assert _said(root) == []


def test_packages_recorded_as_not_covered_ask_for_no_root_job(tmp_path):
    root = _repo(tmp_path / "repo", SPACE, projects=["apps/web"])
    state = (root / ".swerepo.toml").read_text()
    make(
        root,
        {".swerepo.toml": state.replace("[projects]\n", '[projects]\nnot_covered = ["packages/a", "packages/b"]\n')},
    )
    apply(make_plan(root, hosts=[], update=True), root)
    assert not re.search(r"(?m)^  test:$", (root / WORKFLOW).read_text())
    assert [name for name, *_ in _rule(root)._expected(root)] == ["test-apps-web"]
    assert _said(root) == []


def test_a_members_deleted_script_never_hides(tmp_path):
    """`--if-present` counts only for every member at once, while one has a script."""
    root = _repo(tmp_path / "repo", SPACE)
    assert "npm run test --workspaces --if-present" in _job((root / WORKFLOW).read_text(), "test")
    for folder in ("apps/web", "packages/a"):
        make(root, {f"{folder}/package.json": _package()})
    assert _said(root) == []
    make(root, {"packages/b/package.json": _package()})
    assert _said(root) == ["test doesn't run npm test, pnpm test, vitest or jest at the root"]


def test_a_package_json_has_the_root_when_its_cargo_workspace_is_all_listed(tmp_path):
    files = {**_app(), "Cargo.toml": '[workspace]\nmembers = ["api"]\nresolver = "2"\n', "Cargo.lock": "version = 4\n",
             "api/Cargo.toml": CRATE.format("api"), "api/src/lib.rs": ""}  # fmt: skip
    root = _repo(tmp_path / "repo", files, projects=["api"])
    assert "npm test" in _job((root / WORKFLOW).read_text(), "test")
    assert _said(root) == []
    assert run_check(root, only=["ci"]).findings


@pytest.mark.parametrize(("files", "listed", "locked", "why"), [
    (_app(), [], 3, "doesn't accept npm, pnpm, vitest or jest, which run the tests of the root"),
    (_app(), [], 2, "doesn't accept npm, pnpm, vitest or jest, which run the tests of the root"),
    (_app(), [], 4, None),
    ({**PYTHON, **_member("web")}, ["web"], 3, "doesn't accept npm, pnpm, vitest or jest, which run the tests of web/"),
    ({**PYTHON, **_app()}, [], 3, None),  # Python keeps the root's jobs
    ({"go.mod": GO_MOD}, [], 3, None),
    ({"package.json": _package(devDependencies={"prettier": "3"}), **PYTHON}, [], 3, None),
])  # fmt: skip
def test_a_locked_ci_tests_is_outgrown_only_by_a_node_project(tmp_path, files, listed, locked, why):
    root = make(git_init(tmp_path / "repo"), files)
    commit(root)
    assert ssc.outgrown(root, "ci-tests", listed, [], locked, (), list(files)) == why


def test_a_locked_charts_rule_is_outgrown_by_a_node_root(tmp_path):
    root = make(git_init(tmp_path / "repo"), {**_app(), **_member("web")})
    said = "doesn't count the root's TypeScript or JavaScript project"
    assert ssc.outgrown(root, "charts", ["web"], [], 1, (), list(_app())) == said
    assert ssc.outgrown(root, "charts", ["web"], [], 2, (), list(_app())) is None
    make(root, PYTHON)
    assert ssc.outgrown(root, "charts", ["web"], [], 1, (), list(_app())) is None


def test_charts_2_counts_the_root_as_init_does(tmp_path):
    root = _repo(tmp_path / "repo", {**_app(), **_member("web")}, only=["ci", "deploy"], projects=["web"],
                 charts={".": "service"})  # fmt: skip
    module = _rule(root, "charts")
    assert module._problems(root) == []
    state = root / ".swerepo.toml"
    assert ssc.applies(root, "charts", "docs/adr")
    state.write_text(re.sub(r'(?m)^\[deploy\.charts\."?\."?\]\n(?:.+\n)+', "", state.read_text()))
    assert ".: neither a chart nor recorded as not deployed" in module._problems(root)


# --- the seamspec job sets Node up where the vitest runner is on ---------------------------------------------------


def test_the_seamspec_job_installs_the_root_beside_the_venv(tmp_path):
    root = _repo(tmp_path / "repo", _app(engines={"node": ">=22 <25"}))
    job = _job((root / WORKFLOW).read_text())
    order = ["uv venv", "uv pip install pytest==", "actions/setup-node@", 'node-version: "24"', "cache: npm",
             "cache-dependency-path: package-lock.json", "run: npm ci", "seamspec doctor"]  # fmt: skip
    assert [job.index(part) for part in order] == sorted(job.index(part) for part in order)
    for step in job.split("      - ")[1:]:
        if "npm ci" in step or "setup-node" in step:
            assert step.startswith("if: steps.setup.outputs.on == 'true'\n")
    record = tomllib.loads((root / ".swerepo.toml").read_text())["files"][WORKFLOW]
    assert record["inputs"]["seamspec_node"] == "npm,24,package-lock.json"
    assert ci.render_workflow(STORE, rebuild.workflow_from(record["inputs"]))[1] == (root / WORKFLOW).read_text()


@pytest.mark.parametrize(("files", "expected", "missing"), [
    (_app(lock="pnpm-lock.yaml"), ["npm install --global", "run: pnpm install --frozen-lockfile",
                                   "package-manager-cache: false"], ["cache: npm"]),
    (_app(lock=""), ["run: npm install", "package-manager-cache: false"], ["npm ci"]),
    ({**_app(), ".nvmrc": "24\n"}, ["node-version-file: .nvmrc"], ["node-version: "]),
    ({**_app(), **PYTHON}, ["setup-node", "run: npm ci"], ["uv venv"]),  # a Python root with vitest beside it
    (_app(devDependencies={"jest": "30.0.0"}), ["uv venv"], ["setup-node", "npm"]),  # SeamSpec 0.1 has no jest runner
    (_app("yarn test", lock="yarn.lock", devDependencies={"vitest": "5"}) | PYTHON, ["uv "], ["setup-node"]),
    (PYTHON, ["uv "], ["setup-node"]),
])  # fmt: skip
def test_what_the_seamspec_job_installs(tmp_path, files, expected, missing):
    root = _repo(tmp_path / "repo", files)
    job = _job((root / WORKFLOW).read_text())
    assert all(part in job for part in expected) and not any(part in job for part in missing), job
    pnpm = re.search(r"      - name: pnpm\n(.*)\n", job)
    assert pnpm is None or pnpm[1] == "        if: steps.setup.outputs.on == 'true'"


def test_a_workspace_whose_packages_are_all_listed_still_installs_its_root(tmp_path):
    files = {**SPACE, "package.json": _package(workspaces=["apps/*", "packages/*"], devDependencies={"vitest": "5"})}
    root = _repo(tmp_path / "repo", files, projects=["apps/web", "packages/a", "packages/b"])
    assert "run: npm ci" in _job((root / WORKFLOW).read_text())


@pytest.mark.parametrize("projects", [[], ["apps/web"], ["apps/web", "packages/a", "packages/b"]])
def test_the_seamspec_job_builds_what_the_workspaces_packages_use(tmp_path, projects):
    """A rule may test any package, and each needs the ones it uses built, as its own jobs build them (found by the
    trial on GitHub: a rule about apps/web passed here and failed there)."""
    used = {"vitest": "5", "@shop/c": "*"}  # packages/c: only the root uses it
    files = {
        **SPACE, "package.json": _package(workspaces=["apps/*", "packages/*"], devDependencies=used),
        **_member("apps/web", dependencies={"@shop/a": "*"}), **_member("packages/a", dependencies={"@shop/b": "*"}),
        **_member("packages/c"),
    }  # fmt: skip
    root = _repo(tmp_path / "repo", files, projects=projects)
    job = _job((root / WORKFLOW).read_text())
    step = ("      - if: steps.setup.outputs.on == 'true'\n        run: npm run build --if-present\n"
            "        working-directory: {}\n")  # fmt: skip
    order = ["run: npm ci", step.format("packages/b"), step.format("packages/a"), step.format("packages/c"),
             "seamspec doctor"]  # fmt: skip
    assert [job.index(part) for part in order] == sorted(job.index(part) for part in order)
    assert job.count("npm run build") == 3
    record = tomllib.loads((root / ".swerepo.toml").read_text())["files"][WORKFLOW]["inputs"]
    assert record["seamspec_node"] == "npm,26,package-lock.json,packages/b,packages/a,packages/c"
    assert ci.render_workflow(STORE, rebuild.workflow_from(record))[1] == (root / WORKFLOW).read_text()


def test_the_seamspec_job_leaves_out_what_is_recorded_as_not_covered(tmp_path):
    """Review P14-T02: a package recorded as not covered may not build, and no covered one uses it. One that a covered
    package uses is still built."""
    files = {
        "package.json": _package(workspaces=["apps/*", "packages/*", "legacy/*"]), "package-lock.json": "{}\n",
        ssc.CONFIG: CONFIG + VITEST, **_member("apps/web", dependencies={"@shop/common": "*"}),
        **_member("packages/common", dependencies={"@shop/kit": "*"}), **_member("legacy/kit"),
        **_member("legacy/app", dependencies={"@shop/sdk": "*"}), **_member("legacy/sdk"),
    }  # fmt: skip
    root = _repo(tmp_path / "repo", files, projects=["apps/web"], only=["ci", "docs"])
    assert "working-directory: legacy/sdk" in _job((root / WORKFLOW).read_text())
    record = (root / ".swerepo.toml").read_text()
    skipped = '[projects]\nnot_covered = ["legacy/app", "legacy/sdk", "legacy/kit"]\n'
    (root / ".swerepo.toml").write_text(record.replace("[projects]\n", skipped, 1))
    commit(root)

    def behind() -> bool:
        return any(f.item == "seamspec.vitest" for f in run_check(root, only=["ci", "seamspec"]).findings)

    assert behind()
    apply(make_plan(root, hosts=[], update=True), root)
    job = _job((root / WORKFLOW).read_text())
    assert "legacy/sdk" not in job and job.index("legacy/kit") < job.index("packages/common")
    assert not behind()


def test_the_config_decides_once_there_is_one(tmp_path):
    root = make(git_init(tmp_path / "repo"), {**_app(), ssc.CONFIG: CONFIG})
    assert not ssc.vitest_on(root)
    make(root, {ssc.CONFIG: CONFIG + VITEST, "package.json": _package("vitest run")})
    assert ssc.vitest_on(root)
    (root / ssc.CONFIG).unlink()
    assert not ssc.vitest_on(root)
    make(root, {"package.json": _package(peerDependencies={"vitest": "5"})})  # SeamSpec reads all four lists
    assert ssc.vitest_on(root)


def test_a_node_only_repository_gets_seamspecs_own_workflow_with_the_same_setup(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), _app(lock="pnpm-lock.yaml"))
    commit(root)
    plan = make_plan(root, only=["docs", "seamspec"], hosts=[], terminal=True)
    text = next(a for a in plan.actions if a.path == ssc.WORKFLOW).content or ""
    order = ["      - run: uv venv\n", "      - uses: actions/setup-node@", "      - name: pnpm\n        env:\n",
             "      - run: pnpm install --frozen-lockfile\n", "      - name: seamspec doctor"]  # fmt: skip
    assert [text.index(part) for part in order] == sorted(text.index(part) for part in order)
    assert "steps.setup" not in text  # this workflow exists only where SeamSpec is set up


def test_check_follows_the_runner_and_update_brings_the_job_along(tmp_path):
    root = _repo(tmp_path / "repo", {**_app(lock=""), ssc.CONFIG: CONFIG}, only=["ci", "docs"])

    def found() -> object:
        return {f.item: f for f in run_check(root, only=["ci", "seamspec"]).findings}.get("seamspec.vitest")

    assert "setup-node" not in _job((root / WORKFLOW).read_text()) and found() is None
    make(root, {ssc.CONFIG: CONFIG + VITEST})
    assert (
        found().status == OUTDATED and "doesn't set Node up as SeamSpec's rules in TypeScript need" in found().message
    )
    apply(make_plan(root, hosts=[], update=True), root)
    assert found() is None and "run: npm install" in _job((root / WORKFLOW).read_text())
    make(root, {"package-lock.json": "{}\n"})
    commit(root, "a lock file")
    assert found().status == OUTDATED
    apply(make_plan(root, hosts=[], update=True), root)
    assert found() is None and "run: npm ci" in _job((root / WORKFLOW).read_text())
    make(root, {ssc.CONFIG: CONFIG})
    assert "sets Node up, and no rule runs with vitest" in found().message


def test_check_follows_seamspecs_own_workflow_too(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), {**_app(), ssc.CONFIG: CONFIG + VITEST})
    commit(root)
    apply(make_plan(root, only=["docs", "seamspec"], hosts=[]), root)

    def found() -> list:
        return [f for f in run_check(root, only=["seamspec"]).findings if f.item == "seamspec.vitest"]

    assert "setup-node" in (root / ssc.WORKFLOW).read_text() and found() == []
    make(root, {".nvmrc": "24\n"})
    commit(root, "a Node version")
    assert [f.path for f in found()] == [ssc.WORKFLOW]
    make(root, {ssc.CONFIG: CONFIG})
    assert "no rule runs with vitest" in found()[0].message


@pytest.mark.parametrize("line", [
    "npm,24", "yarn,24,", "npm,latest,", "npm,24,pnpm-lock.yaml", "npm,24; rm,", "npm,../.nvmrc,", "npm,24,x.json", "",
    "npm,24,,../a", "npm,24,,a b", "npm,24,,", "npm,24,,a,a",
])  # fmt: skip
def test_a_record_swerepo_wouldnt_write_is_refused(line):
    with pytest.raises(ValueError):
        ci.NodeInstall.from_line(line)


# --- [runners.pytest] beside [runners.vitest], and what the person is told ------------------------------------------


def test_the_pytest_table_is_added_and_vitests_stays(tmp_path, monkeypatch):
    """SeamSpec writes no commented-out pytest table where it found vitest, so there is none to uncomment."""
    fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = make(git_init(tmp_path / "repo"), _app())
    monkeypatch.setattr("swerepo.cli._interactive", lambda *a, **k: True, raising=False)
    apply(make_plan(root, only=["docs", "seamspec"], hosts=[], terminal=True), root)
    subprocess.run([str(fake.script), "init"], cwd=root, check=True)
    before = (root / ssc.CONFIG).read_text()
    assert "[runners.vitest]" in before and "[runners.pytest]" not in before and ssc.runner_left_out(root)
    step = next(s for s in runner_steps(root, table=True) if ssc.CONFIG in s)
    said, _, table = step.partition(":\n")
    assert said == f"in {ssc.CONFIG}, add the [runners.pytest] table below and keep every other"
    short = next(s for s in runner_steps(root) if ssc.CONFIG in s)
    assert "\n" not in short and "uncomment" not in short and "swerepo init prints it" in short
    (root / ssc.CONFIG).write_text(before + "\n" + table + "\n")
    assert set(tomllib.loads((root / ssc.CONFIG).read_text())["runners"]) == {"pytest", "vitest"}
    assert ssc.runner_configured(root) and ssc.pytest_ini_missing(root)  # so `seamspec init` runs again and writes it


def test_with_no_pytest_runner_a_run_changes_nothing_and_gives_the_steps(tmp_path, monkeypatch):
    """Review P14-T01: the plan listed rules to propose, so the run cut a setup branch, wrote nothing and left the
    person on it."""
    fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    files = {**_app("vitest run --exclude 'tests/seamspec/**'"), ssc.CONFIG: 'mode = "advisory"\n' + VITEST}
    root = make(git_init(tmp_path / "repo"), files)
    commit(root)
    cli = CliRunner()
    first = cli.invoke(app, ["init", "--path", str(root), "--only", "docs,seamspec", "--yes"])
    assert first.exit_code == 0 and "give SeamSpec its pytest runner" in first.output.split("What's left")[1]
    commit(root)
    subprocess.run(["git", "branch", "-q", "-M", "main"], cwd=root, check=True)
    for command in (["init", "--only", "seamspec", "--yes"], ["update", "--only", "seamspec", "--yes"]):
        done = cli.invoke(app, [*command, "--path", str(root)])
        assert done.exit_code == 0, done.output
        assert " propose " not in done.output and "proposed once SeamSpec has a pytest runner" in done.output
        assert f"{ssc.NO_RUNNER}: nothing is proposed until it has one" in done.output
        steps = done.output.split("\nTo add them:\n")[1] if "\nTo add them:\n" in done.output else ""
        assert ssc.PYTEST_PRESET.splitlines()[1] in steps and "swerepo init --only seamspec (in a terminal)" in steps
        branches = subprocess.run(
            ["git", "branch", "--format=%(refname:short)"], cwd=root, capture_output=True, text=True
        )
        assert branches.stdout.split() == ["main"]
    assert not fake.ran("propose")
    make(root, {".seamspec/invariants/inv_11111111.json": json.dumps(
        {"id": "inv_11111111", "title": "One of ours", "status": "LOCKED"})})  # fmt: skip
    assert make_plan(root, hosts=[], terminal=True).seamspec_ask == []  # nothing is proposed, so nothing to ask


def test_the_table_is_seamspecs_own():
    preset = resources("seamspec").joinpath("templates/runners/pytest.toml").read_text(encoding="utf-8")
    assert tomllib.loads(ssc.PYTEST_PRESET) == tomllib.loads(preset)


def test_a_config_with_the_table_commented_out_is_still_uncommented(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"go.mod": GO_MOD, ssc.CONFIG: '# [runners.pytest]\n# cmd = ["pytest"]\n'})
    assert any("uncomment the [runners.pytest] table" in step for step in runner_steps(root, table=True))


@pytest.mark.parametrize(("files", "takes"), [
    (_app(), True),
    (_app("npm run unit", scripts={"test": "npm run unit", "unit": "vitest"}), True),
    (_app("vitest run --exclude 'tests/seamspec/**'"), False),
    (_app("vitest run --dir src"), False),
    (_app("node --test"), False),
    ({**_app(), "vitest.config.ts": "export default { test: { include: ['src/**/*.test.ts'] } }\n"}, False),
    ({**_app(), "vite.config.mts": "export default { test: { exclude: ['tests/seamspec/**'] } }\n"}, False),
    ({**_app(), "vitest.config.ts": "export default { test: { globals: true } }\n"}, True),
])  # fmt: skip
def test_whether_the_projects_tests_would_run_seamspecs_rules(tmp_path, files, takes):
    root = make(git_init(tmp_path / "repo"), {**files, ssc.CONFIG: CONFIG + VITEST})
    assert ssc.vitest_takes_rules(root) is takes

    def found() -> list:
        return [f for f in run_check(root, only=["seamspec"]).findings if f.item == "seamspec.vitest-tests"]

    assert found() == []  # no rule in TypeScript yet
    make(root, {"tests/seamspec/inv_0a1b2c3d.test.ts": CODE})
    commit(root)
    assert [(f.status, f.blocking) for f in found()] == ([(MISSING, False)] if takes else [])


def test_the_run_that_sets_seamspec_up_says_what_to_know(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)

    def notes(name: str, files: dict[str, str], **options) -> list[str]:
        root = make(git_init(tmp_path / name), files)
        commit(root)
        return _notes(make_plan(root, only=["ci", "seamspec"], hosts=[], terminal=True, **options))

    assert VITEST_TAKES_RULES in notes("own", _app())
    services = {**PYTHON, **_member("web", devDependencies={"vitest": "5"})}
    below = "SeamSpec looks for vitest only in a package.json at the root, so rules for web can't be written in"
    assert any(note.startswith(below) for note in notes("services", services, projects=["web"]))
    yarn = notes("yarn", {**PYTHON, **_app(lock="yarn.lock")})
    assert any(note.startswith("SeamSpec's rules in TypeScript don't run in CI: the root's package.json uses yarn")
               for note in yarn)  # fmt: skip
    assert not any("TypeScript" in note or "vitest" in note for note in notes("python", PYTHON))
    assert not any("vitest" in note for note in notes("set-up", {**_app(), ssc.CONFIG: CONFIG + VITEST}))


def test_a_second_init_writes_nothing(tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    root = _repo(tmp_path / "repo", _app(), only=["ci", "docs"])
    make(root, {ssc.CONFIG: CONFIG + VITEST})  # what `seamspec init` wrote after the files
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--yes"])
    assert done.exit_code == 0 and "Nothing to do." in done.output, done.output
