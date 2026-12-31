"""What a repository deploys with Helm (ADR-20261223-8c26, change D): the projects a chart can belong to, the charts
already there, and which is whose. Only reads; `init` writes and `check` reports.

A chart belongs to a project: a listed one that isn't a shared package, or the root's (`.`). SWERepo never deploys.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from swerepo import ci
from swerepo.blocks import inside
from swerepo.detect import NON_PROJECT_DIRS
from swerepo.state import CHART_KINDS, FILE_NAME, Chart

SERVICE, CRON = CHART_KINDS
_LIBRARY = re.compile(r"^type:\s*[\"']?library\b", re.MULTILINE)
_KIND = re.compile(r"^kind:\s*[\"']?(\w+)", re.MULTILINE)
_YAML_WORDS = frozenset({"y", "n", "yes", "no", "on", "off", "true", "false", "null"})
_LONG_RUNNING = frozenset({"Deployment", "StatefulSet", "DaemonSet"})

# A starter chart's files and templates, by kind: written once, the team's from then on
STARTER_FILES = {
    SERVICE: (
        ("Chart.yaml", "deploy/chart"),
        ("values.yaml", "deploy/values-service"),
        ("templates/deployment.yaml", "deploy/deployment"),
        ("templates/service.yaml", "deploy/service"),
    ),
    CRON: (
        ("Chart.yaml", "deploy/chart"),
        ("values.yaml", "deploy/values-cron"),
        ("templates/cronjob.yaml", "deploy/cronjob"),
    ),
}


# words in a folder's name that say it runs on a schedule
_SCHEDULED = {"cron", "cronjob", "cronjobs", "job", "jobs", "nightly"}


@dataclass(frozen=True)
class Found:
    """The existing charts a project could have: those its folder's name points to, and those no project claims."""

    matches: tuple[str, ...] = ()
    others: tuple[str, ...] = ()

    @property
    def one(self) -> str | None:
        """The chart that is the project's without asking: its only match."""
        return self.matches[0] if len(self.matches) == 1 else None

    @property
    def unclear(self) -> bool:
        """Several could be its own, or none is and some belong to nobody."""
        return len(self.matches) > 1 or (not self.matches and bool(self.others))


def named(project: str) -> str:
    return "the root's project" if project == "." else project


def root_is_project(root: Path, listed: list[str], files: Iterable[str], skipped: Iterable[str] = ()) -> bool:
    """Whether the root has a project CI gives jobs: Python it can install, a Go module, a crate or workspace with
    work of its own, or a Node project that is more than the repository's tools and has work beside its workspace's
    listed members. `skipped`: the projects recorded as not covered."""
    return ci.root_stack(root, listed, files, skipped) is not None


def projects(
    root: Path, listed: list[str], shared: list[str], files: Iterable[str], skipped: Iterable[str] = ()
) -> list[str]:
    """The projects that are deployed or not: the root's first (`.`), then the listed ones that aren't shared."""
    own = ["."] if root_is_project(root, listed, files, skipped) else []
    return [*own, *(p for p in listed if p not in shared)]


def chart_folders(root: Path, files: Iterable[str]) -> list[str]:
    """Every chart's folder, repository-relative: never a library chart, another chart's dependency (in its
    `charts/`), one among tests or examples, or one whose path isn't safe to write into a workflow."""
    every = {path.rpartition("/")[0] or "." for path in files if path.rpartition("/")[2] == "Chart.yaml"}
    found = []
    for folder in sorted(every - {"."}):
        parts = folder.split("/")
        above = ["/".join(parts[:i]) or "." for i, part in enumerate(parts) if part == "charts"]
        if any(chart in every for chart in above) or set(parts[:-1]) & NON_PROJECT_DIRS:
            continue
        if not ci.valid_folder(folder) or not inside(root, root / folder / "Chart.yaml"):
            continue
        if not _LIBRARY.search(_text(root / folder / "Chart.yaml")):
            found.append(folder)
    return found


def find(folders: list[str], deployable: list[str], repository: str, claimed: Iterable[str] = ()) -> dict[str, Found]:
    """Each project's possible charts. A chart in a project's folder is its own; `charts/<name>/` and
    `deploy/helm/<name>/` are the project's of that name, while only one has it. The root's: `chart/`, `deploy/helm/`,
    those two named after the repository, or the only chart when it is the only project. `claimed`: the charts
    recorded already."""
    last = [project.rsplit("/", 1)[-1] for project in deployable]
    matches: dict[str, list[str]] = {project: [] for project in deployable}
    for folder in folders:
        owner = max((p for p in deployable if folder.startswith(f"{p}/")), key=len, default=None)
        if owner is not None:
            matches[owner].append(folder)
            continue
        for project in deployable:
            name = repository if project == "." else project.rsplit("/", 1)[-1]
            places = {f"charts/{name}", f"deploy/helm/{name}"}
            if project == ".":
                places |= {"chart", "deploy/helm"}
            elif last.count(name) > 1:  # services/api and admin/api: whose is charts/api?
                continue
            if folder in places:
                matches[project].append(folder)
    if deployable == ["."] and len(folders) == 1:
        matches["."] = list(folders)
    taken = {folder for found in matches.values() for folder in found} | set(claimed)
    others = tuple(folder for folder in folders if folder not in taken)
    return {project: Found(tuple(found), others) for project, found in matches.items()}


def kind_of(root: Path, folder: str) -> str:
    """An existing chart's kind, from its templates: `cron` when it has a CronJob and nothing that keeps running."""
    kinds: set[str] = set()
    templates = root / folder / "templates"
    for path in sorted(templates.rglob("*.y*ml")) if templates.is_dir() else []:
        kinds.update(_KIND.findall(_text(path)))
    return CRON if "CronJob" in kinds and not kinds & _LONG_RUNNING else SERVICE


def kind_by_name(project: str) -> str:
    """The kind a project's own folder name suggests, for the question's default: `services/cron-service` runs on a
    schedule. Only a suggestion, shown before Enter takes it: nothing in the code says how a project is run."""
    words = re.split(r"[^a-z0-9]+", project.rsplit("/", 1)[-1].lower())
    return CRON if _SCHEDULED & set(words) else SERVICE


def starter_folder(project: str) -> str:
    """Where a starter chart goes: with its service, so it moves with it and has its code owner."""
    return "chart" if project == "." else f"{project}/chart"


def holds_chart(root: Path, folder: str) -> bool:
    """Whether `folder` has a Chart.yaml, whatever kind of chart it is, a link that leads nowhere included."""
    path = root / folder / "Chart.yaml"
    return path.is_symlink() or path.exists()


def in_the_way(root: Path, project: str) -> str | None:
    """Why `project` can't get a starter chart: its folder has a chart already, one SWERepo doesn't deploy by itself,
    or it would have been found (Copilot on PR #64)."""
    new = starter_folder(project)
    if not holds_chart(root, new):
        return None
    return (f"{new} already holds a chart SWERepo doesn't deploy by itself (a library chart, or one among tests or "
            f"examples), so {named(project)} gets no new one there: move it, or record the chart to use in "
            f'{FILE_NAME} under [deploy.charts."{project}"]')  # fmt: skip


def chart_name(name: str) -> str:
    """`name` as Helm and Kubernetes allow it: lower-case letters, digits and `-`, a letter first, at most 53
    characters, and never a word YAML reads as something else (`on`, `null`)."""
    plain = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not plain[:1].isalpha() or plain in _YAML_WORDS:
        plain = f"service-{plain}".strip("-")
    return plain[:53].rstrip("-")


KUBE_LINTER = ".github/swerepo/kube-linter.yaml"  # what the `charts` job requires; SWERepo keeps it current
TOOLS = ("helm", "kube-linter")  # what AGENTS.md's chart commands run
_PROBES = "no-liveness-probe,no-readiness-probe"


def checks(charts: dict[str, Chart]) -> list[ci.ChartCheck]:
    """The charts as the `charts` job checks them, each once: one that serves several projects is a service when any
    of them is, and enforced when any is."""
    found: dict[str, ci.ChartCheck] = {}
    for chart in charts.values():
        before = found.get(chart.path)
        kind = SERVICE if before is not None and before.kind == SERVICE else chart.kind
        values = tuple(dict.fromkeys([*(before.values if before else ()), *chart.values]))
        enforce = chart.enforce or bool(before and before.enforce)
        found[chart.path] = ci.ChartCheck(chart.path, kind, enforce, values)
    return list(found.values())


def commands(charts: dict[str, Chart]) -> list[tuple[str, list[str]]]:
    """Each chart and the commands that check it on a person's machine, for AGENTS.md: with its own values, as the job
    does first, rendered by the Helm installed there."""
    found = []
    for check in checks(charts):
        skip = f" --exclude {_PROBES}" if check.kind == CRON else ""
        lint = f"kube-linter lint --fail-if-no-objects-found --config {KUBE_LINTER}{skip} -"
        found.append((check.path, [f"helm lint --strict {check.path}", f"helm template check {check.path} | {lint}"]))
    return found


# What makes a chart keep state, and an opt-out of a check, as its templates say it (ADR-20261223-8c26, change D.8)
_COMMENT = re.compile(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}|(?:^|(?<=\s))#[^\n]*", re.DOTALL | re.MULTILINE)
_STATEFUL = re.compile(
    r"^\s*(?:-\s+)?(?:kind:\s*[\"']?(PersistentVolumeClaim|StatefulSet)\b|(volumeClaimTemplates?|persistentVolumeClaim)\s*:)",
    re.MULTILINE,
)
_OPT_OUT = re.compile(r"ignore-check\.kube-linter\.io/[\w-]+")
_KEY = re.compile(r"^( *(?:- +)*)[\"']?([\w./-]+)[\"']?\s*:(?:\s+(.*))?$")
_ON = re.compile(r"^[\"']?(?:true|yes|on)[\"']?$", re.IGNORECASE)
_FLOW_ON = re.compile(r"\benabled[\"']?\s*:\s*(?:true|yes|on)\b", re.IGNORECASE)


def chart_texts(files: Iterable[str], chart: str, values: Iterable[str] = ()) -> list[str]:
    """A chart's YAML files and templates among `files`, vendored charts included, and its recorded values files."""
    own = {path for path in files if path.startswith(f"{chart}/") and path.endswith((".yaml", ".yml", ".tpl"))}
    return sorted(own | (set(files) & set(values)))


def needs_adr(texts: Iterable[str]) -> dict[str, int]:
    """What in a chart's files needs an ADR when it is new, each with how often it is there: stored state, and a check
    of kube-linter's opted out of. Comments don't count; values are read by their indentation."""
    found: dict[str, int] = {}
    on: set[str] = set()
    for raw in texts:
        text = _COMMENT.sub("", raw)
        for match in _STATEFUL.finditer(text):
            name = f"a {match[1]}" if match[1] else match[2]
            found[name] = found.get(name, 0) + 1
        for name in _OPT_OUT.findall(text):
            found[name] = found.get(name, 0) + 1
        on |= _persistence(text)
    return {**found, **{f"{path} turned on": 1 for path in on}}


def _persistence(text: str) -> set[str]:
    """The keys, by their path, that turn storage on: an `enabled: true` under a key named `persistence`."""
    found: set[str] = set()
    above: list[tuple[int, str]] = []
    for line in text.splitlines():
        match = _KEY.match(line.rstrip())
        if match is None:
            continue
        indent, key, value = len(match[1]), match[2], (match[3] or "").strip()
        while above and above[-1][0] >= indent:
            above.pop()
        names = [part for _, name in above for part in name.split(".")] + key.split(".")
        if "persistence" in names[:-1] and names[-1] == "enabled" and _ON.match(value):
            found.add(".".join(names))
        elif "persistence" in names and value.startswith("{") and _FLOW_ON.search(value):
            found.add(".".join([*names, "enabled"]))
        above.append((indent, key))
    return found


def problem(root: Path, project: str, chart: Chart) -> str | None:
    """Why a recorded chart can't be used: a path that isn't safe to write into a workflow, or one that leads out of
    the repository, links followed. The path itself is never repeated."""
    for path in (chart.path, *chart.values):
        if not ci.valid_folder(path):
            return f"the chart of {named(project)}: a path has characters SWERepo can't write into a workflow"
        if not inside(root, root / path):
            return f"the chart of {named(project)}: a path leads out of the repository"
    return None


def missing_files(root: Path, chart: Chart) -> list[str]:
    """The files the chart needs that aren't there: its Chart.yaml and recorded values files. Helm needs no
    values.yaml: a chart that reads one fails to render in the `charts` job."""
    needed = [f"{chart.path}/Chart.yaml", *chart.values]
    return [path for path in needed if not (root / path).is_file()]


def parse(text: str) -> dict[str, str]:
    """`--charts services/api,services/nightly=cron` as {folder: kind}. Raises ValueError."""
    wanted: dict[str, str] = {}
    for part in (p.strip() for p in text.split(",") if p.strip()):
        folder, equals, kind = part.partition("=")
        folder, kind = folder.strip().strip("/"), kind.strip()
        if equals and kind not in CHART_KINDS:
            raise ValueError(f"--charts {folder}={kind}: one of {' or '.join(CHART_KINDS)}")
        if folder != "." and not ci.valid_folder(folder):
            raise ValueError("--charts: each project is a folder inside the repository, or . for the root")
        if folder in wanted:
            raise ValueError(f"--charts names {folder} twice")
        wanted[folder] = kind or SERVICE
    if not wanted:
        raise ValueError("--charts names the projects to deploy, such as --charts services/api,services/nightly=cron")
    return wanted


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
