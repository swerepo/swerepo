"""Rule: pull requests wait for Copilot's review inside ci-ok (ADR-20261123-a359), except Dependabot's, for which
GitHub never requests one: they pass with only Dependabot's own commits, committed by GitHub, and fail at once with
any other (ADR-20261123-cc8d). Nor does anything wait while no active rule on the default branch requests Copilot's
review: the job reads that branch's rules once and passes at once without one, also on a private repository on
GitHub Free, which has no rulesets (ADR-20261126-c228). With protected branches it reads each one's rules once too, the
default branch first, and the strictest rule wins: when any asks Copilot to review every push, only a review of the
head commit counts; a pending review never does. After the wait, one GraphQL read says whether Copilot was requested
at all (review P9-D, change 2; ADR-20261203-f409). The generated steps are run as written with bash, jq and a fake
`gh` and `sleep` on PATH, with the values the job's own `env:` block gives them; the workflow is read from the text,
without YAML. Replaces inv_b5d32550, keeping every one of its checks."""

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
from swerepo.init import apply, make_plan

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
WORKFLOW = ".github/workflows/swerepo-ci.yml"
REVIEWER = "copilot-pull-request-reviewer[bot]"
# What GitHub gives the job's env: block, for a pull request #1 in acme/app.
GITHUB = {
    "${{ github.token }}": "x",
    "${{ github.repository }}": "acme/app",
    "${{ github.event.pull_request.number }}": "1",
    "${{ github.event.pull_request.draft }}": "false",
    "${{ github.event.pull_request.user.login }}": "dev",
    "${{ github.event.pull_request.head.repo.full_name }}": "acme/app",
    "${{ github.event.repository.default_branch }}": "main",
    "${{ github.event.repository.private }}": "false",
    "${{ github.event.pull_request.head.sha }}": "c0ffee1234",
    '""': "",  # PROTECTED, as written without protected branches
    '"develop release"': "develop release",  # PROTECTED, as written with them
}
HEAD_SHA = "${{ github.event.pull_request.head.sha }}"
HEAD = "c0ffee1234"
OLDER = "0ldc0mm17"
AUTHOR = "${{ github.event.pull_request.user.login }}"
HEAD_REPO = "${{ github.event.pull_request.head.repo.full_name }}"
DRAFT = "${{ github.event.pull_request.draft }}"
DEFAULT_BRANCH = "${{ github.event.repository.default_branch }}"
PRIVATE = "${{ github.event.repository.private }}"
UPGRADE = "Upgrade to GitHub Pro or make this repository public to enable this feature."
# The rules GitHub lists for the default branch once SWERepo's ruleset is applied, in the order swerepo/github.py
# writes them, over two pages as --paginate reads them: Copilot's rule is last, on the second page.
APPLIED = [[{"type": "deletion", "ruleset_id": 7}, {"type": "non_fast_forward", "ruleset_id": 7}],
           [{"type": "pull_request", "ruleset_id": 7}, {"type": "required_status_checks", "ruleset_id": 7},
            {"type": "copilot_code_review", "ruleset_id": 7}]]  # fmt: skip
# No rule requests Copilot: none at all, others only, or look-alikes (another type, or the name in another field)
NONE_REQUESTS = (
    [],
    [[]],
    [[{"type": "deletion"}], [{"type": "required_status_checks"}]],
    [
        [{"type": "copilot_review"}, {"type": "copilot_code_review_x"}, {"type": "xcopilot_code_review"}],
        [{"type": "deletion", "ruleset_source": "copilot_code_review"}, {"type": "Copilot_Code_Review"}],
    ],
)
BOT = "dependabot[bot]"
# Not Dependabot: people, look-alike names (`dependabotb` matches an unquoted `dependabot[bot]` glob), and other
# bots: Renovate (its commits aren't committed by GitHub, so its name could be faked) and a coding agent
STILL_WAIT = ("dev", "dependabot", "dependabotb", "dependabot[bot]x", "xdependabot[bot]", "renovate[bot]",
              "copilot-swe-agent[bot]")  # fmt: skip


def _repo(root: Path) -> Path:
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "app"\nrequires-python = ">=3.12"\n')
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    return root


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


def _needs(text: str) -> list[str]:
    match = re.search(r"^  ci-ok:\n    if: always\(\)\n    needs: \[([^\]]*)\]", text, re.MULTILINE)
    assert match, "ci-ok runs always and names its needs"
    return [n.strip() for n in match[1].split(",")]


GH = """#!/bin/sh
# Only the protected branches' rules, the pull request's reviews and its commits, each listed in full (--paginate),
# through the job's own --jq filter, the rules page by page as gh does; and one GraphQL query. A branch's rules are
# its own folder's pages when it has one, else the default pages. A failing rules read (of every branch, or of
# $RULES_FAIL_ON only) answers as gh does: the error body on stdout, `gh: <message> (HTTP <status>)` on stderr, exit 1.
# Copilot's review shows up from the reviews call numbered $FIRST_REVIEW_AT on; anything else asked is an error.
printf '%s\n' "$*" | tr '\n' ' ' >> "$CALLS"  # one line per call, a multi-line query included
echo >> "$CALLS"
CALLED="$*"
[ -n "${GH_TOKEN:-}" ] || { echo "gh: not logged in (no GH_TOKEN)" >&2; exit 4; }  # the job must hand gh its token
[ "$1" = "api" ] || { echo '{"message": "Not Found"}'; exit 1; }
endpoint="$2"
filter=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--jq" ]; then filter="$2"; shift; fi
  shift
done
if [ "$endpoint" = "graphql" ]; then
  # only for pull request #1 of acme/app: a query about another gets GitHub's error, as a wrong target would
  for want in owner=acme name=app number=1; do
    case " $CALLED " in *" $want "*) ;; *) echo "gh: Could not resolve to a PullRequest ($want)" >&2; exit 1 ;; esac
  done
  [ -n "${REQUESTED:-}" ] || { echo "gh: Something went wrong (HTTP 502)" >&2; exit 1; }
  jq -r "$filter" "$REQUESTED"; exit $?
fi
case " $CALLED " in *" --paginate "*) ;; *) echo "not paginated" >&2; exit 1 ;; esac
case "$endpoint" in
  repos/acme/app/rules/branches/*)
    branch="${endpoint#repos/acme/app/rules/branches/}"
    if [ -n "${RULES_FAIL:-}" ] && { [ -z "${RULES_FAIL_ON:-}" ] || [ "$RULES_FAIL_ON" = "$branch" ]; }; then
      cat "$RULES_FAIL_BODY"; echo "$RULES_FAIL" >&2; exit 1
    fi
    pages="$RULES"
    [ -d "$RULES/branch-$branch" ] && pages="$RULES/branch-$branch"
    for page in "$pages"/page-*.json; do [ -e "$page" ] || continue; jq -r "$filter" "$page" || exit 1; done
    exit 0 ;;
  repos/acme/app/pulls/1/commits) jq -r "$filter" "$COMMITS"; exit $? ;;
  repos/acme/app/pulls/1/reviews) ;;
  *) echo '{"message": "Not Found"}'; exit 1 ;;
esac
count=$(($(cat "$COUNT") + 1))
echo "$count" > "$COUNT"
if [ "$count" -ge "$FIRST_REVIEW_AT" ]; then jq -r "$filter" "$REVIEWS"; else jq -r "$filter" "$NONE"; fi
"""


class _Environment(dict):
    """The environment a step runs with. Never shown: a failing assertion would print every variable, keys and
    tokens included, into the test's output and CI logs."""

    def __repr__(self) -> str:
        return "<environment>"


def _fake_tools(folder: Path, reviews: list, env: dict[str, str], first_review_at: int = 1,
                commits: list[tuple[str | None, bool, str | None]] = (), rules: list[list[dict]] = APPLIED,
                fail: str = "", fail_on: str = "", branches: dict[str, list[list[dict]]] | None = None,
                requested: list[dict] | None = None) -> dict[str, str]:  # fmt: skip
    """A `gh` answering only the default branch's rules (`rules`, page by page, or `fail`: gh's stderr line for a
    failed read), the reviews and the commits, and a `sleep` that returns at once, so the wait runs in a moment.
    `commits`: (the author's login, or None when GitHub links no account; the signature verified; the committer's
    login: `web-flow` is GitHub itself, which commits and signs Dependabot's commits). `reviews`: a login (a submitted
    review of an older commit) or (login, the commit reviewed, its state). `branches`: a branch's own rules, by its
    encoded name. `requested`: the reviewers GraphQL lists as requested; None: the query fails."""
    folder.mkdir()
    listing = []
    for n, review in enumerate(reviews, start=1):
        login, commit, state = (review, OLDER, "COMMENTED") if isinstance(review, str) else review
        listing.append({"id": n, "user": {"login": login}, "commit_id": commit, "state": state})
    (folder / "reviews.json").write_text(json.dumps(listing))
    pushed = [{"author": {"login": login} if login else None, "committer": {"login": by} if by else None,
               "commit": {"verification": {"verified": verified}}} for login, verified, by in commits]  # fmt: skip
    (folder / "commits.json").write_text(json.dumps(pushed))
    (folder / "rules").mkdir()
    for number, page in enumerate(rules, start=1):  # the default branch's rules, page by page
        (folder / f"rules/page-{number}.json").write_text(json.dumps(page))
    for branch, pages in (branches or {}).items():
        (folder / f"rules/branch-{branch}").mkdir()
        for number, page in enumerate(pages, start=1):
            (folder / f"rules/branch-{branch}/page-{number}.json").write_text(json.dumps(page))
    if requested is not None:
        nodes = [{"requestedReviewer": reviewer} for reviewer in requested]
        answer = {"data": {"repository": {"pullRequest": {"reviewRequests": {"nodes": nodes}}}}}
        (folder / "requested.json").write_text(json.dumps(answer))
    (folder / "error.json").write_text(
        json.dumps(
            {"message": fail.split(": ", 1)[-1].rsplit(" (", 1)[0], "status": fail.rsplit("HTTP ", 1)[-1].rstrip(")")}
        )
    )
    (folder / "none.json").write_text("[]")
    (folder / "count").write_text("0")
    for name, body in (("gh", GH), ("sleep", '#!/bin/sh\necho "$*" >> "$SLEEPS"\nexit 0\n')):
        (folder / name).write_text(body)
        (folder / name).chmod((folder / name).stat().st_mode | stat.S_IEXEC)
    return _Environment({**os.environ, **env, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
            "REVIEWS": str(folder / "reviews.json"), "NONE": str(folder / "none.json"),
            "COUNT": str(folder / "count"), "CALLS": str(folder / "calls"), "COMMITS": str(folder / "commits.json"),
            "SLEEPS": str(folder / "sleeps"), "RULES": str(folder / "rules"), "RULES_FAIL": fail,
            "RULES_FAIL_ON": fail_on, "REQUESTED": str(folder / "requested.json") if requested is not None else "",
            "RULES_FAIL_BODY": str(folder / "error.json"),
            "FIRST_REVIEW_AT": str(first_review_at)})  # fmt: skip


def _lines(path: Path) -> list[str]:
    """What a fake tool recorded, one call per line; nothing when it was never called."""
    return path.read_text().splitlines() if path.exists() else []


def _run(script: str, env: dict[str, str]) -> int:
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, check=False).returncode


def _asked(folder: Path, what: str) -> list[str]:
    """The fake gh's calls for one address: "/rules/branches/", "/reviews" or "/commits"."""
    return [c for c in _lines(folder / "calls") if what in c]


def _ci_ok_passes(text: str, results: dict[str, str], event: str) -> bool:
    env = _Environment({**os.environ, "EVENT": event, "PRIVATE": "false",
                        "NEEDS": json.dumps({job: {"result": result} for job, result in results.items()})})  # fmt: skip
    return _run(_script(_jobs(text)["ci-ok"]), env) == 0


@pytest.mark.parametrize("later", [False, True])
def test_pull_requests_wait_for_copilots_review(tmp_path: Path, later: bool):
    assert shutil.which("bash") and shutil.which("jq"), "bash and jq run the generated steps"
    root = _repo(tmp_path / "app")
    if later:  # ci first, then github on its own: the unchanged workflow gets the wait
        apply(make_plan(root, only=["ci"], hosts=[]), root)
        apply(make_plan(root, only=["github"], hosts=[]), root)
    else:
        apply(make_plan(root, only=["ci", "github"], hosts=[]), root)
    text = (root / WORKFLOW).read_text()
    needs, job = _needs(text), _jobs(text).get("copilot-review", "")
    assert "copilot-review" in needs and job
    assert "    if: github.event_name == 'pull_request'\n" in job  # pull requests only: skipped on pushes
    # may read the pull request's reviews, nothing more: the permissions block holds that one line only
    granted = []
    for line in job.split("    permissions:\n", 1)[1].splitlines():
        if not line.startswith("      "):
            break
        granted.append(line.strip())
    assert granted == ["pull-requests: read"], granted
    # the pull request trigger itself lists ready_for_review: a draft made ready runs again
    triggers = r"\non:\n  pull_request:\n(?:    #.*\n)*    types: \[opened, synchronize, reopened, ready_for_review\]\n"
    assert re.search(triggers, text)

    wait = _script(job)
    env = _job_env(job, GITHUB)  # DRAFT, NUMBER, REPOSITORY, the author, its branch's repository and the token

    def as_github_gives(**changed: str) -> dict[str, str]:  # through the job's own env: mapping, not by its names
        return _job_env(job, {**GITHUB, **changed})

    assert set(env) >= {"DRAFT", "NUMBER", "REPOSITORY", "GH_TOKEN", "AUTHOR", "HEAD_REPO"}
    assert _run(wait, _fake_tools(tmp_path / "a", ["dev", REVIEWER], env)) == 0
    later_review = _fake_tools(tmp_path / "r", ["dev", REVIEWER], env, first_review_at=2)
    assert _run(wait, later_review) == 0  # none on the first ask, Copilot's on the second: it waited and asked again
    assert len(_asked(tmp_path / "r", "/reviews")) == 2 and len(_asked(tmp_path / "r", "/rules/branches/")) == 1
    assert len(_lines(tmp_path / "r/calls")) == 3  # the rules once, then the reviews twice: nothing else
    # the rules read is of the default branch, the one encoded path segment, listed in full
    assert _asked(tmp_path / "r", "/rules/branches/")[0].split()[:2] == ["api", "repos/acme/app/rules/branches/main"]
    assert "--paginate" in _asked(tmp_path / "r", "/rules/branches/")[0].split()
    draft = _fake_tools(tmp_path / "d", [REVIEWER], as_github_gives(**{DRAFT: "true"}))  # no review on drafts
    assert _run(wait, draft) != 0 and not (tmp_path / "d/calls").exists()  # failed at once, without asking
    # Dependabot's draft too: drafts are decided first, whoever opened them
    own = [(BOT, True, "web-flow")]
    bot_draft = _fake_tools(tmp_path / "bd", [], as_github_gives(**{DRAFT: "true", AUTHOR: BOT}), commits=own)
    assert _run(wait, bot_draft) != 0 and not (tmp_path / "bd/calls").exists()
    # no review, or only others' ("copilot" and "copilot[bot]" look alike but aren't the reviewer)
    for reviews in ([], ["dev", "copilot", "copilot[bot]"]):
        assert _run(wait, _fake_tools(tmp_path / f"b{len(reviews)}", reviews, env)) != 0
    # Dependabot's pull request passes at once while every commit is its own, committed and signed by GitHub, and
    # its branch is in this repository: it asks GitHub for the commits only, never for reviews
    own = [(BOT, True, "web-flow"), (BOT, True, "web-flow")]
    assert _run(wait, _fake_tools(tmp_path / "bot", [], as_github_gives(**{AUTHOR: BOT}), commits=own)) == 0
    calls = (tmp_path / "bot/calls").read_text().splitlines()
    assert len(calls) == 1 and "repos/acme/app/pulls/1/commits" in calls[0], calls
    # anything else on Dependabot's pull request fails at once, Copilot's review or not: no waiting, no asking for
    # reviews. Changes by people or agents go in a pull request of their own, which waits for Copilot.
    for index, (commits, head) in enumerate([
        ([(BOT, True, "web-flow"), ("dev", True, "dev")], "acme/app"),  # a person's commit on its branch
        ([(BOT, True, "web-flow"), (None, True, None)], "acme/app"),  # a commit linked to no account
        ([(BOT, False, "web-flow")], "acme/app"),  # Dependabot's name, but not verified
        ([(BOT, True, "dev")], "acme/app"),  # Dependabot's name, verified, but someone else's commit
        ([(BOT, True, None)], "acme/app"),  # Dependabot's name, verified, committer unknown
        ([(BOT, True, "web-flow")], "someone/app"),  # from a fork
        ([], "acme/app"),  # no commits listed
    ]):  # fmt: skip
        mapped = as_github_gives(**{AUTHOR: BOT, HEAD_REPO: head})
        folder = tmp_path / f"x{index}"
        assert _run(wait, _fake_tools(folder, [REVIEWER], mapped, commits=commits)) != 0, (commits, head)
        assert not (folder / "sleeps").exists(), (commits, head)  # failed at once
        assert not [c for c in _lines(folder / "calls") if "/reviews" in c], (commits, head)  # never asked
        assert not _asked(folder, "/rules/branches/"), (commits, head)
    for index, author in enumerate(STILL_WAIT):  # they wait: asked exactly 40 times with a pause after each, then fail
        commits = [(author, True, "web-flow")]
        tools = _fake_tools(tmp_path / f"w{index}", [], as_github_gives(**{AUTHOR: author}), commits=commits)
        assert _run(wait, tools) != 0, author
        asked = [c for c in _lines(tmp_path / f"w{index}/calls") if "/reviews" in c]
        paused = _lines(tmp_path / f"w{index}/sleeps")
        assert (len(asked), len(paused)) == (40, 40), (author, len(asked), len(paused))
        assert len(_asked(tmp_path / f"w{index}", "/rules/branches/")) == 1, author  # read once, never in the loop

    expected = {"test-macos": "skipped", "governance": "success", "dependency-review": "success"}
    pr = {name: expected.get(name, "success") for name in needs}
    assert _ci_ok_passes(text, pr, "pull_request")
    for wrong in ("failure", "cancelled", "skipped"):
        assert not _ci_ok_passes(text, {**pr, "copilot-review": wrong}, "pull_request"), wrong
    push = {**pr, "test-macos": "success", "governance": "skipped", "dependency-review": "skipped"}
    assert _ci_ok_passes(text, {**push, "copilot-review": "skipped"}, "push")
    assert not _ci_ok_passes(text, {**push, "copilot-review": "success"}, "push")


def _job_and_env(tmp_path: Path) -> tuple[str, str]:
    root = _repo(tmp_path / "app")
    apply(make_plan(root, only=["ci", "github"], hosts=[]), root)
    job = _jobs((root / WORKFLOW).read_text())["copilot-review"]
    return job, _script(job)


def test_no_wait_while_no_rule_on_the_default_branch_requests_copilot(tmp_path: Path):
    """Before the ruleset is applied, nothing requests Copilot's review: a person's pull request passes at once,
    having read the default branch's rules once, without asking for reviews or pausing. The pull request's base
    never decides: the job doesn't read it, so retargeting a pull request gains nothing."""
    job, wait = _job_and_env(tmp_path)
    assert "pull_request.base" not in job
    for index, rules in enumerate(NONE_REQUESTS):
        for author in ("dev", "renovate[bot]", "copilot-swe-agent[bot]"):
            folder = tmp_path / f"n{index}-{author}"
            env = _job_env(job, {**GITHUB, AUTHOR: author})
            assert _run(wait, _fake_tools(folder, [], env, rules=rules)) == 0, (rules, author)
            assert len(_asked(folder, "/rules/branches/")) == 1, (rules, author)
            assert not _asked(folder, "/reviews") and not (folder / "sleeps").exists(), (rules, author)
    # a draft still fails first, and Dependabot's checks still decide its own pull requests, rules never read
    draft = _fake_tools(tmp_path / "d", [], _job_env(job, {**GITHUB, DRAFT: "true"}), rules=[[]])
    assert _run(wait, draft) != 0 and not (tmp_path / "d/calls").exists()
    mixed = [(BOT, True, "web-flow"), ("dev", True, "dev")]
    bot = _fake_tools(tmp_path / "bot", [], _job_env(job, {**GITHUB, AUTHOR: BOT}), rules=[[]], commits=mixed)
    assert _run(wait, bot) != 0 and not _asked(tmp_path / "bot", "/rules/branches/")


@pytest.mark.parametrize(("branch", "path"), [("main", "main"), ("release/1.0", "release%2F1.0"),
                                              ("fix#1", "fix%231"), ("100%", "100%25")])  # fmt: skip
def test_the_default_branch_is_read_as_one_encoded_path_segment(tmp_path: Path, branch: str, path: str):
    job, wait = _job_and_env(tmp_path)
    env = _job_env(job, {**GITHUB, DEFAULT_BRANCH: branch})
    assert _run(wait, _fake_tools(tmp_path / "w", [], env)) != 0  # Copilot's rule is there: it waited
    asked = _asked(tmp_path / "w", "/rules/branches/")
    assert len(asked) == 1 and asked[0].split()[1] == f"repos/acme/app/rules/branches/{path}", asked
    assert len(_asked(tmp_path / "w", "/reviews")) == 40
    empty = _fake_tools(tmp_path / "e", [REVIEWER], _job_env(job, {**GITHUB, DEFAULT_BRANCH: ""}), rules=[[]])
    assert _run(wait, empty) != 0 and not (tmp_path / "e/calls").exists()  # no name: fails, asking nothing


@pytest.mark.parametrize(("private", "error", "passes"), [
    ("true", f"gh: {UPGRADE} (HTTP 403)", True),  # a private repository on GitHub Free: rulesets aren't available
    ("false", f"gh: {UPGRADE} (HTTP 403)", False),  # never on a public repository
    ("true", "gh: Resource not accessible by integration (HTTP 403)", False),  # any other 403
    # Near the Free-plan answer, and each fails: only gh's exact stderr passes (fails closed if GitHub changes it)
    ("true", "gh: Upgrade to GitHub Pro to enable this feature. (HTTP 403)", False),  # another Upgrade message
    ("true", f"gh: {UPGRADE} See the docs. (HTTP 403)", False),  # more text before the status
    ("true", f"gh: {UPGRADE} (HTTP 403) Retry later.", False),  # more text after it
    ("true", f"gh: {UPGRADE} (HTTP 403)\ngh: something else", False),  # the line among others
    ("true", f"warning: something\ngh: {UPGRADE} (HTTP 403)", False),
    ("true", f"gh: {UPGRADE.lower()} (HTTP 403)", False),  # another case
    ("true", f"gh: {UPGRADE} (HTTP 404)", False),
    ("true", "gh: Not Found (HTTP 404)", False),
    ("false", "gh: Bad credentials (HTTP 401)", False),
    ("true", "gh: Bad credentials (HTTP 401)", False),  # private: only the exact Free-plan answer passes
    ("false", "gh: Server Error (HTTP 500)", False),
    ("true", "gh: Server Error (HTTP 500)", False),
])  # fmt: skip
def test_a_failed_rules_read_fails_but_for_githubs_free_plan(tmp_path: Path, private: str, error: str, passes: bool):
    """gh writes the error body on stdout and `gh: … (HTTP 403)` on stderr (checked by the owner on a private
    repository on GitHub Free, 2026-11-26). Only exactly that stderr, on a private repository, passes; any other
    fails at once, with Copilot's review in or not, without asking for reviews or pausing."""
    job, wait = _job_and_env(tmp_path)
    env = _job_env(job, {**GITHUB, PRIVATE: private})
    folder = tmp_path / "f"
    assert (_run(wait, _fake_tools(folder, [REVIEWER], env, fail=error)) == 0) is passes, error
    assert len(_asked(folder, "/rules/branches/")) == 1 and not _asked(folder, "/reviews")
    assert not (folder / "sleeps").exists()


def test_no_wait_with_no_copilot_review(tmp_path: Path):
    root = _repo(tmp_path / "app")
    result = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci,github", "--no-copilot-review",
                                      "--yes"])  # fmt: skip
    assert result.exit_code == 0, result.output
    text = (root / WORKFLOW).read_text()
    assert "copilot-review" not in _needs(text) and "copilot-review" not in _jobs(text)


def test_turning_copilot_review_off_later_removes_the_wait(tmp_path: Path):
    root = _repo(tmp_path / "app")
    runner = CliRunner()
    first = runner.invoke(app, ["init", "--path", str(root), "--only", "ci,github", "--yes"])
    assert first.exit_code == 0, first.output
    assert "copilot-review" in _needs((root / WORKFLOW).read_text())  # it waited
    off = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--no-copilot-review", "--yes"])
    assert off.exit_code == 0, off.output
    text = (root / WORKFLOW).read_text()
    assert "copilot-review" not in _needs(text) and "copilot-review" not in _jobs(text)


def test_the_committed_ruleset_decides(tmp_path: Path):
    """A ruleset the repository commits without Copilot review: no wait, whatever the defaults say."""
    root = _repo(tmp_path / "app")
    ruleset = {"name": "swerepo", "target": "branch", "enforcement": "active", "bypass_actors": [],
               "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
               "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}]}  # fmt: skip
    (root / ".github/swerepo").mkdir(parents=True)
    (root / ".github/swerepo/ruleset.json").write_text(json.dumps(ruleset, indent=2) + "\n")
    apply(make_plan(root, only=["ci", "github"], hosts=[]), root)
    text = (root / WORKFLOW).read_text()
    assert "copilot-review" not in _needs(text) and "copilot-review" not in _jobs(text)


ON_PUSH = {"type": "copilot_code_review", "ruleset_id": 7, "parameters": {"review_on_push": True}}
ANY_COMMIT = {"type": "copilot_code_review", "ruleset_id": 7, "parameters": {"review_on_push": False}}
COPILOT_BOT = {"__typename": "Bot", "login": "copilot-pull-request-reviewer"}


def _protected_job(tmp_path: Path) -> tuple[str, str]:
    root = _repo(tmp_path / "app")
    apply(make_plan(root, only=["ci", "github"], hosts=[], protected_branches=["develop", "release"]), root)
    text = (root / WORKFLOW).read_text()
    assert "    branches: [main, develop, release]\n" in text  # pushes to every protected branch run CI
    job = _jobs(text)["copilot-review"]
    return job, _script(job)


def _branches_read(folder: Path) -> list[str]:
    return [c.split()[1].rsplit("/", 1)[1] for c in _asked(folder, "/rules/branches/")]


def test_every_protected_branch_is_read_once_and_the_strictest_rule_wins(tmp_path: Path):
    """The default branch and the protected branches written into the workflow are each read once, the default
    first, a branch named twice read once; never the pull request's base. A rule asking for every push on any of
    them (one branch's, an organisation's on another's) makes only a review of the head commit count."""
    job, wait = _protected_job(tmp_path)
    assert "pull_request.base" not in job
    env = _job_env(job, GITHUB)
    assert env["PROTECTED"] == "develop release" and env["HEAD_SHA"] == HEAD
    on_release = {"release": [[{"type": "deletion"}, ON_PUSH]]}
    for index, (reviews, passes) in enumerate((
        ([(REVIEWER, OLDER, "COMMENTED")], False),  # Copilot reviewed an older commit: not enough
        ([(REVIEWER, HEAD, "PENDING")], False),  # still pending: never counts
        ([("dev", HEAD, "APPROVED"), (REVIEWER, HEAD, "COMMENTED")], True),  # the head commit: it passes
    )):  # fmt: skip
        folder = tmp_path / f"p{index}"
        tools = _fake_tools(folder, reviews, env, rules=[[{"type": "deletion"}]], branches=on_release)
        assert (_run(wait, tools) == 0) is passes, reviews
        assert _branches_read(folder) == ["main", "develop", "release"], reviews  # each once, before any review
        assert len(_asked(folder, "/reviews")) == (1 if passes else 40)
    # no rule asks for every push: Copilot's review of any commit counts, a pending one still doesn't
    any_commit = {"develop": [[ANY_COMMIT]]}
    folder = tmp_path / "any"
    assert _run(wait, _fake_tools(folder, [REVIEWER], env, rules=[[]], branches=any_commit)) == 0
    folder = tmp_path / "pending"
    pending = [(REVIEWER, HEAD, "PENDING")]
    assert _run(wait, _fake_tools(folder, pending, env, rules=[[]], branches=any_commit)) != 0
    # the default branch also named as a protected one, as GitHub may give it: read once
    twice = _job_env(job, {**GITHUB, DEFAULT_BRANCH: "develop"})
    folder = tmp_path / "twice"
    assert _run(wait, _fake_tools(folder, [], twice, rules=[[]])) == 0  # no Copilot rule anywhere: passes at once
    assert _branches_read(folder) == ["develop", "release"] and not _asked(folder, "/reviews")


def test_an_organisations_rule_on_the_default_branch_asks_for_the_head_commit(tmp_path: Path):
    """Without protected branches: an organisation's ruleset asking for every push on the default branch is enough."""
    job, wait = _job_and_env(tmp_path)
    env = _job_env(job, GITHUB)
    org = [[{"type": "copilot_code_review", "ruleset_source_type": "Organization", "ruleset_id": 2,
             "parameters": {"review_on_push": True, "review_draft_pull_requests": False}}]]  # fmt: skip
    assert _run(wait, _fake_tools(tmp_path / "old", [REVIEWER], env, rules=org)) != 0  # an older commit's
    assert _run(wait, _fake_tools(tmp_path / "new", [(REVIEWER, HEAD, "COMMENTED")], env, rules=org)) == 0
    assert _branches_read(tmp_path / "new") == ["main"]


@pytest.mark.parametrize("sha", ["", "C0FFEE", "c0ffee;rm", "c0ffee 1", "$(id)"])
def test_a_head_commit_that_isnt_hexadecimal_fails_at_once(tmp_path: Path, sha: str):
    """For every author whose pull request can wait. Dependabot's own pull requests are decided before it, by their
    commits alone: they never wait for Copilot, so the head commit doesn't matter there."""
    job, wait = _job_and_env(tmp_path)
    for author in ("dev", "renovate[bot]"):
        folder = tmp_path / f"f-{author}"
        env = _job_env(job, {**GITHUB, HEAD_SHA: sha, AUTHOR: author})
        assert _run(wait, _fake_tools(folder, [REVIEWER], env)) != 0
        assert not (folder / "calls").exists()  # nothing asked
    own, mixed = [(BOT, True, "web-flow")], [(BOT, True, "web-flow"), ("dev", True, "dev")]
    bot = _job_env(job, {**GITHUB, HEAD_SHA: sha, AUTHOR: BOT})
    assert _run(wait, _fake_tools(tmp_path / "own", [], bot, commits=own)) == 0
    assert _run(wait, _fake_tools(tmp_path / "mixed", [], bot, commits=mixed)) != 0
    for folder in ("own", "mixed"):
        assert not _asked(tmp_path / folder, "/rules/branches/") and not _asked(tmp_path / folder, "/reviews")


@pytest.mark.parametrize("private", ["true", "false"])
def test_a_failed_read_of_any_protected_branch_fails_the_job(tmp_path: Path, private: str):
    """Never going on with some branches' rules only: the read of a later branch failing fails at once, without
    asking for reviews or pausing. GitHub Free's exact answer on a private repository passes, as for the default
    branch, even after an earlier branch's rules named Copilot: GitHub gives that answer for the whole repository,
    never for one branch."""
    job, wait = _protected_job(tmp_path)
    env = _job_env(job, {**GITHUB, PRIVATE: private})
    folder = tmp_path / "f"
    assert _run(wait, _fake_tools(folder, [REVIEWER], env, fail="gh: Server Error (HTTP 500)", fail_on="develop")) != 0
    assert _branches_read(folder) == ["main", "develop"] and not _asked(folder, "/reviews")
    assert not (folder / "sleeps").exists()
    free = tmp_path / "free"
    tools = _fake_tools(free, [], env, fail=f"gh: {UPGRADE} (HTTP 403)", fail_on="release")
    assert (_run(wait, tools) == 0) is (private == "true")
    assert not _asked(free, "/reviews")


def test_after_the_wait_one_graphql_read_says_whether_copilot_was_asked(tmp_path: Path):
    """Only after 40 tries with no review: exactly one GraphQL query, never a mutation, for the pull request's
    requested reviewers. Copilot not among them: the message names both causes. Among them, or the read failing: the
    message says to request the review. Never read when the review came, or when nothing requests Copilot."""
    job, wait = _job_and_env(tmp_path)
    env = _job_env(job, GITHUB)

    def run(name: str, reviews: list, requested: list[dict] | None, rules=APPLIED) -> tuple[int, str, list[str]]:
        folder = tmp_path / name
        tools = _fake_tools(folder, reviews, env, rules=rules, requested=requested)
        result = subprocess.run(["bash", "-c", wait], env=tools, capture_output=True, text=True, check=False)
        return result.returncode, result.stdout, _lines(folder / "calls")

    status, out, calls = run("none", [], [])
    graphql = [c for c in calls if c.split()[:2] == ["api", "graphql"]]
    assert status != 0 and len(graphql) == 1 and calls[-1] == graphql[0]  # once, after every reviews call
    assert "mutation" not in graphql[0] and "reviewRequests" in graphql[0]
    for target in ("owner=acme", "name=app", "number=1"):  # this pull request, from the job's own env
        assert f" {target} " in f" {graphql[0]} ", target
    assert "isn't among the requested reviewers" in out and "--no-copilot-review" in out
    assert "gh pr edit 1 --add-reviewer @copilot" in out
    for name, requested in (("asked", [COPILOT_BOT]), ("failed", None)):
        status, out, calls = run(name, [], requested)
        assert status != 0 and len([c for c in calls if " graphql " in f" {c} "]) == 1
        assert "isn't among the requested reviewers" not in out and "gh pr edit 1 --add-reviewer @copilot" in out
    # a look-alike requested reviewer isn't Copilot
    status, out, _ = run("lookalike", [], [{"__typename": "User", "login": "copilot-pull-request-reviewer"}])
    assert status != 0 and "isn't among the requested reviewers" in out
    for name, reviews, rules in (("reviewed", [REVIEWER], APPLIED), ("no-rule", [], [[]])):
        status, _, calls = run(name, reviews, [], rules)
        assert status == 0 and not [c for c in calls if " graphql " in f" {c} "], name
