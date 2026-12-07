"""Phase 10, changes C.3 and D (review P10-D; ADR-20261204-8a90 points 4 and 5): GitHub's refusals in plain words,
the exit code when applying was asked and refused, the organisation's own rules (shown, never managed), a merge-method
clash refused before asking, and CodeQL's default setup where a rule requires it."""

from pathlib import Path

import pytest
from test_protected_branches import OPTIONS, SLUG, Hub, _repo
from typer.testing import CliRunner

from swerepo import github
from swerepo.check import run_check
from swerepo.cli import app
from swerepo.init import apply, apply_github, make_plan

FREE = "Upgrade to GitHub Pro or make this repository public to enable this feature."
SAML = "Resource protected by organization SAML enforcement. You must grant your Personal Access token access."
RIGHTS = "Must have admin rights to Repository."
RULES = f"GET repos/{SLUG}/rules/branches"


def _error(message: str, status: int | None) -> github.GitHubError:
    return github.GitHubError(f"POST repos/{SLUG}/rulesets: {message}", status=status, not_found=status == 404)


@pytest.mark.parametrize(
    ("message", "status", "kind", "stops"),
    [
        (FREE, 403, "free", True),
        (SAML, 403, "sso", True),
        (RIGHTS, 403, "rights", True),
        ("Not Found", 404, "rights", True),  # a write GitHub hides from someone without rights
        ("Secret scanning is enforced by your organization's security configuration", 422, "organisation", False),
        ("Push protection is managed by your enterprise", 422, "organisation", False),  # review P10-F, answer 1
        ("Disabled by an enterprise policy", 422, "organisation", False),
        ("Validation Failed", 422, "other", False),
    ],
)
def test_github_refusals_in_plain_words(message: str, status: int, kind: str, stops: bool):
    explained = github.explain(_error(message, status), write=True)
    assert (explained.kind, explained.stops) == (kind, stops)
    assert explained.failure is (kind != "organisation")
    if kind == "sso":
        assert "gh auth refresh -h github.com" in explained.next_step
    if kind == "rights":
        assert explained.text() == ("needs a repository admin, or a role that can edit rules: ask one to run swerepo "
                                    "init --only github")  # fmt: skip


def test_a_404_on_a_read_is_not_missing_rights():
    assert github.explain(_error("Not Found", 404)).kind == "other"


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


def test_github_free_on_a_private_repository_says_nothing_applied(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set(f"GET repos/{SLUG}/rulesets", {"$status": 403, "message": FREE})
    base = ["init", "--path", str(root), "--only", "github", "--mode", "solo", "--code-owner", "@dev"]
    assert _cli(*base, "--yes").exit_code == 0  # the files
    again = _cli(*base, "--yes")  # nothing left to write: GitHub's refusal is the news, not "Nothing to do."
    assert again.exit_code == 0, again.output
    assert "Nothing to do." not in again.output
    assert "Nothing applied: rulesets need a public repository or a paid plan (GitHub Free)" in again.output
    asked = _cli(*base, "--yes", "--apply-github")  # applying was asked and refused
    assert asked.exit_code == 1 and "Nothing applied: rulesets need" in asked.output
    assert _cli(*base, "--dry-run", "--apply-github").exit_code == 0  # a dry run never fails for it


def test_not_an_admin_warns_and_still_applies_what_github_accepts(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch, ready=("main",))  # permissions.admin is false; a role still lets this person apply
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert plan.not_admin and any("you're not an admin here" in (a.note or "") for a in plan.actions)
    apply(plan, root)
    apply_github(plan, root, ["ruleset", "settings"])
    assert plan.github_done == ["ruleset", "settings"] and plan.github_refused is None


def test_the_first_refusal_stops_the_other_writes(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main",))
    hub.set(f"POST repos/{SLUG}/rulesets", {"$status": 403, "message": RIGHTS})
    plan = make_plan(root, **OPTIONS, apply_github=True)
    apply(plan, root)
    lines = apply_github(plan, root, ["ruleset"])
    assert lines == ['ruleset "swerepo" not applied: needs a repository admin, or a role that can edit rules: ask one '
                     "to run swerepo init --only github"]  # fmt: skip
    assert plan.github_stopped and plan.github_write_refused
    before = len(hub.calls())
    assert apply_github(plan, root, ["settings"]) == []  # nothing more is sent in this run
    assert len(hub.calls()) == before and plan.github_left["settings"] == "now"


def test_a_refused_write_still_ends_with_the_steps_and_exit_1(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main",))
    hub.set(f"POST repos/{SLUG}/rulesets", {"$status": 403, "message": RIGHTS})
    done = _cli("init", "--path", str(root), "--only", "github", "--mode", "solo", "--code-owner", "@dev", "--yes",
                "--apply-github")  # fmt: skip
    assert done.exit_code == 1, done.output
    assert "Applied: " in done.output and "What's left" in done.output  # files were written: not "Nothing applied"
    assert "by hand: needs a repository admin" in done.output
    sent = [c["args"] for c in hub.calls() if "-X" in c["args"] and c["args"][c["args"].index("-X") + 1] != "GET"]
    assert len(sent) == 1  # the refused ruleset only: merge settings never sent after it


def _org(rules: list[dict]) -> list[dict]:
    return [{**rule, "ruleset_source_type": "Organization", "ruleset_id": 1} for rule in rules]


PR_RULE = {"type": "pull_request", "parameters": {"required_approving_review_count": 1,
                                                  "require_code_owner_review": True,
                                                  "allowed_merge_methods": ["squash", "rebase"]}}  # fmt: skip
CODEQL = {"type": "code_scanning", "parameters": {"code_scanning_tools": [{"tool": "CodeQL"}]}}


def test_the_organisations_rules_are_shown_never_managed(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main",))
    hub.set(f"{RULES}/main", _org([PR_RULE, {"type": "deletion"}]))
    plan = make_plan(root, **OPTIONS, apply_github=True)
    notes = [a.note for a in plan.actions if a.note]
    assert ("organisation rules on main: 1 approval, code owners, squash or rebase only, no deletion (shown, not "
            "managed)") in notes  # fmt: skip
    assert "the organisation requires 1 approval(s) on main: it applies in solo mode too" in notes
    assert "ruleset" in plan.github_apply  # squash is left on main: no clash
    apply(plan, root)
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.organisation.main"].status == "ok" and "github.ruleset.clash" not in found


def test_a_merge_method_clash_is_refused_before_asking(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main", "develop", "release"))
    hub.set(f"{RULES}/release", _org([PR_RULE]))  # squash or rebase only; swerepo-release merge commits only
    plan = make_plan(root, **OPTIONS, protected_branches=["develop", "release"], apply_github=True)
    assert "ruleset-release" not in plan.github_apply and "ruleset" in plan.github_apply
    assert plan.github_refused is not None and plan.github_refused.kind == "clash"
    assert any("no merge method would be left" in (a.note or "") for a in plan.actions)
    apply(plan, root)
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.ruleset.clash"].blocking and "ruleset-release.json" in found["github.ruleset.clash"].fix


def test_an_organisation_rule_without_merge_methods_allows_all_three():
    assert github.organisation_methods(_org([{"type": "pull_request", "parameters": {}}])) == {"merge", "squash",
                                                                                                "rebase"}  # fmt: skip


def test_codeql_is_offered_only_where_a_rule_requires_it_and_nothing_runs_it(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main",))
    setup = f"GET repos/{SLUG}/code-scanning/default-setup"
    hub.set(setup, {"state": "not-configured", "languages": ["python"]})
    assert "codeql" not in make_plan(root, **OPTIONS, apply_github=True).github_apply  # no rule asks
    hub.set(f"{RULES}/main", _org([CODEQL]))
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert plan.github_apply["codeql"] == {"state": "configured"}
    held = make_plan(root, **OPTIONS)  # --yes alone never changes GitHub
    assert "codeql" not in held.github_apply and held.github_left.get("codeql") == "now"
    hub.set(f"PATCH repos/{SLUG}/code-scanning/default-setup", {"run_id": 1})
    apply(plan, root)
    assert apply_github(plan, root, ["codeql"]) == ["CodeQL's default setup: GitHub started turning it on"]
    target = f"repos/{SLUG}/code-scanning/default-setup"
    patch = [c for c in hub.calls() if target in c["args"] and "PATCH" in c["args"]]
    assert [c["body"] for c in patch] == ['{"state": "configured"}']
    # a scanner other than CodeQL, a workflow of the repository's own, or a setup already on: nothing offered
    hub.set(f"{RULES}/main", _org([{"type": "code_scanning", "parameters": {"code_scanning_tools": [{"tool": "x"}]}}]))
    assert "codeql" not in make_plan(root, **OPTIONS, apply_github=True).github_apply
    hub.set(f"{RULES}/main", _org([CODEQL]))
    hub.set(setup, {"state": "configured", "languages": ["python"]})
    assert "codeql" not in make_plan(root, **OPTIONS, apply_github=True).github_apply
    hub.set(setup, {"state": "not-configured", "languages": ["python"]})
    (root / ".github/workflows").mkdir(parents=True, exist_ok=True)
    # commented out, or named only in a comment, it runs nothing: still offered (PR #40 review)
    (root / ".github/workflows/codeql.yml").write_text(
        "steps:\n  # - uses: github/codeql-action/analyze@v3\n  - run: echo hi  # not github/codeql-action/init\n"
    )
    assert "codeql" in make_plan(root, **OPTIONS, apply_github=True).github_apply
    (root / ".github/workflows/codeql.yml").write_text("steps:\n  - uses: github/codeql-action/analyze@v3\n")
    assert "codeql" not in make_plan(root, **OPTIONS, apply_github=True).github_apply


def test_check_warns_while_a_required_codeql_scan_has_nothing_to_run_it(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main",))
    apply(make_plan(root, **OPTIONS), root)
    hub.set(f"{RULES}/main", _org([CODEQL]))
    hub.set(f"GET repos/{SLUG}/code-scanning/default-setup", {"state": "not-configured", "languages": ["python"]})
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.codeql"].status == "missing" and not found["github.codeql"].blocking
    workflow = root / ".github/workflows/codeql.yml"
    workflow.parent.mkdir(parents=True, exist_ok=True)
    workflow.write_text("jobs:\n  scan:\n    steps:\n      # - uses: github/codeql-action/analyze@v3\n")
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.codeql"].status == "missing"  # a commented-out step runs nothing (PR #40 review)
    workflow.write_text("jobs:\n  scan:\n    steps:\n      - uses: github/codeql-action/analyze@v3\n")
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.codeql"].status == "ok"
    workflow.unlink()
    hub.set(f"GET repos/{SLUG}/code-scanning/default-setup", {"$status": 404, "message": "Not Found"})
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.codeql"].status == "unknown"


def test_each_branchs_rules_are_read_once(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main", "develop"))
    hub.set(f"{RULES}/develop", _org([PR_RULE]))
    make_plan(root, **OPTIONS, protected_branches=["develop", "release"], apply_github=True)
    reads = [c for c in hub.calls() if any("rules/branches/develop" in a for a in c["args"])]
    assert len(reads) == 1
