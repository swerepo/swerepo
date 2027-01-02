"""Phase 14's npm and pnpm workspaces (ADR-20261226-1e88, change C; review P14-D12): which packages are members, what is
built first, and the jobs of a workspace's root, its listed members and the others."""

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import ci, deploy, node, rebuild
from swerepo.check import MISSING, OK, OUTDATED, run_check
from swerepo.detect import detect
from swerepo.init import NOTE, UsageError, apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
PNPM = "pnpm-workspace.yaml"
STORE = TemplateStore()


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _member(folder: str, name: str = "", *, test: bool = True, **fields) -> dict[str, str]:
    """A workspace member with code and, unless said otherwise, a test script."""
    scripts = {"test": "vitest run"} if test else {}
    fields = {"name": name or f"@shop/{folder.rpartition('/')[2]}", "scripts": scripts, **fields}
    return {f"{folder}/package.json": _package(**fields), f"{folder}/src/index.ts": "export const one = 1;\n"}


def _npm(*patterns: str, **fields) -> dict[str, str]:
    return {"package.json": _package(name="shop", workspaces=list(patterns), **fields), "package-lock.json": "{}\n"}


SHOP = {
    **_npm("apps/*", "packages/*", engines={"node": ">=22 <25"}, devDependencies={"vitest": "5.1.2"}),
    **_member("apps/web", dependencies={"@shop/ui": "*"}),
    **_member("packages/ui", dependencies={"@shop/common": "*"}),
    **_member("packages/common"),
}


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    root = make(git_init(tmp_path), files)
    commit(root)
    return root


def _files(root: Path) -> list[str]:
    return list(detect(root).files)


def _members(root: Path, workspace: str = ".") -> list[str]:
    return node.workspace_members(root, workspace, _files(root))


def _read(root: Path, folder: str = ".", listed: tuple[str, ...] = (), skipped: tuple[str, ...] = ()) -> node.Found:
    return node.read(root, folder, _files(root), listed, skipped)


def _coverable(root: Path) -> list[str]:
    """The folders `--projects` would name."""
    detection = detect(root)
    return [p.path for p in detection.projects if p.path != "." and ci.coverable(root, p, detection.files)]


def _init(root: Path, **options):
    plan = make_plan(root, hosts=[], **{"only": ["ci"], **options})
    apply(plan, root)
    return plan


def _notes(plan) -> str:
    return "\n".join(a.note for a in plan.actions if a.verb == NOTE)


def _findings(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["ci"]).findings}


def _job(text: str, name: str) -> str:
    """One job of a workflow, its comments left out."""
    found = re.search(rf"^  {re.escape(name)}:\n(?:(?:    .*)?\n)+", text, re.MULTILINE)
    assert found, name
    return re.sub(r"(?m)^\s*#.*\n", "", found[0])


def _steps(job: str) -> list[tuple[str, str]]:
    """(folder, command) of a job's one-line `run:` steps; "" for the job's own folder."""
    found = []
    for step in re.split(r"(?m)^      - ", job)[1:]:
        run = re.search(r"(?m)^(?:        )?run: ([^|\n]+)$", step)
        where = re.search(r"(?m)^        working-directory: (\S+)$", step)
        if run:
            found.append((where[1] if where else "", run[1]))
    return found


# --- which packages are members ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "found"), [
    ("packages:\n  - apps/*\n  - 'packages/*'\n", ["apps/*", "packages/*"]),
    ('# ours\npackages:  # all\n\n- "apps/*"  # web\n  # none\n- libs/**\ncatalog:\n  - no\n', ["apps/*", "libs/**"]),
    ("packages: ['apps/*', \"libs/*\", tools]\n", ["apps/*", "libs/*", "tools"]),
    ("packages:\n  - '!**/test/**'\n", ["!**/test/**"]),
    ("onlyBuiltDependencies:\n  - esbuild\n", []),
    ("packages: []\n", []),
    ("", []),
    ("packages: *shared\n", None),
    ("packages:\n  - *shared\n", None),
    ("packages:\n  - !**/test/**\n", None),
    ("packages:\n  - name: web\n", None),
    ("packages:\n  - [apps, libs]\n", None),
    ("packages:\n  apps: web\n", None),
    ("packages: ['apps/*',\n  'libs/*']\n", None),
    ("packages: apps/*\n", None),
])  # fmt: skip
def test_pnpms_list_is_read_or_said_unreadable(text, found):
    assert node.pnpm_packages(text) == found


@pytest.mark.parametrize(("patterns", "members"), [
    (["apps/*", "packages/*"], ["apps/web", "packages/common", "packages/ui"]),
    ({"packages": ["packages/*"], "nohoist": []}, ["packages/common", "packages/ui"]),
    (["./packages/ui/"], ["packages/ui"]),
    (["{apps,packages}/*"], ["apps/web", "packages/common", "packages/ui"]),
    (["**"], ["apps/web", "packages/common", "packages/ui"]),
    (["packages/*", "!packages/ui"], ["packages/common"]),
    (["packages/*", "!packages/*", "packages/ui"], ["packages/ui"]),  # npm: the last pattern that matches decides
    (["packages"], []),
])  # fmt: skip
def test_npms_patterns_name_the_members(tmp_path, patterns, members):
    extra = {"node_modules/x/package.json": "{}", "packages/ui/node_modules/y/package.json": "{}",
             ".hidden/package.json": "{}", "packages/notes/README.md": ""}  # fmt: skip
    root = make(tmp_path, {**SHOP, **extra, "package.json": _package(workspaces=patterns)})
    assert node.workspace_members(root, ".", [*SHOP, *extra]) == members


def test_pnpm_reads_only_its_own_file_and_any_exclusion_wins(tmp_path):
    files = {**SHOP, "package.json": _package(workspaces=["apps/*"]), "pnpm-lock.yaml": "",
             PNPM: "packages:\n  - packages/*\n  - '!packages/ui'\n  - packages/ui\n"}  # fmt: skip
    del files["package-lock.json"]
    assert _members(_repo(tmp_path, files)) == ["packages/common"]


@pytest.mark.parametrize("patterns", ["apps/*", [1], ["../other"], ["/abs"], ["apps/@(a|b)"], {"packages": "x"}])
def test_patterns_it_cant_read_are_a_note_and_only_the_roots_jobs(tmp_path, patterns):
    package = _package(workspaces=patterns, scripts={"test": "node --test"})
    root = _repo(tmp_path, {**SHOP, "package.json": package})
    found = _read(root)
    assert not _members(root) and found.checks[0] == "script:test" and not found.builds
    assert any("can't read the members package.json's workspaces lists" in note for note in found.notes)


def test_a_pnpm_file_with_settings_alone_is_no_workspace(tmp_path):
    files = {"package.json": _package(devDependencies={"prettier": "3.8.1"}), PNPM: "onlyBuiltDependencies:\n  - x\n"}
    root = _repo(tmp_path, {**files, "pnpm-lock.yaml": "", "svc/pyproject.toml": "[project]\nname = 'svc'\n"})
    assert not node.root_project(root, _files(root))


def test_members_arent_projects_beside_the_workspace(tmp_path):
    root = _repo(tmp_path, SHOP)
    detection = detect(root)
    assert not detection.is_monorepo and not _coverable(root)
    plan = _init(root)
    assert "--projects" not in _notes(plan) and "ci.projects:apps/web" not in _findings(root)
    assert node.workspace_of(root, "apps/web") == "." and node.workspace_of(root, ".") is None


# --- the workspace as one project --------------------------------------------------------------------------------


def test_the_roots_own_script_comes_first_then_the_members_all_at_once(tmp_path):
    lint = {"scripts": {"lint": "eslint .", "test": "vitest run"}}
    files = {**SHOP, **_member("packages/common", **lint)}
    root = _repo(tmp_path, files)
    found = _read(root)
    assert found.checks[:2] == ("members:test", "members:lint") and found.members == ()
    assert node.command("members:test", "npm") == "npm run test --workspaces --if-present"
    assert node.command("members:lint", "pnpm") == "pnpm -r run --if-present lint"
    assert found.builds == ("packages/common", "packages/ui")  # only packages others use; the app isn't
    own = _package(workspaces=["apps/*", "packages/*"], scripts={"test": "turbo run test", "lint": "turbo run lint"})
    make(root, {"package.json": own})
    found = _read(root)
    assert found.checks[:2] == ("script:test", "script:lint") and found.builds == ()  # turbo builds what it needs


def test_a_members_script_that_changes_files_or_npms_placeholder_isnt_run(tmp_path):
    placeholder = 'echo "Error: no test specified" && exit 1'
    files = {**SHOP, **_member("packages/common", scripts={"lint": "eslint --fix .", "test": placeholder})}
    root = _repo(tmp_path, files)
    found = _read(root)
    said = "\n".join(found.notes)
    assert "members:lint" not in found.checks and "the lint script of packages/common changes files" in said
    assert "packages/common: npm's placeholder test script" in said


def test_with_no_test_anywhere_the_test_job_fails(tmp_path):
    files = {**_npm("packages/*"), **_member("packages/common", test=False)}
    assert _read(_repo(tmp_path, files)).checks[0] == "script:test"


# --- what is built first -----------------------------------------------------------------------------------------


def _order(root: Path, *targets: str) -> tuple[list[str], bool]:
    return node.build_order(root, ".", targets, _files(root))


def test_siblings_are_built_in_order_through_every_list_and_form(tmp_path):
    files = {
        **_npm("apps/*", "packages/*"),
        **_member("apps/web", dependencies={"a": "workspace:*"}, devDependencies={"tool": "file:../../packages/tool"},
                  optionalDependencies={"left-pad": "1"}, peerDependencies={"alias": "workspace:z@*"}),
        **_member("packages/a", "a", devDependencies={"z": "*"}),
        **_member("packages/tool", "other-name"),
        **_member("packages/z", "z", peerDependencies={"base": "^1"}),
        **_member("packages/base", "base", version="1.0.0"),
        **_member("packages/unused", "unused", dependencies={"web": "*"}),
    }  # fmt: skip
    root = _repo(tmp_path, files)
    order, circular = _order(root, "apps/web")
    assert order == ["packages/base", "packages/tool", "packages/z", "packages/a"] and not circular
    assert _read(root, "apps/web").builds == tuple(order)


def test_a_published_package_of_the_same_name_isnt_the_sibling(tmp_path):
    uses = {"@shop/common": "npm:@other/common@1", "@shop/ui": "github:other/ui"}
    root = _repo(tmp_path, {**SHOP, **_member("apps/web", dependencies=uses)})
    assert _order(root, "apps/web") == ([], False)


def test_packages_that_use_each_other_are_built_in_folder_order_with_a_note(tmp_path):
    files = {
        **_npm("apps/*", "packages/*"), **_member("apps/web", dependencies={"a": "*"}),
        **_member("packages/a", "a", dependencies={"b": "*"}),
        **_member("packages/b", "b", dependencies={"a": "*", "c": "*"}), **_member("packages/c", "c"),
    }  # fmt: skip
    root = _repo(tmp_path, files)
    assert _order(root, "apps/web") == (["packages/c", "packages/a", "packages/b"], True)
    assert any("use each other" in note for note in _read(root, "apps/web").notes)


# --- a listed member, and the others -----------------------------------------------------------------------------


def test_a_listed_member_is_installed_and_built_at_the_root_and_checked_in_its_folder(tmp_path):
    root = _repo(tmp_path, SHOP)
    _init(root, projects=["apps/web"])
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    test = _job(text, "test-apps-web")
    build = "npm run build --if-present"
    assert _steps(test) == [(".", "npm ci"), ("packages/common", build), ("packages/ui", build), ("", "npm test")]
    assert "working-directory: apps/web" in test.partition("steps:")[0]
    assert "cache-dependency-path: package-lock.json" in test and 'node: ["22", "24"]' in test  # the workspace's
    record = tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8"))
    web = record["projects"]["inputs"]["apps/web"]
    assert web["workspace"] == "." and web["builds"] == ["packages/common", "packages/ui"]
    rebuilt = ci.render_workflow(STORE, rebuild.workflow_from(record["files"][WORKFLOW]["inputs"]), 8)[1]
    assert rebuilt == text and not make_plan(root, only=["ci"], hosts=[]).changes


def test_the_roots_jobs_then_check_the_other_members_each_in_its_folder(tmp_path):
    files = {**SHOP, **_member("packages/bare", test=False), "packages/tsconfig/package.json": _package(name="t"),
             "packages/types/package.json": _package(name="types"), "packages/types/index.d.ts": ""}  # fmt: skip
    files["package.json"] = _package(workspaces=["apps/*", "packages/*"], devDependencies={"vitest": "5.1.2"},
                                     scripts={"test": "turbo run test", "lint": "turbo run lint"})  # fmt: skip
    root = _repo(tmp_path, files)
    notes = _notes(_init(root, projects=["apps/web"], only=["ci", "agents"]))
    assert "its jobs check packages/bare, packages/common, packages/ui, each in its folder" in notes
    assert "no tests in packages/bare: its jobs test the other members only" in notes
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    test = _steps(_job(text, "test"))
    assert test == [("", "npm ci"), ("packages/common", "npm run build --if-present"),
                    ("packages/common", "npm test"), ("packages/ui", "npm test")]  # fmt: skip
    assert "turbo" not in text and "npm run lint" not in _job(text, "lint")
    lint = _job(text, "lint")
    assert re.findall(r"biome lint on the changed files\n        working-directory: (\S+)", lint) == [
        "packages/bare", "packages/common", "packages/ui"]  # fmt: skip
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "`(cd packages/common && npm test)`" in agents and "`(cd apps/web && npm test)`" in agents
    found = _findings(root)["ci.tests"]
    assert found.status == MISSING and not found.blocking and "packages/bare" in found.message


def test_each_members_types_step_has_its_own_name(tmp_path):
    has = {"devDependencies": {"typescript": "5.9.3"}}
    files = {**SHOP, **_member("packages/ui", **has), **_member("packages/common", **has),
             "packages/ui/tsconfig.json": "{}", "packages/common/tsconfig.json": "{}"}  # fmt: skip
    root = _repo(tmp_path, files)
    _init(root, projects=["apps/web"])
    lint = _job((root / WORKFLOW).read_text(encoding="utf-8"), "lint")
    ids = re.findall(r"id: (types\S*)", lint)
    assert ids == ["types-packages-common", "types-packages-ui"]
    assert re.findall(r"steps\.(\S+)\.outcome", lint) == ids  # each warning is its own step's


def test_when_no_other_member_has_a_test_the_first_ones_fails_until_not_covered(tmp_path):
    files = {**SHOP, **_member("packages/ui", test=False), **_member("packages/common", test=False)}
    root = _repo(tmp_path, files)
    found = _read(root, listed=("apps/web",))
    assert [checks[0] for _, checks in found.members] == ["script:test", node.PINNED_BIOME]
    assert any("fails until one has a test script" in note and "not_covered" in note for note in found.notes)
    listed, out = ("apps/web",), ("packages/ui", "packages/common")
    assert _read(root, listed=listed, skipped=out).members == ()
    assert not node.has_own_work(root, ".", listed, _files(root), out)


def test_a_workspace_whose_members_are_all_listed_has_no_work_for_ci_or_helm(tmp_path):
    root = _repo(tmp_path, {**SHOP, "packages/tsconfig/package.json": _package(name="t")})
    listed = ["apps/web", "packages/common", "packages/ui"]
    plan = _init(root, projects=listed)
    assert "the root's workspace gets no jobs of its own" in _notes(plan)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    assert not re.search(r"^  (?:lint|test):", text, re.MULTILINE) and "test-packages-ui:" in text
    assert "." not in deploy.projects(root, listed, [], _files(root))
    assert not any(f.blocking and f.status == MISSING for f in _findings(root).values())


def test_a_package_whose_folder_name_cant_go_into_a_workflow_is_named_and_never_an_empty_job(tmp_path):
    """Found by SeamSpec's reviewer: as the only package left, it made init crash."""
    odd = _member("packages/my lib", "my-lib")
    alone = _repo(tmp_path / "alone", {**_npm("packages/*"), **_member("packages/web"), **odd})
    beside = _repo(
        tmp_path / "beside", {**_npm("packages/*"), **_member("packages/web"), **_member("packages/a"), **odd}
    )
    for root in (alone, beside):
        notes = _notes(_init(root, projects=["packages/web"], only=["ci", "agents"]))
        assert "packages/my lib/ gets no jobs: its name can't go into a workflow" in notes
        text = (root / WORKFLOW).read_text(encoding="utf-8")
        assert "my lib" not in text and (re.search(r"^  test:", text, re.MULTILINE) is not None) is (root == beside)
        found = _findings(root)["ci.projects:packages/my lib"]
        assert found.status == MISSING and found.blocking
        state = root / ".swerepo.toml"
        text = state.read_text(encoding="utf-8")
        assert "[projects]\n" in text
        out = '[projects]\nnot_covered = ["packages/my lib"]\n'
        state.write_text(text.replace("[projects]\n", out, 1), encoding="utf-8")
        assert "ci.projects:packages/my lib" not in _findings(root)
    root = _repo(tmp_path / "whole", {**_npm("packages/*"), **odd})  # none listed: the root's jobs run its scripts
    assert _read(root).checks[0] == "members:test" and "gets no jobs" not in _notes(_init(root))


def test_a_workspace_in_a_folder_is_a_project_until_its_members_are_all_listed(tmp_path):
    files = {f"web/{name}": text for name, text in SHOP.items()}
    root = _repo(tmp_path, {"pyproject.toml": "[project]\nname = 'root'\nversion = '1'\n", **files})
    listed = [f"web/{one}" for one in ("apps/web", "packages/common", "packages/ui")]
    found = _read(root, listed[0], tuple(listed))
    assert found.workspace == "web" and found.builds == ("web/packages/common", "web/packages/ui")
    assert _coverable(root) == ["web"]
    with pytest.raises(UsageError, match="web is a npm workspace whose members are all listed"):
        make_plan(root, only=["ci"], hosts=[], projects=["web", *listed])
    _init(root, projects=listed)
    assert _findings(root)["ci.projects:web"].status == OK


def test_a_member_uses_the_workspaces_tools_manager_and_node_version(tmp_path):
    files = {
        "package.json": _package(packageManager="pnpm@11.2.0", devDependencies={"vitest": "5", "eslint": "9"}),
        PNPM: "packages:\n  - packages/*\n", "pnpm-lock.yaml": "", ".nvmrc": "24\n", "eslint.config.js": "",
        **_member("packages/a", test=False), "packages/a/src/a.test.ts": "", **_member("packages/b"),
        "packages/b/.nvmrc": "22\n",
    }  # fmt: skip
    root = _repo(tmp_path, files)
    found = _read(root, "packages/a", ("packages/a",))
    assert (found.manager, found.lock, found.node_file) == ("pnpm", "pnpm-lock.yaml", ".nvmrc")
    assert found.checks == ("tool:vitest", "tool:eslint")
    assert _read(root, "packages/b").node_file == "packages/b/.nvmrc"  # its own comes first
    _init(root, projects=["packages/a"])
    job = _job((root / WORKFLOW).read_text(encoding="utf-8"), "test-packages-a")
    pnpm = job.partition("- name: pnpm\n")[2]
    assert pnpm.startswith("        working-directory: .\n") and "node-version-file: .nvmrc" in job


# a root that had set up its own lint and types; none of its packages had
OWN_LINT = {"lint": "eslint .", "typecheck": "tsc -b", "test": "vitest run"}


@pytest.mark.parametrize("base", ["", "web/"])
def test_listing_a_package_later_doesnt_hold_the_others_to_the_roots_own_lint(tmp_path, base):
    """Found by SeamSpec's reviewer: the root was strict since its own scripts checked everything, and its packages,
    which never had a linter, took that over."""
    files = {**SHOP, "package.json": _package(workspaces=["apps/*", "packages/*"], scripts=OWN_LINT)}
    root = _repo(tmp_path, {f"{base}{name}": text for name, text in files.items()})
    before = [base.rstrip("/")] if base else []
    _init(root, **({"projects": before} if base else {}))
    commit(root)
    name = "lint-web" if base else "lint"
    assert "npm run typecheck" in _job((root / WORKFLOW).read_text(encoding="utf-8"), name)
    notes = _notes(_init(root, projects=[*before, f"{base}apps/web"]))
    lint = _job((root / WORKFLOW).read_text(encoding="utf-8"), name)
    assert lint.count("biome lint on the changed files") == 2 and "npm run" not in lint.replace("npm run build", "")
    assert "has no linter, so biome checks only the files each change touches" in notes
    assert not make_plan(root, only=["ci"], hosts=[]).changes  # recorded: the next runs keep it
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    assert "biome lint on the changed files" in _job((root / WORKFLOW).read_text(encoding="utf-8"), name)


def test_a_strict_the_person_chose_or_a_new_repository_stays_when_a_package_is_listed(tmp_path):
    chosen = _repo(tmp_path / "chosen", SHOP)  # nothing was set up: gradual, until the person says it is clean
    _init(chosen)
    state = chosen / ".swerepo.toml"
    state.write_text(state.read_text(encoding="utf-8").replace('lint = "gradual"', 'lint = "strict"'), encoding="utf-8")
    apply(make_plan(chosen, only=["ci"], hosts=[], update=True), chosen)
    own = {"package.json": _package(workspaces=["apps/*", "packages/*"], scripts=OWN_LINT)}
    new = make(git_init(tmp_path / "new"), {**SHOP, **own})
    _init(new)
    commit(new)
    for root in (chosen, new):
        _init(root, projects=["apps/web"])
        assert "changed files" not in _job((root / WORKFLOW).read_text(encoding="utf-8"), "lint"), root


def test_check_says_when_the_workspace_moved_on_and_update_follows(tmp_path):
    root = _repo(tmp_path, SHOP)
    _init(root, projects=["apps/web"])
    findings = _findings(root)
    assert findings["ci.node-workspace"].status == OK == findings["ci.node-workspace:apps/web"].status
    make(root, {**_member("packages/new"), **_member("apps/web", dependencies={"@shop/new": "*"})})
    commit(root)
    findings = _findings(root)
    web, own = findings["ci.node-workspace:apps/web"], findings["ci.node-workspace"]
    assert web.status == own.status == OUTDATED
    assert "now packages/new" in web.message and "packages/new" in own.message and "swerepo update" in own.message
    apply(make_plan(root, only=["ci"], hosts=[], update=True), root)
    findings = _findings(root)
    assert findings["ci.node-workspace"].status == OK == findings["ci.node-workspace:apps/web"].status


def test_an_unlisted_typescript_folder_is_offered_to_projects(tmp_path):
    root = _repo(tmp_path, {"pyproject.toml": "[project]\nname = 'root'\nversion = '1'\n", **_member("web")})
    _init(root)
    found = _findings(root)["ci.projects:web"]
    assert found.status == MISSING and found.fix.startswith("swerepo init --projects web gives it CI jobs")


# --- the record --------------------------------------------------------------------------------------------------


def _record(**changed) -> dict:
    inputs = {"stack": "node", "lint": "strict", "manager": "npm", "node": ["24"]}
    return {**inputs, "checks": ["script:test", "script:lint"], **changed}


@pytest.mark.parametrize("changed", [
    {"workspace": "."}, {"workspace": ".", "builds": ["packages/@shop/ui"]}, {"builds": ["web/packages/a"]},
    {"checks": [], "members": ["web/a script:test pinned:biome-lint", "web/b script:lint"]},
    {"checks": ["members:test", "script:lint"]},
])  # fmt: skip
def test_a_workspaces_record_comes_back_as_it_was(changed):
    project = ci.Project.from_inputs("web", _record(**changed))
    assert project is not None and project.inputs == _record(**changed)


@pytest.mark.parametrize("changed", [
    {"workspace": "other"}, {"workspace": "../x"}, {"workspace": 1}, {"workspace": "web"},
    {"workspace": ".", "builds": ["../x"]}, {"workspace": ".", "builds": ["a; echo"]},
    {"workspace": ".", "builds": "a"},
    {"workspace": ".", "builds": ["a", "a"]}, {"builds": ["elsewhere/a"]}, {"workspace": ".", "builds": ["-x"]},
    {"members": ["web/a script:lint"]},  # with checks of its own too
    {"checks": [], "members": []}, {"checks": [], "members": ["web/a"]}, {"checks": [], "members": ["web/a rm"]},
    {"checks": [], "members": ["elsewhere/a script:lint"]}, {"checks": [], "members": ["web/a members:lint"]},
    {"checks": [], "members": ["web/a script:lint", "web/a script:lint"]},
    {"checks": [], "workspace": ".", "members": ["web/a script:lint"]},
    {"workspace": ".", "checks": ["members:test", "script:lint"]},
])  # fmt: skip
def test_a_workspace_record_swerepo_wouldnt_write_is_refused(changed):
    assert ci.Project.from_inputs("web", _record(**changed)) is None


# --- the four languages together, and npm itself -----------------------------------------------------------------


def test_a_pnpm_workspace_beside_go_and_python_services(tmp_path):
    files = {
        "package.json": _package(private=True, packageManager="pnpm@11.2.0"), "pnpm-lock.yaml": "",
        PNPM: "packages:\n  - apps/*\n  - packages/*\n",
        **_member("apps/web", dependencies={"@shop/common": "workspace:*"}), **_member("packages/common"),
        "services/api/go.mod": "module example.com/api\n\ngo 1.24\n", "services/api/main.go": "package main\n",
        "services/forecast/pyproject.toml": "[project]\nname = 'forecast'\nversion = '1'\nrequires-python = '>=3.12'\n",
    }  # fmt: skip
    root = _repo(tmp_path, files)
    _init(root, projects=["apps/web", "services/api", "services/forecast"])
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    web = _steps(_job(text, "test-apps-web"))
    assert web == [(".", "pnpm install --frozen-lockfile"), ("packages/common", "pnpm run --if-present build"),
                   ("", "pnpm test")]  # fmt: skip
    assert _steps(_job(text, "test"))[-1] == ("packages/common", "pnpm test")
    assert "go test ./..." in _job(text, "test-services-api") and "uv" in _job(text, "test-services-forecast")
    needs = re.search(r"(?ms)^  ci-ok:.*?needs: (\[[^]]*\]|(?:\n      - \S+)+)", text)
    assert needs and "test-apps-web" in needs[1]


@pytest.mark.skipif(shutil.which("npm") is None, reason="needs npm")
def test_the_jobs_commands_run_in_a_real_npm_workspace(tmp_path):
    """The builds and the members' scripts, as npm itself runs them (no dependency but siblings: no download)."""
    script = (
        "node -e \"require('fs').appendFileSync(process.env.LOG, process.env.npm_lifecycle_event + ' ' + '%s\\n')\""
    )
    files = {
        **_npm("apps/*", "packages/*"),
        "apps/web/package.json": _package(name="web", version="1.0.0", dependencies={"common": "*"},
                                          scripts={"test": script % "web"}),
        "packages/common/package.json": _package(name="common", version="1.0.0", scripts={"build": script % "common"}),
        "packages/plain/package.json": _package(name="plain", version="1.0.0"),
        "apps/web/index.js": "", "packages/common/index.js": "", "packages/plain/index.js": "",
    }  # fmt: skip
    root, log = _repo(tmp_path / "r", files), tmp_path / "log"
    env = {**os.environ, "LOG": str(log), "npm_config_offline": "true"}

    def run(command: str, folder: str = ".") -> None:
        subprocess.run(command, shell=True, cwd=root / folder, env=env, check=True, capture_output=True)

    run("npm install --no-audit --no-fund")
    for folder in (*_read(root, "apps/web").builds, "packages/plain"):  # the last has no build script
        run(node.build("npm"), folder)
    run(node.command("members:test", "npm"))
    assert log.read_text() == "build common\ntest web\n"


def test_a_pnpm_workspace_with_no_lock_file_yet_uses_pnpm(tmp_path):
    """npm can't install a `workspace:` package, so the workspace's own file decides."""
    root = make(git_init(tmp_path), {
        "package.json": "{}", "pnpm-workspace.yaml": "packages:\n  - apps/*\n", "apps/web/package.json": "{}",
        "alone/package.json": "{}",
    })  # fmt: skip
    files = list(detect(root).files)
    assert [node.manager(root, folder, files) for folder in (".", "apps/web")] == [("pnpm", "")] * 2
    assert node.manager(root, "alone", files) == ("npm", "")
