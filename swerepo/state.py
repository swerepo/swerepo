"""`.swerepo.toml`: what SWERepo applied to a repository (spec §9, ADR-20261120-ecf7).

Read and written with tomlkit, so comments, key order and keys this version doesn't know survive.
Validated on load; never saved over a file that a newer SWERepo wrote.
"""

from __future__ import annotations

import datetime
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import tomlkit
from packaging.version import InvalidVersion, Version
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import Table
from tomlkit.toml_document import TOMLDocument

from swerepo import __version__
from swerepo.fingerprint import is_fingerprint
from swerepo.render import TEMPLATE_ID

FILE_NAME = ".swerepo.toml"
SUPPORTED_STANDARD = 1
# Standard 1's six components (ADR-20261124-152d): no `openspec`, no `release`; and `deploy`, only when asked for
# (ADR-20261223-8c26, change D).
COMPONENTS = ("docs", "agents", "ci", "security", "github", "seamspec", "deploy")
OPT_IN = ("deploy",)
CHART_KINDS = ("service", "cron")  # `[deploy.charts."<project>"] kind`
TYPECHECK_CHOICES = ("ty", "pyright", "mypy", "none")  # `[ci] typecheck` (ADR-20261207-7a95, change C)
# `[github]`'s true-or-false settings; `copilot_advisory` from Phase 10 (review P10-D01 point 4)
GITHUB_FLAGS = ("applied", "copilot_review", "copilot_review_on_push", "copilot_advisory")
# The hygiene rules SWERepo proposes as SeamSpec rules (spec §6.8, ADR-20261124-cd64).
HYGIENE_RULES = ("privacy", "adr-index", "changelog", "ci-tests", "service-boundaries", "charts")
# `[adopted]` keys that name a repository-relative path: two folders and the spec file (ADR-20261124-4d76).
ADOPTED_PATHS = ("adr_dir", "progress_dir", "spec")
# a listed project's own conventions, relative to the project (`[projects.adopted."<project>"]`, review P10-D03)
PROJECT_ADOPTED_PATHS = ("adr_dir", "spec")
_RULE_ID = re.compile(r"^inv_[0-9a-f]{8}$")
MODES = ("solo", "team")
DEFAULT_EXEMPT_AUTHORS = ("dependabot[bot]",)
HEADER = "# Written by SWERepo (SWEREPO-SPEC §9). Commit this file. Settings may be edited; fingerprints may not."


class StateError(ValueError):
    """`.swerepo.toml` is malformed, or can't be saved."""


@dataclass(frozen=True)
class Record:
    """What SWERepo wrote at a path: the template, the template's own output, and what was written. `inputs`: the
    values that output was rendered from, so `update` can rebuild it even after `[values]` moved on (ADR-20261124-7afa
    point 10); None for records written before it existed."""

    template: str
    rendered: str
    written: str
    inputs: dict[str, str] | None = field(default=None, compare=False, hash=False)


def check_path(path: object, *, key: str) -> str:
    """A repository-relative POSIX path, written one way only: not empty or `.`, not absolute, no `.` or
    `..` parts, no empty parts (`a//b`), no trailing `/`, no backslashes or control characters."""
    # The rejected value is never repeated: it may be an absolute path naming a home folder, and the
    # message reaches `check` output and CI logs (ADR-20261120-fc5a point 7).
    if not isinstance(path, str) or not path or path.strip() != path or any(ord(c) < 32 for c in path):
        raise StateError(f"{key}: a path is not a repository path")
    if "\\" in path or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise StateError(f"{key}: a path must be relative and use '/'")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise StateError(f"{key}: a path must not have empty, '.' or '..' parts, or end with '/'")
    return PurePosixPath(path).as_posix()


def _project(value: object, *, key: str) -> str:
    """A project's folder, or `.` for the root's."""
    return "." if value == "." else check_path(value, key=key)


def _version(value: str, *, key: str) -> Version:
    try:
        return Version(value)
    except InvalidVersion as error:
        raise StateError(f"{key}: {value!r} is not a version") from error


@dataclass(frozen=True)
class Chart:
    """A deployed project's Helm chart (`[deploy.charts."<project>"]`, ADR-20261223-8c26): its folder, `service` or
    `cron`, whether its problems fail CI (`enforce`), and values files kept outside it."""

    path: str
    kind: str = "service"
    enforce: bool = False
    values: tuple[str, ...] = ()


class State:
    def __init__(self, doc: TOMLDocument, *, running: str = __version__) -> None:
        self.doc = doc
        _validate(doc, running)

    # --- creating, reading, writing --------------------------------------------------------------

    @classmethod
    def new(cls, *, standard: int = SUPPORTED_STANDARD, version: str = __version__) -> State:
        doc = tomlkit.document()
        doc.add(tomlkit.comment(HEADER.removeprefix("# ")))
        doc.add("standard", standard)
        doc.add("swerepo", version)
        doc.add("components", tomlkit.array())
        return cls(doc)

    @classmethod
    def parse(cls, text: str, *, source: str = FILE_NAME, running: str = __version__) -> State:
        try:
            doc = tomlkit.parse(text)
        except TOMLKitError as error:
            raise StateError(f"{source}: not valid TOML: {error}") from error
        try:
            return cls(doc, running=running)
        except StateError as error:
            raise StateError(f"{source}: {error}") from error

    @classmethod
    def load(cls, root: Path, *, running: str = __version__) -> State | None:
        """The state of the repository at `root`, or None if it has no `.swerepo.toml`."""
        path = root / FILE_NAME
        if not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise StateError(f"{FILE_NAME}: can't read it: {_reason(error)}") from error
        return cls.parse(text, source=FILE_NAME, running=running)

    def dumps(self) -> str:
        return tomlkit.dumps(self.doc)

    def written_by_newer(self, running: str = __version__) -> str | None:
        """Why this file must not be saved by the running SWERepo, or None if it may be."""
        return _newer_reason(self.standard, self.swerepo_version, running)

    def save(self, root: Path, *, running: str = __version__) -> Path:
        """Write atomically, recording the running version. Refuses when this state, or the file it would
        replace on disk, was written by a newer SWERepo or in a newer standard (review: Copilot on PR #2)."""
        reason = self.written_by_newer(running)
        if reason:
            raise StateError(f"{FILE_NAME} not saved: {reason}. Upgrade SWERepo.")
        target = root / FILE_NAME
        on_disk = _on_disk_reason(target, running)
        if on_disk:
            raise StateError(f"{FILE_NAME} not saved: {on_disk}")
        self.doc["swerepo"] = running
        mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
        fd, temp_name = tempfile.mkstemp(dir=root, prefix=f"{FILE_NAME}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(self.dumps())
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, mode)
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
        return target

    # --- reading values --------------------------------------------------------------------------

    @property
    def standard(self) -> int:
        return int(self.doc["standard"])

    @property
    def swerepo_version(self) -> str:
        return str(self.doc["swerepo"])

    @property
    def components(self) -> list[str]:
        return [str(c) for c in self.doc.get("components", [])]

    @property
    def mode(self) -> str | None:
        mode = self.doc.get("mode")
        return None if mode is None else str(mode)

    @property
    def values(self) -> dict[str, Any]:
        table = self.doc.get("values")
        return {} if table is None else table.unwrap()

    @property
    def project_ignore(self) -> list[str]:
        projects = self.doc.get("projects")
        return [] if projects is None else [str(p) for p in projects.get("ignore", [])]

    @property
    def projects_listed(self) -> list[str]:
        """Python projects with their own CI jobs (`[projects] listed`, spec §11)."""
        projects = self.doc.get("projects")
        return [] if projects is None else [str(p) for p in projects.get("listed", [])]

    @property
    def projects_shared(self) -> list[str]:
        """The listed projects any other may use (`[projects] shared`, `--shared`): packages, with CI jobs but no
        ADRs, spec or progress of their own (ADR-20261223-8c26). One no longer listed doesn't count."""
        projects = self.doc.get("projects")
        shared = [] if projects is None else [str(p) for p in projects.get("shared", [])]
        return [p for p in self.projects_listed if p in shared]

    @property
    def services_listed(self) -> list[str]:
        """The listed projects that aren't shared packages."""
        shared = self.projects_shared
        return [p for p in self.projects_listed if p not in shared]

    @property
    def project_inputs(self) -> dict[str, dict[str, Any]]:
        """What each listed project's CI jobs were rendered from (`[projects.inputs."<folder>"]`: python, install,
        lint, linters), so `update` can rebuild them (review: Copilot on PR #8)."""
        projects = self.doc.get("projects")
        inputs = projects.get("inputs") if projects is not None else None
        return {} if inputs is None else {str(k): dict(v) for k, v in inputs.unwrap().items()}

    @property
    def service_docs(self) -> bool:
        """Each listed project keeps its own ADRs and spec (`[projects] service_docs`, review P10-D, change A)."""
        projects = self.doc.get("projects")
        return projects is not None and projects.get("service_docs") is True

    @property
    def services_folder(self) -> str | None:
        """`[projects] services_folder`: where `swerepo add service` puts one, `.` for the top level (change I)."""
        projects = self.doc.get("projects")
        value = projects.get("services_folder") if projects is not None else None
        return str(value) if isinstance(value, str) else None

    @property
    def service_docs_recorded(self) -> bool | None:
        """`[projects] service_docs` as recorded, or None when it never was (the terminal asks once)."""
        projects = self.doc.get("projects")
        value = projects.get("service_docs") if projects is not None else None
        return value if isinstance(value, bool) else None

    @property
    def project_adopted(self) -> dict[str, dict[str, str]]:
        """A listed project's own ADR folder or spec, relative to the project (`[projects.adopted."<project>"]`)."""
        projects = self.doc.get("projects")
        adopted = projects.get("adopted") if projects is not None else None
        return {} if adopted is None else {str(k): {str(n): str(v) for n, v in dict(t).items()}
                                           for k, t in adopted.unwrap().items()}  # fmt: skip

    def service_adr_dirs(self) -> dict[str, str]:
        """With service docs on, each listed project's ADR folder, repository-relative: its own when recorded under
        `[projects.adopted."<project>"]`, else `<project>/docs/adr` (review P10-D, change A)."""
        if not self.service_docs:
            return {}
        adopted = self.project_adopted
        return {p: f"{p}/{adopted.get(p, {}).get('adr_dir') or 'docs/adr'}" for p in self.services_listed}

    def own_service_adr_dirs(self) -> set[str]:
        """The listed projects' ADR folders that are their own (`[projects.adopted."<project>"] adr_dir`),
        repository-relative: followed as they are, with no index of SWERepo's unless they have one (review P10-F02)."""
        adopted = self.project_adopted
        return {f"{p}/{adopted[p]['adr_dir']}" for p in self.service_adr_dirs() if adopted.get(p, {}).get("adr_dir")}

    @property
    def projects_not_covered(self) -> list[str]:
        """Project roots knowingly outside every required check (`[projects] not_covered`, spec §11)."""
        projects = self.doc.get("projects")
        return [] if projects is None else [str(p) for p in projects.get("not_covered", [])]

    @property
    def privacy_allow_paths(self) -> list[str]:
        """Files or globs the privacy scan skips (`[privacy] allow_paths`, spec §6.4)."""
        privacy = self.doc.get("privacy")
        return [] if privacy is None else [str(p) for p in privacy.get("allow_paths", [])]

    @property
    def github(self) -> dict[str, Any]:
        """`[github]`: applied, copilot_review, copilot_review_on_push, copilot_advisory, extra_required_checks,
        protected_branches (spec §9, §12)."""
        table = self.doc.get("github")
        return {} if table is None else table.unwrap()

    @property
    def seamspec_adopted(self) -> dict[str, str]:
        """`[seamspec.adopted]`: hygiene rules a locked rule of the repository's own covers, by name (spec §9)."""
        seamspec = self.doc.get("seamspec")
        adopted = seamspec.get("adopted") if seamspec is not None else None
        return {} if adopted is None else {str(k): str(v) for k, v in adopted.unwrap().items()}

    @property
    def seamspec_initialised(self) -> str | None:
        """`[seamspec] initialised`: the SeamSpec version `seamspec init` last ran with here, apart from the CI pin, so
        an upgrade that `update --yes` pinned still reruns `seamspec init` in a terminal (review P7-F07)."""
        seamspec = self.doc.get("seamspec")
        value = seamspec.get("initialised") if seamspec is not None else None
        return None if value is None else str(value)

    def set_seamspec_initialised(self, version: str) -> None:
        _check_tool("seamspec.initialised", version)
        self._table("seamspec")["initialised"] = version

    @property
    def seamspec_hosts(self) -> list[str] | None:
        """`[seamspec] hosts`: the editors `seamspec init` last set up here (its `--hosts`), recorded only once it
        succeeds, so an editor added while it waits is still set up later; None when not recorded (PR #23 review)."""
        seamspec = self.doc.get("seamspec")
        value = seamspec.get("hosts") if seamspec is not None else None
        return None if value is None else [str(h) for h in value]

    @property
    def seamspec_declined(self) -> bool:
        """`[seamspec] declined`: the person said no to SeamSpec in a terminal, so `init` leaves it out until
        `--only seamspec` (review P8-S02)."""
        seamspec = self.doc.get("seamspec")
        return seamspec is not None and seamspec.get("declined") is True

    def set_seamspec_declined(self, declined: bool) -> None:
        if declined:
            self._table("seamspec")["declined"] = True
        elif "seamspec" in self.doc and "declined" in self.doc["seamspec"]:
            del self.doc["seamspec"]["declined"]

    def set_privacy_allow_paths(self, paths: list[str]) -> None:
        """`[privacy] allow_paths`, as a person would write them (review P8-S, change 2)."""
        _text_list(paths, key="privacy.allow_paths")
        array = tomlkit.array()
        array.extend(paths)
        self._table("privacy")["allow_paths"] = array

    def set_seamspec_hosts(self, hosts: list[str]) -> None:
        _text_list(hosts, key="seamspec.hosts")
        array = tomlkit.array()
        array.extend(hosts)
        self._table("seamspec")["hosts"] = array

    @property
    def seamspec_project(self) -> str | None:
        """`[seamspec] project`: the listed project the seamspec job installs when the root has no project, so locked
        rules can import its code (ADR-20261207-7a95, review P11-D13); None when not set."""
        seamspec = self.doc.get("seamspec")
        value = seamspec.get("project") if seamspec is not None else None
        return None if value is None else str(value)

    @property
    def typecheck(self) -> str | None:
        """`[ci] typecheck`: the type checker CI runs (ty, pyright or mypy), "none" when declined, or None when never
        chosen (ADR-20261207-7a95, change C)."""
        table = self.doc.get("ci")
        value = table.get("typecheck") if table is not None else None
        return None if value is None else str(value)

    @property
    def typecheck_advisory(self) -> bool:
        """`[ci] typecheck_advisory`: the type check warns but doesn't fail yet (review P11-D01)."""
        table = self.doc.get("ci")
        return table is not None and table.get("typecheck_advisory") is True

    def set_typecheck(self, checker: str, advisory: bool) -> None:
        if checker not in TYPECHECK_CHOICES:
            raise StateError(f"ci.typecheck: one of {', '.join(TYPECHECK_CHOICES)}")
        table = self._table("ci")
        table["typecheck"] = checker
        if advisory:
            table["typecheck_advisory"] = True
        elif "typecheck_advisory" in table:
            del table["typecheck_advisory"]

    @property
    def changelog_fragments(self) -> bool:
        """`[docs] changelog = "fragments"`: entries go in `changelog.d/` and are compiled at release (change E)."""
        table = self.doc.get("docs")
        return table is not None and table.get("changelog") == "fragments"

    def set_changelog_fragments(self, on: bool) -> None:
        table = self._table("docs")
        table["changelog"] = "fragments" if on else "file"

    @property
    def observability(self) -> bool | None:
        """`[docs] observability`: the telemetry contract and the debugging runbook (ADR-20261223-8c26, change C);
        None until someone says."""
        table = self.doc.get("docs")
        value = table.get("observability") if table is not None else None
        return value if isinstance(value, bool) else None

    def set_observability(self, on: bool) -> None:
        self._table("docs")["observability"] = bool(on)

    @property
    def charts(self) -> dict[str, Chart]:
        """The deployed projects' charts, by project (`.` for the root's). One recorded by hand without `enforce`
        warns first, as an adopted one does."""
        deploy = self.doc.get("deploy")
        charts = deploy.get("charts") if deploy is not None else None
        return {} if charts is None else {
            str(project): Chart(str(entry["path"]), str(entry.get("kind", CHART_KINDS[0])),
                                bool(entry.get("enforce", False)), tuple(str(v) for v in entry.get("values", [])))
            for project, entry in charts.unwrap().items()
        }  # fmt: skip

    @property
    def not_deployed(self) -> list[str]:
        """The projects recorded as not deployed with Helm (`[deploy] not_deployed`)."""
        deploy = self.doc.get("deploy")
        return [] if deploy is None else [str(p) for p in deploy.get("not_deployed", [])]

    def set_deploy(self, charts: dict[str, Chart], not_deployed: list[str]) -> None:
        """Record the deployed projects' charts and those not deployed. An entry that doesn't change stays as it is
        written, a person's comments included."""
        deploy = self._table("deploy")
        if self.not_deployed != not_deployed or "not_deployed" not in deploy:
            array = tomlkit.array()
            array.extend(_project(p, key="deploy.not_deployed") for p in not_deployed)
            deploy["not_deployed"] = array
        before = self.charts
        if not charts and not before:
            return
        if "charts" not in deploy:
            deploy["charts"] = tomlkit.table(is_super_table=True)
        table = deploy["charts"]
        for project in [p for p in before if p not in charts]:
            table.remove(project)
        for project, chart in charts.items():
            if before.get(project) == chart:
                continue
            if project not in table:
                table[_project(project, key="deploy.charts")] = tomlkit.table()
            entry = table[project]
            entry["path"], entry["kind"] = check_path(chart.path, key="deploy.charts.path"), chart.kind
            entry["enforce"] = chart.enforce
            if chart.values:
                array = tomlkit.array()
                array.extend(check_path(v, key="deploy.charts.values") for v in chart.values)
                entry["values"] = array
            else:  # none any more: a list left there would still be asked for (Copilot on PR #64)
                entry.pop("values", None)

    @property
    def skip_progress_label(self) -> str | None:
        """`[pr] skip_progress_label`: a pull request with this label needs no progress entry; blank means unset
        (review P11-D04)."""
        pr = self.doc.get("pr")
        value = pr.get("skip_progress_label") if pr is not None else None
        return str(value).strip() or None if isinstance(value, str) else None

    @property
    def tools(self) -> dict[str, str]:
        """Versions of other tools the workflows pin (`[tools]`), e.g. `seamspec`."""
        table = self.doc.get("tools")
        return {} if table is None else {str(k): str(v) for k, v in table.unwrap().items()}

    @property
    def components_chosen(self) -> bool:
        """Whether the file records `components`, even as an empty list (then nothing is chosen)."""
        return "components" in self.doc

    @property
    def hosts_chosen(self) -> bool:
        """Whether the file records `[agents] hosts`, even as an empty list (then no editor is chosen)."""
        agents = self.doc.get("agents")
        return agents is not None and "hosts" in agents

    @property
    def hosts(self) -> list[str]:
        """Editors chosen for the `agents` component (`[agents] hosts`), or [] if not recorded."""
        agents = self.doc.get("agents")
        return [] if agents is None else [str(h) for h in agents.get("hosts", [])]

    @property
    def adopted(self) -> dict[str, Any]:
        """Existing conventions SWERepo follows (`[adopted]`): adr_dir, progress_dir, spec, linters."""
        table = self.doc.get("adopted")
        return {} if table is None else table.unwrap()

    @property
    def pr_enforce(self) -> bool:
        """Whether pull-request rules fail `check --ci` (`[pr] enforce`; enforced when absent)."""
        pr = self.doc.get("pr")
        return True if pr is None else bool(pr.get("enforce", True))

    @property
    def started_new(self) -> bool:
        """Whether SWERepo's first run here found no commits: pull-request rules recorded as enforced from the start,
        with no warn-only date (`[pr] warn_since` is set only for a repository that already had history, spec §10)."""
        pr = self.doc.get("pr")
        return pr is not None and bool(pr.get("enforce", True)) and "warn_since" not in pr

    @property
    def exempt_authors(self) -> list[str]:
        pr = self.doc.get("pr")
        if pr is None or "exempt_authors" not in pr:
            return list(DEFAULT_EXEMPT_AUTHORS)
        return [str(a) for a in pr["exempt_authors"]]

    def files(self) -> dict[str, Record]:
        return _records(self.doc.get("files"))

    def blocks(self) -> dict[str, Record]:
        return _records(self.doc.get("blocks"))

    # --- changing values -------------------------------------------------------------------------

    def set_components(self, components: list[str]) -> None:
        _check_components(components, key="components")
        array = tomlkit.array()  # tomlkit.array(x) would parse x as TOML text, not take a list
        array.extend(components)
        self.doc["components"] = array

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise StateError(f"mode: {mode!r} is not one of {', '.join(MODES)}")
        self.doc["mode"] = mode

    def set_value(self, name: str, value: str | list[str]) -> None:
        _check_value(name, value)
        self._table("values")[name] = value

    def set_hosts(self, hosts: list[str]) -> None:
        """Record the editors chosen for the `agents` component (`[agents] hosts`)."""
        _text_list(hosts, key="agents.hosts")
        array = tomlkit.array()
        array.extend(hosts)
        self._table("agents")["hosts"] = array

    def set_adopted(self, name: str, value: str) -> None:
        """Record an existing convention SWERepo follows (`[adopted] adr_dir`, `progress_dir` or `spec`)."""
        if name not in ADOPTED_PATHS:
            raise StateError(f"adopted.{name}: not a path setting")
        self._table("adopted")[name] = check_path(value, key=f"adopted.{name}")

    def set_adopted_linters(self, linters: list[str]) -> None:
        """Record the linters kept instead of ruff (`[adopted] linters`, spec §6.3)."""
        _text_list(linters, key="adopted.linters")
        array = tomlkit.array()
        array.extend(linters)
        self._table("adopted")["linters"] = array

    def set_projects_listed(self, folders: list[str]) -> None:
        """Record the Python projects that have their own CI jobs (`[projects] listed`, spec §11)."""
        _text_list(folders, key="projects.listed")
        array = tomlkit.array()
        array.extend(check_path(folder, key="projects.listed") for folder in folders)
        self._table("projects")["listed"] = array

    def set_projects_shared(self, folders: list[str]) -> None:
        """Record the listed projects any other may use (`[projects] shared`); none removes the key."""
        _text_list(folders, key="projects.shared")
        table = self._table("projects")
        if not folders:
            table.pop("shared", None)
            return
        array = tomlkit.array()
        array.extend(check_path(folder, key="projects.shared") for folder in folders)
        table["shared"] = array

    def set_services_folder(self, folder: str) -> None:
        """Record where services go (`[projects] services_folder`): `.`, or a folder inside the repository."""
        kept = folder if folder == "." else check_path(folder, key="projects.services_folder")
        self._table("projects")["services_folder"] = kept

    def set_service_docs(self, on: bool) -> None:
        """Record whether each listed project keeps its own ADRs and spec (`[projects] service_docs`)."""
        self._table("projects")["service_docs"] = bool(on)

    def set_project_adopted(self, project: str, name: str, value: str) -> None:
        """Record a listed project's own ADR folder or spec, relative to it (`[projects.adopted."<project>"]`)."""
        if name not in PROJECT_ADOPTED_PATHS:
            raise StateError(f"projects.adopted.{name}: not a path setting")
        check_path(project, key="projects.adopted")
        projects = self._table("projects")
        if "adopted" not in projects:
            projects["adopted"] = tomlkit.table(is_super_table=True)
        adopted = projects["adopted"]
        if project not in adopted:
            adopted[project] = tomlkit.table()
        adopted[project][name] = check_path(value, key=f"projects.adopted.{name}")

    def set_project_inputs(self, inputs: dict[str, dict[str, Any]]) -> None:
        """Record each listed project's rendering inputs, replacing those of projects no longer listed."""
        table = tomlkit.table(is_super_table=True)
        for folder, values in inputs.items():
            check_path(folder, key="projects.inputs")
            _check_project_inputs(folder, values)
            entry = tomlkit.table()
            for name, value in values.items():
                if isinstance(value, list):
                    array = tomlkit.array()
                    array.extend(value)
                    entry.add(name, array)
                else:
                    entry.add(name, value)
            table.add(folder, entry)
        self._table("projects")["inputs"] = table

    def set_github(self, name: str, value: bool | list[str]) -> None:
        """Set one `[github]` setting: `applied`, `copilot_review`, `copilot_review_on_push` or `copilot_advisory`
        (true or false),
        `extra_required_checks` or `protected_branches` (lists of names; Phase 9)."""
        if name in GITHUB_FLAGS and isinstance(value, bool):
            self._table("github")[name] = value
        elif name in ("extra_required_checks", "protected_branches"):
            _text_list(value, key=f"github.{name}")
            array = tomlkit.array()
            array.extend(value)  # type: ignore[arg-type]
            self._table("github")[name] = array
        else:
            raise StateError(f"github.{name}: not a setting SWERepo writes")

    def set_seamspec_adopted(self, name: str, rule_id: str) -> None:
        """Record that the locked rule `rule_id` covers the hygiene rule `name` (`[seamspec.adopted]`)."""
        _check_adopted(name, rule_id)
        seamspec = self._table("seamspec")
        if "adopted" not in seamspec:
            seamspec.add("adopted", tomlkit.table())
        seamspec["adopted"][name] = rule_id

    def set_tool(self, name: str, version: str) -> None:
        """Record the version of another tool a workflow pins (`[tools] seamspec`)."""
        _check_tool(name, version)
        self._table("tools")[name] = version

    def set_pr_rules(self, *, enforce: bool, warn_since: datetime.date | None = None) -> None:
        """`[pr] enforce` (and, when warn-only, `warn_since`), spec §10. Other `[pr]` keys stay."""
        table = self._table("pr")
        table["enforce"] = enforce
        if warn_since is not None:
            table["warn_since"] = warn_since

    def set_file(self, path: str, record: Record) -> None:
        self._set_record("files", path, record)

    def set_block(self, path: str, record: Record) -> None:
        self._set_record("blocks", path, record)

    def remove_file(self, path: str) -> None:
        files = self.doc.get("files")
        if files is not None and path in files:
            del files[path]

    def remove_block(self, path: str) -> None:
        blocks = self.doc.get("blocks")
        if blocks is not None and path in blocks:
            del blocks[path]

    def _table(self, name: str) -> Table:
        if name not in self.doc:
            self.doc.add(name, tomlkit.table())
        return self.doc[name]

    def _set_record(self, kind: str, path: str, record: Record) -> None:
        key = f"{kind}.{path}"
        check_path(path, key=key)
        _check_record(record.template, record.rendered, record.written, key=key)
        if kind not in self.doc:
            self.doc.add(kind, tomlkit.table(is_super_table=True))
        if record.inputs is not None:
            _check_inputs(record.inputs, key=f"{key}.inputs")
        values: dict[str, Any] = {"template": record.template, "rendered": record.rendered, "written": record.written}
        if record.inputs is not None:
            values["inputs"] = _inline(record.inputs)
        existing = self.doc[kind].get(path)
        if existing is not None:
            # Update the known keys in place: a person's comments and extra keys in the record stay
            # (review: Copilot on PR #2). Inputs that no longer apply go: they describe this record's render.
            for name, value in values.items():
                existing[name] = value
            if record.inputs is None and "inputs" in existing:
                del existing["inputs"]
            return
        entry = tomlkit.table()
        for name, value in values.items():
            entry.add(name, value)
        self.doc[kind][path] = entry


# --- validation ----------------------------------------------------------------------------------


def _newer_reason(standard: int, version: str, running: str) -> str | None:
    if standard > SUPPORTED_STANDARD:
        return f"it uses standard {standard}; this SWERepo supports up to {SUPPORTED_STANDARD}"
    if Version(version) > Version(running):
        return f"SWERepo {version} wrote it; this is {running}"
    return None


def _on_disk_reason(target: Path, running: str) -> str | None:
    """Why the file already at `target` must not be replaced, or None. It may have been written by a
    newer SWERepo since this state was loaded, or this state may be new (State.new) and never have
    seen it. A file that can't be read is not replaced either."""
    if not target.exists():
        return None
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
        standard, version = data.get("standard"), data.get("swerepo")
        if not isinstance(standard, int) or isinstance(standard, bool) or not isinstance(version, str):
            raise ValueError("no standard or swerepo version")
        reason = _newer_reason(standard, version, running)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, ValueError, InvalidVersion) as error:
        return f"the existing file can't be read ({_reason(error)}), so it isn't replaced. Fix or remove it first."
    return None if reason is None else f"the file on disk: {reason}. Upgrade SWERepo."


def _reason(error: Exception) -> str:
    """An error's text without the file's path: an OSError's message names the absolute path, which
    would put a home folder into `check` output and CI logs (ADR-20261120-fc5a point 7)."""
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    return str(error)


def _records(table: Any) -> dict[str, Record]:
    if table is None:
        return {}
    found = {}
    for path, entry in table.items():
        inputs = entry.get("inputs")
        recorded = {str(k): str(v) for k, v in inputs.items()} if isinstance(inputs, dict) else None
        found[str(path)] = Record(str(entry["template"]), str(entry["rendered"]), str(entry["written"]), recorded)
    return found


def _inline(inputs: dict[str, str]) -> Any:
    """The inputs as one inline table, keys sorted, so a record stays a few lines."""
    table = tomlkit.inline_table()
    for name in sorted(inputs):
        table.append(name, inputs[name])
    return table


def _check_inputs(inputs: Any, *, key: str) -> None:
    if not isinstance(inputs, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in inputs.items()):
        raise StateError(f"{key}: must be a table of text values")


def _check_components(components: Any, *, key: str) -> None:
    if not isinstance(components, list) or not all(isinstance(c, str) for c in components):
        raise StateError(f"{key}: must be a list of component names")
    unknown = [c for c in components if c not in COMPONENTS]
    if unknown:
        raise StateError(f"{key}: unknown component {', '.join(map(repr, unknown))} (known: {', '.join(COMPONENTS)})")


def _check_record(template: Any, rendered: Any, written: Any, *, key: str) -> None:
    if not isinstance(template, str) or not TEMPLATE_ID.fullmatch(template):
        raise StateError(f"{key}.template: {template!r} is not a template id")
    for name, value in (("rendered", rendered), ("written", written)):
        if not is_fingerprint(value):
            raise StateError(f"{key}.{name}: not a fingerprint (64 lower-case hex characters)")


def _check_value(name: str, value: Any) -> None:
    text_list = isinstance(value, list) and all(isinstance(v, str) for v in value)
    if not (isinstance(value, str) or text_list):
        raise StateError(f"values.{name}: must be text or a list of text")


def _validate(doc: TOMLDocument, running: str = __version__) -> None:
    data = doc.unwrap()
    standard = data.get("standard")
    if not isinstance(standard, int) or isinstance(standard, bool) or standard < 1:
        raise StateError("standard: must be a positive whole number")
    version = data.get("swerepo")
    if not isinstance(version, str):
        raise StateError("swerepo: must be the version that last wrote this file")
    # A file from a newer SWERepo or standard may name components and modes this version doesn't know.
    # It must still load, so `check` can say "upgrade SWERepo"; `save` refuses it (written_by_newer).
    written_by = _version(version, key="swerepo")  # always validated, whatever the standard (P1-F10)
    newer = standard > SUPPORTED_STANDARD or written_by > Version(running)
    components = data.get("components", [])
    if newer:
        if not isinstance(components, list) or not all(isinstance(c, str) for c in components):
            raise StateError("components: must be a list of component names")
        if "mode" in data and not isinstance(data["mode"], str):
            raise StateError("mode: must be text")
    else:
        _check_components(components, key="components")
        if "mode" in data and data["mode"] not in MODES:
            raise StateError(f"mode: {data['mode']!r} is not one of {', '.join(MODES)}")
    values = data.get("values", {})
    if not isinstance(values, dict):
        raise StateError("values: must be a table")
    for name, value in values.items():
        _check_value(name, value)
    for kind in ("files", "blocks"):
        table = data.get(kind, {})
        if not isinstance(table, dict):
            raise StateError(f"{kind}: must be a table of paths")
        for path, entry in table.items():
            check_path(path, key=kind)  # the key names the table, not the path it rejects
            key = f"{kind}.{path}"
            if not isinstance(entry, dict):
                raise StateError(f"{key}: must be a table with template, rendered and written")
            _check_record(entry.get("template"), entry.get("rendered"), entry.get("written"), key=key)
            if "inputs" in entry:
                _check_inputs(entry["inputs"], key=f"{key}.inputs")
    _validate_settings(data)
    projects = data.get("projects", {})
    if not isinstance(projects, dict):
        raise StateError("projects: must be a table")
    inputs = projects.get("inputs", {})
    if not isinstance(inputs, dict):
        raise StateError("projects.inputs: must be a table of folders")
    for folder, values in inputs.items():
        check_path(folder, key="projects.inputs")
        _check_project_inputs(folder, values)
    for key in ("ignore", "listed", "shared", "not_covered"):
        folders = projects.get(key, [])
        if not isinstance(folders, list):
            raise StateError(f"projects.{key}: must be a list of folders")
        for folder in folders:
            check_path(folder, key=f"projects.{key}")
    if "service_docs" in projects and not isinstance(projects["service_docs"], bool):
        raise StateError("projects.service_docs: must be true or false")
    if "services_folder" in projects:  # `.` too: services at the top level (review P12-D18.1)
        folder = projects["services_folder"]
        if not isinstance(folder, str):
            raise StateError("projects.services_folder: must be a folder")
        if folder != ".":
            check_path(folder, key="projects.services_folder")
    adopted = projects.get("adopted", {})
    if not isinstance(adopted, dict):
        raise StateError("projects.adopted: must be a table of projects")
    for folder, paths in adopted.items():
        check_path(folder, key="projects.adopted")
        if not isinstance(paths, dict):
            raise StateError("projects.adopted: each project's entry must be a table")
        for name, value in paths.items():
            if name not in PROJECT_ADOPTED_PATHS:
                raise StateError(f"projects.adopted.{name}: not a path setting ({', '.join(PROJECT_ADOPTED_PATHS)})")
            check_path(value, key=f"projects.adopted.{name}")  # relative to the project: never out of it
    github = data.get("github", {})
    if not isinstance(github, dict):
        raise StateError("github: must be a table")
    for key in GITHUB_FLAGS:
        if key in github and not isinstance(github[key], bool):
            raise StateError(f"github.{key}: must be true or false")
    for key in ("extra_required_checks", "protected_branches"):
        if key in github:
            _text_list(github[key], key=f"github.{key}")
    privacy = data.get("privacy", {})
    if not isinstance(privacy, dict):
        raise StateError("privacy: must be a table")
    if "allow_paths" in privacy:
        _text_list(privacy["allow_paths"], key="privacy.allow_paths")
    seamspec = data.get("seamspec", {})
    if not isinstance(seamspec, dict) or not isinstance(seamspec.get("adopted", {}), dict):
        raise StateError("seamspec.adopted: must be a table of rule ids")
    for name, rule_id in seamspec.get("adopted", {}).items():
        _check_adopted(name, rule_id)
    if "initialised" in seamspec:
        _check_tool("seamspec.initialised", seamspec["initialised"])
    if "hosts" in seamspec:
        _text_list(seamspec["hosts"], key="seamspec.hosts")
    if "declined" in seamspec and not isinstance(seamspec["declined"], bool):
        raise StateError("seamspec.declined: must be true or false")
    if "project" in seamspec:
        check_path(seamspec["project"], key="seamspec.project")
    ci_table = data.get("ci", {})
    if not isinstance(ci_table, dict):
        raise StateError("ci: must be a table")
    # a newer SWERepo may know more checkers and changelog modes: still loads, so `check` says to upgrade (P11-F08)
    if "typecheck" in ci_table and not (isinstance(ci_table["typecheck"], str) if newer
                                        else ci_table["typecheck"] in TYPECHECK_CHOICES):  # fmt: skip
        raise StateError(f"ci.typecheck: one of {', '.join(TYPECHECK_CHOICES)}")
    if "typecheck_advisory" in ci_table and not isinstance(ci_table["typecheck_advisory"], bool):
        raise StateError("ci.typecheck_advisory: must be true or false")
    docs_table = data.get("docs", {})
    if not isinstance(docs_table, dict):
        raise StateError("docs: must be a table")
    if "changelog" in docs_table and not (isinstance(docs_table["changelog"], str) if newer
                                          else docs_table["changelog"] in ("file", "fragments")):  # fmt: skip
        raise StateError('docs.changelog: "file" or "fragments"')
    if "observability" in docs_table and not isinstance(docs_table["observability"], bool):
        raise StateError("docs.observability: must be true or false")
    _check_deploy(data.get("deploy", {}), newer=newer)
    tools = data.get("tools", {})
    if not isinstance(tools, dict):
        raise StateError("tools: must be a table of versions")
    for name, version in tools.items():
        _check_tool(name, version)


def _check_deploy(deploy: Any, *, newer: bool) -> None:
    """`[deploy]` (ADR-20261223-8c26, change D). A newer SWERepo may know more kinds: still loads."""
    if not isinstance(deploy, dict):
        raise StateError("deploy: must be a table")
    _text_list(deploy.get("not_deployed", []), key="deploy.not_deployed")
    for project in deploy.get("not_deployed", []):
        _project(project, key="deploy.not_deployed")
    charts = deploy.get("charts", {})
    if not isinstance(charts, dict):
        raise StateError("deploy.charts: must be a table of projects")
    for project, entry in charts.items():
        key = f"deploy.charts.{_project(project, key='deploy.charts')}"
        if not isinstance(entry, dict):
            raise StateError(f"{key}: must be a table with path, kind and enforce")
        if "path" not in entry:
            raise StateError(f"{key}.path: the chart's folder is missing")
        check_path(entry["path"], key=f"{key}.path")
        kind = entry.get("kind", CHART_KINDS[0])
        if not isinstance(kind, str) or (kind not in CHART_KINDS and not newer):
            raise StateError(f"{key}.kind: one of {', '.join(CHART_KINDS)}")
        if not isinstance(entry.get("enforce", False), bool):
            raise StateError(f"{key}.enforce: must be true or false")
        _text_list(entry.get("values", []), key=f"{key}.values")
        for path in entry.get("values", []):
            check_path(path, key=f"{key}.values")
    both = sorted(set(charts) & set(deploy.get("not_deployed", [])))
    if both:
        raise StateError(f"deploy: {', '.join(both)} has a chart and is recorded as not deployed")


# A tool's version (or a word such as "absent"): written into workflow commands, so one plain word only (P4-F03).
_TOOL_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+!_-]*$")


def _check_adopted(name: str, rule_id: Any) -> None:
    if name not in HYGIENE_RULES:
        raise StateError(f"seamspec.adopted.{name}: not a hygiene rule ({', '.join(HYGIENE_RULES)})")
    if not isinstance(rule_id, str) or not _RULE_ID.fullmatch(rule_id):
        raise StateError(f"seamspec.adopted.{name}: must be a SeamSpec rule id (inv_ and 8 hex characters)")


def _check_tool(name: str, version: Any) -> None:
    if not isinstance(version, str) or not _TOOL_VERSION.fullmatch(version):
        raise StateError(f"tools.{name}: must be a version")


def _check_project_inputs(folder: str, values: Any) -> None:
    """A listed project's recorded inputs: text and lists of text only (their meaning is checked where used)."""
    if not isinstance(values, dict):
        raise StateError(f"projects.inputs.{folder}: must be a table")
    for name, value in values.items():
        if not (isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))):
            raise StateError(f"projects.inputs.{folder}.{name}: must be text or a list of text")


def _text_list(value: Any, *, key: str) -> None:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise StateError(f"{key}: must be a list of text")


def _validate_settings(data: dict[str, Any]) -> None:
    """`[agents]`, `[adopted]` and `[pr]` (ADR-20261120-5e21)."""
    for name in ("agents", "adopted", "pr"):
        if name in data and not isinstance(data[name], dict):
            raise StateError(f"{name}: must be a table")
    agents, adopted, pr = data.get("agents", {}), data.get("adopted", {}), data.get("pr", {})
    if "hosts" in agents:
        _text_list(agents["hosts"], key="agents.hosts")
    for key in ADOPTED_PATHS:
        if key in adopted:
            check_path(adopted[key], key=f"adopted.{key}")
    if "linters" in adopted:
        _text_list(adopted["linters"], key="adopted.linters")
    if "enforce" in pr and not isinstance(pr["enforce"], bool):
        raise StateError("pr.enforce: must be true or false")
    if "exempt_authors" in pr:
        _text_list(pr["exempt_authors"], key="pr.exempt_authors")
    if "skip_progress_label" in pr and not isinstance(pr["skip_progress_label"], str):
        raise StateError("pr.skip_progress_label: must be text")
