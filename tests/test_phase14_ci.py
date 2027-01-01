"""Phase 14's CI (ADR-20261226-1e88, change B): TypeScript and JavaScript jobs in workflow@8, with the same names and
the same ci-ok. Every other repository keeps the workflow version it has."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make

from swerepo import ci, node, rebuild
from swerepo.render import TemplateError, TemplateStore

STORE = TemplateStore()
UV = "uv sync --locked"
CHECKS = ["tool:vitest", "script:lint", "tool:prettier", "tool:tsc"]


def _node(folder: str = "web", **values) -> ci.Project:
    values = {"manager": "npm", "node": ["22", "24"], "lock": "package-lock.json", "checks": CHECKS, **values}
    return ci.Project(folder, "", [], values.pop("lint", "strict"), stack="node", **values)


def _rootless(*projects: ci.Project) -> ci.Inputs:
    return ci.Inputs("main", "", [], "ruff", projects=list(projects), root=False)


def _render(*projects: ci.Project) -> str:
    return ci.render_workflow(STORE, _rootless(*projects))[1]


def _job(text: str, name: str) -> str:
    rest = text[text.index(f"\n  {name}:\n") + 1 :]
    end = rest.find("\n\n  ")
    return rest[:end] if end > 0 else rest


def _script(job: str, name: str) -> str:
    """A step's shell script, as the runner has it."""
    lines = job[job.index(f"- name: {name}\n") :].split("        run: |", 1)[1].split("\n", 1)[1].splitlines()
    body = []
    for line in lines:
        if line and not line.startswith("          "):
            break
        body.append(line[10:])
    return "\n".join(body) + "\n"


# --- which version -----------------------------------------------------------------------------------------------


def test_only_a_node_project_brings_workflow_8():
    python = ci.Inputs("main", UV, ["3.12"], "ruff")
    go = ci.Project("api", "", [], "strict", stack="go")
    assert ci.render_workflow(STORE, python)[0] == "ci/workflow@5"
    assert ci.render_workflow(STORE, _rootless(go))[0] == "ci/workflow@6"
    assert ci.render_workflow(STORE, _rootless(go, _node()))[0] == "ci/workflow@8"
    with_chart = _rootless(_node())
    with_chart.charts = [ci.ChartCheck("web/chart", "service", True)]
    assert ci.workflow_version(with_chart) == 8


def test_workflow_7_refuses_node_jobs():
    with pytest.raises(TemplateError, match="come with ci/workflow@8"):
        ci.render_workflow(STORE, _rootless(_node()), 7)


def test_the_other_languages_jobs_render_the_same_in_workflow_8():
    projects = [ci.Project("api", "", [], "gradual", stack="go"), ci.Project("cli", "", [], "strict", stack="rust")]
    inputs = ci.Inputs("main", UV, ["3.12", "3.13"], "gradual", projects=projects)
    assert ci.render_workflow(STORE, inputs, 7)[1] == ci.render_workflow(STORE, inputs, 8)[1]


# --- the jobs ----------------------------------------------------------------------------------------------------


def test_the_jobs_install_and_run_the_projects_checks_in_its_folder():
    text = _render(_node())
    lint, test, macos = (_job(text, name) for name in ("lint-web", "test-web", "test-macos-web"))
    runs = re.findall(r"^      - run: (.+)$", lint, re.MULTILINE)
    assert runs == ["npm ci", "npm run lint", "npx --no-install prettier --check .", "npx --no-install tsc --noEmit"]
    assert "working-directory: web" in lint and 'node-version: "24"' in lint and "matrix" not in lint
    assert 'node: ["22", "24"]' in test and "node-version: ${{ matrix.node }}" in test
    assert test.endswith("- run: npx --no-install vitest run")
    assert "runs-on: macos-latest" in macos and 'node-version: "24"' in macos and "github.event_name == 'push'" in macos
    assert "cache-dependency-path: web/package-lock.json" in test
    assert "[lint-web, test-web, test-macos-web]" not in text and '["test-macos-web"]' in text


def test_a_node_version_file_is_named_with_its_whole_path():
    text = _render(_node(node=[], node_file="web/.nvmrc"))
    assert text.count("node-version-file: web/.nvmrc") == 3 and "node-version:" not in text


def test_without_a_lock_file_it_installs_without_a_cache():
    text = _render(_node(lock=""))
    assert "- run: npm install\n" in text and "npm ci" not in text
    assert "package-manager-cache: false" in text and "cache: npm" not in text


def test_pnpm_comes_through_npm_with_no_third_party_action():
    text = _render(_node(manager="pnpm", lock="pnpm-lock.yaml"))
    assert "- run: pnpm install --frozen-lockfile" in text and "- run: pnpm exec vitest run" in text
    assert text.count("run: |  # zizmor: ignore[adhoc-packages]") == 3  # or the workflow's own audit fails (seen)
    assert "pnpm/action-setup" not in text and "corepack" not in text and "cache: npm" not in text


def test_types_and_a_missing_linter_never_fail_an_existing_codebase():
    """`inv_197d9002`'s principle: a check the project didn't have never blocks on day one."""
    checks = ["script:test", node.PINNED_BIOME, "tool:prettier", "tool:tsc"]
    lint = _job(_render(_node(lint="gradual", checks=checks)), "lint-web")
    assert "fetch-depth: 0" in lint and "biome lint on the changed files" in lint and "biome format" not in lint
    advisory = lint[lint.index("- name: tsc (advisory)") :]
    assert "continue-on-error: true" in advisory and advisory.count("- ") == 2  # the check and its warning, last
    strict = _job(_render(_node(checks=checks)), "lint-web")
    assert "continue-on-error" not in strict and strict.endswith("- run: npx --no-install tsc --noEmit")
    kept = _job(_render(_node(lint="gradual", checks=["script:test", "script:lint", "tool:tsc"])), "lint-web")
    assert "- run: npm run lint\n" in kept and "fetch-depth" not in kept  # its own linter stays required


def test_the_pins_in_the_templates_are_the_ones_the_commands_name():
    text = STORE.get("ci/steps-node-lint-gradual@8").render({"where": ""})
    assert f"{node.BIOME_PACKAGE}@{node.BIOME_PIN} lint" in text


# --- the shell steps, run ----------------------------------------------------------------------------------------


def _stub(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{body}\n")
    (folder / name).chmod(0o755)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize(("manifest", "installed"), [
    ('{"type": "module"}', "12.30.1"),
    ('{"packageManager": "pnpm@10.6.0+sha512.7f9a"}', "10.6.0"),
    ('{"devEngines": {"packageManager": {"name": "pnpm", "version": ">=10 <11"}}}', ">=10 <11"),
    ('{"devEngines": {"packageManager": [{"name": "npm"}, {"name": "pnpm", "version": "^10.6"}]}}', "^10.6"),
    ('{"packageManager": "pnpm@https://example.com/x1.tgz"}', None),
    ('{"packageManager": "pnpm@../x1"}', None),
    ('{"packageManager": "pnpm@latest"}', None),
    ('{"packageManager": "pnpm@10.6.0; echo 1"}', None),
    ('{"packageManager": "pnpm@$(echo 1)"}', None),
])  # fmt: skip
def test_only_a_version_or_a_range_of_pnpm_is_installed(tmp_path, manifest, installed):
    script = _script(_job(_render(_node(manager="pnpm", lock="")), "test-web"), "pnpm")
    _stub(tmp_path / "bin", "npm", f'printf "%s\\n" "$@" > {tmp_path}/called')
    (tmp_path / "package.json").write_text(manifest)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "PIN": "12.30.1"}
    ran = subprocess.run(
        ["bash", "-e", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    if installed is None:
        assert ran.returncode != 0 and not (tmp_path / "called").exists()
        assert "not a version or a range" in ran.stderr
    else:
        assert ran.returncode == 0, ran.stderr
        assert (tmp_path / "called").read_text().splitlines() == ["install", "--global", f"pnpm@{installed}"]


def test_the_gradual_lint_names_only_the_changed_files_and_never_seamspecs(tmp_path):
    def git(*args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        return subprocess.run(
            ["git", *who, *args], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

    script = _script(_job(_render(_node(lint="gradual", checks=["script:test", node.PINNED_BIOME])), "lint-web"),
                     "biome lint on the changed files")  # fmt: skip
    _stub(tmp_path / "bin", "npx", f'printf "%s\\n" "$@" > {tmp_path}/called')
    git("init", "-q", "-b", "main")
    (tmp_path / ".gitignore").write_text("bin/\ncalled\nrunner/\n")
    (tmp_path / "runner").mkdir()
    (tmp_path / "old.ts").write_text("1\n")
    git("add", "-A")
    git("commit", "-qm", "one")

    def run(files: list[str]) -> list[str] | None:
        before = git("rev-parse", "HEAD")
        for name in files:
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text("1\n")
        git("add", "-A")
        git("commit", "-qm", "two")
        env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "EVENT": "push", "BEFORE": before,
               "BASE_REF": "", "RUNNER_TEMP": str(tmp_path / "runner")}  # fmt: skip
        (tmp_path / "called").unlink(missing_ok=True)
        subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
        called = tmp_path / "called"
        return called.read_text().splitlines() if called.exists() else None

    assert run(["README.md", ".seamspec/tests/a.test.ts", "tests/seamspec/b.test.ts"]) is None  # never the whole folder
    called = run(["src/new file.tsx", "tests/seamspec/c.ts"])
    assert called[-1] == "src/new file.tsx" and "old.ts" not in called and "tests/seamspec/c.ts" not in called


@pytest.mark.parametrize(("says", "code", "warned"), [
    ("Checked 0 files in 4ms. No fixes applied.", 0, True),
    ("Checked 1 file in 4ms. No fixes applied.", 0, False),
    ("Checked 12 files in 4ms. No fixes applied.\\nFound 2 errors.", 1, False),
])  # fmt: skip
def test_the_gradual_lint_says_when_biome_read_nothing(tmp_path, says, code, warned):
    """The trial on GitHub: settings above the folder left it out, and the job passed having checked 0 files. What
    biome finds still fails it."""
    git_init(tmp_path)
    script = _script(_job(_render(_node(lint="gradual", checks=["script:test", node.PINNED_BIOME])), "lint-web"),
                     "biome lint on the changed files")  # fmt: skip
    _stub(tmp_path / "bin", "npx", f'printf "{says}\\n"; exit {code}')
    make(tmp_path, {"a.ts": "1\n", ".gitignore": "bin/\nrunner/\n", "runner/x": ""})
    commit(tmp_path)
    make(tmp_path, {"a.ts": "2\n"})
    commit(tmp_path, "two")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "EVENT": "push", "BEFORE": "",
           "BASE_REF": "", "RUNNER_TEMP": str(tmp_path / "runner")}  # fmt: skip
    ran = subprocess.run(
        ["bash", "-e", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert (ran.returncode != 0) == bool(code) and says.partition("\\n")[0] in ran.stdout
    assert ("::warning::biome's settings leave out every file changed here" in ran.stdout) == warned


# --- records -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("project", [
    _node(), _node(node=[], node_file="web/.nvmrc"), _node(lock=""), _node(manager="pnpm", lock="pnpm-lock.yaml"),
    _node(lint="gradual", checks=["script:test", node.PINNED_BIOME]),
])  # fmt: skip
def test_a_record_rebuilds_the_same_workflow(project):
    inputs = _rootless(project)
    recorded = rebuild.workflow_inputs(inputs)
    template, text = ci.render_workflow(STORE, inputs)
    assert rebuild.rebuild(STORE, template, recorded) == text
    root = ci.Inputs("main", "", [], project.lint, root_other=ci.Project(**{**vars(project), "folder": "."}))
    template, text = ci.render_workflow(STORE, root)
    assert rebuild.rebuild(STORE, template, rebuild.workflow_inputs(root)) == text


@pytest.mark.parametrize("changed", [
    {"manager": "yarn"}, {"manager": "npm; echo"}, {"lint": "ruff"}, {"lock": "yarn.lock"}, {"lock": "../x"},
    {"node": []}, {"node": ["24; echo"]}, {"node": "package.json"}, {"node": "../.nvmrc"}, {"node": "/x/.nvmrc"},
    {"node": "a b/.nvmrc"}, {"checks": []}, {"checks": ["script:test"]}, {"checks": ["script:test", "script:evil"]},
    {"checks": ["script:lint", "script:test"]}, {"checks": ["script:test", "script:lint", "tool:eslint"]},
    {"checks": "script:test"},
])  # fmt: skip
def test_a_record_swerepo_wouldnt_write_is_refused(changed):
    assert ci.Project.from_inputs("web", _node().inputs) == _node()
    assert ci.Project.from_inputs("web", {**_node().inputs, **changed}) is None


def test_agents_md_lists_the_commands_ci_runs():
    runs = ci.stack_runs(_node(lint="gradual", checks=["tool:vitest", node.PINNED_BIOME, "tool:tsc"]))
    assert runs["install"] == ["(cd web && npm ci)"] and runs["test"] == ["(cd web && npx --no-install vitest run)"]
    assert runs["lint"][0].endswith("lint <changed files>)")  # a placeholder: "What's left" never runs it as written
    assert runs["lint"][1:] == ["(cd web && npx --no-install tsc --noEmit)"]
