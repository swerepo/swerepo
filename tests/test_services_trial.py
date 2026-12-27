"""What the owner's multi-service trial of Phase 10 found (2026-12-06): two services in Python and one in Rust, with a
root project (experiment 1) and without one (experiment 2). Each test is one finding, fixed."""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import github, rebuild
from swerepo.check import MISSING, OK, run_check, workflow_jobs
from swerepo.cli import app

ORCHESTRATOR, CRON, HARNESS = "services/orchestrator-service", "services/cron-service", "services/harness-service"
LISTED = [ORCHESTRATOR, CRON]
PYPROJECT = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = []\n'
PACKAGE = 'def ping():\n    return "ok"\n'
TEST = "from {package} import ping\n\n\ndef test_ping():\n    assert ping() == 'ok'\n"
CARGO = '[package]\nname = "harness-service"\nversion = "0.1.0"\nedition = "2021"\n'


def _services() -> dict[str, str]:
    files = {f"{HARNESS}/Cargo.toml": CARGO, f"{HARNESS}/src/main.rs": "fn main() {}\n"}
    for folder in LISTED:
        package = folder.split("/")[1].replace("-", "_")
        files |= {f"{folder}/pyproject.toml": PYPROJECT.format(name=folder.split("/")[1]),
                  f"{folder}/uv.lock": "version = 1\n", f"{folder}/src/{package}/__init__.py": PACKAGE,
                  f"{folder}/tests/test_ping.py": TEST.format(package=package)}  # fmt: skip
    return files


@pytest.fixture
def with_root(tmp_path: Path) -> Path:
    """Experiment 1: a root project with tests of its own."""
    root = git_init(tmp_path / "platform")
    return make(root, {"pyproject.toml": PYPROJECT.format(name="platform"), "uv.lock": "version = 1\n",
                       "tests/test_layout.py": "def test_layout():\n    pass\n", **_services()})  # fmt: skip


@pytest.fixture
def rootless(tmp_path: Path) -> Path:
    """Experiment 2: no project at the root."""
    root = git_init(tmp_path / "rootless")
    return make(root, _services())


def _init(root: Path, *more: str):
    args = ["init", "--path", str(root), "--projects", ",".join(LISTED), "--service-docs", "--no-seamspec",
            "--mode", "solo", "--code-owner", "none", "--editors", "none", "--yes", *more]  # fmt: skip
    done = CliRunner().invoke(app, args)
    assert done.exit_code == 0, done.output
    return done


def _commands(root: Path) -> list[str]:
    agents = (root / "AGENTS.md").read_text()
    return [line for line in agents.split("## Commands", 1)[1].split("## ", 1)[0].splitlines() if line.startswith("-")]


def _rules(root: Path) -> list[dict]:
    return json.loads((root / ".github/swerepo/ruleset.json").read_text())["rules"]


def test_the_roots_tests_leave_each_listed_project_to_its_own_job(with_root: Path):
    """Blocker 1: from the root, pytest also collected each service's tests, which can't import their packages there.
    The root's CI steps and the agents' Test command leave the listed folders out; their own jobs test them."""
    _init(with_root)
    workflow = (with_root / ".github/workflows/swerepo-ci.yml").read_text()
    ignore = f"uv run pytest --ignore={ORCHESTRATOR} --ignore={CRON}"
    assert workflow.count(f"      - run: {ignore}\n") == 2  # test and test-macos
    assert workflow.count("      - run: uv run pytest\n") == 2  # each listed project's own test job
    assert f"- Test: `{ignore}`" in _commands(with_root)
    # what the step runs: the root's test passes, where plain pytest stops on the services' imports
    run = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    plain = subprocess.run(run, cwd=with_root, capture_output=True, text=True, check=False)
    assert plain.returncode != 0 and "orchestrator_service" in plain.stdout
    ignored = run + [f"--ignore={ORCHESTRATOR}", f"--ignore={CRON}"]
    assert subprocess.run(ignored, cwd=with_root, capture_output=True, text=True, check=False).returncode == 0


def test_each_listed_project_gets_its_own_commands(with_root: Path):
    _init(with_root)
    commands = _commands(with_root)
    for folder in LISTED:
        line = next(line for line in commands if line.startswith(f"- In `{folder}`"))
        run = f"uv run --directory {folder}"
        for command in (f"uv sync --directory {folder}", f"{run} pytest", f"{run} ruff check .",
                        f"{run} ruff format --check ."):  # fmt: skip
            assert f"`{command}`" in line
    assert commands[0] == "- Install: `uv sync`" and commands[-1] == "- Check the standard: `swerepo check`"


def test_without_a_root_project_only_the_services_commands_are_listed(rootless: Path):
    """Finding 3: AGENTS.md and CONTRIBUTING.md named `uv sync` and `uv run pytest` at a root with no project."""
    _init(rootless)
    commands = _commands(rootless)
    assert not [line for line in commands if line.startswith(("- Install", "- Test", "- Lint"))], commands
    assert [line.split("`")[3] for line in commands[:-1]] == [f"uv sync --directory {f}" for f in LISTED]
    contributing = (rootless / "CONTRIBUTING.md").read_text()
    assert f"`uv run --directory {ORCHESTRATOR} pytest`" in contributing and "`uv run pytest`" not in contributing


def _init_unlisted(root: Path, *more: str):
    """init with no project listed: without a root project, no swerepo-ci.yml."""
    args = ["init", "--path", str(root), "--no-seamspec", "--mode", "solo", "--code-owner", "none", "--editors",
            "none", "--yes", *more]  # fmt: skip
    done = CliRunner().invoke(app, args)
    assert done.exit_code == 0, done.output
    return done


def test_without_a_root_project_the_listed_services_get_ci_and_ci_ok(rootless: Path):
    """0.4 (ADR-20261207-7a95, change A): the listed services' jobs, no root jobs, and ci-ok required again."""
    _init(rootless)
    jobs = workflow_jobs((rootless / ".github/workflows/swerepo-ci.yml").read_text())
    for folder in LISTED:
        job = folder.split("/")[1]
        assert {f"lint-services-{job}", f"test-services-{job}", f"test-macos-services-{job}"} <= set(jobs)
    assert not {"lint", "test", "test-macos"} & set(jobs)
    assert set(jobs["ci-ok"]) == set(jobs) - {"ci-ok"}
    assert github.requires_ci_ok({"rules": _rules(rootless)})
    assert "Nothing to do." in _init(rootless).output


def test_without_swerepo_ci_yml_the_ruleset_requires_no_ci_ok(rootless: Path):
    """Blocker 2: with no root project and no project listed there's no swerepo-ci.yml, so a ruleset requiring ci-ok
    would wait for it forever and the branch would never be protected. It requires no check; the rest stay."""
    done = _init_unlisted(rootless)
    assert not (rootless / ".github/workflows/swerepo-ci.yml").exists()
    rules = _rules(rootless)
    assert [rule["type"] for rule in rules] == ["deletion", "non_fast_forward", "pull_request", "copilot_code_review"]
    assert not github.requires_ci_ok({"rules": rules})
    assert "no required check, since there's no swerepo-ci.yml" in done.output
    recorded = tomllib.loads((rootless / ".swerepo.toml").read_text())["files"][".github/swerepo/ruleset.json"]
    assert recorded["inputs"]["ci_ok"] == "false"
    assert rebuild.github_inputs(rebuild._github_from(recorded["inputs"])) == recorded["inputs"]  # rebuilds the same
    assert "Nothing to do." in _init_unlisted(rootless).output


def test_with_a_root_project_the_ruleset_still_requires_ci_ok(with_root: Path):
    _init(with_root)
    assert github.requires_ci_ok({"rules": _rules(with_root)})
    recorded = tomllib.loads((with_root / ".swerepo.toml").read_text())["files"][".github/swerepo/ruleset.json"]
    assert "ci_ok" not in recorded["inputs"]  # earlier records stay as they were


def test_plain_init_without_a_root_project_names_the_services(rootless: Path):
    """Finding 4: with no flags, the plan never mentioned the services or --projects."""
    done = CliRunner().invoke(app, ["init", "--path", str(rootless), "--dry-run"])
    assert done.exit_code == 0, done.output
    output = " ".join(done.output.split())
    assert f"--projects {CRON},{HARNESS},{ORCHESTRATOR} gives them jobs and Dependabot" in output  # Rust too (0.5)
    assert "v0.4" not in output


def test_a_rust_service_is_named_for_what_it_is(with_root: Path):
    """Finding 5: listing it said only "has no pyproject.toml", check's next step suggested --projects for it, and
    the plan named an internal phase. From 0.5 (ADR-20261208-4d3b) --projects lists it, with Rust jobs of its own."""
    listed = CliRunner().invoke(app, ["init", "--path", str(with_root), "--dry-run", "--projects", HARNESS])
    assert listed.exit_code == 0, listed.output
    plan = CliRunner().invoke(app, ["init", "--path", str(with_root), "--dry-run"])
    note = " ".join(next(line for line in plan.output.splitlines() if HARNESS in line).split())
    assert "Phase 5" not in note and f"--projects {HARNESS} gives it jobs" in note
    _init(with_root)
    finding = next(f for f in run_check(with_root).findings if f.item == f"ci.projects:{HARNESS}")
    assert finding.status == MISSING and HARNESS in (finding.fix or "") and "--projects" in (finding.fix or "")
    assert f"`{HARNESS}` (rust)" in (with_root / "SPEC.md").read_text()  # the root spec lists every service


def test_each_service_is_named_in_its_adr_readme_and_in_check(with_root: Path):
    """Finding 6: a service's ADR README named the root project, and check's index lines didn't say whose."""
    _init(with_root)
    for folder in LISTED:
        readme = (with_root / folder / "docs/adr/README.md").read_text()
        assert f"runtime dependencies of {folder} are" in readme and "of platform" not in readme
    found = {f.item: f for f in run_check(with_root).findings}
    for folder in LISTED:
        index = found[f"docs.adr-index.{folder}"]
        assert index.status == OK and index.message.startswith(f"{folder}'s ADR index matches")
    assert found["docs.adr-index"].message.startswith("ADR index matches")


def test_whats_left_adds_each_services_ci_tools(with_root: Path):
    """Found re-running the trial: "What's left" named only the root's `uv add --dev ruff`, while each listed
    service's lint job needs ruff too. The trial's repositories had a first commit, as here."""
    commit(with_root, "Three services")
    done = _init(with_root)
    left = done.output.split("What's left", 1)[1].splitlines()
    at = next(i for i, line in enumerate(left) if line.endswith(". add the tools CI runs:"))
    runs = [line.strip() for line in left[at + 1 : at + 4]]  # one command a line (trials after PR #41)
    assert runs[0].startswith("uv add --dev ") and runs[0].endswith(" ruff")
    for folder, run in zip(LISTED, runs[1:], strict=True):
        assert run.startswith(f"uv add --directory {folder} --dev ") and run.endswith(" ruff")


# --- Gemini's review of these fixes (P10-T) -------------------------------------------------------------------------


def _run(root: Path, *args: str):
    editors = ["--editors", "none"] if "agents" in " ".join(args) else []  # it needs the agents component
    done = CliRunner().invoke(app, ["init", "--path", str(root), *editors, *args])
    assert done.exit_code == 0, done.output
    return done


@pytest.mark.parametrize(
    ("files", "install"),
    [({"poetry.lock": "# poetry\n"}, "poetry install"), ({}, "uv sync")],
    ids=["poetry", "no-project-table"],
)
def test_a_project_uv_doesnt_install_gets_its_own_commands(tmp_path: Path, files: dict[str, str], install: str):
    """P10-T01: with no root project, a listed project uv doesn't install (Poetry's, or one with no `[project]`) left
    no commands at all, and init stopped on an IndexError."""
    api = "services/api"
    pyproject = PYPROJECT.format(name="api") if files else "[tool.pytest.ini_options]\n"
    root = make(git_init(tmp_path / "poetry"), {f"{api}/pyproject.toml": pyproject,
                                                **{f"{api}/{name}": text for name, text in files.items()}})  # fmt: skip
    _run(root, "--only", "docs,agents,github", "--projects", api, "--service-docs", "--mode", "solo",
         "--code-owner", "none", "--yes")  # fmt: skip
    line = next(line for line in _commands(root) if line.startswith(f"- In `{api}`"))
    assert f"`(cd {api} && {install})`" in line
    assert f"`(cd {api} && " in (root / ".github/pull_request_template.md").read_text()


def test_a_rust_root_isnt_a_python_project(rootless: Path):
    """P10-T02, first case: a root Cargo.toml made the root a project, so AGENTS.md listed `uv sync` there. From 0.5
    (ADR-20261208-4d3b) the root's Cargo workspace has Rust commands of its own, never Python's."""
    make(rootless, {"Cargo.toml": '[workspace]\nmembers = ["services/harness-service"]\n'})
    _init(rootless)
    commands = _commands(rootless)
    root = [line for line in commands if line.startswith(("- Install", "- Test", "- Lint"))]
    assert root == [
        "- Install: `cargo build --workspace`",
        "- Test: `cargo test --workspace`",
        "- Lint: `cargo fmt --all --check` and `cargo clippy --workspace --all-targets -- -D warnings`",
    ]
    assert not any("uv sync`" in line and "--directory" not in line for line in commands)
    assert any(line.startswith(f"- In `{ORCHESTRATOR}`") for line in commands)


def test_plain_init_without_a_root_project_names_the_same_commands_everywhere(rootless: Path):
    """P10-T02, second case: without --projects, AGENTS.md listed no commands while CONTRIBUTING.md and the runbook
    named `uv sync` and `uv run pytest` at a root with no project. Each Python project found has its own now, and
    from 0.5 each Rust or Go one too (review P12-F05)."""
    _run(rootless, "--only", "docs,agents", "--yes")
    commands = _commands(rootless)
    assert sorted(line.split("`")[1] for line in commands) == sorted([*LISTED, HARNESS, "swerepo check"]), commands
    harness = next(line for line in commands if line.startswith(f"- In `{HARNESS}`"))
    assert f"`(cd {HARNESS} && cargo test --workspace)`" in harness and "uv " not in harness
    for text in ((rootless / "CONTRIBUTING.md").read_text(), (rootless / "docs/agents/prepare-pr.md").read_text()):
        assert f"`uv run --directory {CRON} pytest`" in text and "`uv run pytest`" not in text


def test_listing_projects_on_a_set_up_repository_brings_their_commands(with_root: Path):
    """P10-T03: `init --projects` on a repository set up before had swerepo-ci.yml leave the services out of the
    root's tests while AGENTS.md and prepare-pr.md kept plain `uv run pytest` until a `swerepo update`."""
    _run(with_root, "--only", "docs,agents,ci", "--yes")
    commit(with_root, "Set up")
    done = _run(with_root, "--only", "docs,agents,ci", "--projects", ",".join(LISTED), "--yes")
    assert "`swerepo update` brings them in" not in done.output
    ignore = f"uv run pytest --ignore={ORCHESTRATOR} --ignore={CRON}"
    commands = _commands(with_root)
    assert f"- Test: `{ignore}`" in commands and any(line.startswith(f"- In `{CRON}`") for line in commands)
    assert f"`{ignore}`" in (with_root / "docs/agents/prepare-pr.md").read_text()
    commit(with_root, "Services listed")
    assert "Nothing to do." in _run(with_root, "--only", "docs,agents,ci", "--projects", ",".join(LISTED)).output


def test_ci_ok_comes_back_once_the_workflow_can_be_written(rootless: Path):
    """P10-T04, first case: once a root project made swerepo-ci.yml possible, `init --only github` kept the ruleset
    without ci-ok while its note said ci-ok was required."""
    _init(rootless)
    make(rootless, {"pyproject.toml": PYPROJECT.format(name="platform"), "uv.lock": "version = 1\n"})
    done = _run(rootless, "--only", "github", "--yes")
    assert github.requires_ci_ok({"rules": _rules(rootless)})
    assert "ci-ok required" in done.output
    recorded = tomllib.loads((rootless / ".swerepo.toml").read_text())["files"][".github/swerepo/ruleset.json"]
    assert "ci_ok" not in recorded["inputs"]


def test_the_mode_note_names_the_checks_still_required(rootless: Path):
    """P10-T04, second case: with a check of the person's own required, the note said "no required check"."""
    _init_unlisted(rootless)
    state = rootless / ".swerepo.toml"
    state.write_text(state.read_text().replace("[github]\n", '[github]\nextra_required_checks = ["cargo-test"]\n', 1))
    (rootless / ".github/swerepo/ruleset.json").unlink()
    done = _run(rootless, "--only", "github", "--yes")
    assert "cargo-test required, no ci-ok since there's no swerepo-ci.yml" in " ".join(done.output.split())
    assert github.required_checks({"rules": _rules(rootless)}) == ["cargo-test"]


def test_a_deleted_workflow_with_no_root_project_drops_ci_ok(with_root: Path):
    """P10-T04, third case: swerepo-ci.yml's record in .swerepo.toml kept ci-ok required after the workflow and the
    root project were gone, with no project listed to give CI jobs. With listed services, 0.4 gives them jobs, so
    ci-ok stays required (change A)."""
    _init_unlisted(with_root)
    for name in ("pyproject.toml", "uv.lock", "tests/test_layout.py", ".github/workflows/swerepo-ci.yml"):
        (with_root / name).unlink()
    done = _run(with_root, "--only", "github", "--yes")
    assert not github.requires_ci_ok({"rules": _rules(with_root)})
    assert "no required check, since there's no swerepo-ci.yml" in " ".join(done.output.split())
    _init(with_root)  # the services listed: their jobs, and ci-ok again
    assert (with_root / ".github/workflows/swerepo-ci.yml").is_file()
    assert github.requires_ci_ok({"rules": _rules(with_root)})


def test_the_roots_tests_are_its_own_not_the_services(tmp_path: Path):
    """P10-T05: a root project with no tests of its own, beside listed services with theirs: the root's pytest
    ignores their folders and collects nothing (exit 5), yet neither init nor check said so."""
    root = make(git_init(tmp_path / "platform"), {"pyproject.toml": PYPROJECT.format(name="platform"),
                                                   "uv.lock": "version = 1\n", **_services()})  # fmt: skip
    done = _init(root)
    assert "no tests yet: the test job fails until there is one" in " ".join(done.output.split())
    found = {f.item: f for f in run_check(root).findings}
    assert found["ci.tests"].status == MISSING
    assert f"ci.tests.{CRON}" not in found  # each service has its own


def test_the_release_ruleset_without_a_workflow_keeps_the_persons_checks():
    """P10-T06: ruleset@3 and ruleset-release@2 without ci-ok, with and without checks of the person's own."""
    for extra in ((), ("cargo-test",)):
        settings = github.Settings("team", "@org/team", True, extra, ("squash", "merge"), ci_ok=False,
                                   merge_refs=("refs/heads/release",))  # fmt: skip
        for name in ("ruleset", "ruleset-release"):
            assert github.required_checks(json.loads(github.render(name, settings)[1])) == list(extra)


def test_a_services_stale_index_and_another_languages_release_are_named(with_root: Path):
    """P10-T07: check's out-of-date index didn't say whose, and a TypeScript folder was told Go and Rust's release."""
    _init(with_root)
    (with_root / CRON / "docs/adr/ADR-20261207-abcd-a-decision.md").write_text("# A decision\n\nStatus: ACCEPTED\n")
    index = next(f for f in run_check(with_root).findings if f.item == f"docs.adr-index.{CRON}")
    assert index.message.startswith(f"{CRON}'s ADR index out of date")
    make(with_root, {"apps/web/package.json": "{}\n", "apps/web/tsconfig.json": "{}\n"})
    refused = CliRunner().invoke(app, ["init", "--path", str(with_root), "--dry-run", "--projects", "apps/web"])
    assert refused.exit_code == 2 and "(TypeScript isn't supported yet)" in " ".join(refused.output.split())
