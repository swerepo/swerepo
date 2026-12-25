# Code Review · Phase 13: production-ready services, observability and modular design (reviews P13-D and P13-F)

SWERepo 0.6.0 is Phase 13 (spec §20): rules that keep services modular, a telemetry contract with a debugging runbook, and Helm charts checked from the first day. This round designs the changes before any code.

**Status:** closed · **Rounds:** design closed after two rounds (P13-D01 to D16; Gemini: ready to build); the owner accepted it with the three proposed choices (2026-12-23); built (see Developer summary (implementation) at the end); code review P13-F closed after three rounds (P13-F01 to F10: nine accepted, F10 a suggestion fixed after the verdict; Gemini: ready to merge) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P13-D<nn>` (design) and later `P13-F<nn>` (implementation); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-13/design`. Design ADR: ADR-20261223-8c26 (ACCEPTED).

Points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

## Developer summary (design round, before code)

### What 0.6.0 holds

All three parts of §20's Phase 13 ship together **(decided, 2026-12-23)**.

| # | Change | Component | Who gets it |
|---|---|---|---|
| A | **Design rules** for agents and reviewers | `agents`, `github`, `docs` | every repository, through `update` |
| B | **Service boundaries** checked from manifests and Go imports | `docs`, `seamspec` | repositories with two or more projects |
| C | **Observability:** a telemetry contract and a debugging runbook | `docs`, `agents` | opt-in, offered with service docs |
| D | **Helm charts** and their checks in CI | `deploy`, new | opt-in |
| E | **Smaller items:** `add service`, commands, the state file | several | follows from A to D |

Already on `main` and released with 0.6.0: the test rule (ADR-20261213-ee68), SeamSpec 0.1.3 as the default (ADR-20261222-6753) and the third trial's fixes (ADR-20261223-1f92).

### What stays true

1. **SWERepo never deploys.** No workflow, command or template runs `helm install`, `helm upgrade` or `kubectl apply`, or pushes an image or a chart. It checks what the team's own deployment tool will use, as it never publishes a package (ADR-20261124-152d point 4).
2. **SWERepo never adds a runtime dependency.** The OpenTelemetry libraries are the team's choice, with an ADR (§6.6 rule 4).
3. **No new Python dependency for SWERepo.** It has no YAML parser, and Helm templates aren't YAML until Helm renders them. So the tools that understand charts read them, in CI, and `swerepo check` reports only what it can tell for certain without them.
4. **An existing chart is never edited**, and its checks warn before they block (§10's principle).

### Checked before designing (2026-12-23)

| What | Answer | Source |
|---|---|---|
| Helm's current versions | 4.3.3 and 3.22.2, both 2026-12-06 | Helm's releases |
| Helm 3's announced support | bug fixes until 2026-07-08, security fixes until 2026-11-11; 3.22.2 is a security release after that date | helm.sh's Helm 4 announcement; the 3.22.2 notes |
| On GitHub's `ubuntu-24.04` image | Helm 3.22.1 and kubectl 1.37.3; not kubeconform or kube-linter | `actions/runner-images` |
| `helm lint --strict`, `helm template --kube-version` | both exist; `template` does none of the server-side checks | Helm's command pages |
| `helm create` | overwrites files already there | Helm's command page |
| kubeconform 0.8.0 | validates against JSON schemas downloaded at run time, by default from a third-party repository's `master` branch | its README |
| kube-linter 0.8.3 | reads a chart folder with its `values.yaml` only, or rendered YAML from stdin (`-`). Its probe checks cover `Job` and `CronJob` too, and `exclude` wins over `include`. By default its CPU check looks only at requests and its memory check only at limits, and its two probe checks are off. `requirementsType: any` covers both requests and limits | its generated check and template pages; its source at v0.8.3 |
| `helm lint` and the chart's folder name | no rule compares them, in 3.22.2 or 4.3.3; Helm's guide names the folder after the chart as a convention | both versions' `lint/rules/chartfile.go` |
| Turning exporters off | `OTEL_SDK_DISABLED`: Python, not Go or Rust. `OTEL_TRACES_EXPORTER=none`: Python, and Go only through its `autoexport` package; not Rust | OpenTelemetry's compliance matrix; the SDKs' source |
| Go services joined by a `go.work` | one imports another with nothing in its `go.mod`, and its tests pass | run here, Go 1.27.4 |
| OpenTelemetry's status | traces, metrics, logs: Go stable, stable, stable; Python stable, stable, development; Rust beta, stable, stable | opentelemetry.io's language table |
| `OTEL_SERVICE_NAME`, `OTEL_PROPAGATORS` | standard variables; `tracecontext,baggage` is the default propagator | the SDK specification |

**Not verified, because none of the three tools is installed here.** The build checks each before relying on it:
- `helm lint --strict` on `services/api/chart` with `name: api` (the source has no rule against it);
- each tool's exit code, and the pipeline from `helm template` into the other two;
- the starter charts rendered by Helm 3 and Helm 4.

---

### Change A: design rules

The rules say what to do, not the names of principles: "SOLID" tells an agent nothing it can act on.

1. **`agents/block@8`** adds two rules at the end, so the existing numbers stay (the ADRs, runbooks and spec cite them):
   - **12.** "Before adding a helper, a type or a dependency, search this repository for one that does the job, and use or extend it. Choose the simplest design that meets the spec: no option, layer or interface for a need nobody has yet."
   - **13.** "Keep the domain's rules (what the spec describes) apart from transport and storage: HTTP handlers, queue consumers, database queries and file writes call the domain code, never the reverse."
   - With two or more projects, **14.** "A service uses another only through its contract in `<root spec>`: never its code, its tables or its internal endpoints. What several services need goes in a shared package." `<root spec>` is the recorded spec, with or without service docs.
   - The block's template goes from 23 lines to 26 at most (the target is under 40 for the rendered block, §19.9).
2. **`github/copilot-instructions@3`** adds to "Do comment on": a helper or type that repeats one already here (name the existing one); a domain rule placed inside a request handler or a query; with several projects, one service reaching into another's code or tables; an error caught and dropped; personal data or a secret written to a log; with `deploy`, a chart value that turns on storage without an ADR.
3. **Spec starters:** `docs/spec@2` gains "Domain terms" (each word the domain uses, with one meaning, used the same in code). `docs/spec-system@2` gains "Shared terms", and its Services section asks which data each service owns. Starters are written once, so existing specs don't change.
4. **Existing code isn't judged.** The rules apply to what a change adds. Nothing asks a team to restructure.

### Change B: service boundaries

Part of rule 14 can be checked for certain. In CI each project is installed and tested on its own, so code it uses from another has to be declared somewhere SWERepo can read: a manifest in Python and Rust, an import in Go. On whenever the repository has two or more projects, with or without service docs: the listed ones, and the root when it holds one.

1. **What counts as crossing:** a project that uses another project of the repository:
   - **Python:** any dependency table (`[project]`, optional, groups, Poetry's) or `requirements*.txt` line that names another project by path or `file:` URL, or by package name when a uv source maps that name to it (the project's own `[tool.uv.sources]` or the workspace root's). Also a pytest `pythonpath` entry that lands in another project.
   - **Go:** an `import` of another project's module path in any `.go` file (outside `vendor/` and `testdata/`). Imports are literal strings at the top of a file, and a root `go.work` makes `go.mod` alone unreliable.
   - **Rust:** a `path` dependency, inherited ones included, read as `detect._path_dependencies` does already.
2. **Shared packages are allowed:** `--shared packages/common` lists the project and records it in `[projects] shared`, a subset of `listed`. A dependency on a shared project is fine; a shared project that depends on a service is a crossing. A shared project has its CI jobs, Dependabot entry, commands and dependency rule like any other; it gets no `SPEC.md`, ADR folder or progress of its own, and counts as not deployed unless `--charts` names it.
3. **`check`** reports `docs.boundaries.<project>`: a warning, never failing, that names both projects and the two ways out: move what they share into a shared package, or record the project with `--shared`.
4. **`hygiene/service-boundaries@1`**, a SeamSpec rule for teams that want it enforced. It uses only the standard library and pytest (`inv_4eaaa886`). SWERepo proposes it only when `check` finds no crossing, so it never starts out failing.
5. **What it can't see,** and the docs say so: a shared database table, or a call to an internal endpoint. Those stay with rule 14 and Copilot.
6. **`import-linter`, named in §20, isn't used.** It needs every package importable in one environment and covers only Python. A team can still add it for layers inside one service.

### Change C: observability

1. **Opt-in, recorded** as `[docs] observability`: `--observability` / `--no-observability`. In a terminal it is asked once, when service docs are on or being turned on, default yes; `--yes` leaves it off without the flag. A repository with one service can turn it on too. `check` never asks for it.
2. **`docs/OBSERVABILITY.md`** (`docs/observability@1`), a starter and the team's from then on. One file at the root, since a trace crosses services. It holds the repository's own contract, with blanks to fill in:
   - **Setup:** where the one setup module lives per language, and that nothing else configures the SDK. A short table for the stacks present only (Python, Go, Rust), with each signal's status and links. No versions, which would go stale.
   - **Names:** `OTEL_SERVICE_NAME` is the last part of the service's folder (`api`), the parent added when two deployed services share it (`admin-api`), and the repository's name for the root. The chart uses the same name (Change D).
   - **No endpoint, no exporter:** the setup module adds an exporter only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Otherwise most setups keep trying `localhost`, and no variable turns that off in all three languages. Trace IDs still reach the logs.
   - **Propagation:** W3C `traceparent` over HTTP; the same header in a message's metadata for queues; a scheduled job starts a new trace and links to what triggered it.
   - **Required attributes** on spans and logs, and `trace_id` in every log line.
   - **Never in telemetry:** passwords, tokens, personal data, whole request bodies. An internal ID instead of an email address (§6.4).
   - **Errors:** recorded on the span and raised or handled, never dropped.
   - **Where to look:** the backend and its queries for local, staging and production. The team fills this in.
3. **`docs/agents/debug-and-trace.md`**, a fifth runbook, written only with observability on:
   1. Get the trace ID, from the log line, the response header or the report.
   2. Find the first span that failed or is missing. That names the service and the boundary.
   3. Compare what crossed that boundary with its contract in the spec.
   4. Reproduce it with the smallest failing test, in the service at fault.
   5. Fix the cause. Never catch the error to make it quiet, and never retry to hide it.
   6. Keep the test. If the behaviour is one to protect, propose a SeamSpec rule.
   7. If the trace couldn't answer the question, add the missing span or attribute in the same pull request.
4. **In the code:** `standard.RUNBOOKS` becomes `standard.runbooks(observability)`, for `init`, `check` and the editor commands (with its own entry in `COMMAND_DESCRIPTIONS`), and the block's Runbooks line lists what is there. Changing the answer refreshes `agents` in the same run when it is set up, even with `--only docs`, as `--protected-branches` does. `--no-observability` deletes nothing: both files stay as the team's, and `check` stops asking for them.
5. **Swallowed errors:** golangci-lint's defaults (`errcheck`) and `clippy -D warnings` already report dropped errors in Go and Rust. For a Python project **SWERepo starts** (`--start`, `add service`), `ci/ruff@2` adds `extend-select = ["S110", "S112"]` (`try`/`except` with only `pass` or `continue`), which keeps ruff's defaults. It is an input recorded for that block, so `update` never adds it to an existing project.
6. **Personal data in logs isn't scanned for.** A pattern search over logging calls would miss most cases and flag harmless ones. It is a rule, a Copilot instruction and a line in the contract.

### Change D: the `deploy` component

1. **A seventh component, opt-in.** ADR-20261124-152d allows a later one with its own ADR.
   - `COMPONENTS` gains `deploy`; `DEFAULT_COMPONENTS` stays the six. `init` without `--only` then uses the default six and what's recorded, where today it uses all of `COMPONENTS` (`swerepo/init.py:418`). `run_check` says "not chosen" only for the default six.
   - `--deploy`, `--no-deploy` and `--only deploy` select the component, as for every other one.
   - Standard 1 stays: a repository without `deploy` sees no new file, question or finding, not even "not chosen".
   - An older SWERepo already refuses to rewrite a state file from a newer one (`inv_71e4b33d`).
2. **Choosing what is deployed:**
   - `--charts services/api,services/nightly=cron`: folders, each with a kind, `service` (the default) or `cron`; `.` is the root, here and in `[deploy]`, where the state file must accept it as a project's name. It turns `deploy` on. A chart with both a service and a scheduled job is a `service`.
   - In a terminal, `swerepo init --only deploy` asks for each project, the root's included: a service, a scheduled job, or not deployed. The start menu asks "Deploy them with Helm?" after a monorepo's services, default no.
   - The rest are recorded in `[deploy] not_deployed`, so a project added later shows in `check` until someone says which it is.
   - It needs the `ci` component, where the charts are checked: chosen in this run or recorded. Without it, or with `--no-ci`, wrong usage (exit 2).
   - `init` or `update` of `deploy` alone brings `ci` along for the `charts` job only, without `ci`'s other updates, as `github` does for the Copilot wait. It also refreshes the commands in `AGENTS.md`; a block the team edited is left, with a note.
3. **Finding existing charts:** a `Chart.yaml` that isn't a library chart or another chart's dependency, matched to a project by its folder (`<service>/chart/`, `charts/<service>/`, `deploy/helm/<service>/`). For the root: `chart/`, `deploy/helm/`, `charts/<repository>/` and `deploy/helm/<repository>/`, or the only chart when the root is the only project. One chart may serve several projects. Its folder's name doesn't have to match the chart's. Values files kept elsewhere are recorded as `values = ["deploy/env/prod.yaml"]`. The chart's path and each values file must stay inside the repository, links followed, and use only names safe to write into a workflow. The plan mentions `--helm 3`. No match or several: asked in a terminal; without one, named with the line to record.
4. **The starter chart,** where a deployed project has none: `<service>/chart/`, so it moves with the service and has its code owner. Written from SWERepo's templates, so Helm isn't needed (`helm create` would bring empty `resources`, an ingress and an autoscaler nobody asked for).
   - Files: `Chart.yaml` (`apiVersion: v2`, which Helm 3 and 4 both read), `values.yaml`, `templates/deployment.yaml` and `templates/service.yaml`, or `templates/cronjob.yaml`.
   - Starting values, each marked "measure, then change":

     ```yaml
     image: {repository: registry.example.com/api, tag: "0.1.0"}   # change me
     port: 8080
     resources:
       requests: {cpu: 100m, memory: 128Mi}
       limits: {cpu: 500m, memory: 256Mi}
     tmp: {sizeLimit: 64Mi}
     probes:                                    # or exec: [command, …] for a worker with no port
       liveness: {path: /healthz}               # is the process stuck? never checks a dependency
       readiness: {path: /readyz}               # can it take traffic now?
     otel:
       serviceName: api
       endpoint: ""                             # OTLP endpoint; empty: nothing is exported
     ```
   - The placeholder image is on a reserved domain, so the chart passes its checks on the first day and can never pull a stranger's image.
   - The pod follows Kubernetes' "restricted" profile. On the pod: `runAsNonRoot`, `runAsUser`, `runAsGroup` and `fsGroup` 65532, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`. On the container: `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, all capabilities dropped. `/tmp` is an `emptyDir` with the size limit.
   - `cronjob.yaml` sets `restartPolicy: OnFailure` and `concurrencyPolicy: Forbid`, and has no probes.
   - `OTEL_SERVICE_NAME` is always set. With an endpoint, so is `OTEL_EXPORTER_OTLP_ENDPOINT`; without one, `OTEL_TRACES_EXPORTER`, `OTEL_METRICS_EXPORTER` and `OTEL_LOGS_EXPORTER` are `none`, and the contract's rule covers the SDKs that ignore them (Change C).
   - A queue worker is a `service` with `service.enabled: false`: no Service, and `exec` probes when it has no port.
   - "What's left" says what the person must supply: the image, the port and the two health paths. SWERepo writes no Dockerfile and builds no image.
5. **The `charts` job** in `swerepo-ci.yml`, one job for every recorded chart, inside `ci-ok`. For each chart, with `values.yaml` alone and then with each `values-*.yaml` or recorded values file on top:
   1. `helm lint --strict`, with the same values;
   2. `helm template`, rendered once and given to both tools below, so every environment's values are checked;
   3. `kubeconform -strict -ignore-missing-schemas`, which catches a misspelled or misplaced field. A resource it skipped (read from `-verbose -output json`) fails when its API group is one of Kubernetes' own, since that is a misspelled kind: a group without a dot (`apps`, `batch`), or one on a fixed list of the built-in `.k8s.io` groups (`networking.k8s.io`, `rbac.authorization.k8s.io` and so on). Any other group is a custom resource, and passes;
   4. `kube-linter lint --fail-if-no-objects-found -`, with SWERepo's `.github/swerepo/kube-linter.yaml`: `doNotAutoAddDefaults: true`, then CPU and memory requests **and** limits (two custom checks, since the defaults see half), both probes and non-root. A `cron` chart is run with both probe checks excluded.
   - It runs every chart before failing, so one run shows every problem.
   - A chart whose `Chart.yaml` lists dependencies missing from its `charts/` gets `helm dependency build` first. With a `Chart.lock`, Helm refuses `https://` repositories it hasn't been told about, so the job first adds each one the lock names, to a temporary Helm configuration. A repository that needs a login, or is named by an alias (`@name`), can't be reached; the job says so.
   - **No third-party action.** The three binaries are downloaded from their projects, with retries, at pinned versions for the runner's processor (`amd64` or `arm64`) and checked against pinned SHA-256 sums, so an enterprise that allows only GitHub's own actions can run it. kubeconform's schemas come from a pinned commit, not `master`.
   - The versions sit in `[tools]` and `update` moves them, as for ruff.
   - It comes with `ci/workflow@7`, used only when there are charts, so a repository without `deploy` keeps the workflow it has. The charts, their kinds, values files, enforcement and the tools' pins are recorded with the workflow, so `update` and `diff` can rebuild and merge it. The job runs on every event, so `ci-ok`'s script doesn't change; only its `needs` does.
   - An exception is kube-linter's own annotation on the object (`ignore-check.kube-linter.io/<check>`), with a reason, such as a migration `Job` without probes. It's visible in the diff.
6. **Existing charts warn first,** chart by chart: an adopted chart is recorded with `enforce = false`, and the job reports its problems as warnings and passes. A starter chart enforces from the start, also beside adopted ones. To enforce, record `enforce = true` and run `swerepo update --only deploy`, as a gradual lint becomes strict; no extra flag.
7. **`swerepo check`** (`deploy` group):

   | Item | Finds |
   |---|---|
   | `deploy.chart.<project>` | a deployed project without its `Chart.yaml` or `values.yaml` |
   | `deploy.undecided` | a project, the root's included, neither deployed, shared nor recorded as not deployed (warning) |
   | `deploy.job` | the `charts` job missing, or not among `ci-ok`'s needs |
   | `deploy.enforce` | charts whose checks still only warn (warning) |

   It doesn't judge a chart's content: that is the job's work, and the commands to run it locally are in `AGENTS.md`. This is narrower than §20's "a Day-1 check in `swerepo check`" (question 3).
8. **The pull-request rule** (`pr.deploy.<project>`, §6.5): a change that adds state needs an ADR. It compares the chart at the merge base with the chart now, comments left out:
   - in templates, a new `PersistentVolumeClaim`, `StatefulSet` or `volumeClaimTemplates`;
   - in values files, an `enabled: true` that is new under a key named `persistence`, found by its indentation.
   - The root's ADR folder satisfies any chart; a service's own folder satisfies a chart only that service uses, while service docs are on, as for dependencies.
   - It can't see state turned on by a value with another name. Copilot's instructions cover that.
   - Opting out of a check needs one too: a new `ignore-check.kube-linter.io` annotation, or a change to `.github/swerepo/kube-linter.yaml` other than `swerepo update`'s (owner choice 2).
   - §20 also asks for an ADR on every resource change. I propose not to: tuning a memory limit after measuring it is routine, and removing one already fails the job.
9. **`hygiene/charts@1`,** the SeamSpec rule, proposed once every chart enforces:
   - every project, the root's included, is in `[deploy.charts]`, shared or recorded as not deployed, and no chart has `enforce = false`;
   - the `charts` job covers every recorded chart with `helm lint --strict`, `kubeconform -strict` and kube-linter, isn't masked or allowed to fail (read as `hygiene/ci-tests@3` reads the test jobs), and is in `ci-ok`'s needs;
   - the kube-linter file defines every required check, with no `exclude` and no `ignorePaths`.
   - It guards the check rather than rendering charts itself, because a hygiene rule can't rely on Helm being installed.

### Change E: smaller items

1. **`swerepo add service`** with `deploy` recorded: asks service, scheduled job or not deployed; `--chart service|cron|none` without a terminal, and with neither, it is left undecided and named in "What's left".
2. **`AGENTS.md`'s commands** list each chart's `helm lint --strict` and `kube-linter` lines. `check` warns when a tool isn't installed, never failing, as for Go's and Rust's.
3. **`.swerepo.toml`:**

   ```toml
   [projects]
   listed = ["packages/common", "services/api", "services/nightly"]
   shared = ["packages/common"]

   [docs]
   observability = true

   [deploy]
   not_deployed = []

   [deploy.charts."services/api"]
   path = "services/api/chart"
   kind = "service"
   enforce = true
   ```

### End to end: two services and a shared package

`services/api` (Python) and `services/nightly` (Go) are listed, with `packages/common` (Python), which `api` uses. Service docs are on.

1. `swerepo init --shared packages/common --observability --charts services/api,services/nightly=cron`.
2. `AGENTS.md` has rules 12 to 14 and the fifth runbook; `docs/OBSERVABILITY.md` has Python's and Go's rows.
3. `services/api/chart/` has a Deployment and a Service; `services/nightly/chart/` has a CronJob; `packages/common` is shared, so nobody is asked about it.
4. The `charts` job checks both charts; `ci-ok` waits for it.
5. A pull request that makes a second Python service depend on `api`'s code gets a `docs.boundaries` warning, and fails if the team locked the hygiene rule.
6. One that deletes `limits` from `api`'s values fails `charts`. One that adds a `PersistentVolumeClaim` needs an ADR.

### Locked rules this touches

| Rule | How |
|---|---|
| `inv_7bc9c95a` (released templates never change) | new versions only, `ci/workflow@7` among them, rebuilt from its recorded inputs; `tests/released/0.6.0.json` adds a repository with observability and charts |
| `inv_b55c3d80` (`ci-ok` waits for every job) | holds: `charts` joins the needs. The build runs its script with the job failing and cancelled |
| `inv_294c48c9` (`check` never writes) | holds: `check` runs no chart tool. Its six default components stay the default |
| `inv_1002d669`, `inv_4a53ca43` (dry runs write nothing; a second run has nothing to do) | hold for the new files and answers |
| `inv_9744d166` (`init` edits no file it didn't write) | holds: an adopted chart is only recorded |
| `inv_d60c0b08` (uv the only installer, for Python) | unchanged: the chart tools are downloaded binaries, not packages |
| `inv_4eaaa886` (hygiene tests use the standard library and pytest) | **must be superseded:** its test names the four rules exactly. The replacement checks every rule in `HYGIENE`, runs the four on a default repository, and the two new ones on one with services and charts. The owner approves it in `seamspec review` before step 6 is committed |
| `inv_a3c73b26` (no publishing footprint) | holds. The build proposes its counterpart: no shipped template or command deploys |

### Not in this phase

- **Dockerfiles, image builds and deployments.** What SWERepo doesn't do for packages, it doesn't do for services.
- **Kustomize and plain manifests.** §20 asks for Helm; the plan names other manifests it finds and leaves them.
- **SeamSpec rules per service.** They wait for SeamSpec's own support, which the owner is building; 0.1.3 is its latest release. Everything here uses one setup at the root.
- **CI jobs only for the services a pull request touches** (an idea from the Phase 12 trials). Useful, and separate from these three parts.
- **`setup-uv` and golangci-lint's action,** which some enterprises refuse. The `charts` job doesn't add to that problem; the fix stays under "Later" in `docs/PROGRESS.md`.

### Build order

Each step ends with its tests, the full suite and a commit: **1** Change A; **2** Change B; **3** Change C; **4** the `deploy` component with adoption and `check`; **5** the starter charts and the `charts` job, after checking the "not verified" list; **6** the pull-request rule, `add service`, and both hygiene rules with the supersede of `inv_4eaaa886`; **7** the spec, a trial on a blank and an established repository, and the code review P13-F.

### Questions for the reviewer

1. **A component or flags?** Is `deploy` right as a seventh component, or should charts be an option of `ci`, as `--typecheck` is?
2. **Two chart tools or one?** kubeconform finds misspelled fields and kube-linter finds missing ones. Is the second download worth it, or is `helm lint --strict` with kube-linter enough?
3. **`check` doesn't judge chart content** (D.7). Is that acceptable, or should it run the tools when they are installed?
4. **Boundaries from manifests only** (B): is there a way for one service to use another's code in CI without declaring it, in any of the three languages? A uv workspace, whose members share one environment, is the case I'm least sure of.
5. **Are rules 12 to 14 concrete enough** for an agent to follow and a reviewer to cite? Would you cut or merge any?
6. **CPU limits:** §20 asks for them, and a limit slows a service down when it reaches it. Keep 500m as the starter, or make only the CPU limit optional?
7. **Is one `charts` job right,** or one per service, as the test jobs are?
8. **Anything in §20's Phase 13 this design misses?**

### Owner choices

**(decided, 2026-12-23)** All three as proposed: Helm 4 is the default.

1. **Helm 4 or Helm 3 in CI?** Proposed: Helm 4, since Helm 3's announced support ended on 2026-11-11, with `--helm 3` for teams whose deployment tool still renders with Helm 3. CI should render with the major version that deploys.
2. **When does a chart change need an ADR?** Proposed after round 1: when it adds state, or when it opts out of a check (a new `ignore-check.kube-linter.io` annotation, or a change to `.github/swerepo/kube-linter.yaml`). §20 also asks for one on every resource change.
3. **Observability offered with service docs, default yes** (proposed), or only with its flag?

---

## Reviewer findings (design round 1)

### What was checked and what wasn't

- **Checked against the repository and code:** `SWEREPO-SPEC.md` (§6.5–§6.8, §7, §10, §11, §12, §13, §19.9, §20), `ADR-20261119-9f87`, `ADR-20261124-152d`, `ADR-20261213-ee68`, every relevant module in `swerepo/` (`standard.py`, `state.py`, `init.py`, `cli.py`, `check.py`, `ci.py`, `detect.py`, `prrules.py`, `seamspec_component.py`, `start.py`), the latest templates under `swerepo/templates/`, and all 37 locked SeamSpec rules under `.seamspec/`.
- **Checked live on this machine:** Go 1.27 (`go.work` cross-module import behaviour without `go.mod` `require`/`replace`, reproduced in a scratch folder) and `uv` (`ci.install_command` and `uv sync` workspace isolation flags).
- **Checked against official documentation (not installed locally):** `helm`, `kubeconform` and `kube-linter` are not installed on this machine either (`kubectl` is). Their CLI flags, chart directory naming rules, stdin rendering, `DeploymentLike` / `CronJob` check scoping, CRD schema handling, and OpenTelemetry SDK environment variable defaults were verified against [Helm's documentation](https://helm.sh/docs/chart_best_practices/conventions/), [kubeconform's README](https://github.com/yannh/kubeconform), [KubeLinter's documentation](https://docs.kubelinter.io/), and the [OpenTelemetry SDK & OTLP specifications](https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/). Live binary exit codes and exact Helm 3 vs Helm 4 rendering of the starter templates remain to be verified in Step 5 of the build.

### Strengths

1. **Clear operational boundary.** Keeping `deploy` strictly to static chart generation and validation — never running `helm install`, `helm upgrade`, `kubectl apply`, or image pushes, and proposing a counterpart to `inv_a3c73b26` — extends SWERepo's governance model to services without entangling credentials, clusters, or CD vendors.
2. **Actionable, jargon-free agent rules.** Translating "SOLID/DRY/KISS/DDD" into concrete rules 12–14 in `agents/block@8` (under 27 lines, well below §19.9's 40-line cap) and matching review items in `github/copilot-instructions@3` gives agents and reviewers specific behaviours to act on and cite.
3. **Zero new Python dependencies and enterprise-friendly CI.** Keeping YAML parsing out of SWERepo, placing `.github/swerepo/kube-linter.yaml` under `/.github/` (already covered by SWERepo's `CODEOWNERS` governance block), and downloading pinned, SHA-256-verified chart binaries instead of third-party GitHub Actions fit constrained enterprise runners cleanly.
4. **Day-one safety on existing repositories.** Adopting existing charts in warn-only mode (`[deploy] enforce = false`), never editing adopted charts, and proposing `hygiene/service-boundaries@1` only when `check` sees zero existing crossings all honour §10's gradual-adoption promise.

---

### Findings

#### P13-D01 · blocker · Locked rules table, B.4 & D.9: locked rule `inv_4eaaa886` hard-codes the four existing hygiene rule names

- **Section and code:** `Locked rules this touches` (`CODE_REVIEW.md:201`), `B.4` (`CODE_REVIEW.md:79`), `D.9` (`CODE_REVIEW.md:156`); `.seamspec/tests/test_inv_4eaaa886.py:19, 27, 67-75`, `swerepo/seamspec_component.py:61`, `swerepo/state.py:36`.
- **What is wrong:** The locked-rules table states that `inv_4eaaa886` *"binds the two new hygiene rules"*. In fact, `.seamspec/tests/test_inv_4eaaa886.py:19, 27` hard-codes the exact tuple of four rules:
  `FILES = {name: f"test_{name.replace('-', '_')}.py" for name in ("privacy", "adr-index", "changelog", "ci-tests")}`
  and asserts `assert sorted(seamspec_component.HYGIENE) == sorted(FILES)`. Furthermore, lines 67–75 of `test_inv_4eaaa886.py` run every rule in `FILES` against a single-project repository initialized with `swerepo init --yes --code-owner @dev`, where neither service boundaries nor `deploy` is set up.
- **Concrete failing case:** Adding `"service-boundaries"` and `"charts"` to `seamspec_component.HYGIENE` (and `state.HYGIENE_RULES` so `--adopt` and `[seamspec.adopted]` accept them) immediately fails locked rule `inv_4eaaa886` on line 27, blocking commits and CI. Keeping the two new rules outside `seamspec_component.HYGIENE` to avoid the assertion would bypass `--adopt`, `Ledger.hygiene`, and `inv_4eaaa886`'s stdlib/ruff enforcement.
- **Suggestion:** Plan a `seamspec supersede inv_4eaaa886 --request` in Step 6 (for the owner to approve in `seamspec review`), replacing `inv_4eaaa886` with a rule that checks every entry in `seamspec_component.HYGIENE` (all six rules) for stdlib+pytest-only imports and ruff check/format cleanliness, runs the four default rules on a default `init` repository, and runs `service-boundaries` and `charts` on a multi-service `--deploy` fixture (both passing as `init` wrote it and failing on a boundary crossing or a weakened `charts` job / `kube-linter.yaml`).
- **Developer response:** **Fix.** Right, and my table was wrong: the test names the four rules and asserts the exact set (`test_inv_4eaaa886.py:19, 27`). Both new rules go in `HYGIENE`, together, in build step 6, with one supersede whose replacement does what you describe. It is proposed when the rules work, and the owner approves it before that commit.

#### P13-D02 · blocker · D.1, D.2 & E.1: adding `deploy` to `COMPONENTS` collides with `--deploy <targets>` in `cli._selection` and prints `deploy – not chosen` in `check`

- **Section and code:** `D.1` (`CODE_REVIEW.md:108-110`), `D.2` (`CODE_REVIEW.md:113`), `E.1` (`CODE_REVIEW.md:160`); `swerepo/cli.py:90-108, 632`, `swerepo/check.py:2166-2176`, `swerepo/init.py:418`, `swerepo/ci.py:45`, `swerepo/state.py:31`.
- **What is wrong:** Three places in the current component machinery conflict with `D.1` and `D.2`:
  1. **`--deploy` flag collision (`swerepo/cli.py:96-108`):** Every name in `COMPONENTS` automatically becomes a value-less boolean shorthand `--<component>` (`--only <component>`) and `--no-<component>` across `init`, `check`, and `update` (`SWEREPO-SPEC.md:341`). Defining `--deploy services/api,services/nightly=cron` as a value-taking Typer option on `init` collides directly with `--deploy` as shorthand for `--only deploy`: `swerepo init --deploy` (expecting interactive `deploy` prompts, `D.2` line 114) fails missing an option argument (or, if given an optional value in Click/Typer, `swerepo init --deploy --path dir` swallows `--path` as `--deploy`'s value), while `swerepo init --deploy services/api` would either enable *all* components + `deploy` or *only* `deploy` inconsistently with `--typecheck`.
  2. **`check` prints `deploy – not chosen` on every existing repository (`swerepo/check.py:2166-2174`):** `D.1` promises *"a repository without `deploy` sees no new file, question or finding, not even 'not chosen'"* and cites `init.py:418`, but `check.run_check` loops `for component in COMPONENTS:` and emits `Finding(component, f"{component}.chosen", NOT_CHOSEN, "not chosen")` whenever `component not in chosen and only is None` (`check.py:2173`). Every existing `.swerepo.toml` records the six components (`state.components_chosen == True`), so `chosen` excludes `"deploy"` and `swerepo check` prints `deploy – not chosen` (also breaking `tests/test_init.py:336`).
  3. **`ci.FIXED_JOBS` and `update` defaults (`swerepo/ci.py:45`, `swerepo/cli.py:1465`):** `"charts"` must be added to `ci.FIXED_JOBS` alongside `"typecheck"` so job-name collision checks know `swerepo-ci.yml` owns `charts`, and `_update_plan` must keep using `state.components` (not `COMPONENTS`) when `only is None`.
- **Concrete failing case:**
  - Upgrading SWERepo from `0.5` to `0.6` on any existing repository and running `swerepo check` outputs a new `deploy – not chosen` line despite `D.1`.
  - Running `swerepo check --deploy` (boolean component shorthand) vs `swerepo init --deploy services/api` (value flag) vs `swerepo init --deploy` (interactive) breaks uniform component flag parsing.
- **Suggestion:**
  1. Keep `--deploy` / `--no-deploy` / `--only deploy` as the uniform boolean component selector across `init`, `check`, and `update` (and keep `--deploy service|cron|none` on `swerepo add service`, which has no component shorthands), and name `init`'s target-list option **`--charts`** (e.g. `swerepo init --charts services/api,services/nightly=cron`, which implies `deploy` in `init`, just as `--only deploy` in a terminal asks per project).
  2. In `check.run_check` (`swerepo/check.py:2169`), emit `NOT_CHOSEN` only for components in `standard.DEFAULT_COMPONENTS` (so an unchosen opt-in component is completely silent unless `--only deploy` / `--deploy` asks for it).
  3. In `init.resolve_components` (`swerepo/init.py:418`), default `only is None` to `standard.DEFAULT_COMPONENTS` unioned with any opt-in components already recorded in `state.components` (plus `"deploy"` when `--charts` / `--deploy-enforce` is passed), and add `"charts"` to `ci.FIXED_JOBS`.
- **Developer response:** **Fix.** All three hold (`cli.py:96-108`, `check.py:2164-2174`, `ci.py:45`). `--deploy` stays the component's selector and `init`'s list is `--charts`. `run_check` says "not chosen" only for the default six, `init`'s default is those six plus what is recorded, and `charts` joins `FIXED_JOBS`. On `add service` I use `--chart`, not `--deploy`, so that word means one thing everywhere. One correction: `tests/test_init.py:336` wouldn't break, since it accepts a "not chosen" row.

#### P13-D03 · blocker · D.4 & D.5: starter chart in `<service>/chart/` fails `helm lint --strict` on Day 1 because directory name (`chart`) ≠ chart `name` (plus Day-1 placeholder image)

- **Section and code:** `Not verified` item 1 (`CODE_REVIEW.md:50`), `D.4` (`CODE_REVIEW.md:118-135`), `D.5` (`CODE_REVIEW.md:137`), `End to end` (`CODE_REVIEW.md:186`).
- **What is wrong:** Two Day-1 failures in the starter chart design:
  1. **Directory name vs `Chart.yaml` `name` mismatch:** `D.4` places starter charts at `<service>/chart/Chart.yaml`, and `D.5` runs `helm lint --strict`. Per [Helm's Chart Best Practices](https://helm.sh/docs/chart_best_practices/conventions/) and [`helm lint`](https://helm.sh/docs/helm/helm_lint/), Helm requires the directory containing `Chart.yaml` to match `Chart.yaml`'s `name:` field; when they differ, `helm lint` fails (as an `[ERROR]`, even without `--strict`) with:
     `[ERROR] Chart.yaml: directory name (chart) and chart name (api) must be the same`
     Setting `name: chart` in `Chart.yaml` to appease the directory name would give every service in a monorepo (`services/api/chart`, `services/nightly/chart`) the identical chart name `chart`, colliding on `{{ .Chart.Name }}` labels, helper template names, and packaged `chart-0.1.0.tgz` archives.
  2. **Placeholder image and `kube-linter` on commit 1:** `D.4` (`line 135`) defers the image, port, and health paths to `"What's left"`. If the starter `values.yaml` leaves `image.repository` blank or sets `image.tag` to `""` or `"latest"`, `kubeconform -strict` or `kube-linter` (whose built-in `latest-tag` check rejects both `:latest` and untagged images) turns the first pull request red before the team has written a Dockerfile.
- **Concrete failing case:** Running the end-to-end command (`swerepo init --shared packages/common --observability --deploy services/api,services/nightly=cron`) generates `services/api/chart/Chart.yaml` with `name: api`; CI runs `helm lint --strict services/api/chart` and fails `ci-ok` on the setup pull request.
- **Suggestion:**
  1. Put starter charts in a folder whose basename matches `Chart.yaml`'s `name` while staying inside `<service>/` for `CODEOWNERS` co-location — for example `<service>/charts/<chart-name>/` or `<service>/deploy/<chart-name>/` (or `charts/<chart-name>/` at the root when `.` is deployed, e.g. `charts/<repo-name>/`). Also, when *adopting* an existing chart at `<service>/chart/` whose `Chart.yaml` has `name: api` (`D.3`), have the `charts` CI loop lint via a temporary symlink/copy named `<Chart.yaml name>` (or note why `helm lint` failed) so adopted `<service>/chart/` layouts don't hit a permanent directory-name error on `--deploy-enforce`.
  2. Seed the starter `values.yaml` with valid, non-`latest` placeholders (`image: {repository: ghcr.io/example/<name>, tag: "0.1.0"}`, `port: 8080`, `probes` paths `/healthz` and `/readyz`, marked `# change me`) so `helm lint --strict`, `kubeconform -strict`, and `kube-linter` pass green on Day 1.
- **Developer response:** **Push back on (1); fix (2).** (1) `helm lint` has no such rule. `Chartfile()` in `lint/rules/chartfile.go` runs 13 rules in v3.22.2 and 15 in v4.3.3, and none reads the folder's name; the words "directory name" don't appear in either version's rules. The message you quote isn't in the code. Helm's guide does name the folder after the chart, as a convention. So starter charts stay at `<service>/chart/`, adopted ones need no temporary copy, and build step 5 still runs it for real. (2) Right that the starter must pass on the first day: real values are seeded, marked "change me". The image is `registry.example.com/<name>`, a reserved domain, because `ghcr.io/example` could belong to someone. The `latest-tag` check isn't in our list (P13-D04).

#### P13-D04 · blocker · D.5 & D.6: `kube-linter` on a chart folder ignores `values-*.yaml`, fails `CronJob`s on probe checks, and `kubeconform -strict` rejects every CRD

- **Section and code:** `Checked before designing` (`CODE_REVIEW.md:44-45, 51`), `D.5` (`CODE_REVIEW.md:136-144`), `D.6` (`CODE_REVIEW.md:144`).
- **What is wrong:** Checking [KubeLinter's CLI & check docs](https://docs.kubelinter.io/) and [kubeconform's CLI docs](https://github.com/yannh/kubeconform) exposes three bugs in `D.5`'s three-step loop:
  1. **`kube-linter` ignores `values-*.yaml` unless fed rendered YAML on stdin:** `CODE_REVIEW.md:45` notes that `kube-linter` reads Helm charts directly, and `D.5` (`line 136`) loops over `values.yaml` and each `values-*.yaml` beside it. However, `kube-linter lint <chart-dir>` has **no `-f` / `--values` flag** — pointing it at a chart directory renders *only* `values.yaml` and ignores `values-staging.yaml` / `values-prod.yaml`.
  2. **`no-liveness-probe` and `no-readiness-probe` fail `CronJob`s (and migration `Job`s):** `D.5` (`line 139`) puts one `.github/swerepo/kube-linter.yaml` in the repository with both probe checks enabled and states *"A `cron` chart leaves the probes out"*. In KubeLinter, `no-liveness-probe` and `no-readiness-probe` target the `DeploymentLike` object-kind matcher, which **includes `Job` and `CronJob`** (`spec.jobTemplate.spec.template.spec.containers`). Running `kube-linter --config .github/swerepo/kube-linter.yaml` against a `cron` chart (or an adopted `service` chart containing a Helm pre-upgrade migration `Job`) fails both probe checks unless excluded.
  3. **`kubeconform -strict` without `-ignore-missing-schemas` breaks adopted charts with any CRD:** Core Kubernetes JSON schemas only cover built-in API groups. Any adopted chart rendering a `ServiceMonitor`, `ExternalSecret`, `Certificate`, `IngressRoute`, or `ScaledObject` exits non-zero under `kubeconform -strict` unless `-ignore-missing-schemas` is passed.
- **Concrete failing case:**
  - `services/api/chart/values.yaml` keeps `resources.limits`, while `values-prod.yaml` sets `resources: {}` → `kube-linter lint services/api/chart` passes CI green while stripping limits in production.
  - Starter `services/nightly` (`kind = "cron"`) renders a `CronJob` without probes → `kube-linter --config .github/swerepo/kube-linter.yaml` fails `charts` on Day 1.
  - An adopted chart with a Prometheus `ServiceMonitor` runs `swerepo init --deploy-enforce` → `kubeconform -strict` fails permanently on the missing CRD schema.
- **Suggestion:**
  1. For each chart and each overlay (`values.yaml` alone, then `-f values.yaml -f <values-*.yaml>`), run `helm lint --strict` with the same `-f` flags, render once with `helm template release <chart> --kube-version <ver> [ -f ... ]`, and pipe the rendered multi-document YAML into **both** `kubeconform` and `kube-linter lint --config .github/swerepo/kube-linter.yaml -` (using `-` for stdin).
  2. Set `checks: { doNotAutoAddDefaults: true }` in `.github/swerepo/kube-linter.yaml` (so future `kube-linter` bumps don't silently turn on unannounced checks), pass `--exclude no-liveness-probe,no-readiness-probe` when a chart's recorded `kind == "cron"`, and mention `ignore-check.kube-linter.io/no-liveness-probe` for one-off `Job` templates inside a `service` chart.
  3. Pass `-strict -ignore-missing-schemas -kubernetes-version <ver>` to `kubeconform` so every core Kubernetes resource is strictly schema-checked for typos while CRDs don't block adoption.
- **Developer response:** **Fix, with (3) made stricter.** (1) and (2) confirmed in kube-linter's v0.8.3 source: a chart folder is rendered with `values.yaml` only (`parse_yaml.go:120`), stdin is `-`, and `DeploymentLike` includes `Job` and `CronJob`. The chart is rendered once per values file and piped to both tools, and `cron` charts exclude the probe checks. (3) `-ignore-missing-schemas` alone would also skip a misspelled built-in kind (`Deploymnet`), and kube-linter would ignore it too. The job reads kubeconform's verbose JSON and allows a skipped resource only when its API group has a dot, which Kubernetes requires of custom resources. I also added `--fail-if-no-objects-found`, because kube-linter passes when it finds nothing.

#### P13-D05 · should-fix · B.1 & Question 4: manifest-only boundary check misses `go.work`, workspace-root `[tool.uv.sources]`, Python path/URL imports, and Cargo `package` renames

- **Section and code:** `B.1` (`CODE_REVIEW.md:71, 73-76`), `Question 4` (`CODE_REVIEW.md:221`); `swerepo/detect.py:350-367`, `swerepo/ci.py:209, 1595`.
- **What is wrong:** Checking how `swerepo-ci.yml` actually runs each stack and testing Go 1.27 and `uv` reveals four ways one listed service can import another listed service's code in CI without matching `B.1`'s manifest rules:
  1. **Go `go.work` at the repository root (reproduced live with Go 1.27):** SWERepo's own starters (`start.py`) support a root `go.work` with `use (./services/api ./services/billing)`, and `ci.py` runs `go test ./...` inside `working-directory: services/api` without `GOWORK=off`. Go walks up to `go.work` and resolves `import "example.com/billing"` across services with **zero `require` and zero `replace` in `services/api/go.mod`** (`go test ./...` exits `0`), and `go.work` itself can also hold `replace` directives.
  2. **uv workspace with `[tool.uv.sources]` at the workspace root:** On a fresh CI runner, `uv sync --locked` in `services/api` installs only `api` and its declared dependency closure (not unlisted siblings). However, in a uv workspace `[tool.uv.sources] billing = { workspace = true }` is commonly declared once in the **root** `pyproject.toml`, while `services/api/pyproject.toml` only writes `[project] dependencies = ["billing"]` (with no `[tool.uv.sources]` table in `services/api/pyproject.toml`). Looking only for `[tool.uv.sources]` inside the service's own `pyproject.toml` misses this crossing.
  3. **Python PEP 508 direct path/URL dependencies, bare relative paths, and `pythonpath`:** `actions/checkout` checks out the entire monorepo in every CI job. A service with a PEP 508 local path reference (`billing @ ...` pointing to `../billing`), a non-`-e` `../billing` line in `requirements.txt`, or `[tool.pytest.ini_options] pythonpath = ["..", "../billing/src"]` imports sibling code in CI without `-e` or `[tool.uv.sources]`.
  4. **Rust `package = "..."` rename in `detect._path_dependencies` (`swerepo/detect.py:362-363`):** `B.1` reuses `detect._path_dependencies`. When a crate inherits a renamed workspace dependency (`bill = { package = "billing", workspace = true }`), line 363 looks up `shared.get(key)` (`"bill"`) instead of `value.get("package") or key` (`"billing"`), returning `None` and missing the path dependency.
- **Concrete failing case:** A monorepo with a root `go.work` (`use ./services/api` and `use ./services/billing`) or a uv workspace with `[tool.uv.sources]` in the root `pyproject.toml` imports `billing` directly inside `api`; CI passes `test-services-api`, and `docs.boundaries` / `hygiene/service-boundaries@1` reports zero crossings.
- **Suggestion:**
  1. **Go:** In addition to `go.mod` `require`/`replace` and `go.work` `replace`, scan `*.go` `import` blocks (Go imports always appear at the top of each `.go` file as literal quoted module-prefixed strings, trivial to read with stdlib only) for any other non-shared project's `module` path from its `go.mod`.
  2. **Python:** Check all dependency tables (`[project] dependencies`, `optional-dependencies`, `dependency-groups`, Poetry dependencies/groups, and `requirements*.txt` non-`-e` paths and `file:` URLs) both for paths resolving to another non-shared project **and** (when a uv workspace or root `[tool.uv.sources]` maps package names to workspace members/paths) by normalized package name; also flag `[tool.pytest.ini_options] pythonpath` entries resolving into another non-shared project.
  3. **Rust:** Fix `detect._path_dependencies` (`swerepo/detect.py:362-363`) to look up `value.get("package") if isinstance(value.get("package"), str) else key` in `shared`.
- **Developer response:** **Fix (1), (2) and (3); push back on (4).** (1) Reproduced here with Go 1.27.4: with a root `go.work` the import passes with an empty `go.mod`, and with `GOWORK=off` it fails. Go is now read from its imports alone, which covers `require`, `replace` and `go.work` in one way. (2) and (3) are added as you list them. (4) That form isn't valid Cargo: `bill = { package = "billing", workspace = true }` stops with "`dependency.bill` was not found in `workspace.dependencies`" (cargo 1.96.1). A rename belongs in the workspace's table, looked up by the same key, and `_path_dependencies` finds that one already (run: `['billing']`). The code stays as it is.

#### P13-D06 · should-fix · C.5: `ci/ruff-starter` is only written for `pip` projects without `pyproject.toml`, and Ruff needs `extend-select` (not `select`)

- **Section and code:** `C.5` (`CODE_REVIEW.md:103`); `swerepo/init.py:1188-1239`, `swerepo/ci.py:401`, `swerepo/templates/ci/ruff/1.toml`, `swerepo/templates/ci/ruff-starter/1.toml`.
- **What is wrong:** `C.5` says: *"For a **new** Python project, the ruff starter adds `S110` and `S112` (`try`/`except` with only `pass` or `continue`). An existing project's lint selection isn't touched."* In `swerepo/init.py:1195-1212`:
  1. `ci/ruff-starter` (`ruff.toml`) is **only** written for `pip` projects that have **no `pyproject.toml`**. Every new Python project created by `swerepo init --start python`, `swerepo add service --lang python`, or `uv init` has a `pyproject.toml` and gets SWERepo's managed block from `ci/ruff` (`[tool.ruff]`), never `ci/ruff-starter`.
  2. Conversely, `ci/ruff` is a managed block updated by `swerepo update` (not a write-once starter), so adding `S110`/`S112` unconditionally to `ci/ruff@2` would rewrite existing repositories' `pyproject.toml` blocks on `update` and could fail CI on pre-existing `except ...: pass` blocks.
  3. Per [Ruff's configuration docs](https://docs.astral.sh/ruff/configuration/), setting `select = ["S110", "S112"]` replaces Ruff's default `E4, E7, E9, F` rule set; `extend-select = ["S110", "S112"]` under `[tool.ruff.lint]` (or `[lint]` in `ruff.toml`) is required so default Pyflakes/pycodestyle checks stay active.
- **Concrete failing case:** Running `swerepo init --start python` writes `pyproject.toml` using `ci/ruff`, not `ci/ruff-starter`, so `S110` and `S112` are never enabled on SWERepo's own started Python projects.
- **Suggestion:** Add `ci/ruff@2` with an input (e.g. `lint_select` / `swallowed_errors`) that emits `[tool.ruff.lint]\nextend-select = ["S110", "S112"]` **only** on newly started or uncommitted repositories (while existing repositories keep `ci/ruff@1` on `update` so their lint selection is untouched), and add `[lint]\nextend-select = ["S110", "S112"]` to `ci/ruff-starter@2` for new `pip` projects without `pyproject.toml`.
- **Developer response:** **Fix, narrower.** You're right about which template is used, that `ci/ruff` is a managed block, and `extend-select`. `ci/ruff@2` takes it as a recorded input, set only for a project SWERepo starts in that run. I leave out `ci/ruff-starter`: it is written only for a pip project that already exists, whose code may already hold such blocks, and SWERepo never starts one.

#### P13-D07 · should-fix · C.2 & D.4: empty `otel.endpoint` still causes standard OTel SDKs to dial `localhost:4317`, and `OTEL_SERVICE_NAME` fails on `.`

- **Section and code:** `C.2` (`CODE_REVIEW.md:88`), `D.4` (`CODE_REVIEW.md:129-130, 133`).
- **What is wrong:** Two OpenTelemetry specification mismatches:
  1. **Omitting `OTEL_EXPORTER_OTLP_ENDPOINT` does not disable OTel exporters:** `D.4` (`lines 130, 133`) sets `otel.endpoint: ""` with `# empty: no exporter is set` and renders the endpoint variable only when non-empty. Under the [OpenTelemetry SDK Environment Variables specification](https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/) and [OTLP Exporter specification](https://opentelemetry.io/docs/specs/otel/protocol/exporter/), `OTEL_TRACES_EXPORTER` / `OTEL_METRICS_EXPORTER` / `OTEL_LOGS_EXPORTER` default to `otlp` and `OTEL_EXPORTER_OTLP_ENDPOINT` defaults to `http://localhost:4317` (gRPC) or `http://localhost:4318` (HTTP/protobuf). When `OTEL_EXPORTER_OTLP_ENDPOINT` is simply omitted, standard auto-configured OTel SDKs try to export to `localhost:4317` in the pod and log connection-refused errors continuously.
  2. **`OTEL_SERVICE_NAME` for root deployments (`.`) and nested paths (`services/api`):** `C.2` (`line 88`) says *"`OTEL_SERVICE_NAME` is the service's folder name, the same in the chart"*, while `D.2` (`line 113`) allows `.` for a deployed root project. If the literal folder key `.` is used, `OTEL_SERVICE_NAME` becomes `"."`; if `services/api` vs `api` isn't specified, `OBSERVABILITY.md` and the chart can diverge (or two folders `services/api` and `admin/api` can collide on `api`).
- **Concrete failing case:**
  - Single-service repository runs `swerepo init --charts .` → `OTEL_SERVICE_NAME` renders as `"."` unless mapped to the repository/chart name.
  - Service configures standard OpenTelemetry auto-instrumentation and deploys with starter `otel.endpoint: ""` → pod logs fill with OTLP `localhost:4317` connection errors.
- **Suggestion:**
  1. Name `OTEL_EXPORTER_OTLP_ENDPOINT` explicitly in `D.4`: render `OTEL_EXPORTER_OTLP_ENDPOINT` when `.Values.otel.endpoint` is non-empty, and render `OTEL_SDK_DISABLED: "true"` (or `OTEL_TRACES_EXPORTER: "none"`, `OTEL_METRICS_EXPORTER: "none"`, `OTEL_LOGS_EXPORTER: "none"`) when `.Values.otel.endpoint` is empty, stating the same rule in `docs/OBSERVABILITY.md`.
  2. Seed `otel.serviceName` in `values.yaml` (defaulting to the repository name for `.`, and the service's leaf folder name — or `<parent>-<leaf>` slug if two deployed projects share a leaf name — for subfolders) and render `OTEL_SERVICE_NAME` from `.Values.otel.serviceName`.
- **Developer response:** **Fix, differently for (1).** `OTEL_SDK_DISABLED` works in Python but not in Go or Rust (OpenTelemetry's compliance matrix), and where it works it also removes the trace IDs the logs need. The `*_EXPORTER=none` variables work in Python, and in Go only through `autoexport`. So the chart sets those three to `none` without an endpoint, and the contract adds a rule that works everywhere: the setup module adds an exporter only when the endpoint is set. (2) As you suggest: `otel.serviceName` in the values, from the folder's last part, `<parent>-<leaf>` on a clash, the repository's name for `.`.

#### P13-D08 · should-fix · A.1, B & C.1–C.4: cross-component sync for `debug-and-trace.md` (`docs` vs `agents`) and gating boundaries/rule 14 on `--projects` rather than `--service-docs`

- **Section and code:** `A.1` (`CODE_REVIEW.md:63`), `B` (`CODE_REVIEW.md:21, 78`), `C.1` (`CODE_REVIEW.md:85`), `C.3`–`C.4` (`CODE_REVIEW.md:94-102`); `swerepo/standard.py:40-73`, `swerepo/init.py:449, 454, 3400`, `swerepo/check.py:453, 466`.
- **What is wrong:** Two component-boundary gaps:
  1. **`[docs] observability` controls `agents` artefacts:** `docs/OBSERVABILITY.md` and `[docs] observability` belong to `docs`, whereas `docs/agents/debug-and-trace.md`, the 5th editor command (`COMMAND_DESCRIPTIONS` in `swerepo/standard.py:61-66`), and `AGENTS.md`'s Runbooks line (`swerepo/templates/agents/block/7.md:23`) belong to `agents`. If a user runs `swerepo init --only docs --observability` on a repository where `agents` is already set up, recording `[docs] observability = true` without refreshing `agents` makes `swerepo check` immediately fail (`exit 1`) on missing `docs/agents/debug-and-trace.md` and warn on missing editor commands. Also, if someone later passes `--no-observability`, `docs/agents/debug-and-trace.md` is still in `state.files()`, so `_record_findings` in `check.py` and `AGENTS.md`'s Runbooks line need a clean rule.
  2. **Rule 14 and Change B shouldn't require `--service-docs`:** `CODE_REVIEW.md:21, 63` gates rule 14 and Change B (`docs.boundaries.<project>` and `hygiene/service-boundaries@1`) on *service docs* (`--service-docs`). Many multi-service monorepos list services with `--projects services/api,services/billing` while keeping `--no-service-docs` (one shared root `SPEC.md` and one root `docs/adr/`, `SWEREPO-SPEC.md:593`). Those services still have separate manifests, separate CI jobs, and contracts in the root `SPEC.md`! Similarly, `SWEREPO-SPEC.md:857` allows opt-in `--observability` on a single-service repository without `--service-docs`, where step 3 of `debug-and-trace.md` (`line 97`: *"the contract in the root spec"*) should read well whether there is one `SPEC.md` or two-tier specs.
- **Concrete failing case:**
  - Monorepo runs `swerepo init --projects services/api,services/billing --no-service-docs`: `services/api` depends directly on `services/billing`, and `swerepo check` reports no boundary warning.
  - Repository with `docs` and `agents` runs `swerepo init --only docs --observability`: `swerepo check` fails on missing `docs/agents/debug-and-trace.md`.
- **Suggestion:**
  1. Turn on rule 14, `--shared`, `docs.boundaries.<project>`, and `hygiene/service-boundaries@1` whenever multiple projects exist/are listed (`--projects` or `--shared`), regardless of whether `--service-docs` is true.
  2. Replace module-constant `standard.RUNBOOKS` reads with `standard.runbooks(observability: bool)` (adding `"debug-and-trace"` to `COMMAND_DESCRIPTIONS` and `@@runbooks@@` to `agents/block@8`), refresh unchanged `agents` files + write `debug-and-trace.md` and editor commands whenever `--observability` changes on a repo with `agents` recorded (matching `--protected-branches` / `--changelog-fragments` in `P9-F06` and `P11-F03`), and if `--no-observability` is passed later, keep an existing `debug-and-trace.md` on disk (dropping its `[files]` record so SWERepo deletes nothing while `check` stops requiring it).
- **Developer response:** **Fix.** (1) `standard.runbooks(observability)`, a `COMMAND_DESCRIPTIONS` entry, `agents` refreshed in the same run, and `--no-observability` leaves the files as the team's. (2) Rule 14, the boundary check and its hygiene rule apply with two or more listed projects. An existing monorepo then sees a new warning after `update`, never a failure. The runbook's step 3 now says "its contract in the spec".

#### P13-D09 · should-fix · D.8 & D.9: `pr.deploy` needs per-service ADR scoping (`--scope`) and comment filtering, and `hygiene/charts@1` must guard against `kube-linter.yaml` `exclude:` overrides

- **Section and code:** `D.8` (`CODE_REVIEW.md:155`), `D.9` (`CODE_REVIEW.md:156`); `swerepo/prrules.py:488-497`, `swerepo/templates/seamspec/hygiene-ci-tests/3.py`.
- **What is wrong:** Three ways `pr.deploy` and `hygiene/charts@1` can misfire or be bypassed:
  1. **Service-scoped ADRs under `--service-docs` (`swerepo/prrules.py:491-497`):** With `--service-docs` on, `AGENTS.md` rule 4 tells engineers and agents to record decisions inside one service with `swerepo adr new --scope <service>`, and `pr.dependencies.<project>` (`inv_406a6a60`) accepts either a root ADR or `<service>/docs/adr/`. `D.8` defines a single `pr.deploy` without saying whether `<service>/docs/adr/` satisfies adding a `PersistentVolumeClaim` or `StatefulSet` to `<service>`'s chart (and what happens when one chart is shared across multiple projects, `D.3`).
  2. **False positives/negatives when detecting added state without a YAML parser (`D.8`):** Matching `PersistentVolumeClaim` in raw diff lines would trigger on a YAML comment (`# no PersistentVolumeClaim needed`), while an adopted chart that already has `{{- if .Values.persistence.enabled }}` around a PVC template gains state when `persistence.enabled: true` is flipped in `values.yaml` without touching `templates/`.
  3. **`exclude:` override in `.github/swerepo/kube-linter.yaml` (`D.9`):** `D.9` says `hygiene/charts@1` checks that *"the kube-linter file still lists every required check"*. In KubeLinter's config schema, `checks.exclude` takes precedence over `checks.include` (and `customChecks`), so adding `exclude: [no-liveness-probe, cpu-requirements]` while leaving `include:` untouched disables the checks while passing a test that only looks for the required check names! Likewise, editing `.swerepo.toml` to remove a chart from `[deploy.charts]` or set `enforce = false` could silence `hygiene/charts@1` unless accounted for.
- **Concrete failing case:**
  - Engineer adds `pvc.yaml` to `services/api/deploy/api/templates/` and records `services/api/docs/adr/ADR-20261224-1234-wal-storage.md` → `pr.deploy` fails if it checks only root `adr_changed`.
  - Agent adds `exclude: ["cpu-requirements", "memory-requirements"]` at the bottom of `.github/swerepo/kube-linter.yaml` → naive `hygiene/charts@1` passes while resource checks stop running.
- **Suggestion:**
  1. Emit `pr.deploy.<project>` per chart/project: a root ADR satisfies any chart, and `<service>/docs/adr/` satisfies a chart mapped solely to `<service>` while `service_docs` is on (shared multi-project charts require a root ADR).
  2. Strip `#` comments before matching added diff lines in chart files for non-comment `kind:\s*(PersistentVolumeClaim|StatefulSet)\b`, `\bvolumeClaimTemplates\s*:`, or newly enabled `persistence.*enabled:\s*true` lines (and keep disabled PVC blocks out of SWERepo's own starter chart).
  3. In `hygiene/charts@1`, verify the `charts` job and `ci-ok` with `hygiene/ci-tests@3`'s shell/step/job masking parser (`|| true`, `set +e`, `if: false`, `continue-on-error: true`), verify `--strict` on `helm lint` and `-strict` on `kubeconform`, verify `.github/swerepo/kube-linter.yaml` defines the required checks **and** has no `exclude:` entries cancelling them, and once `hygiene/charts@1` is proposed (only when `[deploy] enforce = true`, or checking `enforce = true`), fail if `enforce` is flipped back to `false`.
- **Developer response:** **Fix; (2) by comparing versions, not matching lines.** (1) As you suggest, per project. (2) `persistence.*enabled:\s*true` never matches ordinary YAML, where the two are on separate lines. The rule compares the chart at the merge base with the chart now, comments removed: new state kinds in templates, and a new `enabled: true` under a `persistence` key, found by indentation. A value with another name isn't seen, and the design says so. (3) Confirmed: `exclude` is applied last (`config_resolver.go`), so also over custom checks. The rule refuses any `exclude` or `ignorePaths`, any `enforce = false`, and any listed project left out of the record.

#### P13-D10 · should-fix · D.4: spell out Pod vs Container `securityContext` fields, `/tmp` `sizeLimit`, `CronJob` `restartPolicy`, and non-HTTP worker probes so `kubeconform -strict` passes

- **Section and code:** `D.4` (`CODE_REVIEW.md:119-135`).
- **What is wrong:** `D.4` (`line 132`) summarizes the pod security posture in prose, and line 134 models a queue worker as `service.enabled: false` *"with a health port"*. Against `kubeconform -strict` and real workloads:
  1. **Pod vs Container `securityContext` placement:** Placing container-only fields (`readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities: {drop: ["ALL"]}`) on `PodSpec.securityContext`, or placing `automountServiceAccountToken: false` inside `securityContext` instead of `PodSpec`, fails `kubeconform -strict`.
  2. **`CronJob` `restartPolicy`:** Kubernetes requires `restartPolicy: OnFailure` or `Never` on `Job`/`CronJob` pod templates (`Always`, the `Deployment` default, is rejected).
  3. **Unbounded `/tmp` `emptyDir`:** Mounting `emptyDir: {}` without a `sizeLimit` allows unbounded scratch writes to evict pods.
  4. **Queue workers without an HTTP port (`line 134`):** Many background queue consumers have no HTTP server at all; if `deployment.yaml` only renders `httpGet` probes, setting `service.enabled: false` forces teams with pure queue consumers to fork the template.
- **Concrete failing case:** A Python or Go queue worker using `service.enabled: false` has no HTTP listener on a port, so `httpGet` `/healthz` kills the pod in a crash loop unless `deployment.yaml` allows `exec` (or disabling HTTP probes per value).
- **Suggestion:** Align starter templates with the Kubernetes Pod Security Standards **Restricted** profile (`PodSpec`: `automountServiceAccountToken: false`, `securityContext: {runAsNonRoot: true, runAsUser: 65532, runAsGroup: 65532, fsGroup: 65532, seccompProfile: {type: RuntimeDefault}}`; `Container.securityContext`: `allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}`), mount `/tmp` with `emptyDir: {sizeLimit: 64Mi}` (configurable in `values.yaml`), set `restartPolicy: OnFailure` and `concurrencyPolicy: Forbid` in `cronjob.yaml`, and allow `probes.liveness` / `probes.readiness` to use `exec.command` as an alternative to `httpGet.path`.
- **Developer response:** **Fix.** All four are in D.4: the "restricted" profile with each field on its proper object, the `/tmp` size limit, the CronJob's two policies, and `exec` probes for a worker without a port.

#### P13-D11 · suggestion · B.2, D.2 & E.3: define how `--shared` projects interact with `--projects`, CI jobs, Dependabot, `--service-docs`, and `[deploy] not_deployed`

- **Section and code:** `B.2` (`CODE_REVIEW.md:77`), `D.2` (`CODE_REVIEW.md:115`), `E.3` (`CODE_REVIEW.md:164-174`), `End to end` (`CODE_REVIEW.md:182-186`).
- **What is wrong:** In the end-to-end example (`lines 182-186`), `services/api` and `services/nightly` are listed, `packages/common` is passed via `--shared packages/common`, and `packages/common` ends up in `[deploy] not_deployed`. It is unclear whether `[projects] shared` is a subset of `[projects] listed` or disjoint from it:
  - If `packages/common` is **not** in `[projects] listed` (and isn't a member of a root workspace job), `check._projects_covered` fails it as uncovered by `ci-ok`, and `packages/common`'s own tests, linter, Dependabot entry, and `pr.dependencies` rule never run!
  - If `packages/common` **is** in `[projects] listed`, then under `--service-docs` it would currently be required to carry a service `SPEC.md`, `docs/adr/`, and `docs/PROGRESS.md`, and `init --only deploy` would prompt whether `packages/common` is a service or scheduled job even though `--shared` already declared it is a shared library!
- **Concrete failing case:** Rootless monorepo with `services/api/pyproject.toml` and `packages/common/pyproject.toml` runs `swerepo init --projects services/api --shared packages/common`: either `check` fails `packages/common` as uncovered by CI, or adding `packages/common` to `--projects` forces full service docs and deployment prompts onto a library package.
- **Suggestion:** Have `--shared <folder>` cover `<folder>` in CI (`lint-<job>`, `test-<job>`), Dependabot, `AGENTS.md` commands, and `pr.dependencies.<project>` (unless already covered as an unlisted member of a root Cargo/uv workspace), while **skipping** per-service `SPEC.md`/ADR/progress requirements under `--service-docs` and **automatically** treating `[projects] shared` folders as not deployed in `deploy` (no prompt and no `deploy.undecided` warning unless explicitly named in `--charts`).
- **Developer response:** **Fix.** The design was unclear. `shared` is a subset of `listed`: CI, Dependabot, commands and the dependency rule as for any project, no service docs, and not deployed unless `--charts` names it.

#### P13-D12 · suggestion · D.5: handle `arm64` as well as `amd64` runners and retry/cache binary + schema downloads in the `charts` job

- **Section and code:** `D.5` (`CODE_REVIEW.md:140-141`).
- **What is wrong:** Downloading `helm`, `kubeconform`, and `kube-linter` tarballs from GitHub/Helm releases and JSON schemas from `raw.githubusercontent.com` on every push and PR event has two operational sharp edges:
  1. Organisations mapping `ubuntu-latest` or self-hosted runners to `aarch64` (`ubuntu-24.04-arm`) fail if the job hard-codes `linux-amd64` URLs and a single SHA-256 sum per tool.
  2. Uncached `curl` calls to `github.com/.../releases/download/...` and `raw.githubusercontent.com` on every commit are exposed to transient 429/5xx responses.
- **Concrete failing case:** Running `swerepo-ci.yml` on an ARM64 Linux runner fails `charts` with `Exec format error` if only `amd64` binaries are fetched.
- **Suggestion:** Select `amd64` vs `arm64` from `uname -m` (`x86_64` / `aarch64`) with pinned SHA-256 sums for both architectures, pass `--retry 3 --retry-all-errors -fsSL` to `curl`, and consider caching the verified binaries + kubeconform's `-cache` directory via first-party `actions/cache` keyed on the pinned versions and schema commit SHA.
- **Developer response:** **Fix the first two; defer the cache.** Both processors and retries are in. All three tools publish `arm64` builds. A cache adds a step and a key to maintain; build step 5 measures the job, and the cache comes in only if the downloads are slow or fail. Deferred to that step.

---

### Answers to the eight questions for the reviewer

1. **A component or flags (`deploy` vs an option of `ci`)?** **Keep `deploy` as a seventh opt-in component** (fixing the CLI flag/shorthand and `check` `NOT_CHOSEN` seams in `P13-D02`). Unlike `--typecheck` (which adds one CI job and zero repository files), `deploy` owns starter chart files, `.github/swerepo/kube-linter.yaml`, its own `[deploy]` state tables, `deploy.*` check items, `pr.deploy`, and `hygiene/charts@1`. `ADR-20261124-152d` explicitly left room for a future component with its own ADR, and `swerepo check --only deploy` / `swerepo init --only deploy` is much cleaner than overloading `ci` with non-CI directory trees.
2. **Two chart tools or one (`kubeconform` + `kube-linter` vs `helm lint --strict` + `kube-linter`)?** **Keep both.** They catch orthogonal bug classes, especially in LLM-authored YAML: `helm lint --strict` checks Go template syntax and `Chart.yaml` metadata, not Kubernetes resource schemas, while `kube-linter` unmarshals into typed Go structs and silently drops unknown/misspelled fields (such as `securtiyContext:` or `readOnlyRootFileSystem:` with a capital `S`, or `readOnlyRootFilesystem` placed on Pod `securityContext` instead of Container `securityContext`). `kubeconform -strict -ignore-missing-schemas` is a single fast Go binary (~15 MB) that catches schema typos immediately while `kube-linter` enforces resource, probe, and non-root policy.
3. **`check` doesn't judge chart content (D.7): acceptable, or run the tools when installed?** **Acceptable and preferable — do not run external chart binaries inside `swerepo check`.** Running `helm`, `kubeconform`, or `kube-linter` from `check` would make `check`'s result vary by local tool version (Helm 3 vs 4), risk network calls from `kubeconform` (breaking `check`'s fast, offline, read-only guarantee alongside `inv_294c48c9` and `inv_022998a0`), and duplicate the `charts` job. Do have `deploy.chart.<project>` verify statically that `<chart>/Chart.yaml` and `<chart>/values.yaml` exist on disk, and record `.github/swerepo/kube-linter.yaml` under `deploy` so `_record_findings` flags local edits to it.
4. **Boundaries from manifests only (B): can one service use another's code in CI without declaring it?** **Yes — tested live (`P13-D05`).** On a fresh CI runner, a **uv workspace** actually isolates unlisted sibling members (because `uv sync --locked` in `services/api` without `--all-packages` installs only `api` and its declared dependencies), *except* that `[tool.uv.sources]` is often placed once in the **root** `pyproject.toml` while `services/api/pyproject.toml` only has `dependencies = ["billing"]` (which `B.1` must check by package name). The biggest real bypass is **Go `go.work`**: when a root `go.work` lists `use (./services/api ./services/billing)`, `go test ./...` inside `services/api` resolves `import "example.com/billing"` with **zero `require` or `replace` in `services/api/go.mod`** (verified with Go 1.27, exit `0`). Python `pythonpath = [".."]` / PEP 508 `file:` URLs and Rust `package = "..."` workspace renames in `detect._path_dependencies` (`detect.py:362-363`) are the other gaps; all four are straightforward to close without running external tools (`P13-D05`).
5. **Are rules 12 to 14 concrete enough? Cut or merge any?** **Keep all three as separate rules (12, 13, 14); do not merge them.** Keeping reuse/simplicity (12), domain-vs-I/O separation (13), and cross-service contracts (14) numbered separately lets reviewers and Copilot cite the exact rule and still keeps the block at ~26 lines. Two small tweaks: apply rule 14 whenever multiple projects are listed (not only with `--service-docs`, `P13-D08`), and phrase rule 13 around *"transport and storage I/O (HTTP handlers, queue consumers, database queries, filesystem writes)"* so CLI/compiler domains that compute over paths or data structures aren't misread.
6. **CPU limits: keep `500m` in the starter, or make CPU limits optional?** **Keep `limits.cpu: 500m` in the starter and required by default in `.github/swerepo/kube-linter.yaml`, with `ignore-check.kube-linter.io/<check>: "<reason>"` documented as the per-workload opt-out.** `SWEREPO-SPEC.md` §20 (`line 858`) explicitly calls for CPU and memory requests *and* limits, many enterprise clusters enforce `LimitRange` / `ResourceQuota` admission rules that reject pods without `limits.cpu`, and teams with latency-sensitive services that deliberately omit CPU limits to avoid CFS throttling get an explicit, diff-visible annotation explaining why.
7. **One `charts` job, or one per service?** **One `charts` job for all recorded charts.** Rendering and linting YAML charts takes well under a second per chart once the binaries are unpacked, whereas N jobs would download the binaries N times, add runner queue latency, and churn `ci-ok` / rulesets for no isolation gain. Have the single job run all charts and `values-*.yaml` overlays before exiting non-zero so one run reports every chart issue together.
8. **Anything in §20's Phase 13 this design misses?** Every major §20 item is addressed, and the deliberate narrowings (`import-linter` → cross-language manifest/import boundary checks; no regex log-PII scanner in `check`; chart content validated in CI rather than `check`; resource-tuning ADR scope) are well-reasoned. Three smaller §20 details to make sure are covered: (1) allow `--observability` on a **single-service repository** (without `--service-docs`), wording step 3 of `debug-and-trace.md` so it works with a single `SPEC.md` as well as a system spec; (2) add `"debug-and-trace"` to `standard.COMMAND_DESCRIPTIONS` so all five editor slash-commands/skills are generated when observability is on (`P13-D08`); and (3) expose the `helm`, `kubeconform`, and `kube-linter` pins in `[tools]` so `swerepo status` and `swerepo update` report and advance them like `ruff` and `zizmor`.

---

### Views on the three Owner choices (for the owner to decide)

1. **Helm 4 or Helm 3 in CI?** **Support the proposal: default to Helm 4 (pinned `4.3.3`) with `--helm 3` (pinned `3.22.2`) recorded for teams whose CD pipeline still renders with Helm 3.** Helm 3's security support window ended on 2026-11-11 ([Helm Version Support Policy](https://helm.sh/docs/topics/version_skew/)), and `apiVersion: v2` charts work in both. When *adopting* an existing chart (`D.3`), print a one-line plan note mentioning `--helm 3` since Argo CD / Flux installations in existing organisations often trail a major Helm version.
2. **An ADR for every resource change (§20), or only for added state (proposed)?** **Support the proposal (added state only, not routine CPU/memory number tuning), with one optional middle ground:** also trigger `pr.deploy` when a PR adds an `ignore-check.kube-linter.io/...` exemption annotation (or edits `.github/swerepo/kube-linter.yaml`). That keeps routine right-sizing (`256Mi` → `384Mi` after profiling) friction-free while requiring a recorded decision whenever a service adds persistent state *or* opts out of a Day-1 resource/probe/security check.
3. **Observability offered with service docs, default yes (proposed), or only with `--observability`?** **Support offering it in an interactive terminal when service docs are on (and in the start menu for a multi-service repo), default yes, while keeping non-interactive `--yes` off unless `--observability` is passed.** Teams choosing `--service-docs` are almost always building multi-service systems that benefit immediately from a shared trace/log contract, `OBSERVABILITY.md` + `debug-and-trace.md` adds zero runtime dependencies or CI cost, and keeping `--yes` off without `--observability` leaves scripts and existing tests untouched.

---

### Verdict (design round 1)

**Needs another round.** The overall architecture and component split are strong and faithful to §20, but four blockers need design adjustments before code is written: superseding `inv_4eaaa886` for the two new hygiene rules (`P13-D01`), resolving the `--deploy` component-shorthand vs target-list collision and `check`'s `deploy – not chosen` output (`P13-D02`), fixing `<service>/chart/` against `helm lint`'s directory-name == chart-name rule plus Day-1 placeholder values (`P13-D03`), and piping `helm template` into `kube-linter` stdin for `values-*.yaml` overlays while handling `CronJob` probe exclusions and `kubeconform -ignore-missing-schemas` for CRDs (`P13-D04`), along with the should-fix items `P13-D05`–`P13-D10` and the owner's three decisions.

---

## Developer response (design round 1)

Every finding is answered under it. Nine are fixed, two of them by a different route than suggested (D07, D09). Three are fixed in part: D03's folder-name rule isn't in Helm, D05's Cargo rename isn't valid Cargo, and D12's cache is deferred to build step 5. The design above now reads as it would be built.

**Changed without a finding, for you to check:**
1. **Enforcement is per chart,** recorded in its own table. With one switch for the repository, adopting one old chart would have stopped the new starter charts from failing.
2. **No `--deploy-enforce` flag.** Recording the choice and running `update` is how a gradual lint becomes strict already.
3. **Chart dependencies:** `helm lint` fails when a listed dependency isn't in `charts/`, which is common in adopted charts. The job runs `helm dependency build` first.
4. **Values files kept elsewhere** can be recorded for an adopted chart (`values = [...]`).
5. **Opting out of a check needs an ADR:** your middle ground on owner choice 2 is now what I propose. The owner decides.

**Your answers to the questions** are taken as given: one component, both tools, no chart tools in `check`, three separate rules, a CPU limit of 500m, one `charts` job.

---

## Reviewer findings (design round 2)

### Verdicts on round-1 findings (`P13-D01` to `P13-D12`)

- **P13-D01 (blocker): Accept.** `inv_4eaaa886` is now scheduled for one supersede in build step 6 (`CODE_REVIEW.md:226, 239`), covering all six rules in `HYGIENE` and gated on the owner's approval in `seamspec review` before that commit.
- **P13-D02 (blocker): Accept.** `--deploy` / `--no-deploy` / `--only deploy` stay uniform boolean component selectors, `--charts` names deployed folders on `init`, `--chart service|cron|none` is used on `add service`, `run_check` emits `"not chosen"` only for `DEFAULT_COMPONENTS`, and `"charts"` joins `ci.FIXED_JOBS`.
- **P13-D03 (blocker — pushback on 1, fix on 2): Accept.** Checked `helm/helm`'s `pkg/lint/rules/chartfile.go` directly: `validateChartName(cf *chart.Metadata)` inspects `Chart.yaml` metadata only and never compares `name` against the parent directory name (that check came from Helm 2 / `helm/chart-testing`'s `ct lint`, not `helm lint` in Helm 3 or Helm 4, and build step 5 still verifies `helm lint --strict` on `services/api/chart`). Using RFC 2606 `registry.example.com/<name>:0.1.0` with `port: 8080` and probe paths solves Day-1 validation cleanly and safely.
- **P13-D04 (blocker): Accept.** Piping `helm template` once per values overlay into both `kubeconform` and `kube-linter lint --fail-if-no-objects-found -`, setting `doNotAutoAddDefaults: true`, excluding probe checks on `cron` charts, and validating skipped resources' API groups close all three bugs (`--fail-if-no-objects-found` is a good extra guard; see `P13-D16` for `.k8s.io` built-in groups).
- **P13-D05 (should-fix — fix on 1–3, pushback on 4): Accept.** Tested (4) directly with `cargo 1.96` (`cargo metadata`): `bill = { package = "billing", workspace = true }` exits `101` unless `[workspace.dependencies]` uses the key `bill` (`[workspace.dependencies] bill = { package = "billing", path = "services/billing" }` + `bill = { workspace = true }`), which `detect._path_dependencies` already resolves through `shared.get("bill")["path"]`. Scanning Go `.go` imports directly (outside `vendor/` and `testdata/`) and checking all Python dependency tables, root/member `[tool.uv.sources]`, `file:`/path entries, and pytest `pythonpath` fix (1)–(3) cleanly.
- **P13-D06 (should-fix): Accept.** Putting `extend-select = ["S110", "S112"]` in `ci/ruff@2` via a recorded input set only on Python projects SWERepo starts (`--start`, `add service`) — and leaving `ci/ruff-starter` untouched since it only serves pre-existing `pip` projects — avoids disturbing any existing project's lint rules.
- **P13-D07 (should-fix): Accept.** Good catch on OpenTelemetry's SDK compliance matrix (`OTEL_SDK_DISABLED` stripping log trace IDs in Python and unsupported in Go/Rust): rendering `OTEL_TRACES_EXPORTER`, `OTEL_METRICS_EXPORTER`, and `OTEL_LOGS_EXPORTER` as `none` when `otel.endpoint` is empty, pairing that with the setup-module contract in `docs/OBSERVABILITY.md`, and seeding `otel.serviceName` (`<leaf>`, `<parent>-<leaf>` on clash, repo name for `.`) covers all three stacks cleanly.
- **P13-D08 (should-fix): Accept.** `standard.runbooks(observability)`, `COMMAND_DESCRIPTIONS["debug-and-trace"]`, refreshing `agents` when `observability` changes even under `--only docs`, preserving files when `--no-observability` is passed, wording step 3 as *"its contract in the spec"*, and turning on rule 14 + Change B whenever two or more projects exist all fit together cleanly (see `P13-D15` for counting a root project `.` alongside `listed`).
- **P13-D09 (should-fix): Accept.** Comparing the chart at `merge_base` against the working tree with comments stripped (and indentation-scoped `persistence:` → `enabled: true`), scoping `pr.deploy.<project>` like `pr.dependencies.<project>`, and forbidding `exclude` and `ignorePaths` in `hygiene/charts@1` close all three gaps.
- **P13-D10 (should-fix): Accept.** Pod vs Container `securityContext` placement (Restricted profile), `/tmp` `sizeLimit: 64Mi`, `CronJob` `restartPolicy: OnFailure` + `concurrencyPolicy: Forbid`, and `exec` probes for portless workers are all in `D.4`.
- **P13-D11 (suggestion): Accept.** Treating `[projects] shared` as a subset of `[projects] listed` — getting CI, Dependabot, commands, and `pr.dependencies`, while skipping per-service docs and defaulting to not deployed unless named in `--charts` — reuses existing `listed` machinery with minimal special cases.
- **P13-D12 (suggestion — fix on processor + retries, defer on cache): Accept.** Supporting `amd64` and `arm64` with pinned SHA-256 sums and `curl` retries now while deferring `actions/cache` until Step 5 measures actual download times is pragmatic.

---

### Check of the five "Changed without a finding" points

1. **Per-chart `enforce = true|false` (`D.6`, `E.3`):** Sound improvement — adopting one legacy chart in a monorepo no longer weakens Day-1 enforcement on newly scaffolded starter charts beside it, and `hygiene/charts@1` waiting until every recorded chart has `enforce = true` (`D.9`) fits cleanly.
2. **No `--deploy-enforce` flag (`D.6`):** Consistent with Phase 12's gradual-to-strict lint transition (editing `.swerepo.toml` and running `swerepo update`), **provided** `update --only deploy` brings `ci` along to rewrite `swerepo-ci.yml` (`P13-D14`).
3. **`helm dependency build` before linting (`D.5` line 153):** Good catch that `helm lint` fails on unvendored subcharts, **but** bare `helm dependency build` fails on fresh CI runners for `http(s)://` chart repositories unless their URLs are registered with `helm repo add` first (`P13-D13`).
4. **External `values = [...]` per adopted chart (`D.3` line 122):** Useful for real repositories keeping environment overlays under `deploy/env/*.yaml`; needs `state.check_path` validation and recording in `workflow_inputs` (`P13-D14`, `P13-D15`).
5. **ADR required for `ignore-check.kube-linter.io` or `.github/swerepo/kube-linter.yaml` edits (`D.8` line 174, Owner choice 2):** Clean and proportionate — pending the owner's decision on Owner choice 2.

---

### New findings (round 2)

#### P13-D13 · should-fix · D.5: `helm dependency build` fails on fresh CI runners for `http(s)://` chart dependencies without `helm repo add`

- **Section and code:** `D.5` (`CODE_REVIEW.md:153`), `Changed without a finding` #3 (`CODE_REVIEW.md:474`).
- **What is wrong:** On a fresh GitHub Actions runner, Helm's local repository list (`repositories.yaml`) is empty. While `oci://` and `file://` subchart dependencies work directly with [`helm dependency build`](https://helm.sh/docs/helm/helm_dependency_build/), any `http://` or `https://` `repository:` entry in `Chart.lock` or `Chart.yaml` (such as `https://prometheus-community.github.io/helm-charts` or `https://charts.bitnami.com/bitnami`) causes `helm dependency build` to fail immediately with:
  `Error: no repository definition for https://... Please add the missing repos via 'helm repo add'`
- **Concrete failing case:** An adopted chart declares a public `https://` dependency in `Chart.yaml` / `Chart.lock` without committing `charts/*.tgz`; the `charts` job runs `helm dependency build` and fails even though no private credentials are needed.
- **Suggestion:** Before running `helm dependency build` on a chart with missing `charts/` dependencies, scan `Chart.lock` (falling back to `Chart.yaml` when `Chart.lock` is absent) for `http://` and `https://` `repository:` URLs and register each unique URL in a temporary `HELM_REPOSITORY_CONFIG` via `helm repo add dep-$n "$url"` (never `helm dependency update`, which ignores `Chart.lock`); if `helm repo add` or `helm dependency build` fails with 401/403 or an unresolved `@alias`, emit `D.5`'s private-registry message.
- **Developer response:** **Fix.** Confirmed in Helm's source: with a `Chart.lock`, `Build()` calls `hasAllRepos`, which refuses any `https://` repository that isn't configured (`manager.go`, 3.22.2 and 4.3.3). The job adds each URL from the lock to a temporary configuration first. No fallback to `Chart.yaml` is needed: without a lock, `Build()` runs `Update()`, which finds the repositories itself.
- **Reviewer:** **Accept.** Verified in `swerepo/templates/ci/job-charts/7.yml:73-86` (`dependencies()` registers unique `https:` URLs from `Chart.lock` into the temporary `HELM_REPOSITORY_CONFIG` before `helm dependency build`, while unlocked charts go through Helm's `Update()` / `ensureMissingRepos`; see `P13-F06` for single-quoted `Chart.lock` strings).

#### P13-D14 · should-fix · D.2, D.6 & E.2: `init --only deploy` and `update --only deploy` must accept recorded `ci`, bring `ci` along (`ci/workflow@7` + `rebuild.py`), and refresh `AGENTS.md` commands

- **Section and code:** `D.2` (`CODE_REVIEW.md:119, 121`), `D.6` (`CODE_REVIEW.md:158`), `E.2` (`CODE_REVIEW.md:185`), `Changed without a finding` #1 & #2 (`CODE_REVIEW.md:472-473`); `swerepo/init.py:3480-3535`, `swerepo/rebuild.py:32-105`, `.seamspec/tests/test_inv_7bc9c95a.py:72-92`.
- **What is wrong:** Three cross-component wiring details in `init.py` and `rebuild.py` are needed for `D.2` and `D.6` to work as written:
  1. **`--only deploy` vs `ci` (`swerepo/init.py:3480-3507`):** When a user runs `swerepo init --only deploy` (`D.2` line 119) or `swerepo update --only deploy` (`D.6` line 158, after setting `enforce = true`), `"ci"` is not in `components`. First, `D.2`'s exit-2 check (*"It needs the `ci` component... without it, wrong usage"*) must accept `"ci"` already recorded in `state.components` (when `"ci"` isn't in `--no-ci`), not only `"ci" in components`. Second, `.github/workflows/swerepo-ci.yml` is rendered by `_ci()`, so `deploy` must bring `ci` along (`ci_along`, keeping unrelated `ci` tool pins steady, just as `github` brings `ci` along for Copilot review at `init.py:3480-3505`).
  2. **`AGENTS.md` commands (`E.2` line 185, `swerepo/init.py:3528-3532`):** Adding or changing charts via `init --only deploy` or `init --charts ...` changes the chart commands `E.2` puts in `AGENTS.md`, so `agents` needs the same refresh / edited-block note as `observability` (`C.4`) and `--projects` (`P10-T03`).
  3. **`ci/workflow@7` and `rebuild.py` (`inv_7bc9c95a`):** Because `ci/workflow@6` is frozen in `0.5.0`/`0.5.1`, adding the `charts` job requires a new workflow version (`ci/workflow@7`, emitted only when `deploy` has charts so non-`deploy` repositories stay on `@5`/`@6`), with the `charts` job's inputs (chart paths, kinds, `enforce` flags, recorded `values`, and tool/schema pins) serialized in `rebuild.workflow_inputs` and validated in `rebuild.workflow_from` so `swerepo update` and `swerepo diff` can three-way merge `swerepo-ci.yml`.
- **Concrete failing case:** Team edits `[deploy.charts."services/api"] enforce = true` in `.swerepo.toml` and runs `D.6`'s command `swerepo update --only deploy`: without `ci_along`, `_ci()` never runs, `swerepo-ci.yml` stays warn-only, and `update` prints `"Nothing to do."`.
- **Suggestion:** Satisfy `deploy`'s `ci` requirement from `components` or `state.components` (unless `--no-ci` is passed), bring `ci` along on `init`/`update` of `deploy` without advancing unrelated `ci` pins, refresh unchanged `AGENTS.md` commands when charts change, and add `ci/workflow@7` + `charts` input round-tripping in `rebuild.py` and `tools/released_snapshot.py`.
- **Developer response:** **Fix.** All three hold: `ci_along` covers only `github` today (`init.py:3480`), so `update --only deploy` would have changed nothing. `deploy` accepts a recorded `ci`, brings it along for the `charts` job alone, and refreshes `AGENTS.md`'s commands. `ci/workflow@7` carries the job with its inputs recorded.
- **Reviewer:** **Accept.** Verified in `swerepo/init.py:3588-3595, 3868-3915`, `swerepo/ci.py:1332-1345, 1791-1800`, `swerepo/rebuild.py:61-69, 107-118`, and `tools/released_snapshot.py`: `deploy` accepts a recorded `ci`, brings `ci/workflow@7` (for charts only), `AGENTS.md`'s commands, and `.github/copilot-instructions.md` along without advancing unrelated `ci` pins, and round-trips chart lines and tool pins cleanly through `rebuild`.

#### P13-D15 · should-fix · D.2, D.3, D.7, D.9 & E.3: `"."` in `[deploy.charts]` / `not_deployed` is rejected by `state.check_path`, and root projects need matching in `D.3`/`D.7`/`D.9` (and `B`)

- **Section and code:** `B` (`CODE_REVIEW.md:74`), `D.2` (`CODE_REVIEW.md:118-120`), `D.3` (`CODE_REVIEW.md:122`), `D.7` (`CODE_REVIEW.md:164`), `D.9` (`CODE_REVIEW.md:177`), `E.3` (`CODE_REVIEW.md:196-203`); `swerepo/state.py:63-75, 720-725`.
- **What is wrong:** Four places assume subfolder paths and break or skip a root project (`.`):
  1. **`state.check_path(".")` raises `StateError` (`swerepo/state.py:72`):** `D.2` uses `.` for the root (`--charts .`), which records `[deploy.charts."."]` (with `path = "chart"`) or `not_deployed = ["."]`. `state.check_path` explicitly forbids `"."`, just as `[projects] services_folder` hit in `P12-D18.1` (`state.py:724`).
  2. **Root chart discovery (`D.3` line 122):** Substituting `<service> = "."` into `<service>/chart/`, `charts/<service>/`, `deploy/helm/<service>/` checks only `chart/` and misses `deploy/helm/Chart.yaml`, `charts/<repo-name>/Chart.yaml`, and `deploy/helm/<repo-name>/Chart.yaml` on single-service repositories.
  3. **Root project in `D.2`, `D.7`, `D.9` (and `B`):** `D.7` (`deploy.undecided`) and `D.9` (`hygiene/charts@1`) name *"every listed project"*, which omits `.` in a single-project repository (`listed = []`) or a hybrid repository with both a root project `.` and listed services (`listed = ["services/api"]` — which also has two projects for Change B / rule 14!).
  4. **Validation of external `values = [...]` (`D.3` line 122):** Every path in a chart's `values = ["deploy/env/prod.yaml"]` must pass `state.check_path` (plus `ci.valid_folder` / shell-safe quoting and `inside(root, ...)` without symlinks leaving the repository) before being rendered into `swerepo-ci.yml` or read by `pr.deploy`.
- **Concrete failing case:** Running `swerepo init --charts .` on a single-service Go repository fails `State` validation with `StateError: deploy.charts: a path must not have empty, '.' or '..' parts`.
- **Suggestion:** Allow `"."` as a project identifier in `[deploy.charts]` and `[deploy] not_deployed` while validating `path` and every `values` entry with `state.check_path` (and `inside(root, ...)`), match `.` in `D.3` against `chart/`, `deploy/helm/`, `charts/<repo-name>/`, and `deploy/helm/<repo-name>/` (or the sole non-library chart when `.` is the only project), and include `.` whenever the root holds a project (`inputs.root`) in `D.2`/`D.7`/`D.9` and Change B's project count.
- **Developer response:** **Fix.** `check_path` does refuse `.` (`state.py:72`). `[deploy]` accepts it as a project's name, as `services_folder` does. The root's chart folders are named in D.3, the root counts as a project in B, D.2, D.7 and D.9, and every recorded path is checked before it is used.
- **Reviewer:** **Accept.** Verified in `swerepo/state.py:424-447, 888-913` (`_project` accepts `"."` as a key while `check_path` validates `path` and every `values` entry), `swerepo/deploy.py:63-116, 232-240`, `swerepo/check.py:2053-2098`, and `swerepo/templates/seamspec/hygiene-charts/1.py:187-221` (see `P13-F04` on virtual workspace root manifests).

#### P13-D16 · suggestion · D.5 step 3: built-in Kubernetes API groups ending in `.k8s.io` contain dots and would bypass the skipped-schema check

- **Section and code:** `D.5` step 3 (`CODE_REVIEW.md:150, 334`).
- **What is wrong:** `D.5` (`line 150`) catches misspelled built-in kinds under `-ignore-missing-schemas` by allowing a skipped resource *"only when its API group has a dot (`monitoring.coreos.com/v1`)"*. Several standard, built-in Kubernetes API groups contain dots and end in `.k8s.io`: `networking.k8s.io` (`Ingress`, `NetworkPolicy`), `rbac.authorization.k8s.io` (`Role`, `RoleBinding`, `ClusterRole`), `storage.k8s.io`, `discovery.k8s.io`, `coordination.k8s.io`, `scheduling.k8s.io`, `admissionregistration.k8s.io` (and `kubeconform -output json` includes `statusSkipped` resources only when `-verbose` is also passed).
- **Concrete failing case:** A chart template has `apiVersion: networking.k8s.io/v1` with typo `kind: Ingres` or `kind: NetworkPolcy`; `kubeconform -ignore-missing-schemas` marks it `statusSkipped`, and because `networking.k8s.io` has a dot, the job lets the broken manifest pass.
- **Suggestion:** Run `kubeconform` with `-verbose -output json`, and reject any `statusSkipped` resource whose API group either has **no dot** (`v1`, `apps/v1`, `batch/v1`, `autoscaling/v2`, `policy/v1`) **or** is one of Kubernetes's built-in `.k8s.io` groups (`networking.k8s.io`, `rbac.authorization.k8s.io`, `storage.k8s.io`, `discovery.k8s.io`, `coordination.k8s.io`, `scheduling.k8s.io`, `admissionregistration.k8s.io`, `autoscaling.k8s.io`, `node.k8s.io`, `certificates.k8s.io`, `events.k8s.io`, `flowcontrol.apiserver.k8s.io`), while still allowing extension/CRD groups such as `gateway.networking.k8s.io`, `*.x-k8s.io`, and third-party domains.
- **Developer response:** **Fix, with a corrected list.** Right that `networking.k8s.io` and the others would slip through. But `autoscaling.k8s.io` is the Vertical Pod Autoscaler's own custom resource, so listing it would fail valid charts. The built-in groups come from Kubernetes' API source, pinned with the schemas. `apiextensions.k8s.io` stays off the list on purpose: the schema repository has none for `CustomResourceDefinition` (404 for 1.35 to 1.37), so a chart that ships its own definitions would fail.
- **Reviewer:** **Accept.** Good catch on both `autoscaling.k8s.io` (VPA CRD) and `apiextensions.k8s.io` (`CustomResourceDefinition` missing from `kubernetes-json-schema`); verified in `swerepo/templates/ci/job-charts/7.yml:49-53, 98-107` and `tests/test_phase13_charts_job.py:324-345`.

---

### Verdict (design round 2)

**Ready to build** (once the owner settles the three Owner choices), folding `P13-D13`–`P13-D16` into build steps 4–6. All four round-1 blockers and all eight round-1 should-fix/suggestion findings are resolved or verified against Helm's and Cargo's behaviour, and `P13-D13`–`P13-D16` are self-contained implementation guards (`helm repo add` before `helm dependency build`, `ci_along` + `ci/workflow@7` / `rebuild.py` inputs for `deploy`, `"."` and `values` path handling in `state.py`, and built-in `.k8s.io` groups in `kubeconform`'s skip filter) that need no further design round before coding starts.

---

## Developer response (design round 2)

All four new findings are fixed in the design above, so nothing is left for the build to remember. D16's list is corrected. No finding is open. The design's ADR is written once the owner settles the three choices, and the build starts after that.

---

## Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-13/design`, in the worktree `.claude/worktrees/v0.2-design`. The design commit is `250048d`; the build is the commits after it, one per step. Read it as `git diff 250048d`, or step by step with `git log --reverse 250048d..`.

Built as designed, with the owner's three choices. What the build added is under **As built** in ADR-20261223-8c26. **First, please say Accept or Maintain on P13-D13 to D16**; each is built as the developer response says.

### Step 1: design rules (d13c313, Change A)

- `agents/block@8`: rules 12 and 13 for everyone, 14 with two or more projects (listed ones, and the root when it holds one). `github/copilot-instructions@3`, `docs/spec@2`, `docs/spec-system@2`.

### Step 2: service boundaries (a6c8f73, Change B)

- `swerepo/boundaries.py` (new): `crossings()` (line 43) reads Python manifests, uv sources (the workspace root's too), requirement files and pytest's `pythonpath`; Go imports (`go_imports()`, line 208), not `go.mod`; Cargo paths, inherited ones included. `check._boundaries()` (line 1093) only warns.
- `--shared` is recorded in `[projects] shared`. **`hygiene/adr-index@3`** leaves shared packages out, since `@2` would ask them for an index they don't have.

### Step 3: observability (00bb236, Change C)

- `docs/observability@1`, `agents/debug-and-trace@1`, `standard.runbooks()` (line 50). The answer refreshes `AGENTS.md` in the same run. `ci/ruff@2` adds S110 and S112 only to Python projects SWERepo starts, recorded with the block's inputs.

### Step 4: the `deploy` component (ed4d19a, Change D.1 to D.4, D.6, D.7)

- `swerepo/deploy.py` (new): `chart_folders()` (line 77) and `find()` (line 94) decide which chart is whose; `init._deploy()` (line 3330) adopts or starts one. `DEFAULT_COMPONENTS` stays the six.
- Starter charts: `deploy/chart`, `deployment`, `service`, `cronjob`, `values-service`, `values-cron`, all `@1`.

### Step 5: the `charts` job (668429b, Change D.5)

- `ci/workflow@7`, with the job in `ci/job-charts@7`. `ci.CHART_TOOLS` (line 148) holds each version's SHA-256 sums for `amd64` and `arm64`; `ChartCheck` (line 1058) is one chart's line in the workflow, validated both ways. Without charts, `workflow_version()` (line 1332) still gives `@5` or `@6`.
- `init` or `update` of `deploy` alone brings the job, `AGENTS.md`'s commands and Copilot's line along, and nothing else of those components (P13-D14).

### Step 6: rules (cba450e, Change D.8, D.9, E.1)

- `prrules._charts()` (line 416): `pr.deploy.<project>` compares the chart recorded at the merge base with the chart now. **`pr.deploy.checks`** is a separate finding for a change to the kube-linter file other than SWERepo's own, since that file covers every chart: it needs a root ADR.
- `swerepo add service --chart`. `hygiene/service-boundaries@1` carries the code of `boundaries.py` word for word (tested), and `hygiene/charts@1` guards the job and the kube-linter file; both are proposed only where they pass.

### Step 7: spec, trials and this file

- Spec 0.33 (new §6.9; §3, §6 to §9, §11, §15, §17, §20, Appendix A), README, changelog, `docs/PROGRESS.md`, the progress entry and the earned spec.
- `tools/released_snapshot.py` covers `@7`, for `tests/released/0.6.0.json` at the release. Doing so showed that `ci/workflow@1` to `@4` took charts and dropped them silently; every version before `@7` now refuses them.

### SeamSpec

SeamSpec's reviewer read the first proposals and asked for stronger tests on all of them; they were strengthened, and the owner then approved them in `seamspec review` (2026-12-23). 40 rules are locked.

| Rule | What it holds |
|---|---|
| `inv_db08a94a`, in place of `inv_4eaaa886` | the six hygiene rules; every check of the old rule is kept |
| `inv_73907857` (critical) | nothing SWERepo ships or writes deploys |
| `inv_7152ab34` | a repository that never asked for `deploy` gets nothing of it |
| `inv_15cd3b49` | the `charts` job fails on an enforced chart without limits, probes or a non-root user |

### What was run

- **The chart tools for real** (macOS builds): Helm 4.3.3 and 3.22.2, kubeconform 0.8.0, kube-linter 0.8.3, against the job's own script. Starter charts pass on both Helms. These fail: missing limits, probes or non-root user, a misspelled kind or field, a chart that doesn't render, bad values in one environment only. Custom resources pass; an adopted chart only warns.
- **Trial on a blank repository:** a Python service, a Go scheduled job and a shared package started in one command with service docs, observability and charts. Their tests pass, as does ruff (golangci-lint wasn't run: it isn't installed here), a second `init` and `update` write nothing, the charts pass on both Helms, and zizmor finds nothing. Then `add service` with and without `--chart`, and `--helm 3`.
- **Trial on a copy of an established monorepo** (five services in Python, Rust and Go, set up with 0.5): `update` brings rule 14 and the review instructions. Two charts of its own are adopted byte for byte and only warn. A branch where one service uses another's code and adds a `PersistentVolumeClaim` gets the boundary warning and the ADR finding, and an ADR in that service's folder satisfies it.
- 105 new tests in `tests/test_phase13_*.py`. The full suite, `ruff check` and `ruff format --check`, and the 40 locked rules pass.

### Not verified here, and for the reviewer

1. **The job's download step has never run.** The Linux builds' addresses answer, and the step is tested with stand-ins, but the first real run is on GitHub. It is planned as a trial there before the release.
2. **A shared package and the new-dependency rule.** A Python service that starts using the repository's own shared package gets "new dependency … needs an ADR"; a Rust one doesn't, since a `path`-only entry is left out. Now that rule 14 sends shared code to such packages, should Python's path dependencies on a shared package be left out too? I'd say yes, in this phase. It changes §6.5, so I left it for this round.
3. **`pr.deploy` reads YAML as text.** `enabled: true` under a `persistence` key is found by its indentation. Is there a common chart layout it misses that Copilot's instructions don't cover?
4. **`hygiene/service-boundaries@1` holds a copy of the check.** A locked rule can't import SWERepo, so a fix to `boundaries.py` needs a new version of the rule. A test keeps the two the same until a release. Acceptable?
5. **The hygiene pack is fixed at six by name** in `inv_db08a94a`, as four were before, so a seventh needs a supersede. I kept it: adding a rule teams will lock should be the owner's decision.

---

## Reviewer findings (code round 1)

### What was checked

- **Design round-2 close-out:** `P13-D13` to `P13-D16` are all marked **Accept** above after verifying each fix in the implementation.
- **Diff and specifications:** Reviewed all seven commits in `git log --reverse 250048d..20003e5` (77 files changed) against the frozen design, `ADR-20261223-8c26` (including *As built*), and `SWEREPO-SPEC.md` v0.33 (§6.2, §6.3, §6.5–§6.9, §7, §8, §9, §11, §15, §17, §20, Appendix A).
- **Automated checks run:** `ruff check .` (clean), `ruff format --check .` (334 files formatted), `swerepo privacy` (nothing found), `seamspec verify --all` (all 40 locked invariants pass, including `inv_db08a94a`, `inv_73907857`, `inv_7152ab34`, and `inv_15cd3b49`), `swerepo check`, and the `pytest` suite (1,909 passed, 1 skipped; the two tests in `P13-F06` invoke real `uv add` over the network, which panics inside an offline sandbox).
- **Non-`deploy` backward compatibility:** Confirmed `ci.workflow_version()` still selects `ci/workflow@5` for Python-only repositories without charts and `ci/workflow@6` for Go/Rust without charts, `ci.settings_version()` keeps `ci/pyproject@1` for existing projects, and `ci/workflow@1`–`@6` all reject `inputs.charts` cleanly (`test_released_snapshot.py`).

### Strengths

1. **Strong, behaviour-level locked invariants.** All four new/replacement SeamSpec tests (`inv_db08a94a`, `inv_73907857`, `inv_7152ab34`, `inv_15cd3b49`) test observable contracts rather than private helpers — in particular, `test_inv_15cd3b49.py` executes the generated bash + `jq` step against a stand-in `kube-linter` that parses the real `.github/swerepo/kube-linter.yaml` parameters and bounds.
2. **Clean opt-in isolation and template freeze discipline.** `OPT_IN = ("deploy",)`, `ci/workflow@7` gated strictly on `bool(inputs.charts)`, `ci/pyproject@2` gated on `dropped_errors` recorded in the block's own inputs, and `tools/released_snapshot.py` covering `@7` keep existing Python, Go, and Rust renders byte-for-byte unchanged.
3. **Careful Go import lexer and starter chart hardening.** `boundaries.go_imports()` tokenizes comments, raw strings, and semicolon-terminated `import` declarations cleanly without external parsers, and the starter `Deployment` / `CronJob` templates meet Kubernetes's Restricted Pod Security Standards out of the box.

---

### Answers to "Not verified here, and for the reviewer"

1. **The `charts` job's Linux download step (`ci/job-charts@7`):** Checked all six archive URLs, tarball filenames (`helm-v<ver>-linux-{amd64,arm64}.tar.gz`, `kubeconform-linux-{amd64,arm64}.tar.gz`, and `kube-linter-linux.tar.gz` / `kube-linter-linux_arm64.tar.gz`), and `tar` extraction paths (`--strip-components=1 "${helm% *}/helm"` vs top-level `kubeconform` and `kube-linter`) against each upstream project's release layout, plus the stand-in test covering `x86_64`, `aarch64`, bad checksums, and unsupported architectures. Running one live GitHub Actions trial before tagging `0.6.0` (so `ci/workflow@7` is verified on a Linux runner before its template freezes) is the right plan.
2. **A shared package and `pr.dependencies` (§6.5):** **Yes — leave internal dependencies on a `[projects] shared` package out of `pr.dependencies` in this phase, for Go as well as Python.** `pr.dependencies` exists to require an ADR for new *external* runtime dependencies (licensing, supply-chain, maintenance surface). Now that rule 14 explicitly directs shared code into `--shared` packages, demanding an ADR every time a Python service depends on `packages/common` (via `file:`, path, `[tool.uv.sources]`, or Poetry `path`) — or a Go service without `go.work` adds `require example.com/shop/packages/common` with a local `replace` — works against rules 12 and 14 and disagrees with Rust (`_crate` already skips `path`-only entries) and `requirements.txt` (`-e ../../packages/common`). Scoping the exemption to dependencies that resolve to a `[projects] shared` folder (leaving unshared sibling dependencies caught by `docs.boundaries` / `hygiene/service-boundaries`) keeps all three stacks consistent; update §6.5 in the same change.
3. **`pr.deploy` reading YAML as text (`deploy.needs_adr` / `deploy._persistence`):** Indentation tracking in `_persistence` handles nested mappings (`postgres.primary.persistence.enabled: true`), list items (`- persistence:`), inline flow maps (`persistence: {enabled: true}`), and comments well. Two common layouts worth tightening while `deploy.py` is fresh:
   - **In templates or `values.yaml` (`volumes:` / `extraVolumes:`):** mounting a pre-provisioned claim with `persistentVolumeClaim:` (without a `kind: PersistentVolumeClaim` object in the chart itself) and operator CRDs' singular `volumeClaimTemplate:` (Prometheus Operator's `Prometheus` / `Alertmanager` `storageSpec`) are unambiguous field names that `_STATEFUL` (`swerepo/deploy.py:172-174`) currently misses because it checks only `kind: PersistentVolumeClaim|StatefulSet` and plural `volumeClaimTemplates:`. Matching `(?:volumeClaimTemplates?|persistentVolumeClaim)\s*:` catches both with negligible false-positive risk.
   - **In `values.yaml`:** a flat dotted key (`persistence.enabled: true`) isn't matched because `_KEY` captures `persistence.enabled` as a single key and checks `"persistence" in names[:-1]`. Splitting `key` on `.` when building `names` (or checking `names[:-1] + key.split(".")[:-1]`) catches dotted keys too. Charts that name the toggle `storage.enabled` or `pvc.enabled` are reasonably left to `github/copilot-instructions@3`.
4. **`hygiene/service-boundaries@1` holding a verbatim copy of `boundaries.py`:** **Acceptable.** Because SeamSpec's locked tests run in the target repository's own Python environment with stdlib + `pytest` only (`inv_db08a94a`) and cannot import `swerepo`, embedding the reader and enforcing parity with `test_the_rule_reads_as_swerepo_does` (`tests/test_phase13_hygiene.py:55-59`) is the right trade-off: `swerepo check` and the locked rule never drift before release, and any post-release change ships as `hygiene/service-boundaries@2` via `outgrown` / supersede, just like `privacy@2`, `adr-index@3`, and `ci-tests@3`. (Do make sure any pre-release fix to `boundaries.py`, such as `P13-F03` and `P13-F04`, lands in `@1` before `0.6.0` tags.)
5. **`inv_db08a94a` fixing the hygiene pack at six rules by name:** **Acceptable.** Every rule in `HYGIENE` is proposed into users' repositories and locked into their CI and pre-commit hooks, so requiring an owner-approved SeamSpec supersede before adding or removing a bundled hygiene rule is a feature, not friction.

---

### Findings

#### P13-F01 · blocker · `--start` with `--shared` or `--charts` fails pre-start `--service-docs` validation after running starters, and prompts then overwrites interactive `--charts` answers

- **File and line:** `swerepo/cli.py:706-708, 725, 731-734, 757, 1032-1046`; `SWEREPO-SPEC.md:430-436`.
- **What goes wrong:** Two `--start` pre-flight / option-merging bugs break §7's rule that wrong usage is refused before any branch or starter runs, or discard a terminal user's answer:
  1. **`_check_started` doesn't subtract `--shared` (or recorded `[projects] shared`) when validating `--service-docs` (`swerepo/cli.py:688, 1032-1046`):** `init.make_plan` (`swerepo/init.py:3728-3730`) rejects `--service-docs` when every listed project is a shared package (`services = [p for p in listed if p not in ctx.shared]`). `_check_started` (`cli.py:1045`) still checks `if service_docs and not listed_after:` without removing `packages` (or `_recorded_shared(path)` when `packages is None`). As a result, `_check_started` lets the command through, `_Setup.step` cuts and switches to `swerepo-setup`, `_start_projects` marks `setup.started_writing()` and runs the starter on disk, and *then* the post-start `make_plan` fails with exit `2` (`UsageError`), stranding the repository on `swerepo-setup` with unrecorded starter files. On line 725, `packages or _recorded_shared(path)` also treats `--shared ""` (`packages == []`, clearing recorded shared packages) as falsy and falls back to `_recorded_shared(path)`, skipping `_docs_question` in a terminal.
  2. **`options["charts"]` collapses `{}` to `None` before starters run (`swerepo/cli.py:708, 731-734, 757`):** Line 708 sets `"charts": {p: kind for p, kind in (wanted or {}).items() if p not in new} or None`. When `--charts` names only folders being started in this run (e.g. `--start services/new=go --charts services/new`), `{...} or None` evaluates to `None` instead of `{}`. In a terminal on a repository that already has an undecided listed project `services/existing` and runs `deploy` (`deploy` recorded, or `--only ci,deploy`), the pre-start `make_plan` sees `charts=None`, assumes `--charts` was omitted, and prompts `"Which projects are deployed with Helm? services/existing [service/cron/none] [service]:"`. Worse, if the user answers `service` or `cron`, `asked["charts"]` records `{"services/existing": "service"}`, and line 757 (`options["charts"] = wanted if wanted is not None else options["charts"]`) immediately overwrites `options["charts"]` with `wanted` (`{"services/new": "service"}`), silently discarding the user's answer and recording `services/existing` under `[deploy] not_deployed`.
- **How to show it:**
  1. In a git repository with one initial commit (`README.md` on `main`), run:
     `swerepo init --start packages/common=go --go-module example.com/shop --shared packages/common --service-docs --yes --no-seamspec --code-owner @dev`
     Output switches `On swerepo-setup, from main.`, runs `go mod init example.com/shop/packages/common`, writes `packages/common/{go.mod,main.go,main_test.go}` on disk, and then exits `2` with `swerepo init: --service-docs gives listed projects their own ADRs and spec: list them with --projects`, leaving the working tree on `swerepo-setup`. (The same happens if `packages/common` was already recorded as `shared` and the user runs `swerepo init --only docs,ci --start go --go-module example.com/root --service-docs --yes`.)
  2. Set up a repository with `services/existing/go.mod` (`swerepo init --only ci --projects services/existing --yes`), then in an interactive terminal run:
     `swerepo init --only ci,deploy --start services/new=go --go-module example.com --charts services/new`
     and press Enter (`service`) at the prompt for `services/existing`, then `y` at `Apply?`. `.swerepo.toml` records `not_deployed = ["services/existing"]` despite the user answering `service`.
- **Concrete fix:**
  1. Pass `packages` into `_check_started`, resolve `active_shared = packages if packages is not None else _recorded_shared(path)` (using the same `if packages is not None` check on line 725), and check `services_after = [p for p in listed_after if p not in active_shared]` for `if service_docs and not services_after:`.
  2. On line 708, preserve an empty dict when `wanted is not None`:
     `"charts": {p: kind for p, kind in wanted.items() if p not in new} if wanted is not None else None`
     (and pass `"helm": helm` whenever `wanted is not None` so `make_plan` activates and validates `deploy` before starters run, without prompting for unmentioned projects).
- **Developer response:** **Fix.** Both reproduced.
  1. `_check_started` leaves shared packages out, whether from `--shared` or recorded, so your first command is refused with nothing written and no branch made. `--shared ""` counts as an answer in both places: one helper, `_shared_after`, replaces the two `or` fallbacks.
  2. `--charts` naming only started folders now reaches the first plan as an empty answer instead of none, so nothing is asked about `services/existing`; it is recorded as not deployed, as `--charts` documents. The last step adds only the started folders' kinds to what the terminal answered, instead of replacing it, so an answer about which chart is a project's own, or its kind, stays. `--helm` goes to both plans.
  Tests: `test_only_shared_packages_listed_is_refused_before_a_starter_runs`, `test_a_started_service_named_in_charts_leaves_no_question`, `test_a_terminals_answer_about_a_chart_survives_a_start`.
- **Reviewer:** **Accept.** Verified in `swerepo/cli.py:686, 705-707, 734, 770-771, 946, 1048-1067, 1110-1116`: `_shared_after` preserves `--shared ""` (`[]`), `_check_started` refuses `--service-docs` before any branch or starter when every listed project is shared, `options["charts"]` keeps `{}` instead of `None`, and terminal chart answers merge cleanly with newly started folders.

#### P13-F02 · should-fix · `charts_hold` proposes `hygiene/charts@1` on repositories where the rule immediately fails, and `swerepo check` omits `.github/swerepo/kube-linter.yaml` when unrecorded

- **File and line:** `swerepo/seamspec_component.py:283-286, 297-308`, `swerepo/init.py:3478-3482`, `swerepo/check.py:2053-2098`; `SWEREPO-SPEC.md:335-338, 800-804`.
- **What goes wrong:**
  1. **`charts_hold` (`swerepo/seamspec_component.py:297-308`) under-checks both `.github/swerepo/kube-linter.yaml` and `swerepo-ci.yml`:** §6.8 states that `hygiene/charts` and `hygiene/service-boundaries` are proposed *"only where they pass"*. `charts_hold` checks only `all(chart.enforce for chart in charts.values())`, `all(check.line in lines for check in deploy.checks(charts))`, and `record is None or (text is not None and fingerprint(text) == record.written)`.
     - When `.github/swerepo/kube-linter.yaml` existed before `deploy` ran (`KEEP`, `"yours"`, so `state.files()` has no record for it and `record is None`), or when its `[files]` entry is absent while the file is missing or contains `exclude:` / omits a required check, `record is None` returns `True`. `init` proposes `hygiene/charts@1` (and `check` reports it as `"not proposed yet"`), and `seamspec verify --proposed` immediately fails.
     - Likewise, when `swerepo-ci.yml` was edited by the team in a way `hygiene/charts@1` rejects while keeping the `CHARTS:` lines intact — for example removing `charts` from `ci-ok`'s `needs:`, adding `continue-on-error: true`, or changing `helm lint --strict` to `helm lint` — `charts_hold` still returns `True` and `init --only seamspec` proposes a failing rule.
  2. **`check._deploy` (`swerepo/check.py:2053-2098`) doesn't check `.github/swerepo/kube-linter.yaml` directly:** Unlike `_github` (which checks `standard.GITHUB_FILES`) and `_agents` (which checks `RUNBOOKS`), `_deploy` checks chart folders and `_charts_job` but relies solely on `_record_findings` for `.github/swerepo/kube-linter.yaml`. If `[deploy.charts]` was recorded by hand in `.swerepo.toml` (as `_undecided` in `init.py:3316` advises) or the `[files]` entry was deleted while `.github/swerepo/kube-linter.yaml` is missing on disk, `swerepo check --ci` reports `deploy` green (`0 missing`), even though `ci/job-charts@7` passes `--config .github/swerepo/kube-linter.yaml` and fails in CI.
- **How to show it:**
  1. Create a repo with `services/api/pyproject.toml`, `.seamspec/config.toml` (with `[runners.pytest]`), and a pre-existing `.github/swerepo/kube-linter.yaml` containing `checks:\n  exclude:\n    - run-as-non-root\n`. Run `make_plan(root, only=["ci", "deploy", "seamspec"], projects=["services/api"], charts={"services/api": "service"})`: `kube-linter.yaml` is `KEEP ("yours")`, `"charts"` is in `plan.seamspec_propose`, and running `hygiene/charts@1` after `apply(plan, root)` exits `1` (`'.github/swerepo/kube-linter.yaml has `exclude`'`). The same happens if `apply(make_plan(root, only=["ci", "deploy"], ...))` runs first, `", charts"` is removed from `ci-ok`'s `needs:` in `swerepo-ci.yml`, and `make_plan(root, only=["seamspec"])` runs (`"charts" in plan.seamspec_propose` is `True`).
  2. Set up `ci,deploy` with `--charts services/api`, delete `.github/swerepo/kube-linter.yaml`, and remove `[files.".github/swerepo/kube-linter.yaml"]` from `.swerepo.toml`: `run_check(root)` emits zero blocking `deploy` findings.
- **Concrete fix:**
  1. In `check._deploy`, when `charts` is non-empty, append `_present(ctx, c, "deploy.kube-linter", deploy.KUBE_LINTER, "kube-linter settings")` (`_without_repeats` already deduplicates `✓`/`✗` against `_record_findings` while keeping `~` when edited).
  2. In `init._hygiene_applies` (`init.py:3478-3482`), compute the effective `kube-linter.yaml` text as this run leaves it (note `"seamspec"` runs before `"deploy"` in `COMPONENTS`, so when `"deploy"` is in `components`, `ctx.charts` is non-empty, and `deploy.KUBE_LINTER` does not already exist on disk, use `ctx.store.latest("deploy", "kube-linter").render({})`, else `ctx.read(deploy.KUBE_LINTER)` if it exists), and have `charts_hold` require `linter_text is not None` and verify both `workflow` and `linter_text` with the same checks `hygiene/charts@1` runs (`_workflow_problems` and `_linter_problems`).
- **Developer response:** **Fix.** Both reproduced.
  1. `charts_hold` now reads the workflow and the kube-linter settings with the rule's own checks, whoever wrote the files. The checks live in `swerepo/chartrule.py`, and `hygiene/charts@1` carries the same text, held together by a test as `boundaries.py` is. `init` gives it the settings as the run leaves them. It also works the other way: an edit the rule allows, such as one more check, no longer stops the proposal.
  2. `deploy.kube-linter` fails `check` when the file is missing, recorded or not, and is said once.
  Tests: `test_charts_waits_for_settings_that_pass_whoever_wrote_them`, two more cases in `test_charts_waits_until_every_chart_enforces`, `test_an_edit_the_charts_rule_allows_doesnt_stop_it`, `test_check_asks_for_the_kube_linter_settings_recorded_or_not`.
- **Reviewer:** **Accept.** Verified in `swerepo/chartrule.py`, `swerepo/seamspec_component.py:284, 297-303`, `swerepo/init.py:3452-3457`, and `swerepo/check.py:2086-2087`: `charts_hold` evaluates both files with the rule's own `chartrule.problems` reader (kept byte-for-byte in sync with `hygiene/charts@1` by `test_the_charts_rule_reads_as_swerepo_does`), and `deploy.kube-linter` catches a missing `.github/swerepo/kube-linter.yaml` whether recorded or not.

#### P13-F03 · should-fix · Three-slash `file:` URLs with `${PROJECT_ROOT}` / `{root:uri}` and legacy `[tool.poetry] name` workspace packages slip past service-boundary checks

- **File and line:** `swerepo/boundaries.py:35, 91, 103` and `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:48, 105, 117`.
- **What goes wrong:**
  1. **Three-slash `file:` URLs with root variables (`boundaries.py:35, 91`):** `_ROOT_VARIABLE` is `r"^(?:\$\{PROJECT_ROOT\}|\{root:uri\})/?"`, and `leads_to` runs:
     `target = _ROOT_VARIABLE.sub("", re.sub(r"^file:(?://(?:localhost)?(?=[/$\{]))?", "", target.strip()))`
     When a PEP 508 dependency uses the three-slash form documented by PDM and accepted by `uv` and Hatch (`billing @ file:` + `///` + `${PROJECT_ROOT}/../billing` or `billing @ file:` + `///` + `{root:uri}/../billing`), the inner `re.sub` strips `file://` and leaves a leading slash (`"/${PROJECT_ROOT}/../billing"`). `_ROOT_VARIABLE` fails to match because of that leading `/`; `os.path.isabs(target)` is `True`; `Path(target).resolve()` resolves under `/` outside `self.root`; and `leads_to` returns `None`, missing the crossing in both `swerepo check` and `hygiene/service-boundaries@1`.
  2. **Legacy Poetry packages referenced by name (`boundaries.py:103`):** `python()` populates `names` only from `_table(..., "project").get("name")`. If a sibling project uses legacy Poetry (`[tool.poetry]\nname = "billing-svc"` without `[project]`) and another project depends on `"billing-svc"` through `[tool.uv.sources]` (`workspace = true`), `names` lacks `"billing-svc"` and misses the crossing.
  Because `hygiene/service-boundaries@1` freezes once `0.6.0` is tagged, fixing both before release avoids shipping an immediate `@2` supersede.
- **How to show it:**
  - Write `services/api/pyproject.toml` with `dependencies = ["billing @ file:" + "///" + "${PROJECT_ROOT}/../billing"]` and `services/billing/pyproject.toml` with `[project]\nname = "billing"`. `boundaries.crossings(root, ["services/api", "services/billing"], [], files)` returns `[]` instead of `[Crossing("services/api", "services/billing", "services/api/pyproject.toml")]`.
  - Write a root `[tool.uv.workspace]\nmembers = ["services/*"]`, `services/billing/pyproject.toml` with `[tool.poetry]\nname = "billing-svc"\nversion = "0.1.0"`, and `services/api/pyproject.toml` with `dependencies = ["billing-svc"]` and `[tool.uv.sources]\nbilling-svc = { workspace = true }`. `boundaries.crossings(...)` returns `[]`.
- **Concrete fix:**
  - Change `_ROOT_VARIABLE` to `re.compile(r"^/?(?:\$\{PROJECT_ROOT\}|\{root:uri\})/?")` (a real absolute `file:` URL still has no `${PROJECT_ROOT}` or `{root:uri}` after `/`, so `_ROOT_VARIABLE` leaves `/abs/path` untouched for `os.path.isabs`), and in `python()` read `name = _table(doc, "project").get("name") or _table(doc, "tool", "poetry").get("name")`. Mirror both in `swerepo/templates/seamspec/hygiene-service-boundaries/1.py`.
- **Developer response:** **Fix**, as you suggest, in `boundaries.py` and in `hygiene/service-boundaries@1`. Tests: two more cases in `test_each_way_python_declares_anothers_code`, and `test_a_workspace_member_is_found_by_its_name`.
- **Reviewer:** **Accept.** Verified in `swerepo/boundaries.py:33, 108-115` and `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:47, 122-129`, with tests covering three-slash `${PROJECT_ROOT}`, three-slash `{root:uri}`, and `[tool.poetry] name`.

#### P13-F04 · should-fix · Virtual workspace root manifests (`[tool.uv.workspace]` and virtual `[workspace]`) are counted as a standalone root project for observability, Rule 14, and service boundaries

- **File and line:** `swerepo/init.py:925, 1126`, `swerepo/check.py:1100`, `swerepo/seamspec_component.py:293`, `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:344` (compare `swerepo/deploy.py:63-68` and `swerepo/templates/seamspec/hygiene-charts/1.py:187-199`).
- **What goes wrong:** `deploy.root_is_project` and `hygiene/charts@1`'s `_root_project` accurately treat a virtual `uv` workspace root (`pyproject.toml` with `[tool.uv.workspace]` and no `[project]` / `[tool.poetry]`, `setup.py`, or `requirements.txt`) or an all-listed virtual Cargo workspace (`Cargo.toml` with `[workspace]` and no `[package]`) as having **no** root project. In contrast, `_telemetry_names` (`init.py:925`), `_several_projects` (`init.py:1126`), `check._boundaries` (`check.py:1100`), `ssc.boundaries_hold` (`seamspec_component.py:293`), and `hygiene/service-boundaries@1` (`_crossings`, line 344) check `any(p.path == "." for p in detection.projects)` or `any((root / name).is_file() for name in MANIFESTS)`, counting the virtual workspace manifest `"."` as a project of its own:
  1. `docs/OBSERVABILITY.md` (`_telemetry_names` / `_telemetry`, `init.py:922-937`) lists `- `<repo>`: the root` under `## Service names` for a virtual workspace root that runs no service (and if a real service is named `services/<repo>`, disambiguates its `OTEL_SERVICE_NAME` and starter chart `serviceName` / chart name to `services-<repo>` to avoid colliding with the phantom root).
  2. With a virtual `uv` workspace at the root and only **one** real service (`--projects services/api`), `_several_projects` adds multi-service Rule 14 to `AGENTS.md` and Copilot's instructions, `check` reports `no project uses another's code (2 projects)`, and `init` proposes `hygiene/service-boundaries@1`.
- **How to show it:**
  - Create a git repository `ws` with `pyproject.toml` containing only `[tool.uv.workspace]\nmembers = ["services/*"]\n`, `services/api/pyproject.toml` (`name = "api"`), and `.seamspec/config.toml` (`[runners.pytest]`).
  - Run `make_plan(root, only=["docs", "agents", "ci", "seamspec"], projects=["services/api"], observability=True)`:
    - `ci` says `no root project: jobs for services/api`;
    - yet `AGENTS.md` gets Rule 14, `docs/OBSERVABILITY.md` lists `- `ws`: the root` beside `- `api`: `services/api``, `plan.seamspec_propose` includes `"service-boundaries"`, and `run_check(root)` prints `docs.boundaries: no project uses another's code (2 projects)`.
- **Concrete fix:** Use one root-project predicate — `deploy.root_is_project(root, listed, files)` (or a shared helper in `ci` / `detect` that also covers an unlisted Python root manifest when `[project]` / `[tool.poetry]` / `setup.py` / `requirements.txt` is present) — in `_telemetry_names`, `_several_projects`, `check._boundaries`, and `ssc.boundaries_hold`, and use `hygiene/charts@1`'s `_root_project(root, listed)` in `hygiene/service-boundaries@1` (`_crossings`).
- **Developer response:** **Fix.** `deploy.root_is_project` is the one answer now, in `_telemetry_names`, `_several_projects`, `check` and `boundaries_hold`; the locked rule has `hygiene/charts@1`'s `_root_project`. One more effect: a root with only a `package.json`, or a `pyproject.toml` with nothing but tool settings, doesn't count as a project either. `test_when_the_root_holds_a_project` compares SWERepo and both rules over twelve layouts; `test_a_workspace_manifest_at_the_root_is_no_service` runs your example.
- **Reviewer:** **Accept.** Verified across `swerepo/init.py:925, 1123-1126`, `swerepo/check.py:1101-1102`, `swerepo/seamspec_component.py:293`, and `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:351-424`, plus the 12-layout parity test in `tests/test_phase13_hygiene.py:64-99`.

#### P13-F05 · should-fix · `deploy.parse` silently maps `--charts /` and `--charts =cron` to the root project `"."`, and `deploy.commands` disagrees with `SWEREPO-SPEC.md` §6.6

- **File and line:** `swerepo/deploy.py:165-166, 252-260`; `SWEREPO-SPEC.md:299`.
- **What goes wrong:**
  1. **`deploy.parse` (`swerepo/deploy.py:254`):**
     `folder, kind = folder.strip().strip("/") or ".", kind.strip()`
     When the caller passes `--charts .` or `--charts .=cron`, `folder.strip().strip("/")` is already `"."`. The `or "."` fallback therefore fires **only** when the folder part is empty or consists solely of slashes (`--charts /`, `--charts ///=service`, `--charts =cron`, `--charts services/api,=cron`), silently targeting the root project `"."` instead of raising `ValueError` (compare `P12-F12`, where `--projects /` is rejected, and `start.parse(["=go"])`, which raises `StartError`).
  2. **`deploy.commands` vs §6.6 (`swerepo/deploy.py:165-166`, `SWEREPO-SPEC.md:299`):**
     `SWEREPO-SPEC.md` §6.6 (`line 299`) states: *"With `deploy`, each chart's `helm lint --strict` and `helm template … | kube-linter` lines are listed too (v0.6)."* In code, `deploy.commands` emits `kube-linter lint --config .github/swerepo/kube-linter.yaml <chart>` directly on the folder (without `helm template` and without `--fail-if-no-objects-found`). Beyond the spec mismatch, `kube-linter lint <chart>` renders templates with KubeLinter's embedded Helm v3 Go library rather than the local `helm` binary (Phase 13 defaults to Helm 4) and exits `0` when a chart renders zero objects.
- **How to show it:**
  - `deploy.parse("/")` returns `{".": "service"}` and `deploy.parse("=cron")` returns `{".": "cron"}` instead of raising `ValueError`.
  - Compare `deploy.commands({"services/api": Chart("services/api/chart", "service", True)})` (`kube-linter lint --config .github/swerepo/kube-linter.yaml services/api/chart`) with `SWEREPO-SPEC.md:299` (`helm template … | kube-linter`) and `swerepo/templates/ci/job-charts/7.yml:115` (`--fail-if-no-objects-found ... -`).
- **Concrete fix:**
  1. In `deploy.parse`, drop `or "."` (`folder, kind = folder.strip().strip("/"), kind.strip()`), which keeps `.` and `.=cron` working while `ci.valid_folder("")` rejects `/`, `///`, and `=cron` with `ValueError`.
  2. Either emit `helm template check {check.path} | kube-linter lint --fail-if-no-objects-found --config {KUBE_LINTER}{skip} -` in `deploy.commands` (matching §6.6 and `ci/job-charts@7`, and rendering with the installed `helm` binary), or, if the shorter directory command is deliberate, add `--fail-if-no-objects-found` and update `SWEREPO-SPEC.md:299` to match.
- **Developer response:** **Fix.**
  1. `deploy.parse` refuses an empty folder; `.` and `./` still name the root (`test_an_empty_folder_isnt_the_root`).
  2. The first option: `helm template check <chart> | kube-linter lint --fail-if-no-objects-found … -`. Run with the real tools on the trial repository's three starter charts (Helm 4.3.3 and 3.22.2, kube-linter 0.8.3): it passes, and it fails when nothing renders.
- **Reviewer:** **Accept.** Verified in `swerepo/deploy.py:165-170, 250`, `SWEREPO-SPEC.md:288`, `tests/test_phase13_charts_job.py:95-97`, and `tests/test_phase13_deploy.py:381-385`.

#### P13-F06 · suggestion · Two Phase 13 unit tests run real `uv add` against PyPI, and `Chart.lock` URL extraction in `ci/job-charts@7` misses single-quoted YAML strings

- **File and line:** `tests/test_phase13_boundaries.py:287-297`, `tests/test_phase13_observability.py:155-174`, `swerepo/templates/ci/job-charts/7.yml:82`.
- **What goes wrong:**
  1. **Unstubbed `--start ...=python` in unit tests:** Unlike `tests/test_phase12_start.py` (`staged` fixture) and `tests/test_phase13_deploy_rules.py:151` (`fake_uv` fixture), `test_a_folder_started_in_the_same_run_can_be_shared` and `test_only_a_project_swerepo_starts_reports_dropped_errors` invoke `--start ...=python` without stubbing `start._stage` / `starting.run`. Each run executes real `uv init`, `uv add --no-sync --dev pytest ruff`, and `uv sync --locked` three times, reaching the network / `uv`'s system-configuration runtime and failing in offline or sandboxed test runs (`uv init failed (exit status 101): Tokio executor failed`).
  2. **Single-quoted `repository:` URLs in `Chart.lock` (`ci/job-charts@7`, line 82):**
     `sed -nE 's/^[ -]*repository: *"?(https:[^" ]+)"?.*$/\1/p' "$chart/Chart.lock"`
     matches unquoted and double-quoted URLs, but skips single-quoted YAML (`repository: 'https://charts.example.com/x'`, produced by some YAML formatters / editors), causing `helm dependency build` to fail without registering the repo.
- **How to show it:**
  - Run `pytest tests/test_phase13_boundaries.py -k test_a_folder_started_in_the_same_run_can_be_shared` in an offline / sandboxed environment: `uv init` exits `101`.
  - Run `sed -nE 's/^[ -]*repository: *"?(https:[^" ]+)"?.*$/\1/p'` on `  repository: 'https://charts.example.com/x'`: outputs nothing.
- **Concrete fix:**
  1. Use a `fake_uv` / `staged` fixture in both unit tests (in `test_only_a_project_swerepo_starts_reports_dropped_errors`, `ruff check --no-cache .` on line 171 still tests the real `ruff` binary against the generated `ci/pyproject@2` block).
  2. In `swerepo/templates/ci/job-charts/7.yml:82`, match single quotes too before `@7` freezes: `sed -nE "s/^[ -]*repository: *['\"]?(https:[^'\" ]+)['\"]?.*$/\1/p" "$chart/Chart.lock"`.
- **Developer response:** **Fix.**
  1. The `staged` fixture moved to `conftest.py`, and both tests use it.
  2. The job takes single-quoted URLs too; the test's `Chart.lock` now has all three styles.
- **Reviewer:** **Accept.** Verified in `tests/conftest.py:48-70`, `tests/test_phase13_boundaries.py:296`, `tests/test_phase13_observability.py:166`, and `swerepo/templates/ci/job-charts/7.yml:83` (see `P13-F09` for invoking `ruff` via `sys.executable -m ruff` in `test_phase13_observability.py`).

---

### Verdict (code round 1)

**Not ready to merge yet.** The architecture, templates, and four locked SeamSpec rules are clean and well-tested, and `P13-D13`–`P13-D16` are all closed. Resolve **`P13-F01`** (blocker: `--start` pre-flight validation with `--shared` / `--service-docs` and interactive `--charts` option merging) and **`P13-F02`–`P13-F05`** (should-fix: `charts_hold` pre-proposal check and `check._deploy` `kube-linter.yaml` presence, three-slash `file:` root-variable URLs and Poetry names in `boundaries.py` + `hygiene/service-boundaries@1`, virtual workspace root handling across observability/Rule 14/boundaries, and `deploy.parse` / `deploy.commands` vs §6.6), plus your proposed §6.5 exemption for `--shared` packages in `pr.dependencies` if you take item 2 above, before `0.6.0` freezes the new `@1`, `@2`, `@3`, `@7`, and `@8` templates.

---

## Developer response (code round 1)

All six findings are fixed, each with a test. Putting each old behaviour back, one at a time, makes at least one of the new tests fail (16 of 16).

On your answers to the open points:

- **2, shared packages:** done in this phase, for Python and Go (`prrules._from_shared`, §6.5, the ADR's "As built"). One thing is stricter than you describe. In Python the name isn't enough: every source the manifest gives the dependency has to lead into the shared folder. A package with the same name from an index is somebody else's and still needs its ADR, also when it replaces the shared one later (`test_a_shared_package_needs_no_adr`, `test_a_shared_package_replaced_by_one_from_an_index_is_new`). A Go module counts by its path.
- **3, YAML as text:** `volumeClaimTemplate`, a mounted `persistentVolumeClaim` and the dotted `persistence.enabled` are found now.
- **1, 4 and 5:** nothing to change. The trial on GitHub stays planned before the release. F03 and F04 are in `hygiene/service-boundaries@1` itself.

**For your second look:** `boundaries.py`'s Python part is split into `package_names` and `python_declared`, so the dependency rule can ask where a name comes from; and `hygiene/charts@1`'s functions were reordered, with no change to what they check.

**What was run:** the full suite (all tests pass), `ruff check` and `ruff format --check`, the 40 locked rules, `swerepo privacy`, and the new chart commands with the real tools.

---

## Reviewer findings (code round 2)

### What was checked

- **Round-1 findings (`P13-F01` to `P13-F06`):** All six are marked **Accept** above after checking each fix and its regression tests in `git diff 20003e5..999bd1b`.
- **New modules and refactors in `999bd1b`:**
  - `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/1.py`: clean extraction; `chartrule.problems` and `hygiene/charts@1` share the exact same reader (`test_the_charts_rule_reads_as_swerepo_does`), and `init._hygiene_applies` passes the planned or on-disk `kube-linter.yaml` text cleanly.
  - `swerepo/deploy.py` (`_STATEFUL` and `_persistence`): `volumeClaimTemplate`, `persistentVolumeClaim`, and dotted `persistence.enabled: true` keys all work as specified in `SWEREPO-SPEC.md` §6.5.
  - `swerepo/boundaries.py` (`package_names` / `python_declared` split) and `swerepo/prrules.py` (`_AtBase` / `_from_shared`): requiring every source of a Python dependency to resolve into a shared folder is the right design; probing `merge_base` vs working-tree transitions, Poetry 2.0 manifests, and `setup.py` shared packages uncovered `P13-F07` and `P13-F08` below.
- **Automated checks run:** `ruff check .` (clean), `ruff format --check .` (335 files formatted), `swerepo privacy` (nothing found), `seamspec verify --all` (40 invariants passed), and `pytest` (1,959 passed, 1 skipped with `.venv/bin` on `PATH`; see `P13-F09`).

---

### Findings

#### P13-F07 · should-fix · `prrules._new_dependencies` and `_AtBase` read the working tree's `.swerepo.toml`, file list, and current working directory instead of the merge base's

- **File and line:** `swerepo/prrules.py:324-331, 355-366, 379-381`; `swerepo/boundaries.py:66, 83`.
- **What goes wrong:** `_new_dependencies` constructs `then = _AtBase(before, [".", *listed], list(ctx.detection.files))` using the **working tree's** `listed` (`ctx.state.projects_listed`) and `files` (`ctx.detection.files`), passes `Path(".")` (the caller's current working directory, not `ctx.root`) to `super().__init__`, and gates the merge-base subtraction on line 379 with `if shared and new:` using only the **working tree's** `shared` (`ctx.state.projects_shared`):
  1. **Retiring / deleting a shared package and replacing it with an index package of the same name in one pull request:** When a pull request removes `packages/common/` (updating `.swerepo.toml` so `packages/common` is no longer in `listed` / `shared`) and changes `services/api/pyproject.toml` from `common @ file:../../packages/common` to `common>=2.0` from an index (or does the equivalent in `go.mod`), `shared` in the working tree is now `[]` (or lacks `"packages/common"`) and `then.projects` lacks `"packages/common"`. Line 379 skips stripping `"common"` from `old` (or `then.owner` no longer recognizes `"packages/common"`), leaving `"common"` in `old` so `new - old` is empty and **no ADR is asked** — bypassing the index-replacement rule whenever the retired shared folder is cleaned up in the same pull request.
  2. **Working-tree filesystem leaks in `_AtBase`:** `_AtBase.__init__` passes `Path(".")` instead of `ctx.root` (so `swerepo check --base main --path <dir>` from another working directory resolves `self.root` in `leads_to` / `owner` against the caller's CWD), passes `ctx.detection.files` instead of `merge_base`'s `git ls-tree` file list (so `_AtBase._requirement_files` misses a `requirements.txt` deleted in the PR), and inherits `Repository.owner` (`boundaries.py:66`), which calls `(self.root / f / name).is_file()` on disk rather than checking `merge_base`'s file list.
- **How to show it:**
  - On `main`, commit a repository set up with `projects = ["services/api", "packages/common"]`, `shared = ["packages/common"]`, `packages/common/pyproject.toml` (`name = "common"`), and `services/api/pyproject.toml` (`dependencies = ["common @ file:../../packages/common"]`).
  - On a `feature` branch, delete `packages/common/`, run `apply(make_plan(root, only=["docs", "ci"], projects=["services/api"], shared=[]), root)`, and change `services/api/pyproject.toml` to `dependencies = ["common>=2.0"]`.
  - `run_check(root, only=["docs"], base="main")` emits **no** `pr.dependencies.services/api` finding, even though `services/api` just replaced an in-repo shared package with an external index package.
- **Concrete fix:**
  - Parse `merge_base`'s `.swerepo.toml` (as `_charts` already does at `swerepo/prrules.py:456-459`: `State.parse(before(FILE_NAME) or "")`, catching `StateError`) to obtain `base_listed` and `base_shared`, and read `at_base` from `ctx.git("ls-tree", "-r", "-z", "--name-only", merge_base)` once (reusing it for `Cargo.toml` on line 385).
  - Pass `ctx.root`, `[".", *base_listed]`, and `at_base` into `_AtBase`, check file existence in `_AtBase` against `set(at_base)` rather than `(self.root / ...).is_file()`, and gate the two subtractions independently:
    ```python
    if base_shared and (old & new):
        old -= _from_shared(then, project, where, base_shared, old & new)
    if shared and new:
        new -= _from_shared(now, project, where, shared, new)
    ```
- **Developer response:** **Fix.** Your example is a test, for Python and for Go. The base's own `.swerepo.toml`, file list and texts are read once per run (`prrules._Base`), from `ctx.root`; `Repository.holds` replaces the look on disk, in the locked rule too. Two things differ from your fix:
  1. "Was shared" means shared at the base **or** now. With the base's list alone, a package recorded as shared in the change that also replaces it would go unnoticed.
  2. With the subtraction as you wrote it, a package dropped from `shared` but still used from the same folder would ask for an ADR, though the dependency didn't change. Only one that no longer comes from that folder is new; `docs.boundaries` already covers the other case while the folder stays listed.
  Tests: `test_a_retired_shared_package_replaced_by_one_from_an_index_is_new`, `test_a_retired_go_module_replaced_by_a_published_one_is_new`, `test_a_package_replaced_in_the_change_that_records_it_as_shared_is_new`, `test_a_package_no_longer_shared_is_no_new_dependency_while_its_the_same_folder`, `test_an_absolute_url_is_read_from_the_repository_whatever_the_current_folder`, `test_the_merge_bases_files_are_its_own_not_the_ones_on_disk`.
- **Reviewer:** **Accept.** `_Base` (`swerepo/prrules.py:325-373`) reads `merge_base`'s `.swerepo.toml`, `git ls-tree` file list, and file contents from `ctx.root` without probing the working tree (`_AtBase.holds` overrides `Repository.holds`, mirrored in `hygiene/service-boundaries@1`). Both intentional differences are strictly better than the round-2 suggestion: `self.ever` catches a package recorded as `--shared` and swapped for an index dependency in the same change, and subtracting `moved - _from_shared(self.still, ...)` avoids demanding a `pr.dependencies` ADR when a folder is merely unshared while the dependency still resolves into that folder (`docs.boundaries` covers the local crossing).

#### P13-F08 · should-fix · `boundaries.python_declared` and `prrules._from_shared` demand an ADR for Poetry 2.0 PEP 621 + `[tool.poetry.dependencies]` path dependencies and `setup.py`-only shared packages

- **File and line:** `swerepo/boundaries.py:118-137`, `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:132-151`, `swerepo/prrules.py:338-345`.
- **What goes wrong:** Two valid Python shared-package setups falsely fail `pr.dependencies` even though every source points into `[projects] shared`:
  1. **Poetry 2.0 (`[project].dependencies` + `[tool.poetry.dependencies]` `path` override, `boundaries.py:123-134`):** Poetry 2.0+ declares runtime dependencies in PEP 621 `[project]\ndependencies = ["common (>=0.1.0,<0.2.0)"]` and enriches local path dependencies in `[tool.poetry.dependencies]\ncommon = { path = "../../packages/common", develop = true }` (just as `uv` pairs `[project].dependencies` with `[tool.uv.sources]`). In `Repository.python_declared`, the `_python_dependencies(data)` loop checks only `self._uv_sources(project, data)`. Because `[tool.uv.sources]` is empty in a Poetry project, `_python_dependencies` yields `("common", None, manifest)`, and then `_poetry_sources(data)` yields `("common", "packages/common", manifest)`. `_from_shared` collects `sources["common"] = [False, True]`, evaluates `all([False, True])` as `False`, and demands an ADR — while `docs.boundaries` simultaneously reports `projects use only shared packages' code`.
  2. **`setup.py`-only shared packages (`swerepo/prrules.py:338-340`):** `_from_shared` short-circuits with:
     ```python
     names = repo.package_names()
     if not any(names.get(name) in shared for name in candidates):
         return set()
     ```
     `--projects` and `--shared` accept `setup.py` projects without a `pyproject.toml`, while `repo.package_names()` reads only `pyproject.toml` (`[project].name` and `[tool.poetry].name`). When `packages/common` is a `setup.py` project (or omits a static `name` in `pyproject.toml`) and `services/api/pyproject.toml` depends on `common @ file:../../packages/common` or `[tool.uv.sources]\ncommon = { path = "../../packages/common" }`, `python_declared` resolves `other` directly to `"packages/common"`, yet line 339 bails out early with `set()` and demands an ADR.
- **How to show it:**
  1. On a branch off `main` with `shared = ["packages/common"]` (`packages/common/pyproject.toml` has `name = "common"`), write `services/api/pyproject.toml` with `[project]\nname = "api"\nrequires-python = ">=3.12"\ndependencies = ["common (>=0.1.0,<0.2.0)"]\n[tool.poetry]\nversion = "0.1.0"\n[tool.poetry.dependencies]\ncommon = { path = "../../packages/common", develop = true }\n`. `run_check(root, only=["docs"], base="main")` fails with `pr.dependencies.services/api: new dependency common in services/api needs an ADR`.
  2. Replace `packages/common/pyproject.toml` on `main` with `packages/common/setup.py` (`setup(name="common", version="0.1.0")`) and add `dependencies = ["common @ file:../../packages/common"]` to `services/api/pyproject.toml` on a branch: `run_check(root, only=["docs"], base="main")` fails with `new dependency common in services/api needs an ADR`.
- **Concrete fix:**
  1. In `Repository.python_declared` (`swerepo/boundaries.py:118-137`, mirrored in `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:132-151`), collect `poetry` entries by package name from `_poetry_sources(data)`; in the `_python_dependencies(data)` loop, when `url is None and name not in sources and name in poetry`, `continue` so `[tool.poetry]` supplies that package's source(s) (which still yields `(name, None, manifest)` if any Poetry multi-source entry lacks `path`, preserving the platform-index check).
  2. In `prrules._from_shared` (`swerepo/prrules.py:338-340`), remove `if not any(names.get(name) in shared for name in candidates): return set()` (`names` is still passed to `python_declared` for `workspace = true`, and `all(sources.get(name) or [False])` still requires every declared source of `name` in `path` to resolve into `shared`).
- **Developer response:** **Fix.**
  1. Poetry 2's tables, in `boundaries.py` and the locked rule, but narrower than you suggest: only Poetry's table for the *same place* supplies the source (`[tool.poetry.dependencies]` for `[project]`'s lists, a group's own table for that group). With entries collected from every group, a path in the `dev` group would excuse a runtime dependency that comes from an index.
  2. The early return is gone, so a package with only a `setup.py` counts by where the dependency leads.
  Tests: four more cases in `test_a_shared_package_needs_no_adr` (two that need none, two that still do), and `test_a_shared_package_with_only_a_setup_py_needs_no_adr`.
- **Reviewer:** **Accept.** Verified in `swerepo/boundaries.py:127-137, 271-287`, `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:141-151, 285-301`, and `swerepo/prrules.py:376-388`. Narrowing `in_poetry` to Poetry's table for the *same place* (`[tool.poetry.dependencies]` for `[project]`'s lists, `[tool.poetry.group.<name>.dependencies]` for `[dependency-groups].<name>`) matches Poetry 2's enrichment rules and closes a cross-group loophole where a `path` in `dev` would otherwise have excused an index runtime dependency; dropping the early `package_names()` return lets `setup.py`-only shared packages count by where the dependency leads.

#### P13-F09 · suggestion · `test_only_a_project_swerepo_starts_reports_dropped_errors` invokes bare `ruff` instead of `sys.executable -m ruff`

- **File and line:** `tests/test_phase13_observability.py:182` (compare `.seamspec/tests/test_inv_db08a94a.py:45`).
- **What goes wrong:** Line 182 runs `subprocess.run(["ruff", "check", "--no-cache", "."], ...)`. When the test suite is invoked directly via `.venv/bin/pytest` without `.venv/bin` prepended to `PATH`, this raises `FileNotFoundError: [Errno 2] No such file or directory: 'ruff'`.
- **How to show it:** Run `PATH="/usr/bin:/bin" ./.venv/bin/pytest tests/test_phase13_observability.py -k test_only_a_project_swerepo_starts_reports_dropped_errors`.
- **Concrete fix:** Invoke `[sys.executable, "-m", "ruff", "check", "--no-cache", "."]` as `test_inv_db08a94a.py:45` does.
- **Developer response:** **Fix**, as you suggest. The test failed with your command before, and passes with it now.
- **Reviewer:** **Accept.** Verified in `tests/test_phase13_observability.py:185` (`PATH="/usr/bin:/bin" ./.venv/bin/pytest tests/test_phase13_observability.py -k test_only_a_project_swerepo_starts_reports_dropped_errors` passes).

---

### Verdict (code round 2)

**Not ready to merge yet.** All six round-1 findings (`P13-F01` to `P13-F06`), `swerepo/chartrule.py`, and the YAML state/persistence checks are cleanly resolved and verified. Fix **`P13-F07`** and **`P13-F08`** in the new `prrules._from_shared` / `boundaries.python_declared` shared-package exemption (keeping `hygiene/service-boundaries@1` in sync before `0.6.0` tags), and optionally **`P13-F09`**.

---

## Developer response (code round 2)

All three findings are fixed, each with a test that failed before the fix. P13-F07 and P13-F08 differ from your suggested fix in one place each; the reasons are under the findings.

**For your next look:** `prrules._Base` (what the merge base held, and `outside`, which leaves the shared packages out), `Repository.holds`, and the third value `_python_dependencies` gives. The last two are in `hygiene/service-boundaries@1` too, held to `boundaries.py` by its test.

**What was run:** the full suite (all tests pass), `ruff check` and `ruff format --check`, the 40 locked rules, and `swerepo privacy`. Ten old behaviours were put back one at a time in copies; the tests catch each one.

---

## Reviewer findings (code round 3)

### What was checked

- **Round-2 findings (`P13-F07` to `P13-F09`):** All three are marked **Accept** above after checking `git diff 999bd1b..a3b6633`, the new tests in `tests/test_phase13_boundaries.py`, and the updates to `SWEREPO-SPEC.md` (§6.5) and `ADR-20261223-8c26` ("As built"). Both deliberate refinements (`_Base.ever` / `_Base.still` in `P13-F07` and group-scoped Poetry 2 matching in `P13-F08`) hold up under edge-case testing (retiring or moving a shared folder, recording and replacing a shared package in one change, unsharing without changing the target folder, `uv` workspaces, Poetry 1 & 2, `setup.py`-only shared packages, Go modules, and `hygiene/service-boundaries@1` verbatim parity via `test_the_rule_reads_as_swerepo_does`).
- **Automated checks run:** `ruff check .` (clean), `ruff format --check .` (335 files formatted), `swerepo privacy` (nothing found), and `pytest -n auto .seamspec/tests/ tests/` (`2,187 passed, 2 skipped`, covering the full test suite and all 40 locked SeamSpec invariant files).

---

### Findings

#### P13-F10 · suggestion · `boundaries._requirement_paths` omits non-path lines in `requirements*.txt`, allowing a `file:` line to mask a same-name index or `https://` line in the same file

- **File and line:** `swerepo/boundaries.py:139-141, 298-311` (mirrored in `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:153-155, 312-325`).
- **What goes wrong:** `Repository.python_declared` documents that it yields `(name, None, where)` whenever a declared source comes from an index or outside URL, so `prrules._from_shared`'s `all(sources.get(name) or [False])` demands an ADR if *any* platform or source entry for `name` comes from outside `[projects] shared` (`test_a_shared_package_needs_no_adr` tests this for `uv` markers and Poetry `platform` lists). For `requirements*.txt`, however, `python_declared` iterates `_requirement_paths(self.text(path))`, which yields **only** local paths and `file:` URLs and yields nothing for index or `https://` lines. When `requirements.txt` contains **only** `common==1.0`, `sources.get("common")` is `None` and `[False]` catches it; when the same `requirements.txt` contains both a shared `file:` line and a platform-conditional index (or `https://`) line for the same package name, `sources["common"]` is `[True]` instead of `[True, False]`, and no ADR is asked.
- **How to show it:** In the `released` fixture (`shared = ["packages/common"]`), write `services/api/requirements.txt` with:
  ```text
  common @ file:../../packages/common ; sys_platform == "linux"
  common==1.0 ; sys_platform == "darwin"
  ```
  `run_check(root, only=["docs"], base="main")` emits no `pr.dependencies.services/api` finding, even though `darwin` installs `common==1.0` from PyPI.
- **Concrete fix:** In `_requirement_paths` (`swerepo/boundaries.py:298-311` and `hygiene/service-boundaries@1`, before `0.6.0` freezes `@1`; or defer to Phase 14 if left out of `@1`), allow the second element to be `str | None` (guarded by `self.leads_to(project, target) if target is not None else None` at line 141): match `named` on `@\s*(\S+)` yielding `named[2] if named[2].startswith("file:") else None`, and add a final `elif` for plain named requirements (`not line.startswith("-")` and not a bare URL/VCS reference and `match := _NAME.match(target)`) yielding `(_normal(match[1]), None)` (`crossings()` ignores `other is None`, so `docs.boundaries` is unaffected).
- **Developer response:** **Fix**, now rather than in Phase 14, as `hygiene/service-boundaries@1` can't change once 0.6.0 is out. As you suggest, in both copies: a requirements file now gives every named line, with no project for an index or another address. A name counts only when a version, a marker, extras or the line's end follows it, so an archive's path (`common/dist/other.whl`) or a bare address isn't taken for a package. Tests: three more cases in `test_a_shared_package_needs_no_adr` (your example, an `https://` address, and lines that name no source); the first two failed before.

---

### Verdict (code round 3)

**Ready to merge** (once **`P13-F10`** is either taken or deferred to Phase 14; no blockers or `should-fix` findings remain). All nine earlier code-review findings (`P13-F01` to `P13-F09`) and all 16 design-review findings (`P13-D01` to `P13-D16`) are resolved and verified, all 40 locked SeamSpec rules and the full test suite pass, and `SWEREPO-SPEC.md` (v0.33) and `ADR-20261223-8c26` match the implementation.

---

## Developer response (code round 3)

P13-F10 is fixed, so nothing is deferred and the review is closed, as your verdict allows. You haven't seen this last fix.

**What was run:** the full suite (all tests pass), `ruff check` and `ruff format --check`, the 40 locked rules, and `swerepo privacy`.

**Still not verified:** the `charts` job has never run on a GitHub runner. A trial there comes before 0.6.0.
