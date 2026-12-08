"""Rule: where Copilot's review is advisory (review P10-D, change E; ADR-20261204-8a90 point 6), no ruleset rule
requests it, review threads must still be resolved, and CI's `copilot-review` job never fails for a missing review:
it waits only while a review of the head commit is coming. The workflow and the ruleset are written by `swerepo init
--copilot-advisory`; the job's steps are run as written with bash, jq and a fake `gh` and `sleep` on PATH, with the
values the job's own `env:` block gives them; the workflow is read from the text, without YAML."""

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
WORKFLOW = ".github/workflows/swerepo-ci.yml"
REVIEWER = "copilot-pull-request-reviewer[bot]"
HEAD = "c0ffee1234"
OLDER = "0ldc0mm17"
# What GitHub gives the job's env: block, for pull request #1 in acme/app.
GITHUB = {
    "${{ github.token }}": "x",
    "${{ github.repository }}": "acme/app",
    "${{ github.event.pull_request.number }}": "1",
    "${{ github.event.pull_request.draft }}": "false",
    "${{ github.event.pull_request.user.login }}": "dev",
    "${{ github.event.pull_request.head.sha }}": HEAD,
}
REQUESTED = {"data": {"repository": {"pullRequest": {"reviewRequests": {"nodes": [
    {"requestedReviewer": {"__typename": "Bot", "login": "copilot-pull-request-reviewer"}}]}}}}}  # fmt: skip
NOBODY = {"data": {"repository": {"pullRequest": {"reviewRequests": {"nodes": []}}}}}
# A fake gh answering each read from a list of answers, one per call, the last repeated: the reviews through the job's
# own --jq filter, and GraphQL's requested reviewers likewise. "FAIL" answers as a failed read.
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


def _jobs(text: str) -> dict[str, str]:
    body = text.split("\njobs:\n", 1)[1]
    return {
        m[1]: part
        for part in re.split(r"(?m)^(?=  [A-Za-z_][\w-]*:\s*$)", body)
        if (m := re.match(r"^  ([\w-]+):", part))
    }


def _script(job: str) -> str:
    lines = []
    for line in job.split("        run: |\n", 1)[1].splitlines():
        if line and not line.startswith("          "):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def _job_env(job: str, github: dict[str, str]) -> dict[str, str]:
    """The step's env: block, with GitHub's expressions replaced by what GitHub would give."""
    block = job.split("        env:\n", 1)[1].split("        run: |", 1)[0]
    found = {}
    for line in block.splitlines():
        name, _, value = line.strip().partition(": ")
        assert value in github, f"{name} reads {value}, which this test doesn't know"
        found[name] = github[value]
    return found


@pytest.fixture
def written(tmp_path: Path, monkeypatch) -> Path:
    """A repository set up with Copilot's review advisory, in solo mode, with no GitHub to ask (a `gh` that fails)."""
    root = tmp_path / "app"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "app"\nrequires-python = ">=3.12"\n')
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    offline = tmp_path / "offline"
    offline.mkdir()
    (offline / "gh").write_text("#!/bin/sh\necho 'not logged in' >&2\nexit 1\n")
    (offline / "gh").chmod((offline / "gh").stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{offline}{os.pathsep}{os.environ['PATH']}")
    args = ["init", "--path", str(root), "--only", "ci,github", "--mode", "solo", "--code-owner", "none",
            "--copilot-advisory", "--yes"]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    return root


def _job(root: Path) -> str:
    return _jobs((root / WORKFLOW).read_text())["copilot-review"]


def _reviews(*reviews: tuple[str, str]) -> list[dict]:
    return [{"id": n, "user": {"login": REVIEWER}, "state": state, "commit_id": sha}
            for n, (state, sha) in enumerate(reviews)]  # fmt: skip


def _run(job: str, folder: Path, reviews: list, requested: list, **changed: str):
    """Run the job's script; `reviews` and `requested`: GitHub's answer to each read in turn, the last repeated."""
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq run the generated steps"
    answers = folder / "answers"
    answers.mkdir(parents=True)
    for kind, given in (("reviews", reviews), ("requested", requested)):
        for index, answer in enumerate(given):
            (answers / f"{kind}-{index}.json").write_text("FAIL" if answer == "FAIL" else json.dumps(answer))
        (answers / f"{kind}-last.json").write_text("FAIL" if given[-1] == "FAIL" else json.dumps(given[-1]))
    for name, body in (("gh", GH), ("sleep", '#!/bin/sh\necho "$*" >> "$SLEEPS"\n')):
        (folder / name).write_text(body)
        (folder / name).chmod((folder / name).stat().st_mode | stat.S_IEXEC)
    values = {**GITHUB, **{f"${{{{ github.event.pull_request.{k} }}}}": v for k, v in changed.items()}}
    env = {**os.environ, **_job_env(job, values), "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
           "CALLS": str(folder / "calls"), "SLEEPS": str(folder / "sleeps"), "ANSWERS": str(answers)}  # fmt: skip
    result = subprocess.run(["bash", "-c", _script(job)], env=env, capture_output=True, text=True, check=False)
    sleeps = (folder / "sleeps").read_text().splitlines() if (folder / "sleeps").exists() else []
    return result, sleeps


def _warnings(result) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("::warning")]


def test_no_rule_requests_copilot_and_threads_stay_required(written: Path):
    """The committed ruleset has no `copilot_code_review` rule, still requires `ci-ok`, and in solo mode still asks
    for every review thread to be resolved. The job keeps its name, so `ci-ok` needs it, and reads only pull
    requests."""
    ruleset = json.loads((written / ".github/swerepo/ruleset.json").read_text())
    types = [rule["type"] for rule in ruleset["rules"]]
    assert "copilot_code_review" not in types and "required_status_checks" in types
    checks = next(rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks")
    assert [c["context"] for c in checks["parameters"]["required_status_checks"]] == ["ci-ok"]
    pull_request = next(rule for rule in ruleset["rules"] if rule["type"] == "pull_request")
    assert pull_request["parameters"]["required_review_thread_resolution"] is True
    text = (written / WORKFLOW).read_text()
    needs = re.search(r"^  ci-ok:\n    if: always\(\)\n    needs: \[([^\]]*)\]", text, re.MULTILINE)
    assert needs and "copilot-review" in [n.strip() for n in needs[1].split(",")]
    job = _job(written)
    granted = job.split("    permissions:\n", 1)[1].split("\n    steps:", 1)[0].split()
    assert granted == ["pull-requests:", "read"]
    assert "${{" not in _script(job)  # GitHub's values come only through env:


def test_a_review_of_the_head_commit_passes_at_once(written: Path, tmp_path: Path):
    result, sleeps = _run(_job(written), tmp_path / "r", [_reviews(("COMMENTED", HEAD))], [NOBODY])
    assert result.returncode == 0 and not sleeps and not _warnings(result), result.stdout


def test_it_waits_while_a_review_is_coming_and_passes_when_it_arrives(written: Path, tmp_path: Path):
    job = _job(written)
    # Copilot requested: two pauses, then its review of the head commit
    result, sleeps = _run(job, tmp_path / "a", [[], [], _reviews(("COMMENTED", HEAD))], [REQUESTED])
    assert result.returncode == 0 and sleeps == ["30", "30"] and not _warnings(result), result.stdout
    # a pending review waits too, and never counts: 20 minutes of pauses, then it passes with a warning
    result, sleeps = _run(job, tmp_path / "b", [_reviews(("PENDING", HEAD))], [NOBODY])
    assert result.returncode == 0 and len(sleeps) == 40, result.stdout
    assert len(_warnings(result)) == 1 and "20 minutes" in _warnings(result)[0]
    # a pending review that turns into a review of the head commit: passes once it does, with no warning
    pending = _reviews(("PENDING", HEAD))
    result, sleeps = _run(job, tmp_path / "p", [pending, pending, _reviews(("COMMENTED", HEAD))], [NOBODY])
    assert result.returncode == 0 and sleeps == ["30", "30"] and not _warnings(result), result.stdout
    # an earlier commit's review doesn't end the wait while Copilot is requested again
    earlier = _reviews(("COMMENTED", OLDER))
    both = _reviews(("COMMENTED", OLDER), ("COMMENTED", HEAD))
    result, sleeps = _run(job, tmp_path / "c", [earlier, earlier, both], [REQUESTED])
    assert result.returncode == 0 and sleeps == ["30", "30"] and not _warnings(result), result.stdout
    # GitHub requests Copilot a moment after the pull request opens: seen on the second look
    result, sleeps = _run(job, tmp_path / "d", [[], [], [], _reviews(("COMMENTED", HEAD))], [NOBODY, REQUESTED])
    assert result.returncode == 0 and sleeps == ["30", "30", "30"] and not _warnings(result), result.stdout


def test_it_never_fails_for_a_missing_review(written: Path, tmp_path: Path):
    job = _job(written)
    # none coming: one more look 30 seconds later, then it passes with one warning
    result, sleeps = _run(job, tmp_path / "n", [[]], [NOBODY])
    assert result.returncode == 0 and sleeps == ["30"], result.stdout
    assert len(_warnings(result)) == 1 and "advisory" in _warnings(result)[0]
    # requested for 20 minutes and never in: it passes with a warning
    result, sleeps = _run(job, tmp_path / "t", [[]], [REQUESTED])
    assert result.returncode == 0 and len(sleeps) == 40 and len(_warnings(result)) == 1, result.stdout
    # every read failing: it passes with a warning
    result, _ = _run(job, tmp_path / "f", ["FAIL"], ["FAIL"])
    assert result.returncode == 0 and len(_warnings(result)) == 1, result.stdout + result.stderr
    # only an earlier commit reviewed, none coming: it passes with one warning saying so
    result, _ = _run(job, tmp_path / "e", [_reviews(("COMMENTED", OLDER))], [NOBODY])
    assert result.returncode == 0 and len(_warnings(result)) == 1, result.stdout
    assert "earlier commit" in _warnings(result)[0]


def test_a_draft_or_an_unreadable_head_commit_fails_and_dependabot_passes(written: Path, tmp_path: Path):
    job = _job(written)
    draft, _ = _run(job, tmp_path / "draft", [[]], [NOBODY], draft="true")
    assert draft.returncode == 1, draft.stdout
    for name, sha in (("empty", ""), ("odd", "not-a-commit")):  # no head commit to wait for: fails, never guesses
        bad, sleeps = _run(job, tmp_path / name, [_reviews(("COMMENTED", HEAD))], [NOBODY], **{"head.sha": sha})
        assert bad.returncode == 1 and not sleeps, bad.stdout
    bot, sleeps = _run(job, tmp_path / "bot", [[]], [NOBODY], **{"user.login": "dependabot[bot]"})
    assert bot.returncode == 0 and not sleeps and not _warnings(bot), bot.stdout
