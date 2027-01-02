"""Phase 14's init and check (ADR-20261226-1e88, changes A and B): TypeScript and JavaScript projects read from disk, at
the root or listed with `--projects`, their records, and the files their own tools would trip on."""

import json
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import ci, rebuild
from swerepo.check import MISSING, OK, run_check
from swerepo.init import NOTE, UsageError, apply, make_plan
from swerepo.render import TemplateStore

WORKFLOW = ".github/workflows/swerepo-ci.yml"
IGNORE = ".prettierignore"
GO_MOD = "module example.com/api\n\ngo 1.24\n"


def _package(**fields) -> str:
    return json.dumps(fields) + "\n"


APP = {
    "package.json": _package(engines={"node": ">=22 <25"}, devDependencies={"vitest": "5.1.2", "typescript": "5.9.3"}),
    "package-lock.json": "{}\n",
    "tsconfig.json": "{}\n",
    "src/app.ts": "export const one = 1;\n",
    "src/app.test.ts": "",
}


def _in(folder: str, files: dict[str, str] = APP) -> dict[str, str]:
    return {f"{folder}/{name}": text for name, text in files.items()}


def _state(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text(encoding="utf-8"))


def _notes(plan) -> list[str]:
    return [a.note for a in plan.actions if a.verb == NOTE]


def _init(root: Path, **options):
    plan = make_plan(root, hosts=[], **{"only": ["ci"], **options})
    apply(plan, root)
    return plan


def _findings(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["ci"]).findings}


# --- the root ----------------------------------------------------------------------------------------------------


def test_a_new_typescript_root_gets_strict_jobs_on_workflow_8(tmp_path):
    root = make(git_init(tmp_path), APP)
    plan = _init(root)
    assert any("TypeScript at the root; lint: strict" in (a.note or "") for a in plan.actions)
    text, state = (root / WORKFLOW).read_text(encoding="utf-8"), _state(root)
    record = state["files"][WORKFLOW]
    assert record["template"] == "ci/workflow@8" and state["values"]["lint"] == "strict"
    assert 'node: ["22", "24"]' in text and "uv sync" not in text and "continue-on-error" not in text
    rebuilt = ci.render_workflow(TemplateStore(), rebuild.workflow_from(record["inputs"]), 8)[1]
    assert rebuilt == text  # the record alone rebuilds it (inv_7bc9c95a)
    again = make_plan(root, only=["ci"], hosts=[])
    assert not again.changes
    findings = _findings(root)
    assert findings["ci.workflow"].status == OK and "ci.tests" not in findings
    assert not any(f.blocking and f.status == MISSING for f in findings.values())


def test_an_existing_codebase_starts_gradual_and_says_how_to_leave_it(tmp_path):
    root = make(git_init(tmp_path), APP)
    commit(root)
    plan = _init(root)
    note = next(note for note in _notes(plan) if note.startswith("lint: "))
    assert "has no linter, so biome checks only the files each change touches" in note
    assert "tsc only warns" in note and 'set lint = "strict" under [values]' in note
    assert _state(root)["values"]["lint"] == "gradual"
    assert "tsc (advisory)" in (root / WORKFLOW).read_text(encoding="utf-8")


def test_an_existing_codebase_with_its_own_checks_is_strict(tmp_path):
    scripts = {"test": "vitest run", "lint": "eslint .", "typecheck": "tsc --noEmit"}
    root = make(git_init(tmp_path), {**APP, "package.json": _package(scripts=scripts)})
    commit(root)
    _init(root)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    assert _state(root)["values"]["lint"] == "strict"
    assert "- run: npm run lint" in text and "- run: npm run typecheck" in text and "biome" not in text


def test_a_root_package_json_with_only_tools_leaves_a_python_repository_as_it_was(tmp_path):
    python = {"pyproject.toml": '[project]\nname = "x"\nrequires-python = ">=3.12"\n', "tests/test_x.py": ""}
    tools = {"package.json": _package(devDependencies={"prettier": "3.8.1"}), ".prettierrc": "{}\n"}
    root = make(git_init(tmp_path), {**python, **tools})
    plan = _init(root)
    assert any("the root's package.json only holds the repository's tools" in note for note in _notes(plan))
    assert _state(root)["files"][WORKFLOW]["template"] == "ci/workflow@5"
    assert "setup-node" not in (root / WORKFLOW).read_text(encoding="utf-8") and not (root / IGNORE).exists()


@pytest.mark.parametrize(("manifest", "text", "kept"), [
    ("go.mod", GO_MOD, "its Go module keeps"),
    ("Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n', "its Rust project keeps"),
])  # fmt: skip
def test_go_and_rust_keep_the_root_and_the_package_json_is_named(tmp_path, manifest, text, kept):
    root = make(git_init(tmp_path), {**APP, manifest: text})
    plan = _init(root)
    assert any(f"the root's package.json gets no jobs: {kept}" in note for note in _notes(plan))
    assert _state(root)["files"][WORKFLOW]["template"] == "ci/workflow@6"


def test_a_yarn_root_gets_no_workflow_and_says_why(tmp_path):
    root = make(git_init(tmp_path), {"package.json": APP["package.json"], "yarn.lock": ""})
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any("the root's package.json uses yarn" in note and "not_covered" in note for note in _notes(plan))
    assert not any(a.path == WORKFLOW for a in plan.actions)


def test_what_the_plan_says_about_a_project_without_a_lock_or_a_test(tmp_path):
    root = make(git_init(tmp_path), {"package.json": _package(scripts={"build": "tsc"})})
    plan = make_plan(root, only=["ci"], hosts=[])
    assert any("no lock file: commit package-lock.json" in note for note in _notes(plan))
    assert any("no test command: its test job fails until" in note for note in _notes(plan))
    assert any("write a first test" in step for step in plan.before_merge)


# --- listed projects ---------------------------------------------------------------------------------------------


def test_a_polyglot_repository_gets_each_projects_jobs(tmp_path):
    api = {"services/api/go.mod": GO_MOD, "services/api/x_test.go": "package x\n"}
    python = '[project]\nname = "forecast"\nrequires-python = ">=3.13"\n'
    root = make(git_init(tmp_path), {
        **_in("apps/web"), **api, "services/forecast/pyproject.toml": python, "services/forecast/tests/test_x.py": "",
    })  # fmt: skip
    projects = ["apps/web", "services/api", "services/forecast"]
    _init(root, only=["ci", "agents"], projects=projects)
    text = (root / WORKFLOW).read_text(encoding="utf-8")
    for job in ("apps-web", "services-api", "services-forecast"):
        assert f"\n  lint-{job}:\n" in text and f"\n  test-{job}:\n" in text
    entry = _state(root)["projects"]["inputs"]["apps/web"]
    assert entry == {
        "stack": "node", "lint": "strict", "manager": "npm", "node": ["22", "24"], "lock": "package-lock.json",
        "checks": ["tool:vitest", "pinned:biome-lint", "tool:tsc"],
    }  # fmt: skip
    assert "(cd apps/web && npx --no-install vitest run)" in (root / "AGENTS.md").read_text(encoding="utf-8")
    findings = _findings(root)
    assert all(findings[f"ci.projects:{folder}"].status == OK for folder in projects)
    assert "ci.python-matrix:apps/web" not in findings
    assert not make_plan(root, only=["ci", "agents"], hosts=[]).changes


def test_a_listed_project_is_read_again_only_on_update(tmp_path):
    root = make(git_init(tmp_path), _in("web"))
    _init(root, projects=["web"])
    make(root, {"web/.nvmrc": "24\n"})
    _init(root)
    assert _state(root)["projects"]["inputs"]["web"]["node"] == ["22", "24"]
    _init(root, update=True)
    assert _state(root)["projects"]["inputs"]["web"]["node"] == "web/.nvmrc"
    assert "node-version-file: web/.nvmrc" in (root / WORKFLOW).read_text(encoding="utf-8")


def test_a_project_ci_cant_run_is_refused_when_listed_and_named_when_not(tmp_path):
    root = make(git_init(tmp_path), {**_in("web"), "old/package.json": "{}\n", "old/yarn.lock": ""})
    with pytest.raises(UsageError, match="--projects: old/ uses yarn"):
        make_plan(root, only=["ci"], hosts=[], projects=["old"])
    notes = _notes(make_plan(root, only=["ci"], hosts=[], projects=["web"]))
    assert any(note.startswith("old/ uses yarn") for note in notes)
    unlisted = _notes(make_plan(root, only=["ci"], hosts=[]))
    assert any("--projects web gives them jobs" in note for note in unlisted)


def test_check_says_a_project_has_no_tests(tmp_path):
    quiet = _in("quiet", {"package.json": _package(scripts={"test": "node --test"}), "src/a.js": ""})
    bare = _in("bare", {"package.json": _package(scripts={"test": "vitest run"}), "src/a.js": ""})
    root = make(git_init(tmp_path), {**quiet, **bare})
    _init(root, projects=["quiet", "bare"])
    findings = _findings(root)
    assert "passes with none, so CI tests nothing" in findings["ci.tests.quiet"].message
    assert "its test job fails until there is one" in findings["ci.tests.bare"].message
    assert not findings["ci.tests.quiet"].blocking


# --- formatters and SWERepo's own files (B.4) --------------------------------------------------------------------

PRETTIER = {
    **APP,
    "package.json": _package(devDependencies={"prettier": "3.8.1", "vitest": "5"}),
    ".prettierrc": "{}\n",
}


def test_prettier_passes_over_the_files_swerepo_writes(tmp_path):
    root = make(git_init(tmp_path), {**PRETTIER, IGNORE: "dist/\n", "CLAUDE.md": "mine\n"})
    commit(root)
    _init(root)
    before = (root / IGNORE).read_text(encoding="utf-8")
    assert before.startswith("dist/\n") and "/.github/workflows/swerepo-ci.yml\n" in before
    assert "AGENTS.md" not in before and "CLAUDE.md" not in before and "\n/docs/\n" not in before
    _init(root, only=["agents", "docs"])  # another component, later: its files are named too
    after = (root / IGNORE).read_text(encoding="utf-8")
    assert {"/AGENTS.md", "/docs/adr/", "/docs/progress/", "/.seamspec/", "/tests/seamspec/"} <= set(after.splitlines())
    assert "README.md" not in after  # a starter file is the person's from the first day
    assert not make_plan(root, only=["ci", "agents", "docs"], hosts=[]).changes


def test_a_listed_projects_prettier_reads_its_own_folders_file(tmp_path):
    root = make(git_init(tmp_path), {**_in("web", PRETTIER), **_in("admin", PRETTIER)})
    _init(root, only=["ci", "docs"], projects=["web", "admin"], service_docs=True)
    text = (root / "web" / IGNORE).read_text(encoding="utf-8")
    assert "/docs/adr/\n" in text and "/docs/progress/\n" in text and "seamspec/" not in text
    assert not (root / IGNORE).exists()  # nothing runs Prettier at the root
    alone = make(git_init(tmp_path / "alone"), _in("web", PRETTIER))
    _init(alone, projects=["web"])
    assert not (alone / "web" / IGNORE).exists()  # SWERepo writes nothing in that folder


def test_an_edited_prettierignore_block_is_kept(tmp_path):
    root = make(git_init(tmp_path), PRETTIER)
    _init(root)
    path = root / IGNORE
    path.write_text(path.read_text(encoding="utf-8").replace("/.seamspec/\n", ""), encoding="utf-8")
    edited = path.read_bytes()
    _init(root, only=["ci", "agents"])
    assert path.read_bytes() == edited


def test_biome_gets_the_lines_to_add_before_merging(tmp_path):
    package = _package(devDependencies={"@biomejs/biome": "2.6.12", "vitest": "5"})
    root = make(git_init(tmp_path), {**APP, "package.json": package, "biome.json": "{}\n"})
    plan = make_plan(root, only=["ci"], hosts=[])
    entries = '"!!.github/swerepo", "!!.seamspec", "!!tests/seamspec", "!**/*.{md,yml,yaml}"'
    assert any(f"add {entries} to files.includes in biome.json" in step for step in plan.before_merge)
    make(root, {"biome.json": f'{{"files": {{"includes": ["**", {entries}]}}}}'})
    assert not any("biome.json" in step for step in make_plan(root, only=["ci"], hosts=[]).before_merge)
