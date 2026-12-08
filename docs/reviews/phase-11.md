# Code Review · Phase 11: broader Python and ergonomics for agents (reviews P11-D and P11-F)

SWERepo 0.4.0 is Phase 11 (spec §20): CI for Python projects that aren't a uv project at the root, and smaller tools that save an agent's time on every pull request. This round designs the changes before any code.

**Status:** open · **Rounds:** design rounds 1 and 2 (design accepted 2026-12-07); built; code review P11-F round 1 next · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P11-D<nn>` (design) and `P11-F<nn>` (implementation); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-11/design`. Design ADR: ADR-20261207-7a95 (PROPOSED).

The points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

### Developer summary (design round, before code)

#### What 0.4.0 holds

| # | Change | Where it came from |
|---|---|---|
| A | **CI for a monorepo without a root project** | P10-D12 option B, deferred to v0.4 (decided) |
| B | **Poetry and `requirements.txt` projects in CI** | §20 Phase 11; refused today by `ci.install_command` |
| C | **An opt-in type checker** (`--typecheck ty\|pyright\|mypy`) | §19.4 |
| D | **`swerepo progress new "Title"`** and word-boundary file names | §20 Phase 11; ADR slugs cut mid-word |
| E | **Changelog fragments, opt-in** | §19.10 |
| F | **`--pr` per component**: two options, the owner chooses | §19.8 |
| G | **Editor commands** around the `docs/agents/` runbooks | §20 Phase 11 |
| H | **Smaller items**: the hygiene test command, the skip-progress label, `ci.tools` from `uv.lock` | trials after PR #41 |
| I | **The release plan**: two options, the owner chooses | Phase 14 added to the spec |

#### Checked before designing (on this machine, 2026-12-07)

| What | Answer |
|---|---|
| `uv venv && uv pip install -r requirements.txt && uv run --no-project pytest`, in a project with only `requirements.txt` | works; `uv run --no-project` uses `.venv` without reading or writing a `pyproject.toml` |
| `uvx poetry@2.2.1 lock`, `install`, `run pytest`, in a Poetry project | works; no Poetry installed globally |
| `uv sync --locked --directory services/api` in a virtual uv workspace (root `pyproject.toml` with only `[tool.uv.workspace]`) | installs that member alone from the root `uv.lock` |
| SeamSpec 0.1.2's runner, which pytest it runs | `VIRTUAL_ENV`, else the root's `.venv` or `venv`, else `PATH` |
| SeamSpec's hygiene tests (`tests/seamspec/`) | import only the standard library and pytest |
| `adr.slug` | cuts at 60 characters, even mid-word: ADR-20261204-a8d1's file name ends in `-mov` |
| `[pr] skip_progress_label` | read and validated by `state.py`, but the governance job never passes it to `check` |

**Not verified, because it needs GitHub or another editor:** the command-file formats of Gemini CLI, Cursor, Copilot and Antigravity (change G). The build checks each against its current documentation and records the source in the ADR.

---

#### Change A: CI for a monorepo without a root project (decided)

**Today.** `swerepo-ci.yml` (`ci/workflow@4`) always has root `lint`, `test` and `test-macos` jobs that run `uv sync` at the root. With `--projects` and no root `pyproject.toml`, `init` writes no workflow and `check` says it "waits for v0.4". The `seamspec` job runs the locked rules with the root's pytest, which doesn't exist without a root project.

**Design.**
1. **`ci/workflow@5`.** When the root has no Python project (no `pyproject.toml`, or a virtual uv workspace root with no `[project]`), the root `lint`, `test` and `test-macos` jobs are left out. Each listed project gets `lint-<job>`, `test-<job>` and, new, `test-macos-<job>` (same push-only rule as today's `test-macos`).
2. **The `seamspec` job without a root project.** It runs `uv venv` and `uv pip install pytest` at the root, plus `pytest-xdist` when the SeamSpec config's test command uses `-n`, and sets `VIRTUAL_ENV` for the run step. The hygiene tests need nothing else.
   - Locked rules that import a service's code need that service installed. An optional `[seamspec] project = "services/api"` installs that one project into the same environment (with its own install command, change B). One project, because SeamSpec 0.1.2 has one runner per repository; per-folder runners wait for SeamSpec.
3. **`ci-ok`** needs every job, as inv_09cc1c20 requires. The rule's test builds workflows with a root project only; the replacement rule (proposed with the code) adds the rootless shape. Until it's approved, the old rule's test still passes, because the rootful workflow doesn't change.
4. **A virtual uv workspace root**: members install with `uv sync --locked --directory <member>` from the root `uv.lock`, which `ci.workspace_root` already finds.
5. **Rulesets.** `ci-ok` is again the one required check in the ruleset, as with a root project. Today's rootless setup leaves the ruleset without a status check.
6. **`check`.** "Waits for v0.4" becomes a plain **missing** `swerepo-ci.yml`, fixed by `swerepo init --only ci`. `swerepo update` offers it to repositories set up with 0.3.
7. **Locally.** `swerepo init` without a root project prints how to run the locked rules: `uv venv && uv pip install pytest`, then `seamspec verify --all`. `AGENTS.md` and `CONTRIBUTING.md` list each project's commands (they already do), and no root `uv sync`.

#### Change B: Poetry and `requirements.txt` in CI

**Today.** `ci.install_command` refuses a `poetry.lock` without `uv.lock`, and a folder whose `pyproject.toml` has no `[project]` table. `commands.py` already writes `poetry run …` for `AGENTS.md`.

**Design.** One package-manager table, used by CI, `AGENTS.md`, `CONTRIBUTING.md` and "What's left":

| Manager | Found by | Install | Run |
|---|---|---|---|
| uv | `uv.lock`, or a `[project]` table and no other lock | `uv sync --locked` (or `uv sync` with no lock) | `uv run <tool>` |
| poetry | `poetry.lock`, or `[tool.poetry]` | `uvx poetry@<pin> install` | `uvx poetry@<pin> run <tool>` |
| pip | `requirements.txt` and no `pyproject.toml` with `[project]` | `uv venv && uv pip install -r requirements.txt` (and `requirements-dev.txt` when present) | `uv run --no-project <tool>` |

1. **One installer on the runner.** Every job sets up uv as today (pinned `astral-sh/setup-uv`). Poetry runs through `uvx` at a pinned version, recorded as `[ci] poetry = "2.2.1"` and moved by `swerepo update` like the other pins (ADR-20261122-4a06). No `pip install poetry`.
2. **Tools a pip project lacks.** ruff and pytest come from its requirements when listed; otherwise CI adds them with `uv pip install ruff pytest` at SWERepo's pinned versions. `init` writes a starter `ruff.toml` and `pytest.ini` only when the project has neither the file nor a section in `setup.cfg` or `tox.ini`.
3. **A project with both `uv.lock` and `poetry.lock`** stays uv, as today. A project with none of the three stays refused, with the reason.
4. **Dependabot** needs no change: since 0.3 (`github/dependabot@3`), a folder with a `uv.lock` gets a `uv` entry and one with Poetry or pip files gets a `pip` entry, which Dependabot uses for Poetry too.
5. **The new-dependency rule** (`prrules.py`) reads `[tool.poetry.dependencies]` and `requirements.txt` as well as `[project] dependencies`.

#### Change C: an opt-in type checker (§19.4)

1. `--typecheck ty|pyright|mypy|none` on `init` and `update`, recorded as `[ci] typecheck`. Default `none`; in a terminal, `init` asks with `none` as the default.
2. A `typecheck` job (and `typecheck-<job>` per listed project) runs the checker with the project's run command. ty and pyright come through `uvx` at pinned versions; mypy through the project's own environment, so it sees the installed packages.
3. **An existing codebase.** When a run of the checker on the current tree finds errors, the job starts as advisory (`continue-on-error: true`, and `ci-ok` treats it as allowed to fail), as the gradual ruff move does (ADR-20261122-4a06). `swerepo init --typecheck-enforce` makes it required once the errors are gone; `check` reports advisory as **outdated** with that command.
4. `AGENTS.md`'s commands gain a `Type check:` line (`agents/block@6`).

#### Change D: `swerepo progress new "Title"` and file names

**Today.** Agents write the progress entry by hand from `docs/progress-entry@1`'s comments, choosing the date and the file name themselves. `adr.slug` cuts at 60 characters mid-word.

**Design.**
1. `swerepo progress new "Title"` writes `docs/progress/YYYYMMDD-<slug>.md` from `docs/progress-entry@2`: the title, the date, a `Branch:` line from the current branch, and the sections to fill. `--scope services/api` writes into that service's `docs/progress/` when service docs are on. When the name is taken, it adds `-2`, `-3`.
2. **Word-boundary slugs** for ADRs and progress entries: at most 60 characters, cut at the last `-` before the limit. Existing file names don't change; only new files get the new rule.
3. `docs/agents/prepare-pr.md` (`agents/prepare-pr@6`) and the working rules (`agents/block@6`) name the command.

#### Change E: changelog fragments, opt-in (§19.10)

1. `--changelog-fragments` on `init` and `update`, recorded as `[docs] changelog = "fragments"`. Default: Keep a Changelog edited in place, as today.
2. `swerepo changelog new "Line" --type added|changed|fixed|removed|security|deprecated` writes `changelog.d/<branch-slug>.<type>.md`. One fragment per type and branch; a second line of the same type is added to the same file.
3. `swerepo changelog release <version>` moves every fragment into a new `## [<version>] - <date>` section, under `## [Unreleased]` (kept, empty), and deletes the fragments. `--dry-run` prints the section and changes nothing.
4. The pull-request rule asks for a fragment instead of a `CHANGELOG.md` edit when fragments are on. The `hygiene/changelog` test accepts either shape.
5. No towncrier: one more dependency for twenty lines of code, and its config would be a second place to read.

#### Change F: `--pr` per component (§19.8, the owner chooses)

The README promises that SWERepo never commits, pushes, merges or opens a pull request for you. `--pr` would break that promise.

- **Option 1 (recommended): don't build it.** Keep the promise. Answer §19.8 "no", with the reason, and close it. `init` already prints the git commands for each step; agents run them.
- **Option 2: an explicit opt-in.** `init --pr`, in a terminal only, lists every git and `gh` command it will run and asks for a yes. It opens one pull request per component, in dependency order; `--dry-run` lists them only. The README's promise becomes "never without your yes, in a terminal".

#### Change G: editor commands

1. For each editor chosen with `--agents` (Claude Code, Gemini CLI, Cursor, Copilot, Antigravity), `init` writes four thin commands that each say "follow `docs/agents/<runbook>.md`": `prepare-pr`, `address-review`, `record-adr` and `update-spec`.
   - Claude Code: `.claude/commands/swerepo/<name>.md`
   - Gemini CLI: `.gemini/commands/swerepo/<name>.toml`
   - Cursor: `.cursor/commands/swerepo-<name>.md`
   - Copilot: `.github/prompts/swerepo-<name>.prompt.md`
   - Antigravity: `.agent/workflows/swerepo-<name>.md`
2. They are starter files (spec §6): written once, never updated by `swerepo update`, and `check` only says whether they exist. The runbooks stay the one source of the steps.

#### Change H: smaller items

1. **`hygiene/ci-tests@2`.** The hygiene test that checks CI runs the tests also accepts the other managers' commands and per-project test jobs. Repositories that locked a rule on `@1`'s test need a supersede, which `update` explains when it offers `@2`.
2. **The skip-progress label.** `ci/job-governance@5` passes `--skip progress` to `check` when the pull request has the `[pr] skip_progress_label` label.
3. **`ci.tools`** reads the resolved versions from `uv.lock` instead of the ranges in `pyproject.toml`, so the pins it reports match what CI installs.

#### Change I: the release plan (the owner chooses)

- **Option 1 (recommended):** 0.4.0 is Phase 11 alone. Phase 12 is 0.5.0, Phase 13 is 0.6.0, Phase 14 is 0.7.0. Smaller releases, each reviewed on its own.
- **Option 2:** 0.4.0 waits for Phase 12 as well, as §20 lists today.

#### End to end: a monorepo without a root project

```text
repo/
  services/api/   pyproject.toml + uv.lock
  services/web/   pyproject.toml + poetry.lock
  tools/etl/      requirements.txt
```

`swerepo init --projects services/api,services/web,tools/etl --typecheck ty` writes `swerepo-ci.yml` with `lint-api`, `test-api`, `test-macos-api` (`uv sync --locked`), `lint-web`, `test-web`, `test-macos-web` (`uvx poetry@2.2.1 install`), `lint-etl`, `test-etl`, `test-macos-etl` (`uv venv && uv pip install -r requirements.txt`), `typecheck-api`, `typecheck-web`, `typecheck-etl`, `workflow-audit`, `seamspec` (pytest in a root venv), `dependency-review`, `governance` and `ci-ok`, which needs all of them. Dependabot keeps its `uv` entry for `services/api` and `pip` entries for the other two. `AGENTS.md` lists each project's commands.

#### Locked rules this touches

| Rule | What changes |
|---|---|
| inv_09cc1c20 (ci-ok needs every job) | still holds; replacement rule with the rootless and typecheck shapes, proposed with the code |
| inv_2c3b6053, inv_1002d669, inv_4a53ca43, inv_5201541f | must keep passing; the new flags are tested against them |
| inv_7bc9c95a (released templates are frozen) | every change is a new template version |
| inv_11ce8c5b | must keep passing with the new templates |

#### Questions for the reviewer

1. Is running Poetry through `uvx poetry@<pin>` sound, or should CI install Poetry another way?
2. For pip projects, should CI add ruff and pytest when the requirements don't list them, or refuse and tell the person?
3. The rootless `seamspec` job installs at most one project (`[seamspec] project`). Is that enough until SeamSpec has per-folder runners?
4. Should the type checker start advisory on an existing codebase, or required with a baseline file?
5. ty is still pre-1.0. Should it be offered, and should it be the default when asked in a terminal?
6. Fragments: one file per type and branch, or one file per entry?
7. `--pr`: option 1 or 2? Any risk in option 1 we haven't named?
8. Editor commands as starter files that `update` never touches: right, or should they be managed like the runbooks?
9. Is anything in Phase 11's spec line missing from this design?

---

### Reviewer findings (design round 1)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-11/design`

#### Strengths

- **Pre-design empirical checks (`CODE_REVIEW.md:28-40`):** Verifying `uv run --no-project`, `uvx poetry@2.2.1`, virtual `uv` workspaces (`--directory`), SeamSpec 0.1.2's runner lookup, and `adr.slug`'s mid-word truncation before writing code grounds Changes A, B, D, and H in actual tool behaviour.
- **Single-installer runner model (`CODE_REVIEW.md:62-70`, `ADR-20261207-7a95:25, 35`):** Keeping `astral-sh/setup-uv` as the sole runner bootstrap across `uv`, Poetry (`uvx poetry@<pin>`), and `pip` (`uv venv` + `uv pip install`), and declining `towncrier` and synthetic root `pyproject.toml` files (`ADR-20261207-7a95:36-37`), preserves KISS and zero unnecessary runtime dependencies.
- **Right recommendations on both owner choices (Changes F and I):** Recommending against `--pr` (preserving SWERepo's non-mutating git/GitHub boundary and `inv_85e2dc65`) and shipping Phase 11 on its own as `0.4.0` before TypeScript/polyglot CI in Phase 12 keeps trust boundaries intact and release blast radius small.

---

#### Answers to the nine reviewer questions & views on the two owner choices

1. **Q1 — Poetry via `uvx poetry@<pin>` (`Change B`):** **Sound as the CI runner binary**, with two required adjustments (see `P11-D03`):
   - In CI, create the project `.venv` for `${{ matrix.python }}` first (`uv venv`) and bind Poetry to it (`VIRTUAL_ENV` or `POETRY_VIRTUALENVS_IN_PROJECT=true`); otherwise `uvx poetry@<pin>` runs inside `uv`'s isolated tool environment and can create or select a cache virtualenv using the wrong Python interpreter instead of `${{ matrix.python }}`.
   - Keep `uvx poetry@<pin>` for CI workflows only, while keeping local commands in `AGENTS.md` and `CONTRIBUTING.md` idiomatic (`poetry install`, `poetry run …`, as `swerepo/commands.py:33` already writes), so local contributors use their own Poetry environment and `AGENTS.md` does not go stale on every Poetry pin bump.
2. **Q2 — `pip` projects without `ruff` and `pytest` in `requirements.txt` (`Change B.2`):** **CI should add pinned `ruff` and `pytest`**, while `init` and `check` (`ci.tools`) note locally that they aren't listed in requirements. Many `requirements.txt` services and tools intentionally list only production runtime dependencies in `requirements.txt` so container builds don't install test/lint packages; refusing CI would block the most common legacy `requirements.txt` setup. (Also ensure the project itself is importable under `pytest` — see `P11-D03`.)
3. **Q3 — Rootless `seamspec` job installing at most one `[seamspec] project` (`Change A.2`):** **Yes, sufficient** while SeamSpec 0.1.2 has one runner per repository. The four hygiene rules need only the standard library and `pytest`, and installing one designated service covers repos that lock behavioural invariants on their core service without risking transitive dependency clashes across multiple services in one root `.venv`. Watch SeamSpec 0.1.2's `VIRTUAL_ENV` lookup trap (`P11-D02` point 4).
4. **Q4 — Type checker on an existing codebase: advisory first vs required with a baseline file (`Change C.3`):** **Advisory first** (`continue-on-error: true` on the typecheck step, upgraded with `swerepo init --typecheck-enforce`), **not** a baseline file. `ty`, `pyright`, and `mypy` share no native baseline format (neither upstream `mypy` nor upstream `pyright` ships a built-in baseline flag), and maintaining a SWERepo-specific baseline file would rot across checker upgrades. However, decide advisory vs required from repository history / existing checker config rather than executing the type checker during `make_plan` (`P11-D01`).
5. **Q5 — Offering pre-1.0 `ty`, and its terminal default (`Change C.1`):** **Offer `ty`, keep the default `none`, and do not add an unasked terminal prompt** (`P11-D01`). `ty` fits `uv` repositories naturally, runs fast in CI, and pinning `uvx ty@<pin>` insulates repositories from pre-1.0 churn until `swerepo update` (with advisory mode protecting existing trees). Keeping the default `none` honours spec §19.4 ("opt-in typecheck job"), and omitting an unprompted terminal question avoids breaking locked rule `inv_5201541f`.
6. **Q6 — Changelog fragments: one file per type and branch, or one file per entry (`Change E.2`):** **One file per entry** (`changelog.d/YYYYMMDD-<slug>.<type>.md`, with `-2`, `-3` on collision, matching `progress new`), rather than `<branch-slug>.<type>.md`. Branch names repeat across PRs in a single release cycle (`fix/typo`, `chore/deps`, `swerepo-setup`) — recreating the merge conflicts fragments exist to prevent — and fail or mislead on detached `HEAD` or ticket-prefixed branches (`P11-D06`).
7. **Q7 & Owner Choice 1 — `--pr` per component (`Change F`, spec §19.8):** **Recommend Option 1 (do not build `--pr`; answer §19.8 "no" and close it).**
   - *Why:* SWERepo's core safety promise (`SWEREPO-SPEC.md` §5.4, §17, `README.md`, `ADR-20261201-8142`, and locked critical rule `inv_85e2dc65`) is that SWERepo never commits, pushes, merges, or opens pull requests. Option 2 (`init --pr` opening sequential PRs per component) requires superseding `inv_85e2dc65` and breaks mid-sequence on real repositories: commit hooks or GPG signing prompts fail `git commit`, SSO/branch rules block `git push`, and component group 4 (`github` ruleset) *cannot* apply `ci-ok` until group 2's (`ci`) PR has passed CI and **merged** to the default branch.
   - *Any un-named risk in Option 1?* Only one minor staged-adoption wrinkle (`SWEREPO-SPEC.md` §10's four-PR sequence): running `init --only <group>` for group 2 while group 1's `swerepo-setup` PR is still open reuses the `swerepo-setup` branch unless group 1 has merged first. Merging each staged PR before cutting the next is already the right order (so `swerepo-ci.yml` lands on `main` before `github` applies the ruleset), and `init` already prints the ready-to-run `git push … && gh pr create …` command.
8. **Q8 — Editor commands as starter files vs managed files (`Change G.2`):** **Starter files are the right call.** Keeping all workflow steps in the managed `docs/agents/<runbook>.md` files while making the editor wrappers thin starter pointers lets teams customize editor-specific frontmatter (`description`, model/agent hints, trigger phrases) without `swerepo update` reporting `changed` or overwriting them. Use non-deprecated editor paths (`.agents/skills/swerepo-<name>/SKILL.md` for Antigravity) and report missing wrappers as **non-blocking** in `check` so existing `0.1`–`0.3` repositories don't fail `check --ci` on `0.4.0` release day (`P11-D07`).
9. **Q9 — Anything missing from Phase 11's spec line (`SWEREPO-SPEC.md` §20)?** Every item explicitly listed on §20's Phase 11 line (`Poetry`, `requirements.txt`, `--typecheck`, `swerepo progress new`, changelog fragments, `--pr`, editor commands) plus `P10-D12` option B (rootless monorepo CI) is present. The one `v0.4` promise elsewhere in the codebase that this design misses is **per-project gradual move to ruff for listed projects** (`swerepo/init.py:1192-1193`: `"a listed project gets no gradual move to ruff until v0.4"` — see `P11-D09`). (`docs/PROGRESS.md:28` also tracks `"strict mode running the locked rules twice with ci"` under general notes for later phases, though §20 doesn't assign it to Phase 11.)
10. **Owner Choice 2 — Release plan (`Change I`):** **Recommend Option 1 (`0.4.0` = Phase 11 alone; `0.5.0` = Phase 12; `0.6.0` = Phase 13; `0.7.0` = Phase 14).**
    - *Why:* Phase 11 already spans 8 substantial changes across `ci`, `docs`, `agents`, `prrules`, `seamspec` hygiene templates, and `inv_09cc1c20`. Releasing and trialing broader Python CI (`rootless`, `Poetry`, `pip`, `--typecheck`) as `0.4.0` before adding TypeScript/Node ecosystems in `0.5.0` matches the clean one-phase-per-minor cadence of `0.2.0` (Phase 9) and `0.3.0` (Phase 10). Remember to update the `"comes in v0.4"` / `"comes in v0.5"` references in `SWEREPO-SPEC.md`, `docs/PROGRESS.md`, and `swerepo/init.py:1206-1211` (`P11-D09`).

---

#### Findings

#### P11-D01 · blocker · Change C (`CODE_REVIEW.md:76-81, 144`, `ADR-20261207-7a95:26`; `.seamspec/tests/test_inv_5201541f.py:270-277`, `.seamspec/tests/test_inv_1002d669.py:25-35`, `swerepo/cli.py:571-615`, `swerepo/templates/ci/workflow/4.yml:149-162`)
**Change C breaks locked critical rules `inv_5201541f` and `inv_1002d669`, runs external/network tools during planning, and mismodels `continue-on-error: true` in `ci-ok`**

- **Problem:**
  1. *Terminal prompt breaks `inv_5201541f` (`CODE_REVIEW.md:78` vs `.seamspec/tests/test_inv_5201541f.py:272-277`):* Line 78 says *"in a terminal, `init` asks with `none` as the default."* In `test_inv_5201541f.py:272-277`, the locked test monkeypatches `cli._interactive` to `True` and invokes `init --path <root> --only ci,seamspec` with fixed stdin `input="y\ny\n" + "n\n" * 3` (`y` for the setup branch, `y` for `"Apply?"`, `n` for `"Review the proposed rules now?"`). Asking an unprompted `--typecheck` question when `ci` runs in a terminal consumes `"y"` (either rejecting `"y"` as not one of `ty|pyright|mypy|none`, or shifting `"Apply?"` onto `"n"`), immediately failing `inv_5201541f`.
  2. *Running the checker on the current tree breaks `inv_1002d669` and offline `make_plan` (`CODE_REVIEW.md:80`):* Line 80 says *"When a run of the checker on the current tree finds errors, the job starts as advisory"*. Running `uvx ty`, `uvx pyright`, or `mypy` inside `make_plan` (called by `init --dry-run`) violates `inv_1002d669` (`init --dry-run` leaves every file, folder, size, and mtime unchanged: `mypy` creates `.mypy_cache/`, `uvx` requires network access or writes cache, and `mypy` isn't installed before the project environment exists) and executes untrusted/uninstalled project tooling during read-only planning.
  3. *`continue-on-error: true` vs `ci-ok` (`CODE_REVIEW.md:80`):* Line 80 says *"(`continue-on-error: true`, and `ci-ok` treats it as allowed to fail)"*. In GitHub Actions, a job (or step) with `continue-on-error: true` already reports `needs.<job>.result == "success"` when the command exits non-zero (GitHub's `needs` context exposes only `.result` and `.outputs`, never step `.outcome`). If `ci-ok`'s `jq` script exempted `typecheck` from `!= "success"` (allowing `"failure"`), a cancelled, unexpectedly skipped, or runner-failed `typecheck` job would pass `ci-ok` silently.
- **Suggestion:**
  1. Keep `--typecheck` flag-driven with no unprompted terminal question on `init` (preserving `inv_5201541f`; when an existing `[tool.mypy]`, `mypy.ini`, `[tool.pyright]`, `pyrightconfig.json`, `[tool.ty]`, or `ty.toml` is detected and `--typecheck` wasn't passed, emit a plan `note` naming `--typecheck <detected>`).
  2. Never run the type checker during `make_plan` or `init`. Use the same deterministic rule as `lint = "gradual"` (`inv_197d9002`, `init._existing_codebase`): start as **advisory** on an existing codebase with commit history (unless that checker is already configured in the project or `--typecheck-enforce` is given) and **required** on a new repository with no commits, recorded in `.swerepo.toml` so `swerepo init --typecheck-enforce` promotes it cleanly.
  3. Put `continue-on-error: true` on the typecheck `run:` step (or job) and keep `ci-ok` requiring `result == "success"` for `typecheck` and `typecheck-<job>`, so cancelled or skipped jobs still fail `ci-ok`.
- **Developer response:** **Fix**, all three, as suggested.
  1. **No new question.** `--typecheck` is a flag only; `init` asks nothing new in a terminal, so `inv_5201541f`'s answers still line up. When the project already configures a checker (`[tool.mypy]`, `mypy.ini`, `[tool.pyright]`, `pyrightconfig.json`, `[tool.ty]`, `ty.toml`) and no `--typecheck` was given, the plan adds a note naming `--typecheck <that checker>`.
  2. **The checker never runs during planning.** Advisory or required is decided as `lint = "gradual"` decides it (`init._existing_codebase`): advisory on a repository with commit history, unless that checker is already configured there or `--typecheck-enforce` is given; required on a repository with no commits. Recorded as `[ci] typecheck_advisory = true`; `swerepo init --typecheck-enforce` clears it, and `check` reports advisory as **outdated** with that command.
  3. **`continue-on-error: true` goes on the checker's `run:` step**, not the job, so the job's result stays `success` when only the check fails. `ci-ok` keeps requiring `success` for `typecheck` and `typecheck-<job>`, so a cancelled or skipped job still fails it. The step writes the checker's count to the job summary, so an advisory failure is still visible.
- **Reviewer:** Accept *(flag-only keeps `inv_5201541f` green, history/config detection keeps `make_plan` read-only and offline under `inv_1002d669`, and step-level `continue-on-error` keeps `ci-ok` strict against cancelled/skipped jobs; wrap the command in `if ! <cmd>; then … >> "$GITHUB_STEP_SUMMARY"; exit 1; fi` so `bash -e` writes the summary before exiting non-zero)*

#### P11-D02 · blocker · Change A (`CODE_REVIEW.md:49-56, 136-137`, `ADR-20261207-7a95:24`; `swerepo/init.py:1214-1241, 1279-1290`, `swerepo/seamspec_component.py:263-266`, `swerepo/rebuild.py:58-60`, `swerepo/check.py:643-669, 816-823`, `swerepo/cli.py:925`, `swerepo/templates/ci/workflow/4.yml:152`)
**Change A has six rootless-CI gaps across empty `--projects`, YAML job collisions, `ci-ok`, SeamSpec `VIRTUAL_ENV`, `rebuild`/`check`, and `0.3.0` upgrades**

- **Problem:**
  1. *Rootless `init` without `--projects` (zero test jobs) and example job naming (`CODE_REVIEW.md:49, 137`):* If `swerepo init` runs on a rootless monorepo without `--projects` (`listed == []`) and `ci/workflow@5` simply omits root `lint`, `test`, and `test-macos`, `swerepo-ci.yml` will contain **no lint or test jobs at all** while `ci-ok` passes green and `ruleset.json` requires `ci-ok`. (Also note `CODE_REVIEW.md:137` writes `lint-api`, `lint-web`, `lint-etl` for `services/api,services/web,tools/etl`, whereas `ci.Project("services/api", …).job` at `swerepo/ci.py:67` produces `lint-services-api`, `lint-services-web`, `lint-tools-etl`, and `_listed_projects` at `swerepo/init.py:1222, 1230` currently rejects `tools/etl` for having no `pyproject.toml`.)
  2. *Duplicate YAML job keys with `test-macos-<job>` and `typecheck-<job>` (`swerepo/init.py:1233-1240`):* `_listed_projects` currently checks only `len(set(jobs)) == len(jobs)` and `{f"lint-{job}", f"test-{job}"} & ci.FIXED_JOBS`. With `test-macos-<job>` added, two folders such as `services/api` (`test-macos-` + `services-api`) and `macos/services/api` (`test-` + `macos-services-api`) render the **exact same YAML key `test-macos-services-api`**, silently overwriting a job in `swerepo-ci.yml`.
  3. *`ci-ok` fails every pull request on `test-macos-<job>` (`swerepo/templates/ci/workflow/4.yml:152`):* `ci-ok`'s `jq` expression hardcodes `if .key == "test-macos" then (if $event == "push" then "success" else "skipped" end)`. Because `test-macos-<job>` is push-only (`skipped` on pull requests), `ci-ok` will fail on every PR unless updated to match `startswith("test-macos-")`. (Also confirm whether `test-macos-<job>` is added for rootful monorepos too or only rootless ones: on a private repo with 10 listed services, 10 macOS runners per push carry a 10× runner multiplier.)
  4. *`VIRTUAL_ENV` makes SeamSpec 0.1.2 miss `.venv/bin/pytest` (`CODE_REVIEW.md:50` vs `swerepo/seamspec_component.py:263-266`):* `seamspec_component.py:264-266` mirrors SeamSpec 0.1.2's runner lookup: when `VIRTUAL_ENV` is set (`activated = True`), SeamSpec **skips** `.venv/bin` and searches only `PATH` (`if not (activated and rel.split("/")[0] in (".venv", "venv"))`). Setting `VIRTUAL_ENV` without prepending `$PWD/.venv/bin` to `$GITHUB_PATH` (or setting `VIRTUAL_ENV` in one `run:` step expecting the next step to see it without `$GITHUB_ENV`) causes `seamspec verify` to miss `.venv/bin/pytest`! Leaving `VIRTUAL_ENV` unset after `uv venv` at the root — or writing both `VIRTUAL_ENV` to `$GITHUB_ENV` and `$PWD/.venv/bin` to `$GITHUB_PATH` — works cleanly. Also note `.seamspec/config.toml` may not exist yet when `init --only ci` runs, or may add `-n auto` later: installing `pytest pytest-xdist` unconditionally in the rootless `seamspec` job avoids stale workflows, and `[seamspec] project` needs `check_path` validation in `State._validate` plus an `inputs` entry so `rebuild.py` can reconstruct `swerepo-ci.yml`.
  5. *`rebuild.py` and `check.py` assume a root `test` job (`swerepo/rebuild.py:58-60`, `swerepo/check.py:643-669, 816-823`):* `rebuild.workflow_from` raises `ValueError("a workflow's inputs name no Python version")` when `inputs["python"]` is empty; `governance` and `seamspec` still need `@@python_main@@`; `check._python_matrix` (`check.py:816`) always checks `((".", "test"), …)` and reports `UNKNOWN` when root `test` is absent; and `check._ci` (`check.py:644, 667`) reports root `ci.tests` and root `ci.linter` missing even when there is no root Python project.
  6. *`swerepo update` does not add `ci` to `0.3.0` fresh rootless repos (`CODE_REVIEW.md:55` vs `swerepo/cli.py:925`):* On a fresh rootless monorepo set up with `0.3.0`, `init` wrote no workflow and therefore **did not record `"ci"` in `state.components`** (`init.py:3098-3105`), and wrote `ruleset.json` with `ci_ok = false`. Because `swerepo update` runs only `state.components`, `swerepo update` on a `0.3.0` fresh rootless repo skips `ci` completely and never offers `swerepo-ci.yml`.
- **Suggestion:**
  1. Require non-empty listed Python projects (`--projects` or recorded `[projects] listed`) before writing a rootless `swerepo-ci.yml` (when none is listed, keep the plan note naming detected sub-projects and `--projects <list>`), and fix `CODE_REVIEW.md:137`'s job names to `lint-services-api`, etc.
  2. Update `_listed_projects` to accept any folder `ci.install_command` supports (`uv`, Poetry, or `requirements*.txt`) and verify full pairwise disjointness across **all** generated job names (`lint-*`, `test-*`, `test-macos-*`, `typecheck-*`, and `ci.FIXED_JOBS`).
  3. Update `ci-ok`'s `jq` expression to treat `.key == "test-macos" or (.key | startswith("test-macos-"))` as `"success"` on `push` and `"skipped"` otherwise.
  4. In the rootless `seamspec` job, create `.venv` at the root and either leave `VIRTUAL_ENV` unset or export `$PWD/.venv/bin` to `$GITHUB_PATH` alongside `VIRTUAL_ENV` in `$GITHUB_ENV`; install `pytest pytest-xdist` unconditionally; validate `[seamspec] project` (must be a listed or valid Python project path via `check_path`) in `state.py`; and record it in `swerepo-ci.yml`'s `inputs`.
  5. Allow rootless `python` inputs in `rebuild.workflow_from` (computing `python_main` from the newest Python across listed projects, else `DEFAULT_PYTHONS[-1]`), and skip root `ci.python-matrix`, `ci.tests`, and `ci.linter` in `check._ci` when there is no root Python project (checking per-project linters as well as per-project tests).
  6. For `0.3.0` rootless repos where `"ci"` wasn't in `state.components`, have `check` suggest `swerepo init --only ci,github` (creating `swerepo-ci.yml` and rewriting an unchanged `ruleset.json` back to `ci_ok = true`, which `inv_85e2dc65` holds from applying on GitHub until the PR merges); `swerepo update` handles grown rootless repos that already had `"ci"` in `state.components`.
- **Developer response:** **Fix**, all six.
  1. **Listed projects are required.** A rootless `swerepo-ci.yml` is written only when listed projects exist (given or recorded); without them the plan keeps today's note naming the folders it found and `--projects <list>`. The example's job names are wrong: they are `lint-services-api`, `test-services-web`, `typecheck-tools-etl` and so on, as `ci.Project.job` makes them. `_listed_projects` accepts any folder `ci.install_command` supports (change B), so `tools/etl` with only `requirements.txt` is accepted.
  2. **Job names:** `_listed_projects` checks that every generated name (`lint-`, `test-`, `test-macos-`, `typecheck-` for every project, plus `ci.FIXED_JOBS` and the root's own jobs) is distinct, and refuses with both folders named when two collide.
  3. **`ci-ok`:** `test-macos` or any name starting `test-macos-` is expected `success` on a push and `skipped` otherwise. `test-macos-<job>` is written **only when the root has no Python project**: a rootful monorepo keeps its one root `test-macos`, as in 0.3, so a private repository with ten services doesn't get ten macOS jobs per push it never had. The plan says how many macOS jobs a push runs when there are more than two.
  4. **SeamSpec's runner:** the rootless `seamspec` job runs `uv venv` at the root and leaves `VIRTUAL_ENV` unset, so SeamSpec 0.1.2 finds `.venv/bin/pytest` through its own lookup (the case `seamspec_component.py:263-266` mirrors). It installs `pytest pytest-xdist` unconditionally. `[seamspec] project` is checked with `check_path`, must name a listed project, is validated in `State._validate`, and is recorded in the workflow's `inputs` for `rebuild.py`.
  5. **`rebuild.py` and `check.py`:** `rebuild.workflow_from` accepts rootless inputs, taking `python_main` from the newest Python across the listed projects (else the newest default). `check._ci` skips the root `ci.python-matrix`, `ci.tests` and `ci.linter` when the root has no Python project and checks each listed project's linter and tests instead.
  6. **Repositories set up rootless with 0.3:** `check` reports `swerepo-ci.yml` missing with `swerepo init --only ci,github` as the fix (it writes the workflow and rewrites an unchanged `ruleset.json` back to `ci_ok = true`, which waits as today until the workflow is on the default branch). `update` handles only repositories that already have `ci` recorded; it doesn't add components.
- **Reviewer:** Accept *(all six rootless-CI points addressed, and keeping rootful monorepos on one root `test-macos` avoids multiplying macOS push runners while preserving `inv_09cc1c20`'s rootful test; see `P11-D13` on installing `[seamspec] project` into the root `.venv` and on standalone `seamspec.yml`)*

#### P11-D03 · blocker · Change B (`CODE_REVIEW.md:62-75, 144`, `ADR-20261207-7a95:25`; `swerepo/detect.py:302-322`, `swerepo/prrules.py:76-118`, `.seamspec/tests/test_inv_2c3b6053.py`)
**Change B has five Poetry/`pip` gaps: `[tool.poetry.dependencies] python` specifiers, Poetry venv binding on matrix legs, `pip` package imports under `pytest`, root `.seamspec` ruff exclusion, and `prrules.py` privacy/Python filtering**

- **Problem:**
  1. *Poetry Python version detection (`swerepo/detect.py:302-322` vs `inv_2c3b6053`):* Classic Poetry projects (`[tool.poetry]` without PEP 621 `[project]`) declare Python compatibility under `[tool.poetry.dependencies] python = "^3.12"` or `"~3.11"` (and classifiers under `[tool.poetry] classifiers`). `detect._python` currently ignores `[tool.poetry]`, and `packaging.specifiers.SpecifierSet` raises `InvalidSpecifier` on `^` and `~`. Without translating Poetry's Python constraint, a `python = "^3.12"` Poetry project gets the default `3.11–3.14` matrix and fails immediately on the `3.11` runner.
  2. *`uvx poetry@<pin>` matrix Python binding (`CODE_REVIEW.md:33, 67, 70`):* Running `uvx poetry@2.2.1 install` without pre-creating `.venv` for `${{ matrix.python }}` or setting `VIRTUAL_ENV` lets Poetry run under `uv`'s tool Python and create/pick a cached virtualenv on the runner that may not match `${{ matrix.python }}`.
  3. *`pip` projects failing `ModuleNotFoundError` under `uv run --no-project pytest` (`CODE_REVIEW.md:32, 68`):* Unlike `uv sync` and `poetry install` (which install the project itself in editable mode), `uv venv && uv pip install -r requirements.txt` does **not** install the project, and invoking `.venv/bin/pytest` puts `.venv/bin` (not `.` or `src/`) at `sys.path[0]`. Any `requirements.txt` project with `setup.py`/`setup.cfg`, a `src/` layout, or its own `pytest.ini` without `pythonpath = .` will fail to import its own package in CI. Also clarify how `requirements*.txt` variants (`requirements-dev.txt`, `dev-requirements.txt`, `requirements-test.txt`, `requirements/dev.txt`) and `setup.py`/`setup.cfg`-only projects (marked as `"python"` by `detect.py:51-53`) are handled.
  4. *Starter `ruff.toml` and `.seamspec` exclusion (`CODE_REVIEW.md:71` vs `check._seamspec_excluded` and `inv_5201541f`):* If `init` creates a starter `ruff.toml` at the root of a `pip` repository where SeamSpec is set up, omitting `extend-exclude = [".seamspec"]` fails `ci.seamspec-excluded` and lets `ruff` reformat locked SeamSpec tests.
  5. *`prrules.py` new-dependency parsing (`CODE_REVIEW.md:74` vs `swerepo/prrules.py:76-97` and `inv_5e3b5ef3`):*
     - `[tool.poetry.dependencies]` always includes `python = "^3.12"` (not a runtime dependency) and allows table values (`pkg = {version = "^1.0", optional = true}`, `git = …`, `path = …`).
     - `requirements.txt` allows comments, `\` line continuations, `-r`/`-c` includes, `-e .`, `--index-url https://user:secret@host/simple`, `--find-links`, `--hash`, and local paths. Echoing an unparseable line in `prrules.py` would leak private index credentials or home-folder paths (`inv_5e3b5ef3`).
- **Suggestion:**
  1. Extend `detect._python` to translate Poetry's `[tool.poetry.dependencies] python` specifiers (`^`, `~`, `.*`, and `||` unions, plus `[tool.poetry] classifiers` as fallback) into PEP 440 ranges so `ci.python_versions` tests the exact declared Python versions.
  2. In Poetry CI steps, run `uv venv` first (which uses `setup-uv`'s `${{ matrix.python }}`) and set `VIRTUAL_ENV` (or `POETRY_VIRTUALENVS_IN_PROJECT=true`) so `uvx poetry@<pin> install` and `uvx poetry@<pin> run` always use that `.venv`; keep local `AGENTS.md` / `CONTRIBUTING.md` commands as `poetry install` / `poetry run …`.
  3. In `pip` CI steps: install editable (`uv pip install --no-deps -e .` or `uv pip install -e .`) when `setup.py` or a buildable `pyproject.toml` is present, and run `uv run --no-project python -m pytest` (plus `pythonpath = .` in the starter `pytest.ini`) so flat-layout script projects also import cleanly; state explicitly which `requirements*.txt` files are installed and why `setup.py`-only projects without `requirements.txt` are either installed with `uv pip install -e .` or refused with a clear note.
  4. Include `extend-exclude = [".seamspec"]` when writing a root starter `ruff.toml` with SeamSpec present (or let `_ruff_exclusion` add it in the same run).
  5. In `prrules.py`, read `[tool.poetry.dependencies]` keys excluding `"python"` (and `optional = true` entries, matching PEP 621 `[project.optional-dependencies]`), parse `requirements.txt` stripping comments/continuations and skipping pip option/include/editable lines (`-r`, `-c`, `-e`, `--*`), and report invalid entries **by line number only, never echoing the line's text**.
- **Developer response:** **Fix**, all five.
  1. **Poetry's Python:** `detect._python` reads `[tool.poetry.dependencies] python` when there is no `[project] requires-python`, translating `^`, `~`, `*`/`.*` and `||` into PEP 440 ranges, with `[tool.poetry] classifiers` as the fallback. A constraint it can't translate gives the default matrix with a plan note saying so.
  2. **Poetry's environment:** CI runs `uv venv --python ${{ matrix.python }}` first, then `uvx poetry@<pin> install` and `run` with `POETRY_VIRTUALENVS_IN_PROJECT=true` and `VIRTUAL_ENV` pointing at that `.venv`, in the job's `env:`. `AGENTS.md` and `CONTRIBUTING.md` keep `poetry install` and `poetry run …` (as `commands.py` writes today); the pin lives only in the workflow.
  3. **pip projects import their own code:** after the requirements, CI runs `uv pip install -e .` when there is a `setup.py`, or a `pyproject.toml` with a build system; tests run as `uv run --no-project python -m pytest`, and the starter `pytest.ini` sets `pythonpath = .`. Installed: `requirements.txt`, then the first of `requirements-dev.txt`, `dev-requirements.txt`, `requirements-test.txt`, `requirements/dev.txt` that exists; the plan names the files. A `setup.py`/`setup.cfg` project with no requirements file installs with `uv pip install -e .`.
  4. **The starter `ruff.toml`** includes `extend-exclude = [".seamspec"]` when SeamSpec is set up or chosen in the same run.
  5. **`prrules.py`:** Poetry dependencies are the keys of `[tool.poetry.dependencies]` and `[tool.poetry.group.*.dependencies]` other than `python`; `requirements*.txt` lines are read after stripping comments and joining `\` continuations, skipping option, include and editable lines (`-r`, `-c`, `-e`, `--…`) and local paths. A line it can't read is reported by file and line number only, never its text.
- **Reviewer:** Accept *(points 1–4 and point 5's `python` filter + line-number-only privacy reporting hold up; see `P11-D12` on excluding dev groups `[tool.poetry.group.*.dependencies]` and dev requirement files from `prrules.py` so only runtime dependencies require an ADR)*

#### P11-D04 · should-fix · Change H.2 (`CODE_REVIEW.md:38, 120`; `swerepo/templates/ci/job-governance/4.yml`, `swerepo/state.py:747-748`, `swerepo/check.py:1886-1888`)
**Passing PR labels to `job-governance@5` must avoid shell/template injection (`zizmor`) and follow `.swerepo.toml`'s `[pr] skip_progress_label` without requiring a workflow rewrite**

- **Problem:**
  `swerepo-ci.yml`'s `workflow-audit` job runs `zizmor --offline .github/workflows`, which fails on any `${{ github.event.pull_request… }}` expression interpolated inside a `run:` block — and GitHub label names can contain spaces, quotes, `$(…)`, or backticks. In addition, if `[pr] skip_progress_label` were baked into `swerepo-ci.yml` at `init` time instead of read from `.swerepo.toml` by `swerepo check`, editing `[pr] skip_progress_label = "no-progress"` in `.swerepo.toml` wouldn't take effect until `swerepo update` regenerated the workflow. (`State` also validates `pr.skip_progress_label` in `state.py:747-748` without exposing a property or rejecting empty/whitespace strings.)
- **Suggestion:**
  Pass `PR_LABELS: ${{ toJSON(github.event.pull_request.labels.*.name) }}` solely through `job-governance@5`'s `env:` block (never interpolated into `run:`), and either pass `--pr-labels "$PR_LABELS"` (or read `PR_LABELS` / repeated `--label`) in `swerepo check` so `prrules.py` compares the PR's labels directly against `state.skip_progress_label` from `.swerepo.toml`, or compare safely with `jq` against `.swerepo.toml`. Treat missing/whitespace `skip_progress_label` as unset.
- **Developer response:** **Fix**, with a simpler route than an `env:` label list: **no workflow change at all.** On GitHub Actions, `check --ci` reads the pull request's labels from the event payload that `GITHUB_EVENT_PATH` names, and compares them with `[pr] skip_progress_label` from `.swerepo.toml` at run time. Nothing from the label reaches a shell, so there is nothing for zizmor to flag, and changing the label in `.swerepo.toml` takes effect on the next run. `job-governance@5` is dropped from the design. `State` gets a `skip_progress_label` property and treats an empty or blank value as unset. A matching label is reported as "progress skipped by the label <name>", never silently.
- **Reviewer:** Accept *(reading labels from `GITHUB_EVENT_PATH` in `check --ci` is cleaner than bumping `ci/job-governance`, keeps labels out of shell syntax completely, and picks up `.swerepo.toml` changes immediately; see `P11-D14` point 2 on silent fallback and test isolation)*

#### P11-D05 · should-fix · Change H.1 & Locked Rules Table (`CODE_REVIEW.md:119, 139-147`; `.seamspec/tests/test_inv_4eaaa886.py:23-27, 106-120`, `swerepo/templates/seamspec/hygiene-ci-tests/1.py:139-143`)
**Locked rule `inv_4eaaa886` is missing from the locked-rules table and automatically tests `hygiene/ci-tests@2`, which also needs rootless support**

- **Problem:**
  1. `CODE_REVIEW.md:139-147` omits `inv_4eaaa886` (`.seamspec/tests/test_inv_4eaaa886.py`). Because `test_inv_4eaaa886.py:23, 27` dynamically loads `seamspec_component.HYGIENE["ci-tests"].template`, bumping `HYGIENE["ci-tests"]` to `@2` automatically runs `inv_4eaaa886` (stdlib-only imports, `ruff check` + `ruff format --check`, passing on `init --yes`, and failing all 6 sabotage cases) against `hygiene/ci-tests@2`.
  2. In `hygiene-ci-tests/1.py:139-142`, `test_every_test_job_runs_pytest` unconditionally requires `"test"` (`expected = ["test", *(f"test-{_job_name(p)}" for p in _listed_projects())]`). On a **rootless** monorepo (Change A), there is no `"test"` job — so `hygiene/ci-tests@2` would fail on every rootless monorepo unless `"test"` is required only when a root Python project exists; conversely, making `"test"` optional without asserting `len(expected) >= 1` would let a workflow with zero test jobs pass.
- **Suggestion:**
  Add `inv_4eaaa886` to the locked-rules checklist; in `hygiene/ci-tests@2`, expect `"test"` when the root has a Python project (or when `[projects] listed` is empty) plus `test-<job>` for each `[projects] listed` folder (always asserting `expected` is non-empty), and extend `_runs_pytest` to accept `uv run [--no-project] [--directory <dir>] [python -m] pytest` and `[uvx] poetry[@<ver>] run [python -m] pytest` while keeping all 6 sabotage mutations in `inv_4eaaa886` failing.
- **Developer response:** **Fix**, both.
  1. `inv_4eaaa886` is added to the locked-rules table. Its six sabotage cases run against `hygiene/ci-tests@2` and must all still fail; the build runs it before anything else in that template.
  2. `hygiene/ci-tests@2` expects `test` when the root has a Python project (or nothing is listed), plus `test-<job>` per listed project, and fails when the expected list is empty. `_runs_pytest` accepts `uv run [--no-project] [--directory <dir>] [python -m] pytest` and `uvx poetry@<ver> run [python -m] pytest`.
- **Reviewer:** Accept *(covers `inv_4eaaa886`'s six sabotage cases and rootless workflows without allowing zero test jobs)*

#### P11-D06 · should-fix · Change E (`CODE_REVIEW.md:92-99`, `ADR-20261207-7a95:28`; `swerepo/prrules.py:136-224`, `swerepo/templates/seamspec/hygiene-changelog/1.py`)
**Changelog fragments: new PR rule breaks internal/trivial PRs and the release PR itself, `<branch-slug>.<type>.md` collides across PRs, and `hygiene/changelog@1` needs no bump**

- **Problem:**
  1. *New PR rule has no skip path and fails the release PR itself (`CODE_REVIEW.md:97`):* Today `prrules.py` has **no** PR rule requiring `CHANGELOG.md` edits — internal refactors, test-only PRs, docs/ADR fixes, and `Progress: none` trivial PRs don't touch `CHANGELOG.md`. Adding a mandatory fragment rule on every PR when `[docs] changelog = "fragments"` forces noisy entries for non-user-facing changes — and worse, the **release PR** created after `swerepo changelog release <version>` (which *deletes* `changelog.d/*.md` and adds `## [<version>]` to `CHANGELOG.md`) adds no fragment and would **fail its own `pr.changelog` check**!
  2. *Branch-slug collisions & path sanitization (`CODE_REVIEW.md:95`):* Reused branch names across a release (`fix/typo`, `chore/deps`, `swerepo-setup`), detached `HEAD`, or branches with `/` and `..` collide or need sanitization under `changelog.d/<branch-slug>.<type>.md`.
  3. *`hygiene/changelog` (`CODE_REVIEW.md:97`):* `hygiene-changelog/1.py` checks only that `CHANGELOG.md` exists and contains `^## \[Unreleased\](\s|$)`. Because Change E.3 explicitly keeps `## [Unreleased]` in `CHANGELOG.md`, `hygiene/changelog@1` already passes with fragments on; bumping it to `@2` would needlessly push existing repositories into a supersede.
  4. *`changelog release <version>` edge cases (`CODE_REVIEW.md:96`):* Deleting every file in `changelog.d/` makes git drop the empty directory unless a `.gitkeep` or `changelog.d/README.md` remains; and manual lines already under `## [Unreleased]` or duplicate `<version>` headings need deterministic handling.
- **Suggestion:**
  1. When `[docs] changelog = "fragments"`, exempt `pr.changelog` whenever progress is skipped (`Progress: none`, `--skip progress` / `skip_progress_label`, exempt bot authors, lockfile-only PRs), when a `Changelog: none` trailer is present, **or** when `CHANGELOG.md` itself added a new `## [<version>]` release section in that PR.
  2. Name fragments `changelog.d/YYYYMMDD-<slug>.<type>.md` (from the entry text via word-boundary `slug()`, adding `-2`, `-3` on collision and checking `inside(root / "changelog.d", target)`), and keep a starter `changelog.d/.gitkeep` (or `changelog.d/README.md`) that `changelog release` and `pr.changelog` ignore so `changelog.d/` stays tracked in git.
  3. Keep `hygiene/changelog@1` unchanged (verify in tests that it passes with fragments enabled).
  4. Validate `<version>` with `packaging.version.Version`, refuse duplicate `## [<version>]` headings or empty releases (zero fragments and empty `[Unreleased]`), preserve any existing bullets under `## [Unreleased]`, and render Keep a Changelog headings in canonical order (`Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, `Security`).
- **Developer response:** **Fix**, all four, as suggested.
  1. **No fragment needed** when progress is skipped (`Progress: none`, the skip label, bot authors, lockfile-only), with a `Changelog: none` trailer, or when the pull request adds a `## [<version>]` section to `CHANGELOG.md` (the release pull request).
  2. **One file per entry:** `changelog.d/YYYYMMDD-<slug>.<type>.md`, the slug from the entry's text by the word-boundary `slug()`, `-2`, `-3` on a clash, and the path checked with `inside()`. `init` writes `changelog.d/README.md` (what the folder is for and the command), which `changelog release` and the rule ignore, so the folder stays in git.
  3. **`hygiene/changelog@1` is unchanged;** a test shows it passes with fragments on. (My "accepts either shape" meant this; no new version.)
  4. **`changelog release`:** the version must parse with `packaging`; a heading that already exists, or a release with no fragments and nothing under `[Unreleased]`, is refused (exit 2). Lines already under `[Unreleased]` move into the release with the fragments. Sections are written in Keep a Changelog's order: Added, Changed, Deprecated, Removed, Fixed, Security.
- **Reviewer:** Accept *(exempts skipped-progress, `Changelog: none`, and release PRs, avoids branch-name collisions via `YYYYMMDD-<slug>.<type>.md` + `changelog.d/README.md`, and leaves `hygiene/changelog@1` untouched)*

#### P11-D07 · should-fix · Change G (`CODE_REVIEW.md:40, 107-116`, `ADR-20261207-7a95:30`; `swerepo/init.py:42-46`, `swerepo/detect.py:433-448`, `swerepo/check.py:1780-1790`, `.seamspec/tests/test_inv_4a53ca43.py`)
**Editor commands: `--editors` / `vscode` naming, deprecated `.agent/workflows/` Antigravity path, `.gemini/` detection, and non-blocking `check --ci` on existing `0.1`–`0.3` repositories**

- **Problem:**
  1. *CLI flag and host ID (`CODE_REVIEW.md:109` vs `swerepo/init.py:42`):* Line 109 writes `--agents` and `Copilot`; in SWERepo `--agents` means `--only agents`, the editor flag is **`--editors`**, and Copilot's host ID in `HOSTS` is **`vscode`**. Also, `detect._hosts` (`swerepo/detect.py:433-448`) never appends `"gemini"` even when `.gemini/` exists.
  2. *Antigravity path (`CODE_REVIEW.md:114`):* `.agent/workflows/` is Antigravity's legacy workflow folder. Current Antigravity discovers workspace skills at **`.agents/skills/swerepo-<name>/SKILL.md`** with required YAML frontmatter (`name` and `description`), which is also what SeamSpec 0.1.2 already generates in `.agents/skills/seamspec-*/SKILL.md`. (For Gemini CLI `.gemini/commands/swerepo/<name>.toml`, note TOML requires `prompt = """…"""` plus optional `description = "…"`; for VS Code Copilot `.github/prompts/swerepo-<name>.prompt.md`, YAML frontmatter supports `description` and `agent: 'agent'` / `mode: 'agent'`.)
  3. *`check --ci` backwards-compatibility bomb on `0.4.0` release day (`CODE_REVIEW.md:115` vs `swerepo/templates/ci/job-governance/4.yml`):* `job-governance` runs `uvx swerepo check … --ci` (fetching the latest published `swerepo` from PyPI). Because starter command files are written only by `init` and never by `update` (which also keeps `inv_4a53ca43` green), **every existing `0.1.0`–`0.3.0` repository on GitHub** will lack these starter files when `0.4.0` lands on PyPI. If `check` reports missing editor command files as `blocking=True`, publishing `0.4.0` will immediately break `governance` (`ci-ok`) across existing SWERepo repositories!
- **Suggestion:**
  1. Use `--editors` and `vscode` in the ADR/docs, and add `.gemini/` detection for `"gemini"` in `detect._hosts`.
  2. Write Antigravity wrappers at `.agents/skills/swerepo-<name>/SKILL.md` with `name` + `description` YAML frontmatter (matching SeamSpec 0.1.2), and validate `.toml` / `.prompt.md` syntax in tests.
  3. Report missing editor command starter files as **non-blocking** (`blocking=False`, fix `swerepo init --only agents`), and check them only for the repository's currently chosen `hosts` (so dropping an editor with `--editors` never warns on its unchosen command files).
- **Developer response:** **Fix** points 1 and 2 and the suggestion in point 3; **push back** on point 3's premise.
  1. `--editors` and `vscode`: my mistake; the design and the ADR use them. `detect._hosts` adds `gemini` when `.gemini/` exists.
  2. **Antigravity:** `.agents/skills/swerepo-<name>/SKILL.md` with `name` and `description` frontmatter, matching what SeamSpec 0.1.2 writes here. The build checks each editor's format against its current documentation, records the sources in the ADR, and tests that each file parses (TOML, YAML frontmatter).
  3. **Push back on the premise:** the governance job runs a pinned `uvx swerepo==<version>` (`ci.swerepo_command`), recorded when the workflow was written, not the latest release. Publishing 0.4.0 changes nothing in a 0.3 repository until it runs `update`. The suggestion still stands for after that: a missing editor command is **not blocking** (fix: `swerepo init --only agents`), and only for editors chosen in `[seamspec] hosts`.
- **Reviewer:** Accept *(push-back verified in `swerepo/ci.py:98-99`: `ci.swerepo_command` pins `uvx swerepo==<version>` for released builds, and keeping missing wrappers non-blocking still protects `swerepo update` and `--with-governance` runs; see `P11-D14` point 1 on checking `[agents] hosts` rather than `[seamspec] hosts`)*

#### P11-D08 · should-fix · Change D (`CODE_REVIEW.md:83-91`, `ADR-20261207-7a95:27`; `swerepo/standard.py:25-38`, `swerepo/adr.py:72-78`, `.seamspec/tests/test_inv_9f582759.py`)
**`swerepo progress new --scope` must respect custom service layouts (`inv_9f582759`) and `[adopted] progress_dir`, handle 60+ char unbroken tokens in `slug()`, and avoid `Branch: main`**

- **Problem:**
  1. *Custom service layout (`CODE_REVIEW.md:88` vs `swerepo/standard.py:25-38` and `inv_9f582759`):* Line 88 says *"`--scope services/api` writes into that service's `docs/progress/` when service docs are on."* Under `ADR-20261207-b1dd`, `standard.service_progress(root, project, adr_dir)`, and locked rule `inv_9f582759`, a service whose ADRs live outside `docs/` (e.g. `doc/decisions`) or whose progress index is `<service>/PROGRESS.md` keeps its entries in **`<service>/progress/`** (never adding `<service>/docs/`). At the root, `[adopted] progress_dir` and `inside(root, folder)` must likewise be honoured.
  2. *Unbroken 60+ char words in `slug()` (`CODE_REVIEW.md:89` vs `swerepo/adr.py:72-78`):* When the first token has no `-` within the first 60 characters, `rfind("-")` returns `-1`; slicing to `rfind("-")` without a fallback produces an empty or 59-char wrong slug.
  3. *`Branch:` line on detached `HEAD` or `main` (`CODE_REVIEW.md:88`):* Running `progress new` on detached `HEAD`, an unborn branch, or while still on `main`/`develop` before branching would either fail or stamp `Branch: main` into the entry.
- **Suggestion:**
  1. Resolve the folder through `[adopted] progress_dir` at the root and `standard.service_progress(root, scope, service_adr_dirs[scope])[1]` for `--scope` (refusing exit `2` when `service_docs` is off or `scope` is unlisted, and checking `inside(root, folder)`).
  2. In `slug(title, limit=60)`: if `len(s) <= limit`, return `s`; otherwise inspect `s[:limit + 1]`, cut at `s[:limit + 1].rfind("-")` when `> 0`, and fall back to `s[:limit].rstrip("-")`.
  3. Populate `Branch: <current>` when on a non-protected feature branch, and `Branch: (branch name)` when detached, unborn, or on a default/protected branch.
- **Developer response:** **Fix**, all three.
  1. The folder comes from `[adopted] progress_dir` at the root, and from `standard.service_progress(root, scope, …)` for `--scope`, so a service with ADRs outside `docs/` keeps its entries in `<service>/progress/` (`inv_9f582759`). `--scope` with service docs off, or an unlisted scope, is refused (exit 2); every path is checked with `inside()`.
  2. `slug(title, limit=60)`: whole when it fits; otherwise cut at the last `-` within `limit + 1` characters when there is one after position 0, else at `limit` characters.
  3. `Branch:` takes the current branch on a branch other than the default and `develop`/`release`; otherwise it writes `Branch: (branch name)` for the person to fill in, and prints a reminder to branch first.
- **Reviewer:** Accept *(preserves custom service layouts under `inv_9f582759`, handles unbroken 60+ char tokens in `slug()`, and avoids stamping `Branch: main`)*

#### P11-D09 · should-fix · Spec §20 & Deferred `v0.4` Items (`CODE_REVIEW.md:14-26, 125, 158`; `swerepo/init.py:1191-1194, 1206-1211`, `SWEREPO-SPEC.md:510, 738-770`)
**`swerepo/init.py:1192` promises per-project gradual ruff in `v0.4`, and Option 1 of Change I shifts hardcoded `v0.4`/`v0.5` strings in code and spec**

- **Problem:**
  1. Today `swerepo/init.py:1191-1194` emits: `"{folder}/: ruff checks every file of it (a listed project gets no gradual move to ruff until v0.4): its lint-{project.job} job fails until its code passes ruff"`. Now that Changes A and B bring established rootless, Poetry, and `requirements.txt` sub-projects into `swerepo-ci.yml` in `0.4.0`, leaving listed projects without `lint = "gradual"` makes legacy sub-projects fail `lint-<job>` on day one while printing `"until v0.4"` inside `0.4.0` itself.
  2. Under Change I Option 1 (`0.4.0` = Phase 11; `0.5.0` = Phase 12; `0.6.0` = Phase 13; `0.7.0` = Phase 14), `swerepo/init.py:1206-1211` (`_LANGUAGE_WHEN`: `"TypeScript comes in v0.4"`, `"Go and Rust come in v0.5"`), `SWEREPO-SPEC.md` (§6, §9, §11, §14, §19.4, §19.8, §19.10, §20), and `docs/PROGRESS.md` all carry version numbers that would contradict `0.4.0` if not updated together.
- **Suggestion:**
  1. Either include per-project `lint = "gradual"` for listed projects in an existing repository without a linter of their own (scoped to changed `.py` files under `<folder>/`, recorded in `[projects.inputs."<folder>"]`), or explicitly defer it to a named release in `ADR-20261207-7a95` and update `init.py:1192-1193`. Implementing it in `0.4.0` is small (`ci/job-project@5` is already bumped) and directly serves Changes A and B.
  2. Update `SWEREPO-SPEC.md`, `docs/PROGRESS.md`, and `swerepo/init.py:1206-1211` (`_LANGUAGE_WHEN`) in lockstep with the chosen Change I option.
- **Developer response:** **Fix**, both.
  1. **Per-project gradual ruff comes in 0.4.0:** a listed project in an existing repository, with no linter of its own, gets `lint = "gradual"` (ruff on the `.py` files under its folder that the pull request changes), recorded in `[projects.inputs."<folder>"]`, through `ci/job-project@5`. It moves to full ruff as the root does (§6.3): set `lint = "ruff"` for that project and run `swerepo update --only ci,agents`, which the plan says. The "until v0.4" note goes.
  2. Version strings move with the owner's choice on change I: `_LANGUAGE_WHEN`, `SWEREPO-SPEC.md` (§6, §9, §11, §14, §19.4, §19.8, §19.10, §20) and `docs/PROGRESS.md`, in the same change. The build adds a test that no message promises a version at or below the running one.
- **Reviewer:** Accept *(per-project `lint = "gradual"` in `ci/job-project@5` prevents day-one lint failures on established sub-projects, and testing that no message promises a version `<=` the running version prevents future drift)*

#### P11-D10 · suggestion · Change H.3 (`CODE_REVIEW.md:121`; `swerepo/check.py`)
**Extend `ci.tools` lockfile reading to `poetry.lock` and listed projects as well as root `uv.lock`**

- **Problem:**
  Change H.3 updates `ci.tools` to read resolved tool versions from `uv.lock` instead of ranges in `pyproject.toml`. With Change A (rootless monorepos) and Change B (Poetry projects with `poetry.lock`), both `uv.lock` and `poetry.lock` use TOML `[[package]]` entries (`name`, `version`), and lockfiles may live in listed project folders or a virtual workspace root rather than `.`.
- **Suggestion:**
  Read `[[package]]` versions from `uv.lock` (including a workspace root's `uv.lock`) and `poetry.lock` alike, falling back to `pyproject.toml` / `requirements*.txt` when unlocked, and check listed projects when there is no root Python project.
- **Developer response:** **Fix:** `ci.tools` reads `[[package]]` versions from `uv.lock` (the project's own or its workspace root's) and `poetry.lock` alike, falls back to `pyproject.toml` and `requirements*.txt` when unlocked, and checks the listed projects when the root has no Python project.
- **Reviewer:** Accept *(keeps `ci.tools` consistent across `uv.lock`, workspace roots, `poetry.lock`, and rootless listed projects)*

#### P11-D11 · suggestion · Changes B.1 & C (`CODE_REVIEW.md:70, 78-80`; `swerepo/state.py:305-309, 693-701`)
**Keep tool version pins unified under `[tools]` in `.swerepo.toml`, and handle `mypy .` target arguments and missing `mypy` dependency notes**

- **Problem:**
  1. Change B.1 records `[ci] poetry = "2.2.1"` while `.swerepo.toml` already stores forward-only workflow tool pins in `[tools]` (`[tools] seamspec = "0.1.2"`, validated by `_check_tool` in `state.py:693-701`). Splitting tool version pins across `[tools]` and `[ci]` duplicates validation and `update` pin-movement logic.
  2. Running `mypy` with no target argument fails (`Missing target module, package, files, or command`) unless the project's config sets `files`/`packages`, and running `--typecheck mypy` in the project's environment fails if `mypy` isn't in the project's dev dependencies (or `requirements*.txt` for a `pip` project).
- **Suggestion:**
  1. Store tool version pins (`poetry`, `ty`, `pyright`, and `ruff`/`pytest`/`mypy` fallback pins) in `[tools]` alongside `seamspec`, and keep CI mode settings (`typecheck`, `typecheck_advisory`) under `[ci]` (recording rendered pins in workflow `inputs` so `rebuild.py` stays exact).
  2. Invoke `mypy .` when no `files`/`packages` config is detected, warn in `init` / `ci.tools` when `--typecheck mypy` is chosen on a `uv`/Poetry project whose dependencies don't list `mypy`, and install pinned `mypy` in `pip` CI jobs when absent from `requirements*.txt` (matching Change B.2).
- **Developer response:** **Fix**, both.
  1. Pins live in `[tools]` beside `seamspec`: `poetry`, `ty`, `pyright`, and the fallback `ruff`, `pytest` and `mypy` pins for pip projects. `[ci]` keeps the modes (`typecheck`, `typecheck_advisory`). Rendered pins are also recorded in the workflow's `inputs`, so `rebuild.py` stays exact. Moved by `update` like the existing ones.
  2. mypy runs as `mypy .` when its config sets no `files` or `packages`. Choosing mypy on a uv or Poetry project whose dependencies don't list it adds a plan note (and `check` repeats it); a pip project's job installs the pinned mypy when its requirements don't list it.
- **Reviewer:** Accept *(unifies forward-only tool pins in `[tools]` with workflow `inputs` recorded for `rebuild.py`, and covers `mypy .` targets and missing-tool notes)*

---

#### Verdict (design round 1)

**Changes requested before implementation** (3 blockers: `P11-D01`–`P11-D03`; 6 should-fix: `P11-D04`–`P11-D09`; 2 suggestions: `P11-D10`–`P11-D11`), plus the owner's confirmation on Change F (Option 1 recommended) and Change I (Option 1 recommended). Once the developer responds on `P11-D01`–`P11-D11` and the owner confirms F and I, the Phase 11 design will be ready to build.

---

#### Developer response (design round 1)

All eleven findings are fixed in the design as answered above; nothing is deferred.
- **One push-back on a premise:** P11-D07 point 3. The governance job runs a pinned `uvx swerepo==<version>`, so a new release can't break existing repositories by itself; the non-blocking check is still adopted.
- **One simpler route:** P11-D04. `check --ci` reads the labels from the event payload, so the governance job doesn't change and `job-governance@5` is dropped.
- **Scope added:** per-project gradual ruff (P11-D09) and Poetry's Python constraint (P11-D03).
- **Template versions now planned:** `ci/workflow@5`, `ci/job-project@5`, `agents/block@6`, `agents/prepare-pr@6`, `docs/progress-entry@2`, `hygiene/ci-tests@2`, plus the editor command starters. Not `ci/job-governance@5` or `hygiene/changelog@2`.
- **Owner's choices (decided 2026-12-07):** change F, option 1: `--pr` is not built; §19.8 is answered "no" and the README's promise and `inv_85e2dc65` stay as they are. Change I, option 1: 0.4.0 is Phase 11 alone; Phase 12 is 0.5.0, Phase 13 is 0.6.0, Phase 14 is 0.7.0. The spec's §19.8 and §20, `docs/PROGRESS.md` and `_LANGUAGE_WHEN` change with the build (P11-D09).

### Reviewer findings (design round 2)

**Reviewer:** Gemini · **Date:** 2026-12-07 · **Branch:** `phase-11/design`

#### P11-D12 · should-fix · Change B.5 & `P11-D03` point 5 (`CODE_REVIEW.md:74, 261`; `SWEREPO-SPEC.md:227, 240`, `swerepo/prrules.py:76-101`)
**`prrules.py` must check only runtime dependencies, excluding `[tool.poetry.group.*.dependencies]`, `optional = true` Poetry extras, and dev requirements files**

- **Problem:**
  `P11-D03` point 5 (`CODE_REVIEW.md:261`) specifies reading `[tool.poetry.dependencies]` **and `[tool.poetry.group.*.dependencies]`**, as well as **`requirements*.txt`**. In Poetry (`1.2+` and `2.x`), `[tool.poetry.group.<name>.dependencies]` (e.g. `dev`, `test`, `docs`) and legacy `[tool.poetry.dev-dependencies]` are non-runtime dependency groups — never emitted into package `Requires-Dist` metadata — matching PEP 735 `[dependency-groups]` in `uv` projects, which `prrules.py:87` intentionally ignores. Likewise, `[tool.poetry.dependencies]` entries with `{…, optional = true}` are optional extras (matching `[project.optional-dependencies]`), and `requirements-dev.txt`, `dev-requirements.txt`, `requirements-test.txt`, and `requirements/dev.txt` are dev/test requirement files. Requiring an ADR for those contradicts `SWEREPO-SPEC.md` §6.5 (`line 227`: *"a PR that adds a runtime dependency … adds or changes an ADR"*) and would demand an ADR whenever someone adds `pytest`, `ruff`, `pytest-xdist`, or `mypy` as `ci.tools` tells them to.
- **Suggestion:**
  In `prrules.py`, read only runtime dependencies: for PEP 621, `[project].dependencies` (as today); for Poetry (when `[project].dependencies` is absent), `[tool.poetry.dependencies]` keys excluding `"python"` and table entries with `optional = true`; and for `pip` projects, runtime `requirements.txt` only (not `requirements-dev.txt`, `dev-requirements.txt`, `requirements-test.txt`, or `requirements/dev.txt`).
- **Developer response:** **Fix**, as suggested: only runtime dependencies need an ADR (§6.5). For Poetry, used when `[project].dependencies` is absent: the keys of `[tool.poetry.dependencies]` other than `python` and entries with `optional = true`; `[tool.poetry.group.*.dependencies]` and `[tool.poetry.dev-dependencies]` are left out, as `[dependency-groups]` is today. For pip projects: `requirements.txt` only, not the dev or test files. My round 1 answer to P11-D03 point 5 named the groups by mistake.
- **Reviewer:** Accepted with the design (verdict of design round 2: fold into the implementation, no further design round)

#### P11-D13 · should-fix · Change A.2, Change B & `P11-D02` point 4 (`CODE_REVIEW.md:50-51, 234, 258-259, 393`; `SWEREPO-SPEC.md:268`, `swerepo/init.py:2610-2611, 2774-2791`, `swerepo/templates/seamspec/workflow/2.yml:30, 49`)
**Target the root `.venv` when installing `[seamspec] project`, and add `seamspec/workflow@3` so standalone `seamspec.yml` works for Poetry, `pip`, and rootless repositories**

- **Problem:**
  1. *`[seamspec] project` environment mismatch (`CODE_REVIEW.md:51, 234`):* In the rootless `seamspec` job, SeamSpec 0.1.2 runs `$ROOT/.venv/bin/pytest` (with `VIRTUAL_ENV` unset). However, each sub-project's own Change B install command (`uv sync --locked --directory <project>` for a standalone `uv` sub-project, Poetry with `POETRY_VIRTUALENVS_IN_PROJECT=true`, or `cd <project> && uv venv && uv pip install -r …`) installs into **`<project>/.venv`** rather than `$ROOT/.venv` — so `$ROOT/.venv/bin/pytest` still cannot import `<project>`'s dependencies or package! (And for `uv`, pointing `UV_PROJECT_ENVIRONMENT` at `$ROOT/.venv` without `--inexact` or installing `pytest pytest-xdist` *afterwards* removes `pytest-xdist` if `<project>/uv.lock` doesn't list it.)
  2. *Standalone `.github/workflows/seamspec.yml` (`CODE_REVIEW.md:393` vs `swerepo/init.py:2774-2791` and `swerepo/templates/seamspec/workflow/2.yml:30, 49`):* `CODE_REVIEW.md:393` lists planned template bumps without `seamspec/workflow@3`. Yet `SWEREPO-SPEC.md` §6.8 (`line 268`) guarantees `seamspec.yml` (written when `ci` is omitted or SeamSpec is in `strict` mode) runs the same setup as `swerepo-ci.yml`'s `seamspec` job. Once Change B makes `ci.install_command(ctx.root)` non-`None` for Poetry and `pip` root projects:
     - On a **Poetry** root project, `seamspec/workflow@2` runs `- run: uvx poetry@<pin> install` with no `uv venv` and no `POETRY_VIRTUALENVS_IN_PROJECT=true`, putting packages in `~/.cache/pypoetry` instead of `$ROOT/.venv` so `uvx seamspec==… verify` fails to find `pytest`.
     - On a **`pip`** root project whose `requirements.txt` omits `pytest`, `seamspec/workflow@2` installs no `pytest`, failing `seamspec verify`.
     - On a **rootless** monorepo in `strict` mode or `--only seamspec`, `_seamspec_workflow` still refuses to write `seamspec.yml`.
- **Suggestion:**
  1. When `[seamspec] project` is set, target `$GITHUB_WORKSPACE/.venv` explicitly on the install step only (leaving `VIRTUAL_ENV` unset on the `seamspec verify` step): e.g. `UV_PROJECT_ENVIRONMENT: ${{ github.workspace }}/.venv` for `uv`, step-level `VIRTUAL_ENV: ${{ github.workspace }}/.venv` with `uvx poetry@<pin> -C <project> install` for Poetry, and `uv pip install -r <project>/requirements.txt` (plus `-e <project>` when buildable, or `PYTHONPATH: ${{ github.workspace }}/<project>`) for `pip`, running `uv pip install pytest pytest-xdist` **after** the project install so `uv sync` never strips them.
  2. Add `seamspec/workflow@3` and share the `seamspec` job's environment-setup rendering between `ci/workflow@5` and `_seamspec_workflow` across `uv`, Poetry, `pip`, and rootless repositories (also keeping `inv_2f78270e` green when `update` moves the SeamSpec pin).
- **Developer response:** **Fix**, both.
  1. With `[seamspec] project`, the install step targets the root `.venv` explicitly and `verify` runs with `VIRTUAL_ENV` unset: `UV_PROJECT_ENVIRONMENT=${{ github.workspace }}/.venv` with `uv sync --locked --inexact --directory <project>` for uv; a step-level `VIRTUAL_ENV` with `uvx poetry@<pin> -C <project> install` for Poetry; `uv pip install -r <project>/requirements.txt` plus `-e <project>` when it is buildable for pip. `uv pip install pytest pytest-xdist` runs after the project install, so nothing removes them.
  2. `seamspec/workflow@3`: the environment setup is rendered by one function shared by `ci/workflow@5`'s `seamspec` job and `seamspec.yml`, for uv, Poetry, pip and rootless repositories, so §6.8's "same setup" holds. `inv_2f78270e` is run against it when `update` moves the SeamSpec pin.
- **Reviewer:** Accepted with the design (verdict of design round 2: fold into the implementation, no further design round)

#### P11-D14 · should-fix · `P11-D07` point 3, `P11-D04` & `P11-D03` point 2 (`CODE_REVIEW.md:258, 271, 321`; `swerepo/check.py:430`, `swerepo/state.py:271, 322`, `.seamspec/tests/test_inv_5e3b5ef3.py`)
**Check editor commands against `[agents] hosts` (not `[seamspec] hosts`), and isolate `GITHUB_EVENT_PATH` errors/paths and outer CI env in tests**

- **Problem:**
  1. *`[seamspec] hosts` vs `[agents] hosts` (`CODE_REVIEW.md:321` vs `swerepo/check.py:430`):* `P11-D07` point 3 says missing editor commands are checked *"only for editors chosen in `[seamspec] hosts`."* `[seamspec] hosts` (`state.seamspec_hosts`, `state.py:271`) is `None` whenever SeamSpec wasn't run interactively (`init --yes`, `--no-seamspec`, `--only agents`) and filters out hosts SeamSpec doesn't manage. `agents` records chosen editors in **`[agents] hosts`** (`ctx.state.hosts if ctx.state and ctx.state.hosts_chosen else list(ctx.detection.hosts)`, `check.py:430`).
  2. *`GITHUB_EVENT_PATH` privacy & outer-runner leakage in tests (`CODE_REVIEW.md:271` vs `.seamspec/tests/test_inv_5e3b5ef3.py`):*
     - If `GITHUB_EVENT_PATH` is unset, unreadable, or invalid JSON, any uncaught error or message echoing `GITHUB_EVENT_PATH` would print an absolute/home path (`inv_5e3b5ef3`).
     - When SWERepo's own test suite runs on a GitHub Actions pull request, `GITHUB_ACTIONS=true` and `GITHUB_EVENT_PATH` are live in `os.environ`; a label on SWERepo's own PR would leak into `CliRunner` tests calling `check --ci --base` on temporary repositories unless tests clear or override `GITHUB_EVENT_PATH`.
  3. *Absolute `VIRTUAL_ENV` in Poetry `job-project@5` (`CODE_REVIEW.md:258`):* With `working-directory: @@folder@@`, set `VIRTUAL_ENV: ${{ github.workspace }}/@@folder@@/.venv` (and `${{ github.workspace }}/.venv` at the root) rather than relative `.venv`, so nested commands that change directories still resolve the same environment.
- **Suggestion:**
  1. Check editor command starters in `check._agents` against `hosts = ctx.state.hosts if ctx.state and ctx.state.hosts_chosen else list(ctx.detection.hosts)` (`[agents] hosts`).
  2. Read `GITHUB_EVENT_PATH` only when `ci and in_github_actions()`, silently returning no labels on `(OSError, UnicodeDecodeError, json.JSONDecodeError)` or non-dict payloads (never echoing `GITHUB_EVENT_PATH`), and unset `GITHUB_EVENT_PATH` in `tests/conftest.py`'s autouse fixture (testing the label path by pointing `GITHUB_EVENT_PATH` at a `tmp_path` JSON payload explicitly).
  3. Use `${{ github.workspace }}/.venv` / `${{ github.workspace }}/@@folder@@/.venv` for `VIRTUAL_ENV` in Poetry CI jobs.
- **Developer response:** **Fix**, all three.
  1. Editor commands are checked against the editors the `agents` component chose (`[agents] hosts`, or the detected editors when none is recorded), as `check.py` reads them today. `[seamspec] hosts` was my mistake.
  2. `check` reads `GITHUB_EVENT_PATH` only with `--ci` on GitHub Actions. An unset, unreadable or malformed file means no labels, silently, and the path is never printed. `tests/conftest.py`'s autouse fixture removes `GITHUB_EVENT_PATH` (and the other `GITHUB_*` variables `check --ci` reads); the label tests point it at a JSON file in `tmp_path`.
  3. Poetry jobs set `VIRTUAL_ENV` to `${{ github.workspace }}/<folder>/.venv` (or `${{ github.workspace }}/.venv` at the root), never a relative path.
- **Reviewer:** Accepted with the design (verdict of design round 2: fold into the implementation, no further design round)

---

#### Verdict (design round 2)

**Ready to build.** All eleven round-1 findings (`P11-D01`–`P11-D11`) are accepted (including the `ci.swerepo_command` pin push-back on `P11-D07` point 3 and the `GITHUB_EVENT_PATH` simplification on `P11-D04`), both owner choices (`Change F` Option 1: no `--pr`; `Change I` Option 1: `0.4.0` is Phase 11 alone) are settled, and all locked SeamSpec invariants (`inv_09cc1c20` via planned supersede, `inv_2c3b6053`, `inv_1002d669`, `inv_4a53ca43`, `inv_5201541f`, `inv_7bc9c95a`, `inv_11ce8c5b`, `inv_4eaaa886`, `inv_85e2dc65`, `inv_9f582759`, `inv_5e3b5ef3`, `inv_2f78270e`) are accounted for. Fold `P11-D12`–`P11-D14` into the implementation and `ADR-20261207-7a95`; no further design round is needed before coding.

#### Developer response (design round 2)

P11-D12 to P11-D14 are fixed as answered above, and the design is frozen as accepted on 2026-12-07. The build follows these responses where they differ from the developer summary at the top. Code review P11-F starts when the build is done.

---

### Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-11/design`, in the worktree `.claude/worktrees/v0.2-design`. The design commit is 182f8ea; the build is the commit after it. Read the change as `git diff 182f8ea`.

The build follows the design as accepted (P11-D01 to P11-D14) and the owner's choices (no `--pr`; 0.4.0 is Phase 11 alone). ADR-20261207-7a95 gains an **As built** section. Where the build differs from the design, it says so below.

#### Change A: CI without a root project

- **Templates:** `ci/workflow@5` with every fragment copied as `@5` (as Phase 10 did for `@4`); `job-governance`, `job-copilot-review` and `job-copilot-advisory` are unchanged copies, since the label needs no workflow change (P11-D04). New: `job-lint`, `job-test`, `job-test-macos`, `job-typecheck`.
- **Rootless** means `ci.install_command(root)` is None (`swerepo/ci.py`, `manager()` line 177, `install_command()` line 209). `init._ci()` (`swerepo/init.py` line 1388) then writes `ci/workflow@5` with only the listed projects that get jobs (`_gets_jobs()`, line 2075): `lint-<job>`, `test-<job>` and `test-macos-<job>` each (`ci._render_project_jobs()`, line 1197). With none that gets jobs, no workflow and a note.
- **The `seamspec` job** (`ci.seamspec_install()`, line 1247): `uv venv`, then the `[seamspec] project` (installed into the root `.venv`, P11-D13 point 1), then `pytest` and `pytest-xdist` at pinned versions, last. `VIRTUAL_ENV` is never left set for `seamspec verify`. `seamspec/workflow@3` renders the same steps through the same function (P11-D13 point 2), so `seamspec.yml` works for Poetry, pip and rootless repositories.
- **Job names** (`init._check_job_names()`, line 1374): two listed projects, or a project and a fixed job, that would share a job name are refused, both named (P11-D02 point 2).
- **`check`** (`swerepo/check.py`, `_rootless()` line 611, `_ci_never_written()` line 646): a missing `swerepo-ci.yml` without a root project is a **warning** with the whole fix (`swerepo init --only ci,github`, plus `--projects …` when none is listed). The design said a plain missing finding; a warning, because a repository set up with 0.3 that way must not fail `check --ci` on upgrade. The root's jobs and `ci.linter` aren't asked for there.
- **Notes:** "each push to <branch> runs N macOS jobs" when more than two projects are listed; how to run the locked rules locally without a root project.

#### Change B: Poetry and pip

- **One table** (`ci.manager()`, `install_command()`, `valid_install()` line 248, `run_prefix()`, `pytest_command()`): uv, Poetry through `uv venv && uvx poetry@<pin> install`, pip through `uv venv && uv pip install -r … [&& uv pip install -e .]`, run with `uv run --no-project`, pytest as `python -m pytest`. A recorded install line of any other shape is refused (P11-D02 point 3).
- **Poetry:** `[tools] poetry` (P11-D11 point 1); `VIRTUAL_ENV` is `${{ github.workspace }}/<folder>/.venv` (`ci.poetry_env()`, line 1108; P11-D14 point 3). Its Python versions come from `[tool.poetry.dependencies] python` (`detect.poetry_python()`, line 325: `^`, `~`, `*`, `3.10.*`, `||`, ranges).
- **pip:** the tools its jobs run, at SWERepo's pins, when its requirement files don't list them (`init._pip_tools()`).
- **Commands** (`swerepo/commands.py`) follow the manager, so `AGENTS.md`, `CONTRIBUTING.md` and the runbooks name the same commands CI runs.
- **Dependencies** (`swerepo/prrules.py`): runtime only (P11-D12). Poetry: `_poetry_runtime()` (line 83), keys of `[tool.poetry.dependencies]` other than `python` and `optional = true`, used when `[project].dependencies` is absent. pip: `_requirements()` (line 100), `requirements.txt` only, a line it can't read named by number only.
- **Tool versions** (P11-D10): `ci.installed_dependencies()` (line 761) follows the lock files (`uv.lock`, a workspace's, `poetry.lock`) through `_lock_closure()`.

#### Change C: the type check

- `--typecheck ty|pyright|mypy|none` and `--typecheck-enforce` on `init` and `update` (`swerepo/cli.py`), recorded as `[ci] typecheck` and `typecheck_advisory`, pins in `[tools]`.
- `init._typecheck()` (line 1329): advisory on an existing codebase unless every covered project already configures that checker (`ci.typecheckers_configured()`, line 1137: the pyproject table, the checker's own files, `setup.cfg`'s `[mypy]`). Advisory is `continue-on-error` on the step plus a `::warning` step, so the job's result stays `success` and `ci-ok` is unchanged (P11-D01 point 3). `--typecheck-enforce` without a checker says it changes nothing.
- mypy runs as `mypy .` without configured files (`ci.typecheck_steps()`, line 1170); a uv or Poetry project that doesn't list it gets a plan note, and CI adds it.
- **Added during the build:** `check`'s `ci.typecheck` (`check._typecheck()`, line 513): `↑` while advisory, fix `swerepo init --typecheck-enforce`, and the mypy note as a warning, as design C.3 and P11-D11 point 2 asked. `AGENTS.md`'s `Type check:` line (`agents/block@6`).

#### Change D: `progress new` and file names

- `swerepo progress new "Title" [--scope P]` (`swerepo/cli.py`; `progress.new_entry()`, `swerepo/progress.py` line 117), from `docs/progress-new@1`: the date, the branch (left to fill in on the default branch or detached), `-2`, `-3` on a clash. This build's own progress entry was written with it.
- `adr.slug()` (`swerepo/adr.py`, line 158) cuts at a word boundary, at most 60 characters; existing names don't change.

#### Change E: changelog fragments

- `swerepo/changelog.py` (new): `new_fragment()` (line 39) writes `changelog.d/YYYYMMDD-<slug>.<type>.md` with `x` mode and `-2` on a clash; `release()` (line 75) refuses a bad version, an existing section, a missing Unreleased heading or nothing to release, merges lines already under Unreleased in Keep a Changelog's order, and keeps loose lines; `write_release()` deletes the fragments, never `changelog.d/README.md` (`docs/changelog-fragments@1`, a starter).
- `swerepo changelog new LINE --type T` and `changelog release VERSION [--dry-run]`; errors exit 2.
- `pr.changelog` (`prrules._changelog()`, line 173), only with `[docs] changelog = "fragments"`: exempt when progress is skipped (any way, the label included), with `Changelog: none`, or when `CHANGELOG.md` gains a version's section. `hygiene/changelog@1` is unchanged (P11-D06).
- `agents/block@6` and `agents/prepare-pr@6` name `swerepo changelog new` only when fragments are on.

#### Change G: editor commands

- `standard.EDITOR_COMMANDS` and `editor_commands()` (`swerepo/standard.py`, line 64); one starter template per editor (`agents/command-claude@1`, `-gemini`, `-cursor`, `-vscode`, `-antigravity`), planned in `init._agents()` (line 950) for each recorded editor and runbook.
- **A change from the design:** "never updated by `update`" is built as "never changed": like every other starter file, a missing command is written by `update` too. Otherwise an editor added with `update --editors` would get no commands, and a later `init` would want to write them, which `tests/test_dogfooding.py` caught.
- `check._editor_commands()` (line 462): `agents.commands`, a warning, fix `swerepo init --only agents`, against `[agents] hosts` or the detected editors (P11-D14 point 1). `detect._hosts()` (line 475) counts `.gemini/` as Gemini CLI (P11-D07).
- **Formats** were checked against each editor's documentation; the ADR names the sources. **Cursor's couldn't be read** (its page redirected elsewhere): the file is plain Markdown in `.cursor/commands/`, to check by hand before the release.

#### Change H: smaller items

- **`hygiene/ci-tests@2`** (`swerepo/templates/seamspec/hygiene-ci-tests/2.py`): each manager's test command (`uv run [options incl. --directory <dir>] [python -m] pytest`, `uvx poetry[@<version>] run [python -m] pytest`), and `test` only when the root holds a Python project or nothing is listed (P11-D05). Its own tests add the new commands and four more sabotage cases; inv_4eaaa886's six still fail against `@2`.
- **Added during the build:** a locked `ci-tests@1` that no longer fits (no root project, or a Poetry or pip project) is proposed for supersede by `@2`, as `adr-index@2` was in 0.3. `seamspec_component.outgrown()` (line 236) gives the reason, shared by `init` and `check`.
- **The skip-progress label** (P11-D04, P11-D14 point 2): `check.pull_request_labels()` (line 2004) reads `GITHUB_EVENT_PATH` only with `--ci` on GitHub Actions; an unset, unreadable or malformed file gives no labels, silently, and the path is never printed. A match is "progress skipped by the label <name>". `tests/conftest.py` removes `GITHUB_ACTIONS`, `GITHUB_EVENT_PATH` and `GITHUB_EVENT_NAME` for every test.
- **Per-project gradual ruff** (P11-D09), with the note naming `[projects.inputs."<folder>"] lint`.
- **Version promises** (P11-D09): `tests/test_version_promises.py` fails when a message SWERepo can print or write (its code's strings other than docstrings, and its templates) promises a version at or below the running one. `_LANGUAGE_WHEN` now says TypeScript in v0.5, Go and Rust in v0.6.

#### Tests, spec and rules

- **New tests:** `tests/test_phase11_ci.py`, `test_phase11_changelog.py`, `test_phase11_editors.py`, `test_phase11_progress.py`, `test_version_promises.py` (68 in all). Changed for the intended behaviour: `test_check.py` (the standard now includes Claude Code's commands), `test_dogfooding.py`, `test_phase10_service_docs.py`, `test_services_trial.py`, `test_services_growth.py`, `test_trial_findings.py`, `test_trial_fixes.py`.
- **Checks run:** the full suite (1,471 pass), `ruff check` and `ruff format --check`, `swerepo privacy` (nothing found), and `swerepo check`. This repository's own files show `↑` for the new template versions and the new `agents.commands` warning, left for the release's `swerepo update`.
- **Spec 0.27:** §6.2, §6.3, §6.5, §6.6, §6.8, §7, §9, §11, §15, §19 (4, 8 and 10 decided), §20, Appendix A. **A correction in §20:** an earlier uncommitted edit had swapped the phases' contents; the owner's choice renumbers releases only, so Phase 12 (TypeScript) is 0.5, Phase 13 (Go and Rust) 0.6, Phase 14 (services and DDD) 0.7. README, `CHANGELOG.md` `[Unreleased]`, `docs/PROGRESS.md` and the progress entry follow.
- **SeamSpec** (through the `seamspec` CLI in this worktree; the owner decides in `seamspec review`):
  - `inv_a512fc6f` replaces `inv_9f582759` (supersede requested): a rootless `init` now writes the workflow, with the services' jobs and no root jobs. Until approved, `inv_9f582759` is the one locked rule that fails, as intended;
  - `inv_b55c3d80` replaces `inv_09cc1c20` (supersede requested): the same test, plus Poetry, pip, rootless and type-check workflows, each `test-macos-<job>` skipped off pushes, and an advisory check allowed to fail only at its step. `inv_09cc1c20` still passes; the replacement covers more;
  - `inv_2ded779c`: uv is the only installer, and each manager's install and test commands;
  - `inv_00947cf4`: `progress new` writes a dated entry with the branch, never replaces one, and cuts at a word boundary.
  `seamspec verify --proposed` passes all four; `seamspec verify --all` takes 78 s for the locked set, within the 230-second limit with the new ones.

#### Not verified here, and for the reviewer

1. **Cursor's command format** (above): unverified, to check by hand.
2. **On GitHub:** a rootless workflow's first real run (the `seamspec` job's root `.venv`, three `test-macos-<job>` jobs), a Poetry job with `uvx poetry@2.5.2`, and the label read from a real pull request's event. All are tested here through the rendered text and `ci-ok`'s step run with bash and jq, not on a runner.
3. **The two changes from the design** above: `check`'s rootless missing workflow as a warning, and `update` writing missing editor commands. Acceptable, or should either go back to the design's words?
4. **`agents.commands` lists every missing path** in one message (eight on this repository). Shorten to a count per editor?

---

### Reviewer findings (code round 1)

**Reviewer:** Antigravity · **Date:** 2026-12-07 · **Scope:** `git diff 182f8ea` (65 files changed), checked against the accepted design (`P11-D01`–`P11-D14`), `SWEREPO-SPEC.md` (v0.27), and `docs/adr/ADR-20261207-7a95-phase-11-ci-for-rootless-monorepos-poetry-and-pip-projects-a.md` (`## As built`). Verified independently in this worktree: `pytest` (1,471 passed), `ruff check .` and `ruff format --check .`, `swerepo privacy` (clean), `seamspec verify --proposed` on `inv_a512fc6f`, `inv_b55c3d80`, `inv_2ded779c` and `inv_00947cf4` (all 4 pass), and `seamspec verify --all` (179 pass; only `inv_9f582759`, whose supersede is requested by `inv_a512fc6f`, fails as expected).

#### Answers to "Not verified here, and for the reviewer"

1. **Cursor's command format (`.cursor/commands/swerepo-<name>.md`):** Verified against Cursor's slash-command documentation. Project commands live in `.cursor/commands/<command-name>.md` as plain Markdown files with no frontmatter required, and the filename stem becomes `/<command-name>` (`/swerepo-prepare-pr`, `/swerepo-address-review`, `/swerepo-record-adr`, `/swerepo-update-spec`). `agents/command-cursor@1` (`swerepo/templates/agents/command-cursor/1.md`) matches Cursor's specification.
2. **GitHub runner and PyPI pin audit (`ci/workflow@5`, `seamspec/workflow@3`, `pull_request_labels`):**
   - Verified every new pin in `swerepo/ci.py` against PyPI and `uv.lock`: `poetry 2.5.2`, `ty 1.3.0`, `mypy 2.4.1`, `pyright 1.1.414`, `ruff 0.17.6`, `pytest 9.2.0`, and `pytest-xdist 3.8.0` are all real published releases.
   - Audited YAML structure and `zizmor` safety across `ci/workflow@5`, `job-lint@5`, `job-test@5`, `job-test-macos@5`, `job-typecheck@5`, `lint@5`, `lint-gradual@5`, and `seamspec/workflow@3`: `@@root_jobs@@`, `@@job_settings@@`, `@@optional_jobs@@`, and `@@seamspec_install@@` preserve two-space indentation both with and without a root project; all untrusted GitHub values pass through `env:` (never interpolated into `run:`); Poetry jobs set `VIRTUAL_ENV: ${{ github.workspace }}/<folder>/.venv` as an absolute path while `seamspec` leaves `VIRTUAL_ENV` unset for `seamspec verify` and uses `UV_PROJECT_ENVIRONMENT: ${{ github.workspace }}/.venv` (or `VIRTUAL_ENV` on the single `poetry -C <folder> install` step only) before installing `pytest` and `pytest-xdist` last; `check.pull_request_labels()` (`swerepo/check.py:2004-2019`) safely parses `pull_request.labels[*].name` from `GITHUB_EVENT_PATH` only under `check --ci` when `GITHUB_ACTIONS == "true"`.
3. **Verdicts on the two departures from the design:**
   - **Departure 1 — missing `swerepo-ci.yml` without a root project as a warning (`swerepo/check.py:646-673, 1846-1848`):** **Accept for `0.3` upgrades and root-removed repositories; refine for `0.4` repositories that already set up rootless CI (see `P11-F06`).** Keeping `blocking=False` when `"ci"` was never in `state.components` (`_ci_never_written`, `0.3` rootless setups) or when the recorded `swerepo-ci.yml` was written for a root project that has since moved into `services/` (`P10-T08`) is the right call so upgrading SWERepo never turns an existing `0.3` repository's `check --ci` red. Once `.swerepo.toml` records a rootless `swerepo-ci.yml` (`inputs.root == "false"`), however, `ci` *was* set up for the rootless repository and `ruleset.json` requires `ci-ok` — deleting `swerepo-ci.yml` after that should fail `check`, just as deleting a recorded workflow does when a root project exists (`P11-F06`).
   - **Departure 2 — `swerepo update` writing missing editor commands (`swerepo/init.py:965-968`):** **Accept.** Every other starter file in SWERepo (`README.md`, `SPEC.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `docs/PROGRESS.md`, `SECURITY.md`, `.github/ISSUE_TEMPLATE/*.md`) goes through `_starter()` in `make_plan(..., update=True)`: existing files are never touched (`inv_4a53ca43`), while newly introduced standard items or editors added via `swerepo update --editors …` get their missing starter files written as `SWEREPO-SPEC.md` §16 ("new item in the standard → added") promises.
4. **Shortening `agents.commands` (`swerepo/check.py:462-472`):** **Yes, when more than four paths are missing** — keep exact paths for a single editor (≤ 4 files) and group by editor with counts when > 4 are missing (see `P11-F09`).

---

#### Findings

#### P11-F01 · should-fix · Change B.2 & `P11-D03` points 3–4 (`swerepo/init.py:498-501, 1142-1170, 1268, 1486-1487`; `swerepo/templates/ci/pytest/1.toml`)
**`init` fabricates a `pyproject.toml` in `pip` projects that have none, instead of writing starter `ruff.toml` and `pytest.ini` (with `pythonpath = .`)**

- **Problem:**
  1. `_settings()` (`swerepo/init.py:1145-1162`) unconditionally targets `pyproject.toml` (or `<folder>/pyproject.toml`) via `_managed_block()`. On a `pip` project with `requirements.txt` / `setup.py` and **no** `pyproject.toml` (both at the root via `init.py:1487` and in listed folders such as `tools/etl` via `init.py:1268`), `_managed_block()` hits `if not ctx.exists(path):` (`init.py:498`) and **creates a new `pyproject.toml`** containing only `# swerepo:begin` + `[tool.ruff]` + `[tool.pytest.ini_options]`.
  2. Change B.2 (`CODE_REVIEW.md:71`) and accepted finding `P11-D03` points 3–4 (`CODE_REVIEW.md:259-260`) instead specified writing starter `ruff.toml` (with `extend-exclude = [".seamspec"]`) and starter `pytest.ini` (with `pythonpath = .`) when unconfigured, without creating a `pyproject.toml` (`CODE_REVIEW.md:32`; neither `ADR-20261207-7a95` `## As built` nor the implementation summary documents a departure).
  3. Creating `pyproject.toml` in a legacy `setup.py` project switches `pip` and `uv pip install -e .` into PEP 517/518 isolated build mode (`setuptools.build_meta:__legacy__`), altering how `setup.py` builds, and makes tools (including `uv run` without `--no-project`) see a `pyproject.toml` with no `[project]` table. In addition, `ci/pytest@1` omits `pythonpath = .`, so running `.venv/bin/pytest` directly on a flat-layout `requirements.txt` project fails to import modules from the project root.
- **Suggestion:**
  When `ci.manager(ctx.root, folder) == "pip"` and not `(ctx.root / folder / "pyproject.toml").is_file()`, do not create `pyproject.toml`; write starter `ruff.toml` (with `extend-exclude = [".seamspec"]`, plus `line-length` in `gradual` mode) when ruff is chosen and unconfigured, and starter `pytest.ini` (with `addopts = -ra` and `pythonpath = .`) when pytest is unconfigured. (If a `pip` project already has a `pyproject.toml` for tool configuration, appending the block there remains fine.)
- **Developer response:** **Fix.** The design said starter files, and the build missed it. A pip project with no `pyproject.toml` now gets none: `_settings()` (`swerepo/init.py`) hands it to `_pip_settings()`, which writes two starter files when the tool is unconfigured, through `_starter()` (written once, never changed): `ruff.toml` from `ci/ruff-starter@1` (`extend-exclude = [".seamspec"]`, and `line-length` in gradual mode) and `pytest.ini` from `ci/pytest-ini@1` (`addopts = -ra`, `pythonpath = .`). The same applies to a listed pip folder. A pip project with a `pyproject.toml` of its own keeps the block. Tests in `tests/test_phase11_review_fixes.py`: no `pyproject.toml` created, the venv's `pytest` (not `python -m pytest`) imports the project's module through `pythonpath`, the gradual line length, a listed folder, and a pip project with its own `pyproject.toml`.
- **Reviewer:** Accept *(`_settings()` / `_pip_settings()` at `swerepo/init.py:1142-1166` writes starter `ruff.toml` from `ci/ruff-starter@1` without a `[tool.ruff]` header and `pytest.ini` from `ci/pytest-ini@1` with `pythonpath = .`, leaves `pyproject.toml` uncreated when absent, keeps the block when a `pip` project already has its own `pyproject.toml`, and passes direct `.venv/bin/pytest` execution in `tests/test_phase11_review_fixes.py:32-80`)*

#### P11-F02 · should-fix · Change B.5 & `P11-D03` point 5 (`swerepo/prrules.py:100-115`; `tests/test_phase11_ci.py:358-366`)
**`prrules._requirements` fails on `\` line continuations (standard `pip-compile` / `uv pip compile --generate-hashes` files) and silently skips PEP 508 direct-URL runtime dependencies (`pkg @ https://…`)**

- **Problem:**
  1. Unlike `ci.requirement_lines()` (`swerepo/ci.py:726`), `prrules._requirements()` (`swerepo/prrules.py:106`) iterates `text.splitlines()` without joining `\` line continuations (`P11-D03` point 5, `CODE_REVIEW.md:261`). On any hash-pinned requirements file (`httpx==0.28.1 \` followed by indented `--hash=sha256:…` lines), the requirement line retains its trailing `\`, fails `Requirement(line)`, emits a false `UNKNOWN` finding (`"line N of requirements.txt isn't a valid requirement"`), and **misses the new runtime dependency**.
  2. Line 109 (`if not line or line.startswith((".", "/")) or "://" in line or "@" in line: continue`) skips PEP 508 direct-URL dependencies (`pkg @ https://example.com/pkg-1.0.whl`, as in `tests/test_phase11_ci.py:360`), letting a pull request add a direct-URL or git runtime dependency in `requirements.txt` with no ADR — whereas `_dependencies()` (`swerepo/prrules.py:137-138`) parses `Requirement("pkg @ https://…").name` (`"pkg"`) in `[project].dependencies` and requires an ADR. (`line.startswith((".", "/"))` also omits `"~"`, unlike `swerepo/ci.py:731`.)
- **Suggestion:**
  Join `\\\r?\n` line continuations before parsing (keeping physical starting line numbers for the privacy-safe `"line N of requirements.txt isn't a valid requirement"` message), include `"~"` in the local-path prefix check, and only skip bare URL/VCS lines that have no package name before `@` (e.g. lines starting with `http://`, `https://`, `git+`, `hg+`, `svn+`, `bzr+`, `file:`), letting `Requirement(line).name` extract `pkg` from PEP 508 `pkg @ …` entries.
- **Developer response:** **Fix.** `_requirement_lines()` (`swerepo/prrules.py`) joins `\` continuations and keeps each logical line's first physical line number for the message. `_requirements()` skips options, local paths (`.`, `/`, `~`) and bare references only (`_BARE_REFERENCE`: a URL scheme, `git+`/`hg+`/`svn+`/`bzr+`, `file:`), and reads `pkg @ url` by its name, so it needs an ADR as in `[project].dependencies`. `tests/test_phase11_ci.py` now expects `pkg` among the new dependencies; a new test covers a hash-pinned file with continuations, three bare references, and an unreadable line named by its number (line 9).
- **Reviewer:** Accept *(`_requirement_lines()` and `_requirements()` at `swerepo/prrules.py:100-137` join `\` continuations while preserving each logical requirement's starting physical line number, skip `.`/`/`/`~` and `_BARE_REFERENCE` lines, and extract `pkg` from PEP 508 `pkg @ url` entries; verified in `tests/test_phase11_ci.py:360-367` and `tests/test_phase11_review_fixes.py:97-109`)*

#### P11-F03 · should-fix · Changes C.4 & E.5 (`swerepo/init.py:950-965, 3151`)
**`swerepo init --typecheck …` and `swerepo init --changelog-fragments` on an already-initialised repository leave `AGENTS.md` and `docs/agents/prepare-pr.md` outdated instead of rewriting unchanged managed files**

- **Problem:**
  In `_agents()` (`swerepo/init.py:955`), `asked = ctx.protected_given or ctx.service_docs_given or ctx.projects_changed` omits both `ctx.typecheck is not None` and `changelog_fragments is not None`. On a repository already set up by `swerepo init`:
  - Running `swerepo init --typecheck ty --yes` rewrites `swerepo-ci.yml` (`init.py:1441`) to run `ty`, while leaving an unchanged `AGENTS.md` block (`agents/block@6`) as `outdated` without the new `- Type check:` command (and `swerepo init --typecheck none --yes` removes the CI job while leaving the stale `Type check:` line in `AGENTS.md`).
  - Running `swerepo init --changelog-fragments --yes` sets `[docs] changelog = "fragments"` (immediately turning on `pr.changelog` in CI), while leaving unchanged `AGENTS.md` and `docs/agents/prepare-pr.md` as `outdated` without `@@changelog_where@@` (`swerepo changelog new`).
- **Suggestion:**
  Record `ctx.changelog_fragments_given = changelog_fragments is not None` on `_Context` and add `ctx.typecheck is not None or ctx.changelog_fragments_given` to `asked` in `_agents()` (`swerepo/init.py:955`), matching `--protected-branches`, `--service-docs`, and `--projects`.
- **Developer response:** **Fix.** `_Context.changelog_fragments_given` is set in `make_plan`, and `_agents()` counts `ctx.typecheck is not None` and it as asked, so an unchanged `AGENTS.md` block and `docs/agents/prepare-pr.md` are rewritten. **Writing the test found a second bug:** `typecheck_runs()` skipped the root project, since `ci.valid_folder(".")` is false, so a root project's `AGENTS.md` never got its `Type check:` line at all. Fixed (the root is always valid). Tests: `--typecheck ty` adds the root's line, `--typecheck none` removes it, and `--changelog-fragments` reaches both files.
- **Reviewer:** Accept *(`_agents()` at `swerepo/init.py:954-955` includes `ctx.typecheck is not None` and `ctx.changelog_fragments_given`, rewriting unchanged `AGENTS.md` and `docs/agents/prepare-pr.md` both when enabling and disabling; `typecheck_runs()` at `swerepo/init.py:302` also allows `"."` so root projects get their `Type check:` line; verified in `tests/test_phase11_review_fixes.py:114-131`)*

#### P11-F04 · should-fix · Roadmap (`SWEREPO-SPEC.md:810-825, 862`; `swerepo/init.py:1273-1278`; `tests/test_version_promises.py:56`; `README.md:136`; `CHANGELOG.md:24`; `docs/PROGRESS.md:25, 50-54`; `docs/adr/ADR-20261207-7a95-*.md:23, 55`)
**`SWEREPO-SPEC.md` §20 reverted the owner's phase reorder (Go & Rust → Phase 12 / `v0.5`, Services & DDD → Phase 13 / `v0.6`, TypeScript & polyglot → Phase 14 / `v0.7`)**

- **Problem:**
  Before this review, the owner explicitly reordered `SWEREPO-SPEC.md` §20 so that **Go and Rust stacks** move up to **Phase 12 (`v0.5`)**, **Production-ready services, observability and modular design (DDD)** becomes **Phase 13 (`v0.6`)**, and **TypeScript and polyglot monorepos** moves to last as **Phase 14 (`v0.7`)**. The build mistook that uncommitted edit in `SWEREPO-SPEC.md` for an accidental swap (`CODE_REVIEW.md:520`) and restored TypeScript as Phase 12 (`v0.5`), Go and Rust as Phase 13 (`v0.6`), and Services/DDD as Phase 14 (`v0.7`) across `SWEREPO-SPEC.md`, `_LANGUAGE_WHEN` (`swerepo/init.py:1273-1278`), `README.md`, `CHANGELOG.md`, `docs/PROGRESS.md`, and `ADR-20261207-7a95`.
- **Suggestion:**
  Restore the owner's chosen §20 order (`v0.5` = Phase 12, Go and Rust stacks; `v0.6` = Phase 13, Production-ready services, observability and modular design; `v0.7` = Phase 14, TypeScript and polyglot monorepos) and align `SWEREPO-SPEC.md` Appendix A (`line 862`), `_LANGUAGE_WHEN` in `swerepo/init.py:1273-1278` (`"Go and Rust come in v0.5"`, `"TypeScript comes in v0.7"`), `tests/test_version_promises.py:56`, `README.md:136`, `CHANGELOG.md:24`, `docs/PROGRESS.md`, and `ADR-20261207-7a95`.
- **Developer response:** **Fix; you were right, and the owner confirmed it.** The owner's order was deliberate: v0.5 is Phase 12 (Go and Rust), v0.6 Phase 13 (production-ready services, observability and DDD), v0.7 Phase 14 (TypeScript and polyglot monorepos). Restored in §20 and Appendix A, `_LANGUAGE_WHEN` (Go and Rust "come in v0.5", TypeScript "comes in v0.7"), `tests/test_version_promises.py`, `tests/test_services_trial.py`, README, `CHANGELOG.md` and `docs/PROGRESS.md`; the historical line in §20's 0.3.0 list now points to §20 too. The ADR names phase numbers only, which are unchanged. The developer summary's "correction in §20" and `_LANGUAGE_WHEN` lines above were wrong; they stay as written, and this response corrects them.
- **Reviewer:** Accept *(§20 and Appendix A in `SWEREPO-SPEC.md:810-820, 862`, `_LANGUAGE_WHEN` at `swerepo/init.py:1295-1300`, `README.md:136`, `CHANGELOG.md:24`, `docs/PROGRESS.md`, `tests/test_version_promises.py:56`, and `tests/test_services_trial.py:165, 333` all reflect `v0.5` = Phase 12 Go & Rust, `v0.6` = Phase 13 Services/Observability/DDD, `v0.7` = Phase 14 TypeScript & polyglot)*

#### P11-F05 · should-fix · Change C & Spec Alignment (`swerepo/init.py:299-318, 1357-1371`; `swerepo/check.py:531-539`; `SWEREPO-SPEC.md:165, 229, 390`)
**Local `Type check:` commands fail silently on Poetry/`pip` projects that don't list `ty` or `pyright`, and three `SWEREPO-SPEC.md` passages disagree with the build**

- **Problem:**
  1. `ci.typecheck_steps()` (`swerepo/ci.py:1176-1182`) runs all three checkers (`ty`, `pyright`, `mypy`) in the project's environment (`uv run --with <checker>==<pin>` for uv when missing; `uv pip install <checker>==<pin>` + `run_prefix` for Poetry and `pip`), which lets `pyright` and `ty` resolve installed packages. Locally, however, `typecheck_runs()` (`swerepo/init.py:313-317`) writes `poetry run <checker> …` or `uv run --no-project <checker> …` into `AGENTS.md` even when `project.typecheck_add` is `True` (while `commands.py:39` writes `uv venv && uv pip install -r requirements.txt` without the checker), and `_typecheck_notes()` (`swerepo/init.py:1364`) / `check._typecheck()` (`swerepo/check.py:531`) only warn about a missing dependency when `checker == "mypy"`. On a Poetry or `pip` project without `ty` or `pyright` declared, the `Type check:` command in `AGENTS.md` fails locally with command-not-found and no plan or `check` note explains why.
  2. Three lines in `SWEREPO-SPEC.md` describe something other than what the code does:
     - `SWEREPO-SPEC.md:165` says *"ty and pyright run through `uvx` at pinned versions (`[tools]`); mypy in the project's own environment"*, whereas `ci.py:1176-1182` runs `ty` and `pyright` through `uv run --with` / `uv pip install` + `run_prefix`, not `uvx`.
     - `SWEREPO-SPEC.md:390` (§8 `ci` row, `Asks` column) still says `init` asks *"the type checker (§19)"* (as did Change C.1, `CODE_REVIEW.md:78`), whereas `swerepo/cli.py:586-610` asks no terminal question for `--typecheck` and `init.py:1340-1343` notes an already-configured checker in the plan instead.
     - `SWEREPO-SPEC.md:229` says `swerepo progress new` writes from `docs/progress-entry@2`, whereas `swerepo/progress.py:138` renders `docs/progress-new@1`.
- **Suggestion:**
  1. Generalise `_typecheck_notes()` (`swerepo/init.py:1364`) and `check._typecheck()` (`swerepo/check.py:531`) so any chosen `checker` with `project.typecheck_add` on a Poetry project (`ci.tools_fix(ctx.root, project.folder, [checker])`) — and on a `pip` project whose local `Install:` command doesn't install `checker` — emits the local-install note (or uses `uv pip install <checker>==<pin>` / `uvx` where appropriate).
  2. Update `SWEREPO-SPEC.md:165` (how `ty` and `pyright` run), `SWEREPO-SPEC.md:390` (and `ADR-20261207-7a95` `## As built`: opt-in via `--typecheck` with a plan note when configured, no terminal prompt), and `SWEREPO-SPEC.md:229` (`docs/progress-new@1`).
- **Developer response:** **Fix.** (1) `ci.typecheck_missing_locally()` decides for both `init`'s plan note and `check`'s warning: mypy on any project that doesn't list it, as before, and ty or pyright on a Poetry or pip project, whose local `Type check:` runs from the project's environment (a uv project's runs add it with `uv run --with`). The fix is `tools_fix()`'s (`poetry add --group dev ty`, `add pyright to requirements-dev.txt`); the item is `ci.typecheck.<checker>[.<folder>]`. (2) Spec: §6.2 says each checker runs in the project's environment (`uv run --with` for uv, `uv pip install` before the check otherwise), §8's `ci` row no longer lists the type checker under Asks (the ADR's As built says: `--typecheck` only, a configured checker is a plan note), and §6.5 names `docs/progress-new@1`. Tests: a parametrised one for Poetry with ty and pyright, pip with pyright and uv with mypy, plan and `check` alike, and one that uv with ty says nothing.
- **Reviewer:** Accept *(`ci.typecheck_missing_locally()` at `swerepo/ci.py:285-289`, `init._typecheck_notes()` at `swerepo/init.py:1386-1392`, and `check._typecheck()` at `swerepo/check.py:536-542` share one rule across all `(manager, checker)` pairs, and `SWEREPO-SPEC.md` §6.2, §6.5, §8 plus `ADR-20261207-7a95` `## As built` now match the implementation)*

#### P11-F06 · should-fix · Change A.6 (`swerepo/check.py:669-673, 1846-1848`)
**Deleting `swerepo-ci.yml` in a `0.4` rootless repository that already recorded a rootless workflow only warns (`blocking=False`) instead of failing `check`**

- **Problem:**
  In `_ci()` (`swerepo/check.py:669-673`) and `_record()` (`swerepo/check.py:1846-1848`), any `_rootless(ctx)` repository whose `.github/workflows/swerepo-ci.yml` is missing gets `blocking=False` (and `_record()` says `"swerepo-ci.yml gone with the root project"`, even when there never was a root project). While `blocking=False` is right when `"ci"` was never chosen (`0.3` rootless setups, `_ci_never_written` at `check.py:1980`) or when a root-project workflow lost its root project (`(record.inputs or {}).get("root") != "false"`, `P10-T08`), in a `0.4` rootless repository where SWERepo already wrote and recorded a rootless `swerepo-ci.yml` (`(record.inputs or {}).get("root") == "false"`), `ruleset.json` requires `ci-ok`; deleting `swerepo-ci.yml` leaves pull requests unable to merge while `swerepo check --only ci --ci` exits `0`.
- **Suggestion:**
  Keep `blocking=False` in `_ci_never_written()` and when `swerepo-ci.yml` has no rootless record (`record is None or (record.inputs or {}).get("root") != "false"`), and emit a blocking `ci.workflow` finding (`blocking=True`, fix `_rootless_fix(ctx)`) when a recorded rootless `swerepo-ci.yml` (`(record.inputs or {}).get("root") == "false"`) is missing.
- **Developer response:** **Fix, as suggested.** `_rootless_written()` (`swerepo/check.py`) reads the workflow's record; with `root = "false"`, a missing `swerepo-ci.yml` is a blocking `ci.workflow` ("removed (SWERepo wrote it for the projects --projects lists): ci-ok never runs", fix `_rootless_fix()`), and `_record()` says "removed", not "gone with the root project", and blocks too. Without that record (0.3, or a root project's workflow) it stays a warning. Spec §8/§15/§20 and the ADR's As built say so. Tests: a deleted rootless workflow fails, and the same repository without the record only warns.
- **Reviewer:** Accept *(`_rootless_written()`, `_ci()`, and `_record()` at `swerepo/check.py:626-630, 681-688, 1861-1866` block when a recorded rootless workflow (`inputs.root == "false"`) is deleted — deduplicated cleanly by `_without_repeats()` — while preserving the non-blocking warning for `0.3` and root-removed setups; verified in `tests/test_phase11_review_fixes.py:171-191`)*

#### P11-F07 · suggestion · Change E (`swerepo/changelog.py:39-50, 75-87, 129-133`)
**`changelog.new_fragment` and `changelog.release` fail on un-resolved relative `root` paths, miss dangling `changelog.d` symlinks, and convert CRLF in `CHANGELOG.md`**

- **Problem:**
  1. Unlike `progress.new_entry()` (`swerepo/progress.py:129`), `new_fragment()` (`swerepo/changelog.py:39`) and `release()` (`swerepo/changelog.py:75`) don't call `root = root.resolve()`. Because `blocks.inside(root, target)` compares `probe.resolve()` (absolute) against `root` as given, calling `new_fragment(Path("."), …)` or `release(Path("."), …)` from Python with a relative path always raises `ChangelogError("changelog.d/ leads out of the repository")` (CLI callers pass `_repository()`'s resolved `Path`).
  2. Line 47 (`if folder.exists() and not inside(root, folder):`) skips `inside()` when `changelog.d` is a dangling symlink pointing outside the repository (`folder.exists()` is `False` on a broken symlink, so `folder.mkdir(exist_ok=True)` raises an unhandled `FileExistsError`).
  3. `write_release()` (`swerepo/changelog.py:131`) writes `CHANGELOG.md` without `newline=""`, converting CRLF files to LF.
- **Suggestion:**
  Resolve `root = root.resolve()` at entry in `new_fragment()`, `release()`, and `write_release()`; check `if not inside(root, folder):` unconditionally on line 47 (and `if not inside(root, path):` on line 84); and preserve `CHANGELOG.md`'s existing line endings with `read_exact` and `write_text(..., newline="")`.
- **Developer response:** **Fix.** `new_fragment()`, `release()` and `write_release()` resolve `root`; `inside()` runs unconditionally on `changelog.d/` and `CHANGELOG.md`, so a link out is refused even when broken, and a broken link inside the repository is refused as "a broken link" instead of raising `FileExistsError`. `release()` reads with `read_exact()` and gives the new section the file's own line endings; `write_release()` writes with `newline=""`. Tests: a relative root from another working directory, both kinds of broken link, and a CRLF file staying CRLF.
- **Reviewer:** Accept *(all three functions in `swerepo/changelog.py:46-52, 86-95, 132-139` resolve `root`, reject out-of-repo and broken in-repo symlinks cleanly, and preserve CRLF in `CHANGELOG.md`; verified in `tests/test_phase11_review_fixes.py:196-222`)*

#### P11-F08 · suggestion · Forward compatibility (`swerepo/state.py:746-757`)
**`state._validate` rejects unknown `[ci] typecheck` and `[docs] changelog` values even when `.swerepo.toml` was written by a newer SWERepo**

- **Problem:**
  In `_validate()` (`swerepo/state.py:662-672`), `components` and `mode` relax closed-set validation to `isinstance(..., str)` when `newer` is `True` (`standard > SUPPORTED_STANDARD` or `written_by > Version(running)`), so `swerepo check` reports `state.newer` (`"upgrade SWERepo"`, `inv_71e4b33d`) instead of `state.read` (`"fix .swerepo.toml"`). Lines 748–749 (`ci_table["typecheck"] not in TYPECHECK_CHOICES`) and 756–757 (`docs_table["changelog"] not in ("file", "fragments")`) check `0.4`'s closed tuples unconditionally, so a `.swerepo.toml` written by `0.5+` with a new checker or changelog mode would fail `State.load()` with `StateError`.
- **Suggestion:**
  When `newer` is `True`, validate that `ci_table["typecheck"]` and `docs_table["changelog"]` are `str`, enforcing `TYPECHECK_CHOICES` and `("file", "fragments")` only when `not newer`.
- **Developer response:** **Fix.** `_validate()` (`swerepo/state.py`) accepts any text for `ci.typecheck` and `docs.changelog` when a newer SWERepo wrote the file, so `check` loads it and says to upgrade; the running version's own files are still held to its choices. Test: a `basedpyright`/`towncrier` state is refused from this version and loads from 99.0.0.
- **Reviewer:** Accept *(`_validate()` at `swerepo/state.py:749-760` relaxes both checks to `isinstance(..., str)` when `newer` is `True` while keeping strict enum validation on current-version files; verified in `tests/test_phase11_review_fixes.py:227-237`)*

#### P11-F09 · suggestion · Change G (`swerepo/check.py:462-472`)
**Shorten `agents.commands` per editor when more than four command files are missing**

- **Problem:**
  With a single editor (at most 4 files), listing the missing paths in `agents.commands` (`swerepo/check.py:471`) is immediately actionable; with two to five editors (8 to 20 paths joined onto one line), the warning wraps across several lines and buries `swerepo init --only agents`.
- **Suggestion:**
  List the exact missing paths when `len(absent) <= 4`, and when `len(absent) > 4` group by editor with its count (for example `editor commands for the runbooks missing: Claude Code (4), Antigravity (4)` or including each editor's command folder).
- **Developer response:** **Fix, as suggested.** Four paths or fewer are listed; more are grouped by editor with counts ("Claude Code (4), Antigravity (4)"). `HOST_NAMES` moved to `swerepo/standard.py` so `check` can name editors without importing `init`; `init.HOST_NAMES` points to it. Spec §6.6 says so. Test: one editor's missing files by path, two editors' grouped.
- **Reviewer:** Accept *(`_editor_commands()` at `swerepo/check.py:471-476` lists paths up to 4 and groups by `standard.HOST_NAMES` with counts past 4; verified in `tests/test_phase11_review_fixes.py:242-251`)*

---

#### Verdict (code round 1)

**Changes requested (no architectural blockers; 6 `should-fix`, 3 `suggestion`).** The core Phase 11 build is clean, well-structured, and thoroughly tested: the unified package-manager table, rootless `ci/workflow@5` and `seamspec/workflow@3` unification, step-level advisory type checking, `hygiene/ci-tests@2` with outgrown-rule supersede, runtime-only `GITHUB_EVENT_PATH` label reading, `progress new`, `changelog` fragments, editor command templates (including Cursor's `.cursor/commands/*.md`), and the four SeamSpec proposals all work as designed. Addressing `P11-F01`–`P11-F06` (starter settings for `pip` projects without `pyproject.toml`, `requirements.txt` continuations and PEP 508 `@` URLs in `prrules.py`, `_agents` rewrite-on-ask for `--typecheck` / `--changelog-fragments`, restoring the owner's §20 roadmap order, Poetry/`pip` local type-check notes + the three spec mismatches, and blocking `check` when a recorded rootless `swerepo-ci.yml` is deleted) will make `0.4.0` ready to ship.

#### Developer response (code round 1)

All nine fixed; no push-backs or deferrals. The responses are under each finding. On the questions answered above: Cursor's format stands as built, both departures stay (the first narrowed by P11-F06), and `agents.commands` is shortened (P11-F09).

### Developer summary (round 1 fixes)

- **Code:** `swerepo/init.py` (`_settings`/`_pip_settings`/`_settings_block`, `_agents`' asked, `typecheck_runs` for the root, `_typecheck_notes`), `swerepo/check.py` (`_rootless_written`, `_record`, `_typecheck`, `_editor_commands`), `swerepo/ci.py` (`typecheck_missing_locally`), `swerepo/prrules.py`, `swerepo/changelog.py`, `swerepo/state.py`, `swerepo/standard.py` (`HOST_NAMES`). New templates `ci/ruff-starter@1` and `ci/pytest-ini@1`.
- **Found while testing the fixes:** the root project's `Type check:` line was never written to `AGENTS.md` (P11-F03's response). The workflow's type-check job was right; only the local command was missing.
- **Docs:** `SWEREPO-SPEC.md` (§6.2, §6.5, §6.6, §8, §15, §20 and its 0.3.0 list), the ADR's As built (rootless deletion, the type checker, Cursor's format as the reviewer checked it; the Cursor consequence removed), and the roadmap restored everywhere (P11-F04).
- **Tests:** `tests/test_phase11_review_fixes.py` (19 tests, one section per finding); `tests/test_phase11_ci.py` expects `pkg @ url` as a dependency. Full suite: 1,490 pass. `ruff check` and `ruff format --check` clean, `swerepo privacy` finds nothing.
- **SeamSpec:** `seamspec verify --all` 76 s, only `inv_9f582759` failing (its supersede by `inv_a512fc6f` waits for the owner); `--proposed` passes all four proposals unchanged.
- **For round 2:** please check `_pip_settings()` (should a pip project whose tools are both configured get a plan line, as `pyproject.toml`'s "yours" does?) and the CRLF handling in `release()`.

---

### Reviewer findings (code round 2)

**Reviewer:** Antigravity · **Date:** 2026-12-07 · **Scope:** All nine round 1 fixes (`P11-F01`–`P11-F09`), the `typecheck_runs` root-project fix, the new starter templates (`ci/ruff-starter@1`, `ci/pytest-ini@1`), `tests/test_phase11_review_fixes.py`, and the two round 2 questions. Verified independently in this worktree: `pytest -n auto -p no:randomly -o addopts="" -q` (1,490 passed), `ruff check .` and `ruff format --check .` (clean), `swerepo privacy` (nothing found), `seamspec verify --proposed` on `inv_a512fc6f`, `inv_b55c3d80`, `inv_2ded779c` and `inv_00947cf4` (all 4 pass), and `seamspec verify --all` (179 pass; only `inv_9f582759`, whose supersede by `inv_a512fc6f` is requested, fails as expected).

#### Review of the additional bug fix and "For round 2" questions

1. **`typecheck_runs()` skipping `"."` (`swerepo/init.py:302`):** Good catch. `ci.valid_folder(".")` is intentionally `False` (so `--projects .` is rejected), and `typecheck_runs()` was the one helper receiving `folders` with `"."` included. Allowing `folder == "."` there fixes root-project `Type check:` lines in `AGENTS.md`. Also audited every other `valid_folder()` caller across `swerepo/` (`branches.py:55`, `check.py:1200, 1389`, `ci.py:942`, `init.py:353, 1310, 2100`): all of them operate strictly on listed subproject paths or branch names, so none has the same `"."` issue.
2. **`_pip_settings()` when both tools are already configured (`swerepo/init.py:1154-1166`):** **Keep as built (returning `[]`, no plan line).** For a `pyproject.toml` project, `keep pyproject.toml (ruff and pytest settings: yours)` names one concrete file that exists on disk. In a `pip` project without `pyproject.toml`, ruff and pytest settings can live across `ruff.toml`, `.ruff.toml`, `pytest.ini`, `.pytest.ini`, `setup.cfg`, `tox.ini`, or kept linters (`.flake8`, `.pre-commit-config.yaml`); emitting a `keep` line for `ruff.toml` or `pytest.ini` when the project actually configures them in `setup.cfg` would name a file that isn't there, and staying silent when both are already configured keeps repeat `init` and `update` plans clean. (Also verified that when a root `pip` project already has its own `ruff.toml` missing `.seamspec`, `_ruff_exclusion()` still adds `extend-exclude = [".seamspec"]` as usual.)
3. **CRLF handling in `changelog.release()` (`swerepo/changelog.py:91-95, 130-139`):** **Verified sound.** Reading `CHANGELOG.md` via `read_exact()`, recording `crlf = "\r\n" in exact`, normalising `exact` to `\n` before regex matching and slicing, and converting `Release.changelog` back with `changelog.replace("\n", "\r\n")` + `write_text(..., newline="")` has three nice properties:
   - `re.MULTILINE` anchors (`_UNRELEASED`, `_HEADING`, `_SUBHEADING`) and string slices operate purely on `\n` with no stray `\r` off-by-one or `\r\r\n` double carriage returns (even when `changelog.d/*.md` fragments use LF);
   - `Release.section` stays `\n`, so `swerepo changelog release --dry-run` prints clean LF to stdout without emitting raw `\r` to terminals;
   - `Release.changelog` preserves pure `\r\n` on disk when `CHANGELOG.md` uses CRLF.

#### New findings

None (`P11-F01`–`P11-F09` are all accepted, with no regressions or new findings).

#### Verdict (code round 2)

**Approved — ready to ship.** All nine round 1 findings and the root `Type check:` command bug are cleanly resolved and covered by focused tests; the spec (`SWEREPO-SPEC.md` v0.27, including the owner's §20 roadmap order), `ADR-20261207-7a95` (`## As built`), `CHANGELOG.md`, `README.md`, `docs/PROGRESS.md`, and the four SeamSpec proposals (`inv_a512fc6f` superseding `inv_9f582759`, `inv_b55c3d80` superseding `inv_09cc1c20`, `inv_2ded779c`, `inv_00947cf4`) are aligned and ready for the owner's `seamspec review` and pull request.


#### Developer response (code round 2)

No new findings, and nothing to change. Both round 2 answers are taken as given: `_pip_settings()` stays silent when both tools are configured, and the CRLF handling stays. Phase 11's code review is closed. What remains is the owner's: the six SeamSpec items in `seamspec review` (four proposals, two supersede requests), then the pull request.

#### After the review: two proposed rules strengthened

SeamSpec's reviewer (a separate agent that read the rules and tests without writing them) found two of the four proposals' tests too weak, and the owner asked for stronger ones. Both are proposed again; the first versions wait to be rejected in `seamspec review`. The code didn't change.

- **`inv_d60c0b08` replaces `inv_2ded779c`** (uv the only installer): listed uv, Poetry and pip projects' test jobs, with a root project and without one; the installer scan also covers the type-check jobs on Poetry and pip projects (ty, pyright and mypy), the governance job, and the locked rules' job installing a listed Poetry project; and it sees pip in any spelling (`pip3.12`, `python3.12 -m pip`, options before `install`). The old test passed with `pip install` in a type-check or locked-rules job; the new one fails.
- **`inv_1819b583` replaces `inv_00947cf4`** (`progress new`): a long title whose 60-character mark falls inside a word, with the slug required to be every whole word that fits; the first entry compared byte for byte; the branch checked on the `**Branch:**` line; a run across midnight accepted. The old test passed a plain 60-character cut, a branch moved off its line, and the first entry rewritten with CRLF; the new one fails all three.

Both pass `seamspec verify --proposed`.

The owner decided all eight in `seamspec review` on 2026-12-08: inv_a512fc6f, inv_b55c3d80, inv_d60c0b08 and inv_1819b583 locked; inv_2ded779c and inv_00947cf4 rejected.
