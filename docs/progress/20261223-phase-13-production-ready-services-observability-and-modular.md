# 2026-12-23 · Phase 13: production-ready services, observability and modular design

**Branch:** `phase-13/design`

## Done

- Phase 13 is designed and built (ADR-20261223-8c26). Gemini's design review P13-D is closed after two rounds (16 findings), and the owner accepted the design, with Helm 4 the default in CI.
- **Design rules** for agents, reviewers and new specs: reuse before adding, the domain apart from transport and storage, services only through their contracts.
- **Service boundaries:** `check` warns when one project uses another's code; `--shared` names the packages they may all use.
- **Observability** (`--observability`): a telemetry contract and a runbook from a trace ID to a tested fix.
- **The opt-in `deploy` component** (`--charts`): existing Helm charts adopted and never edited, a starter for a service without one, and a `charts` job in CI (`ci/workflow@7`). A chart that starts to keep state, or opts out of a check, needs an ADR. SWERepo never deploys.
- **Two hygiene rules,** `service-boundaries` and `charts`, and `hygiene/adr-index@3`.
- **SeamSpec,** approved by the owner: `inv_db08a94a` in place of `inv_4eaaa886`, and `inv_73907857`, `inv_7152ab34` and `inv_15cd3b49`. 40 rules are locked.
- **Trials** on a blank repository and on a copy of an established monorepo, with the real Helm, kubeconform and kube-linter. They led to clearer steps for a new chart, and older workflow templates now refuse charts instead of dropping them.
- Spec 0.33, README, changelog.
- **Gemini's code review P13-F,** round 1: six findings (one blocker), all fixed, each with a test. `--start` with `--shared` or `--charts` is checked fully before anything is written, and keeps the answers given in the terminal. The `charts` rule is proposed only where it passes, a workspace's manifest no longer counts as a project, and more ways of using another project's code are found. The repository's own shared packages need no ADR.
- **Round 2:** Gemini accepted all six and found three more, all fixed. Replacing a shared package by an outside one of the same name asks for an ADR even when its folder goes in the same change; Poetry 2 projects and shared packages with only a `setup.py` no longer ask for one wrongly.
- **Round 3:** Gemini accepted those and found the phase ready to merge. Its one suggestion is fixed too: a `requirements.txt` that takes a package from the shared folder on one platform and from an index on another asks for an ADR. The review is closed: [docs/reviews/phase-13.md](../reviews/phase-13.md).
- **Pull request #64:** CI on Linux found that `init` in a folder without git could start another branch than the one its workflow names, fixed. Copilot's first review had six comments, all fixed: the charts rule sees a loop that never runs or runs over nothing, a starter chart never goes into an existing one, recording a values file and editing an older kube-linter file count for the ADR rule, service names are unique as written, and two charts can each have a Helm repository. Its second review had three, fixed too: a chart in the way of a project `--start` or `add service` starts is refused before anything is written, `--start` runs `git init` on the recorded branch, and values taken off a chart leave the record.

## Next

- The pull request.
- A trial on GitHub before the release: the `charts` job downloads its tools there for the first time.
- After the release: this repository's own `swerepo update` (`agents/block@8`, `github/copilot-instructions@3`).
