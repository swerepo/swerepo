"""Write `tests/released/<version>.json`: the fingerprints of every render put together in code, for a fixed set of
inputs that covers each branch (ADR-20261124-41e9 rule 2). The release PR runs it once:

    uv run python tools/released_snapshot.py

A locked rule then checks that today's code still produces each fingerprint, and that a released SWERepo has its
snapshot. This repository's own tool: `tools/` never ships in the package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import swerepo
from swerepo import ci, github, node, rebuild
from swerepo.render import TemplateStore

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tests" / "released"
PROJECT = ci.Project("services/api", "uv sync --locked", ["3.12", "3.13", "3.14"], "ruff")
KEPT_PROJECT = ci.Project("tools/cli", "uv sync", ["3.13", "3.14"], "kept", ["black", "flake8"])
# Phase 11 (ADR-20261207-7a95): each package manager, and a project's type check (added, with mypy's `.`)
POETRY_INSTALL = f"uv venv && uvx poetry@{ci.POETRY_PIN} install"
PIP_INSTALL = "uv venv && uv pip install -r requirements.txt && uv pip install ruff==0.17.6 pytest==9.2.0"
POETRY_PROJECT = ci.Project("services/web", POETRY_INSTALL, ["3.12", "3.13"], "ruff")
PIP_PROJECT = ci.Project("tools/etl", PIP_INSTALL, ["3.12"], "gradual", typecheck_add=True)
PIP_EDITABLE = ci.Project("tools/etl", "uv venv && uv pip install -r requirements.txt && uv pip install -e . && "
                          "uv pip install ruff==0.17.6 pytest==9.2.0", ["3.12"], "ruff")  # fmt: skip
TYPED_PROJECT = ci.Project("services/api", "uv sync --locked", ["3.12", "3.13", "3.14"], "ruff", typecheck_add=True,
                           typecheck_args=".")  # fmt: skip
# Phase 12 (ADR-20261208-4d3b): Go and Rust, strict and gradual, at the root and listed, a Cargo workspace's member
GO_ROOT = ci.Project(".", "", [], "strict", stack="go", locked=True)
GO_SERVICE = ci.Project("services/go-api", "", [], "gradual", stack="go")
RUST_ROOT = ci.Project(".", "", [], "strict", stack="rust", msrv="1.80", locked=True, exclude=["billing"],
                       fmt_packages=["api", "core"])  # fmt: skip
RUST_MEMBER = ci.Project("services/billing", "", [], "strict", stack="rust", locked=True, crate="billing",
                         cargo_root=".")  # fmt: skip
RUST_CLI = ci.Project("cli", "", [], "gradual", stack="rust", msrv="1.75", toolchain_file=True)


def _node(folder: str, lint: str = "strict", **values) -> ci.Project:
    return ci.Project(folder, "", [], lint, stack="node", **values)


# Phase 14 (ADR-20261226-1e88): npm with its own scripts, pnpm with its own tools, no lock file with a pinned biome on
# the changed files and types as advice, a workspace's listed members, and a workspace whose other members are checked
NODE_ROOT = _node(".", manager="npm", node=["22", "24"], lock="package-lock.json",
                  checks=["script:test", "script:lint", "script:format:check", "script:typecheck"])  # fmt: skip
PNPM_ROOT = _node(".", manager="pnpm", node_file=".nvmrc", lock="pnpm-lock.yaml",
                  checks=["tool:vitest", "tool:eslint", "tool:prettier", "tool:tsc-build"])  # fmt: skip
NODE_GRADUAL = _node("web", "gradual", manager="npm", node=["24"], checks=["tool:jest", node.PINNED_BIOME, "tool:tsc"])
NODE_MEMBER = _node("apps/web", manager="pnpm", node=["24"], lock="pnpm-lock.yaml", workspace=".",
                    builds=["packages/common"],
                    checks=["script:test", "tool:biome-lint", "tool:biome-format"])  # fmt: skip
NODE_REST = _node(".", "gradual", manager="pnpm", node=["24"], lock="pnpm-lock.yaml", builds=["packages/common"],
                  members=["packages/common script:test script:lint tool:tsc",
                           f"packages/ui {node.PINNED_BIOME}"])  # fmt: skip
NODE_EVERY = _node("shop", manager="npm", node=["22", ">=24.0.0 <24.5.0"], lock="package-lock.json",
                   checks=["members:test", "members:lint", "tool:tsc-build-writes"])  # fmt: skip


def _chart_tools(helm: str) -> dict[str, str]:
    return {tool: ci.chart_tool(tool, major=helm) for tool in ci.CHART_TOOLS}


def _workflows() -> list[ci.Inputs]:
    """One base case, then each branch of the workflow changed on its own, then all of them together."""
    base = ci.Inputs("main", "uv sync --locked", ["3.11", "3.12", "3.13", "3.14"], "ruff")
    return [
        base,
        ci.Inputs("develop", "uv sync", ["3.13"], "ruff"),
        ci.Inputs("main", "uv sync --locked", base.python, "kept", ["black", "isort", "flake8", "pylint"]),
        ci.Inputs("main", "uv sync --locked", base.python, "gradual"),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", swerepo="uvx swerepo==0.1.0"),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", seamspec="0.2.0"),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", projects=[PROJECT, KEPT_PROJECT]),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", copilot_review=True),
        ci.Inputs("main", "uv sync", base.python, "gradual", swerepo="uvx swerepo==0.1.0", projects=[PROJECT],
                  copilot_review=True),
        # Phase 9: protected branches, without and with the Copilot wait, and names YAML would misread (PR #38 review)
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", protected=["develop", "release"]),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", copilot_review=True,
                  protected=["develop", "release/1.0", "on", "2026"]),
        # Phase 10: Copilot's review advisory (review P10-D, change E)
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", copilot_review=True, copilot_advisory=True,
                  protected=["develop", "release"]),
        # Phase 11 (ADR-20261207-7a95): a Poetry root and a pip root (change B), no root project with each manager
        # listed and the locked rules' project (change A), and the type check, required and advisory (change C)
        ci.Inputs("main", POETRY_INSTALL, base.python, "ruff"),
        ci.Inputs("main", PIP_INSTALL, ["3.12", "3.13"], "ruff"),
        ci.Inputs("main", "", ["3.12", "3.13", "3.14"], "ruff", projects=[PROJECT, POETRY_PROJECT, PIP_PROJECT],
                  root=False),
        ci.Inputs("main", "", ["3.12", "3.13", "3.14"], "ruff", swerepo="uvx swerepo==0.4.0",
                  projects=[TYPED_PROJECT, POETRY_PROJECT], root=False, typecheck="mypy",
                  typecheck_pin=ci.TOOL_PINS["mypy"], seamspec_project="services/web"),
        # the locked rules' project installed by uv, and by pip with its requirements and `-e .` (PR #47 review)
        ci.Inputs("main", "", ["3.12", "3.13"], "ruff", projects=[PROJECT, PIP_EDITABLE], root=False,
                  seamspec_project="services/api"),
        ci.Inputs("main", "", ["3.12", "3.13"], "ruff", projects=[PROJECT, PIP_EDITABLE], root=False,
                  seamspec_project="tools/etl"),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", typecheck="ty", typecheck_pin=ci.TOOL_PINS["ty"],
                  typecheck_add=True),
        ci.Inputs("main", POETRY_INSTALL, base.python, "ruff", typecheck="pyright",
                  typecheck_pin=ci.TOOL_PINS["pyright"], typecheck_advisory=True, typecheck_add=True,
                  projects=[PIP_PROJECT], protected=["develop"]),
        # Phase 12: a Go root, a Rust workspace root with a listed member, and no root with Rust, Go and Python
        ci.Inputs("main", "", [], "strict", root_other=GO_ROOT),
        ci.Inputs("main", "", [], "strict", projects=[RUST_MEMBER], root_other=RUST_ROOT, copilot_review=True),
        ci.Inputs("main", "", [], "ruff", swerepo="uvx swerepo==0.5.0", projects=[RUST_CLI, GO_SERVICE, PROJECT],
                  root=False, typecheck="ty", typecheck_pin=ci.TOOL_PINS["ty"], protected=["develop"]),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", projects=[GO_SERVICE]),
        # Phase 13 (ADR-20261223-8c26): the charts job, for a root's own chart, and for services' charts with a
        # scheduled job, a chart that only warns, a values file kept elsewhere, and Helm 3
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", charts=[ci.ChartCheck("chart", "service", True)],
                  chart_tools=_chart_tools("4")),
        ci.Inputs("main", "", [], "ruff", projects=[PROJECT, GO_SERVICE], root=False, copilot_review=True,
                  charts=[ci.ChartCheck("services/api/chart", "service", True, ("deploy/env/prod.yaml",)),
                          ci.ChartCheck("charts/go-api", "cron", False)], chart_tools=_chart_tools("3")),
        # Phase 14: a Node root with npm and with pnpm, SeamSpec's vitest runner beside each, a workspace with a listed
        # member, Node services beside the other languages, and one beside a Python root with a chart
        ci.Inputs("main", "", [], "strict", root_other=NODE_ROOT,
                  seamspec_node=ci.NodeInstall("npm", "24", "package-lock.json")),
        ci.Inputs("main", "", [], "strict", root_other=PNPM_ROOT,
                  seamspec_node=ci.NodeInstall("pnpm", ".nvmrc", "pnpm-lock.yaml")),
        ci.Inputs("main", "", [], "gradual", projects=[NODE_MEMBER], root_other=NODE_REST),
        ci.Inputs("main", "", [], "ruff", swerepo="uvx swerepo==0.7.0", projects=[NODE_GRADUAL, NODE_EVERY, GO_SERVICE,
                  PROJECT], root=False, copilot_review=True, protected=["develop"]),
        ci.Inputs("main", "uv sync --locked", base.python, "ruff", projects=[NODE_GRADUAL],
                  charts=[ci.ChartCheck("web/chart", "service", True)], chart_tools=_chart_tools("4")),
    ]  # fmt: skip


def _settings() -> list[github.Settings]:
    return [
        github.Settings(mode, owner, copilot)
        for mode in ("solo", "team")
        for owner in (None, "@owner", "@org/team")
        for copilot in (True, False)
    ] + [
        github.Settings("team", "@owner", True, ("lint (web)", "test, macOS"), ("squash", "merge")),
        github.Settings("solo", None, False, (), ("merge", "rebase")),  # no squash, and rebase (review P8-F03)
        github.Settings("solo", "@owner", True, delete_branch_on_merge=True),  # branches deleted (review P8-R04)
        # Phase 9: an integration branch, release branches, Copilot on every push (PR #38 review)
        github.Settings("team", "@owner", True, merge_methods=("squash", "merge"), review_on_push=True,
                        squash_refs=(github.DEFAULT_REF, "refs/heads/develop"), merge_refs=("refs/heads/release",)),
        github.Settings("solo", None, True, review_on_push=True, squash_refs=("refs/heads/develop",),
                        merge_refs=(github.DEFAULT_REF, "refs/heads/release/1.0")),  # GitFlow's develop,main
        github.Settings("team", "@org/team", False, squash_refs=(github.DEFAULT_REF, "refs/heads/develop")),
        # Phase 10: Copilot's review advisory, solo and with release branches (review P10-D08)
        github.Settings("solo", "@owner", True, copilot_advisory=True),
        github.Settings("team", "@org/team", True, merge_methods=("squash", "merge"), copilot_advisory=True,
                        squash_refs=(github.DEFAULT_REF, "refs/heads/develop"), merge_refs=("refs/heads/release",)),
        # the services trial: no swerepo-ci.yml, so no ci-ok; alone, and beside a check of the person's own, with
        # release branches (ADR-20261206-408d, review P10-T06)
        github.Settings("solo", "@owner", True, ci_ok=False),
        github.Settings("team", "@org/team", True, ("cargo-test",), ("squash", "merge"), ci_ok=False,
                        squash_refs=(github.DEFAULT_REF, "refs/heads/develop"), merge_refs=("refs/heads/release",)),
    ]  # fmt: skip


def _inputs(template_id: str) -> list[dict[str, str]]:
    """The input sets one template id is rendered with."""
    if template_id.startswith(ci.WORKFLOW + "@"):
        return [rebuild.workflow_inputs(inputs) for inputs in _workflows()]
    if template_id.startswith(ci.PYPROJECT + "@"):
        return [
            rebuild.settings_block_inputs(ruff=ruff, pytest=pytest, ruff_line_length=length, dropped_errors=strict)
            for ruff in (True, False)
            for pytest in (True, False)
            for length in ((None, "100") if ruff else (None,))  # a line length is ruff's setting
            for strict in ((False, True) if ruff else (False,))  # @2: a project SWERepo started (ADR-20261223-8c26)
            if ruff or pytest  # neither: no block at all
        ]
    if template_id == github.DEPENDABOT_V3:  # one ecosystem or both, one folder or several (review P10-D13)
        return [rebuild.dependabot_inputs(folders) for folders in _dependabot()]
    if template_id == github.DEPENDABOT_V4:  # Go and Rust, alone and beside Python (ADR-20261208-4d3b)
        return [rebuild.dependabot_inputs(folders, every=True) for folders in _dependabot_v4()]
    if template_id == github.DEPENDABOT_V5:  # npm and pnpm, alone and beside the others (ADR-20261226-1e88)
        return [rebuild.dependabot_inputs(folders, npm=True) for folders in _dependabot_v5()]
    return [rebuild.github_inputs(settings) for settings in _settings()]


def _dependabot() -> list[dict[str, list[str]]]:
    return [
        {"uv": ["/", "/services/orders"]},
        {"uv": ["/services/orders", "/services/payments"]},
        {"pip": ["/services/legacy"]},
        {"uv": ["/"], "pip": ["/services/legacy"]},
        {},  # no Python files anywhere: GitHub Actions only
    ]


def _dependabot_v4() -> list[dict[str, list[str]]]:
    return [
        {"gomod": ["/"]},
        {"cargo": ["/"]},
        {"uv": ["/"], "cargo": ["/"]},
        {"gomod": ["/services/api"], "cargo": ["/cli"]},
        {"uv": ["/", "/services/orders"], "pip": ["/services/legacy"], "gomod": ["/services/api", "/services/web"]},
    ]


def _dependabot_v5() -> list[dict[str, list[str]]]:
    return [
        {"npm": ["/"]},
        {"npm": ["/", "/web"]},
        {"uv": ["/services/forecast"], "gomod": ["/services/api"], "cargo": ["/cli"], "npm": ["/apps/web"]},
    ]


def assembled_ids(store: TemplateStore) -> list[str]:
    """Template ids whose render is put together in code: the `github` builders, every `ci/workflow` and
    `ci/pyproject` version."""
    ids = set(github.BUILDERS) | {github.DEPENDABOT_V3, github.DEPENDABOT_V4, github.DEPENDABOT_V5}
    for family in (ci.WORKFLOW, ci.PYPROJECT):
        component, name = family.split("/")
        ids |= {f"{family}@{v}" for v in store.versions(component, name)}
    return sorted(ids)


def snapshot(version: str, store: TemplateStore | None = None) -> dict:
    store = store or TemplateStore()
    renders = []
    for template_id in assembled_ids(store):
        for inputs in _inputs(template_id):
            text = rebuild.rebuild(store, template_id, inputs)
            if text is None:
                continue  # inputs this version doesn't take
            # every input set is kept, also when it renders what another does: which inputs leave the render
            # unchanged is part of what was released (a code owner in solo mode, Copilot off; review P8-F03)
            fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
            renders.append({"template": template_id, "inputs": inputs, "fingerprint": fingerprint})
    return {"version": version, "renders": renders}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", default=swerepo.__version__, help="the release (default: this SWERepo's)")
    args = parser.parse_args(argv)
    if not ci.released(args.version):
        print(f"{args.version} isn't a release: a snapshot is written for a released version only", file=sys.stderr)
        return 2
    path = FOLDER / f"{args.version}.json"
    if path.exists():
        print(f"{path.relative_to(ROOT)} exists: a released snapshot never changes", file=sys.stderr)
        return 1
    FOLDER.mkdir(parents=True, exist_ok=True)
    data = snapshot(args.version)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {path.relative_to(ROOT)}: {len(data['renders'])} renders.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
