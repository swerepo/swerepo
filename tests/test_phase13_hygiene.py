"""Phase 13's hygiene rules (ADR-20261223-8c26, changes B.4 and D.9): `service-boundaries` and `charts` pass on what
SWERepo writes, fail on what they guard, and are proposed only where they pass."""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make

from swerepo import boundaries, chartrule, deploy
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OK, run_check
from swerepo.detect import list_files
from swerepo.init import apply, make_plan
from swerepo.render import TemplateStore
from swerepo.standard import CI_WORKFLOW

API, NIGHTLY, OLD = "services/api", "services/nightly", "services/old"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
OURS = ["docs", "ci", "deploy"]


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        f"{NIGHTLY}/go.mod": "module example.com/nightly\n\ngo 1.27\n",
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    apply(make_plan(root, only=OURS, projects=[API, NIGHTLY], charts={API: "service", NIGHTLY: "cron"}), root)
    commit(root, "set up")
    return root


def rule(root: Path, name: str):
    """The rule's test as a module that reads `root`, where SeamSpec keeps it once locked."""
    path = root / ".seamspec/tests" / f"test_{name.replace('-', '_')}.py"
    make(root, {path.relative_to(root).as_posix(): TemplateStore().get(ssc.HYGIENE[name].template).render({})})
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[path.stem] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


# --- service-boundaries ---------------------------------------------------------------------------------------------


def test_the_rule_reads_as_swerepo_does():
    """The bundled test carries swerepo/boundaries.py's code, so `check` and the locked rule always agree."""
    code = TemplateStore().get("seamspec/hygiene-service-boundaries@1").render({})
    own = Path(boundaries.__file__).read_text()
    assert own[own.index("MANIFESTS = (") :].rstrip("\n") in code


WORKSPACE = '[tool.uv.workspace]\nmembers = ["services/*"]\n'


@pytest.mark.parametrize(("files", "at_root"), [
    ({}, False),
    ({"pyproject.toml": WORKSPACE}, False),  # review P13-F04
    ({"pyproject.toml": "[tool.ruff]\n"}, False),
    ({"package.json": "{}\n"}, False),
    ({"pyproject.toml": WORKSPACE + PYPROJECT.format("root")}, True),
    ({"pyproject.toml": '[tool.poetry]\nname = "root"\n'}, True),
    ({"requirements.txt": "requests\n"}, True),
    ({"setup.py": "from setuptools import setup\nsetup()\n"}, True),
    ({"go.mod": "module example.com/root\n"}, True),
    ({"Cargo.toml": '[workspace]\nmembers = ["services/api"]\n'}, False),
    ({"Cargo.toml": '[workspace]\nmembers = ["services/*"]\n'}, True),  # a member nobody listed
    ({"Cargo.toml": '[package]\nname = "root"\n'}, True),
])  # fmt: skip
def test_when_the_root_holds_a_project(tmp_path: Path, files, at_root):
    """`check`, `init` and both rules count the root the same way."""
    crate = '[package]\nname = "{}"\n'
    root = make(git_init(tmp_path / "ws"), {
        f"{API}/Cargo.toml": crate.format("api"), f"{OLD}/Cargo.toml": crate.format("old"), **files,
        ".seamspec/config.toml": "",
    })  # fmt: skip
    assert deploy.root_is_project(root, [API], list_files(root)) is at_root
    for name in ("service-boundaries", "charts"):
        assert (rule(root, name)._root_project(root, [API]) is not None) is at_root, name


def test_the_rule_itself_counts_a_workspace_manifest_as_no_project(tmp_path: Path):
    """A service that installs from the workspace's root uses no other project."""
    root = make(git_init(tmp_path / "ws"), {
        "pyproject.toml": WORKSPACE, "tools/__init__.py": "", ".seamspec/config.toml": "",
        ".swerepo.toml": f'standard = 1\n[projects]\nlisted = ["{API}"]\n',
        f"{API}/pyproject.toml": PYPROJECT.format("api") + '[tool.pytest.ini_options]\npythonpath = ["../../tools"]\n',
    })  # fmt: skip
    commit(root, "a workspace")
    assert rule(root, "service-boundaries")._crossings(root) == []


def test_boundaries_pass_and_fail(shop: Path):
    module = rule(shop, "service-boundaries")
    assert module._crossings(shop) == []
    make(shop, {f"{API}/requirements.txt": "-e ../nightly\n"})
    commit(shop, "uses nightly")
    assert module._crossings(shop) == [f"{API} uses {NIGHTLY} ({API}/requirements.txt)"]
    # a copy of the staged tree has no .git (SeamSpec's commit hook)
    (shop / ".git").rename(shop.parent / "git")
    assert len(module._crossings(shop)) == 1


# --- charts ---------------------------------------------------------------------------------------------------------


def test_the_charts_rule_reads_as_swerepo_does():
    code = TemplateStore().get("seamspec/hygiene-charts@1").render({})
    own = Path(chartrule.__file__).read_text()
    assert own[own.index("WORKFLOW = ") :].rstrip("\n") in code


def test_charts_passes_on_what_swerepo_writes(shop: Path):
    assert rule(shop, "charts")._problems(shop) == []


def weaken(old: str, new: str):
    return lambda job: job.replace(old, new, 1)


def around_the_loop(before: str, after: str, then: str = ""):
    """The job with a line before its loop over the charts, and one after it."""
    start, end = "          while read -r chart kind enforce files; do\n", '          done <<< "$CHARTS"\n'
    lead = "".join(f"          {line}\n" for line in (before, then) if line)
    tail = f"          {after}\n" if after else ""
    return lambda job: job.replace(start, lead + start, 1).replace(end, end + tail, 1)


@pytest.mark.parametrize(("change", "says"), [
    (weaken('|| report "kube-linter finds', "|| true  # report \"kube-linter finds"), "kube-linter lint is gone"),
    (weaken("helm lint --strict --kube", "helm lint --kube"), "helm lint --strict is gone"),
    (weaken("kubeconform -strict", "kubeconform"), "kubeconform -strict is gone"),
    (weaken("|| valid=0", "|| true"), "kubeconform -strict is gone"),
    (weaken('exit "$failed"', "exit 0"), "doesn't end with its result"),
    (weaken("          failed=0\n", "          failed=0\n          exit 0\n"), "doesn't end with its result"),
    (weaken("failed=1", "failed=0"), "the script lost `failed=1`"),
    (weaken("set -euo pipefail", "set +e"), "set +e"),
    (weaken("    timeout-minutes: 15", "    continue-on-error: true\n    timeout-minutes: 15"), "allowed to fail"),
    (weaken("    timeout-minutes: 15", "    if: false\n    timeout-minutes: 15"), "switched off"),
    (weaken("check every chart\n", "check every chart\n        if: false\n"), "switched off"),
    (weaken("check every chart\n", "check every chart\n        shell: bash {0}\n"), "another shell"),
    (weaken(f"            {API}/chart service enforce\n", ""), "isn't checked"),
    (weaken(f"{API}/chart service enforce", f"{API}/chart service warn"), "isn't checked as recorded"),
    (weaken(f"{API}/chart service enforce", f"{API}/chart cron enforce"), "isn't checked as recorded"),
    (weaken('[ "$kind" != cron ] || probes=', "probes="), "more than scheduled jobs"),
    (weaken("$files; do", "; do"), "the script lost"),
    (weaken("check every chart\n        env:", "check every chart\n        environment:"), None),
    # every line is still there, but the loop doesn't run, runs over something else, or its failures go nowhere
    # (Copilot on PR #64)
    (around_the_loop("if false; then", "fi"), "doesn't always run"),
    (around_the_loop("if false", "fi", then="then"), "doesn't always run"),
    (around_the_loop("if true; then :; else", "fi"), "doesn't always run"),
    (around_the_loop("if true; then :; fi; if false; then", "fi"), "doesn't always run"),
    (around_the_loop('if false && echo "; fi"; then', "fi"), "doesn't always run"),
    (around_the_loop("while false; do", "done"), "doesn't always run"),
    (around_the_loop("later() {", "}"), "doesn't always run"),
    (around_the_loop("(", ")"), "doesn't always run"),
    (around_the_loop(": '", "'"), "doesn't always run"),
    (around_the_loop("cat <<'EOF'", "EOF"), "doesn't always run"),
    (around_the_loop("false &&", ""), "doesn't always run"),
    (around_the_loop('CHARTS=""', ""), "changes what the loop checks"),
    (around_the_loop("unset CHARTS", ""), "changes what the loop checks"),
    (around_the_loop("read -r CHARTS < /dev/null", ""), "changes what the loop checks"),
    (around_the_loop("", "failed=0"), "changes what the loop checks"),
    (around_the_loop("exec true", ""), "leaves something unchecked"),
    (around_the_loop("trap 'exit 0' EXIT", ""), "the script has `trap"),
    (around_the_loop("set -n", ""), "runs nothing"),
    (around_the_loop("check() { :; }", ""), "replaces a command"),
    (around_the_loop("kube-linter() { :; }", ""), "replaces a command"),
    (weaken('            [ -n "$chart" ] ||', '            continue\n            [ -n "$chart" ] ||'),
     "leaves something unchecked"),
    (weaken('            [ -n "$chart" ] ||', '            enforce=warn\n            [ -n "$chart" ] ||'),
     "changes what the loop checks"),
    (weaken("            shift\n", "            shift\n            return 0\n"), "leaves something unchecked"),
    (weaken('            wrong="$(jq', '            valid=1\n            wrong="$(jq'), "changes what the loop checks"),
    (weaken('              report "kubeconform fails', '              echo "kubeconform fails'), "reports nothing"),
    (weaken('              report "Helm can', '              echo "Helm can'), "reports nothing"),
    # the team's own additions beside the checks are fine
    (around_the_loop('echo "$CHARTS" | wc -l', 'if [ "$failed" = 1 ]; then\n            ls\n          fi'), None),
    (around_the_loop("ours() {\n            [ -d x ] || return 0\n            ls x\n          }", "ours"), None),
    (weaken("            check values.yaml\n", '            ls "$chart"\n            check values.yaml\n'), None),
])  # fmt: skip
def test_a_weakened_job_fails(shop: Path, change, says):
    module, text = rule(shop, "charts"), (shop / CI_WORKFLOW).read_text()
    job = re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]
    changed = change(job)
    assert changed != job
    problems = module._workflow_problems(text.replace(job, changed), module._expected(shop))
    assert any(says in p for p in problems) if says else problems == [], problems


def test_the_job_gone_or_not_needed(shop: Path):
    module, text = rule(shop, "charts"), (shop / CI_WORKFLOW).read_text()
    expected = module._expected(shop)
    job = re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]
    assert module._workflow_problems(text.replace(job, ""), expected) == ["no charts job"]
    needs = re.search(r"needs: \[(.*charts.*)\]", text)[1]
    without = ", ".join(name for name in needs.split(", ") if name != "charts")
    assert module._workflow_problems(text.replace(needs, without), expected) == ["ci-ok doesn't need charts"]
    newer = re.sub(r"(uses: actions/checkout@)\w+  # \S+", rf"\g<1>{'a' * 40}  # v9.0.0", text)
    assert newer != text and module._workflow_problems(newer, expected) == []


def test_the_record_and_the_linter_file(shop: Path):
    module, state = rule(shop, "charts"), shop / ".swerepo.toml"
    text = state.read_text()
    state.write_text(text.replace("enforce = true", "enforce = false", 1))
    assert module._problems(shop) == [f"{API}: enforce isn't true"]
    state.write_text(text.replace(f'"{API}", "{NIGHTLY}"', f'"{API}", "{NIGHTLY}", "{OLD}"', 1))
    assert module._problems(shop) == [f"{OLD}: neither a chart nor recorded as not deployed"]
    state.write_text(text)
    linter = shop / deploy.KUBE_LINTER
    linter.write_text(linter.read_text().replace("  include:", "  exclude: [run-as-non-root]\n  include:"))
    assert module._problems(shop) == [f"{deploy.KUBE_LINTER} has `exclude`"]
    linter.unlink()
    assert module._problems(shop) == [f"{deploy.KUBE_LINTER} is missing"]


# --- proposed only where they pass ----------------------------------------------------------------------------------


def proposed(root: Path, **options) -> set[str]:
    """What a run proposes, and `check` names as not proposed yet: always the same."""
    plan = make_plan(root, **{"only": ["seamspec"], **options})
    found = {f.item.removeprefix("seamspec.hygiene.") for f in run_check(root).findings
             if f.item.startswith("seamspec.hygiene.") and "not proposed yet" in f.message}  # fmt: skip
    if "seamspec" in (root / ".swerepo.toml").read_text().split("\n[")[0]:
        assert found == set(plan.seamspec_propose), found
    return set(plan.seamspec_propose)


@pytest.fixture
def fake(tmp_path: Path, monkeypatch) -> FakeSeamspec:
    return FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)


def edit(root: Path, path: str, old: str, new: str) -> None:
    text = (root / path).read_text()
    assert old in text
    (root / path).write_text(text.replace(old, new, 1))


def test_both_are_proposed_for_services_with_charts(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    assert {"service-boundaries", "charts"} <= proposed(shop)


@pytest.mark.parametrize(("path", "old", "new"), [
    (".swerepo.toml", "enforce = true", "enforce = false"),
    (".swerepo.toml", f'[deploy.charts."{NIGHTLY}"]\npath = "{NIGHTLY}/chart"\nkind = "cron"\nenforce = true\n', ""),
    (CI_WORKFLOW, f"{API}/chart service enforce", f"{API}/chart service warn"),
    (deploy.KUBE_LINTER, "    - run-as-non-root\n", ""),
    (CI_WORKFLOW, ", charts", ""),  # ci-ok doesn't wait for it any more
    (CI_WORKFLOW, "helm lint --strict --kube", "helm lint --kube"),
])  # fmt: skip
def test_charts_waits_until_every_chart_enforces(shop: Path, fake: FakeSeamspec, path, old, new):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    edit(shop, path, old, new)
    assert "charts" not in proposed(shop)


def test_an_edit_the_charts_rule_allows_doesnt_stop_it(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    edit(shop, deploy.KUBE_LINTER, "    - run-as-non-root\n", "    - run-as-non-root\n    - no-read-only-root-fs\n")
    assert "charts" in proposed(shop)


@pytest.mark.parametrize("theirs", ["checks:\n  exclude:\n    - run-as-non-root\n", None])
def test_charts_waits_for_settings_that_pass_whoever_wrote_them(tmp_path: Path, fake: FakeSeamspec, theirs):
    """A kube-linter.yaml from before SWERepo is kept, and one gone with its record isn't there (review P13-F02)."""
    root = make(git_init(tmp_path / "old"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
        **({deploy.KUBE_LINTER: theirs} if theirs else {}),
    })  # fmt: skip
    plan = make_plan(root, only=["ci", "deploy", "seamspec"], projects=[API], charts={API: "service"})
    assert ("charts" in plan.seamspec_propose) is (theirs is None)
    apply(plan, root)
    if theirs is None:
        (root / deploy.KUBE_LINTER).unlink()
    assert "charts" not in proposed(root)


def test_boundaries_wait_while_a_project_uses_another(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    make(shop, {f"{API}/requirements.txt": "-e ../nightly\n"})
    assert "service-boundaries" not in proposed(shop)


def test_a_repository_with_one_project_hears_of_neither(tmp_path: Path, fake: FakeSeamspec):
    root = make(git_init(tmp_path / "one"), {
        "pyproject.toml": PYPROJECT.format("one"),
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    apply(make_plan(root, only=["docs", "ci"]), root)
    assert proposed(root) == {"adr-index", "changelog", "ci-tests"}


def test_the_first_run_proposes_what_it_writes(tmp_path: Path, fake: FakeSeamspec):
    """`init` with services and charts at once: the job and the charts are only in the plan so far."""
    root = make(git_init(tmp_path / "new"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"), f"{NIGHTLY}/go.mod": "module example.com/nightly\n",
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    plan = make_plan(root, only=[*OURS, "seamspec"], projects=[API, NIGHTLY], charts={API: "service"})
    assert {"service-boundaries", "charts"} <= set(plan.seamspec_propose)
    apply(plan, root)
    assert rule(root, "charts")._problems(root) == []


def test_a_locked_one_is_only_reported(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    origin = {"type": "manual", "text": "", "ref": ssc.HYGIENE["charts"].origin_ref}
    locked = {"id": "inv_0000abcd", "status": "LOCKED", "title": "t", "origin": origin}
    make(shop, {".seamspec/invariants/inv_0000abcd.json": json.dumps(locked)})
    assert "charts" not in proposed(shop)
    found = {f.item: f for f in run_check(shop).findings}
    assert found["seamspec.hygiene.charts"].status == OK
    assert found["seamspec.hygiene.service-boundaries"].status == MISSING
    assert not found["seamspec.hygiene.service-boundaries"].blocking
