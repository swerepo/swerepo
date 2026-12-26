# Progress

What is being built now and next. The log of what each change did is in [progress/](progress/), one file per change (newest first by name). Phases are defined in ADR-20261119-9f87.

## Now

**v0.1 is released:** `swerepo 0.1.0` is on PyPI and GitHub (2026-12-03; [release v0.1.0](https://github.com/swerepo/swerepo/releases/tag/v0.1.0), from [PR #30](https://github.com/swerepo/swerepo/pull/30)), built by the release workflow with provenance and published after the owner's approval. Phase 8 closed it:
- a native `SPEC.md` kept by `docs` and `agents` (ADR-20261124-4d76);
- standard 1 with six components (ADR-20261124-152d);
- SWERepo's own release workflow (ADR-20261124-4699) and two rules guarding the shipped package (ADR-20261124-41e9);
- dogfooding on two established repositories and a fresh copy, which shaped the setup flow (PRs #23 to #29: ADR-20261125-5f22, ADR-20261126-c228, ADR-20261126-a7ce, ADR-20261126-df4d, ADR-20261201-dc05).

40 SeamSpec rules are in force (after Phase 13's build).

**v0.2 is released:** `swerepo 0.2.0` is on PyPI and GitHub (2026-12-05; [release v0.2.0](https://github.com/swerepo/swerepo/releases/tag/v0.2.0), from [PR #38](https://github.com/swerepo/swerepo/pull/38)), published after the owner's approval. Phase 9 and the changes first planned as 0.1.1 (ADR-20261203-5e26) are merged ([PR #33](https://github.com/swerepo/swerepo/pull/33), 2026-12-04): protected `develop` and `release` branches with two rulesets, Copilot on every push, Copilot detection, and the security settings through the API. The design was reviewed as P9-D and accepted (ADR-20261203-f409); Gemini's code review (P9-F, two rounds) and Copilot's review of the pull request are closed ([review](reviews/phase-9.md)). The owner approved `inv_ebe83d45` and `inv_e2e894f0` in place of `inv_58e3f45e` and `inv_b5d32550`, and the locked rules now run in parallel with pytest-xdist (ADR-20261204-6772), each locked test writing only in its own temporary folder (SeamSpec decision ADR-20261204-6669, accepted). Checked in the owner's trial runs and fixed before release ([PR #37](https://github.com/swerepo/swerepo/pull/37), ADR-20261204-6fe7); `filelock` moved to 4.3.0 for its advisories ([PR #34](https://github.com/swerepo/swerepo/pull/34)). The version is now `0.3.0.dev0`.

**v0.3 is released:** `swerepo 0.3.0` is on PyPI and GitHub (2026-12-07; [release v0.3.0](https://github.com/swerepo/swerepo/releases/tag/v0.3.0), from [PR #43](https://github.com/swerepo/swerepo/pull/43)), published after the owner's approval. Phase 10 and the twelve trial findings (ADR-20261204-a8d1) are merged ([PR #40](https://github.com/swerepo/swerepo/pull/40), 2026-12-07): services in a monorepo with their own ADRs, specs and progress (`--service-docs`), Copilot's review as advice (`--copilot-advisory`), and GitHub's refusals in an organisation explained. The design (P10-D), Gemini's code review (P10-F) and Copilot's review are closed, and its SeamSpec rules are locked. The owner's trials fixed what they found before release: the multi-service trial ([PR #41](https://github.com/swerepo/swerepo/pull/41); ADR-20261206-408d, ADR-20261207-b1dd; Gemini's review P10-T) and the three trials after it ([PR #42](https://github.com/swerepo/swerepo/pull/42), ADR-20261207-59b5).

**v0.4 is released:** `swerepo 0.4.0` is on PyPI and GitHub (2026-12-08; [release v0.4.0](https://github.com/swerepo/swerepo/releases/tag/v0.4.0), from [PR #47](https://github.com/swerepo/swerepo/pull/47)), published after the owner's approval. Phase 11 is merged ([PR #46](https://github.com/swerepo/swerepo/pull/46), 2026-12-08; ADR-20261207-7a95): CI for monorepos without a root project, Poetry and `requirements.txt` projects with uv as the only installer, an opt-in type check (`--typecheck`), `swerepo progress new`, changelog fragments (`--changelog-fragments`) and editor commands for the runbooks. The design (P11-D, two rounds), Gemini's code review (P11-F, two rounds; [review](reviews/phase-11.md)) and Copilot's review (seven findings, fixed) are closed. The owner locked `inv_a512fc6f` and `inv_b55c3d80` in place of `inv_9f582759` and `inv_09cc1c20`, and `inv_d60c0b08` and `inv_1819b583`, after SeamSpec's reviewer had two weaker first proposals strengthened. Dependabot's [#31](https://github.com/swerepo/swerepo/pull/31) (`uv_build` 0.13) is in, after the rule's supersede (ADR-20261207-a962). Copilot's review of the release pull request added the locked rules' project installed by uv and by pip to the released snapshot. The version is `0.5.0.dev0`.

**v0.5 is released:** `swerepo 0.5.0` is on PyPI and GitHub (2026-12-09; [release v0.5.0](https://github.com/swerepo/swerepo/releases/tag/v0.5.0), from [PR #53](https://github.com/swerepo/swerepo/pull/53)), published after the owner's approval. Phase 12 is merged: Go and Rust projects (CI, Dependabot, commands, the dependency rule, services), and starting a project from an empty folder: one project or a monorepo's services, by answering questions or with `--start`, and `swerepo add service` later, inside a workspace too. Designed in `CODE_REVIEW.md` and accepted after Gemini's design review P12-D (five rounds, 25 findings; ADR-20261208-4d3b). The owner chose: `--yes` alone starts nothing; services in folders; a menu instead of remembered flags; workspace members listed like any service; and starting inside a workspace that already exists, with `inv_5201541f` superseded in the build. Built on `phase-12/design`. Gemini's code review P12-F is closed after three rounds (13 findings, all fixed and accepted; verdict: ready to merge). The owner locked four rules in `seamspec review`, strengthened after SeamSpec's reviewer read them: `inv_9744d166` in place of `inv_5201541f` (the workspace exception), `inv_5f6d4aff` (the start rule), `inv_bba29144` (Go and Rust CI) and `inv_3a2cee7d` (Dependabot); the six earlier proposals are rejected. Merged in [PR #51](https://github.com/swerepo/swerepo/pull/51) (2026-12-09) after Copilot's review. The owner's blank-repository trials of 0.5.0.dev0 (a Python project with a Go service added, and a monorepo of Python, Go and Rust services with nothing at the root) were fixed before release ([PR #52](https://github.com/swerepo/swerepo/pull/52), 2026-12-09): SeamSpec without a root Python project (ADR-20261208-445f) and the wording and steps (ADR-20261209-a596); Gemini's review P12-T (two rounds, six findings; [review](reviews/phase-12-trial.md)) and Copilot's three findings are closed. A third trial on a fresh monorepo then ran the runner's steps, `add service` and GitHub's settings end to end.

**0.5.1 is released:** `swerepo 0.5.1` is on PyPI and GitHub (2026-12-09; [release v0.5.1](https://github.com/swerepo/swerepo/releases/tag/v0.5.1), from [PR #55](https://github.com/swerepo/swerepo/pull/55)), published after the owner's approval: a fix from the owner's first trial on an organisation's repository ([PR #54](https://github.com/swerepo/swerepo/pull/54)). Before the first commit, SWERepo uses the branch checked out as the default branch, not the name an empty repository on GitHub reports (`master`), and `check` says to commit before the first push.

**On `main`, not released yet** (version `0.6.0.dev0`): the working rules ask agents for a test with every change to behaviour ([PR #58](https://github.com/swerepo/swerepo/pull/58), ADR-20261213-ee68). This repository follows them since its own `swerepo update`. SeamSpec is at 0.1.3 here, and is the version `init` pins when none is installed (ADR-20261222-6753). The third trial's small findings are fixed (ADR-20261223-1f92).

**v0.6, Phase 13, is built** on `phase-13/design` and not merged: design rules for agents, service boundaries, an observability contract, and Helm charts checked in CI (the opt-in `deploy` component). Gemini's design review P13-D is closed (two rounds, 16 findings), and the owner accepted the design (ADR-20261223-8c26; Helm 4 by default) and approved four SeamSpec rules. Gemini's code review P13-F is closed too (three rounds, 10 findings, all fixed): [the review](reviews/phase-13.md). Next comes the pull request.

## Next

- **Later, from the organisation trial:** a setting for enterprises that allow only GitHub's own actions (`astral-sh/setup-uv` and `golangci/golangci-lint-action` are refused there), and checking that a code-owner team exists.
- **Dependabot:** [#56](https://github.com/swerepo/swerepo/pull/56) (`setup-uv`) and [#62](https://github.com/swerepo/swerepo/pull/62) (pytest-xdist, ruff and uv-build) are open. [#12](https://github.com/swerepo/swerepo/pull/12) was brought up to date with a merge commit that isn't Dependabot's, so its `governance` and `copilot-review` jobs no longer treat it as Dependabot's: it needs Dependabot to recreate it.
- **v0.6: Phase 13:** the pull request, a trial on GitHub (where the `charts` job downloads its tools for the first time), then the release; this repository's own `swerepo update` after it. **v0.7: Phase 14,** TypeScript and polyglot monorepos (the owner's order, spec §20). SeamSpec's place in Phases 12 and 13 follows SeamSpec's own support for monorepos with services, which the owner is building. SeamSpec's OpenSpec importer is under Later, with no phase (ADR-20261206-d2d7).
- **Owner:**
  - pin the repository on your profile;
  - delete the merged `phase-0/skeleton` branch on GitHub.
- **Notes for later phases:** strict mode running the locked rules twice with `ci` (v0.2, ADR-20261124-cd64 point 3).

## Phases

| Phase | Scope | Status |
|---|---|---|
| 0 | Skeleton, CI, ADRs, SeamSpec | done ([PR #1](https://github.com/swerepo/swerepo/pull/1), [review](reviews/phase-0.md)) |
| 1 | Detection, state file, rendering, fingerprints | done ([PR #2](https://github.com/swerepo/swerepo/pull/2), [review](reviews/phase-1.md)) |
| 2 | `check` | done ([PR #3](https://github.com/swerepo/swerepo/pull/3), [review](reviews/phase-2.md); Copilot fixes in [PR #4](https://github.com/swerepo/swerepo/pull/4)) |
| 3 | `init` for `docs` and `agents`; `progress`, `adr` | done ([PR #6](https://github.com/swerepo/swerepo/pull/6), [review](reviews/phase-3.md)); applied here (ADR-20261121-d0f5) |
| 4 | `ci` and `security` | done ([PR #8](https://github.com/swerepo/swerepo/pull/8), [review](reviews/phase-4.md)); applied here (ADR-20261123-d27b) |
| 5 | `github`; `threads` | done ([PR #10](https://github.com/swerepo/swerepo/pull/10), [review](reviews/phase-5.md)); applied here (ADR-20261123-e2f8) |
| 6 | `update`, merge, `diff`, `status` | done ([PR #18](https://github.com/swerepo/swerepo/pull/18), [review](reviews/phase-6.md)) |
| 7 | `seamspec` and the hygiene rule pack | done ([PR #20](https://github.com/swerepo/swerepo/pull/20), [review](reviews/phase-7.md)) |
| 8 | native `SPEC.md`; six components (no `openspec`, no `release`); this repository's release workflow and rules; dogfooding; `0.1.0` | released as 0.1.0 ([review](reviews/phase-8.md); design: [PR #21](https://github.com/swerepo/swerepo/pull/21); release: [PR #30](https://github.com/swerepo/swerepo/pull/30)) |
| | **v0.2** (ADR-20261203-5e26) | |
| 9 | Enterprise multi-branch governance: `develop` and `release` protected, `--protected-branches`, squash and merge commits; with the changes first planned as 0.1.1 | done ([PR #33](https://github.com/swerepo/swerepo/pull/33), [review](reviews/phase-9.md)); released as 0.2.0 |
| | **v0.3** (ADR-20261204-a8d1) | |
| 10 | Multi-service monorepos and federated ADRs: `adr new --scope`, two-tier ADRs and specs; with the trial findings (v0.3) | done ([PR #40](https://github.com/swerepo/swerepo/pull/40), [review](reviews/phase-10.md)); trial fixes in [PR #41](https://github.com/swerepo/swerepo/pull/41) and [PR #42](https://github.com/swerepo/swerepo/pull/42); released as 0.3.0 |
| | **v0.4** (ADR-20261204-a8d1, ADR-20261207-7a95) | |
| 11 | Broader Python and ergonomics for agents: rootless monorepo CI, Poetry, `requirements.txt`, `--typecheck`, `progress new`, changelog fragments, editor commands (no `--pr`) | done ([PR #46](https://github.com/swerepo/swerepo/pull/46), [review](reviews/phase-11.md)); released as 0.4.0 |
| | **v0.5** (spec §20) | |
| 12 | Go and Rust stacks, and starting a new project | done ([PR #51](https://github.com/swerepo/swerepo/pull/51), [review](reviews/phase-12.md)); trial fixes in [PR #52](https://github.com/swerepo/swerepo/pull/52) ([review](reviews/phase-12-trial.md)); released as 0.5.0 ([PR #53](https://github.com/swerepo/swerepo/pull/53)); 0.5.1 fix ([PR #54](https://github.com/swerepo/swerepo/pull/54)) |
| | **v0.6** (spec §20) | |
| 13 | Production-ready services, observability and modular design (DDD) | built, in review (ADR-20261223-8c26) |
| | **v0.7** (spec §20) | |
| 14 | TypeScript and polyglot monorepos | |
| | **Later** (spec §20) | |
| – | SeamSpec's OpenSpec importer, with no phase yet (ADR-20261206-d2d7) | |
