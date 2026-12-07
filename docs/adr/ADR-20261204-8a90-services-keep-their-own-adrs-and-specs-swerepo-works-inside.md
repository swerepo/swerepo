---
id: ADR-20261204-8a90
title: "Services keep their own ADRs and specs; SWERepo works inside an organisation's rules"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-04
scopes: ["swerepo/adr.py", "swerepo/cli.py", "swerepo/init.py", "swerepo/check.py", "swerepo/github.py", "swerepo/reminder.py", "swerepo/prrules.py", "swerepo/templates/"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261204-8a90: Services keep their own ADRs and specs; SWERepo works inside an organisation's rules

## Context

v0.3 is Phase 10 and twelve findings from the owner's trials of 0.2.0 (ADR-20261204-a8d1). The design, with the options weighed and what was verified on GitHub, is review P10-D in `CODE_REVIEW.md` (moved to `docs/reviews/phase-10.md` when the phase closes).

Two kinds of larger setups don't fit 0.2.0 well:
- **A monorepo with several services:** one ADR folder and one spec serve every service, so teams share one index and one spec; Dependabot watches only the root, and a new dependency in a service needs no ADR.
- **A repository in an organisation:** the organisation sets its own rules and security settings, people may lack admin rights, `gh` may need single sign-on, and Copilot may be billed to each person. 0.2.0 reports these as raw GitHub errors, can't see the organisation's rules, and with Copilot required blocks every pull request whose author has no Copilot credits left.

## Decision

Accepted by the owner on 2026-12-05, after three design rounds (P10-D01 to P10-D14 in review P10-D).

1. **Services keep their own ADRs and specs, opt-in** (`--service-docs`, `[projects] service_docs`): each listed project gets `docs/adr/` with its own index and a `SPEC.md`; the root keeps what spans services (`docs/spec-system@1`) and the one progress folder. `swerepo adr new --scope <project>` and `adr index` work per service, and `check` covers each.
2. **Every listed project is covered** by Dependabot (`directories:`, per ecosystem, `/` only where the root has that ecosystem's files; with no listed projects it writes what 0.2.0 writes) and by the pull-request rule on new dependencies (each project on its own: an ADR at the root, or in the project's own folder while service docs are on).
3. **SeamSpec stays one setup per repository** until SeamSpec has per-folder runners.
4. **GitHub's refusals are explained in one place** (`github.explain`): GitHub Free, single sign-on, missing admin rights, an organisation's enforced setting, each with the next step. Not being an admin is a warning before asking, not a block, since an organisation's custom role can edit rules; the first refusal stops further writes. A run that was asked to apply and was refused still shows what it did apply, the refusal explained and "What's left", and exits 1 ("Nothing applied: <cause>" only when nothing at all was applied), never "Nothing to do."; `--yes` alone, `--dry-run` and waiting rulesets still exit 0. Each GitHub setting is sent when its question is answered, so no more questions follow a refusal.
5. **The organisation's rules are read and shown, never managed:** a ruleset that would leave a branch with no merge method is refused before asking (an organisation rule without `allowed_merge_methods` allows all three); CodeQL's default setup is offered, after its own yes, where a rule requires CodeQL code scanning, no workflow runs `codeql-action`, and default setup isn't configured.
6. **Copilot's review has three settings:** `required` (0.2.0's yes), `advisory` (no rule; CI waits only while a review of the latest commit is coming and never fails for a missing one; resolved threads stay required), `off`. Recorded as `[github] copilot_review` (true or false, as in 0.2.0) plus `copilot_advisory` (recorded in a file's inputs only when on, with new builders `github/ruleset@3` and `github/ruleset-release@2`, so earlier renders never change); the question stays "Copilot reviews pull requests here? [Y/n]", and a yes takes the detected kind (the owner's answer, 2026-12-05): `required` on an active `copilot_code_review` rule, a `200` from `copilot/code-review/settings`, or when GitHub couldn't be read; `advisory` when recent pull requests were read, Copilot reviewed one and nothing requires it; the default is no when none showed Copilot.
7. **The setup flow's steps** say how to merge (Squash and merge, then Create a merge commit into `release`) and give the whole command after each merge; `check` treats the release ruleset waiting for its first merge as a warning.
8. **CI in a monorepo still needs a root Python project in 0.3.0** (P10-D12, the owner's answer, option B): `swerepo-ci.yml` expects a root `pyproject.toml`, and the plan says so when there is none. Service docs, `adr new --scope`, Dependabot and the new-dependency rule work without one. Monorepo CI without a root `pyproject.toml` is v0.4, Phase 11 (spec §11, §20), because the settings block, the agents' commands, `CONTRIBUTING.md` and `hygiene-ci-tests` all expect a root project too.

**Alternatives considered:** in the design review (P10-D): every listed project getting its own docs by default; changing the Copilot job to read the pull request's base; offering CodeQL on every public repository; keeping two Copilot answers and telling organisations to answer no; recording Copilot as one three-valued string (round 1: it changes 0.2.0's records and needs an option with an optional value); refusing to apply when `permissions.admin` is false (round 1: custom roles); CI without root jobs for a monorepo with no root project in 0.3.0 (round 3, option A: it changes more than CI).

## Enforced Invariants

To be proposed with the build: the service-docs behaviour (tested on temporary monorepos; target repositories get it through `seamspec/hygiene-adr-index@2`, which replaces `@1` under the same name, so `inv_4eaaa886` is unchanged), and the `advisory` Copilot job. `inv_ebe83d45` is to be superseded to add CodeQL's default setup to the writes made only after a yes, the new reads, and the refusal cases; its existing cases stay. `inv_e2e894f0` is unchanged: the advisory job is its own fragment and adds no `env:` key.

## Consequences

- Repositories without `--service-docs`, outside an organisation, with Copilot `required` or `off`, behave as in 0.2.0, apart from the setup flow's wording.
- New template versions (agents block and runbooks, Dependabot, the CI workflow and its Copilot jobs as `ci/workflow@4`, `docs/spec-system@1`) reach existing repositories through `swerepo update`. `CONTRIBUTING.md` is a starter file: new setups get its "After cloning" section, and existing repositories add it by hand (the changelog says what).
- `init` and `check` read `rules/branches/<branch>` once per protected branch (cached) and, where a rule requires code scanning, CodeQL's setup; a failed read means "couldn't tell", never an abort.
