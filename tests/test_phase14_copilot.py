"""What Copilot's review of the Phase 14 pull request found (swerepo/swerepo#73), each as it was shown to go wrong.

How npm and pnpm choose between a workspace's package and the registry's, and when they run hooks, was tried with
npm 11.19 and pnpm 12.30, offline."""

import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from test_phase13_hygiene import rule

from swerepo import boundaries, ci, node, privacy, rebuild, start
from swerepo.check import run_check
from swerepo.detect import list_files
from swerepo.init import apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
SCRIPTS = {"test": "node --test", "lint": "eslint ."}


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _member(folder: str, name: str, **fields) -> dict[str, str]:
    return {f"{folder}/package.json": _package(name=name, **fields), f"{folder}/src/a.ts": ""}


def _workspace(manager: str = "npm", settings: str = "", **fields) -> dict[str, str]:
    if manager == "npm":
        return {"package.json": _package(name="shop", workspaces=["packages/*"], **fields), "package-lock.json": "{}\n"}
    return {"package.json": _package(name="shop", **fields), "pnpm-lock.yaml": "",
            "pnpm-workspace.yaml": f'packages:\n  - "packages/*"\n{settings}'}  # fmt: skip


def _repo(tmp_path: Path, *files: dict[str, str]) -> Path:
    root = make(git_init(tmp_path), {name: text for one in files for name, text in one.items()})
    commit(root)
    return root


def _read(root: Path, folder: str = ".", listed: tuple[str, ...] = ()) -> node.Found:
    return node.read(root, folder, list_files(root), listed)


def _init(root: Path, **options):
    plan = make_plan(root, hosts=[], **{"only": ["ci"], **options})
    apply(plan, root)
    return plan


def _job(text: str, name: str) -> str:
    return re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", text, re.MULTILINE | re.DOTALL)[1]


# --- the workflow's step ids ----------------------------------------------------------------------------------------


def test_members_whose_names_read_alike_have_a_types_step_each(tmp_path):
    has = {"scripts": SCRIPTS, "devDependencies": {"typescript": "5.9.3"}}
    folders = ("packages/api-web", "packages/api.web", "packages/api_web")
    members = [{**_member(one, one[9:], **has), f"{one}/tsconfig.json": "{}"} for one in folders]
    root = _repo(tmp_path, _workspace(), _member("packages/app", "app", scripts=SCRIPTS), *members)
    _init(root, projects=["packages/app"])
    lint = _job((root / WORKFLOW).read_text(), "lint")
    ids = re.findall(r"id: (types\S*)", lint)
    assert ids == ["types-packages-api-web", "types-packages-api-web-2", "types-packages-api-web-3"]
    assert re.findall(r"steps\.(\S+)\.outcome", lint) == ids


# --- npm logins -----------------------------------------------------------------------------------------------------

HOST, SECRET = "//registry.test.com/:", "abc" + "123"


@pytest.mark.parametrize(("value", "held"), [
    (f'"#{SECRET}"', True), (f"'#{SECRET}'", True), (f'"a;{SECRET}"  ', True),  # in quotes, ini reads it whole
    (f"#{SECRET}", False), (f'"" ; {SECRET}', False), ('"${NPM_TOKEN}"', False),
    (f"${{NPM_TOKEN-{SECRET}}}", True), (f'"${{NPM_TOKEN-{SECRET}}}"', True), (f"${{NPM_TOKEN:-{SECRET}}}", True),
    ("${NPM_TOKEN-}", False), ("${NPM_TOKEN:-}", False), ("${NPM_TOKEN?}", False),
])  # fmt: skip
def test_a_login_in_quotes_or_as_a_default_is_found(value, held):
    assert privacy.line_kinds(".npmrc", f"{HOST}_authToken={value}", set()) == (["npm token"] if held else [])


# --- what Prettier reads in a workspace below the root --------------------------------------------------------------


def test_a_workspace_below_the_root_keeps_its_prettier_off_swerepos_files(tmp_path):
    scripts = {"lint": "prettier --check ."}
    root = _repo(tmp_path, {
        "pyproject.toml": '[project]\nname = "shop"\nversion = "1"\nrequires-python = ">=3.12"\n', "shop.py": "",
        "front/package.json": _package(workspaces=["apps/*"], scripts=scripts, devDependencies={"prettier": "3"}),
        "front/package-lock.json": "{}\n",
        **_member("front/apps/web", "web", scripts=SCRIPTS), **_member("front/apps/admin", "admin", scripts=SCRIPTS),
    })  # fmt: skip
    plan = _init(root, only=["ci", "docs"], projects=["front", "front/apps/web"], service_docs=True)
    ignored = (root / "front/.prettierignore").read_text()
    assert "/apps/web/docs/progress/" in ignored
    assert any("front's own script checks them too" in line for line in plan.before_merge)


# --- a member that only holds tests ---------------------------------------------------------------------------------


@pytest.mark.parametrize("folder", ["tests", "test"])
def test_a_member_that_only_holds_tests_has_them_run(tmp_path, folder):
    only_tests = {"packages/e2e/package.json": _package(name="e2e", scripts={"test": "vitest run"}),
                  f"packages/e2e/{folder}/e2e.test.ts": "", ".seamspec/config.toml": ""}  # fmt: skip
    root = _repo(tmp_path, _workspace(), _member("packages/web", "web", scripts=SCRIPTS), only_tests)
    _init(root, projects=["packages/web"])
    assert "        working-directory: packages/e2e" in _job((root / WORKFLOW).read_text(), "test")
    module = rule(root, "ci-tests")
    make(root, {".swerepo.toml": '[projects]\nlisted = ["packages/web"]\n'})
    assert ("test", "node", [("packages/e2e", False)]) in module._expected(root)


def test_a_member_that_only_holds_types_or_settings_has_no_jobs(tmp_path):
    root = _repo(tmp_path, _workspace(), _member("packages/web", "web", scripts=SCRIPTS), {
        "packages/types/package.json": _package(name="types"), "packages/types/tests/index.d.ts": "",
        "packages/cfg/package.json": _package(name="cfg"), "packages/cfg/scripts/build.js": "",
    })  # fmt: skip
    assert not _read(root, listed=("packages/web",)).members


# --- which packages are the workspace's own -------------------------------------------------------------------------

LINKS = "linkWorkspacePackages: true\n"


@pytest.mark.parametrize(("manager", "version", "spec", "own"), [
    ("npm", "1.0.0", "^1.0.0", True), ("npm", "1.0.0", "^2.0.0", False), ("npm", "1.0.0", "*", True),
    ("npm", "1.0.0", "", True), ("npm", "1.0.0", "latest", False), ("npm", None, "^1.0.0", False),
    ("npm", None, "*", True), ("npm", "0.2.0", "^0.1.0", False), ("npm", "0.0.2", "^0.0.1", False),
    ("npm", "0.2.5", "^0.2", True), ("npm", "0.5.0", "^0", True), ("npm", "1.0.0", "^2 || 1.x", True),
    ("npm", "1.0.0-beta.1", "^1.0.0", False), ("npm", "1.0.0-beta.1", "*", True),
    ("npm", "1.0.0-beta.2", "^1.0.0-beta.1", True), ("npm", "1.0.0-beta.1", ">=0.5", False),
    ("npm", "1.0.0", "../ui", True), ("npm", "1.0.0", "file:../ui", True), ("npm", "1.0.0", "packages/ui", False),
    ("pnpm", "1.0.0", "^1.0.0", False), ("pnpm", "1.0.0", "workspace:^2.0.0", True), ("pnpm", "1.0.0", "../ui", True),
    ("pnpm linked", "1.0.0", "^1.0.0", True), ("pnpm linked", "1.0.0", "^2.0.0", False),
    ("pnpm linked", "1.0.0", "latest", True), ("pnpm linked", None, "^1.0.0", False),
    ("pnpm linked", None, "*", True), ("pnpm linked", "1.0.0-beta.1", "^1.0.0", False),
])  # fmt: skip
def test_the_workspaces_package_is_used_only_where_its_manager_does(tmp_path, manager, version, spec, own):
    """One answer for what CI builds first, what needs an ADR, and what crosses a boundary (the locked rule's too)."""
    held = {"version": version} if version else {}
    files = _workspace(manager.split()[0], LINKS if "linked" in manager else "")
    files |= {".seamspec/config.toml": ""}
    web = _member("packages/web", "web", scripts=SCRIPTS, dependencies={"@shop/ui": spec})
    root = _repo(tmp_path, files, web, _member("packages/ui", "@shop/ui", **held))
    listing = list_files(root)
    assert _read(root, "packages/web").builds == (("packages/ui",) if own else ())
    assert node.runtime(root, "packages/web", listing, []).outside == (frozenset() if own else {"@shop/ui"})
    projects = ["packages/web", "packages/ui"]
    assert bool(boundaries.crossings(root, projects, [], listing)) is own
    make(root, {".swerepo.toml": f"[projects]\nlisted = {json.dumps(projects)}\n"})
    assert bool(rule(root, "service-boundaries")._crossings(root)) is own


def test_a_bare_path_is_built_whatever_its_package_is_called(tmp_path):
    web = _member("packages/web", "web", scripts=SCRIPTS, dependencies={"util": "../common"})
    root = _repo(tmp_path, _workspace(), web, _member("packages/common", "common"))
    assert _read(root, "packages/web").builds == ("packages/common",)


@pytest.mark.parametrize(("pnpm", "linked"), [("pnpm@10.6.0", True), ("pnpm@12.30.1", False)])
def test_pnpm_11_and_later_dont_read_that_setting_from_npmrc(tmp_path, pnpm, linked):
    root = make(tmp_path, {**_workspace("pnpm", packageManager=pnpm), ".npmrc": "link-workspace-packages=true\n"})
    assert node.links_members(root, ".") is linked


# --- Node versions --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("declared", "versions"), [
    ("22.18.0", ("22.18.0",)), ("<=22.18.0", (">=22.0.0 <22.18.1",)), (">=22.4 <22.10", (">=22.4.0 <22.10.0",)),
    ("22.4.x || ~22.6.1", (">=22.6.1 <22.7.0",)), ("22.4.0 || ^22.10.0", ("22",)), (">=22.18", ("22", "24", "26")),
    (">=22 <24.5", ("22", ">=24.0.0 <24.5.0")), ("20.11.1", ("20.11.1",)),
])  # fmt: skip
def test_ci_never_tests_a_node_the_project_refuses(declared, versions):
    assert node.lines_allowed(declared) == versions
    assert all(node.valid_version(one) for one in versions)


def test_a_range_that_stops_inside_a_line_reaches_the_workflow(tmp_path):
    files = {"package-lock.json": "{}\n", "src/a.ts": "", ".seamspec/config.toml": "[runners.pytest]\n"}
    manifest = _package(engines={"node": ">=22.4 <24.5"}, scripts=SCRIPTS, devDependencies={"vitest": "5"})
    root = _repo(tmp_path, {**files, "package.json": manifest})
    _init(root)
    text = (root / WORKFLOW).read_text()
    assert 'node: ["22", ">=24.0.0 <24.5.0"]' in _job(text, "test")
    assert 'node-version: ">=24.0.0 <24.5.0"' in _job(text, "lint")
    recorded = tomllib.loads((root / ".swerepo.toml").read_text())["files"][WORKFLOW]["inputs"]
    assert ci.render_workflow(TemplateStore(), rebuild.workflow_from(recorded), 8)[1] == text
    assert not make_plan(root, only=["ci"], hosts=[]).changes
    installed = ci.NodeInstall.of(root, list_files(root))
    assert ci.NodeInstall.from_line(installed.line) == installed
    assert 'node-version: ">=24.0.0 <24.5.0"' in ci.seamspec_node_steps(TemplateStore(), installed, guard=True)


@pytest.mark.parametrize("version", ["22.18", ">=22.4.0", "22; rm", "$(id)", ">=22.4.0 <22.10.0 ", "latest", 22])
def test_only_a_version_written_by_swerepo_is_read_back(version):
    assert not node.valid_version(version)


def test_an_ended_line_is_named_whatever_part_of_it_is_allowed(tmp_path):
    root = make(git_init(tmp_path), {"package.json": _package(engines={"node": "20.11.1"}), "a.js": ""})
    assert any("allows only Node 20, which no longer" in note for note in _read(root).notes)


# --- the scripts npm and pnpm run around a script -------------------------------------------------------------------


@pytest.mark.parametrize(("files", "runs"), [
    ({"package-lock.json": "{}"}, True),
    ({"package-lock.json": "{}", ".npmrc": "ignore-scripts=true\n"}, False),
    ({"package-lock.json": "{}", ".npmrc": "ignore-scripts=true\nignore-scripts=false\n"}, True),
    ({"pnpm-lock.yaml": ""}, True),
    ({"pnpm-lock.yaml": "", "pnpm-workspace.yaml": "enablePrePostScripts: false\n"}, False),
    ({"pnpm-lock.yaml": "", ".npmrc": "enable-pre-post-scripts=false\n"}, True),  # pnpm 12 doesn't read it there
    ({"pnpm": "pnpm@10.6.0", ".npmrc": "enable-pre-post-scripts=false\n"}, False),
    ({"pnpm": "pnpm@8.15.0"}, False),
    ({"pnpm": "pnpm@8.15.0", ".npmrc": "enable-pre-post-scripts=true\n"}, True),
])  # fmt: skip
@pytest.mark.parametrize("lint", ["eslint .", "npm run check"])
def test_a_hook_that_repairs_means_the_script_repairs(tmp_path, files, runs, lint):
    named = {"packageManager": files["pnpm"]} if "pnpm" in files else {}
    scripts = {"lint": lint, "check": "eslint .", "prelint" if lint == "eslint ." else "postcheck": "eslint . --fix"}
    make(tmp_path, {name: text for name, text in files.items() if name != "pnpm"})
    make(tmp_path, {"package.json": _package(scripts=scripts, **named)})
    checks, notes = node.choose_checks(tmp_path, ".")
    assert ("script:lint" in checks) is not runs
    assert any("its lint script changes files" in note for note in notes) is runs


def test_a_hook_without_its_script_runs_nothing(tmp_path):
    make(tmp_path, {"package.json": _package(scripts={"prelint": "eslint . --fix"})})
    assert node.choose_checks(tmp_path, ".") == (["script:test", node.PINNED_BIOME], [])


# --- project references before TypeScript 5.6 -----------------------------------------------------------------------

NPM_LOCK = '{{\n  "packages": {{\n    "node_modules/typescript": {{\n      "version": "{}"\n    }}\n  }}\n}}\n'


@pytest.mark.parametrize(("spec", "lock", "command"), [
    ("5.5.4", {}, "tsc -b"), ("~5.5.0", {}, "tsc -b"), ("^5.5.0", {}, "tsc -b --noEmit"),
    ("5.6.2", {}, "tsc -b --noEmit"), ("^7.0.0", {}, "tsc -b --noEmit"), ("latest", {}, "tsc -b --noEmit"),
    ("^5.5.0", {"package-lock.json": NPM_LOCK.format("5.5.4")}, "tsc -b"),
    ("^5.5.0", {"package-lock.json": NPM_LOCK.format("5.9.3")}, "tsc -b --noEmit"),
    ("^5.5.0", {"pnpm-lock.yaml": "packages:\n\n  typescript@5.5.4:\n    resolution: {}\n"}, "tsc -b"),
    ("^5.5.0", {"pnpm-lock.yaml": "packages:\n\n  typescript@4.9.5:\n\n  typescript@5.8.2:\n"}, "tsc -b --noEmit"),
])  # fmt: skip
def test_types_with_references_are_checked_in_words_their_tsc_knows(tmp_path, spec, lock, command):
    make(tmp_path, {"package.json": _package(devDependencies={"typescript": spec}), "a.ts": "", **lock,
                    "tsconfig.json": '{"files": [], "references": [{"path": "./src"}]}'})  # fmt: skip
    check = node.choose_checks(tmp_path, ".")[0][-1]
    assert node.command(check, "npm") == f"npx --no-install {command}"
    assert not node.strict_already([check])


# --- what is built before a workspace's own checks ------------------------------------------------------------------


@pytest.mark.parametrize(("script", "builds"), [
    ("turbo run test", True), ("npx turbo run test", True), ("npx --no-install nx run-many -t test", True),
    ("pnpm exec turbo run test", True), ("NODE_ENV=test turbo run test", True), ("npm run build && vitest run", True),
    ("npm run build:libs && vitest run", True), ("pnpm build && vitest run", True), ("pnpm -r build; vitest", True),
    ("pnpm --filter common run build && vitest run", True), ("npm run -w packages/common build && vitest run", True),
    ("vitest run tests/build.test.ts", False), ("vitest run build", False), ("npm run unit -- build", False),
    ("pnpm --filter build test", False), ("node scripts/nx.js", False), ("vitest run --project build", False),
    ("npm test -- turbo", False),
])  # fmt: skip
def test_only_a_build_command_stands_for_the_builds(tmp_path, script, builds):
    web = _member("packages/web", "web", dependencies={"common": "*"})
    scripts = {"test": script, "lint": script}
    root = _repo(tmp_path, _workspace(scripts=scripts), web, _member("packages/common", "common"))
    assert _read(root).builds == (() if builds else ("packages/common",))


def test_what_only_the_root_uses_is_built_too(tmp_path):
    members = {**_member("packages/common", "common"), **_member("packages/unused", "unused")}
    root = _repo(tmp_path, _workspace(scripts=SCRIPTS, dependencies={"common": "*"}), members)
    assert _read(root).builds == ("packages/common",)


# --- an empty package.json ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["{}", "{ }", "{\n}\n", "\ufeff{\r\n\t}\r\n"])
def test_an_empty_package_json_is_one_however_it_is_laid_out(tmp_path, text):
    root = make(git_init(tmp_path), {"web/package.json": text, "web/a.js": ""})
    assert _read(root, "web").manager == "npm"
    assert not node.runtime(root, "web", list_files(root), []).bad


# --- a started package's name ---------------------------------------------------------------------------------------


def _names(root: Path, *specs: str) -> list[str]:
    return [step.name for step in start.plan_starts(root, start.parse(list(specs)))]


def test_a_started_package_never_takes_a_name_its_workspace_has(tmp_path):
    root = _repo(tmp_path, {"package.json": _package(name="shop", workspaces=["apps/*", "packages/*"])},
                 _member("packages/one", "app-vitest"))  # fmt: skip
    assert _names(root, "packages/vitest=typescript") == ["packages-vitest"]
    make(root, _member("packages/two", "apps-vitest"))
    with pytest.raises(start.StartError, match="a package named app-vitest and one named apps-vitest"):
        _names(root, "apps/vitest=typescript")
    assert not (root / "apps").exists()


def test_check_stays_quiet_about_what_init_just_wrote(tmp_path):
    """The Node versions, the hooks and the tools are read alike by both."""
    scripts = {**SCRIPTS, "prelint": "eslint . --fix"}
    manifest = _package(scripts=scripts, engines={"node": "22.18.0"}, devDependencies={"typescript": "5.5.4"})
    files = {"package-lock.json": "{}\n", "src/a.ts": "", "tsconfig.json": '{"references": []}'}
    root = _repo(tmp_path, {**files, "package.json": manifest})
    _init(root)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    found = {f.item: f for f in run_check(root, only=["ci"]).findings}
    assert found["ci.node"].status == "ok" and "tests Node 22.18.0 with npm" in found["ci.node"].message
