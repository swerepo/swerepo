"""What Gemini's code review of Phase 14 found (review P14-F), each as it was shown to go wrong."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from test_phase13_hygiene import rule

from swerepo import boundaries, init, node
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OK, run_check
from swerepo.init import UsageError, apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
PIN = "12.0.1"  # the step's own, when package.json names no version
SCRIPTS = {"test": "node --test", "lint": "eslint ."}


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _init(root: Path, **options):
    plan = make_plan(root, hosts=[], **{"only": ["ci"], **options})
    apply(plan, root)
    commit(root)
    return plan


def _findings(root: Path, **options) -> dict:
    return {f.item: f for f in run_check(root, **{"only": ["ci"], **options}).findings}


def _replace(root: Path, path: str, old: str, new: str) -> None:
    text = (root / path).read_text()
    assert old in text
    (root / path).write_text(text.replace(old, new))


# --- the pnpm step (P14-F02) -----------------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
@pytest.mark.parametrize(("manifest", "version"), [
    ('\ufeff{"packageManager": "pnpm@10.6.0"}', "10.6.0"),
    ('{"packageManager": " pnpm@10.6.0 "}', "10.6.0"),
    ('{"devEngines": {"packageManager": {"name": "pnpm", "version": "*"}}}', PIN),
    ('{"devEngines": {"packageManager": {"name": "pnpm", "version": " x "}}}', PIN),
    ('{"devEngines": {"packageManager": {"name": "pnpm", "version": ""}}}', PIN),
    ('{"devEngines": {"packageManager": {"name": "pnpm"}}}', PIN),
    ('{"packageManager": 7}', PIN),
    ('{"packageManager": "pnpm@latest"}', None),
])  # fmt: skip
def test_the_pnpm_step_reads_package_json_as_swerepo_does(tmp_path, manifest, version):
    """Whatever SWERepo takes for a pnpm project, the step installs a pnpm for, or says why not."""
    text = TemplateStore().get("ci/steps-node-pnpm@8").render({"where": ""})
    script = re.search(r"-e '\n(.*?)\n\s*'\)", text, re.DOTALL)[1]
    make(tmp_path, {"package.json": manifest, "pnpm-lock.yaml": ""})
    assert node.manager(tmp_path, ".", ["package.json", "pnpm-lock.yaml"])[0] == "pnpm"
    done = subprocess.run(["node", "--input-type=commonjs", "-e", script], cwd=tmp_path, env={"PIN": PIN, "PATH": ""},
                          executable=shutil.which("node"), capture_output=True, text=True)  # fmt: skip
    assert (done.stdout.strip() if done.returncode == 0 else None) == version, done.stderr


# --- a workspace with nothing left to check (P14-F03) ----------------------------------------------------------------

FRONT = {
    "front/package.json": _package(workspaces=["apps/*", "packages/*"]),
    "front/package-lock.json": "{}\n",
    "front/apps/web/package.json": _package(name="web", scripts=SCRIPTS),
    "front/apps/web/src/a.js": "",
    "front/apps/web/src/a.test.js": "",
    "front/packages/legacy/package.json": _package(name="legacy"),
    "front/packages/legacy/src/old.js": "",
}


def _not_covered(root: Path, *folders: str) -> None:
    _replace(root, ".swerepo.toml", "[projects]\n", f"[projects]\nnot_covered = {json.dumps(folders)}\n")


def test_a_workspace_whose_rest_is_not_covered_needs_no_jobs(tmp_path):
    root = make(git_init(tmp_path), FRONT)
    _init(root, projects=["front/apps/web"])
    assert _findings(root)["ci.projects:front"].status == MISSING  # packages/legacy is in no job
    _not_covered(root, "front/packages/legacy")
    assert _findings(root)["ci.projects:front"].status == OK
    with pytest.raises(UsageError, match="front is a npm workspace .* not covered"):
        make_plan(root, only=["ci"], hosts=[], projects=["front", "front/apps/web"])
    plan = make_plan(root, only=["ci"], hosts=[])
    assert not [a for a in plan.actions if "front/ isn't covered" in (a.note or "")]


def test_a_listed_workspace_with_nothing_left_is_said_and_fails_the_rule(tmp_path):
    root = make(git_init(tmp_path), FRONT)
    _init(root, projects=["front", "front/apps/web"])
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n'})
    module = rule(root, "ci-tests")
    workflow = (root / WORKFLOW).read_text()
    assert module._problems(workflow, module._expected(root)) == []
    shutil.rmtree(root / "front/packages")
    commit(root)
    found = _findings(root)["ci.projects:front"]
    assert found.status == MISSING and not found.blocking and "--projects front/apps/web" in found.fix
    emptied = re.sub(r"(  test-front:\n(?:    .*\n|\n)*?)(      - run: npm test\n)[^\n]*\n", r"\1", workflow)
    assert module._problems(emptied, module._expected(root)) == [
        "test-front doesn't run npm test, pnpm test, vitest or jest in front"
    ]


# --- what ships with a pnpm project (P14-F04) ------------------------------------------------------------------------


def _shop(tmp_path: Path, api: dict, **files: str) -> Path:
    return make(git_init(tmp_path), {
        "pnpm-workspace.yaml": 'packages:\n  - "packages/*"\n  - "services/*"\n', "pnpm-lock.yaml": "",
        "package.json": _package(name="shop", private=True, packageManager="pnpm@10.6.0"),
        "packages/pino/package.json": _package(name="pino", version="9.1.0"), "packages/pino/src/a.js": "",
        "packages/log/package.json": _package(name="log"), "packages/log/src/a.js": "",
        "services/api/package.json": _package(name="api", scripts=SCRIPTS, dependencies=api),
        "services/api/src/a.js": "", **files,
    })  # fmt: skip


def _asked(root: Path) -> list[str]:
    commit(root)
    found = _findings(root, only=["docs"], base="main")
    return [f.message for item, f in found.items() if item.startswith("pr.dependencies") and f.status == MISSING]


def _branch(root: Path) -> None:
    _init(root, only=["docs", "ci"], projects=["services/api"])
    subprocess.run(["git", "checkout", "-q", "-b", "feat"], cwd=root, check=True)


NEW = "new dependency pino in services/api needs an ADR"


def test_pnpm_takes_a_members_name_with_a_version_from_the_registry(tmp_path):
    root = _shop(tmp_path, {})
    _branch(root)
    make(root, {"services/api/package.json": _package(name="api", scripts=SCRIPTS, dependencies={"pino": "^9.0.0"})})
    assert _asked(root) == [NEW]


def test_removing_a_member_of_the_same_name_is_no_new_dependency(tmp_path):
    root = _shop(tmp_path, {"pino": "^9.0.0"})
    _branch(root)
    shutil.rmtree(root / "packages/pino")
    assert _asked(root) == []


LINKED = {
    ".npmrc": "link-workspace-packages=true\n",
    "pnpm-workspace.yaml": 'packages:\n  - "packages/*"\n  - "services/*"\nlinkWorkspacePackages: deep\n',
    "package.json": _package(name="shop", private=True, packageManager="pnpm@8.15.0"),  # linked until pnpm 9
}


@pytest.mark.parametrize("name", LINKED)
def test_a_pnpm_told_to_link_its_members_takes_them_from_the_repository(tmp_path, name):
    root = _shop(tmp_path, {}, **{name: LINKED[name]})
    _branch(root)
    make(root, {"services/api/package.json": _package(name="api", scripts=SCRIPTS, dependencies={"pino": "^9.0.0"})})
    assert _asked(root) == []
    files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git/" not in p.as_posix()]
    crossed = boundaries.crossings(root, ["services/api", "packages/pino"], [], files)
    assert [(c.project, c.other) for c in crossed] == [("services/api", "packages/pino")]
    make(root, {".npmrc": "link-workspace-packages=false\n"})  # the last word, and then they come from the registry
    if name == ".npmrc":
        assert _asked(root) == [NEW]


def test_members_no_longer_linked_come_from_outside(tmp_path):
    root = _shop(tmp_path, {"pino": "^9.0.0"}, **{".npmrc": "# as before\nlink-workspace-packages = true\n"})
    _branch(root)
    assert _asked(root) == []
    make(root, {".npmrc": "# link-workspace-packages = true\n"})
    assert _asked(root) == [NEW]


# --- the scripts a script runs (P14-F05) -----------------------------------------------------------------------------


@pytest.mark.parametrize(("lint", "runs"), [
    ("pnpm fix", True), ("pnpm run fix", True), ("npm run fix", True), ("npm run-script fix", True),
    ("pnpm -s fix", True), ("pnpm run --silent fix", True), ("npm run -s fix", True), ("npm --silent run fix", True),
    ("npm fix", False), ("pnpm exec fix", False), ("pnpm --filter web fix", False), ("npm run fixed", False),
])  # fmt: skip
def test_a_script_is_read_with_those_it_runs(tmp_path, lint, runs):
    make(tmp_path, {"package.json": _package(scripts={"lint": lint, "fix": "biome check --write ."})})
    check, notes = node._script(tmp_path, ".", "lint")
    assert (check, bool(notes)) == (("", True) if runs else ("script:lint", False))


def test_what_pnpm_runs_without_run_counts(tmp_path):
    scripts = {"test": "pnpm test:unit", "test:unit": "vitest run", "lint": "pnpm lint:code && pnpm lint:fmt",
               "lint:code": "eslint .", "lint:fmt": "prettier --check ."}  # fmt: skip
    tools = {"prettier": "3", "eslint": "9", "vitest": "5"}
    make(tmp_path, {"package.json": _package(scripts=scripts, devDependencies=tools), ".prettierrc": "{}\n",
                    "eslint.config.js": "", "pnpm-lock.yaml": ""})  # fmt: skip
    checks = node.choose_checks(tmp_path, ".")[0]
    assert checks == ["script:test", "script:lint"] and node.uses(tmp_path, ".", checks, "prettier")
    assert ssc.vitest_takes_rules(tmp_path)


# --- service boundaries (P14-F06) ------------------------------------------------------------------------------------


def _crossed(root: Path, projects: list[str]) -> list[tuple[str, str]]:
    files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    return [(c.project, c.other) for c in boundaries.crossings(root, projects, [], files)]


API, WEB = "services/api", "services/web"
TWO = {f"{API}/package.json": _package(name="api"), f"{WEB}/package.json": _package(name="web")}


@pytest.mark.parametrize(("where", "settings", "crossed"), [
    # vite's own layout: a tsconfig with no files but its references
    (WEB, {"files": [], "references": [{"path": "./tsconfig.app.json"}]}, []),
    (WEB, {"files": [], "references": [{"path": "./tsconfig.app.json"}, {"path": "../api"}]}, [(WEB, API)]),
    (WEB, {"files": [], "include": ["src"], "references": [{"path": "../api"}]}, [(WEB, API)]),
    (".", {"files": [], "references": [{"path": WEB}, {"path": API}]}, []),  # one that only lists the projects
    (".", {"files": [], "include": ["src"], "references": [{"path": API}]}, [(".", API)]),
])  # fmt: skip
def test_a_tsconfig_with_no_files_of_its_own(tmp_path, where, settings, crossed):
    name = "tsconfig.json" if where == "." else f"{where}/tsconfig.json"
    make(tmp_path, {**TWO, "package.json": _package(name="shop"), name: "\ufeff" + json.dumps(settings)})
    assert _crossed(tmp_path, [".", API, WEB]) == crossed


@pytest.mark.parametrize(("name", "text", "crosses"), [
    ("tsconfig.json", '{"references": [{"path": "../.."}]}', True),
    ("tsconfig.json", '{"compilerOptions": {"paths": {"@root/*": ["../../*"]}}}', True),
    ("tsconfig.json", '{"extends": "../../tsconfig.base.json"}', False),
    ("tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}, "references": [{"path": "."}]}', False),
    ("src/a.ts", 'import users from "../../../src/users.json"\n', True),
    ("src/a.ts", 'import { secret } from "../../../src/billing.shared.ts"\n', True),
    ("src/a.ts", 'import shared from "../../../vitest.shared.ts"\n', False),
    ("vitest.config.ts", 'import shared from "../vitest.shared.ts"\n', False),
])  # fmt: skip
def test_a_service_that_uses_the_roots_project(tmp_path, name, text, crosses):
    files = {"package.json": _package(name="shop", scripts={"start": "node src"}), "src/users.json": "[]",
             "src/billing.shared.ts": "", "vitest.shared.ts": "", "services/vitest.shared.ts": ""}  # fmt: skip
    make(tmp_path, {**TWO, **files, f"{WEB}/{name}": text})
    assert _crossed(tmp_path, [".", API, WEB]) == ([(WEB, ".")] if crosses else [])


def test_a_listed_member_may_lead_to_its_workspaces_root(tmp_path):
    settings = '{"compilerOptions": {"paths": {"~/*": ["../../*"]}}, "references": [{"path": "../.."}]}'
    root = _package(name="shop", workspaces=["services/*"])
    make(tmp_path, {**TWO, "package.json": root, f"{WEB}/tsconfig.json": settings})
    assert _crossed(tmp_path, [".", WEB]) == []


# --- what formatters leave alone (P14-F07) ---------------------------------------------------------------------------


def test_prettier_passes_over_the_earned_spec(tmp_path):
    package = _package(scripts={**SCRIPTS, "format:check": "prettier --check ."}, devDependencies={"prettier": "3"})
    root = make(git_init(tmp_path), {"package.json": package, "package-lock.json": "{}", "src/a.js": ""})
    _init(root)
    assert "/docs/EARNED_SPEC.md" in (root / ".prettierignore").read_text().splitlines()


@pytest.mark.parametrize(("lock", "folder", "command"), [
    ("package-lock.json", "", "npx --no-install prettier --write "),
    ("pnpm-lock.yaml", "web/", "(cd web && pnpm exec prettier --write "),
])  # fmt: skip
def test_the_files_left_to_the_team_are_named_for_prettier(tmp_path, lock, folder, command):
    """Their tables and quotes follow the project's own settings, which SWERepo doesn't read."""
    package = _package(scripts={**SCRIPTS, "format:check": "prettier --check ."}, devDependencies={"prettier": "3"})
    root = make(git_init(tmp_path), {f"{folder}package.json": package, f"{folder}{lock}": "", f"{folder}src/a.js": ""})
    options = {"projects": ["web"], "service_docs": True} if folder else {"observability": True}
    plan = make_plan(root, hosts=[], only=["docs", "ci"], **options)
    (said,) = [step for step in plan.before_merge if "prettier --write" in step]
    assert command in said
    named = said.partition("--write ")[2].rstrip(")").split()
    assert ("SPEC.md" if folder else "docs/OBSERVABILITY.md") in named and "docs/adr/README.md" not in named
    apply(plan, root)
    assert all((root / folder / name).is_file() for name in named)
    again = make_plan(root, hosts=[], only=["docs", "ci"])
    assert not [step for step in again.before_merge if "prettier --write" in step]


NAMES = [".github/swerepo/", ".seamspec/", "tests/seamspec/", "docs/adr/"]
OLD = [".github/swerepo", ".seamspec", "tests/seamspec"]


@pytest.mark.parametrize(("version", "settings", "left"), [
    ("^1.9.4", {}, OLD),
    ("^2.6", {}, None),
    ("^2.6", {"files": {"ignore": []}}, OLD),  # its settings say biome 1
    ("latest", {"$schema": "https://biomejs.dev/schemas/1.9.4/schema.json"}, OLD),
    ("^1.9.4", {"files": {"ignore": ["dist"]}}, OLD),
    ("^1.9.4", {"files": {"include": ["src/**"], "ignore": ["dist"]}}, []),
    ("^1.9.4", {"files": {"include": ["src/**", "tests"]}}, ["tests/seamspec"]),
    ("^1.9.4", {"files": {"ignore": ["**/seamspec/**", ".seamspec", ".github"]}}, []),
    ("^1.9.4", {"files": {"include": ["**/*.json"], "ignore": ["tests/**/*.json"]}}, OLD[:2]),
    ("^1.9.4", {"files": {"ignore": ["seamspec"]}}, OLD[:2]),  # at any depth
])  # fmt: skip
def test_biome_1_is_told_in_its_own_words(tmp_path, version, settings, left):
    package = _package(devDependencies={"@biomejs/biome": version})
    make(tmp_path, {"package.json": package, "biome.json": json.dumps(settings)})
    found = node.biome_left(tmp_path, ".", ["tool:biome-format"], NAMES)
    assert found == ("biome.json", [*node.BIOME_SKIPS, node.BIOME_CODE_ONLY] if left is None else left)
    if found[1]:
        key = "files.includes" if left is None else "files.ignore"
        assert f" to {key} in biome.json" in node.biome_add(*found)


def test_what_biome_2_is_told_to_read_by_name_is_not_left_out(tmp_path):
    make(tmp_path, {"package.json": "{}", "biome.json": '{"files": {"includes": ["src/**", "tests/seamspec/**"]}}'})
    assert node.biome_left(tmp_path, ".", ["tool:biome-format"], NAMES)[1] == ["!!tests/seamspec"]
    # a folder's name alone reads nothing in it (biome 2.6.12, review P14-T03)
    make(tmp_path, {"biome.json": '{"files": {"includes": ["src/**", "tests/seamspec"]}}'})
    assert node.biome_left(tmp_path, ".", ["tool:biome-format"], NAMES)[1] == []


def test_listing_a_member_still_says_the_root_tools_touch_locked_rules(tmp_path):
    root = make(git_init(tmp_path), {
        "package.json": _package(workspaces=["apps/*", "packages/*"], devDependencies={"@biomejs/biome": "^2.6"}),
        "package-lock.json": "{}", "biome.json": "{}\n", ".seamspec/config.toml": 'mode = "enforced"\n',
        "tests/seamspec/inv_1.test.ts": "",
        **{f"{folder}/{name}": text for folder in ("apps/web", "packages/common")
           for name, text in {"package.json": _package(scripts=SCRIPTS), "src/a.js": "", "src/a.test.js": ""}.items()},
    })  # fmt: skip
    _init(root)
    assert "ci.seamspec-excluded:biome" in _findings(root)
    _init(root, projects=["apps/web"])
    assert "ci.seamspec-excluded:biome" in _findings(root)


# --- a Python root (P14-F08) -----------------------------------------------------------------------------------------


def test_an_unlisted_folder_beside_a_python_root_has_no_jobs_to_read(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(init, "_prettier_ignores", lambda ctx, plan: seen.append(init._stack_projects(ctx)) or [])
    root = make(git_init(tmp_path), {
        "pyproject.toml": '[project]\nname = "app"\nversion = "1"\nrequires-python = ">=3.12"\n',
        "web/package.json": _package(prettier={}, devDependencies={"prettier": "3"}), "web/src/a.js": "",
    })  # fmt: skip
    make_plan(root, hosts=[], only=["ci"])
    make_plan(root, hosts=[], only=["ci"], projects=["web"])
    assert [list(found) for found in seen] == [[], ["web"]]
