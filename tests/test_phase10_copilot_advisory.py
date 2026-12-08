"""Phase 10, change E (review P10-D; ADR-20261204-8a90 point 6): Copilot's review as required, advisory or off.
Advisory: no ruleset rule requests Copilot, and CI's `copilot-review` waits only while a review is coming, so a person
without Copilot credits never blocks a merge. The job's steps run as written with bash, jq and a fake `gh` and
`sleep`, as in test_copilot_wait.py."""

import json
import os
import shutil
import stat
import subprocess
import tomllib
from pathlib import Path

import pytest
from repo_helpers import git_init, make
from test_copilot_wait import GITHUB, PYPROJECT, TODAY, WORKFLOW, _env, _github, _job, _script, cli
from test_protected_branches import SLUG, Hub, _repo

from swerepo import github, rebuild
from swerepo.check import run_check
from swerepo.cli import COPILOT_NOTE, _copilot_wait
from swerepo.init import COPILOT_ADVISORY, COPILOT_ADVISORY_OFF, apply, make_plan

HEAD = "0123abc"  # GITHUB's head commit
OLDER = "fedcba9"
REQUESTED = {"data": {"repository": {"pullRequest": {"reviewRequests": {"nodes": [
    {"requestedReviewer": {"__typename": "Bot", "login": "copilot-pull-request-reviewer"}}]}}}}}  # fmt: skip
NOBODY = {"data": {"repository": {"pullRequest": {"reviewRequests": {"nodes": []}}}}}
ADVISORY_STEP = "wait for Copilot's review while one is coming"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = git_init(tmp_path / "app")
    make(root, {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n", "tests/test_app.py": "def test_x(): pass\n"})
    return root


@pytest.fixture
def job(project: Path) -> str:
    apply(make_plan(project, only=["ci", "github"], today=TODAY, hosts=[], copilot_advisory=True), project)
    return _job((project / WORKFLOW).read_text())


# A fake gh answering each read from a list of answers, one per call, the last repeated: the reviews through the job's
# own --jq filter, and GraphQL's requested reviewers likewise.
GH = """#!/bin/sh
echo "$*" >> "$CALLS"
endpoint="$2"
filter=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--jq" ]; then filter="$2"; shift; fi
  shift
done
case "$endpoint" in
  */reviews) kind=reviews ;;
  graphql) kind=requested ;;
  *) echo '{"message": "Not Found"}'; echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
esac
count=$(cat "$ANSWERS/$kind.count" 2>/dev/null || echo 0)
echo $((count + 1)) > "$ANSWERS/$kind.count"
file="$ANSWERS/$kind-$count.json"
[ -f "$file" ] || file="$ANSWERS/$kind-last.json"
if [ "$(cat "$file")" = "FAIL" ]; then echo "gh: Server Error (HTTP 500)" >&2; exit 1; fi
jq -r "$filter" "$file"
"""


def _reviews(*reviews: tuple[str, str]) -> list[dict]:
    return [{"id": n, "user": {"login": github.COPILOT_REVIEWER}, "state": state, "commit_id": sha}
            for n, (state, sha) in enumerate(reviews)]  # fmt: skip


def _run(job: str, folder: Path, reviews: list, requested: list, **changed: str):
    """Run the job's script; `reviews` and `requested`: GitHub's answer to each read in turn, the last repeated."""
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq run the generated steps"
    answers = folder / "answers"
    answers.mkdir(parents=True)
    for kind, given in (("reviews", reviews), ("requested", requested)):
        for index, answer in enumerate(given):
            text = "FAIL" if answer == "FAIL" else json.dumps(answer)
            (answers / f"{kind}-{index}.json").write_text(text)
        (answers / f"{kind}-last.json").write_text("FAIL" if given[-1] == "FAIL" else json.dumps(given[-1]))
    for name, body in (("gh", GH), ("sleep", '#!/bin/sh\necho "$*" >> "$SLEEPS"\n')):
        (folder / name).write_text(body)
        (folder / name).chmod((folder / name).stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, **_env(job, {**GITHUB, **changed}), "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
           "CALLS": str(folder / "calls"), "SLEEPS": str(folder / "sleeps"), "ANSWERS": str(answers)}  # fmt: skip
    result = subprocess.run(["bash", "-c", _script(job)], env=env, capture_output=True, text=True, check=False)
    calls = (folder / "calls").read_text().splitlines() if (folder / "calls").exists() else []
    sleeps = (folder / "sleeps").read_text().splitlines() if (folder / "sleeps").exists() else []
    return result, calls, sleeps


def _warnings(result) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("::warning")]


class TestTheAdvisoryJob:
    def test_it_reads_only_what_the_required_job_reads(self, job: str, project: Path):
        assert ADVISORY_STEP in job and "${{" not in _script(job)
        assert "  copilot-review:\n" in (project / WORKFLOW).read_text()  # the same job name: ci-ok and the check
        granted = job.split("    permissions:\n", 1)[1].split("\n    steps:", 1)[0].split()
        assert granted == ["pull-requests:", "read"]
        _env(job, GITHUB)  # every expression it reads is one the required job's tests know

    def test_a_review_of_the_latest_commit_passes_at_once(self, job: str, tmp_path: Path):
        result, calls, sleeps = _run(job, tmp_path / "r", [_reviews(("COMMENTED", HEAD))], [NOBODY])
        assert result.returncode == 0 and not sleeps and not _warnings(result), result.stdout
        assert not [c for c in calls if c.startswith("api graphql")]  # nothing more asked

    def test_it_waits_while_copilot_is_requested(self, job: str, tmp_path: Path):
        reviews = [[], [], _reviews(("COMMENTED", HEAD))]
        result, _, sleeps = _run(job, tmp_path / "w", reviews, [REQUESTED])
        assert result.returncode == 0 and sleeps == ["30", "30"] and not _warnings(result), result.stdout

    def test_a_request_github_makes_late_is_seen_on_the_second_look(self, job: str, tmp_path: Path):
        # P10-D04 point 1: Actions can start before GitHub requests Copilot
        reviews = [[], [], [], _reviews(("COMMENTED", HEAD))]
        result, _, sleeps = _run(job, tmp_path / "late", reviews, [NOBODY, REQUESTED])
        assert result.returncode == 0 and sleeps == ["30", "30", "30"] and not _warnings(result), result.stdout

    def test_no_review_coming_passes_with_a_warning(self, job: str, tmp_path: Path):
        result, calls, sleeps = _run(job, tmp_path / "n", [[]], [NOBODY])
        assert result.returncode == 0 and sleeps == ["30"], result.stdout  # one more look, then the decision
        assert len(_warnings(result)) == 1 and "advisory" in _warnings(result)[0]
        assert "gh pr edit 1 --add-reviewer @copilot" in result.stdout
        assert len([c for c in calls if "/reviews" in c]) == 2

    def test_a_pending_review_waits_and_never_counts(self, job: str, tmp_path: Path):
        result, _, sleeps = _run(job, tmp_path / "p", [_reviews(("PENDING", HEAD))], [NOBODY])
        assert result.returncode == 0 and len(sleeps) == 40, result.stdout  # 20 minutes, then it passes
        assert len(_warnings(result)) == 1 and "20 minutes" in _warnings(result)[0]

    def test_a_later_push_waits_for_the_review_of_the_latest_commit(self, job: str, tmp_path: Path):
        # P10-D04 point 2: an earlier commit's review doesn't end the wait while Copilot is requested again
        earlier = _reviews(("COMMENTED", OLDER))
        both = _reviews(("COMMENTED", OLDER), ("COMMENTED", HEAD))
        result, _, sleeps = _run(job, tmp_path / "later", [earlier, earlier, both], [REQUESTED])
        assert result.returncode == 0 and sleeps == ["30", "30"] and not _warnings(result), result.stdout

    def test_an_earlier_commits_review_with_nothing_coming_passes_with_a_warning(self, job: str, tmp_path: Path):
        result, _, _ = _run(job, tmp_path / "e", [_reviews(("COMMENTED", OLDER))], [NOBODY])
        assert result.returncode == 0 and len(_warnings(result)) == 1, result.stdout  # review P10-F07
        assert "earlier commit" in _warnings(result)[0] and "--add-reviewer @copilot" in result.stdout

    def test_a_long_review_list_is_read_whole(self, job: str, tmp_path: Path):
        # PR #40 review: with pipefail, `grep -q` stopping at the first match ended the writer with SIGPIPE once the
        # list outgrew the pipe's buffer, so a match read as none
        many = [("COMMENTED", OLDER)] * 6000
        latest, _, sleeps = _run(job, tmp_path / "h", [_reviews(("COMMENTED", HEAD), *many)], [NOBODY])
        assert latest.returncode == 0 and not sleeps and not _warnings(latest), latest.stdout
        pending, _, sleeps = _run(job, tmp_path / "p", [_reviews(("PENDING", HEAD), *many)], [NOBODY])
        assert pending.returncode == 0 and len(sleeps) == 40, pending.stdout
        earlier, _, _ = _run(job, tmp_path / "e", [_reviews(*many)], [NOBODY])
        assert earlier.returncode == 0 and "earlier commit" in _warnings(earlier)[0], earlier.stdout

    def test_failed_reads_never_fail_it(self, job: str, tmp_path: Path):
        result, _, _ = _run(job, tmp_path / "f", ["FAIL"], ["FAIL"])
        assert result.returncode == 0 and len(_warnings(result)) == 1, result.stdout + result.stderr

    def test_drafts_dependabot_and_a_bad_head_commit_are_decided_first(self, job: str, tmp_path: Path):
        marked = {"${{ github.event.pull_request.draft }}": "true"}
        draft, calls, _ = _run(job, tmp_path / "d", [[]], [NOBODY], **marked)
        assert draft.returncode == 1 and not calls
        author = "${{ github.event.pull_request.user.login }}"
        bot, calls, _ = _run(job, tmp_path / "b", [[]], [NOBODY], **{author: "dependabot[bot]"})
        assert bot.returncode == 0 and not calls
        sha = "${{ github.event.pull_request.head.sha }}"
        bad, calls, _ = _run(job, tmp_path / "s", [[]], [NOBODY], **{sha: "$(id)"})
        assert bad.returncode == 1 and not calls


# --- the choice, recorded and rendered ------------------------------------------------------------------------------


def _toml(root: Path) -> dict:
    return tomllib.loads((root / ".swerepo.toml").read_text())


def _ruleset(root: Path) -> dict:
    return json.loads((root / github.RULESET_FILE).read_text())


def _pull_request_rule(ruleset: dict) -> dict:
    return next(rule["parameters"] for rule in ruleset["rules"] if rule["type"] == "pull_request")


def test_advisory_has_no_copilot_rule_and_still_resolves_threads(project: Path):
    apply(make_plan(project, only=["ci", "github"], hosts=[], mode="solo", copilot_advisory=True), project)
    ruleset = _ruleset(project)
    assert not github.has_copilot_review(ruleset)
    assert _pull_request_rule(ruleset)["required_review_thread_resolution"] is True  # solo too (P10-D04 point 4)
    text = (project / WORKFLOW).read_text()
    assert ADVISORY_STEP in _job(text) and "copilot-review" in text.split("  ci-ok:", 1)[1]
    state = _toml(project)
    assert state["github"]["copilot_review"] is True and state["github"]["copilot_advisory"] is True
    assert state["values"]["ci_copilot_advisory"] == "true"
    assert state["files"][github.RULESET_FILE]["template"] == "github/ruleset@3"
    again = make_plan(project, only=["ci", "github"], hosts=[])
    assert not again.changes  # recorded: the next run writes nothing
    found = {f.item: f for f in run_check(project, only=["ci"]).findings}
    assert found["ci.copilot-review"].status == "ok" and "advisory" in found["ci.copilot-review"].message


def test_an_earlier_record_stays_as_it_was(project: Path):
    apply(make_plan(project, only=["ci", "github"], hosts=[], mode="solo"), project)
    state = _toml(project)
    assert "copilot_advisory" not in state["github"] and "ci_copilot_advisory" not in state["values"]
    recorded = state["files"][github.RULESET_FILE]
    assert "copilot_advisory" not in recorded["inputs"]
    # @2's and @3's renders are the same without advisory, and a 0.2.0 record rebuilds with @2 as it was
    settings = github.Settings("solo", "@dev")
    assert github.render("ruleset", settings, "github/ruleset@2")[1] == github.render("ruleset", settings)[1]
    inputs = rebuild.github_inputs(settings)
    assert rebuild._github_from(inputs) == settings and "copilot_advisory" not in inputs


def test_advisory_rebuilds_from_what_was_recorded():
    settings = github.Settings("team", "@acme/devs", copilot_advisory=True, merge_refs=("refs/heads/release",))
    inputs = rebuild.github_inputs(settings)
    assert inputs["copilot_advisory"] == "true" and rebuild._github_from(inputs) == settings
    for name in ("ruleset", "ruleset-release"):
        built = json.loads(github.render(name, settings)[1])
        assert not github.has_copilot_review(built) and _pull_request_rule(built)["required_review_thread_resolution"]


def test_advisory_needs_copilots_review(project: Path):
    done = cli("init", "--path", str(project), "--only", "github", "--no-copilot-review", "--copilot-advisory", "--yes")
    assert done.exit_code == 2 and "--copilot-advisory" in done.output


def test_no_copilot_advisory_makes_every_pull_request_wait(project: Path):
    apply(make_plan(project, only=["ci", "github"], hosts=[], mode="solo", copilot_advisory=True), project)
    apply(make_plan(project, only=["ci", "github"], hosts=[], copilot_advisory=False), project)
    assert github.has_copilot_review(_ruleset(project))
    assert ADVISORY_STEP not in _job((project / WORKFLOW).read_text())
    assert _toml(project)["github"]["copilot_advisory"] is False


def test_advisory_has_no_copilot_note_and_no_step_to_ask_copilot(project: Path, tmp_path: Path, monkeypatch):
    _github(project, tmp_path, monkeypatch)
    done = cli("init", "--only", "ci,github", "--code-owner", "@dev", "--mode", "solo", "--copilot-advisory",
               "--path", str(project), "--yes")  # fmt: skip
    assert done.exit_code == 0, done.output
    assert COPILOT_NOTE not in done.output  # nothing waits for a rule (P10-D06 point 3)
    assert not _copilot_wait(project)  # the first release pull request gets no step to ask Copilot by hand


def test_check_fails_when_the_ruleset_requires_copilot_but_the_job_is_advisory(project: Path):
    apply(make_plan(project, only=["ci", "github"], hosts=[], mode="solo", copilot_advisory=True), project)
    path = project / github.RULESET_FILE
    ruleset = _ruleset(project)
    ruleset["rules"].append({"type": "copilot_code_review", "parameters": {"review_on_push": False}})
    path.write_text(json.dumps(ruleset, indent=2) + "\n")  # the person's own ruleset now requires Copilot
    found = {f.item: f for f in run_check(project, only=["ci"]).findings}
    assert found["ci.copilot-review"].blocking and "requires Copilot's review" in found["ci.copilot-review"].message


# --- what GitHub shows decides the default (the owner's answer 7) ---------------------------------------------------


def _copilot_reviewed() -> dict:
    nodes = [{"reviews": {"nodes": [{"author": {"__typename": "Bot", "login": github.COPILOT_BOT}}]}}]
    return {"data": {"repository": {"pullRequests": {"nodes": nodes}}}}


OPTIONS = {"only": ["github"], "hosts": [], "mode": "solo", "code_owner": "@dev"}


def test_copilot_reviewing_with_no_rule_means_advisory(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", _copilot_reviewed())
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [])
    plan = make_plan(root, **OPTIONS)
    assert plan.github_ask["copilot_review"] == "yes" and plan.copilot_advisory_default
    assert plan.copilot_ask_note == COPILOT_ADVISORY
    apply(plan, root)
    assert not github.has_copilot_review(_ruleset(root)) and _toml(root)["github"]["copilot_advisory"] is True


def test_no_copilot_advisory_changes_what_the_note_says(tmp_path: Path, monkeypatch):
    """Review P10-F06: with --no-copilot-advisory the detection's note says every pull request waits, not "advisory"."""
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", _copilot_reviewed())
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [])
    plan = make_plan(root, **OPTIONS, copilot_advisory=False)
    assert not plan.copilot_advisory_default and plan.copilot_ask_note == COPILOT_ADVISORY_OFF


def test_rules_github_couldnt_read_are_never_off(tmp_path: Path, monkeypatch):
    """SeamSpec reviewer, on ADR-20261205-aaa4: no Copilot in the last 30 pull requests, but a branch's rules
    couldn't be read (an organisation's rule there may ask for Copilot): required, never off."""
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", {"data": {"repository": {"pullRequests": {"nodes": [{"reviews": {"nodes": []}}]}}}})
    hub.set(f"GET repos/{SLUG}/rules/branches/main", {"$status": 500, "message": "Server Error"})
    plan = make_plan(root, **OPTIONS)
    assert plan.github_ask["copilot_review"] == "yes" and not plan.copilot_advisory_default
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [])  # read, and nothing there: off
    assert make_plan(root, **OPTIONS).github_ask["copilot_review"] == "no"


def test_rules_github_couldnt_read_mean_required(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", _copilot_reviewed())
    hub.set(f"GET repos/{SLUG}/rules/branches/main", {"$status": 500, "message": "Server Error"})
    plan = make_plan(root, **OPTIONS)
    assert plan.github_ask["copilot_review"] == "yes" and not plan.copilot_advisory_default


def test_the_question_says_what_a_yes_means_and_a_yes_takes_it(tmp_path: Path, monkeypatch):
    from typer.testing import CliRunner

    from swerepo import cli as module
    from swerepo.cli import app

    root = _repo(tmp_path)
    hub = Hub(tmp_path, monkeypatch)
    hub.set("graphql", _copilot_reviewed())
    hub.set(f"GET repos/{SLUG}/rules/branches/main", [])
    monkeypatch.setattr(module, "_interactive", lambda: True)
    # the setup branch and the Copilot question (Enter: yes to both), then "Apply?": yes, then no to each GitHub change
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "github", "--mode", "solo",
                                    "--code-owner", "@dev"], input="\n\ny\n" + "n\n" * 6)  # fmt: skip
    assert done.exit_code == 0, done.output
    before = done.output.index("Copilot reviews pull requests here? [Y/n]")
    assert done.output.rfind(COPILOT_ADVISORY, 0, before) != -1  # the line before the unchanged question
    assert _toml(root)["github"]["copilot_advisory"] is True and not github.has_copilot_review(_ruleset(root))
