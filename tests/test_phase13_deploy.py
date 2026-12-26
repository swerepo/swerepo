"""Phase 13, change D (ADR-20261223-8c26): the opt-in `deploy` component: what is deployed with Helm, existing charts
adopted, starter charts, and what `check` says."""

import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import cli, deploy, github, init, start
from swerepo.check import MISSING, OK, UsageError, run_check
from swerepo.cli import app
from swerepo.fingerprint import fingerprint
from swerepo.init import ADOPT, CREATE, InitError, apply, make_plan, resolve_components
from swerepo.render import TemplateStore, parse_id
from swerepo.standard import DEFAULT_COMPONENTS
from swerepo.state import Chart, Record, State, StateError

API, NIGHTLY, COMMON = "services/api", "services/nightly", "packages/common"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
CHART = "apiVersion: v2\nname: {}\nversion: 1.0.0\n"
HEAD = 'standard = 1\nswerepo = "0.5.1"\n'


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        f"{NIGHTLY}/go.mod": "module example.com/nightly\n\ngo 1.27\n",
        f"{COMMON}/pyproject.toml": PYPROJECT.format("common"),
    })  # fmt: skip
    apply(make_plan(root, only=["ci"], projects=[API, NIGHTLY], shared=[COMMON]), root)
    commit(root, "set up")
    return root


def run(root: Path, *args: str, given: str | None = None, command: str = "init"):
    return CliRunner().invoke(app, [command, *args, "--path", str(root)], input=given)


def table(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text()).get("deploy", {})


def findings(root: Path, **options) -> dict:
    return {f.item: f for f in run_check(root, **options).findings}


def older(root: Path, path: str, template: str) -> None:
    """`path`'s SWERepo block as an older template wrote it, with its record."""
    state, store = State.load(root), TemplateStore()
    record = state.blocks()[path]
    old = store.get(template).render(record.inputs or {})
    text = (root / path).read_text()
    assert store.get(record.template).render(record.inputs or {}).strip() in text
    (root / path).write_text(text.replace(store.get(record.template).render(record.inputs or {}).strip(), old.strip()))
    state.set_block(path, Record(template, fingerprint(old), fingerprint(old), record.inputs))
    state.save(root)


def notes(plan) -> str:
    return "\n".join(a.note for a in plan.actions if a.component == "deploy")


# --- opt-in -------------------------------------------------------------------------------------------------------


def test_a_repository_without_deploy_hears_nothing_of_it(shop: Path):
    make(shop, {"charts/api/Chart.yaml": CHART.format("api")})
    plan = make_plan(shop)
    assert "deploy" not in plan.components and not [a for a in plan.actions if a.component == "deploy"]
    assert plan.components == [c for c in DEFAULT_COMPONENTS if c in plan.components]
    assert not [item for item in findings(shop) if item.startswith("deploy")]  # not even "not chosen"
    assert "deploy" not in run(shop, "--dry-run").output


def test_what_selects_it():
    assert "deploy" not in resolve_components(None) and "deploy" in resolve_components(None, (), ["deploy"])
    assert resolve_components(["deploy", "ci"]) == ["ci", "deploy"]
    assert "deploy" not in resolve_components(None, ["deploy"], ["deploy"])


def test_charts_turns_it_on_and_records_the_rest(shop: Path):
    plan = make_plan(shop, only=["deploy"], charts={API: "service"})
    assert "recorded as not deployed: services/nightly" in notes(plan)
    apply(plan, shop)
    assert table(shop) == {
        "not_deployed": [NIGHTLY],
        "charts": {API: {"path": f"{API}/chart", "kind": "service", "enforce": True}},
    }
    assert "deploy" in State.load(shop).components
    assert not make_plan(shop, only=["deploy"]).changes  # a second run has nothing to do
    assert "deploy" in make_plan(shop).components  # recorded: part of a plain init from now on
    # a project named later moves out of not_deployed; the other's chart stays
    apply(make_plan(shop, only=["deploy"], charts={NIGHTLY: "cron"}), shop)
    assert table(shop)["not_deployed"] == [] and set(table(shop)["charts"]) == {API, NIGHTLY}
    # and a kind can change
    apply(make_plan(shop, only=["deploy"], charts={NIGHTLY: "service"}), shop)
    assert table(shop)["charts"][NIGHTLY]["kind"] == "service"


@pytest.mark.parametrize(("args", "says"), [
    (["--only", "deploy", "--no-ci"], "needs the ci component"),
    (["--charts", API, "--no-deploy"], "--no-deploy skips"),
    (["--charts", COMMON], "is a shared package"),
    (["--charts", "services/web"], "isn't a listed project"),
    (["--charts", "."], "the root has no project of its own"),
    (["--charts", f"{API}=job"], "one of service or cron"),
    (["--charts", f"{API},{API}=cron"], "twice"),
    (["--charts", ""], "names the projects to deploy"),
    (["--charts", "../elsewhere"], "a folder inside the repository"),
])  # fmt: skip
def test_wrong_usage(shop: Path, args, says):
    done = run(shop, *args, "--yes")
    assert done.exit_code == 2 and says in done.output, done.output
    assert not table(shop)


def test_it_needs_ci_and_a_plain_init_without_ci_leaves_it_out(tmp_path: Path, shop: Path):
    bare = make(git_init(tmp_path / "bare"), {"pyproject.toml": PYPROJECT.format("bare")})
    with pytest.raises(UsageError, match="needs the ci component"):
        make_plan(bare, only=["deploy"], charts={".": "service"})
    apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    plan = make_plan(shop, skip=["ci"])
    assert "deploy" not in plan.components and "left out" in notes(plan)


# --- the starter charts -------------------------------------------------------------------------------------------


def test_a_starter_chart_for_a_service_and_for_a_scheduled_job(shop: Path):
    done = run(shop, "--only", "deploy", "--charts", f"{API},{NIGHTLY}=cron", "--yes")
    assert done.exit_code == 0, done.output
    assert "change me" in done.output and f"{API}/chart/values.yaml, {NIGHTLY}/chart/values.yaml" in done.output
    assert "(the image, a service's port and health paths, a scheduled job's schedule)" in done.output
    files = {p.relative_to(shop).as_posix() for p in shop.rglob("chart/**/*") if p.is_file()}
    assert files == {
        *(f"{API}/chart/{f}" for f in ("Chart.yaml", "values.yaml", "templates/deployment.yaml",
                                       "templates/service.yaml")),
        *(f"{NIGHTLY}/chart/{f}" for f in ("Chart.yaml", "values.yaml", "templates/cronjob.yaml")),
    }  # fmt: skip
    values, workload = (shop / f"{API}/chart/values.yaml").read_text(), "templates/deployment.yaml"
    assert "registry.example.com/api" in values and 'serviceName: "api"' in values and "@@" not in values
    assert all(x in values for x in ("cpu: 100m", "memory: 128Mi", "cpu: 500m", "memory: 256Mi", "sizeLimit: 64Mi"))
    text = (shop / f"{API}/chart/{workload}").read_text()
    for line in ("runAsNonRoot: true", "readOnlyRootFilesystem: true", "allowPrivilegeEscalation: false",
                 'drop: ["ALL"]', "type: RuntimeDefault", "automountServiceAccountToken: false"):  # fmt: skip
        assert line in text and line in (shop / f"{NIGHTLY}/chart/templates/cronjob.yaml").read_text()
    job = (shop / f"{NIGHTLY}/chart/templates/cronjob.yaml").read_text()
    assert "restartPolicy: OnFailure" in job and "concurrencyPolicy: Forbid" in job and "Probe" not in job
    found = findings(shop, only=["deploy"])
    assert {found[f"deploy.chart.{p}"].status for p in (API, NIGHTLY)} == {OK}
    assert "deploy.undecided" not in found and "deploy.enforce" not in found


def test_the_starter_is_the_teams_once_written(shop: Path):
    apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    values = shop / f"{API}/chart/values.yaml"
    values.write_text("mine: true\n")
    (shop / f"{API}/chart/templates/service.yaml").unlink()  # a team may drop a file it doesn't need
    assert not make_plan(shop, only=["deploy"]).changes
    assert not make_plan(shop, only=["deploy"], update=True).changes
    assert values.read_text() == "mine: true\n"


def test_the_root_and_two_services_of_one_name(tmp_path: Path):
    root = make(git_init(tmp_path / "Shop_App"), {
        "go.mod": "module example.com/Shop_App\n\ngo 1.27\n",
        "services/api/go.mod": "module example.com/api\n\ngo 1.27\n",
        "admin/api/go.mod": "module example.com/admin\n\ngo 1.27\n",
    })  # fmt: skip
    given = {".": "service", "services/api": "service", "admin/api": "cron"}
    apply(make_plan(root, only=["ci", "deploy"], projects=["services/api", "admin/api"], charts=given), root)
    assert "name: shop-app\n" in (root / "chart/Chart.yaml").read_text()
    assert 'serviceName: "Shop_App"' in (root / "chart/values.yaml").read_text()
    assert "name: admin-api\n" in (root / "admin/api/chart/Chart.yaml").read_text()
    assert findings(root, only=["deploy"])["deploy.chart"].status == OK


@pytest.mark.parametrize(("name", "chart"), [
    ("api", "api"), ("Order_Service", "order-service"), ("2fa", "service-2fa"), ("on", "service-on"),
    ("x" * 60, "x" * 53), ("---", "service"),
])  # fmt: skip
def test_chart_names(name, chart):
    assert deploy.chart_name(name) == chart


# --- existing charts ----------------------------------------------------------------------------------------------


def test_an_existing_chart_is_adopted_and_only_recorded(shop: Path):
    make(shop, {
        "charts/api/Chart.yaml": CHART.format("shop-api"),
        "charts/api/values.yaml": "a: 1\n",
        "charts/api/charts/redis/Chart.yaml": CHART.format("redis"),  # its dependency
        "deploy/helm/nightly/Chart.yaml": CHART.format("nightly"),
        "deploy/helm/nightly/values.yaml": "a: 1\n",
        "deploy/helm/nightly/templates/job.yaml": "apiVersion: batch/v1\nkind: CronJob\n",
        "charts/shared/Chart.yaml": CHART.format("shared") + "type: library\n",
        "tests/fixtures/x/Chart.yaml": CHART.format("x"),
    })  # fmt: skip
    commit(shop, "charts")
    plan = make_plan(shop, only=["deploy"])  # found, so no --charts needed
    assert {a.path for a in plan.actions if a.verb == ADOPT} == {"charts/api", "deploy/helm/nightly"}
    assert [a.path for a in plan.actions if a.component == "deploy" and a.verb == CREATE] == [deploy.KUBE_LINTER]
    apply(plan, shop)
    assert table(shop)["charts"] == {
        API: {"path": "charts/api", "kind": "service", "enforce": False},
        NIGHTLY: {"path": "deploy/helm/nightly", "kind": "cron", "enforce": False},
    }
    found = findings(shop, only=["deploy"])
    assert found["deploy.enforce"].status == MISSING and not found["deploy.enforce"].blocking
    assert not make_plan(shop, only=["deploy"]).changes


@pytest.mark.parametrize("args", [["--charts", API], ["--charts", f"{API}=cron"]])
def test_a_starter_never_goes_into_a_chart_thats_there(shop: Path, args):
    """A library chart is never deployed by itself, nor turned into a service's chart (Copilot on PR #64)."""
    make(shop, {f"{API}/chart/Chart.yaml": CHART.format("common") + "type: library\n"})
    commit(shop, "a library chart")
    before = {path: path.read_bytes() for path in shop.rglob("*") if path.is_file() and ".git/" not in str(path)}
    done = run(shop, *args, "--yes")
    assert done.exit_code == 2 and f"{API}/chart already holds a chart" in done.output, done.output
    assert {
        path: path.read_bytes() for path in shop.rglob("*") if path.is_file() and ".git/" not in str(path)
    } == before


def test_whose_chart_it_is():
    projects = [".", "services/api", "admin/api", "services/web"]
    folders = ["charts/api", "charts/web", "services/api/deploy", "deploy/helm", "charts/shop", "charts/other"]
    found = deploy.find(folders, projects, "shop")
    assert found["."].matches == ("deploy/helm", "charts/shop") and found["."].unclear
    assert found["services/api"].one == "services/api/deploy"  # in its own folder
    assert found["services/web"].one == "charts/web"
    assert found["admin/api"].matches == () and found["admin/api"].others == ("charts/api", "charts/other")
    assert deploy.find(["helm/thing"], ["."], "shop")["."].one == "helm/thing"  # the only chart of the only project
    assert not deploy.find(["helm/thing"], ["."], "shop", ["helm/thing"])["."].others


def test_an_unclear_chart_is_named_never_guessed(shop: Path):
    make(shop, {"deploy/everything/Chart.yaml": CHART.format("all"), "deploy/everything/values.yaml": "a: 1\n"})
    commit(shop, "a chart")
    plan = make_plan(shop, only=["deploy"], charts={API: "service"})
    assert '[deploy.charts."services/api"]' in notes(plan) and "deploy/everything" in notes(plan)
    assert not [a for a in plan.changes if a.verb == CREATE and "chart" in (a.path or "")]
    # recorded by hand, as the note says: one chart may serve several projects
    state = shop / ".swerepo.toml"
    entry = '\n[deploy.charts."{}"]\npath = "deploy/everything" # ours\nkind = "service"\n'
    state.write_text(state.read_text() + entry.format(API) + entry.format(NIGHTLY))
    apply(make_plan(shop, only=["deploy"]), shop)
    recorded = State.load(shop)
    assert recorded.charts[API] == recorded.charts[NIGHTLY] == Chart("deploy/everything", "service", False)
    assert "deploy" in recorded.components and "# ours" in state.read_text()


def test_a_chart_named_nobody_else_is_said_not_recorded_as_not_deployed(shop: Path):
    make(shop, {"charts/nightly/Chart.yaml": CHART.format("nightly")})
    commit(shop, "a chart")
    apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    assert table(shop)["not_deployed"] == []
    assert NIGHTLY in findings(shop, only=["deploy"])["deploy.undecided"].message


def test_a_project_no_longer_listed_loses_its_record_not_its_files(shop: Path):
    apply(make_plan(shop, only=["deploy"], charts={API: "service", NIGHTLY: "cron"}), shop)
    state = shop / ".swerepo.toml"
    state.write_text(state.read_text().replace(f'listed = ["{API}", "{NIGHTLY}"', f'listed = ["{API}"'))
    found = findings(shop, only=["deploy"])[f"deploy.chart.{NIGHTLY}"]
    assert found.status == MISSING and not found.blocking
    apply(make_plan(shop, only=["deploy"]), shop)
    assert set(table(shop)["charts"]) == {API} and (shop / f"{NIGHTLY}/chart/Chart.yaml").is_file()


# --- check --------------------------------------------------------------------------------------------------------


def test_check_names_a_missing_file_and_an_undecided_project(shop: Path):
    apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    (shop / f"{API}/chart/Chart.yaml").unlink()
    make(shop, {"services/new/go.mod": "module example.com/new\n\ngo 1.27\n"})
    apply(make_plan(shop, only=["ci"], projects=[API, NIGHTLY, COMMON, "services/new"]), shop)
    found = findings(shop, only=["deploy"])
    assert found[f"deploy.chart.{API}"].blocking and "Chart.yaml missing" in found[f"deploy.chart.{API}"].message
    undecided = found["deploy.undecided"]
    assert "services/new" in undecided.message and COMMON not in undecided.message and not undecided.blocking


def test_a_chart_without_values_is_as_good_as_helm_says(shop: Path):
    """Helm needs no values.yaml (`helm lint --strict` passes without one); a chart that reads one fails to render in
    the charts job. A values file the person recorded must be there."""
    make(shop, {f"{API}/chart/Chart.yaml": CHART.format("api")})
    apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    assert findings(shop, only=["deploy"])[f"deploy.chart.{API}"].status == OK
    state = shop / ".swerepo.toml"
    path = f'path = "{API}/chart"\n'
    state.write_text(state.read_text().replace(path, f'{path}values = ["env/prod.yaml"]\n'))
    found = findings(shop, only=["deploy"])[f"deploy.chart.{API}"]
    assert found.blocking and "env/prod.yaml missing" in found.message


def test_a_path_out_of_the_repository_is_refused_without_naming_it(shop: Path, tmp_path: Path):
    outside = make(tmp_path / "outside", {"Chart.yaml": CHART.format("x"), "values.yaml": ""})
    (shop / "linked").symlink_to(outside)
    state = shop / ".swerepo.toml"
    text = state.read_text().replace('components = ["ci"]', 'components = ["ci", "deploy"]')
    state.write_text(text + f'\n[deploy.charts."{API}"]\npath = "linked"\n')
    found = findings(shop, only=["deploy"])[f"deploy.chart.{API}"]
    assert found.blocking and "leads out of the repository" in found.message and "outside" not in found.message
    with pytest.raises(InitError, match="leads out of the repository"):
        make_plan(shop, only=["deploy"])


@pytest.mark.parametrize("deploy_table", [
    '[deploy.charts."services/api"]\nkind = "service"\n',
    '[deploy.charts."services/api"]\npath = "../x"\n',
    '[deploy.charts."../x"]\npath = "x"\n',
    '[deploy.charts."services/api"]\npath = "x"\nkind = "job"\n',
    '[deploy.charts."services/api"]\npath = "x"\nenforce = "yes"\n',
    '[deploy.charts."services/api"]\npath = "x"\nvalues = ["/etc/x"]\n',
    '[deploy]\nnot_deployed = ["x"]\n[deploy.charts.x]\npath = "x"\n',
    '[deploy]\nnot_deployed = "x"\n',
    'deploy = "x"\n',
])  # fmt: skip
def test_a_malformed_deploy_table_is_refused(deploy_table):
    with pytest.raises(StateError, match="deploy"):
        State.parse(HEAD + deploy_table)


def test_the_state_file_takes_the_root_and_keeps_what_it_doesnt_change():
    state = State.parse(HEAD + '[deploy]\nnot_deployed = ["a"] # later\n[deploy.charts."."]\npath = "chart" # ours\n'
                               'kind = "cron"\nenforce = true\nowner = "ops"\n')  # fmt: skip
    root = Chart("chart", "cron", True)
    assert state.charts == {".": root}
    state.set_deploy({".": root, "b": Chart("b/chart", values=("env/prod.yaml",))}, ["a"])
    text = state.dumps()
    assert "# later" in text and "# ours" in text and 'owner = "ops"' in text
    assert State.parse(text).charts["b"] == Chart("b/chart", "service", False, ("env/prod.yaml",))
    newer = HEAD.replace("0.5.1", "99.0.0")
    assert State.parse(newer + '[deploy.charts.a]\npath = "a"\nkind = "function"\n').written_by_newer()


# --- the questions ------------------------------------------------------------------------------------------------


KINDS = """How does each project run? SWERepo adds a Helm chart for each one you deploy, or uses the one it has.
  service  runs all the time: an API, a web server, a queue worker
  cron     runs on a schedule, then stops: a nightly job
  none     not deployed with Helm: no chart
"""
ASKED = KINDS.splitlines()[0]  # the tests that expect no question look for this too


def test_the_terminal_asks_about_each_project(shop: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    make(shop, {"deploy/everything/Chart.yaml": CHART.format("all"), "deploy/everything/values.yaml": "a: 1\n"})
    commit(shop, "a chart")
    # api: a service (Enter), with the existing chart; nightly: not deployed; stay on the branch; apply
    done = run(shop, "--only", "deploy", given="\ndeploy/everything\nnone\nn\ny\n")
    assert done.exit_code == 0 and ASKED in done.output, done.output
    assert table(shop) == {
        "not_deployed": [NIGHTLY],
        "charts": {API: {"path": "deploy/everything", "kind": "service", "enforce": False}},
    }
    again = run(shop, "--only", "deploy", given="")
    assert ASKED not in again.output  # each is answered once


def test_the_question_says_what_each_answer_does(shop: Path, monkeypatch):
    """The owner's walkthrough, 2026-12-25: "this question is not at all clear"."""
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    done = run(shop, "--only", "deploy", given="job\n\n\nn\nn\n")
    assert KINDS in done.output
    assert f"  {API}: service, cron or none (Enter = service): " in done.output
    assert "one of service, cron, none" in done.output  # after "job"
    assert f"  {NIGHTLY}: service, cron or none (Enter = cron): " in done.output  # as its name says
    assert "Nothing applied." in done.output and table(shop) == {}


def test_the_question_about_an_unclear_chart(shop: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    make(shop, {"deploy/everything/Chart.yaml": CHART.format("all")})
    commit(shop, "a chart")
    done = run(shop, "--only", "deploy", given="service\n\nnone\nn\nn\n")
    assert (f"    its chart ({API}/chart makes a new one): deploy/everything or {API}/chart "
            f"(Enter = {API}/chart): ") in done.output  # fmt: skip


@pytest.mark.parametrize(("project", "kind"), [
    ("services/cron-service", "cron"), ("services/nightly", "cron"), ("jobs/report_job", "cron"), ("cronjob", "cron"),
    ("services/api", "service"), ("cron/api", "service"), ("services/jobber", "service"), (".", "service"),
    ("services/Nightly.Report", "cron"),
])  # fmt: skip
def test_what_a_name_suggests(project, kind):
    assert deploy.kind_by_name(project) == kind


def test_enter_never_takes_a_chart_nobody_claimed(shop: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    make(shop, {"deploy/everything/Chart.yaml": CHART.format("all")})
    commit(shop, "a chart")
    done = run(shop, "--charts", API, "--only", "deploy", given="n\n\n\ny\n")
    assert done.exit_code == 0, done.output
    assert table(shop)["charts"][API] == {"path": f"{API}/chart", "kind": "service", "enforce": True}


def test_the_start_menu_offers_helm_after_the_services(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(start, "starter_tool", lambda stack: "/bin/true")
    asked = "\n".join(["2", "", "orders", "", "", "", "y", "cron"]) + "\n"
    done = run(tmp_path, "--dry-run", given=asked)  # a dry run asks nothing
    assert "Helm" not in done.output
    done = run(tmp_path, given=asked)
    assert "Deploy them with Helm? [y/N]" in done.output
    assert "--start services/orders=python --service-docs --charts services/orders=cron" in done.output
    assert "How does each one run?" in done.output and "  none     " not in done.output  # a yes said: deployed
    assert "  services/orders: service or cron (Enter = service): " in done.output


def test_a_rewrite_says_when_it_brings_newer_text_too(shop: Path):
    """The owner's walkthrough: asking for Helm brought a newer AGENTS.md block too, unsaid."""
    apply(make_plan(shop, only=["agents", "ci"]), shop)
    plan = make_plan(shop, only=["deploy"], charts={API: "service"})
    note = next(a.note for a in plan.actions if a.path == "AGENTS.md")
    assert note.endswith("rewritten with what you asked for")  # the same template: nothing more to say
    older(shop, "AGENTS.md", "agents/block@7")
    plan = make_plan(shop, only=["deploy"], charts={API: "service"})
    note = next(a.note for a in plan.actions if a.path == "AGENTS.md")
    assert note.endswith("rewritten with what you asked for, and with this version's newer text")
    workflow = next(a.note for a in plan.actions if a.path == ".github/workflows/swerepo-ci.yml")
    assert "newer text" not in workflow  # its version follows from what was asked: the charts job


def test_a_template_chosen_by_the_projects_is_not_newer_text(shop: Path):
    """`dependabot.yml`'s template follows the languages there are, so it can go down too (Copilot on PR #66)."""
    apply(make_plan(shop, only=["github"]), shop)
    path = ".github/dependabot.yml"
    for projects, template in (([API], "github/dependabot@3"), ([API, NIGHTLY], "github/dependabot@4")):
        plan = make_plan(shop, only=["ci", "github"], projects=projects, shared=[COMMON])
        action = next(a for a in plan.actions if a.path == path)
        assert action.record.template == template != State.load(shop).files()[path].template
        assert action.note.endswith("rewritten with what you asked for")
        apply(plan, shop)


@pytest.mark.parametrize(("before", "newer"), [("security/gitignore@1", True), ("security/gitignore@2", False)])
def test_a_gitignore_block_says_newer_text_only_when_it_is(shop: Path, before, newer):
    """@2 brought Python's compiled files to every repository; @3 only follows a Go or Rust project (PR #66)."""
    apply(make_plan(shop, only=["security"]), shop)
    older(shop, ".gitignore", before)
    plan = make_plan(shop, only=["ci", "security"], projects=[API], shared=[COMMON])
    action = next(a for a in plan.actions if a.path == ".gitignore")
    assert action.record.template == "security/gitignore@3"
    assert action.note.endswith("with this version's newer text") is newer, action.note


@pytest.mark.parametrize(("before", "after", "newer"), [
    ("github/dependabot@1", "github/dependabot@3", True), ("github/dependabot@2", "github/dependabot@4", False),
    ("github/dependabot@4", "github/dependabot@2", False), ("ci/workflow@4", "ci/workflow@7", True),
    ("ci/workflow@5", "ci/workflow@7", False), ("ci/workflow@7", "ci/workflow@6", False),
    ("security/gitignore@1", "security/gitignore@2", True),
    ("security/privacy-workflow@1", "security/privacy-workflow@2", True),
    ("ci/pyproject@1", "ci/pyproject@2", False),
    ("agents/block@7", "agents/block@8", True), ("agents/block@8", "agents/block@8", False),
])  # fmt: skip
def test_which_template_changes_are_newer_text(before, after, newer):
    assert bool(init._newer_text(Record(before, "", ""), after)) is newer


def test_every_template_chosen_by_content_is_known(tmp_path: Path):
    """One more family whose version follows the languages, or a new version every repository is given, needs its line
    in `_EVERY_REPOSITORY` (review P13-R04)."""
    root = make(git_init(tmp_path / "one"), {"pyproject.toml": PYPROJECT.format("one")})
    plan = make_plan(root, only=["docs", "agents", "ci", "security", "github"], hosts=[], code_owner="@dev")
    newest: dict[str, int] = {}
    known = [*github.BUILDERS, github.DEPENDABOT_V3, github.DEPENDABOT_V4]
    for folder in (Path(init.__file__).parent / "templates").glob("*/*"):
        known += [
            f"{folder.parent.name}/{folder.name}@{v}" for v in TemplateStore().versions(folder.parent.name, folder.name)
        ]
    for component, name, version in map(parse_id, known):
        newest[f"{component}/{name}"] = max(version, newest.get(f"{component}/{name}", 0))
    given = {}
    for action in plan.actions:
        if action.record is not None:
            component, name, version = parse_id(action.record.template)
            given[f"{component}/{name}"] = version
    assert {family: v for family, v in given.items() if v < newest[family]} == init._EVERY_REPOSITORY


def test_a_started_service_named_in_charts_leaves_no_question(shop: Path, monkeypatch, staged):
    """`--charts` naming only what this run starts answers for the rest too, before and after it (review P13-F01)."""
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    done = run(shop, "--only", "ci,deploy", "--start", "services/new=go", "--go-module", "example.com", "--charts",
               "services/new", given="y\ny\n")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert ASKED not in done.output
    record = table(shop)
    assert set(record["charts"]) == {"services/new"} and record["not_deployed"] == [API, NIGHTLY]


def test_a_terminals_answer_about_a_chart_survives_a_start(shop: Path, monkeypatch, staged):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    make(shop, {"charts/api/Chart.yaml": CHART.format("api"), f"{API}/helm/Chart.yaml": CHART.format("api")})
    commit(shop, "two charts the API could have")
    done = run(shop, "--only", "ci,deploy", "--start", "services/new=go", "--go-module", "example.com", "--charts",
               f"services/new,{API}", given="y\ncron\ncharts/api\ny\n")  # fmt: skip
    assert done.exit_code == 0, done.output
    record = table(shop)
    assert record["charts"][API] == {"path": "charts/api", "kind": "cron", "enforce": False}
    assert record["charts"]["services/new"]["path"] == "services/new/chart"


def test_check_asks_for_the_kube_linter_settings_recorded_or_not(shop: Path):
    apply(make_plan(shop, only=["ci", "deploy"], charts={API: "service"}), shop)
    assert findings(shop)["deploy.kube-linter"].status == OK
    (shop / deploy.KUBE_LINTER).unlink()
    recorded = [f for f in run_check(shop).findings if f.path == deploy.KUBE_LINTER]
    assert [(f.item, f.status, f.blocking) for f in recorded] == [("deploy.kube-linter", MISSING, True)]  # said once
    state = (shop / ".swerepo.toml").read_text()
    head, rest = state.split(f'[files."{deploy.KUBE_LINTER}"]')
    (shop / ".swerepo.toml").write_text(head + rest[(rest + "\n[").find("\n[") + 1 :])
    assert deploy.KUBE_LINTER not in State.load(shop).files()
    found = findings(shop)["deploy.kube-linter"]
    assert found.status == MISSING and found.blocking and found.fix == "init"
    apply(make_plan(shop), shop)  # what the fix says
    assert findings(shop)["deploy.kube-linter"].status == OK


@pytest.mark.parametrize("given", ["/", "///=service", "=cron", f"{API},=cron", "/=service"])
def test_an_empty_folder_isnt_the_root(given):
    with pytest.raises(ValueError, match="each project is a folder inside the repository"):
        deploy.parse(given)
    assert deploy.parse(".=cron") == {".": "cron"} and deploy.parse("./") == {".": "service"}


def test_starting_a_service_with_its_chart(tmp_path: Path, staged):
    root = tmp_path / "shop"
    root.mkdir()
    base = ("--only", "ci", "--start", "services/pay=go", "--go-module", "example.com/shop", "--yes")
    wrong = run(root, *base, "--charts", "services/other")
    assert wrong.exit_code == 2 and not (root / "services").exists()  # refused before anything starts
    done = run(root, *base, "--charts", "services/pay")
    assert done.exit_code == 0, done.output
    assert (root / "services/pay/chart/templates/deployment.yaml").is_file()
    assert State.load(root).components == ["ci", "deploy"]


NEW = "services/new"
START = ("--start", f"{NEW}=go", "--go-module", "example.com", "--yes")
LIBRARY = CHART.format("common") + "type: library\n"


def everything(root: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in root.rglob("*") if p.is_file() and ".git/" not in str(p)}


@pytest.mark.parametrize("args", [
    ("init", "--only", "ci", *START, "--charts", NEW),
    ("init", "--only", "ci", *START, "--charts", f"{NEW}=cron,{API}"),
    ("add", "service", "new", "--lang", "go", "--go-module", "example.com", "--chart", "service", "--yes"),
])  # fmt: skip
def test_a_chart_in_the_way_is_said_before_anything_starts(shop: Path, staged, args):
    """The starter's place is checked for a project this run starts too, before its files or a branch (Copilot's
    second review of PR #64)."""
    if args[0] == "add":
        apply(make_plan(shop, only=["deploy"], charts={API: "service"}), shop)
    make(shop, {f"{NEW}/chart/Chart.yaml": LIBRARY})
    commit(shop, "a library chart")
    before, branches = everything(shop), git(shop, "branch", "--list")
    done = CliRunner().invoke(app, [*args, "--path", str(shop)])
    assert done.exit_code == 2 and f"{NEW}/chart already holds a chart" in done.output, done.output
    assert everything(shop) == before and git(shop, "branch", "--list") == branches


def test_a_started_root_is_checked_beside_the_recorded_projects(shop: Path, staged):
    """Without --projects, the recorded ones stay listed: charts/api is the API's, not the root's (review P13-R03)."""
    make(shop, {"charts/api/Chart.yaml": CHART.format("api"), "chart/Chart.yaml": LIBRARY})
    commit(shop, "charts")
    done = run(shop, "--only", "ci", "--start", "go", "--go-module", "example.com/shop", "--charts", ".", "--yes")
    assert done.exit_code == 2 and "chart already holds a chart" in done.output, done.output
    assert not (shop / "go.mod").exists() and git(shop, "branch", "--show-current").strip() != "swerepo-setup"


def test_a_started_roots_charts_name_recorded_projects(shop: Path, staged):
    done = run(
        shop, "--only", "ci", "--start", "go", "--go-module", "example.com/shop", "--charts", f".,{API}", "--yes"
    )
    assert done.exit_code == 0, done.output
    assert set(table(shop)["charts"]) == {".", API}


def test_a_start_that_leaves_another_project_no_chart_is_said_first(shop: Path, staged):
    """charts/new could be the API's until services/new is there to claim it (review P13-R03)."""
    make(shop, {f"{API}/chart/Chart.yaml": LIBRARY, "charts/new/Chart.yaml": CHART.format("new")})
    commit(shop, "charts")
    done = run(shop, "--only", "ci", "--projects", f"{API},{NIGHTLY}", "--start", "services/new=go", "--go-module",
               "example.com/shop", "--charts", f"{API},services/new", "--yes")  # fmt: skip
    assert done.exit_code == 2 and f"{API}/chart already holds a chart" in done.output, done.output
    assert not (shop / "services/new").exists()
    assert git(shop, "branch", "--show-current").strip() != "swerepo-setup"


def test_a_chart_in_the_way_of_a_started_root(tmp_path: Path, staged):
    root = make(tmp_path / "app", {"chart/Chart.yaml": LIBRARY})
    before = everything(root)
    done = run(root, "--only", "ci", "--start", "go", "--go-module", "example.com/app", "--charts", ".", "--yes")
    assert done.exit_code == 2 and "chart already holds a chart" in done.output, done.output
    assert everything(root) == before and not (root / ".git").exists()


@pytest.mark.parametrize(("folder", "chart"), [(f"{NEW}/chart", CHART), ("charts/new", CHART)])
def test_a_started_project_still_adopts_its_chart(shop: Path, staged, folder, chart):
    """Its own chart, wherever it is, a library chart beside it or not."""
    make(shop, {f"{folder}/Chart.yaml": chart.format("new")})
    if folder != f"{NEW}/chart":
        make(shop, {f"{NEW}/chart/Chart.yaml": LIBRARY})
    commit(shop, "a chart")
    done = run(shop, "--only", "ci", *START, "--charts", NEW)
    assert done.exit_code == 0, done.output
    assert table(shop)["charts"][NEW] == {"path": folder, "kind": "service", "enforce": False}


def test_a_started_root_adopts_the_chart_named_after_it(tmp_path: Path, staged):
    """After the module the starter names, as the plan made once it exists reads it; not after the folder."""
    root = make(tmp_path / "checkout", {"chart/Chart.yaml": LIBRARY, "charts/shop/Chart.yaml": CHART.format("shop"),
                                        "charts/other/Chart.yaml": CHART.format("other")})  # fmt: skip
    done = run(root, "--only", "ci", "--start", "go", "--go-module", "example.com/shop", "--charts", ".", "--yes")
    assert done.exit_code == 0, done.output
    assert table(root)["charts"]["."]["path"] == "charts/shop"


def test_a_damaged_record_is_said_before_anything_starts(shop: Path, staged):
    (shop / ".swerepo.toml").write_text("standard = [\n")
    before = everything(shop)
    done = run(shop, "--only", "ci", *START, "--charts", NEW)
    assert done.exit_code == 1 and ".swerepo.toml" in done.output, done.output
    assert everything(shop) == before


def test_values_taken_off_a_chart_leave_the_record(shop: Path):
    """(Copilot's second review of PR #64)"""
    entry = 'path = "chart" # ours\nkind = "service"\nenforce = true\nvalues = ["env/prod.yaml"]\nowner = "ops"\n'
    state = State.parse(HEAD + f'[deploy]\nnot_deployed = []\n[deploy.charts."{API}"]\n{entry}')
    state.set_deploy({API: Chart("chart", enforce=True)}, [])
    text = state.dumps()
    assert "values" not in text and "# ours" in text and 'owner = "ops"' in text
    assert State.parse(text).charts == {API: Chart("chart", enforce=True)}
