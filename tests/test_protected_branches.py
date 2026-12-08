"""Phase 9 (review P9-D; ADR-20261203-f409): protected `develop` and `release` branches, Copilot on every push, Copilot
detection and the security settings through the API. GitHub is a fake `gh` that answers per ref (`?ref=develop`), so
each branch can be ready or not on its own."""

import base64
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import branches, ci, github, rebuild
from swerepo import init as init_module
from swerepo.check import run_check
from swerepo.cli import app
from swerepo.init import apply, apply_github, make_plan

SLUG = "acme/app"
FAKE = """#!{python}
import json, os, sys
args = sys.argv[1:]
folder = os.environ["FAKE_GH_DIR"]
body = sys.stdin.read() if "--input" in args else None
with open(os.path.join(folder, "calls.jsonl"), "a") as log:
    log.write(json.dumps({{"args": args, "body": body}}) + "\\n")
responses = json.load(open(os.path.join(folder, "responses.json")))
if args[:2] == ["auth", "status"]:
    sys.exit(0)
if args[:2] == ["api", "graphql"]:
    key = "graphql"
else:
    method = args[args.index("-X") + 1] if "-X" in args else "GET"
    path = [a for i, a in enumerate(args) if i > 0 and not a.startswith("-") and args[i - 1] not in ("-X", "-H")][0]
    key = method + " " + path  # the query string first: the workflow answers per ref
    if key not in responses:
        key = method + " " + path.split("?")[0]
if key not in responses:
    print(json.dumps({{"message": "Not Found"}}))
    sys.stderr.write("gh: Not Found (HTTP 404)\\n")
    sys.exit(1)
answer = responses[key]
if isinstance(answer, dict) and "$status" in answer:
    print(json.dumps({{"message": answer["message"], "status": str(answer["$status"])}}))
    sys.stderr.write("gh: " + answer["message"] + " (HTTP " + str(answer["$status"]) + ")\\n")
    sys.exit(1)
print(json.dumps(answer))
"""
CI = "name: swerepo-ci\non: [push]\njobs:\n  ci-ok:\n    runs-on: ubuntu-latest\n    steps: []\n"


class Hub:
    """A fake GitHub for acme/app, default branch `main`."""

    def __init__(self, tmp_path: Path, monkeypatch, *, ready: tuple[str, ...] = (), owner: str = "User") -> None:
        self.folder = tmp_path / "fake"
        self.folder.mkdir()
        (self.folder / "gh").write_text(FAKE.format(python=sys.executable))
        (self.folder / "gh").chmod((self.folder / "gh").stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("PATH", f"{self.folder}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_GH_DIR", str(self.folder))
        self.responses: dict = {
            f"GET repos/{SLUG}": {
                "owner": {"login": "dev", "type": owner},
                "default_branch": "main",
                "private": False,
                "permissions": {"admin": False},
            },  # fmt: skip
            f"GET repos/{SLUG}/rulesets": [],
            f"GET repos/{SLUG}/dependency-graph/sbom": {"sbom": {}},
            f"GET repos/{SLUG}/vulnerability-alerts": None,
            f"GET repos/{SLUG}/automated-security-fixes": {"enabled": True, "paused": False},
            f"POST repos/{SLUG}/rulesets": {"id": 9},
            f"PATCH repos/{SLUG}": {},
            f"PUT repos/{SLUG}/private-vulnerability-reporting": None,
        }
        for branch in ready:
            self.ready(branch)
        self.save()

    def ready(self, branch: str) -> None:
        content = base64.b64encode(CI.encode()).decode()
        key = f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref={branch}"
        self.responses[key] = {"type": "file", "encoding": "base64", "content": content}
        self.save()

    def set(self, key: str, value) -> None:
        self.responses[key] = value
        self.save()

    def save(self) -> None:
        (self.folder / "responses.json").write_text(json.dumps(self.responses))

    def calls(self) -> list[dict]:
        log = self.folder / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def sent(self) -> list[tuple[str, str, dict | None]]:
        """(method, path, body) of every call that isn't a GET or a GraphQL query."""
        found = []
        for call in self.calls():
            args = call["args"]
            if args[:1] != ["api"] or args[1:2] == ["graphql"] or "-X" not in args:
                continue
            method = args[args.index("-X") + 1]
            if method != "GET":
                path = args[args.index("-X") + 2]
                found.append((method, path, json.loads(call["body"]) if call["body"] else None))
        return found


def _repo(tmp_path: Path) -> Path:
    root = make(tmp_path / "app", {"pyproject.toml": '[project]\nname = "app"\nrequires-python = ">=3.12"\n'})
    git_init(root)
    git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    commit(root, "first")
    return root


def _state(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text())


# --- the branches' roles -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "integration", "squash", "merge"),
    [
        ([], "main", ("main",), ()),
        (["develop", "release"], "develop", ("main", "develop"), ("release",)),
        (["main", "release"], "main", ("main",), ("release",)),
        (["develop"], "develop", ("main", "develop"), ()),
        (["develop", "main"], "develop", ("develop",), ("main",)),  # GitFlow: merge commits into the default branch
        (["staging", "release", "hotfix"], "staging", ("main", "staging"), ("release", "hotfix")),
    ],
)
def test_the_first_name_is_the_integration_branch_and_the_others_are_release_branches(
    given, integration, squash, merge
):
    roles = branches.roles("main", given)
    assert (roles.integration, roles.squash, roles.merge) == (integration, squash, merge)
    assert len(set(roles.protected)) == len(roles.protected) and "main" in roles.protected


@pytest.mark.parametrize(
    ("names", "problem"),
    [
        (["develop", ""], "empty"),
        (["develop", "develop"], "named twice"),
        (["swerepo-setup"], "init writes on"),
        (["dev elop"], "plain"),
        (["../x"], "plain"),
    ],
)
def test_protected_branches_that_cant_be_used_are_refused(names, problem):
    assert problem in (branches.protected_problem(names) or "")


@pytest.mark.parametrize("given", ["develop,develop", "swerepo-setup", "develop,,release", "none,develop"])
def test_init_refuses_them_as_wrong_usage(tmp_path: Path, given: str):
    root = _repo(tmp_path)
    result = CliRunner().invoke(app, ["init", "--only", "github", "--protected-branches", given, "--dry-run",
                                      "--path", str(root)])  # fmt: skip
    assert result.exit_code == 2 and "--protected-branches" in result.output


def test_without_protected_branches_the_agents_words_are_v0_1s():
    words = branches.wording("main")
    v0_1 = "Never push to the default branch: one branch and one pull request per piece of work."
    assert words["branch_rule"] == v0_1
    named = branches.wording("main", ["develop", "release"])
    assert "`main`, `develop` or `release`" in named["branch_rule"] and named["pr_base"] == "develop"


# --- the rulesets ------------------------------------------------------------------------------------------------


def _settings(**changes) -> github.Settings:
    base = {"mode": "team", "code_owner": "@dev", "squash_refs": ("~DEFAULT_BRANCH", "refs/heads/develop"),
            "merge_refs": ("refs/heads/release",), "merge_methods": ("squash", "merge")}  # fmt: skip
    return github.Settings(**{**base, **changes})


def _rule(ruleset: dict, kind: str) -> dict:
    return next(r for r in ruleset["rules"] if r["type"] == kind)


def _without_methods(ruleset: dict) -> list[dict]:
    return [{**r, "parameters": {k: v for k, v in (r.get("parameters") or {}).items() if k != "allowed_merge_methods"}}
            for r in ruleset["rules"]]  # fmt: skip


def test_swerepo_squashes_and_swerepo_release_takes_merge_commits_with_the_same_rules_otherwise():
    squash = github.BUILDERS["github/ruleset@2"](_settings())
    merge = github.BUILDERS["github/ruleset-release@1"](_settings())
    assert squash["name"] == "swerepo" and merge["name"] == "swerepo-release"
    assert squash["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH", "refs/heads/develop"]
    assert merge["conditions"]["ref_name"]["include"] == ["refs/heads/release"]
    assert _rule(squash, "pull_request")["parameters"]["allowed_merge_methods"] == ["squash"]
    assert _rule(merge, "pull_request")["parameters"]["allowed_merge_methods"] == ["merge"]
    assert _without_methods(squash) == _without_methods(merge)
    assert github.overlap(squash, merge, "main") == []
    settings = json.loads(github.render("repo-settings", _settings())[1])
    assert settings["allow_merge_commit"] is True and settings["allow_squash_merge"] is True


def test_ruleset_2_is_ruleset_1_without_protected_branches_or_review_on_push():
    plain = github.Settings("solo", "@dev")
    assert github.BUILDERS["github/ruleset@1"](plain) == github.BUILDERS["github/ruleset@2"](plain)
    on = github.BUILDERS["github/ruleset@2"](github.Settings("team", "@dev", review_on_push=True))
    assert _rule(on, "copilot_code_review")["parameters"]["review_on_push"] is True


def test_the_default_branch_in_both_rulesets_is_caught_however_it_is_written():
    squash = {"conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"]}}}
    merge = {"conditions": {"ref_name": {"include": ["refs/heads/main", "refs/heads/release"]}}}
    assert github.overlap(squash, merge, "main") == ["main"]


def test_new_records_round_trip_through_the_rebuild():
    settings = _settings(review_on_push=True)
    inputs = rebuild.github_inputs(settings)
    for builder in ("github/ruleset@2", "github/ruleset-release@1"):
        kind = builder.split("/")[1].split("@")[0]
        assert rebuild.rebuild(None, builder, inputs) == github.render(kind, settings, builder)[1]


# --- init with protected branches --------------------------------------------------------------------------------


def test_init_writes_both_rulesets_and_every_workflow_runs_on_the_protected_branches(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    plan = make_plan(root, hosts=[], protected_branches=["develop", "release"], mode="team", code_owner="@dev",
                     copilot_review=True)  # fmt: skip
    apply(plan, root)
    ruleset = json.loads((root / github.RULESET_FILE).read_text())
    release = json.loads((root / github.RELEASE_RULESET_FILE).read_text())
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH", "refs/heads/develop"]
    assert release["conditions"]["ref_name"]["include"] == ["refs/heads/release"]
    assert _rule(ruleset, "copilot_code_review")["parameters"]["review_on_push"] is True  # team mode
    workflow = (root / ".github/workflows/swerepo-ci.yml").read_text()
    assert "branches: [main, develop, release]" in workflow
    assert 'PROTECTED: "develop release"' in workflow
    agents = (root / "AGENTS.md").read_text()
    assert "`main`, `develop` or `release`" in agents
    assert "swerepo check --base develop" in (root / "docs/agents/prepare-pr.md").read_text()
    recorded = _state(root)["github"]
    assert recorded["protected_branches"] == ["develop", "release"] and recorded["copilot_review_on_push"] is True
    assert plan.integration_branch == "develop" and plan.protected == ["main", "develop", "release"]
    assert not make_plan(root, hosts=[]).changes  # a second run, with the recorded branches, writes nothing


def test_solo_mode_leaves_review_on_push_off_and_the_flag_turns_it_on(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    apply(make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True), root)
    ruleset = json.loads((root / github.RULESET_FILE).read_text())
    assert _rule(ruleset, "copilot_code_review")["parameters"]["review_on_push"] is False
    apply(make_plan(root, only=["github"], hosts=[], copilot_review_on_push=True), root)
    ruleset = json.loads((root / github.RULESET_FILE).read_text())
    assert _rule(ruleset, "copilot_code_review")["parameters"]["review_on_push"] is True
    assert _state(root)["github"]["copilot_review_on_push"] is True


def test_review_on_push_is_adopted_from_the_live_rules_when_the_ruleset_is_first_written(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    rule = {"type": "copilot_code_review", "ruleset_source_type": "Organization", "ruleset_id": 3,
            "parameters": {"review_on_push": True, "review_draft_pull_requests": False}}  # fmt: skip
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [rule])
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev")
    apply(plan, root)
    ruleset = json.loads((root / github.RULESET_FILE).read_text())
    assert _rule(ruleset, "copilot_code_review")["parameters"]["review_on_push"] is True


def test_a_ruleset_is_sent_with_only_its_ready_branches_and_waits_while_none_is(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("develop",))  # the setup pull request merged into develop
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     protected_branches=["develop", "release"], apply_github=True)  # fmt: skip
    apply(plan, root)
    assert "ruleset" in plan.github_apply and "ruleset-release" not in plan.github_apply
    assert plan.github_apply["ruleset"]["conditions"]["ref_name"]["include"] == ["refs/heads/develop"]
    assert plan.github_wait_release
    apply_github(plan, root, ["ruleset", "settings"])
    sent = hub.sent()
    assert [(m, p) for m, p, _ in sent] == [("POST", f"repos/{SLUG}/rulesets"), ("PATCH", f"repos/{SLUG}")]
    assert sent[0][2]["conditions"]["ref_name"]["include"] == ["refs/heads/develop"]
    assert sent[1][2]["allow_merge_commit"] is True


def test_the_release_ruleset_goes_once_release_is_ready(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("develop", "release"))
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     protected_branches=["develop", "release"], apply_github=True)  # fmt: skip
    apply(plan, root)
    apply_github(plan, root, ["ruleset-release"])
    (method, path, body), *rest = hub.sent()
    assert (method, path, rest) == ("POST", f"repos/{SLUG}/rulesets", [])
    assert body["name"] == "swerepo-release"
    assert _rule(body, "pull_request")["parameters"]["allowed_merge_methods"] == ["merge"]


def test_a_release_ruleset_naming_a_swerepo_branch_is_never_applied(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch, ready=("main", "develop", "release"))
    options = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev", "copilot_review": True}
    apply(make_plan(root, **options, protected_branches=["develop", "release"]), root)
    path = root / github.RELEASE_RULESET_FILE
    edited = json.loads(path.read_text())
    edited["conditions"]["ref_name"]["include"].append("refs/heads/develop")
    path.write_text(json.dumps(edited, indent=2) + "\n")
    plan = make_plan(root, **options, apply_github=True)
    assert "ruleset-release" not in plan.github_apply


OPTIONS = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev", "copilot_review": True}


def _live(hub: Hub, root: Path, path: str = github.RULESET_FILE, ruleset_id: int = 7) -> dict:
    """GitHub's live ruleset as the committed file, active: what an earlier --apply-github left."""
    live = {**json.loads((root / path).read_text()), "id": ruleset_id, "enforcement": "active"}
    listed = hub.responses[f"GET repos/{SLUG}/rulesets"]
    hub.set(f"GET repos/{SLUG}/rulesets", [*listed, {"id": ruleset_id, "name": live["name"]}])
    hub.set(f"GET repos/{SLUG}/rulesets/{ruleset_id}", live)
    return live


def _findings(root: Path) -> list:
    return run_check(root, only=["github"], read_github=True).findings


def _protected_on_github(tmp_path: Path, monkeypatch) -> tuple[Path, Hub]:
    """main and develop both protected on GitHub by the live `swerepo` ruleset, develop's swerepo-ci.yml ready."""
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main", "develop"))
    apply(make_plan(root, **OPTIONS, protected_branches=["develop"]), root)
    _live(hub, root)
    return root, hub


def test_a_branch_whose_state_cant_be_read_holds_the_ruleset_and_never_blocks_check(tmp_path: Path, monkeypatch):
    # review P9-F01: a 502 on main's swerepo-ci.yml, develop ready: main is never cut from the live ruleset
    root, hub = _protected_on_github(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref=main", {"$status": 502, "message": "x"})
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert "ruleset" not in plan.github_apply and "main" in plan.github_wait
    found = [f for f in _findings(root) if f.item.startswith("github.ruleset") and f.item != "github.ruleset-release"]
    assert any(f.status == "unknown" and "main" in f.message for f in found)
    assert not any(f.blocking for f in found), [f.message for f in found]


def test_a_protected_branch_that_lost_ci_ok_stays_protected_and_check_says_it_cant_merge(tmp_path, monkeypatch):
    # review P9-F01: main's swerepo-ci.yml removed while develop still has it
    root, hub = _protected_on_github(tmp_path, monkeypatch)
    del hub.responses[f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref=main"]
    hub.save()
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert "ruleset" not in plan.github_apply  # nothing to change: main stays in it
    assert any("keeps protecting main" in a.note for a in plan.actions)
    found = [f for f in _findings(root) if f.item.startswith("github.ruleset")]
    blocking = [f for f in found if f.blocking]
    assert [f.item for f in blocking] == ["github.ruleset.ci-ok"] and "can't merge" in blocking[0].message
    assert "restore swerepo-ci.yml's ci-ok job on main" in blocking[0].fix


@pytest.mark.parametrize(
    ("include", "exclude", "branch", "covered"),
    [
        (["~ALL"], [], "main", True),
        (["~ALL"], ["refs/heads/tmp/**"], "tmp/a/b", False),
        (["~DEFAULT_BRANCH"], [], "develop", False),
        (["refs/heads/release/*"], [], "release/1.0", True),
        (["refs/heads/release/*"], [], "release/1.0/fix", False),  # `*` never crosses a `/`
        (["refs/heads/release/**"], [], "release/1.0/fix", True),
        (["refs/heads/dev?lop"], [], "develop", True),
        (["refs/heads/[dm]*"], [], "main", True),
        (["refs/heads/[!dm]*"], [], "main", False),
        (["refs/heads/[main"], [], "main", None),  # an unclosed set: can't tell
        (["refs/tags/v*"], [], "main", None),  # not a branch pattern SWERepo reads
    ],
)
def test_a_live_rulesets_patterns_say_which_branches_it_protects(include, exclude, branch, covered):
    # PR #33 review: `~ALL`, globs and `exclude` count when deciding what GitHub already protects
    live = {"conditions": {"ref_name": {"include": include, "exclude": exclude}}}
    assert github.covers(live, branch, "main") is covered


def _live_includes(hub: Hub, root: Path, include: list[str]) -> None:
    live = _live(hub, root)
    hub.set(f"GET repos/{SLUG}/rulesets/7", {**live, "conditions": {"ref_name": {"include": include, "exclude": []}}})


def test_a_branch_a_live_pattern_protects_is_never_cut_from_the_ruleset(tmp_path: Path, monkeypatch):
    # PR #33 review: the live ruleset protects every branch (`~ALL`); main lost its ci-ok job, develop has it
    root, hub = _protected_on_github(tmp_path, monkeypatch)
    _live_includes(hub, root, ["~ALL"])
    del hub.responses[f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref=main"]
    hub.save()
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert plan.github_apply["ruleset"]["conditions"]["ref_name"]["include"] == [
        "~DEFAULT_BRANCH",
        "refs/heads/develop",
    ]
    assert any("keeps protecting main" in a.note for a in plan.actions)


def test_a_live_pattern_that_cant_be_read_holds_the_ruleset(tmp_path: Path, monkeypatch):
    root, hub = _protected_on_github(tmp_path, monkeypatch)
    _live_includes(hub, root, ["refs/heads/[main", "refs/heads/develop"])
    del hub.responses[f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref=main"]
    hub.save()
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert "ruleset" not in plan.github_apply and "can't tell which branches" in plan.github_wait
    found = [f for f in _findings(root) if f.item.startswith("github.ruleset") and f.item != "github.ruleset-release"]
    assert any(f.status == "unknown" and "can't tell which branches" in f.message for f in found)
    assert not any(f.blocking or "differs" in f.message for f in found), [f.message for f in found]


def test_while_no_branch_is_ready_check_names_the_branch_github_protects_and_compares_nothing(tmp_path, monkeypatch):
    # PR #33 review: the file names main and develop, GitHub protects develop only, and neither has its workflow
    root, hub = _protected_on_github(tmp_path, monkeypatch)
    _live_includes(hub, root, ["refs/heads/develop"])
    for branch in ("main", "develop"):
        del hub.responses[f"GET repos/{SLUG}/contents/.github/workflows/swerepo-ci.yml?ref={branch}"]
    hub.save()
    assert "ruleset" not in make_plan(root, **OPTIONS, apply_github=True).github_apply  # init holds it
    found = [f for f in _findings(root) if f.item.startswith("github.ruleset") and f.item != "github.ruleset-release"]
    blocking = [f for f in found if f.blocking]
    assert [f.item for f in blocking] == ["github.ruleset.ci-ok"], [f.message for f in found]
    assert "on develop" in blocking[0].message and "restore swerepo-ci.yml's ci-ok job on develop" in blocking[0].fix
    assert any(f.item == "github.ruleset.waiting" and f.message.startswith("main ") for f in found)
    assert not any("differs" in f.message for f in found)


def test_branch_names_yaml_would_misread_are_quoted_in_every_workflow(tmp_path: Path, monkeypatch):
    # PR #33 review: `null` unquoted is YAML's null, and the workflow would be invalid. swerepo-ci.yml, the privacy
    # workflow and SWERepo's seamspec.yml all take their `branches:` from `ci.push_branches`
    assert ci.push_branches("main", ["develop", "null", "On", "1.0", "release/1.x"]) == (
        'main, develop, "null", "On", "1.0", release/1.x'
    )
    assert ci.push_branches("main", ["develop", "main"]) == "main, develop"
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    plan = make_plan(root, hosts=[], protected_branches=["develop", "null"], mode="solo", code_owner="@dev",
                     copilot_review=True)  # fmt: skip
    apply(plan, root)
    assert '    branches: [main, develop, "null"]\n' in (root / ".github/workflows/swerepo-ci.yml").read_text()


def test_with_no_release_branches_check_warns_about_what_is_left_and_never_asks_to_apply_it(tmp_path, monkeypatch):
    # review P9-F02: init keeps ruleset-release.json and never applies it, so check doesn't ask for it either
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main", "develop", "release"))
    apply(make_plan(root, **OPTIONS, protected_branches=["develop", "release"]), root)
    _live(hub, root, github.RELEASE_RULESET_FILE, ruleset_id=8)
    apply(make_plan(root, **OPTIONS, protected_branches=["develop"]), root)
    found = {f.item: f for f in _findings(root) if f.item.startswith("github.ruleset-release")}
    assert set(found) == {"github.ruleset-release.unused", "github.ruleset-release.live"}
    assert not any(f.blocking for f in found.values())
    (root / github.RELEASE_RULESET_FILE).unlink()
    found = {f.item: f for f in _findings(root) if f.item.startswith("github.ruleset-release")}
    assert set(found) == {"github.ruleset-release.live"}


def test_check_refuses_a_release_ruleset_naming_a_swerepo_branch_as_init_does(tmp_path: Path, monkeypatch):
    # review P9-F02: no merge method would be left on develop
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch, ready=("main", "develop", "release"))
    apply(make_plan(root, **OPTIONS, protected_branches=["develop", "release"]), root)
    path = root / github.RELEASE_RULESET_FILE
    edited = json.loads(path.read_text())
    edited["conditions"]["ref_name"]["include"].append("refs/heads/develop")
    path.write_text(json.dumps(edited, indent=2) + "\n")
    found = [f for f in _findings(root) if f.item.startswith("github.ruleset-release")]
    assert [(f.item, f.blocking) for f in found] == [("github.ruleset-release.overlap", True)]
    assert "both name develop" in found[0].message


def test_dropping_the_release_branches_keeps_the_release_ruleset_file(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    options = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev", "copilot_review": True}
    apply(make_plan(root, **options, protected_branches=["develop", "release"]), root)
    apply(make_plan(root, **options, protected_branches=["develop"]), root)
    assert (root / github.RELEASE_RULESET_FILE).is_file()


def test_none_goes_back_to_the_default_branch_alone_and_an_empty_list_is_read_as_that(tmp_path, monkeypatch):
    # review P9-F05: `none` clears the list, and `protected_branches = []` is the default branch alone, never an error
    assert branches.protected_problem([]) is None
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    options = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev", "copilot_review": True}
    apply(make_plan(root, **options, protected_branches=["develop", "release"]), root)
    result = CliRunner().invoke(app, ["init", "--only", "github", "--protected-branches", "none", "--yes",
                                      "--path", str(root)])  # fmt: skip
    assert result.exit_code == 0, result.output
    assert _state(root)["github"]["protected_branches"] == []
    ruleset = json.loads((root / github.RULESET_FILE).read_text())
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    plan = make_plan(root, **options)
    assert plan.protected == ["main"] and not plan.changes


def test_naming_protected_branches_later_rewrites_the_agents_files_nobody_changed(tmp_path: Path, monkeypatch):
    # review P9-F06: AGENTS.md's block and prepare-pr.md move to the branches with the workflows and rulesets
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    apply(make_plan(root, only=["agents"], hosts=[]), root)
    assert "--base develop" not in (root / "docs/agents/prepare-pr.md").read_text()
    apply(make_plan(root, only=["agents"], hosts=[], protected_branches=["develop", "release"]), root)
    assert "`main`, `develop` or `release`" in (root / "AGENTS.md").read_text()
    assert "swerepo check --base develop" in (root / "docs/agents/prepare-pr.md").read_text()
    assert not make_plan(root, only=["agents"], hosts=[]).changes


def test_protected_branches_are_recorded_whatever_only_says(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    apply(make_plan(root, only=["docs"], hosts=[], protected_branches=["develop", "release"]), root)
    assert _state(root)["github"]["protected_branches"] == ["develop", "release"]


def test_a_named_branch_that_doesnt_exist_yet_says_to_create_it(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)
    result = CliRunner().invoke(app, ["init", "--yes", "--no-seamspec", "--protected-branches", "develop",
                                      "--path", str(root)])  # fmt: skip
    assert result.exit_code == 1 and "create and push develop first" in result.output


# --- Copilot detection (change 4) ------------------------------------------------------------------------------


def _reviews(*logins: tuple[str, str]) -> dict:
    nodes = [{"reviews": {"nodes": [{"author": {"__typename": kind, "login": login}}]}} for kind, login in logins]
    return {"data": {"repository": {"pullRequests": {"nodes": nodes}}}}


@pytest.mark.parametrize(
    ("graphql", "copilot"),
    [
        (_reviews(("Bot", "copilot-pull-request-reviewer")), True),
        (_reviews(("User", "copilot-pull-request-reviewer"), ("Bot", "dependabot")), False),
        ({"data": {"repository": {"pullRequests": {"nodes": []}}}}, False),
        ({"errors": [{"message": "rate limited"}]}, True),
        (None, True),
    ],
)
def test_copilot_review_follows_what_github_shows_before_the_ruleset_exists(tmp_path, monkeypatch, graphql, copilot):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    if not copilot:  # off needs the branch's rules read too: one that couldn't be read is never off (Phase 10; read
        hub.set(f"GET repos/{SLUG}/rules/branches/main", [])  # with Copilot reviewing, that is advisory: tested there)
    if graphql is not None:
        hub.set("graphql", graphql)
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev")
    assert plan.github_ask.get("copilot_review") == ("yes" if copilot else "no")
    apply(plan, root)
    assert github.has_copilot_review(json.loads((root / github.RULESET_FILE).read_text())) is copilot
    later = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev")
    assert "copilot_review" not in later.github_ask  # the committed ruleset decides from now on


def test_an_organisation_rule_or_the_admin_settings_read_is_a_sign(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", {"data": {"repository": {"pullRequests": {"nodes": []}}}})
    rule = {"type": "copilot_code_review", "ruleset_source_type": "Organization"}
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [rule])
    options = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev"}
    assert make_plan(root, **options).github_ask["copilot_review"] == "yes"
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [])
    hub.set(f"GET repos/{SLUG}", {**hub.responses[f"GET repos/{SLUG}"], "permissions": {"admin": True}})
    hub.set(f"GET repos/{SLUG}/copilot/code-review/settings", {"review_effort": {}})
    assert make_plan(root, **options).github_ask["copilot_review"] == "yes"


# --- the security settings (change 5) ----------------------------------------------------------------------------


def _analysis(scanning: str, push: str) -> dict:
    return {"secret_scanning": {"status": scanning}, "secret_scanning_push_protection": {"status": push}}


def _with_analysis(hub: Hub, scanning: str, push: str) -> None:
    repo = {**hub.responses[f"GET repos/{SLUG}"], "security_and_analysis": _analysis(scanning, push)}
    hub.set(f"GET repos/{SLUG}", repo)


def test_the_security_settings_are_each_sent_after_a_yes_push_protection_last(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/private-vulnerability-reporting", {"enabled": False})
    _with_analysis(hub, "disabled", "disabled")
    plan = make_plan(root, only=["security", "github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    wanted = ["private_reporting", "secret_scanning", "secret_scanning_push_protection"]
    assert [name for name in plan.github_apply if name in wanted] == wanted
    apply(plan, root)
    apply_github(plan, root, wanted)
    on = {"status": "enabled"}
    assert hub.sent() == [
        ("PUT", f"repos/{SLUG}/private-vulnerability-reporting", None),
        ("PATCH", f"repos/{SLUG}", {"security_and_analysis": {"secret_scanning": on}}),
        ("PATCH", f"repos/{SLUG}", {"security_and_analysis": {"secret_scanning_push_protection": on}}),
    ]


def test_push_protection_is_never_sent_without_secret_scanning(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    _with_analysis(hub, "disabled", "disabled")
    plan = make_plan(root, only=["security", "github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    apply(plan, root)
    apply_github(plan, root, ["secret_scanning_push_protection"])
    assert hub.sent() == []


@pytest.mark.parametrize(("status", "kept"), [(422, False), (403, False), (502, True)])
def test_a_refusal_is_a_step_by_hand_and_no_answer_keeps_the_github_step(tmp_path, monkeypatch, status, kept):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    _with_analysis(hub, "disabled", "enabled")
    hub.set(f"PATCH repos/{SLUG}", {"$status": status, "message": "Advanced Security must be enabled"})
    plan = make_plan(root, only=["security", "github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    apply(plan, root)
    apply_github(plan, root, ["secret_scanning"])
    assert plan.github_incomplete is kept
    assert any("secret scanning" in step for step in plan.by_hand) is not kept


@pytest.mark.parametrize(("policy", "asked"), [("Please email security@example.com.", False),
                                               ("choose **Report a vulnerability**.", True), (None, True)])  # fmt: skip
def test_private_reporting_is_asked_only_where_security_md_sends_reports_to_github(tmp_path, monkeypatch, policy,
                                                                                   asked):  # fmt: skip
    root = _repo(tmp_path)
    if policy is not None:
        make(root, {"SECURITY.md": f"# Security\n\n{policy}\n"})
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/private-vulnerability-reporting", {"enabled": False})
    plan = make_plan(root, only=["security", "github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    assert ("private_reporting" in plan.github_apply) is asked


def test_no_security_leaves_the_security_settings_alone(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/private-vulnerability-reporting", {"enabled": False})
    _with_analysis(hub, "disabled", "disabled")
    plan = make_plan(root, skip=["security"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    assert not {"private_reporting", "secret_scanning", "secret_scanning_push_protection"} & set(plan.github_apply)


SECURITY_SETTINGS = {"private_reporting", "secret_scanning", "secret_scanning_push_protection"}


def _all_off(tmp_path: Path, monkeypatch) -> Hub:
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/private-vulnerability-reporting", {"enabled": False})
    _with_analysis(hub, "disabled", "disabled")
    return hub


def test_github_alone_on_a_new_repository_leaves_the_security_settings_alone(tmp_path: Path, monkeypatch):
    # review P9-F04: the run records no security component, so it never asks for its settings either
    root = _repo(tmp_path)
    _all_off(tmp_path, monkeypatch)
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    assert not SECURITY_SETTINGS & set(plan.github_apply)


def test_a_staged_setup_asks_for_the_security_settings_when_security_comes_in(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    apply(make_plan(root, only=["docs", "agents"], hosts=[]), root)
    _all_off(tmp_path, monkeypatch)
    plan = make_plan(root, only=["security", "github"], hosts=[], mode="solo", code_owner="@dev",
                     copilot_review=True, apply_github=True)  # fmt: skip
    assert set(plan.github_apply) >= SECURITY_SETTINGS


def test_github_alone_asks_on_a_repository_set_up_with_security(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    apply(make_plan(root, only=["security"], hosts=[]), root)
    _all_off(tmp_path, monkeypatch)
    plan = make_plan(root, only=["github"], hosts=[], mode="solo", code_owner="@dev", copilot_review=True,
                     apply_github=True)  # fmt: skip
    assert set(plan.github_apply) >= SECURITY_SETTINGS
    no = make_plan(root, only=["github"], skip=["security"], hosts=[], mode="solo", code_owner="@dev",
                   copilot_review=True, apply_github=True)  # fmt: skip
    assert not SECURITY_SETTINGS & set(no.github_apply)


@pytest.mark.parametrize("private", [True, False])
def test_the_security_contact_reads_the_repositorys_visibility_from_github(tmp_path: Path, monkeypatch, private):
    # the 0.2 trial: GitHub's private reporting exists on public repositories only, so a private one never defaults
    # to it (GET only)
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}", {**hub.responses[f"GET repos/{SLUG}"], "private": private})
    assert init_module.repository_private(root) is private
    plan = make_plan(root, only=["security"], hosts=[])
    policy = next(a for a in plan.actions if a.path == "SECURITY.md")
    assert ("still to be decided" in policy.content) is private
    assert hub.sent() == []
