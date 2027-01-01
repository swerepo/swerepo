"""The `seamspec` component (spec §6.8, §13; ADR-20261124-cd64).

SWERepo uses SeamSpec only through its public command line, and reads SeamSpec's own files to know where it stands:
`.seamspec/config.toml` for the mode, and the ledger's `.seamspec/invariants/*.json` for each rule's status and origin.
Reading never writes. `seamspec init` runs only in the person's terminal, never with `--accept-auto-run`; SWERepo
never installs, upgrades or trusts SeamSpec for the person.

The hygiene rules are tests SWERepo ships as versioned templates (`seamspec/hygiene-<name>@<version>`), proposed
with `seamspec propose --json -` and the origin reference `swerepo:hygiene/<name>@<version>`, so a later run
recognises them. A rule the repository already locks for the same behaviour is adopted instead (`[seamspec.adopted]`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from packaging.version import InvalidVersion, Version

from swerepo import boundaries, chartrule, ci, deploy, node, privacy
from swerepo.blocks import ADR_INDEX, inside
from swerepo.detect import detect
from swerepo.fingerprint import HTML, BlockError, find_block
from swerepo.state import HYGIENE_RULES, Chart, State, StateError

CONFIG = ".seamspec/config.toml"
INVARIANTS = ".seamspec/invariants"
WORKFLOW = ".github/workflows/seamspec.yml"
EARNED_SPEC = "docs/EARNED_SPEC.md"
ORIGIN = "swerepo:hygiene/"
TIMEOUT = 120
PLACEHOLDER_OWNER = "@your-team/leads"  # what SeamSpec's strict CODEOWNERS block holds until a person replaces it
_VERSION = re.compile(r"(\d+(?:\.\d+)+\S*)")
_UNRELEASED = re.compile(r"^##\s*\[Unreleased\]", re.IGNORECASE | re.MULTILINE)  # as hygiene/changelog@1 reads it
_UNPINNED = re.compile(r"^\s*(?:-\s+)?uses:\s*(?!\./)[^@\s]+@(?![0-9a-f]{40}\b)\S+", re.MULTILINE)


@dataclass(frozen=True)
class Hygiene:
    name: str
    component: str  # proposed only when this component is set up
    version: int
    title: str
    assertion: str
    scope_paths: tuple[str, ...]

    @property
    def template(self) -> str:
        return f"seamspec/hygiene-{self.name}@{self.version}"

    @property
    def origin_ref(self) -> str:
        return f"{ORIGIN}{self.name}@{self.version}"


HYGIENE = {
    rule.name: rule
    for rule in (
        # @2: a crate's published authors in Cargo.toml (review P12-D09, P12-D14.3); @3: the people a package.json
        # names, and npm logins (ADR-20261226-1e88, change I.4)
        Hygiene(
            "privacy", "security", 3,
            "No personal email addresses, home-folder paths or npm logins in tracked files",
            "Every tracked text file is free of personal email addresses and home-folder paths, and no .npmrc holds "
            "the value of an _authToken, _auth or _password (${NPM_TOKEN} only names a variable; a default written "
            "into it is a value). Allowed: GitHub "
            "noreply addresses, reserved example domains, git@ in SSH remotes, emails declared in pyproject.toml's "
            "[project] authors and maintainers or in a tracked Cargo.toml's [package] or [workspace.package] "
            "authors, emails of the author, contributors and maintainers in a tracked package.json, emails in a "
            "package's deprecation message in npm's or pnpm's lock file, emails in SECURITY.md, placeholder home "
            "folders (/Users/me, /home/user, C:\\Users\\you, runner, Shared), any line marked "
            "'swerepo: allow-privacy', and the files or folders under [privacy] allow_paths in .swerepo.toml. A "
            "finding names the file, line and kind, never what was found.",
            ("**/*",),
        ),
        # @2: each listed project's own index too, with service docs (review P10-D11); @3: a shared package has none
        # (ADR-20261223-8c26)
        Hygiene(
            "adr-index", "docs", 3,
            "Every ADR is listed in its ADR index, and no index lists an ADR without a file",
            "Every ADR file (ADR-YYYYMMDD-xxxx-title.md) in the ADR folder ([adopted] adr_dir in .swerepo.toml, else "
            "docs/adr), and, while [projects] service_docs is true, in the own ADR folder of each "
            "listed project that isn't in [projects] shared "
            "([projects.adopted.\"<project>\"] adr_dir, else <project>/docs/adr), is listed once in its folder's "
            "README.md index between the swerepo:adr-index markers, by its own row's link to the file "
            "([ADR-YYYYMMDD-xxxx](file.md) in the first cell; an ID named elsewhere in a row doesn't count), and no "
            "index links a file that doesn't exist.",
            ("docs/adr/", "**/*.md", ".swerepo.toml"),
        ),
        Hygiene(
            "changelog", "docs", 1,
            "CHANGELOG.md keeps an [Unreleased] section",
            "CHANGELOG.md exists and has a '## [Unreleased]' heading (Keep a Changelog), so every change has a place "
            "to be recorded before a release.",
            ("CHANGELOG.md",),
        ),
        # @3: Go's and Rust's runners, and their projects at the root (review P12-D01, P12-D14); @4: npm test, pnpm
        # test, vitest and jest, each in its project's or member's folder (ADR-20261226-1e88, change H.1)
        Hygiene(
            "ci-tests", "ci", 4,
            "CI still runs the tests, and ci-ok still needs them",
            "In .github/workflows/swerepo-ci.yml, a test job when the root holds a project (a Python project CI "
            "installs, a Go module, a Cargo package or workspace with a member that isn't listed, or a Node project "
            "that is more than the repository's tools) or nothing is listed, and a test-<project> job for every folder "
            "in .swerepo.toml's [projects] listed, each runs its "
            "project's test runner, read from the project's files first and its recorded stack second: pytest "
            "through its package manager (uv run [options] pytest, uv run --no-project python -m pytest, uvx "
            "poetry@<version> run pytest), go test, cargo test, or npm test, pnpm test, vitest or jest run in the "
            "project's folder and, while members of its workspace are listed, in each other member that has tests "
            "(every member's script at once, --if-present included, only while a member has one), as a command of its "
            "own at the top of its "
            "step's script, is not switched off (if: false) and not allowed to fail (continue-on-error: true) at job "
            "or step level, and isn't masked (||, ;, a pipe, &, --version, --help, pytest's --collect-only, Go's -c, "
            "-n and -list, Cargo's --no-run, --list and --ignored, vitest's list, jest's --listTests, "
            "--passWithNoTests, && unless it is the script's last command). "
            "ci-ok's needs names each of them, and ci-ok still fails when one fails: it "
            "runs if: always(), isn't allowed to fail, and has a step that reads the jobs' results (NEEDS: "
            "${{ toJSON(needs) }}) into a variable and then runs `if [ -n \"$var\" ]; then` with a non-zero `exit` "
            "before any other. Both steps stop at their first failing command: GitHub's own bash or sh, no set +e, "
            "and no exit before them.",
            (".github/workflows/swerepo-ci.yml", ".swerepo.toml", "pyproject.toml", "requirements.txt", "setup.py",
             "poetry.lock", "go.mod", "Cargo.toml", "**/package.json", "**/pnpm-workspace.yaml"),
        ),
        # both ADR-20261223-8c26: proposed only where they pass (`applies`), so neither starts out failing
        # service-boundaries@2: TypeScript and JavaScript, and workspaces' unlisted members (ADR-20261226-1e88)
        Hygiene(
            "service-boundaries", "docs", 2,
            "No project uses another's code, unless that other is a shared package",
            "Of the projects in .swerepo.toml's [projects] listed, and the root's when it holds a project, none uses "
            "the code of another that isn't in [projects] shared, as far as tracked files say: a Python requirement in "
            "pyproject.toml or requirements*.txt that leads to it by path, file: URL or uv workspace, or a pytest "
            "pythonpath entry in it; a Go import of its module outside vendor/ and testdata/; a Rust path dependency, "
            "inherited ones included; in TypeScript and JavaScript a package.json dependency on its package in the "
            "same npm or pnpm workspace or by path, a tsconfig's paths, references or extends into it, or an import "
            "by path into it. A Cargo, uv, npm or pnpm workspace's member that isn't listed counts as its "
            "workspace's, and that workspace's other members may use it. A shared table, a call to an internal "
            "endpoint, or an import by an alias can't be seen.",
            (".swerepo.toml", "**/pyproject.toml", "**/requirements*.txt", "**/pytest.ini", "**/tox.ini",
             "**/setup.cfg", "**/*.go", "**/go.mod", "**/Cargo.toml", "**/package.json", "**/pnpm-workspace.yaml",
             "**/.npmrc", "**/tsconfig*.json", *(f"**/*{end}" for end in node.SOURCES)),
        ),
        Hygiene(  # @2: a Node project at the root is one too (ADR-20261226-1e88)
            "charts", "deploy", 2,
            "CI still checks every Helm chart, and ci-ok still needs it",
            "Every project (listed and not shared, or the root's) has a chart under .swerepo.toml's [deploy.charts] or "
            "is in [deploy] not_deployed, and every chart has enforce = true. In "
            ".github/workflows/swerepo-ci.yml, the charts job checks each of those charts as recorded, failing the "
            "job, with its own and each other values file: helm lint --strict, kubeconform -strict and kube-linter "
            "lint with .github/swerepo/kube-linter.yaml, each reporting its failure, and the script ends with the "
            "result. The job and its step aren't switched off (if: false) or allowed to fail (continue-on-error: "
            "true), use GitHub's own bash or sh with no set +e, and ci-ok's needs names the job. "
            ".github/swerepo/kube-linter.yaml includes the checks for CPU and memory requests and limits, both probes "
            "and a non-root user, with no exclude and no ignorePaths.",
            (".github/workflows/swerepo-ci.yml", ".github/swerepo/kube-linter.yaml", ".swerepo.toml", "**/Chart.yaml",
             "package.json"),
        ),
    )
}  # fmt: skip
assert tuple(HYGIENE) == HYGIENE_RULES


@dataclass(frozen=True)
class Rule:
    id: str
    status: str  # PROPOSED | LOCKED | SUPERSEDED | REJECTED
    title: str
    origin_ref: str | None


@dataclass
class Ledger:
    """What SeamSpec's own files say, read without writing anything."""

    set_up: bool = False
    mode: str | None = None
    rules: dict[str, Rule] = field(default_factory=dict)

    @classmethod
    def read(cls, root: Path) -> Ledger:
        config = root / CONFIG
        if not config.is_file():
            return cls()
        try:
            mode = tomllib.loads(config.read_text(encoding="utf-8")).get("mode")
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            mode = None
        rules = {}
        folder = root / INVARIANTS
        for path in sorted(folder.glob("inv_*.json")) if folder.is_dir() else []:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError):
                continue
            if not isinstance(data, dict) or not isinstance(data.get("id"), str):
                continue
            origin = data.get("origin") if isinstance(data.get("origin"), dict) else {}
            ref = origin.get("ref") if isinstance(origin.get("ref"), str) else None
            rules[data["id"]] = Rule(data["id"], str(data.get("status", "")), str(data.get("title", "")), ref)
        return cls(True, mode if isinstance(mode, str) else None, rules)

    def locked(self) -> list[Rule]:
        return [rule for rule in self.rules.values() if rule.status == "LOCKED"]

    def waiting(self) -> list[Rule]:
        return [rule for rule in self.rules.values() if rule.status == "PROPOSED"]

    def hygiene(self, name: str, adopted: dict[str, str]) -> tuple[str, str | None]:
        """(status, rule id) of a hygiene rule: locked, proposed, adopted, adopted-not-locked, declined (the person
        rejected or retired SWERepo's rule: never proposed again) or missing. An adoption the person made counts
        before an earlier SWERepo rule they declined (review P7-F10)."""
        prefix = f"{ORIGIN}{name}@"

        def ours(*statuses: str) -> Rule | None:
            for status in statuses:
                for rule in self.rules.values():
                    if rule.status == status and (rule.origin_ref or "").startswith(prefix):
                        return rule
            return None

        if found := ours("LOCKED", "PROPOSED"):
            return ("locked" if found.status == "LOCKED" else "proposed"), found.id
        if name in adopted:
            rule = self.rules.get(adopted[name])
            return ("adopted" if rule is not None and rule.status == "LOCKED" else "adopted-not-locked"), adopted[name]
        if found := ours("REJECTED", "SUPERSEDED"):
            return "declined", found.id
        return "missing", None

    def older(self, rule: Hygiene) -> tuple[str, Rule | None, int] | None:
        """When SWERepo's locked rule `rule.name` is an earlier version than `rule`, as a repository set up before it
        has (PR #40 review): (that locked rule's id, the current version's rule if there is one, in any status, and
        the locked rule's version, review P12-D14). None when the locked rule is the current version, or there is
        none of SWERepo's."""
        prefix, current = f"{ORIGIN}{rule.name}@", rule.origin_ref
        locked = [r for r in self.locked() if (r.origin_ref or "").startswith(prefix)]
        if not locked or any(r.origin_ref == current for r in locked):
            return None
        newer = [r for r in self.rules.values() if r.origin_ref == current]
        order = ("PROPOSED", "LOCKED", "REJECTED", "SUPERSEDED")
        newer.sort(key=lambda r: order.index(r.status) if r.status in order else len(order))
        version = (locked[0].origin_ref or "").removeprefix(prefix)
        return locked[0].id, (newer[0] if newer else None), int(version) if version.isdigit() else 1


def _text(root: Path, path: str) -> str | None:
    target = root / path
    if not inside(root, target) or target.is_symlink() or not target.is_file():
        return None
    try:
        return target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def index_intact(root: Path, adr_dir: str) -> bool:
    """Whether an ADR folder's README.md has one intact index."""
    readme = _text(root, f"{adr_dir.rstrip('/')}/README.md")
    try:
        return readme is not None and find_block(readme, style=HTML, marker=ADR_INDEX) is not None
    except BlockError:
        return False


def indexed_services(root: Path, services: list[str], own: set[str]) -> list[str]:
    """The listed projects' ADR folders the adr-index rule covers: a project's own folder only while its README has
    SWERepo's index, as the rule's test skips it otherwise (review P10-F02)."""
    return [folder for folder in services if folder not in own or index_intact(root, folder)]


def applies(root: Path, name: str, adr_dir: str, services: list[str] | tuple[str, ...] = (),
            files: Sequence[str] | None = None) -> bool:  # fmt: skip
    """Whether a hygiene rule has its subject in the repository as it is, so its test can pass from the start
    (review P7-F06): the ADR README with one intact index (and each listed project's, with service docs: P10-D11), a
    CHANGELOG.md with `## [Unreleased]`, swerepo-ci.yml; and for Phase 13's two, only where they pass. The same answer
    for `init` (with what its plan creates) and `check`. `files`: the repository's, when they are read already."""
    if name == "adr-index":
        return all(index_intact(root, folder) for folder in (adr_dir, *services))
    if name == "changelog":
        changelog = _text(root, "CHANGELOG.md")
        return changelog is not None and _UNRELEASED.search(changelog) is not None
    if name == "ci-tests":
        return _text(root, ".github/workflows/swerepo-ci.yml") is not None
    if name in ("service-boundaries", "charts"):
        try:
            state = State.load(root)
        except StateError:
            return False
        if state is None:
            return False
        files = files if files is not None else detect(root).files
        if name == "service-boundaries":
            return boundaries_hold(
                root, state.projects_listed, state.projects_shared, files, state.projects_not_covered
            )
        decided = {*state.charts, *state.not_deployed}
        listed, shared = state.projects_listed, state.projects_shared
        projects = deploy.projects(root, listed, shared, files, state.projects_not_covered)
        workflow = _text(root, ".github/workflows/swerepo-ci.yml")
        return set(projects) <= decided and charts_hold(state.charts, workflow, _text(root, deploy.KUBE_LINTER))
    return True


def boundaries_hold(
    root: Path, listed: list[str], shared: list[str], files: Sequence[str], skipped: Sequence[str] = ()
) -> bool:
    """Whether hygiene/service-boundaries passes here: two or more projects, and none using another's code, read as
    `check` reads it (ADR-20261223-8c26, change B.4)."""
    own = ["."] if deploy.root_is_project(root, listed, files, skipped) else []
    return len([*own, *listed]) > 1 and not boundaries.crossings(root, [*own, *listed], shared, files)


def charts_hold(charts: dict[str, Chart], workflow: str | None, linter: str | None) -> bool:
    """Whether hygiene/charts passes with these charts, this swerepo-ci.yml and these kube-linter settings, every
    project being decided (change D.9): read as the rule reads them, whoever wrote them (review P13-F02)."""
    if not charts or not all(chart.enforce for chart in charts.values()) or workflow is None or linter is None:
        return False
    expected = {check.path: (check.kind, set(check.values)) for check in deploy.checks(charts)}
    return not chartrule.problems(workflow, linter, expected)


def outgrown(
    root: Path, name: str, listed: list[str], services: list[str], locked: int = 1, shared: Sequence[str] = (),
    files: Sequence[str] = (), skipped: Sequence[str] = (),
) -> str | None:  # fmt: skip
    """Why the earlier version of a hygiene rule locked here (`locked`, its version) no longer covers this repository,
    or None while it still does (review P12-D14): adr-index@1 checks the root's ADR index only (PR #40 review), and
    @2 asks a shared package (`shared`, with service docs on) for one too (ADR-20261223-8c26); ci-tests@1 and @2
    accept only pytest (review P12-D01), and @1 asks for a root test job running `uv run pytest` (review P11-D05);
    privacy@1 doesn't allow a crate's published authors (review P12-D09), nor @2 a package.json's people. From
    ADR-20261226-1e88 (`files`: the repository's, `skipped`: the projects recorded as not covered):
    service-boundaries@1 reads no TypeScript or JavaScript, nor a workspace's member nobody listed; ci-tests@3 and
    earlier don't know a Node project's tests; and charts@1 doesn't count one at the root. Said after "the locked
    rule"."""
    if name == "adr-index":
        if services and locked < 2:
            return "checks only the root's ADR index, not the listed projects'"
        without = [folder for folder in shared if not index_intact(root, f"{folder}/docs/adr")]
        if without and locked == 2:
            return f"asks for an ADR index in {_where(without)}, a shared package"
        return None
    if name == "privacy":
        if locked < 2 and privacy.cargo_declared(root):
            return "doesn't allow the authors a Cargo.toml declares"
        if locked < 3 and privacy.package_declared(root):
            return "doesn't allow the people a package.json names"
        if locked < 3 and privacy.lock_noted(root):
            return "doesn't allow the addresses npm copies into its lock file"
        return None
    if name == "service-boundaries":
        if locked >= 2:
            return None
        at_root = (root / node.MANIFEST).is_file() and not node.only_tools(root, files)
        found = [*(["."] if at_root else []), *(f for f in listed if ci.stack_of(root, f) == "node")]
        if found:
            return f"doesn't read TypeScript or JavaScript: {_where(found)}"
        if unread := boundaries.unread_before(root, listed, files):
            return f"doesn't read {_where(unread)}, in a workspace here and not listed"
        return None
    if name == "charts":
        if locked < 2 and ci.root_stack(root, listed, files, skipped) == "node":
            return "doesn't count the root's TypeScript or JavaScript project"
        return None
    if name != "ci-tests":
        return None
    installs = ci.install_command(root)[0] is not None
    root_other = not installs and any((root / manifest).is_file() for manifest in ("go.mod", "Cargo.toml"))
    stacks = ["."] if root_other else []
    stacks += [folder for folder in listed if ci.stack_of(root, folder) in ("go", "rust")]
    if stacks and locked < 3:
        return f"accepts only pytest, and Go or Rust runs the tests of {_where(stacks)}"
    in_node = ["."] if ci.root_stack(root, listed, files, skipped) == "node" else []
    in_node += [folder for folder in listed if ci.stack_of(root, folder) == "node"]
    if in_node and locked < 4:
        return f"doesn't accept npm, pnpm, vitest or jest, which run the tests of {_where(in_node)}"
    if locked >= 2:
        return None
    if listed and not installs:
        return "asks for a root test job, and this repository has no root project"
    others = [folder for folder in (".", *listed) if ci.manager(root, folder) in ("poetry", "pip")]
    if not others:
        return None
    return f"accepts only `uv run pytest`, and Poetry or pip runs the tests of {_where(others)}"


def _where(folders: list[str]) -> str:
    return ", ".join("the root" if folder == "." else f"{folder}/" for folder in folders)


def safe_target(root: Path, path: str) -> bool:
    """Whether SeamSpec may write `path` for SWERepo: inside the repository, and not a link (review P7-F03)."""
    target = root / path
    return inside(root, target) and not target.is_symlink()


# why SeamSpec has no pytest runner (the trial of 2026-12-09): `seamspec init` sets one up only for what it finds at the
# root (a pyproject.toml, setup.py, setup.cfg or requirements*.txt), and has no option to ask for one
NO_RUNNER = "SeamSpec has no pytest runner (it sets one up only for a Python project at the repository's root)"
RUNNER_TABLE = "[runners.pytest]"
# SeamSpec 0.1's own preset for it, less its comments. `seamspec init` leaves it in the config, commented out, only
# when it found no runner at all: beside `[runners.vitest]` the person adds it (ADR-20261226-1e88, change H.6)
PYTEST_PRESET = """[runners.pytest]
cmd = ["pytest", "-c", ".seamspec/pytest.ini", "--rootdir=.", "--noconftest", "--continue-on-collection-errors", "-q", \
"-p", "no:cacheprovider", "--junitxml={report}", "{each}"]
harness_dir = ".seamspec/tests"
filename = "test_{id}.py"
report = "junit"
config_files = [".seamspec/pytest.ini"]
paths = ["**/*.py"]"""
VITEST_RULES = "tests/seamspec"  # where SeamSpec's vitest runner keeps its rules' tests


def _runners(root: Path) -> dict[str, object] | None:
    """The config's runner tables by name; None without a config that can be read."""
    try:
        config = tomllib.loads((root / CONFIG).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    runners = config.get("runners")
    return (
        {name: table for name, table in runners.items() if isinstance(table, dict)} if isinstance(runners, dict) else {}
    )


def vitest_on(root: Path) -> bool:
    """Whether SeamSpec runs rules with vitest here: `[runners.vitest]` in its config or, before `seamspec init`
    wrote one, whether it will: SeamSpec 0.1 looks for vitest in the root's `package.json` alone (change H.4)."""
    runners = _runners(root)
    return "vitest" in (node.named_packages(node.manifest(root)) if runners is None else runners)


def preset_in_config(root: Path) -> bool:
    """Whether the config holds SeamSpec's commented-out pytest table, to uncomment; without one yet, it will."""
    text = _text(root, CONFIG)
    return text is None or re.search(r"^#\s*\[runners\.pytest\]", text, re.MULTILINE) is not None


def vitest_takes_rules(root: Path) -> bool:
    """Whether the project's own vitest run would pick SeamSpec's rules up too (change H.5): its test script runs
    vitest, and neither that nor vitest's settings name their folder or say which files are tests."""
    script = node.test_command(node.manifest(root))
    if not re.search(r"\bvitest\b", script) or VITEST_RULES in script or re.search(r"\s--dir\b", script):
        return False
    settings = [_text(root, f"{name}.config.{end}") or "" for name in ("vitest", "vite")
                for end in ("ts", "mts", "cts", "js", "mjs", "cjs")]  # fmt: skip
    return not any(VITEST_RULES in text or re.search(r"\b(?:include|dir)\s*:", text) for text in settings)


def runner_configured(root: Path) -> bool:
    """Whether `.seamspec/config.toml` has a `[runners.pytest]` table, which every hygiene rule needs: without it
    `seamspec propose` refuses them ("unknown runner 'pytest'"). True when the file can't be read, as SeamSpec then
    says so itself. Only looks."""
    runners = _runners(root)
    return runners is None or "pytest" in runners


PYTEST_INI = ".seamspec/pytest.ini"


def pytest_ini_missing(root: Path) -> bool:
    """Whether `[runners.pytest]` names SeamSpec's own `.seamspec/pytest.ini` (in its command or its config files)
    and the file isn't there: the runner was turned on by hand after `seamspec init` ran without it, and only
    `seamspec init` writes the file (review P12-T01). False when the config can't be read."""
    table = (_runners(root) or {}).get("pytest")
    if not isinstance(table, dict):
        return False
    named = [item for key in ("cmd", "config_files") if isinstance(table.get(key), list) for item in table[key]]
    return PYTEST_INI in named and not (root / PYTEST_INI).is_file()  # a field not a list: SeamSpec says why (PR #52)


def python_at_root(root: Path) -> bool:
    """Whether SeamSpec 0.1's `init` sees a Python project at the root, the one case it sets its pytest runner up for
    (`runners.detect`: a `pyproject.toml`, `setup.py`, `setup.cfg` or `requirements*.txt`)."""
    names = ("pyproject.toml", "setup.py", "setup.cfg")
    return any((root / name).is_file() for name in names) or any(p.is_file() for p in root.glob("requirements*.txt"))


def runner_left_out(root: Path) -> bool:
    """Whether SeamSpec is set up without the pytest runner because `seamspec init` saw no Python project at the
    root (the trial of 2026-12-09): `.seamspec/config.toml` exists, has no `[runners.pytest]`, and the root has no
    Python project. Elsewhere a missing runner is the person's own edit, and SeamSpec's refusal says so."""
    return (root / CONFIG).is_file() and not runner_configured(root) and not python_at_root(root)


def pytest_reachable(root: Path) -> bool:
    """Whether the preset's `pytest` would be found once `[runners.pytest]` is on, as SeamSpec looks for it: the
    project's tool folders (`.venv` and `venv` left out while a virtualenv is activated, as `runner_found` does), then
    PATH (`runner_found` for a runner not configured yet; Copilot on PR #52)."""
    activated = bool(os.environ.get("VIRTUAL_ENV"))
    local = [str(root / rel) for rel in RUNNER_DIRS
             if not (activated and rel.split("/")[0] in (".venv", "venv")) and (root / rel).is_dir()]  # fmt: skip
    return shutil.which("pytest", path=os.pathsep.join([*local, os.environ.get("PATH", "")])) is not None


def refused(stdout: str, stderr: str, root: Path | None = None) -> str:
    """SeamSpec's own reason for refusing a command, in one line of at most 200 characters, with no machine path in
    it: the `message` of its JSON answer, else its last `seamspec: ` line (a config error ends in pydantic's details
    and a link), else the last line it wrote, else empty (review P12-T06)."""
    from swerepo.start import _scrub  # the same scrub as the starters' errors (review P12-F03)

    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("message"), str) and data["message"].strip():
        said = " ".join(data["message"].split())
    else:
        lines = [line.strip() for line in (stderr + "\n" + stdout).splitlines() if line.strip()]
        own = [line for line in lines if line.startswith("seamspec: ")]
        said = (own or lines or [""])[-1].removeprefix("seamspec: ")
    said = _scrub(said, root)
    return said if len(said) <= 200 else said[:199] + "…"


# where SeamSpec 0.1.2 looks for a runner's command before PATH, in its order (`verifier.LOCAL_BIN_DIRS`)
RUNNER_DIRS = (".venv/bin", ".venv/Scripts", "venv/bin", "venv/Scripts", "node_modules/.bin")


def runner_found(root: Path) -> bool:
    """Whether SeamSpec can start the runner SWERepo's hygiene rules use (`pytest`), found as SeamSpec 0.1.2 finds it:
    a command holding a path from the root, else the project's tool folders (`.venv` and `venv` left out while a
    virtualenv is activated) ahead of the runner's own PATH. True when there's no `[runners.pytest]` or it can't be
    read: SeamSpec then says so itself. Only looks; runs nothing (review P8-T, change 1; P8-T01)."""
    try:
        config = tomllib.loads((root / CONFIG).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True
    runners = config.get("runners")
    table = runners.get("pytest") if isinstance(runners, dict) else None
    cmd = table.get("cmd") if isinstance(table, dict) else None
    if not isinstance(cmd, list) or not cmd or not isinstance(cmd[0], str) or not cmd[0]:
        return True
    assert isinstance(table, dict)
    exe = cmd[0]
    env = table.get("env") if isinstance(table.get("env"), dict) else {}
    if "/" in exe or os.sep in exe:
        target = Path(exe) if Path(exe).is_absolute() else root / exe
        return target.is_file() and shutil.which(str(target)) is not None
    # the runner's own env goes over the inherited one, as SeamSpec merges them: an empty VIRTUAL_ENV there turns an
    # activated one off (Copilot on PR #29)
    activated = bool(env["VIRTUAL_ENV"] if "VIRTUAL_ENV" in env else os.environ.get("VIRTUAL_ENV"))
    local = [str(root / rel) for rel in RUNNER_DIRS
             if not (activated and rel.split("/")[0] in (".venv", "venv")) and (root / rel).is_dir()]  # fmt: skip
    path = str(env.get("PATH", os.environ.get("PATH", "")))
    entries = [e if os.path.isabs(e) else str(root / e) for e in path.split(os.pathsep) if e]
    return shutil.which(exe, path=os.pathsep.join([*local, *entries])) is not None


def command() -> str | None:
    """The `seamspec` command on PATH, or None."""
    return shutil.which("seamspec")


def released(version: str | None) -> bool:
    """A version CI can install: plain, not a development or local build."""
    if not version:
        return False
    try:
        parsed = Version(version)
    except InvalidVersion:
        return False
    return not (parsed.is_devrelease or parsed.local)


def newer(installed: str | None, pinned: str | None) -> bool:
    """Whether `installed` is a released version newer than `pinned` (the pin only ever moves forward)."""
    if not released(installed):
        return False
    try:
        return pinned is None or Version(str(installed)) > Version(pinned)
    except InvalidVersion:
        return True


def run_read(args: list[str], root: Path) -> subprocess.CompletedProcess[str] | None:
    """A SeamSpec command that only reads (`--version`, `doctor`, `status`, `spec --check`), or None when it can't
    run. Its output is captured, never shown as is."""
    found = command()
    if found is None:
        return None
    try:
        return subprocess.run([found, *args], cwd=root, capture_output=True, text=True, check=False, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None


def doctor(root: Path) -> tuple[list[str], list[str]] | None:
    """`seamspec doctor --json`: the names of the checks with errors, and of those with warnings, or None when it
    can't run or its output can't be read. Only names: its messages can hold machine paths."""
    done = run_read(["doctor", "--json"], root)
    try:
        data = json.loads(done.stdout) if done is not None else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        return None
    names: dict[str, list[str]] = {"error": [], "warning": []}
    for finding in data["findings"]:
        if isinstance(finding, dict) and finding.get("level") in names:
            name = re.sub(r"[^A-Za-z0-9 _-]", "", str(finding.get("check", "")))[:40] or "unnamed"
            if name not in names[finding["level"]]:
                names[finding["level"]].append(name)
    return names["error"], names["warning"]


def installed_version(root: Path) -> str | None:
    done = run_read(["--version"], root)
    match = _VERSION.search(done.stdout) if done is not None and done.returncode == 0 else None
    return match[1] if match else None


def own_hosts(hosts: list[str]) -> list[str]:
    """The editors `seamspec init` sets up through `--hosts` (Claude Code is its default)."""
    return [host for host in hosts if host in ("cursor", "vscode", "antigravity")]


def init_args(*, first: bool, ci: bool, hosts: list[str]) -> list[str]:
    """`seamspec init`'s arguments (ADR-20261124-cd64 point 1). Never `--accept-auto-run`: the consent is the
    person's, answered in their terminal."""
    args = ["init"]
    if first:
        args += ["--mode", "enforced"]  # an existing mode, strict included, is never lowered
    args.append("--no-ci" if ci else "--ci")
    others = own_hosts(hosts)
    if others:
        args += ["--hosts", ",".join(others)]
    return args


def unpinned(text: str) -> bool:
    """Whether a workflow uses an action by tag or branch rather than by commit (the workflow audit's
    `unpinned-uses`)."""
    return _UNPINNED.search(text) is not None


def codeowners_problems(text: str) -> list[str]:
    """Strict mode's CODEOWNERS block (ADR-20261124-cd64 point 4): after SWERepo's block, the last matching line
    wins, so SeamSpec's would take `/.seamspec/` from the code owner; its placeholder team doesn't exist."""
    lines = text.splitlines()
    theirs = [i for i, line in enumerate(lines) if line.strip().startswith("# seamspec:begin")]
    ours = [i for i, line in enumerate(lines) if line.strip().startswith("# swerepo:begin")]
    problems = []
    if theirs and ours and theirs[0] > ours[0]:
        problems.append("SeamSpec's block comes after SWERepo's: move it above, so the code owner's lines win")
    if theirs and any(PLACEHOLDER_OWNER in line for line in lines[theirs[0] :] if not line.lstrip().startswith("#")):
        problems.append(f"SeamSpec's block still names {PLACEHOLDER_OWNER}: put the code owner there")
    return problems


def proposal(rule: Hygiene, harness: str, *, adr_dir: str = "docs/adr") -> dict[str, object]:
    """What `seamspec propose --json -` reads for a hygiene rule. The ADR index rule's scope is the repository's own
    ADR folder, so SeamSpec's `doctor` finds the files it covers, and every Markdown file: a listed project's ADR
    folder can be anywhere, and a project listed later is covered with no new rule (PR #40 review)."""
    if rule.name == "adr-index":
        scope = [f"{adr_dir.rstrip('/')}/", "**/*.md", ".swerepo.toml"]
    else:
        scope = list(rule.scope_paths)
    return {
        "title": rule.title,
        "assertion": rule.assertion,
        "scope_paths": scope,
        "runner": "pytest",
        "harness_code": harness,
        "origin_type": "manual",
        "origin_text": f"SWERepo's hygiene rule pack (spec §6.8, ADR-20261124-cd64): {rule.template}.",
        "origin_ref": rule.origin_ref,
    }
