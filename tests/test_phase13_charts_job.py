"""Phase 13, change D.2 to D.5 (ADR-20261223-8c26): the `charts` job in swerepo-ci.yml. Its steps run as written with
bash and jq, on fake Helm, kubeconform, kube-linter and curl; the last test runs the real ones where they are
installed."""

import json
import os
import re
import shutil
import subprocess
import textwrap
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import ci, deploy, rebuild
from swerepo.check import MISSING, OK, run_check
from swerepo.cli import app
from swerepo.init import CHANGED, apply, make_plan
from swerepo.render import TemplateStore
from swerepo.standard import CI_WORKFLOW
from swerepo.state import Chart, State

API, NIGHTLY, OLD = "services/api", "services/nightly", "services/old"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
CHART = "apiVersion: v2\nname: {}\nversion: 1.0.0\n"
COPILOT = ".github/copilot-instructions.md"
SET_UP = ["agents", "ci", "github", "deploy"]


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """Three projects set up with agents, ci and github, and a chart that was there before SWERepo."""
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        f"{NIGHTLY}/go.mod": "module example.com/nightly\n\ngo 1.27\n",
        f"{OLD}/pyproject.toml": PYPROJECT.format("old"),
        "charts/old/Chart.yaml": CHART.format("old"),
    })  # fmt: skip
    apply(make_plan(root, only=["agents", "ci", "github"], projects=[API, NIGHTLY, OLD], mode="solo",
                    code_owner="@x"), root)  # fmt: skip
    commit(root, "set up")
    return root


@pytest.fixture
def deployed(shop: Path) -> Path:
    apply(make_plan(shop, only=["deploy"], charts={API: "service", NIGHTLY: "cron", OLD: "service"}), shop)
    return shop


def read(root: Path, path: str = CI_WORKFLOW) -> str:
    return (root / path).read_text()


def block(text: str) -> str:
    return re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]


def needs(text: str) -> str:
    return re.search(r"^  ci-ok:\n(?: {4}.*\n)*? {4}needs: \[(.*)\]", text, re.MULTILINE)[1]


def lines(text: str) -> list[str]:
    return textwrap.dedent(re.search(r"CHARTS: \|\n((?: {12}.*\n)+)", block(text))[1]).splitlines()


def findings(root: Path, **options) -> dict:
    return {f.item: f for f in run_check(root, **options).findings}


def run(root: Path, *args: str, command: str = "init"):
    return CliRunner().invoke(app, [command, *args, "--path", str(root)])


# --- the workflow --------------------------------------------------------------------------------------------------


def test_deploy_alone_brings_the_job_the_commands_and_the_review_line(shop: Path):
    before = {path: read(shop, path) for path in (CI_WORKFLOW, "AGENTS.md", COPILOT)}
    assert "charts:" not in before[CI_WORKFLOW] and State.load(shop).files()[CI_WORKFLOW].template == "ci/workflow@6"
    apply(make_plan(shop, only=["deploy"], charts={API: "service", NIGHTLY: "cron", OLD: "service"}), shop)
    text = read(shop)
    assert State.load(shop).files()[CI_WORKFLOW].template == "ci/workflow@7"
    assert "charts" in needs(text).split(", ")
    assert lines(text) == [f"{API}/chart service enforce", f"{NIGHTLY}/chart cron enforce", "charts/old service warn"]
    # everything else in the workflow is as it was
    assert text.replace(block(text), "").replace(needs(text), "").count("\n") >= before[CI_WORKFLOW].count("\n")
    for line in before[CI_WORKFLOW].splitlines():
        assert line in text or "needs: [" in line, line
    agents = read(shop, "AGENTS.md")
    assert f"`helm lint --strict {API}/chart`" in agents
    lint = f"kube-linter lint --fail-if-no-objects-found --config {deploy.KUBE_LINTER}"
    assert f"`helm template check {API}/chart | {lint} -`" in agents  # rendered by the Helm here (review P13-F05)
    assert f"`helm template check {NIGHTLY}/chart | {lint} --exclude no-liveness-probe,no-readiness-probe -`" in agents
    assert agents.index("- Chart `") < agents.index("- Check the standard")
    assert "turns on stored state" in read(shop, COPILOT) and "turns on stored state" not in before[COPILOT]
    for only, update in ((["deploy"], False), (SET_UP, False), (SET_UP, True)):
        assert not make_plan(shop, only=only, update=update).changes, (only, update)


def test_the_job_deploys_nothing_and_uses_no_third_party_action(deployed: Path):
    job = block(read(deployed))
    assert re.findall(r"uses: ([^@]+)@", job) == ["actions/checkout"]
    assert not re.search(r"\b(helm (install|upgrade|push|rollback)|kubectl|secrets\.|kubeconfig)", job)
    assert "persist-credentials: false" in job


def test_a_run_of_another_component_keeps_the_job(deployed: Path):
    before = read(deployed)
    for only in (["ci"], ["agents"], ["github"]):
        for update in (False, True):
            assert not make_plan(deployed, only=only, update=update).changes, (only, update)
    apply(make_plan(deployed, only=["ci"], typecheck="ty"), deployed)
    assert block(read(deployed)) == block(before)


def test_the_job_follows_the_record(deployed: Path):
    state = deployed / ".swerepo.toml"
    head, old = state.read_text().split(f'[deploy.charts."{OLD}"]')
    state.write_text(f'{head}[deploy.charts."{OLD}"]' + old.replace("enforce = false", "enforce = true"))
    assert findings(deployed)["deploy.job"].status == MISSING
    apply(make_plan(deployed, only=["deploy"], update=True), deployed)
    assert lines(read(deployed))[-1] == "charts/old service enforce"
    assert findings(deployed)["deploy.job"].status == OK


def test_without_its_last_chart_the_repository_has_no_charts_job(deployed: Path):
    state = deployed / ".swerepo.toml"
    head = state.read_text().split("[deploy.charts.")[0].replace("not_deployed = []", "")
    state.write_text(head + (f'not_deployed = ["{API}", "{NIGHTLY}", "{OLD}"]\n' if "[deploy]" in head else
                             f'\n[deploy]\nnot_deployed = ["{API}", "{NIGHTLY}", "{OLD}"]\n'))  # fmt: skip
    apply(make_plan(deployed, only=SET_UP, update=True), deployed)
    assert not State.load(deployed).charts
    assert "\n  charts:\n" not in read(deployed) and "charts" not in needs(read(deployed))
    assert "Chart `" not in read(deployed, "AGENTS.md") and "stored state" not in read(deployed, COPILOT)
    assert not make_plan(deployed, only=SET_UP).changes


def test_a_workflow_the_team_changed_waits_for_update(shop: Path):
    path = shop / CI_WORKFLOW
    path.write_text(path.read_text().replace("name: swerepo-ci", "name: swerepo-ci  # ours", 1))
    assert "# ours" in path.read_text()
    plan = make_plan(shop, only=["deploy"], charts={API: "service"})
    workflow = next(a for a in plan.actions if a.path == CI_WORKFLOW)
    assert workflow.verb == CHANGED and "swerepo update --only ci,deploy" in workflow.note
    apply(plan, shop)
    found = findings(shop)["deploy.job"]
    assert found.status == MISSING and found.blocking and "no charts job" in found.message
    apply(make_plan(shop, only=["ci", "deploy"], update=True, merge=True), shop)
    assert "# ours" in path.read_text() and findings(shop)["deploy.job"].status == OK


def test_helm_3_is_kept_by_later_runs(deployed: Path):
    assert State.load(deployed).tools["helm"].startswith("4.")
    assert run(deployed, "--only", "deploy", "--helm", "3", "--yes", command="update").exit_code == 0
    chosen = State.load(deployed).tools["helm"]
    sums = ci.CHART_TOOLS["helm"][chosen]
    assert chosen.startswith("3.") and all(s in read(deployed) for s in sums.values())
    for update in (False, True):
        assert not make_plan(deployed, only=SET_UP, update=update).changes
    apply(make_plan(deployed, only=["deploy"], helm="4"), deployed)
    assert State.load(deployed).tools["helm"].startswith("4.")


@pytest.mark.parametrize(("args", "says"), [
    (["--only", "deploy", "--charts", API, "--helm", "5"], "one of 4, 3"),
    (["--only", "ci", "--helm", "3"], "needs the deploy component"),
])  # fmt: skip
def test_wrong_helm(shop: Path, args, says):
    before = read(shop)
    done = run(shop, *args, "--yes")
    assert done.exit_code == 2 and says in done.output and read(shop) == before


def test_an_update_moves_the_tools_within_helms_major(monkeypatch, deployed: Path):
    pins = {name: dict(versions) for name, versions in ci.CHART_TOOLS.items()}
    new = {"amd64": "a" * 64, "arm64": "b" * 64}
    pins["helm"] = {**pins["helm"], "3.99.0": new, "4.99.0": new, "3.99.1": new}
    pins["kubeconform"]["9.0.0"] = new
    monkeypatch.setattr(ci, "CHART_TOOLS", pins)
    assert not make_plan(deployed, only=SET_UP).changes  # init never moves a pin
    apply(make_plan(deployed, only=["deploy"], update=True), deployed)
    tools = State.load(deployed).tools
    assert (tools["helm"], tools["kubeconform"]) == ("4.99.0", "9.0.0")


def test_the_workflow_is_rebuilt_from_its_record(deployed: Path):
    record = State.load(deployed).files()[CI_WORKFLOW]
    assert rebuild.rebuild(TemplateStore(), record.template, record.inputs) == read(deployed)
    inputs = rebuild.workflow_from(record.inputs)
    assert rebuild.workflow_inputs(inputs) == record.inputs
    bad = ["charts/old job warn", "../out service warn", "/etc service enforce", "a service", "a service enforce ../x",
           "a service enforce  b", "$(x) service enforce"]  # fmt: skip
    for line in bad:
        with pytest.raises(ValueError, match="."):
            rebuild.workflow_from({**record.inputs, "charts": json.dumps([line])})


def test_no_charts_no_change_for_anyone_else(shop: Path):
    record = State.load(shop).files()[CI_WORKFLOW]
    assert not {"charts", *ci.CHART_TOOLS} & set(record.inputs)
    assert not set(ci.CHART_TOOLS) & set(State.load(shop).tools)


def test_one_chart_of_two_projects_is_checked_once():
    charts = {"a": Chart("charts/x", "cron"), "b": Chart("charts/x", "service", True, ("env/p.yaml",))}
    assert [c.line for c in deploy.checks(charts)] == ["charts/x service enforce env/p.yaml"]


# --- check --------------------------------------------------------------------------------------------------------


def test_check_blocks_when_nothing_checks_the_charts(deployed: Path):
    path, text = deployed / CI_WORKFLOW, read(deployed)
    path.write_text(text.replace(needs(text), needs(text).replace("charts, ", "").replace(", charts", "")))
    found = findings(deployed)["deploy.job"]
    assert found.status == MISSING and found.blocking and "ci-ok doesn't wait for charts" in found.message
    path.write_text(text.replace(block(text), ""))
    assert "no charts job" in findings(deployed)["deploy.job"].message
    path.write_text(text.replace("charts/old service warn", "charts/old cron warn"))
    assert "charts/old" in findings(deployed)["deploy.job"].message
    path.unlink()
    assert "is missing" in findings(deployed)["deploy.job"].message


def test_check_names_the_tools_this_machine_lacks(monkeypatch, deployed: Path):
    monkeypatch.setattr(shutil, "which", lambda name, *_, **__: None if name == "helm" else f"/bin/{name}")
    assert "deploy.tools" not in findings(deployed)  # CI installs its own
    found = findings(deployed, local=True)["deploy.tools"]
    # nothing is missing from the repository, so it isn't said as a gap (the owner's walkthrough, 2026-12-25)
    assert found.status == OK and not found.blocking
    assert found.message == "CI checks the charts; to run AGENTS.md's chart commands on this machine too: install helm"
    monkeypatch.setattr(shutil, "which", lambda name, *_, **__: f"/bin/{name}")
    assert "deploy.tools" not in findings(deployed, local=True)


# --- the job's steps, run ------------------------------------------------------------------------------------------

HELM = """#!/bin/bash
echo "helm $*" >> "$CALLS"
case "$1 $2" in
  "lint --strict") [ ! -f "$5/lint-fails" ] ;;
  "template check") last="${@: -1}"; cat "$3/rendered.yaml"; [ "$last" = "$KUBERNETES" ] || cat "$last" ;;
  "dependency list") cat "$3/needs" 2>/dev/null || echo "WARNING: no dependencies" ;;
  "dependency build") [ ! -f "$3/unreachable" ] ;;
  "repo add")  # as Helm does: a name already there with another address is refused
    known="$(sed -n "s|^$3 ||p" "$HELM_REPOSITORY_CONFIG" 2>/dev/null)"
    [ -z "$known" ] || [ "$known" = "$4" ] || exit 1
    echo "$3 $4" >> "$HELM_REPOSITORY_CONFIG" ;;
  *) exit 9 ;;
esac
"""
# the objects file holds what each tool should answer
KUBECONFORM = """#!/bin/bash
sed -n 's/^#schema //p' "${@: -1}" | jq -s '{resources: .}'
! grep -q '^#schema .*statusInvalid' "${@: -1}"
"""
KUBE_LINTER = """#!/bin/bash
echo "kube-linter $*" >> "$CALLS"
! grep '^#lint'
"""


def _step(text: str, name: str) -> tuple[str, str]:
    """The step's text and its script."""
    step = block(text).split(f"- name: {name}\n")[1].split("      - name: ")[0]
    return step, textwrap.dedent(step.split("        run: |\n")[1])


def _tools(folder: Path, **scripts: str) -> Path:
    folder.mkdir(exist_ok=True)
    for name, body in scripts.items():
        path = folder / name.replace("_", "-")
        path.write_text(body)
        path.chmod(0o755)
    return folder


def check_charts(root: Path, tmp_path: Path, charts: str, bin_folder: Path | None = None):
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq run the generated steps"
    step, script = _step(read(root), "check every chart")
    tools = bin_folder or _tools(tmp_path / "bin", helm=HELM, kubeconform=KUBECONFORM, kube_linter=KUBE_LINTER)
    built_in = re.search(r"BUILT_IN: >-\n((?: {12}.*\n)+)", step)[1].split()
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CALLS": str(tmp_path / "calls"),
           "CHARTS": charts, "KUBERNETES": re.search(r'KUBERNETES: "(.*)"', step)[1],
           "SCHEMAS": re.search(r'SCHEMAS: "(.*)"', step)[1], "BUILT_IN": " ".join(built_in)}  # fmt: skip
    (tmp_path / "calls").write_text("")
    done = subprocess.run(["bash", "-e", "-c", script], cwd=root, env=env, capture_output=True, text=True, check=False)
    problems = [line for line in done.stdout.splitlines() if line.startswith("::")]
    return done.returncode, problems, (tmp_path / "calls").read_text().splitlines()


def schema(kind: str, version: str, status: str = "statusSkipped", msg: str = "") -> str:
    return "#schema " + json.dumps({"kind": kind, "name": "x", "version": version, "status": status, "msg": msg})


@pytest.fixture
def charts(deployed: Path) -> Path:
    for name in ("a", "b"):
        make(deployed, {f"{name}/Chart.yaml": CHART.format(name), f"{name}/rendered.yaml": "kind: Deployment\n"})
    return deployed


def test_every_values_file_of_every_chart_is_checked(charts: Path, tmp_path: Path):
    make(charts, {"a/values-prod.yaml": "p: 1\n", "a/values-dev.yaml": "d: 1\n", "env/eu.yaml": "e: 1\n"})
    code, problems, calls = check_charts(charts, tmp_path, "a service enforce env/eu.yaml\nb cron enforce\n")
    assert (code, problems) == (0, [])
    files = [c.split("--values ")[1] if "--values" in c else "own" for c in calls if c.startswith("helm lint")]
    assert files == ["own", "a/values-dev.yaml", "a/values-prod.yaml", "env/eu.yaml", "own"]
    assert len([c for c in calls if c.startswith("helm template")]) == 5
    linted = [("--exclude no-liveness-probe,no-readiness-probe" in c) for c in calls if c.startswith("kube-linter")]
    assert linted == [False] * 4 + [True]
    assert all("--fail-if-no-objects-found" in c for c in calls if c.startswith("kube-linter"))


@pytest.mark.parametrize(("files", "says"), [
    ({"a/lint-fails": ""}, "helm lint --strict fails with values.yaml"),
    ({"a/values-prod.yaml": "#lint no limits\n"}, "kube-linter finds problems with a/values-prod.yaml"),
    ({"a/rendered.yaml": schema("Service", "v1", "statusInvalid", "targetPrt not allowed")}, "targetPrt not allowed"),
    ({"a/rendered.yaml": schema("Ingres", "networking.k8s.io/v1")}, "Kubernetes has no kind Ingres"),
    ({"a/rendered.yaml": schema("Deploymnt", "apps/v1")}, "Kubernetes has no kind Deploymnt"),
    ({"a/rendered.yaml": schema("Srvice", "v1")}, "Kubernetes has no kind Srvice"),
    ({"a/needs": "x\t1.0.0\t@us\tmissing\n", "a/unreachable": ""}, "the charts it depends on can't be downloaded"),
])  # fmt: skip
def test_a_problem_fails_the_job_after_every_chart_ran(charts: Path, tmp_path: Path, files, says):
    make(charts, files)
    code, problems, calls = check_charts(charts, tmp_path, "a service enforce\nb service enforce\n")
    assert code == 1 and says in problems[0] and problems[0].startswith("::error file=a/Chart.yaml"), problems
    assert any(c.startswith("helm template check b ") for c in calls)
    # recorded as adopted, the same problem is a warning
    code, warned, _ = check_charts(charts, tmp_path, "a service warn\nb service enforce\n")
    assert code == 0 and [w.replace("::warning", "::error") for w in warned] == problems


def test_a_custom_resource_isnt_a_misspelling(charts: Path, tmp_path: Path):
    given = [schema("Widget", "example.com/v1"), schema("VerticalPodAutoscaler", "autoscaling.k8s.io/v1"),
             schema("Service", "v1", "statusValid")]  # fmt: skip
    make(charts, {"a/rendered.yaml": "\n".join(given) + "\n"})
    assert check_charts(charts, tmp_path, "a service enforce\n")[:2] == (0, [])


def test_a_missing_chart_is_said_plainly(charts: Path, tmp_path: Path):
    code, problems, _ = check_charts(charts, tmp_path, "gone service enforce\n")
    assert code == 1 and "there is no Chart.yaml" in problems[0]


def test_missing_dependencies_are_fetched_from_the_locked_repositories(charts: Path, tmp_path: Path):
    lock = "dependencies:\n- name: x\n  repository: https://charts.example.com/x\n  version: 1.0.0\n- name: z\n" \
           "  repository: 'https://charts.example.com/z' # quoted\n- name: w\n" \
           '  repository: "https://charts.example.com/w"\n- name: y\n' \
           "  repository: oci://registry.example.com/y\n  version: 1.0.0\n"  # fmt: skip
    make(charts, {"a/needs": "NAME\tSTATUS\nx\tmissing\n", "a/Chart.lock": lock, "b/needs": "NAME\tSTATUS\nx\tok\n"})
    code, problems, calls = check_charts(charts, tmp_path, "a service enforce\nb service enforce\n")
    assert (code, problems) == (0, [])
    added = [f"helm repo add repository-{n} https://charts.example.com/{x}" for n, x in enumerate("wxz", start=1)]
    assert [c for c in calls if "repo add" in c] == added
    assert [c for c in calls if "dependency build" in c] == ["helm dependency build a"]


def test_two_charts_with_a_repository_each(charts: Path, tmp_path: Path):
    """The charts share Helm's list of repositories, so no name is used twice (Copilot on PR #64)."""
    for name in ("a", "b"):
        lock = f"dependencies:\n- name: x\n  repository: https://charts.example.com/{name}\n  version: 1.0.0\n"
        make(charts, {f"{name}/needs": "NAME\tSTATUS\nx\tmissing\n", f"{name}/Chart.lock": lock})
    code, problems, calls = check_charts(charts, tmp_path, "a service enforce\nb service enforce\n")
    assert (code, problems) == (0, [])
    added = [f"helm repo add repository-{n} https://charts.example.com/{x}" for n, x in enumerate("ab", start=1)]
    assert [c for c in calls if "repo add" in c] == added
    assert [c for c in calls if "dependency build" in c] == ["helm dependency build a", "helm dependency build b"]


@pytest.mark.parametrize(("machine", "good"), [("x86_64", True), ("aarch64", True), ("x86_64", False), ("s390x", True)])
def test_the_tools_are_checked_before_they_run(deployed: Path, tmp_path: Path, machine: str, good: bool):
    _, script = _step(read(deployed), "install Helm, kubeconform and kube-linter")
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, "")
    tools = _tools(tmp_path / "bin", uname=f"#!/bin/sh\necho {machine}\n", tar='#!/bin/sh\necho "tar $*" >> "$CALLS"\n',
                   curl='#!/bin/bash\necho "${@: -1}" >> "$CALLS"\n',
                   sha256sum=f'#!/bin/bash\ncat >> "$CALLS"\nexit {0 if good else 1}\n')  # fmt: skip
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CALLS": str(tmp_path / "calls"),
           "RUNNER_TEMP": str(tmp_path), "GITHUB_PATH": str(tmp_path / "path")}  # fmt: skip
    done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)
    calls = (tmp_path / "calls").read_text() if (tmp_path / "calls").exists() else ""
    if not arch:
        assert done.returncode == 1 and "no pinned chart tools" in done.stdout and not calls
        return
    if not good:
        assert done.returncode != 0 and "tar " not in calls and not (tmp_path / "path").exists()
        return
    assert done.returncode == 0, done.stderr
    recorded = State.load(deployed).tools
    for tool in ci.CHART_TOOLS:
        assert ci.CHART_TOOLS[tool][recorded[tool]][arch] in calls and recorded[tool] in calls
    assert calls.count("https://") == 3 and (tmp_path / "path").read_text().strip().endswith("chart-tools")


def test_the_starter_charts_pass_the_real_tools(deployed: Path, tmp_path: Path):
    """Needs helm, kubeconform and kube-linter on the PATH, and the network for the schemas."""
    if not all(shutil.which(tool) for tool in ("helm", "kubeconform", "kube-linter")):
        pytest.skip("helm, kubeconform or kube-linter isn't installed")
    (tmp_path / "none").mkdir()
    recorded = "\n".join(lines(read(deployed))[:2]) + "\n"
    assert check_charts(deployed, tmp_path, recorded, tmp_path / "none")[:2] == (0, [])
    for name, values in (("limits", "resources: {limits: null}"), ("probes", None), ("root", None)):
        shutil.copytree(deployed / API / "chart", deployed / name)
        template = deployed / name / "templates/deployment.yaml"
        text = template.read_text()
        if values:
            (deployed / name / "values-prod.yaml").write_text(values + "\n")
        elif name == "root":
            template.write_text(re.sub(r"runAsUser: \d+", "runAsUser: 0", text))
        else:
            template.write_text(text.replace("livenessProbe:", "startupProbe:"))
        code, problems, _ = check_charts(deployed, tmp_path, f"{name} service enforce\n", tmp_path / "none")
        assert code == 1 and "kube-linter finds problems" in problems[0], (name, problems)


def test_the_state_file_reads_back(deployed: Path):
    state = tomllib.loads((deployed / ".swerepo.toml").read_text())
    assert {t: state["tools"][t] for t in ci.CHART_TOOLS} == {t: ci.chart_tool(t) for t in ci.CHART_TOOLS}
