"""Rule: in a monorepo, services keep their own ADRs and specs when asked (`--service-docs`; review P10-D, change A;
ADR-20261204-8a90 points 1 and 2). Each listed project gets its own ADR folder with its own index and a spec, the root
spec lists the services, `adr new --scope` writes into a project's folder, `adr index` keeps every index, `check`
looks at each project, and a new dependency in a project needs an ADR in that project's folder or the root's. Without
`--service-docs`, nothing is written in the project folders. Everything goes through the command line, on a temporary
repository, with a `gh` that fails on PATH so nothing reaches GitHub."""

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t",
       "-c", "user.email=t@example.com"]  # fmt: skip
ORDERS, PAYMENTS = "services/orders", "services/payments"
PYPROJECT = '[project]\nname = "{name}"\nrequires-python = ">=3.12"\ndependencies = ["typer>=0.12"]\n'


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


@pytest.fixture
def monorepo(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "shop"
    for folder, name in (("", "shop"), (ORDERS, "orders"), (PAYMENTS, "payments")):
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / "pyproject.toml").write_text(PYPROJECT.format(name=name))
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    offline = tmp_path / "offline"
    offline.mkdir()
    (offline / "gh").write_text("#!/bin/sh\necho 'not logged in' >&2\nexit 1\n")
    (offline / "gh").chmod((offline / "gh").stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{offline}{os.pathsep}{os.environ['PATH']}")
    return root


def _offline(tmp_path: Path, monkeypatch) -> None:
    offline = tmp_path / "offline"
    offline.mkdir(exist_ok=True)
    (offline / "gh").write_text("#!/bin/sh\necho 'not logged in' >&2\nexit 1\n")
    (offline / "gh").chmod((offline / "gh").stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{offline}{os.pathsep}{os.environ['PATH']}")


def _init(root: Path, *extra: str):
    return _cli("init", "--path", str(root), "--only", "docs", "--projects", f"{ORDERS},{PAYMENTS}", *extra, "--yes")


def _findings(root: Path, *extra: str) -> dict[str, dict]:
    result = _cli("check", "--path", str(root), "--only", "docs", "--json", *extra)
    assert result.exit_code in (0, 1), result.output
    return {f["item"]: f for f in json.loads(result.output)["findings"]}


def _git(root: Path, *args: str) -> None:
    subprocess.run([*GIT, "-C", str(root), *args], check=True, capture_output=True)


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def test_without_service_docs_the_project_folders_are_left_alone(monorepo: Path):
    before = {project: _files(monorepo / project) for project in (ORDERS, PAYMENTS)}
    done = _init(monorepo)
    assert done.exit_code == 0, done.output
    for project in (ORDERS, PAYMENTS):
        assert _files(monorepo / project) == before[project]  # nothing written in them at all
    scoped = _cli("adr", "new", "--path", str(monorepo), "--scope", ORDERS, "Title")
    assert scoped.exit_code == 2 and not (monorepo / ORDERS / "docs").exists()


def test_each_service_keeps_its_own_adrs_and_spec(monorepo: Path):
    done = _init(monorepo, "--service-docs")
    assert done.exit_code == 0, done.output
    for project in (ORDERS, PAYMENTS):
        readme = (monorepo / project / "docs/adr/README.md").read_text()
        assert "<!-- swerepo:adr-index:begin -->" in readme
        assert (monorepo / project / "docs/adr/TEMPLATE.md").is_file() and (monorepo / project / "SPEC.md").is_file()
        assert f"]({project}/SPEC.md)" in (monorepo / "SPEC.md").read_text()  # the root spec lists the services
    again = _init(monorepo, "--service-docs")
    assert again.exit_code == 0 and "Nothing to do." in again.output  # written once

    # adr new --scope: into that project's folder and its index only; an unlisted project is wrong usage
    new = _cli("adr", "new", "--path", str(monorepo), "--scope", ORDERS, "Orders keep an event log")
    assert new.exit_code == 0, new.output
    created = list((monorepo / ORDERS / "docs/adr").glob("ADR-*-orders-keep-an-event-log.md"))
    assert len(created) == 1 and created[0].stem[:18] in (monorepo / ORDERS / "docs/adr/README.md").read_text()
    assert not list((monorepo / "docs/adr").glob("ADR-*.md"))
    assert created[0].stem[:18] not in (monorepo / "docs/adr/README.md").read_text()  # not in the root's index
    assert created[0].stem[:18] not in (monorepo / PAYMENTS / "docs/adr/README.md").read_text()
    unknown = _cli("adr", "new", "--path", str(monorepo), "--scope", "services/nope", "Title")
    assert unknown.exit_code == 2

    # check looks at each project, and adr index brings every index up to date
    found = _findings(monorepo)
    for project in (ORDERS, PAYMENTS):
        for item in ("docs.adr", "docs.adr-index", "docs.spec"):
            assert found[f"{item}.{project}"]["status"] == "ok", (item, project)
    (monorepo / PAYMENTS / "docs/adr/ADR-20261205-aaaa-cards.md").write_text("---\ntitle: Cards\n---\n# Cards\n")
    (monorepo / ORDERS / "SPEC.md").unlink()
    found = _findings(monorepo)
    assert found[f"docs.adr-index.{PAYMENTS}"]["status"] == "missing"
    assert found[f"docs.spec.{ORDERS}"]["status"] == "missing"
    index = _cli("adr", "index", "--path", str(monorepo))
    assert index.exit_code == 0, index.output
    assert "ADR-20261205-aaaa" in (monorepo / PAYMENTS / "docs/adr/README.md").read_text()
    assert _findings(monorepo)[f"docs.adr-index.{PAYMENTS}"]["status"] == "ok"


def test_a_new_dependency_in_a_service_needs_an_adr_there_or_at_the_root(monorepo: Path):
    assert _init(monorepo, "--service-docs").exit_code == 0
    _git(monorepo, "add", "-A")
    _git(monorepo, "commit", "-q", "-m", "start")
    _git(monorepo, "checkout", "-q", "-b", "feature")
    for project, dependency in ((ORDERS, "httpx"), (PAYMENTS, "stripe")):
        path = monorepo / project / "pyproject.toml"
        path.write_text(path.read_text().replace('"typer>=0.12"', f'"typer>=0.12", "{dependency}"'))
    found = _findings(monorepo, "--base", "main")
    assert found[f"pr.dependencies.{ORDERS}"]["status"] == "missing"
    assert found[f"pr.dependencies.{PAYMENTS}"]["status"] == "missing"
    (monorepo / ORDERS / "docs/adr/ADR-20261205-bbbb-httpx.md").write_text("# Use httpx\n")
    found = _findings(monorepo, "--base", "main")
    assert found[f"pr.dependencies.{ORDERS}"]["status"] == "ok"  # its own folder counts for it
    assert found[f"pr.dependencies.{PAYMENTS}"]["status"] == "missing"  # ... and for no other project
    (monorepo / "docs/adr/ADR-20261205-cccc-stripe.md").write_text("# Use stripe\n")
    assert _findings(monorepo, "--base", "main")[f"pr.dependencies.{PAYMENTS}"]["status"] == "ok"  # the root's counts


def test_a_full_init_without_a_root_project_still_lists_the_services(tmp_path: Path, monkeypatch):
    """With no pyproject.toml at the root, a full `init --projects --service-docs` records the listed projects, so
    `adr new --scope` and `check` see them, writes swerepo-ci.yml with each project's own jobs and none for the root
    (ADR-20261207-7a95, change A), and a second run has nothing to do."""
    root = tmp_path / "rootless"
    for folder, name in ((ORDERS, "orders"), (PAYMENTS, "payments")):
        (root / folder).mkdir(parents=True)
        (root / folder / "pyproject.toml").write_text(PYPROJECT.format(name=name))
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    _offline(tmp_path, monkeypatch)
    args = ["init", "--path", str(root), "--projects", f"{ORDERS},{PAYMENTS}", "--service-docs", "--no-seamspec",
            "--mode", "solo", "--code-owner", "none", "--editors", "none", "--yes"]  # fmt: skip
    done = _cli(*args)
    assert done.exit_code == 0, done.output
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    jobs = {line[2:-1] for line in workflow.splitlines() if line.startswith("  ") and not line.startswith("   ")
            and line.endswith(":")}  # fmt: skip
    for name in ("orders", "payments"):
        assert {f"lint-services-{name}", f"test-services-{name}", f"test-macos-services-{name}"} <= jobs, jobs
    assert not {"lint", "test", "test-macos"} & jobs, jobs
    again = _cli(*args)
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output
    assert _cli("adr", "new", "--path", str(root), "--scope", ORDERS, "Orders keep an event log").exit_code == 0
    assert len(list((root / ORDERS / "docs/adr").glob("ADR-*-orders-keep-an-event-log.md"))) == 1
    assert not list(root.glob("docs/adr/ADR-*.md"))  # into that project's folder only
    found = _findings(root)
    for project in (ORDERS, PAYMENTS):
        for item in ("docs.adr", "docs.adr-index", "docs.spec"):
            assert found[f"{item}.{project}"]["status"] == "ok", (item, project)


def test_a_services_own_adr_folder_is_followed_as_it_is(monorepo: Path):
    """A service whose ADRs already live in a folder of its own (here `doc/decisions`, its own names, no index of
    SWERepo's) keeps it: nothing is written there or in `docs/adr`, `check` counts its records, `adr index` leaves it
    alone, and the other services get their own folders as usual."""
    decisions = monorepo / PAYMENTS / "doc/decisions"
    decisions.mkdir(parents=True)
    (decisions / "README.md").write_text("# Payments decisions\n")
    (decisions / "0001-use-stripe.md").write_text("# Use Stripe\n")
    done = _init(monorepo, "--service-docs")
    assert done.exit_code == 0, done.output
    assert not (monorepo / PAYMENTS / "docs").exists()
    assert sorted(p.name for p in decisions.iterdir()) == ["0001-use-stripe.md", "README.md"]
    assert (decisions / "README.md").read_text() == "# Payments decisions\n"
    found = _findings(monorepo)
    assert found[f"docs.adr.{PAYMENTS}"]["status"] == "ok" and "1 files" in found[f"docs.adr.{PAYMENTS}"]["message"]
    assert f"docs.adr-index.{PAYMENTS}" not in found and found[f"docs.adr-index.{ORDERS}"]["status"] == "ok"
    index = _cli("adr", "index", "--path", str(monorepo))
    assert index.exit_code == 0, index.output
    assert (decisions / "README.md").read_text() == "# Payments decisions\n"
    again = _init(monorepo, "--service-docs")
    assert again.exit_code == 0 and "Nothing to do." in again.output, again.output
