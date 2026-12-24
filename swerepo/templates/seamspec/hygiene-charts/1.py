"""Hygiene rule (SWERepo, hygiene/charts@1): CI still checks every Helm chart, and `ci-ok` still depends on it, so a
chart's limits, probes and non-root user can't quietly stop being required.

- `.swerepo.toml`: every project (the listed ones that aren't shared, and the root's) has a chart
  under `[deploy.charts]` or is in `[deploy] not_deployed`, and every chart has `enforce = true`.
- `.github/workflows/swerepo-ci.yml`: the `charts` job checks each of those charts as recorded, as one that fails the
  job, with its own values and then with each other values file: `helm lint --strict`, `kubeconform -strict` and
  `kube-linter lint` with SWERepo's settings, each reporting its failure, and the script ends with the result. Neither
  the job nor the step is switched off or allowed to fail, no `set +e`, no other shell, and `ci-ok`'s `needs:` names
  the job (`hygiene/ci-tests` holds `ci-ok` to failing when a job fails).
- `.github/swerepo/kube-linter.yaml` includes each required check, with no `exclude` and no `ignorePaths`.

It guards the check and doesn't render the charts: Helm may not be installed where this runs. Read as text, not
parsed as YAML: action pins, tool versions, comments and the order of jobs don't matter. Standard library and pytest
only.
"""

import re
import tomllib
from pathlib import Path

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())

# --- the reading, the same as SWERepo's own (swerepo/chartrule.py) ----------------------------------------------------

WORKFLOW = ".github/workflows/swerepo-ci.yml"
LINTER = ".github/swerepo/kube-linter.yaml"
JOB = re.compile(r"^  (?P<name>[A-Za-z0-9_-]+):\s*(?:#.*)?$")
OFF = re.compile(r"^\s*if:\s*(?:\$\{\{\s*)?[\'\"]?false[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$", re.IGNORECASE)
ERREXIT_OFF = re.compile(r"\bset\b[^;&|]*(?:\s\+[A-Za-z]*e|\+o\s+errexit)")  # `set +e`, `set +eu`, `set +o errexit`
SHELL = re.compile(r"^\s*shell:\s*(?P<shell>.*?)\s*(?:#.*)?$")
NEEDS_INLINE = re.compile(r"^    needs:\s*\[(?P<items>[^\]]*)\]")
NEEDS_BLOCK = re.compile(r"^    needs:\s*(?:#.*)?$")
NEEDS_ITEM = re.compile(r"^      -\s+(?P<name>[A-Za-z0-9_-]+)\s*(?:#.*)?$")
STEP = re.compile(r"^      - ")
MAY_FAIL = re.compile(
    r"^\s*continue-on-error:\s*(?:\$\{\{\s*)?[\'\"]?true[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$", re.IGNORECASE
)
# what the step's script must still hold: each tool with a failure that counts, and how a failure reaches the result
TOOLS = {
    "helm lint --strict": re.compile(r"^helm lint (?:.* )?--strict .*\|\| report \S"),
    "kubeconform -strict": re.compile(r"^kubeconform (?:.* )?-strict .*\|\| valid=0$"),
    "kube-linter lint": re.compile(rf"^kube-linter lint .*--config {re.escape(LINTER)} .*\|\| report \S"),
}
KEPT = (
    'if [ "$enforce" = enforce ]; then',
    "failed=1",
    'elif [ "$valid" = 0 ]; then',
    "while read -r chart kind enforce files; do",
    "check values.yaml",
    'for file in "$chart"/values-*.yaml $files; do',
    'check "$file" --values "$file"',
    'done <<< "$CHARTS"',
)
RESULT = 'exit "$failed"'
CRON_ONLY = '[ "$kind" != cron ] || probes='
REQUIRED = ("cpu-requests-and-limits", "memory-requests-and-limits", "no-liveness-probe", "no-readiness-probe",
            "run-as-non-root")  # fmt: skip
CUSTOM = {
    "cpu-requests-and-limits": ("template: cpu-requirements", "lowerBoundMillis: 0", "upperBoundMillis: 0"),
    "memory-requests-and-limits": ("template: memory-requirements", "lowerBoundMB: 0", "upperBoundMB: 0"),
}
OPT_OUT = re.compile(r"^\s*(?:-\s+)?[\'\"]?(exclude|ignorePaths)[\'\"]?\s*:")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _jobs(text: str) -> dict[str, list[str]]:
    """Each job's lines, by name: the jobs under `jobs:`, at two spaces."""
    jobs: dict[str, list[str]] = {}
    current, inside = None, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            inside, current = line.rstrip().startswith("jobs:"), None
            continue
        match = JOB.match(line) if inside else None
        if match:
            current = match["name"]
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return jobs


def _defaults(lines: list[str], indent: int) -> list[str]:
    """The lines of a `defaults:` key at `indent` spaces: the workflow's (0) or a job's (4)."""
    found: list[str] = []
    inside = False
    for line in lines:
        if line.strip() and _indent(line) <= indent:
            inside = _indent(line) == indent and line.strip().startswith("defaults:")
        elif inside:
            found.append(line)
    return found


def _job_keys(lines: list[str]) -> list[str]:
    """The job's own keys (four spaces), not those of its steps."""
    return [line for line in lines if _indent(line) == 4]


def _steps(lines: list[str]) -> list[list[str]]:
    """The job's steps: each from its `- ` at six spaces to the next one, or the end of `steps:`."""
    steps: list[list[str]] = []
    inside = False
    for line in lines:
        if _indent(line) <= 4:
            inside = line.strip().startswith("steps:")
            continue
        if inside and STEP.match(line):
            steps.append(["        " + line[8:]])  # `- key: value` read as the step's first key, at eight spaces
        elif inside and steps:
            steps[-1].append(line)
    return steps


def _commands(step: list[str]) -> list[str]:
    """The shell commands a step runs: `run: …`, or a `run: |` block's lines; a folded `run: >` block is one command,
    and a line ending in `\\` goes on with the next."""
    commands: list[str] = []
    for i, line in enumerate(step):
        key = line.strip()
        if _indent(line) != 8 or not key.startswith("run:"):
            continue
        value = key[4:].strip()
        if value and value[0] not in "|>":
            commands.append(value)
            continue
        block = []
        for later in step[i + 1 :]:
            if _indent(later) <= 8:
                break
            block.append(later.strip())
        if value.startswith(">"):
            block = [" ".join(block)]
        joined: list[str] = []
        for text in block:
            if joined and joined[-1].endswith("\\"):
                joined[-1] = joined[-1][:-1].rstrip() + " " + text
            else:
                joined.append(text)
        commands += joined
    return commands


def _shell_ok(lines: list[str]) -> bool:
    """No `shell:` other than GitHub's own `bash` or `sh` (both stop at the first failing command)."""
    return all(m["shell"].strip("'\"") in ("bash", "sh") for line in lines if (m := SHELL.match(line)))


def _needs(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if match := NEEDS_INLINE.match(line):
            return [item.strip().strip("'\"") for item in match["items"].split(",") if item.strip()]
        if NEEDS_BLOCK.match(line):
            names = []
            for later in lines[i + 1 :]:  # the list ends where `needs:` ends
                item = NEEDS_ITEM.match(later)
                if item is None:
                    break
                names.append(item["name"])
            return names
    return []


def _listed_charts(step: list[str]) -> dict[str, list[str]]:
    """The charts the step checks, by folder: the words after it on its line of `CHARTS: |`."""
    found: dict[str, list[str]] = {}
    for i, line in enumerate(step):
        if re.match(r"^\s*CHARTS:\s*\|", line):
            for later in step[i + 1 :]:
                if _indent(later) <= _indent(line):
                    break
                path, *words = later.split()
                found[path] = words
    return found


def _script_problems(commands: list[str]) -> list[str]:
    problems = [f"{name} is gone, or its failure doesn't count" for name, pattern in TOOLS.items()
                if not any(pattern.match(line) and "; " not in line for line in commands)]  # fmt: skip
    problems += [f"the script lost `{line}`" for line in KEPT if line not in commands]
    exits = [line for line in commands if re.match(r"^exit\b", line)]
    if exits != [RESULT] or commands[-1] != RESULT or sum(line.startswith("failed=0") for line in commands) != 1:
        problems.append("the script doesn't end with its result")
    if any(ERREXIT_OFF.search(line) for line in commands):
        problems.append("the script goes on after a failing command (set +e)")
    probes = [line for line in commands if "probes=" in line]
    if any(line != 'probes=""' and not line.startswith(CRON_ONLY) for line in probes):
        problems.append("the probes are left out for more than scheduled jobs")
    return problems


def _workflow_problems(text: str, expected: dict[str, tuple[str, set[str]]]) -> list[str]:
    jobs = _jobs(text)
    lines = jobs.get("charts")
    if lines is None:
        return ["no charts job"]
    problems = [] if "charts" in _needs(jobs.get("ci-ok", [])) else ["ci-ok doesn't need charts"]
    steps = [step for step in _steps(lines) if _listed_charts(step)]
    if len(steps) != 1:
        return [*problems, "no step checks the charts"]
    step = steps[0]
    keys = [*_job_keys(lines), *(line for line in step if _indent(line) == 8)]
    if any(OFF.match(line) for line in keys):
        problems.append("charts is switched off")
    if any(MAY_FAIL.match(line) for line in keys):
        problems.append("charts is allowed to fail")
    shells = (_defaults(text.splitlines(), 0), _defaults(lines, 4), step)
    if not all(_shell_ok(found) for found in shells):
        problems.append("charts runs in another shell")
    listed = _listed_charts(step)
    for path, (kind, values) in expected.items():
        words = listed.get(path)
        if words is None:
            problems.append(f"{path} isn't checked")
        elif words[:2] != [kind, "enforce"] or not values <= set(words[2:]):
            problems.append(f"{path} isn't checked as recorded")
    return problems + _script_problems(_commands(step))


def _linter_problems(text: str) -> list[str]:
    lines = [line for raw in text.splitlines() if (line := re.sub(r"(?:^|\s)#.*", "", raw).rstrip())]
    problems = [f"{LINTER} has `{match[1]}`" for line in lines if (match := OPT_OUT.match(line))]
    included: set[str] = set()
    blocks: dict[str, list[str]] = {}
    reading, name = False, ""
    for line in (line.strip() for line in lines):
        if line in ("include:", "customChecks:"):
            reading = line == "include:"
        elif reading and (match := re.fullmatch(r"- [\'\"]?([\w-]+)[\'\"]?", line)):
            included.add(match[1])
        elif match := re.fullmatch(r"- name: [\'\"]?([\w-]+)[\'\"]?", line):
            reading, name = False, match[1]
            blocks[name] = []
        elif name:
            blocks[name].append(line)
    problems += [f"{LINTER} doesn't include {check}" for check in REQUIRED if check not in included]
    for check, params in CUSTOM.items():
        wanted = (*params, "requirementsType: any", "- DeploymentLike")
        if not all(line in blocks.get(check, []) for line in wanted):
            problems.append(f"{LINTER} asks less of {check}")
    return problems


# --- the rule ---------------------------------------------------------------------------------------------------------


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _python(folder: Path, *, any_pyproject: bool) -> bool:
    """Whether `folder` holds a Python project: a `[project]` or `[tool.poetry]` table (or, for a listed folder, any
    `pyproject.toml`), a `poetry.lock`, a `requirements.txt` or a `setup.py`."""
    if any_pyproject and (folder / "pyproject.toml").is_file():
        return True
    pyproject = _toml(folder / "pyproject.toml")
    tool = pyproject.get("tool")
    if isinstance(pyproject.get("project"), dict) or (isinstance(tool, dict) and isinstance(tool.get("poetry"), dict)):
        return True
    return any((folder / name).is_file() for name in ("poetry.lock", "requirements.txt", "setup.py"))


def _cargo_members(root: Path) -> list[str]:
    """The folders of the root Cargo workspace's member crates: `[workspace] members` (globs) less `exclude`."""
    workspace = _toml(root / "Cargo.toml").get("workspace")
    if not isinstance(workspace, dict):
        return []

    def folders(key: str) -> set[str]:
        globs = workspace.get(key, [])
        found = set()
        for glob in globs if isinstance(globs, list) else []:
            pattern = glob.strip("/") if isinstance(glob, str) else ""
            if pattern in ("", ".") or ".." in pattern.split("/"):
                continue
            try:
                paths = list(root.glob(pattern))
            except (ValueError, NotImplementedError):  # a pattern Path.glob doesn't take: no member from it
                continue
            for path in paths:
                if (path / "Cargo.toml").is_file() and path != root:
                    found.add(path.relative_to(root).as_posix())
        return found

    return sorted(folders("members") - folders("exclude"))


def _root_project(root: Path, listed: list[str] | None = None) -> str | None:
    """The stack of the project the root holds for CI, or None: a Python project CI installs (a uv workspace's root
    without a `[project]` table holds none), else a Go module, else a Cargo package, or a Cargo workspace with a
    member that isn't listed (a workspace whose members are all listed has no jobs of its own)."""
    if _python(root, any_pyproject=False):
        return "python"
    if (root / "go.mod").is_file():
        return "go"
    manifest = _toml(root / "Cargo.toml")
    if isinstance(manifest.get("package"), dict):
        return "rust"
    if any(member not in (listed or []) for member in _cargo_members(root)):
        return "rust"
    return None


def _table(data: object, key: str) -> dict:
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def _names(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _record_problems(root: Path) -> list[str]:
    """What `.swerepo.toml` leaves unchecked: a project with no answer, or a chart that only warns."""
    state = _toml(root / ".swerepo.toml")
    projects, deploy = _table(state, "projects"), _table(state, "deploy")
    listed, charts = _names(projects.get("listed")), _table(deploy, "charts")
    decided = {*charts, *_names(projects.get("shared")), *_names(deploy.get("not_deployed"))}
    expected = [*(["."] if _root_project(root, listed) else []), *listed]
    problems = [f"{project}: neither a chart nor recorded as not deployed" for project in expected
                if project not in decided]  # fmt: skip
    return problems + [f"{project}: enforce isn't true" for project in charts
                       if _table(charts, project).get("enforce") is not True]  # fmt: skip


def _expected(root: Path) -> dict[str, tuple[str, set[str]]]:
    """Each recorded chart's folder with its kind (a service when any project using it is one) and values files."""
    found: dict[str, tuple[str, set[str]]] = {}
    charts = _table(_table(_toml(root / ".swerepo.toml"), "deploy"), "charts")
    for project in charts:
        chart = _table(charts, project)
        path, kind = str(chart.get("path")), str(chart.get("kind", "service"))
        before, values = found.get(path, (kind, set()))
        found[path] = ("service" if "service" in (before, kind) else kind, values | set(_names(chart.get("values"))))
    return found


def _problems(root: Path) -> list[str]:
    found = []
    for name in (WORKFLOW, LINTER):
        if not (root / name).is_file():
            found.append(f"{name} is missing")
    if found:
        return found
    workflow, linter = ((root / name).read_text(encoding="utf-8", errors="replace") for name in (WORKFLOW, LINTER))
    return _record_problems(root) + _workflow_problems(workflow, _expected(root)) + _linter_problems(linter)


def test_ci_still_checks_every_chart_and_ci_ok_needs_it():
    assert _problems(ROOT) == []


def test_the_record_covers_every_project(tmp_path: Path):
    def said(text: str) -> list[str]:
        (tmp_path / ".swerepo.toml").write_text(text, encoding="utf-8")
        return _record_problems(tmp_path)

    listed = '[projects]\nlisted = ["api", "common"]\nshared = ["common"]\n'
    chart = '[deploy.charts.api]\npath = "api/chart"\nkind = "service"\nenforce = {}\n'
    assert said(listed + chart.format("true")) == []
    assert said(listed + chart.format("false")) == ["api: enforce isn't true"]
    assert said(listed) == ["api: neither a chart nor recorded as not deployed"]
    assert said(listed + '[deploy]\nnot_deployed = ["api"]\n') == []
    (tmp_path / "go.mod").write_text("module example.com/app\n", encoding="utf-8")
    assert said(listed + chart.format("true")) == [".: neither a chart nor recorded as not deployed"]


def test_the_kube_linter_file_is_read_as_text():
    good = """checks:
  doNotAutoAddDefaults: true
  include:  # each one required
    - cpu-requests-and-limits
    - memory-requests-and-limits
    - no-liveness-probe
    - no-readiness-probe
    - run-as-non-root
customChecks:
  - name: cpu-requests-and-limits
    template: cpu-requirements
    scope:
      objectKinds:
        - DeploymentLike
    params:
      requirementsType: any
      lowerBoundMillis: 0
      upperBoundMillis: 0
  - name: memory-requests-and-limits
    template: memory-requirements
    scope:
      objectKinds:
        - DeploymentLike
    params:
      requirementsType: any
      lowerBoundMB: 0
      upperBoundMB: 0
"""
    assert _linter_problems(good) == []
    for weakened in (
        good.replace("    - run-as-non-root\n", ""),
        good.replace("    - run-as-non-root\n", "    # - run-as-non-root\n"),
        good.replace("  include:", "  exclude: [run-as-non-root]\n  include:"),
        good.replace("  include:", '  "ignorePaths":\n    - "**"\n  include:'),
        good.replace("requirementsType: any", "requirementsType: request", 1),
        good.replace("upperBoundMB: 0", "upperBoundMB: -1"),
    ):
        assert _linter_problems(weakened), weakened
