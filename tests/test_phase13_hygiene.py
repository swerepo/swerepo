"""Phase 13's hygiene rules (ADR-20261223-8c26, changes B.4 and D.9): `service-boundaries` and `charts` pass on what
SWERepo writes, fail on what they guard, and are proposed only where they pass."""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make

from swerepo import boundaries, deploy
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OK, run_check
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


def test_charts_passes_on_what_swerepo_writes(shop: Path):
    assert rule(shop, "charts")._problems(shop) == []


def weaken(old: str, new: str):
    return lambda job: job.replace(old, new, 1)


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
])  # fmt: skip
def test_charts_waits_until_every_chart_enforces(shop: Path, fake: FakeSeamspec, path, old, new):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    edit(shop, path, old, new)
    assert "charts" not in proposed(shop)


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
