"""Phase 14's TypeScript starter (ADR-20261226-1e88, change G): `--start typescript`, the menu and `add service`.
SWERepo writes the files itself; npm (pnpm inside a pnpm workspace) only records the tools' versions. The starter was
run with the real npm, pnpm, biome, tsc and vitest in fresh clones when it was built; these tests stand in for the
tools, so none downloads anything."""

import json
import os
from pathlib import Path

import pytest
from repo_helpers import UV, commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import detect, node, privacy, start
from swerepo import seamspec_component as ssc
from swerepo.check import OUTDATED, run_check
from swerepo.cli import app
from swerepo.init import make_plan

NPM_LOCK = '{"lockfileVersion": 3}\n'
WORKFLOW = ".github/workflows/swerepo-ci.yml"
FAKE = """#!/bin/sh
echo "$(basename "$0") $* in $(pwd)" >> "{log}"
[ -f "{fails}" ] && cat "{fails}" >&2 && exit 1
case "$*" in
*--save-dev*) mkdir -p node_modules/x && echo x > node_modules/x/index.js
  [ "$(basename "$0")" = pnpm ] && echo lock > pnpm-lock.yaml && echo x > pnpm-workspace.yaml || echo lock > {lock}
esac
exit 0
"""


def _package(**fields) -> str:
    return json.dumps(fields, indent=2) + "\n"


def _plan(root: Path, *specs: str) -> list[start.Step]:
    return start.plan_starts(root, start.parse(list(specs)))


def _run(root: Path, *args: str):
    return CliRunner().invoke(app, ["init", "--path", str(root), "--no-github", "--no-seamspec", *args])


class Tools:
    """npm and pnpm first on the PATH, noting what they ran and where."""

    def __init__(self, folder: Path, monkeypatch):
        self.log, self.fails = folder / "log", folder / "fails"
        (folder / "bin").mkdir(parents=True)
        for name in ("npm", "pnpm"):
            text = FAKE.format(log=self.log, fails=self.fails, lock="package-lock.json")
            (folder / "bin" / name).write_text(text)
            (folder / "bin" / name).chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder / 'bin'}{os.pathsep}{os.environ['PATH']}")

    def ran(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.is_file() else []


@pytest.fixture
def tools(tmp_path, monkeypatch) -> Tools:
    return Tools(tmp_path / "tools", monkeypatch)


# --- the files -------------------------------------------------------------------------------------------------------


def test_the_starters_own_checks_are_the_ones_ci_runs(tmp_path, staged):
    root = git_init(tmp_path / "shop")
    done = _run(root, "--start", "typescript", "--yes")
    assert done.exit_code == 0 and "Started the root (TypeScript): 7 file(s)." in done.output, done.output
    text = (root / WORKFLOW).read_text()
    for run in ("npm ci", "npm test", "npm run lint", "npm run format:check", "npm run typecheck"):
        assert f"- run: {run}\n" in text, run
    assert 'node: ["22", "24", "26"]' in text
    package = json.loads((root / "package.json").read_text())
    assert package["private"] is True and package["type"] == "module" and package["engines"] == {"node": ">=22.18"}
    assert package["scripts"] == {
        "start": "node src/index.ts", "test": 'vitest run --exclude "tests/seamspec/**"', "lint": "biome lint",
        "format:check": "biome format", "typecheck": "tsc",
    }  # fmt: skip
    assert not ssc.vitest_takes_rules(root)  # SeamSpec's rules stay out of the project's own run
    options = json.loads((root / "tsconfig.json").read_text())
    wanted = ("strict", "noEmit", "erasableSyntaxOnly", "allowImportingTsExtensions")
    assert all(options["compilerOptions"][name] is True for name in wanted)
    assert options["compilerOptions"]["types"] == ["node"] and options["exclude"] == ["tests/seamspec"]
    assert 'from "./greeting.ts"' in (root / "src/index.ts").read_text()  # Node runs it only written out
    assert "node_modules/" in (root / ".gitignore").read_text().splitlines()
    again = _run(root, "--start", "typescript", "--yes")
    assert "Nothing to do." in again.output, again.output


def test_biome_keeps_to_code_and_leaves_what_others_write(tmp_path, staged):
    """biome 2.6 checks YAML and Markdown too, so SWERepo's own files turned a new project's first build red."""
    root = git_init(tmp_path / "shop")
    _run(root, "--start", "typescript", "--yes")
    text = (root / "biome.json").read_text()
    assert text == (
        '{\n  "files": {\n    "includes": [\n      "**",\n      "!!.github/swerepo",\n      "!!.seamspec",\n'
        '      "!!tests/seamspec",\n      "!**/*.{md,yml,yaml}"\n    ]\n  },\n'
        '  "formatter": {\n    "indentStyle": "space"\n  }\n}\n'
    )
    written = [".github/swerepo/", ".seamspec/", "tests/seamspec/", "docs/adr/", "chart/templates/", "AGENTS.md"]
    assert node.biome_left(root, ".", ["script:format:check"], written) == ("biome.json", [])


def test_a_name_npm_would_refuse_is_never_given(tmp_path, tools):
    root = make(git_init(tmp_path / "My Shop"), {})
    names = [step.name for step in _plan(root, "typescript", "services/vitest=typescript", "2fa=typescript")]
    assert names == ["my-shop", "app-vitest", "app-2fa"]  # a package can't install one of its own name


# --- what is there already ---------------------------------------------------------------------------------------


def test_another_project_is_named_and_the_same_is_listed_as_it_is(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {"js/package.json": _package(scripts={"test": "node --test"}),
                "ts/package.json": "{}\n", "ts/tsconfig.json": "{}\n", "half/biome.jsonc": "{}\n"})  # fmt: skip
    with pytest.raises(start.StartError, match="js holds a JavaScript project, not TypeScript"):
        _plan(root, "js=typescript")
    with pytest.raises(start.StartError, match="ts holds a TypeScript project, not Python"):
        _plan(root, "ts=python")
    with pytest.raises(start.StartError, match="half/biome.jsonc is there already"):
        _plan(root, "half=typescript")
    (step,) = _plan(root, "ts=typescript")
    assert step.exists and step.line == "ts: a TypeScript project is there already: listed as it is"


def test_a_package_json_for_the_repositorys_tools_isnt_a_project(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {"package.json": _package(devDependencies={"prettier": "3"})})
    (step,) = _plan(root, "python")
    assert not step.exists  # as before 0.7: a pyproject.toml beside it
    with pytest.raises(start.StartError, match="--start typescript: package.json is there already"):
        _plan(root, "typescript")


# --- other projects around it --------------------------------------------------------------------------------------


def _made(root: Path, step: start.Step) -> tuple[dict, str]:
    files = start.node_files(step)
    return json.loads(files["biome.json"]), json.loads(files["package.json"])["scripts"]["test"]


def test_a_root_and_a_service_started_together_leave_each_other_alone(tmp_path, tools):
    """Two biome.json files, one inside the other, stop biome above unless the inner one says it isn't the root's; and
    the root's vitest would run the service's tests without its dependencies."""
    root = git_init(tmp_path / "repo")
    for specs in (["typescript", "services/web=typescript"], ["services/web=typescript", "typescript"]):
        steps = {step.start.folder: step for step in _plan(root, *specs)}
        biome, test = _made(root, steps["."])
        assert "root" not in biome and "!!services/web" not in biome["files"]["includes"]
        assert test == 'vitest run --exclude "tests/seamspec/**" --exclude "services/web/**"'
        biome, test = _made(root, steps["services/web"])
        assert biome["root"] is False and list(biome)[0] == "root"
        assert test == 'vitest run --exclude "tests/seamspec/**"'


def test_a_root_started_later_leaves_out_settings_that_say_they_are_the_roots(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {
        "services/web/package.json": "{}\n", "services/web/biome.json": "{}\n",
        "services/web/admin/package.json": "{}\n",
        "services/shop/package.json": "{}\n", "services/shop/biome.json": '{\n  // inner\n  "root": false,\n}\n',
    })  # fmt: skip
    (step,) = _plan(root, "typescript")
    assert step.around == start.Around(False, ("services/web",), ("services/shop", "services/web"))
    biome, _ = _made(root, step)
    assert biome["files"]["includes"][-1] == "!!services/web"
    (inner,) = _plan(root, "services/web/tool=typescript")
    assert inner.around.nested  # biome.json in a folder above, though not at the root
    (alone,) = _plan(root, "libs/x=typescript")
    assert alone.around == start.Around()  # `"root": false` with nothing above would make biome ignore it


@pytest.mark.parametrize(("above", "nested"), [
    ({"files": {"includes": ["**", "!**/dist"]}}, True),
    ({"files": {"includes": ["apps/**"]}}, True),
    ({"files": {"includes": ["**", "!services"]}}, False),
    ({"files": {"ignore": ["dist"]}}, False),  # biome 1's, which the project's biome 2 refuses
])  # fmt: skip
def test_a_start_the_settings_above_leave_out_lints_by_its_own(tmp_path, tools, above, nested):
    """Found with review P14-T03: told it isn't the root's, biome goes by the settings above, and where they leave the
    folder out the new project's lint job fails with no file to check."""
    root = make(git_init(tmp_path / "repo"), {"biome.json": json.dumps(above)})
    (step,) = _plan(root, "services/web=typescript")
    biome, _ = _made(root, step)
    assert biome.get("root", True) is not nested


def test_a_later_service_warns_that_the_roots_tests_would_run_its(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {"package.json": _package(scripts={"test": "vitest run"})})
    (step,) = _plan(root, "services/web=typescript")
    note = start.run(root, step).note
    assert note == ("the root's own tests would run services/web's too: add --exclude \"services/web/**\" to the test "
                    "script in its package.json")  # fmt: skip
    for script in ('vitest run --exclude "services/api/**"', "vitest run --dir src", "jest"):
        make(root, {"package.json": _package(scripts={"test": script})})
        (step,) = _plan(root, "services/api=typescript")
        assert start._runs_its_tests(root, step) is None, script


# --- npm's and pnpm's part ---------------------------------------------------------------------------------------


def test_npm_records_the_tools_and_installs_after_the_move(tmp_path, tools):
    root = git_init(tmp_path / "repo")
    (step,) = _plan(root, "services/web=typescript")
    done = start.run(root, step)
    assert done.note is None and sorted(done.files) == [f"services/web/{name}" for name in (
        "biome.json", "package-lock.json", "package.json", "src/greeting.ts", "src/index.ts",
        "tests/greeting.test.ts", "tsconfig.json")]  # fmt: skip
    assert not (root / "services/web/node_modules").exists()  # never moved in
    add, install = tools.ran()
    assert add.startswith("npm install --package-lock-only --save-dev typescript vitest @biomejs/biome @types/node in ")
    assert str(root) not in add  # outside the repository
    assert install == f"npm ci in {(root / 'services/web').resolve()}"
    assert step.commands[1:] == [add.partition(" in ")[0], "npm ci"]  # the plan names what runs


def test_npms_error_is_said_and_not_where_its_log_is(tmp_path, tools):
    root = git_init(tmp_path / "repo")
    tools.fails.write_text("npm warn old\nnpm error code ECONNREFUSED\nnpm error syscall connect\nnpm error\n"
                           f"npm error FetchError: request to https://r.example failed in {root}\nnpm error     at x\n"
                           "npm error A complete log of this run can be found in: /x/y.log\n")  # fmt: skip
    (step,) = _plan(root, "typescript")
    with pytest.raises(start.StartError) as error:
        start.run(root, step)
    assert str(error.value) == ("npm install failed (exit status 1): FetchError: request to https://r.example failed "
                                "in <folder>")  # fmt: skip
    assert not (root / "package.json").exists()  # nothing half made


def test_an_install_that_fails_after_the_move_is_a_note(tmp_path, tools, monkeypatch):
    root = git_init(tmp_path / "repo")
    (step,) = _plan(root, "services/web=typescript")
    real = start._stage

    def then_offline(*args) -> None:
        real(*args)
        tools.fails.write_text("npm error network offline\n")

    monkeypatch.setattr(start, "_stage", then_offline)
    note = start.run(root, step).note
    assert note == ("npm ci failed (exit status 1): network offline: the files are in place; run npm ci in "
                    "services/web to finish")  # fmt: skip


# --- workspaces ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("before", "after"), [
    ('{"workspaces": ["a"]}', '{"workspaces": ["a", "svc/b"]}'),
    ('{"workspaces":["a","c"]}', '{"workspaces":["a","c","svc/b"]}'),
    ('{\n  "workspaces": [\n    "a"\n  ]\n}\n', '{\n  "workspaces": [\n    "a",\n    "svc/b"\n  ]\n}\n'),
    ('{\r\n\t"workspaces": [\r\n\t\t"a",\r\n\t\t"!c"\r\n\t]\r\n}',
     '{\r\n\t"workspaces": [\r\n\t\t"a",\r\n\t\t"!c",\r\n\t\t"svc/b"\r\n\t]\r\n}'),
    ('{"workspaces": {"nohoist": ["x"], "packages": [ "a" ]}, "b": 1.0}',
     '{"workspaces": {"nohoist": ["x"], "packages": [ "a", "svc/b" ]}, "b": 1.0}'),
    ('{"x": {"workspaces": ["no"]}, "s": "\\"workspaces\\": [", "workspaces": ["é"]}',
     '{"x": {"workspaces": ["no"]}, "s": "\\"workspaces\\": [", "workspaces": ["é", "svc/b"]}'),
    ('\ufeff{"workspaces": ["a"]}', '\ufeff{"workspaces": ["a", "svc/b"]}'),
])  # fmt: skip
def test_the_workspaces_gain_one_item_and_every_other_byte_is_kept(before, after):
    assert start.insert_member(before, "npm", "svc/b") == after


@pytest.mark.parametrize("text", [
    '{"workspaces": "a"}', '{"workspaces": []}', "{}", "[]", "not json", '{"workspaces": ["a"',
    '{"workspaces": ["a"],}',
    '{"workspaces": ["a"], "workspaces": ["c"]}',  # npm reads the last one
])  # fmt: skip
def test_workspaces_it_cant_edit_are_refused(text):
    assert start.insert_member(text, "npm", "b") is None


def test_a_start_inside_an_npm_workspace_joins_it(tmp_path, tools):
    package = _package(name="shop", workspaces=["libs/*"])
    root = make(git_init(tmp_path / "repo"), {"package.json": package, "package-lock.json": NPM_LOCK,
                "libs/web/package.json": _package(name="web")})  # fmt: skip
    first, second = _plan(root, "apps/web=typescript", "sites/web=typescript")
    assert first.join == start.Join("npm", ".", "package.json", "apps/web", False, "package-lock.json")
    assert (first.name, second.name) == ("apps-web", "sites-web")  # npm refuses two packages of one name
    assert first.commands[-2:] == ["npm install --package-lock-only in .", "apps/web added to the workspaces in "
                                   "package.json"]  # fmt: skip
    done = [start.run(root, step) for step in (first, second)]
    assert json.loads((root / "package.json").read_text())["workspaces"] == ["libs/*", "apps/web", "sites/web"]
    assert not any("lock" in name for one in done for name in one.files)  # the workspace has one lock file: its own
    assert tools.ran()[1] == f"npm install --package-lock-only in {root.resolve()}"
    (covered,) = _plan(root, "libs/ui=typescript")
    assert covered.join is not None and covered.join.covered and covered.name == "ui"
    (root / "package-lock.json").unlink()
    (unlocked,) = _plan(root, "libs/ui=typescript")
    assert unlocked.join is not None and unlocked.join.lock is None
    ran = len(tools.ran())
    start.run(root, unlocked)
    assert len(tools.ran()) == ran + 1  # no lock file to bring along


def test_two_starts_with_one_name_in_a_workspace_get_two(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {"package.json": _package(workspaces=["*/*"])})
    assert [s.name for s in _plan(root, "apps/web=typescript", "sites/web=typescript")] == ["web", "sites-web"]


def test_inside_a_pnpm_workspace_only_pnpm_is_needed(tmp_path, tools, monkeypatch):
    root = make(git_init(tmp_path / "repo"), {"package.json": "{}\n", "pnpm-lock.yaml": "lock\n",
                "pnpm-workspace.yaml": 'packages:\n  - "services/*"\n  - "!services/old"\n'})  # fmt: skip
    monkeypatch.setattr(start, "starter_tool", lambda stack: None if stack == "typescript" else f"/bin/{stack}")
    (step,) = _plan(root, "services/web=typescript")
    assert step.tool == "pnpm" and not step.tool_missing
    done = start.run(root, step)
    assert sorted(Path(name).name for name in done.files) == [
        "biome.json", "greeting.test.ts", "greeting.ts", "index.ts", "package.json", "tsconfig.json"]  # fmt: skip
    add, refresh = tools.ran()
    assert add.startswith("pnpm add --save-dev --lockfile-only typescript vitest @biomejs/biome @types/node in ")
    assert refresh == f"pnpm install --lockfile-only in {root.resolve()}"
    (own,) = _plan(root, "services/old=typescript")
    assert own.join is None and own.tool == "typescript"  # left out by name: a project of its own, with npm
    with pytest.raises(start.StartError) as error:
        _plan(root, "apps/web=typescript")
    assert "pnpm-workspace.yaml doesn't name apps/web: add this line under its packages" in str(error.value)
    assert str(error.value).endswith('  - "apps/web"')
    monkeypatch.setattr(start, "starter_tool", lambda stack: None if stack == "pnpm" else f"/bin/{stack}")
    done = _run(root, "--start", "services/api=typescript", "--yes")
    assert done.exit_code == 1 and "pnpm isn't installed" in done.output and "pnpm.io" in done.output, done.output


@pytest.mark.parametrize(("files", "says"), [
    ({"package.json": _package(workspaces=["apps/*"]), "yarn.lock": ""}, "uses yarn, and SWERepo supports npm"),
    ({"package.json": _package(workspaces="apps/*")}, "can't read which packages package.json names"),
    ({"pnpm-workspace.yaml": "packages: &all\n  - *x\n", "pnpm-lock.yaml": ""}, "pnpm-workspace.yaml names"),
])  # fmt: skip
def test_a_workspace_it_cant_join_refuses_the_start_with_nothing_written(tmp_path, tools, files, says):
    root = make(git_init(tmp_path / "repo"), files)
    done = _run(root, "--start", "apps/web=typescript", "--yes")
    assert done.exit_code == 2 and says in " ".join(done.output.split()), done.output
    assert sorted(p.name for p in root.iterdir() if p.name != ".git") == sorted(files) and tools.ran() == []


def test_a_manifest_that_isnt_utf_8_is_never_written_back_changed(tmp_path, tools):
    root = git_init(tmp_path / "repo")
    before = b'{"author": "Ren\xe9", "workspaces": ["libs/*"]}\n'
    (root / "package.json").write_bytes(before)
    (step,) = _plan(root, "apps/web=typescript")
    with pytest.raises(start.StartError, match="can't add apps/web"):
        start.run(root, step)
    assert (root / "package.json").read_bytes() == before and not (root / "apps").exists()


def test_a_workspace_the_starts_would_leave_empty_isnt_listed_beside_them(tmp_path, tools):
    root = make(git_init(tmp_path / "repo"), {"web/package.json": _package(workspaces=["apps/*"]),
                "web/apps/a/package.json": "{}\n", "web/apps/a/index.ts": "export {};\n"})  # fmt: skip
    commit(root)
    args = ["--start", "web/apps/b=typescript", "--dry-run"]
    done = _run(root, "--projects", "web,web/apps/a", *args)
    assert done.exit_code == 2 and "web is a npm workspace whose members would all be listed" in done.output
    assert _run(root, "--projects", "web", *args).exit_code == 0


# --- the menu, add service and the texts ----------------------------------------------------------------------------


def test_the_menu_offers_typescript(tmp_path, staged, monkeypatch):
    root = git_init(tmp_path / "shop")
    monkeypatch.setattr("swerepo.cli._interactive", lambda: True)
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--dry-run"])
    assert "--start python, go, rust or typescript" in " ".join(done.output.split())
    answers = "1\ntypescript\ny\ny\n" + "\n" * 9
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci"], input=answers)
    assert "Language [python/go/rust/typescript] [python]" in done.output, done.output
    assert (root / "tsconfig.json").is_file(), done.output


def test_the_language_question_looks_for_pnpm_inside_its_workspace(tmp_path, monkeypatch, capsys):
    from swerepo import cli

    root = make(git_init(tmp_path / "repo"), {"pnpm-workspace.yaml": "packages:\n  - services/*\n"})
    monkeypatch.setattr(start, "starter_tool", lambda stack: None if stack == "typescript" else f"/bin/{stack}")
    asked: list[str] = []
    answers = iter(["typescript", "go"])
    monkeypatch.setattr(cli.typer, "prompt", lambda text, **_: (asked.append(text), next(answers))[1])
    assert cli._ask_language(root, "services/web") == "typescript"
    assert asked == ["Language [python/go/rust/typescript]"]
    answers = iter(["typescript", "go"])
    assert cli._ask_language(root, ".") == "go"  # npm is what a project of its own needs
    assert asked[1] == "Language [python/go/rust/typescript (not installed)]"
    assert "npm isn't installed: https://nodejs.org" in capsys.readouterr().out


def test_add_service_starts_a_typescript_one(tmp_path, staged):
    root = make(git_init(tmp_path / "shop"), {"pyproject.toml": UV.format(name="shop"), "src/shop/__init__.py": ""})
    commit(root)
    assert _run(root, "--yes").exit_code == 0
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "add-web")
    done = CliRunner().invoke(app, ["add", "service", "web", "--lang", "typescript", "--path", str(root), "--yes"])
    assert done.exit_code == 0 and "Started services/web (TypeScript)" in done.output, done.output
    text = (root / WORKFLOW).read_text()
    assert "  test-services-web:\n" in text and "node_modules/" in (root / ".gitignore").read_text()
    wrong = CliRunner().invoke(app, ["add", "service", "x", "--lang", "java", "--path", str(root), "--yes"])
    assert wrong.exit_code == 2 and "typescript" in wrong.output


# --- node_modules before a .gitignore names it --------------------------------------------------------------------


def test_installed_packages_are_never_the_repositorys_own(tmp_path):
    """`npm ci` runs before SWERepo's plan is made: every package it installed was taken for a project to list."""
    address = "someone" + "@" + "corp.io"
    root = make(git_init(tmp_path / "repo"), {**start.node_files(_plan(git_init(tmp_path / "x"), "typescript")[0]),
                "node_modules/a/package.json": "{}\n", "node_modules/a/README.md": f"{address}\n",
                "libs/node_modules_old/package.json": "{}\n"})  # fmt: skip
    assert not any("node_modules/" in name for name in detect.list_files(root))
    assert [p.path for p in detect.detect(root).projects] == [".", "libs/node_modules_old"]
    plan = make_plan(root, hosts=[], only=["ci", "security"])
    notes = [a.note for a in plan.actions if a.note]
    assert "privacy scan: nothing found" in notes and not any("node_modules/" in note for note in notes)
    git(root, "add", "-f", "node_modules")
    assert [hit.path for hit in privacy.scan(root, skip_untracked=frozenset({"node_modules"}))] == [
        "node_modules/a/README.md"]  # committed, it is scanned like any file  # fmt: skip


@pytest.mark.parametrize(("files", "version"), [
    ({"pyproject.toml": UV.format(name="app")}, 2),
    ({"go.mod": "module x\n\ngo 1.24\n"}, 3),
    ({"package.json": _package(scripts={"test": "node --test"})}, 4),
    ({"pyproject.toml": UV.format(name="app"), "web/package.json": "{}\n", "web/tsconfig.json": "{}\n"}, 4),
])  # fmt: skip
def test_only_a_node_project_changes_the_gitignore_block(tmp_path, files, version):
    root = make(git_init(tmp_path / "repo"), files)
    plan = make_plan(root, hosts=[], only=["security"])
    (block,) = [a for a in plan.actions if a.path == ".gitignore"]
    assert block.record is not None and block.record.template == f"security/gitignore@{version}"


def test_check_offers_the_block_once_a_node_project_comes(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"pyproject.toml": UV.format(name="app")})
    assert _run(root, "--yes").exit_code == 0
    said = "security/gitignore@2 → @4"
    assert not any(said in f.message for f in run_check(root, only=["security"]).findings)
    make(root, {"web/package.json": "{}\n", "web/tsconfig.json": "{}\n"})
    commit(root, "a web app")
    assert any(f.status == OUTDATED and said in f.message for f in run_check(root, only=["security"]).findings)
