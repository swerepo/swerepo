"""Rule: ci-ok waits for every job in the swerepo-ci.yml that init writes, and its step fails unless each job
did what was expected (ADR-20261122-4a06; SWEREPO-SPEC §6.2). The step is run as written, with bash and jq (both
on GitHub's runners), on sample results; it is read from the text, without a YAML library. Replaces inv_09cc1c20
with v0.4's shapes (ADR-20261207-7a95): Poetry and pip projects, a monorepo without a root project (each listed
project's own test-macos job, skipped off pushes like the root's), and the type check, required or advisory."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from swerepo.init import apply, make_plan

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
WORKFLOW = ".github/workflows/swerepo-ci.yml"
PYPROJECT = '[project]\nname = "x"\nrequires-python = ">=3.12"\n'
BY_DESIGN = {  # job: the event (and repository visibility) in which it runs; otherwise it must be skipped
    "test-macos": lambda event, private: event == "push",  # and each listed project's test-macos-<job>
    "governance": lambda event, private: event == "pull_request",
    "dependency-review": lambda event, private: event == "pull_request" and not private,
}


def _jobs(text: str) -> dict[str, list[str]]:
    jobs: dict[str, list[str]] = {}
    current = None
    in_jobs = False
    for line in text.splitlines():
        if line and not line.startswith(" "):
            in_jobs = line.strip() == "jobs:"
            continue
        if in_jobs and (job := re.match(r"^  ([A-Za-z_][\w-]*):\s*(?:#.*)?$", line)):
            current = job[1]
            jobs[current] = []
        elif current and (needs := re.match(r"^    needs:\s*\[([^\]]*)\]", line)):
            jobs[current] = [n.strip() for n in needs[1].split(",") if n.strip()]
    return jobs


def _step(text: str) -> str:
    """The shell script of ci-ok's step, as GitHub would run it."""
    ci_ok = text.split("\n  ci-ok:\n", 1)[1]
    script = ci_ok.split("        run: |\n", 1)[1]
    lines = []
    for line in script.splitlines():
        if line and not line.startswith("          "):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def _passes(script: str, results: dict[str, str], event: str, private: bool) -> bool:
    needs = json.dumps({job: {"result": result, "outputs": {}} for job, result in results.items()})
    env = {**os.environ, "NEEDS": needs, "EVENT": event, "PRIVATE": "true" if private else "false"}
    done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)
    return done.returncode == 0


def _rule(job: str):
    return BY_DESIGN["test-macos"] if job.startswith("test-macos-") else BY_DESIGN.get(job, lambda e, p: True)


def _expected(jobs: list[str], event: str, private: bool) -> dict[str, str]:
    return {j: ("success" if _rule(j)(event, private) else "skipped") for j in jobs}


def _check(text: str) -> None:
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq are needed to run ci-ok's step"
    jobs = _jobs(text)
    others = set(jobs) - {"ci-ok"}
    assert "ci-ok" in jobs and len(others) >= 6 and set(jobs["ci-ok"]) == others
    assert re.search(r"^  ci-ok:\n    if: always\(\)$", text, re.MULTILINE)
    script = _step(text)
    needs = jobs["ci-ok"]
    for event, private in (("pull_request", False), ("pull_request", True), ("push", False)):
        good = _expected(needs, event, private)
        assert _passes(script, good, event, private), (event, private)
        for job in needs:
            for wrong in ("failure", "cancelled", "skipped", "success"):
                if wrong != good[job]:
                    results = {**good, job: wrong}
                    assert not _passes(script, results, event, private), (event, private, job, wrong)


def _repo(root: Path, extra: str) -> Path:
    (root / "pyproject.toml").write_text(PYPROJECT + extra)
    (root / "services/api").mkdir(parents=True)
    (root / "services/api/pyproject.toml").write_text('[project]\nname = "api"\n')
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    return root


@pytest.mark.parametrize(
    ("extra", "options"),
    [
        ("", {}),
        ("\n[tool.black]\nline-length = 100\n", {}),
        ("\n[tool.black]\nline-length = 100\n", {"lint": "gradual"}),
        ("", {"with_governance": True, "projects": ["services/api"]}),
    ],
)
def test_ci_ok_waits_for_every_job_and_fails_on_any_wrong_result(tmp_path: Path, extra: str, options: dict):
    root = _repo(tmp_path, extra)
    apply(make_plan(root, only=["ci"], hosts=[], **options), root)
    _check((root / WORKFLOW).read_text())


def test_jobs_asked_for_later_are_waited_for_too(tmp_path: Path):
    root = _repo(tmp_path, "")
    apply(make_plan(root, only=["ci"], hosts=[]), root)
    apply(make_plan(root, only=["ci"], hosts=[], with_governance=True, projects=["services/api"]), root)
    text = (root / WORKFLOW).read_text()
    _check(text)
    assert {"governance", "lint-services-api", "test-services-api"} <= set(_jobs(text)["ci-ok"])


POETRY = '[tool.poetry]\nname = "{name}"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.12"\n'
SERVICES = {  # no project at the root: a uv service, a Poetry service and a pip tool
    "services/api/pyproject.toml": '[project]\nname = "api"\nrequires-python = ">=3.12"\n',
    "services/api/uv.lock": "version = 1\n",
    "services/web/pyproject.toml": POETRY.format(name="web"),
    "services/web/poetry.lock": "",
    "tools/etl/requirements.txt": "requests==2.32.0\n",
    "tools/etl/setup.py": "from setuptools import setup\nsetup()\n",
}


def _files(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    return root


@pytest.mark.parametrize(
    ("files", "options"),
    [
        ({"pyproject.toml": POETRY.format(name="x"), "poetry.lock": ""}, {}),
        ({"requirements.txt": "requests==2.32.0\n", "setup.cfg": "[options]\npython_requires = >=3.12\n"}, {}),
        (SERVICES, {"projects": ["services/api", "services/web", "tools/etl"]}),
        (SERVICES, {"projects": ["services/api", "services/web", "tools/etl"], "typecheck": "ty"}),
        ({"pyproject.toml": PYPROJECT}, {"typecheck": "mypy", "with_governance": True}),
    ],
)
def test_v04_shapes_wait_for_every_job_too(tmp_path: Path, files: dict, options: dict):
    root = _files(tmp_path, files)
    apply(make_plan(root, only=["ci"], hosts=[], **options), root)
    text = (root / WORKFLOW).read_text()
    _check(text)
    jobs = set(_jobs(text)["ci-ok"])
    if "projects" in options:  # no root jobs; each project's own, macOS included
        assert not {"lint", "test", "test-macos"} & jobs
        assert {"test-macos-services-api", "test-macos-services-web", "test-macos-tools-etl"} <= jobs
    if "typecheck" in options:
        assert any(job.startswith("typecheck") for job in jobs)


def test_an_advisory_type_check_is_waited_for_and_never_fails_the_job(tmp_path: Path):
    root = _files(tmp_path, {"pyproject.toml": PYPROJECT})
    subprocess.run([*GIT, "-C", str(root), "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m",
                    "history"], check=True)  # fmt: skip
    apply(make_plan(root, only=["ci"], hosts=[], typecheck="pyright"), root)
    text = (root / WORKFLOW).read_text()
    _check(text)
    block = text.split("\n  typecheck:\n", 1)[1].split("\n  ci-ok:\n", 1)[0]
    assert "continue-on-error: true" in block and "\n    continue-on-error" not in block  # on the step, not the job
