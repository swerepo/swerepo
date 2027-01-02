"""Phase 14's reading of TypeScript and JavaScript projects (ADR-20261226-1e88, review P14-D, changes A and B.2):
what counts as one, its package manager, the Node versions it supports, and the checks CI runs. Files only: nothing is
downloaded and no script runs."""

import json
from pathlib import Path

import pytest
from repo_helpers import git_init, make

from swerepo import node
from swerepo.detect import detect


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _read(root: Path, folder: str = ".") -> node.Found:
    return node.read(root, folder, detect(root).files)


def _checks(root: Path, files: dict[str, str]) -> tuple[list[str], list[str]]:
    make(root, files)
    return node.choose_checks(root, ".")


# --- what counts (A.2, A.3) --------------------------------------------------------------------------------------


@pytest.mark.parametrize("files", [
    {"package.json": _package(devDependencies={"prettier": "3.8.1"})},
    {"package.json": _package(scripts={"lint": "prettier --check ."}), "commitlint.config.js": "",
     ".prettierrc.cjs": ""},
    {"package.json": _package(scripts={"test": 'echo "Error: no test specified" && exit 1'})},
    {"package.json": "{}\n", "web/package.json": "{}\n", "web/src/app.ts": ""},
    {"package.json": "{}\n", "scripts/release.mjs": ""},
])  # fmt: skip
def test_a_root_package_json_with_only_tools_is_no_project(tmp_path, files):
    make(git_init(tmp_path), files)
    found = detect(tmp_path)
    assert "." not in [p.path for p in found.projects]
    assert "only holds the repository's tools" in found.skipped_projects[0].reason
    assert not node.root_project(tmp_path, found.files)


@pytest.mark.parametrize("files", [
    {"package.json": _package(workspaces=["packages/*"])},
    {"package.json": "{}\n", "pnpm-workspace.yaml": "packages:\n  - packages/*\n"},
    {"package.json": _package(scripts={"test": "node --test"})},
    {"package.json": _package(scripts={"build": "vite build"})},
    {"package.json": _package(main="index.js")},
    {"package.json": _package(devDependencies={"vitest": "5.1.2"})},
    {"package.json": "{}\n", "src/app.ts": ""},
])  # fmt: skip
def test_a_root_package_json_with_work_of_its_own_is_a_project(tmp_path, files):
    make(git_init(tmp_path), files)
    found = detect(tmp_path)
    assert [(p.path, p.kind) for p in found.projects] == [(".", "javascript")]
    assert node.root_project(tmp_path, found.files)


def test_typescript_needs_a_package_json_and_comes_after_the_other_languages(tmp_path):
    make(git_init(tmp_path), {
        "e2e/tsconfig.json": "{}\n",  # settings alone are no project
        "ui/package.json": "{}\n", "ui/tsconfig.json": "{}\n",
        "api/go.mod": "module example.com/api\n", "api/package.json": "{}\n", "api/tsconfig.json": "{}\n",
        "cli/Cargo.toml": "[package]\n", "cli/package.json": "{}\n",
    })  # fmt: skip
    assert [(p.path, p.kind) for p in detect(tmp_path).projects] == [
        ("api", "go"), ("cli", "rust"), ("ui", "typescript"),
    ]  # fmt: skip


# --- the package manager (A.4) --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("files", "manager", "lock"), [
    ({"package.json": "{}"}, "npm", ""),
    ({"package.json": "{}", "package-lock.json": "{}"}, "npm", "package-lock.json"),
    ({"package.json": "{}", "package-lock.json": "{}", "npm-shrinkwrap.json": "{}"}, "npm", "npm-shrinkwrap.json"),
    ({"package.json": "{}", "pnpm-lock.yaml": ""}, "pnpm", "pnpm-lock.yaml"),
    ({"package.json": _package(packageManager="pnpm@10.6.0+sha512.abc"), "package-lock.json": "{}"}, "pnpm", ""),
    ({"package.json": _package(devEngines={"packageManager": {"name": "pnpm", "version": "^10"}})}, "pnpm", ""),
    ({"package.json": _package(devEngines={"packageManager": [{"name": "npm"}, {"name": "pnpm"}]})}, "npm", ""),
])  # fmt: skip
def test_the_manager_is_the_named_one_then_the_locks(tmp_path, files, manager, lock):
    make(git_init(tmp_path), files)
    found = _read(tmp_path)
    assert (found.manager, found.lock) == (manager, lock)


@pytest.mark.parametrize(("files", "said"), [
    ({"package.json": "{}", "yarn.lock": ""}, "uses yarn, and SWERepo supports npm and pnpm"),
    ({"package.json": "{}", "bun.lockb": ""}, "uses bun"),
    ({"package.json": _package(packageManager="yarn@4.1.0"), "package-lock.json": "{}"}, "uses yarn"),
    ({"package.json": _package(packageManager="$(evil)@1")}, "uses another package manager"),
    ({"package.json": "{}", "package-lock.json": "{}", "pnpm-lock.yaml": ""},
     "has package-lock.json and pnpm-lock.yaml, so it gets no jobs: remove the one"),
    ({"package.json": "{ not json"}, "can't be read as JSON"),
])  # fmt: skip
def test_a_project_ci_cant_run_says_why(tmp_path, files, said):
    make(git_init(tmp_path), files)
    found = _read(tmp_path)
    assert found.manager is None and said in found.problem and "evil" not in found.problem


def test_a_lock_file_git_ignores_isnt_one_ci_has(tmp_path):
    make(git_init(tmp_path), {"package.json": "{}", "package-lock.json": "{}", ".gitignore": "package-lock.json\n"})
    assert _read(tmp_path).lock == ""


# --- Node versions (A.5) --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("declared", "lines"), [
    (">=22.18", ("22", "24", "26")), ("^22 || ^24", ("22", "24")), (">=22.18 <25", ("22", "24")),
    ("22 - 24", ("22", "24")), ("~24.1", (">=24.1.0 <24.2.0",)), ("24.x", ("24",)), ("v24.1.0", ("24.1.0",)),
    ("*", ("22", "24", "26")),
    ("^20.19.0 || >=22.12.0", ("22", "24", "26")), ("<=22", ("22",)), (">= 24", ("24", "26")),
    ("20.x", ("20",)), ("18 || 20", ("20",)), (">=28", ()), ("lts/*", None), ("latest", None),
])  # fmt: skip
def test_engines_node_gives_each_supported_line_it_allows(declared, lines):
    assert node.lines_allowed(declared) == lines


def test_a_node_version_file_wins_then_engines_then_the_newest_lts(tmp_path):
    make(git_init(tmp_path), {
        "a/package.json": _package(engines={"node": "^22"}), "a/.nvmrc": "24\n",
        "b/package.json": _package(engines={"node": "^22"}), "b/.nvmrc": "\n",
        "c/package.json": "{}",
        "d/package.json": _package(engines={"node": "lts/*"}),
        "e/package.json": _package(engines={"node": "18.x"}),
    })  # fmt: skip
    found = {folder: _read(tmp_path, folder) for folder in "abcde"}
    assert (found["a"].node, found["a"].node_file) == ((), "a/.nvmrc")
    assert (found["b"].node, found["b"].node_file) == (("22",), "")
    assert found["c"].node == (node.NODE_PIN,) and not any("engines" in note for note in found["c"].notes)
    assert found["d"].node == (node.NODE_PIN,) and any("can't read its engines.node" in n for n in found["d"].notes)
    assert found["e"].node == ("18",) and any("no longer gets security fixes" in note for note in found["e"].notes)


# --- the checks (B.2) -------------------------------------------------------------------------------------------------


def test_the_projects_own_scripts_come_first(tmp_path):
    scripts = {"test": "vitest run", "lint": "eslint .", "check:format": "prettier --check .", "type-check": "tsc"}
    checks, notes = _checks(tmp_path, {
        "package.json": _package(scripts=scripts, devDependencies={"typescript": "5", "vitest": "5"}),
        "tsconfig.json": "{}",
    })  # fmt: skip
    assert checks == ["script:test", "script:lint", "script:check:format", "script:type-check"] and not notes
    assert [node.command(c, "pnpm") for c in checks] == [
        "pnpm test", "pnpm run lint", "pnpm run check:format", "pnpm run type-check",
    ]  # fmt: skip


def test_without_scripts_the_tools_it_has_and_configures_run(tmp_path):
    has = {"jest": "30", "eslint": "10", "prettier": "3", "typescript": "5"}
    files = {
        "package.json": _package(devDependencies=has),
        "tsconfig.json": "{}",
        "eslint.config.mjs": "",
        ".prettierrc": "",
    }
    checks, _ = _checks(tmp_path, files)
    assert [node.command(c, "npm") for c in checks] == [
        "npx --no-install jest --ci", "npx --no-install eslint .", "npx --no-install prettier --check .",
        "npx --no-install tsc --noEmit",
    ]  # fmt: skip
    (tmp_path / "eslint.config.mjs").unlink()
    (tmp_path / ".prettierrc").unlink()  # a tool with no settings of its own isn't one the project uses to check
    assert node.choose_checks(tmp_path, ".")[0] == ["tool:jest", node.PINNED_BIOME, "tool:tsc"]


def test_biome_formats_only_with_its_settings_and_not_twice(tmp_path):
    has = {node.BIOME_PACKAGE: "2.6.12"}
    checks, _ = _checks(tmp_path, {"package.json": _package(devDependencies=has), "biome.json": "{}"})
    assert checks == ["script:test", "tool:biome-lint", "tool:biome-format"]
    checks, _ = _checks(tmp_path, {"package.json": _package(devDependencies=has, scripts={"lint": "biome check ."})})
    assert checks == ["script:test", "script:lint"]


@pytest.mark.parametrize(("script", "changes"), [
    ("eslint . --fix", True), ("biome check --write .", True), ("biome lint --apply-unsafe", True),
    ("prettier -w .", True), ("tsc && node_modules/.bin/prettier . -w", True), ("npm run lint -w packages/a", False),
    ("eslint . --fix-dry-run", False), ("prettier --check .", False),
])  # fmt: skip
def test_a_lint_script_that_repairs_isnt_run(tmp_path, script, changes):
    assert node.changes_files(script) is changes
    checks, notes = _checks(tmp_path, {"package.json": _package(scripts={"lint": script})})
    assert ("script:lint" in checks) is not changes
    assert any("its lint script changes files" in note for note in notes) is changes


def test_a_script_that_repairs_through_another_one_isnt_run(tmp_path):
    scripts = {"lint": "npm run lint:js", "lint:js": "eslint . --fix"}
    assert "script:lint" not in _checks(tmp_path, {"package.json": _package(scripts=scripts)})[0]


def test_project_references_are_checked_with_a_build_that_writes_nothing(tmp_path):
    settings = (
        '{\n  // two projects\n  "compilerOptions": {"paths": {"@orders/*": ["./src/*"]}},\n'
        '  "references": [{"path": "a"},],\n}\n'
    )
    has = _package(devDependencies={"typescript": "5"})
    checks, _ = _checks(tmp_path, {"package.json": has, "tsconfig.json": settings})
    assert node.command(checks[-1], "npm") == "npx --no-install tsc -b --noEmit"


@pytest.mark.parametrize(("has", "said"), [({"typescript": "5", "vue": "3"}, "it uses vue"), ({}, "doesn't depend on")])
def test_types_ci_cant_check_are_said(tmp_path, has, said):
    checks, notes = _checks(tmp_path, {"package.json": _package(devDependencies=has), "tsconfig.json": "{}"})
    assert not any(node.CHECKS[c] == "types" for c in checks) and any(said in note for note in notes)


def test_no_tool_the_project_lacks_is_downloaded_but_the_pinned_biome():
    for check in node.CHECKS:
        command = node.command(check, "npm")
        assert ("--yes" in command) is (check == node.PINNED_BIOME)
        assert command.startswith(("npm ", "npx --no-install ")) or check == node.PINNED_BIOME


@pytest.mark.parametrize(("files", "tests"), [
    (["src/a.test.ts"], True), (["src/a.spec.jsx"], True), (["__tests__/a.js"], True), (["test/a.mjs"], True),
    (["src/a.ts"], False), (["tests/seamspec/rule.test.ts"], False), (["web/a.test.ts"], False),
    (["tests/data.json"], False),
])  # fmt: skip
def test_what_counts_as_a_test(files, tests):
    assert node.has_tests(files, ignore=["web"]) is tests
