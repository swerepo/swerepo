"""Review P8-R (CODE_REVIEW.md): eight changes before 0.1.0, found setting up an established repository end to end."""

import datetime
import json
from pathlib import Path

import pytest
from fake_gh import FakeGh
from repo_helpers import commit, git, git_init, make
from typer.testing import CliRunner

from swerepo import cli as cli_module
from swerepo import github
from swerepo.blocks import file_fingerprint
from swerepo.check import CHANGED as CHECK_CHANGED
from swerepo.check import OK, run_check
from swerepo.cli import app
from swerepo.init import CURRENT, HOSTS, apply, make_plan
from swerepo.state import Record, State

TODAY = datetime.date(2026, 12, 1)
PYPROJECT = '[project]\nname = "app"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
SLUG = "acme/app"
SETTINGS = ".github/swerepo/repo-settings.json"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = git_init(tmp_path / "app")
    make(root, {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n", "tests/test_app.py": "def test_x(): pass\n"})
    return root


def run(*args: str, terminal: bool = False, monkeypatch=None, given: str | None = None):
    if monkeypatch is not None:
        monkeypatch.setattr(cli_module, "_interactive", lambda: terminal)
    return CliRunner().invoke(app, list(args), input=given)


def on_github(root: Path, tmp_path: Path, monkeypatch, **repo) -> FakeGh:
    git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
    fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}, "default_branch": "main",
                                   "allow_merge_commit": True, "allow_squash_merge": True, "allow_rebase_merge": True,
                                   "delete_branch_on_merge": False, "allow_auto_merge": False, "private": True,
                                   "permissions": {"admin": True}, **repo})  # fmt: skip
    fake.set(f"GET repos/{SLUG}/rulesets", [])
    fake.set("GET users/dev", {"login": "dev", "type": "User"})
    return fake


class TestChange5Editors:
    def test_all_means_every_editor_in_order(self, project: Path):
        done = run("init", "--path", str(project), "--only", "agents", "--editors", "ALL", "--yes")
        assert done.exit_code == 0, done.output
        assert State.load(project).hosts == list(HOSTS)

    def test_all_with_others_is_wrong_usage(self, project: Path):
        wrong = run("init", "--path", str(project), "--only", "agents", "--editors", "all, claude", "--dry-run")
        assert wrong.exit_code == 2 and "all means every editor; it can't go with others" in wrong.output

    def test_the_question_shows_real_names_and_takes_all(self, project: Path, monkeypatch):
        done = run("init", "--path", str(project), "--only", "agents", terminal=True, monkeypatch=monkeypatch,
                   given="all\ny\n")  # fmt: skip
        assert done.exit_code == 0, done.output
        assert ("Editors in use: Claude Code (claude), Cursor (cursor), VS Code Copilot (vscode), Antigravity "
                "(antigravity), Gemini CLI (gemini). Type all, none, or a list [none]:") in done.output  # fmt: skip
        assert State.load(project).hosts == list(HOSTS)


class TestChange8Dependabot:
    @pytest.mark.parametrize(("lockfile", "ecosystem"), [(True, "uv"), (False, "pip")])
    def test_python_minor_and_patch_are_grouped_actions_are_not(self, tmp_path: Path, lockfile: bool, ecosystem: str):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT, **({"uv.lock": "version = 1\n"} if lockfile else {})})
        apply(make_plan(root, today=TODAY, only=["github"], code_owner="@dev"), root)
        text = (root / ".github/dependabot.yml").read_text()
        actions, python = text.split("\nupdates:\n", 1)[1].split("  - package-ecosystem: ")[1:]
        assert actions.startswith("github-actions\n") and "groups:" not in actions
        assert python.startswith(f"{ecosystem}\n")
        assert python.endswith(
            '    groups:\n      minor-and-patch:\n        patterns: ["*"]\n        update-types: [minor, patch]\n'
        )
        assert State.load(root).files()[".github/dependabot.yml"].template == "github/dependabot@2"


class TestChange2BranchDeletion:
    @pytest.mark.parametrize("live", [True, False])
    def test_created_from_the_live_repository(self, project: Path, tmp_path: Path, monkeypatch, live: bool):
        on_github(project, tmp_path, monkeypatch, delete_branch_on_merge=live)
        apply(make_plan(project, today=TODAY, only=["github"], code_owner="@dev", read_github=True), project)
        assert json.loads((project / SETTINGS).read_text())["delete_branch_on_merge"] is live
        assert State.load(project).files()[SETTINGS].template == "github/repo-settings@2"

    def test_without_github_merged_branches_are_kept(self, project: Path):
        apply(make_plan(project, today=TODAY, only=["github"], code_owner="@dev"), project)
        assert json.loads((project / SETTINGS).read_text())["delete_branch_on_merge"] is False

    def test_an_existing_file_is_never_read_from_github_again(self, project: Path, tmp_path: Path, monkeypatch):
        apply(make_plan(project, today=TODAY, only=["github"], code_owner="@dev"), project)  # kept: false
        commit(project, "set up")
        on_github(project, tmp_path, monkeypatch, delete_branch_on_merge=True)
        found = make_plan(project, today=TODAY, only=["github"], code_owner="@dev", read_github=True)
        assert next(a for a in found.actions if a.path == SETTINGS).verb == CURRENT
        assert json.loads((project / SETTINGS).read_text())["delete_branch_on_merge"] is False

    def test_an_at_1_file_edited_to_keep_branches_is_current_after_one_update(self, project: Path):
        """The established repository's case (P8-R04): written by repo-settings@1 (always deleted), then edited by
        the person to keep branches; `check` called it "changed by you" on every run."""
        apply(make_plan(project, today=TODAY, only=["github"], code_owner="@dev"), project)
        state = State.load(project)
        record = state.files()[SETTINGS]
        older = github.as_text(github.BUILDERS["github/repo-settings@1"](github.Settings("solo", "@dev")))
        mark = file_fingerprint(older, "github/repo-settings@1")
        old_inputs = {k: v for k, v in (record.inputs or {}).items() if k != "delete_branch_on_merge"}  # before P8-R
        state.set_file(SETTINGS, Record("github/repo-settings@1", mark, mark, old_inputs))
        state.save(project)
        mine = older.replace('"delete_branch_on_merge": true', '"delete_branch_on_merge": false')
        (project / SETTINGS).write_text(mine)
        commit(project, "set up, branches kept")

        def changed() -> list[str]:
            return [f.item for f in run_check(project, only=["github"]).findings if f.status == CHECK_CHANGED]

        assert changed() == ["github.file:" + SETTINGS]
        before = (project / SETTINGS).read_bytes()
        done = run("update", "--path", str(project), "--only", "github", "--yes")
        assert done.exit_code == 0, done.output
        assert (project / SETTINGS).read_bytes() == before  # nothing of the person's is written
        assert State.load(project).files()[SETTINGS].template == "github/repo-settings@2"
        assert changed() == []
        assert {f.item: f for f in run_check(project, only=["github"]).findings}["github.repo-settings"].status == OK


class TestChange4OneGitHubStep:
    from swerepo import check as _check

    RULESET = _check.Finding("github", "github.ruleset", _check.MISSING, "waits", blocking=True,
                             fix=_check.RULESET_WAITS)  # fmt: skip
    SETTINGS = _check.Finding("github", "github.merge-settings", _check.MISSING, "not applied", blocking=True,
                              fix=_check.APPLY)  # fmt: skip
    ALERTS = _check.Finding("github", "github.dependabot-alerts", _check.MISSING, "off", blocking=False,
                            fix="swerepo init --only github")  # fmt: skip
    ALERTS_ON = _check.Finding("github", "github.dependabot-alerts", _check.OK, "on")

    def next_step(self, *findings) -> str | None:
        return self._check.Report(".", "solo", True, ["github"], list(findings)).next_step()

    def test_settings_now_and_the_ruleset_after_are_one_step(self):
        assert self.next_step(self.RULESET, self.SETTINGS, self.ALERTS) == (
            "swerepo init --only github now (merge settings, Dependabot), and again once the setup pull request "
            "merges (the ruleset)"
        )

    def test_dependabot_already_on_isnt_named(self):
        assert self.next_step(self.RULESET, self.SETTINGS, self.ALERTS_ON) == (
            "swerepo init --only github now (merge settings), and again once the setup pull request merges (the "
            "ruleset)"
        )

    def test_merge_settings_already_applied_still_names_dependabot(self):
        assert self.next_step(self.RULESET, self.ALERTS) == (
            "swerepo init --only github now (Dependabot), and again once the setup pull request merges (the ruleset)"
        )

    def test_only_the_ruleset_waits(self):
        assert self.next_step(self.RULESET, self.ALERTS_ON) == self._check.RULESET_WAITS

    def test_nothing_waits(self):
        assert self.next_step(self.SETTINGS, self.ALERTS) == self._check.APPLY_GITHUB

    def test_a_dependabot_warning_alone_is_no_next_step(self):
        assert self.next_step(self.ALERTS) is None


ORG = "acme"


def org_repo(tmp_path: Path, monkeypatch, teams, *, login_permission: str | None = "write") -> FakeGh:
    from swerepo import github as gh_module

    fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
    fake.set(f"GET repos/{SLUG}", {"owner": {"login": ORG, "type": "Organization"}, "default_branch": "main"})
    if isinstance(teams, int):
        fake.fail(f"GET repos/{SLUG}/teams", teams, "Forbidden")
    else:
        fake.set(f"GET repos/{SLUG}/teams", teams)
    fake.set("GET user", {"login": "dev"})
    if login_permission is not None:
        fake.set(f"GET repos/{SLUG}/collaborators/dev/permission",
                 {"permission": login_permission, "user": {"login": "dev", "type": "User"}})  # fmt: skip
    return gh_module.GitHub(SLUG)


def team(slug: str, permission: str, privacy: str = "closed") -> dict:
    return {"slug": slug, "name": slug, "permission": permission, "privacy": privacy}


class TestChange6OrganisationCodeOwner:
    def test_the_one_admin_or_maintain_team_is_the_default(self, tmp_path: Path, monkeypatch):
        hub = org_repo(tmp_path, monkeypatch, [team("platform", "maintain"), team("web", "push"), team("ro", "pull")])
        assert hub.code_owner_suggestions() == (["@acme/platform", "@acme/web"], "@acme/platform")

    @pytest.mark.parametrize("teams", [[team("a", "admin"), team("b", "maintain")], [team("web", "push")], []])
    def test_otherwise_the_login_with_write_access(self, tmp_path: Path, monkeypatch, teams):
        hub = org_repo(tmp_path, monkeypatch, teams)
        assert hub.code_owner_suggestions()[1] == "@dev"

    def test_a_login_without_write_access_is_no_default(self, tmp_path: Path, monkeypatch):
        hub = org_repo(tmp_path, monkeypatch, [], login_permission="read")
        assert hub.code_owner_suggestions() == ([], None)

    def test_a_failed_read_lists_nothing_and_falls_back(self, tmp_path: Path, monkeypatch):
        hub = org_repo(tmp_path, monkeypatch, 403)
        assert hub.code_owner_suggestions() == ([], "@dev")

    def test_secret_and_read_only_teams_are_left_out(self, tmp_path: Path, monkeypatch):
        teams = [team("hidden", "admin", "secret"), team("triage", "triage"), team("web", "push")]
        assert org_repo(tmp_path, monkeypatch, teams).code_owner_suggestions() == (["@acme/web"], "@dev")

    def test_a_full_page_gives_no_single_team_default(self, tmp_path: Path, monkeypatch):
        teams = [team("lead", "admin")] + [team(f"t{n}", "push") for n in range(99)]
        assert org_repo(tmp_path, monkeypatch, teams).code_owner_suggestions()[1] == "@dev"

    def test_a_users_repository_is_unchanged(self, tmp_path: Path, monkeypatch):
        fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
        fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}})
        assert github.GitHub(SLUG).code_owner_suggestions() == ([], None)
        assert not [c for c in fake.calls() if "teams" in " ".join(c["args"])]

    def test_the_terminal_question_offers_the_team(self, project: Path, tmp_path: Path, monkeypatch):
        git(project, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        org_repo(tmp_path, monkeypatch, [team("platform", "admin"), team("web", "push")])
        done = run("init", "--path", str(project), "--only", "github", "--mode", "team", "--dry-run", terminal=True,
                   monkeypatch=monkeypatch)  # fmt: skip
        assert done.exit_code == 0, done.output  # a dry run asks nothing
        asked = run("init", "--path", str(project), "--only", "github", "--mode", "team", terminal=True,
                    monkeypatch=monkeypatch, given="\nn\n")  # fmt: skip
        assert ("Code owner for governance files (@login or @org/team, or none; teams with write access: "
                "@acme/platform, @acme/web) [@acme/platform]:") in asked.output, asked.output  # fmt: skip


def only_inserted(before: str, after: str) -> str:
    """The one span `after` adds to `before`, every other byte equal; fails otherwise."""
    start = next((i for i, (a, b) in enumerate(zip(before, after, strict=False)) if a != b), len(before))
    extra = len(after) - len(before)
    assert extra > 0 and after[:start] + after[start + extra :] == before, (before, after)
    return after[start : start + extra]


RUFF = '[project]\nname = "app"\n\n[tool.ruff]\nline-length = 100\n\n[tool.ruff.lint]\nselect = ["E"]\n'


class TestChange3TheEdit:
    from swerepo import ci as _ci

    def edit(self, text: str, source: str = "pyproject.toml") -> str | None:
        return self._ci.exclude_seamspec(text, source)

    def test_a_line_first_in_tool_ruff(self):
        added = only_inserted(RUFF, self.edit(RUFF) or "")
        assert added == self._ci.EXCLUDE_LINE + "\n"
        assert (self.edit(RUFF) or "").index(added) == RUFF.index("line-length")

    def test_crlf_stays_crlf(self):
        text = RUFF.replace("\n", "\r\n")
        assert only_inserted(text, self.edit(text) or "") == self._ci.EXCLUDE_LINE + "\r\n"

    @pytest.mark.parametrize(
        ("line", "after"),
        [
            ('extend-exclude = ["build"]', 'extend-exclude = ["build", ".seamspec"]'),
            ('extend-exclude = ["build", ]', 'extend-exclude = ["build", ".seamspec" ]'),
            ('extend-exclude = ["build",]', 'extend-exclude = ["build", ".seamspec"]'),
            ("extend-exclude = []", 'extend-exclude = [".seamspec"]'),
            ('extend-exclude = ["build"]  # ours', 'extend-exclude = ["build", ".seamspec"]  # ours'),
        ],
    )
    def test_one_item_appended_to_a_one_line_array(self, line: str, after: str):
        text = RUFF.replace("line-length = 100\n", f"line-length = 100\n{line}\n")
        edited = self.edit(text) or ""
        only_inserted(text, edited)
        assert edited == text.replace(line, after)

    def test_one_line_added_to_a_multi_line_array(self):
        text = RUFF.replace("line-length = 100\n", 'line-length = 100\nextend-exclude = [\n  "build",\n]\n')
        assert only_inserted(text, self.edit(text) or "") == '  ".seamspec",\n'

    @pytest.mark.parametrize(
        "text",
        [
            "﻿" + RUFF,  # a byte-order mark
            RUFF.replace("line-length = 100\n", "line-length = 100\r\n"),  # mixed line endings
            '[tool.ruff.lint]\nselect = ["E"]\n',  # no [tool.ruff] header: a super-table
            "[tool]\nruff = { line-length = 100 }\n",  # an inline table
            RUFF.replace("line-length = 100\n", '"extend-exclude" = ["build"]\n'),  # a quoted key
            RUFF.replace("line-length = 100\n", 'extend-exclude = [\n  "build"\n]\n'),  # no trailing comma
            RUFF.replace("line-length = 100\n", 'extend-exclude = "build"\n'),  # not an array
            "[tool.ruff]",  # no newline after the header
        ],
    )
    def test_anything_else_is_left_to_the_person(self, text: str):
        assert self.edit(text) is None

    @pytest.mark.parametrize("source", ["ruff.toml", ".ruff.toml"])
    def test_ruffs_own_files_get_the_line_at_the_top(self, source: str):
        text = 'line-length = 100\n\n[lint]\nselect = ["E"]\n'
        assert (self.edit(text, source) or "").startswith(self._ci.EXCLUDE_LINE + "\nline-length")

    def test_already_excluded_in_any_spelling(self):
        for entry in sorted(self._ci.SEAMSPEC_EXCLUDES) + ["./.seamspec/"]:
            text = RUFF.replace("line-length = 100\n", f'exclude = ["{entry}"]\n')
            assert self._ci.ruff_seamspec(lambda p, t=text: t if p == "pyproject.toml" else None)[0] == "excluded"


class TestChange3InInit:
    from swerepo import init as _init

    @pytest.fixture
    def fake(self, tmp_path: Path, monkeypatch):
        from fake_seamspec import FakeSeamspec

        return FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)

    def plan(self, root: Path, **kwargs):
        return make_plan(root, today=TODAY, only=["ci", "seamspec"], hosts=[], **kwargs)

    def test_after_seamspecs_setup_the_line_is_added(self, project: Path, fake):
        (project / "pyproject.toml").write_text(RUFF)
        commit(project, "ruff")
        found = self.plan(project, terminal=True)
        exclude = [a for a in found.actions if a.verb == self._init.EXCLUDE]
        assert [a.path for a in exclude] == ["pyproject.toml"] and found.ruff_exclusion == "pyproject.toml"
        before = (project / "pyproject.toml").read_text()  # SWERepo's pytest block, if any, comes with apply
        apply(found, project)
        with_block = (project / "pyproject.toml").read_text()
        assert with_block.startswith(before)
        self._init.apply_seamspec(found, project)
        assert self._init.apply_exclusion(found, project) == [
            "ruff now skips .seamspec (pyproject.toml, extend-exclude)"
        ]
        assert only_inserted(with_block, (project / "pyproject.toml").read_text()) == self._ci_line()
        assert run_check(project, only=["ci"]).findings  # and check agrees:
        assert {f.item: f for f in run_check(project, only=["ci"]).findings}["ci.seamspec-excluded"].status == OK
        assert not [a for a in self.plan(project, terminal=True).actions if a.verb == self._init.EXCLUDE]

    def _ci_line(self) -> str:
        from swerepo import ci

        return ci.EXCLUDE_LINE + "\n"

    def test_when_seamspec_added_it_itself_nothing_is_written(self, project: Path, fake):
        (project / "pyproject.toml").write_text(RUFF)
        found = self.plan(project, terminal=True)
        apply(found, project)
        self._init.apply_seamspec(found, project)
        mine = (
            (project / "pyproject.toml")
            .read_text()
            .replace("line-length = 100\n", 'line-length = 100\nextend-exclude = [".seamspec"]\n')
        )
        (project / "pyproject.toml").write_text(mine)  # as a later SeamSpec's own init would
        assert self._init.apply_exclusion(found, project) == ["ruff already skips .seamspec (pyproject.toml)"]
        assert (project / "pyproject.toml").read_text() == mine

    def test_a_failed_seamspec_setup_edits_nothing(self, project: Path, fake):
        fake.set("init_fails", True)
        (project / "pyproject.toml").write_text(RUFF)
        found = self.plan(project, terminal=True)
        apply(found, project)
        self._init.apply_seamspec(found, project)
        before = (project / "pyproject.toml").read_bytes()
        assert "SeamSpec isn't set up" in self._init.apply_exclusion(found, project)[0]
        assert (project / "pyproject.toml").read_bytes() == before

    def test_without_seamspec_in_the_run_nothing_is_planned(self, project: Path, fake):
        (project / "pyproject.toml").write_text(RUFF)
        found = self.plan(project)  # no terminal: SeamSpec waits, so the exclusion isn't planned
        assert found.ruff_exclusion is None and not [a for a in found.actions if a.verb == self._init.EXCLUDE]

    def test_a_file_it_cant_edit_is_the_persons_step(self, project: Path, fake):
        (project / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.ruff.lint]\nselect = ["E"]\n')
        found = self.plan(project, terminal=True)
        assert found.ruff_exclusion is None
        assert any("extend-exclude" in step for step in found.by_hand)

    def test_a_link_is_never_followed(self, project: Path, fake, tmp_path: Path):
        outside = tmp_path / "outside.toml"
        outside.write_text("line-length = 100\n")
        (project / "ruff.toml").symlink_to(outside)
        found = self.plan(project, terminal=True)
        assert found.ruff_exclusion != "ruff.toml"
        assert outside.read_text() == "line-length = 100\n"


BODY = ".git/swerepo/pr-body.md"
READY = (
    "git push -u origin swerepo-setup && gh pr create --repo acme/app --base main --head swerepo-setup --title "
    "'Set the repository up to the SWERepo standard' --body-file .git/swerepo/pr-body.md"
)


class TestChange7ThePullRequest:
    @pytest.fixture(autouse=True)
    def _offline(self, monkeypatch):
        monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # a fetch from github.com fails at once, as offline

    def on_github(self, tmp_path: Path, monkeypatch) -> tuple[Path, FakeGh]:
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT, "uv.lock": "version = 1\n", "tests/test_app.py": "def test(): pass\n"})
        commit(root, "start")
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        fake = FakeGh(tmp_path / "fake-gh", monkeypatch)
        fake.set("logged_in", False)  # no gh: the remote alone names the repository
        monkeypatch.chdir(root)  # init run from inside the repository, so the ready command needs no `cd`
        return root, fake

    def test_one_ready_command_and_the_description_prefilled(self, tmp_path: Path, monkeypatch):
        root, fake = self.on_github(tmp_path, monkeypatch)
        head = git(root, "rev-parse", "HEAD").strip()
        done = run("init", "--path", str(root), "--only", "docs,github", "--code-owner", "@dev", "--yes")
        assert done.exit_code == 0, done.output
        sentences = ("This sets the repository up to the SWERepo standard with one swerepo init, on the branch "
                     "swerepo-setup. It adds docs and github.")  # fmt: skip
        assert (f"Pull request\n  Title: Set the repository up to the SWERepo standard\n  {sentences} (description "
                "prefilled from a template)\n") in done.output  # fmt: skip
        assert f"push and open the pull request: {READY}" in done.output
        text = (root / BODY).read_text()
        assert (
            text.startswith(f"## What changed\n\n{sentences}\n") and "None beyond adopting the SWERepo standard" in text
        )
        assert "## Checklist" in text and "<!--" not in text.split("## Checklist")[0]
        # SWERepo committed, pushed and opened nothing
        assert git(root, "rev-parse", "HEAD").strip() == head
        assert not [c for c in fake.calls() if c["args"][:1] == ["pr"]]
        assert BODY not in git(root, "status", "--porcelain", "--ignored")  # inside .git: never tracked

    def test_a_template_of_the_persons_own_comes_first(self, tmp_path: Path, monkeypatch):
        root, _ = self.on_github(tmp_path, monkeypatch)
        make(root, {".github/pull_request_template.md": "Ours: describe it.\n"})
        commit(root, "template")
        assert run("init", "--path", str(root), "--only", "docs,github", "--code-owner", "@dev", "--yes").exit_code == 0
        text = (root / BODY).read_text()
        assert text.startswith("Ours: describe it.\n\n## What SWERepo set up\n\nThis sets the repository")

    def test_json_carries_it_without_the_text(self, tmp_path: Path, monkeypatch):
        root, _ = self.on_github(tmp_path, monkeypatch)
        done = run("init", "--path", str(root), "--only", "docs", "--yes", "--json")
        start = done.output.index("{")  # the branch lines go to stderr, which the runner mixes in
        result = json.loads(done.output[start:])
        assert result["pull_request"]["command"] == READY and result["pull_request"]["body_file"] == BODY
        assert "Pull request" not in done.output[:start]

    def test_a_dry_run_writes_no_description(self, tmp_path: Path, monkeypatch):
        root, _ = self.on_github(tmp_path, monkeypatch)
        assert run("init", "--path", str(root), "--only", "docs", "--dry-run").exit_code == 0
        assert not (root / ".git/swerepo").exists()

    def test_update_never_writes_one(self, tmp_path: Path, monkeypatch):
        root, _ = self.on_github(tmp_path, monkeypatch)
        assert run("init", "--path", str(root), "--only", "docs", "--yes").exit_code == 0
        (root / BODY).unlink()
        (root / "docs/adr/TEMPLATE.md").unlink()  # something for update to put back
        done = run("update", "--path", str(root), "--yes")
        assert done.exit_code == 0 and not (root / BODY).exists() and "--body-file" not in done.output

    def test_a_new_repository_gets_none(self, tmp_path: Path, monkeypatch):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT})
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        FakeGh(tmp_path / "fake-gh", monkeypatch).set("logged_in", False)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0 and "Pull request" not in done.output and not (root / ".git/swerepo").exists()

    def test_a_linked_worktree_asks_git_for_the_path(self, tmp_path: Path, monkeypatch):
        from swerepo import pullrequest

        root, _ = self.on_github(tmp_path, monkeypatch)
        git(root, "worktree", "add", "-q", str(tmp_path / "linked"), "-b", "linked")
        linked = tmp_path / "linked"
        assert pullrequest.body_path(linked) == '"$(git rev-parse --git-path swerepo/pr-body.md)"'
        assert pullrequest.write_body(linked, "text\n")
        found = git(linked, "rev-parse", "--git-path", "swerepo/pr-body.md").strip()
        assert (linked / found).read_text() == "text\n"

    def test_unwritable_falls_back_to_an_empty_body(self, tmp_path: Path, monkeypatch):
        root, _ = self.on_github(tmp_path, monkeypatch)
        (root / ".git/swerepo").write_text("a file where the folder would go\n")
        done = run("init", "--path", str(root), "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert "the description couldn't be written" in done.output and '--body ""' in done.output


class TestGeminiCodeReviewP8R:
    """Review P8-R, round 3 (code): P8-R13 to P8-R16."""

    from swerepo import ci as _ci
    from swerepo import init as _init

    def seamspec_and_ruff(self, root: Path) -> None:
        make(root, {"pyproject.toml": RUFF, ".seamspec/config.toml": 'mode = "enforced"\n'})
        commit(root, "ruff and seamspec")

    def test_r13_planned_once_with_every_component(self, project: Path):
        self.seamspec_and_ruff(project)
        found = make_plan(project, today=TODAY, hosts=[], code_owner="@dev")
        assert len([a for a in found.actions if a.verb == self._init.EXCLUDE]) == 1

    @pytest.mark.parametrize("flags", [["--only", "docs"], ["--no-ci", "--no-seamspec"]])
    def test_r13_never_without_ci(self, project: Path, flags: list[str]):
        self.seamspec_and_ruff(project)
        done = run("init", "--path", str(project), *flags, "--code-owner", "@dev", "--yes")
        assert done.exit_code == 0, done.output
        assert (project / "pyproject.toml").read_text() == RUFF

    def test_r14_an_edit_before_apply_stops_init(self, project: Path):
        self.seamspec_and_ruff(project)
        found = make_plan(project, today=TODAY, only=["ci"], hosts=[])
        assert found.ruff_exclusion == "pyproject.toml"
        (project / "pyproject.toml").write_text(RUFF + "# mine\n")
        with pytest.raises(self._init.InitError, match="changed since the plan was made"):
            apply(found, project)
        assert (project / "pyproject.toml").read_text() == RUFF + "# mine\n"

    def test_r14_an_edit_after_apply_is_left_alone(self, project: Path):
        self.seamspec_and_ruff(project)
        found = make_plan(project, today=TODAY, only=["ci"], hosts=[])
        apply(found, project)
        mine = (project / "pyproject.toml").read_text() + "# mine, while seamspec review ran\n"
        (project / "pyproject.toml").write_text(mine)
        assert "changed while init ran" in self._init.apply_exclusion(found, project)[0]
        assert (project / "pyproject.toml").read_text() == mine

    def test_r14_this_runs_own_block_is_allowed(self, project: Path):
        self.seamspec_and_ruff(project)
        found = make_plan(project, today=TODAY, only=["ci"], hosts=[])
        assert any(a.path == "pyproject.toml" and a.verb == self._init.ADD_BLOCK for a in found.actions)
        apply(found, project)
        assert self._init.apply_exclusion(found, project) == [
            "ruff now skips .seamspec (pyproject.toml, extend-exclude)"
        ]

    def test_r14_a_bare_cr_file_is_left_alone(self):
        assert self._ci.exclude_seamspec('line-length = 100\r[lint]\rselect = ["E"]\r', "ruff.toml") is None

    def test_r15_a_github_only_run_says_the_ruleset_comes_after_merging(self):
        from swerepo import reminder

        built = reminder.build(command="init", default_branch="main", branch="main", has_commits=True,
                               github_remote=True, wrote_files=False, gh_ready=True, github_waits=True,
                               interactive=True, before_merge=[], by_hand=[], asides=[],
                               github_left={"ruleset": "after"})  # fmt: skip
        lines = built.render()
        assert lines[1] == "  After merging" and "apply the ruleset" in lines[2], lines

    def test_r15_security_updates_waiting_for_an_admin_isnt_githubs_step(self, project: Path):
        from swerepo.init import WAITING, Action, Plan

        plan = Plan("app", ["github"], [], False)
        plan.actions = [Action("github", WAITING, None, "Dependabot security updates: waits for Dependabot alerts "
                                                        "(can't tell whether they're on)")]  # fmt: skip
        plan.github_remote = plan.github_slug = SLUG
        plan.by_hand = ["have an admin turn on Dependabot alerts (Settings → Advanced Security)"]
        lines = cli_module._reminder(plan, project, None, interactive=True, declined=False).after
        assert lines == ["by hand: have an admin turn on Dependabot alerts (Settings → Advanced Security)"]

    @pytest.mark.parametrize("where", ["pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md"])
    def test_r16_a_kept_template_anywhere_github_reads_it(self, tmp_path: Path, where: str):
        from swerepo import pullrequest

        root = git_init(tmp_path / "app")
        make(root, {where: "Ours: describe it.\n"})
        summary = pullrequest.Summary("swerepo-setup", ["docs"], 3, 0)
        assert pullrequest.template_path(root) == where
        text = pullrequest.body(root, summary, where, managed=False)
        assert text.startswith("Ours: describe it.\n\n## What SWERepo set up\n\nThis sets")

    def test_r16_a_persons_template_with_our_headings_stays_unchanged(self, tmp_path: Path):
        from swerepo import pullrequest

        root = git_init(tmp_path / "app")
        theirs = "## What changed\n\n<!-- ours -->\n\n## Decisions and spec\n\n<!-- ours too -->\n"
        make(root, {".github/pull_request_template.md": theirs})
        text = pullrequest.body(root, pullrequest.Summary(None, ["docs"], 1, 0), ".github/pull_request_template.md",
                                managed=False)  # fmt: skip
        assert text.startswith(theirs.rstrip("\n") + "\n\n## What SWERepo set up")

    def test_r16_the_decisions_comment_is_filled_within_its_section_only(self, tmp_path: Path):
        from swerepo import pullrequest

        root = git_init(tmp_path / "app")
        ours = "## What changed\n\n<!-- a -->\n\n## Decisions and spec\n\n## Checklist\n\n<!-- keep me -->\n"
        make(root, {"t.md": ours})
        text = pullrequest.body(root, pullrequest.Summary(None, ["docs"], 1, 0), "t.md", managed=True)
        assert "<!-- keep me -->" in text and "None beyond adopting" in text.split("## Checklist")[0]

    def test_r16_seamspec_that_waited_isnt_named(self, tmp_path: Path, monkeypatch):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT, "tests/test_app.py": "def test(): pass\n"})
        commit(root, "start")
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
        FakeGh(tmp_path / "fake-gh", monkeypatch).set("logged_in", False)
        done = run("init", "--path", str(root), "--only", "docs,seamspec", "--yes")
        assert done.exit_code == 0, done.output
        assert "It adds docs." in done.output and "seamspec." not in done.output.split("Pull request", 1)[1]

    def test_without_a_template_the_preview_doesnt_claim_one(self, tmp_path: Path, monkeypatch):
        root = git_init(tmp_path / "app")
        make(root, {"pyproject.toml": PYPROJECT, "tests/test_app.py": "def test(): pass\n"})
        commit(root, "start")
        git(root, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
        FakeGh(tmp_path / "fake-gh", monkeypatch).set("logged_in", False)
        done = run("init", "--path", str(root), "--only", "docs", "--yes")  # docs writes no PR template
        assert done.exit_code == 0, done.output
        assert "It adds docs. (description prefilled)\n" in done.output and "from a template" not in done.output


class TestCopilotOnPR27:
    def test_dot_ruff_toml_comes_first_as_in_ruff(self):
        from swerepo import ci

        files = {".ruff.toml": "line-length = 100\n", "ruff.toml": "line-length = 90\n"}
        assert ci.ruff_seamspec(files.get) == ("missing", ".ruff.toml")

    def test_the_ready_command_goes_to_the_repository_path_names_first(self, tmp_path: Path, monkeypatch):
        from swerepo import pullrequest

        assert pullrequest.command(
            slug=SLUG, default_branch="main", branch="swerepo-setup", body_file=BODY, folder="../my app"
        ).startswith("cd '../my app' && git push -u origin swerepo-setup")
        root, _ = TestChange7ThePullRequest().on_github(tmp_path, monkeypatch)
        monkeypatch.chdir(tmp_path)  # init run from outside the repository
        done = run("init", "--path", "app", "--only", "docs", "--yes")
        assert done.exit_code == 0, done.output
        assert "push and open the pull request: cd app && git push -u origin swerepo-setup" in done.output
        monkeypatch.chdir(root)  # and from inside it: no cd
        (root / BODY).unlink()
        (root / "docs/adr/TEMPLATE.md").unlink()
        git(root, "switch", "-q", "main")
        git(root, "branch", "-q", "-D", "swerepo-setup")
        git(root, "clean", "-qfdx", "-e", ".git")
        again = run("init", "--path", ".", "--only", "docs", "--yes")
        assert again.exit_code == 0 and f"push and open the pull request: {READY}" in again.output, again.output

    def test_the_description_names_only_what_github_accepted(self, tmp_path: Path, monkeypatch):
        root, fake = TestChange7ThePullRequest().on_github(tmp_path, monkeypatch)
        fake.set("logged_in", True)
        fake.set(f"GET repos/{SLUG}", {"owner": {"login": "dev", "type": "User"}, "default_branch": "main",
                                       "allow_merge_commit": True, "permissions": {"admin": True}})  # fmt: skip
        fake.set(f"GET repos/{SLUG}/rulesets", [])
        fake.set(f"GET repos/{SLUG}/dependency-graph/sbom", {"sbom": {}})
        fake.set(f"GET repos/{SLUG}/rules/branches/main", [])
        fake.set(f"PATCH repos/{SLUG}", {})
        fake.fail(f"PUT repos/{SLUG}/vulnerability-alerts", 403, "Forbidden by an organisation policy")
        done = run("init", "--path", str(root), "--only", "docs,github", "--code-owner", "@dev", "--yes",
                   "--apply-github")  # fmt: skip
        assert done.exit_code == 0, done.output
        text = (root / BODY).read_text()
        assert "- GitHub: merge settings applied." in text  # the ruleset waits; alerts were refused
        assert "still to apply: the ruleset, Dependabot alerts, Dependabot security updates" in text, text
