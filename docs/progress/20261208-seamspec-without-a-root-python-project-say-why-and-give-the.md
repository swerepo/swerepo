# 2026-12-08 · SeamSpec without a root Python project: say why and give the steps

**Branch:** `trial-findings/seamspec-runner`

## Done

- Found in the owner's second blank-repository trial of 0.5.0.dev0: a monorepo of four services (two Python, one Go, one Rust) with nothing at the root. `seamspec init` 0.1.3 set up no pytest runner, so SeamSpec refused all four hygiene rules, and `check` suggested the command that had just failed.
- `init` now proposes nothing there and says why once, with the steps; "What's left" lists them. `check` reports each hygiene rule as "not proposed: SeamSpec has no pytest runner" and gives the steps once (`seamspec.runner`, a warning). A refused proposal shows SeamSpec's own reason. SWERepo still never edits `.seamspec/config.toml` (ADR-20261208-445f).
- The steps were checked by hand in a copy of the trial repository: on `swerepo-setup`, with the runner uncommented and a root `.venv` with pytest, `init --only seamspec` proposed the four rules, and their 22 tests passed.
- The tests' fake `seamspec` now sets the runner up only for a Python project at the root and refuses proposals without it, as SeamSpec does; two tests run the real `seamspec init` to keep the fake honest. 13 new tests in `tests/test_trial_p12.py`.
- `SWEREPO-SPEC.md` §6.8 and §13 no longer promise the rules simply run without a root Python project; revision 0.28 gains item 3.
- The other trial findings (ADR-20261209-a596): the security contact's refusal names `github`; the menu's answers are labelled as only the menu's; a new repository's `gh repo create` has a visibility and GitHub's settings come right after the push, before Dependabot's first pull requests; `add service`'s description counts its own files and names its ADR as a step; the Go module question explains a module path; `init` from a branch of your own says that branch is left out. Tests in `tests/test_trial_p12.py` and the existing ones they changed.
- Gemini's review P12-T (two rounds, six findings, all fixed and accepted): `init --only seamspec` reruns `seamspec init` for the runner's `.seamspec/pytest.ini`; the runner steps switch to an existing `swerepo-setup` or cut it from the integration branch; the security contact never suggests `github` on a private repository; SeamSpec's reason is its own line, with no path.
- Copilot on PR #52: after `add service`, the runner's steps wait until its branch is merged (they would have switched branches over its uncommitted files); pytest in `.venv` doesn't count while another virtualenv is activated; a `cmd` or `config_files` that isn't a list is left to SeamSpec to report.

## Next

- PR #52: Copilot's threads answered; then the owner's merge and the 0.5.0 release.
- Not done: a warning for template text left in a new ADR, progress entry or spec (offered, not decided); path-filtered CI per service (0.6).
- SeamSpec: a runner without a root project (`seamspec init --runner pytest`, or detecting Python projects below the root), in the owner's monorepo work; then `init` passes it and the manual steps go away.
