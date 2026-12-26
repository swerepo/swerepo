---
id: ADR-20261223-8c26
title: "Phase 13: production-ready services, observability and modular design"
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-23
scopes: [swerepo/state.py, swerepo/standard.py, swerepo/init.py, swerepo/cli.py, swerepo/check.py, swerepo/ci.py, swerepo/rebuild.py, swerepo/prrules.py, swerepo/seamspec_component.py, swerepo/templates/]
invariants: [inv_db08a94a, inv_73907857, inv_7152ab34, inv_15cd3b49] # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261223-8c26: Phase 13: production-ready services, observability and modular design

## Context

Spec §20 puts Phase 13 in v0.6: modular design rules for agents and reviewers, observability with OpenTelemetry and a debugging guide, and an opt-in `deploy` component that makes CPU and memory limits, health probes and a non-root user a day-one check for Helm charts. The owner chose to ship all three together (2026-12-23).

ADR-20261124-152d fixes standard 1's six components and says a later one comes with its own ADR; this is that ADR for `deploy`. It also says SWERepo never sets up publishing. Deploying is the same kind of step, so the same limit applies.

The full design, with what was checked first (Helm, kubeconform and kube-linter's sources, OpenTelemetry's compliance matrix), is in `CODE_REVIEW.md` (review P13-D), archived to `docs/reviews/phase-13.md` when the phase ends.

## Decision

Accepted after Gemini's design review (P13-D, two rounds: P13-D01 to D16) and the owner's three choices, marked below.

1. **Design rules** in `agents/block@8`: 12 (reuse before adding, the simplest design that meets the spec), 13 (domain rules apart from transport and storage) and, with two or more projects, 14 (a service uses another only through its contract). `github/copilot-instructions@3` asks for the same in review. New spec starters gain the domain's terms and which data each service owns.
2. **Service boundaries** are read from what each language must declare: manifests in Python and Rust, imports in Go, where a `go.work` lets one module use another with nothing in its `go.mod`. `check` warns; `hygiene/service-boundaries@1` enforces it for a team that locks it. `--shared` lists a package that any service may use: a project like any other in CI, with no docs of its own and nothing to deploy.
3. **Observability** is opt-in (`--observability`), and offered in a terminal with service docs, yes by default **(the owner)**: a starter `docs/OBSERVABILITY.md` holding the repository's telemetry contract, and a fifth runbook, `docs/agents/debug-and-trace.md`. SWERepo adds no OpenTelemetry dependency.
4. **`deploy` is a seventh component, opt-in.** The default six stay the default, and a repository without it sees nothing new. `--charts <folder>[=cron],…` names what is deployed. An existing chart is recorded and never edited; a project without one gets a starter chart in `<service>/chart/`, following Kubernetes' "restricted" profile.
5. **One `charts` job** in `ci/workflow@7`, inside `ci-ok`, renders every chart with each of its values files and gives the result to `helm lint --strict`, `kubeconform` and `kube-linter`. The tools are downloaded at pinned versions and checked by SHA-256, with no third-party action.
   - **Helm 4 is the default, and `--helm 3` is there for teams whose deployment tool still renders with Helm 3 (the owner).** CI should render with the major version that deploys.
   - An adopted chart only warns until its `enforce = true` is recorded; a starter chart fails from the first day.
6. **A chart change needs an ADR when it adds stored state or opts out of a check (the owner)**, not for every CPU or memory change as §20 first said.
7. **SWERepo never deploys:** no workflow, command or template installs or upgrades a release, applies a manifest, or pushes an image or a chart.

**Alternatives considered:**
- **Helm in a release of its own.** The owner wants deployable services complete in one release.
- **Charts as an option of `ci`,** as `--typecheck` is. `deploy` owns files, state, `check` items, a pull-request rule and a hygiene rule; `ci` would grow a directory tree that isn't CI.
- **`swerepo check` running Helm and the chart tools.** Its result would depend on what is installed, and kubeconform calls the network. `check` says what it can tell without them.
- **`import-linter` for boundaries,** as §20 suggested. It covers only Python and needs every package importable in one environment.
- **`helm create` for the starter chart.** It overwrites files, and writes empty `resources`, an ingress and an autoscaler.
- **`azure/setup-helm`.** One more action to trust, refused by enterprises that allow only GitHub's own.
- **Scanning code for personal data in logs.** It would miss most cases and flag harmless ones; it is a rule, a review instruction and a line in the contract.

## Enforced Invariants

Approved by the owner in `seamspec review` (2026-12-23), after SeamSpec's reviewer had the first proposals strengthened:

- `inv_db08a94a`, in place of `inv_4eaaa886`: the six hygiene rules (it named four exactly);
- `inv_73907857`: nothing SWERepo ships or writes deploys;
- `inv_7152ab34`: a repository without `deploy` is unchanged by it;
- `inv_15cd3b49`: the `charts` job fails on an enforced chart without limits, probes or a non-root user.

## As built

What the build added to the design:

- `hygiene/adr-index@3`: a shared package has no ADRs of its own, and `@2` would ask it for an index.
- `pr.deploy.checks`: a change to `.github/swerepo/kube-linter.yaml` other than SWERepo's own is a finding of its own, since the file covers every chart, and needs an ADR at the root.
- The starter charts came with the `deploy` component (step 4) and the `charts` job after them (step 5).
- A dependency repository named by an alias, or that isn't `https://`, is reported instead of fetched.
- The repository's own shared packages are left out of the new-dependency rule (`pr.dependencies`), as Rust's `path`-only entries already were: rule 14 sends shared code there, and the ADR is for what comes from outside. In Python only where the manifest's sources lead into the shared folder, so a package of the same name from an index still needs one (code review P13-F). What was shared then is read from the merge base's own `.swerepo.toml` and files, so retiring a shared package for an outside one of the same name is seen (P13-F07).
- `swerepo/chartrule.py` holds the charts rule's reading, and `hygiene/charts@1` a copy of it, as `boundaries.py` and `hygiene/service-boundaries@1` do: SWERepo proposes the rule only where that reading passes (P13-F02).
- The charts rule also reads what each line of the job's script is inside of (a condition, a loop, a function, quoted text), since the same lines inside `if false` check nothing (Copilot on PR #64). It is a guard against a check lost by accident or shortcut, not a shell: a script written to deceive it still needs a reviewer.
- `OTEL_SERVICE_NAME`s are unique as written, not only as paths: `services/foo-bar` and `a/foo/bar` get a longer name each, and two whole paths that read the same a number (Copilot on PR #64).
- After the owner's walkthrough (2026-12-25): the question says what each kind means, and its default follows the folder's name, never more than a suggestion; Helm missing on a machine is no longer a warning; a chart without a `values.yaml` is no failure of `check`; and a file rewritten because of what was asked says when a newer template's text comes with it.
- After Gemini's review of what followed (P13-R):
  - The charts rule reads each line without its comment and allows a helper's own `local` variables. It refuses a failure swallowed before it is reported (`|| true || report`), an `if:` that may leave the step out, a `continue-on-error` other than `false`, and a result changed in arithmetic. A pipe is fine under `set -o pipefail`, but not around `report`, whose result a pipe's own shell loses. kube-linter's line may leave out nothing but a scheduled job's probes. What a line prints is no change.
  - A chart split from a shared one that is still deployed is compared with nothing, so its stored state needs an ADR. A service renamed with its chart needs none: a file that kept state is at the same place in the new chart, half the shorter one's lines the same. What the retired charts it may have been held, taken together and given out as well as it can be, accounts for as much in the charts after them and no more, so one volume that becomes two needs an ADR. A values file outside it counts for every chart that uses it.
  - What would refuse a starter chart is said before any starter runs for every project in `--charts`, the recorded projects counted.

## Consequences

- A service can be shown to be ready for Kubernetes before its first deployment, and stays so on every pull request.
- Three more tools to keep pinned (`helm`, `kubeconform`, `kube-linter`) and Kubernetes' schemas with them.
- Existing repositories get rules 12 and 13 through `swerepo update`; monorepos also get rule 14 and may see a new warning about boundaries, never a failure.
- What the boundary check can't see, a shared table or a call to an internal endpoint, stays with rule 14 and review.
