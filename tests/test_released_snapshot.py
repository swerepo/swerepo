"""`tools/released_snapshot.py`, which writes each release's snapshot of the renders put together in code
(ADR-20261124-41e9 rule 2)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from swerepo import ci, rebuild
from swerepo.render import TemplateStore

TOOL = Path(__file__).resolve().parent.parent / "tools" / "released_snapshot.py"
RELEASED = Path(__file__).resolve().parent / "released"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("released_snapshot", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_covers_every_render_put_together_in_code(tool):
    store = TemplateStore()
    data = tool.snapshot("0.1.0", store)
    covered = {entry["template"] for entry in data["renders"]}
    assert covered == set(tool.assembled_ids(store))
    assert {"github/ruleset@1", "github/repo-settings@1", "ci/pyproject@1", "ci/workflow@1", "ci/workflow@2"} <= covered
    for entry in data["renders"]:  # each fingerprint is what rebuilding gives, every time
        text = rebuild.rebuild(store, entry["template"], entry["inputs"])
        assert text is not None and hashlib.sha256(text.encode()).hexdigest() == entry["fingerprint"]


def test_every_input_set_is_kept(tool):
    """Also those that render what another does: which inputs leave a render unchanged was released too (P8-F03)."""
    data = tool.snapshot("0.1.0")
    count = {t: sum(e["template"] == t for e in data["renders"]) for t in {e["template"] for e in data["renders"]}}
    nodeless = [inputs for inputs in tool._workflows() if "node" not in inputs.stacks]  # @8 alone (ADR-20261226-1e88)
    uncharted = [inputs for inputs in nodeless if not inputs.charts]  # charts: from @7 (ADR-20261223-8c26)
    unprotected = [i for i in uncharted if not i.protected and not _phase_11(i)]  # @2 came before Phase 9
    assert count["ci/workflow@2"] == len(unprotected) and count["ci/pyproject@1"] == 5
    before_v04 = [inputs for inputs in uncharted if not _phase_11(inputs)]  # @5 alone takes them
    before_advisory = [inputs for inputs in before_v04 if not inputs.copilot_advisory]  # @4 brought it
    assert count["ci/workflow@3"] == len(before_advisory) and count["ci/workflow@4"] == len(before_v04)
    python_only = [inputs for inputs in uncharted if not inputs.stacks - {"python"}]  # Go and Rust: @6 alone
    assert count["ci/workflow@5"] == len(python_only) and count["ci/workflow@6"] == len(uncharted)
    assert count["ci/workflow@7"] == len(nodeless) and count["ci/workflow@8"] == len(tool._workflows())
    assert count["github/dependabot@3"] == len(tool._dependabot())  # assembled in code from 0.3.0 (P10-D13)
    assert count["github/dependabot@4"] == len(tool._dependabot_v4())  # Go and Rust, from 0.5.0 (ADR-20261208-4d3b)
    assert count["github/dependabot@5"] == len(tool._dependabot_v5())  # npm and pnpm (ADR-20261226-1e88)
    assert count["github/ruleset@1"] == count["github/repo-settings@1"] == len(tool._settings())
    keys = [(e["template"], json.dumps(e["inputs"], sort_keys=True)) for e in data["renders"]]
    assert len(set(keys)) == len(keys)
    for version in (
        "ci/workflow@2",
        "ci/workflow@3",
        "ci/workflow@4",
        "ci/workflow@5",
        "ci/workflow@6",
        "ci/workflow@7",
        "ci/workflow@8",
    ):
        workflow = [e["fingerprint"] for e in data["renders"] if e["template"] == version]
        assert len(set(workflow)) == len(workflow), version  # each workflow input set reaches a branch of its own
    merges = {e["inputs"]["merge_methods"] for e in data["renders"] if e["template"] == "github/repo-settings@1"}
    assert {"squash", "merge,rebase"} <= merges  # with and without squash, and rebase


def test_it_covers_protected_branches_and_copilot_on_every_push(tool):
    """Phase 9's inputs reach the snapshot: protected branches in the workflow, release refs and Copilot reviewing every
    push in the rulesets (PR #38 review)."""
    assert any(inputs.protected for inputs in tool._workflows())
    assert any(inputs.protected and inputs.copilot_review for inputs in tool._workflows())
    assert any(settings.merge_refs for settings in tool._settings())
    assert any(len(settings.squash_refs) > 1 for settings in tool._settings())
    assert any(settings.review_on_push for settings in tool._settings())
    renders = tool.snapshot("0.2.0")["renders"]
    assert any(e["inputs"].get("protected") for e in renders if e["template"].startswith("ci/workflow@"))
    assert any(e["inputs"].get("review_on_push") == "true" for e in renders if e["template"].startswith("github/"))
    assert any(e["inputs"].get("merge_refs", "[]") != "[]" for e in renders if e["template"].startswith("github/"))


def test_it_covers_phase_10(tool):
    """Phase 10's inputs reach the snapshot (release 0.3.0): Copilot's review as advice in the workflow and the
    rulesets, a ruleset without `ci-ok` (alone and beside a check of the person's own), and Dependabot for several
    folders and both ecosystems."""
    assert any(inputs.copilot_advisory for inputs in tool._workflows())
    assert any(settings.copilot_advisory for settings in tool._settings())
    assert any(not settings.ci_ok and not settings.extra_checks for settings in tool._settings())
    assert any(not settings.ci_ok and settings.extra_checks for settings in tool._settings())
    assert any(len(folders.get("uv", [])) > 1 for folders in tool._dependabot())
    assert any({"uv", "pip"} <= set(folders) for folders in tool._dependabot())
    renders = tool.snapshot("0.3.0")["renders"]
    assert any(
        e["inputs"].get("copilot_advisory") == "true" for e in renders if e["template"].startswith("ci/workflow@")
    )
    assert any(e["inputs"].get("ci_ok") == "false" for e in renders if e["template"].startswith("github/"))
    assert any(e["template"] == "github/dependabot@3" for e in renders)


def _phase_11(inputs) -> bool:
    """Inputs only workflow@5 takes (ADR-20261207-7a95): a Poetry or pip project, no root project, a type check."""
    managers = {ci.manager_of(inputs.install)} if inputs.root else set()
    managers |= {ci.manager_of(project.install) for project in inputs.projects}
    return not inputs.root or bool(inputs.typecheck) or bool(managers - {"uv"})


def test_it_covers_phase_11():
    """Phase 11's inputs reach the released snapshot (release 0.4.0), read from `tests/released/0.4.0.json` itself, so
    an input set dropped from the file fails here (PR #47 review): a Poetry root and a pip root, no root project with
    a uv, a Poetry and a pip project listed, the locked rules' project installed by each manager (pip's with `-e`),
    and the type check (each checker, added to the project or not, mypy's `.`, required and advisory)."""
    recorded = json.loads((RELEASED / "0.4.0.json").read_text())["renders"]
    entries = [e for e in recorded if e["template"] == "ci/workflow@5"]
    workflows = [rebuild.workflow_from(e["inputs"]) for e in entries]
    assert any(inputs.root and ci.manager_of(inputs.install) == "poetry" for inputs in workflows)
    assert any(inputs.root and ci.manager_of(inputs.install) == "pip" for inputs in workflows)
    rootless = [inputs for inputs in workflows if not inputs.root]
    assert any({ci.manager_of(p.install) for p in inputs.projects} == {"uv", "poetry", "pip"} for inputs in rootless)
    chosen = [p for inputs in rootless for p in inputs.projects if p.folder == inputs.seamspec_project]
    assert {ci.manager_of(p.install) for p in chosen} == {"uv", "poetry", "pip"}
    editable = [e for e in entries if e["inputs"].get("seamspec_project") == "tools/etl"]
    assert editable and "uv pip install -e tools/etl" in rebuild.rebuild(TemplateStore(), *_entry(editable[0]))
    assert {inputs.typecheck for inputs in workflows} >= {"ty", "pyright", "mypy"}
    assert any(inputs.typecheck_advisory for inputs in workflows)
    assert any(
        inputs.typecheck and p.typecheck_add for inputs in workflows for p in [inputs.root_project, *inputs.projects]
    )
    assert any(p.typecheck_args for inputs in workflows for p in inputs.projects)
    assert any(p.lint == "gradual" for inputs in workflows for p in inputs.projects)


def test_it_covers_phase_12():
    """Phase 12's inputs reach the released snapshot (release 0.5.0), read from `tests/released/0.5.0.json` itself
    (ADR-20261208-4d3b): a Go root, a Rust workspace root with a member listed as its own service, and no root project
    with Rust, Go and Python services; strict and gradual lint, `--locked`, an MSRV and a toolchain file; and
    Dependabot's `gomod` and `cargo`, alone and beside Python's managers."""
    recorded = json.loads((RELEASED / "0.5.0.json").read_text())["renders"]
    workflows = [rebuild.workflow_from(e["inputs"]) for e in recorded if e["template"] == "ci/workflow@6"]
    roots = [inputs.root_other for inputs in workflows if inputs.root_other is not None]
    assert {project.stack for project in roots} == {"go", "rust"}
    members = [p for inputs in workflows for p in inputs.projects if p.cargo_root]
    assert members and all(p.stack == "rust" and p.crate for p in members)
    rootless = [inputs for inputs in workflows if not inputs.root and inputs.root_other is None]
    assert any({p.stack for p in inputs.projects} == {"python", "go", "rust"} for inputs in rootless)
    assert any(inputs.root and "go" in {p.stack for p in inputs.projects} for inputs in workflows)  # beside Python
    listed = [p for inputs in workflows for p in [*roots, *inputs.projects] if p.stack in ("go", "rust")]
    assert {p.lint for p in listed} >= {"strict", "gradual"}
    assert any(p.locked for p in listed) and any(p.msrv for p in listed) and any(p.toolchain_file for p in listed)
    dependabot = [{k: json.loads(v) for k, v in e["inputs"].items()} for e in recorded
                  if e["template"] == "github/dependabot@4"]  # fmt: skip
    used = [{manager for manager, folders in inputs.items() if folders} for inputs in dependabot]
    assert {"gomod"} in used and {"cargo"} in used  # each alone
    assert {"uv", "cargo"} in used and {"uv", "pip", "gomod"} in used  # beside Python's managers


def _entry(entry: dict) -> tuple[str, dict]:
    return entry["template"], entry["inputs"]


def test_it_writes_a_release_once_and_nothing_else(tool, tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "FOLDER", tmp_path / "tests" / "released")
    assert tool.main(["--version", "0.1.0.dev0"]) == 2 and not (tmp_path / "tests").exists()
    assert tool.main(["--version", "0.1.0"]) == 0
    written = json.loads((tmp_path / "tests" / "released" / "0.1.0.json").read_text())
    assert written["version"] == "0.1.0" and written["renders"]
    assert tool.main(["--version", "0.1.0"]) == 1  # a released snapshot never changes
    assert "never changes" in capsys.readouterr().err


def test_it_covers_phase_13():
    """Phase 13's inputs reach the released snapshot (release 0.6.0), read from `tests/released/0.6.0.json` itself
    (ADR-20261223-8c26): the `charts` job for a root's own chart and for services', a scheduled job, a chart that only
    warns, a values file kept elsewhere, and both Helms; and the settings of a project SWERepo started."""
    recorded = json.loads((RELEASED / "0.6.0.json").read_text())["renders"]
    assert "ci/pyproject@2" in {e["template"] for e in recorded}  # a project SWERepo started
    renders = [e for e in recorded if "charts" in e["inputs"]]
    assert {e["template"] for e in renders} == {"ci/workflow@7"}
    workflows = [rebuild.workflow_from(e["inputs"]) for e in renders]
    charts = [chart for inputs in workflows for chart in inputs.charts]
    assert {chart.kind for chart in charts} == {"service", "cron"} and {chart.enforce for chart in charts} == {
        True,
        False,
    }
    assert any(chart.values for chart in charts)
    assert {inputs.chart_tools["helm"].split(".")[0] for inputs in workflows} == set(ci.HELM_MAJORS)
    assert any(inputs.root for inputs in workflows) and any(not inputs.root for inputs in workflows)


def test_it_covers_phase_14(tool):
    """Phase 14's inputs reach the snapshot (release 0.7.0; ADR-20261226-1e88): a Node root with npm and one with pnpm,
    each kind of check, a workspace with a listed member and packages built first, SeamSpec's vitest runner with both
    managers, Node beside the other languages and beside charts, and Dependabot's `npm`, alone and with the others."""
    renders = tool.snapshot("0.7.0")["renders"]
    recorded = [e for e in renders if e["template"] == "ci/workflow@8"]
    workflows = [inputs for e in recorded if "node" in (inputs := rebuild.workflow_from(e["inputs"])).stacks]
    projects = [p for i in workflows for p in [i.root_project, *i.projects] if p.stack == "node"]
    assert {i.root_other.manager for i in workflows if i.root_other} == {"npm", "pnpm"}
    assert {i.seamspec_node.manager for i in workflows if i.seamspec_node} == {"npm", "pnpm"}
    checks = {check for p in projects for check in p.checks}
    checks |= {check for p in projects for line in p.members for check in ci.NodeMember.from_line(line).checks}
    assert {check.partition(":")[0] for check in checks} == {"script", "tool", "members", "pinned"}
    assert {check for check in checks if check.startswith("tool:")} == set(ci.node.TOOLS)
    assert {p.lint for p in projects} == {"strict", "gradual"} and {bool(p.lock) for p in projects} == {True, False}
    assert any(len(p.node) > 1 for p in projects) and any(p.node_file for p in projects)
    assert any(version.startswith(">=") for p in projects for version in p.node)  # a range that stops inside a line
    assert any(p.workspace and p.builds for p in projects) and any(p.members and p.builds for p in projects)
    assert any({"node", "go", "python"} <= {p.stack for p in i.projects} and not i.root for i in workflows)
    assert any(i.charts and i.python_root for i in workflows)
    npm = [e["inputs"] for e in renders if e["template"] == "github/dependabot@5"]
    assert all(json.loads(inputs["npm"]) for inputs in npm)
    assert any(json.loads(inputs["uv"]) and json.loads(inputs["cargo"]) for inputs in npm)
    assert any(inputs["uv"] == "[]" for inputs in npm) and any(len(json.loads(inputs["npm"])) > 1 for inputs in npm)
