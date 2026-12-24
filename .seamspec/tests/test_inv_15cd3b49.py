"""Rule: the `charts` job SWERepo writes fails on a chart without CPU and memory requests and limits, both probes or a
non-root user, in its own values or in an environment's (ADR-20261223-8c26, changes D.2 and D.5). The job's step runs
as written, with bash and jq; Helm, kubeconform and kube-linter are stand-ins, and kube-linter's one does what the file
SWERepo writes for it says, and nothing else."""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
# renders the chart as its "templates/" say, with each `--values` file's lines (`drop: <word>`) taken away
HELM = """
import sys
from pathlib import Path
args = sys.argv[1:]
if args[0] == "template":
    text = (Path(args[2]) / "templates/objects.txt").read_text()
    if "--values" in args:
        for line in Path(args[args.index("--values") + 1]).read_text().splitlines():
            text = text.replace(line.removeprefix("drop: "), "")
    print(text)
"""
KUBECONFORM = """
print('{"resources": [{"kind": "Deployment", "name": "x", "version": "apps/v1", "status": "statusValid", "msg": ""}]}')
"""
KUBE_LINTER = """
import re, sys
args, text = sys.argv[1:], sys.stdin.read()
config = open(args[args.index("--config") + 1]).read()
left_out = args[args.index("--exclude") + 1].split(",") if "--exclude" in args else []
custom = dict(re.findall(r"- name: (\\S+).*?template: (\\S+)", config, re.DOTALL))
wanted = {"cpu-requirements": ["requests.cpu", "limits.cpu"],
          "memory-requirements": ["requests.memory", "limits.memory"],
          "no-liveness-probe": ["livenessProbe"], "no-readiness-probe": ["readinessProbe"],
          "run-as-non-root": ["runAsNonRoot"]}
# a CPU or memory check asks for what its settings say: both halves only with `any`, and only of what isn't set (0 to 0)
for name, template in custom.items():
    block = config.split(f"- name: {name}\\n")[1].split("- name: ")[0]
    halves = {"any": wanted[template], "request": wanted[template][:1], "limit": wanted[template][1:]}
    bounds = re.findall(r"(?:lower|upper)Bound\\w+: (\\S+)", block)
    kind = re.search(r"requirementsType: (\\S+)", block)[1]
    wanted[template] = halves[kind] if bounds == ["0", "0"] and "- DeploymentLike" in block else []
included = re.findall(r"^    - (\\S+)$", config.split("customChecks:")[0], re.MULTILINE)
checks = [custom.get(check, check) for check in included if check not in left_out]
bad = [word for check in checks for word in wanted[check] if word not in text]
sys.exit(1 if bad else 0)
"""
GOOD = "requests.cpu limits.cpu requests.memory limits.memory livenessProbe readinessProbe runAsNonRoot"


def _repository(root: Path) -> str:
    for name in ("api", "nightly"):
        (root / "services" / name).mkdir(parents=True)
        (root / "services" / name / "pyproject.toml").write_text(PYPROJECT.format(name))
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--yes", "--only", "ci,deploy",
                                    "--projects", "services/api,services/nightly",
                                    "--charts", "services/api,services/nightly=cron"])  # fmt: skip
    assert done.exit_code == 0, done.output
    for name in ("api", "nightly"):
        (root / "services" / name / "chart/templates/objects.txt").write_text(GOOD)
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    needs = next(line for line in workflow.splitlines() if line.startswith("    needs: [") and "charts" in line)
    assert workflow.index("\n  ci-ok:\n") < workflow.index(needs)
    return workflow[workflow.index("\n  charts:\n") : workflow.index("\n  ci-ok:\n")]


def _fails(root: Path, job: str, tools: Path, warned: bool = False) -> bool:
    step = job[job.index("- name: check every chart") :]
    environment, script = step.split("        run: |\n", 1)
    charts = textwrap.dedent(re.search(r"CHARTS: \|\n((?: {12}.*\n)+)", environment)[1])
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CHARTS": charts, "BUILT_IN": "apps",
           "KUBERNETES": "1.0.0", "SCHEMAS": "x"}  # fmt: skip
    done = subprocess.run(["bash", "-e", "-c", textwrap.dedent(script)], cwd=root, env=env, capture_output=True,
                          text=True, check=False)  # fmt: skip
    assert done.returncode in (0, 1), done.stderr
    assert (done.returncode == 1) == ("::error" in done.stdout), done.stdout + done.stderr
    assert ("::warning" in done.stdout) is warned, done.stdout
    return done.returncode == 1


def test_a_chart_without_limits_probes_or_a_non_root_user_fails_the_job(tmp_path: Path):
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq run the generated step"
    root, tools = tmp_path / "shop", tmp_path / "tools"
    root.mkdir()
    tools.mkdir()
    for name, code in (("helm", HELM), ("kubeconform", KUBECONFORM), ("kube-linter", KUBE_LINTER)):
        (tools / name).write_text(f"#!{sys.executable}\n{code}")
        (tools / name).chmod(0o755)
    job = _repository(root)
    assert not _fails(root, job, tools)  # everything there: it passes
    service, cron = root / "services/api/chart", root / "services/nightly/chart"
    for word in GOOD.split():
        probe = word.endswith("Probe")
        for chart in (service, cron):
            objects = chart / "templates/objects.txt"
            objects.write_text(GOOD.replace(word, ""))
            assert _fails(root, job, tools) is not (probe and chart is cron), (word, chart.parent.name)
            objects.write_text(GOOD)
        # only in one environment's values
        (service / "values-prod.yaml").write_text(f"drop: {word}\n")
        assert _fails(root, job, tools), word
        (service / "values-prod.yaml").unlink()
    assert not _fails(root, job, tools)

    # a chart that was there before SWERepo (`enforce = false`) only warns
    (service / "templates/objects.txt").write_text("")
    warns = job.replace("services/api/chart service enforce", "services/api/chart service warn")
    assert warns != job and _fails(root, job, tools) and not _fails(root, warns, tools, warned=True)
