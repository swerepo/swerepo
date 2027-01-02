"""Phase 14, change F (ADR-20261226-1e88; review P14-D04, P14-D13): where a TypeScript or JavaScript project uses
another's code, and what a workspace's members nobody listed use."""

import json
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make
from test_phase13_hygiene import rule

from swerepo import deploy
from swerepo import seamspec_component as ssc
from swerepo.boundaries import crossings, node_imports
from swerepo.check import MISSING, run_check
from swerepo.detect import list_files
from swerepo.init import apply, make_plan

WEB, ORDERS, COMMON = "services/web", "services/orders", "packages/common"
PNPM = "packages:\n  - 'services/*'\n  - 'packages/*'\n"


def package(name: str = "", **fields) -> str:
    return json.dumps({"name": name, **fields} if name else fields) + "\n"


def shop(tmp_path: Path, files: dict[str, str] | None = None, manager: str = "npm") -> Path:
    """Two services and a package in a workspace of npm's or pnpm's, or in none ("")."""
    root = {"npm": {"package.json": package(workspaces=["services/*", "packages/*"])},
            "pnpm": {"package.json": package(), "pnpm-workspace.yaml": PNPM}, "": {}}[manager]  # fmt: skip
    return make(git_init(tmp_path / "shop"), {
        **root, f"{WEB}/package.json": package("@shop/web"),
        f"{ORDERS}/package.json": package("@shop/orders", version="1.0.0"),
        f"{COMMON}/package.json": package("@shop/common"), **(files or {}),
    })  # fmt: skip


def found(root: Path, projects=(WEB, ORDERS), shared=()) -> list[tuple[str, str, str]]:
    return [(c.project, c.other, c.where) for c in crossings(root, projects, shared, list_files(root))]


# --- package.json ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("manager", "spec", "crosses"), [
    ("npm", "*", True),
    ("npm", "^1.0.0", True),
    ("npm", "npm:@shop/orders@1", False),  # the registry's
    ("npm", "github:shop/orders", False),
    ("npm", "shop/orders", False),
    ("pnpm", "workspace:*", True),
    ("pnpm", "workspace:../orders", True),
    ("pnpm", "^1.0.0", False),  # pnpm takes a plain version from the registry
    ("", "^1.0.0", False),  # in no workspace, so the registry's
    ("", "file:../orders", True),
    ("", "file:../orders/dist/orders-1.0.0.tgz", True),
    ("", "link:../orders", True),
    ("", "../orders", True),
    ("", "file:./vendored", False),
    ("", "file:../../../elsewhere", False),
])  # fmt: skip
@pytest.mark.parametrize("key", ["dependencies", "devDependencies"])
def test_a_dependency_on_anothers_package(tmp_path: Path, manager: str, spec: str, crosses: bool, key: str):
    where = f"{WEB}/package.json"
    root = shop(tmp_path, {where: package("@shop/web", **{key: {"@shop/orders": spec}})}, manager)
    assert found(root) == ([(WEB, ORDERS, where)] if crosses else [])
    assert found(root, shared=[ORDERS]) == []


def test_a_workspace_alias_counts_by_the_package_it_names(tmp_path: Path):
    uses = package("@shop/web", dependencies={"short": "workspace:@shop/orders@*"})
    assert found(shop(tmp_path, {f"{WEB}/package.json": uses}, "pnpm")) == [(WEB, ORDERS, f"{WEB}/package.json")]


def test_a_name_from_another_workspace_isnt_its_package(tmp_path: Path):
    root = shop(tmp_path, {
        "package.json": package(workspaces=["packages/*"]), "legacy/package.json": package(workspaces=["*"]),
        "legacy/orders/package.json": package("@shop/orders"),
        f"{WEB}/package.json": package("@shop/web", dependencies={"@shop/orders": "1"}),
    })  # fmt: skip
    assert found(root, [WEB, "legacy/orders"]) == []


@pytest.mark.parametrize(
    "text", ["{ not json", "[]", '{"dependencies": ["@shop/orders"]}', '{"dependencies": {"a": 1}}']
)
def test_a_broken_manifest_is_nobodys_crossing(tmp_path: Path, text: str):
    assert found(shop(tmp_path, {f"{WEB}/package.json": text, f"{WEB}/tsconfig.json": text})) == []


# --- tsconfig.json --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "crosses"), [
    ('{"compilerOptions": {"paths": {"@orders/*": ["../orders/src/*"]}}}', True),
    ('{ // ours\n "compilerOptions": {"paths": {"@orders/*": ["../orders/src/*"],}, /* all */ },\n}', True),
    ('{"compilerOptions": {"baseUrl": "..", "paths": {"@o": ["orders/src/index.ts"]}}}', True),
    ('{"compilerOptions": {"baseUrl": "./src", "paths": {"@/*": ["./*"], "~/*": ["../*"]}}}', False),
    ('{"compilerOptions": {"paths": {"@shop/*": ["../*/src"]}}}', False),  # every service's: none by name
    ('{"references": [{"path": "../orders"}]}', True),
    ('{"references": [{"path": "./tsconfig.node.json"}]}', False),
    ('{"extends": "../orders/tsconfig.json"}', True),
    ('{"extends": ["@tsconfig/node26/tsconfig.json", "../orders/tsconfig.json"]}', True),
    ('{"extends": "@shop/orders/tsconfig.json"}', False),  # a package: its package.json says so
    ('{"// extends": "../orders/tsconfig.json"}', False),
])  # fmt: skip
@pytest.mark.parametrize("name", ["tsconfig.json", "tsconfig.build.json"])
def test_what_a_tsconfig_leads_into(tmp_path: Path, text: str, crosses: bool, name: str):
    root = shop(tmp_path, {f"{WEB}/{name}": text})
    assert found(root) == ([(WEB, ORDERS, f"{WEB}/{name}")] if crosses else [])


def test_settings_for_the_whole_repository_are_nobodys_crossing(tmp_path: Path):
    """The usual monorepo: the root's tsconfig lists the projects, and each project extends the root's settings."""
    lists = {"references": [{"path": WEB}], "compilerOptions": {"paths": {"@shop/orders": [f"{ORDERS}/src"]}}}
    root = shop(tmp_path, {
        "src/main.ts": "", "tsconfig.json": json.dumps(lists),
        f"{WEB}/tsconfig.json": '{"extends": "../../tsconfig.base.json"}',
        f"{WEB}/eslint.config.js": 'import base from "../../eslint.config.js"\n',
        f"{WEB}/vitest.config.ts": 'import shared from "../../vitest.shared"\nimport p from "../../package.json"\n',
    })  # fmt: skip
    assert found(root, [".", WEB, ORDERS]) == []
    make(root, {f"{WEB}/src/a.ts": 'import { main } from "../../../src/main"\n'})
    assert found(root, [".", WEB, ORDERS]) == [(WEB, ".", f"{WEB}/src/a.ts")]  # the root's own code is a use


def test_a_path_that_stands_for_every_service_names_none(tmp_path: Path):
    paths = '{"compilerOptions": {"paths": {"@shop/*": ["../*/src"], "~/*": ["../../*"]}}}'
    root = shop(tmp_path, {"src/main.ts": "", f"{WEB}/tsconfig.json": paths})
    assert found(root, [".", WEB, ORDERS]) == []


def test_a_root_outside_any_workspace_that_maps_a_services_code_uses_it(tmp_path: Path):
    files = {"package.json": package("root"), "tsconfig.json": json.dumps({"references": [{"path": WEB}]})}
    root = shop(tmp_path, files, "")
    assert found(root, [".", WEB, ORDERS]) == [(".", WEB, "tsconfig.json")]
    make(root, {"tsconfig.json": json.dumps({"files": [], "references": [{"path": WEB}]})})  # only lists projects
    assert found(root, [".", WEB, ORDERS]) == []


# --- imports --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    'import { db } from "../../orders/src/db"',
    "import type { Order } from '../../orders/src/order'",
    'import "../../orders/src/register"',
    'import {\n  a,\n  b,\n} from "../../orders"',
    'export * from "../../orders/src/db"',
    'const db = await import(/* webpackChunkName: "db" */ "../../orders/src/db")',
    "const db = await import(`../../orders/src/db`)",
    'const db = require("../../orders/src/db")',
    'import db = require("../../orders/src/db")',
    'const tick = /[`"/]/.test(x) ? 1 / 2 : 3; import("../../orders/src/db")',
    "// it's here\nimport db from '../../orders/src/db'",
])  # fmt: skip
@pytest.mark.parametrize("end", ["ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"])
def test_an_import_by_path(tmp_path: Path, text: str, end: str):
    root = shop(tmp_path, {f"{WEB}/src/a.{end}": text + "\n"})
    assert found(root) == [(WEB, ORDERS, f"{WEB}/src/a.{end}")]


@pytest.mark.parametrize("text", [
    '// import "../../orders/src/db"',
    '/* import db from "../../orders/src/db"\n*/',
    """const help = 'import db from "../../orders/src/db"'""",
    'const help = `\nimport db from "../../orders/src/db"\n`',
    'readFile("../../orders/src/db")',
    'Array.from("../../orders/src/db")',
    'loader.require("../../orders/src/db")',
    'const link = { from: "../../orders/src/db" }',
    'import "./local"; import "../src/local"; import "../../ordersmith/src/db"; import "../../../../../orders"',
    "import(`../../orders/src/${name}`)",
])  # fmt: skip
def test_what_isnt_an_import_of_anothers_code(tmp_path: Path, text: str):
    assert found(shop(tmp_path, {f"{WEB}/src/a.ts": text + "\n"})) == []


@pytest.mark.parametrize("folder", ["node_modules/x", "dist", "build", "coverage"])
def test_installed_and_built_folders_are_passed_over(tmp_path: Path, folder: str):
    root = shop(tmp_path, {f"{WEB}/{folder}/a.js": 'import "../../orders/a"; import "../../../orders/a"\n'})
    assert found(root) == []


def test_a_regular_expression_or_a_division_hides_nothing():
    assert list(node_imports("a = b / c; import 'x'; d = e / f")) == ["x"]
    assert list(node_imports("s.replace(/['\"]/g, ''); import 'x'; t.split(/`/)")) == ["x"]
    assert list(node_imports("return /[/*]/.test(s); import('y')")) == ["y"]


def test_a_large_file_of_odd_text_ends():
    assert list(node_imports("const a = { b: '…', c: /x/ } // d\n" * 5_000 + "/* ` ' " + "import 'x'")) == []


# --- a workspace's members nobody listed (review P14-D04, P14-D13) ----------------------------------------------------


@pytest.mark.parametrize("manager", ["npm", "pnpm"])
def test_an_unlisted_package_may_be_used_and_may_not_use_a_service(tmp_path: Path, manager: str):
    uses = package("@shop/web", dependencies={"@shop/common": "workspace:*" if manager == "pnpm" else "*"})
    files = {f"{WEB}/package.json": uses, f"{WEB}/src/a.ts": 'import "../../../packages/common/src/b"\n'}
    root = shop(tmp_path, files, manager)
    for projects in ([WEB, ORDERS], [".", WEB, ORDERS]):
        assert found(root, projects) == []
    make(root, {f"{COMMON}/src/b.ts": 'import "../../../services/orders/src/db"\n'})
    assert found(root) == [(COMMON, ORDERS, f"{COMMON}/src/b.ts")]  # the root is no project here
    assert found(root, [".", WEB, ORDERS]) == [(".", ORDERS, f"{COMMON}/src/b.ts")]


def test_a_uv_workspace_whose_root_is_no_project(tmp_path: Path):
    """Review P14-D13's case."""
    toml = '[project]\nname = "{}"\ndependencies = [{}]\n'
    root = make(git_init(tmp_path / "uv"), {
        "pyproject.toml": '[tool.uv.workspace]\nmembers = ["packages/*", "services/*"]\nexclude = ["packages/old"]\n'
                          "[tool.uv.sources]\nweb = { workspace = true }\ncommon = { workspace = true }\n",
        f"{WEB}/pyproject.toml": toml.format("web", '"common"'), f"{ORDERS}/pyproject.toml": toml.format("orders", ""),
        f"{COMMON}/pyproject.toml": toml.format("common", '"web"'),
        "packages/old/pyproject.toml": toml.format("old", '"web @ file:../../services/web"'),
    })  # fmt: skip
    assert found(root) == [(COMMON, WEB, f"{COMMON}/pyproject.toml")]


def test_a_cargo_workspace_in_a_folder_nobody_listed(tmp_path: Path):
    crate = '[package]\nname = "{}"\n[dependencies]\n{}\n'
    files = {
        "backend/Cargo.toml": '[workspace]\nmembers = ["api", "worker", "common"]\n',
        "backend/api/Cargo.toml": crate.format("api", 'common = { path = "../common" }'),
        "backend/worker/Cargo.toml": crate.format("worker", ""),
        "backend/common/Cargo.toml": crate.format("common", 'api = { path = "../api" }'),
    }  # fmt: skip
    root = make(git_init(tmp_path / "cargo"), files)
    assert found(root, ["backend/api", "backend/worker"]) == [
        ("backend/common", "backend/api", "backend/common/Cargo.toml")]  # fmt: skip
    # listed itself, the workspace is what its members count as, and using one of them is no use of the workspace
    assert found(root, ["backend", "backend/api"]) == [("backend", "backend/api", "backend/common/Cargo.toml")]


def test_a_member_inside_another_service_is_that_services(tmp_path: Path):
    files = {"package.json": package(workspaces=["services/*", "services/orders/lib"]),
             f"{ORDERS}/lib/package.json": package("@shop/orders-lib"),
             f"{WEB}/src/a.ts": 'import "../../orders/lib/x"\n'}  # fmt: skip
    assert found(shop(tmp_path, files)) == [(WEB, ORDERS, f"{WEB}/src/a.ts")]


def test_a_folder_in_no_workspace_is_nobodys(tmp_path: Path):
    files = {"tools/gen/package.json": package("gen"), "tools/gen/a.ts": 'import "../../services/orders/src/db"\n'}
    assert found(shop(tmp_path, files), [".", WEB, ORDERS]) == []


@pytest.mark.parametrize(("where", "crosses"), [
    ("tests/seamspec/inv_0a1b2c3d.test.ts", False),
    (".seamspec/proposed/inv_0a1b2c3d/a.test.ts", False),
    ("tests/shop.test.ts", True),  # the root's own tests still count
    ("tests/seamspec.test.ts", True),
])  # fmt: skip
def test_seamspecs_rules_may_test_any_project(tmp_path: Path, where: str, crosses: bool):
    """Phase 14's trial: SeamSpec keeps every rule written in TypeScript in the root's `tests/seamspec/`, so the
    commit hook refused the first one about a listed package."""
    up = "../" * where.count("/")
    root = shop(tmp_path, {where: f'import {{ total }} from "{up}{WEB}/src/cart.js"\n', f"{WEB}/src/cart.ts": "",
                           f"{COMMON}/src/b.ts": "", "pnpm-lock.yaml": "", ".seamspec/config.toml": "",
                           ".swerepo.toml": f'[projects]\nlisted = ["{WEB}", "{ORDERS}"]\n'}, "pnpm")  # fmt: skip
    commit(root)
    assert found(root, [".", WEB, ORDERS]) == ([(".", WEB, where)] if crosses else [])
    assert rule(root, "service-boundaries")._crossings(root) == ([f". uses {WEB} ({where})"] if crosses else [])


# --- check, and the rule ----------------------------------------------------------------------------------------------


def test_check_warns_about_a_typescript_service(tmp_path: Path):
    root = shop(tmp_path, {f"{WEB}/src/a.ts": 'import "../../orders/src/db"\n', f"{ORDERS}/src/db.ts": ""})
    apply(make_plan(root, only=["docs"], hosts=[], projects=[WEB, ORDERS]), root)
    (finding,) = [f for f in run_check(root).findings if f.item.startswith("docs.boundaries")]
    assert finding.item == f"docs.boundaries.{WEB}" and finding.status == MISSING and not finding.blocking
    assert f"{WEB} uses the code of {ORDERS} ({WEB}/src/a.ts)" in finding.message


TS = {"src/a.ts": "export {}\n"}
ROOTS = [
    ({}, []),
    ({"package.json": "{}\n"}, []),
    ({"package.json": package(devDependencies={"husky": "9"}), "commitlint.config.js": ""}, []),
    ({"package.json": package("app"), **TS}, []),
    ({"package.json": package("app"), **TS, "yarn.lock": ""}, []),
    ({"package.json": package("app", packageManager="bun@1"), **TS}, []),
    ({"package.json": package("app"), **TS, "package-lock.json": "{}", "pnpm-lock.yaml": ""}, []),
    ({"package.json": package(workspaces=["services/*"])}, []),  # every member listed
    ({"package.json": package(workspaces=["services/*", "packages/*"])}, []),
    ({"package.json": package(workspaces=["services/*", "packages/*"])}, [COMMON]),
    ({"package.json": package(), "pnpm-workspace.yaml": PNPM, "pnpm-lock.yaml": ""}, []),
    ({"package.json": package(), "pnpm-workspace.yaml": PNPM.replace("services", "x").replace("packages/", "y/")}, []),
]


@pytest.mark.parametrize(("files", "skipped"), ROOTS)
def test_the_rule_counts_a_node_root_as_swerepo_does(tmp_path: Path, files, skipped):
    root = shop(tmp_path, {**files, f"{COMMON}/src/b.ts": "", ".seamspec/config.toml": ""}, "")
    commit(root)  # the rule reads tracked files
    expected = deploy.root_is_project(root, [WEB, ORDERS], list_files(root), skipped)
    assert (rule(root, "service-boundaries")._root_project(root, [WEB, ORDERS], skipped) is not None) is expected


def test_those_roots_cover_both_answers(tmp_path: Path):
    answers = []
    for number, (files, skipped) in enumerate(ROOTS):
        root = shop(tmp_path / str(number), {**files, f"{COMMON}/src/b.ts": ""}, "")
        answers.append(deploy.root_is_project(root, [WEB, ORDERS], list_files(root), skipped))
    assert answers == [False, False, False, True, False, False, False, False, True, False, True, True]


def test_version_1_is_outgrown_by_node_or_by_an_unlisted_member_it_never_read(tmp_path: Path):
    def why(root: Path, listed: list[str], locked: int = 1) -> str | None:
        return ssc.outgrown(root, "service-boundaries", listed, [], locked, (), list_files(root))

    assert why(shop(tmp_path / "a"), [WEB, ORDERS]) == (
        f"doesn't read TypeScript or JavaScript: the root, {WEB}/, {ORDERS}/")  # fmt: skip
    assert why(shop(tmp_path / "a2"), [WEB, ORDERS], 2) is None
    go = {f"{name}/go.mod": f"module x/{name}\n" for name in ("api", "jobs")}
    assert why(make(git_init(tmp_path / "b"), go), ["api", "jobs"]) is None
    node_root = make(git_init(tmp_path / "c"), {**go, "package.json": package("app"), **TS})
    assert "JavaScript: the root" in (why(node_root, ["api", "jobs"]) or "")
    tools = make(git_init(tmp_path / "d"), {**go, "package.json": package(devDependencies={"husky": "9"})})
    assert why(tools, ["api", "jobs"]) is None
    names = ("api", "jobs", "common")
    crates = {f"{name}/Cargo.toml": f'[package]\nname = "{name}"\n' for name in names}
    cargo = {"Cargo.toml": '[workspace]\nmembers = ["*"]\n', **crates}
    rust = make(git_init(tmp_path / "e"), cargo)
    assert why(rust, ["api", "jobs"]) == "doesn't read common/, in a workspace here and not listed"
    assert why(rust, ["api", "jobs", "common"]) is None
    inner = make(git_init(tmp_path / "f"), {f"backend/{name}": text for name, text in cargo.items()})
    assert why(inner, ["backend", "backend/api"]) is None  # a listed workspace's own were read by @1 too


@pytest.mark.parametrize("crosses", [False, True])
def test_init_offers_version_2_in_place_of_a_locked_1_where_it_passes(tmp_path: Path, monkeypatch, crosses: bool):
    FakeSeamspec(tmp_path / "fake", monkeypatch)
    origin = {"type": "manual", "text": "", "ref": "swerepo:hygiene/service-boundaries@1"}
    assert ssc.HYGIENE["service-boundaries"].origin_ref == origin["ref"].replace("@1", "@2")
    root = shop(tmp_path, {
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
        ".seamspec/invariants/inv_0000abcd.json": json.dumps(
            {"id": "inv_0000abcd", "status": "LOCKED", "title": "t", "origin": origin}),
        f"{WEB}/src/a.ts": 'import "../../orders/src/db"\n' if crosses else "",
    })  # fmt: skip
    apply(make_plan(root, only=["docs", "ci"], hosts=[], projects=[WEB, ORDERS]), root)
    plan = make_plan(root, only=["seamspec"])
    assert ("service-boundaries" in plan.seamspec_propose) is not crosses
    if not crosses:
        assert plan.seamspec_replace["service-boundaries"] == (
            "inv_0000abcd", f"the locked one doesn't read TypeScript or JavaScript: the root, {WEB}/, {ORDERS}/",
        )  # fmt: skip
        found = {f.item: f for f in run_check(root, only=["seamspec"]).findings}
        finding = found["seamspec.hygiene.service-boundaries"]
        assert finding.status == MISSING and "proposes @2 to replace it" in finding.message


def test_the_rule_is_run_again_when_a_file_it_reads_changes():
    assert {"**/package.json", "**/pnpm-workspace.yaml", "**/.npmrc", "**/tsconfig*.json", "**/*.tsx", "**/*.cjs"} <= {
        *ssc.HYGIENE["service-boundaries"].scope_paths}  # fmt: skip
