"""Rebuilding what SWERepo rendered from a record's inputs (ADR-20261124-7afa points 3 and 10).

Every record keeps the inputs its render used: the values a plain template's placeholders took, or, for a file
built in code, the few settings it was built from. `rebuild` turns a template id and those inputs back into the
exact text, so `update` can three-way merge against it and `check` can compare with it. Callers trust a rebuild
only when its fingerprint equals the record's `rendered`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from swerepo import ci, github
from swerepo.render import Template, TemplateError, TemplateStore, parse_id


def used(template: Template, values: Mapping[str, Any]) -> dict[str, str]:
    """The values a plain template's render used: its placeholders, nothing more."""
    return {name: str(values[name]) for name in sorted(template.placeholders) if name in values}


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _listed(text: str) -> list[str]:
    return [part for part in text.split(",") if part]


def workflow_inputs(inputs: ci.Inputs) -> dict[str, str]:
    """`swerepo-ci.yml`'s inputs, as text."""
    projects = [{"folder": project.folder, **project.inputs} for project in inputs.projects]
    return {
        "default_branch": inputs.default_branch,
        "install": inputs.install,
        "python": ",".join(inputs.python),
        "lint": inputs.lint,
        "linters": ",".join(inputs.linters),
        "swerepo": inputs.swerepo,
        "seamspec": inputs.seamspec,
        "copilot_review": _flag(inputs.copilot_review),
        "projects": json.dumps(projects, sort_keys=True, separators=(",", ":")),
        **({"protected": ",".join(inputs.protected)} if inputs.protected else {}),
        # recorded only when on, so every earlier record and render stays as it was (review P10-D08 point 1)
        **({"copilot_advisory": "true"} if inputs.copilot_advisory else {}),
        # workflow@5's (ADR-20261207-7a95), likewise recorded only when set
        **({"root": "false"} if not inputs.root else {}),
        **({"typecheck": inputs.typecheck, "typecheck_pin": inputs.typecheck_pin} if inputs.typecheck else {}),
        **({"typecheck_advisory": "true"} if inputs.typecheck_advisory else {}),
        **({"typecheck_add": "true"} if inputs.typecheck_add else {}),
        **({"typecheck_args": inputs.typecheck_args} if inputs.typecheck_args else {}),
        **({"seamspec_project": inputs.seamspec_project} if inputs.seamspec_project else {}),
        # SeamSpec's vitest runner (ADR-20261226-1e88, change H.3), recorded only when it is on
        **({"seamspec_node": inputs.seamspec_node.line} if inputs.seamspec_node else {}),
        # workflow@6's (ADR-20261208-4d3b): a Go, Rust or Node root project, recorded only when there is one
        **(
            {"root_project": json.dumps(inputs.root_other.inputs, sort_keys=True, separators=(",", ":"))}
            if inputs.root_other is not None
            else {}
        ),
        # workflow@7's (ADR-20261223-8c26): the charts it checks and the tools' versions, only with charts
        **(
            {
                "charts": json.dumps([chart.line for chart in inputs.charts], separators=(",", ":")),
                **{tool: version for tool, version in inputs.chart_tools.items()},
            }
            if inputs.charts
            else {}
        ),
    }


def _true(inputs: Mapping[str, str], key: str) -> bool:
    value = inputs.get(key, "false")
    if value not in ("true", "false"):
        raise ValueError(f"{key} is true or false")
    return value == "true"


def workflow_from(inputs: Mapping[str, str]) -> ci.Inputs:
    projects = []
    for entry in json.loads(inputs["projects"]):
        project = ci.Project.from_inputs(str(entry["folder"]), entry)
        if project is None:
            raise ValueError("a project's inputs aren't ones standard 1 writes")
        projects.append(project)
    python = _listed(inputs["python"])
    root = inputs.get("root", "true")
    if root not in ("true", "false"):
        raise ValueError("root is true or false")
    other = None
    if "root_project" in inputs:  # a Go, Rust or Node root (ADR-20261208-4d3b, ADR-20261226-1e88)
        entry = json.loads(inputs["root_project"])
        other = ci.Project.from_inputs(".", entry) if isinstance(entry, dict) else None
        if other is None or other.stack == "python" or root != "true" or python or inputs["install"]:
            raise ValueError("a Go, Rust or Node root's inputs aren't ones standard 1 writes")
    elif root == "true" and not python:  # no Python version: there is no matrix to rebuild (PR #18 review)
        raise ValueError("a workflow's inputs name no Python version")
    if root == "true" and other is None and not ci.valid_install(inputs["install"]):
        raise ValueError("the root's install isn't one standard 1 writes")
    checker, pin = inputs.get("typecheck", ""), inputs.get("typecheck_pin", "")
    if checker and (checker not in ci.TYPECHECKERS or not ci.valid_pin(pin)):
        raise ValueError("a type checker is one of ty, pyright or mypy, with a version")
    args, project = inputs.get("typecheck_args", ""), inputs.get("seamspec_project", "")
    if args not in ("", ".") or (project and project not in [p.folder for p in projects]):
        raise ValueError("a workflow's inputs aren't ones standard 1 writes")
    lines = json.loads(inputs.get("charts", "[]"))
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise ValueError("a workflow's charts aren't ones standard 1 writes")
    charts = [ci.ChartCheck.from_line(line) for line in lines]
    tools = {tool: inputs[tool] for tool in ci.CHART_TOOLS} if charts else {}
    return ci.Inputs(
        inputs["default_branch"], inputs["install"], python, inputs["lint"],
        _listed(inputs["linters"]), inputs["swerepo"], inputs["seamspec"], projects,
        inputs["copilot_review"] == "true", _listed(inputs.get("protected", "")),
        inputs.get("copilot_advisory", "false") == "true", root == "true", checker, pin,
        _true(inputs, "typecheck_advisory"), _true(inputs, "typecheck_add"), args, project, other, charts, tools,
        ci.NodeInstall.from_line(inputs["seamspec_node"]) if "seamspec_node" in inputs else None,
    )  # fmt: skip


def settings_block_inputs(
    *, ruff: bool, pytest: bool, ruff_line_length: str | None, dropped_errors: bool = False
) -> dict[str, str]:
    """The pyproject.toml settings block's inputs, as text; `dropped_errors` recorded only when on, so every earlier
    record stays as it was."""
    inputs = {"ruff": _flag(ruff), "pytest": _flag(pytest), "ruff_line_length": ruff_line_length or ""}
    return {**inputs, "dropped_errors": "true"} if dropped_errors else inputs


def github_inputs(settings: github.Settings) -> dict[str, str]:
    """The ruleset's and the merge settings' inputs, as text."""
    return {
        "mode": settings.mode,
        "code_owner": settings.code_owner or "",
        "copilot_review": _flag(settings.copilot_review),
        "extra_checks": json.dumps(list(settings.extra_checks), separators=(",", ":")),  # names hold commas (P6-F05)
        "merge_methods": ",".join(settings.merge_methods),
        "delete_branch_on_merge": _flag(settings.delete_branch_on_merge),
        "squash_refs": json.dumps(list(settings.squash_refs), separators=(",", ":")),
        "merge_refs": json.dumps(list(settings.merge_refs), separators=(",", ":")),
        "review_on_push": _flag(settings.review_on_push),
        # recorded only when on, so every earlier record stays as it was (review P10-D08)
        **({"copilot_advisory": "true"} if settings.copilot_advisory else {}),
        **({"ci_ok": "false"} if not settings.ci_ok else {}),  # likewise: recorded only without swerepo-ci.yml
    }


def _checks(text: str) -> list[str]:
    """Extra required checks: a JSON list; a plain comma-separated list as recorded before P6-F05."""
    if not text.startswith("["):
        return _listed(text)
    found = json.loads(text)
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found):
        raise ValueError("extra_checks isn't a list of names")
    return found


def _github_from(inputs: Mapping[str, str]) -> github.Settings:
    # recorded before review P8-R (change 2): absent, and `@1` builds `true` whatever it is (P8-R04)
    delete = inputs.get("delete_branch_on_merge", "false")
    if delete not in ("true", "false"):
        raise ValueError("delete_branch_on_merge is true or false")
    # recorded before Phase 9: absent, and every builder of the time protects the default branch alone
    squash, merge = (_refs(inputs.get(key), default) for key, default in (("squash_refs", [github.DEFAULT_REF]),
                                                                       ("merge_refs", [])))  # fmt: skip
    push = inputs.get("review_on_push", "false")
    if push not in ("true", "false"):
        raise ValueError("review_on_push is true or false")
    advisory = inputs.get("copilot_advisory", "false")  # recorded before Phase 10: absent, never advisory
    if advisory not in ("true", "false"):
        raise ValueError("copilot_advisory is true or false")
    ci_ok = inputs.get("ci_ok", "true")  # recorded before the services trial: absent, ci-ok required
    if ci_ok not in ("true", "false"):
        raise ValueError("ci_ok is true or false")
    return github.Settings(
        inputs["mode"], inputs["code_owner"] or None, inputs["copilot_review"] == "true",
        tuple(_checks(inputs["extra_checks"])), tuple(_listed(inputs["merge_methods"])), delete == "true",
        tuple(squash), tuple(merge), push == "true", advisory == "true", ci_ok == "true",
    )  # fmt: skip


def _refs(text: str | None, default: list[str]) -> list[str]:
    if text is None:
        return default
    found = json.loads(text)
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found):
        raise ValueError("a ruleset's branches aren't a list of refs")
    return found


def dependabot_inputs(folders: dict[str, list[str]], *, every: bool = False, npm: bool = False) -> dict[str, str]:
    """`github/dependabot@3`'s inputs: each Python ecosystem's folders, as JSON lists (review P10-D13); `every`, @4's:
    Go's and Rust's too (ADR-20261208-4d3b); `npm`, @5's: all of them (ADR-20261226-1e88)."""
    names = github.ALL_ECOSYSTEMS if npm else github.ECOSYSTEMS if every else github.PYTHON_ECOSYSTEMS
    return {name: json.dumps(folders.get(name) or [], separators=(",", ":")) for name in names}


def dependabot_from(inputs: Mapping[str, str]) -> dict[str, list[str]]:
    """The folders from @3's to @5's inputs: only Python's must be there, so older records read as before."""
    folders = {}
    for name in github.ALL_ECOSYSTEMS:
        if name not in github.PYTHON_ECOSYSTEMS and name not in inputs:
            continue
        found = json.loads(inputs[name])
        if not isinstance(found, list) or not all(isinstance(f, str) and f.startswith("/") for f in found):
            raise ValueError(f"{name}: not a list of folders")
        folders[name] = found
    return folders


def rebuild(store: TemplateStore, template_id: str, inputs: Mapping[str, str]) -> str | None:
    """The text `template_id` renders from `inputs`, or None when it can't be rebuilt: an unknown template or
    builder, or inputs it doesn't take. A block's content for a block, the whole file for a file."""
    try:
        component, name, version = parse_id(template_id)
        family = f"{component}/{name}"
        if family == ci.WORKFLOW:
            return ci.render_workflow(store, workflow_from(inputs), version)[1]
        if family == ci.PYPROJECT:
            strict = _true(inputs, "dropped_errors")
            if version != ci.settings_version(strict):
                return None
            block = ci.settings_block(
                store, ruff=inputs["ruff"] == "true", pytest=inputs["pytest"] == "true",
                ruff_line_length=inputs["ruff_line_length"] or None, dropped_errors=strict,
            )  # fmt: skip
            return block[1] if block else None
        if github.is_builder(template_id):
            return github.render(name, _github_from(inputs), template_id)[1]
        if template_id == github.DEPENDABOT_V3:
            return github.dependabot_v3(dependabot_from(inputs))
        if template_id == github.DEPENDABOT_V4:
            return github.dependabot_v4(dependabot_from(inputs))
        if template_id == github.DEPENDABOT_V5:
            return github.dependabot_v5(dependabot_from(inputs))
        return store.get(template_id).render(inputs)
    except (TemplateError, KeyError, ValueError, TypeError):
        return None
