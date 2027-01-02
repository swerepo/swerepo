"""Phase 14's Dependabot entry and new-dependency rule for npm and pnpm (ADR-20261226-1e88, changes D and E; review
P14-D08): each project's folder, a workspace once, and an ADR for what a `package.json` newly ships with."""

import json
import re
import subprocess
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import github, node, rebuild
from swerepo.check import MISSING, OK, UNKNOWN, run_check
from swerepo.detect import detect
from swerepo.init import apply, make_plan

DEPENDABOT = ".github/dependabot.yml"
PNPM = "pnpm-workspace.yaml"


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _member(folder: str, name: str, **fields) -> dict[str, str]:
    return {f"{folder}/package.json": _package(name=name, **fields), f"{folder}/src/index.ts": ""}


# --- Dependabot (change D) ---------------------------------------------------------------------------------------


def _entries(tmp_path: Path, files: dict[str, str], **options) -> tuple[Path, dict[str, list[str]]]:
    """The repository, and each ecosystem's folders in the file SWERepo writes, as Dependabot reads them."""
    root = make(git_init(tmp_path), files)
    commit(root)
    apply(make_plan(root, only=["github"], hosts=[], **options), root)
    found = {}
    for entry in (root / DEPENDABOT).read_text(encoding="utf-8").split("  - package-ecosystem: ")[1:]:
        assert entry.count("cooldown:\n      default-days: 7\n") == 1  # a week, as for every other (inv_abcc9759)
        found[entry.splitlines()[0]] = re.findall(r'^(?:    directory: |      - ")(/[^"\n]*)"?$', entry, re.MULTILINE)
    assert found.pop("github-actions") == ["/"]
    return root, found


APP = {"package.json": _package(scripts={"test": "node --test"}), "src/a.ts": ""}


@pytest.mark.parametrize(("files", "folders"), [
    (APP, {"npm": ["/"]}),  # with no lock file yet, and never the `pip` entry of a repository with no manifest
    ({**APP, "package-lock.json": "{}"}, {"npm": ["/"]}),
    ({**APP, "pnpm-lock.yaml": ""}, {"npm": ["/"]}),
    ({**APP, "yarn.lock": ""}, {}),
    ({**APP, "bun.lock": ""}, {}),
    ({**APP, "pyproject.toml": "[project]\nname = 'a'\nversion = '1'\n", "uv.lock": ""}, {"uv": ["/"], "npm": ["/"]}),
    ({"package.json": _package(devDependencies={"husky": "9"}), "go.mod": "module x\n\ngo 1.24\n"}, {"gomod": ["/"]}),
])  # fmt: skip
def test_the_roots_npm_entry(tmp_path, files, folders):
    assert _entries(tmp_path, files)[1] == folders


def test_a_workspace_has_one_entry_and_each_other_project_its_own(tmp_path):
    files = {
        "package.json": _package(private=True), PNPM: "packages:\n  - apps/*\n  - packages/*\n", "pnpm-lock.yaml": "",
        **_member("apps/web", "web"), **_member("packages/ui", "ui"), **_member("tools/site", "site"),
        "tools/site/package-lock.json": "{}",
        "services/api/go.mod": "module x\n\ngo 1.24\n",
    }  # fmt: skip
    listed = ["apps/web", "packages/ui", "tools/site", "services/api"]
    root, folders = _entries(tmp_path, files, projects=listed)
    assert folders == {"gomod": ["/services/api"], "npm": ["/", "/tools/site"]}
    assert not make_plan(root, only=["github"], hosts=[]).changes
    (root / "tools/site/package-lock.json").rename(root / "tools/site/yarn.lock")  # it moved to yarn since
    apply(make_plan(root, only=["github"], hosts=[], update=True), root)
    assert "/tools/site" not in (root / DEPENDABOT).read_text(encoding="utf-8")


def test_a_workspace_in_a_folder_is_named_by_that_folder(tmp_path):
    files = {"shop/package.json": _package(workspaces=["packages/*"]), **_member("shop/packages/a", "a"),
             "pyproject.toml": "[project]\nname = 'root'\nversion = '1'\n"}  # fmt: skip
    folders = _entries(tmp_path, files, projects=["shop/packages/a"])[1]
    assert folders == {"pip": ["/"], "npm": ["/shop"]}


def test_dependabot_5_rebuilds_from_its_record_and_older_records_read_as_before():
    folders = {"uv": ["/"], "pip": [], "gomod": [], "cargo": ["/x"], "npm": ["/", "/web"]}
    inputs = rebuild.dependabot_inputs(folders, npm=True)
    text = github.dependabot_v5(folders)
    assert rebuild.rebuild(None, github.DEPENDABOT_V5, inputs) == text  # type: ignore[arg-type]
    assert text.rindex("ecosystem: npm") > text.rindex("ecosystem: cargo")
    older = rebuild.dependabot_inputs(folders, every=True)
    assert "npm" not in older
    assert rebuild.rebuild(None, github.DEPENDABOT_V4, older) == github.dependabot_v4(folders)  # type: ignore[arg-type]


# --- a new dependency needs an ADR (change E) --------------------------------------------------------------------


def _branch_with(tmp_path: Path, files: dict[str, str], **options) -> Path:
    root = make(git_init(tmp_path / "repo"), files)
    apply(make_plan(root, only=["docs"], hosts=[], **options), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    return root


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def _new(root: Path, project: str = "") -> list[str]:
    """The packages the rule asks an ADR for."""
    finding = _pr(root).get(f"pr.dependencies.{project}" if project else "pr.dependencies")
    if finding is None:
        return []
    assert finding.status == MISSING and finding.path.endswith("package.json")
    return re.sub(r"^new dependency | needs an ADR$|(?<=\S) in \S+ needs an ADR$", "", finding.message).split(", ")


def test_what_ships_needs_an_adr_by_its_real_name_and_dev_dependencies_dont(tmp_path):
    root = _branch_with(tmp_path, {"package.json": _package(dependencies={"react": "^18"}), "src/a.ts": ""})
    make(root, {"package.json": _package(
        dependencies={"react": "^19", "zod": "~3.1", "short": "npm:@scope/real@^1", "fork": "github:someone/fork"},
        optionalDependencies={"fsevents": "2"}, peerDependencies={"vue": ">=3"}, devDependencies={"vitest": "5"},
    )})  # fmt: skip
    assert _new(root) == ["@scope/real", "fork", "fsevents", "vue", "zod"]
    make(root, {"docs/adr/ADR-20261230-aaaa-x.md": "# x\n"})
    assert _pr(root)["pr.dependencies"].status == OK


def test_moving_one_from_dev_to_shipped_is_new_and_an_alias_of_one_it_had_isnt(tmp_path):
    before = _package(devDependencies={"zod": "3"}, dependencies={"react": "18"})
    root = _branch_with(tmp_path, {"package.json": before, "src/a.ts": ""})
    make(root, {"package.json": _package(dependencies={"zod": "3", "react-old": "npm:react@17"})})
    assert _new(root) == ["zod"]


def test_the_repositorys_own_packages_need_none_and_a_path_out_of_it_does(tmp_path):
    root = _branch_with(tmp_path, {"web/package.json": _package(name="web"), "web/a.ts": "",
                                   **_member("lib", "lib")}, projects=["web"])  # fmt: skip
    own = {"lib": "file:../lib", "linked": "link:../lib", "plain": "../lib"}
    make(root, {"web/package.json": _package(name="web", dependencies=own)})
    assert _new(root, "web") == []
    make(root, {"web/package.json": _package(name="web", dependencies={**own, "far": "file:../../far", "abs": "/x"})})
    assert _new(root, "web") == ["abs", "far"]


def _shop(manager: str, web: dict, **more: str) -> dict[str, str]:
    patterns = {"workspaces": ["packages/*"]} if manager == "npm" else {}
    files = {"package.json": _package(name="shop", **patterns), **_member("packages/web", "web", dependencies=web),
             **_member("packages/ui", "@shop/ui", version="1.2.0"), **more}  # fmt: skip
    return files if manager == "npm" else {**files, PNPM: "packages:\n  - packages/*\n", "pnpm-lock.yaml": ""}


@pytest.mark.parametrize("manager", ["npm", "pnpm"])
def test_unlisted_members_count_with_the_workspace_and_a_listed_one_for_itself(tmp_path, manager):
    root = _branch_with(tmp_path, _shop(manager, {}), projects=["packages/web"])
    uses = {"@shop/ui": "workspace:*" if manager == "pnpm" else "*", "zod": "catalog:" if manager == "pnpm" else "3"}
    make(root, {**_member("packages/web", "web", dependencies=uses),
                **_member("packages/ui", "@shop/ui", dependencies={"clsx": "2"})})  # fmt: skip
    assert _new(root, "packages/web") == ["zod"] and _new(root) == ["clsx"]


def test_a_package_another_member_already_had_isnt_new_for_the_workspace(tmp_path):
    root = _branch_with(tmp_path, _shop("npm", {"zod": "3"}))
    make(root, _member("packages/ui", "@shop/ui", dependencies={"zod": "3"}))
    assert _new(root) == []


def test_what_only_a_listed_member_had_is_new_for_the_workspace(tmp_path):
    root = _branch_with(tmp_path, _shop("npm", {"zod": "3"}), projects=["packages/web"])
    make(root, _member("packages/ui", "@shop/ui", dependencies={"zod": "3"}))
    assert _new(root) == ["zod"] and _new(root, "packages/web") == []


def test_a_member_replaced_by_the_registrys_package_of_the_same_name_is_new(tmp_path):
    """The members are read at both ends of the comparison (review P14-D08)."""
    root = _branch_with(tmp_path, _shop("npm", {"@shop/ui": "*"}))
    for path in ("packages/ui/package.json", "packages/ui/src/index.ts"):
        (root / path).unlink()
    assert _new(root) == ["@shop/ui"]


@pytest.mark.parametrize(("manager", "before", "now", "new"), [
    ("pnpm", "workspace:*", "^1.0.0", ["@shop/ui"]),  # pnpm takes a version from the registry
    ("pnpm", "workspace:*", "workspace:^", []),
    ("npm", "file:../ui", "^1.0.0", []),  # npm takes the workspace's own
    ("npm", "*", "npm:@shop/ui@1", ["@shop/ui"]),
    ("npm", "*", "github:shop/ui", ["@shop/ui"]),
    ("npm", "*", "shop/ui", ["@shop/ui"]),  # GitHub's short form
])  # fmt: skip
def test_a_shared_package_swapped_for_another_source_of_the_same_name(tmp_path, manager, before, now, new):
    root = _branch_with(tmp_path, _shop(manager, {"@shop/ui": before}))
    make(root, _member("packages/web", "web", dependencies={"@shop/ui": now}))
    assert _new(root) == new


def test_a_package_json_it_cant_read_is_named_by_its_place_only(tmp_path):
    root = _branch_with(tmp_path, {"package.json": _package(name="app"), "src/a.ts": ""})
    held = {"/home/user/secret": "1", "ok": 1, "good": "1"}
    make(root, {"package.json": _package(dependencies=held, peerDependencies=["secret"])})
    said = [f.message for f in run_check(root, only=["docs"], base="main").findings if f.status == UNKNOWN]
    for number in (1, 2):
        entry = f"entry {number} of dependencies in package.json isn't a package and a version"
        assert f"can't read dependencies: {entry}" in said
    assert "can't read dependencies: peerDependencies of package.json isn't a table" in said
    assert not any("secret" in message for message in said) and _new(root) == ["good"]
    make(root, {"package.json": "{ secret"})
    said = [f.message for f in run_check(root, only=["docs"], base="main").findings if f.status == UNKNOWN]
    assert "can't read dependencies: package.json isn't a valid package.json" in said


def test_a_new_node_project_needs_an_adr_for_what_it_ships_with(tmp_path):
    files = {"pyproject.toml": "[project]\nname = 'a'\nversion = '1'\n", **_member("web", "web")}
    root = _branch_with(tmp_path, files, projects=["web"])
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "main"], check=True)
    (root / "web/package.json").unlink()  # the base had no package.json there
    commit(root, "Before it")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "later"], check=True)
    make(root, {"web/package.json": _package(name="web", dependencies={"react": "19"})})
    assert _new(root, "web") == ["react"]


def test_versions_are_never_taken_for_paths(tmp_path):
    root = make(git_init(tmp_path), _shop("npm", {"@shop/ui": "~1.2.0", "a": "~1.2.0", "b": "1.x || >=2", "c": ""}))
    found = node.runtime(root, ".", list(detect(root).files), [])
    assert found.outside == {"a", "b", "c"} and not found.bad  # @shop/ui is the workspace's own
