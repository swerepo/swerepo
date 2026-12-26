"""Phase 13, changes D.8 and E.1 (ADR-20261223-8c26): stored state in a chart, or a check opted out of, needs an ADR;
and `swerepo add service` says whether the new service is deployed."""

import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import cli, deploy, prrules, start
from swerepo.check import MISSING, OK, run_check
from swerepo.cli import app
from swerepo.init import apply, make_plan
from swerepo.state import State

API, WEB = "services/api", "services/web"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
PVC = "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: data}\n"
OPT_OUT = 'metadata:\n  annotations:\n    ignore-check.kube-linter.io/no-liveness-probe: "runs once"\n'
LINTER = deploy.KUBE_LINTER


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """Two deployed services with service docs, on a branch `feature` off a committed `main`."""
    root = make(git_init(tmp_path / "shop"), {f"{s}/pyproject.toml": PYPROJECT.format(s[9:]) for s in (API, WEB)})
    apply(make_plan(root, only=["docs", "ci", "deploy"], projects=[API, WEB], service_docs=True,
                    charts={API: "service", WEB: "service"}), root)  # fmt: skip
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    return root


def pr(root: Path) -> dict:
    report = run_check(root, only=["docs"], base="main")
    return {f.item: f for f in report.findings if f.item.startswith("pr.deploy")}


def edit(root: Path, path: str, old: str, new: str) -> None:
    text = (root / path).read_text()
    assert old in text
    (root / path).write_text(text.replace(old, new, 1))


# --- what needs an ADR --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("files", "says"), [
    ({"templates/data.yaml": PVC}, "a PersistentVolumeClaim"),
    ({"templates/db.yaml": 'kind: "StatefulSet"\n'}, "a StatefulSet"),
    ({"templates/db.yaml": "spec:\n  volumeClaimTemplates:\n    - metadata: {name: x}\n"}, "volumeClaimTemplates"),
    ({"templates/prometheus.yaml": "spec:\n  storage:\n    volumeClaimTemplate:\n      spec: {}\n"},
     "volumeClaimTemplate"),
    ({"values-prod.yaml": "extraVolumes:\n  - name: data\n    persistentVolumeClaim:\n      claimName: data\n"},
     "persistentVolumeClaim"),
    ({"values-prod.yaml": "persistence.enabled: true\n"}, "persistence.enabled turned on"),
    ({"charts/postgres/templates/db.yaml": "kind: StatefulSet\n"}, "a StatefulSet"),
    ({"values-prod.yaml": "postgres:\n  primary:\n    persistence:\n      size: 1Gi\n      enabled: true\n"},
     "postgres.primary.persistence.enabled turned on"),
    ({"values-prod.yaml": "persistence: {size: 1Gi, enabled: true}\n"}, "persistence.enabled turned on"),
    ({"templates/job.yaml": OPT_OUT}, "ignore-check.kube-linter.io/no-liveness-probe"),
])  # fmt: skip
def test_new_state_or_an_opt_out_needs_an_adr(shop: Path, files, says):
    make(shop, {f"{API}/chart/{name}": text for name, text in files.items()})
    found = pr(shop)
    assert set(found) == {f"pr.deploy.{API}"}
    finding = found[f"pr.deploy.{API}"]
    assert finding.status == MISSING and finding.blocking and says in finding.message
    assert f"--scope {API}" in finding.fix
    # the other service's own ADR says nothing of this chart; its own does, and so does the root's
    make(shop, {f"{WEB}/docs/adr/ADR-20261224-aaaa-x.md": "# x\n"})
    assert pr(shop)[f"pr.deploy.{API}"].status == MISSING
    make(shop, {f"{API}/docs/adr/ADR-20261224-bbbb-x.md": "# x\n"})
    assert pr(shop)[f"pr.deploy.{API}"].status == OK
    (shop / API / "docs/adr/ADR-20261224-bbbb-x.md").unlink()
    make(shop, {"docs/adr/ADR-20261224-cccc-x.md": "# x\n"})
    assert pr(shop)[f"pr.deploy.{API}"].status == OK


@pytest.mark.parametrize("files", [
    {"templates/x.yaml": "# kind: StatefulSet\n{{/* kind: PersistentVolumeClaim\n*/}}\nkind: ConfigMap\n"},
    {"values-prod.yaml": "resources:\n  limits: {memory: 1Gi}\n"},
    {"values-prod.yaml": "persistence:\n  enabled: false\nmetrics:\n  enabled: true\n"},
    {"values-prod.yaml": "persistence:\n  # enabled: true\n  size: 1Gi\n"},
    {"README.md": "kind: StatefulSet\n"},
])  # fmt: skip
def test_what_needs_none(shop: Path, files):
    make(shop, {f"{API}/chart/{name}": text for name, text in files.items()})
    assert pr(shop) == {}


def test_state_already_there_moved_or_taken_away(shop: Path):
    git(shop, "checkout", "-q", "main")
    make(
        shop,
        {f"{API}/chart/templates/data.yaml": PVC, f"{API}/chart/values-prod.yaml": "persistence: {enabled: true}\n"},
    )
    commit(shop, "with state")
    git(shop, "checkout", "-q", "-B", "feature")
    make(shop, {f"{API}/chart/templates/data.yaml": PVC + "spec: {}\n",
                f"{API}/chart/values-eu.yaml": "persistence:\n  enabled: true\n"})  # fmt: skip
    assert pr(shop) == {}
    (shop / f"{API}/chart/templates/data.yaml").rename(shop / f"{API}/chart/templates/volume.yaml")
    assert pr(shop) == {}
    # the whole chart moved, with its record
    (shop / "charts").mkdir()
    (shop / f"{API}/chart").rename(shop / "charts/api")
    edit(shop, ".swerepo.toml", f'path = "{API}/chart"', 'path = "charts/api"')
    assert pr(shop) == {}
    make(shop, {"charts/api/templates/second.yaml": PVC})
    assert pr(shop)[f"pr.deploy.{API}"].status == MISSING


def test_a_chart_two_services_share_needs_the_roots_adr(shop: Path):
    edit(shop, ".swerepo.toml", f'path = "{WEB}/chart"', f'path = "{API}/chart"')
    commit(shop, "one chart")
    git(shop, "branch", "-f", "main")
    make(shop, {f"{API}/chart/templates/data.yaml": PVC, f"{API}/docs/adr/ADR-20261224-bbbb-x.md": "# x\n"})
    found = pr(shop)
    assert [f.status for f in found.values()] == [MISSING]
    make(shop, {"docs/adr/ADR-20261224-cccc-x.md": "# x\n"})
    assert [f.status for f in pr(shop).values()] == [OK]


def test_values_kept_outside_the_chart_count(shop: Path):
    edit(shop, ".swerepo.toml", f'path = "{API}/chart"\n', f'path = "{API}/chart"\nvalues = ["env/prod.yaml"]\n')
    make(shop, {"env/prod.yaml": "a: 1\n"})
    commit(shop, "values")
    git(shop, "branch", "-f", "main")
    make(shop, {"env/prod.yaml": "db:\n  persistence:\n    enabled: true\n"})
    assert "db.persistence.enabled" in pr(shop)[f"pr.deploy.{API}"].message


def _values(root: Path, project: str, *names: str) -> None:
    path = f'path = "{project}/chart"\n'
    edit(root, ".swerepo.toml", path, f"{path}values = [{', '.join(repr(n) for n in names)}]\n")


def _to_main(root: Path) -> None:
    commit(root, "on main")
    git(root, "branch", "-f", "main")


def test_registering_a_values_file_that_was_there_counts(shop: Path):
    """Only `.swerepo.toml` changes, and the chart now keeps state (Copilot on PR #64)."""
    make(shop, {"env/prod.yaml": "persistence: {enabled: true}\n", "env/eu.yaml": "a: 1\n"})
    _to_main(shop)
    _values(shop, API, "env/eu.yaml")
    assert pr(shop) == {}
    edit(shop, ".swerepo.toml", "env/eu.yaml", "env/prod.yaml")
    found = pr(shop)[f"pr.deploy.{API}"]
    assert found.status == MISSING and "persistence.enabled turned on" in found.message


def test_a_values_file_recorded_before_and_moved_needs_none(shop: Path):
    make(shop, {"env/prod.yaml": "persistence: {enabled: true}\n"})
    _values(shop, API, "env/prod.yaml")
    _to_main(shop)
    (shop / "env").rename(shop / "environments")
    edit(shop, ".swerepo.toml", "env/prod.yaml", "environments/prod.yaml")
    assert pr(shop) == {}


def test_taking_over_anothers_chart_compares_that_chart(shop: Path):
    """The web's own chart kept state, which says nothing of the API's when it moves there."""
    make(shop, {f"{WEB}/chart/templates/data.yaml": PVC})
    _to_main(shop)
    edit(shop, ".swerepo.toml", f'path = "{WEB}/chart"', f'path = "{API}/chart"')
    assert pr(shop) == {}
    make(shop, {f"{API}/chart/templates/data.yaml": PVC})
    assert [f.status for f in pr(shop).values()] == [MISSING]


def test_a_chart_of_its_own_split_from_a_shared_one_is_new(shop: Path):
    """The shared chart is still deployed, so its volume is not the new chart's (review P13-R02)."""
    make(shop, {f"{WEB}/chart/templates/data.yaml": PVC})
    edit(shop, ".swerepo.toml", f'path = "{API}/chart"', f'path = "{WEB}/chart"')
    _to_main(shop)
    edit(shop, ".swerepo.toml", f'path = "{WEB}/chart"', f'path = "{API}/chart"')
    assert pr(shop) == {}
    make(shop, {f"{API}/chart/templates/data.yaml": PVC})
    assert pr(shop)[f"pr.deploy.{API}"].status == MISSING


def _shared(root: Path, files: dict[str, str]) -> None:
    """On main, one chart at `deploy/all` for both services; on the branch, one each again, without it."""
    text = (root / ".swerepo.toml").read_text()
    make(root, {"deploy/all/Chart.yaml": "apiVersion: v2\nname: all\nversion: 1.0.0\n", **files})
    for project in (API, WEB):
        edit(root, ".swerepo.toml", f'path = "{project}/chart"', 'path = "deploy/all"')
    _to_main(root)
    git(root, "rm", "-rq", "deploy")
    (root / ".swerepo.toml").write_text(text)


def test_a_shared_charts_volume_accounts_for_one_of_the_charts_it_became(shop: Path):
    """One volume before, two after (review P13-R06)."""
    _shared(shop, {"deploy/all/templates/data.yaml": PVC})
    make(shop, {f"{API}/chart/templates/data.yaml": PVC})
    assert pr(shop) == {}
    make(shop, {f"{WEB}/chart/templates/data.yaml": PVC})
    assert [f.status for f in pr(shop).values()] == [MISSING]


def test_a_shared_charts_volumes_shared_out_need_none(shop: Path):
    """As many after as before, whichever chart each one went to."""
    _shared(shop, {"deploy/all/templates/api.yaml": PVC, "deploy/all/templates/web.yaml": PVC})
    make(shop, {f"{API}/chart/templates/data.yaml": PVC, f"{WEB}/chart/templates/data.yaml": PVC})
    assert pr(shop) == {}
    make(shop, {f"{WEB}/chart/templates/second.yaml": PVC})
    assert [f.status for f in pr(shop).values()] == [MISSING]


def test_a_values_file_two_charts_share_counts_for_each(shop: Path):
    """An edit to it that turns nothing on needs no ADR, for either (review P13-R07)."""
    make(shop, {"env/prod.yaml": "logLevel: warn\npersistence:\n  enabled: true\n"})
    _values(shop, API, "env/prod.yaml")
    _values(shop, WEB, "env/prod.yaml")
    _to_main(shop)
    edit(shop, "env/prod.yaml", "warn", "info")
    assert pr(shop) == {}
    edit(shop, "env/prod.yaml", "info", "info\ncache.persistence.enabled: true")
    assert [f.status for f in pr(shop).values()] == [MISSING, MISSING]


def test_a_values_file_kept_by_both_charts_a_shared_one_became_counts_for_each(shop: Path):
    """The file stays where it was, used by both as before: only what was in the retired chart is shared out."""
    values = {"env/prod.yaml": "persistence:\n  enabled: true\n"}
    _values(shop, API, "env/prod.yaml")
    _values(shop, WEB, "env/prod.yaml")
    _shared(shop, values)
    assert pr(shop) == {}


def test_a_values_file_in_one_active_chart_counts_for_the_other_too(shop: Path):
    """What the chart it sits in accounts for is not taken from the other (Copilot on PR #67)."""
    make(shop, {f"{API}/chart/values-prod.yaml": "logLevel: warn\npersistence:\n  enabled: true\n"})
    _values(shop, WEB, f"{API}/chart/values-prod.yaml")
    _to_main(shop)
    edit(shop, f"{API}/chart/values-prod.yaml", "warn", "info")
    assert pr(shop) == {}


@pytest.mark.parametrize(("volumes", "needs"), [(2, []), (1, [MISSING])])
def test_a_shared_charts_volumes_go_with_both_its_renamed_services(shop: Path, volumes, needs):
    """Two volumes in one file, one to each chart: as many as before (Copilot on PR #67)."""
    second = PVC.replace("data", "more")
    _shared(shop, {"deploy/all/templates/data.yaml": "---\n".join([PVC, second][:volumes])})
    both = ("services/x", "services/y")
    for old, new, volume in zip((API, WEB), both, (PVC, second if volumes == 2 else PVC), strict=True):
        make(shop, {f"{old}/chart/templates/data.yaml": volume})
        git(shop, "mv", "-k", old, new)
    apply(
        make_plan(shop, only=["docs", "ci", "deploy"], projects=list(both), charts=dict.fromkeys(both, "service")), shop
    )
    assert [f.status for f in pr(shop).values()] == needs


def test_a_shared_charts_volume_files_go_with_its_renamed_services(shop: Path):
    """As above, with each volume in a file of its own."""
    _shared(shop, {"deploy/all/templates/api.yaml": PVC, "deploy/all/templates/web.yaml": PVC})
    both = ("services/x", "services/y")
    for old, new in zip((API, WEB), both, strict=True):
        make(shop, {f"{old}/chart/templates/{old[9:]}.yaml": PVC})
        git(shop, "mv", "-k", old, new)
    apply(
        make_plan(shop, only=["docs", "ci", "deploy"], projects=list(both), charts=dict.fromkeys(both, "service")), shop
    )
    assert pr(shop) == {}
    make(shop, {"services/y/chart/templates/third.yaml": PVC})
    assert [f.status for f in pr(shop).values()] == [MISSING]


def test_storage_a_shared_chart_turned_on_twice_accounts_for_one(shop: Path):
    """One chart's `persistence.enabled` counts once, in however many of its files (Copilot on PR #67)."""
    on = "persistence:\n  enabled: true\n"
    _shared(shop, {"deploy/all/values.yaml": on, "deploy/all/values-prod.yaml": on})
    make(shop, {f"{API}/chart/values-prod.yaml": on})
    assert pr(shop) == {}
    make(shop, {f"{WEB}/chart/values-prod.yaml": on})
    assert [f.status for f in pr(shop).values()] == [MISSING]


@pytest.mark.parametrize("held", [(1, 1), (2, 1), (1, 2), (1, 3)])
def test_retired_charts_account_for_as_much_as_they_held(tmp_path: Path, held):
    """Two retired charts, alike, and three renamed services with a volume each: three volumes before are enough, and
    two are one short, whichever chart held them (Copilot on PR #67)."""
    old, new = ("services/a", "services/b", "services/c"), ("services/x", "services/y", "services/z")
    root = make(git_init(tmp_path / "three"), {f"{s}/pyproject.toml": PYPROJECT.format(s[9:]) for s in old})
    apply(
        make_plan(root, only=["docs", "ci", "deploy"], projects=list(old), charts=dict.fromkeys(old, "service")), root
    )
    for project, count in (("services/a", held[0]), ("services/b", held[1])):
        make(root, {f"{project}/chart/templates/data.yaml": "---\n".join([PVC] * count)})
    edit(root, ".swerepo.toml", 'path = "services/c/chart"', 'path = "services/b/chart"')
    commit(root, "on main")
    git(root, "checkout", "-q", "-b", "feature")
    for before, now in zip(old, new, strict=True):
        make(root, {f"{before}/chart/templates/data.yaml": PVC})
        git(root, "mv", before, now)
    apply(
        make_plan(root, only=["docs", "ci", "deploy"], projects=list(new), charts=dict.fromkeys(new, "service")), root
    )
    assert [f.status for f in pr(root).values()] == ([] if sum(held) >= 3 else [MISSING])


def test_a_chart_moved_beside_its_values_file_needs_none(shop: Path):
    """The values file, now in the chart's folder, was there before (Copilot on PR #67)."""
    make(shop, {"env/prod.yaml": "persistence:\n  enabled: true\n"})
    _values(shop, API, "env/prod.yaml")
    _to_main(shop)
    for name in ("Chart.yaml", "templates", "values.yaml"):
        git(shop, "mv", f"{API}/chart/{name}", f"env/{name}")
    edit(shop, ".swerepo.toml", f'path = "{API}/chart"', 'path = "env"')
    assert pr(shop) == {}


@pytest.mark.parametrize(("needs", "held", "short"), [
    ({"x": 1, "y": 1, "z": 1}, {"a": 1, "b": 1, "c": 1}, 0),
    ({"x": 1, "y": 1, "z": 1}, {"a": 1, "b": 1}, 1),
    ({"x": 2, "y": 1}, {"a": 1, "b": 2}, 0),
    ({"y": 2, "x": 1}, {"a": 1, "b": 1, "c": 1}, 0),
    ({"y": 3}, {"a": 1, "b": 5, "c": 1}, 1),
])  # fmt: skip
def test_what_retired_charts_held_is_given_out_as_well_as_it_can_be(needs, held, short):
    """x may have been a or b; y and z, a or c: x takes b, whoever asks first (Copilot on PR #67)."""
    sources = {"x": ["a", "b"], "y": ["a", "c"], "z": ["a", "c"]}
    assert len(prrules._unaccounted(needs, sources, held)) == short


def test_a_shared_chart_renamed_with_both_its_services_accounts_for_one(shop: Path):
    """As above, with both services under other names (review P13-R06)."""
    _shared(shop, {"deploy/all/templates/data.yaml": PVC})
    both = ("services/x", "services/y")
    for old, new in zip((API, WEB), both, strict=True):
        make(shop, {f"{old}/chart/templates/data.yaml": PVC})
        git(shop, "mv", "-k", old, new)
        assert not (shop / old / "chart/Chart.yaml").exists()
    apply(
        make_plan(shop, only=["docs", "ci", "deploy"], projects=list(both), charts=dict.fromkeys(both, "service")), shop
    )
    assert [f.status for f in pr(shop).values()] == [MISSING]


BILLING = "services/billing"


def _renamed(root: Path, *, state: bool = True) -> None:
    """`services/api`, its chart keeping state or not, renamed to `services/billing` on the branch."""
    kept = {f"{API}/chart/templates/data.yaml": PVC, f"{API}/chart/values-prod.yaml": "persistence:\n  enabled: true\n"}
    make(root, kept if state else {})
    _to_main(root)
    git(root, "mv", API, BILLING)
    apply(make_plan(root, only=["docs", "ci", "deploy"], projects=[BILLING, WEB], charts={BILLING: "service"}), root)


def test_a_service_renamed_with_its_chart_needs_none(shop: Path):
    """Its chart sits in its folder and moves with it (review P13-R02)."""
    _renamed(shop)
    assert API not in State.load(shop).charts and BILLING in State.load(shop).charts
    assert pr(shop) == {}
    edit(shop, f"{BILLING}/chart/values-prod.yaml", "persistence:", "logLevel: info\npersistence:")
    assert pr(shop) == {}
    make(shop, {f"{BILLING}/chart/templates/second.yaml": PVC})
    assert pr(shop)[f"pr.deploy.{BILLING}"].status == MISSING


def test_a_renamed_services_values_outside_its_chart_count_as_before(shop: Path):
    make(shop, {"env/prod.yaml": "persistence: {enabled: true}\n"})
    _values(shop, API, "env/prod.yaml")
    _renamed(shop, state=False)
    _values(shop, BILLING, "env/prod.yaml")
    assert pr(shop) == {}


def test_new_state_in_a_renamed_service_counts(shop: Path):
    _renamed(shop, state=False)
    assert pr(shop) == {}
    make(shop, {f"{BILLING}/chart/templates/data.yaml": PVC})
    assert pr(shop)[f"pr.deploy.{BILLING}"].status == MISSING


def test_a_copy_of_a_chart_still_there_is_new(shop: Path):
    """The old chart is no longer recorded, but its folder stays: what it keeps wasn't moved."""
    _renamed(shop)
    make(shop, {f"{API}/chart/Chart.yaml": "name: api\n", f"{API}/chart/templates/data.yaml": PVC})
    assert pr(shop)[f"pr.deploy.{BILLING}"].status == MISSING


def test_one_retired_chart_accounts_for_one_new_one(shop: Path):
    _renamed(shop)
    other = "services/ledger"
    make(shop, {f"{other}/pyproject.toml": PYPROJECT.format("ledger"), f"{other}/chart/templates/data.yaml": PVC})
    make(shop, {f"{other}/chart/Chart.yaml": "apiVersion: v2\nname: ledger\nversion: 0.1.0\n"})
    apply(
        make_plan(shop, only=["docs", "ci", "deploy"], projects=[BILLING, WEB, other], charts={other: "service"}), shop
    )
    assert [f.status for f in pr(shop).values()] == [MISSING]


def test_adopting_a_chart_that_keeps_state_already_needs_none(tmp_path: Path):
    chart = {"chart/Chart.yaml": "name: x\n", "chart/values.yaml": "a: 1\n", "chart/templates/data.yaml": PVC}
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one"), **chart})
    apply(make_plan(root, only=["docs", "ci"]), root)
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    apply(make_plan(root, only=["deploy"]), root)
    assert State.load(root).charts["."].path == "chart" and pr(root) == {}


def test_a_kube_linter_file_from_before_swerepo_counts_too(tmp_path: Path):
    """It is kept without a record, and still says what every chart must have (Copilot on PR #64)."""
    theirs = "checks:\n  include:\n    - run-as-non-root\n    - no-read-only-root-fs\n"
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one"), LINTER: theirs})
    apply(make_plan(root, only=["docs", "ci", "deploy"], charts={".": "service"}), root)
    assert LINTER not in State.load(root).files()
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    make(root, {"README.md": "# one\n"})
    assert pr(root) == {}
    edit(root, LINTER, "    - run-as-non-root\n", "")
    assert pr(root)["pr.deploy.checks"].status == MISSING
    (root / LINTER).unlink()
    assert pr(root)["pr.deploy.checks"].status == MISSING


def test_a_kube_linter_file_that_comes_with_deploy_is_no_change(tmp_path: Path):
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one")})
    apply(make_plan(root, only=["docs", "ci"]), root)
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    make(root, {LINTER: "checks:\n  include:\n    - run-as-non-root\n"})
    apply(make_plan(root, only=["deploy"], charts={".": "service"}), root)
    assert LINTER not in State.load(root).files() and pr(root) == {}


def test_a_change_of_what_every_chart_must_have(shop: Path):
    edit(shop, LINTER, "    - run-as-non-root\n", "")
    assert pr(shop)["pr.deploy.checks"].status == MISSING
    make(shop, {f"{API}/docs/adr/ADR-20261224-bbbb-x.md": "# x\n"})
    assert pr(shop)["pr.deploy.checks"].status == MISSING  # only the root's: it covers every chart
    make(shop, {"docs/adr/ADR-20261224-cccc-x.md": "# x\n"})
    assert pr(shop)["pr.deploy.checks"].status == OK


def test_setting_deploy_up_needs_no_adr_for_what_swerepo_writes(tmp_path: Path):
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one")})
    apply(make_plan(root, only=["docs", "ci"]), root)
    commit(root, "set up")
    git(root, "checkout", "-q", "-b", "feature")
    apply(make_plan(root, only=["deploy"], charts={".": "service"}), root)
    assert pr(root) == {}
    make(root, {"chart/templates/data.yaml": PVC})
    assert pr(root)["pr.deploy"].status == MISSING


# --- add service --------------------------------------------------------------------------------------------------


@pytest.fixture
def fake_uv(monkeypatch):
    """`uv init` without uv: the files a started Python service has."""

    def run(path: Path, step) -> start.Started:
        folder = path / step.start.folder
        name = step.start.folder.rsplit("/", 1)[-1]
        make(folder, {"pyproject.toml": PYPROJECT.format(name), "main.py": "print()\n"})
        return start.Started(step, [f"{step.start.folder}/pyproject.toml"])

    monkeypatch.setattr(cli.starting, "run", run)
    return run


def add(root: Path, *args: str, given: str | None = None):
    return CliRunner().invoke(app, ["add", "service", "billing", "--lang", "python", *args, "--path", str(root)],
                              input=given)  # fmt: skip


def table(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text())["deploy"]


@pytest.mark.parametrize(("args", "charts", "not_deployed"), [
    (["--chart", "service"], {"path": "services/billing/chart", "kind": "service", "enforce": True}, False),
    (["--chart", "cron"], {"path": "services/billing/chart", "kind": "cron", "enforce": True}, False),
    (["--chart", "none"], None, True),
    ([], None, False),
])  # fmt: skip
def test_adding_a_service(shop: Path, fake_uv, args, charts, not_deployed):
    done = add(shop, *args, "--yes")
    assert done.exit_code == 0, done.output
    record = table(shop)
    assert record["charts"].get("services/billing") == charts
    assert ("services/billing" in record.get("not_deployed", [])) is not_deployed
    assert set(record["charts"]) >= {API, WEB}
    undecided = "say whether services/billing is deployed" in " ".join(done.output.split())
    assert undecided is (not args)
    workflow = (shop / ".github/workflows/swerepo-ci.yml").read_text()
    assert ("services/billing/chart" in workflow) is (charts is not None)


def test_only_the_new_service_is_answered_for(shop: Path, fake_uv):
    """Another service nobody decided about stays that way: `--charts` on init would record it as not deployed."""
    text = (shop / ".swerepo.toml").read_text()
    head, rest = text.split(f'[deploy.charts."{WEB}"]')
    (shop / ".swerepo.toml").write_text(head + rest.partition("enforce = true\n")[2])
    commit(shop, "web undecided")
    assert add(shop, "--chart", "service", "--yes").exit_code == 0
    assert WEB not in table(shop)["charts"] and WEB not in table(shop).get("not_deployed", [])
    assert "services/billing" in State.load(shop).charts


def test_a_terminal_asks(shop: Path, fake_uv, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    done = add(shop, given="\ncron\n" + "y\n" * 6)
    assert "How does the new service run?" in done.output and "  cron     runs on a schedule" in done.output, (
        done.output
    )
    assert "  services/billing: service, cron or none (Enter = service): " in done.output
    assert table(shop)["charts"]["services/billing"]["kind"] == "cron", done.output


def test_wrong_chart(tmp_path: Path, shop: Path, fake_uv):
    done = add(shop, "--chart", "job", "--yes")
    assert done.exit_code == 2 and "one of service, cron, none" in done.output
    bare = make(git_init(tmp_path / "bare"), {f"{API}/pyproject.toml": PYPROJECT.format("api")})
    apply(make_plan(bare, only=["ci"], projects=[API]), bare)
    commit(bare, "set up")
    done = add(bare, "--chart", "service", "--yes")
    assert done.exit_code == 2 and "needs the deploy component" in done.output
    assert not (bare / "services/billing").exists()
