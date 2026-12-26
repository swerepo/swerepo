"""Phase 10, change A (review P10-D; ADR-20261204-8a90 points 1 to 3): services in a monorepo keep their own ADRs and
spec, opt-in (`--service-docs`), with `adr new --scope`, `check` per service, the new-dependency rule per project,
Dependabot for every listed project (`github/dependabot@3`) and the ADR-index hygiene rule for each service's index
(`seamspec/hygiene-adr-index@2`)."""

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import github, rebuild
from swerepo.check import MISSING, OK, run_check
from swerepo.cli import app
from swerepo.init import apply, apply_seamspec, make_plan
from swerepo.render import TemplateStore
from swerepo.state import State

ORDERS, PAYMENTS = "services/orders", "services/payments"
SERVICES = [ORDERS, PAYMENTS]
PYPROJECT = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = ["typer>=0.12"]\n'


@pytest.fixture
def monorepo(tmp_path: Path) -> Path:
    root = git_init(tmp_path / "shop")
    return make(root, {
        "pyproject.toml": PYPROJECT.format(name="shop"),
        "uv.lock": "version = 1\n",
        f"{ORDERS}/pyproject.toml": PYPROJECT.format(name="orders"),
        f"{ORDERS}/uv.lock": "version = 1\n",
        f"{PAYMENTS}/pyproject.toml": PYPROJECT.format(name="payments"),
    })  # fmt: skip


def _cli(*args: str, given: str | None = None):
    return CliRunner().invoke(app, list(args), input=given)


def _toml(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text())


def _docs(root: Path, **options) -> None:
    apply(make_plan(root, only=["docs"], hosts=[], projects=SERVICES, service_docs=True, **options), root)


# --- init -------------------------------------------------------------------------------------------------------


def test_each_service_gets_its_own_adrs_and_spec_and_the_root_spec_lists_them(monorepo: Path):
    _docs(monorepo)
    for service in SERVICES:
        assert (monorepo / service / "docs/adr/README.md").is_file()
        assert (monorepo / service / "docs/adr/TEMPLATE.md").is_file()
        assert (monorepo / service / "SPEC.md").read_text().startswith(f"# {service} · Specification")
    root_spec = (monorepo / "SPEC.md").read_text()
    assert "System specification" in root_spec and "## Contracts between services" in root_spec
    assert f"- [`{ORDERS}`]({ORDERS}/SPEC.md)" in root_spec
    projects = _toml(monorepo)["projects"]
    assert projects["service_docs"] is True and projects["listed"] == SERVICES
    again = make_plan(monorepo, only=["docs"], hosts=[])
    assert not again.changes  # written once, like the root's (inv_1002d669)


def test_without_service_docs_nothing_changes(monorepo: Path):
    apply(make_plan(monorepo, only=["docs"], hosts=[], projects=SERVICES), monorepo)
    assert not (monorepo / ORDERS / "docs").exists() and not (monorepo / ORDERS / "SPEC.md").exists()
    assert "System specification" not in (monorepo / "SPEC.md").read_text()
    assert "service_docs" not in _toml(monorepo)["projects"]


def test_service_docs_need_listed_projects_and_the_docs_component(monorepo: Path):
    alone = _cli("init", "--path", str(monorepo), "--only", "docs", "--service-docs", "--yes")
    assert alone.exit_code == 2 and "--projects" in alone.output
    no_docs = _cli("init", "--path", str(monorepo), "--only", "agents", "--projects", ",".join(SERVICES),
                   "--service-docs", "--yes")  # fmt: skip
    assert no_docs.exit_code == 2 and "docs component" in no_docs.output
    # review P10-F05: turning them off needs docs too, or AGENTS.md and the record would disagree
    _docs(monorepo)
    off = _cli("init", "--path", str(monorepo), "--only", "agents", "--no-service-docs", "--yes")
    assert off.exit_code == 2 and "--no-service-docs" in off.output and "docs component" in off.output
    assert _toml(monorepo)["projects"]["service_docs"] is True


def test_a_deleted_listed_project_is_left_out_without_projects_given(monorepo: Path):
    """Review P10-F05: a run that wasn't given --projects never fails on it: a listed folder since deleted is left
    out, the others keep their docs."""
    _docs(monorepo)
    shutil.rmtree(monorepo / PAYMENTS)
    again = _cli("init", "--path", str(monorepo), "--only", "docs", "--yes")
    assert again.exit_code == 0, again.output
    assert "--projects" not in again.output
    found = _found(monorepo)
    assert found[f"docs.adr.{ORDERS}"].status == OK and found[f"docs.spec.{ORDERS}"].status == OK


def test_a_staged_setup_lists_the_projects_without_ci(monorepo: Path):
    # review P10-D03 point 1: the team path's step 2 is docs and agents only
    done = _cli("init", "--path", str(monorepo), "--only", "docs,agents", "--projects", ",".join(SERVICES),
                "--service-docs", "--editors", "none", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert _toml(monorepo)["projects"]["listed"] == SERVICES
    agents = (monorepo / "AGENTS.md").read_text()
    assert 'swerepo adr new --scope <service> "Title"' in agents and "own spec" in agents
    assert "--scope" in (monorepo / "docs/agents/record-adr.md").read_text()
    assert "own spec" in (monorepo / "docs/agents/update-spec.md").read_text()


def test_a_full_init_without_a_root_project_lists_the_projects(tmp_path: Path):
    # review P10-F01: with no root pyproject.toml, docs, agents and github record the projects, so adr new --scope,
    # check, Dependabot and a second run all see them; from 0.4, ci writes their jobs too (ADR-20261207-7a95, change A)
    root = git_init(tmp_path / "rootless")
    make(root, {f"{ORDERS}/pyproject.toml": PYPROJECT.format(name="orders"), f"{ORDERS}/uv.lock": "version = 1\n",
                f"{PAYMENTS}/pyproject.toml": PYPROJECT.format(name="payments")})  # fmt: skip
    args = ["init", "--path", str(root), "--projects", ",".join(SERVICES), "--service-docs", "--no-seamspec",
            "--mode", "solo", "--code-owner", "none", "--editors", "none", "--yes"]  # fmt: skip
    done = _cli(*args)
    assert done.exit_code == 0, done.output
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    for job in ("orders", "payments"):
        assert all(f"  {kind}-services-{job}:\n" in workflow for kind in ("lint", "test", "test-macos"))
    assert "\n  lint:\n" not in workflow and "\n  test:\n" not in workflow  # no root jobs
    assert "comes in v0.4" not in done.output
    projects = _toml(root)["projects"]
    assert projects["listed"] == SERVICES and projects["service_docs"] is True
    dependabot = (root / ".github/dependabot.yml").read_text()
    again = _cli(*args)
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output
    assert (root / ".github/dependabot.yml").read_text() == dependabot  # never moved back to @2
    scoped = _cli("adr", "new", "--path", str(root), "--scope", ORDERS, "Orders keep an event log")
    assert scoped.exit_code == 0, scoped.output
    found = _found(root)
    for service in SERVICES:
        assert found[f"docs.adr-index.{service}"].status == OK


def test_without_service_docs_the_agents_files_read_as_before(monorepo: Path):
    apply(make_plan(monorepo, only=["agents"], hosts=[]), monorepo)
    record = State.load(monorepo).blocks()["AGENTS.md"]
    assert record.template == "agents/block@8" and "--scope" not in (monorepo / "AGENTS.md").read_text()
    store = TemplateStore()
    inputs = dict(record.inputs or {})
    # as @4, plus one rule for every repository: run check after a project moves (ADR-20261207-b1dd)
    now, before = store.get("agents/block@5").render(inputs), store.get("agents/block@4").render(inputs)
    rule = next(line for line in now.splitlines() if line.startswith("11. "))
    assert "swerepo check" in rule and now.replace(f"{rule}\n", "") == before
    # @6 (ADR-20261207-7a95, change D): rule 3 names swerepo progress new; the rest reads as @5
    sixth = store.get("agents/block@6").render(inputs)
    changed = [(a, b) for a, b in zip(now.splitlines(), sixth.splitlines(), strict=True) if a != b]
    assert len(changed) == 1 and changed[0][1].startswith("3. ") and 'swerepo progress new "Title"' in changed[0][1]
    # @7: rule 5 asks for a test with every change to behaviour; the rest reads as @6
    seventh = store.get("agents/block@7").render(inputs)
    changed = [(a, b) for a, b in zip(sixth.splitlines(), seventh.splitlines(), strict=True) if a != b]
    asks = "5. Every change to behaviour, bug fixes included, comes with a test that covers it. "
    assert [b for _, b in changed] == [asks + changed[0][0].removeprefix("5. ")]  # running the full suite still stands
    # @8 (ADR-20261223-8c26): the design rules after rule 11; the rest reads as @7
    latest = store.get("agents/block@8").render(inputs)
    added = [line for line in latest.splitlines() if line not in seventh.splitlines()]
    assert [line.split(" ", 1)[0] for line in added] == ["12.", "13."]  # 14 with several listed projects
    assert [line for line in latest.splitlines() if line not in added] == seventh.splitlines()


def test_a_services_own_spec_and_adr_folder_are_followed(monorepo: Path):
    make(monorepo, {
        f"{ORDERS}/docs/SPEC.md": "# Orders\n",
        f"{PAYMENTS}/docs/adr/README.md": "# Our decisions\n",  # no index markers: the service's own
    })  # fmt: skip
    _docs(monorepo)
    assert not (monorepo / ORDERS / "SPEC.md").exists()
    assert _toml(monorepo)["projects"]["adopted"][ORDERS] == {"spec": "docs/SPEC.md"}  # relative to the service
    assert (monorepo / PAYMENTS / "docs/adr/README.md").read_text() == "# Our decisions\n"
    assert not (monorepo / PAYMENTS / "docs/adr/TEMPLATE.md").exists()
    assert f"- [`{ORDERS}`]({ORDERS}/docs/SPEC.md)" in (monorepo / "SPEC.md").read_text()
    assert _toml(monorepo)["projects"]["adopted"][PAYMENTS] == {"adr_dir": "docs/adr"}  # recorded (review P10-F02)


def test_a_services_own_adr_folder_elsewhere_is_followed_and_checked(monorepo: Path):
    """Review P10-F02: a service's ADRs in a folder of its own (`doc/decisions`, its own names, no SWERepo index) are
    found as the root's are, recorded, counted by check, skipped by `adr index` and by the hygiene rule's test."""
    make(monorepo, {
        f"{PAYMENTS}/doc/decisions/README.md": "# Payments decisions\n",
        f"{PAYMENTS}/doc/decisions/0001-use-stripe.md": "# Use Stripe\n",
        f"{PAYMENTS}/doc/decisions/0002-keep-cards-out.md": "# Keep cards out\n",
    })  # fmt: skip
    _docs(monorepo)
    assert _toml(monorepo)["projects"]["adopted"][PAYMENTS] == {"adr_dir": "doc/decisions"}
    assert not (monorepo / PAYMENTS / "docs/adr").exists()
    assert (monorepo / PAYMENTS / "doc/decisions/README.md").read_text() == "# Payments decisions\n"
    found = _found(monorepo)
    assert found[f"docs.adr.{PAYMENTS}"].status == OK and "2 files" in found[f"docs.adr.{PAYMENTS}"].message
    assert f"docs.adr-index.{PAYMENTS}" not in found  # its own folder: no index of SWERepo's asked for
    assert found[f"docs.adr-index.{ORDERS}"].status == OK
    again = _cli("init", "--path", str(monorepo), "--only", "docs", "--projects", ",".join(SERVICES), "--yes")
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output
    index = _cli("adr", "index", "--path", str(monorepo))
    assert index.exit_code == 0, index.output
    assert f"{PAYMENTS}/doc/decisions: its own ADR folder" in index.output
    # the hygiene rule's test, as SeamSpec runs it from the repository: the orders index counts, payments' is skipped
    make(monorepo, {".seamspec/config.toml": ""})
    rule = monorepo / ".seamspec/tests/test_adr_index.py"
    rule.parent.mkdir(parents=True)
    rule.write_text((Path(__file__).parents[1] / "swerepo/templates/seamspec/hygiene-adr-index/2.py").read_text())
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(rule)],
                         cwd=monorepo, capture_output=True, text=True, check=False)  # fmt: skip
    assert ran.returncode == 0, ran.stdout + ran.stderr
    make(monorepo, {f"{ORDERS}/docs/adr/ADR-20261205-dddd-unlisted.md": "# Unlisted\n"})
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(rule)],
                         cwd=monorepo, capture_output=True, text=True, check=False)  # fmt: skip
    assert ran.returncode == 1 and f"{ORDERS}/docs/adr: run `swerepo adr index`" in ran.stdout


def test_the_question_is_asked_once_in_a_terminal(monorepo: Path, monkeypatch):
    from swerepo import cli as module

    monkeypatch.setattr(module, "_interactive", lambda: True)
    # the service docs question (Enter: no), then "Apply?": yes (a repository with no commit has no setup branch)
    done = _cli("init", "--path", str(monorepo), "--only", "docs", "--projects", ",".join(SERVICES), given="\ny\n")
    assert done.exit_code == 0, done.output
    assert "Give each service its own ADRs and spec? [y/N]" in done.output
    assert _toml(monorepo)["projects"]["service_docs"] is False  # the answer is kept: never asked again
    assert not make_plan(monorepo, only=["docs"], hosts=[], projects=SERVICES, terminal=True).service_docs_question


def test_codeowners_says_how_to_give_a_service_to_its_team(monorepo: Path):
    plan = make_plan(monorepo, only=["github"], hosts=[], projects=SERVICES, mode="team", code_owner="@acme/devs")
    assert any(f"`{ORDERS}/ @org/team`" in (a.note or "") for a in plan.actions)


# --- adr new --scope, adr index ---------------------------------------------------------------------------------


def test_adr_new_scope_writes_into_the_service(monorepo: Path):
    _docs(monorepo)
    done = _cli("adr", "new", "--path", str(monorepo), "--scope", f"{ORDERS}/", "Orders keep an event log")
    assert done.exit_code == 0, done.output
    created = list((monorepo / ORDERS / "docs/adr").glob("ADR-*-orders-keep-an-event-log.md"))
    assert len(created) == 1
    assert created[0].name[:18] in (monorepo / ORDERS / "docs/adr/README.md").read_text()  # its own index
    assert not list((monorepo / "docs/adr").glob("ADR-*.md"))
    unknown = _cli("adr", "new", "--path", str(monorepo), "--scope", "services/nope", "Title")
    assert unknown.exit_code == 2 and "not a listed project" in unknown.output


def test_adr_new_without_scope_checks_only_the_roots_folder(monorepo: Path, tmp_path: Path):
    """PR #40 review: a service's ADR folder that leads out of the repository stops `adr new --scope` for that
    service and `adr index`, never a root ADR, which doesn't touch it."""
    _docs(monorepo)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    shutil.rmtree(monorepo / PAYMENTS / "docs/adr")
    (monorepo / PAYMENTS / "docs/adr").symlink_to(outside, target_is_directory=True)
    done = _cli("adr", "new", "--path", str(monorepo), "Root decision")
    assert done.exit_code == 0, done.output
    assert len(list((monorepo / "docs/adr").glob("ADR-*-root-decision.md"))) == 1 and not list(outside.iterdir())
    scoped = _cli("adr", "new", "--path", str(monorepo), "--scope", PAYMENTS, "Payments decision")
    assert scoped.exit_code == 1 and "leads out of the repository" in scoped.output
    assert _cli("adr", "index", "--path", str(monorepo)).exit_code == 1 and not list(outside.iterdir())


def test_adr_new_scope_is_refused_while_service_docs_are_off(monorepo: Path):
    apply(make_plan(monorepo, only=["docs"], hosts=[], projects=SERVICES), monorepo)
    done = _cli("adr", "new", "--path", str(monorepo), "--scope", ORDERS, "Title")
    assert done.exit_code == 2 and "service docs are off" in done.output


def test_adr_index_keeps_the_roots_own_folder_with_service_docs_on(monorepo: Path):
    """Review P10-F09: the root's own ADR folder, with no SWERepo index, is kept as it is by `adr index` while it
    updates every service's index, as a service's own folder is."""
    make(monorepo, {"doc/decisions/README.md": "# Decisions\n", "doc/decisions/0001-architecture.md": "# Arch\n"})
    _docs(monorepo)
    assert _toml(monorepo)["adopted"]["adr_dir"] == "doc/decisions"
    make(monorepo, {f"{ORDERS}/docs/adr/ADR-20261206-eeee-events.md": "---\ntitle: Events\n---\n# Events\n"})
    index = _cli("adr", "index", "--path", str(monorepo))
    assert index.exit_code == 0, index.output
    assert "doc/decisions: its own ADR folder" in index.output
    assert (monorepo / "doc/decisions/README.md").read_text() == "# Decisions\n"
    assert "ADR-20261206-eeee" in (monorepo / ORDERS / "docs/adr/README.md").read_text()


def test_adr_index_regenerates_every_index(monorepo: Path):
    _docs(monorepo)
    make(monorepo, {
        f"{ORDERS}/docs/adr/ADR-20261205-aaaa-one.md": "---\ntitle: One\nstatus: ACCEPTED\n---\n",
        "docs/adr/ADR-20261205-bbbb-two.md": "---\ntitle: Two\nstatus: ACCEPTED\n---\n",
    })  # fmt: skip
    scoped = _cli("adr", "index", "--path", str(monorepo), "--scope", ORDERS)
    assert scoped.exit_code == 0 and "ADR-20261205-aaaa" in (monorepo / ORDERS / "docs/adr/README.md").read_text()
    assert "ADR-20261205-bbbb" not in (monorepo / "docs/adr/README.md").read_text()
    every = _cli("adr", "index", "--path", str(monorepo))
    assert every.exit_code == 0, every.output
    assert "docs/adr: index updated" in every.output and f"{ORDERS}/docs/adr: index already current" in every.output
    assert "ADR-20261205-bbbb" in (monorepo / "docs/adr/README.md").read_text()


# --- check --------------------------------------------------------------------------------------------------------


def _found(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"]).findings}


def test_check_looks_at_each_services_docs(monorepo: Path):
    _docs(monorepo)
    found = _found(monorepo)
    for service in SERVICES:
        for item in ("docs.adr", "docs.adr-index", "docs.spec"):
            assert found[f"{item}.{service}"].status == OK, item
    make(monorepo, {f"{ORDERS}/docs/adr/ADR-20261205-cccc-new.md": "# New\n"})
    assert _found(monorepo)[f"docs.adr-index.{ORDERS}"].status == MISSING
    (monorepo / PAYMENTS / "SPEC.md").unlink()
    missing = _found(monorepo)[f"docs.spec.{PAYMENTS}"]
    assert missing.status == MISSING and missing.fix == "swerepo init --only docs"


def test_service_docs_off_keeps_the_files_and_stops_asking(monorepo: Path):
    _docs(monorepo)
    apply(make_plan(monorepo, only=["docs"], hosts=[], service_docs=False), monorepo)
    assert (monorepo / ORDERS / "SPEC.md").is_file() and _toml(monorepo)["projects"]["service_docs"] is False
    assert not [item for item in _found(monorepo) if item.endswith(ORDERS)]


# --- the new-dependency rule, per project ---------------------------------------------------------------------


def _branch(root: Path) -> None:
    commit(root, "start")
    git(root, "checkout", "-q", "-b", "feature")


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def _add(root: Path, service: str, dependency: str) -> None:
    path = root / service / "pyproject.toml"
    path.write_text(path.read_text().replace('"typer>=0.12"', f'"typer>=0.12", "{dependency}"'))


def test_a_new_dependency_in_a_service_needs_an_adr_there_or_at_the_root(monorepo: Path):
    _docs(monorepo)
    _branch(monorepo)
    _add(monorepo, ORDERS, "httpx")
    _add(monorepo, PAYMENTS, "stripe")
    found = _pr(monorepo)
    for service in SERVICES:
        assert found[f"pr.dependencies.{service}"].status == MISSING
    assert "--scope services/orders" in found[f"pr.dependencies.{ORDERS}"].fix
    make(monorepo, {f"{ORDERS}/docs/adr/ADR-20261205-dddd-httpx.md": "# Use httpx\n"})
    found = _pr(monorepo)
    assert found[f"pr.dependencies.{ORDERS}"].status == OK  # its own folder
    assert found[f"pr.dependencies.{PAYMENTS}"].status == MISSING  # another service's ADR doesn't count
    make(monorepo, {"docs/adr/ADR-20261205-eeee-payments.md": "# Payments\n"})
    assert _pr(monorepo)[f"pr.dependencies.{PAYMENTS}"].status == OK  # the root's counts for any service


def test_with_service_docs_off_only_the_roots_adr_counts(monorepo: Path):
    apply(make_plan(monorepo, only=["docs"], hosts=[], projects=SERVICES), monorepo)
    make(monorepo, {f"{ORDERS}/docs/adr/README.md": "# ADRs\n"})
    _branch(monorepo)
    _add(monorepo, ORDERS, "httpx")
    make(monorepo, {f"{ORDERS}/docs/adr/ADR-20261205-ffff-httpx.md": "# Use httpx\n"})
    finding = _pr(monorepo)[f"pr.dependencies.{ORDERS}"]
    assert finding.status == MISSING and "--scope" not in finding.fix


# --- Dependabot (github/dependabot@3) ---------------------------------------------------------------------------


def _dependabot(root: Path, projects: list[str] | None) -> tuple[str, dict]:
    plan = make_plan(root, only=["github"], hosts=[], projects=projects, mode="solo", code_owner="@dev")
    apply(plan, root)
    record = State.load(root).files()[".github/dependabot.yml"]
    return (root / ".github/dependabot.yml").read_text(), {"template": record.template, "inputs": record.inputs}


def test_one_project_still_gets_what_0_2_0_wrote(monorepo: Path):
    text, record = _dependabot(monorepo, None)
    assert record["template"] == "github/dependabot@2" and "directories:" not in text


def test_every_listed_project_is_covered(monorepo: Path):
    text, record = _dependabot(monorepo, SERVICES)
    assert record["template"] == "github/dependabot@3"
    assert '  - package-ecosystem: uv\n    directories:\n      - "/"\n      - "/services/orders"\n' in text
    assert '  - package-ecosystem: pip\n    directories:\n      - "/services/payments"\n' in text  # only `/` alone
    assert rebuild.rebuild(TemplateStore(), record["template"], record["inputs"]) == text  # rebuilt as written
    _structure(text, ["github-actions", "uv", "pip"])


def test_a_workspace_member_is_covered_by_the_roots_lock(monorepo: Path):
    path = monorepo / "pyproject.toml"
    path.write_text(path.read_text() + '\n[tool.uv.workspace]\nmembers = ["services/*"]\n')
    (monorepo / ORDERS / "uv.lock").unlink()
    text, record = _dependabot(monorepo, SERVICES)
    assert record["template"] == "github/dependabot@2" and "package-ecosystem: pip" not in text  # just `/`


def test_an_excluded_or_nested_project_keeps_its_own_entry(monorepo: Path):
    """Review P10-F04: membership as uv reads it: `exclude` takes a project out of the root's lock, and `*` matches
    one folder level only."""
    nested = "services/payments/worker"
    make(monorepo, {f"{nested}/pyproject.toml": PYPROJECT.format(name="worker")})
    path = monorepo / "pyproject.toml"
    path.write_text(
        path.read_text() + '\n[tool.uv.workspace]\nmembers = ["services/*"]\nexclude = ["services/payments"]\n'
    )
    (monorepo / ORDERS / "uv.lock").unlink()
    text, _ = _dependabot(monorepo, [*SERVICES, nested])
    assert "  - package-ecosystem: uv\n    directory: /\n" in text  # orders: a member, in the root's lock
    pip = f'  - package-ecosystem: pip\n    directories:\n      - "/services/payments"\n      - "/{nested}"\n'
    assert pip in text  # payments: excluded; its worker: two levels down, not matched by `services/*`
    assert '"/services/orders"' not in text


def test_a_root_without_python_files_isnt_listed(tmp_path: Path):
    root = git_init(tmp_path / "shop")
    for service in SERVICES:
        make(root, {f"{service}/pyproject.toml": PYPROJECT.format(name="x"), f"{service}/uv.lock": "version = 1\n"})
    text, _ = _dependabot(root, SERVICES)
    assert '    directories:\n      - "/services/orders"\n      - "/services/payments"\n' in text
    assert '      - "/"\n' not in text and "package-ecosystem: pip" not in text
    _structure(text, ["github-actions", "uv"])


def _structure(text: str, ecosystems: list[str]) -> None:
    """As inv_abcc9759 reads the file: every line of an entry indented under it, each with the week's cooldown."""
    entries = text.split("\nupdates:\n", 1)[1].split("  - package-ecosystem: ")
    assert entries[0] == "" and [e.split("\n", 1)[0] for e in entries[1:]] == ecosystems
    for entry in entries[1:]:
        lines = entry.splitlines()[1:]
        assert all(line.startswith("    ") for line in lines), entry
        start = lines.index("    cooldown:") + 1
        end = next((i for i in range(start, len(lines)) if not lines[i].startswith("      ")), len(lines))
        assert lines[start:end] == ["      default-days: 7"], entry


def test_dependabot_v3_builds_each_case():
    assert github.dependabot_v3({}).rstrip().endswith("default-days: 7")  # GitHub Actions only
    both = github.dependabot_v3({"uv": ["/"], "pip": ["/legacy"]})
    assert "  - package-ecosystem: uv\n    directory: /\n" in both and '    directories:\n      - "/legacy"\n' in both
    _structure(both, ["github-actions", "uv", "pip"])


# --- seamspec/hygiene-adr-index@2 ---------------------------------------------------------------------------------


def _run_rule(root: Path) -> subprocess.CompletedProcess:
    (root / ".seamspec").mkdir(exist_ok=True)
    (root / ".seamspec/config.toml").write_text("")
    rule = root / ".seamspec/tests/test_adr_index.py"
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(TemplateStore().get("seamspec/hygiene-adr-index@2").render({}))
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(rule)],
                          capture_output=True, text=True, check=False, cwd=root)  # fmt: skip


def test_the_hygiene_rule_checks_each_services_index(monorepo: Path):
    _docs(monorepo)
    assert _run_rule(monorepo).returncode == 0
    make(monorepo, {f"{PAYMENTS}/docs/adr/ADR-20261205-abcd-unlisted.md": "# Unlisted\n"})
    failed = _run_rule(monorepo)
    assert failed.returncode == 1 and f"{PAYMENTS}/docs/adr: run `swerepo adr index`" in failed.stdout
    assert _cli("adr", "index", "--path", str(monorepo)).exit_code == 0
    assert _run_rule(monorepo).returncode == 0


def _locked_at_1(root: Path) -> None:
    """SeamSpec set up, with SWERepo's adr-index rule at @1 locked, as a repository set up before 0.3 has it."""
    old = {"id": "inv_0001aaaa", "status": "LOCKED", "title": "ADR index (1)",
           "origin": {"type": "manual", "text": "", "ref": "swerepo:hygiene/adr-index@1"}}  # fmt: skip
    make(root, {".seamspec/config.toml": 'mode = "enforced"\n[runners.pytest]\n',
                ".seamspec/invariants/inv_0001aaaa.json": json.dumps(old),
                ".seamspec/tests/test_inv_0001aaaa.py": "def test_x(): pass\n"})  # fmt: skip


def _adr_index_finding(root: Path):
    return [f for f in run_check(root).findings if f.item == "seamspec.hygiene.adr-index"]


def test_a_locked_adr_index_at_1_is_replaced_once_services_have_indexes(monorepo: Path, tmp_path, monkeypatch):
    """PR #40 review: @1 checks only the root's index. With service docs on, init proposes the latest and asks SeamSpec
    to supersede @1 with it (the person approves the swap in seamspec review); check says @1 doesn't cover the services
    meanwhile. @1's own test is never touched."""
    fake = FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    _docs(monorepo)
    _locked_at_1(monorepo)
    before = (monorepo / ".seamspec/tests/test_inv_0001aaaa.py").read_text()
    found = make_plan(monorepo, only=["seamspec"], hosts=[])
    assert "adr-index" in found.seamspec_propose and found.seamspec_replace["adr-index"][0] == "inv_0001aaaa"
    apply(found, monorepo)
    warned = _adr_index_finding(monorepo)
    assert warned and warned[0].status == MISSING and "inv_0001aaaa" in warned[0].message
    assert "checks only the root's ADR index" in warned[0].message and "init --only seamspec" in warned[0].message
    lines, ids = apply_seamspec(found, monorepo)
    assert any("asked SeamSpec to replace inv_0001aaaa" in line for line in lines), lines
    asked = fake.ran("supersede")
    assert len(asked) == 1 and asked[0][:4] == ["supersede", "inv_0001aaaa", "--request", "--replacement"]
    assert asked[0][4] in ids
    bodies = [json.loads(c["body"]) for c in fake.calls() if c["args"][:1] == ["propose"]]
    body = [b for b in bodies if b["origin_ref"] == "swerepo:hygiene/adr-index@3"]
    assert len(body) == 1 and "**/*.md" in body[0]["scope_paths"]
    assert (monorepo / ".seamspec/tests/test_inv_0001aaaa.py").read_text() == before
    # nothing proposed or asked twice while @2 waits; check names it
    again = make_plan(monorepo, only=["seamspec"], hosts=[])
    assert "adr-index" not in again.seamspec_propose
    assert any("waiting for your review, to replace" in (a.note or "") for a in again.actions)
    assert "waiting for seamspec review to replace it" in _adr_index_finding(monorepo)[0].message


def test_a_locked_adr_index_at_1_stays_while_only_the_root_has_an_index(monorepo: Path, tmp_path, monkeypatch):
    FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)
    apply(make_plan(monorepo, only=["docs"], hosts=[]), monorepo)
    _locked_at_1(monorepo)
    found = make_plan(monorepo, only=["seamspec"], hosts=[])
    assert "adr-index" not in found.seamspec_propose and not found.seamspec_replace
    apply(found, monorepo)
    item = _adr_index_finding(monorepo)
    assert item and item[0].status == OK and "inv_0001aaaa" in item[0].message
