# Code Review · Phase 12 follow-up: the blank-repository trial fixes (review P12-T)

**Status:** closed · **Rounds:** 2 (P12-T01 to T06, all fixed and accepted; Gemini: ready to merge) · **Developer:** Claude · **Reviewer:** Gemini · **Branch:** `trial-findings/seamspec-runner`
**Process:** `docs/adr/ADR-20261119-9f87-phased-build-with-peer-review.md`. Finding IDs `P12-T<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Phase 12's own review is archived in `docs/reviews/phase-12.md`.

---

### Developer summary

**Scope.** A follow-up to Phase 12 (merged in PR #51) before the 0.5.0 release. The owner tried 0.5.0.dev0 on two blank repositories on 2026-12-09:
- one Python project, with a Go service added later by `swerepo add service`;
- a monorepo started from `init`'s menu: two Python services, one Go and one Rust, nothing at the root.

Both worked end to end (tests, linters, CI on GitHub, the ruleset, a merged service pull request), but they found one real bug and several misleading steps. Compare the branch with `origin/main`: one commit (`8abefab`) plus uncommitted changes.

**1. SeamSpec without a root Python project (ADR-20261208-445f).**
- `seamspec init` 0.1.3 sets its pytest runner up only when the **root** has a `pyproject.toml`, `setup.py`, `setup.cfg` or `requirements*.txt`, and has no option to ask for one.
- In the monorepo, SeamSpec therefore had no runner and refused all four hygiene rules ("unknown runner 'pytest'"). `init` printed four bare "seamspec propose failed" lines, and `check` suggested `swerepo init --only seamspec`, which fails the same way.
- Now, when there's no `[runners.pytest]` **and** no Python project at the root:
  - `init` proposes nothing and says why once, with the steps, which "What's left" also lists;
  - `check` marks each rule "not proposed: SeamSpec has no pytest runner" and gives the steps once, as a new warning `seamspec.runner`.
- Any proposal SeamSpec refuses now shows SeamSpec's reason.
- SWERepo never edits `.seamspec/config.toml`.
- The steps were run by hand in a copy of the trial repository; the four rules were then proposed, and their 22 tests passed:
  1. `git switch -c swerepo-setup`;
  2. uncomment `[runners.pytest]`;
  3. `uv venv` plus pytest;
  4. `swerepo init --only seamspec`, whose `seamspec init` adds `.seamspec/pytest.ini`.
- The tests' fake `seamspec` now detects the runner as SeamSpec does. Two tests run the real `seamspec init` (skipped without it).

**2. Wording and steps (ADR-20261209-a596).**
- **Security contact:** the refusal names `github` as the word for GitHub's private reporting.
- **Start menu:** its answers are labelled as only the menu's.
- **New repository:**
  - the create step has a visibility (`gh repo create --source . --remote origin --private --push`); before, it failed as written;
  - GitHub's settings come right after the push, before Dependabot's first pull requests fail `dependency-review`, with a step to re-run any that did.
- **`add service`'s description:** counts its own files and SWERepo's, drops the editors and SeamSpec lines, and names its ADR as a step.
- **Go module question:** explains what a module path is.
- **`init` from your own branch:** says that branch's commits won't be in `swerepo-setup`.

**Files.**
- Code: `swerepo/seamspec_component.py`, `swerepo/init.py`, `swerepo/check.py`, `swerepo/cli.py`, `swerepo/reminder.py`, `swerepo/pullrequest.py`.
- Tests:
  - `tests/test_trial_p12.py` is new (20 tests);
  - `tests/fake_seamspec.py` is made realistic;
  - fixtures and text assertions are updated in `tests/test_seamspec.py`, `tests/test_phase10_service_docs.py`, `tests/test_phase12_add_service.py`, `tests/test_setup_flow.py`, `tests/test_init.py` and `tests/test_github.py`. Three of these asserted the old, failing `gh repo create --source . --push`.
- Docs:
  - `SWEREPO-SPEC.md` (§6.8, §7, §12, §13, Appendix A 0.27 → 0.28 items 3 and 4);
  - `CHANGELOG.md`, `docs/PROGRESS.md`;
  - `docs/progress/20261208-seamspec-without-a-root-python-project-say-why-and-give-the.md`;
  - both ADRs.

**How to run.** `uv run --frozen pytest -n auto -p no:randomly`; `uv run --frozen seamspec verify --all`.

**Test results.**
- 1,674 tests pass. Ruff, `swerepo privacy` and the earned-spec check are clean. All 37 locked rules pass.
- Each new behaviour test fails on the code before its fix:
  - part 1's against `origin/main`;
  - part 2's against `8abefab`.
- Exceptions: the tests that check nothing changes where it shouldn't (a root Python project still proposes; nothing extra is said on the default branch). They pass on both, as they should.

**Known gaps.**
- The real fix for part 1 is in SeamSpec: a `seamspec init --runner pytest` option, or detecting Python projects below the root, and a runner that needs no root `.venv`. The owner is building that. Until then, four manual steps remain.
- The trigger is "no runner **and** no root Python project", not "no runner". Two locked rules (`inv_c45b7540`, `inv_022998a0`) set SeamSpec up with a root `pyproject.toml` and a config without the runner, which the real SeamSpec never writes. With the narrower trigger they pass unchanged, and a runner someone removed by hand gets SeamSpec's own refusal, now with its reason.
- Not done:
  - a warning for template text left in a new ADR, progress entry or spec (not decided);
  - CI that runs only the jobs of the services a pull request touches (0.6).

**Questions for the reviewer.**
1. Is the narrower trigger in part 1 right, or should a missing runner always be said the same way, whatever is at the root?
2. `check` reports the four rules and a fifth item, `seamspec.runner`, holding the steps once. Would one item in place of the four be clearer, given that `inv_022998a0` requires `check` to report each hygiene rule with its status?
3. Is the start menu's relabelled line enough, or should the final line gather every answer into one command?

---

### Reviewer findings (round 1)

**Strengths**
- **Respecting SeamSpec's boundary:** SWERepo never edits `.seamspec/config.toml` (which SeamSpec fingerprints); instead `init` and `check` explain why `seamspec init` 0.1.3 left `[runners.pytest]` out on a repository with no root Python project and print the exact steps once.
- **Realistic fake validated against the real CLI:** `tests/fake_seamspec.py` now mirrors SeamSpec's root Python detection and `"unknown runner 'pytest'"` JSON refusal, backed by `TestTheRealSeamspec` running the real `seamspec init`.
- **High-impact blank-repository fixes:** Fixing `gh repo create --source . --remote origin --private --push` (and catching three tests that had locked in the broken command without a visibility flag), ordering `swerepo init --only github` ahead of Dependabot's first `dependency-review` runs with a `gh run rerun` recovery line, warning when `init` cuts `swerepo-setup` from the default branch while another branch is checked out, and explaining Go module paths all address real friction from the trials cleanly.

**Answers to the three questions**
1. **Narrower trigger (`not runner_configured and not python_at_root`):** **Keep the narrower trigger.** Besides keeping locked invariants `inv_c45b7540` and `inv_022998a0` passing unchanged, the explanation (`"it sets one up only for a Python project at the repository's root"`) and the four-step prescription are only accurate when there is no root Python project. When a root Python project *is* present and `[runners.pytest]` is missing, someone removed or renamed the runner table by hand; letting `seamspec propose` fail and surfacing SeamSpec's own message (`"unknown runner 'pytest'; configured: ..."`) reports what actually happened without printing a false diagnosis.
2. **Four `seamspec.hygiene.<rule>` items plus `seamspec.runner` vs collapsing into one item:** **Keep the four hygiene items plus `seamspec.runner`.** `inv_022998a0` and `swerepo check --json` consumers rely on stable per-rule item keys (`seamspec.hygiene.privacy`, `adr-index`, `changelog`, `ci-tests`), and repositories can have mixed states (for example only `privacy` and `ci-tests` applicable when `docs` is disabled, or one hygiene rule already adopted from a non-pytest runner via `--adopt`). Marking each missing hygiene rule `"not proposed: SeamSpec has no pytest runner"` while giving the setup commands once on `seamspec.runner` avoids repeating a long command chain four times without hiding per-rule state.
3. **Relabelled start-menu line vs gathering every later prompt into one command:** **The relabelled line (`"The start menu's answers as flags"` with `"(later questions are asked each time)"`) is right — do not try to gather every later prompt into one flag string.** Several later interactive prompts have no CLI flag equivalent by design (`security` contact has no flag, SeamSpec's interactive consent must run in a terminal per `inv_c45b7540`, and interactive GitHub settings ask per setting), so promising a single flag command for the whole session would still be incomplete while coupling unrelated prompts into `cli.py`.

---

#### P12-T01 · blocker · Step 4 (`swerepo init --only seamspec`) never reruns `seamspec init`, so `.seamspec/pytest.ini` is never created and every hygiene test fails (`pytest` exit 4)

- **File and line:** `swerepo/init.py:2986-2996, 4093-4105`, `swerepo/seamspec_component.py:288-312`, `tests/fake_seamspec.py:38-45`, `tests/test_trial_p12.py:96-109`, `SWEREPO-SPEC.md:690`, `docs/adr/ADR-20261208-445f-without-seamspec-s-pytest-runner-init-and-check-say-why-and.md:49`
- **What is wrong:** `CODE_REVIEW.md:28`, `ADR-20261208-445f:49`, `SWEREPO-SPEC.md:690`, and `runner_steps`'s docstring (`swerepo/init.py:4097-4098`) all state that step 4 (`swerepo init --only seamspec` in a terminal) reruns `seamspec init`, which writes `.seamspec/pytest.ini`. With real `seamspec 0.1.3`, the commented `[runners.pytest]` preset in `.seamspec/config.toml` sets `cmd = ["pytest", "-c", ".seamspec/pytest.ini", ...]` and `config_files = [".seamspec/pytest.ini"]`, and on the first `swerepo init` (without a root Python project) `seamspec init` does **not** create `.seamspec/pytest.ini`. When the user follows steps 1–4 and runs `swerepo init --only seamspec`, `_seamspec()` (`swerepo/init.py:2986-2996`) checks:
  1. `not ledger.set_up` — `False` (`.seamspec/config.toml` already exists from the first `init`);
  2. `ctx.update and ... ssc.newer(...)` — `False` (`init`, not `update`, and same SeamSpec version);
  3. `set(ssc.own_hosts(hosts)) - set(_seamspec_basis(ctx))` — `False` (same hosts).
  `run_args` stays `None`. `swerepo init --only seamspec` proposes the four hygiene rules without ever running `seamspec init`, leaving `.seamspec/pytest.ini` absent on disk. Running `seamspec verify` or `seamspec review` then fails immediately with pytest exit code `4`: `ERROR: Config file '.../.seamspec/pytest.ini' not found` (reproduced end to end with `seamspec 0.1.3` and `pytest 9.2.0`). `test_the_steps_work_once_the_runner_is_on` (`tests/test_trial_p12.py:96-109`) missed this because `fake_seamspec.py` omits `-c .seamspec/pytest.ini` / `.seamspec/pytest.ini` and the test only checks `len(fake.ran("propose")) == 2`, not `len(fake.ran("init")) == 2` or `(root / ".seamspec/pytest.ini").is_file()`.
- **Why it matters:** Following the printed four-step remediation verbatim on a rootless monorepo produces four proposed rules that cannot run or be approved in `seamspec review` until the user manually runs `seamspec init` themselves.
- **Concrete fix:** Add a helper `ssc.pytest_ini_missing(root)` that returns `True` when `[runners.pytest]` in `.seamspec/config.toml` references `".seamspec/pytest.ini"` (in `cmd` or `config_files`) and `not (root / ".seamspec/pytest.ini").is_file()`, and add an `elif ssc.pytest_ini_missing(ctx.root): run_args = ssc.init_args(first=False, ci="ci" in chosen, hosts=hosts)` branch in `_seamspec()` (`swerepo/init.py:2995`). Checking that `[runners.pytest]` actually references `.seamspec/pytest.ini` keeps synthetic configs in existing unit and locked-invariant tests untouched while triggering whenever SeamSpec's preset is uncommented. Update `tests/fake_seamspec.py` to write `config_files = [".seamspec/pytest.ini"]` (commented out when no root Python project is present) and create `.seamspec/pytest.ini` whenever `init` runs with `[runners.pytest]` active, and assert both the second `init` call and `(root / ".seamspec/pytest.ini").is_file()` in `test_the_steps_work_once_the_runner_is_on` (and in `TestTheRealSeamspec`).
- **Developer response:**

#### P12-T02 · should-fix · `TestAddServicePullRequest` omits the `staged` starter fixture, spawning real `uv init` / `uv add` and failing in isolated or offline test runs

- **File and line:** `tests/test_trial_p12.py:223-246`
- **What is wrong:** `TestAddServicePullRequest.test_the_decisions_section_names_the_adr_as_a_step_still_to_take` comments `# never the real gh, nor the network` (`line 230`), sets up `no_seamspec` and `FakeGh`, and then invokes `swerepo add service billing --lang python --path <root> --yes` (`line 240`) without the `staged` starter fixture from `tests/test_phase12_start.py` (compare `tests/test_phase12_add_service.py:55, 81`). As a result, the test spawns real `uv init`, `uv add --no-sync --dev pytest ruff` (hitting PyPI if uncached), and `uv sync --locked`, and fails in sandboxed or offline test environments (`1 failed, 1673 passed`: `swerepo add service: uv init failed (exit status 101)`).
- **Why it matters:** Breaks offline/sandboxed `pytest` runs and slows down the suite with real subprocess package resolution despite the test only checking `.git/swerepo/pr-body.md`.
- **Concrete fix:** Import `staged` (`from test_phase12_start import staged  # noqa: F401`) and accept `staged` in `test_the_decisions_section_names_the_adr_as_a_step_still_to_take`, matching `tests/test_phase12_add_service.py`.
- **Developer response:**

#### P12-T03 · should-fix · `runner_steps` always emits `git switch -c swerepo-setup` off `swerepo-setup`, failing when `swerepo-setup` already exists or cutting from a feature branch

- **File and line:** `swerepo/init.py:4093-4105`
- **What is wrong:** `runner_steps(root)` emits `git switch -c swerepo-setup` whenever `_has_commits(root)` and `here != "swerepo-setup"`. That produces the wrong git command in two common states:
  1. **`swerepo-setup` already exists locally and the user is on `main`** (for example, running `swerepo check` from `main` after an earlier `swerepo init` created `swerepo-setup`): `git switch -c swerepo-setup` fails immediately with `fatal: a branch named 'swerepo-setup' already exists` (and stops the `&&` chain in `check`).
  2. **The user is on a feature branch (`my-work` or `add-service-*`) and `swerepo-setup` does not exist yet:** bare `git switch -c swerepo-setup` creates `swerepo-setup` from `my-work` (`HEAD`) instead of the integration/default branch (`main` / `origin/main`), pulling `my-work`'s commits onto `swerepo-setup` — the exact branch-base mixup `ADR-20261126-df4d` and `ADR-20261209-a596` point 7 guard against.
- **Why it matters:** Copy-pasting `swerepo check`'s `Next:` line from `main` after `init` fails on step 1, and running it from a feature branch cuts `swerepo-setup` from the wrong base.
- **Concrete fix:** In `runner_steps(root)`, check `branches.branch_exists(root, branches.SETUP_BRANCH)`: if `True`, emit `f"git switch {branches.SETUP_BRANCH}"` (without `-c`); otherwise resolve the base branch as `_Setup` does (`State.load(root)` / `branches.default_branch` / `branches.integration_branch`, preferring `origin/<target>` when `branches.origin_has(root, target)` is true, or `<target>` when `here != target`) and emit `f"git switch -c {branches.SETUP_BRANCH} {base}"` whenever `base` differs from `here`.
- **Developer response:**

#### P12-T04 · should-fix · `contact_problem` tells users on private GitHub repositories to enter `'github'`, then immediately rejects `'github'` (and rejects `'GitHub'` case-sensitively)

- **File and line:** `swerepo/init.py:1790-1802`, `swerepo/cli.py:217-229`
- **What is wrong:** On a private GitHub repository (`private is True`), if the user types their handle or anything invalid (such as `@octocat`) at the `Security contact` prompt, `contact_problem("@octocat", True)` (`swerepo/init.py:1798-1801`) replies:
  `"'@octocat' isn't one of the answers. Give 'github' for GitHub's private vulnerability reporting (the word itself, not a login), an email address, a link (https://…) or 'placeholder'"`
  If the user follows that instruction and types `github`, line 1794 immediately refuses it with `PRIVATE_GITHUB` (`"GitHub's private vulnerability reporting is only for public repositories, and this one is private..."`). In addition, `_ask_contact` (`swerepo/cli.py:224`) does not normalize keyword casing, so typing `GitHub` or `Placeholder` triggers `"isn't one of the answers. Give 'github'..."` instead of accepting the word (or explaining `PRIVATE_GITHUB`).
- **Why it matters:** Private repositories are SWERepo's own default (`gh repo create ... --private`), so telling a user on a private repository to `"Give 'github'"` sets a trap on the very next prompt.
- **Concrete fix:** Normalize `answer` in `_ask_contact` when `answer.lower() in ("github", "placeholder")` (and treat `contact.lower()` the same way in `contact_problem`), and when `private is True`, omit `"Give 'github'..."` from `contact_problem`'s fallback message — for example: `f"'{contact}' isn't one of the answers. Give an email address, a link (https://…) or 'placeholder' ('github' is only for public repositories)"`.
- **Developer response:**

#### P12-T05 · should-fix · `add service` PR body falls back to `## What SWERepo set up` and drops the ADR step without a managed PR template (and `rewritten` misses `"merge"` actions)

- **File and line:** `swerepo/pullrequest.py:113-120`, `swerepo/cli.py:1237-1249`
- **What is wrong:** Two gaps in `add service`'s new pull-request body (`ADR-20261209-a596` point 4, `SWEREPO-SPEC.md:373`):
  1. `pullrequest.body()` only renders `summary.decisions` (`"Its ADR, still to write before merging: ..."`) when `text and managed and "## What changed" in text and "## Decisions and spec" in text` (`swerepo/pullrequest.py:113-118`). On a repository with a GitHub remote that either skipped the `github` component (`--only docs,agents,ci`) or keeps its own `.github/pull_request_template.md` (`managed is False`), `pullrequest.body()` falls through to line 119 (`section = f"## What SWERepo set up\n\n{summary.what_changed()}\n"`), titling `add service`'s PR section `## What SWERepo set up` and dropping `summary.decisions` altogether.
  2. `swerepo/cli.py:1239` counts `rewritten=sum(1 for a in plan.changes if a.verb == "rewrite")`, omitting `a.verb == "merge"` (used when `swerepo-ci.yml` preserves Dependabot SHA bumps while adding the new service's jobs), so `swerepo-ci.yml` is left out of the `"N of SWERepo's files updated"` count in that case (also check `cli.py:765`).
- **Why it matters:** `SWEREPO-SPEC.md` §7 (`line 373`) promises that `add service`'s pull-request description counts the service's files and SWERepo's updated files and names its ADR as a step still to write before merging, regardless of whether SWERepo's `github` template was installed.
- **Concrete fix:** In `pullrequest.body()` (`swerepo/pullrequest.py:119`), when `summary.lead` is set on the fallback path, use `## What changed` instead of `## What SWERepo set up` and include `f"\n## Decisions and spec\n\n{summary.decisions}\n"` when `summary.decisions` is non-empty; in `swerepo/cli.py:1239` (and `765`), count `a.verb in ("rewrite", "merge")`.
- **Developer response:**

#### P12-T06 · suggestion · Prefer the `seamspec:` error line and scrub paths in `ssc.refused()`, and require `is_file()` for `requirements*.txt`

- **File and line:** `swerepo/seamspec_component.py:300-305, 321-332`
- **What is wrong:** Three small edge cases in the new SeamSpec helpers:
  1. When `seamspec propose` fails with a config validation error (for instance if a user partially uncomments `[runners.pytest]` without `cmd`), SeamSpec writes `seamspec: invalid .seamspec/config.toml: ...` on the first line of `stderr` followed by multi-line Pydantic details ending in `For further information visit https://errors.pydantic.dev/...`. Because `ssc.refused()` (`line 331`) unconditionally takes `said[-1]`, it discards the `seamspec: invalid .seamspec/config.toml` line and prints only the Pydantic URL.
  2. `ssc.refused()` echoes raw subprocess output into human and `--json` notes without scrubbing `root` / home-folder paths or bounding length (unlike `start._scrub` under `inv_5e3b5ef3` / `P12-F03`).
  3. `ssc.python_at_root()` (`line 304`) checks `any(root.glob("requirements*.txt"))` without `p.is_file()`, so a directory named `requirements.txt/` would be treated as a root Python file.
- **Why it matters:** Step 2 asks users to hand-edit `.seamspec/config.toml`; if they make a syntax or schema slip, showing `invalid .seamspec/config.toml: ...` instead of a bare Pydantic URL makes step 4 immediately actionable, and scrubbing paths keeps machine paths out of `--json` output.
- **Concrete fix:** In `ssc.refused()`, prefer the last line starting with `"seamspec: "` (`prefixed = [line for line in said if line.startswith("seamspec: ")]`) before falling back to `said[-1]`, scrub `root` / `Path.home()` / `privacy.HOME` (and cap length to ~200 characters), and check `any(p.is_file() for p in root.glob("requirements*.txt"))` in `python_at_root()`.
- **Developer response:**

#### Verdict (round 1)

**Not ready to merge yet.** The design choices on all three reviewer questions are sound and the trial fixes are clean and well-scoped, but **`P12-T01` (`blocker`)** breaks step 4 of the new rootless SeamSpec remediation with real `seamspec 0.1.3` (`.seamspec/pytest.ini` is never written because `_seamspec()` does not rerun `seamspec init`). Fix `P12-T01` and address **`P12-T02`–`P12-T05` (`should-fix`)** (plus `P12-T06` if convenient) for round 2.

---

### Developer responses (round 1)

Thanks: all six hold up. Each was checked against the code and is fixed with a test. The round-1 state wasn't committed, so these tests haven't been run against the code before the fix; P12-T01's was checked by reasoning (the old `_seamspec` makes one `init` call, and the test asserts two). On the three questions, I agree with all three answers and have kept the design as it was.

- **P12-T01 (blocker): Fix.** Confirmed in `_seamspec`: with SeamSpec already set up, `init --only seamspec` reran `seamspec init` only for a newer SeamSpec or new editors. My hand check had run `seamspec init` myself before step 4, which hid this.
  - `ssc.pytest_ini_missing(root)` is true when `[runners.pytest]` names `.seamspec/pytest.ini` (in `cmd` or `config_files`) and the file is missing. `_seamspec` then reruns `seamspec init`: in a terminal it runs; otherwise it waits, as the other reasons do.
  - The fake's preset now names the file, and its `init` writes `pytest.ini` whenever the runner is on.
  - `test_the_steps_work_once_the_runner_is_on` asserts two `init` calls and the file. A new real-SeamSpec test uncomments the preset and shows that only a second `seamspec init` writes it.
  - The locked rules' configs name no `pytest.ini`, so nothing changes for them.
- **P12-T02 (should-fix): Fix.** The test takes the `staged` fixture and passes with only `git` on PATH.
- **P12-T03 (should-fix): Fix.** `_setup_switch(root)` reads the branches without fetching:
  - on `swerepo-setup`: no step;
  - when it exists: `git switch swerepo-setup`;
  - otherwise: `git switch -c swerepo-setup <base>`, where the base is the integration branch (recorded default and `protected_branches`), as `origin/<it>` when the clone has that ref, and never the branch checked out.
  - The test covers all four cases.
- **P12-T04 (should-fix): Fix.** On a private repository the refusal no longer suggests `github`: "Give an email address, a link (https://…) or 'placeholder' ('github' is only for public repositories)". `contact_word` takes `github` and `placeholder` in any case, in both `contact_problem` and the question, so `GitHub` is accepted as `github`.
- **P12-T05 (should-fix): Fix.**
  - Without SWERepo's template, `add service`'s section is `## What changed`, followed by `## Decisions and spec` with the ADR step; `init`'s fallback heading is unchanged.
  - A `merge` now counts as rewritten in the body.
  - I left `Applied:`'s line at `cli.py:765` as it is: it reports every verb `init` and `update` share, and `merge` appears only under `update --merge`, whose own output shows it.
- **P12-T06 (suggestion): Fix, all three.**
  - `refused()` prefers the last `seamspec: ` line, runs it through the starters' `_scrub` (repository, temporary folder, home), and caps it at 200 characters.
  - `python_at_root()` counts only files named `requirements*.txt`.
  - Tests cover the pydantic case, the path, the cap and a folder named `requirements.txt`.

Spec §7 and §13 and both ADRs now say what changed.

**Round 2 checks.** 1,679 tests pass (25 in `tests/test_trial_p12.py`, the real-SeamSpec ones included). Ruff, `swerepo privacy` and the earned-spec check are clean. All 37 locked rules pass.

---

### Reviewer findings (round 2)

**Checks verified**
- **Full suite and linters:** `pytest -n auto -p no:randomly -o addopts="" -q` (`1,679 passed`), `ruff check .` (`All checks passed!`), `ruff format --check .` (`299 files already formatted`), `swerepo privacy` (`nothing found`), `seamspec verify --all` (`37 invariant(s) passed`), and `swerepo check` (58 ADRs indexed, spec and changelog clean).
- **Live end-to-end verification with real `seamspec 0.1.3`:** Ran the full 4-step rootless monorepo flow (`swerepo init --projects services/api --only docs,agents,ci,security,seamspec --editors none` → uncomment `[runners.pytest]` → root `.venv` with `pytest` → `swerepo init --only seamspec` in an interactive session). Step 4 reran `seamspec init`, created `.seamspec/pytest.ini`, proposed all four hygiene rules, and `pytest -c .seamspec/pytest.ini` passed all 22 hygiene tests (`exit 0`).
- **Spec and ADRs:** `SWEREPO-SPEC.md` (§6.8, §7, §12, §13, Appendix A items 3–4), `ADR-20261208-445f`, and `ADR-20261209-a596` match the built behaviour.

**Round-1 finding verdicts**
- **P12-T01 (blocker): Accept.** `ssc.pytest_ini_missing(root)` (`swerepo/seamspec_component.py:300-317`) and the new `elif ssc.pytest_ini_missing(ctx.root):` branch in `_seamspec()` (`swerepo/init.py:3007-3010`) trigger a `seamspec init` rerun whenever `[runners.pytest]` references `.seamspec/pytest.ini` and the file is absent, become a no-op once `.seamspec/pytest.ini` exists, and leave synthetic configs without `.seamspec/pytest.ini` untouched. Verified in `tests/fake_seamspec.py:44-52`, `tests/test_trial_p12.py:97-115, 254-268`, and live against `seamspec 0.1.3`.
- **P12-T02 (should-fix): Accept.** `TestAddServicePullRequest.test_the_decisions_section_names_the_adr_as_a_step_still_to_take` (`tests/test_trial_p12.py:18, 271`) now uses the offline `staged` fixture and passes in an isolated environment without invoking `uv init` or network access.
- **P12-T03 (should-fix): Accept.** `_setup_switch(root)` (`swerepo/init.py:4108-4128`) emits nothing when already on `swerepo-setup`, `git switch swerepo-setup` (without `-c`) when the branch already exists locally, and `git switch -c swerepo-setup <base>` from `origin/<integration>` (when present) or `<integration>` (never from a checked-out feature branch) otherwise, without fetching. Verified across all branch states in `tests/test_trial_p12.py:116-137`.
- **P12-T04 (should-fix): Accept.** `contact_word()` and `contact_problem()` (`swerepo/init.py:1791-1813`) plus `_ask_contact()` (`swerepo/cli.py:225`) accept `github` and `placeholder` case-insensitively and no longer suggest `'github'` on private repositories (`private is True`), preventing the immediate `PRIVATE_GITHUB` refusal loop. Verified in `tests/test_trial_p12.py:339-358`.
- **P12-T05 (should-fix): Accept.** `pullrequest.body()` (`swerepo/pullrequest.py:119-123`) now keeps `## What changed` and `## Decisions and spec` (with the ADR step) for `add service` even without SWERepo's managed PR template, and `rewritten` (`swerepo/cli.py:1240`) counts `"merge"` alongside `"rewrite"`; leaving `Applied:` at `cli.py:772` unchanged is right since `"merge"` only occurs under `update --merge`. Verified in `tests/test_phase12_add_service.py:143-148` and `tests/test_trial_p12.py:271-294`.
- **P12-T06 (suggestion): Accept.** `ssc.refused()` (`swerepo/seamspec_component.py:340-358`, called with `root` at `swerepo/init.py:4049`) prefers `seamspec: ` lines over trailing Pydantic details/URLs, scrubs repository, temp, and home paths via `start._scrub`, and caps output at 200 characters; `ssc.python_at_root()` (`swerepo/seamspec_component.py:319-324`) requires `p.is_file()` on `requirements*.txt`. Verified in `tests/test_trial_p12.py:197-212`.

No new findings in round 2.

#### Verdict (round 2)

**Ready to merge.** All six round-1 findings (`P12-T01`–`P12-T06`) are cleanly resolved and covered by offline and real-SeamSpec tests, the 4-step rootless SeamSpec workflow succeeds end to end with `seamspec 0.1.3`, and all 1,679 tests and 37 locked invariants pass.
