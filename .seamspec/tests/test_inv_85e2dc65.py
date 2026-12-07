"""Rule: `check`, `init`'s plan and `threads` only read GitHub (and `check --ci` doesn't call it); `init` and `update`
change GitHub only when asked for by name (a terminal's yes to each change, or `--yes --apply-github`; never `--yes`
alone), and only the ruleset named `swerepo`, the repository's merge settings, and Dependabot's alerts and security
updates; with protected branches, also the ruleset named `swerepo-release`; and private vulnerability reporting, secret
scanning and push protection (review P9-D, ADR-20261203-f409). A committed ruleset that requires `ci-ok` waits, never
asked about or sent, while `swerepo-ci.yml` with its `ci-ok` job is on none of its branches, and is sent with only the
branches that have it; the other changes don't wait, since none can block a pull request (ADR-20261123-4e40,
ADR-20261125-5f22 point 5, ADR-20261126-df4d, ADR-20261201-dc05; SWEREPO-SPEC §7, §12, §15, §17). `init` never opens a
pull request: no `gh pr` call, ever (ADR-20261201-8142). Replaces inv_58e3f45e, which allowed only the ruleset
`swerepo`, the merge settings and Dependabot's switches, and typed no answer to the Copilot question. GitHub is a fake
`gh` on PATH that logs every call and its request body: nothing leaves the test. Calls are judged by an allow-list:
anything other than `gh auth status`, a REST GET, or a GraphQL query (never a mutation) counts as a change, however it
is spelled, non-`api` subcommands (`gh pr`, `gh repo`) included.

Replaces inv_ebe83d45 (review P10-D, ADR-20261204-8a90 points 4 and 5): every case of it is kept as it was, and three
tests are added. CodeQL's default setup is one more change, sent only with `--yes --apply-github` or after its own yes
in a terminal, and offered only where a rule requires CodeQL. The organisation's rules and CodeQL's setup are read with
GET only. A write GitHub refuses stops the run's other writes, and the run exits 1 when applying was asked; `--yes`
alone, an organisation's enforced setting and GitHub Free's refusal on a run that wasn't asked to apply exit 0."""

import base64
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
SLUG = "acme/app"
FAKE = """#!{python}
import json, os, sys
args = sys.argv[1:]
folder = os.environ["FAKE_GH_DIR"]
body = sys.stdin.read() if any(a == "--input" or a.startswith("--input=") for a in args) else None
with open(os.path.join(folder, "calls.jsonl"), "a") as log:
    log.write(json.dumps({{"args": args, "body": body}}) + "\\n")
if args[:2] == ["auth", "status"]:
    sys.exit(0)
responses = json.load(open(os.path.join(folder, "responses.json")))
if args[:2] == ["api", "graphql"]:
    key = "graphql"
else:
    method = args[args.index("-X") + 1] if "-X" in args else "GET"
    path = [a for a in args[1:] if not a.startswith("-") and a != method and not a.startswith("Accept")][0]
    key = method + " " + path  # with its query string first: the workflow answers only for ?ref=trunk
    if key not in responses:
        key = method + " " + path.split("?")[0]
if key not in responses:
    print(json.dumps({{"message": "Not Found"}}))
    sys.exit(1)
answer = responses[key]
if isinstance(answer, dict) and "$status" in answer:  # a failure, as gh prints one
    print(json.dumps({{"message": answer["message"], "status": str(answer["$status"])}}))
    sys.stderr.write("gh: " + answer["message"] + " (HTTP " + str(answer["$status"]) + ")\\n")
    sys.exit(1)
print(json.dumps(answer))
"""
# gh api options that carry a body, which makes gh send a POST unless a method is named, in every spelling:
# separate (`-f x=1`), attached (`-fx=1`) or with `=` (`--field=x=1`)
BODY_OPTIONS = ("-f", "-F", "--field", "--raw-field", "--input")


def _is_body_option(arg: str) -> bool:
    for option in BODY_OPTIONS:
        if arg == option or arg.startswith(option + "="):
            return True
        if len(option) == 2 and arg.startswith(option) and len(arg) > 2:  # -fkey=value, -Fkey=value
            return True
    return False


CI = "name: swerepo-ci\non: [push]\njobs:\n  ci-ok:\n    runs-on: ubuntu-latest\n    steps: []\n"
# The default branch is `trunk`, on GitHub and in the clone, and the workflow is answered only for `?ref=trunk`: any
# other ref, or none, is a 404: reading the wrong branch, or no particular one, sees no workflow (SeamSpec's reviewer)
BRANCH = "trunk"
CONTENTS = f"GET repos/acme/app/contents/.github/workflows/swerepo-ci.yml?ref={BRANCH}"
DEPENDABOT = ("vulnerability-alerts", "automated-security-fixes")


def _setup(
    tmp_path: Path,
    monkeypatch,
    rulesets: list[dict],
    *,
    workflow: bool = True,
    admin: bool = False,
    ready: tuple[str, ...] = (),
    security: bool = False,
) -> tuple[Path, Path]:
    """The repository on GitHub as acme/app. `workflow`: `swerepo-ci.yml` with `ci-ok` is on the default branch
    `trunk`, as the Contents API answers it (JSON, base64), and only when asked for `?ref=trunk`; `ready`: other
    branches it is on, each answered only for its own `?ref=`. `admin`: the login is an admin, so Dependabot's 404s
    read as off. `security`: GitHub shows private vulnerability reporting, secret scanning and push protection, all
    off, on a public repository."""
    root = tmp_path / "app"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "app"\nrequires-python = ">=3.12"\n')
    subprocess.run([*GIT, "init", "-q", "-b", BRANCH, str(root)], check=True)
    subprocess.run([*GIT, "-C", str(root), "remote", "add", "origin", f"https://github.com/{SLUG}.git"], check=True)
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "gh").write_text(FAKE.format(python=sys.executable))
    (fake / "gh").chmod((fake / "gh").stat().st_mode | stat.S_IEXEC)
    responses = {
        f"GET repos/{SLUG}": {
            "owner": {"login": "dev", "type": "User"},
            "allow_merge_commit": True,
            "default_branch": BRANCH,
            "permissions": {"admin": admin},
        },
        f"GET repos/{SLUG}/rulesets": rulesets,
        f"GET repos/{SLUG}/dependency-graph/sbom": {"sbom": {}},
        f"POST repos/{SLUG}/rulesets": {"id": 9},
        f"PATCH repos/{SLUG}": {},
        "graphql": {
            "data": {
                "repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []}}}
            }
        },
    }
    if workflow:
        responses[CONTENTS] = {"type": "file", "encoding": "base64", "content": base64.b64encode(CI.encode()).decode()}
    for branch in ready:
        responses[CONTENTS.replace(f"?ref={BRANCH}", f"?ref={branch}")] = {
            "type": "file",
            "encoding": "base64",
            "content": base64.b64encode(CI.encode()).decode(),
        }
    if security:
        off = {"status": "disabled"}
        responses[f"GET repos/{SLUG}"]["private"] = False
        responses[f"GET repos/{SLUG}"]["security_and_analysis"] = {
            "secret_scanning": off,
            "secret_scanning_push_protection": off,
        }
        responses[f"GET repos/{SLUG}/private-vulnerability-reporting"] = {"enabled": False}
        responses[f"PUT repos/{SLUG}/private-vulnerability-reporting"] = {}
    for name in DEPENDABOT:
        responses[f"PUT repos/{SLUG}/{name}"] = {}
    for ruleset in rulesets:
        responses[f"GET repos/{SLUG}/rulesets/{ruleset['id']}"] = {**ruleset, "rules": []}
        responses[f"PUT repos/{SLUG}/rulesets/{ruleset['id']}"] = {"id": ruleset["id"]}
    (fake / "responses.json").write_text(json.dumps(responses))
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_DIR", str(fake))
    return root, fake


def _calls(fake: Path) -> list[dict]:
    log = fake / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _method(args: list[str]) -> str:
    """The HTTP method a `gh api` call sends, however the method is spelled: `-X PUT`, `-XPUT`, `--method PUT`,
    `--method=PUT`; with none named, gh sends a POST when the call carries a body."""
    for index, arg in enumerate(args):
        if arg in ("-X", "--method") and index + 1 < len(args):
            return args[index + 1].upper()
        if arg.startswith("--method="):
            return arg.split("=", 1)[1].upper()
        if arg.startswith("-X") and len(arg) > 2:
            return arg[2:].upper()
    return "POST" if any(_is_body_option(arg) for arg in args) else "GET"  # gh's own default


def _changes(calls: list[dict]) -> list[tuple[str, str]]:
    """Every call that isn't on the allow-list, as (method, what): an allow-list, so a change sent any new way
    still counts."""
    found = []
    for call in calls:
        args = call["args"]
        if args[:2] == ["auth", "status"]:
            continue
        if args[:2] == ["api", "graphql"]:
            sent = " ".join(args) + " " + (call.get("body") or "")  # the query may come as an argument or on stdin
            if "mutation" not in sent.lower():
                continue  # a GraphQL query: sent as a POST, but it only reads
            found.append(("GRAPHQL", "mutation"))
            continue
        if args[:1] == ["api"]:
            method = _method(args)
            if method == "GET":
                continue
            path = next((a for a in args[1:] if a.startswith("repos/") or a == "user"), " ".join(args[1:]))
            found.append((method, path))
            continue
        found.append(("GH", " ".join(args[:2])))  # any other gh command (repo edit, pr review, ...)
    return found


def _committed(root: Path, name: str) -> dict:
    return json.loads((root / ".github/swerepo" / name).read_text())


def _body(calls: list[dict], method: str, path: str) -> dict:
    call = next(c for c in calls if c["args"][:1] == ["api"] and _method(c["args"]) == method and path in c["args"])
    return json.loads(call["body"])


def test_github_changes_only_after_a_yes_and_only_swerepos_ruleset(tmp_path: Path, monkeypatch):
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 3, "name": "theirs"}, {"id": 7, "name": "swerepo"}])
    runner = CliRunner()
    check = runner.invoke(app, ["check", "--path", str(root)])
    as_json = runner.invoke(app, ["check", "--path", str(root), "--json"])
    dry = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--dry-run"])
    threads = runner.invoke(app, ["threads", "1", "--path", str(root)])
    assert check.exit_code in (0, 1) and as_json.exit_code in (0, 1) and dry.exit_code == 0
    assert threads.exit_code == 0 and "no open review threads" in threads.output
    assert "apply" in dry.output and "ruleset" in dry.output  # the plan read GitHub and has work to do
    reads = _calls(fake)
    assert any(c["args"][:2] == ["api", "graphql"] for c in reads)  # threads asked
    assert any(c["args"][:1] == ["api"] and c["args"][1:2] != ["graphql"] for c in reads)  # GitHub was read
    assert _changes(reads) == []  # ... and never changed

    before = len(_calls(fake))
    ci = runner.invoke(app, ["check", "--path", str(root), "--ci"])
    assert ci.exit_code in (0, 1) and len(_calls(fake)) == before  # --ci never calls gh

    stopped = runner.invoke(app, ["init", "--path", str(root), "--only", "github"])  # no terminal, no --yes
    assert stopped.exit_code == 2 and _changes(_calls(fake)) == []

    # --yes alone writes the files and never changes GitHub: on a first run, and on a second (SeamSpec de_00bb3c21)
    first = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
    assert first.exit_code == 0, first.output
    assert (root / ".github/swerepo/ruleset.json").is_file() and _changes(_calls(fake)) == []
    second = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
    assert second.exit_code == 0 and "Nothing to do." in second.output and _changes(_calls(fake)) == []
    update = runner.invoke(app, ["update", "--path", str(root), "--only", "github", "--yes"])
    assert update.exit_code == 0 and _changes(_calls(fake)) == []
    plain = runner.invoke(app, ["update", "--path", str(root), "--only", "github"])  # no terminal, no --yes
    assert plain.exit_code in (0, 2) and _changes(_calls(fake)) == []
    # --apply-github without --yes and without a terminal, with something to apply: exit 2, nothing changed
    for command in ("init", "update"):
        unasked = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--apply-github"])
        assert unasked.exit_code == 2 and _changes(_calls(fake)) == []

    done = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7")]
    # what was sent is exactly what the repository now commits: the ruleset in place of "swerepo", not "theirs"
    assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")
    assert _body(calls, "PATCH", f"repos/{SLUG}") == _committed(root, "repo-settings.json")
    # update does the same: in place of "swerepo", never "theirs", with exactly the committed files
    before = len(_calls(fake))
    again = runner.invoke(app, ["update", "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert again.exit_code == 0, again.output
    new = _calls(fake)[before:]
    assert sorted(_changes(new)) == [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7")]
    assert _body(new, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")
    assert _body(new, "PATCH", f"repos/{SLUG}") == _committed(root, "repo-settings.json")

    # with the ruleset files now committed, check compares them with GitHub: still reads only
    for extra in ([], ["--json"]):
        before = len(_calls(fake))
        after = runner.invoke(app, ["check", "--path", str(root), *extra])
        assert after.exit_code in (0, 1)
        new = _calls(fake)[before:]
        assert any(f"repos/{SLUG}/rulesets/7" in c["args"] for c in new) and _changes(new) == []
    before = len(_calls(fake))
    ci = runner.invoke(app, ["check", "--path", str(root), "--ci"])
    assert ci.exit_code in (0, 1) and len(_calls(fake)) == before  # --ci: no gh call, files present or not


@pytest.mark.parametrize("command", ["init", "update"])
def test_without_a_swerepo_ruleset_one_is_created_and_others_left_alone(tmp_path: Path, monkeypatch, command: str):
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 3, "name": "theirs"}])
    runner = CliRunner()
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [("PATCH", f"repos/{SLUG}"), ("POST", f"repos/{SLUG}/rulesets")]
    assert _body(calls, "POST", f"repos/{SLUG}/rulesets") == _committed(root, "ruleset.json")
    assert _body(calls, "PATCH", f"repos/{SLUG}") == _committed(root, "repo-settings.json")


def test_saying_no_in_a_terminal_changes_nothing_on_github(tmp_path: Path, monkeypatch):
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}])
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    runner = CliRunner()
    command = ["init", "--path", str(root), "--only", "github"]
    # the mode, the code owner and whether Copilot reviews pull requests (their defaults), then "Apply?": no
    declined = runner.invoke(app, command, input="\n\n\nn\n")
    assert declined.exit_code == 0 and "Nothing applied." in declined.output
    assert "Copilot reviews pull requests here? [Y/n]" in declined.output  # asked, its default taken
    assert _changes(_calls(fake)) == []
    # yes to the files, then no to the ruleset and no to the merge settings
    files_only = runner.invoke(app, command, input="\n\n\ny\nn\nn\n")
    assert files_only.exit_code == 0, files_only.output
    # both GitHub questions were asked (and answered no), each after showing what it would send
    assert 'Apply ruleset "swerepo" on the default branch?' in files_only.output
    assert "Apply merge settings?" in files_only.output and "GitHub: nothing applied" in files_only.output
    assert (root / ".github/swerepo/ruleset.json").is_file() and _changes(_calls(fake)) == []
    # update in a terminal: no at "Apply?", then no to the ruleset and no to the merge settings
    update = ["update", "--path", str(root), "--only", "github"]
    no_update = runner.invoke(app, update, input="n\n")
    assert no_update.exit_code == 0 and "Nothing applied." in no_update.output and _changes(_calls(fake)) == []
    both_no = runner.invoke(app, update, input="y\nn\nn\n")
    assert both_no.exit_code == 0, both_no.output
    assert 'Apply ruleset "swerepo" on the default branch?' in both_no.output
    assert "Apply merge settings?" in both_no.output and _changes(_calls(fake)) == []
    # --yes in a terminal is still --yes alone: nothing on GitHub, and nothing asked
    for command in ("init", "update"):
        yes = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes"])
        assert yes.exit_code == 0 and "Apply ruleset" not in yes.output and _changes(_calls(fake)) == [], yes.output


@pytest.mark.parametrize("command", ["init", "update"])
def test_a_yes_in_a_terminal_changes_only_swerepos_ruleset_and_the_merge_settings(
    tmp_path: Path, monkeypatch, command: str
):
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 3, "name": "theirs"}, {"id": 7, "name": "swerepo"}])
    runner = CliRunner()
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])  # the files, no GitHub
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    # in a terminal (the mode and code owner now recorded): "Apply?" yes, then yes to the ruleset and the settings
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input="y\ny\ny\n")
    assert done.exit_code == 0, done.output
    assert 'Apply ruleset "swerepo" on the default branch?' in done.output and "Apply merge settings?" in done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7")]
    assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")
    assert _body(calls, "PATCH", f"repos/{SLUG}") == _committed(root, "repo-settings.json")


# what may be sent while the ruleset waits: the merge settings, then Dependabot's alerts before its security updates
NOT_THE_RULESET = [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/vulnerability-alerts"),
                   ("PUT", f"repos/{SLUG}/automated-security-fixes")]  # fmt: skip


def test_only_the_ruleset_waits_until_swerepo_ci_yml_with_ci_ok_is_on_the_default_branch(tmp_path, monkeypatch):
    """Applied before the workflow reporting `ci-ok` is on the branch, a ruleset requiring `ci-ok` locks every pull
    request: so it is never asked about or sent, with `--yes --apply-github` or in a terminal (review P8-S, change 3).
    It waits too when it can't tell: the file can't be read, isn't one SWERepo can parse, or GitHub's default branch
    isn't a name SWERepo can use (SeamSpec's reviewer). The merge settings and Dependabot can't block a pull request,
    so they are sent as when the workflow is there: with `--yes --apply-github`, and in a terminal only after a yes to
    each, alerts before security updates; a terminal no sends nothing (review P8-R, change 1; P8-R02)."""
    from swerepo import cli

    cases = (
        ("missing", None),  # a 404 for ?ref=trunk
        (
            "no ci-ok",
            {"type": "file", "encoding": "base64", "content": base64.b64encode(b"jobs:\n  tests: {}\n").decode()},
        ),
        ("can't read", {"$status": 500, "message": "Server Error"}),  # any other failure: can't tell, so it waits
        ("not a file", [{"type": "file", "name": "swerepo-ci.yml"}]),  # a folder's answer: nothing SWERepo can parse
        ("undecodable", {"type": "file", "encoding": "base64", "content": "//79"}),
        ("no usable default branch", "bad;rm"),  # GitHub's default branch isn't a plain name: never read
    )
    for name, answer in cases:
        (tmp_path / name).mkdir()
        root, fake = _setup(tmp_path / name, monkeypatch, [{"id": 7, "name": "swerepo"}], admin=True)
        responses = json.loads((fake / "responses.json").read_text())
        if name == "no usable default branch":  # GitHub names a branch SWERepo can't use, with the workflow on it
            responses[f"GET repos/{SLUG}"]["default_branch"] = answer
            responses[CONTENTS.replace(f"?ref={BRANCH}", "?ref=bad%3Brm")] = responses[CONTENTS]
        elif answer is None:
            responses.pop(CONTENTS)
        else:
            responses[CONTENTS] = answer
        (fake / "responses.json").write_text(json.dumps(responses))
        runner = CliRunner()
        files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
        assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
        for command in ("init", "update"):
            before = len(_calls(fake))
            done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
            assert done.exit_code == 0, done.output
            assert _changes(_calls(fake)[before:]) == NOT_THE_RULESET, (name, command, done.output)  # in this order
            assert "waiting" in done.output and "rulesets" not in json.dumps(_changes(_calls(fake)))
        # in a terminal, with a file to write so "Apply?" is reached and answered yes (review P8-S14): the file is
        # written, the ruleset is never asked about, and each other change goes only on its own yes
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        for command, removed in (
            ("init", ".github/pull_request_template.md"),
            ("update", ".github/copilot-instructions.md"),
        ):
            alerts = ("PUT", f"repos/{SLUG}/vulnerability-alerts")
            for answers, sent, updates_asked in (
                ("y\ny\ny\ny\n", NOT_THE_RULESET, True),  # yes to each
                ("y\nn\nn\n", [], False),  # no to each: security updates aren't asked without alerts
                ("y\ny\nn\n", [("PATCH", f"repos/{SLUG}")], False),  # merge settings only (SeamSpec's reviewer)
                ("y\nn\ny\nn\n", [alerts], True),  # alerts only
            ):
                (root / removed).unlink()
                before = len(_calls(fake))
                asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input=answers)
                assert asked.exit_code == 0, asked.output
                assert _changes(_calls(fake)[before:]) == sent, (name, command, answers, asked.output)
                assert "Apply?" in asked.output and (root / removed).is_file(), asked.output
                assert "Apply ruleset" not in asked.output and "Apply merge settings?" in asked.output
                assert "Turn on Dependabot alerts?" in asked.output
                assert ("Turn on Dependabot security updates?" in asked.output) is updates_asked  # only after alerts
        monkeypatch.setattr(cli, "_interactive", lambda: False)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def test_init_never_opens_a_pull_request(tmp_path, monkeypatch):
    """After writing files in a repository with commits and a GitHub remote, `init` gives the one ready command that
    opens the setup pull request (`gh pr create` with `--repo`, `--title` and `--body-file`), and never runs any of it,
    with `--yes`, `--yes --apply-github` and a terminal's yes: no `gh pr` call, no commit on any branch, and no push
    (pushes to the GitHub remote land in a local bare repository, which stays empty) (ADR-20261201-8142)."""
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], admin=True)
    for step in (["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), *step], check=True)
    pushed = tmp_path / "pushed.git"  # where a push to github.com would go: it must stay empty
    subprocess.run(["git", "init", "-q", "--bare", str(pushed)], check=True)
    _git(root, "config", f"url.file://{pushed}.pushInsteadOf", f"https://github.com/{SLUG}.git")
    commits = _git(root, "rev-list", "--all")
    runner = CliRunner()
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # a fetch from github.com fails at once, as offline
    for extra, terminal, answers in ((["--yes"], False, None), (["--yes", "--apply-github"], False, None),
                                     ([], True, "y\n" * 12)):  # fmt: skip
        monkeypatch.setattr(cli, "_interactive", lambda terminal=terminal: terminal)
        _git(root, "switch", "-q", BRANCH)
        subprocess.run(["git", "-C", str(root), "branch", "-q", "-D", "swerepo-setup"], capture_output=True)
        _git(root, "clean", "-qfdx", "-e", ".git")
        given = ["init", "--path", str(root), "--only", "docs,github", "--mode", "solo", "--code-owner", "@dev"]
        done = runner.invoke(app, [*given, *extra], input=answers)
        assert done.exit_code == 0, done.output
        # the one ready command is given ...
        assert (
            f"git push -u origin swerepo-setup && gh pr create --repo {SLUG} --base {BRANCH} --head swerepo-setup "
            "--title 'Set the repository up to the SWERepo standard' --body-file "
        ) in done.output, done.output
        # ... and none of it is run: no gh pr call, no commit on any branch, nothing pushed
        assert not [c for c in _changes(_calls(fake)) if c[0] == "GH"], _changes(_calls(fake))
        assert _git(root, "rev-list", "--all") == commits
        assert _git(pushed, "for-each-ref") == ""


@pytest.mark.parametrize("command", ["init", "update"])
@pytest.mark.parametrize("terminal", [False, True])
def test_a_ruleset_that_requires_no_ci_ok_is_applied_without_it(tmp_path: Path, monkeypatch, command, terminal):
    """A committed ruleset that requires no `ci-ok` doesn't wait for the workflow: `init` and `update` apply it with
    `--yes --apply-github`, and with a terminal's yes to each (SeamSpec's reviewer)."""
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], workflow=False)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"]).exit_code == 0
    ruleset = _committed(root, "ruleset.json")
    ruleset["rules"] = [rule for rule in ruleset["rules"] if rule["type"] != "required_status_checks"]
    (root / ".github/swerepo/ruleset.json").write_text(json.dumps(ruleset, indent=2) + "\n")
    if terminal:
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        # Apply? yes, then yes to the ruleset and the merge settings (Dependabot: no admin access, so not asked)
        done = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input="y\ny\ny\n")
        assert 'Apply ruleset "swerepo" on the default branch?' in done.output, done.output
    else:
        done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7")]
    assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")


@pytest.mark.parametrize("command", ["init", "update"])
def test_dependabot_is_turned_on_with_exactly_two_puts_and_only_after_its_own_yes(tmp_path, monkeypatch, command):
    """Dependabot's switches, off for an admin: `--yes --apply-github` sends exactly the two PUTs, with no body, alerts
    first, beside the ruleset and merge settings. In a terminal, each PUT is sent only after its own yes; security
    updates are asked only once alerts are on or turned on in that run, since GitHub refuses them otherwise (422, the
    owner's check on 2026-11-27; review P8-S, change 4)."""
    from swerepo import cli

    (tmp_path / "flags").mkdir()
    root, fake = _setup(tmp_path / "flags", monkeypatch, [{"id": 7, "name": "swerepo"}], admin=True)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"]).exit_code == 0
    assert _changes(_calls(fake)) == []
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [
        ("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/automated-security-fixes"),
        ("PUT", f"repos/{SLUG}/rulesets/7"), ("PUT", f"repos/{SLUG}/vulnerability-alerts"),
    ]  # fmt: skip
    dependabot = [path for method, path in _changes(calls) if path.endswith(DEPENDABOT)]
    assert dependabot == [f"repos/{SLUG}/vulnerability-alerts", f"repos/{SLUG}/automated-security-fixes"]  # in order
    puts = [c for c in calls if c["args"][:1] == ["api"] and _method(c["args"]) == "PUT" and any(
        name in c["args"] for name in (f"repos/{SLUG}/vulnerability-alerts", f"repos/{SLUG}/automated-security-fixes")
    )]  # fmt: skip
    assert len(puts) == 2 and all(c["body"] is None for c in puts)

    for folder, answers, sent in (
        ("alerts-only", "y\nn\nn\ny\nn\n", [("PUT", f"repos/{SLUG}/vulnerability-alerts")]),  # alerts yes, updates no
        ("none", "y\nn\nn\nn\n", []),  # alerts no: security updates aren't asked, and nothing is sent
        # yes to both: alerts are sent before security updates (SeamSpec's reviewer)
        (
            "both",
            "y\nn\nn\ny\ny\n",
            [("PUT", f"repos/{SLUG}/vulnerability-alerts"), ("PUT", f"repos/{SLUG}/automated-security-fixes")],
        ),
        # alerts already on (GET 204): security updates are asked directly, and a yes sends them (review P8-S14)
        ("already-on", "y\nn\nn\ny\n", [("PUT", f"repos/{SLUG}/automated-security-fixes")]),
        # alerts already on, and a no to security updates: nothing is sent (SeamSpec's reviewer)
        ("already-on-no", "y\nn\nn\nn\n", []),
    ):
        (tmp_path / folder).mkdir()
        root, fake = _setup(tmp_path / folder, monkeypatch, [{"id": 7, "name": "swerepo"}], admin=True)
        if folder.startswith("already-on"):
            responses = json.loads((fake / "responses.json").read_text())
            responses[f"GET repos/{SLUG}/vulnerability-alerts"] = {}
            (fake / "responses.json").write_text(json.dumps(responses))
        monkeypatch.setattr(cli, "_interactive", lambda: False)
        assert runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"]).exit_code == 0
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        # Apply? yes; the ruleset no, the merge settings no, then Dependabot's switches as given
        done = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input=answers)
        assert done.exit_code == 0, done.output
        assert ("Turn on Dependabot alerts?" in done.output) is (not folder.startswith("already-on"))
        assert ("Turn on Dependabot security updates?" in done.output) is (folder != "none")
        assert _changes(_calls(fake)) == sent  # in the order sent: alerts before security updates


def test_every_spelling_of_a_change_is_caught():
    """The allow-list itself: what a change can look like on gh's command line."""
    path = f"repos/{SLUG}"
    for args in (["api", "-X", "PUT", path], ["api", "-XPUT", path], ["api", "--method", "PATCH", path],
                 ["api", "--method=PATCH", path], ["api", path, "-f", "x=1"], ["api", path, "-fx=1"],
                 ["api", path, "-Fx=1"], ["api", path, "--field=x=1"], ["api", path, "--raw-field=x=1"],
                 ["api", path, "--input=-"], ["api", path, "--input", "-"], ["repo", "edit"]):  # fmt: skip
        assert _changes([{"args": args, "body": None}]), args
    mutation = {"args": ["api", "graphql", "--input", "-"], "body": '{"query": "mutation { x }"}'}
    assert _changes([mutation]) == [("GRAPHQL", "mutation")]
    for args in (["api", path], ["api", "-X", "GET", path], ["api", "-XGET", path], ["auth", "status"],
                 ["api", "graphql", "-f", "query=query { x }"]):  # fmt: skip
        assert not _changes([{"args": args, "body": None}]), args


def test_a_mutation_on_stdin_is_seen_however_input_is_spelled(tmp_path: Path, monkeypatch):
    """Through the fake gh itself: the body it logs is what the allow-list judges."""
    _, fake = _setup(tmp_path, monkeypatch, [])
    body = json.dumps({"query": 'mutation { resolveReviewThread(input: {threadId: "x"}) { thread { id } } }'})
    for spelling in (["--input", "-"], ["--input=-"]):
        before = len(_calls(fake))
        subprocess.run(["gh", "api", "graphql", *spelling], input=body, text=True, capture_output=True, check=False)
        sent = _calls(fake)[before:]
        assert sent and sent[0]["body"] == body, spelling
        assert _changes(sent) == [("GRAPHQL", "mutation")], spelling


PROTECTED = ["--protected-branches", "develop,release"]


def _include(ruleset: dict) -> list[str]:
    return ruleset["conditions"]["ref_name"]["include"]


@pytest.mark.parametrize("command", ["init", "update"])
def test_each_ruleset_goes_with_only_its_ready_branches_and_waits_while_none_is(tmp_path: Path, monkeypatch, command):
    """With protected branches, `swerepo` (the default and integration branches) and `swerepo-release` (the release
    branches) are two rulesets. Each is sent only with the branches `swerepo-ci.yml` with `ci-ok` is on, read per
    branch (`?ref=<branch>`), cut from the committed file; while none of its branches has it, it isn't asked about or
    sent. `swerepo-release` is created when GitHub has none and updated in place when it has one, never touching
    another ruleset; a terminal asks it on its own (review P9-D, change 1)."""
    from swerepo import cli

    theirs = {"id": 3, "name": "theirs"}
    root, fake = _setup(tmp_path, monkeypatch, [theirs, {"id": 7, "name": "swerepo"}], workflow=False,
                        ready=("develop",))  # fmt: skip
    runner = CliRunner()
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", *PROTECTED])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    assert _include(_committed(root, "ruleset.json")) == ["~DEFAULT_BRANCH", "refs/heads/develop"]
    assert _include(_committed(root, "ruleset-release.json")) == ["refs/heads/release"]
    # only develop is ready: swerepo goes with develop alone, swerepo-release waits and says why
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert sorted(_changes(calls)) == [("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7")]
    assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == {
        **_committed(root, "ruleset.json"),
        "conditions": {"ref_name": {"include": ["refs/heads/develop"], "exclude": []}},
    }
    assert _body(calls, "PATCH", f"repos/{SLUG}") == _committed(root, "repo-settings.json")
    waits = [line for line in done.output.splitlines() if '"swerepo-release"' in line]
    assert waits and all("waiting" in line and "swerepo-ci.yml isn't on release" in line for line in waits), waits
    assert f"protects {BRANCH} once swerepo-ci.yml is there" in done.output  # the default branch: a note, not a failure

    # every branch ready, swerepo-release not on GitHub: created; then, once there, updated in place
    for folder, live, sent in (
        ("create", [], ("POST", f"repos/{SLUG}/rulesets")),
        ("in-place", [{"id": 8, "name": "swerepo-release"}], ("PUT", f"repos/{SLUG}/rulesets/8")),
    ):
        (tmp_path / folder).mkdir()
        rulesets = [theirs, {"id": 7, "name": "swerepo"}, *live]
        root, fake = _setup(tmp_path / folder, monkeypatch, rulesets, ready=("develop", "release"))
        monkeypatch.setattr(cli, "_interactive", lambda: False)
        assert runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", *PROTECTED]).exit_code == 0
        done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
        assert done.exit_code == 0, done.output
        calls = _calls(fake)
        assert sorted(_changes(calls)) == sorted([("PATCH", f"repos/{SLUG}"), ("PUT", f"repos/{SLUG}/rulesets/7"),
                                                  sent])  # fmt: skip
        assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")
        assert _body(calls, sent[0], sent[1]) == _committed(root, "ruleset-release.json")
        # in a terminal, swerepo-release is asked on its own: no sends nothing, yes sends exactly the file
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        for answers, expected in (("y\nn\nn\nn\n", []), ("y\nn\ny\nn\n", [sent])):  # Apply?, swerepo, release, settings
            (root / ".github/pull_request_template.md").unlink()  # a file to write, so "Apply?" is reached
            before = len(_calls(fake))
            asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input=answers)
            assert asked.exit_code == 0, asked.output
            assert 'Apply ruleset "swerepo-release" on the release branches?' in asked.output
            new = _calls(fake)[before:]
            assert _changes(new) == expected, (folder, answers, asked.output)
            if expected:
                assert _body(new, sent[0], sent[1]) == _committed(root, "ruleset-release.json")


@pytest.mark.parametrize("command", ["init", "update"])
def test_a_ruleset_never_drops_a_branch_github_protects_or_one_whose_state_cant_be_read(tmp_path, monkeypatch, command):
    """Cutting a ruleset to its ready branches never opens a branch (review P9-F01): one that GitHub's live `swerepo`
    already protects stays in what is sent, though `swerepo-ci.yml` is gone from it, and while a branch's state can't
    be read the ruleset waits, nothing sent for it."""
    both = {"ref_name": {"include": ["~DEFAULT_BRANCH", "refs/heads/develop"], "exclude": []}}
    live = {"id": 7, "name": "swerepo", "enforcement": "active", "rules": [], "conditions": both}
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], workflow=False, ready=("develop",))
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", *PROTECTED]).exit_code == 0
    responses = json.loads((fake / "responses.json").read_text())
    responses[f"GET repos/{SLUG}/rulesets/7"] = live
    (fake / "responses.json").write_text(json.dumps(responses))
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    calls = _calls(fake)
    assert _body(calls, "PUT", f"repos/{SLUG}/rulesets/7") == _committed(root, "ruleset.json")  # trunk kept
    assert f"keeps protecting {BRANCH}" in done.output
    responses[CONTENTS] = {"$status": 502, "message": "Bad Gateway"}  # trunk's state can't be read: swerepo waits
    (fake / "responses.json").write_text(json.dumps(responses))
    before = len(_calls(fake))
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    assert not [c for c in _changes(_calls(fake)[before:]) if "rulesets" in c[1]], done.output


@pytest.mark.parametrize("command", ["init", "update"])
def test_the_security_settings_go_each_after_its_own_yes_push_protection_after_scanning(tmp_path, monkeypatch, command):
    """Private vulnerability reporting, secret scanning and push protection, off on a public repository: `--yes`
    alone sends nothing; `--yes --apply-github` sends exactly `PUT repos/<repo>/private-vulnerability-reporting` with
    no body, then `PATCH repos/<repo>` with secret scanning alone, then with push protection alone, never
    `advanced_security`. In a terminal each goes only after its own yes; push protection is asked only once secret
    scanning is on or turned on in that run (review P9-D, change 5)."""
    from swerepo import cli

    scanning = {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}}
    pushing = {"security_and_analysis": {"secret_scanning_push_protection": {"status": "enabled"}}}
    reporting = ("PUT", f"repos/{SLUG}/private-vulnerability-reporting")
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], security=True)
    runner = CliRunner()
    # the security component recorded beside github: its SECURITY.md sends reports to GitHub
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "security,github", "--yes"])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    before = len(_calls(fake))
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    new = _calls(fake)[before:]
    assert _changes(new) == [("PUT", f"repos/{SLUG}/rulesets/7"), ("PATCH", f"repos/{SLUG}"), reporting,
                             ("PATCH", f"repos/{SLUG}"), ("PATCH", f"repos/{SLUG}")]  # fmt: skip
    patches = [json.loads(c["body"]) for c in new if c["args"][:1] == ["api"] and _method(c["args"]) == "PATCH"]
    assert patches == [_committed(root, "repo-settings.json"), scanning, pushing]
    put = next(c for c in new if f"repos/{SLUG}/private-vulnerability-reporting" in c["args"])
    assert put["body"] is None and "advanced_security" not in json.dumps([c["body"] for c in new])

    monkeypatch.setattr(cli, "_interactive", lambda: True)
    for answers, sent, push_asked in (
        ("y\nn\nn\ny\nn\nn\n", [reporting], False),  # reporting yes, scanning no: push protection isn't asked
        ("y\nn\nn\nn\ny\nn\n", [("PATCH", f"repos/{SLUG}")], True),  # scanning only
        ("y\nn\nn\nn\ny\ny\n", [("PATCH", f"repos/{SLUG}")] * 2, True),  # scanning, then push protection
    ):
        (root / ".github/pull_request_template.md").unlink()  # a file to write, so "Apply?" is reached
        before = len(_calls(fake))
        # Apply? yes; the ruleset no, the merge settings no, then the three as given
        asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input=answers)
        assert asked.exit_code == 0, asked.output
        assert "Turn on private vulnerability reporting?" in asked.output and "Turn on secret scanning?" in asked.output
        assert ("Turn on push protection?" in asked.output) is push_asked, asked.output
        new = _calls(fake)[before:]
        assert _changes(new) == sent, (answers, asked.output)
        bodies = [json.loads(c["body"]) for c in new if c["args"][:1] == ["api"] and _method(c["args"]) == "PATCH"]
        assert bodies == [scanning, pushing][: len(bodies)]


def _security(fake: Path, **changes) -> None:
    """Change what the fake GitHub shows: `private`, `scanning` (the status of secret scanning)."""
    responses = json.loads((fake / "responses.json").read_text())
    repo = responses[f"GET repos/{SLUG}"]
    if "private" in changes:
        repo["private"] = changes["private"]
    if "scanning" in changes:
        repo["security_and_analysis"]["secret_scanning"] = {"status": changes["scanning"]}
    (fake / "responses.json").write_text(json.dumps(responses))


@pytest.mark.parametrize("command", ["init", "update"])
def test_each_security_setting_is_asked_only_where_it_applies(tmp_path: Path, monkeypatch, command: str):
    """Push protection with secret scanning already on is asked directly, secret scanning not at all. Private
    vulnerability reporting is never asked or sent on a private repository (secret scanning and push protection still
    are, as GitHub shows them), nor where `SECURITY.md` gives another contact. Without the security component
    recorded, or set up in that run, none of the three is asked or sent (review P9-D, change 5; P9-D13, P9-F04)."""
    from swerepo import cli

    pushing = {"security_and_analysis": {"secret_scanning_push_protection": {"status": "enabled"}}}
    patch = ("PATCH", f"repos/{SLUG}")
    runner = CliRunner()
    cases = (
        # (folder, what GitHub shows, SECURITY.md, components, terminal answers after the ruleset and settings' no,
        #  questions asked, changes sent); --yes --apply-github sends one change per question
        ("scanning-on", {"scanning": "enabled"}, None, "security,github", "n\ny\n",
         ["reporting", "push"], [patch]),  # reporting no, push protection yes
        ("scanning-on-no", {"scanning": "enabled"}, None, "security,github", "n\nn\n", ["reporting", "push"], []),
        ("private", {"private": True}, None, "security,github", "y\ny\n", ["scanning", "push"], [patch, patch]),
        ("other-contact", {}, "Please email security@example.com.\n", "security,github", "n\nn\n",
         ["scanning"], []),  # secret scanning no: push protection isn't asked
        ("no-security", {}, None, "github", "", [], []),
    )  # fmt: skip
    questions = {"reporting": "Turn on private vulnerability reporting?", "scanning": "Turn on secret scanning?",
                 "push": "Turn on push protection?"}  # fmt: skip
    for folder, shown, policy, components, answers, asked_names, sent in cases:
        (tmp_path / folder).mkdir()
        root, fake = _setup(tmp_path / folder, monkeypatch, [{"id": 7, "name": "swerepo"}], security=True)
        _security(fake, **shown)
        if policy is not None:
            (root / "SECURITY.md").write_text(f"# Security\n\n{policy}")
        monkeypatch.setattr(cli, "_interactive", lambda: False)
        files = runner.invoke(app, ["init", "--path", str(root), "--only", components, "--yes"])
        assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
        # --yes --apply-github sends only what applies here
        before = len(_calls(fake))
        done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
        assert done.exit_code == 0, done.output
        security = [c for c in _changes(_calls(fake)[before:]) if c[1] != f"repos/{SLUG}/rulesets/7"][1:]  # after
        applies = set(asked_names) | ({"push"} if "scanning" in asked_names else set())  # push follows scanning
        expected = [("PUT", f"repos/{SLUG}/private-vulnerability-reporting")] if "reporting" in applies else []
        expected += [patch] * len([n for n in ("scanning", "push") if n in applies])
        assert security == expected, (folder, done.output)  # the merge settings' PATCH comes first, left out above
        # in a terminal: only the questions that apply, each change only after its own yes
        (tmp_path / f"{folder}-t").mkdir()
        root, fake = _setup(tmp_path / f"{folder}-t", monkeypatch, [{"id": 7, "name": "swerepo"}], security=True)
        _security(fake, **shown)
        if policy is not None:
            (root / "SECURITY.md").write_text(f"# Security\n\n{policy}")
        assert runner.invoke(app, ["init", "--path", str(root), "--only", components, "--yes"]).exit_code == 0
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        (root / ".github/pull_request_template.md").unlink()  # a file to write, so "Apply?" is reached
        before = len(_calls(fake))
        asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input="y\nn\nn\n" + answers)
        assert asked.exit_code == 0, asked.output
        for name, question in questions.items():
            assert (question in asked.output) is (name in asked_names), (folder, name, asked.output)
        new = _calls(fake)[before:]
        assert _changes(new) == sent, (folder, asked.output)
        if folder == "scanning-on":
            bodies = [json.loads(c["body"]) for c in new if c["args"][:1] == ["api"] and _method(c["args"]) == "PATCH"]
            assert bodies == [pushing]
    # a first run that leaves security out (`--only github` on a new repository) asks for none of them (P9-F04)
    (tmp_path / "first").mkdir()
    root, fake = _setup(tmp_path / "first", monkeypatch, [{"id": 7, "name": "swerepo"}], security=True)
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    done = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    assert [c for c in _changes(_calls(fake)) if "rulesets" not in c[1]] == [patch], done.output  # merge settings


# Phase 10 (review P10-D, changes C.3 and D; ADR-20261204-8a90 points 4 and 5)
RULES = f"GET repos/{SLUG}/rules/branches/{BRANCH}"
SETUP = f"repos/{SLUG}/code-scanning/default-setup"
ORG_CODEQL = [
    {
        "type": "code_scanning",
        "parameters": {"code_scanning_tools": [{"tool": "CodeQL"}]},
        "ruleset_source_type": "Organization",
        "ruleset_id": 1,
    }
]
RIGHTS = "Must have admin rights to Repository."
FREE = "Upgrade to GitHub Pro or make this repository public to enable this feature."


def _answer(fake: Path, answers: dict) -> None:
    """Change what the fake GitHub answers, key by key."""
    responses = json.loads((fake / "responses.json").read_text())
    responses.update(answers)
    (fake / "responses.json").write_text(json.dumps(responses))


@pytest.mark.parametrize("command", ["init", "update"])
def test_codeql_default_setup_goes_only_after_its_own_yes(tmp_path: Path, monkeypatch, command: str):
    """Where an active rule on a protected branch requires CodeQL and its default setup isn't configured, `check` and
    `init --dry-run` only read (the branch's rules and the setup, with GET); `--yes` alone sends nothing; `--yes
    --apply-github` sends, after the ruleset and the merge settings, exactly `PATCH
    repos/<repo>/code-scanning/default-setup` with `{"state": "configured"}`; in a terminal it goes only after its own
    yes. GitHub saying the person isn't an admin is a note, and the writes still go. Without the rule, nothing is
    offered."""
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}])
    _answer(fake, {RULES: ORG_CODEQL, f"GET {SETUP}": {"state": "not-configured", "languages": ["python"]},
                   f"PATCH {SETUP}": {"run_id": 1}})  # fmt: skip
    runner = CliRunner()
    for args in (["check", "--path", str(root)], ["init", "--path", str(root), "--only", "github", "--dry-run"]):
        read = runner.invoke(app, args)
        assert read.exit_code in (0, 1), read.output
    reads = _calls(fake)
    branch_rules = f"repos/{SLUG}/rules/branches/{BRANCH}"
    assert any(a.startswith(branch_rules) for c in reads for a in c["args"])  # the branch's rules were read
    assert any(SETUP in c["args"] for c in reads) and _changes(reads) == []  # ... and the setup, GET only
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    alone = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes"])
    assert alone.exit_code == 0 and _changes(_calls(fake)) == [], alone.output

    before = len(_calls(fake))
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    assert "you're not an admin here" in done.output  # a note before asking, never a block
    new = _calls(fake)[before:]
    assert _changes(new) == [("PUT", f"repos/{SLUG}/rulesets/7"), ("PATCH", f"repos/{SLUG}"), ("PATCH", SETUP)]
    assert _body(new, "PATCH", SETUP) == {"state": "configured"}

    monkeypatch.setattr(cli, "_interactive", lambda: True)
    for answers, sent in (("y\nn\nn\nn\n", []), ("y\nn\nn\ny\n", [("PATCH", SETUP)])):
        (root / ".github/pull_request_template.md").unlink()  # a file to write, so "Apply?" is reached
        before = len(_calls(fake))
        # Apply? yes; the ruleset no, the merge settings no, then CodeQL as given
        asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input=answers)
        assert asked.exit_code == 0, asked.output
        assert "Turn on CodeQL's default setup?" in asked.output
        assert _changes(_calls(fake)[before:]) == sent, (answers, asked.output)

    # never offered: without the rule; with the setup already configured; with no language for it to scan; or when
    # a workflow of the repository's own already runs CodeQL (GitHub's default setup would clash with it)
    workflow = root / ".github/workflows/codeql.yml"
    for case, answers in (("no rule", {RULES: []}),
                          ("configured", {f"GET {SETUP}": {"state": "configured", "languages": ["python"]}}),
                          ("no language", {f"GET {SETUP}": {"state": "not-configured", "languages": []}}),
                          ("own workflow", {})):  # fmt: skip
        _answer(fake, {RULES: ORG_CODEQL, f"GET {SETUP}": {"state": "not-configured", "languages": ["python"]}})
        _answer(fake, answers)
        if case == "own workflow":
            workflow.parent.mkdir(parents=True, exist_ok=True)
            workflow.write_text("jobs:\n  analyze:\n    steps:\n      - uses: github/codeql-action/init@v3\n")
        before = len(_calls(fake))
        plain = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
        assert plain.exit_code == 0, (case, plain.output)
        assert ("PATCH", SETUP) not in _changes(_calls(fake)[before:]), case


@pytest.mark.parametrize("command", ["init", "update"])
def test_a_refused_write_stops_the_runs_other_writes_and_exits_1(tmp_path: Path, monkeypatch, command: str):
    """When GitHub refuses a write for missing rights, nothing more is sent in that run, the run says why, and it
    exits 1 because applying was asked (`--yes --apply-github`, or a yes in a terminal, where no more questions
    follow). `--yes` alone asks nothing, sends nothing and exits 0."""
    from swerepo import cli

    root, fake = _setup(tmp_path, monkeypatch, [{"id": 3, "name": "theirs"}])
    _answer(fake, {f"POST repos/{SLUG}/rulesets": {"$status": 403, "message": RIGHTS}})
    runner = CliRunner()
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes"])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    alone = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes"])
    assert alone.exit_code == 0 and _changes(_calls(fake)) == [], alone.output

    before = len(_calls(fake))
    done = runner.invoke(app, [command, "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 1, done.output
    assert _changes(_calls(fake)[before:]) == [("POST", f"repos/{SLUG}/rulesets")]  # the merge settings never sent
    assert "needs a repository admin, or a role that can edit rules" in done.output
    assert "Nothing to do." not in done.output

    monkeypatch.setattr(cli, "_interactive", lambda: True)
    (root / ".github/pull_request_template.md").unlink()  # a file to write, so "Apply?" is reached
    before = len(_calls(fake))
    asked = runner.invoke(app, [command, "--path", str(root), "--only", "github"], input="y\ny\ny\n")
    assert asked.exit_code == 1, asked.output
    assert 'Apply ruleset "swerepo"' in asked.output and "Apply merge settings?" not in asked.output
    assert _changes(_calls(fake)[before:]) == [("POST", f"repos/{SLUG}/rulesets")]


def test_a_later_write_refused_for_rights_stops_the_ones_after_it(tmp_path: Path, monkeypatch):
    """A refusal for missing rights part way through (Dependabot alerts, after the ruleset and the merge settings went)
    stops the writes after it: Dependabot security updates and the security settings are never sent, and the run
    exits 1."""
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], admin=True, security=True)
    _answer(fake, {f"PUT repos/{SLUG}/vulnerability-alerts": {"$status": 403, "message": RIGHTS}})
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--path", str(root), "--only", "security,github", "--yes"]).exit_code == 0
    before = len(_calls(fake))
    done = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 1, done.output
    sent = _changes(_calls(fake)[before:])
    assert sent[-1] == ("PUT", f"repos/{SLUG}/vulnerability-alerts"), sent  # nothing after the refused write
    assert ("PUT", f"repos/{SLUG}/rulesets/7") in sent and ("PATCH", f"repos/{SLUG}") in sent  # sent before it
    assert "needs a repository admin, or a role that can edit rules" in done.output


def test_refusals_that_are_not_failures_exit_0(tmp_path: Path, monkeypatch):
    """An organisation's enforced setting is a note: the run's other writes still go, and it exits 0. GitHub Free's
    refusal to read the rulesets says "Nothing applied" with the cause, never "Nothing to do.": exit 0 with `--yes`
    alone and with `--dry-run`, exit 1 with `--yes --apply-github`; nothing is sent in any of them."""
    root, fake = _setup(tmp_path, monkeypatch, [{"id": 7, "name": "swerepo"}], security=True)
    enforced = {"$status": 422, "message": "Private vulnerability reporting is enforced by your organization's policy"}
    _answer(fake, {f"PUT repos/{SLUG}/private-vulnerability-reporting": enforced})
    runner = CliRunner()
    files = runner.invoke(app, ["init", "--path", str(root), "--only", "security,github", "--yes"])
    assert files.exit_code == 0 and _changes(_calls(fake)) == [], files.output
    before = len(_calls(fake))
    done = runner.invoke(app, ["init", "--path", str(root), "--only", "github", "--yes", "--apply-github"])
    assert done.exit_code == 0, done.output
    assert "set by your organisation" in done.output
    assert _changes(_calls(fake)[before:]) == [("PUT", f"repos/{SLUG}/rulesets/7"), ("PATCH", f"repos/{SLUG}"),
                                               ("PUT", f"repos/{SLUG}/private-vulnerability-reporting"),
                                               ("PATCH", f"repos/{SLUG}"), ("PATCH", f"repos/{SLUG}")]  # fmt: skip

    (tmp_path / "free").mkdir()
    free_root, free = _setup(tmp_path / "free", monkeypatch, [])
    _answer(free, {f"GET repos/{SLUG}/rulesets": {"$status": 403, "message": FREE}})
    base = ["init", "--path", str(free_root), "--only", "github", "--mode", "solo", "--code-owner", "@dev"]
    assert runner.invoke(app, [*base, "--yes"]).exit_code == 0  # the files
    again = runner.invoke(app, [*base, "--yes"])
    assert again.exit_code == 0, again.output
    assert "Nothing to do." not in again.output and "Nothing applied: rulesets need a public repository" in again.output
    dry = runner.invoke(app, [*base, "--dry-run", "--apply-github"])
    assert dry.exit_code == 0 and "Nothing to do." not in dry.output, dry.output
    assert "Nothing applied: rulesets need a public repository" in dry.output
    asked = runner.invoke(app, [*base, "--yes", "--apply-github"])
    assert asked.exit_code == 1 and "Nothing applied: rulesets need" in asked.output, asked.output
    assert _changes(_calls(free)) == []
