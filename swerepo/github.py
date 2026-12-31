"""The `github` component (spec §6.1, §12; ADR-20261123-4e40): the ruleset and merge settings as code, and GitHub
reached through `gh` with the person's own login.

The ruleset and merge settings are JSON, built here rather than from text templates (the templates README allows
it for structured files). Each builder is named like a template, `github/ruleset@1`, and never changes once
released, so `update` can rebuild an earlier render. Reading GitHub only ever sends GET requests; changing it is
`apply_ruleset` and `apply_settings`, which `init` calls after the person said yes.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

RULESET_NAME = "swerepo"
RULESET_FILE = ".github/swerepo/ruleset.json"
# Phase 9 (review P9-D, change 1 option B): the release branches' own ruleset, merge commits only
RELEASE_RULESET_NAME = "swerepo-release"
RELEASE_RULESET_FILE = ".github/swerepo/ruleset-release.json"
RULESETS = {"ruleset": (RULESET_NAME, RULESET_FILE), "ruleset-release": (RELEASE_RULESET_NAME, RELEASE_RULESET_FILE)}
DEFAULT_REF = "~DEFAULT_BRANCH"
SETTINGS_FILE = ".github/swerepo/repo-settings.json"
CODEOWNERS = ".github/CODEOWNERS"
ACCEPT = "application/vnd.github+json"
COPILOT_REVIEWER = "copilot-pull-request-reviewer[bot]"
COPILOT_BOT = "copilot-pull-request-reviewer"  # the same reviewer in GraphQL, where a bot's login has no `[bot]`
# Governance paths a code owner reviews in team mode (spec §6.1).
GOVERNANCE_PATHS = (
    "/.github/", "/.swerepo.toml", "/AGENTS.md", "/CLAUDE.md", "/docs/adr/", "/docs/agents/", "/.seamspec/",
    "/docs/EARNED_SPEC.md",
)  # fmt: skip
OWNER = re.compile(r"^@[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:/[A-Za-z0-9][A-Za-z0-9._-]*)?$")
# github.com itself, not a look-alike host: from the start of the URL, an optional user, the host (review P5-F06)
_REMOTE = re.compile(
    r"^(?:(?:https?|ssh|git)://(?:[^@/]+@)?|[^@/:]+@)?github\.com(?::\d+)?[:/]"
    r"(?P<owner>[A-Za-z0-9-]+)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$"
)


class GitHubError(RuntimeError):
    """A `gh` call failed. The message names the request, never a token or a local path."""

    def __init__(self, message: str, *, not_found: bool = False, status: int | None = None) -> None:
        super().__init__(message)
        self.not_found = not_found  # GitHub answered 404, as opposed to a timeout, a limit or a refusal
        self.status = status  # GitHub's HTTP status, when gh said it (review P8-K07); None for a timeout


@dataclass(frozen=True)
class Explained:
    """A refusal from GitHub in plain words (review P10-D, changes C.3 and D.1): `cause`, the next step, and whether
    it stops the run's other GitHub writes (`stops`: they would be refused the same way). `kind`: "free", "sso",
    "rights", "organisation" or "other". An organisation's enforced setting is a note, never a failure."""

    kind: str
    cause: str
    next_step: str
    stops: bool

    @property
    def failure(self) -> bool:
        return self.kind != "organisation"

    def text(self) -> str:
        return f"{self.cause}: {self.next_step}" if self.next_step else self.cause


FREE = "Upgrade to GitHub Pro"
_RIGHTS = ("must have admin rights", "resource not accessible by integration", "resource not accessible by personal")
_ORGANISATION = (
    "enforced by",
    "organization policy",
    "organisation policy",
    "security configuration",
    "set by the organization",
    "managed by",  # "… managed by the enterprise" (review P10-F, answer 1)
    "enterprise policy",
)


def explain(error: GitHubError, *, write: bool = False) -> Explained:
    """What GitHub's refusal means and what to do (review P10-D, change C.3: one place for `init`, `update` and
    `check`). `write`: the refused request was a change, so a 404 means missing rights (GitHub hides what a person
    can't change), not a missing thing. Never repeats a token or a local path: the message is gh's, already clean."""
    text = str(error)
    lower = text.lower()
    if FREE in text:
        step = "make the repository public or upgrade, then run swerepo init --only github"
        return Explained("free", "rulesets need a public repository or a paid plan (GitHub Free)", step, True)
    if "saml" in lower:
        step = "run gh auth refresh -h github.com, then authorise the organisation in the browser"
        return Explained("sso", "gh isn't authorised for this organisation's single sign-on", step, True)
    if any(sign in lower for sign in _ORGANISATION):
        return Explained("organisation", "set by your organisation", "nothing to do here", False)
    if any(sign in lower for sign in _RIGHTS) or (write and error.status in (403, 404)):
        step = "ask one to run swerepo init --only github"
        return Explained("rights", "needs a repository admin, or a role that can edit rules", step, True)
    return Explained("other", text, "", False)


@dataclass(frozen=True)
class Settings:
    """What the ruleset is built from (recorded in `.swerepo.toml`: `mode`, `[github]`)."""

    mode: str  # "solo" or "team"
    code_owner: str | None  # "@login" or "@org/team"; None: no CODEOWNERS, no code-owner review
    copilot_review: bool = True
    extra_checks: tuple[str, ...] = ()
    merge_methods: tuple[str, ...] = ("squash",)
    # whether merged branches are deleted: the live repository's choice, GitHub's `false` for a new one (P8-R, change 2)
    delete_branch_on_merge: bool = False
    # Phase 9: the branches each ruleset protects, as GitHub's refs (`~DEFAULT_BRANCH`, `refs/heads/develop`), and
    # whether Copilot reviews every push (review P9-D, changes 1 and 3)
    squash_refs: tuple[str, ...] = (DEFAULT_REF,)
    merge_refs: tuple[str, ...] = ()
    review_on_push: bool = False
    # Phase 10: Copilot's review is advisory when chosen: CI waits only while a review is coming, and no ruleset rule
    # requests it (review P10-D, change E; P10-D01 point 4). Only with `copilot_review`.
    copilot_advisory: bool = False
    # whether the repository has `swerepo-ci.yml`, whose `ci-ok` the ruleset requires: without it (a monorepo with no
    # root project, until v0.4) `ruleset@3` requires no check, so the branch is still protected (the services trial)
    ci_ok: bool = True

    @property
    def copilot_rule(self) -> bool:
        """Whether the ruleset requests Copilot's review: chosen, and not advisory (P10-D04 point 4)."""
        return self.copilot_review and not self.copilot_advisory

    @property
    def resolve_threads(self) -> bool:
        """Whether every review thread must be resolved before merging: in team mode, or with Copilot not off, so
        advisory still asks for it (P10-D04 point 4)."""
        return self.mode == "team" or self.copilot_review


def ref(branch: str, default: str) -> str:
    """A branch as a ruleset names it: `~DEFAULT_BRANCH` for the default branch, else `refs/heads/<name>`."""
    return DEFAULT_REF if branch == default else f"refs/heads/{branch}"


def ref_branch(name: str, default: str) -> str | None:
    """The branch a ruleset's ref names, or None for a pattern SWERepo doesn't write (`~ALL`, a glob)."""
    if name == DEFAULT_REF:
        return default or None
    branch = name.removeprefix("refs/heads/")
    if branch == name or not branch or any(c in branch for c in "*?[]~"):
        return None
    return branch


def included(ruleset: object) -> list[str]:
    """The refs a ruleset's `conditions.ref_name.include` names."""
    conditions = ruleset.get("conditions") if isinstance(ruleset, dict) else None
    refs = ((conditions or {}).get("ref_name") or {}).get("include") if isinstance(conditions, dict) else None
    return [str(name) for name in refs] if isinstance(refs, list) else []


def narrowed(ruleset: dict[str, Any], refs: list[str]) -> dict[str, Any]:
    """The ruleset as sent while only some of its branches are ready: its `include` cut to `refs`, in its own order
    (review P9-D01). Everything else as committed."""
    conditions = dict(ruleset.get("conditions") or {})
    ref_name = dict(conditions.get("ref_name") or {})
    ref_name["include"] = [name for name in included(ruleset) if name in refs]
    conditions["ref_name"] = ref_name
    return {**ruleset, "conditions": conditions}


# --- builders (named and versioned like templates) ---------------------------------------------------------


def _ruleset_v1(settings: Settings) -> dict[str, Any]:
    team = settings.mode == "team"
    pull_request = {
        "allowed_merge_methods": list(settings.merge_methods),
        "dismiss_stale_reviews_on_push": team,
        "require_code_owner_review": team and settings.code_owner is not None,
        "require_last_push_approval": False,
        "required_approving_review_count": 1 if team else 0,
        "required_review_thread_resolution": team or settings.copilot_review,
    }
    checks = [{"context": "ci-ok"}, *({"context": name} for name in settings.extra_checks)]
    rules: list[dict[str, Any]] = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "pull_request", "parameters": pull_request},
        {"type": "required_status_checks",
         "parameters": {"required_status_checks": checks, "strict_required_status_checks_policy": False}},
    ]  # fmt: skip
    if settings.copilot_review:
        params = {"review_draft_pull_requests": False, "review_on_push": False}
        rules.append({"type": "copilot_code_review", "parameters": params})
    return {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": [],
        "rules": rules,
    }


def _repo_settings_v1(settings: Settings) -> dict[str, Any]:
    squash = "squash" in settings.merge_methods
    return {
        "allow_squash_merge": squash,
        "allow_merge_commit": "merge" in settings.merge_methods,
        "allow_rebase_merge": "rebase" in settings.merge_methods,
        "allow_auto_merge": False,  # SWERepo never merges, and doesn't make merging unattended (spec §6.1)
        "delete_branch_on_merge": True,
        **({"squash_merge_commit_title": "PR_TITLE", "squash_merge_commit_message": "PR_BODY"} if squash else {}),
    }


def _repo_settings_v2(settings: Settings) -> dict[str, Any]:
    """As @1, with merged branches kept or deleted as the repository already does (review P8-R, change 2)."""
    return {**_repo_settings_v1(settings), "delete_branch_on_merge": settings.delete_branch_on_merge}


def _ruleset_v2(settings: Settings) -> dict[str, Any]:
    """As @1, for the default and integration branches (`squash_refs`), squash merges only, with Copilot reviewing
    every push when chosen (review P9-D, changes 1 and 3)."""
    ruleset = _ruleset_v1(Settings(**{**settings.__dict__, "merge_methods": ("squash",)}))
    for rule in ruleset["rules"]:
        if rule["type"] == "copilot_code_review":
            rule["parameters"]["review_on_push"] = settings.review_on_push
    ruleset["conditions"]["ref_name"]["include"] = list(settings.squash_refs)
    return ruleset


def _ruleset_release_v1(settings: Settings) -> dict[str, Any]:
    """The release branches' ruleset (`merge_refs`): the same rules as `swerepo`, with merge commits only, so
    `develop → release` keeps its history and nothing is squashed into a release (review P9-D, change 1; P9-D08)."""
    ruleset = _ruleset_v2(settings)
    for rule in ruleset["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["allowed_merge_methods"] = ["merge"]
    ruleset["name"] = RELEASE_RULESET_NAME
    ruleset["conditions"]["ref_name"]["include"] = list(settings.merge_refs)
    return ruleset


def _ruleset_v3(settings: Settings) -> dict[str, Any]:
    """As @2, with Copilot's review advisory when chosen: no `copilot_code_review` rule, while every review thread
    must still be resolved (review P10-D, change E; P10-D04 point 4, P10-D08). Without `swerepo-ci.yml`, no `ci-ok`
    required, and no checks rule when nothing else is required. Otherwise what @2 builds."""
    ruleset = _ruleset_v2(replace(settings, copilot_review=settings.copilot_rule, copilot_advisory=False))
    for rule in ruleset["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["required_review_thread_resolution"] = settings.resolve_threads
        if rule["type"] == "required_status_checks" and not settings.ci_ok:
            checks = rule["parameters"]["required_status_checks"]
            checks[:] = [check for check in checks if check["context"] != "ci-ok"]
    ruleset["rules"] = [
        rule
        for rule in ruleset["rules"]
        if rule["type"] != "required_status_checks" or rule["parameters"]["required_status_checks"]
    ]
    return ruleset


def _ruleset_release_v2(settings: Settings) -> dict[str, Any]:
    """As `ruleset-release@1`, built on `ruleset@3`: Copilot's review advisory when chosen (P10-D08), and no `ci-ok`
    required without `swerepo-ci.yml` (ADR-20261206-408d)."""
    ruleset = _ruleset_v3(settings)
    for rule in ruleset["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["allowed_merge_methods"] = ["merge"]
    ruleset["name"] = RELEASE_RULESET_NAME
    ruleset["conditions"]["ref_name"]["include"] = list(settings.merge_refs)
    return ruleset


BUILDERS: dict[str, Callable[[Settings], dict[str, Any]]] = {
    "github/ruleset@1": _ruleset_v1,
    "github/ruleset@2": _ruleset_v2,
    "github/ruleset@3": _ruleset_v3,
    "github/ruleset-release@1": _ruleset_release_v1,
    "github/ruleset-release@2": _ruleset_release_v2,
    "github/repo-settings@1": _repo_settings_v1,
    "github/repo-settings@2": _repo_settings_v2,
}


# --- Dependabot, assembled in code from 0.3.0 (review P10-D, change A.7; P10-D03 point 2, P10-D13) ---------------

DEPENDABOT_TEMPLATE = "github/dependabot"
PYTHON_DEPENDABOT = 2  # the newest a repository with one Python project is given
DEPENDABOT_V3 = f"{DEPENDABOT_TEMPLATE}@3"
DEPENDABOT_V4 = f"{DEPENDABOT_TEMPLATE}@4"
DEPENDABOT_V5 = f"{DEPENDABOT_TEMPLATE}@5"
PYTHON_ECOSYSTEMS = ("uv", "pip")
ECOSYSTEMS = (*PYTHON_ECOSYSTEMS, "gomod", "cargo")  # @4's, in its order (ADR-20261208-4d3b, change C)
ALL_ECOSYSTEMS = (*ECOSYSTEMS, "npm")  # @5's (ADR-20261226-1e88, change D)
_DEPENDABOT_HEAD = """\
# Written by SWERepo (SWEREPO-SPEC §6.1). Weekly updates for GitHub Actions and Python dependencies, the root's and
# each listed project's, each new version proposed once it is a week old: a broken or malicious release is usually
# caught and pulled by then (ADR-20261123-cc8d). Security updates don't wait. Python's minor and patch updates come as
# one pull request per folder; each major version, and each action's update (a new pinned commit that runs in CI),
# stays a pull request of its own.
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
"""
_DEPENDABOT_HEAD_V4 = """\
# Written by SWERepo (SWEREPO-SPEC §6.1). Weekly updates for GitHub Actions and each project's dependencies, the
# root's and each listed project's, each new version proposed once it is a week old: a broken or malicious release is
# usually caught and pulled by then (ADR-20261123-cc8d). Security updates don't wait. Minor and patch updates come as
# one pull request per folder; each major version, and each action's update (a new pinned commit that runs in CI),
# stays a pull request of its own.
""" + _DEPENDABOT_HEAD.split("# stays a pull request of its own.\n", 1)[1]
_DEPENDABOT_PYTHON = """\
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
    groups:
      minor-and-patch:
        patterns: ["*"]
        update-types: [minor, patch]
"""


def dependabot_v3(folders: dict[str, list[str]]) -> str:
    """`github/dependabot@3`: GitHub Actions, then one entry per Python ecosystem with folders (`uv`, then `pip`),
    each with `directory: /` for a single `/` and `directories:` otherwise. Every line of an entry is indented under
    it, each with the week-long cooldown (inv_abcc9759)."""
    return _dependabot(_DEPENDABOT_HEAD, PYTHON_ECOSYSTEMS, folders)


def dependabot_v4(folders: dict[str, list[str]]) -> str:
    """`github/dependabot@4` (ADR-20261208-4d3b, change C): as @3, with Go's (`gomod`) and Rust's (`cargo`) entries
    after Python's, for a repository with a Go or Rust project; Python-only repositories stay on @2 and @3."""
    return _dependabot(_DEPENDABOT_HEAD_V4, ECOSYSTEMS, folders)


def dependabot_v5(folders: dict[str, list[str]]) -> str:
    """`github/dependabot@5` (ADR-20261226-1e88, change D): as @4, with an `npm` entry last, which reads pnpm's lock
    file too, for a repository with a TypeScript or JavaScript project; every other one keeps @2 to @4."""
    return _dependabot(_DEPENDABOT_HEAD_V4, ALL_ECOSYSTEMS, folders)


def _dependabot(head: str, ecosystems: tuple[str, ...], folders: dict[str, list[str]]) -> str:
    text = head
    for ecosystem in ecosystems:
        listed = folders.get(ecosystem) or []
        if not listed:
            continue
        text += f"  - package-ecosystem: {ecosystem}\n"
        if listed == ["/"]:
            text += "    directory: /\n"
        else:
            text += "    directories:\n" + "".join(f"      - {json.dumps(folder)}\n" for folder in listed)
        text += _DEPENDABOT_PYTHON
    return text


def is_builder(template_id: str) -> bool:
    return template_id in BUILDERS


def latest(name: str) -> str:
    versions = sorted(int(t.rsplit("@", 1)[1]) for t in BUILDERS if t.startswith(f"github/{name}@"))
    return f"github/{name}@{versions[-1]}"


def as_text(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2) + "\n"


def render(name: str, settings: Settings, template_id: str | None = None) -> tuple[str, str]:
    """(builder id, JSON text) for `ruleset` or `repo-settings`."""
    builder = template_id or latest(name)
    return builder, as_text(BUILDERS[builder](settings))


def codeowners_lines(owner: str) -> str:
    paths = list(GOVERNANCE_PATHS)
    width = max(len(p) for p in paths) + 1
    return "\n".join(f"{path:<{width}}{owner}" for path in paths)


NO_OWNER = "none"  # the person's explicit "no code owner" (recorded, so the repository owner isn't proposed again)


def valid_owner(owner: object) -> bool:
    return isinstance(owner, str) and bool(OWNER.fullmatch(owner))


# The code-owner prompt's own examples: one source for the prompt, `--code-owner`'s help and the checks refusing
# them, since neither names anyone on GitHub (review P8-K; `users/login` and `orgs/org/teams/team` answer 404)
OWNER_EXAMPLES = ("@login", "@org/team")


def example_owner(owner: object) -> bool:
    """Whether `owner` is one of the prompt's examples, copied rather than replaced (any case)."""
    return isinstance(owner, str) and owner.strip().lower() in OWNER_EXAMPLES


_EMAIL_OWNER = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_UNESCAPED_SPACE = re.compile(r"(?<!\\)\s+")  # a pattern may hold an escaped space: `getting\ started/` (P8-K11)
_COMMENT = re.compile(r"(?:^|(?<=\s))(?<!\\)#.*$")


def codeowners_rules(content: str) -> list[tuple[str, list[str]]]:
    """The rule lines of a CODEOWNERS text, as (pattern, owners): blank and `#` lines skipped, a trailing unescaped
    ` #` comment stripped (review P8-K03)."""
    rules = []
    for line in content.splitlines():
        words = _UNESCAPED_SPACE.split(_COMMENT.sub("", line).strip())
        words = [word for word in words if word]
        if words:
            rules.append((words[0], words[1:]))
    return rules


def readable_owner(token: str) -> bool:
    """An owner GitHub can read in CODEOWNERS: `@login`, `@org/team`, or an email address."""
    return valid_owner(token) or bool(_EMAIL_OWNER.fullmatch(token))


# What GitHub says about a code owner (review P8-K): fine; wrong (it can't be one: `init` refuses it); without access
# here (it exists, and access can be granted: `init` notes it); or can't tell (`init` notes it, `check` shows `?`)
OWNER_OK, OWNER_WRONG, OWNER_ACCESS, OWNER_UNKNOWN = "ok", "wrong", "access", "unknown"
REPOSITORY_JSON = "application/vnd.github.v3.repository+json"  # the team-access read's body with permissions


MERGE_METHODS = ("merge", "squash", "rebase")


def organisation_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The organisation's rules among a branch's active rules (`ruleset_source_type`, read by GET; review P10-D,
    change D.2): shown, never managed."""
    return [rule for rule in rules if rule.get("ruleset_source_type") == "Organization"]


def describe_rules(rules: list[dict[str, Any]]) -> str:
    """A branch's organisation rules in a few words: "1 approval, code owners, CodeQL" (change D.2)."""
    words: list[str] = []
    for rule in rules:
        kind, params = rule.get("type"), rule.get("parameters") or {}
        if kind == "pull_request":
            count = params.get("required_approving_review_count")
            if isinstance(count, int) and count > 0:
                words.append(f"{count} approval{'' if count == 1 else 's'}")
            if params.get("require_code_owner_review") is True:
                words.append("code owners")
            if params.get("required_review_thread_resolution") is True:
                words.append("resolved threads")
            methods = params.get("allowed_merge_methods")
            if isinstance(methods, list) and methods and set(methods) != set(MERGE_METHODS):
                words.append(" or ".join(str(m) for m in methods) + " only")
        elif kind == "code_scanning":
            tools = [str(t.get("tool")) for t in params.get("code_scanning_tools") or [] if isinstance(t, dict)]
            words.append(", ".join(tools) if tools else "code scanning")
        elif kind == "required_status_checks":
            words.append("required checks")
        elif kind == "copilot_code_review":
            words.append("Copilot review")
        elif kind == "deletion":
            words.append("no deletion")
        elif kind == "non_fast_forward":
            words.append("no force push")
        elif isinstance(kind, str):
            words.append(kind.replace("_", " "))
    return ", ".join(dict.fromkeys(words)) or "rules"


def organisation_methods(rules: list[dict[str, Any]]) -> set[str]:
    """The merge methods the organisation's `pull_request` rules leave: all three where a rule doesn't say (an older
    ruleset without `allowed_merge_methods`, review P10-D05 point 1), intersected across its rules."""
    allowed = set(MERGE_METHODS)
    for rule in organisation_rules(rules):
        if rule.get("type") != "pull_request":
            continue
        methods = (rule.get("parameters") or {}).get("allowed_merge_methods")
        if isinstance(methods, list) and methods:
            allowed &= {str(m) for m in methods}
    return allowed


def ruleset_methods(ruleset: dict[str, Any]) -> set[str]:
    """The merge methods a ruleset of SWERepo's leaves: its own `pull_request` rule's, all three if it says none."""
    for rule in ruleset.get("rules") or []:
        if isinstance(rule, dict) and rule.get("type") == "pull_request":
            methods = (rule.get("parameters") or {}).get("allowed_merge_methods")
            if isinstance(methods, list) and methods:
                return {str(m) for m in methods}
    return set(MERGE_METHODS)


# A step that runs CodeQL's action: `uses: github/codeql-action/...` as YAML, never in a comment (PR #40 review)
_CODEQL_STEP = re.compile(r"""^\s*(?:-\s*)?uses:\s*["']?github/codeql-action/""", re.IGNORECASE)


def runs_codeql(root: Path) -> bool:
    """Whether a workflow of the repository's own runs CodeQL (advanced setup): a step that uses
    `github/codeql-action/...`. A commented-out line doesn't count. GitHub's default setup would clash with it."""
    folder = root / ".github" / "workflows"
    try:
        files = [p for p in folder.iterdir() if p.suffix in (".yml", ".yaml") and p.is_file()]
    except OSError:
        return False
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(_CODEQL_STEP.match(line) for line in text.splitlines()):
            return True
    return False


def requires_codeql(rules: list[dict[str, Any]]) -> bool:
    """Whether an active `code_scanning` rule asks for CodeQL: it names CodeQL among its tools, or names no tool
    (review P10-D05 point 3). A rule for another scanner alone isn't met by CodeQL's default setup."""
    for rule in rules:
        if rule.get("type") != "code_scanning":
            continue
        tools = (rule.get("parameters") or {}).get("code_scanning_tools")
        if not tools or any(isinstance(t, dict) and str(t.get("tool", "")).lower() == "codeql" for t in tools):
            return True
    return False


def has_copilot_review(ruleset: dict[str, Any]) -> bool:
    """Whether a ruleset requests Copilot's review: what decides whether CI waits for one (review P5-F10)."""
    rules = ruleset.get("rules") if isinstance(ruleset, dict) else None
    return any(isinstance(rule, dict) and rule.get("type") == "copilot_code_review" for rule in rules or [])


def requires_ci_ok(ruleset: object) -> bool:
    """Whether a ruleset requires the `ci-ok` check, which only `swerepo-ci.yml` reports. Applied before that workflow
    is on the branch, it locks every pull request (review P8-S, change 3; P8-S05)."""
    return "ci-ok" in required_checks(ruleset)


def required_checks(ruleset: object) -> list[str]:
    """The status checks a ruleset requires, by name, in its order."""
    rules = ruleset.get("rules") if isinstance(ruleset, dict) else None
    names: list[str] = []
    for rule in rules or []:
        if isinstance(rule, dict) and rule.get("type") == "required_status_checks":
            checks = (rule.get("parameters") or {}).get("required_status_checks") or []
            names += [str(check["context"]) for check in checks if isinstance(check, dict) and "context" in check]
    return names


# The last 30 pull requests' reviewers, in one query (review P9-D07 point 1)
COPILOT_QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(last: 30) { nodes { reviews(first: 20) { nodes { author { __typename login } } } } }
  }
}"""
# Secret scanning and its push protection, turned on through the API after a yes each (review P9-D, change 5)
SECRET_SCANNING = {"secret_scanning": "secret scanning", "secret_scanning_push_protection": "push protection"}

# A branch name SWERepo reads a workflow on: plain characters, as `ci.valid_folder` checks (no `..`, no empty part)
_PLAIN_BRANCH = re.compile(r"^(?!.*(?:^|/)\.{1,2}(?:/|$))(?!.*//)[A-Za-z0-9][A-Za-z0-9._/-]*(?<!/)$")

# Whether `swerepo-ci.yml`, with its `ci-ok` job, is on a branch on GitHub (review P8-S, change 3)
READY, NOT_THERE, NO_CI_OK, CANT_TELL = "ready", "not there", "no ci-ok", "can't tell"
CI_WORKFLOW_PATH = ".github/workflows/swerepo-ci.yml"
# Dependabot's switches (review P8-S, change 4): on, off, or can't tell
ON, OFF, UNKNOWN = "on", "off", "can't tell"
DEPENDABOT = {"alerts": "vulnerability-alerts", "security_updates": "automated-security-fixes"}
DEPENDABOT_NAMES = {"alerts": "Dependabot alerts", "security_updates": "Dependabot security updates"}
DEPENDABOT_SETTINGS = "Settings → Advanced Security"
# GitHub's own answers (the owner's check, 2026-11-27): alerts off, and security updates asked for before the alerts
ALERTS_DISABLED = "Vulnerability alerts are disabled."
ALERTS_FIRST = "Vulnerability alerts must be enabled to configure automated security fixes."


_JOB_NAME = re.compile(r"^    name:[ \t]*(?P<name>.*?)[ \t]*$", re.MULTILINE)  # the job's own `name:`, four spaces in
_MATRIX = re.compile(r"^    strategy:[ \t]*$\n(?:^      .*$\n?)*?^      matrix:", re.MULTILINE)


def ci_ok_check(jobs: dict[str, str]) -> str:
    """Whether a job reports the check `ci-ok`, from `check.job_blocks`: READY, NO_CI_OK or CANT_TELL. A job reports
    its `name:` when it has one, else its id, and a matrix job adds its values in brackets, so `jobs.ci-ok` with
    `name: aggregate` reports `aggregate`. A name with an expression, or a matrix on a job that would be `ci-ok`, can't
    be told (Copilot on PR #26)."""
    unsure = False
    for job_id, block in jobs.items():
        given = _JOB_NAME.search(block)
        name = given["name"].strip("'\"") if given else job_id
        if "${{" in name:
            unsure = True
            continue
        if name == "ci-ok":
            if _MATRIX.search(block + "\n"):
                unsure = True
                continue
            return READY
    return CANT_TELL if unsure else NO_CI_OK


def ruleset_mode(ruleset: dict[str, Any]) -> str | None:
    """The mode a committed ruleset is in: `team` when it requires an approval, `solo` otherwise; None when it has no
    pull-request rule to tell from (review P5-F14)."""
    rules = ruleset.get("rules") if isinstance(ruleset, dict) else None
    for rule in rules or []:
        if isinstance(rule, dict) and rule.get("type") == "pull_request":
            count = (rule.get("parameters") or {}).get("required_approving_review_count", 0)
            return "team" if isinstance(count, int) and count >= 1 else "solo"
    return None


# What `repo-settings.json` may hold: the repository's merge settings, nothing else (spec §12). A field outside it
# (`private`, `visibility`, `name`, ...) would make applying the file change more than merging (PR #10 review).
MERGE_SETTINGS = frozenset({
    "allow_squash_merge", "allow_merge_commit", "allow_rebase_merge", "allow_auto_merge", "allow_update_branch",
    "delete_branch_on_merge", "squash_merge_commit_title", "squash_merge_commit_message", "merge_commit_title",
    "merge_commit_message", "use_squash_pr_title_as_default",
})  # fmt: skip


def not_applicable(name: str, data: dict[str, Any]) -> str | None:
    """Why a committed `ruleset`, `ruleset-release` or `repo-settings` file can't be applied as it is, or None: each
    ruleset must keep its own name, `swerepo` or `swerepo-release` (renamed, later runs couldn't find it and would
    make another; P9-D08), and the settings may hold merge settings only (PR #10 review)."""
    if name in RULESETS:
        wanted = RULESETS[name][0]
        if data.get("name") != wanted:
            return f'its name is {json.dumps(data.get("name"))[:60]}, not "{wanted}"'
        return None
    others = sorted(key for key in data if key not in MERGE_SETTINGS)
    if others:
        return "it holds fields that aren't merge settings (" + ", ".join(k[:40] for k in others[:5]) + ")"
    return None


def named_branches(ruleset: object, default: str) -> set[str]:
    """The branches a ruleset names, `~DEFAULT_BRANCH` as the default branch's own name; patterns left out."""
    return {str(branch) for name in included(ruleset) if (branch := ref_branch(name, default))}


def kept_refs(waiting: list[tuple[str, str, str]], live: object, default: str) -> list[str] | None:
    """The waiting refs whose branch GitHub's live ruleset already protects (review P9-F01): never cut from it, so a
    branch that lost `swerepo-ci.yml` or its `ci-ok` job stays protected rather than being opened silently. The live
    ruleset's patterns count (`~ALL`, globs, its `exclude`; PR #33 review); None when one of them can't be read, so
    the ruleset is held rather than narrowed away from a branch it may protect."""
    kept = []
    for name, _, _ in waiting:
        branch = ref_branch(name, default)
        state = covers(live, branch, default) if branch else None
        if state is None:
            return None
        if state:
            kept.append(name)
    return kept


def covers(ruleset: object, branch: str, default: str) -> bool | None:
    """Whether a ruleset's `conditions.ref_name` takes in `branch`: an `include` naming it (`~ALL`, `~DEFAULT_BRANCH`,
    `refs/heads/<name>` or a glob of GitHub's) and no `exclude` naming it. None when a name can't be read (PR #33
    review)."""
    if not isinstance(ruleset, dict):
        return False
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if not isinstance(ref_name, dict):
        return None if conditions else False
    found: dict[str, bool] = {}
    for key in ("include", "exclude"):
        names = ref_name.get(key) or []
        if not isinstance(names, list):
            return None
        matches = [_ref_matches(str(name), branch, default) for name in names]
        if None in matches:
            return None
        found[key] = any(matches)
    return found["include"] and not found["exclude"]


def _ref_matches(name: str, branch: str, default: str) -> bool | None:
    """Whether one of a ruleset's ref names takes in `branch`, or None for one SWERepo can't read."""
    if name == "~ALL":
        return True
    if name == DEFAULT_REF:
        return bool(default) and branch == default
    if not name.startswith("refs/heads/"):
        return None
    pattern = _glob(name.removeprefix("refs/heads/"))
    return None if pattern is None else bool(pattern.fullmatch(branch))


def _glob(pattern: str) -> re.Pattern[str] | None:
    """GitHub's fnmatch patterns for branch names as a regular expression: `**` any text, `*` and `?` within one part
    (never `/`), `[...]` a set (`[!...]` or `[^...]` its complement). None for an unclosed `[`."""
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = pattern.find("]", i + 2)
            if end < 0:
                return None
            body = pattern[i + 1 : end]
            negate = body[:1] in ("!", "^")
            body = body[1:] if negate else body
            out.append("[" + ("^" if negate else "") + body.replace("\\", "\\\\") + "]")
            i = end
        else:
            out.append(re.escape(c))
        i += 1
    try:
        return re.compile("".join(out))
    except re.error:
        return None


def overlap(squash: object, merge: object, default: str) -> list[str]:
    """The branches both rulesets name: GitHub would allow no merge method there at all, since squash only and merge
    commits only leave nothing in common (P9-D08 point 3, P9-D11 point 1). `~DEFAULT_BRANCH` counts as the default
    branch's own name."""
    return sorted(named_branches(squash, default) & named_branches(merge, default))


def ruleset_changes(differences: list[str]) -> list[str]:
    """`ruleset_differences` read from the side of applying the committed file: a rule only GitHub has will be
    removed by the update, so say so (review P5-F01 question 3)."""
    return [f"removes {d.removesuffix(' added')}" if d.endswith(" added") else d for d in differences]


# --- GitHub through gh -------------------------------------------------------------------------------------


def repository(root: Path) -> str | None:
    """`owner/name` of the repository's GitHub remote (`origin`), read from git without the network."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True, check=False,
            timeout=60,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = _REMOTE.search(done.stdout.strip()) if done.returncode == 0 else None
    return f"{match['owner']}/{match['repo']}" if match else None


@dataclass
class GitHub:
    """One repository on GitHub, through the `gh` command and the person's own login."""

    slug: str  # owner/name
    command: str = field(default_factory=lambda: shutil.which("gh") or "gh")
    _repo: dict[str, Any] | None = field(default=None, repr=False)
    _rules: dict[str, list[dict[str, Any]]] = field(default_factory=dict, repr=False)  # per branch (P10-D05)

    @classmethod
    def connect(cls, root: Path) -> GitHub | None:
        """The repository's GitHub, or None without a github.com remote, `gh`, or a `gh` login."""
        slug = repository(root)
        command = shutil.which("gh")
        if slug is None or command is None:
            return None
        try:
            done = subprocess.run([command, "auth", "status"], capture_output=True, check=False, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return cls(slug, command) if done.returncode == 0 else None

    def _run(self, method: str, path: str, body: dict[str, Any] | None = None, *, accept: str = ACCEPT) -> Any:
        args = [self.command, "api", "-X", method, path, "-H", f"Accept: {accept}"]
        if body is not None:
            args += ["--input", "-"]
        try:
            done = subprocess.run(
                args, input=json.dumps(body) if body is not None else None, capture_output=True, text=True,
                check=False, timeout=120,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitHubError(f"{method} {path}: gh didn't answer ({type(error).__name__})") from error
        if done.returncode != 0:
            reason = _reason(done.stdout, done.stderr)
            status = _status(done.stdout, done.stderr)
            # GitHub's 404 isn't always "Not Found": an unknown login is "<login> is not a user" (review P8-K07)
            not_found = status == 404 or reason.startswith("Not Found")
            raise GitHubError(f"{method} {path}: {reason}", not_found=not_found, status=status)
        try:
            return json.loads(done.stdout) if done.stdout.strip() else None
        except json.JSONDecodeError as error:
            raise GitHubError(f"{method} {path}: not JSON") from error

    def get(self, path: str, *, accept: str = ACCEPT) -> Any:
        """A read: GET only, with one `Accept` header (another media type only where GitHub needs it, P8-K06)."""
        return self._run("GET", path, accept=accept)

    # reading
    def repo(self) -> dict[str, Any]:
        """The repository's settings, read once per GitHub object (check asks several times)."""
        if self._repo is None:
            self._repo = self.get(f"repos/{self.slug}")
        return self._repo

    def branch_rules(self, branch: str) -> list[dict[str, Any]]:
        """GitHub's active rules on `branch`, an organisation's included (`ruleset_source_type`). GET only."""
        if not branch:
            raise GitHubError("no branch to read the rules of")
        if branch in self._rules:  # one read per branch for the GitHub object's life (review P10-D05 point 2)
            return self._rules[branch]
        path = f"repos/{self.slug}/rules/branches/{urllib.parse.quote(branch, safe='')}?per_page=100"
        rules = self.get(path)
        found = [rule for rule in rules if isinstance(rule, dict)] if isinstance(rules, list) else []
        self._rules[branch] = found
        return found

    def branch_requests_copilot(self, branch: str) -> bool:
        """Whether GitHub's active rules on `branch` include Copilot's review: the question CI's copilot-review
        asks, so an active ruleset that leaves the branch out counts as requesting nothing (PR #24 review)."""
        return any(rule.get("type") == "copilot_code_review" for rule in self.branch_rules(branch))

    def copilot_on_push(self, branches: list[str]) -> bool:
        """Whether any active rule on these branches has Copilot review every push (review P9-D, change 3)."""
        return any(
            rule.get("type") == "copilot_code_review" and (rule.get("parameters") or {}).get("review_on_push") is True
            for branch in branches
            for rule in self.branch_rules(branch)
        )

    def copilot_kind(self, branches: list[str], *, own_ruleset: bool) -> str:
        """How Copilot's review is chosen by default, from what GitHub shows (review P10-D, change E; the owner's
        answer to question 7): `required` on an active `copilot_code_review` rule (an organisation's, or the
        repository's own while `ruleset.json` isn't SWERepo's yet) or a 200 from `copilot/code-review/settings` for an
        admin, and whenever GitHub couldn't tell; `advisory` when every protected branch's rules and the last 30 pull
        requests were read, nothing asks for Copilot, and Copilot reviewed one of them; `off` when every protected
        branch's rules and the pull requests were read and Copilot reviewed none (a rule that couldn't be read may
        ask for Copilot: couldn't tell is never off). Reads only: GET, and one GraphQL query."""
        unread = False
        for branch in branches:
            try:
                rules = self.branch_rules(branch)
            except GitHubError:
                unread = True
                continue
            for rule in rules:
                source = rule.get("ruleset_source_type")
                if rule.get("type") == "copilot_code_review" and (source == "Organization" or not own_ruleset):
                    return "required"
        try:
            admin = (self.repo().get("permissions") or {}).get("admin") is True
        except GitHubError:
            admin = False
        if admin:
            try:
                self.get(f"repos/{self.slug}/copilot/code-review/settings")
                return "required"
            except GitHubError:
                pass  # no sign either way: a 404 here is also what a repository without the feature answers
        reviewed = self.copilot_reviewed()
        if reviewed is False and not unread:
            return "off"
        return "advisory" if reviewed and not unread else "required"

    def copilot_reviewed(self) -> bool | None:
        """Whether Copilot reviewed any of the last 30 pull requests: one GraphQL query (P9-D07 point 1). None when
        the answer isn't a list of pull requests."""
        owner, name = self.slug.split("/", 1)
        args = [self.command, "api", "graphql", "-f", f"query={COPILOT_QUERY}", "-f", f"owner={owner}",
                "-f", f"name={name}"]  # fmt: skip
        try:
            done = subprocess.run(args, capture_output=True, text=True, check=False, timeout=120)
            data = json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else None
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return None
        pulls = (((data or {}).get("data") or {}).get("repository") or {}).get("pullRequests") if isinstance(
            data, dict) else None  # fmt: skip
        nodes = pulls.get("nodes") if isinstance(pulls, dict) else None
        if not isinstance(nodes, list):
            return None
        for pull in nodes:
            reviews = ((pull or {}).get("reviews") or {}).get("nodes") if isinstance(pull, dict) else None
            for review in reviews if isinstance(reviews, list) else []:
                author = (review or {}).get("author") if isinstance(review, dict) else None
                bot = isinstance(author, dict) and author.get("__typename") == "Bot"
                if bot and author.get("login") == COPILOT_BOT:
                    return True
        return False

    def owner_login(self) -> tuple[str, str]:
        """(login, "User" or "Organization") of the repository's owner."""
        owner = self.repo().get("owner", {})
        return str(owner.get("login", "")), str(owner.get("type", ""))

    def code_owner_suggestions(self) -> tuple[list[str], str | None]:
        """For an organisation's repository (review P8-R, change 6; P8-R07): its teams with write access, as
        `@org/team`, secret teams left out (GitHub ignores them as code owners), read once, 100 at most; and the
        default to offer: the one team with admin or maintain access, else the `gh` login when GitHub confirms its
        write access, else None. GET only; a failed read lists nothing. ([], None) for a user's repository."""
        try:
            org, kind = self.owner_login()
        except GitHubError:
            return [], None
        if kind != "Organization":
            return [], None
        try:
            teams = self.get(f"repos/{self.slug}/teams?per_page=100")
        except GitHubError:
            teams = []
        teams = teams if isinstance(teams, list) else []
        writers, leads = [], []
        for team in teams:
            if not isinstance(team, dict) or team.get("privacy") == "secret":
                continue
            name = f"@{org}/{team.get('slug')}"
            if not isinstance(team.get("slug"), str) or not valid_owner(name):
                continue
            if team.get("permission") in ("push", "maintain", "admin"):
                writers.append(name)
            if team.get("permission") in ("maintain", "admin"):
                leads.append(name)
        if len(leads) == 1 and len(teams) < 100:  # a full page may hide a second one
            return sorted(writers), leads[0]
        try:
            me = self.get("user")
        except GitHubError:
            me = None
        login = f"@{me.get('login')}" if isinstance(me, dict) and isinstance(me.get("login"), str) else ""
        if valid_owner(login) and self.owner_verdict(login)[0] == OWNER_OK:  # write access confirmed, not assumed
            return sorted(writers), login
        return sorted(writers), None

    def owner_verdict(self, owner: str) -> tuple[str, str]:
        """What GitHub says about the code owner `owner` (`@login` or `@org/team`), as (verdict, reason): reads only,
        GET requests (review P8-K, P8-K01, P8-K02). The reason is a fixed phrase, or GitHub's own message when it
        can't tell."""
        try:
            login, kind = self.owner_login()
        except GitHubError as error:
            return OWNER_UNKNOWN, f"can't tell ({error})"
        name = owner.removeprefix("@")
        if "/" not in name:
            return self._user_verdict(name, login, kind)
        org, team = name.split("/", 1)
        if kind != "Organization" or org.lower() != login.lower():  # no call: such a team can never have access here
            return OWNER_WRONG, "a team of another organisation, or on a user's repository, can't own files here"
        quoted = f"orgs/{urllib.parse.quote(org, safe='')}/teams/{urllib.parse.quote(team, safe='')}"
        try:
            data = self.get(quoted)
        except GitHubError as error:
            if not error.not_found:
                return OWNER_UNKNOWN, f"can't tell ({error})"
            try:  # 404 also hides a team from a non-member: only someone who can list the teams knows (P8-K01)
                self.get(f"orgs/{urllib.parse.quote(org, safe='')}/teams?per_page=1")
            except GitHubError:
                return OWNER_UNKNOWN, f"can't tell (you can't see @{org}'s teams)"
            return OWNER_WRONG, "no team by that name that you can see"
        if isinstance(data, dict) and data.get("privacy") == "secret":
            return OWNER_ACCESS, "a secret team: GitHub ignores it as a code owner"
        try:
            access = self.get(f"{quoted}/repos/{self.slug}", accept=REPOSITORY_JSON)
        except GitHubError as error:
            if error.not_found:
                return OWNER_ACCESS, "has no access to this repository"
            return OWNER_UNKNOWN, f"can't tell ({error})"
        permissions = access.get("permissions") if isinstance(access, dict) else None
        if not (isinstance(permissions, dict) and permissions.get("push") is True):
            return OWNER_ACCESS, "no write access to this repository: GitHub ignores it as a code owner"
        return OWNER_OK, ""

    def _user_verdict(self, name: str, login: str, kind: str) -> tuple[str, str]:
        if kind == "User" and name.lower() == login.lower():  # the repository's owner: admin, no call (P8-K02)
            return OWNER_OK, ""
        organisation = "an organisation: name a person or an @org/team"
        try:
            data = self.get(f"repos/{self.slug}/collaborators/{urllib.parse.quote(name, safe='')}/permission")
        except GitHubError as error:
            if error.not_found:
                return OWNER_WRONG, "no such GitHub user"
            if error.status != 403:
                return OWNER_UNKNOWN, f"can't tell ({error})"
            try:  # without push access, even on a public repository: whether the login exists is still public
                user = self.get(f"users/{urllib.parse.quote(name, safe='')}")
            except GitHubError as fallback:
                if fallback.not_found:
                    return OWNER_WRONG, "no such GitHub user"
                return OWNER_UNKNOWN, f"can't tell ({fallback})"
            if isinstance(user, dict) and user.get("type") == "Organization":
                return OWNER_WRONG, organisation
            return OWNER_UNKNOWN, "can't tell whether it has write access (reading that needs push access)"
        user = data.get("user") if isinstance(data, dict) else None
        if isinstance(user, dict) and user.get("type") == "Organization":
            return OWNER_WRONG, organisation
        pushes = isinstance(user, dict) and (user.get("permissions") or {}).get("push") is True
        if isinstance(data, dict) and (data.get("permission") in ("admin", "write") or pushes):
            return OWNER_OK, ""
        return OWNER_ACCESS, "no write access to this repository: GitHub ignores it as a code owner"

    def find_ruleset(self, name: str = RULESET_NAME) -> dict[str, Any] | None:
        """The repository's ruleset by that name (`swerepo` or `swerepo-release`), in full, or None. Every page is
        read, 100 at a time: one past the first page must be found, or init would create a second one."""
        page = 1
        while True:
            entries = self.get(f"repos/{self.slug}/rulesets?includes_parents=false&per_page=100&page={page}") or []
            for entry in entries:
                if entry.get("name") == name:
                    return self.get(f"repos/{self.slug}/rulesets/{entry['id']}")
            if len(entries) < 100:
                return None
            page += 1

    def dependency_graph(self) -> bool:
        """Whether the dependency graph is on: its SBOM can be read only then. Only GitHub's 404 means "off";
        any other failure is raised, so it reads as "can't tell" (review P5-F06)."""
        try:
            self.get(f"repos/{self.slug}/dependency-graph/sbom")
        except GitHubError as error:
            if error.not_found:
                return False
            raise
        return True

    def workflow_on(self, branch: str) -> tuple[str, str]:
        """Whether `swerepo-ci.yml` with a `ci-ok` job is on `branch` on GitHub: (READY, NOT_THERE, NO_CI_OK or
        CANT_TELL, why). Read through the Contents API's JSON and decoded from base64, since every answer is parsed
        as JSON (review P8-S01). GET only."""
        from swerepo.check import job_blocks  # check imports this module

        if not branch:
            return CANT_TELL, "GitHub gave no default branch SWERepo can use"
        ref = urllib.parse.quote(branch, safe="")
        try:
            found = self.get(f"repos/{self.slug}/contents/{CI_WORKFLOW_PATH}?ref={ref}")
        except GitHubError as error:
            if error.not_found:
                return NOT_THERE, f"swerepo-ci.yml isn't on {branch} yet"
            return CANT_TELL, f"can't read swerepo-ci.yml on {branch} ({error})"
        if not isinstance(found, dict) or found.get("type") != "file" or found.get("encoding") != "base64":
            return NO_CI_OK, f"swerepo-ci.yml on {branch} isn't a file SWERepo can read"
        try:
            text = base64.b64decode(str(found.get("content") or ""), validate=False).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return NO_CI_OK, f"swerepo-ci.yml on {branch} isn't a file SWERepo can read"
        found_ci_ok = ci_ok_check(job_blocks(text))
        if found_ci_ok == CANT_TELL:
            return CANT_TELL, f"can't tell which check swerepo-ci.yml on {branch} reports as ci-ok"
        if found_ci_ok != READY:
            return NO_CI_OK, f"swerepo-ci.yml on {branch} has no job reporting ci-ok"
        return READY, ""

    def readiness(self, ruleset: dict[str, Any], default: str) -> tuple[list[str], list[tuple[str, str, str]]]:
        """Which of a ruleset's branches have `swerepo-ci.yml` with its `ci-ok` job (review P9-D01): (the ready refs,
        then (ref, status, why) for each other one). `default`: GitHub's default branch, for `~DEFAULT_BRANCH`; ""
        when it isn't a name SWERepo can use. GET only."""
        ready: list[str] = []
        waiting: list[tuple[str, str, str]] = []
        for name in included(ruleset):
            branch = default if name == DEFAULT_REF else ref_branch(name, default)
            if branch is None or (branch and not _PLAIN_BRANCH.fullmatch(branch)):
                status, why = CANT_TELL, f"can't tell which branch {name} names"
            else:
                status, why = self.workflow_on(branch)
            if status == READY:
                ready.append(name)
            else:
                waiting.append((name, status, why))
        return ready, waiting

    def dependabot(self, name: str) -> str:
        """Whether Dependabot alerts (`alerts`) or security updates (`security_updates`) are ON, OFF or UNKNOWN. A
        204 or `enabled: true` is trusted from anyone. Alerts off answer 404 "Vulnerability alerts are disabled.",
        which is off whoever asks; a plain 404 "Not Found" is what anyone without admin access gets too, so it means
        off only for an admin. Security updates answer `{"enabled": false}` when off (the owner's check on a private
        Free-plan repository, 2026-11-27; review P8-S, change 4). `security_and_analysis` can be null there, so it
        only ever adds an "on". GET only."""
        try:
            answer = self.get(f"repos/{self.slug}/{DEPENDABOT[name]}")
        except GitHubError as error:
            if error.not_found and ALERTS_DISABLED in str(error):
                return OFF
            # only when the endpoint can't be read: `security_and_analysis` says "enabled" for paused updates too, so
            # the endpoint's own `paused` comes first (review P8-S15)
            analysis = self.repo().get("security_and_analysis") or {}
            if (
                name == "security_updates"
                and (analysis.get("dependabot_security_updates") or {}).get("status") == "enabled"
            ):
                return ON
            admin = (self.repo().get("permissions") or {}).get("admin") is True
            return OFF if error.not_found and admin else UNKNOWN
        if name == "alerts":
            return ON  # 204, no body
        return ON if isinstance(answer, dict) and answer.get("enabled") is True and not answer.get("paused") else OFF

    # changing (after the person's yes)
    def enable_dependabot(self, name: str) -> None:
        """Turn on Dependabot alerts or security updates: exactly `PUT repos/<repo>/vulnerability-alerts` or
        `.../automated-security-fixes`, with no body (review P8-S, change 4)."""
        self._run("PUT", f"repos/{self.slug}/{DEPENDABOT[name]}")
        self._repo = None

    def apply_ruleset(self, ruleset: dict[str, Any], kind: str = "ruleset") -> str:
        """Update the ruleset named `swerepo` (`kind` "ruleset") or `swerepo-release` ("ruleset-release"), or create
        it. Other rulesets are never touched, and a ruleset by another name is never sent."""
        problem = not_applicable(kind, ruleset)
        if problem:
            raise GitHubError(f"ruleset not sent: {problem}")
        existing = self.find_ruleset(RULESETS[kind][0])
        if existing is None:
            self._run("POST", f"repos/{self.slug}/rulesets", ruleset)
            self._rules = {}  # the branches' rules changed
            return "created"
        self._run("PUT", f"repos/{self.slug}/rulesets/{existing['id']}", ruleset)
        self._rules = {}
        return "updated"

    def enable_private_reporting(self) -> None:
        """Turn on private vulnerability reporting: exactly `PUT repos/<repo>/private-vulnerability-reporting`, with no
        body (review P9-D, change 5)."""
        self._run("PUT", f"repos/{self.slug}/private-vulnerability-reporting")

    def enable_security(self, key: str) -> None:
        """Turn on `secret_scanning` or `secret_scanning_push_protection`: `PATCH repos/<repo>` with that one setting
        and nothing else, never `advanced_security` (review P9-D, change 5; P9-D04)."""
        if key not in SECRET_SCANNING:
            raise GitHubError(f"{key}: not a setting SWERepo turns on")
        self._run("PATCH", f"repos/{self.slug}", {"security_and_analysis": {key: {"status": "enabled"}}})
        self._repo = None

    def codeql_setup(self) -> dict[str, Any]:
        """CodeQL's default setup: `state` and `languages` (GET only; 403 or 404 for someone who can't see it)."""
        answer = self.get(f"repos/{self.slug}/code-scanning/default-setup")
        return answer if isinstance(answer, dict) else {}

    def enable_codeql(self) -> None:
        """Turn on CodeQL's default setup: exactly `PATCH repos/<repo>/code-scanning/default-setup` with
        `{"state": "configured"}` (review P10-D, change D.3). GitHub answers 200 or 202 and finishes in a run of its
        own, so the state may still read `not-configured` for a while."""
        self._run("PATCH", f"repos/{self.slug}/code-scanning/default-setup", {"state": "configured"})

    def apply_settings(self, settings: dict[str, Any]) -> None:
        """Change the repository's merge settings, and only those."""
        problem = not_applicable("repo-settings", settings)
        if problem:
            raise GitHubError(f"merge settings not sent: {problem}")
        self._run("PATCH", f"repos/{self.slug}", settings)
        self._repo = None


_HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)")


def _status(stdout: str, stderr: str) -> int | None:
    """The HTTP status of a failed `gh api` call: GitHub's JSON `status`, else gh's `(HTTP nnn)` (review P8-K07)."""
    try:
        status = json.loads(stdout).get("status")
    except (json.JSONDecodeError, AttributeError):
        status = None
    if isinstance(status, (str, int)) and str(status).isdigit():
        return int(status)
    found = _HTTP_STATUS.findall(stderr or "")
    return int(found[-1]) if found else None


def _reason(stdout: str, stderr: str) -> str:
    """GitHub's message from a failed `gh api` call, on one line."""
    try:
        message = json.loads(stdout).get("message")
    except (json.JSONDecodeError, AttributeError):
        message = None
    text = message or stderr.strip().splitlines()[-1:] or ["failed"]
    return (text if isinstance(text, str) else text[0]).replace("\n", " ")[:200]


# --- comparing the live settings with the committed files ---------------------------------------------------


def ruleset_differences(committed: dict[str, Any], live: dict[str, Any]) -> list[str]:
    """What the live ruleset has differently from the committed one, by rule and field. Fields GitHub adds
    (ids, links, dates, parameters SWERepo doesn't set) are ignored."""
    found = [key for key in ("target", "enforcement") if committed.get(key) != live.get(key)]
    if _ref(committed) != _ref(live):
        found.append("branches")
    if (committed.get("bypass_actors") or []) != (live.get("bypass_actors") or []):
        found.append("bypass_actors")
    live_rules = {rule.get("type"): rule for rule in live.get("rules", [])}
    for rule in committed.get("rules", []):
        kind = rule.get("type")
        other = live_rules.pop(kind, None)
        if other is None:
            found.append(f"{kind} missing")
            continue
        for key, value in (rule.get("parameters") or {}).items():
            if _normal(key, value) != _normal(key, (other.get("parameters") or {}).get(key)):
                found.append(f"{kind}.{key}")
    found += [f"{kind} added" for kind in live_rules]
    return found


def _ref(ruleset: dict[str, Any]) -> tuple[list[str], list[str]]:
    ref = (ruleset.get("conditions") or {}).get("ref_name") or {}
    return sorted(ref.get("include", [])), sorted(ref.get("exclude", []))


def _normal(key: str, value: Any) -> Any:
    if key == "required_status_checks" and isinstance(value, list):
        return sorted(str(check.get("context")) for check in value if isinstance(check, dict))
    if isinstance(value, list):
        return sorted(map(str, value))
    return value


def settings_differences(committed: dict[str, Any], live: dict[str, Any]) -> list[str]:
    return [key for key, value in committed.items() if live.get(key) != value]
