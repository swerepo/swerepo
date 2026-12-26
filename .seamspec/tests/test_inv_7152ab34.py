"""Rule: the deploy component is opt-in: a repository that never asked for it gets nothing of it, even with a Helm chart
there (ADR-20261223-8c26, change D.1)."""

import json
import tomllib
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
CHART = {
    "Chart.yaml": "apiVersion: v2\nname: api\nversion: 1.0.0\n",
    "values.yaml": "replicas: 1\n",
    "templates/deployment.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: api}\n",
}


def _run(root: Path, *args: str):
    return CliRunner().invoke(app, [*args, "--path", str(root)])


def _files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and ".git/" not in path.relative_to(root).as_posix()}  # fmt: skip


def _services(root: Path) -> Path:
    files = {f"services/{name}/pyproject.toml": PYPROJECT.format(name) for name in ("api", "web")}
    files |= {f"charts/api/{name}": text for name, text in CHART.items()}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def test_nothing_of_it_without_asking(tmp_path: Path):
    root = _services(tmp_path)
    before = _files(root)
    done = _run(root, "init", "--yes", "--code-owner", "@dev", "--projects", "services/api,services/web")
    assert done.exit_code == 0, done.output
    after = _files(root)
    assert {name: after[name] for name in before if name.startswith("charts/")} == {
        name: text for name, text in before.items() if name.startswith("charts/")
    }
    state = tomllib.loads(after[".swerepo.toml"].decode())
    assert "ci" in state["components"] and "deploy" not in state["components"] and "deploy" not in state
    assert not {"helm", "kubeconform", "kube-linter"} & set(state.get("tools", {}))
    workflow = after[".github/workflows/swerepo-ci.yml"].decode()
    assert "\n  test-services-api:\n" in workflow and "\n  charts:\n" not in workflow
    assert state["files"][".github/workflows/swerepo-ci.yml"]["template"] in ("ci/workflow@5", "ci/workflow@6")
    written = {name: text.decode() for name, text in after.items() if text != before.get(name)}  # created or edited
    assert ".github/swerepo/kube-linter.yaml" not in written
    assert not [name for name in written if name.endswith("Chart.yaml")]
    assert not [name for name, text in written.items() if "helm" in text.lower() or "kube-linter" in text.lower()]
    # check, a second init and an update leave it unmentioned and unchanged
    checked = _run(root, "check", "--json")
    items = [finding["item"] for finding in json.loads(checked.stdout)["findings"]]
    assert "ci.workflow" in items or any(item.startswith("ci") for item in items)
    assert not [item for item in items if item.startswith("deploy") or item == "seamspec.hygiene.charts"]
    for command in ("init", "update"):
        again = _run(root, command, "--yes")
        assert again.exit_code == 0 and _files(root) == after, (command, again.output)
    # with SeamSpec set up too, check reports SWERepo's other hygiene rules and not the charts one
    state_file = root / ".swerepo.toml"
    recorded = state_file.read_text()
    assert '"github"]' in recorded
    state_file.write_text(recorded.replace('"github"]', '"github", "seamspec"]', 1))
    config = 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n'
    (root / ".seamspec").mkdir()
    (root / ".seamspec/config.toml").write_text(config)
    findings = json.loads(_run(root, "check", "--json").stdout)["findings"]
    hygiene = {finding["item"] for finding in findings if finding["item"].startswith("seamspec.hygiene.")}
    assert {"seamspec.hygiene.ci-tests", "seamspec.hygiene.service-boundaries"} <= hygiene
    assert "seamspec.hygiene.charts" not in hygiene
    (root / ".seamspec/config.toml").unlink()
    (root / ".seamspec").rmdir()
    state_file.write_text(recorded)

    # the same repository gets the job the day someone asks
    asked = _run(root, "init", "--yes", "--charts", "services/api")
    assert asked.exit_code == 0, asked.output
    assert "\n  charts:\n" in (root / ".github/workflows/swerepo-ci.yml").read_text()
