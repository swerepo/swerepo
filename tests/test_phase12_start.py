"""Phase 12's starting projects (ADR-20261208-4d3b, change F): `--start <stack>` and `--start <folder>=<stack>`,
staged outside the repository and moved in whole, workspaces joined with one inserted member (review P12-D17,
P12-D20, P12-D21, P12-D22)."""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git_init, make
from typer.testing import CliRunner

from swerepo import start
from swerepo.cli import app
from swerepo.init import NOTE, make_plan

UV = '[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.12"\ndependencies = []\n'
GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'


@pytest.fixture
def staged(monkeypatch):
    """Every starter staged without its tools: the files `uv init` and `uv add` would leave, or Go's, or Cargo's."""

    def stage(root: Path, step: start.Step, staging: Path) -> None:
        module = start._module_name(step.name)
        if step.start.stack == "python":
            make(staging, {"pyproject.toml": UV.format(name=step.name) + '[dependency-groups]\ndev = ["pytest"]\n',
                           f"src/{module}/__init__.py": "def main():\n    print('hi')\n",
                           f"tests/test_{module}.py": start.PYTHON_TEST.format(module=module)})  # fmt: skip
            if not step.join:
                make(staging, {"uv.lock": "version = 1\n"})
        elif step.start.stack == "go":
            make(staging, {"go.mod": f"module {step.module}\n\ngo 1.24\n", "main.go": "package main\n",
                           "main_test.go": start.GO_TEST})  # fmt: skip
        else:
            make(staging, {"Cargo.toml": CRATE.format(name=step.name), "src/main.rs": start.RUST_MAIN})
            if not step.join:
                make(staging, {"Cargo.lock": "version = 4\n"})

    monkeypatch.setattr(start, "_stage", stage)
    monkeypatch.setattr(start, "_settle", lambda root, step: None)
    monkeypatch.setattr(start, "starter_tool", lambda stack: f"/usr/bin/{start.TOOLS[stack]}")
    return stage


# --- the flag --------------------------------------------------------------------------------------------------------


def test_start_names_the_root_once_and_each_folder_once():
    assert start.parse(["python"]) == [start.Start(".", "python")]
    assert start.parse(["services/orders=python", "services/pay=Go"]) == [
        start.Start("services/orders", "python"), start.Start("services/pay", "go")]  # fmt: skip
    assert start.parse(["none"]) == []
    for bad in (["none", "go"], ["go", "rust"], ["a=go", "a=rust"], ["java"], ["/abs=go"], ["../out=go"], [".x=go"],
                ["=go"]):  # fmt: skip
        with pytest.raises(start.StartError):
            start.parse(bad)


def test_a_project_of_the_named_stack_is_listed_as_it_is_and_another_is_refused(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"services/api/go.mod": GO_MOD.format(name="api"), "README.md": "x\n"})
    (step,) = start.plan_starts(root, start.parse(["services/api=go"]))
    assert step.exists and "listed as it is" in step.line
    with pytest.raises(start.StartError, match="holds a Go project, not Python"):
        start.plan_starts(root, start.parse(["services/api=python"]))
    make(root, {"services/web/main.go": "package main\n"})
    with pytest.raises(start.StartError, match="services/web/main.go is there already"):
        start.plan_starts(root, start.parse(["services/web=go"]))
    (fine,) = start.plan_starts(root, start.parse(["docs-site=rust"]))  # a folder with other files is fine
    assert not fine.exists


def test_go_module_paths(tmp_path):
    root = make(git_init(tmp_path / "My Repo"), {})
    (step,) = start.plan_starts(root, start.parse(["services/pay=go"]))
    assert step.module == "my-repo/services/pay"  # the folder's name made safe, without origin
    (step,) = start.plan_starts(root, start.parse(["services/pay=go"]), "example.com/acme")
    assert step.module == "example.com/acme/services/pay"
    (step,) = start.plan_starts(root, start.parse(["go"]), "example.com/acme/tool")
    assert step.module == "example.com/acme/tool"
    with pytest.raises(start.StartError, match="--go-module"):
        start.plan_starts(root, start.parse(["go"]), "bad path/x")
    make(root, {"libs/util/go.mod": "module example.com/acme/libs/util\n"})
    assert start.default_module_prefix(root) == "example.com/acme"


# --- the one inserted member (P12-D22.3) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('[workspace]\nmembers = ["a"]\n', '[workspace]\nmembers = ["a", "svc/b"]\n'),
        ('[workspace]\nmembers = []\n', '[workspace]\nmembers = ["svc/b"]\n'),
        ('[workspace]\nmembers = [\n    "a",\n]\n', '[workspace]\nmembers = [\n    "a",\n    "svc/b",\n]\n'),
        ('[workspace]\nmembers = [\n  "a"\n]\n', '[workspace]\nmembers = [\n  "a",\n  "svc/b",\n]\n'),
        ('[workspace]\nresolver = "2"\n', '[workspace]\nmembers = ["svc/b"]\nresolver = "2"\n'),
        ('[package]\nname = "x"\n\n[workspace]\nmembers = ["a"] # mine\n\n[deps]\n',
         '[package]\nname = "x"\n\n[workspace]\nmembers = ["a", "svc/b"] # mine\n\n[deps]\n'),
        ('[workspace]\r\nmembers = [\r\n    "a",\r\n]\r\n',
         '[workspace]\r\nmembers = [\r\n    "a",\r\n    "svc/b",\r\n]\r\n'),
    ],
)  # fmt: skip
def test_a_member_is_inserted_and_every_other_byte_kept(before, after):
    assert start.insert_member(before, "cargo", "svc/b") == after
    uv = before.replace("[workspace]", "[tool.uv.workspace]")
    assert start.insert_member(uv, "uv", "svc/b") == after.replace("[workspace]", "[tool.uv.workspace]")


def test_a_shape_it_cant_edit_is_refused():
    assert start.insert_member('workspace = { members = ["a"] }\n', "cargo", "b") is None
    assert start.insert_member('[workspace]\nmembers = "a"\n', "cargo", "b") is None
    assert start.insert_member("[package]\n", "cargo", "b") is None


def test_go_work_gains_one_use_line():
    assert start.insert_member("go 1.24\n\nuse (\n\t./a\n)\n", "go.work", "b") == "go 1.24\n\nuse (\n\t./a\n\t./b\n)\n"
    assert start.insert_member("go 1.24\n\nuse ./a\n", "go.work", "b") == "go 1.24\n\nuse ./a\nuse ./b\n"
    assert start.insert_member("go 1.24", "go.work", "b") == "go 1.24\nuse ./b\n"


def test_an_excluded_folder_is_its_own_project_and_a_member_is_relative_to_its_workspace(tmp_path):
    root = make(git_init(tmp_path / "repo"), {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nexclude = ["tools"]\n',
        "cli/Cargo.toml": '[workspace]\nmembers = ["app"]\n', "cli/Cargo.lock": "version = 4\n",
    })  # fmt: skip
    (tool,) = start.plan_starts(root, start.parse(["tools/gen=rust"]))
    assert tool.join is None
    (covered,) = start.plan_starts(root, start.parse(["crates/core=rust"]))
    assert covered.join is not None and covered.join.covered and covered.join.lock is None
    (member,) = start.plan_starts(root, start.parse(["cli/extra=rust"]))
    assert member.join == start.Join("cargo", "cli", "cli/Cargo.toml", "extra", False, "cli/Cargo.lock")
    assert member.commands[-2:] == ["cargo update --workspace --offline in cli", "extra added to the members in "
                                    "cli/Cargo.toml"]  # fmt: skip


# --- running a start -------------------------------------------------------------------------------------------------


def test_a_start_moves_its_files_in_only_when_finished(tmp_path, staged, monkeypatch):
    root = make(git_init(tmp_path / "repo"), {"services/orders/README.md": "mine\n"})
    (step,) = start.plan_starts(root, start.parse(["services/orders=python"]))
    done = start.run(root, step)
    assert "services/orders/pyproject.toml" in done.files
    assert (root / "services/orders/README.md").read_text() == "mine\n"

    def fails(root, step, staging):
        make(staging, {"pyproject.toml": "half\n"})
        raise start.StartError("uv add failed (exit status 2): offline")

    monkeypatch.setattr(start, "_stage", fails)
    (step,) = start.plan_starts(root, start.parse(["services/web=python"]))
    with pytest.raises(start.StartError, match="uv add failed"):
        start.run(root, step)
    assert not (root / "services/web").exists()  # nothing half made: a second run starts it whole


def test_a_start_inside_a_workspace_inserts_its_member(tmp_path, staged):
    manifest = '[workspace]\nmembers = [\n    "crates/cli",\n]\nresolver = "2"\n'
    root = make(git_init(tmp_path / "repo"), {"Cargo.toml": manifest, "crates/cli/Cargo.toml": CRATE.format(name="a")})
    (step,) = start.plan_starts(root, start.parse(["services/billing=rust"]))
    done = start.run(root, step)
    inserted = manifest.replace('"crates/cli",\n', '"crates/cli",\n    "services/billing",\n')
    assert (root / "Cargo.toml").read_text() == inserted
    assert "services/billing/Cargo.lock" not in done.files  # the workspace's own lock


def test_a_crlf_workspace_keeps_its_line_endings_and_one_edited_meanwhile_stops_the_start(
    tmp_path, staged, monkeypatch
):
    manifest = b'[workspace]\r\nmembers = [\r\n    "a",\r\n]\r\n'
    root = make(git_init(tmp_path / "repo"), {"a/Cargo.toml": CRATE.format(name="a")})
    (root / "Cargo.toml").write_bytes(manifest)
    (step,) = start.plan_starts(root, start.parse(["svc/b=rust"]))
    start.run(root, step)
    assert (root / "Cargo.toml").read_bytes() == manifest.replace(b'"a",\r\n', b'"a",\r\n    "svc/b",\r\n')
    other = make(git_init(tmp_path / "other"), {"a/Cargo.toml": CRATE.format(name="a")})
    (other / "Cargo.toml").write_bytes(manifest)
    (step,) = start.plan_starts(other, start.parse(["svc/b=rust"]))

    def edits_meanwhile(root, step, staging):
        staged(root, step, staging)
        (root / "Cargo.toml").write_bytes(manifest + b"# mine\r\n")

    monkeypatch.setattr(start, "_stage", edits_meanwhile)
    with pytest.raises(start.StartError, match="changed while starting"):
        start.run(other, step)
    assert not (other / "svc").exists() and (other / "Cargo.toml").read_bytes() == manifest + b"# mine\r\n"


@pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo isn't installed")
def test_a_rust_start_with_cargo_itself(tmp_path):
    root = git_init(tmp_path / "repo")
    (step,) = start.plan_starts(root, start.parse(["services/billing=rust"]))
    done = start.run(root, step)
    assert sorted(done.files) == ["services/billing/Cargo.lock", "services/billing/Cargo.toml",
                                  "services/billing/src/main.rs"]  # fmt: skip
    assert tomllib.loads((root / "services/billing/Cargo.toml").read_text())["package"]["name"] == "billing"


@pytest.mark.skipif(shutil.which("go") is None, reason="go isn't installed")
def test_a_go_start_with_go_itself_passes_its_own_test_and_joins_a_go_work(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"api/go.mod": "module example.com/api\n\ngo 1.24\n"})
    (step,) = start.plan_starts(root, start.parse(["services/pay=go"]), go_module="example.com/shop")
    done = start.run(root, step)
    assert sorted(done.files) == ["services/pay/go.mod", "services/pay/main.go", "services/pay/main_test.go"]
    assert (root / "services/pay/go.mod").read_text().startswith("module example.com/shop/services/pay\n")
    for command in (["go", "test", "./..."], ["go", "vet", "./..."], ["gofmt", "-l", "."]):
        ran = subprocess.run(command, cwd=root / "services/pay", capture_output=True, text=True, check=False)
        assert ran.returncode == 0 and (command[0] != "gofmt" or ran.stdout == ""), (command, ran.stdout, ran.stderr)
    work = "go 1.24\n\nuse ./api\n"
    make(root, {"go.work": work})
    (step,) = start.plan_starts(root, start.parse(["jobs=go"]), go_module="example.com/shop")
    start.run(root, step)
    assert (root / "go.work").read_text() == work + "use ./jobs\n"
    ran = subprocess.run(["go", "test", "./..."], cwd=root / "jobs", capture_output=True, text=True, check=False)
    assert ran.returncode == 0, ran.stderr


# --- init --start ----------------------------------------------------------------------------------------------------


def test_init_starts_services_then_plans_against_them(tmp_path, staged):
    root = tmp_path / "shop"
    root.mkdir()
    runner = CliRunner()
    args = ["init", "--path", str(root), "--start", "services/orders=python", "--start", "services/pay=go",
            "--go-module", "example.com/shop", "--service-docs", "--no-github", "--no-seamspec"]  # fmt: skip
    dry = runner.invoke(app, [*args, "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "start services/pay (Go): go mod init example.com/shop/services/pay" in dry.output
    assert list(root.iterdir()) == []  # a dry run starts nothing, not even git init
    done = runner.invoke(app, [*args, "--yes", "--json"])
    assert done.exit_code == 0, done.output
    result = json.loads(done.output)
    assert [s["folder"] for s in result["started"]] == ["services/orders", "services/pay"]
    state = tomllib.loads((root / ".swerepo.toml").read_text())
    assert state["projects"]["listed"] == ["services/orders", "services/pay"] and state["projects"]["service_docs"]
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert "  test-services-orders:\n" in workflow and "  test-services-pay:\n" in workflow
    assert (root / "services/pay/docs/adr/README.md").is_file()
    again = runner.invoke(app, [*args, "--yes"])  # each folder holds its project now: nothing to start or write
    assert again.exit_code == 0 and "Started" not in again.output, again.output


def test_init_start_needs_a_terminal_or_yes_and_its_tool(tmp_path, staged, monkeypatch):
    root = git_init(tmp_path / "repo")
    runner = CliRunner()
    refused = runner.invoke(app, ["init", "--path", str(root), "--start", "rust", "--no-github"])
    assert refused.exit_code == 2 and "nothing started" in refused.output
    monkeypatch.setattr(start, "starter_tool", lambda stack: None)
    missing = runner.invoke(app, ["init", "--path", str(root), "--start", "rust", "--no-github", "--yes"])
    assert missing.exit_code == 1 and "cargo isn't installed" in missing.output and not (root / "Cargo.toml").exists()
    wrong = runner.invoke(app, ["init", "--path", str(root), "--start", "rust", "--go-module", "x.com/y", "--yes"])
    assert wrong.exit_code == 2 and "--go-module" in wrong.output


def test_a_plan_without_a_project_says_how_to_start_one(tmp_path):
    root = make(git_init(tmp_path / "repo"), {"README.md": "x\n"})
    notes = [a.note for a in make_plan(root, hosts=[]).actions if a.verb == NOTE]
    assert any("no project here yet: --start python, go or rust" in note for note in notes)
    make(root, {"pyproject.toml": UV.format(name="app")})
    commit(root, "a project")
    assert not any("no project here yet" in a.note for a in make_plan(root, hosts=[]).actions if a.verb == NOTE)
