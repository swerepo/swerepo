"""Rule: SWERepo checks what is deployed and never deploys: nothing it ships or writes installs a chart, reaches a
cluster or asks for a credential to do so (ADR-20261223-8c26, change D)."""

import re
from pathlib import Path

from typer.testing import CliRunner

import swerepo
from swerepo.cli import app

PACKAGE = Path(swerepo.__file__).resolve().parent
# between a command and its verb: options with their values, in a shell line or a Python list
OPTIONS = r"(?:[ \t\"',]+--?[\w-]+(?:[ \t\"',=]+[\w./:-]+)?)*[ \t\"',]+"
# commands that change a cluster or a registry, tools that deploy, what they sign in with, and the clouds' own actions
DEPLOYS = re.compile(
    rf"\bhelm{OPTIONS}(?:install|upgrade|uninstall|rollback|push|registry{OPTIONS}login)\b|\bhelmfile\b|\bkubectl\b"
    rf"|\bkustomize{OPTIONS}build\b|\bargocd\b|\bflux{OPTIONS}(?:reconcile|bootstrap)\b|\bkubeconfig\b"
    rf"|\bdocker{OPTIONS}(?:login|push)\b|\bazure/|\baws-actions/|\bgoogle-github-actions/",
    re.IGNORECASE,
)
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'


def _found(text: str) -> list[str]:
    return [match[0] for match in DEPLOYS.finditer(text)]


def test_the_pattern_sees_a_deployment():
    for line in (
        "helm upgrade --install api chart", "helm --namespace prod upgrade api chart", "helm push x oci://y",
        'run(["helm", "upgrade", "api", "chart"])', "['helm', '-n', 'prod', 'install']", "helm registry login x",
        "run: kubectl apply -f x", "kubectl -n prod apply -f x", '["kubectl", "apply"]', "export KUBECONFIG=x",
        "uses: azure/k8s-deploy@v5", "uses: azure/login@v2", "uses: azure/aks-set-context@v4",
        "uses: aws-actions/configure-aws-credentials@v4", "uses: google-github-actions/get-gke-credentials@v2",
        "docker push x", '["docker", "login"]', "argocd app sync x", "flux reconcile source git x",
    ):  # fmt: skip
        assert _found(line), line
    assert not _found("helm lint --strict chart && helm template check chart && helm dependency build chart")


def test_nothing_swerepo_ships_deploys():
    files = [path for path in PACKAGE.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
    assert any(path.parent.name == "job-charts" for path in files)  # the charts job is among them
    for path in files:
        found = _found(path.read_text(encoding="utf-8", errors="replace"))
        assert not found, (path.relative_to(PACKAGE).as_posix(), found)


def test_the_job_it_writes_only_reads(tmp_path: Path):
    for name in ("api", "nightly"):
        (tmp_path / "services" / name).mkdir(parents=True)
        (tmp_path / "services" / name / "pyproject.toml").write_text(PYPROJECT.format(name))
    done = CliRunner().invoke(app, ["init", "--path", str(tmp_path), "--yes", "--only", "ci,deploy",
                                    "--projects", "services/api,services/nightly",
                                    "--charts", "services/api,services/nightly=cron"])  # fmt: skip
    assert done.exit_code == 0, done.output
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert not [path.name for path in written if _found(path.read_text(encoding="utf-8", errors="replace"))]
    workflow = (tmp_path / ".github/workflows/swerepo-ci.yml").read_text()
    job = workflow[workflow.index("\n  charts:\n") : workflow.index("\n  ci-ok:\n")]
    assert "secrets." not in job and "github.token" not in job and "permissions:" not in job
    assert re.findall(r"uses: ([^@\s]+)@", job) == ["actions/checkout"]
    assert "persist-credentials: false" in job
    # and there is no command to deploy with
    helped = CliRunner().invoke(app, ["--help"]).output
    commands = re.findall(r"^\W*([a-z][a-z-]+)\s", helped, re.MULTILINE)
    assert "init" in commands and not {"deploy", "release", "publish"} & set(commands)
