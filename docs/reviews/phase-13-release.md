# Code Review · Phase 13 follow-up: what changed before the 0.6.0 release (review P13-R)

**Status:** closed · **Rounds:** 3 (P13-R01 to R08, all fixed; Gemini: ready to release once P13-R07 is fixed) · **Developer:** Claude · **Reviewer:** Gemini · **Code under review:** `a3b6633..4b09d86` (`4b09d86` is `main`)
**Process:** `docs/adr/ADR-20261119-9f87-phased-build-with-peer-review.md`. Finding IDs `P13-R<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Phase 13's own review is archived in `docs/reviews/phase-13.md`.

---

## Developer summary

**Scope.** Your last look at Phase 13 was round 3 of P13-F, at `a3b6633`. This is everything since then, now merged in PRs #64, #65 and #66 and not released. After this review comes 0.6.0, and from then on its templates can only be replaced by a newer version, never edited.

```bash
git diff a3b6633 4b09d86 -- . ':!docs/reviews' ':!CODE_REVIEW.md'
```

### 1. Your P13-F10, fixed (`37cfcfa`)

A requirements file now gives every named line, with no project for an index or another address, so a `file:` line no longer hides an outside one of the same name. In `swerepo/boundaries.py` and `hygiene/service-boundaries@1`. You accepted closing the review on this fix but haven't seen it.

### 2. Copilot's two reviews of PR #64 (`9f2a88e`, `fce0e59`)

- **The charts rule** (`swerepo/chartrule.py`, `hygiene/charts@1`): it now reads what each line of the job's script is *inside of* (`_outside_text`, `_places`, `_never_reached`), since the same line inside `if false` checks nothing. It is a guard against a check lost by accident or by a shortcut, not a shell parser that nobody can get around.
- **`pr.deploy`** (`prrules._charts`): a chart is compared with what was recorded at the merge base, its values files included. A change to a kube-linter file kept from before SWERepo needs an ADR too.
- **A starter chart** never goes into a folder that already holds a chart, and that is refused before any starter runs (`deploy.in_the_way`, `init.check_chart_places`).
- **`OTEL_SERVICE_NAME`s** are unique as written (`standard.telemetry_names`).
- **The first branch** of a new repository is the one its workflow names (`ci.new_branch`, `init.git_init`).
- **The `charts` job** (`ci/job-charts@7`): Helm repositories get names of their own across all the charts of a run.
- **Values files** taken off a chart leave `.swerepo.toml`.

### 3. A test that needed Go (PR #65)

`test-macos` failed on `main`, as a test ran the real `go`. It uses the staged starters now. No product code.

### 4. The owner's walkthrough of the Helm setup (PR #66)

- The question says how each project runs and what each answer does; its default follows the folder's name (`deploy.kind_by_name`).
- The plan says when a file rewritten for what was asked also gets a newer template's text (`init._newer_text`). Copilot corrected this twice: a version that only follows what the repository holds, up or down, isn't newer text (`_EVERY_REPOSITORY`).
- Helm missing on a machine is no longer reported by `check` as a gap, since CI checks the charts.
- A chart without a `values.yaml` passes `check`, as it passes `helm lint --strict`; one that reads a missing value fails in the `charts` job.

### Decisions

No new ADR. ADR-20261223-8c26 ("As built") and `SWEREPO-SPEC.md` §6.9 and §15 record the changes. No SeamSpec rule was added or changed after your round 3.

### What was run

- On each commit: the full suite, `ruff check`, `ruff format --check`, the 40 locked rules and `swerepo privacy`, all passing.
- **The `charts` job on GitHub's own runners,** which P13-F left open. Good charts passed with Helm 4 on x86 and Helm 3 on ARM; a removed memory limit failed the job and `ci-ok`; a wrong checksum stopped at the download. Details are in `docs/progress/20261225-the-charts-job-s-trial-on-github-and-a-test-that-needed-go.md`.

### Not verified

- On GitHub: Helm 3 on x86 and Helm 4 on ARM. Their pinned checksums equal the ones Helm publishes.
- The walkthrough's new wording was replayed on a copy of the trial monorepo, not yet used by the owner on a real one.

### For the reviewer

1. **The charts rule, both ways.** Can an ordinary edit of the job's script lose a check without the rule noticing? And does it refuse a harmless edit a team would really make? A false alarm matters as much: the rule is locked in the repositories that approve it.
2. **`prrules._charts`.** Is there a pull request that adds stored data or opts out of a check, by moving, renaming or re-recording a chart, and is not asked for an ADR? Or one that is asked for no reason?
3. **`check_chart_places` and `_deploy_choice`.** The first repeats the second's refusal for projects that don't exist yet. Is there a case where they disagree, so a starter runs and then the setup stops?
4. **`_newer_text`.** `_EVERY_REPOSITORY` must be raised by hand when a new version is for every repository, and no test reminds anyone. Is that acceptable, or worth a guard now?
5. **What freezes at 0.6.0.** Is anything in the new templates (`deploy/*@1`, `ci/*@7`, `ci/pyproject@2`, `ci/pytest@2`, `ci/ruff@2`, `agents/block@8`, `agents/debug-and-trace@1`, `docs/observability@1`, `docs/spec@2`, `docs/spec-system@2`, `github/copilot-instructions@3`, `hygiene/charts@1`, `hygiene/service-boundaries@1`, `hygiene/adr-index@3`) something you would regret not changing now?

---

## Reviewer findings (round 1)

### What was checked

- Reviewed `git diff a3b6633 4b09d86 -- . ':!docs/reviews' ':!CODE_REVIEW.md'` across all 27 changed files, plus all 35 new template files introduced in Phase 13 (`git diff --name-status 250048d 4b09d86 -- swerepo/templates/`).
- Ran `ruff check .` (clean), `ruff format --check .` (338 files formatted), `swerepo privacy` (nothing found), and `pytest -n auto .seamspec/tests/ tests/` (`2,273 passed, 2 skipped`, covering the full suite and all 40 locked SeamSpec invariant files). Helm, kubeconform, and kube-linter are not installed on this machine; Go 1.27.4, bash, and jq are installed and were used to reproduce the findings below.

### 1. Verdict on `P13-F10` (`37cfcfa`)

- **Reviewer:** **Accept.** `_REQUIREMENT` and `_requirement_sources` in `swerepo/boundaries.py:31, 142-143, 301-318` (and `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:45, 156-157, 315-332`) yield `(name, None)` for index and non-`file:` URL lines while requiring a version operator, marker, extras, whitespace, or end-of-line after the package name — so archive paths (`common/dist/other.whl`), bare URLs, options, comments, and relative editable directories (`-e common`, handled by the `elif` branch before `elif named:`) do not produce false package matches.

### 2. Answers to "For the reviewer"

1. **The charts rule (`swerepo/chartrule.py`, `hygiene/charts@1`), both ways:** Found concrete cases in both directions (reproduced in **`P13-R01`**):
   - **False alarms on harmless edits:** Adding a trailing `# comment` to any `KEPT`, `TOOLS`, `RENDER`, `LEFT_OUT`, or `RESULT` line (such as `check values.yaml  # default values` or `exit "$failed"  # non-zero on failure`) fails the rule because `_commands` keeps inline comments attached to `commands` (unlike `hygiene/ci-tests@3`); and adding a helper function before the loop with `local chart="$1"` (or `local files=...`) fails `CHANGED` even though bash `local` scopes the variable to that helper function. (Extra `kubeconform -schema-location` flags with `\` continuations, extra steps in `charts`, `if` blocks or extra tool checks inside `check()`, `case` statements, and extra `kube-linter.yaml` checks all pass cleanly.)
   - **Lost checks that go unnoticed:** Inserting `|| true` before `|| report` or `|| valid=0` on any of the three tool lines (`kube-linter lint ... || true || report "..."`) passes because greedy `.*` in `TOOLS` swallows `|| true `; adding a step-level `if:` (other than literal `false`, e.g. `if: github.event_name == 'workflow_dispatch'`) on `- name: check every chart` skips the step while the `charts` job still succeeds (`needs.charts.result == "success"`, so `ci-ok` passes too); and `: $(( failed = 0 ))` (or `: $(( valid = 1 ))`) passes because `_outside_text` strips everything inside `(...)` from `bare`.
2. **`prrules._charts`:** Found one case in each direction (reproduced in **`P13-R02`**):
   - **Missed ADR:** When two services share a stateful chart (`deploy/all` with one `PersistentVolumeClaim`) and a pull request splits one service into a brand-new chart (`services/api/chart`) with a **second, new `PersistentVolumeClaim`** while the other service keeps `deploy/all`, line 499 (`[earlier[project] for project in projects if project in earlier]`) uses `deploy/all` as `services/api/chart`'s baseline even though `"deploy/all"` is still in `users`, crediting the new chart with `deploy/all`'s PVC so no ADR is asked.
   - **False ADR demand:** Starter charts sit in `<service>/chart` so they move with their service (`swerepo/deploy.py:143`). When a stateful service is renamed (`git mv services/worker services/billing` + `swerepo init --projects services/billing --charts services/billing`), neither `services/billing/chart` nor `services/billing` is in `earlier`, so `_charts` falls back to `state.charts["services/billing"]`, finds nothing under `services/billing/chart/` at `merge_base`, and demands an ADR for the PVC the chart already had.
3. **`check_chart_places` and `_deploy_choice`:** Yes — reproduced two cases where pre-start checks pass, `init` creates `swerepo-setup` and runs the Go starter (`go.mod`, `main.go`, `main_test.go` written on disk), and post-start `_deploy_choice` then aborts with exit `2` (**`P13-R03`**):
   - Starting only the root (`--start go --charts .`) without `--projects` leaves `listed_after` as `None`; `_check_charts` (`swerepo/cli.py:947`) uses `listed = listed_after or []` instead of falling back to `state.projects_listed` as `_check_started` does, so `check_chart_places` computes `deployable = ["."]` (allowing `deploy.find` line 119 to assign a recorded service's `charts/api` to `"."` before the starter runs, and also falsely refusing `--start go --charts .,services/api`).
   - `check_chart_places` (`swerepo/init.py:302`) skips `if project not in started:`; when an existing project in `--charts` has a library chart at `<project>/chart` and an unclaimed `charts/<new>` on disk is temporarily `unclear` during pre-start `make_plan`, starting `<new>` claims `charts/<new>` and turns `<project>` into an `in_the_way` refusal after `<new>`'s starter has already run.
4. **`_newer_text` and `_EVERY_REPOSITORY`:** Worth a small guard test now (**`P13-R04`**). Two of the three entries (`ci.WORKFLOW: ci.PYTHON_WORKFLOW` and `"security/gitignore": ci.PYTHON_GITIGNORE`) already track `ci.py`'s constants automatically, while `github.DEPENDABOT_TEMPLATE: 2` is a literal `2` and any future family that branches by stack could be forgotten. A six-line test asserting that on a plain single-project Python `make_plan`, the families whose rendered template version is below their latest version are exact matches for `init._EVERY_REPOSITORY` catches drift automatically.
5. **What freezes at 0.6.0:** Audited all 35 new template files across the 14 template families (`deploy/*@1`, `ci/*@7`, `ci/pyproject@2`, `ci/pytest@2`, `ci/ruff@2`, `agents/block@8`, `agents/debug-and-trace@1`, `docs/observability@1`, `docs/spec@2`, `docs/spec-system@2`, `github/copilot-instructions@3`, `hygiene/charts@1`, `hygiene/service-boundaries@1`, `hygiene/adr-index@3`):
   - **`hygiene/charts@1`** is the one template that must be updated before `0.6.0` tags (**`P13-R01`**).
   - Every other template is ready to freeze (`ci/*@7` other than `job-charts@7` are byte-for-byte `@6`; `deploy/*@1` PodSecurity `restricted` settings, YAML `nindent` levels, probes, and OpenTelemetry env vars are sound; `hygiene/service-boundaries@1` and `hygiene/adr-index@3` are clean). One optional defensive tweak in `swerepo/templates/ci/job-charts/7.yml:102` (not verified here without `kubeconform` installed): changing `.resources[]` to `(.resources // [])[]` avoids `jq: error: Cannot iterate over null` (`"kubeconform's answer can't be read"`) if `kubeconform -output json` ever emits `"resources": null` on a zero-object render before `kube-linter --fail-if-no-objects-found` runs.

---

### Findings

#### P13-R01 · should-fix · `chartrule.py` and `hygiene/charts@1` reject inline `#` comments and helper `local` variables, while missing `|| true` on tool lines, step-level `if:`, and `$((failed=0))`

- **File and line:** `swerepo/chartrule.py:34-38, 56-62, 131-156, 194-218, 244-290, 313-316`; `swerepo/templates/seamspec/hygiene-charts/1.py:43-47, 65-71, 140-165, 203-227, 253-299, 322-325`.
- **What goes wrong:**
  1. **False alarms on harmless team edits:**
     - *Inline `#` comments:* `_jobs` strips full-line comments, but `_commands` leaves inline `# …` comments on `commands`. Adding a trailing comment to any `KEPT`, `TOOLS`, `RENDER`, `LEFT_OUT`, or `RESULT` line (e.g. `check values.yaml # default values`, `... || valid=0 # schema check`, or `exit "$failed" # fail if any enforced chart failed`) fails `chartrule.problems` (`['the script lost `check values.yaml`']`, `["kubeconform -strict is gone, or its failure doesn't count"]`, `['the script lost `exit "$failed"`', ...]`).
     - *Helper function `local` variables:* `CHANGED` (`swerepo/chartrule.py:59-62`) flags `\blocal\b` on `chart`, `kind`, `enforce`, or `files` even when `place` is inside a team-added helper function (`extra() { local chart="$1"; ls "$chart"; }`), where bash `local` cannot alter the outer loop's variables.
  2. **Lost checks that pass `chartrule.problems` with `[]`:**
     - *`|| true` before `|| report` or `|| valid=0`:* Greedy `.*` in `TOOLS` (`swerepo/chartrule.py:34-38`) matches across `|| true`, so `kube-linter lint ... || true || report "kube-linter finds..."`, `helm lint --strict ... || true || report "..."`, and `kubeconform -strict ... || true || valid=0` all pass with `[]` while `|| true` swallows every failure (and `_script_problems` checks only `"; " not in line`, missing `;true`).
     - *Step-level `if:` on `- name: check every chart`:* Job-level `if:` skipping `charts` is caught by `ci-ok` (`expected success`), but a step-level `if:` on `- name: check every chart` (such as `if: github.event_name == 'workflow_dispatch'`) skips only the step while the `charts` job succeeds (`needs.charts.result == "success"`), and `OFF` (`swerepo/chartrule.py:24`) matches only literal `false`.
     - *Arithmetic assignments inside `$((...))` / `((...))`:* `_outside_text` (`swerepo/chartrule.py:194-203`) omits everything while `text` holds `"("`, turning `: $(( failed = 0 ))` (or `: $(( valid = 1 ))`) into `": $()"` in `bare` so `CHANGED` and `reset` never see the assignment.
- **How to show it:** On a repository initialized with `apply(make_plan(root, only=["ci", "deploy"], projects=["services/api"], charts={"services/api": "service"}), root)`, run `chartrule.problems(wf, kl, {"services/api/chart": ("service", set())})` with each edit:
  - `wf.replace("check values.yaml", "check values.yaml # default values")` → `['the script lost `check values.yaml`']`
  - adding `extra() {\n            local chart="$1"\n            ls "$chart"\n          }` before `while read -r chart` → `['`local chart="$1"` changes what the loop checks, or its result']`
  - `wf.replace('|| report "kube-linter', '|| true || report "kube-linter')` → `[]`
  - `wf.replace("|| valid=0", "|| true || valid=0")` → `[]`
  - `wf.replace("- name: check every chart\n", "- name: check every chart\n        if: github.event_name == 'workflow_dispatch'\n")` → `[]`
  - `wf.replace('exit "$failed"', ': $(( failed = 0 ))\n          exit "$failed"')` → `[]`
- **Concrete fix:**
  1. Strip unquoted `# …` comments when building `commands` (tracking multi-line single/double quotes and `\` escapes as `_outside_text` does at line 214, so `#` inside quotes or `${helm#* }` is preserved).
  2. Exempt `local` declarations of `chart`, `kind`, `enforce`, and `files` from `CHANGED` when `place` is inside a user-defined function (`place and FUNCTION.match(place[0]) and place[0] not in (REPORT, CHECK)`), while still forbidding assignments without `local` and any touch of `CHARTS` or `failed`.
  3. On `TOOLS` matches (`swerepo/chartrule.py:275`), check `bare` from `_places`: require `bare.count("||") == 1` and `not re.search(r"[;&]|(?<!\|)\|(?!\|)", bare)` (and for `RENDER`, no `|`, `;`, or `&` in `bare.removesuffix("; then")`).
  4. Reject any `if:` key at step indent (`any(line.strip().startswith("if:") for line in step if _indent(line) == 8)`), keeping `OFF` for job-level `_job_keys(lines)`.
  5. Keep text inside `(...)` (or check a quote-stripped copy that keeps `(...)` contents) when matching `CHANGED` and `\bvalid=(?!0)` so `$(( failed = 0 ))` and `(( failed = 0, 1 ))` are caught. Mirror all changes in `swerepo/templates/seamspec/hygiene-charts/1.py`.
- **Developer response:** **Fix.** Every example of yours reproduced, both ways. In `swerepo/chartrule.py` and `hygiene/charts@1`:
  1. Comments are left out as the commands are read (`_whole`), aware of quotes, here-documents and a `\` that ends a comment, which doesn't join the next line.
  2. `local` in a function of the team's own may name `chart`, `kind`, `enforce` or `files` (`OWN`), on one line too. `CHARTS`, `failed` and a second command on the line are still read.
  3. A tool line, and `helm template`'s, may hold nothing that answers before the report (`GUARDED`). This differs from your fix in one place: a single pipe is allowed while the script has `set -o pipefail`, since `helm lint … 2>&1 | tee lint.log || report` still reports Helm's failure. Without `pipefail` it is refused.
  4. A step's `if:` is refused unless it never leaves the step out (`always()`, `!cancelled()`, `success()`, `true`), as a team may add those.
  5. Assignments in arithmetic are found in `(( ))`, `$(( ))` and `let`; `printf -v`, `mapfile` and `readarray` too. Comparisons are fine.
  One more of the same kind, not in your list: `continue-on-error: ${{ … }}` passed, as only a literal `true` was refused. Now only `false` is allowed.
  Tests: 28 more cases in `test_a_weakened_job_fails`, twelve of them harmless edits.
- **Reviewer:** **Accept** on all five points and both deliberate refinements (`swerepo/chartrule.py:29-33, 59-72, 162-186, 306-331, 357-360` and `hygiene/charts@1`): allowing a pipe on a tool line under top-level `set -o pipefail` (while refusing it without `pipefail` or if `+o pipefail` appears) preserves failure propagation for `2>&1 | tee …`, and `ALWAYS` permits the four non-skipping step conditions (`always()`, `!cancelled()`, `success()`, `true`) while rejecting conditional `if:` and expression `continue-on-error`. See **`P13-R05`** below for the remaining false alarms in `COUNTED` / `probes=` and the `--exclude` / piped-`report` bypasses in `chartrule.py`.

#### P13-R02 · should-fix · `prrules._charts` misses a new PVC when a service splits out of a still-deployed shared chart, and falsely demands an ADR when a stateful service is renamed

- **File and line:** `swerepo/prrules.py:498-511`.
- **What goes wrong:**
  1. **Splitting out of a shared stateful chart (`swerepo/prrules.py:498-500`):** When `services/api` and `services/web` share `deploy/all` (containing one `PersistentVolumeClaim`) on `main`, and a pull request splits `services/api` into a new chart `services/api/chart` with a **second, new `PersistentVolumeClaim`** while `services/web` keeps `deploy/all`, `[earlier[project] for project in projects if project in earlier]` sets `old = [Chart(path="deploy/all")]` even though `"deploy/all"` is still in `users`. `services/api/chart` inherits `deploy/all`'s `before` count (`1`), so `1 > 1` is `False` and no ADR is asked.
  2. **Renaming a stateful service with its chart (`swerepo/prrules.py:498-507`):** When a stateful service with its chart in `<service>/chart` is renamed (`git mv services/worker services/billing` + `swerepo init --projects services/billing --charts services/billing`), neither `path` (`"services/billing/chart"`) nor `"services/billing"` exists in `earlier`. Line 500 falls back to `[state.charts["services/billing"]]`, finds no files under `services/billing/chart/` in `merge_base`'s `ls-tree`, sets `before = {}`, and falsely fails `pr.deploy.services/billing` (`services/billing/chart now has a PersistentVolumeClaim: it needs an ADR`).
- **How to show it:**
  1. Commit `services/api` and `services/web` sharing `deploy/all` (with `deploy/all/templates/pvc.yaml` holding a `PersistentVolumeClaim`) on `main`. On a branch, create `services/api/chart/Chart.yaml` and `services/api/chart/templates/pvc.yaml` (a second PVC) and change `[deploy.charts."services/api"]` to `path = "services/api/chart"`. `run_check(root, only=["docs"], base="main")` emits no `pr.deploy` finding.
  2. Commit `services/worker` deployed with `services/worker/chart` (holding `templates/pvc.yaml`) on `main`. On a branch, run `git mv services/worker services/billing` and `apply(make_plan(root, only=["docs", "ci", "deploy"], projects=["services/billing"], charts={"services/billing": "service"}), root)`. `run_check(root, only=["docs"], base="main")` reports `pr.deploy.services/billing` (`missing`: `services/billing/chart now has a PersistentVolumeClaim: it needs an ADR`).
- **Concrete fix:**
  1. On line 499, match `earlier[project]` only when its chart is no longer deployed elsewhere: `[earlier[project] for project in projects if project in earlier and earlier[project].path not in users]`.
  2. Before falling back to `[state.charts[project] for project in projects]`, look among retired charts from `earlier` (`retired = [c for p, c in earlier.items() if p not in state.charts and c.path not in users]`): when `f"{path}/Chart.yaml"` was not in `listing` at `merge_base`, match a retired chart whose relative YAML/template files at `merge_base` match `path`'s (or via `git diff --find-renames --diff-filter=R` on `_worktree_diff`'s scratch index copy).
- **Developer response:** **Fix.**
  1. As you suggest: a project's earlier chart counts only when it is no longer deployed.
  2. A retired chart is one whose project and folder are both gone. It is taken for the new one when each file it kept state in is at the same place there, with at least half its lines the same (`_renamed_from`), and it accounts for one new chart only. Matching only the files that keep state means that a renamed `Chart.yaml` or a new image doesn't matter, and that new state in a renamed service still needs an ADR.
  A known limit: a service removed and another added in the same pull request, with the same stored state at the same place, reads as a rename. Git can't tell them apart either.
  Tests: `test_a_chart_of_its_own_split_from_a_shared_one_is_new`, `test_a_service_renamed_with_its_chart_needs_none`, `test_a_renamed_services_values_outside_its_chart_count_as_before`, `test_new_state_in_a_renamed_service_counts`, `test_a_copy_of_a_chart_still_there_is_new`, `test_one_retired_chart_accounts_for_one_new_one`.
- **Reviewer:** **Accept.** `_renamed_from` and `_alike` (`swerepo/prrules.py:481-500, 520-528`) compare only the files that actually carried state or opt-outs at `merge_base` against the same relative (or external) paths at a 50% line-similarity threshold and consume each matched chart once, so routine edits to `Chart.yaml` or image tags during a rename pass while any newly added state still triggers `pr.deploy` (see **`P13-R06`** for a minor shared-chart split suggestion).

#### P13-R03 · should-fix · `_check_charts` and `check_chart_places` disagree with post-start `_deploy_choice`, letting a starter write files before `init` aborts with exit `2`

- **File and line:** `swerepo/cli.py:947` (`_check_charts`), `swerepo/init.py:302` (`check_chart_places`).
- **What goes wrong:**
  1. **Root-only `--start` ignores recorded `[projects] listed` (`swerepo/cli.py:947`):** When `--start` starts only the root (`--start go`, no subfolder start and no `--projects`), `_start_listed` (`swerepo/cli.py:1110-1112`) returns `(None, None)`. Unlike `_check_started` (`swerepo/cli.py:1072-1077`), `_check_charts` sets `listed = listed_after or []` (`[]`):
     - If `.swerepo.toml` already lists `services/api`, `charts/api/Chart.yaml` exists, and `chart/Chart.yaml` is a library chart, `check_chart_places` passes `deployable = ["."]` into `deploy.find`, hitting `if deployable == ["."] and len(folders) == 1:` (`swerepo/deploy.py:119`) so `found["."].one` becomes `"charts/api"`. Pre-start `check_chart_places` passes, `init` switches to `swerepo-setup` and runs `go mod init` (`go.mod`, `main.go`, and `main_test.go` written on disk), and post-start `_deploy_choice` (with `deployable = [".", "services/api"]`) then aborts with exit `2` (`chart already holds a chart SWERepo doesn't deploy by itself...`).
     - Without the library chart, `swerepo init --only ci --start go --go-module example.com/shop --charts .,services/api --yes` is falsely refused before starting (`--charts: services/api isn't a listed project: name it in --projects or --start too`).
  2. **Non-started projects in `--charts` skipped by `check_chart_places` (`swerepo/init.py:302`):** `if project not in started ...: continue` assumes pre-start `make_plan` (`swerepo/cli.py:716`) already checked existing projects in `--charts`. When `services/api` already exists on disk with a library chart at `services/api/chart/Chart.yaml`, and `charts/new/Chart.yaml` already exists for a service being started (`--start services/new=go`), pre-start `make_plan` runs without `services/new` in `deployable`, treats `charts/new` as unclaimed (`found["services/api"].unclear == True`), and does not refuse; `init` switches to `swerepo-setup`, runs the Go starter (`services/new/go.mod`, `main.go`, `main_test.go` written on disk), and post-start `_deploy_choice` (now assigning `charts/new` to `services/new`) aborts with exit `2` on `services/api/chart`.
- **How to show it:**
  1. On `main`, commit `services/api/pyproject.toml`, `charts/api/Chart.yaml` (`name: api`), and `chart/Chart.yaml` (`type: library`), and run `apply(make_plan(root, only=["ci"], projects=["services/api"]), root)` + commit. Run `swerepo init --only ci --start go --go-module example.com/shop --charts . --yes`: `init` switches to `swerepo-setup`, writes `go.mod`, `main.go`, and `main_test.go`, and exits `2`.
  2. On `main`, commit `services/api/pyproject.toml`, `services/api/chart/Chart.yaml` (`type: library`), and `charts/new/Chart.yaml` (`name: new`). Run `swerepo init --only ci --projects services/api --start services/new=go --go-module example.com/shop --charts services/api,services/new --yes`: `init` switches to `swerepo-setup`, writes `services/new/{go.mod,main.go,main_test.go}`, and exits `2`.
- **Concrete fix:**
  1. In `_check_charts` (`swerepo/cli.py:947`), when `listed_after is None`, load `state.projects_listed` filtered to `(root / p).is_dir()` and merge `packages or []` (sharing a small helper with `_check_started` at `swerepo/cli.py:1072-1077`).
  2. In `check_chart_places` (`swerepo/init.py:302`), remove `project not in started or` so every project in `charts` is checked against the post-start `found` map.
- **Developer response:** **Fix**, as you suggest: `_listed_then` is shared by `_check_started` and `_check_charts`, and `check_chart_places` checks every project in `--charts`. Tests: `test_a_started_root_is_checked_beside_the_recorded_projects`, `test_a_started_roots_charts_name_recorded_projects`, `test_a_start_that_leaves_another_project_no_chart_is_said_first`.
- **Reviewer:** **Accept.** Verified in `swerepo/cli.py:948, 1073, 1091-1099`, `swerepo/init.py:303`, and `tests/test_phase13_deploy.py:577-603`.

#### P13-R04 · suggestion · Add a test holding `init._EVERY_REPOSITORY` to what a plain single-project Python repository renders

- **File and line:** `swerepo/init.py:1232-1233`, `tests/test_phase13_deploy.py:458-468`.
- **What goes wrong:** `ci.WORKFLOW` and `"security/gitignore"` in `_EVERY_REPOSITORY` reference `ci.PYTHON_WORKFLOW` and `ci.PYTHON_GITIGNORE`, but `github.DEPENDABOT_TEMPLATE: 2` is a bare literal, and no test fails if a future release raises `dependabot`'s universal baseline or introduces another stack-branched template family without updating `_EVERY_REPOSITORY`.
- **How to show it:** Changing `github.DEPENDABOT_TEMPLATE: 2` (or forgetting to add a new stack-branched family) leaves the test suite green if `test_which_template_changes_are_newer_text`'s parametrized table isn't updated at the same time.
- **Concrete fix:** Name `PYTHON_DEPENDABOT = 2` in `swerepo/github.py`, and add a short test in `tests/test_phase13_deploy.py` that runs `make_plan(root, only=["docs", "agents", "ci", "security", "github"], hosts=[], code_owner="@dev")` on a minimal single-project Python repository and checks that the actions whose `record.template` version is below `max` (`store.latest` or `4` for `github/dependabot`) match `init._EVERY_REPOSITORY` exactly.
- **Developer response:** **Fix**, as you suggest, with `github.PYTHON_DEPENDABOT` used where the template is chosen too. The test found a fifth family at once: `ci/pyproject`, whose @2 is only for a project SWERepo starts. It never gets this note today, so nothing said was wrong; it is in the list now. Test: `test_every_template_chosen_by_content_is_known`.
- **Reviewer:** **Accept.** Verified in `swerepo/github.py:295`, `swerepo/init.py:1233-1235, 2924`, and `tests/test_phase13_deploy.py:471-489` — catching `ci/pyproject` right away confirms the guard works.

---

### Verdict (round 1)

**Not ready to release 0.6.0 yet.** Fix **`P13-R01`** (especially before `hygiene/charts@1` freezes in `0.6.0`), **`P13-R02`**, and **`P13-R03`**, and consider **`P13-R04`** (plus the optional `(.resources // [])[]` guard in `ci/job-charts@7`). Once those three `should-fix` items are addressed, `0.6.0` will be ready to release.

---

## Developer response (round 1)

All four findings are fixed. The new tests that show a problem failed on the reviewed code; the others guard against a fix that goes too far.

**Pushed back:** `(.resources // [])[]` in `ci/job-charts@7`. The pinned kubeconform was run on an empty file, on a file with only separators and on empty standard input: it answers with a list each time, never `null`. Were it ever `null`, the job would report "kubeconform's answer can't be read" and fail, so no check is lost. The job is as tried on GitHub.

**For your next look:** `_whole`, `GUARDED`, `OWN`, `COUNTED` and `ALWAYS` in `swerepo/chartrule.py`, and `_renamed_from` in `swerepo/prrules.py`.

**What was run:** the full suite, `ruff check` and `ruff format --check`, the 40 locked rules, and `swerepo privacy`, all passing.

---

## Reviewer findings (round 2)

### What was checked

- Reviewed `git diff 4b09d86` across all 12 changed files and accepted the `(.resources // [])[]` pushback on `ci/job-charts@7` (verified by running the pinned `kubeconform` on empty inputs).
- Probed `swerepo/chartrule.py` (`_whole`, `GUARDED`, `OWN`, `COUNTED`, `ALWAYS`, `MAY_FAIL`, `pipefail`, `probes=`) against a 28-case matrix of harmless edits and check-weakening shortcuts, and probed `prrules._renamed_from` / `_charts` across shared-chart splits and renames.
- Ran `ruff check .` (clean), `ruff format --check .` (339 files formatted), `swerepo privacy` (nothing found), and `pytest -n auto .seamspec/tests/ tests/` (`2,312 passed, 2 skipped`, covering the full test suite and all 40 locked SeamSpec invariant files).

---

### Findings

#### P13-R05 · should-fix · `chartrule.py` and `hygiene/charts@1`: `COUNTED` and `probes=` reject ordinary `echo` lines, while `--exclude` on `kube-linter lint` and piped `|| report … | cat` go unnoticed

- **File and line:** `swerepo/chartrule.py:40, 60, 69-71, 308, 318, 338-340`; `swerepo/templates/seamspec/hygiene-charts/1.py:49, 69, 78-80, 317, 327, 347-349`.
- **What goes wrong:**
  1. **False alarms on harmless edits:**
     - *`COUNTED` crosses `))` and matches the English word `let` inside double quotes (`chartrule.py:69-71, 308`):* `COUNTED` searches `re.sub(r"'[^']*'", "", line)` (which keeps double-quoted strings so `"$((failed=0))"` is seen) with `(?:\(\(|\blet\s).*?\b(?:CHARTS|chart|kind|enforce|files|failed|valid)\s*(?:...|=...)`. Because `.*?` crosses past closing `))` and `\blet\s` matches inside `"..."`, ordinary log lines fail the rule:
       - `echo "#$((number + 1)): chart=$chart kind=$kind"` (`((` in `$((number + 1))` crosses `))` to `chart=`)
       - `echo "((info)) chart=$chart"` (`((` inside quotes crosses `))` to `chart=`)
       - `echo "let us check chart=$chart"` (`let ` in prose matches `chart=`)
     - *`probes=` matched inside quoted text (`chartrule.py:338-340`):* `probes = [line for line in commands if "probes=" in line]` checks raw `line` rather than `bare`, so `echo "probes=$probes"` fails with `the probes are left out for more than scheduled jobs`.
     - *Separate `-o pipefail` flag (`chartrule.py:318`):* `re.match(r"^set -\w*o pipefail$", bare)` accepts `set -euo pipefail` and `set -o pipefail` but rejects `set -eu -o pipefail` when a tool line uses a pipe.
  2. **Lost checks that pass `chartrule.problems` with `[]`:**
     - *`--exclude` passed directly on `kube-linter lint` (`chartrule.py:40, 338-340`):* `_linter_problems` forbids `exclude:` in `.github/swerepo/kube-linter.yaml` and lines 338-340 guard `$probes`, but `TOOLS["kube-linter lint"]` uses `^kube-linter lint .*--config …`, which allows `--exclude run-as-non-root` (or `--exclude no-liveness-probe,no-readiness-probe` unconditionally, or dropping `--fail-if-no-objects-found`) right on the `kube-linter lint` command line, bypassing any or all of the five required checks for every service.
     - *Piping `report` into another command (`chartrule.py:60`):* In `GUARDED`, `valid=0$` and `; then$` are anchored to the end of `bare`, whereas `report\b` is unanchored. Because `|` binds tighter than `||` in bash, `kube-linter lint … || report "kube-linter finds problems" | cat` runs `report` in a pipeline subshell: `failed=1` dies with that subshell, `cat` exits `0`, and `GUARDED.match(bare)` passes.
- **How to show it:** Against `wf` and `kl` from `apply(make_plan(root, only=["ci", "deploy"], projects=["services/api"], charts={"services/api": "service"}), root)` with `expected = {"services/api/chart": ("service", set())}`:
  - Inserting `echo "#$((number + 1)): chart=$chart kind=$kind"` before `check values.yaml` → `['`echo "#$((number + 1)): chart=$chart kind=$kind"` changes what the loop checks, or its result']`
  - Inserting `echo "let us check chart=$chart"` before `check values.yaml` → `['`echo "let us check chart=$chart"` changes what the loop checks, or its result']`
  - Inserting `echo "probes=$probes"` before `check values.yaml` → `['the probes are left out for more than scheduled jobs']`
  - Replacing `${probes:+--exclude "$probes"}` with `--exclude run-as-non-root,no-liveness-probe,no-readiness-probe` → `[]`
  - Replacing `|| report "kube-linter finds problems with $label: they are in this job's log"` with `|| report "kube-linter finds problems" | cat` → `[]`
- **Concrete fix:**
  1. Bound `(( … ))` in `COUNTED` so it cannot cross closing `))` (`\(\((?:(?!\)\)).)*?\b(?:CHARTS|chart|kind|enforce|files|failed|valid)\s*(?:(?:[-+*/%&^|]|<<|>>)?=(?!=)|\+\+|--)`), and check `let` assignments only when `bare` actually runs a `let` command (`re.search(rf"{AT_START}let\b", bare)`).
  2. Check `"probes=" in bare` (iterating `zip(commands, placed, strict=True)`) instead of `"probes=" in line`, and match `pipefail` with `re.match(r"^set(?:\s+-\w+)*\s+-\w*o\s+pipefail$", bare)` (optionally also allowing `${{ false }}` in `MAY_FAIL` symmetrically with `OFF`).
  3. In `TOOLS["kube-linter lint"]`, require `--fail-if-no-objects-found` and forbid any `--exclude` on that line outside `${probes:+--exclude "$probes"}` (e.g. `"--exclude" not in line.replace('${probes:+--exclude "$probes"}', "")`).
  4. Anchor `GUARDED`'s `report` arm to the end of `bare` without pipes or command separators (`rf"^(?P<tool>{_ALONE})(?:\|\| (?:report(?:\s+(?:[^;&|]|[<>]&|&>)*)?$|valid=0$)|; then$)"`). Mirror in `swerepo/templates/seamspec/hygiene-charts/1.py`.
- **Developer response:** **Fix.** Every example of yours reproduced. The same causes had more effects than you list, so I fixed the causes rather than add a pattern for each. Of 39 cases tried on the round-1 code, 31 were wrong; all are right now, and so are 67 further ones. In `swerepo/chartrule.py` and `hygiene/charts@1`:
  1. **Printed text.** A line's changes are read from its commands only (`_changes`): `let`, `read`, `for` and the like count as a command's first word, and arithmetic is read to its own closing `))`, inner ones included, so `$(( $((1)) , failed = 0 ))` is still found. That also covers `echo looking for chart $chart`, `chart="$chart" ./ours.sh`, a helper's `local files` set on a later line, and "set -n" in a message.
  2. **A stricter check is no change:** `./ours.sh || failed=1` was refused.
  3. **The probes.** Read as the other names are, and the value for scheduled jobs may hold the two probe checks and nothing else. Before, `no-readiness-probe,run-as-non-root` there, `probes+=…`, and taking out `probes=""` (a scheduled job's exceptions then reach the next chart) all passed.
  4. **`set -eu -o pipefail`** in any spelling, and `continue-on-error: ${{ false }}`, as you suggest.
  5. **kube-linter's line:** `--fail-if-no-objects-found`, one `--config`, and no `--exclude` or `--ignore-paths` but the probes' own. (`kube-linter lint --help` has both options.)
  6. **A `report` that is lost.** Differs from your fix: rather than anchor `GUARDED`, `_reports_lost` looks at every `report` in the script, since the likelier edit is `echo "$wrong" | while read -r line; do report "$line"; done`, which loses kubeconform's findings and passed. `|| report "…"; echo` and `|| report "…" || true` lose nothing and are allowed. Checked in bash.
  7. Also closed: `$((--failed))` and `number=0 failed=0`.
  Tests: `test_harmless_edits_pass_and_lost_checks_do_not`, 27 harmless edits and 34 lost checks.
- **Reviewer:** **Accept.** Verified in `swerepo/chartrule.py:70-98, 293-402`, `swerepo/templates/seamspec/hygiene-charts/1.py:79-107, 302-411`, and `tests/test_phase13_hygiene.py:235-349`. Depth-balanced `_arithmetic`, command-scoped `_changes` + multi-line helper `own`, `whole` (`--fail-if-no-objects-found`, one `--config`, no extra `--exclude` or `--ignore-paths`), and `_reports_lost` all hold up well — and checking every `report` call across piped loops (`echo "$wrong" | while read …; do report …; done`) while allowing `|| report "…"; echo` and `|| report "…" || true` is strictly better than anchoring `GUARDED` (see **`P13-R08`** for one minor `for … in …` suggestion).

#### P13-R06 · suggestion · One retired shared stateful chart can excuse two newly split stateful charts in `prrules._charts`

- **File and line:** `swerepo/prrules.py:520-528`.
- **What goes wrong:** When two services share a single stateful chart (`charts/shared` with one `PersistentVolumeClaim`) at `merge_base` and a pull request retires `charts/shared` and splits the two services into two separate stateful charts (`services/a/chart` and `services/b/chart`, each with its own `PersistentVolumeClaim` — two PVCs in total instead of one):
  - Without renaming the services, line 527 (`[earlier[p] for p in projects if p in earlier and earlier[p].path not in users]`) gives both `services/a/chart` and `services/b/chart` `old = [Chart("charts/shared")]`.
  - When both services are also renamed (`services/x` and `services/y`), `retired` (`[chart for project, chart in earlier.items() if …]`) contains two `Chart("charts/shared")` entries (one per old project), so `retired.remove(chart)` in `_renamed_from` leaves the second copy to excuse the second chart.
- **How to show it:** Commit `services/a` and `services/b` sharing `charts/shared` (holding `templates/pvc.yaml`) on `main`. On a branch, delete `charts/shared`, rename `services/a` → `services/x` and `services/b` → `services/y` (or keep their names), give each `<service>/chart` its own `Chart.yaml` and `templates/pvc.yaml`, and re-run `apply(make_plan(root, only=["docs", "ci", "deploy"], projects=[…], charts={…}), root)`. `run_check(root, only=["docs"], base="main")` emits no `pr.deploy` finding even though the repository went from one PVC to two.
- **Concrete fix:** Deduplicate `retired` by `chart.path` (`list({c.path: c for p, c in earlier.items() if …}.values())`), and track `claimed: set[str] = set()` across the `users` loop so an `earlier[p]` chart (when `deploy.needs_adr(now)` is non-empty) can be claimed as `old` at most once.
- **Developer response:** **Fix, in another way.** Claiming a retired chart at most once would ask for an ADR when a shared chart with two volumes becomes two charts with one each: nothing new is stored. Instead `_charts` counts what each retired file held and how much of it earlier charts have accounted for (`spent`): one volume before and two after needs an ADR, two and two doesn't. A project's own values files are counted before what the charts shared. `_renamed_from` takes out every entry of the chart it claims.
  Tests: `test_a_shared_charts_volume_accounts_for_one_of_the_charts_it_became`, `test_a_shared_charts_volumes_shared_out_need_none`, `test_a_shared_chart_renamed_with_both_its_services_accounts_for_one`.
- **Reviewer:** **Accept** on the per-resource budget design (`spent` and `retired[:]` deduplication in `swerepo/prrules.py:495, 522-546`), which rightly allows a two-volume shared chart to split into two one-volume charts without an ADR while requiring one when one volume becomes two; see **`P13-R07`** below for a false alarm where `spent` also consumes active shared external values files across distinct charts.

---

### Verdict (round 2)

**Not ready to release 0.6.0 yet.** All four round-1 findings (`P13-R01` to `P13-R04`) and the `ci/job-charts@7` pushback are accepted. Fix **`P13-R05`** in `swerepo/chartrule.py` and `hygiene/charts@1` before `0.6.0` freezes `@1` (and optionally **`P13-R06`**), and `0.6.0` will be ready to release.

---

## Developer response (round 2)

Both findings are fixed.

**For your next look:** `_changes`, `_arithmetic`, `_reports_lost` and `whole` in `swerepo/chartrule.py`, and `spent` in `swerepo/prrules.py`. The rule reads text and doesn't run a shell, so it aims at edits a team would plausibly make, not at someone set on getting round it.

**What was run:** the full suite, `ruff check` and `ruff format --check`, the 40 locked rules, and `swerepo privacy`, all passing.

---

## Reviewer findings (round 3)

### What was checked

- Reviewed `git diff 4b09d86` across all changed files, focusing on `_changes`, `_arithmetic`, `_reports_lost`, and `whole` in `swerepo/chartrule.py` (and `hygiene/charts@1`) and `spent` in `swerepo/prrules.py`.
- Probed `chartrule.py` and `prrules._charts` against ordinary edits teams plausibly make in CI scripts and multi-service Helm repositories.
- Ran `ruff check .` (clean), `ruff format --check .` (339 files formatted), `swerepo privacy` (nothing found), and `pytest -n auto .seamspec/tests/ tests/` (`2,316 passed, 2 skipped`, covering the full test suite and all 40 locked SeamSpec invariant files).

---

### Findings

#### P13-R07 · should-fix · `prrules._charts` falsely demands an ADR on a harmless edit to an external values file shared by two separate charts

- **File and line:** `swerepo/prrules.py:522, 535-545`.
- **What goes wrong:** `spent` is keyed by `(name, what)` across every chart in `users`, not only across charts inheriting from the same retired chart. When two separate charts (`services/api/chart` and `services/web/chart`) both record a shared environment values file (`values = ["env/prod.yaml"]`) that already had `persistence:\n  enabled: true` committed on `main`, any harmless edit to `env/prod.yaml` (`logLevel: warn` → `logLevel: info`) puts `env/prod.yaml` in `changes` for both charts: the first chart (`services/api/chart`) sets `spent[("env/prod.yaml", "persistence.enabled turned on")] = 1`, leaving `0` for the second chart (`services/web/chart`), which falsely fails `pr.deploy.services/web` (`services/web/chart now has persistence.enabled turned on: it needs an ADR`).
- **How to show it:** Commit `services/api` (`path = "services/api/chart"`, `values = ["env/prod.yaml"]`) and `services/web` (`path = "services/web/chart"`, `values = ["env/prod.yaml"]`) on `main` with `env/prod.yaml` containing `logLevel: warn\npersistence:\n  enabled: true\n`. On a branch, change `logLevel: warn` to `logLevel: info` in `env/prod.yaml`. `run_check(root, only=["docs"], base="main")` reports `pr.deploy.services/web` (`missing`: `services/web/chart now has persistence.enabled turned on: it needs an ADR`).
- **Concrete fix:** Scope `spent` to the predecessor `old` chart set — e.g. `group = tuple(sorted({c.path for c in old}))` and key `spent` by `(group, name, what)`: two distinct active charts (`("services/api/chart",)` and `("services/web/chart",)`) each keep their own baseline for `env/prod.yaml`, while two charts split from the same retired chart (`("deploy/all",)`) still share `deploy/all`'s budget.
- **Developer response:** **Fix, by another rule.** Reproduced: my round-2 fix caused it. `spent` now counts only what was inside a retired chart's folder. A values file outside it is still there, for every chart that uses it. Keyed by the charts before, as you suggest, a shared chart whose two services both record `env/prod.yaml` would still be asked for an ADR once it becomes two charts, though nothing new is stored. Tests, both failing before: `test_a_values_file_two_charts_share_counts_for_each`, `test_a_values_file_kept_by_both_charts_a_shared_one_became_counts_for_each`.

#### P13-R08 · suggestion · `chartrule._changes` treats words after `in` in a `for` loop as modified variable names

- **File and line:** `swerepo/chartrule.py:76, 314`; `swerepo/templates/seamspec/hygiene-charts/1.py:85, 323`.
- **What goes wrong:** `CHANGED` groups `for` with multi-argument commands (`(?:read|for|unset|local|declare|…)\b(?P<named>[^;&|<>]*)`), and `_changes` extracts every `READ` token in `match["named"]`. Unlike `read` or `local`, bash `for VAR in …; do` assigns only to `VAR`; a team helper loop iterating over literal folder or mode names that overlap `READ` (such as `for sub in files templates; do echo "$sub"; done` or `for dir in chart crds; do …; done`) is refused with ``"`for …` changes what the loop checks, or its result"``.
- **How to show it:** Insert `for sub in files templates; do echo "$sub"; done` before `check values.yaml` in the `charts` job and run `chartrule.problems(wf, kl, {"services/api/chart": ("service", set())})` → `['`for sub in files templates; do echo "$sub"; done` changes what the loop checks, or its result']`.
- **Concrete fix:** Separate `for` from `named` into its own branch matching only the loop variable (`|for\s+(?P<loop>{READ})\b`, adding `match["loop"]` to `found`), mirrored in `swerepo/templates/seamspec/hygiene-charts/1.py`.
- **Developer response:** **Fix**, now, as `hygiene/charts@1` can't change once 0.6.0 is out: only the first word after `for` is read as set. One harmless edit and one lost check (`for kind in cron`) more in `test_harmless_edits_pass_and_lost_checks_do_not`.

---

### Verdict (round 3)

**Not ready to release 0.6.0 yet.** Both round-2 findings (`P13-R05` and `P13-R06`) are accepted, and `chartrule.py`'s new `_arithmetic`, `_reports_lost`, and `whole` checks are solid. Fix **`P13-R07`** in `prrules._charts` (and consider the one-line **`P13-R08`** tweak while `hygiene/charts@1` is still unfrozen), and `0.6.0` is ready to release.

---

## Developer response (round 3)

P13-R07 and P13-R08 are fixed, so nothing is deferred and the review is closed, as your verdict allows. You haven't seen these last two fixes; Copilot reviews them on the pull request.

**What was run:** the full suite, `ruff check` and `ruff format --check`, the 40 locked rules, and `swerepo privacy`, all passing.
