"""Phase 13, change C (ADR-20261223-8c26): the telemetry contract and the debugging runbook, asked for
(`--observability`), and dropped errors reported in the Python projects SWERepo starts."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from repo_helpers import git_init, make
from typer.testing import CliRunner

from swerepo import cli, rebuild, standard
from swerepo.check import MISSING, OK, UsageError, run_check
from swerepo.cli import app
from swerepo.fingerprint import fingerprint
from swerepo.init import KEEP, apply, make_plan
from swerepo.render import TemplateStore
from swerepo.state import Record, State, StateError

API, BILLING = "services/api", "services/billing"
GUIDE, RUNBOOK = "docs/OBSERVABILITY.md", "docs/agents/debug-and-trace.md"
COMMAND = ".claude/commands/swerepo/debug-and-trace.md"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
STORE = TemplateStore()


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    return make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        f"{BILLING}/go.mod": "module example.com/billing\n\ngo 1.27\n",
    })  # fmt: skip


def run(root: Path, *args: str, given: str | None = None):
    return CliRunner().invoke(app, ["init", *args, "--path", str(root)], input=given)


def findings(root: Path) -> dict:
    return {f.item: f for f in run_check(root).findings}


# --- the two files ------------------------------------------------------------------------------------------------


def test_the_contract_and_the_runbook_come_when_asked_for(shop: Path):
    apply(make_plan(shop, only=["docs", "agents"], hosts=["claude"], projects=[API, BILLING], observability=True), shop)
    guide = (shop / GUIDE).read_text()
    assert "| Python |" in guide and "| Go |" in guide and "| Rust |" not in guide  # the languages here only
    assert f"- `api`: `{API}`" in guide and f"- `billing`: `{BILLING}`" in guide
    assert "only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set" in guide and "@@" not in guide
    assert "`SPEC.md`" in (shop / RUNBOOK).read_text()
    assert "`update-spec.md`, `debug-and-trace.md`." in (shop / "AGENTS.md").read_text()
    assert RUNBOOK in (shop / COMMAND).read_text()
    assert tomllib.loads((shop / ".swerepo.toml").read_text())["docs"]["observability"] is True
    found = findings(shop)
    assert found["docs.observability"].status == OK and found["agents.runbooks"].status == OK
    assert not make_plan(shop, only=["docs", "agents"], hosts=["claude"]).changes


def test_nothing_comes_unasked_and_check_never_asks(shop: Path):
    apply(make_plan(shop, only=["docs", "agents"], hosts=["claude"], projects=[API, BILLING], service_docs=True), shop)
    assert not any((shop / path).exists() for path in (GUIDE, RUNBOOK, COMMAND))
    assert "debug-and-trace" not in (shop / "AGENTS.md").read_text()
    assert "docs.observability" not in findings(shop)
    assert "observability" not in (shop / ".swerepo.toml").read_text()


def test_turning_it_on_with_docs_alone_brings_the_agents_files_that_name_it(shop: Path):
    apply(make_plan(shop, only=["docs", "agents"], hosts=["claude"], projects=[API, BILLING]), shop)
    (shop / "docs/agents/prepare-pr.md").unlink()  # the agents component's own business: not touched by --only docs
    plan = make_plan(shop, only=["docs"], observability=True)
    assert {a.path for a in plan.changes if a.component == "agents"} == {"AGENTS.md", RUNBOOK, COMMAND}
    apply(plan, shop)
    assert "debug-and-trace.md" in (shop / "AGENTS.md").read_text()
    assert findings(shop)["docs.observability"].status == OK
    left = make_plan(shop, only=["docs"])
    assert not left.changes


def test_turning_it_off_deletes_nothing_and_asks_for_nothing(shop: Path):
    apply(make_plan(shop, only=["docs", "agents"], hosts=["claude"], projects=[API], observability=True), shop)
    apply(make_plan(shop, only=["docs"], observability=False), shop)
    assert (shop / GUIDE).is_file() and (shop / RUNBOOK).is_file()
    assert "debug-and-trace" not in (shop / "AGENTS.md").read_text()
    assert RUNBOOK not in State.load(shop).files()
    (shop / RUNBOOK).unlink()
    found = findings(shop)
    assert "docs.observability" not in found and found["agents.runbooks"].status == OK
    assert not make_plan(shop, only=["docs", "agents"], hosts=["claude"], update=True).changes


def telemetry_rule(root: Path) -> str | None:
    """The number of the block's rule that sends agents to the guide."""
    said = [line for line in (root / "AGENTS.md").read_text().splitlines() if f"`{GUIDE}`" in line]
    assert len(said) < 2
    return said[0].split(".")[0] if said else None


@pytest.mark.parametrize(("listed", "number"), [([API], "14"), ([API, BILLING], "15")])
def test_agents_are_told_to_follow_the_guide_where_there_is_one(shop: Path, listed, number):
    """The last rule, after the services rule where there is one (ADR-20261226-c09a)."""
    apply(make_plan(shop, only=["docs", "agents"], hosts=[], projects=listed), shop)
    before = (shop / "AGENTS.md").read_text()
    assert telemetry_rule(shop) is None
    apply(make_plan(shop, only=["docs"], observability=True), shop)
    assert telemetry_rule(shop) == number
    block = (shop / "AGENTS.md").read_text().split("<!-- swerepo:begin -->")[1].split("<!-- swerepo:end -->")[0]
    numbered = [int(line.split(".")[0]) for line in block.splitlines() if line[:1].isdigit()]
    assert numbered == list(range(1, int(number) + 1)) and len(block.strip().splitlines()) < 40  # spec §19.9
    assert not make_plan(shop, only=["docs", "agents"], hosts=[]).changes
    apply(make_plan(shop, only=["docs"], observability=False), shop)
    assert (shop / "AGENTS.md").read_text() == before


@pytest.mark.parametrize("edited", [False, True])
def test_update_brings_the_rule_to_a_repository_set_up_by_0_6_0(shop: Path, edited):
    apply(make_plan(shop, only=["docs", "agents"], hosts=[], projects=[API, BILLING], observability=True), shop)
    agents, state = shop / "AGENTS.md", State.load(shop)
    record = state.blocks()["AGENTS.md"]
    rule = next(line for line in agents.read_text().splitlines() if f"`{GUIDE}`" in line)
    inputs = {**record.inputs, "services_rule": record.inputs["services_rule"].replace(f"\n{rule}", "")}
    old = STORE.get("agents/block@8").render(inputs)  # as 0.6.0 wrote it
    assert rule not in old and "\n14. " in old
    text = agents.read_text().replace(STORE.get("agents/block@8").render(record.inputs).strip(), old.strip())
    assert telemetry_rule(shop) == "15" and rule not in text
    ours = "- Everything: `make test`"
    assert "## Commands\n\n" in text
    agents.write_text(text.replace("## Commands\n\n", f"## Commands\n\n{ours}\n") if edited else text)
    state.set_block("AGENTS.md", Record("agents/block@8", fingerprint(old), fingerprint(old), inputs))
    state.save(shop)
    if edited:  # into the team's own text only after their yes
        apply(make_plan(shop, only=["agents"], update=True), shop)
        assert telemetry_rule(shop) is None
    apply(make_plan(shop, only=["agents"], update=True, merge=edited), shop)
    assert telemetry_rule(shop) == "15"
    assert (ours in agents.read_text()) is edited


def test_a_block_the_team_edited_is_left_alone(shop: Path):
    apply(make_plan(shop, only=["docs", "agents"], hosts=[], projects=[API]), shop)
    agents = shop / "AGENTS.md"
    agents.write_text(agents.read_text().replace("## Runbooks", "## Our runbooks"))
    before = agents.read_text()
    apply(make_plan(shop, only=["docs"], observability=True), shop)
    assert agents.read_text() == before and (shop / RUNBOOK).is_file()


def test_the_guide_is_the_teams_once_written_and_check_says_when_its_gone(shop: Path):
    (shop / "docs").mkdir()
    (shop / GUIDE).write_text("# Ours\n")
    plan = make_plan(shop, only=["docs"], projects=[API], observability=True)
    assert [a.verb for a in plan.actions if a.path == GUIDE] == [KEEP]
    apply(plan, shop)
    assert (shop / GUIDE).read_text() == "# Ours\n"
    (shop / GUIDE).unlink()
    assert findings(shop)["docs.observability"].status == MISSING


def test_it_needs_docs_and_a_true_or_false(shop: Path):
    with pytest.raises(UsageError, match="--observability"):
        make_plan(shop, only=["agents"], observability=True)
    with pytest.raises(StateError, match="observability"):
        State.parse('standard = 1\nswerepo = "0.5.1"\n[docs]\nobservability = "yes"\n')


@pytest.mark.parametrize(("projects", "names"), [
    (["."], {".": "shop"}),
    (["services/api", "services/billing"], {"services/api": "api", "services/billing": "billing"}),
    (["services/api", "admin/api"], {"services/api": "services-api", "admin/api": "admin-api"}),
    ([".", "apps/shop"], {".": "shop", "apps/shop": "apps-shop"}),
    (["a/x/api", "b/x/api"], {"a/x/api": "a-x-api", "b/x/api": "b-x-api"}),
    # unique as written, whatever hyphens the folders have (Copilot on PR #64)
    (["services/foo-bar", "a/foo/bar", "b/bar"],
     {"services/foo-bar": "services-foo-bar", "a/foo/bar": "a-foo-bar", "b/bar": "b-bar"}),
    ([".", "a/my/shop", "b/shop", "my-shop"],
     {".": "shop", "a/my/shop": "a-my-shop", "b/shop": "b-shop", "my-shop": "my-shop"}),
    # two whole paths that read the same, whatever the order they are listed in
    (["a-b/c", "a/b-c", "x/c", "y/b-c"], {"a-b/c": "a-b-c", "a/b-c": "a-b-c-2", "x/c": "x-c", "y/b-c": "y-b-c"}),
    (["y/b-c", "x/c", "a/b-c", "a-b/c"], {"a-b/c": "a-b-c", "a/b-c": "a-b-c-2", "x/c": "x-c", "y/b-c": "y-b-c"}),
])  # fmt: skip
def test_service_names(projects, names):
    found = standard.telemetry_names("shop", projects)
    assert found == names and len(set(found.values())) == len(projects)


# --- the question -------------------------------------------------------------------------------------------------


def test_the_terminal_offers_it_once_with_service_docs(shop: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    (shop / "services/web").mkdir()
    (shop / "services/web/pyproject.toml").write_text(PYPROJECT.format("web"))
    args = ("--only", "docs", "--projects", f"{API},{BILLING}")
    done = run(shop, *args, given="y\n\ny\n")  # service docs, observability's default (yes), apply
    assert f"{cli.OBSERVABILITY_ASK} [Y/n]" in done.output, done.output
    assert State.load(shop).observability is True and (shop / GUIDE).is_file()
    again = run(shop, "--only", "docs", "--projects", f"{API},{BILLING},services/web", given="y\n")
    assert cli.OBSERVABILITY_ASK not in again.output


def test_the_terminal_doesnt_offer_it_without_service_docs(shop: Path, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    done = run(shop, "--only", "docs", "--projects", f"{API},{BILLING}", given="n\ny\n")
    assert cli.OBSERVABILITY_ASK not in done.output and State.load(shop).observability is None


def test_a_workspace_manifest_at_the_root_is_no_service(tmp_path: Path):
    root = make(git_init(tmp_path / "ws"), {
        "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
    })  # fmt: skip
    apply(make_plan(root, only=["docs", "agents", "ci"], projects=[API], observability=True), root)
    guide = (root / GUIDE).read_text()
    assert f"- `api`: `{API}`" in guide and "the root" not in guide  # review P13-F04
    assert "A service uses another only through its contract" not in (root / "AGENTS.md").read_text()
    assert "docs.boundaries" not in findings(root)


# --- errors caught and dropped ------------------------------------------------------------------------------------


def test_only_a_project_swerepo_starts_reports_dropped_errors(shop: Path, staged):
    (shop / API / "app.py").write_text("try:\n    print()\nexcept Exception:\n    pass\n")
    done = run(shop, "--projects", f"{API},{BILLING}", "--start", "services/new=python", "--yes", "--no-seamspec",
               "--code-owner", "@dev")  # fmt: skip
    assert done.exit_code == 0, done.output
    new, old = shop / "services/new/pyproject.toml", shop / API / "pyproject.toml"
    assert tomllib.loads(new.read_text())["tool"]["ruff"]["lint"]["extend-select"] == ["S110", "S112"]
    assert "lint" not in tomllib.loads(old.read_text())["tool"]["ruff"]
    blocks = State.load(shop).blocks()
    assert blocks["services/new/pyproject.toml"].template == "ci/pyproject@2"
    assert blocks[f"{API}/pyproject.toml"].template == "ci/pyproject@1"
    # the block rebuilds from its record, a later update keeps both as they are, and check calls neither outdated
    record = blocks["services/new/pyproject.toml"]
    assert "S110" in (rebuild.rebuild(STORE, record.template, record.inputs) or "")
    assert not make_plan(shop, only=["ci"], update=True).changes
    assert not [f for f in run_check(shop, only=["ci"]).findings if f.status == "outdated"]
    # ruff itself reads the block, and says so for a dropped error
    (shop / "services/new/src/new/drop.py").write_text("try:\n    print()\nexcept Exception:\n    pass\n")
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "."], cwd=shop / "services/new",
                          capture_output=True, text=True, check=False)  # fmt: skip
    assert lint.returncode == 1 and "S110" in lint.stdout


def test_the_two_versions_of_the_settings_dont_rebuild_each_others_records():
    plain = rebuild.settings_block_inputs(ruff=True, pytest=True, ruff_line_length=None)
    strict = rebuild.settings_block_inputs(ruff=True, pytest=True, ruff_line_length=None, dropped_errors=True)
    assert "dropped_errors" not in plain  # earlier records stay as they were
    assert rebuild.rebuild(STORE, "ci/pyproject@2", plain) is None
    assert rebuild.rebuild(STORE, "ci/pyproject@1", strict) is None
