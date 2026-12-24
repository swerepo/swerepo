"""Phase 13, change A (ADR-20261223-8c26): design rules for agents and reviewers, and the specs' domain terms."""

from pathlib import Path

import pytest
from repo_helpers import git

from swerepo.init import apply, make_plan
from swerepo.render import TemplateStore
from swerepo.state import State

PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
COPILOT = ".github/copilot-instructions.md"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    return root


def project(root: Path, folder: str) -> None:
    (root / folder).mkdir(parents=True, exist_ok=True)
    (root / folder / "pyproject.toml").write_text(PYPROJECT.format(Path(folder).name or "shop"))


def run(root: Path, **options) -> None:
    apply(make_plan(root, hosts=[], code_owner="@dev", **options), root)


def rules(root: Path) -> list[str]:
    return [line for line in (root / "AGENTS.md").read_text().splitlines() if line[:2].isdigit()]


def test_one_project_gets_the_two_design_rules_and_none_about_services(repo: Path):
    project(repo, ".")
    run(repo, only=["docs", "agents", "github"])
    said = rules(repo)
    assert said[2].startswith("12. Before adding a helper") and said[3].startswith("13. Keep the domain's rules")
    assert len(said) == 4  # 10 to 13: no rule 14
    review = (repo / COPILOT).read_text()
    assert "repeats one this repository already has" in review and "caught and dropped" in review
    assert "one service" not in review and "\n\n- " not in review


@pytest.mark.parametrize(("root_project", "listed", "several"), [
    (False, ["services/api", "services/billing"], True),
    (True, ["services/api"], True),  # the root is a project too (review P13-D15)
    (False, ["services/api"], False),
])  # fmt: skip
def test_the_service_rule_comes_with_two_projects_whatever_service_docs_say(repo, root_project, listed, several):
    for folder in [*(["."] if root_project else []), *listed]:
        project(repo, folder)
    run(repo, only=["docs", "agents", "github"], projects=listed, service_docs=False)
    fourteenth = [line for line in rules(repo) if line.startswith("14. ")]
    assert bool(fourteenth) is several
    assert ("one service reaching into" in (repo / COPILOT).read_text()) is several
    if several:
        assert "contract in `SPEC.md`" in fourteenth[0] and "shared package" in fourteenth[0]


def test_listing_a_second_project_later_brings_the_rule_to_both_files(repo: Path):
    project(repo, "services/api")
    run(repo, only=["docs", "agents", "github"], projects=["services/api"])
    assert not [line for line in rules(repo) if line.startswith("14. ")]
    project(repo, "services/billing")
    run(repo, only=["docs", "agents", "github"], projects=["services/api", "services/billing"])
    assert [line for line in rules(repo) if line.startswith("14. ")]
    assert "one service reaching into" in (repo / COPILOT).read_text()
    assert not make_plan(repo, only=["docs", "agents", "github"], hosts=[]).changes  # and nothing is left to do


def test_the_block_stays_short_and_keeps_its_numbers(repo: Path):
    project(repo, "services/api")
    project(repo, "services/billing")
    run(repo, projects=["services/api", "services/billing"], service_docs=True)
    block = (repo / "AGENTS.md").read_text().split("<!-- swerepo:begin -->")[1].split("<!-- swerepo:end -->")[0]
    assert len(block.strip().splitlines()) < 40  # spec §19.9
    numbered = [int(line.split(".")[0]) for line in block.splitlines() if line[:1].isdigit()]
    assert numbered == list(range(1, 15))


def test_new_specs_ask_for_the_domains_terms_and_who_owns_the_data(repo: Path):
    project(repo, "services/api")
    project(repo, "services/billing")
    run(repo, only=["docs"], projects=["services/api", "services/billing"], service_docs=True)
    system, own = (repo / "SPEC.md").read_text(), (repo / "services/api/SPEC.md").read_text()
    assert "## Shared terms" in system and "which data it owns" in system and "## Domain terms" in own


def test_an_existing_spec_stays_as_it_is(repo: Path):
    project(repo, ".")
    (repo / "SPEC.md").write_text("# Shop\n\nOurs.\n")
    run(repo, only=["docs", "agents"])
    assert (repo / "SPEC.md").read_text() == "# Shop\n\nOurs.\n"


def test_update_brings_the_rules_to_a_repository_set_up_before(repo: Path):
    project(repo, ".")
    run(repo, only=["agents"])
    state = State.load(repo)
    record = state.blocks()["AGENTS.md"]
    store = TemplateStore()
    old = store.get("agents/block@7").render(record.inputs)
    text = (repo / "AGENTS.md").read_text()
    (repo / "AGENTS.md").write_text(
        text.replace(store.get("agents/block@8").render(record.inputs).strip(), old.strip())
    )
    from swerepo.fingerprint import fingerprint
    from swerepo.state import Record

    state.set_block("AGENTS.md", Record("agents/block@7", fingerprint(old), fingerprint(old), record.inputs))
    state.save(repo)
    apply(make_plan(repo, only=["agents"], update=True), repo)
    assert [line[:3] for line in rules(repo)] == ["10.", "11.", "12.", "13."]
