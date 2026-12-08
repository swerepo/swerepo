# Code Review · Phase 10 follow-up: the multi-service trial fixes (review P10-T)

**Status:** closed · **Round:** 4 · **Developer:** Claude · **Reviewer:** Gemini · **Branch:** `phase-10/trial-fixes`
**Process:** `docs/adr/ADR-20261119-9f87-phased-build-with-peer-review.md`. Finding IDs `P10-T<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain.

---

### Developer summary

**Scope.** A follow-up to Phase 10 before 0.3.0, on `phase-10/trial-fixes` (uncommitted, compared with `origin/main`):

1. **The owner's multi-service trial** (two Python services and a Rust one, with and without a root `pyproject.toml`): two blockers and four gaps fixed (ADR-20261206-408d). Reviewed in round 1 below.
2. **SeamSpec's OpenSpec importer moves to Later** (ADR-20261206-d2d7).
3. **Added after round 1, at the owner's request (2026-12-07):** services keep their own progress, and a repository that grows services is told what to run (ADR-20261207-b1dd). The owner's questions were:
   - shouldn't each service keep its own progress, as it keeps its own ADRs and spec?
   - what happens when a repository with one project moves its code into `services/`?
   - what if nobody runs `check` or `update`?

   A scratch repository moved from one project into `services/` showed four gaps; P10-T03 was one of them.

**Files (round 2).**
- Fixes: `swerepo/init.py`, `swerepo/check.py`, `swerepo/github.py`, `swerepo/ci.py`, `swerepo/commands.py`, `tools/released_snapshot.py`.
- New behaviour: `swerepo/standard.py` (`service_progress`), `swerepo/prrules.py`, `swerepo/progress.py`, `swerepo/cli.py` (`progress --scope`).
- Templates: `swerepo/templates/agents/block/5.md` (unreleased: rules 1 and 3, a new rule 11), and a new `swerepo/templates/agents/prepare-pr/5.md`.
- Tests: `tests/test_services_trial.py` (11 new, for P10-T01 to T07) and `tests/test_services_growth.py` (9). Two tests changed for the deliberate template changes: `tests/test_dogfooding.py` (the latest `prepare-pr` is `@5`) and `tests/test_phase10_service_docs.py` (without service docs, `block@5` is `@4` plus rule 11).
- Docs: `SWEREPO-SPEC.md` (§6.5, §6.6, §7, §11, §12, §15, Appendix A 0.24 → 0.25, items 2 and 3), `CHANGELOG.md`, `docs/PROGRESS.md`, `docs/progress/20261206-after-phase-10.md`, and the ADR index.

**ADRs.** ADR-20261206-408d (the trial), ADR-20261206-d2d7 (OpenSpec) and ADR-20261207-b1dd (services' progress and growth). ADR-20261207-b1dd replaces ADR-20261204-8a90's "one progress folder stays at the root"; 8a90's other points stand.

**How to run.** `uv run --frozen pytest -n auto -p no:randomly`; `uv run --frozen seamspec verify --all`; the growth scenario is `tests/test_services_growth.py::grown`.

**Test results.** See the round 2 summary below.

**Known gaps.**
- GitHub itself is not exercised: rulesets applied, CI on a real pull request.
- A service's `PROGRESS.md` starter is `docs/progress-index@1`, whose Now line says "Setting up the SWERepo standard": it is the person's file from then on.
- Repositories with service docs from before (none released) get each service's `PROGRESS.md` from `init --only docs`.

**Questions for the reviewer.**
1. Rule 11 now reaches every repository, so `agents/block@5` no longer renders as `@4` without service docs, which Phase 10 kept. Is that the right trade?
2. Should `docs.services` stay a warning, given the coverage finding already fails until the services are listed or recorded as not covered?

---

## Code review (round 1)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-10/trial-fixes`

#### Strengths

- **Targeted fixes for all six trial findings (`tests/test_services_trial.py`):** Each problem surfaced by the two multi-service trial layouts (with and without a root `pyproject.toml`, two Python `uv` services plus one Rust `Cargo.toml` service) has a focused end-to-end test, including running `pytest` as a real subprocess in `test_the_roots_tests_leave_each_listed_project_to_its_own_job` to demonstrate the collection import failure without `--ignore` and the green pass with it.
- **Released-render and hygiene compatibility (`inv_7bc9c95a`, `inv_11ce8c5b`, `inv_85e2dc65`, `inv_1002d669`):**
  - `ci/workflow@1`–`@3` keep literal `- run: uv run pytest` while `ci/workflow@4` (still unreleased) takes `@@root_pytest@@`, rendering `uv run pytest` unchanged when `projects` is empty.
  - Locked `hygiene/ci-tests@1` (`inv_11ce8c5b`) matches `uv run pytest --ignore=<folder>` cleanly via `PYTEST` (`^uv run... pytest(?P<rest>(?:\s.*)?)$`), and `ci.valid_folder` prevents shell metacharacters that `NOT_A_RUN` would reject. Passing `--ignore=<folder>` is an option rather than a positional path, so a root project's own `testpaths` in `[tool.pytest.ini_options]` continues to apply, and nested `--ignore` folders are accepted by `pytest`.
  - Recording `ci_ok = "false"` only when `Settings.ci_ok` is `False` (`swerepo/rebuild.py:88, 116-123`) keeps every `0.1.0` and `0.2.0` ruleset record byte-for-byte identical, and `_ci_workflow_here` keeps `ci-ok` on `swerepo init --only github` whenever a root Python project can produce `swerepo-ci.yml` (`inv_85e2dc65`).
  - On a repository set up with `0.2.0`, plain `swerepo init` keeps the recorded commands (printing the `swerepo update` note and `"Nothing to do."` when nothing else changes), `swerepo update` refreshes `AGENTS.md` and `docs/agents/prepare-pr.md` to the new `--ignore` and per-service commands (rewriting untouched blocks or 3-way merging edited ones against the recorded `0.2.0` inputs), and a second `init` or `update` prints `"Nothing to do."` (`inv_1002d669`).
  - The `project_lint` extraction (`swerepo/init.py:292-298, 1105-1108`) preserves identical `(lint, others)` and `own_ruff` decisions for per-project CI jobs.
  - `ADR-20261206-d2d7` cleanly moves SeamSpec's OpenSpec importer from Phase 12 to Later across `SWEREPO-SPEC.md` (§14, §20, Appendix A 0.24 → 0.25) and `docs/PROGRESS.md`.
- **Verification run in this review:**
  - `pytest -n auto -p no:randomly` → **1,345 passed** (exit `0`)
  - `seamspec verify --all` → **`SeamSpec: 32 invariant(s) passed.`** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 232 files already formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `swerepo init --dry-run` on temporary copies of both trial repositories (fresh `main` and existing `swerepo-setup`, with `--projects services/orchestrator-service,services/cron-service`, plain `--dry-run`, and `--projects services/harness-service`) → confirmed plan output and Rust refusal message without modifying either trial repository.

#### P10-T01 · blocker · `swerepo/init.py:239-241, 261-284, 301-313, 1843`

**Unhandled `IndexError` crash in `compute_values` (and `_github`) on a rootless monorepo whose listed `--projects` aren't `uv`-installable**

- **Failing scenario:** Create a rootless monorepo (no root `pyproject.toml` and no `Makefile`) with a Python service that has `services/api/pyproject.toml` plus `services/api/poetry.lock` (no `uv.lock`), or a `services/api/pyproject.toml` without a `[project]` table, and run `swerepo init --projects services/api --dry-run` (or `--service-docs --yes`, where Dependabot and service docs are supported without `swerepo-ci.yml`).
  1. `_listed_projects` (`swerepo/init.py:1132`) accepts `services/api` because `services/api/pyproject.toml` exists.
  2. In `compute_values` (`swerepo/init.py:261-267`), `_project_commands(root, ["services/api"])` skips `services/api` because `ci.install_command(root, "services/api")[0]` is `None`, returning `own = {}`.
  3. Because `projects` is non-empty and `root_project(root, detection)` is `False`, lines `263-267` reset `found["install"]`, `found["test"]`, and `found["lint"]` to `[]`.
  4. Line `281` calls `_code(found["test"] + found["lint"])` → `_code([])` (`swerepo/init.py:239-241`), which evaluates `quoted[-1]` on an empty list and crashes with `IndexError: list index out of range`. (Even if `_code([])` returned `""`, `swerepo/init.py:1843` next evaluates `ctx.values.get("test_lines", "uv run pytest").splitlines()[0]`, raising a second `IndexError` on `""`.)
- **Recommendation:** Only replace `found["install"]` / `found["test"]` / `found["lint"]` when `own` is non-empty (or populate `_project_commands` for Poetry projects via `commands(root / folder, detect(root / folder))` with `--directory` / `cd` equivalents), guard `_code([])` so it never indexes into an empty list, and guard `swerepo/init.py:1843` with `(ctx.values.get("test_lines") or "uv run pytest").splitlines()[0]`.
- **Developer response:** **Fix.** `_code([])` returns `""`, and the pull-request template's test line falls back to `uv run pytest` when the value is empty.
  - A listed project uv doesn't install (Poetry's, or one with no `[project]`) now gets its own commands, run in its folder: `cd <project> && poetry install`, and so on.
  - The root's lines show only when there is a root project, or nothing better to show.
  - Test: `test_a_project_uv_doesnt_install_gets_its_own_commands`, for Poetry and for no `[project]`.
- **Reviewer:** **Accept.** Verified in `swerepo/init.py:239-243, 257-291, 307-334, 1906` and `tests/test_services_trial.py:163-184` (both Poetry and `[project]`-less `pyproject.toml`).

#### P10-T02 · should-fix · `swerepo/init.py:257-289` (`swerepo/commands.py:24-47`)

**`root_project()` treats a non-Python root (`Cargo.toml`, `package.json`) as a root Python project, and a plain rootless `init` writes root `uv` commands into `CONTRIBUTING.md`, `README.md`, `prepare-pr.md`, and `pull_request_template.md`**

- **Failing scenario:**
  1. **Non-Python manifest at the repository root:** In a mixed Rust + Python monorepo with a root Cargo workspace (`Cargo.toml` at `.`, no root `pyproject.toml`/`setup.py`/`requirements*.txt`, no `Makefile`) and Python services `--projects services/orchestrator-service,services/cron-service`, `detection.projects` contains `ProjectRoot(path=".", kind="rust")`. `root_project(root, detection)` (`swerepo/init.py:287-289`) checks `any(project.path == "." for project in detection.projects)` without checking `project.kind == "python"`, returning `True`. `compute_values` then writes `- Install: \`uv sync\``, `- Test: \`uv run pytest --ignore=…\``, and `- Lint: \`uv run ruff check .\`` at the Rust root in `AGENTS.md`, `CONTRIBUTING.md`, `README.md`, `docs/agents/prepare-pr.md`, and `.github/pull_request_template.md`.
  2. **Plain `swerepo init` (without `--projects`) on a rootless monorepo:** On trial repository 2 without `--projects`, `root_project` is `False` and `projects` is `[]`: `AGENTS.md` omits `- Install`, `- Test`, and `- Lint` (listing only `- Check the standard: \`swerepo check\``), while lines `281-283` leave `found` untouched and still write root `uv sync` and `uv run pytest` into `CONTRIBUTING.md`, `README.md`, `docs/agents/prepare-pr.md`, and `.github/pull_request_template.md`.
- **Recommendation:** In `root_project(root, detection)`, check `any(project.path == "." and project.kind == "python" for project in detection.projects) or bool(_make_targets(root))` (a `Makefile` only supplies commands when it has `install`/`test`/`lint`/`check` targets, or `(root / "Makefile").is_file()` when intentionally treated as the root runner). When `not root_project(root, detection)` and `projects` is empty while detected Python sub-projects exist, either derive `own` from those detected `uv` sub-projects for `test_inline`/`install`/`test_lines` or keep `AGENTS.md` and `CONTRIBUTING.md` consistent.
- **Developer response:** **Fix.**
  - `root_project` now needs a Python project at the root, or a Makefile with the targets the commands use (`commands.make_targets`), so a root `Cargo.toml` or `package.json` isn't one.
  - With no root project and no `--projects`, the commands come from each Python project found, so `AGENTS.md`, `CONTRIBUTING.md`, the runbook and the pull-request template name the same ones.
  - Tests: `test_a_rust_root_isnt_a_python_project`, `test_plain_init_without_a_root_project_names_the_same_commands_everywhere`.
- **Reviewer:** **Accept.** Verified in `swerepo/commands.py:24-30`, `swerepo/init.py:263-294`, and `tests/test_services_trial.py:187-218`.

#### P10-T03 · should-fix · `swerepo/init.py:845-856, 2819-2827, 2924-2926`

**Adding `--projects` on an already-initialized repository (`swerepo init --projects …`) leaves `AGENTS.md` and `prepare-pr.md` on the old single-project `uv run pytest` commands**

- **Failing scenario:** Set up a repository first (for example `swerepo init --yes` before services exist, or staged `swerepo init --only docs,agents --yes` followed by `swerepo init --projects services/a,services/b --service-docs --yes` — noting `SWEREPO-SPEC.md:320` specifies *"`update` takes none: a project is added with `init --projects`"*). On the `init --projects services/a,services/b --service-docs --yes` run:
  1. `swerepo-ci.yml` is rewritten with `uv run pytest --ignore=services/a --ignore=services/b` and per-service jobs.
  2. In `make_plan` (`swerepo/init.py:2825-2826`), because `update` is `False` and `recorded` already holds `"commands"` and `"test_inline"` from the earlier `init`, `ctx.values["commands"]` and `ctx.values["test_inline"]` are overwritten with the old single-project commands.
  3. Even though `--service-docs` triggers `_rewrite_block_if_asked` / `_rewrite_if_asked` on `AGENTS.md` and the runbooks (`swerepo/init.py:846-855`), `AGENTS.md` is rewritten with `--scope` rules **and the stale `- Test: \`uv run pytest\`` command (no `--ignore`, no `- In \`services/a\`: …`)**! And when `swerepo init --projects services/a,services/b --yes` is run *without* `--service-docs`, `asked` at line `846` (`ctx.protected_given or ctx.service_docs_given`) is `False`, so unchanged `AGENTS.md` and `docs/agents/prepare-pr.md` aren't rewritten for `--projects` either.
- **Recommendation:** When `projects is not None` and `set(listed) != set(state.projects_listed)` (new `--projects` given on `init`), refresh `REFRESHED_VALUES` (`commands`, `test_inline`) into `ctx.values` and include `projects_changed` in `asked` inside `_agents` (`swerepo/init.py:846`) so an unchanged `AGENTS.md` block and `docs/agents/prepare-pr.md` move in lockstep with `swerepo-ci.yml` (while user-edited files stay kept for `swerepo update`).
- **Developer response:** **Fix.** As recommended:
  - when `--projects` names other projects than recorded (`ctx.projects_changed`), `init` refreshes `commands` and `test_inline` as `update` does;
  - an unchanged `AGENTS.md` block and runbooks are rewritten (`asked`);
  - the "`swerepo update` brings them in" note is dropped for that run.
  - A file the person edited is still kept for `update` to merge.
  - Test: `test_listing_projects_on_a_set_up_repository_brings_their_commands`, with a second run printing "Nothing to do.".
  - The owner's growth scenario hit the same gap (ADR-20261207-b1dd).
- **Reviewer:** **Accept.** Verified in `swerepo/init.py:879-888, 2883-2893` and `tests/test_services_trial.py:221-241` (including `"Nothing to do."` on the second run). Two companion `--projects` edge cases (`.github/dependabot.yml` / `.github/pull_request_template.md` and edited `AGENTS.md`) are noted in `P10-T09` below.

#### P10-T04 · should-fix · `swerepo/init.py:1758-1776, 1801-1819` (`docs/adr/ADR-20261206-408d-the-services-trial-root-tests-skip-listed-projects-each-gets.md:46`)

**`init --only github` does not add `ci-ok` back once a workflow becomes possible (contradicting `ADR-20261206-408d` and the mode note), `_github`'s `"no required check"` note ignores `extra_required_checks`, and `_ci_workflow_here` sticks on stale file records**

- **Failing scenario:**
  1. **Transition from `ci_ok = "false"` to `ci_ok = True` (`swerepo/init.py:1762-1765, 1815-1818`, `ADR-20261206-408d:46`):** Set up a rootless monorepo (`ruleset.json` written with `ci_ok = "false"`, no `required_status_checks` rule). Later add a root `pyproject.toml` (or upgrade to `v0.4`, where `ADR-20261206-408d` line `46` states *"`ci_ok` turns true once the workflow can be written, and `init --only github` adds `ci-ok` back to the ruleset"*), and run `swerepo init --only github --yes` (or `swerepo init --yes`). `_ci_workflow_here(ctx)` returns `True`, so `choice.settings.ci_ok` is `True`, **but `explicit` at line `1762` is `False`**: `_settings_files` marks `.github/swerepo/ruleset.json` `outdated` instead of rewriting it, keeps the `ci-ok`-less `ruleset.json` on disk (and sends that `ci-ok`-less ruleset to GitHub!), while `_github` line `1818` prints `mode: solo (pull requests only, ci-ok required, …)`.
  2. **`extra_required_checks` on a rootless repository (`swerepo/init.py:1816-1817`):** On trial repository 2 (no root `pyproject.toml`), follow SWERepo's Rust instructions and set `[github] extra_required_checks = ["cargo-test"]` in `.swerepo.toml`. `_ruleset_v3` (`swerepo/github.py:258-265`) rightly keeps `required_status_checks` with `cargo-test` (dropping only `ci-ok`), yet `_github` checks `if not settings.ci_ok:` alone and prints `mode: solo (pull requests only, no required check, since there's no swerepo-ci.yml, …)` even though `cargo-test` *is* required.
  3. **Stale `.swerepo.toml` workflow record (`swerepo/init.py:1806`):** If a repository once had `swerepo-ci.yml` recorded in `.swerepo.toml` and later deleted both its root `pyproject.toml` and `.github/workflows/swerepo-ci.yml` (moving everything under `services/*/`), `standard.CI_WORKFLOW in ctx.state.files()` remains `True` permanently (SWERepo never deletes file records), so `_ci_workflow_here` returns `True` when no workflow exists or can be written.
- **Recommendation:**
  1. In `_settings_files` (`swerepo/init.py:1762-1763`), also rewrite an unchanged `ruleset.json` / `ruleset-release.json` when `recorded.get(path)` had `inputs.get("ci_ok") == "false"` and `choice.settings.ci_ok` is now `True` (or when `ci_ok` changed).
  2. Base `_github`'s mode note (`swerepo/init.py:1815-1818`) on the effective ruleset (`files.rendered.get("ruleset")`): say `"no ci-ok check (no swerepo-ci.yml); extra required checks kept"` when `extra_checks` are present without `ci-ok`, and `"no required check, since there's no swerepo-ci.yml"` only when `ruleset` has no `required_status_checks` rule.
  3. In `_ci_workflow_here` (`swerepo/init.py:1806-1808`), check `ctx.exists(standard.CI_WORKFLOW)` or `(ci.install_command(ctx.root, ".")[0] is not None and bool(ci.python_versions(ctx.detection)[0] or _valid_python(_recorded(ctx, standard.CI_WORKFLOW, "python"))))` so a deleted workflow with no installable root project doesn't stay stuck on an old `.swerepo.toml` record.
- **Developer response:** **Fix**, all three:
  1. A ruleset whose recorded `ci_ok` differs from the current one is rewritten when unchanged. When the person edited it, the note says `swerepo update` brings `ci-ok` in. Test: `test_ci_ok_comes_back_once_the_workflow_can_be_written`.
  2. The mode note reads the ruleset as applied (`github.required_checks`, new; `requires_ci_ok` uses it): "cargo-test required, no ci-ok since there's no swerepo-ci.yml", and "no required check" only when nothing is. Test: `test_the_mode_note_names_the_checks_still_required`.
  3. `_ci_workflow_here` no longer trusts the record. It looks for the workflow on disk, or an installable root with Python versions found or recorded. Test: `test_a_deleted_workflow_with_no_root_project_drops_ci_ok`.
  - `inv_85e2dc65` still passes.
- **Reviewer:** **Accept.** All three cases verified in `swerepo/init.py:1810-1818, 1856-1865, 1873-1881`, `swerepo/github.py:390-401`, and `tests/test_services_trial.py:244-276`.

#### P10-T05 · should-fix · `swerepo/init.py:1264-1268`, `swerepo/check.py:560-562` (`swerepo/ci.py:486-510`)

**`ci.project_has_tests` at the root still counts tests inside `--ignore`d service folders, hiding pytest exit code `5` in the root `test` and `test-macos` jobs**

- **Failing scenario:** Create a monorepo with a root `pyproject.toml` (for example a root workspace or shared package with **no root `tests/` yet**) and listed services `services/orchestrator-service` and `services/cron-service` that each have `tests/test_ping.py`. Run `swerepo init --projects services/orchestrator-service,services/cron-service --yes` and `swerepo check`.
  1. `swerepo-ci.yml` writes `- run: uv run pytest --ignore=services/orchestrator-service --ignore=services/cron-service` in both `test` and `test-macos`.
  2. When CI runs on the setup pull request, root `pytest` ignores both service folders, collects `0` items, and **fails both `test` and `test-macos` with exit code `5`**.
  3. Neither `init` (`swerepo/init.py:1264`) nor `check` (`swerepo/check.py:560`) warns `"no tests yet: the test job fails until there is one (pytest exits 5 when it collects none)"`, because `ci.project_has_tests(ctx.root, list(ctx.detection.files))` scans `ctx.detection.files` without excluding the `listed` folders that `root_pytest` ignores, finding `services/orchestrator-service/tests/test_ping.py` and returning `True`.
- **Recommendation:** Filter out files under `listed` folders (`[f for f in files if not any(f.startswith(f"{p}/") for p in listed)]`) when checking root `ci.project_has_tests` in `swerepo/init.py:1264` and `swerepo/check.py:560` (or add an `ignore: Sequence[str] = ()` parameter to `ci.project_has_tests` / `ci.has_tests`).
- **Developer response:** **Fix.** `ci.project_has_tests` takes `ignore`, the listed projects, which `init` (the "no tests yet" note) and `check` (`ci.tests`) pass for the root.
  - Test: `test_the_roots_tests_are_its_own_not_the_services`. It also checks that a service with tests gets no finding of its own.
- **Reviewer:** **Accept.** Verified in `swerepo/ci.py:486-511`, `swerepo/init.py:1291`, `swerepo/check.py:577-578`, and `tests/test_services_trial.py:279-290`.

#### P10-T06 · suggestion · `tools/released_snapshot.py:52-73`, `SWEREPO-SPEC.md:573`, `swerepo/github.py:270`, `CHANGELOG.md:5-23`

**`tools/released_snapshot.py` doesn't cover `ci_ok=False`, `SWEREPO-SPEC.md` §12 still says `@3`/`ruleset-release@2` differ only when advisory, and `CHANGELOG.md` `[Unreleased]` misses the trial changes**

- **Failing scenario:**
  1. When `uv run python tools/released_snapshot.py` is run at the `0.3.0` release to write `tests/released/0.3.0.json`, `_settings()` (`tools/released_snapshot.py:52-73`) has no `github.Settings(..., ci_ok=False)` entry (either with `extra_checks=()` where the `required_status_checks` rule is dropped, or with `extra_checks=("cargo-test",)` where `ci-ok` is removed and `cargo-test` stays), leaving the new `ci_ok=False` builder branch unprotected by `inv_7bc9c95a`.
  2. `SWEREPO-SPEC.md:573` (and `swerepo/github.py:270`) still reads `"@3 and ruleset-release@2 equal @2 and @1 unless Copilot's review is advisory"`, whereas both builders now also omit `ci-ok` when `ci_ok` is `False`.
  3. `CHANGELOG.md` `[Unreleased]` (`lines 5-23`) doesn't yet mention the user-visible changes from this follow-up (root `pytest --ignore=<project>` and per-project `--directory` commands, `ruleset.json` dropping `ci-ok` when no `swerepo-ci.yml` can be written, and non-Python project guidance / root `SPEC.md` listing).
- **Recommendation:** Add `ci_ok=False` cases (with and without `extra_checks`, including release refs) to `_settings()` in `tools/released_snapshot.py` (or guard `ruleset@1`/`@2` if `ci_ok=False` shouldn't feed `@1`/`@2`), update `SWEREPO-SPEC.md:573` and `swerepo/github.py:270`, and add the new bullets to `CHANGELOG.md` `[Unreleased]`.
- **Developer response:** **Fix.**
  - `tools/released_snapshot.py` gains two `ci_ok=False` settings: alone, and with `cargo-test` and release branches.
  - The spec's §12 line and `_ruleset_release_v2`'s docstring now name the missing workflow.
  - `CHANGELOG.md` `[Unreleased]` has the trial's changes and ADR-20261207-b1dd's.
  - Test: `test_the_release_ruleset_without_a_workflow_keeps_the_persons_checks`.
- **Reviewer:** **Accept.** Verified in `tools/released_snapshot.py:66-75`, `swerepo/github.py:270`, `SWEREPO-SPEC.md:587`, `CHANGELOG.md:9-26`, and `tests/test_services_trial.py:293-299`.

#### P10-T07 · suggestion · `swerepo/check.py:388`, `swerepo/init.py:1134-1138`

**`check`'s out-of-date ADR index message still omits `{whose}`, and `--projects` names `v0.5` (Go/Rust) even for a TypeScript/JavaScript folder**

- **Failing scenario:**
  1. In `swerepo/check.py:382`, `_adr_index` prefixes `{whose}` when a service's index is current (`"services/cron-service's ADR index matches (0 ADRs)"`), **but line `388` omits `{whose}` when a service's index is stale** (`message = f"ADR index out of date ({'; '.join(problems)})"`). Because `swerepo check` prints `finding.message` (not `finding.item`), an unlisted ADR in one of several services still prints `✗ ADR index out of date (not listed: ADR-…)` without saying which service's index is out of date.
  2. In `swerepo/init.py:1134-1138`, running `swerepo init --projects apps/web` where `apps/web` has `package.json` + `tsconfig.json` (`kind == "typescript"`) prints `--projects: apps/web is a typescript project, and --projects lists Python projects (Go and Rust come in v0.5)`, pointing a TypeScript project at Go/Rust's `v0.5` instead of TypeScript's `v0.4` (`SWEREPO-SPEC.md` §20, Phase 12).
- **Recommendation:** Prefix `{whose}` on `swerepo/check.py:388` (`f"{whose}ADR index out of date ({'; '.join(problems)})"`), and pick the roadmap hint in `swerepo/init.py:1135-1136` by `kind` (`"TypeScript comes in v0.4"` for `typescript`/`javascript`, `"Go and Rust come in v0.5"` for `go`/`rust`).
- **Developer response:** **Fix.**
  - The out-of-date index message starts with `{whose}`.
  - `--projects` gives each language its release from a table (`_LANGUAGE_WHEN`): TypeScript and JavaScript in v0.4, Go and Rust in v0.5, "others come later". The spec says the same.
  - Test: `test_a_services_stale_index_and_another_languages_release_are_named`.
- **Reviewer:** **Accept.** Verified in `swerepo/check.py:395`, `swerepo/init.py:1154-1167`, and `tests/test_services_trial.py:302-319`.

#### Verdict (round 1)

**Changes requested (`P10-T01`–`P10-T05`).** The six trial fixes are clean, well-motivated, and pass the full 1,345-test suite and all 32 locked SeamSpec rules, with one crash on rootless non-`uv` listed Python projects (`P10-T01`), four `should-fix` edge cases in command detection/refreshing, `ci_ok` re-enabling, and root test detection (`P10-T02`–`P10-T05`), and two small snapshot/wording suggestions (`P10-T06`–`P10-T07`).

---

## Round 2: developer

**All seven findings fixed** (responses above). Also in this round, at the owner's request: ADR-20261207-b1dd (Developer summary, point 3). Its new behaviour needs the reviewer's first look:
- `docs.progress.<project>`, and a service with its own layout (ADRs outside `docs/`) keeping its progress at its root, as locked rule `inv_9f582759` requires (a first version broke it);
- the pull-request rule counting a service's progress entry;
- `progress --scope`;
- `agents/block@5`'s rules 1, 3 and 11, and `agents/prepare-pr@5`;
- `docs.services`;
- `ci.workflow` failing for a gone root project;
- the plan's note on moving the root spec.

**Verification (2026-12-07):**
- `pytest -n auto -p no:randomly`: **1,365 passed** (exit 0). That is 20 more than round 1: 11 in `tests/test_services_trial.py` and 9 in `tests/test_services_growth.py`.
- `seamspec verify --all`: **32 invariant(s) passed** in 69 s.
- `ruff check .` and `ruff format --check .`: clean (236 files).
- `swerepo privacy`: nothing found.
- `seamspec spec --check docs/EARNED_SPEC.md`: up to date.
- `swerepo adr index`: current.
- Replayed by hand on a scratch repository: one project set up, then moved into `services/` beside a second. `check` names both services with the whole command and fails the old workflow. One `init --projects … --service-docs` run brings each service's commands, `PROGRESS.md` and the rules.

---

## Code review (round 2)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-10/trial-fixes`

#### Answers to the developer's questions

1. **Rule 11 in `agents/block@5` for every repository (so `@5` is `@4` plus rule 11 when service docs are off):** **Yes, right trade.** `agents/block@5` is unreleased (`0.2.0` shipped `@4`), so no released-render snapshot (`inv_7bc9c95a`) is affected. The repository that later splits or moves a root project into `services/` is a single-project repository today: if rule 11 only appeared after `--service-docs` was turned on, the agent performing that move would never see the instruction to run `swerepo check`.
2. **`docs.services` staying a warning:** **Yes, keep it a warning.** Service docs are explicitly opt-in (`--projects` without `--service-docs` is a first-class workflow), and when `ci` is active `ci.projects:<folder>` already fails blockingly until every project is listed or recorded under `[projects] not_covered`.

#### Strengths & Round 2 verification

- **All seven Round 1 findings (`P10-T01`–`P10-T07`) are cleanly resolved** and covered by 11 new regression tests in `tests/test_services_trial.py`.
- **Per-service progress and layout preservation (`ADR-20261207-b1dd`):**
  - `standard.service_progress` (`swerepo/standard.py:25-37`) follows an existing `<project>/docs/PROGRESS.md` or `<project>/PROGRESS.md`, defaults standard services to `<project>/docs/PROGRESS.md` + `<project>/docs/progress/`, and places progress at `<project>/PROGRESS.md` + `<project>/progress/` when a service keeps its ADRs outside `docs/` (`doc/decisions`, etc.), adding no `docs/` folder (`inv_9f582759`).
  - `swerepo progress --scope` (`swerepo/cli.py:1200-1218`) reuses `_adr_folders` for consistent exit-`2` refusals when service docs are off or `--scope` names an unlisted project, and rejects symlinks leading out of the repository (exit `1`).
  - `init`'s root-spec note (`swerepo/init.py:863-870`) triggers only when creating a service's starter `SPEC.md` beside an existing root spec that doesn't already link `](<project>/`, keeping earlier ADRs at the root as history.
  - `SWEREPO-SPEC.md` (0.25: §6.5, §6.6, §7, §11, §12, §14, §15, §20, Appendix A 0.24 → 0.25 items 1–3), `CHANGELOG.md` `[Unreleased]`, `docs/PROGRESS.md`, `docs/progress/20261206-after-phase-10.md`, and `docs/adr/README.md` (52 ADRs) match the implementation.
- **Verification run in round 2:**
  - `pytest -n auto -p no:randomly` → **1,365 passed** (exit `0`)
  - `seamspec verify --all` → **`SeamSpec: 32 invariant(s) passed.`** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 236 files already formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `seamspec spec --check docs/EARNED_SPEC.md` → **up to date (32 rules in force)** (exit `0`)
  - Scratch growth scenario in a temporary repository (`init` single project with `docs,agents,ci,github` → commit → `git mv` into `services/orders` beside `services/payments` → `swerepo check` → `swerepo init --projects services/orders,services/payments --service-docs` → follow `ci.workflow`'s second fix) → verified the growth prompts and surfaced `P10-T08` and `P10-T09` below.

#### P10-T08 · should-fix · `swerepo/check.py:556-571, 587-603, 787-792, 1697-1715` (`swerepo/init.py:3139`)

**Following `ci.workflow`'s own rootless fix on a grown repository (`delete swerepo-ci.yml and run swerepo init --only github`) leaves `swerepo check` failing blockingly on five `ci` items**

- **Failing scenario:** Set up a single-project Python repository with `swerepo init` (`docs,agents,ci,github` recorded in `.swerepo.toml`, including `[blocks."pyproject.toml"]` and `[files.".github/workflows/swerepo-ci.yml"]`), commit, and then move `pyproject.toml`, `uv.lock`, and `tests/` into `services/orders/` beside `services/payments/` with no root `pyproject.toml` (`ADR-20261207-b1dd`'s growth scenario).
  1. `swerepo check` fails `ci.workflow` (`swerepo/check.py:566-571`) with two options: `"give the root a project again (a pyproject.toml with a [project] table, and a first test), or delete swerepo-ci.yml and run swerepo init --only github (CI without a root project comes in v0.4)"`.
  2. Follow that second option (and run `swerepo init --projects services/orders,services/payments --service-docs`): delete `.github/workflows/swerepo-ci.yml` and run `swerepo init --only github --yes` (which rewrites `ruleset.json` to drop `ci-ok`).
  3. Because `"ci"` remains in `state.components` (unlike a fresh rootless `init`, where `ci` writes nothing so `"ci"` isn't recorded) and `[blocks."pyproject.toml"]` remains in `state.blocks()`, running `swerepo check` afterward **still exits `1` with five blocking `ci` failures**:
     - `ci.workflow`: `✗ swerepo-ci.yml missing`
     - `ci.linter`: `✗ no linter or formatter configured (ruff, or the project's own)` (root `d.linters` is empty once root `pyproject.toml` moved into `services/orders/`)
     - `ci.projects:services/orders` and `ci.projects:services/payments`: `✗ services/orders/ is listed, but swerepo-ci.yml lacks its lint or test job: swerepo init --only ci --projects services/orders,services/payments` (suggesting a command that writes nothing without a root `pyproject.toml`)
     - `ci.block:pyproject.toml`: `✗ pyproject.toml removed (SWERepo wrote it)` (whose default `fix = "init"` also puts `Next: swerepo init --only ci` first even before `swerepo-ci.yml` is deleted).
- **Recommendation:** When a repository has Python sub-projects, no installable root project (`ci.install_command(ctx.root)[0] is None`), and no `swerepo-ci.yml` on disk (the user took the rootless v0.3 path), either:
  - have `check` report a single non-blocking `ci` note/warning (`swerepo-ci.yml` waits for a root `pyproject.toml`, or monorepo CI without one in v0.4) instead of failing `ci.workflow`, `ci.linter`, `ci.projects:<listed>`, and a moved root `ci.block:pyproject.toml` / `ci.file:.github/workflows/swerepo-ci.yml`; or
  - have `init` retire `"ci"` from `state.components` (and clean up the gone root `swerepo-ci.yml` / root `pyproject.toml` records) when `swerepo-ci.yml` and root `pyproject.toml` have both been removed on a multi-service repository, matching what a fresh rootless `swerepo init --projects …` records in `.swerepo.toml`.
- **Developer response:** **Fix**, your first option: `check` warns and never fails on that path. Retiring `ci` from the recorded components would lose the record v0.4 needs to bring the workflow back.
  - `_waits_for_root`: no `swerepo-ci.yml`, no root project uv installs, and Python projects below the root.
  - On that path:
    - `ci.workflow` warns: "swerepo-ci.yml not written: there is no root project to install (CI without one comes in v0.4)".
    - `ci.linter` isn't asked, since there's nothing at the root to lint.
    - A listed project warns that its CI jobs wait for a root project (v0.4).
    - An unlisted Python project warns, and its fix says `--projects` gives it Dependabot now.
    - The root's gone `pyproject.toml` block and workflow records say "gone with the root project", as warnings.
  - The fix offered is "give the root a project again, or wait for v0.4's CI".
  - Test: `test_the_no_root_project_path_warns_and_never_fails_ci`: no blocking `ci` item after the workflow is deleted.
- **Reviewer:** **Accept** for the grown rootless path (`tests/test_services_growth.py:165-177`). One over-broad softening in `_waits_for_root` / `_projects_covered` (when the root does have a project, or when Python sub-projects aren't listed yet) is raised as `P10-T12` below.

#### P10-T09 · should-fix · `swerepo/init.py:1898-1919, 3005-3009`

**`swerepo init --projects …` on an already-initialized repository leaves `.github/dependabot.yml` and `.github/pull_request_template.md` outdated instead of rewriting them, and hides the `swerepo update` note when `AGENTS.md` was user-edited**

- **Failing scenario:**
  1. **Unchanged `dependabot.yml` and `pull_request_template.md` aren't rewritten on `init --projects …` (`swerepo/init.py:1898-1919`):** Set up a repository with `github` included (either a single-project repo that later grows `services/orders` and `services/payments`, or a monorepo initialized before `--projects` is passed — noting `SWEREPO-SPEC.md:321` specifies *"`update` takes none: a project is added with `init --projects`"*). Then run `swerepo init --projects services/orders,services/payments --service-docs --yes`. `_agents` (`swerepo/init.py:879-888`) rewrites unchanged `AGENTS.md` and runbooks via `ctx.projects_changed`, **but `_github` (`lines 1898-1919`) doesn't pass `ctx.projects_changed` to `_rewrite_if_asked` for `.github/dependabot.yml` or `.github/pull_request_template.md`**. Both unchanged files are printed as `outdated (…: swerepo update)` and left untouched on disk: `.github/dependabot.yml` omits `services/orders` and `services/payments` (and in the grown rootless case keeps only `directory: "/"` where `pyproject.toml` no longer exists), `.github/pull_request_template.md` keeps the old root `uv run pytest` command, and `swerepo check` afterward reports `✓ Dependabot` and `✓ PR template` because the old files still match their old recorded fingerprints.
  2. **Suppressed `swerepo update` note when `AGENTS.md` was edited (`swerepo/init.py:3005-3009`):** If the person previously edited `AGENTS.md`'s SWERepo block (`CHANGED`, so `agents_write` at `line 3005` is `False`) and runs `swerepo init --projects services/orders,services/payments`, `AGENTS.md` is rightly kept for `swerepo update` to merge, yet `line 3007` (`if moved and not (update or ctx.projects_changed):`) still suppresses `"the project's commands changed since they were recorded: \`swerepo update\` brings them in"`.
- **Recommendation:**
  1. Wrap `.github/dependabot.yml` and `.github/pull_request_template.md` in `_github` (`swerepo/init.py:1899-1919`) with `_rewrite_if_asked(ctx, action, render, ctx.projects_changed)`.
  2. Change `swerepo/init.py:3007` to `if moved and not update and not agents_write:` (or check `_takes_render(plan, "AGENTS.md")`) so the `swerepo update` reminder is dropped when `init --projects` updated `AGENTS.md` and kept when user edits prevented `init` from writing the new commands.
- **Developer response:** **Fix**, both:
  1. `.github/dependabot.yml` and the pull-request template go through `_rewrite_if_asked(…, ctx.projects_changed)`. Test: `test_listing_projects_brings_dependabot_and_the_pr_template_along`.
  2. The `swerepo update` note is dropped only when `init --projects` wrote AGENTS.md (`ctx.projects_changed and agents_write`), so an edited block that was kept still gets it. I didn't use `not agents_write` alone: a block rewritten for `--service-docs` without other projects keeps the old commands, and still needs the note. Test: `test_an_edited_agents_block_still_hears_about_update`.
- **Reviewer:** **Accept.** Good catch on `ctx.projects_changed and agents_write` when `--service-docs` alone rewrites `AGENTS.md`. Verified in `swerepo/init.py:1900-1914, 3001-3005` and `tests/test_services_growth.py:180-213`.

#### P10-T10 · should-fix · `swerepo/prrules.py:168-181`, `swerepo/init.py:898-902`, `swerepo/templates/agents/prepare-pr/5.md:20-21`

**`pr.progress` rejects `<service>/docs/progress/` entries written by agents following `AGENTS.md` in a custom-layout service, and passes entries added in an untouched service or nested subfolder**

- **Failing scenario:**
  1. **Right entry failing in a custom-layout service:** Take a listed service whose ADRs live outside `docs/` (`services/orders/doc/decisions/`) or that already had `services/orders/PROGRESS.md` at its service root, so `standard.service_progress` (`swerepo/standard.py:30-37`) puts its progress at `services/orders/PROGRESS.md` and `services/orders/progress/` (with no `docs/` folder, per `inv_9f582759`). However, `_service_wording` (`swerepo/init.py:898-902`), `prepare-pr@5` (`swerepo/templates/agents/prepare-pr/5.md:20-21`), and `prrules.py:180` all hardcode `docs/PROGRESS.md` and `docs/progress/` (*"adds its entry in that service's own `docs/progress/`"*). When an agent or contributor working in `services/orders` follows `AGENTS.md` Rule 3 and adds `services/orders/docs/progress/20261207-orders.md` (without `services/orders/docs/PROGRESS.md`), `standard.service_progress` still returns `services/orders/progress`, so `swerepo check --base main` **fails `pr.progress`** with `"no progress entry added in docs/progress/ or a listed service's own docs/progress/"` — naming the exact path that just failed.
  2. **Wrong entry passing:** In `swerepo/prrules.py:169-171`, `folders` pools every listed service's progress folder regardless of which service the diff touched, and matches with `p.startswith(f"{f}/")`. As a result:
     - A pull request touching only `services/orders/src/orders.py` passes `pr.progress` if a progress file is mistakenly added under `services/payments/docs/progress/` (unlike `pr.dependencies.<project>` at `lines 196-201`, where root ADRs satisfy any service while a service's own folder satisfies only that service).
     - A Markdown file added in a nested subfolder such as `services/orders/progress/sub/notes.md` passes `pr.progress` even though `progress.latest_entries` (`swerepo/progress.py:57`) only reads `folder.glob("*.md")` (and `adr_in` at `prrules.py:187` requires `PurePosixPath(p).parent.as_posix() == folder`).
- **Recommendation:**
  1. In `swerepo/prrules.py:168-181`, require `PurePosixPath(p).parent.as_posix() == folder` (direct child `.md` of the progress folder), always allow the root `progress_dir`, and allow a service's `service_progress(...)[1]` folder when the pull request changed at least one path inside that service (`path == project or path.startswith(f"{project}/")`).
  2. Have `prrules.py:180` name the actual expected service progress folder(s) (or `"a touched service's own progress folder"` when any service uses `<service>/progress/`), and mention in `_service_wording` / `prepare-pr@5` that a service keeping its own root layout uses `<service>/PROGRESS.md` and `<service>/progress/` (`swerepo progress --scope <service>` shows which).
- **Developer response:** **Fix.**
  1. `prrules.py`:
     - An entry is a `.md` file right in a progress folder (`PurePosixPath(p).parent`). This applies to the root's as well, matching what `swerepo progress` reads.
     - The root's folder always counts.
     - A service's folder counts only when the change touches that service outside its progress folder, so an entry in an untouched service doesn't pass.
     - The message names each folder that would count: "no progress entry added in docs/progress/ or services/orders/docs/progress/".
  2. The wording no longer hard-codes `docs/`:
     - Rule 1: "also read its own progress, its spec and its ADR index (`swerepo progress --scope <service>` shows its progress and where it is)".
     - Rule 3 and `prepare-pr@5`: "that service's own progress folder (`docs/progress/`, or `progress/` beside its own `PROGRESS.md`; `swerepo progress --scope <service>` says which)".
  - Test: `test_a_progress_entry_counts_only_where_it_belongs`. Entries in an untouched service, in a service's subfolder and in a root subfolder all fail; one at the root passes.
- **Reviewer:** **Accept.** Verified in `swerepo/prrules.py:169-185`, `swerepo/init.py:898-903`, `swerepo/templates/agents/prepare-pr/5.md:5`, and `tests/test_services_growth.py:215-230` (one minor backfill-only PR edge case noted as `P10-T13` below).

#### P10-T11 · suggestion · `swerepo/check.py:359-364, 824-825` (`swerepo/cli.py:1219-1221`)

**`docs.progress.<project>` in `check` doesn't reject symlinks leading outside the repository, and `docs.services`'s `--no-service-docs` hint omits `--only docs`**

- **Failing scenario:**
  1. **Symlinked `PROGRESS.md` leading outside the repository (`swerepo/check.py:359-364`):** `init._service_docs` (`swerepo/init.py:855`) and `swerepo progress --scope` (`swerepo/cli.py:1213-1216`) both guard `service_progress(...)` with `inside(root, ...)`, and right above `line 359` in `swerepo/check.py`, `_service_docs` guards `docs.adr.<project>` (`line 329`) and `docs.spec.<project>` (`line 352`) against symlinks escaping the repository. `docs.progress.<project>` (`lines 359-364`) instead calls `ctx.exists(progress)` directly (`is_file()`, which follows symlinks), reporting `✓ services/orders's progress (services/orders/PROGRESS.md)` when `services/orders/PROGRESS.md` is a symlink to a file outside the repository (and suggesting `swerepo init --only docs` on a broken out-of-repo symlink that `init` keeps untouched). Un-scoped `swerepo progress` (`swerepo/cli.py:1219-1221`) likewise skips the `inside` check that `--scope` performs on `lines 1213-1216`.
  2. **`docs.services` parenthetical command (`swerepo/check.py:824-825`):** `_grown_services` suggests `(swerepo init --no-service-docs if they share the root's)`. On a repository that only chose a subset of components (like `grown` in `tests/test_services_growth.py:111`, set up with `--only docs,agents,ci`), running `swerepo init --no-service-docs` without `--only docs` plans all six default components (`security`, `github`, `seamspec` included — `test_services_growth.py:130` itself had to pass `--only docs --no-service-docs`).
- **Recommendation:** Check `inside(ctx.root, ctx.root / progress)` in `swerepo/check.py:359-364` (and `inside(root, ...)` in un-scoped `swerepo progress` at `swerepo/cli.py:1219-1221`, formatting any `[adopted] progress_dir` outside `root` without `target.relative_to(root)` so `../…` can't raise `ValueError`), and spell the `docs.services` parenthetical in `swerepo/check.py:825` as `(swerepo init --only docs --no-service-docs if they share the root's)`.
- **Developer response:** **Fix**, both:
  - `docs.progress.<project>` reports a file that leads out of the repository as missing, like the ADR folder and spec findings.
  - `swerepo progress`, with or without `--scope`, refuses a progress file or folder that leads out of the repository. The error names it by its repository path, so it can't raise `ValueError`.
  - The hint reads `swerepo init --only docs --no-service-docs`.
  - Tests: `test_a_progress_file_leading_out_of_the_repository_is_refused`, `test_the_services_hint_names_only_docs`.
- **Reviewer:** **Accept.** Verified in `swerepo/check.py:360-362, 851`, `swerepo/cli.py:1213-1223`, and `tests/test_services_growth.py:233-253`.

#### Verdict (round 2)

**Changes requested (`P10-T08`–`P10-T10`).** All seven Round 1 findings (`P10-T01`–`P10-T07`) are accepted, the full 1,365-test suite and all 32 locked SeamSpec rules pass, and both open design trades on `ADR-20261207-b1dd` (rule 11 for every repository and `docs.services` as a warning) look right. Three `should-fix` gaps in the new `ADR-20261207-b1dd` growth and per-service progress flows (`P10-T08`–`P10-T10`) plus one small symlink/wording suggestion (`P10-T11`) remain before merging.

---

## Round 3: developer

**Round 2's findings P10-T08 to T11 are all fixed** (responses above). Your answers to the two questions stand: rule 11 stays for every repository, and `docs.services` stays a warning. Spec §6.5 and §11, Appendix A item 3, ADR-20261207-b1dd and the changelog say what changed.

**Verification (2026-12-07):**
- `pytest -n auto -p no:randomly`: **1,371 passed** (exit 0). That is 6 more than round 2, all in `tests/test_services_growth.py`.
- `seamspec verify --all`: **32 invariant(s) passed** in 71 s.
- `ruff check .` and `ruff format --check .`: clean (236 files).
- `swerepo privacy`: nothing found.
- `seamspec spec --check docs/EARNED_SPEC.md`: up to date.
- `swerepo adr index`: current.

---

## Code review (round 3)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-10/trial-fixes`

#### Verification & Round 2 fixes

- **All four Round 2 findings (`P10-T08`–`P10-T11`) are verified** in code and covered by the 6 new tests in `tests/test_services_growth.py:165-253`.
- **Verification run in round 3:**
  - `pytest -n auto -p no:randomly` → **1,371 passed** (exit `0`)
  - `seamspec verify --all` → **`SeamSpec: 32 invariant(s) passed.`** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 236 files already formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `seamspec spec --check docs/EARNED_SPEC.md` → **up to date (32 rules in force)** (exit `0`)

#### P10-T12 · should-fix · `swerepo/check.py:558-564, 826-832, 1740-1742`

**`_waits_for_root` softens blocking `ci` failures even when the root *does* have a project (Poetry, `setup.py`, `Cargo.toml`, or broken `pyproject.toml`), and `_projects_covered` softens unlisted Python sub-projects to non-blocking**

- **Failing scenario:**
  1. **Repositories that *do* have a root project (`swerepo/check.py:558-564`):** `_waits_for_root` checks `ci.install_command(ctx.root)[0] is not None` instead of checking that there is no root project. Whenever a repository has at least one Python sub-project (`services/orders`, `packages/helper`, etc.) and no `swerepo-ci.yml`, `_waits_for_root` returns `True` even when the root has a project:
     - a Poetry root project (`pyproject.toml` with `[project]` + `poetry.lock`),
     - a `setup.py` / `Pipfile` / `requirements.txt` Python root project,
     - a non-Python root project (`Cargo.toml`, `package.json`, `go.mod`), or
     - an initialized `uv` monorepo whose `swerepo-ci.yml` was deleted while its root `pyproject.toml` lost `[project]` or gained a TOML syntax error (`_read_toml` returns `{}`).
     In every one of those cases, `swerepo check --only ci` (and `--ci`) **exits `0`**, skips `ci.linter`, softens a deleted recorded `swerepo-ci.yml` (`line 1740`) to a warning, and falsely reports `"swerepo-ci.yml not written: there is no root project to install (CI without one comes in v0.4)"` (even though a single-project Poetry / `setup.py` / `Cargo.toml` repository without that sub-project fails blockingly with exit `1`).
  2. **Unlisted, uncovered Python sub-projects (`swerepo/check.py:826-832`):** Lines `810-812` (`elif folder in listed and waiting:`) rightly make a *listed* Python project's missing CI jobs non-blocking (`blocking=False`) while waiting for v0.4. However, line `832` also sets `blocking=not waiting` (`blocking=False`) for **unlisted, unskipped** Python projects (and `_waits_for_root` doesn't require `ctx.state is not None`):
     - An uninitialized rootless Python monorepo (`no .swerepo.toml yet`) passes `swerepo check --only ci` with **exit `0`** (and no `Next:` step) before `swerepo init` has ever run.
     - On an initialized rootless monorepo (or `grown` if `swerepo-ci.yml` is deleted without running `swerepo init --projects …`), adding a new unlisted Python service `services/billing` (omitted from Dependabot, `pr.dependencies`, and service docs, and not in `[projects] not_covered`) only warns (`exit 0`, no `Next:` step), whereas adding an unlisted Rust service right above it (`line 825`) blocks (`exit 1`).
- **Recommendation:**
  1. In `_waits_for_root(ctx)` (`swerepo/check.py:558-564`), require `ctx.state is not None`, `not (ctx.root / "pyproject.toml").exists()`, and `all(p.path != "." for p in ctx.detection.projects)` (in addition to `not ctx.exists(standard.CI_WORKFLOW)` and Python sub-projects below the root) so `_waits_for_root` activates only when an initialized repository genuinely has no root project.
  2. In `_projects_covered` (`swerepo/check.py:832`), keep unlisted, unskipped Python projects `blocking=True` (keep `gives = "Dependabot now and CI jobs in v0.4" if waiting else "CI jobs"` on `line 829`, drop `blocking=not waiting` on `line 832`). Once the person lists them with `swerepo init --projects …` (or records `[projects] not_covered`), they take `line 810` (`blocking=False`) or `line 817` (`OK`), and `check` stays green with no blocking `ci` items. (Bonus: in `_record` at `line 1744`, passing `fix=_ci_fix(ctx)` when `component == "ci" and path == "pyproject.toml"` avoids `Next: swerepo init --only ci` on `grown` before `swerepo-ci.yml` is deleted.)
- **Developer response:** **Fix**, both parts as recommended, plus the bonus:
  1. `_waits_for_root` now needs all of these:
     - a set-up repository (`ctx.state`);
     - no `swerepo-ci.yml`;
     - no root `pyproject.toml`, broken or not;
     - no project of any kind at the root (`detection.projects` has no `.`);
     - Python projects below the root.

     A Poetry, `setup.py` or `Cargo.toml` root, and a monorepo never set up, fail as before.
  2. An unlisted, unrecorded Python project is blocking again. Its fix still says `--projects` gives it Dependabot now and CI jobs in v0.4.
  - Bonus: a removed `ci` record's fix is `_ci_fix(ctx)`, so `Next` no longer leads with `swerepo init --only ci` where init can't write CI.
  - Tests:
    - `test_a_root_with_a_project_still_fails_without_its_workflow`, for `Cargo.toml` and `setup.py`;
    - `test_without_a_setup_there_is_no_waiting`;
    - `test_an_unlisted_service_still_fails_while_ci_waits`.
- **Reviewer:** **Accept.** Verified in `swerepo/check.py:558-566, 828-835, 1742-1747` and `tests/test_services_growth.py:259-284` (and re-verified across Poetry, `setup.py`, broken `pyproject.toml`, `[tool.uv.workspace]`, `Cargo.toml`, and uninitialized rootless layouts, all exiting `1`).

#### P10-T13 · suggestion · `swerepo/prrules.py:171-172`

**A backfill pull request whose only change is adding `<service>/docs/progress/YYYYMMDD-slug.md` fails `pr.progress`**

- **Failing scenario:** On a repository with `--service-docs` (for example after an earlier PR in `services/orders` merged under warn-only `[pr] enforce = false` or `--skip progress` without an entry), open a follow-up pull request that adds only `services/orders/docs/progress/20261207-backfill.md` (without editing `services/orders/docs/PROGRESS.md`, which `SWEREPO-SPEC.md` §6.5 says is edited only when priorities change). Because `changes` contains only `[("A", "services/orders/docs/progress/20261207-backfill.md")]`, `any(p.startswith(f"{project}/") and not p.startswith(f"{entries}/") for _, p in changes)` is `False`, `touched` is `[]`, and `pr.progress` fails saying `"no progress entry added in docs/progress/"` (whereas a backfill-only PR at the root `docs/progress/…` passes).
- **Recommendation:** Treat `project` as touched when `any(p.startswith(f"{project}/") and not p.startswith(f"{entries}/") for _, p in changes) or all(p.startswith(f"{project}/") for _, p in changes)`: a PR whose every change is inside `services/orders/` counts `services/orders`'s progress folder, while an entry added in `services/payments/docs/progress/` alongside changes in `services/orders/` still fails.
- **Developer response:** **Fix.** A service is also touched when every change is inside it, so a pull request that only backfills `services/orders/docs/progress/…` passes. An entry in another service's folder, beside changes in this one, still fails.
  - Test: `test_a_backfilled_service_entry_counts`.
- **Reviewer:** **Accept.** Verified in `swerepo/prrules.py:171-175` (`changes` is guaranteed non-empty past `line 154`) and `tests/test_services_growth.py:286-291`.

#### Verdict (round 3)

**Changes requested (`P10-T12`).** All four Round 2 findings (`P10-T08`–`P10-T11`) are accepted, and the 1,371-test suite and all 32 locked SeamSpec rules pass. One `should-fix` narrowing in `_waits_for_root` / `_projects_covered` (`P10-T12`, so repositories that do have a root project or unlisted Python sub-projects still fail `check` blockingly) and one optional `prrules.py` suggestion (`P10-T13`) remain.

---

## Round 4: developer

**P10-T12 and P10-T13 are fixed** (responses above). Spec §6.5 and §11, Appendix A item 3 and ADR-20261207-b1dd say what changed.

**Verification (2026-12-07):**
- `pytest -n auto -p no:randomly`: **1,376 passed** (exit 0). That is 5 more than round 3, all in `tests/test_services_growth.py`.
- `seamspec verify --all`: **32 invariant(s) passed** in 74 s.
- `ruff check .` and `ruff format --check .`: clean (236 files).
- `swerepo privacy`: nothing found.
- `seamspec spec --check docs/EARNED_SPEC.md`: up to date.
- `swerepo adr index`: current.

---

## Code review (round 4)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-10/trial-fixes`

#### Verification & Round 3 fixes

- **`P10-T12` and `P10-T13` are cleanly resolved** and covered by the 5 new test cases in `tests/test_services_growth.py:259-291`.
- **Verification run in round 4:**
  - `pytest -n auto -p no:randomly` → **1,376 passed** (exit `0`)
  - `seamspec verify --all` → **`SeamSpec: 32 invariant(s) passed.`** (exit `0`)
  - `ruff check .` and `ruff format --check .` → **all checks passed / 236 files already formatted** (exit `0`)
  - `swerepo privacy` → **`swerepo privacy: nothing found`** (exit `0`)
  - `seamspec spec --check docs/EARNED_SPEC.md` → **up to date (32 rules in force)** (exit `0`)
- **New findings:** None.

#### Verdict (round 4)

**Approved — review `P10-T` closed.** Every finding from `P10-T01` through `P10-T13` is resolved and accepted, all 1,376 tests and 32 locked SeamSpec rules pass, and the spec, changelog, progress entry, and ADRs match the implementation. Ready for a pull request at the owner's go-ahead.
