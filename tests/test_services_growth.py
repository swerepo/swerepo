"""Services keep their own progress, and a repository that grows services is told what to run (ADR-20261207-b1dd):
the owner's questions after the multi-service trial, 2026-12-07."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo.cli import app

ORDERS, PAYMENTS = "services/orders", "services/payments"
PYPROJECT = '[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.12"\ndependencies = []\n'
TEST = "def test_ok():\n    assert True\n"


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


def _findings(root: Path, *extra: str) -> dict[str, dict]:
    done = _cli("check", "--path", str(root), "--json", *extra)
    assert done.exit_code in (0, 1), done.output
    return {f["item"]: f for f in json.loads(done.output)["findings"]}


def _service(name: str) -> dict[str, str]:
    return {"pyproject.toml": PYPROJECT.format(name=name), "uv.lock": "version = 1\n", "tests/test_ok.py": TEST}


@pytest.fixture
def services(tmp_path: Path) -> Path:
    """A root project and two services, set up with service docs."""
    root = git_init(tmp_path / "shop")
    files = {**_service("shop")}
    for folder in (ORDERS, PAYMENTS):
        files |= {f"{folder}/{name}": text for name, text in _service(folder.split("/")[1]).items()}
    make(root, files)
    done = _cli("init", "--path", str(root), "--only", "docs,agents", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS}", "--service-docs", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    return root


def test_each_service_keeps_its_own_progress(services: Path):
    for folder in (ORDERS, PAYMENTS):
        assert "## Now" in (services / folder / "docs/PROGRESS.md").read_text()
    again = _cli("init", "--path", str(services), "--only", "docs,agents", "--editors", "none", "--yes")
    assert again.exit_code == 0 and "Nothing to do." in again.output  # written once, as the root's
    found = _findings(services, "--only", "docs")
    assert found[f"docs.progress.{ORDERS}"]["status"] == "ok"
    (services / PAYMENTS / "docs/PROGRESS.md").unlink()
    missing = _findings(services, "--only", "docs")[f"docs.progress.{PAYMENTS}"]
    assert missing["status"] == "missing" and missing["fix"] == "swerepo init --only docs"


def test_a_services_own_progress_file_is_followed(tmp_path: Path):
    root = git_init(tmp_path / "shop")
    make(root, {**_service("shop"), **{f"{ORDERS}/{n}": t for n, t in _service("orders").items()},
                f"{ORDERS}/PROGRESS.md": "# Our progress\n"})  # fmt: skip
    done = _cli("init", "--path", str(root), "--only", "docs", "--projects", ORDERS, "--service-docs", "--yes")
    assert done.exit_code == 0, done.output
    assert not (root / ORDERS / "docs/PROGRESS.md").exists()
    assert (root / ORDERS / "PROGRESS.md").read_text() == "# Our progress\n"
    assert _findings(root, "--only", "docs")[f"docs.progress.{ORDERS}"]["message"].endswith(f"({ORDERS}/PROGRESS.md)")


def test_a_progress_entry_in_a_services_own_folder_counts(services: Path):
    commit(services, "Set up")
    git(services, "checkout", "-q", "-b", "feature")
    make(services, {f"{ORDERS}/src/orders.py": "X = 1\n"})
    found = _findings(services, "--only", "docs", "--base", "main")
    assert found["pr.progress"]["status"] == "missing"
    assert found["pr.progress"]["message"].endswith(f"in docs/progress/ or {ORDERS}/docs/progress/")
    make(services, {f"{ORDERS}/docs/progress/20261207-orders-x.md": "# X\n"})
    found = _findings(services, "--only", "docs", "--base", "main")
    assert found["pr.progress"]["status"] == "ok"


def test_progress_scope_shows_a_services_own(services: Path):
    make(services, {f"{ORDERS}/docs/PROGRESS.md": "# Progress\n\n## Now\n\n- Refunds\n\n## Next\n\n- Invoices\n",
                    f"{ORDERS}/docs/progress/20261207-refunds.md": "# Refunds started\n"})  # fmt: skip
    done = _cli("progress", "--path", str(services), "--scope", ORDERS)
    assert done.exit_code == 0, done.output
    assert "- Refunds" in done.output and "- Invoices" in done.output and "# Refunds started" in done.output
    assert f"## Latest entries in {ORDERS}/docs/progress/" in done.output
    assert _cli("progress", "--path", str(services), "--scope", "services/unknown").exit_code == 2


def test_the_agents_read_and_write_a_services_own_progress(services: Path):
    agents = (services / "AGENTS.md").read_text()
    rules = {line.split(". ", 1)[0]: line for line in agents.splitlines() if line.split(". ", 1)[0].isdigit()}
    assert "`swerepo progress --scope <service>`" in rules["1"] and "also read its own progress" in rules["1"]
    assert "that service's own progress folder" in rules["3"] and "crosses services adds it here" in rules["3"]
    assert "run `swerepo check` and follow its Next" in rules["11"]
    assert "that service's own progress folder" in (services / "docs/agents/prepare-pr.md").read_text()


def test_every_repository_is_told_to_run_check_after_a_project_moves(tmp_path: Path):
    root = make(git_init(tmp_path / "one"), _service("one"))
    assert _cli("init", "--path", str(root), "--only", "agents", "--editors", "none", "--yes").exit_code == 0
    agents = (root / "AGENTS.md").read_text()
    assert "11. After adding, moving or removing a project" in agents and "--scope" not in agents


@pytest.fixture
def grown(tmp_path: Path) -> Path:
    """One project at the root, set up, then moved into services/ beside a second one."""
    root = make(git_init(tmp_path / "orders"), _service("orders"))
    done = _cli("init", "--path", str(root), "--only", "docs,agents,ci", "--editors", "none", "--yes")
    assert done.exit_code == 0, done.output
    commit(root, "Set up")
    (root / ORDERS).mkdir(parents=True)
    git(root, "mv", "pyproject.toml", "uv.lock", "tests", ORDERS)
    make(root, {f"{PAYMENTS}/{name}": text for name, text in _service("payments").items()})
    commit(root, "Into services")
    return root


def test_check_tells_a_grown_repository_what_to_run(grown: Path):
    found = _findings(grown)
    services = found["docs.services"]
    assert services["status"] == "missing" and not services["blocking"]
    assert services["fix"] == f"swerepo init --projects {ORDERS},{PAYMENTS} --service-docs"
    workflow = found["ci.workflow"]  # the root's jobs install a project that is gone
    assert workflow["status"] == "missing" and "every pull request fails" in workflow["message"]
    assert f"swerepo init --only ci,github --projects {ORDERS},{PAYMENTS}" in workflow["fix"]
    assert found[f"ci.projects:{ORDERS}"]["fix"].startswith(f"swerepo init --projects {ORDERS},{PAYMENTS}")
    answered = _cli("init", "--path", str(grown), "--only", "docs", "--no-service-docs", "--yes")
    assert answered.exit_code == 0, answered.output
    assert "docs.services" not in _findings(grown)  # they share the root's: asked no more


def test_one_init_moves_a_grown_repository_to_services(grown: Path):
    done = _cli("init", "--path", str(grown), "--only", "docs,agents,ci", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS}", "--service-docs", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    output = " ".join(done.output.split())
    assert "`swerepo update` brings them in" not in output  # the commands came in this run (review P10-T03)
    assert f"move what each service does into its own spec ({ORDERS}/SPEC.md, {PAYMENTS}/SPEC.md)" in output
    agents = (grown / "AGENTS.md").read_text()
    assert f"`uv sync --directory {ORDERS}`" in agents and "- Install: `uv sync`" not in agents
    assert "docs.services" not in _findings(grown)


def test_a_service_with_its_own_layout_gets_no_docs_folder(tmp_path: Path):
    """A service that keeps its ADRs outside `docs/` (here `doc/decisions`) keeps its own layout: its progress starts
    at its root, beside its own folders, and SWERepo adds no `docs/` to it (locked rule inv_9f582759)."""
    root = git_init(tmp_path / "shop")
    make(root, {**_service("shop"), **{f"{ORDERS}/{n}": t for n, t in _service("orders").items()},
                f"{ORDERS}/doc/decisions/README.md": "# Our decisions\n"})  # fmt: skip
    done = _cli("init", "--path", str(root), "--only", "docs", "--projects", ORDERS, "--service-docs", "--yes")
    assert done.exit_code == 0, done.output
    assert not (root / ORDERS / "docs").exists() and (root / ORDERS / "PROGRESS.md").is_file()
    assert _findings(root, "--only", "docs")[f"docs.progress.{ORDERS}"]["status"] == "ok"
    make(root, {f"{ORDERS}/progress/20261207-refunds.md": "# Refunds started\n"})
    shown = _cli("progress", "--path", str(root), "--scope", ORDERS)
    assert shown.exit_code == 0 and f"## Latest entries in {ORDERS}/progress/" in shown.output


# --- Gemini's round 2 (P10-T08 to T11) --------------------------------------------------------------------------------


def test_the_no_root_project_path_warns_and_never_fails_ci(grown: Path):
    """P10-T08: after following ci.workflow's own fix (in 0.3, delete swerepo-ci.yml), check failed five `ci` items
    it gave no way to fix. From 0.4 they still only warn, each naming the init that writes the workflow back (review
    P11-D02 point 6)."""
    listed = _cli("init", "--path", str(grown), "--only", "docs,agents", "--editors", "none", "--projects",
                  f"{ORDERS},{PAYMENTS}", "--service-docs", "--yes")  # fmt: skip
    assert listed.exit_code == 0, listed.output
    (grown / ".github/workflows/swerepo-ci.yml").unlink()
    found = _findings(grown)
    ci = {item: f for item, f in found.items() if f["component"] == "ci"}
    assert not [item for item, f in ci.items() if f["status"] == "missing" and f["blocking"]], ci
    assert "without a root project, it covers the projects --projects lists" in ci["ci.workflow"]["message"]
    assert ci["ci.workflow"]["fix"] == "swerepo init --only ci,github" and "ci.linter" not in ci
    assert ci[f"ci.projects:{ORDERS}"]["message"] == f"{ORDERS}/ is listed; its CI jobs come with swerepo-ci.yml"
    assert "v0.4" not in " ".join(f["message"] + (f["fix"] or "") for f in ci.values())
    assert ci["ci.block:pyproject.toml"]["message"] == "pyproject.toml gone with the root project (SWERepo wrote it)"


def test_listing_projects_brings_dependabot_and_the_pr_template_along(tmp_path: Path):
    """P10-T09, first case: `init --projects` rewrote AGENTS.md but left an unchanged dependabot.yml and pull-request
    template on the old single project."""
    root = make(git_init(tmp_path / "shop"), _service("shop"))
    github = ["--mode", "solo", "--code-owner", "none", "--no-copilot-review"]
    done = _cli("init", "--path", str(root), "--only", "agents,github", "--editors", "none", *github, "--yes")
    assert done.exit_code == 0, done.output
    commit(root, "Set up")
    for folder in (ORDERS, PAYMENTS):
        make(root, {f"{folder}/{name}": text for name, text in _service(folder.split("/")[1]).items()})
    done = _cli("init", "--path", str(root), "--only", "agents,github", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS}", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    dependabot = (root / ".github/dependabot.yml").read_text()
    assert f'"/{ORDERS}"' in dependabot and f'"/{PAYMENTS}"' in dependabot
    assert f"--ignore={ORDERS}" in (root / ".github/pull_request_template.md").read_text()


def test_an_edited_agents_block_still_hears_about_update(tmp_path: Path):
    """P10-T09, second case: with the person's edits in AGENTS.md's block, `init --projects` keeps it for `update` to
    merge, and still says so."""
    root = make(git_init(tmp_path / "shop"), _service("shop"))
    assert _cli("init", "--path", str(root), "--only", "agents", "--editors", "none", "--yes").exit_code == 0
    agents = root / "AGENTS.md"
    agents.write_text(agents.read_text().replace("## Commands", "## Commands\n\nOur own note.", 1))
    commit(root, "Set up")
    for folder in (ORDERS, PAYMENTS):
        make(root, {f"{folder}/{name}": text for name, text in _service(folder.split("/")[1]).items()})
    done = _cli("init", "--path", str(root), "--only", "agents", "--editors", "none", "--projects",
                f"{ORDERS},{PAYMENTS}", "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert "`swerepo update` brings them in" in " ".join(done.output.split())
    assert "Our own note." in agents.read_text()


def test_a_progress_entry_counts_only_where_it_belongs(services: Path):
    """P10-T10: an entry in an untouched service's folder, or in a subfolder, passed `pr.progress`."""
    commit(services, "Set up")
    git(services, "checkout", "-q", "-b", "feature")
    make(
        services,
        {
            f"{ORDERS}/src/orders.py": "X = 1\n",
            f"{PAYMENTS}/docs/progress/20261207-x.md": "# X\n",
            f"{ORDERS}/docs/progress/notes/20261207-x.md": "# X\n",
            "docs/progress/old/20261207-x.md": "# X\n",
        },
    )
    assert _findings(services, "--only", "docs", "--base", "main")["pr.progress"]["status"] == "missing"
    make(services, {"docs/progress/20261207-x.md": "# X\n"})  # the root's counts for any change
    assert _findings(services, "--only", "docs", "--base", "main")["pr.progress"]["status"] == "ok"


def test_a_progress_file_leading_out_of_the_repository_is_refused(services: Path, tmp_path: Path):
    """P10-T11: check took a service's PROGRESS.md linked out of the repository as present, and `swerepo progress`
    read a root one."""
    outside = tmp_path / "outside.md"
    outside.write_text("# Elsewhere\n")
    (services / ORDERS / "docs/PROGRESS.md").unlink()
    (services / ORDERS / "docs/PROGRESS.md").symlink_to(outside)
    found = _findings(services, "--only", "docs")[f"docs.progress.{ORDERS}"]
    assert found["status"] == "missing" and "leads out of the repository" in found["message"]
    (services / "docs/PROGRESS.md").unlink()
    (services / "docs/PROGRESS.md").symlink_to(outside)
    refused = _cli("progress", "--path", str(services))
    assert refused.exit_code == 1 and "Elsewhere" not in refused.output


def test_the_services_hint_names_only_docs(grown: Path):
    """P10-T11: `swerepo init --no-service-docs` alone would plan every component."""
    assert (
        "(swerepo init --only docs --no-service-docs if they share the root's)"
        in _findings(grown)["docs.services"]["message"]
    )


# --- Gemini's round 3 (P10-T12, T13) ----------------------------------------------------------------------------------


@pytest.mark.parametrize("root_file", ["Cargo.toml", "setup.py"])
def test_a_root_with_a_project_still_fails_without_its_workflow(grown: Path, root_file: str):
    """P10-T12, first case: any project at the root (Rust, a setup.py) isn't the path without one, so a deleted
    swerepo-ci.yml still fails."""
    make(
        grown, {root_file: "[package]\nname = 'x'\n" if root_file == "Cargo.toml" else "from setuptools import setup\n"}
    )
    (grown / ".github/workflows/swerepo-ci.yml").unlink()
    workflow = _findings(grown, "--only", "ci")["ci.workflow"]
    assert workflow["status"] == "missing" and workflow["blocking"] and "v0.4" not in workflow["message"]


def test_without_a_setup_there_is_no_waiting(tmp_path: Path):
    """P10-T12: a monorepo never set up has nothing recorded to wait with."""
    root = make(git_init(tmp_path / "shop"), {f"{ORDERS}/{n}": t for n, t in _service("orders").items()})
    done = _cli("check", "--path", str(root), "--only", "ci")
    assert done.exit_code == 1, done.output


def test_an_unlisted_service_still_fails_while_ci_waits(grown: Path):
    """P10-T12, second case: on the path without a root project, an unlisted Python service only warned."""
    (grown / ".github/workflows/swerepo-ci.yml").unlink()
    found = _findings(grown, "--only", "ci")[f"ci.projects:{ORDERS}"]
    assert found["status"] == "missing" and found["blocking"]
    assert "gives it CI jobs" in found["fix"] and "v0.4" not in found["fix"]


def test_a_backfilled_service_entry_counts(services: Path):
    """P10-T13: a pull request that only adds a service's missing progress entry."""
    commit(services, "Set up")
    git(services, "checkout", "-q", "-b", "backfill")
    make(services, {f"{ORDERS}/docs/progress/20261207-backfill.md": "# Backfill\n"})
    assert _findings(services, "--only", "docs", "--base", "main")["pr.progress"]["status"] == "ok"


# --- Copilot's review of PR #41 ------------------------------------------------------------------------


@pytest.mark.parametrize("scope", [ORDERS, None], ids=["service", "root"])
def test_a_progress_entry_linked_out_of_the_repository_is_never_shown(services: Path, tmp_path: Path, scope):
    """An ordinary progress folder holding an entry linked to a file outside the repository: `swerepo progress`
    printed that file, for a service (`--scope`) and for the root alike."""
    outside = tmp_path / "secret.md"
    outside.write_text("# Not this repository's\n")
    folder = services / (f"{scope}/docs/progress" if scope else "docs/progress")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "20991231-entry.md").symlink_to(outside)
    refused = _cli("progress", "--path", str(services), *(["--scope", scope] if scope else []))
    assert refused.exit_code == 1, refused.output
    assert "Not this repository's" not in refused.output and "leads out of the repository" in refused.output


def test_a_folder_name_that_isnt_plain_never_becomes_a_command(tmp_path: Path):
    """With no root project, plain init named every Python project it found, unchecked: a folder called
    `services/api;echo INJECTED` gave `uv sync --directory services/api;echo INJECTED`, a second command."""
    bad = "services/api;echo INJECTED"
    files = {f"{folder}/{name}": text for folder in (bad, ORDERS) for name, text in _service("svc").items()}
    root = make(git_init(tmp_path / "rootless"), files)
    done = _cli("init", "--path", str(root), "--only", "docs,agents", "--editors", "none", "--yes")
    assert done.exit_code == 0, done.output
    for name in ("AGENTS.md", "README.md", "CONTRIBUTING.md", "docs/agents/prepare-pr.md"):
        text = (root / name).read_text()
        assert "INJECTED" not in text, name
    assert f"uv sync --directory {ORDERS}" in (root / "AGENTS.md").read_text()


def test_an_edited_workflow_that_tests_the_services_is_not_failed(grown: Path):
    """After the code moved into a service, a workflow the person changed to install and test there was still failed
    as one that installs the gone root project, with a fix that deleted it."""
    workflow = grown / ".github/workflows/swerepo-ci.yml"
    text = workflow.read_text()
    assert "- run: uv sync --locked\n" in text and "- run: uv run pytest\n" in text
    text = text.replace("- run: uv sync --locked\n", f"- run: uv sync --locked --directory {ORDERS}\n")
    workflow.write_text(text.replace("- run: uv run pytest\n", f"- run: uv run --directory {ORDERS} pytest\n"))
    found = _findings(grown)["ci.workflow"]
    assert found["status"] == "ok", found


def test_readme_contributing_and_prepare_pr_name_the_services_commands(tmp_path: Path):
    """With a root project and a listed service, AGENTS.md named the service's commands, but README, CONTRIBUTING and
    prepare-pr.md named only the root's, whose pytest leaves the service out: following them never tested it."""
    root = make(
        git_init(tmp_path / "shop"), {**_service("shop"), **{f"{ORDERS}/{n}": t for n, t in _service("orders").items()}}
    )
    done = _cli(
        "init", "--path", str(root), "--only", "docs,agents", "--editors", "none", "--projects", ORDERS, "--yes"
    )
    assert done.exit_code == 0, done.output
    test = f"uv run --directory {ORDERS} pytest"
    assert f"uv sync --directory {ORDERS}" in (root / "README.md").read_text()
    assert test in (root / "README.md").read_text()
    for name in ("CONTRIBUTING.md", "docs/agents/prepare-pr.md"):
        text = (root / name).read_text()
        assert test in text and f"--ignore={ORDERS}" in text, name  # the root's, then the service's


def test_each_services_commands_start_at_the_root(tmp_path: Path):
    """In a repository without a root project, two Poetry services' install lines (`cd services/a && poetry install`,
    then `cd services/b && …`) left the shell in the first folder, so the second failed."""
    poetry = '[tool.poetry]\nname = "{name}"\n[tool.pytest.ini_options]\n'
    files = {f"{folder}/{name}": text for folder in (ORDERS, PAYMENTS)
             for name, text in {"pyproject.toml": poetry.format(name=folder), "poetry.lock": "# poetry\n",
                                "tests/test_ok.py": TEST}.items()}  # fmt: skip
    root = make(git_init(tmp_path / "rootless"), files)
    done = _cli("init", "--path", str(root), "--only", "docs", "--yes")
    assert done.exit_code == 0, done.output
    readme = (root / "README.md").read_text()
    lines = [line for line in readme.splitlines() if "poetry install" in line]
    assert len(lines) == 2, readme
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "ran.log"
    (bin_dir / "poetry").write_text(f'#!/bin/sh\npwd >> "{log}"\n')
    (bin_dir / "poetry").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    ran = subprocess.run(
        ["sh", "-ec", "\n".join(lines)], cwd=root, env=env, capture_output=True, text=True, check=False
    )
    assert ran.returncode == 0, ran.stderr
    assert [Path(p).resolve() for p in log.read_text().split()] == [(root / f).resolve() for f in (ORDERS, PAYMENTS)]


def test_an_empty_project_list_drops_the_listed_ones(tmp_path: Path):
    """`init --projects ''` cleared the CI jobs and the recorded list, but AGENTS.md kept `--ignore=<service>` and the
    service's commands, and dependabot.yml kept the service."""
    root = make(git_init(tmp_path / "shop"), _service("shop"))
    make(root, {f"{ORDERS}/{name}": text for name, text in _service("orders").items()})
    github = ["--mode", "solo", "--code-owner", "none", "--no-copilot-review"]
    for projects in (ORDERS, ""):
        done = _cli("init", "--path", str(root), "--only", "agents,github", "--editors", "none", *github,
                    "--projects", projects, "--yes")  # fmt: skip
        assert done.exit_code == 0, done.output
        if projects:
            assert f"--ignore={ORDERS}" in (root / "AGENTS.md").read_text()
            commit(root, "Listed")
    assert ORDERS not in (root / "AGENTS.md").read_text()
    assert f'"/{ORDERS}"' not in (root / ".github/dependabot.yml").read_text()
