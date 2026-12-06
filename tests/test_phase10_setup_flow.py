"""Phase 10, change B (review P10-D; ADR-20261204-8a90 point 7): the setup flow's steps. How to merge the setup pull
request, the whole command after each merge, the first pull request into a release branch, the Copilot note once
the rule is on GitHub, and `check` while the release ruleset waits for its first merge."""

from pathlib import Path

from test_protected_branches import OPTIONS, SLUG, Hub, _live, _repo

from swerepo import github, pullrequest
from swerepo import reminder as reminders
from swerepo.check import run_check
from swerepo.init import apply, apply_github, make_plan

BASE = {"command": "init", "default_branch": "main", "branch": "swerepo-setup", "has_commits": True,
        "github_remote": True, "gh_ready": True, "github_waits": True, "interactive": True,
        "before_merge": [], "by_hand": [], "asides": [], "pr_command": "git push -u origin swerepo-setup && gh pr …",
        "slug": SLUG}  # fmt: skip


def _steps(**given) -> list[str]:
    return reminders.build(**{**BASE, **given}).render()


def test_the_setup_pull_request_is_merged_with_squash_and_merge():
    lines = _steps()
    push = next(i for i, line in enumerate(lines) if "push and open the pull request" in line)
    # its own step, right after the push-and-open step, which stays one ready command
    assert lines[push + 1].endswith(f"once CI passes, merge it with Squash and merge: gh pr merge swerepo-setup "
                                    f"--repo {SLUG} --squash")  # fmt: skip
    elsewhere = "\n".join(_steps(folder="../my app"))
    assert "cd '../my app' && gh pr merge swerepo-setup --repo acme/app --squash" in elsewhere


def test_after_merging_the_whole_command_starts_on_the_integration_branch():
    lines = _steps(github_left={"ruleset": "after"}, integration="develop", protected=["main", "develop"])
    assert lines[-1].endswith("apply the ruleset: git switch develop && git pull && swerepo init --only github")
    lines = _steps(github_left={"ruleset": "after"}, interactive=False)
    assert lines[-1].endswith("git switch main && git pull && swerepo init --only github --yes --apply-github")


def test_a_new_repository_has_no_pull_request_to_merge():
    lines = "\n".join(_steps(has_commits=False))
    assert "gh pr merge" not in lines and "git switch" not in lines


def test_the_first_pull_request_into_release_step_by_step():
    given = {"github_left": {"ruleset-release": "after"}, "integration": "develop",
             "protected": ["main", "develop", "release"], "release": ["release"]}  # fmt: skip
    asked = "\n".join(_steps(**given, ask_copilot_release=True))
    expected = [
        f"open the pull request from develop into release: gh pr create --repo {SLUG} --base release --head develop "
        "--fill",
        f"ask Copilot to review it: gh pr edit <number> --repo {SLUG} --add-reviewer @copilot",
        f"once CI passes, merge it with Create a merge commit: gh pr merge <number> --repo {SLUG} --merge",
        "apply the release ruleset: git switch develop && git pull && swerepo init --only github",
    ]
    positions = [asked.index(step) for step in expected]
    assert positions == sorted(positions), asked
    # Copilot off or advisory, or a rule already asking for it on release: no step to ask by hand
    plain = "\n".join(_steps(**given, ask_copilot_release=False))
    assert "--add-reviewer" not in plain and "gh pr merge <number> --repo acme/app --merge" in plain


def test_the_release_steps_use_the_real_branch_names():
    given = {"github_left": {"ruleset-release": "after"}, "integration": "staging",
             "protected": ["main", "staging", "prod"], "release": ["prod"]}  # fmt: skip
    lines = "\n".join(_steps(**given))
    step = "open the pull request from staging into prod: gh pr create --repo acme/app --base prod --head staging"
    assert step in lines
    assert "git switch staging && git pull" in lines and "develop" not in lines


def test_the_description_says_how_to_merge(tmp_path: Path):
    summary = pullrequest.Summary(branch="swerepo-setup", components=["docs"], created=1, blocks=0, editors=[],
                                  seamspec=False, github_applied=[], github_left=[])  # fmt: skip
    assert "- Merge it with **Squash and merge**." in pullrequest.body(tmp_path, summary, None, False)


def test_no_copilot_note_once_the_ruleset_with_copilot_is_applied(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch, ready=("develop",))
    plan = make_plan(root, **OPTIONS, protected_branches=["develop", "release"], apply_github=True)
    apply(plan, root)
    assert plan.copilot_unrequested  # nothing on GitHub asks for Copilot yet
    apply_github(plan, root, ["ruleset"])
    assert not plan.copilot_unrequested  # the rule just sent asks for it (review P10-D, change B.4)


def test_an_evaluate_only_ruleset_still_leaves_the_note(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch, ready=("develop",))
    apply(make_plan(root, **OPTIONS, protected_branches=["develop", "release"]), root)
    path = root / github.RULESET_FILE
    path.write_text(path.read_text().replace('"enforcement": "active"', '"enforcement": "evaluate"'))
    plan = make_plan(root, **OPTIONS, apply_github=True)
    assert plan.copilot_unrequested and "ruleset" in plan.github_apply
    apply_github(plan, root, ["ruleset"])
    assert plan.copilot_unrequested  # GitHub's active rules still ask nothing (P10-D06 point 3)


def test_check_warns_while_the_release_ruleset_waits_for_its_first_merge(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch, ready=("main", "develop"))
    apply(make_plan(root, **OPTIONS, protected_branches=["develop", "release"]), root)
    _live(hub, root)  # `swerepo` is applied; release has no swerepo-ci.yml yet
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    waiting = found["github.ruleset-release.waiting"]
    assert not waiting.blocking and "first merge into release" in waiting.message
    fix = "once develop is merged into release: git switch develop && git pull && swerepo init --only github"
    assert waiting.fix == fix
    assert "github.ruleset-release" not in found or not found["github.ruleset-release"].blocking


def test_check_fails_while_nothing_is_protected_yet(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    Hub(tmp_path, monkeypatch)  # no branch has swerepo-ci.yml: the setup pull request hasn't merged
    apply(make_plan(root, **OPTIONS, protected_branches=["develop", "release"]), root)
    found = {f.item: f for f in run_check(root, only=["github"], read_github=True).findings}
    assert found["github.ruleset"].blocking and "merge the setup pull request" in found["github.ruleset"].fix
    assert "github.ruleset-release.waiting" not in found  # swerepo isn't applied: the setup step comes first


def test_contributing_says_what_to_do_after_cloning(tmp_path: Path):
    root = _repo(tmp_path)
    plan = make_plan(root, only=["docs", "security"], hosts=[], protected_branches=["develop", "release"],
                     contact="github")  # fmt: skip
    apply(plan, root)
    text = (root / "CONTRIBUTING.md").read_text()
    assert "## After cloning\n\n- `swerepo hook install`: the privacy check before each push" in text
    assert "seamspec" not in text  # SeamSpec isn't set up here (P10-D07)
    assert "Never commit to a protected branch (`main`, `develop`, `release`): branch from `develop`" in text
    other = _repo(tmp_path / "other")
    apply(make_plan(other, only=["docs", "seamspec"], hosts=[]), other)
    text = (other / "CONTRIBUTING.md").read_text()
    assert "- `uv tool install seamspec==" in text and "`seamspec trust`" in text
    assert "Never commit to the default branch" in text
