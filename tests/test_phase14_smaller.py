"""Phase 14's smaller items (ADR-20261226-1e88, change I): what the privacy scan and its rule allow and report for npm,
what biome has to leave out, what `check` says when a Node project moves on, and the documents that name JavaScript."""

import json
import re
from importlib.resources import files as resources
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import node, privacy, standard
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OK, OUTDATED, run_check
from swerepo.init import apply, make_plan
from swerepo.render import TemplateStore

AT = "@"  # assembled at run time, so this file holds no address
WORKFLOW = ".github/workflows/swerepo-ci.yml"
SEAMSPEC = {".seamspec/config.toml": 'mode = "enforced"\n'}


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


def _app(tools=("vitest",), scripts=None, lock="package-lock.json", **more: str) -> dict[str, str]:
    package = _package(engines={"node": ">=22 <25"}, scripts=scripts or {}, devDependencies=dict.fromkeys(tools, "2"))
    files = {"package.json": package, "src/app.ts": "export const one = 1;\n", "src/app.test.ts": ""}
    return {**files, **({lock: "{}\n"} if lock else {}), **more}


def _init(root: Path, **options):
    plan = make_plan(root, hosts=[], **{"only": ["ci"], **options})
    apply(plan, root)
    commit(root)
    return plan


def _findings(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["ci"]).findings}


# --- privacy -----------------------------------------------------------------------------------------------------


def _people() -> dict:
    return {
        "author": f"Ada <ada{AT}Mail.Test.com> (https://test.com)",
        "contributors": [{"name": "Bo", "email": f"bo{AT}mail.test.com"}, "Cy", None],
        "maintainers": [f"di{AT}mail.test.com"],
        "description": f"write to ed{AT}mail.test.com",
    }


def test_the_people_a_package_names_are_allowed_and_nobody_else(tmp_path):
    root = make(git_init(tmp_path), {"packages/a/package.json": json.dumps(_people(), indent=1)})
    assert privacy.package_declared(root) == {f"{name}{AT}mail.test.com" for name in ("ada", "bo", "di")}
    assert [(hit.kind, hit.path) for hit in privacy.scan(root)] == [("email address", "packages/a/package.json")]
    make(root, {"README.md": f"ada{AT}mail.test.com\n", "broken/package.json": "{", "list/package.json": "[]"})
    assert {hit.path for hit in privacy.scan(root)} == {"packages/a/package.json"}


HOST, SECRET = "//registry.test.com/:", "abc" + "123"


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"{HOST}_authToken={SECRET}", "npm token"),
        (f'  "{HOST}_authToken" = "{SECRET}"', "npm token"),
        (f"_auth={SECRET}", "npm password"),
        (f"{HOST}_password={SECRET}", "npm password"),
        (f"{HOST}_authToken=${{NPM_TOKEN:-{SECRET}}}", "npm token"),
        (f"{HOST}_authToken={SECRET}${{NPM_TOKEN}}", "npm token"),
        (f"{HOST}_authToken=${{NPM_TOKEN}}", None),
        (f'{HOST}_authToken="${{NPM_TOKEN?}}"', None),
        (f"{HOST}_authToken=${{NPM_TOKEN:-}} ; set in CI", None),
        ("_authToken=", None),
        (f"; _authToken={SECRET}", None),
        ("always-auth=true", None),
        (f"_authToken={SECRET} # swerepo: allow-privacy", None),
    ],
)
def test_an_npmrc_holds_no_login(line, kind):
    for path in (".npmrc", "apps/web/.npmrc"):
        assert privacy.line_kinds(path, line, set()) == ([kind] if kind else [])
    assert privacy.line_kinds("docs/npm.md", line, set()) == []


def test_the_rule_reads_npm_as_the_scan_does(tmp_path):
    """The rule carries its own copies: the same settings, and the same people."""
    code = (resources("swerepo") / "templates/seamspec/hygiene-privacy/3.py").read_text(encoding="utf-8")
    make(tmp_path, {".seamspec/config.toml": "", ".seamspec/tests/rule.py": code})
    rule = {"__file__": str(tmp_path / ".seamspec/tests/rule.py"), "__name__": "rule"}
    exec(compile(code, "rule", "exec"), rule)
    for name in ("NPM_LOGIN", "NPM_VARIABLE", "LOCK_NOTE", "EMAIL", "HOME"):
        assert rule[name].pattern == getattr(privacy, name).pattern, name
    assert rule["NODE_LOCKS"] == privacy.NODE_LOCKS
    assert rule["_package_people"](_people()) == privacy.package_people(_people())


def test_a_deprecation_message_in_a_lock_file_is_nobodys_here(tmp_path):
    """npm and pnpm copy it from the package, its author's address included: jest brings glob's."""
    message = f"Old versions are not supported. Write to ada{AT}mail.test.com"
    root = make(git_init(tmp_path), {
        "package-lock.json": f'{{\n  "deprecated": "{message}",\n  "resolved": "https://x:y{AT}npm.test.com/a.tgz"\n}}\n',
        "web/pnpm-lock.yaml": f"packages:\n  glob@10.5.0:\n    deprecated: {message}\n",
    })  # fmt: skip
    assert [(hit.path, hit.line) for hit in privacy.scan(root)] == [("package-lock.json", 3)]
    assert privacy.line_kinds("notes.md", f"deprecated: {message}", set()) == ["email address"]
    assert privacy.line_kinds("pnpm-lock.yaml", "deprecated: " + "AKIA" + "ABCDEFGHIJKLMNOP", set()) != []
    assert ssc.outgrown(root, "privacy", [], [], 2) == "doesn't allow the addresses npm copies into its lock file"
    assert ssc.outgrown(root, "privacy", [], [], 3) is None
    make(root, {"web/pnpm-lock.yaml": "", "package-lock.json": '{\n  "deprecated": "use another"\n}\n'})
    assert ssc.outgrown(root, "privacy", [], [], 2) is None


def test_a_locked_privacy_2_is_outgrown_only_by_a_package_that_names_people(tmp_path):
    root = make(git_init(tmp_path), {"package.json": _package(name="app", author="Ada")})
    assert ssc.outgrown(root, "privacy", [], [], 2) is None
    make(root, {"package.json": json.dumps(_people())})
    assert ssc.outgrown(root, "privacy", [], [], 2) == "doesn't allow the people a package.json names"
    assert ssc.outgrown(root, "privacy", [], [], 3) is None


def test_typescript_and_javascript_test_files_are_tests():
    for name in ("a.test.ts", "a.spec.tsx", "a.test.js", "a.spec.mjs", "a.test.cts"):
        assert privacy.test_path(f"src/{name}"), name
    assert privacy.test_path("src/__tests__/data.json")
    assert not any(privacy.test_path(f"src/{name}") for name in ("test.ts", "latest.ts", "a.test.md", "a.tests.ts"))


# --- biome -------------------------------------------------------------------------------------------------------

ALL = ["!!.github/swerepo", "!!.seamspec", "!!tests/seamspec", "!**/*.{md,yml,yaml}"]
WRITTEN = [".github/swerepo/", ".seamspec/", "tests/seamspec/", "docs/adr/", "AGENTS.md", ".github/workflows/a.yml"]


@pytest.mark.parametrize(
    ("includes", "left"),
    [
        (None, ALL),
        (["**"], ALL),
        (["src/**", "tests/**"], ["!!tests/seamspec"]),
        (["**/*.{ts,tsx}"], []),
        (["**/*.{ts,json}"], ALL[:3]),
        (["**", "!**/*.md", "!**/*.{yaml,yml}", *ALL[:3]], []),
        (["**", "!**/*.md", *ALL[:3]], ALL[3:]),  # its workflows are still read
        (["!**/*.md", "**", *ALL[:3]], ALL[3:]),  # the last pattern that matches decides
        (["!!**/*.md", "!!**/*.yml", "**", *ALL[:3]], []),  # but for one that always leaves out
        (["**", "!docs", "!.github", "!AGENTS.md", *ALL[1:3]], []),
    ],
)
def test_what_biome_still_has_to_leave_out(tmp_path, includes, left):
    settings = {"files": {"includes": includes}} if includes is not None else {}
    make(tmp_path, {"package.json": _package(), "biome.jsonc": "// ours\n" + json.dumps(settings)})
    assert node.biome_left(tmp_path, ".", ["tool:biome-format"], WRITTEN) == ("biome.jsonc", left)
    assert node.biome_left(tmp_path, ".", ["tool:biome"], WRITTEN)[1] == []  # its linter alone passes over them


def test_biome_1_names_what_it_ignores_and_reads_no_markdown(tmp_path):
    settings = {"files": {"ignore": [".seamspec", ".github/swerepo/**"]}}
    make(tmp_path, {"package.json": _package(), "biome.json": json.dumps(settings)})
    assert node.biome_left(tmp_path, ".", ["tool:biome-format"], WRITTEN)[1] == ["tests/seamspec"]  # in its own words


@pytest.mark.parametrize("name", ["README.md", "docs/adr/"])
def test_settings_above_a_service_name_it_from_their_own_folder(tmp_path, name):
    make(tmp_path, {"services/a/package.json": _package(), "biome.json": "{}"})
    checks = ["tool:biome-format"]
    assert node.biome_left(tmp_path, "services/a", checks, [name]) == ("biome.json", ALL[3:])
    for includes in (["**", "!services/a/**"], ["services/b/**"]):
        make(tmp_path, {"biome.json": json.dumps({"files": {"includes": includes}})})
        assert node.biome_left(tmp_path, "services/a", checks, [name]) == ("biome.json", []), includes


def test_a_services_docs_are_left_out_in_the_settings_it_uses(tmp_path):
    def app(folder: str) -> dict[str, str]:
        return {f"{folder}/{name}": text for name, text in _app(["vitest", "@biomejs/biome"]).items()}

    files = {**app("services/own"), **app("services/shared"), **app("services/too")}
    files |= {"services/own/biome.json": "{}", "biome.json": "{}"}
    root = make(git_init(tmp_path), files)
    services = ["services/own", "services/shared", "services/too"]
    plan = make_plan(root, only=["ci"], hosts=[], projects=services)
    assert not any("out of biome" in step for step in plan.before_merge)  # nothing of SWERepo's is in them yet
    plan = make_plan(root, only=["docs", "ci"], hosts=[], projects=services, service_docs=True)
    said = [step.partition(": ")[2].partition(" (")[0] for step in plan.before_merge if "out of biome" in step]
    entry = 'add "!**/*.{md,yml,yaml}" to files.includes in'
    assert said == [f"{entry} services/own/biome.json", f"{entry} biome.json"]
    apply(plan, root)
    commit(root)
    again = make_plan(root, only=["docs", "ci"], hosts=[])
    assert not any("out of biome" in step for step in again.before_merge)  # said when it is written, not on each run


@pytest.mark.parametrize("script", ["biome check .", "prettier --check .", "eslint ."])
def test_a_workspaces_own_script_is_run_by_hand_once_its_packages_are_listed(tmp_path, script):
    """CI runs the listed packages' checks instead, and stayed green while `npm run lint` at the root went red on
    SWERepo's files (found by the trial on GitHub)."""
    root = make(git_init(tmp_path), {
        "package.json": _package(name="shop", workspaces=["apps/*"], scripts={"lint": script},
                                 devDependencies={"@biomejs/biome": "2.6.12", "prettier": "3"}),
        "package-lock.json": "{}", "biome.json": "{}", "apps/web/package.json": _package(name="web"),
    })  # fmt: skip
    plan = make_plan(root, only=["docs", "ci"], hosts=[], projects=["apps/web"])
    assert any("out of biome" in step for step in plan.before_merge) == script.startswith("biome")
    said = [a.note for a in plan.actions if "out of biome" in (a.note or "")]
    assert all(note.endswith("or the format check in the root's own script fails on them") for note in said)
    block = [a for a in plan.actions if a.path == ".prettierignore"]
    steps = [step for step in plan.before_merge if "as the root's own script checks them too" in step]
    assert bool(block) == bool(steps) == script.startswith("prettier")


@pytest.mark.parametrize(("settings", "own", "said"), [
    ({"files": {"includes": ["**", "!services"]}}, None, "biome.json leaves it out, so its lint job checks nothing"),
    ({"files": {"includes": ["apps/**"]}}, None, "biome.json leaves it out, so its lint job checks nothing+"),
    ({"files": {"includes": ["**", "!services/*/src"]}}, None,
     "biome.json leaves it out, so its lint job checks nothing+"),
    ({"files": {"includes": ["**", "!services", "services/mail/**"]}}, None,
     "biome.json leaves it out, so its lint job checks nothing"),
    ({"files": {"ignore": ["dist"]}}, None, "biome.json is biome 1's, and CI's biome 2.6.12 refuses it"),
    ({"files": {"includes": ["**", "!services"]}}, "{}", None),
    (None, '{"files": {"includes": ["lib/**"]}}', None),  # its own settings are its own choice
    ({"files": {"includes": ["**", "!**/dist"]}}, None, None),
    ({"linter": {"enabled": True}}, None, None),
    (None, None, None),
])  # fmt: skip
def test_a_service_the_settings_above_leave_out_isnt_linted_in_silence(tmp_path, settings, own, said):
    """The trial on GitHub: the service's job took the root's `biome.json`, checked 0 files and passed."""
    files = {f"services/mail/{name}": text for name, text in _app().items()} | {"services/mail/src/a.ts": "1\n"}
    files |= {"biome.json": json.dumps(settings)} if settings is not None else {}
    files |= {"services/mail/biome.json": own} if own else {}
    root = make(git_init(tmp_path), files)
    commit(root)
    plan = _init(root, projects=["services/mail"])
    fix = f"{(said or '').rstrip('+')}: add services/mail/biome.json with {{}} in it"
    if said and said.endswith("+"):  # or biome above stops at it: it says it's the root's (review P14-T03)
        fix += ', and "!services/mail" at the end of files.includes in biome.json'
    assert [step for step in plan.before_merge if "lint services/mail" in step] == (
        [f"lint services/mail/: {fix}"] if said else [])  # fmt: skip
    finding = _findings(root).get("ci.node-lint:services/mail")
    assert (finding is not None) == bool(said)
    if finding:
        assert finding.message == f"services/mail/: {fix}" and finding.status == MISSING and not finding.blocking
        make(root, {"services/mail/biome.json": "{}"})
        commit(root)
        assert "ci.node-lint:services/mail" not in _findings(root)


@pytest.mark.parametrize(("includes", "reads", "apart"), [
    (["**"], True, False), (["apps/**"], False, False), (["services"], False, False), (["services/"], False, False),
    (["./services/**"], True, False), (["services/**/*.ts"], True, False), (["{apps,services}/**"], True, False),
    (["**", "!services"], False, True), (["**", "!!services/mail/**"], False, True), (["**", "!serv*"], False, True),
    (["**", "!services/**"], False, True), (["**", "!services/mail/**"], False, False), (["**", "!**"], False, True),
    (["**", "!services/"], True, False), (["**", "!./services"], True, False), (["**", "!**/src"], False, False),
    (["**", "!services", "services/mail/**"], False, True), (["**", "!services", "**/*.ts"], False, True),
    (["**", "!services", "**"], True, False), (["**", "!services/mail", "services/**"], True, False),
    (["**", "!services/mail/**", "services/mail/src/a.ts"], False, False), (["**", "!**/*.ts"], False, False),
])  # fmt: skip
def test_biomes_patterns_are_read_as_biome_reads_them(tmp_path, includes, reads, apart):
    """Each as the real biome 2.6.12 did it (review P14-T03): whether it lints services/mail/src/a.ts, and whether a
    run at the root never opens services/mail/biome.json."""
    make(tmp_path, {"biome.json": json.dumps({"files": {"includes": includes}})})
    assert node._biome_reads({"includes": includes}, "services/mail/src/a.ts") is reads
    assert node.biome_apart(tmp_path, "services/mail") is apart


# --- check -------------------------------------------------------------------------------------------------------


def test_check_says_what_moved_on_in_a_node_project_and_update_follows(tmp_path):
    root = make(git_init(tmp_path), _app())
    _init(root)
    assert _findings(root)["ci.node"].message == "tests Node 22, 24 with npm"
    (root / "package-lock.json").unlink()
    package = json.loads((root / "package.json").read_text())
    package |= {"engines": {"node": ">=24 <25"}, "scripts": {"test": "vitest run", "lint": "eslint ."}}
    make(root, {"package.json": json.dumps(package), "pnpm-lock.yaml": "lockfileVersion: '9.0'\n"})
    commit(root)
    found = _findings(root)["ci.node"]
    assert found.status == OUTDATED and found.message.endswith("changed: swerepo update")
    for part in ("package manager (now pnpm)", "lock file (now pnpm-lock.yaml)", "Node versions (now 24)"):
        assert part in found.message
    assert "what its jobs run (now pnpm test, pnpm run lint" in found.message
    _init(root, update=True)
    found = _findings(root)["ci.node"]
    assert (found.status, found.message) == (OK, "tests Node 24 with pnpm")


def test_check_warns_without_a_lock_file_and_with_another_managers(tmp_path):
    folder = {f"services/web/{name}": text for name, text in _app(lock="").items()}
    root = make(git_init(tmp_path), folder)
    _init(root, projects=["services/web"])
    lock = _findings(root)["ci.node-lock:services/web"]
    assert lock.status == MISSING and not lock.blocking
    assert lock.message == "services/web/: no lock file: commit package-lock.json, so CI installs the versions you do"
    make(root, {"services/web/package-lock.json": "{}"})
    commit(root)
    findings = _findings(root)
    assert "ci.node-lock:services/web" not in findings
    assert "lock file (now package-lock.json)" in findings["ci.node:services/web"].message
    (root / "services/web/package-lock.json").unlink()
    make(root, {"services/web/yarn.lock": ""})
    commit(root)
    findings = _findings(root)
    problem = node.manager(root, "services/web", ["services/web/package.json", "services/web/yarn.lock"])[1]
    assert problem and findings["ci.node:services/web"].message == problem
    assert not findings["ci.node:services/web"].blocking


@pytest.mark.parametrize(("base", "at"), [("", "the root"), ("web/", "web/")])
def test_a_workspaces_lock_file_belongs_at_its_root(tmp_path, base, at):
    member = {f"{base}apps/a/{name}": text for name, text in _app(lock="").items()}
    root = make(git_init(tmp_path), {f"{base}package.json": _package(workspaces=["apps/*"]), **member})
    _init(root, projects=[f"{base}apps/a"])
    message = _findings(root)[f"ci.node-lock:{base}apps/a"].message
    assert message.startswith(f"{base}apps/a/: no lock file: commit package-lock.json at {at}, so CI installs")


ESLINT = ("eslint", 'add { ignores: ["tests/seamspec/**"] } to eslint.config.js')


@pytest.mark.parametrize(
    ("tool", "settings", "said"),
    [
        ("@biomejs/biome", {"biome.json": "{}"}, ("biome", 'add "!!.seamspec", "!!tests/seamspec" to files.includes')),
        ("@biomejs/biome", {"biome.json": '{"files": {"includes": ["src/**"]}}'}, None),
        ("prettier", {".prettierrc": "{}"}, ("prettier", "add .seamspec/ and tests/seamspec/ to .prettierignore")),
        ("prettier", {".prettierrc": "{}", ".prettierignore": ".seamspec/\ntests/seamspec\n"}, None),
        ("eslint", {"eslint.config.js": "export default [];\n"}, ESLINT),
        ("eslint", {"eslint.config.js": 'export default [{ ignores: ["tests/seamspec/**"] }];\n'}, None),
        ("eslint", {".eslintrc.json": "{}"}, ("eslint", 'add "ignorePatterns": ["tests/seamspec/"] to .eslintrc.json')),
        ("vitest", {}, None),
    ],
)
def test_check_says_when_a_tool_would_rewrite_locked_rules(tmp_path, tool, settings, said):
    root = make(git_init(tmp_path), _app(["vitest", tool], **settings))
    _init(root)
    rules = {**SEAMSPEC, ".seamspec/invariants/inv_1.json": "{}", "tests/seamspec/inv_1.test.ts": ""}
    make(root, rules)
    if tool == "prettier" and said:
        (root / ".prettierignore").unlink()  # the block SWERepo wrote is gone
    commit(root)
    found = {item: f for item, f in _findings(root).items() if item.startswith("ci.seamspec-excluded:")}
    if said is None:
        assert not found
        return
    ((item, finding),) = found.items()
    assert item == f"ci.seamspec-excluded:{said[0]}" and not finding.blocking
    assert said[1] in finding.message and said[1] in finding.fix


def test_eslint_reads_only_the_rules_written_in_typescript(tmp_path):
    root = make(git_init(tmp_path), _app(["vitest", "eslint"], **{"eslint.config.js": "export default [];\n"}))
    _init(root)
    make(root, {**SEAMSPEC, ".seamspec/tests/test_inv_1.py": "", ".seamspec/invariants/inv_1.json": "{}"})
    commit(root)
    assert not any(item.startswith("ci.seamspec-excluded:") for item in _findings(root))


# --- documents ---------------------------------------------------------------------------------------------------


def test_the_telemetry_guide_has_a_row_for_a_node_project_only(tmp_path):
    root = make(git_init(tmp_path), _app())
    _init(root, only=["docs", "ci"], observability=True)
    text = (root / standard.OBSERVABILITY).read_text(encoding="utf-8")
    rows = re.findall(r"^\| ([^|]+) \| (\w+) \| (\w+) \| (\w+) \| \[.*\]\((.*)\) \|$", text, re.MULTILINE)
    javascript = ("stable", "stable", "development", "https://opentelemetry.io/docs/languages/js/")
    assert rows == [("JavaScript, TypeScript", *javascript)]


def test_the_runbook_says_which_runners_pass_with_no_tests():
    text = TemplateStore().latest("agents", "prepare-pr").text
    assert 'pytest says "no tests collected"; vitest and jest fail too;' in text
    assert "`go test` and `cargo test` pass with none, and so does `node --test`" in text


def test_copilot_is_asked_for_needless_complexity():
    text = TemplateStore().latest("github", "copilot-instructions").text
    asked = text.partition("**Do comment on:**")[2]
    assert "- an option, a layer or an interface for a need nobody has yet: say what to remove;" in asked


def test_a_node_root_is_deployable_and_gets_its_chart(tmp_path):
    root = make(git_init(tmp_path), _app())
    _init(root, only=["ci", "deploy"], charts={".": "service"})
    assert (root / "chart/Chart.yaml").is_file() and "charts:" in (root / WORKFLOW).read_text(encoding="utf-8")
