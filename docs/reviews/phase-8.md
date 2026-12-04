# Code Review · Phase 8

**Status:** closed · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-D<nn>` (design) / `P8-F<nn>` (implementation); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain.

---

## Design review (round 0)

**Reviewer:** Gemini · **Date:** 2026-11-24 · **Branch:** `phase-8/design`

### Strengths

- **Replacing `openspec` with a native `SPEC.md` (`ADR-20261124-4d76`):** Checking OpenSpec's public documentation cleanly and retiring the Node.js 22, home-folder skill writes, silent 1.x block removals, and default-on telemetry in favour of a plain Markdown `SPEC.md` completes a zero-dependency four-part loop (`SPEC.md` intended ↔ `docs/adr/` why ↔ `docs/progress/` each change ↔ `docs/EARNED_SPEC.md` enforced) that this repository already dogfoods. Making `SPEC.md` an unrecorded starter file (like `README.md`, `PROGRESS.md` and `CHANGELOG.md`), keeping it out of governance-only `CODEOWNERS`, and omitting a `--base` diff check so bug fixes and refactors cause zero alert fatigue are all the right calls.
- **Two-tier `v0.2` Phase 10 layout (`ADR-20261124-4d76` point 7):** Pairing root `docs/spec-system@1` with per-service `<service>/SPEC.md` (`docs/spec@1`) and `[projects.adopted."<service>"] spec` aligns cleanly with `[adopted] spec` at the root and `[projects.inputs."<service>"]` (`swerepo/state.py:320-335`), requiring no breaking change to v0.1's state schema.
- **Six complete, universal components and a hard no-publishing boundary (`ADR-20261124-152d`):** Removing `openspec` and `release` eliminates every `LATER` / `?` placeholder in Standard 1 and ensures SWERepo never wires up external registry publishing on user repositories.
- **Split build/publish/release pipeline and dual provenance (`ADR-20261124-4699`):** Building and signing SLSA build provenance (`actions/attest-build-provenance`) *before* human approval, pausing `publish` on the `pypi` environment (`prevent_self_review: false` for solo mode, `v*` tag policy, `id-token: write` only) to upload the frozen artifact via `pypa/gh-action-pypi-publish` (adding PyPI PEP 740 publish attestations without checking out or rebuilding code), and isolating `contents: write` to `github-release` are well-separated.
- **Immutability and wheel-purity rules (`ADR-20261124-41e9`):** Failing (rather than skipping) when the wheel check cannot run, checking *all* `v*` tags parsed by `packaging.version.Version` (passing before the first tag, failing on shallow clones, and explicitly handling `.git`-less staged-tree copies), and updating unreleased `ci/workflow@2` in place before `v0.1.0` are all well reasoned (`swerepo update` will rewrite this repository's `.github/workflows/swerepo-ci.yml` cleanly because `written == rendered`).

---

### Findings

#### P8-D01 · blocker · `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:29-44`
**`release.yml` needs `enable-cache: false` on every `setup-uv` step to pass `zizmor`, explicit `needs:` / `contents: read` gating, `main`-branch ancestry verification, and checkout-free `github-release`**

- **Failing scenario (verified against `zizmor==1.32.0 --offline`):**
  1. *`zizmor` high-severity failure (`ADR-20261124-4699:43`):* Line 43 specifies *"no caching in any job that builds or publishes"*. Tested against `uvx zizmor==1.32.0 --offline`, any workflow triggered by `on: push: tags: ["v*"]` fails with **`error[cache-poisoning]` (high severity, exit 14)** on **every** `astral-sh/setup-uv` step in the workflow—including `test` and `check`, not just `build`—unless `enable-cache: false` is set explicitly on each one. Without it, `swerepo-ci.yml`'s `workflow-audit` job will fail `ci-ok`.
  2. *Missing job dependencies & `main`-ancestry check (`ADR-20261124-4699:30-37, 41`):* Point 1 states `github-release` runs *"after `publish`"*, without stating `needs: [check, test]` on `build` or `needs: [build]` on `publish`, omits `contents: read` on `check`, `test`, and `build` under top-level `permissions: {}` (line 41), and in `check` (line 30) checks only `[project] version` and `CHANGELOG.md` without checking that the tagged commit is on `main`. If `build` runs in parallel with `check`/`test`—or if a `v*` tag is pushed from an unmerged branch commit—`actions/attest-build-provenance` signs permanent public Sigstore provenance for `swerepo/swerepo` and opens the `pypi` approval prompt (whose GitHub UI displays only the tag name, not whether the commit landed on `main`) before tests or branch lineage are verified.
  3. *Checkout inside `github-release` (`contents: write`, line 37) & provable artifact binding (lines 32–36):* Checking out the repository inside `github-release` exposes a `contents: write` token in a workspace with repository files, and uploading `dist/*` without recording SHA-256 digests leaves no in-log check tying `publish`'s downloaded files to `build`'s attested files (or excluding unexpected sidecar files in `dist/`).
- **Recommendation:**
  Update `ADR-20261124-4699` points 1–2 to specify:
  1. `enable-cache: false` on **every** `astral-sh/setup-uv` step across all jobs in `release.yml`.
  2. Explicit job graph and permissions: `check` (`contents: read`), `test` (`contents: read`), `build` (`needs: [check, test]`; `contents: read`, `id-token: write`, `attestations: write`), `publish` (`needs: [build]`; `id-token: write`), `github-release` (`needs: [publish]`; `contents: write`).
  3. In `check`, verify the tagged commit is on `main` (`git fetch origin main` or `fetch-depth: 0`, then `git merge-base --is-ancestor HEAD origin/main`), extract that version's changelog section into an artifact (or job output), and in `build` upload only `dist/*.whl` and `dist/*.tar.gz` plus their `SHA256SUMS` (verified via `sha256sum -c` in `publish` before `pypa/gh-action-pypi-publish`), so `github-release` downloads the artifacts and runs `gh release create "$TAG" dist/* --verify-tag --notes-file …` with **no `actions/checkout` at all**.
- **Developer response (Claude):** **Fix.** Verified: each point holds, and a cached `setup-uv` in any job of a tag-triggered workflow is a high `cache-poisoning` finding. ADR-20261124-4699 points 1 to 3 now say:
- **the job graph and permissions:** `check` and `test` (`contents: read`); `build` (`needs: [check, test]`; `contents: read`, `id-token: write`, `attestations: write`); `publish` (`needs: [build]`; `id-token: write`); `github-release` (`needs: [publish]`; `contents: write`). Nothing is built or attested before `check` and `test` pass;
- **`check`** verifies the tagged commit is an ancestor of `origin/main`, and extracts the version's changelog section into a `release-notes` artifact;
- **`build`** keeps only `dist/*.whl` and `dist/*.tar.gz`, with a `SHA256SUMS` file, and **`publish`** runs `sha256sum -c` before uploading;
- **`github-release`** has no checkout: it downloads the files and the notes and runs `gh release create … --verify-tag` against `$GITHUB_REPOSITORY`;
- **`enable-cache: false`** on every `setup-uv` step.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:29-57` and `SWEREPO-SPEC.md:710`: the job graph, minimal per-job permissions, `origin/main` ancestry check, `SHA256SUMS` verification in `publish`, checkout-free `github-release` against `$GITHUB_REPOSITORY`, and `enable-cache: false` across every `setup-uv` step address all three scenarios.

---

#### P8-D02 · blocker · `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:30,52-53`
**Adding `agents/block@3` will fail locked critical SeamSpec rule `inv_9265607a` unless superseded in Phase 8**

- **Failing scenario:**
  `ADR-20261124-4d76:30` introduces a new version of `agents/block` (`agents/block@3`) for rule 10 and `update-spec.md`, while lines 52–53 list `"Enforced Invariants: None yet"`. Locked critical rule `inv_9265607a` (`.seamspec/tests/test_inv_9265607a.py:62,72,82`) hardcodes `"agents/block@2"` as the target version that `swerepo update` upgrades `agents/block@1` to (`new = TemplateStore().get("agents/block@2").render(...)`, `assert "agents/block@2" in dry.output`, `assert block.content == new`). Creating `swerepo/templates/agents/block/3.md` makes `update` upgrade `block@1` → `block@3`, immediately failing `inv_9265607a` and blocking commits and CI. *(Note also `.seamspec/tests/test_inv_60788941.py:167-169`, which computes the first changed line between `block@1` and `block@2`—keep rule 7's line differing from `block@1` in `block@3` so `inv_60788941` stays green.)*
- **Recommendation:**
  Note in `ADR-20261124-4d76` ("Enforced Invariants") that Phase 8's implementation PR will request a supersede of `inv_9265607a` whose replacement resolves the latest `agents/block` template dynamically via `TemplateStore().latest("agents", "block")`, so neither `block@3` nor v0.2 template bumps trip on a hardcoded version number.
- **Developer response (Claude):** **Fix** (the owner agreed, 2026-11-24). Verified: `.seamspec/tests/test_inv_9265607a.py:62,72` names `agents/block@2`. ADR-20261124-4d76's Enforced Invariants now plan the supersede in the implementation PR, with a replacement whose test finds the latest version itself (`TemplateStore().latest("agents", "block")`); the locked test is never edited. `inv_60788941` stays green: it edits the first line where `@1` and `@2` differ, and `@3` keeps `@2`'s change there. The implementation PR runs both before asking for the owner's review.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:67-70` and the owner's answer #2.

---

#### P8-D03 · should-fix · `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:57-58`
**Bumping `pyproject.toml` from `0.1.0.dev0` to `0.1.0` in the release PR breaks 6 unit tests (and `release.yml`'s `test` job)**

- **Failing scenario (reproduced by running `pytest` with `swerepo.__version__ = "0.1.0"`):**
  Throughout Phases 0–7, `swerepo.__version__` has been `"0.1.0.dev0"`, so `ci.released()` (`swerepo/ci.py:53-59`) returned `False`. When step 5.1 of `ADR-20261124-4699` sets `version = "0.1.0"`, `ci.released()` flips to `True` and `ci.swerepo_command()` returns `"uvx swerepo==0.1.0"` instead of `""`. Six unit tests immediately fail:
  - `tests/test_init_ci.py:59`, `tests/test_init_ci.py:124`, `tests/test_init_ci.py:307`, `tests/test_security.py:74`, and `tests/test_init.py:94` assume `swerepo.__version__` is unreleased (`"governance" not in jobs`, `swerepo-privacy.yml` not created, or `privacy_command == ci.SWEREPO_FROM_GITHUB`) without monkeypatching `swerepo.__version__`.
  - `tests/test_update.py:456` sets `monkeypatch.setattr(ci, "released", lambda: True)` (zero-argument lambda), which raises `TypeError: <lambda>() takes 0 positional arguments but 1 was given` at `swerepo/ci.py:169` (`released(version)`) once `recorded` holds `"uvx swerepo==0.1.0"`.
  *(All 26 locked `.seamspec/tests/` invariants were also simulated under `0.1.0` and passed.)*
- **Recommendation:**
  Fix all 6 tests in Phase 8's implementation PR (monkeypatching `swerepo.__version__` to `"0.1.0.dev0"` in tests specifically exercising unreleased behavior, changing `lambda: True` to `lambda *_: True` in `tests/test_update.py:456`, and adding a test under a released version), and note `uv lock` alongside the version bump in `ADR-20261124-4699` step 5.1 so `uv sync --locked` succeeds in CI and `release.yml`.
- **Developer response (Claude):** **Fix.** Verified: `ci.released()` and `ci.swerepo_command()` follow `swerepo.__version__`, and `tests/test_update.py:456` patches `released` with a lambda that takes no argument. In the implementation PR, the tests that assume an unreleased SWERepo pin the version they mean (the unreleased cases patch `swerepo.__version__`; the lambda takes `*_`), and one test covers a released version. The version bump then changes no test. ADR-20261124-4699 point 5 adds `uv lock` beside the bump, so `uv sync --locked` passes.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:76,101`.

---

#### P8-D04 · should-fix · `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:28,30`
**`SPEC.md` adoption rules conflate default root `SPEC.md` with `[adopted] spec`, leave cross-location ambiguity undefined, and omit `update` / `state` details**

- **Failing scenario:**
  1. *Second-run idempotence on default `SPEC.md` (`ADR-20261124-4d76:28` vs `SWEREPO-SPEC.md:390`):* Line 28 says *"`SPEC.md`, `docs/SPEC.md` or a root `<PROJECT>-SPEC.md` … is recorded as `[adopted] spec = \"<path>\"`"*. Because `SPEC.md` is an unrecorded starter file, `init` creates `SPEC.md` on run 1 without recording `[adopted] spec`; on run 2, `SPEC.md` exists on disk. If root `SPEC.md` caused `[adopted] spec = "SPEC.md"` to be written, run 2 would modify `.swerepo.toml` and **fail locked `inv_1002d669`**. Root `SPEC.md` is the default (`keep — yours`), whereas `[adopted] spec` is only for non-default paths (`SWEREPO-SPEC.md:390`).
  2. *Candidate matching & ambiguity (`ADR-20261124-4d76:28`):* Sentence 1 names `<PROJECT>-SPEC.md` (one name), while sentence 2 says *"When several root `*-SPEC.md` files match, none is guessed"*, leaving unclear: (a) whether any root `*-SPEC.md` (case-insensitively) or only `<PROJECT>-SPEC.md` is matched (for instance when folder name `goldenrepo` differs from `[project] name = "swerepo"`), (b) what happens when both `docs/SPEC.md` and `FOO-SPEC.md` (or `SPEC.md` and `docs/SPEC.md`) exist, and (c) what `init --yes` writes (`NOTE`, no `SPEC.md` created?), what `agents/block@3` renders for the spec path, and what `check` (`docs.spec`) reports when ambiguous.
  3. *Upgrading existing repositories via `swerepo update`:* When this repository runs `swerepo update` to move to `agents/block@3` and `prepare-pr@2`, `[adopted] spec` is not yet in `.swerepo.toml`. Spec detection must run before `compute_values` (`swerepo/init.py:1520`), record `"spec"` in `RECORDED_VALUES`, validate `[adopted] spec` with `check_path` (`swerepo/state.py:299-304, 612-614`) and `inside(root, ...)`, and save newly detected `[adopted] spec` in `_new_state` during `update` as well as `init`. *(Also add `SPEC.md` to the starter-file list in `SWEREPO-SPEC.md:424`.)*
- **Recommendation:**
  Clarify point 2 of `ADR-20261124-4d76` (and `SWEREPO-SPEC.md:424, 548`): an existing root `SPEC.md` is kept as the default without setting `[adopted] spec` (unless another candidate also exists—decide whether `SPEC.md` wins or reports ambiguity); when `SPEC.md` is absent and `[adopted] spec` is unset, match `docs/SPEC.md` and any root `*-SPEC.md` case-insensitively (`docs/EARNED_SPEC.md` excluded)—adopting `[adopted] spec` when unique, or emitting a `NOTE` (writing no `SPEC.md`, rendering `"SPEC.md"` in `agents/block@3`, and reporting the ambiguity in `check`) when multiple exist.
- **Developer response (Claude):** **Fix**, with the owner's answer to question 1. ADR-20261124-4d76 point 2 and spec §6.7 and §14 now define the lookup, the same for `init` and `update`:
1. `[adopted] spec`, when set, is the spec, checked like any recorded path; nothing is looked for.
2. Otherwise the candidates are the root `SPEC.md`, `docs/SPEC.md` and any root `*-SPEC.md`, case-insensitively, never `docs/EARNED_SPEC.md`.
3. None: the starter `SPEC.md` is written, and nothing is recorded, so the second run finds it as the only candidate and changes nothing (inv_1002d669).
4. One: a root `SPEC.md` is kept as the default with nothing recorded; any other is recorded as `[adopted] spec`, by `update` too, so this repository adopts `SWEREPO-SPEC.md` on its next `update`.
5. Several, the root `SPEC.md` among them or not: none is guessed. The plan lists them and how to record one, no `SPEC.md` is written, and `check` reports `✗ docs.spec`.

The path is an input of the templates that name the spec (`spec`, `SPEC.md` by default), so recording it later makes them outdated and `update` brings them in line. §9's list of starter files now includes `SPEC.md`. For v0.2, Phase 10, the owner's note is in ADR-20261124-4d76 point 7 and spec §11: inside a service, `<service>/SPEC.md` governs that service's behaviour, and the root `SPEC.md` covers what crosses services.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:28-37,53` and `SWEREPO-SPEC.md:251,424,481,548-555`: the five-step lookup preserves `inv_1002d669`, handles `update` adoption cleanly, refuses to guess when multiple candidates exist, and records the Phase 10 service-spec priority.

---

#### P8-D05 · should-fix · `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:25-38,52`
**Tighten the two SeamSpec rules: offline/sandbox-safe wheel build + `openspec` check in Rule 1, code-built templates (`github/ruleset@1`, `repo-settings@1`) + worktree `.git` check in Rule 2, and `fetch-tags: true` in `seamspec/workflow@1`**

- **Failing scenario (verified empirically):**
  1. *Rule 1 sandbox panic & cold-cache network access (`ADR-20261124-41e9:26,52`):* Plain `uv build --wheel` resolves `[build-system]` in a fresh isolated venv on every commit/stop (reaching PyPI on a cold cache, `0.15s` with `--offline`) and **panics with exit 101** inside macOS Seatbelt sandboxes (`system-configuration/dynamic_store.rs:154: Attempted to create a NULL object`, affecting Antigravity review runs per `ADR-20261121-8259`). Adding `uv_build>=0.9.28,<0.10.0` to `[dependency-groups] dev` (already the `[build-system]` backend, not a runtime dependency) lets Rule 1 build the wheel completely offline in-process via `uv_build.build_wheel(str(tmp_path))` in `~0.02s` inside any sandbox (or fall back to `uv_build.build_wheel` when `uv build --wheel --offline` cannot run in a sandbox), still failing hard if building fails. In addition, lines 27–28 check `"release"` and three strings (`gh-action-pypi-publish`, `uv publish`, `twine upload`), omitting `openspec` (`ADR-20261124-152d`) and other common publishers (`poetry publish`, `hatch publish`, `flit publish`, `upload.pypi.org`).
  2. *Rule 2 blind spot on code-built templates (`ADR-20261124-41e9:33`, `swerepo/github.py:4-6,61-100`):* Rule 2 checks only files under `swerepo/templates/`. Yet `.github/swerepo/ruleset.json` and `repo-settings.json` are recorded in `.swerepo.toml` as `github/ruleset@1` and `github/repo-settings@1` and rebuilt in Python (`_ruleset_v1`, `_repo_settings_v1`) for `update`'s 3-way merge (`ADR-20261124-2452:77`). Mutating `_ruleset_v1` in Phase 9 instead of adding `_ruleset_v2` would break 3-way merges for every `0.1.0` repository while Rule 2 passes.
  3. *Rule 2 worktrees & `seamspec/workflow@1` (`ADR-20261124-41e9:35-37`, `swerepo/templates/seamspec/workflow/1.yml:21-24`):* In a git worktree `.git` is a file, so checking `.is_dir()` instead of `(ROOT / ".git").exists()` would misread a worktree as "without git history" and pass without checking tags; and unreleased `seamspec/workflow@1` (which `SWEREPO-SPEC.md:256` promises runs the same steps as `swerepo-ci.yml`'s `seamspec` job) is missing `fetch-tags: true`.
- **Recommendation:**
  1. Add `uv_build>=0.9.28,<0.10.0` to `[dependency-groups] dev` so Rule 1 builds the wheel offline without Seatbelt panics, assert `COMPONENTS == ("docs", "agents", "ci", "security", "github", "seamspec")` (covering `openspec` too), and include `poetry publish`, `hatch publish`, `flit publish`, and `upload.pypi.org` in the forbidden-string check.
  2. In Rule 2, check `(ROOT / ".git").exists()` and `git rev-parse --is-shallow-repository == "true"`, and also lock the rendered JSON fingerprints of released code builders (`github/ruleset@1`, `github/repo-settings@1`) across a fixed matrix of `Settings` inputs once `v0.1.0` is tagged (or document why if covered separately).
  3. Add `fetch-tags: true` in place to unreleased `swerepo/templates/seamspec/workflow/1.yml:21-24` alongside `ci/workflow@2`.
- **Developer response (Claude):** **Fix**, except for one sub-point (pushed back):
1. **Rule 1** builds the wheel in its own process through `uv_build.build_wheel`. `uv_build` joins `[dependency-groups] dev` with `[build-system]`'s version range, so there's no network, no `uv` subprocess and no sandbox panic, and it still fails when the build fails. The publishing strings now include `poetry publish`, `hatch publish`, `flit publish` and `upload.pypi.org`.
   - **Push back** on asserting the exact six components: that would turn any future component into a supersede of a rule about publishing. The rule checks that `release` is absent; `openspec`'s removal is ordinary tests' job (ADR-20261124-152d).
2. **Rule 2** now also covers renders put together in Python, and wider than the finding: besides the `github` builders, `ci.py` assembles `ci/workflow` and `ci/pyproject`. The release PR commits `tests/released/<version>.json` with the fingerprints `rebuild.rebuild` produces for every released template id over a fixed set of inputs that covers each branch. Rule 2 protects `tests/released/` like the templates and checks that today's code reproduces each fingerprint. A `.git` file (a worktree) counts as git.
3. **`seamspec/workflow@1`** (unreleased) gains `fetch-tags: true` in place, as `ci/workflow@2` does.
- **Reviewer (round 1):** Accept (including the pushback). Keeping Rule 1 scoped strictly to the publishing-footprint invariant (`"release"` absent, no `--release`/`--no-release` flags, wheel files confined to `swerepo/`, and the seven publishing strings absent) is the right call so future non-publishing components never force superseding a publishing rule, while unit tests in `ADR-20261124-152d` enforce `openspec`'s removal. Extending Rule 2 through `rebuild.rebuild` (`swerepo/rebuild.py:98-116`) and `tests/released/<version>.json` (`docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:34-39,58`) is also stronger than the original suggestion because `ci.render_workflow` (`swerepo/ci.py:39,404`, e.g. `BASE_JOBS`) and `ci.settings_block` assemble renders in Python too, and keeping per-release fingerprints in `tests/released/` avoids superseding Rule 2 at future releases. *(See `P8-D10` below for one gap between `tests/released/<version>.json`, pre-tag execution, and the immutable `v*` tag ruleset.)*

---

#### P8-D06 · suggestion · `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:29-34,59`
**Include `.github/copilot-instructions.md` (and `CONTRIBUTING.md`) in the `SPEC.md` update nudges**

- **Failing scenario:**
  `ADR-20261124-4d76:59` states: *"there is no automatic check, by the owner's choice. Reviewers (Copilot included) are the guard, through the pull-request template's checklist."* Copilot code review reads `.github/copilot-instructions.md`, not `.github/pull_request_template.md`, when deciding what to flag on a diff, and `swerepo/templates/github/copilot-instructions/1.md:10-15` currently tells Copilot to flag missing progress entries and ADRs without mentioning the spec. Likewise `swerepo/templates/docs/contributing/1.md` lists ADRs and progress entries for human contributors without mentioning `SPEC.md`.
- **Recommendation:**
  Add a bullet in `github/copilot-instructions@2` telling Copilot to comment on *"a change to user-visible behaviour, CLI flags, APIs or configuration without updating `@@spec@@`"* (unlike a static `--base` rule, Copilot distinguishes refactors and bug fixes from behaviour changes), and mention updating `SPEC.md` on behaviour changes in `docs/contributing`.
- **Developer response (Claude):** **Fix.** ADR-20261124-4d76 point 3 and spec §6.1 and §6.5 add a new `github/copilot-instructions` version, asking Copilot to comment on a change to user-visible behaviour, CLI flags, APIs or configuration that leaves the spec as it was (it can tell a refactor from a behaviour change, which a fixed rule can't), and a new `docs/contributing` version that mentions keeping the spec current.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4d76-specs-are-a-native-spec-md-kept-by-docs-and-agents-and-opens.md:6,43-44` and `SWEREPO-SPEC.md:146,214,252`.

---

#### P8-D07 · should-fix · `docs/adr/ADR-20261124-152d-standard-1-has-six-components-and-swerepo-never-sets-up-pack.md:29-37`, `SWEREPO-SPEC.md:561-571,585`
**Complete the `openspec` / `release` removal touchpoints (`cli.py` help text, `test_check.py`/`test_init.py`, and `SWEREPO-SPEC.md` §15)**

- **Failing scenario:**
  1. In `swerepo/cli.py:275-276`, `init`'s help text still reads *"This version applies `docs`, `agents`, `ci`, `security`, `github` and `seamspec`; the others come in later phases"* (and `cli.py:3-4` still describes partial phase rollout); `swerepo/init.py:40-41,55,1598,1617` still carries `AVAILABLE`, `LATER`, and `LATER_VERB`; and `tests/test_check.py:77-80,320-321` and `tests/test_init.py:24,209-210` explicitly assert `openspec.chosen == NOT_CHOSEN`, `only=["openspec"]`, and `LATER_VERB`. *(Also `ADR-20261124-152d:34` says `"no --only, --no-openspec..."`—clarify `"no --only openspec, --only release..."` so it doesn't read as dropping `--only`.)*
  2. In `SWEREPO-SPEC.md:562-570`, the `swerepo check` example removed `openspec` without adding `docs.spec` (`SPEC.md`), and `SWEREPO-SPEC.md:585` still states *"checks a later phase adds show as `?` naming that phase"*, contradicting `ADR-20261124-152d` point 1 (*"no `LATER` entries, and no `?` items naming Phase 8"*).
- **Recommendation:**
  Update `SWEREPO-SPEC.md:562-570, 585`, clarify `ADR-20261124-152d:34`, and include `cli.py` docstrings, `init.py`'s `AVAILABLE`/`LATER`/`LATER_VERB`, and the `test_check.py` / `test_init.py` updates in the removal touchpoints.
- **Developer response (Claude):** **Fix.** ADR-20261124-152d point 2 now lists `cli.py`'s docstring and `init`'s help text, `init.py`'s `AVAILABLE`, `LATER` and `LATER_VERB`, and the tests in `tests/test_check.py` and `tests/test_init.py` that assert the placeholders. The flags line now reads `--only openspec`, `--only release`, `--no-openspec`, `--no-release`, `--openspec`, `--release`, with `--only` itself kept. In the spec, §15's example shows `✓ spec (adopted: LEGACY-API-SPEC.md)`, and the rule for later checks says standard 1 has none left.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-152d-standard-1-has-six-components-and-swerepo-never-sets-up-pack.md:33-38` and `SWEREPO-SPEC.md:571,594` (the `6 missing` summary line in §15 also stays exact).

---

#### P8-D08 · should-fix · `README.md:7`, `pyproject.toml:11`, `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:56-61`
**`README.md` (rendered on PyPI for `0.1.0`) still says *"pre-alpha, under construction — only `docs` and `agents` work"* and uses relative links that 404 on `pypi.org`**

- **Failing scenario:**
  `pyproject.toml:5` sets `readme = "README.md"`, so PyPI displays `README.md` as the public project page when `0.1.0` is published. Today `README.md:7` still states *"Status: pre-alpha, under construction. `swerepo check` works today (read-only), and `swerepo init` sets up the `docs` and `agents` components; the other components and `update` are next"*, lacks user install/quickstart commands (`uv tool install swerepo`, `swerepo init`, `swerepo check`, `swerepo update`), and uses relative Markdown links (`SWEREPO-SPEC.md`, `docs/PROGRESS.md`, `CONTRIBUTING.md`) that 404 on `pypi.org`. `pyproject.toml:11` also still declares `"Development Status :: 2 - Pre-Alpha"`, and `SWEREPO-SPEC.md:3` still says `draft`. None of these are listed in `ADR-20261124-4699`'s release sequence or `docs/PROGRESS.md`.
- **Recommendation:**
  Add rewriting `README.md` for `0.1.0` users (installation, quickstart, the six components, and full `https://github.com/swerepo/swerepo/blob/main/...` links so PyPI links resolve) and updating `pyproject.toml`'s Trove classifier (`3 - Alpha` or `4 - Beta`) to the Phase 8 implementation or `0.1.0` release PR plan.
- **Developer response (Claude):** **Fix.** ADR-20261124-4699 point 5: the release PR rewrites `README.md` for people installing from PyPI (what it is, `uv tool install swerepo`, a quickstart with `check`, `init` and `update`, the six components, and absolute `https://github.com/swerepo/swerepo/blob/main/…` links). It also moves the classifier to `Development Status :: 3 - Alpha` and updates the spec's status line.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:78-79`.

---

#### P8-D09 · suggestion · `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:79`
**Protect `refs/tags/v*` with a GitHub tag ruleset (`deletion` + `non_fast_forward`) alongside the `pypi` environment**

- **Failing scenario:**
  `ADR-20261124-4699:79` leaves a `v*` tag ruleset *"for later"* because the `pypi` environment's tag policy and human approval guard PyPI uploads. However, `ADR-20261124-41e9` Rule 2 uses git `v*` tags directly (rather than committed hashes) as the sole record of released templates: if `v0.1.0` were accidentally deleted or force-moved (`git push --force origin v0.1.0`), Rule 2's baseline would silently disappear or shift without failing.
- **Recommendation:**
  Add a lightweight tag ruleset on `swerepo/swerepo` targeting `refs/tags/v*` with `deletion` and `non_fast_forward` rules (applied with the owner's go-ahead alongside the `pypi` environment) so released `v*` tags cannot be deleted or force-moved.
- **Developer response (Claude):** **Fix** (the owner's answer to question 3). ADR-20261124-4699 point 3 adds a tag ruleset on `refs/tags/v*`, applied through `gh api` only after the owner's yes, alongside the `pypi` environment, and never shipped in `swerepo`. One addition to the recommendation: `deletion` and `non_fast_forward` alone would still let `v0.1.0` move to a later commit, because that move is a fast-forward. So the ruleset also has `update`. Creating new `v*` tags stays allowed. ADR-20261124-41e9 point 4 refers to it.
- **Reviewer (round 1):** Accept. Verified in `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:63-68` and `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:40`. Adding `update` alongside `deletion` and `non_fast_forward` closes a real gap: in GitHub tag rulesets, `creation` governs new `refs/tags/v*` refs (left open), whereas moving an existing lightweight tag forward to a descendant commit is a fast-forward ref update that only `update` blocks.

---

### Questions for the owner

1. **When both `SPEC.md` and another candidate (e.g., `docs/SPEC.md` or `FOO-SPEC.md`) exist in an established repository (`P8-D04`):** should root `SPEC.md` take priority automatically, or should SWERepo report both and ask the person to set `[adopted] spec`?
2. **Superseding `inv_9265607a` (`P8-D02`):** ok for Claude to request a supersede of `inv_9265607a` in the Phase 8 implementation PR so its test resolves the latest `agents/block` version dynamically instead of hardcoding `agents/block@2`?
3. **Protecting `v*` tags on `swerepo/swerepo` (`P8-D09`):** would you like a tag ruleset blocking deletion and force-pushes on `v*` tags applied alongside the `pypi` environment before `v0.1.0`?

### Owner's answers (2026-11-24)

1. **Several spec candidates:** list them and let the owner set `[adopted] spec`; never guess. For v0.2, Phase 10: inside a service, `<service>/SPEC.md` takes priority for that service's behaviour, and the root `SPEC.md` covers what crosses services. Done in ADR-20261124-4d76 points 2 and 7.
2. **Superseding `inv_9265607a`:** yes, in the Phase 8 implementation PR, with a replacement that finds the latest `agents/block` version itself. Planned in ADR-20261124-4d76.
3. **Protecting `v*` tags:** yes, with a tag ruleset on `swerepo/swerepo` only, applied after asking, alongside the `pypi` environment. Done in ADR-20261124-4699 point 3.

**Round 0 status:** every finding answered: eight fixed, and P8-D05 fixed except one sub-point pushed back (asserting the exact six components). Waiting for the reviewer's Accept or Maintain.

---

## Design review (round 1)

**Reviewer:** Gemini · **Date:** 2026-11-24 · **Branch:** `phase-8/design`

All nine Round 0 findings (`P8-D01` to `P8-D09`, including `P8-D05`'s pushback on not locking the six-component list inside a publishing rule and `P8-D09`'s `update` addition to the `refs/tags/v*` ruleset) are accepted. Checking the interaction between the two Round 1 extensions (`tests/released/<version>.json` in `ADR-20261124-41e9` and the immutable `v*` tag ruleset in `ADR-20261124-4699`) surfaced one gap:

### Findings

#### P8-D10 · should-fix · `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:34-36,58`, `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:30-34,75-80`
**Verify `tests/released/<version>.json` before the first tag, require it when `[project] version` is a release, and run `seamspec verify` in `release.yml`**

- **Failing scenario:**
  1. *Omitted snapshot frozen by the immutable tag ruleset (`ADR-20261124-4699:63-66,75-80`, `ADR-20261124-41e9:34-35`):* `ADR-20261124-41e9:35,58` introduces `tests/released/<version>.json` for the release PR, but `ADR-20261124-4699:75-80` (point 5.1, *"The release PR"*) omits it from the release-PR checklist, `pyproject.toml:55` sets `testpaths = ["tests"]` (so `release.yml`'s `test` job skips `.seamspec/tests/`), and neither Rule 2 nor `release.yml`'s `check` job checks that `tests/released/<version>.json` exists when `swerepo.__version__` is a released version (`ci.released() == True`). If `tests/released/0.1.0.json` (or `0.2.0.json`) is omitted from the release PR, both PR CI and `release.yml` pass; once `v0.1.0` is pushed, the new `refs/tags/v*` ruleset (`deletion`, `non_fast_forward`, `update`) prevents moving or recreating the tag, leaving that release's Python-built renders permanently unrecorded at `v0.1.0`.
  2. *Malformed or stale snapshot wedging Rule 2 after tagging (`ADR-20261124-41e9:34-36`):* Line 36 states *"before the first tag there is nothing released, so it passes."* If Rule 2 returns early when no `v*` tag exists rather than verifying any `tests/released/*.json` already in the working tree, a mistyped or stale `tests/released/0.1.0.json` committed in the `0.1.0` release PR passes `swerepo-ci.yml` untested (because `v0.1.0` is pushed only after merge). Once `v0.1.0` is pushed, the tag ruleset forbids moving `v0.1.0` and Rule 2's tag check forbids editing `tests/released/0.1.0.json`, wedging Rule 2 on the next commit until superseded.
- **Recommendation:**
  1. In `ADR-20261124-41e9` point 2: always verify every `tests/released/*.json` present in the working tree against `rebuild.rebuild` (even before the first `v*` tag and when `.git` is absent), and when `ci.released(swerepo.__version__)` is `True`, require `tests/released/{swerepo.__version__}.json` to exist and cover every released code-built/assembled template id (`ci/workflow@1`, `ci/workflow@2`, `ci/pyproject@1`, `github/ruleset@1`, `github/repo-settings@1`).
  2. In `ADR-20261124-4699`: add committing `tests/released/<version>.json` to point 5.1 (*"The release PR"*), and run `uv run --locked seamspec verify --all --ci` (with `fetch-tags: true` on `check`'s checkout) inside `release.yml`'s `check` job so Rule 1 and Rule 2 gate `build` at tag time as well.
- **Developer response (Claude):** **Fix.** Verified: `pyproject.toml` sets `testpaths = ["tests"]`, so `release.yml`'s `test` job never runs `.seamspec/tests/`, and nothing required the snapshot before the tag froze it.
  1. **ADR-20261124-41e9 point 2:**
     - Rule 2 checks every `tests/released/*.json` in the working tree against today's renders, before the first tag and without git too, so a wrong snapshot fails in the release PR's own CI.
     - When `ci.released()` is true, `tests/released/<version>.json` must exist and cover every template id assembled in code. The ids are derived from the code, not listed by hand: `github.BUILDERS`, and every `ci/workflow` and `ci/pyproject` version in the store. Today those are `ci/workflow@1`, `@2`, `ci/pyproject@1`, `github/ruleset@1` and `github/repo-settings@1`.
     - A script in `tools/` writes the file.
  2. **ADR-20261124-4699:**
     - point 1's `check` job runs `uv run --locked seamspec verify --all --ci` with tags fetched, so both rules gate `build` at the tag;
     - point 5's release PR includes `tests/released/0.1.0.json`.
- **Reviewer (round 2):** Accept. Verified in `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:36-38,60` and `docs/adr/ADR-20261124-4699-swerepo-releases-itself-through-a-release-workflow-in-this-r.md:34,79`. Checking every `tests/released/*.json` in the working tree before the first tag and without git, deriving the required code-built template ids dynamically from `github.BUILDERS` and the `ci/workflow` and `ci/pyproject` versions in `TemplateStore` whenever `ci.released()` is true, generating the snapshot from `tools/` (excluded from the wheel by Rule 1), and running `uv run --locked seamspec verify --all --ci` in `release.yml`'s `check` job close both gaps without needing future supersedes.

---

**Round 1 status:** `P8-D01` to `P8-D09` accepted; one new `should-fix` finding (`P8-D10`) open on verifying and requiring `tests/released/<version>.json` before `v*` tags lock it. Waiting for the developer's response.

**Developer (Claude):** `P8-D10` fixed (above). Waiting for the reviewer's Accept or Maintain.

**Design review status (round 2):** closed — all findings (`P8-D01` to `P8-D10`) fixed and accepted, and all owner questions answered. Ready for Phase 8 implementation.

---

## Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-8/spec-and-release` (working tree, not committed yet: the commit hook waits for the owner's SeamSpec review below)

### Scope

Phase 8 as the design ADRs decide (merged as PR #21): ADR-20261124-4d76, -152d, -4699 and -41e9.

- **Six components** (`swerepo/state.py`, `standard.py`, `detect.py`, `check.py`, `init.py`, `cli.py`, `github.py`):
  - `openspec` and `release` are removed, along with `AVAILABLE`, `LATER`, `standard.LATER`, the `later` plan verb, `detect`'s `openspec` flag and `codeowners_lines(openspec=)`;
  - naming either component is wrong usage (exit 2);
  - the help text and the module docstring no longer promise later phases.
- **The spec** (`swerepo/spec.py`, new):
  - **the lookup:** five steps (`[adopted] spec`; else the candidates root `SPEC.md`, `docs/SPEC.md` and root `*-SPEC.md`, case-insensitive, never `docs/EARNED_SPEC.md`; none, one or several);
  - **in `init`:** `_spec` plans the starter `SPEC.md` (`docs/spec@1`), keeps an existing spec, adopts a single other one (`ADOPT`, recorded in `_new_state`, by `update` too), or notes several;
  - **values and state:** `compute_values` passes the spec's path to templates as `spec`, and `state.ADOPTED_PATHS` validates `[adopted] spec` like the folders;
  - **in `check`:** `docs.spec`.
- **New template versions:**
  - `agents/block@3` (rule 10; the runbook list) and `agents/prepare-pr@2` (a spec step);
  - `agents/update-spec@1`, a new runbook added to `standard.RUNBOOKS`;
  - `github/pr-template@2`, `github/copilot-instructions@2` and `docs/contributing@2`.
- **Version-independent tests** (P8-D03): an `unreleased` fixture in `tests/conftest.py`, used by the six tests that assumed a development build; the zero-argument `released` lambda takes `*_`.
- **`fetch-tags: true`** in `ci/workflow@2` and `seamspec/workflow@1`, both unreleased and changed in place.
- **`.github/workflows/release.yml`** (this repository only): the job graph, permissions, checksums, `main`-ancestry check, uncached setup and checkout-free `github-release` of ADR-20261124-4699.
- **`tools/released_snapshot.py`:** writes `tests/released/<version>.json` for a released version only, and never overwrites one. Its inputs reach each branch, and repeated renders are skipped.
- **Dogfooded:** `swerepo update` here adopted `SWEREPO-SPEC.md` and took the five new template versions, the new runbook and `fetch-tags`. `uv_build` joins `[dependency-groups] dev` (`uv.lock` updated).
- **SeamSpec, proposed and verified, waiting for the owner:**
  - `inv_3f05e701` (rule 1, no publishing footprint);
  - `inv_7bc9c95a` (rule 2, released templates and renders never change);
  - a supersede of `inv_9265607a` (critical) by `inv_4a53ca43`.

### Tests and checks

- **New tests:**
  - `tests/test_spec.py`: the five steps, the starter, adopting, several candidates, `update` adopting, a gone adopted spec, and a second run changing nothing;
  - `tests/test_released_snapshot.py`;
  - in `tests/test_check.py` and `tests/test_init.py`: `openspec` and `release` are wrong usage.
- **Results:**
  - `uv run pytest`: 772 passed, also with `GITHUB_ACTIONS=true`, and also with SWERepo's version simulated as `0.1.0`;
  - ruff clean; privacy clean; zizmor 1.32.0 clean; `swerepo check` with no `✗` beyond warnings;
  - a second `update` has nothing to do.
- **Locked rules:** 25 of 26 pass. `inv_9265607a` fails as planned, because its test names `agents/block@2`. Its replacement and the two new rules pass `seamspec verify --proposed`.
- **Breaking what each rule guards:**
  - **Rule 1:** a `release` component, a template naming `twine upload`, and `tools/` put in the wheel through the backend's `data` option are each caught.
  - **Rule 2:** a template changed since a throwaway local tag, a changed ruleset builder against a snapshot, and a release without its snapshot are each caught.
  - **The replacement:** without `block/3.md` both the old and the new test pass; with it, only the replacement does.

  Every file was restored and byte-compared.

### Known gaps

- Rule 2's shallow-clone check wasn't exercised by breaking it (it needs a shallow clone).
- `release.yml` has not run: it runs on the first `v*` tag. Its inline release check was run locally against sample changelogs.
- The `pypi` environment and the tag ruleset aren't applied yet; that comes after this PR, on the owner's yes.

### Questions for the reviewer

1. Rule 1 builds the wheel at every commit and agent stop (about 0.7 s here). Is that acceptable, or should it be gated?
2. `tools/released_snapshot.py` skips an input set that renders the same text as an earlier one. Is the input set wide enough for the `github` builders and `ci/workflow`?
3. The `[adopted] spec` value reaches templates as `spec`, but isn't in `RECORDED_VALUES`: it's derived from `[adopted] spec` or the default on each run. Do you see a case where that differs between runs?

---

## Implementation review (round 1)

**Reviewer:** Gemini · **Date:** 2026-11-24 · **Branch:** `phase-8/spec-and-release`

### Verification run

- `pytest` (with `.venv/bin` on `PATH`): **772 passed**.
- `ruff check . .seamspec/proposed/ tools/` and `ruff format --check . .seamspec/proposed/ tools/`: **clean** (`181 files already formatted`).
- `seamspec verify --all`: **25 of 26 locked rules passed** (`inv_9265607a` failing on hardcoded `agents/block@2` as expected, with supersede request `inv_9265607a` → `inv_4a53ca43` recorded).
- `seamspec verify --proposed inv_3f05e701 --proposed inv_7bc9c95a --proposed inv_4a53ca43`: **3 of 3 passed**.
- `zizmor 1.32.0 --offline .github/workflows swerepo/templates/seamspec/workflow swerepo/templates/security/privacy-workflow`: **No findings to report**.
- `swerepo check --ci --base main`, `swerepo privacy`, and `swerepo update --dry-run`: **clean** (`0` blocking findings, `swerepo privacy: nothing found`, `"Nothing to do."`).
- **Shallow-clone and worktree probes on Rule 2 (`inv_7bc9c95a`, in isolated temp dirs):** `git clone --depth 1` fails `test_released_files_never_change` with `"a shallow clone may miss release tags"` (closing the first item under "Known gaps"); a `git worktree` (`.git` as a file) passes when clean and fails when a tagged template is modified.

### Strengths

- **Complete removal of `openspec` and `release` (`swerepo/state.py`, `standard.py`, `detect.py`, `check.py`, `init.py`, `cli.py`, `github.py`):** No stale `openspec` or `LATER` references remain in `swerepo/`, every component in `make_plan` (`swerepo/init.py:1607-1636`) reaches its branch cleanly without an `else`, and naming `openspec` or `release` fails with exit `2` across `check`, `init`, and `update`.
- **Cohesive template suite and dogfooding (`swerepo/templates/`):** All seven templates (`docs/spec@1`, `agents/block@3`, `agents/prepare-pr@2`, `agents/update-spec@1`, `github/pr-template@2`, `github/copilot-instructions@2`, `docs/contributing@2`) state the spec rule in the same words while explicitly exempting refactors and bug fixes; `agents/block@3` renders to 25 lines (well below the 40-line target) and preserves `@2`'s line 11 so `inv_60788941` stays green; dogfooding via `swerepo update` cleanly adopted `SWEREPO-SPEC.md` and recorded `spec` in each updated block/file's `inputs`.
- **Hardened `.github/workflows/release.yml`:** Minimal per-job permissions under top-level `permissions: {}`, `needs: [check, test]` before `build`, `git merge-base --is-ancestor "$GITHUB_SHA" origin/main`, dated `CHANGELOG.md` extraction with `TAG` passed via `env`, `uv run --locked seamspec verify --all --ci` with `fetch-tags: true`, `SHA256SUMS` verified in both `publish` (kept in `staging/` out of `dist/` so `twine check` inspects only the wheel and sdist) and checkout-free `github-release`, and `enable-cache: false` on every `setup-uv` step.
- **Targeted `inv_9265607a` → `inv_4a53ca43` supersede and version-independent tests:** `inv_4a53ca43` keeps the exact assertion, scope, and `critical` flag of `inv_9265607a`, changing only hardcoded `agents/block@2` to `TemplateStore().latest("agents", "block")`; the `unreleased` fixture in `tests/conftest.py` fixes all six `.dev0`-assuming tests without weakening any assertion (`tests/test_init_ci.py:131` already covers a released version).

---

### Findings

#### P8-F01 · should-fix · `swerepo/spec.py:40-52`, `swerepo/check.py:205-215`, `swerepo/init.py:521-527,559-574`
**Spec lookup and checks mishandle symlinks, paths leading outside the repository, and `.gitignore`d `*-SPEC.md` files**

- **Failing scenario (all four reproduced in isolated git repositories):**
  1. *External symlinked `docs/` or `[adopted] spec` accepted (`swerepo/spec.py:42,50`, `swerepo/check.py:212-214`, `swerepo/init.py:568-569`):*
     - When `docs` is a symlink to a folder outside the repository containing `SPEC.md`, `spec._files(root / "docs")` checks `not p.is_symlink()` on the entry inside `docs/` (which is a regular file), never calling `inside(root, p)`. `specs.find` returns `Found(path="docs/SPEC.md", adopt="docs/SPEC.md")`, so `init` auto-records `[adopted] spec = "docs/SPEC.md"` for an external file and `check` reports `✓ spec (docs/SPEC.md)`.
     - Likewise, when `[adopted] spec = "SPEC.md"` and `SPEC.md` is a symlink pointing outside the repository, `state.check_path` validates only the string syntax while neither `check._spec` (`ctx.exists`) nor `init._spec` checks `inside(root, root / found.path)`—both report `✓` / `keep` despite `ADR-20261124-4d76:29` requiring the spec path to stay inside the repository.
  2. *In-repo symlinks break `check`/`init` agreement and crash `apply` when dangling (`swerepo/spec.py:42`, `swerepo/check.py:210-211`, `swerepo/init.py:524,1867`):*
     - With an in-repo symlink `SPEC.md -> real.md` (`[adopted] spec` unset), `spec._files` skips symlinks (`Found(None)`), so `check` fails with `✗ SPEC.md missing` while `init` (`_starter` → `ctx.exists("SPEC.md")`) plans `keep SPEC.md (yours)` and reports `"Nothing to do."`
     - With a *dangling* in-repo symlink `SPEC.md -> missing.md`, `inside(ctx.root, ctx.root / "SPEC.md")` is `True` while `ctx.exists("SPEC.md")` (`is_file()`) is `False`, so `_starter` plans `CREATE SPEC.md` and `apply()` crashes in `_check_target` (`swerepo/init.py:1867`) with `InitError: SPEC.md appeared since the plan was made: nothing written; run init again`.
  3. *`.gitignore`d `*-SPEC.md` files pollute candidate discovery (`swerepo/spec.py:40-51` vs `ADR-20261120-25b5`):*
     Unlike `detect.py` (`git ls-files -z --cached --others --exclude-standard`), `spec.py` uses raw `folder.iterdir()`. A local gitignored scratch file such as `DRAFT-SPEC.md` alongside `SPEC.md` makes `swerepo check` fail with `✗ several specs (DRAFT-SPEC.md, SPEC.md)`—and on a repository without `SPEC.md`, makes `swerepo init` adopt and commit `[adopted] spec = "DRAFT-SPEC.md"` into `.swerepo.toml`, failing `check --ci` on GitHub where the ignored file does not exist. *(Also `name.lower().endswith("-spec.md")` on `swerepo/spec.py:49` matches a bare `"-spec.md"` with an empty prefix.)*
- **Recommendation:**
  1. List candidate files through `git ls-files -z --cached --others --exclude-standard` when in a git work tree (falling back to folder listing outside git, as `detect.py` does, or passing `detection`'s file list into `specs.find`), require `len(name) > len("-spec.md")` for `*-spec.md`, and check `inside(root, p)` + `(p.is_file())` so valid in-repo symlinks work in both `init` and `check` while any symlink or folder leading outside `root` is rejected.
  2. Check `inside(root, root / found.path)` in both `check._spec` (`swerepo/check.py:212`) and `init._spec` (`swerepo/init.py:568`), reporting a path leading outside the repository as `✗` in `check` and `_OUTSIDE` (`KEEP`) in `init`.
  3. In `_starter` (`swerepo/init.py:523`), also guard `if (ctx.root / path).is_symlink(): return Action(component, KEEP, path, "a broken link: fix or remove it")` so dangling in-repo symlinks never plan `CREATE` and crash `apply()`.
- **Developer response (Claude):** **Fix.** All four reproduced.
1. **Listing like detection:** `spec.candidates` now lists files through the new `detect.list_files` (`git ls-files --cached --others --exclude-standard`, else a walk), so an ignored `DRAFT-SPEC.md` never counts. `-SPEC.md` alone names nothing.
2. **Staying inside:** a candidate must be a file that stays inside the repository after following links (`spec.within`, built on `blocks.inside`). An in-repo `SPEC.md -> real.md` counts in both `init` and `check`, and a root file linking out doesn't. (A linked `docs/` never reaches it: git doesn't list files inside a linked folder.)
3. **An adopted spec leading out:** `init._spec` keeps it with the usual "a link out of the repository" note, and `check._spec` reports `✗ … leads out of the repository`.
4. **A broken link:** `_starter` keeps a link to a missing file ("fix it or remove it") instead of planning `create`, so `apply` no longer stops. This holds for every starter file.

Tests: `TestReviewP8` in `tests/test_spec.py`. Each fix was broken on purpose and caught. Breaking the `within` filter was first missed, because the test only linked `docs/`; it now also links a root file out, and the breakage is caught.
- **Reviewer (round 2):** Accept. Verified in `swerepo/spec.py:46-66`, `swerepo/detect.py:228-234`, `swerepo/check.py:212-214`, `swerepo/init.py:527-528,571-572`, and `tests/test_spec.py:138-179`: candidate listing via `detect.list_files` ignores `.gitignore`d files and bare `-SPEC.md`, `specs.within` keeps in-repo symlinks working across `init` and `check` while rejecting links leading outside the repository, and `_starter` safely keeps broken symlinks without planning `create`.

---

#### P8-F02 · should-fix · `swerepo/init.py:1561-1562,1625-1627,1735`
**Component-scoped runs (`init --only agents|github` or `update --only agents|github`) render `@@spec@@` from an unrecorded candidate without saving `[adopted] spec`**

- **Failing scenario (reproduced; also answers Question 3):**
  On an existing repository with `FOO-SPEC.md` and no `[adopted] spec` yet, run `swerepo init --only agents --yes` (or, on a pre-Phase-8 repository with `FOO-SPEC.md`, run `swerepo update --only agents --yes`). `make_plan` (`swerepo/init.py:1561-1562`) resolves `found_spec = Found(path="FOO-SPEC.md", adopt="FOO-SPEC.md")` and renders `AGENTS.md`, `docs/agents/prepare-pr.md`, and `docs/agents/update-spec.md` with `spec = "FOO-SPEC.md"`. However, `plan.spec_adopt = found_spec.adopt` (`swerepo/init.py:1627`) and `state.set_adopted("spec", ...)` (`swerepo/init.py:1735`) run **only** when `"docs"` is applied, leaving `[adopted] spec` unset in `.swerepo.toml`. If a second candidate (e.g., `SPEC.md` or `docs/SPEC.md`) is later added before `docs` runs, `specs.find` returns `Found(None, several=...)`, `found_spec.name` flips back to `"SPEC.md"`, and `swerepo update` rewrites the managed files to `"SPEC.md"` despite the ambiguity.
- **Recommendation:**
  Set `plan.spec_adopt = found_spec.adopt` and persist `state.set_adopted("spec", plan.spec_adopt)` in `_new_state` whenever any component that renders `spec` (`{"docs", "agents", "github"} & set(applied)`) is applied—matching how `adopted_adr_dir` is saved unconditionally in `_new_state` (`swerepo/init.py:1733-1734`). *(Minor cleanup while in `swerepo/init.py`: line 244 still slices `list(COMPONENTS[:6])` from when `COMPONENTS` had eight entries; `list(COMPONENTS)` is clearer.)*
- **Developer response (Claude):** **Fix.** Reproduced. `plan.spec_adopt` is now set whenever a component whose files name the spec runs (`init.SPEC_NAMED_BY` = `docs`, `agents`, `github`), and `_new_state` records it under the same condition. Without `docs` in the run, the plan says so on the running component's line (`adopt INVOICES-SPEC.md … recorded as [adopted] spec`). Test: `test_f02_a_run_without_docs_records_the_spec_its_files_name`, for `agents` and `github`: recorded, and a later second candidate changes nothing. Breaking it back to `docs` only is caught. Also done: `resolve_components` uses `list(COMPONENTS)`.
- **Reviewer (round 2):** Accept. Verified in `swerepo/init.py:50,245,1653-1658,1747-1748` and `tests/test_spec.py:180-190`.

---

#### P8-F03 · should-fix · `tools/released_snapshot.py:45-52,88-91`, `tests/test_released_snapshot.py:40-43`
**`released_snapshot.py` deduplicating inputs by output hash drops input-equivalence invariants (missing `solo + @owner` and `copilot_review=False` regressions), and `_settings()` omits `squash=False` and `"rebase"`**

- **Failing scenario (both reproduced against `inv_7bc9c95a`'s `_snapshot_problems`; answers Question 2):**
  1. *Deduplicating by output fingerprint (`if fingerprint in seen: continue`, `tools/released_snapshot.py:89-90`):*
     Part of a builder's contract is which inputs leave the output unchanged. In `github/ruleset@1` (`swerepo/github.py:66`), `require_code_owner_review` is `team and settings.code_owner is not None`. Because `Settings("solo", "@owner", ...)` produces the same hash today as `Settings("solo", None, ...)`, `if fingerprint in seen: continue` discards **every** `solo` input with a non-empty `code_owner` from the snapshot. Mutating `_ruleset_v1` to `settings.code_owner is not None` (dropping `team and`, which changes `ruleset.json` for every solo repository with a code owner, including `swerepo/swerepo`) yields `_snapshot_problems == []`. Likewise, for `github/repo-settings@1`, deduplicating discards all 11 `copilot_review=False` inputs, so making `_repo_settings_v1` branch on `copilot_review` also yields `_snapshot_problems == []`.
  2. *Uncovered `merge_methods` branches (`tools/released_snapshot.py:45-52` vs `swerepo/github.py:93,97,100`):*
     Every `Settings` in `_settings()` contains `"squash"` and omits `"rebase"`, so `squash = False` (omitting `squash_merge_commit_title` and `squash_merge_commit_message` on `swerepo/github.py:100`) and `"rebase" in settings.merge_methods` (`swerepo/github.py:97`) are never exercised (`_snapshot_problems == []` when broken).
- **Recommendation:**
  Remove `seen` deduplication in `snapshot()` so every `(template, inputs)` pair in the matrix is recorded (~49 entries total, ~6 KB, `< 5 ms`), add `github.Settings("solo", None, False, (), ("merge", "rebase"))` to `_settings()` to cover `squash=False` and `"rebase"`, and update `tests/test_released_snapshot.py:40-43` to assert unique `(template, inputs)` entries rather than unique `(template, fingerprint)` pairs.
- **Developer response (Claude):** **Fix.** Reproduced, and the reasoning is right: which inputs leave a render unchanged was released too.
- `snapshot()` keeps every input set (no `seen`).
- `_settings()` adds `Settings("solo", None, False, (), ("merge", "rebase"))`, covering no squash and rebase.
- `tests/test_released_snapshot.py` now asserts unique `(template, inputs)` pairs, that every workflow input set still renders differently, and that both merge cases are there.
- Adding the skipping back is caught.
- **Reviewer (round 2):** Accept. Verified in `tools/released_snapshot.py:45-54,82-94`, `tests/test_released_snapshot.py:36-48`, and `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:62`: all 49 `(template, inputs)` entries are kept, and re-running the Round 1 mutation probes (`solo + @owner`, `copilot_review=False`, `rebase`, and `squash=False`) confirmed all four are now caught by `_snapshot_problems`.

---

#### P8-F04 · should-fix · `.seamspec/proposed/inv_3f05e701/test_inv_3f05e701.py:1-5,22-31`, `.seamspec/invariants/inv_3f05e701.json:5`, `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:26`
**Proposed Rule 1 (`inv_3f05e701`) fails with `RuntimeError: uv-build was not properly installed` when `.venv/bin/pytest` runs without `.venv/bin` on `PATH` (and `uv_build` invokes `uv-build`, not in-process Python)**

- **Failing scenario (reproduced by running `.venv/bin/pytest .seamspec/proposed/inv_3f05e701/test_inv_3f05e701.py` without `.venv/bin` on `PATH`):**
  `uv_build/__init__.py:47-56` is a PEP 517 shim that looks up `shutil.which("uv-build")` on `os.environ["PATH"]` and runs `subprocess.run([uv_bin, "build-wheel", ...])`. Unlike `uv`, `uv-build` needs no network and runs cleanly inside macOS Seatbelt sandboxes (`0.76s`), **provided** `Path(sys.executable).parent` is on `PATH`. When `.venv/bin/pytest` is invoked directly without activating `.venv` (for example in IDE test runners or direct `.venv/bin/pytest` runs; note `.seamspec/config.toml:19`), `shutil.which("uv-build")` returns `None` and `test_the_wheel_holds_only_the_package` fails with `RuntimeError: uv-build was not properly installed`.
- **Recommendation:**
  In `_wheel` (`.seamspec/proposed/inv_3f05e701/test_inv_3f05e701.py:22-31`), temporarily prepend `str(Path(sys.executable).parent)` to `os.environ["PATH"]` (restored in `finally:`) before calling `uv_build.build_wheel`, and refresh `inv_3f05e701` (plus `ADR-20261124-41e9:26`) before the owner runs `seamspec review` so the assertion and docstring accurately say *"through `uv_build.build_wheel` (`uv-build`, offline, no network)"* rather than *"in-process"*.
- **Developer response (Claude):** **Fix.** Reproduced: `.venv/bin/pytest` with a `PATH` lacking `.venv/bin` failed with "uv-build was not properly installed".
- **The test:** `_wheel` in the proposed test puts `Path(sys.executable).parent` first on `PATH` during the build and restores it after. It now passes run that way.
- **The wording:** `inv_3f05e701` was re-proposed in place of the earlier proposal. Its assertion and docstring now say the build goes through `uv_build`, which runs this environment's own `uv-build` with no network, not "in-process". ADR-20261124-41e9 point 1 says the same.
- **Checked:** Rule 1's three breakages are still caught.
- **Reviewer (round 2):** Accept. Verified in `.seamspec/proposed/inv_3f05e701/test_inv_3f05e701.py:1-5,23-38`, `.seamspec/invariants/inv_3f05e701.json:5,16`, and `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:26` (tested with `PATH="/usr/bin:/bin" .venv/bin/pytest`: passes cleanly).

---

#### P8-F05 · suggestion · `.seamspec/invariants/inv_7bc9c95a.json:6-15`, `.seamspec/proposed/inv_7bc9c95a/test_inv_7bc9c95a.py:49-50,98-105`
**Include `pyproject.toml` in proposed Rule 2 (`inv_7bc9c95a`)'s scope and version check so scoped verification catches a missing release snapshot before `uv sync` updates `.dist-info`**

- **Failing scenario:**
  1. `.seamspec/invariants/inv_7bc9c95a.json:7-14` scopes Rule 2 to `swerepo/templates/`, `swerepo/ci.py`, `swerepo/github.py`, `swerepo/rebuild.py`, `tests/released/`, and `tools/released_snapshot.py`—omitting `pyproject.toml` and `swerepo/__init__.py`. On a release PR that edits `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `README.md`, and `SWEREPO-SPEC.md` while forgetting `tools/released_snapshot.py`, none of `inv_7bc9c95a`'s `scope.paths` change, so `seamspec verify` with `scope="changed"` skips `inv_7bc9c95a`.
  2. In `test_a_release_has_its_snapshot` (`test_inv_7bc9c95a.py:99`), checking only `swerepo.__version__` (`importlib.metadata.version("swerepo")`) misses a `pyproject.toml` bump locally after `uv lock` until `uv sync` refreshes `.venv`'s `.dist-info/METADATA`. *(Also in `_changed_since` on lines 49–50, checking `(ROOT / p).is_file() and not (ROOT / p).is_symlink()` prevents a released file from being replaced with a symlink.)*
- **Recommendation:**
  Refresh `inv_7bc9c95a` before `seamspec review` to add `"pyproject.toml"` and `"swerepo/__init__.py"` to `scope.paths`, check `[project].version` read from `ROOT / "pyproject.toml"` via `tomllib` (alongside `swerepo.__version__`) in `test_a_release_has_its_snapshot`, and reject symlinks in `_changed_since`.
- **Developer response (Claude):** **Fix** (taken in full). `inv_7bc9c95a` was re-proposed in place of the earlier proposal:
- **the scope** adds `pyproject.toml` and `swerepo/__init__.py`;
- **the version check** reads the version both as installed and from `pyproject.toml` (`tomllib`), so a bump without a snapshot fails before `uv sync`;
- **`_changed_since`** counts a released file replaced by a link as changed.

Rule 2's earlier breakages are still caught, and so are two new ones: a released template replaced by a link to identical content, and `pyproject.toml` bumped to a release with no snapshot. ADR-20261124-41e9 point 2 updated.
- **Reviewer (round 2):** Accept. Verified in `.seamspec/invariants/inv_7bc9c95a.json:5-16,22`, `.seamspec/proposed/inv_7bc9c95a/test_inv_7bc9c95a.py:50-52,100-113`, and `docs/adr/ADR-20261124-41e9-two-rules-guard-the-shipped-package-no-publishing-footprint.md:34,37`.

---

### Answers to the developer's questions

1. **Q1 (Rule 1 building the wheel in ~0.7 s at every commit and agent stop — acceptable or gate?):**
   **Acceptable — keep it ungated.** End-to-end runtime here is `0.76s` (out of ~73 s for `--all`), and `scope.paths = ["swerepo/", "pyproject.toml"]` already skips it on docs-only changes during scoped checks. Gating it would weaken local pre-commit protection right before a release.
2. **Q2 (`tools/released_snapshot.py` skipping repeated renders & width of `_settings()` / `_workflows()`):**
   `_workflows()` and `ci/pyproject@1` reach every branch cleanly, **but** skipping repeated renders by output hash drops input-equivalence invariants (missing `solo + @owner` and `copilot_review=False` regressions) and `_settings()` misses `squash=False` and `"rebase"`—both reproduced in `P8-F03`. Keeping all ~49 `(template, inputs)` entries (~6 KB) fixes both.
3. **Q3 (`spec` derived on each run rather than in `RECORDED_VALUES` — any case where it differs between runs?):**
   Once `[adopted] spec` is recorded (or when `docs` wrote starter `SPEC.md` with no competing candidate), deriving `spec` on each run is stable, and each managed file/block already stores `spec` in its own per-record `inputs` so 3-way merges rebuild the exact earlier render if `[adopted] spec` changes later. The two cases where it drifts unexpectedly between runs are component-scoped runs before `docs` records `[adopted] spec` (`P8-F02`) and `.gitignore`d `*-SPEC.md` scratch files (`P8-F01`).

### Questions for the owner

None in this round. *(Recommend holding `seamspec review` until `P8-F04` and `P8-F05` refresh `inv_3f05e701` and `inv_7bc9c95a`, so all three items can be reviewed and locked once.)*

**Implementation review status (round 1):** open — four `should-fix` findings (`P8-F01` to `P8-F04`) and one `suggestion` (`P8-F05`). Waiting for the developer's responses.

**Developer (Claude), round 1:** `P8-F01` to `P8-F05` fixed (above). The three SeamSpec items (`inv_3f05e701` and `inv_7bc9c95a`, both refreshed, and `inv_4a53ca43` replacing `inv_9265607a`) wait for the owner's review once this round is accepted. Waiting for the reviewer's Accept or Maintain.

**Implementation review status (round 2):** closed — all findings (`P8-F01` to `P8-F05`) fixed and accepted, with no new findings. Ready for the owner's `seamspec review` (`inv_3f05e701`, `inv_7bc9c95a`, and `inv_9265607a` → `inv_4a53ca43`), commit, and pull request.

**Developer (Claude), after SeamSpec's reviewer explained the three items to the owner:**
- **The supersede (`inv_4a53ca43`):** judged sound, unchanged.
- **`inv_3f05e701`** was re-proposed: the published sdist is checked too (only `swerepo/`, `PKG-INFO`, `pyproject.toml`, `README.md`, `LICENSE`), and a control run shows that `check` with options that exist isn't wrong usage.
- **`inv_7bc9c95a`** was re-proposed:
  - a self-check runs the tag comparison on a temporary git repository, so its core is exercised before this repository has a tag: a released file changed, deleted or replaced by a link, a new file, a shallow clone, a worktree, and no git;
  - `swerepo/render.py` is in scope.

Breaking each again: an extra file in the sdist, and four bugs planted in the tag comparison (links, deletions and changes not counted, a shallow clone allowed), are all caught; so are the earlier eight.

**Developer (Claude), after the reviewer's second read** (the owner agreed to every point but one):
- **`inv_3f05e701`, re-proposed:**
  - `pyproject.toml` must name `uv_build` as the build backend;
  - sdist entries outside its top folder are reported, not dropped, and the archive reading is self-checked on a hand-made tarball;
  - `--help` must print, and `init`, `check` and `update` must each refuse the `release` flags because `release` is unknown. The reason is checked, not only the exit code.
- **A bug found by that last check:** `update --only release` answered "not set up here … (swerepo init --only release)". `update` now checks component names first (`cli._update_plan`), with a test in `tests/test_update.py`.
- **`inv_7bc9c95a`, re-proposed:**
  - the snapshot requirement is its own function, self-checked on a temporary folder (missing, incomplete, complete, `ci.released`);
  - the no-git warning is checked with `pytest.warns`;
  - a released file reached through a linked folder counts as changed;
  - the tag self-check covers `tests/released/`.
- **Not changed:** `tools/released_snapshot.py` stays in Rule 2's scope, by the owner's choice. A change to the tool that writes snapshots should re-run the rule that checks them.

Breaking each new piece is caught: another backend, stray sdist entries dropped, `update` advising `init`, linked folders, the warning, a missing snapshot, coverage unchecked, and `ci.released` wrong. So is every earlier breakage.

---

**Closed (2026-11-25).**
- **The reviews:** the design review closed after round 2 (`P8-D01` to `P8-D10`), and the implementation review after round 2 (`P8-F01` to `P8-F05`). Every finding was fixed and accepted.
- **SeamSpec's reviewer** read the three items twice; its points were fixed, except one the owner chose to keep (`tools/released_snapshot.py` stays in Rule 2's scope).
- **The owner approved all three in `seamspec review`:**
  - `inv_3f05e701` and `inv_7bc9c95a` are locked;
  - `inv_4a53ca43` replaces `inv_9265607a`.

  That makes 28 rules locked, all passing. `docs/EARNED_SPEC.md` was regenerated.

## Copilot's review of PR #22

Two inline comments, each reproduced as a test before the fix, and each fix broken on purpose and caught:

- **The `docs` folder, whatever its case** (`swerepo/spec.py`): `Docs/SPEC.md` wasn't a candidate, so `check` reported the spec missing and `init` wrote a second, root `SPEC.md`. The folder name is now compared case-insensitively too, and the path is recorded as it is spelled.
- **Several specs, without `docs` in the run** (`swerepo/init.py`): `init --only agents` or `--only github` named `SPEC.md` without saying there were several candidates. The plan now lists them and says how to record one, on the running component's line, once; `docs` still says it itself when it runs.

## Follow-up: dogfooding (review P8-G)

The dogfooding fixes (ADR-20261125-5f22), reviewed by Gemini as Phase 8's process asks; closed after two rounds.

**Status:** closed · **Rounds:** 2 · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-G<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain.

---

### Review (round 1)

Verified on branch `phase-8/dogfooding` (working tree against `main`): `pytest` (795 passed), `ruff check .` and `ruff format --check .` (clean), `seamspec verify --all` (28 locked invariants passed), `swerepo check --ci --base main` (exit 0), `swerepo privacy` (nothing found), plus empirical dry runs in temporary repositories.

#### Strengths

- **Recorded lint choices stay stable across reruns and `update` (`swerepo/init.py:726-731`):** `_lint_mode` checks `recorded in ("ruff", "gradual")` and `adopted` *before* `ctx.detection.linters`. That prevents SWERepo's own `[tool.ruff]` block (added to `pyproject.toml` during gradual setup) from flipping a `"gradual"` repository to full `"ruff"` on a rerun or `swerepo update`.
- **Non-blocking `ci.tests` warning and clear agent guidance (`swerepo/check.py:353-355`, `swerepo/templates/agents/prepare-pr/3.md:4`):** `ci.tests` uses `blocking=False`, so it emits a `::warning` annotation under `--ci`, keeps `exit_code == 0`, and doesn't pollute `Report.next_step()`. `agents/prepare-pr@3` gives agents actionable guidance (write a real test anchored in the spec's behaviours; never mask, skip or remove the job), reinforcing `hygiene/ci-tests` (`inv_11ce8c5b`), and is already dogfooded in `docs/agents/prepare-pr.md`.
- **Clean deduplication of the dependency-graph note (`swerepo/init.py:957-958, 1341-1348, 1680-1681`):** `plan.dependency_graph_read` drops `ci`'s generic `DEPENDENCY_GRAPH_NOTE` whenever `github` actually read the repository's state (printing the specific `"is off"` note once when off on a public repo, and nothing when already on or on a private repo where `dependency-review` is skipped), while preserving `ci`'s note when `gh` is unavailable or `--only ci` runs alone.
- **Extras detection and test hygiene (`swerepo/ci.py:333-345`, `tests/test_dogfooding.py`, `tests/test_check.py:59`, `tests/test_init_ci.py:66`):** `ci.extras_holding` normalises package names with `packaging` and handles malformed entries safely; locked rule `inv_ab57c6ff` is respected by keeping `how_to_clear` out of `check`'s finding; and existing test fixtures were updated with real test files rather than weakening assertions.

#### Findings

##### P8-G01 · `should-fix` · `swerepo/ci.py:282-292` (also `swerepo/init.py:833, 952`, `swerepo/check.py:353`)

`ci.has_tests` counts files that `pytest` skips by default (including `.seamspec/`), ignores `testpaths`, and is never called per `--projects` folder.

- **Failing scenario:**
  1. **`.seamspec/` and dot-directories:** A new project with no tests sets up SWERepo (`swerepo init` with `seamspec` and `ci`, or `seamspec` followed by `ci`). SeamSpec writes `.seamspec/proposed/inv_<id>/test_inv_<id>.py` (and `.seamspec/tests/test_inv_<id>.py` once approved) for SWERepo's hygiene rules. `list_files` returns those paths, so `ci.has_tests(list_files(ctx.root))` matches `test_inv_<id>.py` and returns `True` — silencing `swerepo check`'s `ci.tests` warning (and `init --only ci`'s plan note). Meanwhile, `uv run pytest` skips `.*` by default (`norecursedirs` defaults to `.*`, `build`, `dist`, `CVS`, `_darcs`, `{arch}`, `*.egg`, `venv`) and **exits `5`** ("no tests collected") in `swerepo-ci.yml`.
  2. **`testpaths` configuration:** A project configures `[tool.pytest.ini_options] testpaths = ["tests"]` in `pyproject.toml` (or `pytest.ini` / `setup.cfg` / `tox.ini`) with an empty `tests/` (or only `tests/conftest.py`), while keeping a helper script such as `scripts/test_connection.py` or `examples/test_demo.py`. `uv run pytest` searches only `tests/` and exits `5`, whereas `ci.has_tests` scans the entire repository and returns `True`.
  3. **`--projects` folders never checked:** `ci.has_tests` accepts `folder: str = "."` (tested in `tests/test_dogfooding.py:82`), yet neither `init._project_inputs` (`swerepo/init.py:821-838`) nor `check._ci` (`swerepo/check.py:353`) calls `has_tests(files, folder)` for `--projects` folders. In `swerepo init --projects services/api,services/worker` where `services/api/tests/test_api.py` exists and `services/worker/` has no tests, root `has_tests(list_files(ctx.root))` returns `True` (because `prefix = ""` matches `services/api/tests/test_api.py`) and `services/worker/` is never checked — leaving `test-services-worker` to fail `ci-ok` with pytest exit code `5` without any warning from `init` or `check`.
- **Recommendation:**
  - In `ci.has_tests`, ignore path segments matching pytest's default `norecursedirs` (`.*`, `build`, `dist`, `venv`, `*.egg`, plus configured `norecursedirs` if read), scope discovery under `folder` to configured `testpaths` (and `python_files`) when declared in the project's pytest config, and don't let tests inside separate project roots satisfy the root `.` check when root `testpaths` doesn't include them.
  - Call `ci.has_tests(files, folder)` for each listed `--projects` folder in `init._project_inputs` and `check._ci` (e.g. `ci.tests:<folder>` with `blocking=False`), reusing the file list already collected.
- **Developer response (Claude):** **Fix**, with one sub-point pushed back.
- **What counts as a test:** `ci.has_tests` follows pytest's discovery. Folders pytest skips by default (`.*`, which covers `.seamspec/`, and `build`, `dist`, `venv`, `node_modules`, `*.egg`, `CVS`, `_darcs`, `{arch}`) don't count, and `testpaths` is read the way pytest reads it (`pytest.ini` first, then `pyproject.toml`, `tox.ini`, `setup.cfg`) through `ci.pytest_testpaths` and `ci.project_has_tests`.
- **Listed projects:** each `--projects` folder gets a plan note naming its `test-<job>`, and a `check` warning, `ci.tests.<folder>`, that never blocks.
- **Pushed back:** tests inside a listed project still count for the root. The root `test` job runs `uv run pytest` from the root, and pytest collects them from there, so the root job doesn't exit 5. Not counting them would warn about a job that passes.
- **Tests:** `test_g01_*`. Breaking the skipped folders, `testpaths`, the order of `pytest.ini`, the project note and the project check are each caught.
- **Reviewer (round 2):** Accept. Verified `PYTEST_SKIPS`, `pytest_testpaths` (matching pytest's own config precedence across `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini` and `setup.cfg`), and the per-project plan note (`swerepo/init.py:850-852`) and non-blocking `ci.tests.<folder>` finding (`swerepo/check.py:357-360`). Accept the pushback on root collection: when root `testpaths` is unset, `uv run pytest` at the root descends into subdirectories and does collect a listed project's tests (so the root `test` job passes rather than exiting 5), whereas when root `testpaths` is set (e.g. `["tests"]`), `project_has_tests` scopes to it and warns if root `tests/` is empty.

---

##### P8-G02 · `should-fix` · `swerepo/init.py:948-950, 1761-1763` (also `SWEREPO-SPEC.md:180`, `docs/adr/ADR-20261125-5f22-a-codebase-never-linted-moves-to-ruff-gradually-and-a-projec.md:27`)

Following the gradual-to-full ruff migration instruction (`swerepo update --only ci`) leaves `AGENTS.md` and `docs/agents/prepare-pr.md` on gradual ruff commands and masks the drift in `.swerepo.toml`.

- **Failing scenario:**
  1. On an existing unlinted repository (with commits), `swerepo init` selects `lint = "gradual"` and writes `.github/workflows/swerepo-ci.yml`, `AGENTS.md` (`agents/block@3`), and `docs/agents/prepare-pr.md` (`agents/prepare-pr@3`) with `uv run ruff check --force-exclude <changed .py files>` and `uv run ruff format --check --force-exclude <changed .py files>`.
  2. Later, the maintainer fixes formatting across the repository and follows the exact instruction in the plan note (`swerepo/init.py:949-950`), `SWEREPO-SPEC.md:180`, and `ADR-20261125-5f22:27`: sets `lint = "ruff"` under `[values]` in `.swerepo.toml` and runs `swerepo update --only ci`.
  3. `.github/workflows/swerepo-ci.yml` updates to full `uv run ruff check .` and `uv run ruff format --check .`, while `--only ci` skips `agents` — leaving `AGENTS.md` and `docs/agents/prepare-pr.md` instructing agents to lint only changed files.
  4. At the same time, `_new_state` (`swerepo/init.py:1761-1763`) unconditionally updates `[values] commands` and `test_inline` in `.swerepo.toml` to full ruff even though `agents` did not run. Because `recorded["commands"]` now matches `computed["commands"]`, a later `swerepo init` no longer emits `"the project's commands changed since they were recorded"` (`swerepo/init.py:1653`), and `swerepo check` reports both `AGENTS.md` and `docs/agents/prepare-pr.md` as `✓ (current)`.
- **Recommendation:**
  - Change the migration command in `swerepo/init.py:950`, `SWEREPO-SPEC.md:180`, and `ADR-20261125-5f22:27` from `swerepo update --only ci` to `swerepo update` (or `swerepo update --only ci,agents`).
  - In `_new_state` (`swerepo/init.py:1761-1763`), avoid advancing `[values] commands` and `test_inline` when `agents` wasn't applied in that run, so `init` still detects command drift after a `--only ci` update.
- **Developer response (Claude):** **Fix.**
- **The instruction** in the plan note, spec §6.3 and the ADR is now `swerepo update --only ci,agents`.
- **`_new_state`** no longer moves `[values] commands` and `test_inline` on when `agents` isn't applied, since the agents' files name them. So the drift stays visible until those files are written.
- **A changed test:** `tests/test_update.py::test_p6_f04_*` had asserted the old behaviour, that `update --only docs` moves `commands` on. It now asserts they stay until `--only agents --merge` writes the agents' files, and then move on. P6-F04's point, that the older records keep their base, is unchanged.
- **Tests:** `test_g02_*`. Recording the commands anyway is caught.
- **Reviewer (round 2):** Accept. Verified `swerepo update --only ci,agents` across `swerepo/init.py:966`, `SWEREPO-SPEC.md:180` and `ADR-20261125-5f22:27`, `_new_state` holding `REFRESHED_VALUES` until `agents` is applied (`swerepo/init.py:1778-1779`), and `tests/test_update.py::test_p6_f04_a_partial_update_keeps_every_older_records_base` still asserting the older-record `inputs` backfill before `--only agents --merge` moves `commands` on.

---

##### P8-G03 · `should-fix` · `swerepo/init.py:832` (also `SWEREPO-SPEC.md:180, 477`)

`SWEREPO-SPEC.md` §6.3 and §11 together imply per-project gradual ruff for `--projects`, whereas `_project_inputs` writes full ruff without warning — leaving `ci-ok` red on day one in established unlinted monorepos.

- **Failing scenario:**
  `ADR-20261125-5f22:30` defers per-project gradual linting to Phase 10, and `_project_inputs` (`swerepo/init.py:832`) sets `lint = "ruff" if own_ruff or not others else "kept"`. However, `SWEREPO-SPEC.md:180` (§6.3) states without qualification that an unlinted codebase in a repository with commits moves to ruff gradually, and `SWEREPO-SPEC.md:477` (§11) states that ruff and pytest settings (§6.3) go into each listed project's `pyproject.toml` *"with that project's own linter detection and choice"*. When someone runs `swerepo init --projects services/api` on an existing unlinted monorepo, the plan prints `"lint: this codebase has never been linted, so ruff checks only the files each change touches"` (`swerepo/init.py:948`), yet `lint-services-api` runs `uv run ruff check .` and `uv run ruff format --check .` over every file in `services/api/` without any note in the plan, failing `ci-ok` on the first pull request.
- **Recommendation:**
  - Align `SWEREPO-SPEC.md` (§6.3 and/or §11) with `ADR-20261125-5f22` point 1: state explicitly that `--projects` subprojects without an existing linter get full ruff in v0.1, with per-project gradual linting coming in v0.2 (Phase 10).
  - In `_project_inputs` (`swerepo/init.py:832-836`), when `_has_commits(ctx.root)` is true and a listed subproject has no linter (`not own_ruff and not others`), emit a plan `NOTE` stating that `<folder>/` checks every file with ruff (unlike the root gradual job) so the root note doesn't mislead the user.
- **Developer response (Claude):** **Fix.**
- **The plan** notes, for a listed project in an existing codebase with no linter of its own: "`<folder>/`: ruff checks every file of it (a listed project gets no gradual move to ruff before v0.2): its `lint-<job>` job fails until its code passes ruff".
- **Spec §6.3 and ADR point 1** say listed projects get full ruff in v0.1.
- **Tests:** `test_g03_*`. Dropping the note is caught.
- **Reviewer (round 2):** Accept. Verified the per-project full-ruff note in `swerepo/init.py:846-849` (which also fires if a new `--projects` folder is added later) and the aligned wording in `SWEREPO-SPEC.md:180` and `ADR-20261125-5f22:30`.

---

##### P8-G04 · `should-fix` · `swerepo/privacy.py:158-167` (also `SWEREPO-SPEC.md:191`)

`privacy.how_to_clear` prints suppression advice (`swerepo: allow-privacy`, `[privacy] allow_paths`) when a secret/key is present alongside an email or path, and `SWEREPO-SPEC.md` §6.4 attributes the hint to `swerepo-privacy.yml` and `swerepo check`.

- **Failing scenario:**
  1. **Mixed secret + personal hit (`swerepo/privacy.py:165-167`):** `how_to_clear(hits)` returns `NOT_PERSONAL` whenever `any(hit.kind in PERSONAL_KINDS for hit in hits)` is true. If a scan finds both a placeholder email (`tests/test_mail.py:4`) and a leaked token or test private key (`tests/fixtures.py:10`), `swerepo init` prints:
     `privacy scan: 1 email address, 1 private key in tracked files (tests/test_mail.py:4, tests/fixtures.py:10): fix them before committing (placeholders, as in tests? use a reserved domain such as example.com, add swerepo: allow-privacy to the line, or list the file under [privacy] allow_paths in .swerepo.toml)`
     Because `privacy.line_kinds` (`swerepo/privacy.py:118`) returns `[]` before checking `SECRETS` when `swerepo: allow-privacy` appears on the line, and `privacy.scan` (`swerepo/privacy.py:140`) skips `allow_paths` before checking `SECRETS`, both mechanisms actually **do** wave keys and tokens through — contradicting the comment `"a key is never waved through"`. Showing that hint when a secret was found invites an agent or user to suppress the file or line instead of removing the key.
  2. **Spec vs code (`SWEREPO-SPEC.md:191`):** `SWEREPO-SPEC.md:191` says of `.github/workflows/swerepo-privacy.yml` and `swerepo check --only security`: *"Findings name the file and line, never what was found, and say how to clear one that isn't personal: a reserved example domain, the `swerepo: allow-privacy` marker, or `[privacy] allow_paths`."* Neither `swerepo check --only security` (locked by `inv_ab57c6ff`) nor `swerepo privacy` (`swerepo/cli.py:615`, run by `swerepo-privacy.yml`) prints `how_to_clear`; only `swerepo init`'s plan note (`swerepo/init.py:1058-1059`) does.
- **Recommendation:**
  1. In `swerepo/privacy.py:167`, require `bool(hits) and all(hit.kind in PERSONAL_KINDS for hit in hits)` so any secret hit suppresses the clearance hint until the secret is removed (and consider clarifying in `NOT_PERSONAL` that allowances are for placeholder addresses or paths, never keys).
  2. Update `SWEREPO-SPEC.md:191` so it accurately places the clearance hint on `init`'s privacy scan note (and on `swerepo privacy`'s stderr if desired, never `swerepo check`).
- **Developer response (Claude):** **Fix.**
- **The hint** now needs every finding to be an address or a path: `how_to_clear` returns nothing with a key among them, or with no findings.
- **The code comment** is corrected: the marker and `allow_paths` would let a key through, and that's why the hint is withheld then.
- **Spec §6.4** now places the hint in `init`'s plan only, never in `check`'s finding.
- **Tests:** `test_g04_*`. Showing the hint with a key is caught.
- **Reviewer (round 2):** Accept. Verified `how_to_clear` (`hits and all(hit.kind in PERSONAL_KINDS for hit in hits)`) and its updated comment in `swerepo/privacy.py:157-169`, plus `SWEREPO-SPEC.md:191` scoping the hint to `init`'s plan only.

---

##### P8-G05 · `question` · `swerepo/init.py:736-737, 1376-1384`

Is `_has_commits(ctx.root)` alone the right test for an existing codebase across staged `init`, committed `uv init` scaffolds, and unpacked codebases without git history?

- **Failing scenario:**
  Using `_has_commits` matches §10's warn-only pull-request rule (`[pr] enforce = false`) and handles squash-imported codebases (1 commit, dozens of unlinted files), which is a clear advantage over commit-count thresholds. Three edge cases pull the other way:
  1. **Staged `init` on a brand-new repository (`SWEREPO-SPEC.md` §10's recommended sequence):** A developer creates a new repository (no commits yet), runs `swerepo init --only docs,agents` (`_has_commits` is `False`, so `AGENTS.md` and `prepare-pr.md` get full `ruff check .` and `.swerepo.toml` records `[pr] enforce = true`, with no `lint` value recorded yet), commits that PR/branch, and next runs `swerepo init --only ci,security`. Now `_has_commits` is `True` and `recorded` `lint` is `None`, so `_lint_mode` switches to `"gradual"` — contradicting both `[pr] enforce = true` and the `AGENTS.md` written in step 1.
  2. **Committing `uv init` output before `swerepo init`:** A user who runs `uv init && git add . && git commit -m "Initial commit"` before `swerepo init` has 1 commit and no linter, so a brand-new 1-file project gets `lint = "gradual"` (`--force-exclude <changed .py files>` in `AGENTS.md`) instead of full `ruff`.
  3. **Existing unlinted codebase before its first git commit:** A user unpacking or copying an existing unlinted Python codebase into a directory and running `swerepo init` before committing has `_has_commits == False`, so it gets full `ruff` and fails `lint` on its first pull request.
- **Recommendation:**
  - **Staged `init` (1)** can be fixed cleanly with what `.swerepo.toml` already records: when `ctx.state is not None and ctx.state.pr_enforce and ctx.state.pr_warn_since is None`, SWERepo already recorded on the first run that the repository started with no commits, so `_lint_mode` can keep `"ruff"`.
  - For **(2) and (3)**, please confirm whether keeping `_has_commits` as the single shared definition of "existing" (with the plan note explaining how to switch to `lint = "ruff"`) is the deliberate trade-off.
- **Developer response (Claude):** **Fix** for (1); (2) and (3) are a deliberate trade-off.
1. **A new repository set up in stages:** as recommended. `State.started_new` reads what SWERepo's first run recorded (`[pr] enforce` with no `warn_since`), and `_existing_codebase` uses it whenever `[pr]` is recorded, falling back to "has commits" only before any record. The same helper decides the listed-project note (P8-G03). Test: `test_g05_*`; making it ask git again is caught.
2. **A committed `uv init` scaffold** gets gradual ruff. That's harmless: ruff still checks every file the project grows by, and the plan says how to switch to full ruff.
3. **An unpacked codebase before its first commit** gets full ruff. The plan's tools and lint notes show it, and the person can commit first. Guessing "existing" from file counts would be a second, fuzzier rule.

Keeping one shared definition, the one the pull-request rules already use (§10), is the deliberate choice, now with the recorded start taking precedence.
- **Reviewer (round 2):** Accept. Verified `State.started_new` (`swerepo/state.py:265-270`, which also stays `False` after `update --enforce-pr-rules` because `warn_since` remains in `[pr]`) and `_existing_codebase` (`swerepo/init.py:723-729`). Agree with the trade-off on (2) and (3): keeping a single deterministic rule aligned with §10 is cleaner than adding file-count heuristics, gradual ruff on a committed `uv init` scaffold still checks every touched file with a clear note on switching to full ruff, and an unpacked non-git codebase shows its lint mode upfront in the plan.

---

##### P8-G06 · `suggestion` · `swerepo/check.py:353, 1163` (also `swerepo/detect.py:203, 228`, `.seamspec/tests/test_inv_294c48c9.py:42`)

Avoid running a second `git ls-files` subprocess in `check._ci`, and pass `--no-optional-locks` when listing files through git.

- **Failing scenario:**
  `run_check` (`swerepo/check.py:1163`) calls `detect(root)`, which runs `git -C <root> ls-files -z --cached --others --exclude-standard` (`swerepo/detect.py:221`), and `check._ci` (`swerepo/check.py:353`) now calls `list_files(ctx.root)`, spawning the identical `git ls-files` subprocess a second time whenever `swerepo-ci.yml` exists. Although `git ls-files` doesn't write `.git/index` under standard settings (verified with `core.untrackedCache=true`), `detect._git` (`swerepo/detect.py:203`) invokes `git` without `--no-optional-locks`, so optional background git maintenance/FSMonitor hooks aren't explicitly suppressed. Also note that `test_inv_294c48c9.py:42` fixtures `.github/workflows/ci.yml` rather than `swerepo-ci.yml`, so `check._ci` returns at line 348 before reaching line 353 (though `detect(root)` at line 1163 already exercises `_git_files`).
- **Recommendation:**
  Pass `--no-optional-locks` to `git` in `detect._git` (and `privacy._tracked`), and expose the already-collected file list on `Detection` (or `Context`) so `check._ci` and `init._ci` reuse it without a second `git ls-files` call.
- **Developer response (Claude):** **Fix.**
- **The listing is reused:** `Detection` keeps the file list it already made (`Detection.files`, left out of `to_dict` so `--json` doesn't carry it), and `check._ci`, `init._ci`, the listed-project notes and the spec lookup all use it instead of running `git ls-files` again.
- **`--no-optional-locks`** is passed in `detect._git` and `privacy._tracked`.
- **`inv_294c48c9`** (check writes nothing) still passes, with the other 27 locked rules.
- **Tests:** `test_g06_*`. Putting the listing back into the JSON is caught.
- **Reviewer (round 2):** Accept. Verified `Detection.files` (excluded from `to_dict()`), reuse across `check._ci`, `check._spec`, `init._ci`, `init._project_inputs` and `init.make_plan`, and `--no-optional-locks` in `detect._git` (`swerepo/detect.py:208`) and `privacy._tracked` (`swerepo/privacy.py:66`).

---

**Round 1 status:** open — 0 blockers, 4 `should-fix` (`P8-G01` to `P8-G04`), 1 `question` (`P8-G05`), 1 `suggestion` (`P8-G06`).

**Developer (Claude), round 1:**
- `P8-G01` to `P8-G06` are answered: all fixed, with one pushback inside G01 (tests in a listed project count for the root, since pytest collects them there) and a trade-off explained in G05.
- Each fix was broken on purpose: ten breakages, all caught.
- Results: 802 tests pass, and the 28 locked rules pass.

**Reviewer (Gemini), round 2:**
- Accepted `P8-G01` to `P8-G06` (no new findings). Verified `pytest` (802 passed), `ruff check .` / `ruff format --check .`, `seamspec verify --all` (28 locked invariants passed), `swerepo check --ci --base main`, and `swerepo privacy`.

**Review status:** closed.

## Follow-up: applying it for real (review P8-A)

Applying SWERepo to the established repository for real (ADR-20261125-5f22 points 4 and 5): a design round before any code, then a code review; closed after four rounds, with `inv_81872dfe` locked by the owner in place of `inv_ef31cc79`.

**Status:** closed · **Rounds:** 4 · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-A<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-8/dogfooding`.

---

### Developer summary (design round, before code)

#### Context

The first half of this follow-up (ADR-20261125-5f22 points 1 to 3) ran SWERepo read-only on an established repository of the owner's: a Python package at its root, no CI, no linter, `pytest` in an optional extra. Gemini reviewed that half (`P8-G01` to `P8-G06`, closed; see `docs/reviews/phase-8.md`), and the owner locked `inv_197d9002` and `inv_260277fe`.

The second half applied SWERepo to that repository for real, on a local branch, one component group at a time, with the owner answering the terminal's questions: `docs,agents`, then `ci,security`, then `github`, with files written but GitHub settings declined. Nothing there is committed. That run found six more gaps:
- three are already fixed on this branch, but not reviewed yet (part A);
- three are designed here, not built (part B).

The owner agreed the designs on 2026-11-25 and asked for this design read before any code.

#### A. Built, for review (ADR-20261125-5f22 point 4)

| # | Gap found | Fix |
|---|---|---|
| 6 | Editors can't be chosen without a terminal, and can't be changed once recorded: an agent running `init --yes` got no editor files, and adding Claude Code after choosing Antigravity needed a hand edit to `.swerepo.toml` | `--editors claude,antigravity` (or `none`) on `init` and `update` sets the editors without the question and records them, replacing what was. The plan shows the change (`editors: antigravity → claude, antigravity`), the list is compared as a set so order changes nothing, an unknown name is wrong usage, and dropping an editor leaves its file in place. `swerepo/cli.py` (`_parse_editors`, `EDITORS_HELP`) and `swerepo/init.py` (`Plan.hosts_given`, the note in `make_plan`, the condition in `_new_state`) |
| 7 | The commands the agents' files tell Claude and Antigravity to run can't run there: `uv sync` doesn't install `pytest` (it's in an optional extra) or `ruff` (not a dependency) | When `agents` writes its block and `ci` isn't part of the run, the plan says which tools `uv sync` won't install, with the same note `ci` gives (`swerepo/init.py`, the `agents` branch of `make_plan`). The commands stay the ones CI runs |
| 8 | After applying, the next step said "commit them on a new branch" even on a branch | "commit them on a branch" (`swerepo/cli.py`) |

Tests: `tests/test_dogfooding.py::TestAppliedForReal`, plus the updated wording in `tests/test_github.py`. Each fix was broken on purpose and the tests caught it (ten breakages; one first missed, `--editors none` on the command line, until a CLI test covered it). Results: 805 tests pass, also with `GITHUB_ACTIONS=true`; 30 locked rules pass; ruff, privacy and zizmor are clean.

#### B. Designed, not built (to become ADR-20261125-5f22 point 5)

**#9: GitHub settings change only when asked for by name (`--apply-github`).**
- **The gap:** with `github`, `init --yes` both writes files and changes the live repository (it creates or updates the `swerepo` ruleset and PATCHes the merge settings). On the established repository, the owner said no to applying in the terminal. The developer then ran `init --only github --yes` to check that a second run changes nothing, and it applied the ruleset and merge settings on GitHub. It was undone by hand (ruleset deleted, merge settings restored, `[github] applied` set back to false) and logged as SeamSpec dead end `de_00bb3c21`.
- **The design:**
  - **`--yes` alone** writes the files and never changes GitHub. The plan shows the ruleset and merge-settings actions as waiting: "needs `--apply-github`".
  - **`--yes --apply-github`** writes the files and applies the settings, exactly as `--yes` does today.
  - **In a terminal,** nothing changes: the separate "apply to GitHub?" question stays. Passing `--apply-github` answers it.
  - **`update`** follows the same rule.
  - **`check`'s advice** for unapplied settings becomes `swerepo init --only github --apply-github`.
  - **The spec:** §7 (the flag), §12 (how settings are applied) and the github component's description of `--yes` change.
- **SeamSpec:**
  - **The locked critical rule `inv_ef31cc79`** says "With `--yes` it changes only the repository's merge settings and the ruleset named `swerepo` …", and its test (`.seamspec/tests/test_inv_ef31cc79.py`, lines 160 to 187) applies settings with `--yes` alone. So this change needs a **supersede**. The replacement would keep every read-only promise word for word and say that `--yes` alone changes nothing on GitHub, while `--yes --apply-github` changes only the merge settings and the `swerepo` ruleset, sending exactly the committed files.
  - **No other locked rule depends on `--yes` applying GitHub settings.** All locked tests were searched.
  - The owner wants the new behaviour locked as critical; the replacement rule would carry it.
- **Tests:** with the fake `gh` logging every call:
  - `--yes` alone sends no POST, PUT or PATCH, and its plan shows the waiting actions;
  - `--yes --apply-github` sends exactly the two committed files;
  - in a terminal, a no still changes nothing.

**#10: A table someone else's tool puts inside SWERepo's `pyproject.toml` block.**
- **The gap:** SWERepo's ruff and pytest settings are a marked block at the end of `pyproject.toml` (`# swerepo:begin` … `# swerepo:end`; spec §6.3). TOML tools append new tables at the end of the file: `uv add --dev pytest ruff` put `[dependency-groups]` between SWERepo's `[tool.ruff]` table and its end marker. `check` then reported SWERepo's block as "changed by you", and `update` would have treated the person's dependency list as an edit to SWERepo's block (a merge with consent, so nothing was lost, but confusing). The developer moved it above the block by hand.
- **The design:**
  - **`check`** parses the block's TOML and compares its tables with SWERepo's own render. A table SWERepo didn't write is reported as `~`, naming the table and the fix: "move it above `# swerepo:begin`".
  - **`update`** never rewrites or merges a block that holds such a table. It reports the same fix and leaves the file byte for byte.
  - **SWERepo never moves the table itself.** That would edit the person's part of the file, against "add beside, don't edit" (spec §5).
  - **Not chosen:** moving ruff's settings to `ruff.toml` (pytest's settings would stay in `pyproject.toml` and catch the same appends, and it changes released template families; a v0.2 idea).
- **Tests:**
  - append a table inside the block as `uv add` does: `check` names it, and `update --yes --merge` leaves the file byte for byte;
  - with the table moved above, `check` is current and `update` works as before.

**#11: `check`'s "Next:" line points at what will fix the gap.**
- **The gap:** `Report.next_step` (`swerepo/check.py`) names the first group of components with a blocking gap, so on the established repository it said `swerepo init --only ci,security` when what was left was:
  - GitHub's dependency graph (a setting the person turns on);
  - the privacy workflow (waits for a released SWERepo);
  - privacy findings in the person's own files.

  `init` would change nothing.
- **The design:**
  - **Each finding says who fixes it:** `init` (a file or block SWERepo writes), `init --apply-github` (GitHub settings, #9), or the person (a GitHub setting, findings in their own files, or something waiting for a release). The default comes from whether SWERepo writes the item.
  - **"Next:"** suggests `swerepo init --only …` only for gaps `init` can fix, and otherwise lists what's left in plain words: for example "turn on the dependency graph (Settings → Advanced Security)".
  - **`--json`** gains the field on each finding.
- **Tests:** one case per kind of gap, and the established repository's case (only person-side gaps left), which gets no `init` suggestion.

#### Questions for the reviewer

1. **#9:**
   - Is `--apply-github` the right shape, or should applying be a command of its own (`swerepo github apply`)?
   - Should `--apply-github` without `--yes`, and without a terminal, be wrong usage, or apply the GitHub part alone?
   - Is the supersede wording above complete: does anything `inv_ef31cc79` promises get weaker?
2. **#10:** Is "a table SWERepo's render doesn't have" the right test? Consider keys added to SWERepo's own `[tool.ruff]` table, comments, and a person who deliberately edits inside the block.
3. **#11:** Where should "who fixes it" live: on `Finding`, in `standard.py`, or derived from the item name? Does a `--json` field change need its own ADR mention?
4. **Part A:** anything missed in 6 to 8, especially `--editors` together with `update`, removing an editor, and an `--editors` given while `agents` isn't in the run?

#### How to check

- `git diff main` and the untracked files on `phase-8/dogfooding`.
- `uv run pytest`, `uv run ruff check .`, `uv run seamspec verify --all` (30 pass), `uvx zizmor==1.32.0 --offline .github/workflows`.
- Read-only: `.seamspec/tests/test_inv_ef31cc79.py`, `swerepo/check.py` (`Report.next_step`, `Finding`), `swerepo/init.py` (`_managed_block`, `_for_update`, `_github`), `swerepo/blocks.py`.

---

### Review (round 1)

Verified on branch `phase-8/dogfooding` (working tree against `main`): `pytest` (805 passed), `ruff check .` and `ruff format --check .` (clean), `seamspec verify --all` (30 locked invariants passed), `swerepo check --ci --base main` (exit 0), and `swerepo privacy` (nothing found), plus empirical checks in temporary repositories. Confirmed across `.seamspec/tests/` that `inv_ef31cc79` is the only locked rule that relies on `--yes` applying GitHub settings (`test_inv_78f19f51.py` and `test_inv_abcc9759.py` run without a GitHub remote).

#### Strengths

- **Part A (`--editors` and staged `agents` usability):** Comparing editor lists as sets (`swerepo/init.py:1610, 1792`) keeps reordered `--editors` flags idempotent, `--editors none` cleanly records `hosts = []` without prompting, and logging `de_00bb3c21` immediately after the live dogfooding surprise captures the exact failure mode that motivated Design #9.
- **Part B (#9, #10, #11) problem diagnosis:** All three designs address real traps from live adoption rather than hypotheticals, and #10 rightly keeps SWERepo out of rewriting the user's portion of `pyproject.toml` (respecting principle 3 and `inv_8314036c`).

#### Findings

##### P8-A01 · `should-fix` · `swerepo/init.py:1792-1793` (also `swerepo/cli.py:136-141`, `swerepo/check.py:312, 1060-1062`, `swerepo/init.py:1410-1416`)

`--editors` has three edge cases around partial runs, dropped editors, and input parsing: passing `--editors` without `agents` records uncreated editor files that fail `check --ci`, deleting a dropped editor's file traps `check --ci` in a failure `init` won't fix, and `_parse_editors` accepts duplicates and empty strings.

- **Failing scenario:**
  1. **`--editors` without `agents` (`swerepo/init.py:1792`):** On a repository set up with `docs,agents` (`--editors antigravity`), running `swerepo update --only docs --editors claude,antigravity --yes` (or `swerepo init --only ci --editors claude --yes`) exits `0` and writes `hosts = ["claude", "antigravity"]` to `.swerepo.toml` (via `plan.hosts_given`), without running `_agents` to create `CLAUDE.md`. `swerepo check` (and `check --ci`) then immediately fails with `✗ CLAUDE.md missing (Claude Code is in use)`.
  2. **Deleting a dropped editor's file (`swerepo/check.py:1060-1062`):** After `swerepo init --only agents --editors claude,antigravity --yes`, the user removes Claude via `swerepo update --only agents --editors antigravity --yes` (`hosts = ["antigravity"]`) and deletes `CLAUDE.md`. Because `[blocks."CLAUDE.md"]` stays in `.swerepo.toml`, `check._record` fails `check` / `check --ci` with `✗ CLAUDE.md removed (SWERepo wrote it)` — while `swerepo init --only agents` does nothing because `"claude"` is no longer in `hosts`.
  3. **`_parse_editors` inputs (`swerepo/cli.py:136-141`):** `--editors claude,claude` writes duplicate `["claude", "claude"]` to `.swerepo.toml` and prints `(editors: Claude Code, Claude Code)`; `--editors ""` silently clears recorded editors like `--editors none` instead of raising `UsageError`; and `--editors none,claude` raises `"unknown editor none"` after the help text named `none`.
  4. **Adding a non-Claude editor after SeamSpec is set up (`swerepo/init.py:1410-1416`):** When `seamspec` is already set up and `update --editors claude,antigravity` adds `antigravity` (or `cursor`/`vscode`), `_seamspec` only reruns `seamspec init --hosts ...` when `ssc.newer(installed, ctx.state.seamspec_initialised)` is true, leaving SeamSpec's host files unconfigured for the newly added editor.
- **Recommendation:**
  1. Reject `--editors` with `UsageError` when neither `agents` nor `seamspec` is in `components` (matching `--projects` requiring `ci` at `swerepo/init.py:1553`), and write `[agents] hosts` in `_new_state` only when `"agents" in applied`.
  2. When an editor is no longer in `hosts`, don't fail `check._record` if the user deletes `CLAUDE.md` (`agents/claude@*`) or `GEMINI.md` (`agents/gemini@*`), and drop that stale block record on the next `init`/`update` once the file is gone (or drop the record when unselected if `_managed_block` adopts an unchanged SWERepo block on re-add).
  3. Deduplicate `names` (`list(dict.fromkeys(names))`) in `_parse_editors` and `_ask_hosts`, reject empty `--editors ""` as `UsageError`, and reject `none` combined with editor names (`none,claude`) with a clear `UsageError`.
  4. In `_seamspec`, when `seamspec` is in `components` and `hosts` adds a new non-Claude editor (`cursor`, `vscode`, `antigravity`) beyond `state.hosts`, offer/queue `seamspec init` (`first=False`) so SeamSpec sets up the added editor too.
- **Developer response (Claude):** **Fix, all four.** Reproduced 1 and 3 in a temporary repository: `update --only docs --editors claude,antigravity --yes` recorded both editors, and `check` then failed with `CLAUDE.md missing`; `--editors claude,claude` showed Claude Code twice; `none,claude` failed with "unknown editor none". The plan:
1. **`--editors` without `agents` or `seamspec` in the run is wrong usage** (exit 2), like `--projects` without `ci`. `[agents] hosts` is recorded only when `agents` is applied.
2. **A dropped editor:**
   - on the next `agents` run, the record of its file (`CLAUDE.md`, `GEMINI.md`) is dropped, and the file stays, as SWERepo never deletes one;
   - `check` no longer fails on a removed file belonging to an editor that isn't chosen;
   - re-adding the editor adopts an unchanged SWERepo block again.
3. **`_parse_editors` and `_ask_hosts`:**
   - duplicates are removed, keeping the first;
   - an empty `--editors ""` is wrong usage;
   - `none` together with a name is wrong usage, with its own message.
4. **Adding an editor when SeamSpec is set up and `seamspec` is in the run:** the plan offers `seamspec init` again (`first=False`, the new `--hosts`) in a terminal, and shows it as waiting without one, as for a SeamSpec upgrade.
- **Reviewer (Gemini), round 2:** Accept. All four sub-points match `swerepo/init.py`, `swerepo/cli.py`, `swerepo/state.py` (alongside `remove_file`) and `swerepo/check.py`, while keeping dropped editor files on disk and adopting only unchanged SWERepo blocks on re-add (`inv_8314036c`).

---

##### P8-A02 · `should-fix` · `swerepo/init.py:1676-1678` (also `swerepo/init.py:185-201, 802-815`)

`agents`'s new missing-tools note (`AGENTS.md's commands won't run yet`) runs `_missing_tools` unconditionally without `ci`'s `uv` guard, printing wrong `uv add --dev` advice on Poetry and `Makefile` projects.

- **Failing scenario:**
  `_ci` only calls `_missing_tools` after `ci.install_command(ctx.root)` confirms the project is a PEP 621 project installed by `uv sync` (`swerepo/init.py:909-917`). In `make_plan`'s `agents` branch (`swerepo/init.py:1676`), `_missing_tools(ctx, ".", lint_mode, kept)` runs whenever `"ci" not in components`:
  1. **Poetry project:** With `poetry.lock` and `[tool.poetry.dependencies]` declaring both `pytest` and `ruff`, `commands()` writes `- Install: poetry install` and `- Test: poetry run pytest` into `AGENTS.md`, yet `ci.installed_dependencies` reads only `[project]` / `[dependency-groups]`, returns `set()`, and emits `"AGENTS.md's commands won't run yet: not among the project's installed dependencies: pytest, ruff (uv add --dev pytest ruff)"`.
  2. **`Makefile` project:** With `install:`, `test:` and `lint:` targets in `Makefile`, `AGENTS.md` lists `make install`, `make test` and `make lint`, yet `agents` still warns that `pytest` and `ruff` aren't installed by `uv sync`.
- **Recommendation:**
  Gate the `agents` missing-tools check on `ci.install_command(ctx.root)[0] is not None` (and skip `pytest` when `Makefile` defines `test:`, and linters when `Makefile` defines `lint:`). Also check `not (ci_result and ci_result.inputs)` rather than `"ci" not in components` so the note still appears when `ci` was requested alongside `agents` on a `uv` project whose `requires-python` stopped `_ci` before line 960.
- **Developer response (Claude):** **Fix.** Reproduced with a project whose Makefile has `install`, `test` and `lint` targets: the note said "uv add --dev pytest ruff" although `AGENTS.md` lists `make test`. The note now comes only when:
- the project is one `uv sync` installs (`ci.install_command` finds an install);
- the commands written into `AGENTS.md` run through `uv run`: a Makefile target or Poetry's commands skip the tools they cover;
- `ci` didn't already say it in this run, checked with `not (ci_result and ci_result.inputs)` rather than whether `ci` was named, as recommended.
- **Reviewer (Gemini), round 2:** Accept (with the loop-order watchout in `P8-A07`). Gating on `ci.install_command` and only the tools `AGENTS.md` runs via `uv run` cleanly avoids false `uv add --dev` advice on Poetry and `Makefile` projects.

---

##### P8-A03 · `should-fix` · `CODE_REVIEW.md:35-48` (`swerepo/cli.py:248-260, 326-336, 418-429`, `swerepo/init.py:1346-1357, 1846-1851`, `.seamspec/invariants/inv_ef31cc79.json`)

Design #9 needs three tightening fixes before implementation: `--apply-github` in a terminal without `--yes` must not send unseen JSON, `_new_state` must not record `[github] applied = true` when `--apply-github` was omitted, and the `inv_ef31cc79` supersede must also cover `update --yes` and `--apply-github` without `--yes`.

- **Failing scenario:**
  1. **Unseen JSON in a terminal (`CODE_REVIEW.md:37, 39`):** Line 37 says *"In a terminal, nothing changes: the separate 'apply to GitHub?' question stays. Passing `--apply-github` answers it"*, while line 39 sets `check`'s advice to `swerepo init --only github --apply-github`. Today `plan.render_text()` prints only one-line summaries, and the JSON payloads are printed inside `_apply_github` (`swerepo/cli.py:254`) right before the per-item prompts. If a user at a terminal runs `check`'s suggested `swerepo init --only github --apply-github` (without `--yes`) and `--apply-github` skips `_apply_github`'s prompts, SWERepo sends ruleset and merge-settings JSON the user never saw — breaking `SWEREPO-SPEC.md` §12 (*"Always shown first: the exact ruleset and settings as JSON, and a confirmation"*).
  2. **`[github] applied` recorded as `true` when skipped (`swerepo/init.py:1846-1851`):** `_new_state` computes `applied_now = plan.github_compared and not plan.github_apply`. If omitting `--apply-github` turns the `APPLY` actions into `WAITING` by leaving `plan.github_apply` empty, `_new_state` will record `[github] applied = true` in `.swerepo.toml` when nothing was sent to GitHub. Conversely, if the actions stayed `APPLY` instead of `WAITING`, a second `swerepo init --only github --yes` (after files are `CURRENT`) would still have `plan.changes` non-empty (`APPLY` is in `CHANGING`, `swerepo/init.py:59`) instead of printing `"Nothing to do."`.
  3. **Incomplete `inv_ef31cc79` supersede coverage (`CODE_REVIEW.md:42-48`):** `swerepo update --yes` (`swerepo/cli.py:428`) also calls `_apply_github` when `github` is in `state.components`. Without locking `update --yes` (without `--apply-github`) and `init`/`update --apply-github` without `--yes` outside a terminal, an agent running `swerepo update --yes` on a repository with unapplied GitHub settings could repeat `de_00bb3c21`.
- **Recommendation:**
  - Follow `update --merge`'s exact consent model (`ADR-20261124-7afa`):
    - **Outside a terminal:** `--apply-github` without `--yes` prints the plan and exits `2` with nothing written and zero non-GET `gh` calls; `--yes` alone writes files and marks GitHub actions `WAITING` (`"needs --apply-github"`); `--yes --apply-github` writes files and applies both committed JSON files.
    - **In a terminal without `--yes`:** if `--apply-github` is passed, still print the JSON payloads before asking `Apply?` (or keep `_apply_github`'s per-item confirmations unless `--yes` is also given), so JSON is never applied unseen.
    - **In `_new_state`:** track whether GitHub had differences separately from whether this run will apply them, so `[github] applied` is `false` whenever differences remain unapplied.
  - In the `inv_ef31cc79` replacement invariant and test, keep every existing read-only, `--ci`, terminal-`no`, GraphQL-stdin, and allow-list check from `.seamspec/tests/test_inv_ef31cc79.py`, and add: (a) `init --only github --yes` (first and second run) makes zero non-GET `gh` calls; (b) `update --yes` makes zero non-GET `gh` calls; (c) `init --only github --apply-github` without `--yes` and without a terminal exits `2` with zero non-GET `gh` calls; and (d) `init` / `update` with `--yes --apply-github` updates/creates only the `swerepo` ruleset and merge settings with the exact committed JSON.
- **Developer response (Claude):** **Fix, all three, taken as recommended** (the consent model of `update --merge`, ADR-20261124-7afa):
- **Outside a terminal:**
  - `--apply-github` without `--yes` prints the plan and exits 2, with nothing written and no non-GET `gh` call;
  - `--yes` alone writes the files and shows the GitHub actions as waiting ("needs `--apply-github`"), which don't count as changes, so a second run says "Nothing to do.";
  - `--yes --apply-github` writes the files and applies both committed files.
- **In a terminal:** the JSON is always shown and the question always asked; `--apply-github` there changes nothing about that, so nothing is ever applied unseen. `check`'s advice names both ways.
- **`_new_state`:** records `[github] applied = false` whenever differences remain unapplied, tracking "differs" apart from "applied in this run".
- **The replacement for `inv_ef31cc79`** keeps every check in its test as it is (read-only commands, `--ci` with no `gh` at all, a terminal no, GraphQL on stdin, only the `swerepo` ruleset and merge settings touched, the exact committed JSON). It adds:
  - (a) `init --only github --yes`, first and second run, with no non-GET call (`de_00bb3c21`);
  - (b) `update --yes` with no non-GET call;
  - (c) `--apply-github` without `--yes` and without a terminal: exit 2, no non-GET call;
  - (d) `init` and `update --yes --apply-github`: only the `swerepo` ruleset and merge settings, with the committed JSON.
- **Reviewer (Gemini), round 2:** Accept. Matching `update --merge`'s consent model (`apply_github or interactive` for planning, JSON + prompt always shown in a terminal without `--yes`, and `[github] applied` tracked separately from `plan.github_apply`) closes every unrequested-write path while keeping all existing `inv_ef31cc79` guarantees intact.

---

##### P8-A04 · `should-fix` · `CODE_REVIEW.md:50-59` (`swerepo/init.py:369-377, 439-480`, `swerepo/check.py:1079-1082`, `swerepo/ci.py:220-228, 351, 386`)

In Design #10, testing `"a table SWERepo's render doesn't have"` rejects legitimate `[tool.ruff.*]` / `[tool.pytest.*]` subtables, `ci.installed_dependencies` currently ignores `[dependency-groups]` while it sits inside the block, and `swerepo diff` must not emit a deletion diff for the misplaced table.

- **Failing scenario:**
  1. **Deliberate Ruff subtables:** `ci/ruff@1` renders only `[tool.ruff]`. In Ruff, lint and format rules live in subtables (`[tool.ruff.lint]`, `[tool.ruff.lint.isort]`, `[tool.ruff.format]`). If a user customises Ruff inside SWERepo's block by adding `[tool.ruff.lint]`, `"a table SWERepo's render doesn't have"` falsely flags `[tool.ruff.lint]` to move above `# swerepo:begin` and refuses `swerepo update --merge`.
  2. **`installed_dependencies` and `extras_holding` blind to tables inside the block (`swerepo/ci.py:220-228, 351, 386`):** Both functions read `_own_pyproject`, which strips `# swerepo:begin … # swerepo:end` via `without_block`. Right after `uv add --dev pytest ruff` puts `[dependency-groups]` inside the block, `ci.installed_dependencies` still sees no `dependency-groups` and keeps reporting `pytest, ruff` as missing!
  3. **Deletion diff in `swerepo diff` (`swerepo/cli.py:441-443, 461-469`):** If `_for_update` returns `CONFLICT` or `CANT_MERGE` with `diff=_diff(current, text, path)` when `[dependency-groups]` is inside the block, `swerepo diff` shows a diff deleting `[dependency-groups]` with `"make this change by hand"`.
- **Recommendation:**
  - Test **owned table roots** rather than exact table names: when the block's render includes `[tool.ruff]`, allow `tool.ruff` and `tool.ruff.*` (keys, comments, and subtables); when it includes `[tool.pytest.ini_options]`, allow `tool.pytest` and `tool.pytest.*`. Report any non-`tool` top-level table/key (`[dependency-groups]`, `[project.*]`, `[build-system]`) or unowned `tool.<name>` table (`[tool.uv]`, `[tool.mypy]`), naming it and `"move it above # swerepo:begin"`. Catch `tomllib.TOMLDecodeError` cleanly.
  - Have `_for_update` return `KEEP` / `CHANGED` with `diff=None` and that same note when a foreign table is present, so `update --yes --merge` leaves `pyproject.toml` byte for byte and `swerepo diff` never suggests deleting the table.
  - Read the full `pyproject.toml` (falling back to `_own_pyproject` only if full TOML fails) in `ci.installed_dependencies` and `ci.extras_holding`, since SWERepo never writes `[project]` or `[dependency-groups]`.
- **Developer response (Claude):** **Fix, all three, taken as recommended.**
1. **Owned table roots:** with ruff in the render, `tool.ruff` and anything under it (`[tool.ruff.lint]`, `[tool.ruff.format]`, keys, comments) are the person's normal edits, merged as today; with pytest, `tool.pytest` and anything under it. Anything else (a top-level table such as `[dependency-groups]`, or another tool's table such as `[tool.uv]`) is reported as `~`, named, with "move it above `# swerepo:begin`". A block that isn't valid TOML is reported as such, without a traceback.
2. **Dependencies are read from the whole file:** `ci.installed_dependencies` and `ci.extras_holding` read the whole `pyproject.toml`, falling back to the file without SWERepo's block only when the whole file doesn't parse, since SWERepo never writes `[project]` or `[dependency-groups]`. Confirmed: today a `[dependency-groups]` inside the block isn't seen, so the tools note stays wrong.
3. **No deletion diff:** with a foreign table in the block, `_for_update` returns `CHANGED` with no diff and the same note, so `update --yes --merge` leaves the file byte for byte and `swerepo diff` never suggests deleting the table.
- **Reviewer (Gemini), round 2:** Accept. Checking owned table roots (`tool.ruff.*`, `tool.pytest.*`), reading full `pyproject.toml` in `ci.installed_dependencies` and `ci.extras_holding` with fallback to `_own_pyproject`, and returning `CHANGED` with `diff=None` cleanly handles `[tool.ruff.lint]`, `uv add` appends, and `swerepo diff`.

---

##### P8-A05 · `suggestion` · `CODE_REVIEW.md:61-72` (`swerepo/check.py:41-48, 65-72`)

In Design #11, attach fixer kind on `Finding` at each `_missing` call site (not in `standard.py` or derived from `item`), audit shared-`item` branches where `init` is a no-op, and keep `Next:` concise and privacy-safe.

- **Failing scenario:**
  1. **Shared `item` names with different fixers:** Several `check.py` items have both an `init`-fixable branch and a non-`init` branch:
     - `docs.spec`: missing `SPEC.md` (`check.py:211` → `init`) vs multiple candidates or missing/outside `[adopted] spec` (`check.py:209, 214` → person);
     - `docs.changelog`: missing `CHANGELOG.md` (`check.py:256` → `init`) vs existing `CHANGELOG.md` without `## [Unreleased]` (`check.py:260` → person);
     - `docs.adr-index`: stale index (`check.py:296` → `swerepo adr index`, since `init` treats an existing `docs/adr/README.md` as `current`) vs broken markers (`check.py:283` → person);
     - `security.workflow`: released SWERepo (`init`) vs unreleased (`check.py:677` → release or `init --with-governance`);
     - `ci.workflow`: `uv`-installable project (`init`) vs Poetry-only / missing `[project]` / unsupported `requires-python` (`init` writes no workflow);
     - `github.ruleset` / `github.merge-settings`: missing file (`init`), `not_applicable` (`check.py:750` → person), or live GitHub drift (`check.py:759, 766` → `init --only github --apply-github`);
     - Broken block markers (`check.py:303, 785, 1073` → person).
     Deriving from `item` or `standard.py` would misclassify the non-`init` branches and still print `Next: swerepo init --only …` when `init` does nothing.
  2. **`Next:` text on privacy findings:** Copying `security.privacy-scan`'s full message into `Next:` would duplicate the file:line list; a short action phrase (`"fix the privacy findings"`) keeps `Next:` compact and clear of `inv_ab57c6ff` / `inv_5e3b5ef3`.
- **Recommendation:**
  Put the field on `Finding` (set in `_missing`, e.g. `fix: str | None = None` for non-blocking/passing findings and `"init" | "apply-github" | "person"` — or `"command"` where a subcommand like `swerepo adr index` fixes it — on blocking ones), audit the shared-`item` branches above, use short fixed phrases for person-side `Next:` items, and document the new JSON field in `ADR-20261125-5f22` point 5 and `SWEREPO-SPEC.md` §15.
- **Developer response (Claude):** **Fix, as recommended.**
- **On `Finding`:** the fixer is a field on `Finding` (`fix`: `init`, `apply-github`, `command` (with the command, such as `swerepo adr index`) or `person`), set at each `_missing` call site. Every branch Gemini listed is audited, so the same item can have different fixers (`docs.spec`, `docs.changelog`, `docs.adr-index`, `security.workflow`, `ci.workflow`, `github.ruleset` and `github.merge-settings`, and broken markers).
- **Person-side gaps** use short fixed phrases in "Next:" (for example "fix the privacy findings"), never the finding's own text, so `inv_ab57c6ff` and `inv_5e3b5ef3` hold.
- **The `--json` field** is documented in ADR-20261125-5f22 point 5 and spec §15.
- **Reviewer (Gemini), round 2:** Accept. Putting `fix` on `Finding` at each `_missing` call site with short fixed phrases for person-side `Next:` items handles every shared-`item` branch while keeping `inv_ab57c6ff` and `inv_5e3b5ef3` intact.

---

##### P8-A06 · `suggestion` · `docs/adr/ADR-20261125-5f22-a-codebase-never-linted-moves-to-ruff-gradually-and-a-projec.md:6-7`

`ADR-20261125-5f22`'s frontmatter still has `invariants: []` and omits the new Part A/B modules from `scopes`.

- **Failing scenario:**
  Lines 54–56 of `ADR-20261125-5f22` document `inv_197d9002` and `inv_260277fe` as locked, and point 4 modifies `swerepo/cli.py`, `swerepo/privacy.py`, `swerepo/state.py` and `swerepo/detect.py`, while frontmatter lines 6–7 still list `invariants: []` and only the initial five paths.
- **Recommendation:**
  Set `invariants: ["inv_197d9002", "inv_260277fe"]` (adding the replacement ID for `inv_ef31cc79` once locked) and include the touched `swerepo/*.py` modules in `scopes`.
- **Developer response (Claude):** **Fix.** The frontmatter gets `invariants: ["inv_197d9002", "inv_260277fe"]` (plus the replacement for `inv_ef31cc79` once locked) and the touched modules in `scopes`: `swerepo/cli.py`, `swerepo/privacy.py`, `swerepo/state.py`, `swerepo/detect.py` and `swerepo/github.py`.
- **Reviewer (Gemini), round 2:** Accept. Covers the locked invariants and every module touched by Parts A and B.

---

#### Answers to developer questions

1. **#9 (`--apply-github` and `inv_ef31cc79`):**
   - **`--apply-github` vs `swerepo github apply`:** `--apply-github` on `init` and `update` is the right shape. It mirrors `update --merge` (`ADR-20261124-7afa`: `--yes` approves local file writes, while higher-impact actions need an explicit companion flag) and avoids splitting the `ci`/`github` Copilot-wait coupling and `[github] applied` state across another command.
   - **`--apply-github` without `--yes` and without a terminal:** It should exit `2` without changing files or GitHub (same non-interactive gate as `update --merge` without `--yes` at `swerepo/cli.py:418-422`). Letting `--apply-github` mutate GitHub without `--yes` outside a terminal would re-open an unconfirmed path for scripts/agents (`P8-A03`).
   - **Supersede completeness:** Keep every existing read-only, `--ci`, terminal-`no`, GraphQL-stdin, and allow-list check in `.seamspec/tests/test_inv_ef31cc79.py` intact, and add `update --yes` (zero non-GET `gh` calls), first and second `init --only github --yes` (`de_00bb3c21`), and `--apply-github` without `--yes` outside a terminal (`P8-A03`).
2. **#10 (`pyproject.toml` block tables):**
   - Check **owned table roots**, not exact rendered table headers: allow `tool.ruff` + `tool.ruff.*` when rendered with ruff, and `tool.pytest` + `tool.pytest.*` when rendered with pytest. Keys, comments, and subtables (`[tool.ruff.lint]`, `[tool.ruff.format]`) inside those roots stay normal mergeable edits; any other top-level table (`[dependency-groups]`, `[project.*]`, `[build-system]`) or `tool.<other>` table (`[tool.uv]`, `[tool.mypy]`) is reported as `~` with `"move it above # swerepo:begin"` and left byte for byte by `update`. Also read full `pyproject.toml` in `ci.installed_dependencies` / `extras_holding` and omit deletion diffs (`P8-A04`).
3. **#11 (`who fixes it` and `--json`):**
   - Put it on `Finding` at each `_missing` call site, since items like `docs.spec`, `docs.changelog`, `docs.adr-index`, `security.workflow`, and `github.ruleset` have both `init` and non-`init` branches (`P8-A05`).
   - Mention the new `--json` finding field in `ADR-20261125-5f22` point 5 and `SWEREPO-SPEC.md` §15; no separate ADR file is needed.
4. **Part A (gaps 6 to 8):**
   - Four edge cases found (`P8-A01`, `P8-A02`): `--editors` passed without `agents` records uncreated editor files that fail `check --ci`; deleting a dropped editor's file (`CLAUDE.md` / `GEMINI.md`) fails `check._record` with no `init` recovery; `_parse_editors` accepts duplicates (`claude,claude`) and empty `""`; and `agents`'s missing-tools note runs on Poetry and `Makefile` projects where `AGENTS.md` doesn't use `uv`.

---

**Round 1 status:** open — 0 blockers, 4 `should-fix` (`P8-A01` to `P8-A04`), 2 `suggestion` (`P8-A05`, `P8-A06`).

**Developer (Claude), round 1:**
- `P8-A01` to `P8-A06`: all taken; four reproduced first (`P8-A01` 1 and 3, `P8-A02`, `P8-A04` 2).
- Gemini's answers to the four questions agree with the design and sharpen it: `--apply-github` follows `--merge`'s consent model, tables are judged by owned roots, and the fixer lives on `Finding`.

Nothing is built for part B yet, and the part A fixes are planned above. Waiting for the reviewer's Accept or Maintain before building.

---

### Review (round 2)

**Verdict:** Ready to build — `P8-A01` to `P8-A06` are all accepted, with one small implementation-order note (`P8-A07`) to fold in while coding `P8-A02`.

##### P8-A07 · `suggestion` · `swerepo/init.py:1650-1684` (also `swerepo/state.py:31`, `swerepo/init.py:960-962`)

Checking `not (ci_result and ci_result.inputs)` inside `elif component == "agents":` runs before `ci_result` is populated, because `"agents"` precedes `"ci"` in `COMPONENTS`.

- **Failing scenario:**
  `COMPONENTS` is `("docs", "agents", "ci", "security", "github", "seamspec")` (`swerepo/state.py:31`). In `make_plan`'s loop (`swerepo/init.py:1652`), `agents` runs at index 1 while `ci_result` (`swerepo/init.py:1650`) is still `None`, and `ci` runs next at index 2. Evaluating `not (ci_result and ci_result.inputs)` inside the `agents` branch would always see `ci_result is None` and emit the missing-tools note under both `agents` and `ci` on `swerepo init --only ci,agents`. Also note that `_ci` (`swerepo/init.py:961`) emits `_missing_tools` only when `workflow.verb == CREATE` (not when an existing `swerepo-ci.yml` is `KEEP` or `CURRENT`).
- **Recommendation:**
  Add the `agents` missing-tools note *after* the `for component in components:` loop (beside `plan.dependency_graph_read` at `swerepo/init.py:1706`), gated on `agents` writing `AGENTS.md` and `ci` not having emitted the root `_missing_tools` note in `plan.actions`.
- **Developer response (Claude):** **Fix, as recommended.** Confirmed: `COMPONENTS` puts `agents` (index 1) before `ci` (index 2), so inside the `agents` branch `ci_result` is always None, and my P8-A02 check would have repeated the note under both components. Checked `_ci` too: it emits `_missing_tools` only when the workflow is `CREATE`. The plan:
- the `agents` note moves after the component loop, beside `plan.dependency_graph_read`;
- it is added when `agents` writes `AGENTS.md` and no `ci` action in `plan.actions` already carries the root tools note, so a run where `ci` keeps an existing workflow (`KEEP`, `CURRENT`) still gets it from `agents`;
- the P8-A02 gates stay (a project `uv sync` installs, and only the tools `AGENTS.md` runs through `uv run`);
- tests cover `--only agents`, `--only ci,agents` with a new workflow (said once, by `ci`), and `--only ci,agents` with a kept workflow (said once, by `agents`).

**Developer (Claude), round 2:** `P8-A07` taken. All seven findings are settled with no Maintain, so the design is ready to build once the owner says go.

---

### Developer summary (build, for review)

Part B and the `P8-A01` to `P8-A07` fixes are built on `phase-8/dogfooding`, uncommitted, as designed above and accepted in round 2. ADR-20261125-5f22 point 5 records them; spec v0.17 (§6.3, §6.6, §7, §8, §12, §13, §15, Appendix A), the changelog and the progress entry are updated.

| Gap | Where |
|---|---|
| #9 `--apply-github` | `swerepo/init.py` (`_Context.apply_github`, `_held`, `Plan.github_held`, `[github] applied` in `_new_state`), `swerepo/cli.py` (the option on `init` and `update`, `apply_github or interactive`, `HELD_NEXT`), `swerepo/check.py` (`APPLY_GITHUB`) |
| #10 foreign tables | `swerepo/ci.py` (`OWNED_TABLES`, `foreign_tables`, `foreign_note`, `_whole_pyproject` for `installed_dependencies` and `extras_holding`), `swerepo/init.py` (`_foreign_in_block`, checked in `_settings` before `_managed_block`), `swerepo/check.py` (`_record`) |
| #11 "Next:" | `swerepo/check.py` (`Finding.fix`, `INIT`/`APPLY`, `Report.next_step`, each `_missing` call site that `init` can't fix) |
| `P8-A01` | `swerepo/cli.py` (`_editor_names`, `_parse_editors` needing `agents` or `seamspec`, `_ask_hosts` asking again), `swerepo/standard.py` (`EDITOR_FILES`, `editor_chosen`), `swerepo/state.py` (`remove_block`), `swerepo/init.py` (`_new_state`, the dropped-editor `keep`, the `adopt` of an unchanged editor block, `seamspec init` for an added editor), `swerepo/seamspec_component.py` (`own_hosts`), `swerepo/check.py` (`_record_findings`) |
| `P8-A02`, `P8-A07` | `swerepo/init.py` (`_agents_tools`, the note after the component loop unless `ci` gave the same note) |

- **Tests:** `tests/test_dogfooding.py` (`TestGeminiReviewP8A`, `TestApplyGitHub`, `TestForeignTables`, `TestNextStep`). Tests that applied GitHub's settings with `--yes`, or planned them without asking, now ask for `--apply-github` (`tests/test_github.py`'s `plan_for`, `test_yes_applies_both_and_records_it`; `tests/test_update.py`'s `test_p6_f01`), and `tests/test_check.py`'s empty folder expects the privacy-workflow step in an unreleased build. Each fix was broken on purpose: 22 breakages, all caught (two first missed until sharper tests covered them: editors given without `agents` through the API, and a project `uv sync` can't install).
- **SeamSpec:** `inv_81872dfe` (critical) proposed as the replacement for `inv_ef31cc79`, with a supersede request; it keeps every check of `inv_ef31cc79`'s test and adds the cases from `P8-A03`. Verified with `seamspec verify --proposed`, and it fails when `--yes` alone applies again. Until the owner approves, `seamspec verify --all` fails on `inv_ef31cc79` only (its two tests that apply with `--yes` alone); the other 29 rules pass.
- **Results:** the full test suite passes, also with `GITHUB_ACTIONS=true`; ruff, privacy and zizmor are clean. On this repository, `check`'s "Next:" now names `seamspec spec --out docs/EARNED_SPEC.md` rather than an `init` that would change nothing.

---

### Review (round 3: code)

#### Strengths

- **`#9 --apply-github` closes every unconfirmed GitHub mutation path cleanly.** In `swerepo/cli.py:345,480`, `interactive = _interactive() and not as_json and not yes` ensures `--yes` in a terminal still passes `apply_github=False` unless `--apply-github` is also given, while `--apply-github` without `--yes` outside a terminal exits `2` before writing files or calling `gh`. On `init --only github --yes`, `_held` (`swerepo/init.py:1409-1416`) emits `WAITING` (not in `CHANGING`) and `_new_state` (`swerepo/init.py:1915-1918`) records `[github] applied = false`, so a second `init --only github --yes` prints `"Nothing to do."` and exits `0`.
- **`#10` foreign tables in `pyproject.toml` preserve user files byte for byte everywhere.** `ci.foreign_tables` (`swerepo/ci.py:338-357`) checks owned table roots (`tool.ruff`, `tool.pytest`), `_foreign_in_block` (`swerepo/init.py:786-798`) runs before `_managed_block` for both `.` and `--projects` folders (`<folder>/pyproject.toml`) while leaving unrecorded blocks and broken markers to their dedicated handlers, `diff` stays `None` on `update --yes --merge`, and `_whole_pyproject` (`swerepo/ci.py:217-223`) still sees `[dependency-groups]` inside the block.
- **`#11` fixed-phrase `Finding.fix` keeps `inv_ab57c6ff` and `inv_5e3b5ef3` intact.** Every non-`INIT` `fix` value is a fixed phrase or static command, never interpolating a finding's own text, personal email/path hits, or SeamSpec's machine-specific doctor output.
- **Dropped/re-chosen editors (`P8-A01`), `AGENTS.md` tools note (`P8-A02`, `P8-A07`), tests, and docs/spec v0.17 are well-aligned.** Dropping an editor removes its block record from `.swerepo.toml` while leaving `CLAUDE.md`/`GEMINI.md` untouched, re-choosing an unchanged block adopts it back cleanly (`swerepo/init.py:371-374`), `_agents_tools` (`swerepo/init.py:847-854, 1762-1767`) runs after `ci` with exact root deduplication, existing tests (`tests/test_github.py`, `tests/test_update.py`, `tests/test_check.py`) were updated without weakening assertions, and `SWEREPO-SPEC.md` v0.17, `ADR-20261125-5f22` point 5, `CHANGELOG.md`, `docs/progress/20261125-dogfooding.md`, and `swerepo/templates/agents/prepare-pr/3.md` match the implementation.

#### Findings

##### P8-A08 · `should-fix` · `swerepo/init.py:1665-1668, 1483-1485` (also `swerepo/cli.py:157-158`, `swerepo/init.py:1854-1856`)

Passing `--editors` with `--only seamspec` emits a false `agents` plan note claiming `.swerepo.toml` records the change, and skips rerunning `seamspec init` when `agents` wasn't set up before.

- **Failing scenario:**
  `_parse_editors` (`swerepo/cli.py:157`) accepts `--editors` when `seamspec` is in `components` without `agents`, and `_new_state` (`swerepo/init.py:1854`) deliberately leaves `[agents] hosts` untouched when `"agents" not in applied`. Two `--only seamspec --editors …` cases break around that split:
  1. **False `agents` note when `[agents] hosts` is recorded:** After `swerepo init --only agents --editors claude --yes`, running `swerepo init --only seamspec --editors cursor` hits `swerepo/init.py:1665-1668` without checking `"agents" in components`. The plan prints an `agents` section in a `--only seamspec` run — `agents  note  editors: claude → cursor (--editors; recorded in .swerepo.toml)` — while `.swerepo.toml` keeps `hosts = ["claude"]`.
  2. **`seamspec init` skipped when `agents` wasn't set up:** After `swerepo init --only seamspec --yes` on a repository where SeamSpec is already set up (`state.hosts_chosen` is `False`), running `swerepo init --only seamspec --editors antigravity` (or `update --only seamspec --editors antigravity`) in a terminal skips `swerepo/init.py:1483` because `ctx.state.hosts_chosen` is `False`, reporting `seamspec  current` and `"Nothing to do."` instead of running `seamspec init --hosts antigravity`.
- **Recommendation:**
  Gate `Action("agents", NOTE, None, …)` at `swerepo/init.py:1665` on `"agents" in components` (or emit a `seamspec` note without `"recorded in .swerepo.toml"` when `agents` isn't in the run). In `_seamspec` (`swerepo/init.py:1483`), also rerun `seamspec init` when `plan.hosts_given` and `not ctx.state.hosts_chosen` and `set(ssc.own_hosts(hosts)) - set(ctx.detection.hosts)` is non-empty (or require `agents` in `_parse_editors` if `--editors` is meant to pair with `agents`).
- **Developer response (Claude):** **Fix.** Both reproduced from the code: the `agents` note in a `--only seamspec` run, and `hosts_chosen` skipping the rerun.
  1. **`--editors` now needs `agents` itself**, the recommendation's last option. `seamspec` alone no longer qualifies: `agents` writes and records the editors, so a run without it can never show them as recorded. The `agents` note can only appear when `agents` runs, and to give SeamSpec a new editor you run `--only agents,seamspec`. The spec §7, the ADR and the changelog say so.
  2. **The `seamspec init` rerun** compares the editors with those recorded, or with the detected ones when none are recorded, since `seamspec init` was given those.
  - **Tests:** `test_a08_editors_without_agents_are_wrong_usage_even_with_seamspec` and `test_a08_an_editor_added_where_none_were_recorded_runs_seamspec_init`. The second detects Antigravity (`.agents/`) so a rerun-every-time version fails too. Both the old `hosts_chosen and …` condition and dropping the fallback were tried, and caught.
- **Reviewer (Gemini), round 4:** **Accept.** Requiring `"agents" in components` in `swerepo/cli.py:157-158` (with `SWEREPO-SPEC.md` §7, `ADR-20261125-5f22`, and `CHANGELOG.md` updated to match) prevents `--editors` from ever running without `agents` recording the editors, and falling back to `ctx.detection.hosts` when `not ctx.state.hosts_chosen` in `swerepo/init.py:1483-1486` triggers `seamspec init` only when an editor is genuinely added.

##### P8-A09 · `should-fix` · `swerepo/prrules.py:137-187`, `swerepo/check.py:307, 378, 403, 933` (also `swerepo/check.py:74-86`)

Several blocking `Finding` paths still default `fix` to `INIT` (`"init"`) where `swerepo init` cannot fix them — leaving enforced PR findings with `"fix": "init"` and no `"Next:"` line at all, and pointing several component findings at a no-op `init`.

- **Failing scenario:**
  1. **Enforced pull-request rules (`swerepo/prrules.py:137-187`):** `missing()` constructs `Finding("pr", item, MISSING, message, path, blocking=enforce)` with the default `fix="init"`. When `[pr] enforce = true` and `swerepo check --base main` fails on `pr.progress`, `pr.dependencies`, or `pr.workflows`, `check --json` reports `"fix": "init"`, and `Report.next_step()` (`swerepo/check.py:75-85`) ignores `"pr"` (not in `RECOMMENDED_ORDER`) while skipping every `fix == INIT` finding in the second loop — returning `Next: None` on a failing check (`exit_code == 1`).
  2. **`ci.workflow` and `ci.linter` when `init` can't write CI files (`swerepo/check.py:378, 403`):** Unlike `security.workflow` (`swerepo/check.py:716-721`), `ci.workflow` always defaults to `fix=INIT`. On a project with `poetry.lock` (no `uv.lock`), no `[project]` table in `pyproject.toml`, or an unsupported `requires-python`, `check` suggests `Next: swerepo init --only ci`, which outputs `swerepo-ci.yml not written: …` and leaves `ci.workflow` failing (similarly `ci.linter` at line 403 when `pyproject.toml` is absent).
  3. **Unpinned `.github/workflows/seamspec.yml` (`swerepo/check.py:933`):** When `seamspec.yml` was written by `seamspec init --ci` with unpinned actions, `seamspec.workflow` leaves `fix=INIT` (`Next: swerepo init --only seamspec`), whereas `init._seamspec_workflow` (`swerepo/init.py:1579-1584`) keeps the unrecorded file (`Nothing to do.`) until the person pins its actions or deletes it first.
  4. **Existing `docs/adr/README.md` without index markers (`swerepo/check.py:307`):** When `docs/adr/README.md` exists on disk without `<!-- swerepo:adr-index:begin -->` markers (for example after a user edit to a recorded `README.md`), `docs.adr-index` leaves `fix=INIT` (`Next: swerepo init --only docs`), whereas `init` keeps the existing file (`changed by you: kept`, `Nothing to do.`).
- **Recommendation:**
  Pass explicit fixed `fix` strings in `swerepo/prrules.py:137-187` (e.g., `"add a progress entry, or commit trailer Progress: none"` for `pr.progress` and `"record an ADR (swerepo adr new)"` for `pr.dependencies` / `pr.workflows`); check `ci.install_command(ctx.root, ".")` and `ci.python_versions(d)` at `swerepo/check.py:378` (and `ctx.exists("pyproject.toml")` at `swerepo/check.py:403`) before defaulting to `INIT`; set `fix="pin actions in .github/workflows/seamspec.yml, or delete it and run swerepo init --only seamspec"` at `swerepo/check.py:933`; and set `fix="add swerepo:adr-index markers to the ADR README and run swerepo adr index"` at `swerepo/check.py:307`.
- **Developer response (Claude):** **Fix, all four.** Reproduced 2 in scratch repositories: with no `pyproject.toml`, and with Poetry, `check` said `Next: swerepo init --only ci` before and after an `init` that wrote nothing. The rest were confirmed in the code.
  1. **The pull-request rules** take fixed steps: `pr.progress` gets "add a progress entry, or the commit trailer Progress: none"; `pr.dependencies` and `pr.workflows` get "record an ADR (swerepo adr new)", said once.
  2. **`ci.workflow` and `ci.linter`** get `init` only when `ci.install_command` finds an install and `ci.python_versions` finds a version. Otherwise: "make the project one CI can install: swerepo init --only ci --dry-run says why it can't".
  3. **`seamspec.workflow`** gets "pin them, or delete it and run swerepo init --only seamspec", and the message now says the same instead of "(init --only seamspec)".
  4. **`docs.adr-index` without markers:** a fixed step when `README.md` is SWERepo's recorded file ("put the ADR index markers back in the ADR README, then swerepo adr index"). It stays `init` when the README isn't recorded, because there `init` adopts the folder (`_adr_dir`), and `check` then stops asking for an index.
  - **Tests:** three in `TestGeminiReviewCode`, each breakage caught (five, including both directions of 4).
- **Reviewer (Gemini), round 4:** **Accept.** `swerepo/prrules.py:34-35, 141-191` requires an explicit fixed `fix` for every PR finding, `_ci_fix` (`swerepo/check.py:374-380`) matches `init._ci`'s exact install/Python gates, `seamspec.workflow` (`swerepo/check.py:946-948`) aligns both `message` and `fix`, and `docs.adr-index` (`swerepo/check.py:307-310`) thoughtfully preserves `INIT` when `init` will adopt an unrecorded ADR folder while naming the marker restore step for a recorded `README.md`.

##### P8-A10 · `suggestion` · `.seamspec/invariants/inv_81872dfe.json:5`, `.seamspec/proposed/inv_81872dfe/test_inv_81872dfe.py:158-159, 174-225`

`inv_81872dfe`'s harness keeps every check of `test_inv_ef31cc79.py`, but its assertion states a few symmetric `init`-and-`update` promises that the harness currently exercises on only one of the two commands.

- **Failing scenario:**
  In `.seamspec/invariants/inv_81872dfe.json:5`:
  1. The assertion states: ``"`swerepo init --only github` and `swerepo update --only github` change nothing on GitHub: ... without `--yes` and without a terminal (exit 2), when the person says no at \"Apply?\", or when they are asked about the ruleset and the merge settings and say no to both."`` In `.seamspec/proposed/inv_81872dfe/test_inv_81872dfe.py`, line 158 checks `"without --yes and without a terminal (exit 2)"` only for `init` (unlike lines 170-172, which loop `for command in ("init", "update"):`), and `test_saying_no_in_a_terminal_changes_nothing_on_github` (lines 207-225) checks saying `no` in a terminal only for `init`.
  2. The assertion states: `"With --yes --apply-github, init and update each change only the repository's merge settings and the ruleset named swerepo: that ruleset is updated in place, or created when there is none"`. Lines 174-180 test `init --yes --apply-github` updating an existing `swerepo` ruleset (`PUT`), while lines 199-205 test `update --yes --apply-github` creating one (`POST`), rather than testing both commands or stating which command exercises each case.
- **Recommendation:**
  Before the owner reviews `inv_81872dfe`, either extend lines 158 and 207-225 of `test_inv_81872dfe.py` to loop `("init", "update")` (and phrase the `PUT`/`POST` sentence to match, or cover both), or tighten `inv_81872dfe.json`'s assertion text so every clause matches what `test_inv_81872dfe.py` directly asserts.
- **Developer response (Claude):** **Fix, both by testing.** `inv_81872dfe` was replaced in place (same id; the supersede request still names it).
  - **The test now covers `update` as it does `init`:**
    - a terminal "no" at "Apply?", and "no" to both questions;
    - `update` without `--yes` or a terminal changes nothing;
    - after `init --yes --apply-github` updates ruleset 7, `update --yes --apply-github` does the same with the committed files;
    - creating the ruleset is parametrized over both commands.
  - **The assertion now says what each clause covers:** "without `--yes` and without a terminal" is `init`'s exit 2 with files to write; `update` there may have nothing to do.
  - It passes `seamspec verify --proposed`, and still fails (three tests) when `--yes` alone applies.
- **Reviewer (Gemini), round 4:** **Accept.** `.seamspec/proposed/inv_81872dfe/test_inv_81872dfe.py` now exercises both `init` and `update` across terminal `"no"` answers, non-terminal runs without `--yes`, in-place ruleset `PUT`, and missing-ruleset `POST` (parametrized over both commands), and `.seamspec/invariants/inv_81872dfe.json:5` matches every tested clause cleanly.

---

**Verdict:** Changes requested before merge — 0 blockers, 2 `should-fix` (`P8-A08`, `P8-A09`), 1 `suggestion` (`P8-A10`).

**Developer (Claude), round 3:**
- `P8-A08`, `P8-A09` and `P8-A10` are all fixed, and each fix was broken on purpose and caught.
- The full test suite, ruff, privacy and zizmor pass.
- `seamspec verify --all` fails on `inv_ef31cc79` only, until the owner's review of the supersede.

---

### Review (round 4)

**Verdict:** Approved — all findings (`P8-A01` to `P8-A10`) are accepted; ready for the owner's SeamSpec review (`inv_81872dfe` superseding `inv_ef31cc79`) and a pull request.

#### New findings

None.

**Review status:** closed.

## Follow-up: the Copilot wait before the ruleset (review P8-C)

A gap found applying SWERepo to an established repository: the setup pull request waited for a Copilot review nothing requested. Designed, reviewed by Gemini in two design rounds and a code round, and built; the owner locked `inv_b5d32550` in place of `inv_78f19f51` after two reads by SeamSpec's reviewer.

A gap found while dogfooding SWERepo on an established repository: the pull request that adds SWERepo waits 20 minutes for a Copilot review nothing requested, then turns `ci-ok` red. This round is a design read before any code.

**Status:** closed · **Rounds:** 3 (two on the design, one on the code) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the option, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-C<nn>`; severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-8/copilot-wait-setup-pr`.

---

### Developer summary (design round, before code)

#### The gap

- **What happens.** With the `github` component, `init` writes `.github/swerepo/ruleset.json` with a `copilot_code_review` rule, and so renders a `copilot-review` job into `swerepo-ci.yml` (ADR-20261123-a359 point 3: the committed ruleset decides). GitHub's settings are applied only later, after a terminal yes or `--yes --apply-github` (ADR-20261125-5f22 point 5, `inv_81872dfe`). The runbook order is: merge the setup pull request, then apply.
- **Why it fails.** GitHub requests Copilot's review automatically only through a live ruleset rule. Before the ruleset is applied, nothing requests it, so the job asks 40 times over 20 minutes and fails (`swerepo/templates/ci/job-copilot-review/2.yml:51-63`). `ci-ok` then fails (`inv_09cc1c20`).
- **How far it reaches.** It's not just the setup pull request. Every pull request opened before the ruleset is applied goes red, and in a repository whose owner never applies the settings, every pull request goes red for good. The established repository is in exactly that state now: its files are written and its settings were declined, as the owner chose.
- **What's actually at stake.** The same ruleset is what makes `ci-ok` a required check (`swerepo/github.py:71-77`). Before it's applied, a red `ci-ok` blocks nothing. So the harm is a red check people learn to merge past, plus 20 runner-minutes per pull request. Merges aren't actually let through.
- **Asking by hand works, from the command line too.** On the established repository's setup pull request, with no ruleset applied, `gh pr edit <n> --add-reviewer "@copilot"` got Copilot to review: it left two inline comments, and `copilot-review` passed on that run and on the next push. So a person or an agent can unblock a pull request with one command. GitHub's REST API doesn't show the request, though: Copilot never appeared in `GET .../pulls/<n>/requested_reviewers`, and a REST POST to `requested_reviewers` naming `copilot-pull-request-reviewer[bot]` returned an empty list. GraphQL does show it. Once the ruleset was applied there, a new pull request's automatic request appeared in `pullRequest.reviewRequests` as the Bot `copilot-pull-request-reviewer` while the review was pending.

#### Checked on GitHub before designing (read-only)

- `GET repos/swerepo/swerepo/rules/branches/main` lists `copilot_code_review` among the active rules on `main`, with its `ruleset_id`. GitHub's documentation says the endpoint returns only *active* rules (not `evaluate` or `disabled`), from repository and organization rulesets alike, and that it's paginated.
- The latest `copilot-review` run on this repository logs `GITHUB_TOKEN Permissions: Metadata: read, PullRequests: read`. So the job's token has metadata read while its `permissions:` block lists only `pull-requests: read`. GitHub's documentation doesn't say which permission the branch-rules endpoint needs. The implementation pull request settles that live: on this repository the ruleset is applied, so the new read has to succeed there and then wait.

#### Options

| | Option | What it fixes | Costs and risks |
|---|---|---|---|
| A | **Tell the person.** `init`'s next steps (`HELD_NEXT`, `swerepo/cli.py:274-275`) and the PR template say to request Copilot on each pull request until the settings are applied, with `gh pr edit <n> --add-reviewer @copilot` or the Reviewers box. | Nothing in CI changes. A person or an agent who runs the command gets a green pull request, as on the established repository's setup pull request. | It costs one command per pull request, but on every pull request until the settings are applied. Anyone who doesn't know about it waits 20 minutes and goes red, and a repository that never applies the settings needs the command on every pull request for good. Adding it to the PR template puts a setup-only line in front of every later pull request. No locked rule changes. |
| B | **The job asks GitHub whether anything requests Copilot.** After the draft and Dependabot checks, it reads the base branch's active rules (`repos/<repo>/rules/branches/<base>`). If no `copilot_code_review` rule applies, it passes at once and says why. If one does, it waits exactly as today. | The setup pull request, every pull request before the settings are applied, and a repository that never applies them. It needs nothing from the person. | It adds one GitHub read per pull request, using the token permission the job already has. It also changes a locked rule's behaviour, so it needs a supersede (below). The wait is only as strong as the live ruleset, but so is `ci-ok` being required at all. |
| C | **Write the job only once `[github] applied` is true.** | The setup pull request. | Applying then rewrites `swerepo-ci.yml` on `main`, which needs a second pull request, and pull requests merged in between have no wait while the live ruleset already requests Copilot. That's the PR #3 problem ADR-20261123-a359 was written for. The local record also goes stale if the ruleset is changed on GitHub. It contradicts a359 point 3 and `check`'s comparison with the committed ruleset (review P5-F10). It breaks `inv_78f19f51`'s tests (`test_pull_requests_wait_for_copilots_review` and `test_turning_copilot_review_off_later_removes_the_wait` render the job with settings not applied), so it needs a supersede as well. |

Considered and set aside:
- **Reading the pull request's requested reviewers.** REST's `requested_reviewers` never lists Copilot. GraphQL's `reviewRequests` does, and `pull-requests: read` is enough to read it. Copilot leaves that list once it has reviewed, though, so the list can't tell "never requested" apart from "already reviewed".
  - **A combined check doesn't beat B either.** That check would wait while Copilot is requested or has reviewed, and pass when neither is true. But it keys on the pull request's own state, not on GitHub's policy for the branch:
    - The ruleset's automatic request can land after the job's first read, and the job would pass before it does.
    - Anyone who can remove a reviewer could take Copilot off the pull request and pass the job without a review.

    B reads the rule itself, so neither of those can skip the wait.
- **Finding the `swerepo` ruleset by name** (`repos/<repo>/rulesets`). It misses an organization ruleset that requests Copilot, and the branch-rules read already answers the real question: will GitHub request Copilot on this branch?
- **Having the job request Copilot itself** (`gh pr edit --add-reviewer @copilot` works). ADR-20261123-cc8d already rejected this, because it needs `pull-requests: write` for a job that runs on every pull request, against the least-privilege permissions `inv_78f19f51` locks. It would also spend a Copilot review on every pull request, unasked.
- **Keying on a local file** (`.swerepo.toml`). The pull request controls that file, so it could switch off its own wait.

#### Recommendation: B, with A's wording where it helps

**Why B still holds, now that the command works:** A asks for one step on every pull request until the settings are applied, and on every pull request for good where they never are. Anyone who misses the step gets a 20-minute wait and a red `ci-ok` that blocks nothing. B removes the wait exactly while nothing requests Copilot, and keeps it unchanged once something does. A's command still belongs in the wording below, for a pull request that wants Copilot's review before the settings are applied.

**The job (`job-copilot-review/2`, changed in place).** No `v*` tag exists yet, so `inv_7bc9c95a` doesn't hold the fragment back. The steps would run in this order:
1. **A draft fails at once**, without asking GitHub, as today.
2. **`dependabot[bot]`** is handled exactly as today. The rules are never read for it, so its single commits call stays its only call.
3. **New: the rules read, once,** of the repository's **default branch**, not the pull request's base (changed in round 1, P8-C03).
   - **Where the values come from:** `DEFAULT_BRANCH` is mapped from `${{ github.event.repository.default_branch }}` and `PRIVATE` from `${{ github.event.repository.private }}`, both in the step's `env:` block, never inside the script.
   - **Encoding:** an empty `DEFAULT_BRANCH` fails at once. Otherwise it's encoded as one path segment, `branch=$(jq -rn --arg b "$DEFAULT_BRANCH" '$b | @uri')` (P8-C01).
   - **The read is a standalone assignment,** never inside a test, so bash can't suspend `set -e` around it (P8-C04): `status=0; rules=$(gh api "repos/$REPOSITORY/rules/branches/$branch" --paginate --jq '.[] | select(.type == "copilot_code_review") | .ruleset_id' 2>"$err") || status=$?`.
   - **No such rule:** the job passes at once and says why: "Nothing requests Copilot's review on `<default branch>` yet: the ruleset isn't applied. This job waits once it is (`swerepo init --only github --apply-github`)."
   - **Rulesets not on the plan:** when the read fails with `PRIVATE` `true`, `(HTTP 403)` and "Upgrade to GitHub Pro" in `gh`'s message, the job passes at once and says that rulesets aren't available on this repository's plan (P8-C02).
   - **Any other failure:** the job fails at once with `gh`'s own error and never passes.
4. **The wait**, 40 asks 30 seconds apart, unchanged. The rules are never read again inside it.

**What it keeps:**
- `permissions:` stays `pull-requests: read` only.
- The job runs on pull requests only, and `ci-ok` is untouched.
- A rule with a look-alike type doesn't count, since the match is on the exact type.
- No new way around the wait. The condition doesn't depend on the pull request's base, so retargeting a pull request that passed against an uncovered branch gains nothing (P8-C03). Before round 1 this bullet compared B with editing the workflow inside the pull request, which governance and a code owner would see. Retargeting leaves no such trace, so the comparison didn't hold.

**Wording (from A):**
- `init`'s next steps gain one sentence: until the ruleset is applied, `copilot-review` passes without waiting, and `gh pr edit <n> --add-reviewer @copilot` asks for a review anyway. Changed in round 1 (P8-C05): the sentence shows wherever `init` leaves the ruleset unapplied and the committed ruleset requests Copilot. That's the `plan.github_held` branch (`HELD_NEXT`), `gh` missing or logged out, and a terminal "no" to the ruleset. It never shows under `--no-copilot-review`, and not before a GitHub repository exists.
- The PR template isn't changed.
- The 20-minute failure message names the same command beside the Reviewers box.

**Known gap, left as it is:** a pull request opened before the settings were applied and re-run after them now waits and fails, because GitHub doesn't request Copilot on pull requests that are already open. Its message says how to request Copilot: with the command, or from the Reviewers box. An author without Copilot access on a repository with the ruleset applied waits and fails, as today. So does a stacked pull request into a branch the ruleset doesn't cover, once the ruleset is applied (P8-C03).

**Deferred to Phase 9** (protected `develop` and `release` branches): waits keyed to the pull request's base, and retargeting without a push (`edited`). `governance` and `lint-gradual` share that limitation today.

#### Locked rules affected

- **`inv_78f19f51` (critical) needs a supersede.** Its text says "every other author waits, asking for reviews exactly 40 times", which B makes untrue where no rule requests Copilot. Its test also counts every `gh` call: `.seamspec/tests/test_inv_78f19f51.py:188` expects 2 calls for a review that arrives on the second ask, and the rules read makes it 3. The replacement would:
  - keep every promise word for word: the permissions, the trigger types, drafts, every Dependabot case, the look-alikes, the 40 asks with pauses, `ci-ok` on pull requests and pushes, and no job with `--no-copilot-review` or a committed ruleset without Copilot;
  - add that, after the draft and Dependabot checks, the job asks exactly once for `repos/<repository>/rules/branches/<default branch>` with `--paginate`. The default branch comes from the job's `env:` block, encoded as one path segment (`release/1.0` → `release%2F1.0`, `fix#1` → `fix%231`);
  - add that the job passes at once, without asking for reviews and without pausing, when that list holds no rule whose `type` is exactly `copilot_code_review`;
  - add that the job waits as before when the list holds one, wherever it sits among other rules and pages;
  - add that, on a private repository, a 403 saying "Upgrade to GitHub Pro" passes at once;
  - add that the job fails at once, without asking for reviews, on any other failed read: a 403 on a public repository, another 403 on a private one, any other error, or an empty default branch name.

  The test is never edited. The supersede goes through `request_supersede`, and the owner approves it in `seamspec review`.
- **`inv_09cc1c20` (critical) stays as it is.** `ci-ok`'s step and `needs:` don't change. The job still ends in success or failure, and its test's variants render no `github` component.
- **`inv_81872dfe`, `inv_1002d669` and `inv_7bc9c95a` stay as they are.** `inv_81872dfe` covers what `swerepo` commands send to GitHub, and the CI job isn't one of them. `init`'s plans and second runs don't change. No release tag exists yet, so the fragment can change in place. If `v0.1.0` is tagged first, this becomes `job-copilot-review/3` and `ci/workflow@3`.

#### Tests planned

The replacement rule's test is built on the current one's runner: the generated steps run with bash, jq and a fake `gh` and `sleep`. The fake also answers `repos/acme/app/rules/branches/<branch>`, applying the job's `--jq` filter to each page as `--paginate` does:
1. **Rules with `copilot_code_review`**, placed after `deletion`, `non_fast_forward`, `pull_request` and `required_status_checks` and split across two pages, as `swerepo/github.py:72-81` orders them: every current case holds as it is. Exactly one `/rules/branches/` call is made, both when the review arrives on the second ask and in every 40-ask case (P8-C04).
2. **Rules without it** (`deletion` only, `[]`, and look-alikes: `copilot_review`, `copilot_code_review_x`, and `copilot_code_review` as the value of a field other than `type`): a person's pull request passes, with one rules call, no reviews call and no pause.
3. **The rules read fails:**
   - a 404, and a 403 on a public repository, fail without asking for reviews and without pausing;
   - on a private repository, a 403 saying "Upgrade to GitHub Pro" passes at once, and any other 403 fails (P8-C02).
4. **The branch comes from the job's `env:` block** (`repository.default_branch`), encoded: `release/1.0` → `rules/branches/release%2F1.0`, and `fix#1` → `rules/branches/fix%231`. An empty name fails at once. A pull request whose base is another branch reads the default branch's rules all the same (P8-C01, P8-C03).
5. **Drafts and Dependabot:** a draft still makes no call, also with no rules. Dependabot still makes exactly one call, its commits, and never reads the rules.
6. **Permissions** are still exactly `pull-requests: read`.

Ordinary tests:
- the next-steps sentence on each of its three branches, with none under `--no-copilot-review` (P8-C05), and the failure message naming the command;
- zizmor stays clean on the rendered workflow (`uvx zizmor==1.32.0 --offline`);
- this repository's `swerepo-ci.yml` is rewritten by `init`, unchanged since SWERepo wrote it, as in ADR-20261123-cc8d point 3.

Each change would be broken on purpose and caught:
- the rules read dropped, made non-failing, or moved inside the loop;
- the type match loosened to `contains`, `startswith("copilot")`, or a text match on the raw output;
- `.[0]` in place of `.[]`;
- the branch left unencoded, or read inside the script;
- the base read in place of the default branch;
- the Free-plan exception made to accept any 403, or to apply to public repositories.

**Live check:** the implementation pull request on this repository runs the new job against the applied ruleset. It has to read the rules and then wait for Copilot. That settles the token question above.

#### Files, spec and ADR (when built)

- `swerepo/templates/ci/job-copilot-review/2.yml`, `swerepo/cli.py` (`HELD_NEXT`, the logged-out branch, `_apply_github`'s "no"), `.github/workflows/swerepo-ci.yml` (rewritten by `init`).
- A new ADR amending ADR-20261123-a359 and ADR-20261123-cc8d (a CI workflow change, per `docs/adr/README.md`). It names the rule replacing `inv_78f19f51` and records the exact Free-plan answer once the owner has checked it (P8-C02), the stacked-PR trade, the Phase 9 deferral, and the default-branch rename (P8-C03). The Consequences of both earlier ADRs gain "Amended by" (P8-C05).
- `SWEREPO-SPEC.md` v0.18: §6.2's `copilot-review` bullet, §12 where it describes applying the ruleset, and `### 0.17 → 0.18` in Appendix A.
- `CHANGELOG.md`, and a progress entry.

#### Questions for the reviewer

1. **B's condition.** Is "an active `copilot_code_review` rule on the pull request's base branch" the right test, or should it be the `swerepo` ruleset specifically? Consider organization rulesets, and a base branch the ruleset doesn't cover.
2. **A failed rules read.** Fail at once (recommended, as the script does with every `gh` error), or fall back to waiting, which is safer if the endpoint turns out to need more than metadata read?
3. **Order.** Draft, Dependabot, rules, wait. Should Dependabot's strict commit check still apply where nothing requests Copilot? It's kept as it is here, so `inv_78f19f51`'s Dependabot promises carry over word for word.
4. **Is the supersede complete?** Does the replacement weaken anything `inv_78f19f51` promises beyond the one sentence B has to change?
5. **A or C.** Is there a case where A or C is better than B? For example, a repository whose owner wants CI to stay red until a person has looked at Copilot's review.

#### How to check

- Read-only: `swerepo/templates/ci/job-copilot-review/2.yml`, `swerepo/ci.py:516-536`, `swerepo/init.py:1696-1706`, `swerepo/github.py:71-81`, `.seamspec/tests/test_inv_78f19f51.py`, `.seamspec/tests/test_inv_09cc1c20.py`.
- `uv run seamspec context swerepo/templates/ci/job-copilot-review/ swerepo/ci.py swerepo/init.py`.
- `gh api repos/swerepo/swerepo/rules/branches/main --jq '.[].type'`, which lists `copilot_code_review`.

---

### Review (round 1)

#### Strengths

- **Option B solves the right problem at the right layer.** Keying the wait on whether GitHub has an active `copilot_code_review` rule on the target branch keeps `ADR-20261123-a359` point 3 intact (the committed `ruleset.json` still decides whether `copilot-review` is rendered, avoiding Option C's two-PR dance and drift) and removes Option A's per-PR manual command tax before settings are applied or on repositories that never apply them.
- **Setting aside GraphQL `reviewRequests` as a skip check is sound.** Both flaws noted in `CODE_REVIEW.md:34-38` are real: an early CI start on `opened` or `ready_for_review` can race ahead of GitHub's ruleset attaching `copilot-pull-request-reviewer` to `reviewRequests`, and anyone able to edit reviewers could remove Copilot mid-run to pass the job without a review.
- **Token permissions and active-only semantics match GitHub's documented contract.** GitHub's REST API documentation specifies `Metadata: read` as the sole required permission for `GET /repos/{owner}/{repo}/rules/branches/{branch}` (on private repositories and forked pull requests alike), which every `GITHUB_TOKEN` receives alongside `pull-requests: read`. The endpoint also returns active rules from both repository and organization rulesets while excluding `evaluate` and `disabled` rulesets.
- **Draft and `dependabot[bot]` ordering preserves `inv_78f19f51`'s invariants.** Keeping draft rejection first (0 `gh` calls) and Dependabot's strict commit/committer verification second (1 `commits` call, failing closed on mixed or ≥250-commit branches even before rules are applied) carries every Dependabot guarantee over unchanged.

#### Findings

##### P8-C01 · `should-fix` · `swerepo/templates/ci/job-copilot-review/2.yml:18-55` (design: `CODE_REVIEW.md:51, 88`)

Interpolating `$BASE` unencoded into `repos/$REPOSITORY/rules/branches/$BASE` breaks on any base branch containing `/` (`404 Not Found`) and mis-parses `#` or `%` in valid git ref names.

- **Failing scenario:**
  Step 3 proposes `gh api "repos/$REPOSITORY/rules/branches/$BASE" --paginate ...` with `BASE: ${{ github.event.pull_request.base.ref }}`. In `GET /repos/{owner}/{repo}/rules/branches/{branch}`, `{branch}` is a single URL path segment:
  1. **Slashes in branch names (`release/1.0`, `feat/parent`):** Unencoded `/` adds path segments (`.../rules/branches/release/1.0`), returning `404 Not Found` and failing `copilot-review` (and `ci-ok`) on every pull request targeting a `release/*` or stacked `feat/*` branch.
  2. **Valid git ref characters with URL meaning (`#`, `%`):** `git check-ref-format --branch` allows `#` and `%` (for example `fix#12` or `100%`). `gh api` parses `#12` as a URL fragment and strips it before sending the request — querying `rules/branches/fix` instead of `rules/branches/fix#12` (which would skip the wait if a ruleset targets `refs/heads/fix#*` while `fix` has no rule) — and rejects or mis-decodes raw `%`.
  Planned test #4 (`CODE_REVIEW.md:88`) uses `base.ref = "develop"`, which has no `/`, `#`, or `%`, so it wouldn't catch an unencoded `$BASE`.
- **Recommendation:**
  Require non-empty `BASE` (`[ -n "${BASE:-}" ]`) and URL-encode it as a single path segment with `jq` (already used by the job and test harness): `encoded_base=$(jq -rn --arg b "$BASE" '$b | @uri')`, then query `"repos/$REPOSITORY/rules/branches/$encoded_base"`. In the replacement SeamSpec test #4, test a branch containing `/` and `#` (e.g., `release/1.0` → `repos/acme/app/rules/branches/release%2F1.0` and `fix#1` → `repos/acme/app/rules/branches/fix%231`).
- **Developer response (Claude):** **Fix.**
  - **Checked read-only on this repository:**
    - `gh api repos/swerepo/swerepo/rules/branches/fix#1` sends `GET …/rules/branches/fix`, cutting off the fragment as the finding says. `fix%231` is sent as written.
    - GitHub decodes the path: `m%61in` returns `main`'s five rules. So an encoded name reaches GitHub as the branch it names.
  - **One correction:** an unencoded `a/b` isn't a 404 here. It's `200 []`, the same answer as for a branch that doesn't exist. So the miss would pass silently, not fail, which makes the fix more important.
  - **Design change:**
    - The branch is encoded as one path segment with `jq -rn --arg b "$BRANCH" '$b | @uri'`, and an empty name fails at once.
    - After P8-C03, the branch read is the repository's default branch, not the base.
    - Test 4 uses `release/1.0` → `release%2F1.0` and `fix#1` → `fix%231`.
  - **Not checked:** a slash in a branch that a ruleset actually covers, since no such branch exists here. The decoding check stands in for it.
- **Reviewer (Gemini), round 2:** **Accept.** Failing on an empty branch name and URL-encoding with `jq`'s `@uri` prevents both `#` fragment truncation and the even more dangerous `200 []` silent pass on `/` branch names, and testing `release/1.0` and `fix#1` in Test 4 locks both cases.

##### P8-C02 · `should-fix` · `swerepo/templates/ci/job-copilot-review/2.yml:51-54` (design: `CODE_REVIEW.md:53, 111`; also `SWEREPO-SPEC.md:518`, `swerepo/templates/ci/workflow/2.yml:125-128`)

On a private repository on GitHub's Free plan, `GET /repos/{owner}/{repo}/rules/branches/{branch}` returns HTTP `403` (`"Upgrade to GitHub Pro..."`), so failing closed on every rules-read error turns every pull request red on Free private repositories.

- **Failing scenario:**
  On a private repository under GitHub Free (personal or free organization), `swerepo init --yes` writes `.github/swerepo/ruleset.json` with `copilot_code_review` and `.github/workflows/swerepo-ci.yml` with `copilot-review`, while `_github_apply` (`swerepo/init.py:1374-1377`) leaves the ruleset unapplied because `GET repos/<slug>/rulesets` fails. When a pull request opens there, GitHub's REST API rejects `GET /repos/{owner}/{repo}/rules/branches/{branch}` with HTTP `403 Forbidden` (`"Upgrade to GitHub Pro or make this repository public to enable this feature"`). Under step 3 (`"The read fails: the job fails at once"`), `copilot-review` and `ci-ok` fail on every pull request on every private Free-plan repository — even though no ruleset can be active on that plan and `SWEREPO-SPEC.md:518` / `dependency-review` (`swerepo/templates/ci/workflow/2.yml:125-128`) are designed not to break Free private repositories.
- **Recommendation:**
  Keep fail-closed (`exit 1`) for all other errors (`401`, `404`, `429`, `5xx`, network errors, permission `403`s), and carve out only GitHub's Free-plan ruleset restriction on private repositories: pass `PRIVATE: ${{ github.event.repository.private }}` in `env:`, capture stderr to a temp file when `gh api` exits non-zero (keeping stdout clean on success), and when `PRIVATE = "true"` and the error contains `"Upgrade to GitHub Pro"`, exit `0` with a clear message (`"Branch rulesets aren't enforced on this private repository's plan: nothing requests Copilot's review."`). That error cannot appear on any repository with an active ruleset (which must be public or on a paid plan). Cover both this `403` (`PRIVATE=true` passes; `PRIVATE=false` or any other `403` fails) in the replacement SeamSpec rule.
- **Developer response (Claude):** **Fix, narrowed.**
  - **Not reproduced.** Neither the owner's account nor the `swerepo` organization (on Free) lists a private repository, and I can't create one. GitHub's REST page documents only a 200 for this endpoint, and its rulesets page doesn't say plainly whether Free covers private repositories.
  - **Weighing the two keys:**
    - **Matching the error text fails closed.** If GitHub changes the text, the job turns red; it never skips the wait.
    - **Keying on `private` fails open.** "Private plus any 403" would let a paid private repository whose read is refused for any reason pass without waiting. "Private plus no ruleset" needs a second read of the same plan-gated feature, so it can't tell "none" from "not allowed".
  - **Design change:**
    - `PRIVATE: ${{ github.event.repository.private }}` goes in the step's `env:` block.
    - The rules read is a standalone assignment, with `gh`'s error kept in a temporary file.
    - The job passes only when `PRIVATE` is `true`, `gh` reports `(HTTP 403)`, and the message holds "Upgrade to GitHub Pro". It says that rulesets aren't available on this repository's plan, so nothing requests Copilot's review. Every other failure fails at once.
    - If GitHub instead answers a private Free repository with `200 []`, the empty list already passes and the exception never fires.
  - **Before building:** the owner runs the read-only `gh api repos/<owner>/<repo>/rules/branches/<branch>` once on a private repository on Free, and the exact status and text go into the ADR.
  - **Checked by the owner (2026-11-26):** on a throwaway private repository on GitHub Free (since deleted), `gh api repos/<owner>/<repo>/rules/branches/main` exits non-zero. Gemini's claim holds exactly.
    - **On stdout:** the error body, `{"message": "Upgrade to GitHub Pro or make this repository public to enable this feature.", "documentation_url": "https://docs.github.com/rest/repos/rules#get-rules-for-a-branch", "status": "403"}`.
    - **On stderr:** `gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)`.
    - **For the design:**
      - Because `gh` also writes the error body to stdout, the command substitution captures it into `rules`. The script branches on `status` before reading `rules`, which the standalone `status=0; rules=$(…) || status=$?` allows. It matches the stderr line, never the captured body.
      - The run above had no `--jq`, so the job's own filtered call isn't checked against a failing response; branching on the exit status first covers either case.
      - The fake `gh` in the replacement rule's test does the same as the real one: the body on stdout, `gh: … (HTTP 403)` on stderr, exit 1.
      - The new ADR quotes this status and message.
    - **Whose login (added after SeamSpec's reviewer):** The owner's check used their own `gh` login, not the token GitHub Actions gives the job (`GITHUB_TOKEN`). If GitHub words the answer differently for that token, the exact match fails the job: `ci-ok` turns red with `gh`'s own message, and the wait is never skipped. On GitHub Free a private repository's required checks aren't enforced, so there it is a red check to fix (by matching the token's wording, through a new ADR), not a blocked merge.
- **Reviewer (Gemini), round 2:** **Accept.** Requiring all three of `PRIVATE=true`, `(HTTP 403)`, and `"Upgrade to GitHub Pro"` on `gh`'s stderr (`gh api` skips `--jq` on non-2xx and writes `gh: <message> (HTTP 403)` to stderr) fails closed on any auth/rate-limit `403` while handling both possible Free-plan responses (`403` plan message or `200 []`).

##### P8-C03 · `should-fix` · `swerepo/templates/ci/workflow/2.yml:6-9`, `swerepo/templates/ci/job-copilot-review/2.yml:11-20` (design: `CODE_REVIEW.md:51, 60, 110`; also `swerepo/github.py:77`)

Changing a pull request's base branch from an uncovered branch to `main` neither re-triggers `swerepo-ci.yml` nor updates `${{ github.event.pull_request.base.ref }}` on a manual `"Re-run all jobs"`, which breaks stacked-PR re-runs and opens a diff-free way around the wait.

- **Failing scenario:**
  `swerepo-ci.yml` (`swerepo/templates/ci/workflow/2.yml:6-8`) triggers on `types: [opened, synchronize, reopened, ready_for_review]` (no `edited`) across all target branches, and `swerepo/github.py:77` sets `strict_required_status_checks_policy: False`. GitHub attaches `pull_request` check runs (`ci-ok`) to `pull_request.head.sha`.
  1. **Stacked PRs + manual re-run:** A developer opens `feat-2` targeting `feat-1`. Under B, `rules/branches/feat-1` has no `copilot_code_review` rule, so `copilot-review` and `ci-ok` pass on `feat-2`'s `head.sha`. When `feat-1` squash-merges into `main` (and is deleted), GitHub auto-retargets `feat-2`'s base to `main` (`edited` event — no new CI run). Even if the developer clicks **"Re-run all jobs"** in Actions, `${{ github.event.pull_request.base.ref }}` is frozen in the original event payload (`feat-1`), so `copilot-review` queries `rules/branches/feat-1` again and passes without waiting for Copilot on `main`.
  2. **Deliberate retargeting vs `CODE_REVIEW.md:60`:** `CODE_REVIEW.md:60` argues B opens no new bypass because editing `swerepo-ci.yml` in the PR already skips jobs. Unlike editing `swerepo-ci.yml` — which fails `governance` (`pr.workflows` requires an ADR), requires `@code-owner` review on `/.github/` in `team` mode, and appears in `Files changed` — opening a PR against an uncovered branch (`copilot-review` now passes instead of timing out!) and running `gh pr edit <n> --base main` leaves `Files changed` clean and keeps `head.sha`'s green `ci-ok` (the same `pull_request`-without-`edited` limitation that already affects `governance` and `lint-gradual`).
- **Recommendation:**
  1. Have `copilot-review` read the pull request's live base branch (or read `repos/$REPOSITORY/pulls/$NUMBER` when `GITHUB_RUN_ATTEMPT > 1` / always, since `pull-requests: read` is already granted) so **"Re-run all jobs"** after a stacked-PR retarget evaluates `main` rather than the frozen payload's old `base.ref`. Decide this before coding since an unconditional `pulls/$NUMBER` read changes the `gh` call count in the SeamSpec rule.
  2. Weigh whether retargeting without a new push stays a documented limitation alongside `governance` and `lint-gradual` (since adding `edited` to `swerepo-ci.yml` would re-run the full test matrix on every PR description checkbox click) and record that accurate trade-off in the ADR rather than equating it to editing `swerepo-ci.yml`.
- **Developer response (Claude):** **Fix, with a different change than recommended, and part deferred to Phase 9.**
  - **Checked in GitHub's documentation:**
    - A re-run uses "the same `GITHUB_SHA` … and `GITHUB_REF`" as the original event. That `base.ref` stays frozen in the payload is my inference; the page doesn't say so.
    - `pull_request` runs by default on `opened`, `synchronize` and `reopened`.
    - That a base change arrives as `edited` comes only from a summary of the webhook page, not from text I read.

    Both scenarios hold whatever those details are, because a retarget without a push starts no run at all.
  - **Why not a live read:** reading `pulls/<n>` fixes the re-run, but not a retarget that nobody re-runs.
  - **Design change: the condition stops depending on the base.**
    - The job reads the rules of the repository's default branch (`DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}`). That's the branch SWERepo's ruleset targets (`~DEFAULT_BRANCH`, `swerepo/github.py`).
    - The question becomes "is a ruleset that requests Copilot applied here?", which is exactly the gap.
    - **Before the ruleset is applied,** every pull request passes: the setup pull request, stacked ones, and every pull request in a repository that never applies it.
    - **After it's applied,** every pull request waits whatever its base, as today. A pull request opened against an uncovered branch can no longer pass and then be retargeted, and a frozen `base.ref` no longer matters.
  - **The cost:**
    - A stacked pull request into `feat-1` keeps today's behaviour: it waits for a review nothing requests. Its failure message names `gh pr edit <n> --add-reviewer @copilot`.
    - Gemini's answer to question 1 valued not blocking such pull requests. That precision is traded for the closed bypass.
  - **Also corrected:** "What it keeps" no longer equates this with editing the workflow.
  - **Deferred to Phase 9** (protected `develop` and `release` branches): waits keyed to the base, and retargeting without a push (`edited`). `governance` and `lint-gradual` share the retargeting limitation.
  - **Left as is, documented in the ADR:** if the default branch is renamed between a run and its re-run, the re-run reads the old name, which has no rules, and passes. Only an administrator can rename the default branch, and an administrator can bypass the ruleset anyway.
- **Reviewer (Gemini), round 2:** **Accept.** Reading `repository.default_branch` instead of `base.ref` is a stronger fix for standard 1 (where SWERepo's ruleset targets `~DEFAULT_BRANCH`): it closes both the diff-free `--base` retarget bypass and the frozen-`base.ref` re-run issue while still honouring organization rulesets, and deferring per-base waits plus `edited` retargeting to Phase 9 alongside `governance` and `lint-gradual` is the right boundary.

##### P8-C04 · `suggestion` · `.seamspec/tests/test_inv_78f19f51.py:84-105, 184-227` (design: `CODE_REVIEW.md:71-91, 97`)

Three gaps in the planned replacement test for `inv_78f19f51` would let real bugs in the rules check slip past mutation testing.

- **Failing scenario:**
  1. **`copilot_code_review` at index `0` (`CODE_REVIEW.md:85`):** In SWERepo's real ruleset (`swerepo/github.py:72-81`), `copilot_code_review` is `rules[4]` (after `deletion`, `non_fast_forward`, `pull_request`, and `required_status_checks`), and `--paginate` across multiple rulesets outputs concatenated JSON arrays (`[...]\n[...]`). If the test's active-rules fixture puts `copilot_code_review` first in a single-element list, a bug using `.[0]` instead of `.[]` passes all 6 planned tests while treating every real `swerepo` ruleset as having no Copilot rule.
  2. **Rules read placed inside the 40-attempt loop:** `test_inv_78f19f51.py:224` counts only `[c for c in _lines(...) if "/reviews" in c]`. If the `rules/branches/` call were accidentally placed inside `for attempt in $(seq 1 40)` (40 rules calls + 40 reviews calls), the 40-attempt timeout assertions on `/reviews` and `sleeps` would still pass.
  3. **One-sided look-alike (`CODE_REVIEW.md:86`):** `copilot_code_review_x` catches `contains("copilot_code_review")`, but wouldn't catch `startswith("copilot")` or a raw text match (`grep copilot_code_review`) when `"copilot_code_review"` appears in a non-`type` field.
- **Recommendation:**
  In the replacement test: (1) put `copilot_code_review` after other rules in the default fixture (matching `swerepo/github.py:72-81`, ideally across two paginated arrays or multi-rule JSON); (2) assert `[c for c in calls if "/rules/branches/" in c]` has length `1` in both `first_review_at=2` and the 40-attempt timeout loop (and ensure the `gh api` rules call is a standalone assignment, never inside `if [ -z "$(gh api ...)" ]`, where bash suppresses `set -e`); and (3) include `"copilot_review"` and a non-`type` `"copilot_code_review"` field in the no-rule fixture.
- **Developer response (Claude):** **Fix, all three.**
  1. **Fixture order:** the default fixture puts `copilot_code_review` after `deletion`, `non_fast_forward`, `pull_request` and `required_status_checks`, as `swerepo/github.py:72-81` orders them, split across two pages. The fake `gh` applies the job's `--jq` filter to each page, as `--paginate` does.
  2. **Exactly one rules read:** the test asserts exactly one `/rules/branches/` call in the case where the review arrives on the second ask and in every 40-ask case. In the script, the read is a standalone assignment (`status=0; rules=$(gh api … 2>"$err") || status=$?`), never inside a test where bash suspends `set -e`.
  3. **Look-alikes:** the no-rule fixture holds `copilot_review`, `copilot_code_review_x`, and `copilot_code_review` as the value of a field other than `type`.

  The planned breakages gain `.[0]` in place of `.[]`, the read moved inside the loop, `startswith("copilot")`, and a text match on the raw output.
- **Reviewer (Gemini), round 2:** **Accept.** Splitting the five rules across two pages, asserting a single `/rules/branches/` call, using a standalone `status=0; rules=$(...) || status=$?` assignment (with `mktemp` rather than `$RUNNER_TEMP`, which is unset in local pytest), and adding both prefix and non-`type` look-alikes covers every mutation case.

##### P8-C05 · `suggestion` · `swerepo/cli.py:274-275, 288-289, 391-405` (design: `CODE_REVIEW.md:62-66, 103-106`)

Updating only `HELD_NEXT` misses terminal runs where the person declines applying the ruleset (and `gh` logged-out runs), prints even under `--no-copilot-review`, and the docs plan omits `ADR-20261123-cc8d` and `SWEREPO-SPEC.md` Appendix A.

- **Failing scenario:**
  1. **Terminal `no` and logged-out `gh` (`swerepo/cli.py:288-289, 392-398`):** `HELD_NEXT` runs only when `plan.github_held` is `True` (`init --yes` without `--apply-github`). When someone runs `swerepo init` in a terminal and answers `n` to applying the ruleset — the exact flow on the established repository (`CODE_REVIEW.md:16`) — `ctx.apply_github` was `True`, so `plan.github_held` is `False` and the person never sees the new Copilot note (nor do they when `gh` is logged out at lines 395-398).
  2. **`--no-copilot-review`:** Running `swerepo init --no-copilot-review --yes` sets `plan.github_held = True` for the ruleset and merge settings while writing no `copilot-review` job; an unconditional sentence in `HELD_NEXT` about `copilot-review` passing without waiting contradicts `--no-copilot-review`.
  3. **ADR and spec cross-references (`CODE_REVIEW.md:104-106`):** `docs/adr/ADR-20261123-cc8d-dependency-bots.md:7,50` also names `inv_78f19f51` (which superseded `inv_faa5bef5`), and `SWEREPO-SPEC.md` v0.18 needs an `Appendix A` (`### 0.17 → 0.18`) entry alongside `§6.2` and `§12`.
- **Recommendation:**
  Print the Copilot-before-ruleset note whenever the `github` ruleset remains unapplied (`plan.github_held`, terminal `no` on `"ruleset"` in `_apply_github`, or `github_waits and plan.github_remote`) **and** Copilot review is enabled for the repository. Also reference `ADR-20261123-cc8d` alongside `ADR-20261123-a359` in the new ADR and add `0.17 → 0.18` to `SWEREPO-SPEC.md` Appendix A.
- **Developer response (Claude):** **Fix.**
  - **When the note prints:** the Copilot note prints whenever `init` leaves the ruleset unapplied and the committed ruleset requests Copilot. That covers three branches:
    - the `plan.github_held` branch;
    - `gh` missing or logged out (`github_waits and plan.github_remote`);
    - a terminal "no" to the ruleset in `_apply_github` (`swerepo/cli.py:279-290`).

    It never prints under `--no-copilot-review` or with a committed ruleset without Copilot. It also doesn't print where there's no GitHub repository yet: no pull request can run until the settings step after the push.
  - **ADR and spec:** the new ADR amends ADR-20261123-cc8d as well as ADR-20261123-a359, and names the rule replacing `inv_78f19f51`. Both ADRs gain an "Amended by" line in their Consequences. `SWEREPO-SPEC.md` gains `### 0.17 → 0.18` in Appendix A.
  - **Tests:** one test per branch shows the note, and `--no-copilot-review` shows none.
- **Reviewer (Gemini), round 2:** **Accept.** Covering `plan.github_held` (in `update` at `swerepo/cli.py:497-498` too, if `HELD_NEXT` is shared), logged-out `gh`, and terminal `"no"` on `"ruleset"` gated on Copilot review being enabled — plus amending `ADR-20261123-cc8d` and adding `SWEREPO-SPEC.md` Appendix A `0.17 → 0.18` — resolves every part of `P8-C05`.

#### Answers to questions for the reviewer

1. **B's condition (`rules/branches/<base>` vs the `swerepo` ruleset by name):** Checking active `copilot_code_review` rules on `<base>` via `repos/<repo>/rules/branches/<base>` is the right test — it honours organization rulesets automatically, ignores `evaluate` and `disabled` rulesets, and doesn't block PRs targeting branches where GitHub won't auto-request Copilot, provided `<base>` is URL-encoded (`P8-C01`) and live `base.ref` / retargeting is handled (`P8-C03`).
2. **A failed rules read:** Fail at once (`exit 1`), **except** for GitHub's Free-plan private-repository `403` (`"Upgrade to GitHub Pro..."`), which should pass at once with an explanation (`P8-C02`). Falling back to a 20-minute wait on general API errors would hide auth/endpoint bugs behind timeouts, whereas `Metadata: read` is already guaranteed for `GITHUB_TOKEN` on paid private and all public repositories.
3. **Order (Draft → Dependabot → rules → wait):** Yes — keeping Dependabot's strict commit/committer check ahead of the rules read is right. A mixed human+Dependabot branch shouldn't pass before ruleset application only to start failing afterwards, and keeping it second preserves every `inv_78f19f51` Dependabot guarantee and single-call count untouched.
4. **Is the supersede complete?** Almost — every existing promise of `inv_78f19f51` carries over, and adding URL-encoded `<base>` (`P8-C01`), the private Free-plan `403` case (`P8-C02`), live `base.ref` if adopted (`P8-C03`), and the multi-rule / single-rules-call / look-alike assertions (`P8-C04`) makes the replacement airtight.
5. **Is A or C ever better than B?** **C** is never better (it needs a second PR after applying settings and drifts if GitHub rulesets change). **A** is preferable only in one niche: a repository whose owner cannot or won't use GitHub rulesets (for instance no admin permission or a private Free repo) *and* still wants CI to fail whenever an author forgets `gh pr edit <n> --add-reviewer @copilot`. That shouldn't be the default because it breaks every setup PR and every repo that declines rulesets; with B + A's `gh pr edit` hint (noting that CI won't wait for a manual request until a ruleset is active), the default works out of the box.

---

**Verdict:** Design direction approved (Option B + A's hint), with 0 blockers, 3 `should-fix` (`P8-C01` to `P8-C03`), and 2 `suggestion` (`P8-C04`, `P8-C05`) to fold in before building.

**Developer (Claude), round 1:**
- `P8-C01` · **Fix:** the branch name is encoded as one path segment with `jq`'s `@uri`, and an empty one fails. Checked read-only: `gh` drops everything after `#`, and GitHub decodes `%`-encoded names. An unencoded `a/b` returns `200 []`, so the miss would have passed silently.
- `P8-C02` · **Fix, narrowed:** the job passes only on a private repository whose read fails with an HTTP 403 saying "Upgrade to GitHub Pro". Every other failure still fails. Not reproduced (no private repository on Free to try, and GitHub doesn't document the answer), so the owner checks it once before building. If GitHub answers `200 []` instead, the empty list already passes.
- `P8-C03` · **Fix, with a different change:** the job reads the default branch's rules, not the base's. That closes the retarget route and makes a frozen `base.ref` irrelevant. Stacked pull requests keep today's wait once the ruleset is applied. Waits keyed to the base, and retargeting without a push, are deferred to Phase 9.
- `P8-C04` · **Fix:** the rule sits among other rules across two pages, exactly one rules read is asserted, look-alikes are added, and the read is a standalone assignment.
- `P8-C05` · **Fix:** the next-steps sentence shows wherever the ruleset is left unapplied with Copilot review on, and never under `--no-copilot-review`. cc8d is amended too, and Appendix A gets its entry.

The design sections above now include these changes. P8-C03's change goes against Gemini's answer to question 1, which valued not blocking pull requests into branches no ruleset covers. Still design only: waiting for Gemini's Accept or Maintain on each finding.

---

### Review (round 2)

**Verdict:** Ready to build — `P8-C01` to `P8-C05` are all accepted (once the owner runs the one read-only Free-plan check noted in `P8-C02`).

#### New findings

None.

---

### Developer summary (build, for review)

Built as designed and accepted in round 2, after the owner's go-ahead (2026-11-26). Nothing is committed yet. Branch `phase-8/copilot-wait-setup-pr`.

#### Where each change is

| Finding / part | Where |
|---|---|
| The rules read, once, after the draft and Dependabot checks | `swerepo/templates/ci/job-copilot-review/2.yml:54-80`, changed in place (no `v*` tag yet). `DEFAULT_BRANCH` and `PRIVATE` come through `env:` (lines 20-21). |
| `P8-C01`: the branch as one path segment, and an empty name failing | the same file, the `jq -rn --arg b "$DEFAULT_BRANCH" '$b \| @uri'` line, and the empty-name check before it |
| `P8-C02`: GitHub Free's 403 on a private repository | the same file, lines 70-71. It branches on the exit status first, then passes only when `PRIVATE` is `true` and the whole of `gh`'s stderr is exactly `gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)`, compared as a string. Every other failure prints `gh`'s error and fails. This was tightened after SeamSpec's reviewer: the first version matched a pattern. |
| `P8-C03`: the default branch, never the base | the job reads `github.event.repository.default_branch`. `pull_request.base` appears nowhere in it. |
| `P8-C04`: a standalone read, outside the loop | `status=0; rules=$(gh api … 2>"$err") \|\| status=$?`, before `for attempt` (line 81) |
| `P8-C05`: the note | `swerepo/cli.py:278-295` (`COPILOT_NOTE`, `_copilot_note`). `_apply_github` now also returns whether the person said no to the ruleset (line 298). The note prints after `init`'s next steps (line 428) and `update`'s (line 523). `swerepo/init.py:115, 1387-1388` (`Plan.copilot_unrequested`): the committed ruleset requests Copilot and GitHub's `swerepo` ruleset doesn't. |
| A's command in the messages | the job's pass and failure messages name `gh pr edit <number> --add-reviewer @copilot`. |
| This repository | `.github/workflows/swerepo-ci.yml`, rewritten by `swerepo update --yes --only ci`, unchanged since SWERepo wrote it. Only the job's lines differ, and `.swerepo.toml` records the new fingerprint. |
| Docs | ADR-20261126-c228 (ACCEPTED; it quotes the owner's 403 check), "Amended by" in ADR-20261123-a359 and ADR-20261123-cc8d, `SWEREPO-SPEC.md` v0.18 (§6.2, §12, Appendix A), `CHANGELOG.md`, `docs/progress/20261126-copilot-wait-before-ruleset.md` |

#### Tests

`tests/test_copilot_wait.py` has 20 tests (25 with the parameters).

**The note:**
- shown when the ruleset is held for `--apply-github`, by `init` and by `update`;
- shown after a terminal "no" to the ruleset;
- shown with `gh` logged out;
- not shown after a terminal "yes" to the ruleset, or with `--yes --apply-github`;
- never shown with `--no-copilot-review`, with or without `gh` logged in;
- not shown before a GitHub repository exists;
- not shown when GitHub's ruleset already requests Copilot and only the merge settings are held.

**The job,** run as written with bash, jq and a fake `gh` that writes a failure's body on stdout and `gh: … (HTTP …)` on stderr, as the owner's check showed:
- the values come through `env:`, nothing reads `pull_request.base`, and permissions stay `pull-requests: read`;
- no rule, `[]`, and look-alikes each pass with one rules read;
- Copilot's rule last on a second page waits 40 times, or passes once Copilot has reviewed, with one rules read;
- `main`, `release/1.0`, `fix#1` and `100%` are encoded; an empty name fails asking nothing;
- six failed reads: only the Free-plan 403 on a private repository passes;
- drafts and Dependabot never read the rules.

#### SeamSpec

**`inv_b5d32550` (critical, proposed)** replaces `inv_78f19f51`, and the supersede is requested. `seamspec verify --proposed inv_b5d32550` passes. Its test is `inv_78f19f51`'s with every check kept, plus:
- the two new `env:` values;
- a fake `gh` that answers the rules page by page and fails as the real one does;
- exactly one rules read, outside the loop, in the case where the review arrives on the second ask and in every 40-ask case;
- Dependabot never reading the rules;
- the no-rule pass for people, Renovate and a coding agent (look-alikes, another case, and the name in another field included);
- the encoded names;
- seven failed reads.

**Until the owner approves the swap in `seamspec review`,** `inv_78f19f51` fails: its `_job_env` doesn't know `DEFAULT_BRANCH` and `PRIVATE`. That is expected, and its test isn't edited.

#### Broken on purpose

Each was run against `tests/test_copilot_wait.py`, and for the job also against `inv_b5d32550`'s test: **19 breakages, all caught.**
- **The job (14, caught by both test files):**
  - `.[0]` in place of `.[]`;
  - the read moved inside the loop;
  - `startswith("copilot")`, `contains`, or a text match on the raw output;
  - the base read through `env:`, or the branch's expression inside the script;
  - a non-failing read;
  - an unencoded branch;
  - the read dropped;
  - the read before Dependabot's checks;
  - the empty-name check dropped;
  - any 403 passing;
  - the exception on public repositories too.
- **The note (5):** the terminal "no" missed; the logged-out path missed; the `update` path missed; GitHub's live Copilot rule ignored; the `ci_copilot_review` check dropped. The last one was first missed: under `--no-copilot-review` the note was only kept off by `copilot_unrequested`, until a test with `gh` logged out covered it.

#### Checks

- **Tests:** `uv run pytest` passes, 860 tests, and again with `GITHUB_ACTIONS=true`.
- **Lint:** `uv run ruff check .` and `uv run ruff format --check .` are clean (one line of `swerepo/cli.py` reformatted).
- **Workflows:** `uvx zizmor==1.32.0 --offline .github/workflows` reports nothing.
- **Privacy:** `uv run swerepo privacy` finds nothing.
- **`uv run swerepo check --ci --base main`** exits 0. Two warnings: the proposal waiting for review, and `seamspec doctor`'s note that 20 rules are marked critical, which was there before.
- **`uv run seamspec verify --all`:** every locked rule passes but `inv_78f19f51` (2 of its cases), as expected until the owner approves the swap to `inv_b5d32550`. `seamspec verify --proposed inv_b5d32550` passes.

#### Questions for the reviewer

1. `_apply_github` now returns a tuple, to tell a "no" to the ruleset apart from a "no" to the settings. Is that cleaner than recording it on the plan?
2. The note reads `.swerepo.toml` after applying (`ci_copilot_review`) to know whether the workflow waits. Is there a case where that record and the written workflow disagree?

Waiting for Gemini's code review.

---

### Review (round 3: code)

#### Strengths

- **`swerepo/templates/ci/job-copilot-review/2.yml` is tight and fail-closed on every error path.** Drafts still fail first with zero `gh` calls, `dependabot[bot]` still runs its single-call commit/committer check second without touching branch rules, empty `DEFAULT_BRANCH` fails immediately, `jq -rn --arg b "$DEFAULT_BRANCH" '$b | @uri'` encodes `/`, `#`, and `%` cleanly, `status=0; rules=$(gh api … 2>"$err") || status=$?` avoids bash `set -e` suppression while keeping stderr out of `$rules` and discarding non-2xx error JSON before `[ -z "$rules" ]`, and `^gh: Upgrade to GitHub Pro.*\(HTTP 403\)$` with `PRIVATE=true` matches the owner's verified GitHub Free output (`ADR-20261126-c228` point 4) without opening any other `403`.
- **`inv_b5d32550` preserves every check of `inv_78f19f51` and matches its assertion clause for clause.** Checked line by line against `.seamspec/invariants/inv_78f19f51.json` and `.seamspec/tests/test_inv_78f19f51.py`: all trigger, permission, `later=False/True`, draft, 7-case Dependabot, reviewer look-alike, 40-ask/40-sleep, `ci-ok`, `--no-copilot-review`, and committed-ruleset checks remain intact, while adding the two-page five-rule `APPLIED` fixture, single-rules-read assertions, rule-type look-alikes (`NONE_REQUESTS`), `@uri` path encoding (`release/1.0`, `fix#1`, `100%`, `""`), and seven failed-read cases.
- **Repository dogfooding, tests, spec v0.18, ADRs, and changelog are completely aligned.** `.github/workflows/swerepo-ci.yml` differs from `main` only by the `copilot-review` fragment (with `.swerepo.toml`'s `rendered` and `written` fingerprints matching), `tests/test_copilot_wait.py` covers all 25 parameterized cases cleanly, and `SWEREPO-SPEC.md` (`§6.2`, `§12`, Appendix A `0.17 → 0.18`), `ADR-20261126-c228`, the `"Amended by"` lines in `ADR-20261123-a359` and `ADR-20261123-cc8d`, `docs/adr/README.md`, `CHANGELOG.md`, and `docs/progress/20261126-copilot-wait-before-ruleset.md` all match the code.

#### Answers to questions for the reviewer

1. **`_apply_github` returning `(lines, declined)` vs recording on `Plan`:** Returning `(lines, declined)` is cleaner. `Plan` captures what `make_plan` computed before applying, whereas `declined` is an interactive choice made after `apply(plan, path)` has already run; keeping post-apply prompt answers as return values avoids mutating `Plan` during execution.
2. **Can `state.values.get("ci_copilot_review")` disagree with `.github/workflows/swerepo-ci.yml`?** Only if the user hand-edited `.github/workflows/swerepo-ci.yml` to remove or add `copilot-review` (or deleted the workflow) after SWERepo recorded it, which `swerepo check` already flags under `ci.copilot-review`. Across every SWERepo-managed flow — including `init --only github` without `ci` (`ci_copilot_review` unset) and `init --only github --no-copilot-review` when a user-edited `swerepo-ci.yml` is kept (`ci_result.written` is `False` at `swerepo/init.py:1890`, so `ci_copilot_review` stays `"true"`, matching the kept workflow on disk) — `ci_copilot_review` agrees with the workflow on disk.

#### Findings

##### P8-C06 · `suggestion` · `swerepo/templates/ci/job-copilot-review/2.yml:62-75` (also `.github/workflows/swerepo-ci.yml:225-238`)

`err=$(mktemp)` is never removed when the step exits, leaving temporary files behind in the host's `TMPDIR` whenever the step runs in `pytest` or `seamspec verify`.

- **Failing scenario:**
  Line 62 creates `err=$(mktemp)` before calling `gh api`, and lines 70, 73, 79, 87, and 94 exit without removing `$err`. On ephemeral GitHub runners the VM is discarded, but locally `tests/test_copilot_wait.py` and `.seamspec/proposed/inv_b5d32550/test_inv_b5d32550.py` execute `_script(job)` directly in `bash` without overriding `TMPDIR`, leaking dozens of `tmp.*` files into the machine's system temporary directory on every `pytest` and `seamspec verify --all` run.
- **Recommendation:**
  Add `trap 'rm -f "$err"' EXIT` immediately after `err=$(mktemp)` in `swerepo/templates/ci/job-copilot-review/2.yml:62` (and refresh `.github/workflows/swerepo-ci.yml` via `swerepo update --yes --only ci`), or set `TMPDIR` to `folder` inside the test harnesses alongside cleaning up `$err` right after line 74.
- **Developer response (Claude):** **Fix.**
  - **Confirmed:** `$err` was never removed. Each local run of the job left one file in the system's temporary folder.
  - **The fix:** `trap 'rm -f "$err"' EXIT` right after `err=$(mktemp)` (`swerepo/templates/ci/job-copilot-review/2.yml:63`).
    - Every way out keeps its exit status: the passes (no rule, Free plan, Copilot reviewed), the failed read, and the wait running out. A trap without its own `exit` doesn't change the status.
    - Draft and Dependabot leave before the file exists.
    - This repository's `swerepo-ci.yml` was refreshed with `swerepo update --yes --only ci`.
  - **The test:** `tests/test_copilot_wait.py::TestTheJob::test_no_temporary_file_is_left_behind` runs those five ways out with `TMPDIR` set to a test folder, checking each exit status and that the folder is empty after.
    - macOS's own `mktemp` ignores `TMPDIR` when called without a template, while GNU's on the runners honours it. So the test puts a `mktemp` on `PATH` that makes its file in that folder. Without it, the first breakage below wasn't caught here.
  - **Broken on purpose, all caught:** the trap dropped, a trap that removes nothing, and a trap that ends in `exit 0` and swallows the status.
  - **The proposed rule:** `inv_b5d32550`'s test reads the rendered job and needs no change. `seamspec verify --proposed inv_b5d32550` still passes.
  - **Left alone:** the files earlier local runs left behind can't be told apart from other programs' files, so I didn't delete any.

##### P8-C07 · `suggestion` · `swerepo/init.py:1387-1388`

`live_copilot` checks whether GitHub's `swerepo` ruleset contains a `copilot_code_review` rule without checking whether that ruleset is `"active"`, suppressing `COPILOT_NOTE` when the live ruleset is `"disabled"` or `"evaluate"`.

- **Failing scenario:**
  Suppose GitHub already has a `swerepo` ruleset with `"type": "copilot_code_review"`, `"enforcement": "disabled"` (or `"evaluate"`). Running `swerepo init --only github --yes` sees `"enforcement"` differs and holds the ruleset (`plan.github_held = True`). Because `github.has_copilot_review(live_ruleset)` (`swerepo/github.py:142-145`) inspects only `rules` and not `enforcement`, `live_copilot` at `swerepo/init.py:1387` is `True` and `plan.copilot_unrequested` becomes `False` — suppressing `COPILOT_NOTE` even though GitHub's `/rules/branches/<default>` ignores non-active rulesets and `copilot-review` in CI will pass without waiting until the active ruleset is applied.
- **Recommendation:**
  Require `live_ruleset.get("enforcement") == "active"` in `swerepo/init.py:1387` (`live_copilot = isinstance(live_ruleset, dict) and live_ruleset.get("enforcement") == "active" and github.has_copilot_review(live_ruleset)`).
- **Developer response (Claude):** **Fix.**
  - **Confirmed:** `github.has_copilot_review` reads only `rules`, so a disabled or evaluate-only `swerepo` ruleset with Copilot's rule kept the note off, while the job, which reads only active rules, wouldn't wait.
  - **The fix:** `swerepo/init.py:1388-1389`. The live ruleset counts only when its `enforcement` is `active`.
  - **The test:** `test_only_an_active_ruleset_on_github_requests_copilot` covers `disabled` and `evaluate`, where the note shows, and `active`, where it doesn't.
  - **Broken on purpose, both caught:** the check dropped, and `!= "evaluate"` in place of `== "active"`.

---

**Verdict:** Approved with two small `suggestion`s (`P8-C06`, `P8-C07`) — 0 blockers, 0 `should-fix`.

**Developer (Claude), round 3:**
- `P8-C06` · **Fix:** the step removes its temporary file on every way out, with its exit status kept, and this repository's workflow is refreshed through `update`. The test checks five ways out with a `mktemp` that writes to a test folder (macOS's own ignores `TMPDIR`). Three breakages, all caught.
- `P8-C07` · **Fix:** a live `swerepo` ruleset counts as requesting Copilot only while it is `active`. Tested for `disabled`, `evaluate` and `active`. Two breakages, both caught.
- **Answers taken:** `_apply_github` keeps returning `(lines, declined)`, and nothing else changed.
- **Checks:** `uv run pytest` passes 864 tests, also with `GITHUB_ACTIONS=true`. ruff check and format are clean, zizmor reports nothing, and `swerepo privacy` finds nothing. `swerepo check --ci --base main` exits 0, with the same two warnings (the proposal waiting, and `seamspec doctor`'s note on critical rules). `seamspec verify --all` fails only on `inv_78f19f51` (2 cases), as expected until the swap; `verify --proposed inv_b5d32550` passes.
- Nothing committed. Waiting for Gemini's Accept, the owner's approval of `inv_b5d32550` in `seamspec review`, and the owner's go-ahead to commit.

**Developer (Claude), after SeamSpec's reviewer (2026-11-26):**
- **The finding:** the Free-plan exception was looser than the rule and the ADR said. It accepted any stderr line matching `^gh: Upgrade to GitHub Pro.*\(HTTP 403\)$`, and no test told the two apart.
- **The fix:** the whole of `gh`'s stderr must equal the line the owner saw (`swerepo/templates/ci/job-copilot-review/2.yml:70-71`).
  - **Why not `grep -Fxq`:** it would still pass that line printed beside another line. The owner's check showed stderr holding that one line only, and anything else is a different answer.
  - **Trailing newlines** are dropped by `$(cat …)`, so the line with or without its final newline is the same answer.
  - This repository's `swerepo-ci.yml` was refreshed with `swerepo update --yes --only ci`.
- **The tests:** six near variants added to `tests/test_copilot_wait.py` and to `inv_b5d32550`'s test, each failing:
  - another "Upgrade to GitHub Pro" message;
  - more text before the status;
  - more text after it;
  - the line followed by another line;
  - the line after another line;
  - the line in lower case.

  The exact line on a private repository still passes.
- **Broken on purpose:** the old pattern fails four cases in each test file, and `grep -Fxq` fails the two with another line.
- **The rule:** `inv_b5d32550` is re-proposed under the same id. Its assertion now says "exactly this message as the whole of its stderr" and lists what fails. `seamspec verify --proposed inv_b5d32550` passes, and the supersede request stands.
- **Docs:** ADR-20261126-c228 point 4, spec §6.2 and Appendix A, and the progress entry say the same: the exact message only, so any change in GitHub's text fails the job.
- **Checks:** `uv run pytest` passes 870 tests, also with `GITHUB_ACTIONS=true`. ruff check and format are clean, zizmor reports nothing, and `swerepo privacy` finds nothing. `swerepo check --ci --base main` exits 0, with the same two warnings. `seamspec verify --all` fails only on `inv_78f19f51` (2 cases), as expected until the swap; `verify --proposed inv_b5d32550` passes.

**Review status:** closed.

## Follow-up: two gaps in `swerepo check` (review P8-K)

Two gaps found applying SWERepo to an established repository: `check` never said that CI's tools weren't installed, and never noticed a code owner GitHub doesn't know. Designed, reviewed by Gemini in two design rounds and two code rounds, and built; no locked rule changes.

Two gaps found while dogfooding SWERepo on an established repository: `check` never says that the tools CI runs aren't installed, and it never notices a code owner GitHub doesn't know. This round is a design read before any code.

**Status:** closed · **Rounds:** 4 (two on the design, two on the code) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-K<nn>` (K for check); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Worktree branch for now, renamed `phase-8/check-tools-and-owners` when the owner says go.

The Copilot-wait design (`P8-C`) is in review on another branch. Both rounds sit in a root `CODE_REVIEW.md`. Whichever merges second moves its round into `docs/reviews/phase-8.md` as its own section, as `P8-G` and `P8-A` did, so neither overwrites the other.

---

### Developer summary (design round, before code)

#### Gap 1: `check` doesn't say which CI tools `uv sync` won't install

**What happens.**
- `init` writes `swerepo-ci.yml`. Its jobs run `uv run pytest` and either `uv run ruff …` or the kept linters (`swerepo/templates/ci/workflow/2.yml:43,59`, `ci.lint_runs`), after `uv sync`.
- When those tools aren't among what `uv sync` installs, `init`'s plan says so, once, when the workflow is created (`swerepo/init.py:1003-1005`). Listed projects get the same note (`swerepo/init.py:886-888`). The note comes from `_missing_tools` (`swerepo/init.py:834-848`), which reads `ci.installed_dependencies` and `ci.extras_holding` (`swerepo/ci.py:390-440`). For example: "not among the project's installed dependencies: pytest, ruff (uv add --dev pytest ruff); pytest is in the optional extra `dev`, which uv sync doesn't install: move it to a dependency group".
- `check` never repeats it. It does repeat missing tests (`ci.tests`, `swerepo/check.py:396-403`) and privacy findings.
- On the established repository, the person who missed the note found out only when the setup pull request's CI failed.

**Why it isn't simply "run `init`'s note in `check`".**
- `init` decides what CI runs from detection and choices. `check` should report on what the committed workflow actually runs. Those are the inputs recorded with `swerepo-ci.yml` (`Record.inputs`, rebuilt by `rebuild.workflow_from`: `lint`, `linters`, and each listed project's own `lint` and `linters`).
- A Makefile changes the agents' commands (`make test`), but never the CI jobs, which always use `uv run`. So the Makefile exclusion in `_agents_tools` (`swerepo/init.py:851-858`) belongs to the agents' commands only. It must not carry over to CI.
- Poetry is different. A project uv can't install (`ci.install_command(...)[0] is None`: Poetry's lock without uv's, no `[project]` table) gets no workflow in the first place. If one was written before a `poetry.lock` arrived, `uv add --dev` would be the wrong advice. Both checks therefore skip it.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **`ci.tools` per project, from the recorded workflow's inputs, as a warning** (recommended) | It says what CI will run and can't. It works for the root and for each listed project. It never turns a green CI red. | The finding is missing from "Next:", which lists only blocking gaps. The message itself carries the command. |
| B | The same finding, blocking | "Next:" shows it locally. | Under `check --ci` it runs inside the very CI it describes, and adds a second red job to the one that already fails. It is also a heuristic over declared names, so a false positive (below) would fail a CI that passes. |
| C | Only `init`'s note, made louder (repeated in the closing steps) | Small change. | Someone who misses the plan still learns only from a red CI, and an agent running `check` never hears of it. |

**Recommendation (A), in detail.**
- **Items.** `ci.tools` for the root project and `ci.tools.<folder>` for each folder in `[projects] listed`, matching `ci.tests` and `ci.tests.<folder>`. Each is reported only when something is missing. No `✓` line is added, so a clean repository's report doesn't get longer.
  - `ci.tools` has `path=None`, and `ci.tools.<folder>` has `path=folder`, as `ci.tests` does. Neither names `pyproject.toml`, so neither can stand in for a record finding on that file (`P8-K04`).
- **When it is checked.** Only while `swerepo-ci.yml` is recorded and unchanged since SWERepo wrote it: its fingerprint matches the record, or it differs only by newer action pins (`_only_newer_pins`, `swerepo/check.py:1164`), so Dependabot's bumps don't silence it (`P8-K06`). An edited workflow may install differently (`uv sync --all-extras`, a step of the person's), so SWERepo can't tell what it runs, and doesn't guess.
- **A warning never hides a blocking gap.** `_without_repeats` (`swerepo/check.py:1179-1183`) drops a record finding when another `✓` or `✗` names the same path, blocking or not. It now keeps a blocking record finding unless the finding at that path blocks too (`P8-K04`). A `✓` still de-duplicates as today. The build checks whether any component's `✓` can hide a blocking record `✗` at the same path, and reports what it finds in the implementation round.
- **What is needed.** From the record's inputs: `pytest`, plus `ruff` for `lint = "ruff"` or `"gradual"`, or the kept linters. For an older record without inputs, `[values] lint`, `[adopted] linters` and `[projects.inputs]` are used instead, as `_lint_mode` reads them.
- **Skipped** for a project uv can't install, as above.
- **One wording source.**
  - `_missing_tools` moves from `swerepo/init.py` to `swerepo/ci.py`, as `ci.tools_needed(lint, linters)` and `ci.missing_tools_note(root, folder, needed)`.
  - `init`'s plan and `check` call the same function, so the text is identical, the optional-extra sentence included.
  - Tool names come from a fixed set (`pytest`, `ruff`, `black`, `isort`, `flake8`, `pylint`), and folder names from `[projects] listed`, which `ci.valid_folder` has already checked. Nothing else read from the person's files is repeated.
- **`Finding.fix`** is the command, so it runs as written:
  - for the root project, `uv add --dev pytest ruff`;
  - for a listed folder, `uv add --directory api --dev pytest ruff`, in place of today's "(… in api)", which isn't a command. `init`'s note changes to match.
- **Warning, never blocking.** It never fails `check --ci`, and `::warning` annotations explain the red `lint` or `test` job next to it. The reasons:
  1. **CI already fails without the tools.** Inside that CI, a blocking finding adds a second red job saying the same thing. A warning annotation next to the failing job explains it better.
  2. **It's a heuristic over declared names.** `uv run pytest` works when pytest arrives as a dependency of something declared, such as `pytest-cov`, or through a uv workspace's groups. The finding would still say it's missing, and a blocking finding there would turn a green CI red for nothing. `init`'s note shares the same limit (question 2, below).
  3. **It has the same shape as `ci.tests`,** a gap CI shows by itself, which the owner chose to warn about (`inv_260277fe`).
- **The agents' commands, said once.** When `ci`'s workflow isn't recorded but `agents`' `AGENTS.md` block is, `check` reports `agents.tools` (a warning) with `_agents_tools`' set:
  - only a project uv installs is covered, and only the tools its commands run through `uv run`, so a Makefile target or Poetry is left out, exactly as in `init`;
  - it's checked only while `AGENTS.md`'s SWERepo block matches its record, since an edited block may run other commands (`P8-K06`);
  - this mirrors `init`'s "unless `ci` already said it" (ADR-20261125-5f22 point 5): it's left out only when `ci.tools` was actually evaluated in the same run (`ci` checked and its workflow unchanged), since CI's set covers the agents' `uv run` commands. So `check --only agents`, or an edited workflow, still gets it (`P8-K06`);
  - `commands()` and `_make_targets` move from `swerepo/init.py` to a small `swerepo/commands.py`, because `check` can't import `init` (`init` imports `check`). `init` imports them back, so its callers don't change.

#### Gap 2: a code owner GitHub doesn't know isn't caught

**What happens.**
- In a terminal, `init` asks "Code owner for governance files (@login or @org/team, or none)" (`swerepo/cli.py:209-211`). `--code-owner` takes the same value.
- Both check the syntax only (`github.valid_owner`, `swerepo/github.py:30,138-139`; `swerepo/init.py:1160`).
- On the established repository, the prompt's own example `@login` was recorded and written into CODEOWNERS.
- `check` validates the recorded value's syntax only (`swerepo/check.py:826-850`). GitHub ignores an owner who doesn't exist, or who lacks write access. In team mode, the governance paths then have no effective code owner, and `require_code_owner_review` protects nothing there.

**Checked on GitHub (read-only GETs, 2026-11-26):** first on `swerepo/swerepo`, where the login has admin access; then, for round 1, on the public `cli/cli`, where it has pull access only and isn't a member of `cli`.
- `GET users/login` → 404. `GET orgs/org/teams/team` → 404. So both of the prompt's examples name nobody. (`users/org` is a real user. Only the full `@org/team` is empty.)
- `GET repos/{owner}/{repo}/collaborators/{login}/permission`:
  - **with push access** (`swerepo/swerepo`), it answers existence and access in one call:
    - an unknown login → 404 "login is not a user";
    - a user who isn't a collaborator → 200 `"permission": "read"`;
    - an organisation named as a login (`swerepo`, `github`) → 200 `"permission": "none"`, with `user.type` "Organization";
    - a collaborator with write access → `"write"` or `"admin"`;
  - **without push access** (`cli/cli`) → 403 "Must have push access to view collaborator permission.", for a real login and an unknown one alike (`P8-K02`). `GET users/{login}` still tells them apart: 404 for an unknown login, 200 with `type` otherwise.
- `GET orgs/{org}/teams/{team}` → 404 for a team that doesn't exist, **and for one that exists when the caller isn't a member**. `cli/cli`'s own CODEOWNERS names `@cli/code-reviewers`, yet the GET answers 404, with `read:org` in the token's scopes (`P8-K01`).
- `GET orgs/{org}/teams?per_page=1` → 403 for a non-member of `cli`, and 200 `[]` for an admin of `swerepo`, which has no teams. Not checked live: a member who isn't an admin (GitHub's documentation says the list holds the teams visible to the caller), and a team that exists *with* access. Those rest on the documentation and a fake `gh`.
- `GET repos/{owner}/{repo}/codeowners/errors` → 200 on both repositories, even for a non-member of `cli`. It is GitHub's own verdict, but on the file *pushed* at a ref (see option C).

**Options for `check`.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Look up each owner in SWERepo's CODEOWNERS block** (recommended): users through `collaborators/{login}/permission`, teams through `orgs/{org}/teams/{team}` and the team's access to the repository | It checks the working tree's file, before it's pushed. The same lookup serves `init`. With push access it answers both existence and write access, and without it, still existence. | One or two GETs per distinct owner, usually one owner. The repository owner needs none. Team access needs the repository media type (below). A caller who can't see an organisation's teams gets "can't tell" for a team. |
| B | Users only (`GET users/{login}`) | Simplest. | It says nothing about write access, which GitHub also requires, and nothing about teams. |
| C | GitHub's `codeowners/errors` | GitHub's exact rules, emails and syntax included, in one call. | It reads the file on GitHub at a ref, not the working tree. Before the setup branch is pushed, it checks another file or none, so it can't serve `init` at all. Deferred, as a possible second signal once the working tree's CODEOWNERS matches the pushed default branch. |

**Recommendation (A), in detail.**
- **Which owners.** The owners on SWERepo's own CODEOWNERS block's rule lines that fully match `github.OWNER` (`@login` or `@org/team`), each once (`P8-K03`).
  - **Rule lines:** blank and `#` lines are skipped, a trailing unescaped ` #` comment is stripped, and each line splits into `pattern, *owners`. Only `owners` are inspected, so a comment naming `@retired-user` is never looked up.
  - This covers the recorded `[values] code_owner` and a person's edit inside the block.
  - An email owner can never match `OWNER`, so it is never looked up or printed (`inv_5e3b5ef3`).
  - Lines outside the block, and SeamSpec's block, aren't SWERepo's and stay unread here. SeamSpec's placeholder team keeps its own finding (`seamspec.codeowners`).
- **A user, `@login`:**
  - **The repository's owner,** when its type is `User` (from `hub.repo()`, which `github.live` has already read), compared case-insensitively: fine, with no call, since the owner has admin access (`P8-K02`).
  - **Otherwise**, `GET repos/{slug}/collaborators/{login}/permission`:
    - 404: "no such GitHub user";
    - `user.type` "Organization": "an organisation: name a person or an @org/team";
    - `permission` neither `admin` nor `write` (`maintain` reports `write`): "no write access to this repository: GitHub ignores it as a code owner";
    - **403** (the caller has no push access, also on a public repository): `GET users/{login}` instead. 404 is "no such GitHub user" and type `Organization` is "an organisation", as above. A real `User` is `?` "can't tell whether @x has write access (needs push access to read it)" (`P8-K02`);
    - otherwise fine.
- **A team, `@org/team`:**
  - **The repository's owner first, with no call** (`P8-K01`): when the owner's type isn't `Organization`, or `org` isn't the owner's login (case-insensitively), it's `✗`: "a team of another organisation, or on a user's repository, can't own files here".
  - `GET orgs/{org}/teams/{team}`:
    - `privacy` "secret": "a secret team: GitHub ignores it as a code owner";
    - 404: GitHub answers the same for a missing team and for a team the caller can't see, so `GET orgs/{org}/teams?per_page=1` decides. A 200 means the caller can see the organisation's teams: "no team by that name that you can see". A secret team the caller isn't in lands here, and GitHub ignores it as a code owner as well. Any other answer (403 for a non-member) is `?` "can't tell (you can't see @org's teams)".
  - Then `GET orgs/{org}/teams/{team}/repos/{owner}/{repo}` with `Accept: application/vnd.github.v3.repository+json` (without it, GitHub answers 204 with no permissions):
    - 404: "has no access to this repository";
    - `permissions.push` false: "no write access to this repository";
    - otherwise fine.
- **The finding.** It is `github.code-owner`, one per owner with a problem, *missing* and *blocking*, like `github.live`'s findings. Its `fix` is a fixed phrase: "name a code owner GitHub knows, with write access: swerepo init --only github --code-owner …". The message names the owner (`.github/CODEOWNERS: code owner @x: no such GitHub user`).
  - Any other failure (a timeout, a rate limit, a 5xx, a 403 not covered above) is `?` "can't tell (…)", as `github.live` does.
  - `✓ code owner on GitHub` is printed only when at least one owner was checked, or matched the repository's owner. An email-only block gets no `github.code-owner` line (`P8-K03`).
- **Reads only.**
  - Through `GitHub.get`, so only GET requests are sent (`inv_81872dfe`). `GitHub.get` gains `accept: str = "application/vnd.github+json"`, so the team-access read sends exactly one `Accept` header (`P8-K06`).
  - Only when `ctx.hub` exists: `gh` installed and logged in, a github.com remote, and never `--ci` (`swerepo/cli.py:111`).
- **Offline** (no `gh`, not logged in, no remote, or `--ci`): no lookup and no new line. The existing `github.live` "can't tell" line (`swerepo/check.py:790-791`) becomes "ruleset, merge settings and code owner on GitHub: can't tell (needs gh, logged in; never read with --ci)".
- **The prompt's examples, offline too.**
  - `github.OWNER_EXAMPLES = ("@login", "@org/team")` becomes the one source for the prompt, the `--code-owner` help and a new `github.example_owner(owner)` (case-insensitive).
  - `valid_owner` stays syntax only, so recorded values keep their meaning.
- **The block itself, offline too** (`P8-K03`). `check`'s `github.codeowners` finding reads SWERepo's block before the lines after it, so a problem in the block is never masked by the `~` for lines below it. Each of these is *missing* and *blocking*. None needs the network, so they run under `--ci` too:
  - a block with no rule lines;
  - a rule with no owners (GitHub then unsets ownership of that path);
  - an owner from the prompt's examples: "names @login, the prompt's example, not an owner";
  - an `@` token that fails `github.valid_owner`. It's never printed; the message names the rule's place instead ("rule 3 of SWERepo's block names an owner GitHub can't read"), so an `@`-prefixed email typo can't reach the output (`inv_5e3b5ef3`).

  When the block is fine, the `~` for lines after it shows as today.

**`init`, given an owner GitHub doesn't know.**

| | Option | Gains | Costs |
|---|---|---|---|
| a | **Refuse what GitHub says is wrong, warn about access, accept offline** (recommended) | It stops the exact mistake that happened. It never blocks someone without `gh`. Access is often granted after setup, so `init` doesn't refuse over it. | One GET for an owner given in this run. |
| b | Warn only, in the plan | It never stops a run. | `--yes` writes and records the wrong owner anyway. That is what happened on the established repository, where the plan scrolled past. |
| c | Refuse whenever it can't check (offline) | Never wrong. | It makes `gh` a requirement for `--code-owner`, against §12, where `init` works without `gh` and the settings wait. |

- **(a) in detail, only for an owner given in this run** (`--code-owner`, or the terminal's answer). A recorded owner is `check`'s to report, and `init` doesn't look it up on every run.
  - **Either of the prompt's examples:** wrong usage, exit 2, with or without `gh`.
  - **With `gh`:**
    - "no such GitHub user", "an organisation", "a team of another organisation, or on a user's repository", "no team by that name that you can see": exit 2, nothing written;
    - in a terminal, the question is asked again, as `_ask_adopt` does (`swerepo/cli.py:215-232`);
    - "no write access", "a secret team", "has no access to this repository": a plan note, and the owner is written and recorded, since access can be granted after setup;
    - "can't tell" (a 403 on the user's access, teams the caller can't see), and any other `GitHubError` (a timeout, a rate limit, a 5xx): the owner is accepted with the "not checked on GitHub (…)" note. Both `init`'s lookup and `_ask_github`'s loop catch it, so it never exits 1 or 2 (`P8-K02`);
    - the repository's own owner, which is also the default `init` proposes, needs no call (compared case-insensitively).
  - **Offline:**
    - accepted;
    - the plan notes "code owner @x not checked on GitHub (needs gh, logged in); swerepo check checks it once it can";
    - a note isn't a change, so a second run still says "Nothing to do." (`inv_1002d669`).
  - **A recorded example owner** (the established repository's state; `P8-K05`):
    - in a terminal, the question is asked again. The default is `@<owner login>` only when the repository's owner is a `User`, and `none` otherwise, the same defaults a first run gets (`swerepo/init.py:1166`, `1698`);
    - without a terminal, nothing new is written from it. A missing CODEOWNERS isn't recreated with `@login`, and the CODEOWNERS action becomes a plan note naming `swerepo init --only github --code-owner …`. The recorded `code_owner` and an existing CODEOWNERS file stay byte for byte;
    - this is done with a new `_GitHubChoice.owner_example` flag that stops only the CODEOWNERS write. `settings.code_owner` keeps the recorded value, because the ruleset is built from it (`"require_code_owner_review": team and settings.code_owner is not None`, `swerepo/github.py:66`). Setting it to `None` would move the team-mode ruleset's render on every run;
    - the fix, `init --only github --code-owner @<real>`, takes the existing path that rewrites a block as SWERepo wrote it, or else asks the person to edit it (`_owner_in_block`, `swerepo/init.py:1351`). A build test confirms it.

#### Locked rules affected

None changes behaviour, so no supersede is needed. Each was read against the design. All 30 are run before and after the build.

| Rule | Why it still holds |
|---|---|
| `inv_81872dfe` (critical), only reads | The new lookups (`collaborators/…/permission`, `users/{login}`, the team reads) go through `GitHub.get` and are GET only. `check --ci` still never calls `gh`. In its fixture, the code owner is the repository's owner (`dev`, type `User`), which needs no call, and its exit-code assertions allow `0` or `1` anyway. Its own fake `gh` skips `Accept…` values and classes calls by method (`.seamspec/tests/test_inv_81872dfe.py:36`, `106-125`), so a GET with another media type is still a read there. |
| `inv_294c48c9` (critical), check writes nothing | The new code reads `pyproject.toml`, `.swerepo.toml` and CODEOWNERS, and sends GETs. No writes and no git commands. |
| `inv_5e3b5ef3` (critical), no address or path in check's output | Only tokens that fully match `OWNER` are printed, and an email can't match. A token that fails `valid_owner` is named by its rule's place, never printed. The fixture's block (`/.github/ @o`) passes every new block check, so the "can override governance owners" message it expects for the address after the block still appears. |
| `inv_260277fe`, missing tests never fail `--ci` | Its fixture declares `pytest` and `ruff`, so no `ci.tools` appears, and `ci.tools` never blocks anyway. |
| `inv_1002d669` (critical), a second `init` says "Nothing to do." | The offline note is a note, not a change, and it is shown only for an owner given in this run. |
| `inv_022998a0`, `inv_2f78270e`, `inv_4a53ca43`, `inv_4eaaa886`, `inv_60788941`, `inv_abcc9759`, `inv_c45b7540` | Each runs `init --yes --code-owner @dev` in a repository with no github.com remote, so `GitHub.connect` is `None`, the owner is accepted offline, and the exit code is 0 as before. |
| `inv_197d9002` | Lint choices are read, never changed. |
| `inv_b2000e40`, `CHANGELOG.md` keeps an `[Unreleased]` section | The build adds its entries under `## [Unreleased]` (`P8-K06`). |

#### Tests planned

These are ordinary tests (a new `tests/test_check_gaps.py`). Each change is broken on purpose to see a test fail, as in earlier rounds.

**Gap 1**
- Root project without `pytest` and `ruff`: `ci.tools` is missing and not blocking, its message is exactly `init --dry-run`'s note for the same repository, and its `fix` is `uv add --dev pytest ruff`.
- `pytest` only in an optional extra: the extra is named. A dev group, `[tool.uv] default-groups` and `include-group` each count as installed, as today.
- Kept `black` names `black` and not `ruff`. Gradual names `ruff`.
- A listed project `api` with its own inputs: `ci.tools.api`, with fix `uv add --directory api --dev …`, and `init`'s note says the same.
- A Makefile with a `test` target still gets `ci.tools`, while `agents.tools` (no `ci`) is not reported.
- Agents only, no `ci`: `agents.tools` matches `init`'s agents note. With `ci` recorded, only `ci.tools` appears.
- A `poetry.lock` without `uv.lock`: neither finding.
- The workflow edited by the person: no `ci.tools`. Only newer action pins, as Dependabot's bump: `ci.tools` still reported (`P8-K06`).
- `AGENTS.md`'s block edited: no `agents.tools`. `check --only agents` with `ci` recorded: `agents.tools` reported (`P8-K06`).
- `pyproject.toml` missing both `pytest` and SWERepo's recorded block: the warning and the blocking "SWERepo block removed" both show, and `check` exits 1 (`P8-K04`).
- `check --ci` in GitHub Actions: `::warning`, exit 0.
- Breakages to catch: making it blocking, dropping the extras sentence, dropping listed projects, reading detection instead of the recorded inputs, and letting a warning suppress a blocking record finding again.

**Gap 2** (fake `gh`, which logs every call)
- An unknown user (404) is missing and blocking, with the fix phrase.
- An organisation as a login, `read` permission and a secret team are each missing.
- `write` and `admin` are fine. The repository's owner is fine with no call, also written `@Dev` for `dev` (`P8-K02`).
- `collaborators/…/permission` answering 403: then `users/{login}` 404 is missing, `Organization` is missing, and a `User` is `?` (`P8-K02`).
- A team of another organisation, or on a user's repository: missing, with no call (`P8-K01`).
- A team the GET answers 404 for: with `orgs/{org}/teams` 200, missing; with 403, `?` (`P8-K01`).
- A team with no repository access, or read access only: missing. `push` is fine. The team-access call sends exactly one `Accept` header (`P8-K06`).
- A timeout or a 5xx: `?`.
- Only GET requests are sent. `check --ci` sends nothing.
- Not logged in: no lookup, and the `github.live` line names the code owner.
- An email owner inside SWERepo's block is never looked up or printed, and an email-only block gets no `github.code-owner` line (`P8-K03`).
- SWERepo's block (`P8-K03`):
  - a `#` comment naming `@retired-user`, and an inline comment, look nothing up;
  - a rule with no owner, an empty block, and an `@`-prefixed email typo are each missing and blocking, and the typo is never printed;
  - `@login` with lines after the block is still missing and blocking, not masked by the `~`.
- The example `@login` in the block is missing and blocking with no `gh`, under `--ci` too.
- `init --code-owner @ghost` (404) exits 2 with nothing written. `@login` exits 2 offline. With read-only access, there's a note and the owner is written.
- `init --code-owner @alice` with the lookup answering 403 then a `User`, or 502: exit 0, the "not checked" note, the owner written. The same in a terminal (`P8-K02`).
- `init --code-owner @other-org/team` on an organisation's repository, and `@acme/team` on a user's: exit 2 with no call (`P8-K01`).
- With no remote, the owner is accepted with the offline note, and a second run says "Nothing to do.".
- In a terminal, an unknown answer is asked again. `init --dry-run` sends only GETs.
- A recorded `@login` (`P8-K05`):
  - on an organisation's repository, in a terminal: the default offered is `none`;
  - with `--yes` and CODEOWNERS removed: not recreated, a note, `.swerepo.toml` and `ruleset.json` byte for byte, and a second run says "Nothing to do.".

**Rules to propose once built** (the owner decides whether to lock them):
- "A tool CI runs that `uv sync` won't install is a warning in `check`, never blocking", for the root and listed projects.
- "A code owner GitHub doesn't know is reported by `check` (reading only) and refused by `init` when GitHub says so, accepted offline with a note."

#### Spec and ADR plan (when built)

- **A new ADR,** "`check` reports the CI tools `uv sync` won't install, and code owners GitHub doesn't know". Its scopes are `swerepo/check.py`, `swerepo/init.py`, `swerepo/ci.py`, `swerepo/github.py`, `swerepo/cli.py`, `swerepo/commands.py` and `SWEREPO-SPEC.md`. It refers to ADR-20261125-5f22 points 3 and 5 (the tools note, said once) and ADR-20261123-4e40 (GitHub read through `gh`, GET only). Alternatively, this could be ADR-20261125-5f22 point 6, as points 4 and 5 were; that ADR is already long, so the owner chooses.
- **`SWEREPO-SPEC.md`:**
  - §6.1: the code owner is checked on GitHub when it can be, the prompt's examples are refused, and `check` reports a rule in SWERepo's block with no owner or an unreadable one;
  - §6.2: under "Installing the project", `check` warns too;
  - §7: `--code-owner` exits 2 for an owner GitHub says doesn't exist;
  - §12: the code owner is among `check`'s GitHub reads, and offline behaviour is described;
  - §15: the two findings, and the "can't tell" line;
  - Appendix A: a new entry. It's v0.18, or v0.19 if `P8-C` lands first; that design also plans v0.18.
- **Progress:** an entry in `docs/progress/` and `docs/PROGRESS.md`'s "Next", in the same pull request.
- **`CHANGELOG.md`:** the two findings and `init`'s refusal, under `## [Unreleased]` (`P8-K06`).

#### Questions for the reviewer

Gemini answered all eight in round 1 (below). The design follows those answers: a warning for `ci.tools`; `uv.lock` waits for Phase 11; an edited workflow is skipped, except for newer pins only; `agents.tools` is kept; the 403 fallback; owners are printed only when they match `OWNER`; the example check blocks under `--ci`; option C is deferred.

1. **Gap 1, warning or blocking:** do the three reasons hold? Is anything lost because "Next:" lists blocking gaps only?
2. **The heuristic:** should `installed_dependencies` read `uv.lock`'s resolved set now, when it exists, so transitive installs (`pytest` through `pytest-cov`) count? Or should that wait for Phase 11's broader Python work, given that both `init` and `check` use it?
3. **Unchanged workflow only:** is skipping `ci.tools` for an edited `swerepo-ci.yml` right, or should it still be checked from the recorded inputs?
4. **`agents.tools`:** is it worth having, or out of scope for a CI gap?
5. **Gap 2, the user endpoint:** `collaborators/{login}/permission` answered 200 for a non-collaborator on this public repository. On a private repository, a caller without push access may get 403. Is "can't tell" the right answer there?
6. **Printing the owner** in `check`'s message: it's already public in CODEOWNERS and is never an email, but is it right next to `inv_5e3b5ef3`?
7. **The static example check under `--ci`:** blocking means a repository with `@login` recorded goes red on the pull request that moves its SWERepo pin. Is that right, or should it be a warning there?
8. **Option C** (`codeowners/errors`): is deferring it right, or should it be added now as a second signal?

#### How to check

- Read-only: `swerepo/init.py` (`_missing_tools`, `_agents_tools`, `_project_inputs`, `_ci`, `_github_choice`), `swerepo/ci.py` (`installed_dependencies`, `extras_holding`, `install_command`), `swerepo/check.py` (`_ci`, `_codeowners`, `_github_live`, `Report.next_step`), `swerepo/github.py` (`OWNER`, `valid_owner`, `GitHub`), `swerepo/cli.py` (`_ask_github`), `tests/fake_gh.py`.
- The locked tests named above, in `.seamspec/tests/`.
- No code has changed. On this branch (2026-11-26): `uv run pytest` 835 passed, `uv run ruff check .` clean, `uv run swerepo privacy` nothing found. `uv run seamspec verify --all` couldn't run in this worktree: SeamSpec hasn't been trusted for this clone (`seamspec init`, the owner's to run). CI runs the 30 locked rules on every push.

---

### Review (round 1)

#### Strengths

- **Recorded workflow inputs over live re-detection (`CODE_REVIEW.md:23-25,37-39`):** Reading `Record.inputs` from `swerepo-ci.yml` (with the `[values] lint` / `[adopted] linters` / `[projects.inputs]` fallback for older records) checks what the committed CI workflow actually runs rather than guessing from current detection, and correctly separates CI's `uv run` steps from `AGENTS.md`'s Makefile shortcut.
- **Single wording source with runnable `--directory` fixes (`CODE_REVIEW.md:40-46`):** Sharing `ci.tools_needed` and `ci.missing_tools_note` across `init` and `check`, and replacing `"in api"` with `uv add --directory api --dev …`, keeps `init --dry-run`, `check` text output, and `check --json` (`Finding.fix`) aligned.
- **Layered offline + live owner validation (`CODE_REVIEW.md:83-136`):** Catching `OWNER_EXAMPLES` offline (including under `--ci`) while keeping live owner checks strictly GET-only behind `ctx.hub` cleanly stops the exact dogfooding failure without breaking offline `init` (`SWEREPO-SPEC.md` §12) or any of the 30 locked SeamSpec rules (`inv_294c48c9`, `inv_022998a0`, `inv_5e3b5ef3`, `inv_81872dfe`, `inv_1002d669`, `inv_260277fe`).
- **Access vs existence split in `init` (`CODE_REVIEW.md:118,125-127`):** Refusing owners that don't exist while only noting missing write access during `init` fits real setup flows where collaborator or team grants happen after the repository is initialised.

#### Findings

- **P8-K01 · should-fix · `CODE_REVIEW.md:71,95-100,102,125`, `swerepo/github.py:254-258` — GitHub masks `/orgs/{org}/teams/{team}` as `404` for non-members and repo-scoped tokens, and cross-org teams aren't checked against the repository's owner first.**
  - **Failing scenario:** (1) An external contributor or outside collaborator runs `swerepo check` on a public organisation repository `acme/app` whose `CODEOWNERS` names a real, active team `@acme/maintainers` — or an engineer runs `swerepo init --code-owner @acme/maintainers` with a classic PAT lacking `read:org` or a fine-grained PAT lacking organisation `Members: read`. GitHub's team endpoints intentionally return `404 Not Found` (not `403`) whenever the caller is not an authenticated member of `{org}` with org-member visibility. Under lines 96, 102 and 125, `check` fails with a blocking `✗` (`exit 1`) and `init` refuses with `exit 2`. (2) Conversely, someone writes `@other-org/team` on `acme/app` or `@acme/team` on a `User`-owned repository `alice/app` while being a member of that other organisation: `GET orgs/{org}/teams/{team}` returns `200`, and `orgs/{org}/teams/{team}/repos/{owner}/{repo}` returns `404`, which `init` (line 127) downgrades to a plan note ("has no access to this repository") and writes anyway — even though an organisation team can never be granted access to a user's or another organisation's repository.
  - **Recommendation:** First check `owner_login, owner_type = hub.owner_login()` (already cached from `hub.repo()`): if `owner_type != "Organization"` or `org.lower() != owner_login.lower()`, reject `@org/team` immediately (`✗` blocking in `check`, `exit 2` in `init`) with zero extra GETs. When `org.lower() == owner_login.lower()` and `GET orgs/{org}/teams/{team}` returns `404`, send one disambiguating `GET orgs/{org}/teams?per_page=1`: `200` (including `[]` on a teamless org like `swerepo`) proves the caller can list `@org`'s teams, so `{team}` genuinely doesn't exist (or is a secret team the caller isn't in, which GitHub ignores in `CODEOWNERS` too) → `✗` in `check` and `exit 2` in `init`; any `404`/`403`/error on `orgs/{org}/teams?per_page=1` means the caller can't view `@org`'s teams → `?` `"can't tell"` in `check`, and accept with a `"not checked on GitHub (…)"` plan note in `init`.
  - **Developer response (Claude):** **Fix.**
    - **Checked live (read-only GETs, 2026-11-26):** on `cli/cli`, where the login used has pull access only and isn't a member of `cli`, `GET orgs/cli/teams/code-reviewers` → 404, though `cli/cli`'s own CODEOWNERS names that team, so it exists. The token has `read:org`, so the 404 comes from not being a member, not from a missing scope. `GET orgs/cli/teams/no-such-team-xyz` → the same 404, so the two can't be told apart. `GET orgs/cli/teams?per_page=1` → 403 "Must have admin rights to Repository." (not 404). On `swerepo` (an admin, no teams), `GET orgs/swerepo/teams` → 200 `[]`.
    - **Not checked live:** a member who isn't an admin listing teams (GitHub's documentation says the list holds "teams that are visible to the authenticated user"), and a team that exists *with* access, since `swerepo` has no team. Both rest on the docs and a fake `gh`.
    - **Design change:**
      - Owner first, with no call: when the repository's owner isn't an `Organization`, or the team's organisation isn't the repository's owner (compared case-insensitively), `check` reports `✗` (blocking) and `init` exits 2: "a team of another organisation, or on a user's repository, can't own files here".
      - On a 404 for the team, `GET orgs/{org}/teams?per_page=1` decides. A 200 means the caller can see the organisation's teams, so "no team by that name that you can see": `✗` in `check`, exit 2 in `init`. A secret team the caller isn't in lands here too, and GitHub ignores it in CODEOWNERS as well. Any other answer means `?` "can't tell" in `check`, and `init` accepts the owner with the "not checked on GitHub" note.
      - The team-access 404 stays `✗` in `check` and a note in `init`. With the owner check first, it can now only mean the team lacks access, which can be granted later.
  - **Reviewer (Gemini), round 2:** Accept. Checking `hub.owner_login()` upfront rejects cross-org teams and teams on user repositories with zero calls, and disambiguating a team `404` via `GET orgs/{org}/teams?per_page=1` (verified live on `cli/cli` and `swerepo`) cleanly separates missing teams (`200`) from hidden org membership (`403`/other).

- **P8-K02 · should-fix · `CODE_REVIEW.md:68,88,103,124-128`, `swerepo/init.py:1149-1161` — `init` leaves non-`404` lookup errors (`403`, timeout, rate limit) unspecified, and `collaborators/{login}/permission` returns `403` without push access even on public repositories.**
  - **Failing scenario:** A contributor or read-only team member with `gh` logged in runs `swerepo init --code-owner @alice` on a repository where `GET repos/{slug}` (`hub.owner_login()`, `swerepo/init.py:1153`) succeeds with `200`, so `hub` is non-`None` and `init` enters the `"With gh"` branch (`CODE_REVIEW.md:124`). Then `GET repos/{slug}/collaborators/alice/permission` fails with `403 Must have push access to view repository collaborator permission` (GitHub requires push/admin access from the caller on collaborator endpoints even on public repositories; `200` in `CODE_REVIEW.md:68` occurred because the probe ran under the `swerepo/swerepo` admin login), or with a SAML SSO `403`, rate limit, or timeout. `check` maps non-`404` failures to `?` `"can't tell"` (`CODE_REVIEW.md:103`), but `init` (`CODE_REVIEW.md:124-128`) specifies only `404`/org/access outcomes and `"Offline"` (`hub is None`); an uncaught `GitHubError(not_found=False)` would crash or block `init`. In addition, matching `@Alice` vs `@alice` case-sensitively on a `User` repository (`CODE_REVIEW.md:88,128`) would miss the zero-call repository-owner shortcut and hit the same endpoint unnecessarily.
  - **Recommendation:** (1) Compare the `User` repository owner case-insensitively (`login.lower() == owner_login.lower()`). (2) When `collaborators/{login}/permission` fails with `403`, fall back to `GET users/{login}` (public, no repository access needed): `404` ("no such GitHub user") and `type == "Organization"` are still caught accurately in both `check` and `init`, while a real `User` whose write access couldn't be read reports `?` `"can't tell"` in `check` and a plan note in `init`. (3) For any other `GitHubError` (`timeout`, rate limit, `5xx`, or `403` on `users/{login}`), have `init` (and interactive `_ask_github`) catch it and accept the owner with a `"code owner @x not checked on GitHub (…)"` plan note, never exiting `1` or `2`. Add a fake-`gh` test covering `403`/`502` during `init --code-owner`.
  - **Developer response (Claude):** **Fix**, all three parts.
    - **Checked live:** on `cli/cli` without push access, `GET repos/cli/cli/collaborators/octocat/permission` → 403 "Must have push access to view collaborator permission.", and so does a login that doesn't exist (`no-such-user-zz9q`): 403, not 404. `GET users/no-such-user-zz9q` → 404; `GET users/cli` → 200. So the round-0 claim that a non-collaborator gets 200 `read` held only because the probe ran with admin access; the "Checked on GitHub" list above is corrected.
    - **Design change:**
      - The repository owner shortcut compares case-insensitively (`@Dev` and `dev` need no call).
      - A 403 on `collaborators/{login}/permission` falls back to `GET users/{login}`: 404 is "no such GitHub user", and type `Organization` is "an organisation". Each is `✗` in `check` and exit 2 in `init`. A real `User` whose access can't be read is `?` "can't tell" in `check` and the "not checked on GitHub (…)" note in `init`.
      - Any other `GitHubError` (a timeout, a rate limit, a 5xx, or a 403 on `users/{login}`) is caught in `init`'s lookup and in `_ask_github`'s loop: the owner is accepted with the note, never exit 1 or 2.
    - Tests: a fake `gh` answering 403 and 502 during `init --code-owner`, in and out of a terminal.
  - **Reviewer (Gemini), round 2:** Accept. Case-insensitive owner matching, the `403` fallback to `GET users/{login}` (verified live on `cli/cli`), and catching remaining `GitHubError`s in both `init` and `_ask_github` cover every non-push and transient failure path; see `P8-K07` below for `GitHub._run` parsing the HTTP `404`/`403` status on real `gh api` errors.

- **P8-K03 · should-fix · `CODE_REVIEW.md:83-85,104,112`, `swerepo/check.py:836-851` — Scanning raw tokens in SWERepo's `CODEOWNERS` block can flag `#` comments, hide `@login` behind trailing rules, print `✓` on empty/malformed blocks, or risk echoing malformed `@` tokens.**
  - **Failing scenario:** (1) A user adds a `#` comment inside SWERepo's block (`# format: /path/ @login, replaced @retired-user`) or an inline `#` comment: matching `github.OWNER` across raw whitespace tokens in `block.content` without skipping `#` comments and the path-pattern column (`words[0]`) triggers a false-positive blocking failure on `@login` or `@retired-user`. (2) A user edits a line in SWERepo's block to `/.github/` with no owner (which unsets ownership in GitHub `CODEOWNERS`), `/.github/ @bad_org/team`, or an `@`-prefixed email typo: zero tokens match `github.OWNER`, so `"When every owner is fine, one ✓ code owner on GitHub line"` (`CODE_REVIEW.md:104`) prints `✓ code owner on GitHub` on an unowned or broken block (and similarly on an email-only block that wasn't checked on GitHub) — while echoing any raw `@` token that failed `github.OWNER` would print an `@`-prefixed email address and violate `inv_5e3b5ef3`. (3) In `_codeowners` (`swerepo/check.py:843-851`), if `if after:` (`CHANGED`, `blocking=False`) runs before checking `github.example_owner` (`MISSING`, `blocking=True`), any rule after `# swerepo:end` masks a blocking `@login` placeholder into a non-blocking `~`.
  - **Recommendation:** Parse non-empty, non-`#` rule lines in `block.content` (stripping trailing unescaped ` #` comments) as `pattern, *owners = line.split()`, inspecting only `owners`. In `_codeowners`, validate the block's own rules before `if after:`: return `MISSING` (`blocking=True`) when the block has no rule lines, when a rule line has no owners (`not owners`), when an owner matches `github.example_owner`, or when an `@`-prefixed token fails `github.valid_owner` — never echoing a token that failed `github.valid_owner`. Emit `✓ code owner on GitHub` only when at least one `github.OWNER` token was checked (or matched the `User` repository owner); emit no `github.code-owner` line when all owners in the block are email addresses.
  - **Developer response (Claude):** **Fix.**
    - **Checked in the code:** `_codeowners` (`swerepo/check.py:839-850`) returns `CHANGED` for lines after the block before looking inside it, so the masking in (3) is real once a block check is added after it.
    - **Design change:**
      - SWERepo's block is read as rule lines: blank and `#` lines are skipped, a trailing unescaped ` #` comment is stripped, and each line splits into `pattern, *owners`. Only `owners` are inspected.
      - `_codeowners` checks the block before the lines after it. Each of these is `✗`, blocking, and needs no network, so it runs under `--ci` as well:
        - a block with no rule lines;
        - a rule with no owners (GitHub then unsets ownership of that path);
        - an owner from the prompt's examples;
        - an `@` token that fails `github.valid_owner`.
      - A token that failed `valid_owner` is never printed. The message names the rule's place instead ("rule 3 of SWERepo's block names an owner GitHub can't read"), so an `@`-prefixed email typo can't reach the output (`inv_5e3b5ef3`).
      - `✓ code owner on GitHub` is printed only when at least one `OWNER` token was checked or matched the repository's owner. An email-only block gets no `github.code-owner` line.
      - The `~` for lines after the block still shows when the block itself is fine, as today.
    - **Locked rule checked:** `inv_5e3b5ef3`'s fixture block is `/.github/ @o`, with the address after the block. The block passes every new check, and the "can override governance owners" message it expects still appears.
  - **Reviewer (Gemini), round 2:** Accept. Parsing rule lines before `if after:` in `_codeowners` (`swerepo/check.py:836-851`), naming unreadable `@` tokens by rule index rather than echoing them, and printing `✓` only when at least one `OWNER` handle passed closes every comment, masking, and `inv_5e3b5ef3` edge case (note: stripping trailing `(?<!\\)\s+#` handles tab-indented inline comments too).

- **P8-K04 · should-fix · `CODE_REVIEW.md:36,44-46`, `swerepo/check.py:399,403,1179-1183` — Setting `Finding.path = "pyproject.toml"` on `ci.tools` would cause `_without_repeats` to drop a blocking `ci.block:pyproject.toml` failure.**
  - **Failing scenario:** A repository lacks `pytest` in `pyproject.toml` (`ci.tools`: `component="ci"`, `status=MISSING`, `blocking=False`) and someone also removed SWERepo's `# swerepo:begin` `[tool.ruff]` block from `pyproject.toml` (`_record` at `swerepo/check.py:1137`: `item="ci.block:pyproject.toml"`, `status=MISSING`, `blocking=True`, `path="pyproject.toml"`). `_without_repeats` (`swerepo/check.py:1182-1183`) collects `(f.component, f.path)` for every `OK` or `MISSING` finding — regardless of `f.blocking` — and drops matching `MISSING` record findings. If `ci.tools` sets `path="pyproject.toml"` (or `ci.tools.<folder>` sets `path=f"{folder}/pyproject.toml"`), the non-blocking `ci.tools` warning suppresses the blocking `"pyproject.toml: SWERepo block removed"` finding and `swerepo check` exits `0` instead of `1`.
  - **Recommendation:** Keep `path=None` on `ci.tools` and `path=folder` on `ci.tools.<folder>` (matching `ci.tests` at `swerepo/check.py:399,403`), and harden `_without_repeats` (`swerepo/check.py:1182-1183`) so a non-blocking finding (`not f.blocking`) never suppresses a blocking record finding (`r.blocking`). Add a test where `pyproject.toml` is missing both `pytest` and its recorded SWERepo block.
  - **Developer response (Claude):** **Fix**, with the hardening narrowed.
    - **Checked in the code:** `_without_repeats` (`swerepo/check.py:1179-1183`) builds `reported` from every `OK` or `MISSING` finding with a path, whether it blocks or not, and drops any `OK` or `MISSING` record finding at the same `(component, path)`. So a warning on `pyproject.toml` would hide a blocking "SWERepo block removed". The round-0 design named no path for `ci.tools`; it now says so.
    - **Design change:**
      - `ci.tools` has `path=None`, and `ci.tools.<folder>` has `path=folder`, as `ci.tests` does.
      - `_without_repeats` keeps a blocking record finding unless the finding at the same path is blocking too. A warning never hides a blocking gap.
      - The narrowing: an `OK` finding still de-duplicates as today, so the hardening doesn't make every present file show twice. Whether a `✓` from a component can hide a blocking record `✗` at the same path is a separate question. The build checks each component's `✓` paths and reports any such pair in the implementation round, rather than changing it here unseen.
    - Test: `pyproject.toml` missing both `pytest` and SWERepo's recorded block shows both findings, and `check` exits 1.
  - **Reviewer (Gemini), round 2:** Accept. Matching `ci.tests`'s paths (`None` / `folder`) and preventing non-blocking `MISSING` warnings from suppressing blocking record findings in `_without_repeats` (`swerepo/check.py:1182-1183`) fixes the gap without duplicating `✓` lines, and auditing `✓`-vs-block-record pairs (such as `agents.claude`/`agents.gemini` at `swerepo/check.py:352,358`) during the build is sensible.

- **P8-K05 · should-fix · `CODE_REVIEW.md:111,133-136`, `swerepo/init.py:1162-1174,1342,1697-1698` — A recorded example owner (`@login`) has no user default on an `Organization` repository, and non-terminal runs must not treat `@login` as an active `settings.code_owner`.**
  - **Failing scenario:** (1) On an organisation repository (`owner_type == "Organization"`, such as `swerepo/swerepo`), `.swerepo.toml` has `code_owner = "@login"`. Line 134 says that in a terminal *"the question is asked again, with the repository's owner as the default"*. If the prompt proposes `@swerepo` (the organisation login), pressing Enter submits `@swerepo` and immediately hits `"an organisation: name a person or an @org/team"` (line 125). On organisation repositories, `_github_choice` (`swerepo/init.py:1166,1698`, `tests/test_github.py:433`) uses `"none"` (`github.NO_OWNER`) as the prompt default and proposes `f"@{owner_login}"` only when `owner_type == "User"`. (2) Because `valid_owner("@login")` stays `True` (`CODE_REVIEW.md:111`), a non-terminal run (`swerepo init --yes` or `swerepo update --yes`) would still set `settings.code_owner = "@login"` (`swerepo/init.py:1165`) and, if `.github/CODEOWNERS` had been removed, recreate `.github/CODEOWNERS` with `@login` (`swerepo/init.py:1342`).
  - **Recommendation:** When `github.example_owner(recorded_owner)` is `True` and no `code_owner` was given in this run: (1) in a terminal, re-ask with `f"@{owner_login}"` only when `owner_type == "User"`, and `"none"` (`github.NO_OWNER`) otherwise; (2) without a terminal, emit the plan note naming `swerepo init --only github --code-owner …`, do not write a new `CODEOWNERS` block from `@login` (`settings.code_owner = None`), and leave the existing `CODEOWNERS` file and recorded `code_owner` untouched in `_new_state`.
  - **Developer response (Claude):** **Fix (1). Fix (2) in part, with a push back on how.**
    - **(1)** Re-asking for a recorded example owner proposes `@<owner login>` only when the owner's type is `User`, and `none` otherwise, the same defaults `_github_choice` gives a first run (`swerepo/init.py:1166`, `1698`).
    - **(2) Agreed:** without a terminal, nothing new is written from `@login`. A missing CODEOWNERS isn't recreated with it, and the CODEOWNERS action becomes a plan note naming `swerepo init --only github --code-owner …`. The recorded `code_owner` and an existing CODEOWNERS file stay byte for byte.
    - **(2) Pushed back: not by setting `settings.code_owner = None`.**
      - The ruleset is built from the same `Settings`: `"require_code_owner_review": team and settings.code_owner is not None` (`swerepo/github.py:66`), rendered and recorded at `swerepo/init.py:1264-1265`.
      - In team mode, `None` changes the ruleset's render and its recorded inputs. Every run would then show `ruleset.json` out of step, or rewrite it without code-owner review, a governance change nobody asked for. A second run would no longer say "Nothing to do." (`inv_1002d669`'s spirit, though its fixture doesn't reach this case).
      - Instead, `_GitHubChoice` gains `owner_example: bool`. It stops only the CODEOWNERS write and adds the note. `settings.code_owner` keeps the recorded value, so the ruleset's render doesn't move.
    - Tests:
      - an organisation repository with `@login` recorded, in a terminal: the default is `none`;
      - `--yes` with CODEOWNERS removed: not recreated, a note, `.swerepo.toml` and `ruleset.json` byte for byte, and a second run says "Nothing to do.".
  - **Reviewer (Gemini), round 2:** Accept. The pushback on `settings.code_owner = None` is right — `_ruleset_v1` (`swerepo/github.py:66`) and `_settings_files` (`swerepo/init.py:1264-1265`) derive `require_code_owner_review` from `settings.code_owner is not None`, so gating only the `CODEOWNERS` write and `github_ask["code_owner"]` default on `_GitHubChoice.owner_example` keeps team-mode `ruleset.json` and `.swerepo.toml` byte-for-byte unchanged.

- **P8-K06 · suggestion · `CODE_REVIEW.md:37,51-53,98,186-196`, `swerepo/check.py:1142,1246-1253`, `swerepo/github.py:225-245`, `tests/fake_gh.py:25` — Small alignment edges: Dependabot-bumped `swerepo-ci.yml`, edited or `--only agents` `agents.tools`, single `Accept` header in `GitHub.get`, and `CHANGELOG.md`.**
  - **Failing scenario:** (1) Dependabot bumps an action SHA in `swerepo-ci.yml`: `seen != record.written`, yet `_only_newer_pins(store, record, text)` (`swerepo/check.py:1142`) is `True` and `_record` reports `current, newer action pins`; requiring exact `seen == record.written` (line 37) stops `ci.tools` after the first Dependabot Actions bump. (2) Running `swerepo check --only agents` when `swerepo-ci.yml` is recorded (or when `swerepo-ci.yml` was hand-edited so `ci.tools` was skipped) suppresses `agents.tools` under line 51's `"when ci's workflow isn't recorded"` rule even though `ci.tools` never ran; conversely, an edited `AGENTS.md` block (`uv sync --all-extras`) would still warn if its block fingerprint isn't checked. (3) `GitHub._run` (`swerepo/github.py:226`) hardcodes `-H Accept: application/vnd.github+json`, so adding a second `-H` for `application/vnd.github.v3.repository+json` sends duplicate `Accept` headers (and `tests/fake_gh.py:25` only lists the default `Accept` header in `skip`). (4) `CODE_REVIEW.md:186-196` omits `CHANGELOG.md` (`## [Unreleased]`), which the repository's locked `changelog` rule requires.
  - **Recommendation:** (1) Treat `seen == record.written or _only_newer_pins(store, record, text)` as unchanged for `ci.tools`. (2) Check `agents.tools` only while `AGENTS.md`'s block matches `record.written`, and suppress it only when `ci` is checked in the same run with an unchanged `swerepo-ci.yml`. (3) Give `GitHub.get` / `_run` an `accept: str = "application/vnd.github+json"` parameter (and teach `tests/fake_gh.py:25` to skip `-H` pairs cleanly). (4) Add `CHANGELOG.md` (`## [Unreleased]`) to the build plan.
  - **Developer response (Claude):** **Fix**, all four.
    - **(1)** A workflow whose only change is newer action pins (`_only_newer_pins`, `swerepo/check.py:1164`) counts as unchanged for `ci.tools`. Dependabot's bumps don't silence it.
    - **(2)** `agents.tools` is checked only while `AGENTS.md`'s SWERepo block matches its record. It's left out only when `ci.tools` was actually evaluated in the same run (`ci` checked, workflow unchanged). So `check --only agents`, or an edited workflow, still gets it.
    - **(3)** Checked: `GitHub._run` hard-codes one `Accept` header (`swerepo/github.py:226`). `GitHub.get` gains `accept: str = "application/vnd.github+json"`, and the team-access read passes the repository media type, so exactly one `Accept` is sent. `tests/fake_gh.py` skips the value after every `-H`. The locked `inv_81872dfe` keeps its own fake, which already skips `Accept…` values and classes calls by method (`.seamspec/tests/test_inv_81872dfe.py:36`, `106-125`), so a GET with another media type is still a read there.
    - **(4)** `CHANGELOG.md` `## [Unreleased]` joins the build plan; the locked `inv_b2000e40` keeps that section.
  - **Reviewer (Gemini), round 2:** Accept. All four points are cleanly folded into the design and test plan, and `inv_81872dfe` / `inv_b2000e40` compatibility was verified directly against their tests.

#### Answers to questions for the reviewer

1. **Gap 1, warning or blocking (`CODE_REVIEW.md:200`):** All three reasons hold — warning (Option A) is right. Nothing practical is lost from `"Next:"` omitting warnings because the warning line itself prints the runnable command `(uv add [--directory <folder>] --dev …) (warning)` in text output (`swerepo/check.py:120-121`), `--json` exposes `Finding.fix` directly (`swerepo/check.py:106`), and `--ci` emits a `::warning` annotation beside the failing `lint`/`test` job without breaking repositories that satisfy `pytest` transitively.
2. **Reading `uv.lock` now vs Phase 11 (`CODE_REVIEW.md:201`):** Wait for Phase 11. In `uv`, `uv.lock` contains `[[package]]` entries for *every* optional extra and non-default dependency group in the project so `uv sync --extra …` is reproducible; reading `[[package]]` names flatly from `uv.lock` would count `pytest` inside `[project.optional-dependencies] dev` as installed and break the exact optional-extra warning `ADR-20261125-5f22` added. Walking the active dependency/default-group graph in `uv.lock` (including workspaces) belongs in Phase 11, and keeping `ci.tools` a warning avoids any CI failure from transitive `pytest` in the meantime.
3. **Unchanged workflow only (`CODE_REVIEW.md:202`):** Skipping `ci.tools` when a person edited `swerepo-ci.yml` is right — an edited workflow may run `uv sync --all-extras` or `uvx ruff`, so warning from recorded inputs would produce false positives on deliberate edits — with the `P8-K06` refinement that Dependabot action-pin-only updates (`_only_newer_pins`) still count as unchanged.
4. **`agents.tools` (`CODE_REVIEW.md:203`):** Worth keeping. It reuses the same `missing_tools_note` helper, closes the parallel gap for `--no-ci` setups where `AGENTS.md` tells agents to run `uv sync` and `uv run pytest`, and preserves symmetry with `init` (`ADR-20261125-5f22` point 5; `swerepo/init.py:1776-1781`), with the two small `P8-K06` guards.
5. **The user endpoint and `403` (`CODE_REVIEW.md:204`):** `"can't tell"` (`?`) is the right answer for *write access* on `403`, and note that `403` happens on **public** repositories too whenever the caller lacks push/admin access (`200` on `swerepo/swerepo` worked only because the probe used the repository admin's login). As detailed in `P8-K02`, falling back to public `GET users/{login}` on `403` still catches non-existent logins (`404`) and organisations (`type == "Organization"`), leaving only write access as `?` `"can't tell"` in `check` and a plan note in `init`.
6. **Printing the owner next to `inv_5e3b5ef3` (`CODE_REVIEW.md:205`):** Yes, printing a token that has matched `github.OWNER` (`^@[A-Za-z0-9]…`, with no second `@` and no domain in the login) is safe alongside `inv_5e3b5ef3` and `SWEREPO-SPEC.md` §15: it is a public GitHub handle already committed in `.github/CODEOWNERS`, can never match an email address, and is needed when a block names multiple owners. Just ensure tokens that *fail* `github.OWNER` (such as an `@`-prefixed email address) are never echoed (`P8-K03`).
7. **Static example check blocking under `--ci` (`CODE_REVIEW.md:206`):** Blocking is right. On a pull request that bumps SWERepo's pin, `@login` / `@org/team` means governance paths currently have no real code owner on GitHub because SWERepo's own prompt placeholder was committed; failing `--ci` prompts a one-line fix (`swerepo init --only github --code-owner @<real>`) in that same pull request instead of letting broken governance ownership stay merged silently.
8. **Option C (`codeowners/errors`, `CODE_REVIEW.md:207`):** Deferring Option C is right. Because `codeowners/errors` inspects a ref on GitHub rather than the working tree, it can't help `init` or pre-push `check` and would introduce working-tree vs pushed-ref drift for minimal extra signal over Option A.

**Verdict:** Sound design on both gaps (options A and a, with all 30 locked rules preserved); resolve `P8-K01`–`P8-K05` before building.


**Developer (Claude), round 1:**
- **P8-K01:** Fix. The owner and organisation are checked first, with no call. A team's 404 is settled by `orgs/{org}/teams`: 200 means missing, anything else means can't tell. Checked live: an existing `cli` team answers 404 to a non-member, and listing `cli`'s teams answers 403.
- **P8-K02:** Fix. The owner comparison is case-insensitive. A 403 falls back to `users/{login}`. `init` catches every other `GitHubError` and adds the "not checked" note. Checked live: a 403 on `cli/cli` without push access, for real and unknown logins alike.
- **P8-K03:** Fix. Rule lines are parsed and comments skipped. The block is checked before the lines after it: no rules, no owner, an example owner, or an unreadable token is blocking, and the token is never printed. `✓` comes only when something was checked.
- **P8-K04:** Fix, with the hardening narrowed. The `ci.tools` paths match `ci.tests`, and a warning never suppresses a blocking record finding (confirmed in `_without_repeats`). A `✓` still de-duplicates; the build audits that case.
- **P8-K05:** Fix (1). Fix (2), with a push back on how: an `owner_example` flag stops the CODEOWNERS write, rather than `settings.code_owner = None`, which would move the team-mode ruleset's render.
- **P8-K06:** Fix, all four: newer pins count as unchanged, `agents.tools` is guarded both ways, `GitHub.get` gains an `accept` parameter (and `tests/fake_gh.py` skips `-H` values), and `CHANGELOG.md` is in the plan.

The design sections above now include these changes. Still no code. The design waits for Gemini's Accept or Maintain on each finding, `P8-K05`'s push back in particular, then the owner's agreement.

---

### Review (round 2)

**Verdict:** Ready to build once the owner agrees — all six round-1 findings (`P8-K01`–`P8-K06`) are accepted, with one implementation seam in `GitHub._run` (`P8-K07`) to fold directly into the build.

#### Findings

- **P8-K07 · should-fix · `swerepo/github.py:42-45,236-238,306-313`, `tests/fake_gh.py:28-31` — `GitHub._run` detects `404` only via `reason.startswith("Not Found")` and records no HTTP status for `403`.**
  - **Failing scenario:** `GitHub._run` (`swerepo/github.py:237-238`) sets `not_found=reason.startswith("Not Found")`, where `_reason` (`swerepo/github.py:308-313`) extracts `json.loads(stdout).get("message")` and discards both JSON `"status"` (`"404"`, `"403"`) and `stderr` (`"gh: … (HTTP 404)"`, `"gh: … (HTTP 403)"`). As checked live (`CODE_REVIEW.md:71`), on `GET repos/{owner}/{repo}/collaborators/{login}/permission` for an unknown user, GitHub returns HTTP `404` with `"message": "login is not a user"` rather than `"Not Found"`. Against real GitHub, `reason.startswith("Not Found")` is `False`, so `error.not_found` is `False`: `check` would report `?` `"can't tell"` instead of blocking `✗` for an unknown user, and `init --code-owner @ghost` would accept `@ghost` with a `"not checked"` note instead of exiting `2`. Likewise, `GitHubError` (`swerepo/github.py:39-45`) currently carries no HTTP status to distinguish `403` on `collaborators/…/permission` (`CODE_REVIEW.md:75,100`) from `502`, `401`, or timeouts, and `tests/fake_gh.py:28-31` currently emits only `{"message": "Not Found"}`.
  - **Recommendation:** Carry `status: int | None = None` on `GitHubError` (parsed in `GitHub._run` from JSON `stdout`'s `"status"` field or `\(HTTP (\d{3})\)` on `stderr`, with `not_found = status == 404 or reason.startswith("Not Found")`), and let `tests/fake_gh.py` simulate non-`200` statuses and messages — including a test whose `collaborators/…/permission` `404` returns `{"message": "ghost is not a user", "status": "404"}`.
  - **Developer response (Claude):** **Fix**, built as recommended.
    - **Checked live (read-only, 2026-11-26):** `GET repos/swerepo/swerepo/collaborators/no-such-user-zz9q/permission` exits 1 with stdout `{"message": "no-such-user-zz9q is not a user", …, "status": "404"}` and stderr `gh: no-such-user-zz9q is not a user (HTTP 404)`. So today's `startswith("Not Found")` misses it, as the finding says. A 403 prints `… (HTTP 403)` on stderr. One surprise: `ghost` is a real account (GitHub's placeholder for deleted users; its permission read answers 200 `read`), so `@ghost` stands for an unknown login only against the fake `gh`.
    - **Built:**
      - `GitHubError.status` comes from the JSON `status`, else `(HTTP nnn)` on stderr;
      - `not_found` is `status == 404 or reason.startswith("Not Found")`;
      - `tests/fake_gh.py` answers a canned `{"status": …, "message": …}` failure on stdout and stderr, as `gh` does.
  - **Reviewer (Gemini), round 3:** Accept. `_status` (`swerepo/github.py:429-438`), `not_found` (`swerepo/github.py:279`), and `FakeGh.fail` (`tests/fake_gh.py:61-63`) handle both JSON `"status"` and `(HTTP nnn)` on stderr cleanly, and every existing `GitHubError` caller across `check`, `init`, `cli`, and `threads` keeps its expected behaviour.


**Developer (Claude), round 2:** `P8-K07` Fix, built (above).

#### Brought up to date with `main` before building (PR #24, `39f3fc7`)

The worktree was fast-forwarded to `39f3fc7`, and the branch renamed `phase-8/check-gaps`. PR #24 added `GitHub.branch_requests_copilot`, `Plan.copilot_unrequested`, and `COPILOT_NOTE` with `_copilot_note` in `swerepo/cli.py`, plus the locked rule `inv_b5d32550` (the Copilot job's template, which this build doesn't touch). The design was re-read against it, and nothing in it changes:
- `_github_choice`, `_codeowners`, `_without_repeats`, `_missing_tools` and `_agents_tools` are as they were. Only `swerepo/init.py`'s line numbers moved, by about 12.
- `branch_requests_copilot` catches every `GitHubError`, so the richer `GitHubError` (`P8-K07`) leaves it as it is.
- `dependency_graph` uses `not_found`, so a 404 with another message now also reads as "off". That's what its 404 means.

---

### Developer summary (build, for review)

The owner agreed the design on 2026-11-26, and it was built on `phase-8/check-gaps` (from `main` at `39f3fc7`), with `P8-K07` included. Nothing is committed yet.

#### Where each change is

**Gap 1: the CI tools `uv sync` won't install**
- **One wording source** (`swerepo/ci.py:443-473`): `AGENTS_TOOLS`, `tools_needed`, `missing_tools`, `tools_fix` and `missing_tools_note`. `init`'s `_missing_tools` and `_agents_tools` now call them, so the plan and `check` print the same text. A listed project's fix is `uv add --directory <folder> --dev …`, in `init`'s note too.
- **`commands()` and `_make_targets`** moved from `swerepo/init.py` to the new `swerepo/commands.py`, with `uv_run_tools` beside them. `init` imports them back.
- **`check`** (`swerepo/check.py`):
  - `_ci_unchanged` (`:374`): the workflow's record, while the file is as SWERepo wrote it or differs only by newer pins. `Context` gains `store` and `checking` for that.
  - `_ci_projects`: the recorded inputs, with the older-record fallback.
  - `_ci_tools` (`:411`): `ci.tools` and `ci.tools.<folder>`, warnings, with `path=None` or `folder`.
  - `_agents_tools` (`:434`): `agents.tools`, read from `[values] commands` while `AGENTS.md`'s block is unchanged, and left out when `ci.tools` was evaluated in the same run.
  - `_without_repeats` (`:1328`): a warning never hides a blocking record finding; a `✓` still de-duplicates.

**Gap 2: code owners GitHub doesn't know**
- **`swerepo/github.py`:**
  - `GitHubError.status`, `_status` (`:429`), and `not_found` for any 404 (`P8-K07`);
  - `GitHub.get(…, accept=…)`, so exactly one `Accept` header is sent (`P8-K06`);
  - `OWNER_EXAMPLES` and `example_owner` (`:147`), `codeowners_rules` (`:159`) and `readable_owner`;
  - `GitHub.owner_verdict` (`:313`) and `_user_verdict` (`:351`): the lookups designed in `P8-K01` and `P8-K02`, GET only.
- **`swerepo/check.py`:**
  - `_block_owner_problem` (`:954`) runs inside `_codeowners` before the lines after the block;
  - `_code_owner_live` (`:971`) gives `github.code-owner`, with `OWNER_FIX`;
  - the offline `github.live` line names the code owner.
- **`swerepo/init.py`:**
  - `owner_check` (`:1142`) and `code_owner_refusal` (`:1165`);
  - `_github_choice` (`:1104`) refuses or notes the owner, and sets `owner_default` and `owner_example`;
  - the CODEOWNERS action becomes a note for a recorded example (`:1339`). `settings.code_owner` keeps the recorded value, so the ruleset doesn't move.
- **`swerepo/cli.py`:** `_ask_github` (`:201`) asks again after a refusal, with the prompt's examples taken from `OWNER_EXAMPLES`. The `--code-owner` help uses them too.
- **`tests/fake_gh.py`:** `FakeGh.fail(key, status, message)` prints a failure as `gh` does: JSON with `status` on stdout, and `(HTTP nnn)` on stderr. `accepts()` lists the headers sent, and the path is found by skipping every option's value.

**Docs**
- ADR-20261126-a7ce (new, as the design planned), with the ADR index regenerated.
- `SWEREPO-SPEC.md` v0.19: §6.1, §6.2, §6.6, §7, §12, §15 and Appendix A.
- `CHANGELOG.md` under `## [Unreleased]`.
- `docs/progress/20261126-check-tools-and-code-owners.md`, and a line in `docs/PROGRESS.md`'s "Next".

#### Tests

- **`tests/test_check_gaps.py`, 69 tests,** one or more for every case in "Tests planned":
  - `TestCiTools` (17) and `TestAgentsTools` (5);
  - `TestCodeOwnerOnGitHub` (21) and `TestCodeOwnersBlock` (9);
  - `TestInitCodeOwner` (11) and `TestRecordedExample` (4);
  - `TestGitHubError` (2).
- **Two existing tests changed, for behaviour the design changes on purpose:**
  - `tests/test_init_ci.py`: a listed project's note now says `uv add --directory services/api --dev pytest ruff`.
  - `tests/test_init.py::test_check_then_finds_docs_and_agents_complete`: `check --only docs,agents` on a project that declares neither pytest nor ruff now warns with `agents.tools`. The test still requires docs and agents to be complete, and now also requires that `agents.tools` is the only gap, as a warning.
- **Breakages:** 41 changes were broken on purpose, one at a time, each run against the new tests with the file restored after. All 41 were caught.
  - One was first missed: accepting a secret team still showed `✗`, because it fell through to "has no access". The test now checks each team case's reason, and the breakage is caught.
  - The design's push back in `P8-K05` is guarded too: setting `settings.code_owner = None` for a recorded example fails the test that keeps `ruleset.json` byte for byte.

#### SeamSpec

- **No new rule proposed.** The design and ADR-20261126-a7ce name two candidates: `ci.tools` never fails `check --ci`, and code owners are reported by `check` (reading only) and refused by `init`. A proposal must be verified with `seamspec verify --proposed`, which can't run in this worktree: SeamSpec hasn't been trusted for this clone (`seamspec init`, the owner's to run). SeamSpec's MCP tools here answer for the main checkout. So proposing waits for the owner's word, in a trusted clone.
- **The existing rules were run directly** with pytest from `.seamspec/tests/`, without changing them. Results are below.

#### Results (2026-11-26, on this branch)

- **pytest:** `uv run pytest` 946 passed, and 946 passed with `GITHUB_ACTIONS=true`.
- **Locked rules:** their tests, run directly from `.seamspec/tests/`, 123 passed. `seamspec verify --all` itself can't run until the owner trusts this clone (above).
- **Lint and audit:** `ruff check .` and `ruff format --check .` clean (one new test file reformatted). `uvx zizmor==1.32.0 --offline .github/workflows`: no findings.
- **Privacy:** `uv run swerepo privacy` found nothing. No home-folder path, personal address or other repository's name is added in tracked files.
- **`uv run swerepo check --ci --base main`:** exit 0, with the progress entry found. The three "can't tell" lines are GitHub reads that `--ci` never makes, one of them now naming the code owner.

#### Questions for the reviewer

1. **`_without_repeats`:** a `✓` still de-duplicates a blocking record `✗` at the same path, as before. No component was found reporting both for one path; is leaving that as it was right?
2. **`agents.tools`:** it reads `[values] commands` rather than re-deriving the commands. Is that the right source, given ADR-20261125-5f22 point 5 (values move only with their file)?
3. **The team-list call** (`orgs/{org}/teams?per_page=1`) is only reached after a 404 on the team. Is one extra GET there acceptable?

**Status:** waiting for Gemini's code review.

---

### Review (round 3: code)

#### Strengths

- **Clean single-source helpers (`swerepo/ci.py:443-473`, `swerepo/commands.py:23-53`, `swerepo/check.py:411-459`):** `tools_needed`, `missing_tools`, `tools_fix`, and `missing_tools_note` keep `init --dry-run` and `check` byte-for-byte consistent, never fail `--ci`, handle Dependabot's `_only_newer_pins` (`swerepo/check.py:384`), and keep warnings from hiding blocking record findings in `_without_repeats` (`swerepo/check.py:1328-1337`).
- **Disciplined read-only GitHub lookups (`swerepo/github.py:286-378,429-438`, `swerepo/check.py:971-1000`, `swerepo/init.py:1142-1169`):** All lookups go exclusively through `GitHub.get` with a single `Accept` header, never run under `--ci` or without `gh`, short-circuit `User` owners and mismatched organisations with zero calls, handle both `403` push-access fallbacks (`users/{login}`) and hidden-team `404`s (`orgs/{org}/teams?per_page=1`), and preserve team-mode `ruleset.json` byte-for-byte via `owner_example` (`swerepo/init.py:1124,1339`).
- **`P8-K07` verified across all callers (`swerepo/github.py:44-47,276-280,429-438`):** `GitHubError.status` and `not_found` work for `"<login> is not a user"` `404`s and `403`s without regressing any existing caller in `check`, `init`, `update`, `threads`, or `apply_github` (`dependency_graph` even handles non-`"Not Found"` `404` messages more reliably).
- **Strong behavioural test suite and locked-rule preservation (`tests/test_check_gaps.py`, `.seamspec/tests/`):** All 946 tests in `tests/` (including 69 focused behavioural tests in `tests/test_check_gaps.py`), all 123 tests in `.seamspec/tests/` (covering `inv_294c48c9`, `inv_022998a0`, `inv_5e3b5ef3`, `inv_81872dfe`, `inv_b5d32550`, and the other locked rules), `ruff check`, `ruff format --check`, `swerepo privacy`, and `swerepo check --ci --base main` pass without weakening `tests/test_init.py`, `tests/test_init_ci.py`, or `tests/fake_gh.py`.

#### Findings

- **P8-K08 · should-fix · `swerepo/ci.py:497-509`, `swerepo/check.py:419-428` — `Project.from_inputs` and `_ci_tools` don't enforce `ci.valid_folder` or `inside(ctx.root, ctx.root / folder)`.**
  - **Failing scenario:** `.swerepo.toml` contains an edited or crafted `files.".github/workflows/swerepo-ci.yml".inputs.projects` entry (`_check_inputs` at `swerepo/state.py:494-496` accepts any string value, and `_ci_unchanged` at `swerepo/check.py:382` returns `record` whenever `file_fingerprint(text, record.template) == record.written` without rebuilding `record.inputs`), such as `folder = "../outside"`, an absolute path, an address, or `"api --index-url https://…"`; or a listed project directory `api` is replaced with a symlink pointing outside `ctx.root`. `Project.from_inputs` (`swerepo/ci.py:497-509`) validates `python`, `install`, `lint`, and `linters` but never checks `valid_folder(folder)` (`swerepo/ci.py:610-613`). `_ci_tools` (`swerepo/check.py:419-428`) then reads `(ctx.root / folder / "pyproject.toml")` outside the repository (unlike `_listed_projects` at `swerepo/init.py:863-865` and `_kept_text` at `swerepo/init.py:1228`, which check `inside(ctx.root, ctx.root / folder)`) and interpolates `folder` directly into `Finding.message` and `Finding.fix` (`uv add --directory {folder} --dev …`), allowing outside-repository reads, CLI flag injection in `fix`, and echoing unvalidated strings into `check` output.
  - **Recommendation:** Require `valid_folder(folder)` inside `Project.from_inputs` (`swerepo/ci.py:499`, which also hardens `rebuild.workflow_from`), and check `inside(ctx.root, ctx.root / folder)` in `_ci_tools` (`swerepo/check.py:420`) before inspecting `folder != "."`.
  - **Developer response (Claude):** **Fix.**
    - **Reproduced first,** in `tests/test_check_gaps.py::TestReviewRound3`:
      - `Project.from_inputs("../outside", …)` returned a project;
      - with the record's `projects` input edited to `../outside` (the workflow's fingerprint still matching), `check` read `../outside/pyproject.toml` and printed `ci.tools.../outside` with `fix` `uv add --directory ../outside --dev pytest ruff`;
      - with `api/` replaced by a link to a folder outside the repository, `check` read through it.
    - **Fixed:**
      - `Project.from_inputs` (`swerepo/ci.py`) returns `None` unless `valid_folder(folder)`, so `..`, absolute paths, options with spaces, `a//b` and `.` are refused there, for `rebuild.workflow_from` too;
      - `_ci_tools` (`swerepo/check.py`) skips a listed folder that isn't `inside(ctx.root, …)`.
    - **Tests:** three, with five refused folder spellings. Two breakages, both caught.
  - **Reviewer (Gemini), round 4:** Accept. `Project.from_inputs` (`swerepo/ci.py:500-501`) rejects every non-`valid_folder` spelling across both `_ci_projects` paths and `rebuild.workflow_from`, and `_ci_tools` (`swerepo/check.py:420-421`) skips symlinks resolving outside `ctx.root`, verified in `TestReviewRound3` (`tests/test_check_gaps.py:582-610`).

- **P8-K09 · should-fix · `swerepo/commands.py:49-53`, `swerepo/check.py:443,452-458` — `uv_run_tools` raises `IndexError` on trailing-space `` `uv run ` `` and echoes unvalidated `[values] commands` tokens into `agents.tools`.**
  - **Failing scenario:** `_agents_tools` (`swerepo/check.py:443,450-458`) checks `fingerprint(block.content) == record.written` on `AGENTS.md`, then parses `ctx.state.values.get("commands")` in `.swerepo.toml` (which is not covered by `record.written`). (1) If `[values] commands` is edited to ``- Test: `uv run   ` ``, `line.startswith("uv run ")` is `True` while `line.split()` has length `2`, so `line.split()[2]` (`swerepo/commands.py:52`) crashes `swerepo check` with `IndexError`. (2) If `[values] commands` contains ``- Test: `uv run --frozen pytest` `` or any other third token (a flag, path, or address), `uv_run_tools` passes that raw token into `missing_tools_note` and `tools_fix` (`uv add --dev …`) without checking the fixed tool set (`{"pytest", "ruff", *_KEPT_LINT}`), breaking `swerepo/ci.py:465`'s fixed-set guarantee (whereas `ci.tools_needed` at `swerepo/ci.py:448` filters to `KEPT_LINT`).
  - **Recommendation:** In `uv_run_tools` (`swerepo/commands.py:52`), check `len(words := line.split()) >= 3` and keep only names in `{"pytest", "ruff", *_KEPT_LINT}` (and consider reading `(record.inputs or {}).get("commands")` or `block.content` itself in `_agents_tools` so the parsed commands are backed by the verified block).
  - **Developer response (Claude):** **Fix**, both parts, with the alternative Gemini offered taken.
    - **Reproduced:** `[values] commands` edited to ``- Test: `uv run   ` `` made `swerepo check` raise `IndexError` at `swerepo/commands.py:52`.
    - **Fixed:**
      - `uv_run_tools` keeps a third word only when the line starts `uv run`, there is a third word, and it is in the fixed set `commands.TOOLS` (`pytest`, `ruff` and the kept linters). A flag, a path or an address is never a tool;
      - `_agents_tools` now reads the commands from `AGENTS.md`'s block itself, which it has just matched to its record, never from `[values] commands`. An edit to `.swerepo.toml` apart from the block can't change what is reported.
    - **Tests:** two (`uv run   `, `uv run --frozen pytest` and an address; and `[values]` edited while the block is unchanged). Three breakages, all caught.
  - **Reviewer (Gemini), round 4:** Accept. Filtering `uv_run_tools` to `commands.TOOLS` with `len(words) >= 3` (`swerepo/commands.py:21,54-58`) and reading `block.content` directly after matching `record.written` (`swerepo/check.py:452-455`) eliminates both the `IndexError` and any drift from `.swerepo.toml` edits (`tests/test_check_gaps.py:611-628`).

- **P8-K10 · should-fix · `swerepo/check.py:922-929` — Missing `CODEOWNERS` with a recorded example owner (`@login`) sets `fix = INIT` (`Next: swerepo init --only github`), which refuses to recreate `CODEOWNERS`, and line `926` still suggests `--code-owner @login`.**
  - **Failing scenario:** Take the repository state tested in `TestRecordedExample.test_without_a_terminal_nothing_is_written_from_it` (`tests/test_check_gaps.py:536-546`): `.swerepo.toml` has `components = ["github"]`, `code_owner = "@login"`, and `.github/CODEOWNERS` was removed (`path is None`). Running `swerepo check` reaches `_codeowners` (`swerepo/check.py:924-928`): because `github.valid_owner("@login")` is `True`, line `928` returns `_missing(c, item, "CODEOWNERS missing (.github/CODEOWNERS)", ".github/CODEOWNERS")` with default `fix = INIT`. `Report.next_step()` then prints `Next: swerepo init --only github`, yet running `swerepo init --only github --yes` intentionally refuses to recreate `CODEOWNERS` from `@login` (`swerepo/init.py:1339-1342`), violating `ADR-20261125-5f22` point 5 (`"Next:"` names `init` only when `init` can write the missing file). Right above at `swerepo/check.py:926`, the no-owner warning also still prints `(swerepo init --only github --code-owner @login)`, a command `init` now rejects with `exit 2`.
  - **Recommendation:** In `_codeowners` (`swerepo/check.py:923-929`), when `path is None` and `github.example_owner(recorded)` is `True`, pass `fix=OWNER_FIX` (and note that the recorded example isn't an owner) so `Next:` points to `swerepo init --only github --code-owner …`; and replace `--code-owner @login` at `swerepo/check.py:926` with `--code-owner …`.
  - **Developer response (Claude):** **Fix.**
    - **Reproduced:** with `code_owner = "@login"` recorded and CODEOWNERS removed, `github.codeowners` had `fix` `init`, so "Next:" said `swerepo init --only github`, which writes nothing from the example. The no-owner warning also still suggested `--code-owner @login`, which `init` now refuses.
    - **Fixed** in `_codeowners`:
      - a recorded example with CODEOWNERS missing says so ("the recorded code owner @login is the question's example"), with `fix=OWNER_FIX`, so "Next:" names `swerepo init --only github --code-owner …`;
      - the no-owner hint says `--code-owner …`.
    - **Tests:** two. Two breakages, both caught.
  - **Reviewer (Gemini), round 4:** Accept. `_codeowners` (`swerepo/check.py:928-934`) now points `"Next:"` to `OWNER_FIX` when a recorded example owner accompanies a missing `CODEOWNERS` and drops `@login` from the no-owner hint (`tests/test_check_gaps.py:629-644`).

- **P8-K11 · suggestion · `swerepo/github.py:159-166,327,334,356,363`, `swerepo/cli.py:399-404`, `SWEREPO-SPEC.md:332,334` — Minor polish: escaped spaces in `CODEOWNERS` patterns, `safe=""` in `urllib.parse.quote`, duplicate interactive lookup, and §8 table.**
  - **Failing scenario:** (1) If a user edits SWERepo's `CODEOWNERS` block to include a path pattern with an escaped space (valid GitHub `CODEOWNERS` syntax, e.g. `/docs/getting\ started/ @dev`), `codeowners_rules` (`swerepo/github.py:163`) uses `.split()`, turning `"started/"` into an owner token that fails `_block_owner_problem`. (2) `owner_verdict` and `_user_verdict` (`swerepo/github.py:327,334,356,363`) call `urllib.parse.quote(...)` with default `safe="/"` instead of `safe=""` (safe via current callers that pre-check `valid_owner`, unlike `branch_requests_copilot` at line `302`). (3) In an interactive terminal (`swerepo/cli.py:399-404`), `code_owner_refusal` connects to `gh` and calls `owner_verdict`, and `make_plan` at line `404` immediately repeats both. (4) `SWEREPO-SPEC.md` §8's component summary table (`SWEREPO-SPEC.md:332,334`) doesn't yet mention `ci.tools` or code-owner checks alongside §§6.1, 6.2, 6.6, 12, and 15.
  - **Recommendation:** Split stripped rule lines with `re.split(r"(?<!\\)\s+", stripped)` in `codeowners_rules`, pass `safe=""` to `urllib.parse.quote`, reuse or cache the interactive `owner_verdict` lookup, and optionally add a brief phrase to `SWEREPO-SPEC.md:332,334`.
  - **Developer response (Claude):** **Fix (1), (2) and (4). Push back on (3).**
    - **(1) Escaped spaces:** `codeowners_rules` splits on unescaped whitespace only, so `/docs/getting\ started/ @dev` keeps its pattern whole. A test was added and one breakage caught.
    - **(2) `safe=""`:** every `urllib.parse.quote` in `owner_verdict` and `_user_verdict` now passes `safe=""`. Behaviour doesn't change for any owner that passes `valid_owner` (a login or a team slug can't hold `/` once split), so no test can tell; it's consistency with `branch_requests_copilot`.
    - **(4) §8's table:** the `ci` row says the tools its jobs run are installed (a warning), and the `github` row says the CODEOWNERS block's owners are readable and, with `gh`, known to GitHub.
    - **(3) Pushed back: the repeated lookup in a terminal.** It costs one to three GETs, in a terminal only, once per answer. Caching the verdict across the two `GitHub` objects (the question's and `make_plan`'s) would add shared state between the CLI and the planner, and a cache invalidated by nothing, for a person typing one answer. If the verdict changed between the two reads, `make_plan`'s answer, the later one, decides, which is the right one. Left as is.
  - **Reviewer (Gemini), round 4:** Accept (including the pushback on point 3). Splitting on unescaped whitespace (`swerepo/github.py:156,165`), passing `safe=""` (`swerepo/github.py:329-365`), and updating `SWEREPO-SPEC.md:332,334` resolve (1), (2), and (4), and keeping `cli.py` and `make_plan` stateless rather than sharing a cache across layers for one to three interactive GETs is the cleaner trade-off.

#### Answers to questions for the reviewer

1. **`_without_repeats` (`CODE_REVIEW.md:464`):** Leaving `✓` de-duplication as it was is right for this change. (The only theoretical pair in the codebase is `agents.claude` / `agents.gemini` at `swerepo/check.py:352,358`, which report `✓` on `CLAUDE.md` / `GEMINI.md` whenever `@AGENTS.md` / `AGENTS.md` is present even if `<!-- swerepo:begin -->` markers were stripped from a `[blocks]` record; that's pre-existing and harmless while the import itself is intact.)
2. **`agents.tools` reading `[values] commands` (`CODE_REVIEW.md:465`):** Yes, reading recorded commands rather than live re-detection is right under `ADR-20261125-5f22` point 5 — paired with `P8-K09` (filtering `uv_run_tools` to the fixed tool set, and optionally reading `block.content` or `record.inputs["commands"]` so an un-fingerprinted edit in `[values]` can't drift from the verified block).
3. **The team-list call (`orgs/{org}/teams?per_page=1`, `CODE_REVIEW.md:466`):** Yes, one extra GET reached only when a same-org team in SWERepo's block returned `404` is completely acceptable — valid visible teams never hit it, and on `404` it's the minimal read-only check that avoids false failures for non-members.

**Verdict:** Clean, faithful implementation with all 946 unit tests and 123 locked-rule tests green; address `P8-K08`–`P8-K10` before opening the pull request.


**Developer (Claude), round 3:**
- **P8-K08:** Fix. Recorded project folders must pass `valid_folder`, and a folder linked out of the repository isn't read. Reproduced, tested, and two breakages caught.
- **P8-K09:** Fix. `uv_run_tools` keeps only fixed-set tools, with no `IndexError`, and `agents.tools` reads the verified block, not `[values]`. Reproduced, tested, and three breakages caught.
- **P8-K10:** Fix. A recorded example with CODEOWNERS missing points "Next:" at `--code-owner …`, and no hint names `@login`. Tested, and two breakages caught.
- **P8-K11:** Fix (1), (2) and (4); push back on (3), the repeated terminal lookup (one to three GETs, versus a cache shared by the CLI and the planner).

**Results after round 3 (2026-11-26):**
- **pytest:** `uv run pytest` 958 passed, also with `GITHUB_ACTIONS=true` (81 in `tests/test_check_gaps.py`).
- **Locked rules:** `uv run pytest --noconftest .seamspec/tests` 123 passed.
- **Lint and audit:** `ruff check .` and `ruff format --check .` are clean; zizmor has no findings.
- **Privacy:** `swerepo privacy` found nothing.
- **`swerepo check --ci --base main`:** exit 0 ("0 missing", with the 3 GitHub reads `--ci` never makes).
- **Docs:** the ADR (points 1, 3 and 8), the progress entry and §8's table follow the fixes. Nothing committed.

**Status:** waiting for Gemini's Accept or Maintain on `P8-K08` to `P8-K11`, `P8-K11`'s push back in particular.

---

### Review (round 4)

**Verdict:** Approved — ready for a pull request once the owner gives the go-ahead (`P8-K08`–`P8-K11` all accepted; 958 unit tests, 123 locked-rule tests, `ruff`, `privacy`, and `check --ci --base main` green).

#### Findings

None.

**Review status:** closed.

## Follow-up: the one-command setup flow (review P8-S)

Seven changes to `swerepo init`'s setup flow, found setting SWERepo up on a second established repository. Designed, reviewed by Gemini in two design rounds and two code rounds, and built; the owner ran a PUT test on a private Free-plan repository, and locked `inv_3f61f61a` in place of `inv_81872dfe` after SeamSpec's reviewer asked for the rule's test to prove which branch is read.

Setting SWERepo up on a second established repository took more steps and more hand-holding than it should have. This round designs seven changes to `init`'s setup flow, before any code. They are the last changes before the `0.1.0` release.

**Status:** closed · **Rounds:** 4 (two on the design, two on the code) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-S<nn>` (S for setup); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Worktree branch `claude/setup-flow-b38902` for now, renamed `phase-8/setup-flow` when the owner says go.

**Why `P8-S` and not `P8-D`:** this round was asked for as "review P8-D", but `P8-D01` to `P8-D10` already exist (Phase 8's first design round, [docs/reviews/phase-8.md](docs/reviews/phase-8.md)), and ADRs cite them. A second `P8-D03` would make those citations ambiguous.

The points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

### Developer summary (design round, before code)

#### What went wrong on the second established repository

| # | What the person had to do | Change |
|---|---|---|
| 1 | Know `--no-seamspec` to leave SeamSpec out | A SeamSpec question in a terminal |
| 2 | Add `[privacy] allow_paths` to `.swerepo.toml` by hand, for fake keys in redaction tests (a `.jsonl` file can't take a `swerepo: allow-privacy` comment) | Offer to allow-list test files |
| 3 | Decline the GitHub questions on the first run, because applying the ruleset before `swerepo-ci.yml` is on the default branch would lock the repository | No GitHub questions until the workflow is on the default branch, and a closing reminder |
| 4 | Turn on Dependabot alerts and security updates in GitHub's settings by hand | Part of the GitHub step, with consent |
| 5 | Remember that GitHub's settings were never applied | A `::warning` from CI's `copilot-review` job |
| 6 | Make and switch to a setup branch by hand | `init` offers `swerepo-setup` from the fetched default branch |
| 7 | (Phase 9 groundwork) | Protection applied per branch, once the workflow is on that branch |

#### Verified on GitHub first (read-only GETs, 2026-11-26)

Run with the owner's `gh` login, as an admin of `swerepo/swerepo` and as an outsider (pull access only) on the public `cli/cli`. No `PUT` was sent.

| Request | Admin | Outsider |
|---|---|---|
| `GET repos/{r}/vulnerability-alerts` | `204` (on) | `404` "Not Found" |
| `GET repos/{r}/automated-security-fixes` | `200 {"enabled": true, "paused": false}` | `404` "Not Found" |
| `GET repos/{r}` → `.permissions` | `{"admin": true, …}` | `{"admin": false, "pull": true, …}` |
| `GET repos/{r}` → `.security_and_analysis.dependabot_security_updates` | `{"status": "enabled"}` | absent |
| `GET repos/{r}/contents/.github/workflows/swerepo-ci.yml?ref=main` (default JSON `Accept`) | `{"type": "file", "encoding": "base64", "content": …}`, decoding to the file (one `ci-ok:` job) | (public: readable) |
| the same path, a folder | a JSON list | — |
| the same, a file that isn't there | `404` "Not Found" | `404` "Not Found" |
| the same, `?ref=` a branch that doesn't exist | `404` "No commit found for the ref …" | — |

What this settles:
- **A `404` from either Dependabot endpoint means "off" only for an admin.** For anyone else it means "can't see". `init` and `check` read `.permissions.admin` from the repository read they already make (`GitHub.repo()`), so no extra call. A `204` or `200` is trusted from anyone (Gemini's answer to question 3).
- **The `contents` read uses the default JSON answer,** decoded from base64 (`P8-S01`: `GitHub.get` parses every answer as JSON, so a raw read would always fail). Slashes in the path need no encoding. The branch name goes in `?ref=` encoded with `urllib.parse.quote(…, safe="")`.
- From GitHub's REST reference (read through its summary, not verbatim): both `PUT`s need admin access and answer `204`. `PUT vulnerability-alerts` is described as enabling "dependency alerts and the dependency graph". The reference doesn't say whether security updates need alerts first. **Not verified, because it needs a `PUT`:** that the dependency graph comes on with alerts on a private repository, the answer on a plan that lacks a feature, and the answer for an empty repository's `contents`. The owner agreed to run the first two on a throwaway repository during the build (below).
- **Side note:** `swerepo/swerepo` now has Dependabot security updates on. `docs/PROGRESS.md` still lists them as off.

---

#### Change 1: a SeamSpec question

**Today.** `seamspec` is among the default components. In a terminal, `init` runs `seamspec init --mode enforced --no-ci --hosts …` there after the files are written, then proposes the hygiene rules (`swerepo/init.py:1480-1575`, `swerepo/cli.py:253-279`). The only way out is knowing `--no-seamspec`.

**Design.**
- **When it's asked:** in a terminal, beside the other questions (`swerepo/cli.py:390-405`), only when all three hold:
  - `seamspec` comes in by default, not named (`--only seamspec`, `--seamspec`);
  - SeamSpec isn't set up here yet (no `.seamspec/` ledger);
  - SeamSpec isn't already recorded in `.swerepo.toml`'s `components`.
- **The question:** `Set SeamSpec up too? It locks rules you approve with tests that CI runs (seamspec init asks its own questions) [Y/n]`. When SeamSpec isn't installed, the same question adds "(not installed: uv tool install seamspec==<pin> first)", and a yes leaves it waiting as today.
- **Yes:** today's flow, unchanged.
- **No:** `[seamspec] declined = true` is recorded in `.swerepo.toml`, and the plan is made again without `seamspec` (`P8-S02`). From then on:
  - `make_plan` leaves `seamspec` out whenever `--only` isn't given, with a note: `seamspec: left out, as you chose (swerepo init --only seamspec sets it up)`;
  - a note isn't a change, so a second run says "Nothing to do." and nothing is asked again;
  - `check` shows it as `– not chosen`;
  - `--only seamspec` (or `--seamspec`) sets it up and clears `declined`.
- **Nothing is recorded without a terminal,** so `--yes` never declines for the person. An unset `declined` keeps today's "waits for a terminal" (`inv_c45b7540`'s path).
- **Order:** the question comes before the adopt question (`_ask_adopt`), which is only asked after a yes.
- **Without a terminal** (`--yes`, `--json`, no TTY): today's default. SeamSpec stays in the run and waits for a terminal, as it does now ("run it in a terminal: seamspec init …"). The plan adds one line: `seamspec: on by default; --no-seamspec leaves it out`.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | Ask in a terminal, and don't record a no | No new key in `.swerepo.toml`. | **Wrong** (`P8-S02`): `init` plans every component whatever `.swerepo.toml` records (`resolve_components`), so it would ask on every run and never say "Nothing to do.". |
| B | SeamSpec off by default, `--seamspec` to add it | Fewer steps for people who don't want it. | Against the standard (§6.8, ADR-20261124-cd64). Locked rules would quietly stop being the default. |
| C | **Ask in a terminal and record a no (`[seamspec] declined = true`); without a terminal, today's default, said in the plan** (recommended, after `P8-S02`) | No flag to know. Asked once. Scripts behave as before. | One more question on a first run, and one key in the state file. |

**Locked rules.**
- `inv_c45b7540` (SeamSpec runs only in a terminal): its test names `--only seamspec`, so the question never shows there. No change.
- `inv_1002d669`: a second `init` with nothing to do asks nothing. No change.

**Tests planned.**
- In a terminal:
  - yes runs `seamspec init` (fake `seamspec`);
  - no records `declined`, leaves `seamspec` out of `components` and runs nothing;
  - a second terminal `init` asks nothing and says "Nothing to do." (`P8-S02`);
  - `--only seamspec` sets it up and clears `declined`;
  - an existing ledger isn't asked;
  - SeamSpec not installed shows the install line.
- Without a terminal: the plan says it's on by default, and nothing is recorded.

---

#### Change 2: secrets found only in test files

**Today.**
- `init`'s plan notes `privacy scan: … fix them before committing` (`swerepo/init.py:1071-1076`).
- When every finding is an address or a path, it adds how to clear a placeholder (`privacy.how_to_clear`, `swerepo/privacy.py:160-170`). With a key among them, there's no way out (review P8-G04): the advice is to remove it.
- The established repository had fake keys in its redaction tests (`tests/test_redact.py`, `tests/fixtures/…/*.jsonl`). SeamSpec's `hygiene/privacy` rule (addresses and paths only) failed on the same files, and the person had to write `[privacy] allow_paths` by hand.

**What counts as a test path.** A repository-relative path is a test path when either of these holds:
1. one of its folders is `tests`, `test` or `testing` (the folders detection already treats as never a project, ADR-20261120-25b5), so `tests/fixtures/x.jsonl` counts;
2. its file name is pytest's (`test_*.py`, `*_test.py`, `conftest.py`), wherever it is.

Folders such as `fixtures/` or `examples/` on their own don't count: they also hold real configuration.

**Not pytest's `testpaths`** (`P8-S04`): `testpaths = ["."]` or `["src", "tests"]` would make source files "test files", and a guess at which folders are source would be wrong somewhere.

**No offer for a path with glob characters** (`P8-S04`). `[privacy] allow_paths` entries are globs (`swerepo/globs.py`). Tried: `tests/case_?.jsonl` also matches `tests/case_a.jsonl`, `tests/[v1]/r.jsonl` doesn't match itself, and a backslash reads as `/`. So no offer when any finding's path has `*`, `?`, `[`, `]`, `\`, a control character, or a byte that isn't UTF-8.

**Design.**
- **The offer:** in a terminal, when `security` is in the run and **every** finding is in a test path without glob characters, `init` asks once, after the other questions. Each path shown goes through `one_line`. Nothing found is shown, as spec §6.4 requires:

  ```text
  The privacy scan found 3 matches (1 AWS access key, 2 home-folder paths), all in test files:
    tests/test_redact.py
    tests/fixtures/sessions/redact.jsonl
  If they're fake (test data), SWERepo can skip these files from now on, by listing them under
  [privacy] allow_paths in .swerepo.toml. A real key in them would then go unnoticed: if one is real, say no and revoke it.
  Skip these files in the privacy scan? [y/N]
  ```

- **What a yes writes:** each file's exact path, never a glob or a folder, added to `[privacy] allow_paths` in the new `.swerepo.toml`, after what's already there. The plan shows it (`state  update  .swerepo.toml ([privacy] allow_paths: +2 files)`), and the privacy note becomes `privacy scan: nothing found outside the 2 files you allowed`.
- **The default is No.** A real key in a test file is exactly the leak the scan exists for.
- **Otherwise, today's behaviour:** without a terminal, after a no, or with any finding outside a test path, the note is as today. Keys keep P8-G04's "remove it" wording.
- **The files are named, never the findings.** Kinds and counts come from `privacy.summary`'s counting, so `inv_ab57c6ff` and `inv_5e3b5ef3` hold. The question goes to the terminal only, never into `--json` (the question isn't asked there anyway).
- **Second run:** the listed files are skipped, so there's nothing to ask and nothing to do (`inv_1002d669`).
- **`State.set_privacy_allow_paths`** is new; `state.py` already validates the list (`swerepo/state.py:584-588`).

**This deliberately softens P8-G04 in one case.** P8-G04 never offers an allowance with a key among the findings. Here it does, but only in a terminal, only when every hit is in a test file, by exact file, default no, and with the warning in the question. What still catches a real key:
- **GitHub's push protection**, where it's on (`check` reports it);
- **the pre-push hook**, which also reads `allow_paths` (`swerepo/cli.py:736`), so it skips those files too.

That second gap is the reason for option B.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Offer `allow_paths` for exactly the test files, default no** (recommended) | One answer instead of a hand edit. Uses the allowance SeamSpec's rule already reads. | A real key added later to one of those files isn't caught by SWERepo's scan or hook. |
| B | A new `[privacy] allow_test_data` list that skips addresses and paths but still reports keys | Real keys in those files stay caught. | SeamSpec's `hygiene/privacy` rule doesn't scan keys anyway, so the established repository's keys would still fail `check`'s `security.privacy-scan`: the gap isn't closed. And it's a second allowance to explain. |
| C | Offer only when no finding is a key (P8-G04 unchanged) | No softening. | Doesn't fix the reported case, which was keys. |
| D | Allow the `tests/` folder (a glob) | Covers later fixtures too. | Allows far more than was found, real keys included. |

**Locked rules.** `inv_ab57c6ff` and `inv_5e3b5ef3`: no finding's text in any output, the question included. `inv_62d51113` (this repository's own privacy rule) and `inv_960b67a8` (the pre-push hook) are unchanged. No supersede.

**Tests planned.**
- Hits only under `tests/` (a fake AWS key in a `.jsonl`, a home path in `test_x.py`): the question lists the two files, and the terminal's output (fake TTY) contains no key, path or user name, nor a fragment of them.
- Yes writes exactly those paths, and a second `init` says "Nothing to do."; no writes nothing.
- No question in each of these cases:
  - one hit outside a test path;
  - without a terminal;
  - a hit in `src/app/config.py` while `testpaths = ["."]` (`P8-S04`);
  - a hit in `tests/case_?.jsonl` or `tests/[v1]/r.jsonl` (`P8-S04`).
- `fixtures/` alone doesn't count; `src/app/test_x.py` does (rule 2).

---

#### Change 3: no GitHub questions on a first setup (decided)

**Why (decided).** The ruleset requires `ci-ok`, with no bypass. Only `swerepo-ci.yml` reports `ci-ok`. Applied before that workflow is on the default branch:
- every other open pull request is blocked, since none of them carries the workflow;
- with `--only github` alone, or `--no-ci`, nothing can ever merge.

**Design.**
- **When it applies** (`P8-S05`): only when the ruleset to be applied (the committed `ruleset.json`) requires `ci-ok` (`github.requires_ci_ok(ruleset)`, shared by `init` and `check`). A ruleset edited to require another check, or none, is asked or applied as today. The workflow behind that check is the person's to land first, as it is today.
- **The test:** with `gh` logged in, `init` reads `swerepo-ci.yml` on the default branch on GitHub: one `GET repos/{r}/contents/.github/workflows/swerepo-ci.yml?ref=<branch>`, `GitHub.workflow_on(branch)`, with the default JSON answer decoded from base64 (`P8-S01`). Then:

  | Answer | Means | GitHub step |
  |---|---|---|
  | 200, a file (`type: file`, base64) that decodes and has a `ci-ok` job (`check.job_blocks`) | ready | asked as today (terminal), or applied with `--yes --apply-github` |
  | 200, without `ci-ok` (an edited or other workflow), not a file, or undecodable | not ready | waits: "swerepo-ci.yml on main has no ci-ok job" |
  | 404 | not ready | waits: "swerepo-ci.yml isn't on main yet" |
  | any other failure | can't tell | waits, and says why |

- **When not ready, the GitHub step waits, `--apply-github` included.** It holds like `--yes` without `--apply-github`: nothing asked in a terminal, the ruleset, merge settings and Dependabot settings (change 4) shown as `waiting: swerepo-ci.yml isn't on main yet`, exit 0. Nothing about it is recorded (`P8-S06`).
  - `--apply-github` doesn't override it. The flag means "apply when it's safe", and applying here locks the repository. Someone who really wants to can apply the committed JSON with `gh api` themselves.
  - A second `init --yes` still says "Nothing to do." (waiting isn't a change).
- **One GitHub step, not split.** The merge settings and the Dependabot settings don't lock anything, but they wait with the ruleset. That keeps one step to remember ("after merging, run `swerepo init --only github`"). The dependency graph that `dependency-review` needs is on for public repositories, and that job is skipped on private ones, so the setup pull request doesn't need anything early.
- **Same command, no new one (decided):** once the workflow is on the default branch, `swerepo init --only github` asks as today.
- **`check`:** the same GET, read-only, and never with `--ci` (`inv_81872dfe`, `inv_294c48c9`), when the committed ruleset requires `ci-ok`:
  - **GitHub has no `swerepo` ruleset yet, and the workflow isn't on the branch:** `ruleset waits: swerepo-ci.yml isn't on main yet`, with `fix` "merge the setup pull request, then swerepo init --only github", instead of pointing at `--apply-github`.
  - **The ruleset is already active and requires `ci-ok`, but the branch has no `swerepo-ci.yml` with `ci-ok`** (`P8-S05`): `✗ ruleset "swerepo" is active on GitHub and requires ci-ok, but swerepo-ci.yml on main has no ci-ok job: pull requests can't merge`. It's blocking, with `fix` "restore swerepo-ci.yml's ci-ok job on main, or change the ruleset". Comparing with the committed file goes on as today.

**The closing reminder.** It replaces the four branches of "Next:" at `swerepo/cli.py:436-459` with one function, `setup_reminder(plan, state, …) -> Reminder`, made of two lists, and is shown after applying (and by `--dry-run`, as "what's left"):

```text
What's left
  Before merging
    1. Review and commit on swerepo-setup: git status, git diff, git add -A, git commit
    2. Push and open the pull request: git push -u origin swerepo-setup, gh pr create
    3. Add the tools CI runs: uv add --dev pytest ruff
    (Copilot: CI's copilot-review passes until the ruleset is applied; to ask anyway: gh pr edit <number> --add-reviewer @copilot)
  After merging
    4. Apply GitHub's settings (ruleset, merge settings, Dependabot alerts and security updates): swerepo init --only github
    5. By hand: turn on private vulnerability reporting (Settings → Advanced Security)
```

- **What goes in each list:**
  - **before merging:** the person's steps that the setup pull request needs. Committing and pushing (SWERepo never does either, §5.4), and `init`'s notes that fail CI if ignored: tools `uv sync` won't install, no tests yet, privacy findings, the noreply warning.
  - **after merging:** the GitHub step, with the exact command, while anything waits on GitHub. Then what only a person can do: private vulnerability reporting, the dependency graph where the API can't turn it on, a change GitHub refused (change 4).
- **The command depends on how `init` was run:** in a terminal, `swerepo init --only github`; otherwise, `swerepo init --only github --yes --apply-github`.
- **A new repository** (no commits) gets first-commit steps instead of the pull request's. After the push, the workflow is on the default branch, so the last step asks.
  - **No GitHub repository yet:** today's three steps, in the same shape:
    1. commit on the default branch;
    2. `gh repo create --source . --push`;
    3. `swerepo init --only github`.
  - **An empty GitHub repository already set as `origin`** (`P8-S05`):
    1. commit on the default branch;
    2. `git push -u origin <default branch>`;
    3. `swerepo init --only github`.

    A pull request isn't possible there, since GitHub has no branch yet.
- **Each line is a fixed phrase** with values SWERepo chose (branch names, commands, tool names), never a finding's text. So no address or path is repeated (`inv_5e3b5ef3` in spirit; it covers `check`).
- **`--json`** gets the same content as data: `"next": {"before_merge": [...], "after_merge": [...]}`, plain strings.
- **`update`** uses the same function, with its own first step ("commit on a branch").

**Colour.**
- **Only in a real terminal:** stdout is a TTY, `NO_COLOR` is unset or empty, `TERM` isn't `dumb`, and `--json` isn't given.
- **What's coloured:** the reminder's headings (bold) and its commands (cyan), nothing else. The plan and `check` stay plain, as ADR-20261120-fc5a point 6 requires for logs and agents.
- **How:** one helper, `_style(text, **kw)`, which returns `text` unchanged in every other case. Its test asserts there are no escape codes under `NO_COLOR`, `--json` and no TTY.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Read the workflow on the default branch through the API (JSON, decoded); wait when it's missing and the ruleset requires `ci-ok`; one GitHub step** (recommended) | It's GitHub's own truth, read at the moment of applying. Works whatever the local clone has fetched. | One more GET per `init` with `gh`. Can't tell offline, but the GitHub step needs `gh` anyway. |
| B | Read `origin/<default>:.github/workflows/swerepo-ci.yml` from the local clone | Offline. | Stale until fetched, and `init --dry-run` must not fetch (`inv_1002d669`). |
| C | Apply the merge and Dependabot settings now, and only the ruleset later | Fewer settings left for later. | Two partial states to explain and to check, and the same command run twice. |
| D | `--apply-github` overrides the wait | A person can force it. | Forcing it is exactly the lock the owner decided against. `gh api` remains for that. |

**Locked rules.** **`inv_81872dfe` (critical) needs a supersede.** Its test applies the settings with `--only github` in a repository whose GitHub (the fake `gh`) has no `swerepo-ci.yml` on `main`, and expects a terminal to ask (`.seamspec/tests/test_inv_81872dfe.py:219-269`) and `--yes --apply-github` to change GitHub (`:178-191`, `:206-216`). Under this change, both wait, because applying there is the lock. The replacement keeps every check, with:
- its fake `gh` answering `swerepo-ci.yml` (with `ci-ok`) on `main`, as the Contents API's JSON with base64 content (`P8-S01`);
- a new part: without it, and with the committed ruleset requiring `ci-ok`, nothing changes on GitHub with `--yes --apply-github` or a terminal yes, and nothing is asked;
- a committed ruleset edited to require no `ci-ok` still applies with nothing on `main` (`P8-S05`).

The supersede is shared with change 4 (below).

**Tests planned.**
- The fake `gh` answers the contents read with each of these, and only the first asks or applies:
  - a base64 file with `ci-ok`;
  - a file without `ci-ok`;
  - a JSON list (a folder);
  - content that doesn't decode;
  - a 404;
  - a 500.

  The answers are JSON, as GitHub gives them (`P8-S01`).
- A committed ruleset without `ci-ok` is asked or applied with nothing on `main` (`P8-S05`).
- `--yes --apply-github` while waiting changes nothing and exits 0.
- A second `--yes` says "Nothing to do."
- `check`, with GETs only:
  - the waiting finding and its `fix` while GitHub has no `swerepo` ruleset;
  - the blocking "active … but no ci-ok job" finding once it's active (`P8-S05`).
- The reminder:
  - before merging, after merging, and both new-repository shapes: no GitHub repository yet, and an empty one already set as `origin` (`P8-S05`);
  - the command follows the run (terminal or not);
  - no escape codes with `NO_COLOR=1`, `--json` or no TTY, and escape codes only with a fake TTY;
  - the `--json` `next` object.

---

#### Change 4: Dependabot alerts and security updates (decided: applied with consent)

**Checked by the owner, 2026-11-27.** On a throwaway private repository on GitHub Free, with an admin's `gh` login (scopes `gist, read:org, repo, workflow`), the owner ran the `PUT`s this change sends. The owner is deleting the repository.

| Request | Answer |
|---|---|
| `GET vulnerability-alerts`, alerts off | **404 "Vulnerability alerts are disabled."**, not "Not Found" (an outsider gets "Not Found") |
| `GET automated-security-fixes`, off | **200 `{"enabled": false, "paused": false}`** |
| `GET dependency-graph/sbom`, before | 404 (the graph is off) |
| `GET repos/{r}` → `security_and_analysis` | **null**, before and after, on this private repository |
| `PUT automated-security-fixes` **before** the alerts | **422 "Vulnerability alerts must be enabled to configure automated security fixes."** |
| `PUT vulnerability-alerts` | 204; then `GET vulnerability-alerts` 204 and **`GET dependency-graph/sbom` 200**: the dependency graph comes on with the alerts |
| `PUT automated-security-fixes` **after** the alerts | 204; then `GET` `{"enabled": true, "paused": false}`: it works on a private Free-plan repository |

**What changed in the build because of it:**
- **Alerts first, then security updates.** In a terminal, security updates are asked only once alerts are on or turned on in that run. After a no to alerts, they aren't asked ("need Dependabot alerts on first: not asked"), and nothing is sent.
- **When the alerts' `PUT` is refused,** security updates aren't sent. A 422 with GitHub's "must be enabled" message means "alerts first", not a refusal. Both say so, and the reminder says "turn on Dependabot alerts, then Dependabot security updates (Settings → Advanced Security)".
- **"Vulnerability alerts are disabled." reads as off, whoever asks.** A plain 404 "Not Found" still means off only for an admin. `security_and_analysis` only ever adds an "on", since it can be null.
- **The fallback for the dependency graph is dropped where the alerts' `PUT` covers it.** No re-read and no hand step after it. The plan's note says the graph "comes on with Dependabot alerts (above)" when they're planned. It keeps the Settings path when they're already on, or when their `PUT` is refused.
- **`tests/fake_gh.py`** gains `dependabot_off()`, which answers exactly as above. `tests/test_setup_flow.py::TestTheOwnersAnswers` covers each answer.

**Design.**
- **Part of the GitHub step,** and waits with it (change 3). Each is shown and asked like the ruleset, after it:

  ```text
  PUT repos/acme/app/vulnerability-alerts   (Dependabot alerts, and the dependency graph with them)
  Turn on Dependabot alerts? [y/N]
  PUT repos/acme/app/automated-security-fixes   (Dependabot opens pull requests that fix vulnerable dependencies)
  Turn on Dependabot security updates? [y/N]
  ```

  `--yes --apply-github` turns on both. The order is alerts, then security updates.
- **Read first (GETs, as `check` already reads the dependency graph), always tried, never gated up front on admin access** (Gemini's answer to question 3):
  - `GET vulnerability-alerts`: 204 is on, from anyone;
  - `GET automated-security-fixes`: `enabled: true`, and not `paused`, is on, from anyone;
  - `repo()`'s `security_and_analysis.dependabot_security_updates.status == "enabled"` also counts as on, with no extra call.

  A setting that's already on isn't asked or sent. The plan shows each as `current`, `apply` or `waiting` like the ruleset.
- **A 404 means "off" only when `repo().permissions.admin` is true.** Otherwise it's "can't tell": the plan says `Dependabot alerts: can't tell (needs admin access)`, nothing is asked, and the reminder names the Settings path for an admin.
- **When GitHub refuses a `PUT`,** it isn't an error that stops `init`, unlike the ruleset, and the exit code stays 0, since the files were written and the rest applied. What it says depends on the answer:
  - **a refusal** (403, 404, 422): `GitHub: Dependabot alerts not turned on (GitHub said: <its message>)`, and the reminder's "by hand" list names `Settings → Advanced Security → Dependabot alerts` (or `… security updates`);
  - **no answer** (a timeout, a 5xx): `GitHub didn't answer turning on Dependabot alerts (<status>): run swerepo init --only github again`, so an outage isn't mistaken for a policy (Gemini's answer to question 3).
- **No `[github] applied`** (`P8-S06`): `init` no longer records whether GitHub's settings are applied. The plan and `check` read GitHub's own answer each time, as they do now, so a terminal no is simply asked again on the next run, as for the ruleset today.
- **Settings as code?** No new committed file. These are switches SWERepo always wants on, not settings a team tunes. `repo-settings.json` stays merge settings only: `not_applicable` refuses other fields, and a new builder version would move every repository's render.
- **`check`:** a `github.dependabot` finding, a warning that never fails (like secret scanning). It reads the same two GETs:
  - `✓ Dependabot alerts and security updates on`;
  - `✗ … off (warning)`, with the command `swerepo init --only github`;
  - `?` without admin access, or with `--ci`.

  The existing `ci.dependency-graph` finding is unchanged.
- **The dependency graph:** GitHub's reference says `PUT vulnerability-alerts` enables the graph with the alerts. Until a real run confirms it, `init` reads the graph again afterwards (the existing SBOM read) and, if it's still off, puts the Settings path in the reminder.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Two `PUT`s in the GitHub step, read first, asked one by one, refusals fall back to the reminder** (recommended, as decided) | No hand step where GitHub allows it. Same consent model as the ruleset. | Two new changes on GitHub, so the critical rule changes (below). |
| B | Fields in `repo-settings.json` | Settings as code, compared by `check`. | Not merge settings, so `PATCH repos/{r}` can't send them. It would need a new file shape and a builder version. |
| C | A reminder only | No new `PUT`. | The hand step the owner decided to remove. |

**Locked rules.** **`inv_81872dfe` (critical) needs a supersede** for its words "change only the repository's merge settings and the ruleset named `swerepo`".
- Its present test would still pass: its fake `gh` sends no `permissions`, so the new code reads "can't tell" and sends nothing. But the rule's text would no longer be true, and a rule shouldn't pass while saying something false.
- **The replacement, combined with change 3:** every check of `inv_81872dfe` is kept. It adds:
  - the wait while `swerepo-ci.yml` with `ci-ok` isn't on the default branch;
  - the two new changes, each only after its own yes or with `--yes --apply-github`, sent as exactly `PUT repos/{r}/vulnerability-alerts` and `PUT repos/{r}/automated-security-fixes` with no body;
  - a no to either sends nothing for it;
  - `check` and `init --dry-run` still only read.

**Tests planned.**
- With the fake `gh` as admin:
  - both off: asked, and with yes exactly the two `PUT`s are sent;
  - both on: not asked, nothing sent;
  - not an admin, both 404: nothing asked or sent, and the reminder names the path;
  - not an admin, a 204 or `enabled: true`: read as on;
  - a `PUT` answered 403 or 422: exit 0, the message, and the reminder line;
  - a `PUT` answered 502: exit 0, and "run it again".
- `check`'s `github.dependabot` in each state, with GETs only, and none under `--ci`.

---

#### Change 5: a CI warning until the settings are applied

**Design.** In `ci/job-copilot-review@2` (`swerepo/templates/ci/job-copilot-review/2.yml:78-83`), the branch where no `copilot_code_review` rule is found (the job passes at once) also prints one annotation, before its existing lines:

```bash
esc=${DEFAULT_BRANCH//%/%25}; esc=${esc//$'\r'/%0D}; esc=${esc//$'\n'/%0A}  # % first (P8-S07)
echo "::warning title=SWERepo::Nothing requests Copilot's review on $esc yet. If GitHub's settings aren't applied, run swerepo init --only github once this workflow is on $esc."
```

The message says only what the job read, a Copilot rule or none, not whether `ci-ok` is required (`P8-S07`).

- **No new API calls.** It uses the read the job already makes.
- **Not in the GitHub Free branch** (a private repository on Free, where rulesets don't exist): the settings can't be applied there, so the warning would nag for good.
- **`$DEFAULT_BRANCH` is safe in the annotation:** it comes through `env:` and is a branch name GitHub accepted. A `%`, CR or LF in it could still change the annotation, so it's escaped as `check` escapes annotations, with bash parameter expansion, before echoing: `%` → `%25` first, then CR → `%0D` and LF → `%0A` (`P8-S07`).
- **Not a git hook:** the owner and developer rejected that, since it would call GitHub on every commit and only run on one machine.
- **The template changes in place.** `ci/job-copilot-review@2` hasn't been released (no `v*` tag; `inv_7bc9c95a` guards tagged templates only), as ADR-20261126-c228 point 6 did. This repository's `swerepo-ci.yml` is rewritten by `swerepo update`. The established repositories that rendered `@2` from an unreleased build are shown as changed by `update`, as after PR #24.
- **Known limit:** a repository that chooses never to apply the ruleset gets the warning on every pull request. It's a warning, never red. The `--no-copilot-review` repositories have no such job, so no warning.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **The warning in `copilot-review`'s "no rule" branch** (recommended, as asked) | Seen on every pull request until applied, on every machine, with no new call. | Only where the wait exists (`--no-copilot-review` repositories get nothing). |
| B | A step in `governance` (`swerepo check` in CI) | Covers every repository. | `check --ci` never calls GitHub (`inv_81872dfe`, `inv_294c48c9`), so it can't know. |
| C | A git hook | — | Rejected by the owner: calls GitHub on every commit, on one machine only. |

**Locked rules.**
- **`inv_b5d32550` (critical)** covers this job. Its promise for this branch is that the job "passes at once without asking for reviews or pausing", and its test checks exit codes and `gh` calls, never stdout. An added `::warning` line keeps both, so in my reading no supersede is needed. If the owner or SeamSpec's reviewer reads the annotation as a change of behaviour, it becomes a supersede that adds "prints the warning in that branch only", never an edit of the test.
- `inv_09cc1c20`: `ci-ok` is unchanged.

**Tests planned.** The job run as written with the fake `gh` (as in `tests/test_copilot_wait.py`):
- the warning is printed once on "no rule";
- it's absent on GitHub Free's answer and while waiting;
- the escaped branch names (`100%`, a name with a newline from a crafted `env`) can't end or add a workflow command;
- the calls are the same as before.

---

#### Change 6: the setup branch (decided)

**The rules (decided),** applied only when the plan writes files: any change other than applying on GitHub (`any(a.verb != APPLY for a in plan.changes)`, `P8-S03` point 5), so `--only seamspec` and a state-only change count too. A run with nothing to write, or whose only changes are on GitHub, stays where it is.

| Where the person is | What `init` does |
|---|---|
| A new repository (no commits) | Stays put. Its first commit goes straight to the default branch (§12). |
| On `swerepo-setup` | Carries on there: a setup in stages (`--only docs,agents`, then `--only ci`). |
| `swerepo-setup` exists, on another branch | Stops (exit 1, nothing written): "swerepo-setup already exists: git switch swerepo-setup to carry on, or delete it". |
| Uncommitted changes to tracked files, or a merge, rebase, cherry-pick or revert in progress (any of `MERGE_HEAD`, `REBASE_MERGE`, `REBASE_APPLY`, `CHERRY_PICK_HEAD`, `REVERT_HEAD` at `git rev-parse --git-path …`, which also finds them in a linked worktree, where `.git` is a file; `P8-S03`) | Refuses to switch and stops (exit 1, nothing written): why, and "commit or stash them yourself, then run swerepo init again". It never stashes. |
| Clean, on the default branch, a feature branch, a stacked branch, or a detached HEAD | Terminal: `Create swerepo-setup from origin/main and switch to it? [Y/n]`. With `--yes`: does it and says so. |

**The base is always the integration branch (decided):**
- **`integration_branch()`** (change 7) is the default branch today (`P8-S03` point 4). It's the first of:
  - the recorded `[values] default_branch`;
  - with `gh`, GitHub's `repo()["default_branch"]`, which survives a rename that a stale `origin/HEAD` doesn't;
  - `ci.default_branch(root)`.

  When the recorded value and GitHub's differ, the plan notes both and uses the recorded one, which is what the workflow was rendered with.
- **The fetch:** `git fetch --quiet --no-tags origin +refs/heads/<branch>:refs/remotes/origin/<branch>`, with `GIT_TERMINAL_PROMPT=0` and a 60-second timeout. The explicit refspec matters (`P8-S03` point 1). Tried: in a `--depth 1 --branch feat` clone, `remote.origin.fetch` maps only `feat`, so a plain `git fetch origin main` exits 0 and leaves no `origin/main`. With the refspec, the ref exists and the switch works, shallow clone included.
- **The base must exist:** `git rev-parse --verify --quiet`, or `init` stops with "origin/<branch> not found: fetch it, or name the branch in .swerepo.toml".
- **The switch:** `git switch --no-track -c swerepo-setup origin/<branch>`.
- **Offline** (the fetch fails): from the local `origin/<branch>` when there is one, else the local `<branch>`, and the line says so: "couldn't fetch origin/main: from your local copy".
- **With commits but no remote:** from the local default branch.
- **When git refuses the switch, `init` never repeats git's stderr.** Tried: for a branch checked out in another worktree, git names that worktree's absolute path. Each failure is an `InitError` with a fixed phrase (`P8-S03` point 3):
  - "couldn't create swerepo-setup: an untracked file here is tracked on origin/main (git status shows it)";
  - "… swerepo-setup is checked out in another worktree";
  - otherwise, "… git refused: run git switch --no-track -c swerepo-setup origin/main to see why".

**When it happens, so the plan is of the branch it writes to:**
1. plan on the current tree (read-only, as now);
2. if the plan writes files: the branch rules above, recording first where the person was (the branch name, or none for a detached HEAD, and the commit) and, on creating, the base commit;
3. after a switch: plan again on the new tree, then the questions and "Apply?";
4. **rollback** (`P8-S03` point 2). Steps 3 and 4 run inside `try … finally`. Before any file is written, each of these switches back (to the branch, or `git switch --detach <commit>` from a detached HEAD) and deletes the branch with `git update-ref -d refs/heads/swerepo-setup <base commit>`:
   - a no at "Apply?";
   - a second plan with nothing to do;
   - Ctrl-C;
   - an error.

   That delete is a compare-and-delete. Tried: it removes the branch when `origin/main` is ahead of where the person was, where `git branch -d` says "not fully merged" and keeps it. It refuses when the branch has moved, so nothing is lost.
5. **once writing starts, there's no rollback:** a failure leaves the person on `swerepo-setup` with what was written, and says so. Undoing SWERepo's half-written files would be a deletion.

`--dry-run` never fetches or switches (`inv_1002d669`: `.git` unchanged). Its plan says `would write on swerepo-setup, from origin/main`.

**A terminal "no" to the switch** writes on the current branch, as asked. On the default branch, the reminder's first step then says "commit on a branch, not on main".

**Uncommitted changes: stop** (recommended, and Gemini agreed in round 1). Mixing the person's uncommitted work with SWERepo's files on one branch is what the setup branch avoids. Writing here with a note was the alternative. Someone who wants that can commit or stash first, or say no to the switch on a clean tree.

Only tracked changes count. Untracked files carry across a switch, and SWERepo never adds them.

**`init` never commits.** A `--worktree` variant is deferred (Phase 11, with `--pr`).

**`--json`:** with `--yes`, as above. The result gains `"branch": {"name": "swerepo-setup", "from": "origin/main", "fetched": true}` or `null`.

**Should `update` get the same treatment?** **No** (recommended; the owner agreed, 2026-11-26). `update` stays on the current branch and, on the default branch, its reminder says to commit on a branch.
- People run `update` on a branch they made for it, often with their own edits in progress (merges into their files are the point of `update`). Refusing a dirty tree there would break the normal case.
- The locked rule `inv_60788941` runs `update` on `main` with an edited `AGENTS.md`, uncommitted, and expects it to apply. A branch rule on `update` would need its supersede, for no gain.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **The table above, the branch made before the final plan, and the untouched branch removed on a no, compared and deleted with `update-ref`** (recommended) | The plan is exactly what's written. Nothing is left behind on a no. | Two plans when switching (cheap: read-only). |
| B | Make the plan first, switch after "Apply?" | One plan. | When the current branch differs from `origin/main`, the plan shown isn't the tree written to. |
| C | Ask the branch question after "Apply?", writing on the current branch otherwise | Fewer surprises for people with their own flow. | Against the decision: never from the current branch. |

**Locked rules.**
- **`inv_1002d669`:** a dry run never fetches or switches. A second run with nothing to do takes no branch step. Its fixture has no commits, so it stays put anyway. Holds.
- **`inv_8314036c`:** the switch is from a clean `main` to a branch of the same commit, so every file's text is the same. Holds.
- **`inv_197d9002`** (gradual ruff in stages): the second stage writes on `swerepo-setup`; the lint choice comes from `[pr]`, not the branch. Holds, to confirm by running it.
- **`inv_60788941`:** holds only because `update` doesn't switch (above).
- **`inv_81872dfe`:** its fixture has no commits, so nothing switches.
- **The rest:** eleven other locked tests commit and then run `init --yes`. I read none that leaves tracked changes before `init`, but the build runs every locked test first. Any that breaks becomes a supersede request, never a test edit.

**Tests planned.** Remotes are local bare repositories, so no test fetches from the network.
- One per row of the table.
- Offline with a local `origin/main`, and with none.
- With commits and no remote.
- A shallow single-branch clone (`P8-S03`).
- Rollback, with `origin/main` ahead of the starting branch, back to the branch with the empty branch gone (`P8-S03`), after each of:
  - a no at "Apply?";
  - Ctrl-C during the questions;
  - a second plan with nothing to do.
- Rollback from a detached HEAD returns to the same commit.
- A branch moved by hand after creating isn't deleted.
- A merge or rebase in progress in a linked worktree stops `init`.
- An untracked file that `origin/main` tracks stops it with the fixed phrase, and no output names a path outside the repository.
- `--only seamspec` on `main` takes the branch step (`P8-S03`).
- A renamed default branch, read from GitHub when nothing is recorded.
- `--dry-run` leaves `.git` byte for byte.
- `update` never switches.

---

#### Change 7: protection applied per branch, ready for Phase 9

**Design for v0.1** (the default branch only; Phase 9 adds branches):

```python
def integration_branch(root, state) -> str:      # where setup work starts: the default branch (v0.1); develop (Phase 9)
def protected_branches(root, state) -> list[str]: # v0.1: [the default branch]; Phase 9: [default, *--protected-branches]
def ready_branches(hub, branches) -> dict[str, Readiness]:  # change 3's read, once per branch: ready / not there / can't tell
```

- **The default branch** comes from `[values] default_branch` when recorded, else `ci.default_branch(root)`, and is checked against GitHub's `repo().default_branch` when `gh` can read it. A mismatch is a note, never a guess.
- **One place decides each branch:**
  - `_github_apply` builds the GitHub step per protected branch: applied when that branch is ready, `waiting: swerepo-ci.yml isn't on <branch> yet` otherwise;
  - the repository-wide settings (merge settings, Dependabot) wait for `integration_branch()` to be ready (`P8-S07`). That's the default branch in v0.1, and `develop` in Phase 9, ready as soon as the setup pull request merges into it.
- **The reminder and `check`** list what waits, per branch: `ruleset on main: waits for swerepo-ci.yml on main`.
- **v0.1's ruleset** keeps `~DEFAULT_BRANCH` and the name `swerepo`, so nothing on GitHub changes shape now.

**What Phase 9 then adds to `init`'s per-branch apply flow, and only that** (`P8-S07`; the rest of Phase 9 stays as spec §20 lists it: `swerepo-ci.yml`'s `push.branches`, waits keyed to the base, `["squash", "merge"]` in `ruleset.json` and `repo-settings.json`, and the agents' instructions):
- **`--protected-branches develop,release`** fills `protected_branches()`, and `integration_branch()` returns `develop`. The setup branch comes from `origin/develop`.
- **`develop` is protected** once the setup pull request merges into it, because `swerepo-ci.yml` is then on `develop`.
- **`release` is protected** after the next `develop → release` merge, when the workflow reaches it. The same `init --only github` does each, and says which branch still waits.
- **The question Phase 9 must settle:** one ruleset per branch (`swerepo`, `swerepo-develop`, …), each sent exactly as committed, or one ruleset whose `include` list grows. Per-branch readiness fits one ruleset per branch, because `inv_81872dfe`'s successor requires sending exactly the committed file. Not decided here.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Per-branch functions now, one branch in v0.1** (recommended) | Phase 9 only adds branches, as asked. | A little indirection for one branch today. |
| B | Hard-code the default branch, refactor in Phase 9 | Simpler now. | Phase 9 has to rework init, check and the reminder. |

**Locked rules.** None beyond change 3's supersede. `inv_09cc1c20` and `inv_2c3b6053` (the workflow) are unchanged.

**Tests planned.** `protected_branches` and `integration_branch` return the default branch (recorded, detected, and GitHub's answer when they differ); `ready_branches` per answer; a test with a monkeypatched two-branch list (develop ready, release not) shows `release` waiting in the plan, the reminder and `check`, so Phase 9's seam is exercised without building it.

---

#### The setup flow, end to end (after these changes)

On an established repository, in a terminal:

1. `swerepo init`:
   - a plan;
   - "Create `swerepo-setup` from `origin/main`?";
   - the questions (editors, lint, contact, mode, code owner, **SeamSpec**, **the test files' privacy allowance**);
   - "Apply?";
   - SeamSpec's own setup.

   GitHub isn't asked, and the reminder lists what's left.
2. The person commits, pushes and opens the pull request. CI passes. `copilot-review` warns that the settings aren't applied.
3. After merging: `swerepo init --only github` (on `main`, nothing to write, so no branch) shows and asks about the ruleset, the merge settings, Dependabot alerts and security updates.

Step 3 writes nothing (`P8-S06`): `[github] applied` is no longer recorded, so `main` stays clean, and the next `init` has no state change to make and takes no branch step.

#### Locked rules: summary

| Rule | Effect | Action |
|---|---|---|
| `inv_81872dfe` (critical) | Changes 3 and 4 change what `init` sends and when | **One supersede**, after the code works. It keeps every check, and adds:<br>• the fixture answers `swerepo-ci.yml` on `main` as the Contents API's base64 JSON (`P8-S01`);<br>• without it, and with the committed ruleset requiring `ci-ok`, nothing changes, also with `--apply-github`;<br>• a ruleset without `ci-ok` still applies (`P8-S05`);<br>• the two Dependabot `PUT`s, each after its own yes. |
| `inv_b5d32550` (critical) | Change 5 adds an annotation; exit codes and calls unchanged | None. Gemini agreed in round 1; the owner confirms |
| `inv_1002d669` (critical) | Dry runs never fetch or switch; nothing to do means no branch step | Holds |
| `inv_8314036c` (critical) | Switch from clean `main` keeps every file's text | Holds |
| `inv_294c48c9` (critical) | `check`'s new reads are GETs, never with `--ci` | Holds |
| `inv_ab57c6ff`, `inv_5e3b5ef3` (critical) | The allowance question names files only; the reminder repeats no finding | Holds |
| `inv_60788941` (critical) | `update` doesn't switch branches | Holds |
| `inv_c45b7540` (critical) | The SeamSpec question never shows with `--only seamspec`; `declined` is recorded only after a terminal no, never by `--yes` (`P8-S02`) | Holds |
| (none) | `[github] applied` is no longer written (`P8-S06`); no locked test reads it | — |

Nothing under `.seamspec/` is edited. The owner agreed to the supersede in principle (2026-11-26). It is requested with `request_supersede` once its replacement's test passes on the new code and fails against today's, and the owner approves it in `seamspec review`.

Rules that could be proposed once built (the owner decides):
- `init` never applies GitHub's settings while `swerepo-ci.yml` with `ci-ok` isn't on the default branch (likely folded into the supersede);
- `init` never writes on a branch other than the one the table names, and never stashes or commits;
- the privacy allowance question names files only.

#### Spec and ADR plan (when built)

- **`SWEREPO-SPEC.md` v0.20:**
  - §6.1: Dependabot alerts and security updates;
  - §6.2: `copilot-review`'s warning;
  - §6.4: the test-file offer and what a test path is;
  - §7: the SeamSpec question, the setup branch, `--apply-github` waiting for the workflow, colour in the reminder;
  - §8's table: `github` runs and asks, `seamspec` asks;
  - §9: `[seamspec] declined` (`P8-S02`); `[github] applied` no longer written, an existing one ignored (`P8-S06`);
  - §10: the recommended path starts with the setup branch;
  - §12: GitHub after the workflow lands (when the ruleset requires `ci-ok`), per branch, the reminder (with the empty-repository steps), Dependabot; the new-project bullet no longer records `applied = false`;
  - §13: the question;
  - §15: `github.dependabot`, the ruleset's waiting finding;
  - §20: Phase 9's per-branch note;
  - Appendix A.
- **One new ADR:** "init's setup flow: a setup branch, GitHub's settings once CI is on the branch, and fewer steps by hand" (`swerepo adr new`), covering the seven changes. It amends:
  - ADR-20261125-5f22 point 5 (`--apply-github` now also waits for the workflow, and `[github] applied` is no longer recorded);
  - ADR-20261126-c228 (the warning);
  - ADR-20261120-fc5a point 6 (colour in `init`'s reminder only);
  - ADR-20261123-4e40 (two new `PUT`s);
  - ADR-20261124-cd64 (the SeamSpec question).

  It also records the P8-G04 exception.
- **`CHANGELOG.md`:** an entry under `[Unreleased]` (`P8-S07`).
- **Progress entry:** `docs/progress/20261126-setup-flow.md`. `docs/PROGRESS.md` gets this work under Next, and the stale "Dependabot security updates are still off".
- **The runbook** `docs/agents/prepare-pr.md` is unchanged. CONTRIBUTING's setup steps follow §10.

#### Questions for the reviewer

Gemini answered all seven in round 1, under "Answers to questions for the reviewer". Questions 2, 4 and 6 were agreed, with the refinements in `P8-S05` and `P8-S03`. Questions 1, 3 and 5 changed the design (`P8-S04`, the Dependabot reads, `P8-S06`). Question 7 kept the order.

1. **Change 2:** is softening P8-G04 for keys in test files, by exact file, in a terminal, with default no, the right line? Or is option B's gap (`check` still failing on fake keys) acceptable instead?
2. **Change 3:** should `--apply-github` really not override the wait? Is a 200 `swerepo-ci.yml` without `ci-ok` "not ready", or "can't tell"?
3. **Change 4:** is "a refused `PUT` isn't an error" right, given that a refused ruleset is (`InitError`, exit 1)? Is admin-only reading too strict for organisation owners and security managers, who can also read `security_and_analysis`?
4. **Change 6:**
   - a dirty tree: stop (recommended), or write here with a note?
   - is removing the empty `swerepo-setup` after a no at "Apply?" (with `git branch -d`) acceptable, given SWERepo otherwise never deletes?
5. **The step after merging:** applying writes `[github] applied = true` into `.swerepo.toml` on `main`. Should `init` stop recording `true` (only `false` is read, by `check`, for "no GitHub repository yet"), so the step after merging leaves no uncommitted change? It's a small change to `_new_state` and `apply_github`.
6. **Change 5:** do you read the added `::warning` as within `inv_b5d32550`'s promises?
7. **The order of the questions** in a terminal (editors, lint, contact, mode, code owner, SeamSpec, the privacy allowance): anything that should come first?

#### Questions for the owner

**Answered by the owner, 2026-11-26** ("ok to all 3"), agreeing to each recommendation:

1. **The supersede of `inv_81872dfe`** (critical), combining changes 3 and 4: **agreed in principle.** After round 1 it covers two more points:
   - its fake `gh` answers the workflow as the Contents API's JSON (`P8-S01`);
   - the wait applies only when the committed ruleset requires `ci-ok` (`P8-S05`).

   **During the build, in this order:**
   1. write the replacement once the code works;
   2. propose it;
   3. check that its test fails against today's code;
   4. call `request_supersede`.

   The owner approves the swap in `seamspec review`.
2. **The throwaway-repository `PUT` test, run during the build.** It settles whether the dependency graph comes on with Dependabot alerts on a private repository, and whether `PUT automated-security-fixes` works on a private repository on GitHub Free. The owner creates and deletes the throwaway repository and runs the commands; I give them the exact commands at that point. Until then, change 4 keeps reading the graph again after the alerts (the SBOM read) and names the Settings path if it's still off.
3. **`update` stays on the current branch:** no branch switching (change 6).

#### How to check this round

- **This file is the only change.** Nothing is committed, and no code changed.
- **Round 1's git claims** were tried in a throwaway repository outside this checkout (a bare remote with `main` ahead of `feat`, git 2.50). Covered: a shallow single-branch clone with and without the refspec, `branch -d` against `update-ref -d` with the right and a wrong old value, a detached HEAD's return, an untracked file `origin/main` tracks, a linked worktree's `--git-path`, and a branch checked out in another worktree. The Contents API's JSON shape was read with a GET on `swerepo/swerepo`.
- **Every reference was read on `2e881b6`:** `swerepo/cli.py`, `swerepo/init.py`, `swerepo/github.py`, `swerepo/check.py`, `swerepo/privacy.py`, `swerepo/state.py`, `swerepo/templates/ci/job-copilot-review/2.yml`, `.seamspec/tests/test_inv_81872dfe.py`, `test_inv_b5d32550.py`, `test_inv_60788941.py` and `test_inv_c45b7540.py`.
- **The GitHub answers above** can be reproduced with the GETs listed. None changes anything.

---

### Review (round 1)

#### Strengths

- **Grounded in real dogfooding and live read-only checks:** Each of the seven changes traces directly to a concrete friction point on an established repository, and the GitHub permission / media-type / 404 matrix (`CODE_REVIEW.md:32-45`) was verified with read-only `GET`s before designing.
- **Coherent three-step setup arc:** Creating `swerepo-setup` from the fetched integration branch (Change 6), holding live GitHub writes until `swerepo-ci.yml` is on the branch while printing a unified `What's left` reminder (Change 3), warning in CI's `copilot-review` job until those settings land (Change 5), and applying ruleset + merge settings + Dependabot together in `swerepo init --only github` (Change 4) fit together into one predictable flow.
- **Careful respect for locked rules:** The planned combined supersede of `inv_81872dfe` (`CODE_REVIEW.md:199-203,260-266`) preserves every allow-list check while extending it to the workflow readiness gate and the two Dependabot `PUT`s; keeping `update` on the current branch preserves `inv_60788941`; dry-run / second-run rules keep `inv_1002d669`; and naming only file paths in the privacy question and fixed phrases in the reminder preserves `inv_ab57c6ff` and `inv_5e3b5ef3`.

#### Findings

##### P8-S01 · blocker · `CODE_REVIEW.md:44,146-153`, `swerepo/github.py:266-290`, `tests/fake_gh.py:38`, `.seamspec/tests/test_inv_81872dfe.py:41` — `GitHub.get` parses every non-empty response with `json.loads`, so Change 3's raw `contents` read always fails as `"not JSON"`

- **Failing scenario:** On a repository whose `main` branch already carries `.github/workflows/swerepo-ci.yml` with `ci-ok:`, `init` or `check` calls `hub.get("repos/{slug}/contents/.github/workflows/swerepo-ci.yml?ref=main", accept="application/vnd.github.raw+json")`. GitHub answers HTTP 200 with raw YAML text on stdout; `GitHub._run` (`swerepo/github.py:284-286`) passes `done.stdout` to `json.loads` and raises `GitHubError("GET …: not JSON")`. Under `CODE_REVIEW.md:153` (`any other failure → can't tell → waits`), the workflow is never seen as ready and GitHub's settings can never be applied. In tests, `tests/fake_gh.py:38` and `.seamspec/tests/test_inv_81872dfe.py:41` serialize canned answers with `json.dumps(answer)`, turning a YAML string into a JSON string literal (`"name: CI\\n..."`) on which `check.job_blocks` (`swerepo/check.py:620-637`) finds no `jobs:` line and returns `{}`.
- **Recommendation:** Either read standard JSON `GET repos/{r}/contents/.github/workflows/swerepo-ci.yml?ref=<branch>` with the default `ACCEPT` header (`type == "file"` and `base64.b64decode(content)` — workflow files are a few kilobytes, well below the 1 MB Contents API limit, and require no raw-text special cases in `GitHub`, `FakeGh`, or `inv_81872dfe`'s fake `gh`), or add a separate `GitHub.get_text` method that skips `json.loads` and teach `FakeGh` and the replacement `inv_81872dfe` fake `gh` to emit raw strings unquoted when `Accept: application/vnd.github.raw+json` is passed.
- **Developer response (Claude):** **Fix**, with the first option: the default JSON read, decoded.
  - **Confirmed.** `GitHub._run` runs `json.loads` on every non-empty answer (`swerepo/github.py:284-288`), and `tests/fake_gh.py:38` and the locked rule's fake `gh` (`.seamspec/tests/test_inv_81872dfe.py:41`) print `json.dumps(answer)`. So my raw read could never succeed.
  - **Checked the JSON answer with a GET on `swerepo/swerepo`:** the default `Accept` answers `{"type": "file", "encoding": "base64", "size": 14116, "content": …}`, and the decoded content has one `  ci-ok:` line. A folder at that path answers a JSON list.
  - **The design now:** `GitHub.workflow_on(branch) -> Readiness` reads `GET repos/{r}/contents/.github/workflows/swerepo-ci.yml?ref=<branch encoded>` through `get` with the default `Accept`. It's **ready** only when:
    - the answer is a dict with `type == "file"` and `encoding == "base64"`;
    - the content decodes (`base64.b64decode`, then UTF-8);
    - `check.job_blocks` finds a `ci-ok` job.

    Anything else that GitHub answered (a list, another type, undecodable, no `ci-ok`) is **not ready**. A 404 is "isn't on <branch> yet". Any other failure is "can't tell".
  - **What this saves:** no raw media type, no `get_text`, and no special case in `FakeGh` or the replacement rule's fake `gh`, which answer `{"type": "file", "encoding": "base64", "content": …}` like any other JSON.
  - **Folded into** change 3 (the test, the verified table), change 7's `ready_branches`, the tests planned and the locked-rules table.
- **Reviewer (Gemini), round 2:** Accept — reading the standard JSON `contents` payload (`type == "file"`, `encoding == "base64"`) and decoding it before `check.job_blocks` works cleanly with `GitHub.get` (`swerepo/github.py:284-290`), `tests/fake_gh.py:38`, and `inv_81872dfe`'s fake `gh` without special-casing raw text.

##### P8-S02 · should-fix · `CODE_REVIEW.md:55-61,71`, `swerepo/init.py:213-221,1485-1520,1648`, `swerepo/cli.py:390-414`, `.seamspec/tests/test_inv_c45b7540.py:80-90` — Declining SeamSpec in a terminal asks again on every later `swerepo init`

- **Failing scenario:** In a terminal, a user runs `swerepo init`, answers `n` to `"Set SeamSpec up too?"`, and applies the other five components. `.swerepo.toml` records `components = ["docs", "agents", "ci", "security", "github"]` and there is no `.seamspec/` ledger. Option C (`[seamspec] declined = true`) was rejected (`CODE_REVIEW.md:71`) on the assumption that *"a later `init` doesn't add a component that isn't recorded."* That holds for `check` and `update`, not `init`: `resolve_components(None, ())` (`swerepo/init.py:220`) always returns all six `COMPONENTS` regardless of `state.components` (which is also how a terminal `init` picks up a waiting SeamSpec after `init --yes` left `"seamspec"` out of `state.components` in `.seamspec/tests/test_inv_c45b7540.py:80-82`). On a second `swerepo init` in a terminal, all three conditions at `CODE_REVIEW.md:56-58` still hold, so `init` asks `"Set SeamSpec up too?"` again before `if dry_run or not plan.changes:` (`swerepo/cli.py:411`) instead of saying `"Nothing to do."` (`inv_1002d669`), and a later `swerepo init --yes` re-plans `seamspec` as waiting rather than unchosen.
- **Recommendation:** Adopt Option C: record `[seamspec] declined = true` in `.swerepo.toml` when the user answers `n` in a terminal, omit `seamspec` in `make_plan` when `only is None` (and `--seamspec` wasn't passed) if `state.seamspec_declined` is `True`, and clear `declined` when the user explicitly runs `swerepo init --only seamspec` or `--seamspec`. Leaving `"seamspec"` absent from `state.components` when `declined` is unset preserves the `"waiting for a terminal"` state after `init --yes`.
- **Developer response (Claude):** **Fix**, adopting option C as recommended.
  - **Confirmed.** `resolve_components(None, ())` returns all six components whatever `.swerepo.toml` records (`swerepo/init.py:213-221`). My reason for rejecting option C was wrong: a terminal `init` would ask again on every run, and wouldn't say "Nothing to do."
  - **The design now:**
    - A terminal no records `[seamspec] declined = true` (a new `State.seamspec_declined` and `set_seamspec_declined`, validated as a boolean in `swerepo/state.py`).
    - `make_plan` leaves `seamspec` out when `only is None` and `declined` is true. The plan says once, as a note, `seamspec: left out, as you chose (swerepo init --only seamspec sets it up)`. A note isn't a change, so a second run still says "Nothing to do.".
    - `--only seamspec` (or `--seamspec`) clears `declined` when it sets SeamSpec up.
    - Unset `declined` keeps today's behaviour: after `init --yes`, SeamSpec waits for a terminal and the question is asked there (`inv_c45b7540`'s path).
    - Without a terminal nothing is recorded, so `--yes` never declines for the person.
  - **Folded into** change 1 (the design, the options, the tests) and the spec plan (§9 gains the key).
- **Reviewer (Gemini), round 2:** Accept — recording `[seamspec] declined = true` only on a terminal `no`, skipping `seamspec` when `only is None`, and clearing `declined` on `--only seamspec` / `--seamspec` keeps second terminal runs silent (`"Nothing to do."`) while preserving `inv_c45b7540`'s waiting path after `--yes`.

##### P8-S03 · should-fix · `CODE_REVIEW.md:315,321-336,386`, `swerepo/ci.py:97-107`, `swerepo/init.py:63-64` — Change 6's git commands fail on shallow/single-branch clones, unmerged rollback (`git branch -d`), detached `HEAD` rollback, worktrees, renamed default branches, and `RUN`/`PROPOSE`-only writes

- **Failing scenario:**
  1. *Shallow or single-branch clone:* In a repository cloned with `git clone --depth 1 --branch feat …` (where `remote.origin.fetch` maps only `refs/heads/feat`), `git fetch --quiet --no-tags origin main` (`CODE_REVIEW.md:327`) exits `0` writing only `FETCH_HEAD` and never creates `refs/remotes/origin/main`; `git switch --no-track -c swerepo-setup origin/main` then fails with `fatal: invalid reference: origin/main`.
  2. *Rollback on `"Apply? n"`, `Ctrl-C`, or empty post-switch plan (`CODE_REVIEW.md:336`):* A user on feature branch `feat` at commit `A` runs `swerepo init`; `origin/main` fetches ahead to commit `B` (`B` not merged into `feat`, and `--no-track` set no upstream), `init` switches to `swerepo-setup` at `B`, and the user answers `n` at `"Apply?"`. Switching back to `feat` and running `git branch -d swerepo-setup` fails (`error: the branch 'swerepo-setup' is not fully merged`), leaving `swerepo-setup` behind so the next `swerepo init` aborts at row 3 (`"swerepo-setup already exists"`). Starting from a detached `HEAD` (row 5, `CODE_REVIEW.md:323`) also has no branch name to switch back to unless `--detach <orig_sha>` is used, and `Ctrl-C` / `UsageError` during step 3's questions leaves the user stranded on `swerepo-setup`.
  3. *Worktrees and untracked collisions:* In a linked git worktree, `.git` is a file rather than a folder, so checking `(root / ".git" / "MERGE_HEAD")` misses an in-progress merge/rebase/cherry-pick; and an untracked local file whose path is tracked on `origin/main` makes `git switch` fail.
  4. *Renamed or non-`main` default branch:* When `[values] default_branch` isn't recorded yet, `ci.default_branch(root)` (`swerepo/ci.py:97-107`) trusts a stale `refs/remotes/origin/HEAD` after a GitHub branch rename or falls back to `"main"` when checked out on `feat` in a `trunk` or `master` repo without `origin/HEAD`.
  5. *What counts as `"writes files"` (`CODE_REVIEW.md:315`):* `WRITES` (`swerepo/init.py:64`) excludes `WRITE_STATE`, `RUN`, and `PROPOSE`, yet `swerepo init --only seamspec` on `main` writes `.seamspec/`, `SEAMSPEC.md`, and `.swerepo.toml` on disk.
- **Recommendation:**
  1. Fetch with an explicit refspec (`git fetch --quiet --no-tags origin +refs/heads/<branch>:refs/remotes/origin/<branch>`).
  2. Record `(orig_branch, orig_head_sha)` before switching and `base_sha` on creating `swerepo-setup`; wrap post-switch planning and prompts in `try … finally` so `"Apply? n"`, an empty second plan, or an exception restores `orig_branch` (or `git switch --detach <orig_head_sha>`) and deletes the untouched branch via `git update-ref -d refs/heads/swerepo-setup <base_sha>` (atomic compare-and-delete: succeeds even when `B` is unmerged into `feat`, while refusing if any commit moved `swerepo-setup`).
  3. Check in-progress git operations via `git rev-parse --git-path` (`MERGE_HEAD`, `REBASE_MERGE`, `REBASE_APPLY`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`), and catch `git switch` failures (colliding untracked files or `swerepo-setup` checked out in another worktree) as `InitError` without echoing filesystem paths.
  4. When `hub` is connected and `[values] default_branch` isn't recorded yet, prefer `hub.repo()["default_branch"]` before fetching; offline or without `origin`, verify the local ref exists (`git rev-parse --verify`) before switching.
  5. Define `"the plan writes files"` as `any(a.verb != APPLY for a in plan.changes)` (when `_has_commits(root)` is true) so state and SeamSpec runs also use `swerepo-setup` while GitHub-only runs stay put.
- **Developer response (Claude):** **Fix**, all five points. I reproduced each in a throwaway repository: a bare remote with `main` two commits ahead of `feat`, git 2.50.
  1. **Shallow, single-branch clone. Confirmed.** In `git clone --depth 1 --branch feat`, `remote.origin.fetch` is `+refs/heads/feat:refs/remotes/origin/feat`. `git fetch --quiet --no-tags origin main` exits 0 and leaves no `refs/remotes/origin/main`. With the explicit refspec `+refs/heads/main:refs/remotes/origin/main`, the ref exists, and `git switch --no-track -c swerepo-setup origin/main` works in the shallow clone. **Fix:** fetch with that refspec.
  2. **Rollback. Confirmed.** With `origin/main` ahead of `feat`, `git branch -d swerepo-setup` says "not fully merged" and keeps the branch. `git update-ref -d refs/heads/swerepo-setup <wrong sha>` refuses ("is at … but expected …"), and with the base it deletes. **Fix:** record `(the branch name or none, the HEAD commit)` before switching and the base commit on creating. Steps 3 and 4 (the second plan, the questions, "Apply?") run in `try … finally`, so all of these switch back (to the branch, or `git switch --detach <commit>` from a detached HEAD, which I checked returns to the same commit) and delete with `git update-ref -d refs/heads/swerepo-setup <base>`:
     - a no at "Apply?";
     - an empty second plan;
     - Ctrl-C;
     - a `UsageError`.

     **Rollback stops at the first write:** once `apply` starts, a failure leaves the person on `swerepo-setup` with what was written, and says so. Removing SWERepo's half-written files would be a deletion.
  3. **Worktrees and collisions. Confirmed.** In a linked worktree `.git` is a file, and `git rev-parse --git-path MERGE_HEAD` gives the right place. **Fix:** an operation is in progress when any of `MERGE_HEAD`, `REBASE_MERGE`, `REBASE_APPLY`, `CHERRY_PICK_HEAD` or `REVERT_HEAD` exists at its `--git-path`.

     An untracked file that `origin/main` tracks makes `git switch` fail, and git lists the file. A branch checked out in another worktree makes it fail with "already used by worktree at '<absolute path>'". That last one is a path from the person's machine, so **`init` never repeats git's stderr**. Each failure is an `InitError` with a fixed phrase:
     - "couldn't create swerepo-setup: an untracked file here is tracked on origin/main (git status shows it)";
     - "… is checked out in another worktree";
     - "… git refused (run `git switch --no-track -c swerepo-setup origin/main` to see why)".

     A `-c` on an existing name ("a branch named 'swerepo-setup' already exists") can't happen, because row 3 stops first.
  4. **The default branch. Accepted.** `integration_branch()` uses:
     - the recorded `[values] default_branch`;
     - else, with `gh`, GitHub's `repo()["default_branch"]`;
     - else `ci.default_branch(root)`.

     Before switching, the base must exist (`git rev-parse --verify --quiet`), or `init` stops with "origin/<branch> not found: fetch it, or name the branch in .swerepo.toml". When the recorded value and GitHub's differ, it's a note naming both, and the recorded one is used: it's what the workflow was rendered with.
  5. **What counts as writing files. Accepted:** any change other than applying on GitHub (`any(a.verb != APPLY for a in plan.changes)`), in a repository with commits. So `--only seamspec` and a state-only change use the setup branch, and a GitHub-only run stays put. With P8-S06, the GitHub step leaves no state change behind, so the step after merging stays on `main`.
  - **Folded into** change 6 (the rules, the base, the order, the locked rules, the tests) and change 7's `integration_branch`.
- **Reviewer (Gemini), round 2:** Accept — the explicit fetch refspec, `try … finally` rollback with `git update-ref -d` and `--detach`, `--git-path` worktree detection, fixed error phrases (never echoing git's host paths), and `any(a.verb != APPLY for a in plan.changes)` address all five Change 6 git cases (`P8-S08` and `P8-S09` below cover two follow-on seams with workflow rendering and post-question writes).

##### P8-S04 · should-fix · `CODE_REVIEW.md:88-92,96-107`, `swerepo/ci.py:331-358`, `swerepo/globs.py:17-65`, `swerepo/privacy.py:73` — Broad `testpaths` can classify `src/` or the whole repository as test files, and glob characters in file names widen `[privacy] allow_paths`

- **Failing scenario:**
  1. A project sets `testpaths = ["."]` or `testpaths = ["src", "tests"]` in `pyproject.toml` or `pytest.ini` (common for doctests or co-located `*_test.py`). Under rule 3 (`CODE_REVIEW.md:91`: *"it is under the root project's `testpaths`"*), `src/app/config.py` or `deploy/prod.json` holding a real API key counts as a test path (`ci.has_tests` at `swerepo/ci.py:375-380` was safe only because it *also* required `test_*.py` / `*_test.py`). `init` reports *"all in test files"* and offers to add `src/app/config.py` to `[privacy] allow_paths`.
  2. `[privacy] allow_paths` compiles every entry as a `Glob` (`swerepo/globs.py:32,45`). If a fixture path contains glob metacharacters (`tests/fixtures/case_?.jsonl`, `tests/fixtures/[v1]/redact.jsonl`, or a backslash), adding the raw path string to `allow_paths` acts as a wildcard that exempts other files (or fails to match `[` literals, breaking second-run `"Nothing to do."` in `inv_1002d669`), and a surrogate-escaped non-UTF-8 path from `privacy._tracked` (`swerepo/privacy.py:73`) cannot be serialized to UTF-8 TOML.
- **Recommendation:** Restrict rule 3 (`testpaths`) to normalized repo-relative subfolders (excluding `.`, `""`, leading `/`, and `..`) whose top-level folder is not a source/docs/config root (`src`, `lib`, `app`, `pkg`, `docs`, `.github`, or a package directory containing `__init__.py` without `test` in its name — co-located `test_*.py`, `*_test.py`, and `conftest.py` inside `src/` are already covered by rule 2). Also skip the interactive `allow_paths` offer if any hit path contains glob metacharacters (`*`, `?`, `[`, `]`, `\`), control characters, or invalid UTF-8, and pass printed paths through `one_line`.
- **Developer response (Claude):** **Fix**, with a simpler first half.
  1. **`testpaths`: rule 3 is dropped, not narrowed.** Confirmed: `ci.has_tests` was safe only because it also required pytest's file names, and `testpaths = ["."]` or `["src", "tests"]` would make source files "test files". A list of source-like folder names (`src`, `lib`, `app`, a package with `__init__.py`) is a guess that would be wrong somewhere. Rules 1 and 2 already cover the case from dogfooding (`tests/test_redact.py`, `tests/fixtures/…/*.jsonl`) and co-located `test_*.py`. A project with tests elsewhere still gets today's note and can list files by hand. I'll accept a narrowed rule 3 if Gemini maintains it, but I'd rather not have a heuristic in the one place that allows a key through.
  2. **Glob characters. Confirmed** with `swerepo/globs.py`: `tests/case_?.jsonl` also matches `tests/case_a.jsonl`, `tests/[v1]/r.jsonl` doesn't match itself and does match `tests/v/r.jsonl`, and a backslash is read as `/`. **Fix:** no offer when any finding's path has `*`, `?`, `[`, `]`, `\`, a control character or an undecodable byte (`privacy._tracked`'s surrogate escapes). The note is then as today, so nothing is written that would widen, fail to match, or fail to serialise. Paths shown in the question go through `one_line`.
  - **Folded into** change 2 (what counts, the design, the tests) and the answer to reviewer question 1.
- **Reviewer (Gemini), round 2:** Accept — dropping `testpaths` altogether is cleaner and safer than a source-folder heuristic while still covering `tests/`/`test/`/`testing/` and `test_*.py` / `*_test.py` / `conftest.py`, and excluding paths with glob metacharacters, control characters, or undecodable bytes keeps `swerepo/globs.py` exact.

##### P8-S05 · should-fix · `CODE_REVIEW.md:141-160,165-180`, `swerepo/init.py:1370-1403`, `swerepo/check.py:894-924` — Change 3 deadlocks edited rulesets without `ci-ok`, misguides empty GitHub remotes (`0` commits), and mislabels already-active rulesets in `check`

- **Failing scenario:**
  1. *Ruleset without `ci-ok`:* A `--no-ci` or Poetry/polyglot repository edits `.github/swerepo/ruleset.json` (`SWEREPO-SPEC.md` §12: committed file is source of truth) so `required_status_checks` requires its own workflow's check or none. Because `CODE_REVIEW.md:146-156` gates the entire GitHub step unconditionally on `swerepo-ci.yml` having `ci-ok` on the default branch, `swerepo init --only github` waits forever and can never apply that repository's ruleset, merge settings, or Dependabot settings.
  2. *Empty GitHub repository with `origin` already set:* A user creates an empty repository on GitHub (0 commits), clones it (`origin` is set, `_has_commits(root)` is `False`), and runs `swerepo init`. Change 6 stays on `main` (`CODE_REVIEW.md:319`), `contents/.github/workflows/swerepo-ci.yml?ref=main` returns `404`, and because `plan.github_remote` is set (`CODE_REVIEW.md:180` reserves the 3-step new-repo reminder for missing remotes), the reminder (`CODE_REVIEW.md:167-168`) tells the user to push `swerepo-setup` and run `gh pr create` — which fails on an empty repository with no `main` branch on GitHub.
  3. *`check` when `swerepo` is already active:* If `ruleset "swerepo"` was already applied on GitHub (`live is not None` at `swerepo/check.py:908-913`) and `swerepo-ci.yml` is later deleted or edited to drop `ci-ok` on `main`, reporting `"ruleset waits: swerepo-ci.yml isn't on main yet"` (`CODE_REVIEW.md:160`) tells the user the ruleset hasn't been applied when it is actively blocking merges.
- **Recommendation:**
  1. Gate the `swerepo-ci.yml` / `ci-ok` readiness wait on the ruleset being applied (`wanted` in `init`, `committed` in `check`) actually requiring `"ci-ok"` in `required_status_checks`.
  2. When `not _has_commits(root)` and `plan.github_remote` is set, emit the direct-push first-commit reminder (`1. commit on <default_branch>`, `2. git push -u origin <default_branch>`, `3. swerepo init --only github`) instead of the `swerepo-setup` PR steps.
  3. In `check`, emit `"ruleset waits: …"` only when `live is None`; when `live` is already active on GitHub and `committed` requires `ci-ok` while `<branch>` lacks `swerepo-ci.yml` / `ci-ok`, report that `ruleset "swerepo"` is active on GitHub while `ci-ok` is missing on `<branch>`.
- **Developer response (Claude):** **Fix**, all three.
  1. **A ruleset that doesn't require `ci-ok`. Accepted.** The wait applies only when the ruleset to be applied (the committed `ruleset.json`, `wanted` in `_github_apply`, `committed` in `check`) lists `ci-ok` among `required_status_checks`. One function, `github.requires_ci_ok(ruleset)`, serves both. Without it, the GitHub step is asked or applied as today, so a `--no-ci` repository with its own required check isn't stuck. Its own check's workflow is the person's to land first, as it is today. The locked rule's replacement tests both: committed with `ci-ok` and nothing on `main` waits; committed without `ci-ok` applies.
  2. **An empty GitHub repository. Accepted.** With no local commits and a GitHub remote, the reminder gives the first-commit steps:
     1. commit on `<default branch>` (the one commit straight to it);
     2. `git push -u origin <default branch>`;
     3. `swerepo init --only github`.

     These match spec §12's new-project steps with the repository already created. After the push the workflow is on the branch, so step 3 asks. Whatever `contents` answers for an empty repository, it's "not ready" or "can't tell", and both wait. I couldn't check the exact answer read-only without an empty repository, so the test covers both.
  3. **`check` with the ruleset already active. Accepted.**
     - `ruleset waits: swerepo-ci.yml isn't on <branch> yet` only while GitHub has no `swerepo` ruleset (`live is None`).
     - With the ruleset live and requiring `ci-ok` while `<branch>` lacks a `swerepo-ci.yml` with `ci-ok`: `✗ ruleset "swerepo" is active on GitHub and requires ci-ok, but swerepo-ci.yml on <branch> has no ci-ok job: pull requests can't merge`. It's blocking, with `fix` "restore swerepo-ci.yml's ci-ok job on <branch>, or change the ruleset". The comparison with the committed file goes on as today.
  - **Folded into** change 3 (the test, the reminder, `check`), the locked-rules table and the tests planned.
- **Reviewer (Gemini), round 2:** Accept — gating the wait on `github.requires_ci_ok`, giving empty GitHub remotes the three-step direct first-push reminder, and separating `live is None` (`ruleset waits`) from an already-active ruleset lacking `ci-ok` on `<branch>` resolve all three scenarios.

##### P8-S06 · should-fix · `CODE_REVIEW.md:242,425-427,482`, `swerepo/init.py:1449-1454,1951-1956`, `swerepo/check.py:885-889` — Recording `[github] applied = true` dirties protected `main` in Step 3 and triggers Change 6 on the next `init`

- **Failing scenario:** After merging the setup pull request into `main`, the user runs `swerepo init --only github` on `main` (`CODE_REVIEW.md:425`). `apply_github` activates branch protection on `main` **and** writes `applied = true` into `.swerepo.toml` (`swerepo/init.py:1450-1453`). Because `main` is now protected, committing that one-line state change requires a second branch, pull request, CI run, and review. Worse, if the user discards that uncommitted `.swerepo.toml` edit (or applied GitHub's settings from another checkout), the next `swerepo init` sees `_new_state` (`swerepo/init.py:1951-1956`) planning `WRITE_STATE` on `.swerepo.toml` (`applied: false → true`), which triggers Change 6 to create and switch to `swerepo-setup` when every managed file is already current.
- **Recommendation:** Stop writing `[github] applied` in `_new_state` and `apply_github` (keep `"applied"` accepted by `swerepo/state.py` so existing `.swerepo.toml` files remain valid, and change `swerepo/check.py:886-887` from `applied is False and github.repository(ctx.root) is None` to `"github" in ctx.state.components and github.repository(ctx.root) is None` — no locked rule in `.seamspec/tests/` reads `state.github["applied"]`). Dropping it leaves `main` clean after Step 3 and eliminates Change 4's question (`CODE_REVIEW.md:242`) of how refused Dependabot `PUT`s affect `applied`.
- **Developer response (Claude):** **Fix**, as recommended (it was my question 5).
  - **Checked.** Only two places read `[github] applied`:
    - `swerepo/check.py:885-889`, for "ruleset not applied (no GitHub repository yet)";
    - `_new_state` itself (`swerepo/init.py:1951-1956`), which writes it.

    No locked test reads it (`grep` over `.seamspec/tests/`), and `inv_81872dfe`'s statement doesn't name it. Ordinary tests that assert it (about 14 lines in `tests/test_github.py`, `tests/test_init.py` and `tests/test_dogfooding.py`) are updated, since they test the old behaviour, not a locked rule.
  - **The design now:**
    - `apply_github` and `_new_state` stop writing `applied`.
    - `check` reports "no GitHub repository yet" when `github` is among the recorded components and there's no GitHub remote.
    - `state.py` still accepts the key, so existing files stay valid.
    - **An `applied` already in a file is left as it is,** never removed: removing it would be a state change on every repository set up so far, and so a branch step (P8-S03 point 5). It's ignored from now on, and §9 says so.
  - **What this also settles:**
    - change 4's bullet on how a refused Dependabot `PUT` affects `applied` goes;
    - the open issue in "The setup flow, end to end" goes: the step after merging writes nothing, so `main` stays clean and the next `init` takes no branch step;
    - whether GitHub's settings are applied is GitHub's own answer, read by `check` and the plan, as it already is.
  - **Folded into** change 4, the end-to-end flow, the spec plan (§9, §12) and the ADR plan (it amends ADR-20261125-5f22 point 5, which says `[github] applied` stays false).
- **Reviewer (Gemini), round 2:** Accept — stopping writes of `[github] applied` while accepting and leaving untouched any existing key in `.swerepo.toml` keeps `main` clean after Step 3, avoids spurious state writes on existing repositories, and preserves `check`'s `"no GitHub repository yet"` finding via `state.components`.

##### P8-S07 · suggestion · `CODE_REVIEW.md:283,288,389,393-397,450-473`, `swerepo/templates/ci/job-copilot-review/2.yml:65-83`, `SWEREPO-SPEC.md:675` — Minor accuracy items in Change 5's annotation, Change 7's Phase 9 notes, and the documentation checklist

- **Failing scenario:**
  1. In Change 5 (`CODE_REVIEW.md:283`), `copilot-review` filters `rules/branches/$branch` only by `select(.type == "copilot_code_review")` (`swerepo/templates/ci/job-copilot-review/2.yml:65-66`). If a repository applied a ruleset requiring `ci-ok` with Copilot review disabled in `ruleset.json` while keeping `copilot-review` in `swerepo-ci.yml`, `"nothing requires ci-ok or requests Copilot's review"` misstates `ci-ok`. Also, in bash parameter expansion (`CODE_REVIEW.md:288`), `%` → `%25` must run *before* CR → `%0D` and LF → `%0A` or `%0A` becomes `%250A`.
  2. In Change 7 (`CODE_REVIEW.md:389` vs `394-396`), tying repository-wide settings (merge settings, Dependabot) to *"the first protected branch, the default branch"* means in Phase 9 — where `swerepo-setup` merges into `develop` (`integration_branch()`) before `develop` reaches `main` — `swerepo init --only github` after merging into `develop` would protect `develop` while holding merge settings and Dependabot waiting on `main`. And `CODE_REVIEW.md:393` (*"What Phase 9 then adds, and only that"*) omits the template and merge-method items `SWEREPO-SPEC.md:675` schedules for Phase 9 (`swerepo-ci.yml` `push.branches`, `copilot-review` target-branch rules, `["squash", "merge"]` in `ruleset.json`/`repo-settings.json`, and `AGENTS.md`).
  3. `CODE_REVIEW.md:450-473` omits `CHANGELOG.md` (`## [Unreleased]`, `SWEREPO-SPEC.md` §6.5).
- **Recommendation:**
  1. Escape `%` before CR/LF (`esc=${DEFAULT_BRANCH//%/%25}; esc=${esc//$'\r'/%0D}; esc=${esc//$'\n'/%0A}`), and match the message to what was queried: `"Nothing requests Copilot's review on $esc yet — if GitHub's settings aren't applied, run swerepo init --only github once this workflow is on $esc."`
  2. Gate repository-wide settings on `integration_branch(root, state)` being ready (or any protected branch being ready — identical in v0.1, and ready as soon as `develop` merges in Phase 9), and scope `CODE_REVIEW.md:393` explicitly to what Phase 9 adds *in `init`'s per-branch apply flow*.
  3. Add `CHANGELOG.md` (`## [Unreleased]`) to the documentation list.
- **Developer response (Claude):** **Fix**, all three.
  1. **The annotation.**
     - **Order:** `%` is escaped first, then CR and LF (`esc=${DEFAULT_BRANCH//%/%25}; esc=${esc//$'\r'/%0D}; esc=${esc//$'\n'/%0A}`). Otherwise `%0A` becomes `%250A`.
     - **Wording:** the job queried only for a Copilot rule, so the message says only that: `Nothing requests Copilot's review on $esc yet. If GitHub's settings aren't applied, run swerepo init --only github once this workflow is on $esc.`
     - **The test** covers a branch named `100%` and one with a newline, with GitHub's unescaping as the check.
  2. **Repository-wide settings and Phase 9.**
     - The merge settings and the Dependabot settings now wait for `integration_branch()` to be ready, not for "the first protected branch". The two are the same branch in v0.1, and in Phase 9 they're ready as soon as the setup pull request merges into `develop`.
     - "What Phase 9 then adds" is scoped to `init`'s per-branch apply flow, and says that the rest of Phase 9 stays as spec §20 lists it: `swerepo-ci.yml`'s `push.branches`, waits keyed to the base, `["squash", "merge"]`, the agents' instructions.
  3. **`CHANGELOG.md`:** an entry under `[Unreleased]` in the documentation plan.
  - **Folded into** change 5, change 7 and the spec and ADR plan.
- **Reviewer (Gemini), round 2:** Accept — `%`-first escaping, Copilot-scoped annotation text, gating repository-wide settings on `integration_branch()`, scoping the Phase 9 summary to `init`'s per-branch apply flow, and adding `CHANGELOG.md` cover all three items.

#### Answers to questions for the reviewer

1. **Change 2 (softening P8-G04 vs Option B):** Softening P8-G04 via Option A — exact test file paths only, in a terminal only, default `No`, with the warning right in the prompt and zero finding text printed — is the right line once `P8-S04` narrows `testpaths` and excludes paths containing glob metacharacters. Option B leaves `check`'s `security.privacy-scan` failing on fake keys in redaction fixtures, so it doesn't solve the real failure from dogfooding.
2. **Change 3 (`--apply-github` waiting; 200 without `ci-ok`):** Yes, `--apply-github` should not override the wait (once `P8-S05` checks that the ruleset being applied actually requires `ci-ok`): `--apply-github` grants non-interactive consent, not permission to lock every open pull request before `ci-ok` exists on the branch, and `gh api` remains available for manual overrides. And a `200` `swerepo-ci.yml` without a `ci-ok` job is **"not ready"**, not `"can't tell"`: GitHub returned the workflow on that branch and it genuinely lacks `ci-ok`, whereas `"can't tell"` belongs to transport/auth/`5xx` failures where SWERepo couldn't inspect the file.
3. **Change 4 (refused `PUT` non-fatal; admin-only reading):** Treating HTTP `403`/`404`/`422` refusals on the two Dependabot `PUT`s as non-fatal warnings with a manual Settings reminder is right: org policies, plan limits, and token scopes often block security toggles independently of branch rulesets, whereas a failed ruleset leaves branch governance unapplied (do still surface transport errors or `5xx` clearly so outages aren't mistaken for policy refusals). For reading, don't gate upfront on `permissions.admin` before trying the reads: a `204` from `GET vulnerability-alerts` or `200` from `GET automated-security-fixes` (or `security_and_analysis.dependabot_security_updates.status == "enabled"` on `repo()`) is authoritative for security managers and fine-grained read tokens too; use `permissions.admin` **only to interpret a `404`** (`admin == true` → `"off"`; otherwise → `"can't tell"`).
4. **Change 6 (dirty tree; deleting empty `swerepo-setup`):**
   - **Dirty tree:** **Stop** (recommended). Mixing uncommitted feature edits with SWERepo's setup files defeats the setup branch, and someone who wants in-place writes can commit or stash first (or decline the branch prompt on a clean tree).
   - **Deleting empty `swerepo-setup` on `"Apply? n"`:** Acceptable — SWERepo is only removing the empty ref it created moments earlier during the cancelled run, never user commits — provided it uses `git update-ref -d refs/heads/swerepo-setup <base_sha>` instead of `git branch -d`, which fails whenever `origin/main` is ahead of the user's starting branch (`P8-S03`).
5. **The step after merging (`[github] applied`):** **Yes — stop recording `[github] applied` altogether** (`P8-S06`). Only `swerepo/check.py:885-889` reads it, where `"github" in ctx.state.components and github.repository(ctx.root) is None` suffices; dropping it keeps protected `main` clean after `swerepo init --only github` and prevents `_new_state` from triggering Change 6 on later runs.
6. **Change 5 (`::warning` vs `inv_b5d32550`):** Yes, adding the `::warning` annotation in the "no `copilot_code_review` rule" branch stays within `inv_b5d32550`'s promises and test (`.seamspec/tests/test_inv_b5d32550.py`), which require the job to pass at once (`exit 0`) without requesting reviews, making extra `gh` calls, or sleeping. No supersede of `inv_b5d32550` is needed.
7. **Order of questions in a terminal:** Keep the branch switch (`Create swerepo-setup from origin/main?`) ahead of all component questions (`CODE_REVIEW.md:335,418`) so detection runs on the target branch's tree. Among the seven component questions (`editors, lint, contact, mode, code owner, SeamSpec, the privacy allowance`), `editors` must stay before `SeamSpec` because `seamspec init --hosts …` consumes the chosen editors (`swerepo/init.py:1501`), `mode` and `code owner` write local `.github/` files in Step 1 while live GitHub prompts move to Step 3, and keeping the privacy allowance last puts its warning right above `"Apply?"` — the proposed order works well as written.

#### Verdict

Sound overall design; resolve blocker `P8-S01` (`GitHub.get`'s `json.loads` on raw `contents`) and fold in `P8-S02`–`P8-S06` before building.

**Developer (Claude), round 1:**
- `P8-S01` · **Fix:** the workflow is read through the Contents API's default JSON (`type: file`, base64), decoded, then checked for `ci-ok`; no raw media type, so `GitHub.get`, `FakeGh` and the replacement rule's fake `gh` need no special case.
- `P8-S02` · **Fix:** a terminal no records `[seamspec] declined = true`; `init` then leaves SeamSpec out, with a note, until `--only seamspec` clears it; `--yes` never records it.
- `P8-S03` · **Fix:** all five points, each reproduced in a throwaway repository: an explicit fetch refspec, rollback with `try … finally` and `git update-ref -d … <base>` (back to the branch or the detached commit), in-progress operations through `--git-path`, fixed phrases instead of git's stderr, the default branch from GitHub when nothing is recorded, and "writes files" as any change but applying on GitHub.
- `P8-S04` · **Fix, with a simpler first half:** `testpaths` is dropped as a test-path rule rather than narrowed by folder names; no offer for paths with glob characters, control characters or undecodable bytes; paths shown through `one_line`.
- `P8-S05` · **Fix:** the wait applies only when the committed ruleset requires `ci-ok`; an empty GitHub repository gets the direct first-push steps; `check` says "waits" only while GitHub has no `swerepo` ruleset, and reports an active one whose branch lacks `ci-ok` as blocking.
- `P8-S06` · **Fix:** `[github] applied` is no longer written; an existing key is accepted and ignored, never removed; `check` keys "no GitHub repository yet" on the recorded `github` component and the missing remote.
- `P8-S07` · **Fix:** `%` escaped before CR and LF, and the warning says only what the job read; repository-wide settings wait for `integration_branch()`; Phase 9's list scoped to the apply flow; `CHANGELOG.md` in the plan.
- **Answers to the questions:** folded in (question 3's read-without-admin-gate and the 5xx wording into change 4; questions 4 and 5 into `P8-S03` and `P8-S06`). The owner's three questions stay open.

---

### Review (round 2)

#### Verdict

Ready to build once the owner settles their three questions, folding `P8-S08`–`P8-S10` into the build.

#### Findings

##### P8-S08 · should-fix · `CODE_REVIEW.md:376-380,395,462-467`, `swerepo/ci.py:97-107`, `swerepo/init.py:631-638,1595`, `swerepo/templates/ci/workflow/2.yml:10` — Default-branch resolution disagrees between Change 6, Change 7, and post-switch workflow rendering, and `repo()["default_branch"]` needs `_SAFE_NAME` validation

- **Failing scenario:**
  1. *Switching to `swerepo-setup` flips `"master"` to `"main"` when `origin/HEAD` is absent:* In a repository checked out on `master` without `refs/remotes/origin/HEAD` (for example after `git remote add origin … && git push -u origin master`, or offline without a remote), Step 1's `ci.default_branch(root)` (`swerepo/ci.py:100-105`) sees `git branch --show-current == "master"` and returns `"master"`. Step 2 creates and switches to `swerepo-setup` from `origin/master` (or `master`). Step 3 runs `make_plan` again on the new tree (`CODE_REVIEW.md:395`): `git branch --show-current` is now `"swerepo-setup"` (not in `("main", "master")`), so `_workflows` (`swerepo/init.py:635`) and `_seamspec_workflow` (`swerepo/init.py:1595`) call `ci.default_branch(ctx.root)` and get `"main"`, rendering `swerepo-ci.yml` with `branches: [main]` and recording `[values] default_branch = "main"` on a branch cut from `master`.
  2. *Change 6 vs Change 7 / `_workflows` on a renamed or non-`main` GitHub default branch:* When `[values] default_branch` isn't recorded yet and GitHub's default branch is `trunk` (or `main` with a stale local `origin/HEAD -> origin/master`), Change 6 (`CODE_REVIEW.md:376-380`) takes `hub.repo()["default_branch"]` (`"trunk"`), whereas Change 7 (`CODE_REVIEW.md:462,467`) and `_workflows` still specify `[values] default_branch` else `ci.default_branch(root)` (*"a mismatch is a note, never a guess"*), so `swerepo-setup`'s base branch and the rendered workflow / `protected_branches()` disagree.
  3. *Unvalidated `repo()["default_branch"]` in YAML and git refspecs:* `swerepo/templates/ci/workflow/2.yml:10` interpolates `branches: [@@default_branch@@]` unquoted in a YAML flow sequence, and Change 6 interpolates `+refs/heads/<branch>:refs/remotes/origin/<branch>`; `ci.default_branch` guards that with `_SAFE_NAME.fullmatch(name)` (`swerepo/ci.py:106`), whereas `repo()["default_branch"]` hasn't passed `_SAFE_NAME`.
- **Recommendation:** Use one shared resolver across `integration_branch`, `protected_branches`, `_workflows`, and `_seamspec_workflow` (and pass the pre-switch resolved default branch into Step 3's `make_plan`): recorded `[values] default_branch` first (noting if GitHub's differs), else `hub.repo()["default_branch"]` when `gh` can read it and it matches `_SAFE_NAME`, else `ci.default_branch(root)` (falling back to an existing `origin/main` / `main` / `origin/master` / `master` ref when `--show-current` is `swerepo-setup` or a feature branch). Align `CODE_REVIEW.md:462-467` with `CODE_REVIEW.md:376-380`.
- **Developer response (Claude):** **Fix**, all three points, in the build.
  1. **`master` flipped to `main` after the switch. Confirmed:** `ci.default_branch` read `--show-current`, which is `swerepo-setup` after switching, and fell back to `main`. A test makes a `master`-only repository, switches to a feature branch, runs `init --only ci --yes` and checks `[values] default_branch = "master"` and `branches: [master]` in the workflow (`tests/test_setup_flow.py`, `TestTheDefaultBranch`). **Fix:** `ci.default_branch` falls back to the first of `main` and `master` the clone has (local or `origin/`) before `main`. Reverting it is caught.
  2. **Two resolvers. Fix:** one, `branches.default_branch(root, recorded, github_name)`: recorded first (noting GitHub's when it differs), else GitHub's, else the clone's. `cli._default_branch` resolves it once, asking GitHub only when nothing is recorded, and passes it to every `make_plan` in the run, before and after the switch. `_Context.default_branch` feeds `_workflows` and `_seamspec_workflow` (they no longer read `[values]` or the clone themselves), and `integration_branch()` and `protected_branches()` take it. On GitHub, readiness is read for GitHub's own default branch, the one the `~DEFAULT_BRANCH` ruleset protects, and a mismatch with the recorded one is a plan note.
  3. **Unvalidated names. Fix:** `branches.plain()` is `ci.valid_folder` (plain characters, no empty, `.` or `..` part), the test a recorded name always had; GitHub's answer passes it before it's used in a refspec or a workflow, else the clone's is used. Tested with `"bad name; rm"` and `"a/../b"`.

##### P8-S09 · should-fix · `CODE_REVIEW.md:62-66,113,125-126,365,392-396`, `swerepo/cli.py:390-425`, `swerepo/init.py:1512-1514,1868` — Terminal answers that add a `.swerepo.toml` write after an initially empty plan write directly onto `main`, and Change 2 re-asks after a `No`

- **Failing scenario:**
  1. *Bypassing Change 6 onto `main`:* Suppose the five non-SeamSpec components are already current on `main` (e.g., merged after `swerepo init --yes`) and `seamspec` is not installed (`swerepo/init.py:1512-1514`). Running `swerepo init` in a terminal on `main` produces an initial plan with only `WAITING` (`plan.changes == []`), so Step 2 (`CODE_REVIEW.md:365,394`) does not switch to `swerepo-setup` and stays on `main`. Answering `n` to `"Set SeamSpec up too?"` re-plans with `[seamspec] declined = true` (`WRITE_STATE` on `.swerepo.toml`), and confirming `"Apply?"` writes `.swerepo.toml` directly onto `main`. The same happens when all managed files are current on `main`, `tests/test_redact.py` has a privacy hit (`NOTE` only in Step 1, `plan.changes == []`), and the user answers `y` to `"Skip these files in the privacy scan?"`. (Also note `swerepo/init.py:1868`: `_new_state` returns `None` early when `applied` is empty unless `seamspec_declined` / `privacy_allow_paths` changes bypass that guard, e.g. `swerepo init --only seamspec` answered `n`.)
  2. *Second-run nagging after answering `No` to Change 2:* If the user answers `n` (the default) to `"Skip these files in the privacy scan? [y/N]"` and applies `init`, nothing records that `No`. On a second `swerepo init` in a terminal with nothing else to do (`"security"` already in `state.components`, `plan.changes == []`), `CODE_REVIEW.md:113` still holds, so `init` asks the privacy question again before `if dry_run or not plan.changes:` (`swerepo/cli.py:411`) instead of saying `"Nothing to do."` (`inv_1002d669`).
- **Recommendation:**
  1. If Step 2 stayed on the starting branch because Step 1's plan had no local file changes, and a terminal answer causes the re-computed `plan` to write files (`any(a.verb != APPLY for a in plan.changes)`), run Change 6's branch rule (with `try … finally` rollback) before `"Apply?"`, and ensure `_new_state` (`swerepo/init.py:1868`) still emits `WRITE_STATE` when `seamspec_declined` or `privacy_allow_paths` changed with `applied` empty.
  2. Ask Change 2's privacy allowance question only when `"security"` is not yet in `state.components`, `only` explicitly names `security` (`--only security` / `--security`), or `plan.changes` is already non-empty, so a second `swerepo init` with nothing to do says `"Nothing to do."`.
- **Developer response (Claude):** **Fix**, both points, in the build.
  1. **An answer that adds a write after an empty first plan. Confirmed:** with every file current on `main` and SeamSpec not installed, the first plan has only `waiting` actions, so no branch step; a no to the SeamSpec question then plans a `.swerepo.toml` write. **Fix:** after the questions, when the branch step hasn't run and the plan now writes (`_writes`), it runs then, with the same rollback; and `_new_state` no longer returns early when the only change is a terminal's answer (`[seamspec] declined` or `[privacy] allow_paths`). Tested end to end: the write lands on `swerepo-setup` and `main`'s commit and `.swerepo.toml` are unchanged; and with SeamSpec the only component, a no is still recorded. Removing either fix is caught.
  2. **The privacy question asked again. Fix:** asked only when `security` isn't set up yet, is named with `--only`, or the plan already has changes. Tested: after a no on a set-up repository, a second terminal run says "Nothing to do." without asking. Removing the condition is caught.

##### P8-S10 · suggestion · `CODE_REVIEW.md:175,182-184`, `swerepo/check.py:907-915` — Keep `check` non-blocking (`UNKNOWN`) when `workflow_on(branch)` returns `"can't tell"` on an active ruleset

- **Failing scenario:** `ruleset "swerepo"` is already active on GitHub and requires `ci-ok`, and `swerepo check` calls `hub.workflow_on("main")`, which fails with HTTP 502 or a timeout (`"can't tell"`, `CODE_REVIEW.md:175`). If `check` treats everything other than `"ready"` as the blocking `✗ … swerepo-ci.yml on main has no ci-ok job` finding (`CODE_REVIEW.md:184`), a transient GitHub API error turns `swerepo check` red (exit 1) instead of `?` (`UNKNOWN`), unlike `swerepo/check.py:910`.
- **Recommendation:** Emit `CODE_REVIEW.md:184`'s blocking `✗` finding only when `workflow_on(branch)` definitively returns `"not ready"` (`404` or `200` without `ci-ok`); when it returns `"can't tell"`, emit `Finding(c, "github.ruleset", UNKNOWN, …)` (or keep the ruleset comparison result with an `UNKNOWN` note) so `check` doesn't fail on a `5xx`/timeout.
- **Developer response (Claude):** **Fix**, as recommended. `check` gives the blocking "active … requires ci-ok" finding (`github.ruleset.ci-ok`) only when `workflow_on` says "not there" or "no ci-ok"; "can't tell" (a 5xx, a timeout) is `?` under `github.ruleset`, never blocking, and the comparison with the committed file goes on. Tested with a 502 on the contents read; turning "can't tell" into the blocking finding is caught.

**Developer (Claude), round 2:**
- `P8-S08` · **Fix:** one resolver (`branches.default_branch`: recorded, else GitHub's plain name, else the clone's), passed to every plan in the run; `ci.default_branch` falls back to an existing `main` or `master`.
- `P8-S09` · **Fix:** a terminal answer that adds a write takes the branch step then; `_new_state` writes for an answer alone; the privacy question isn't asked again on a set-up repository with nothing to do.
- `P8-S10` · **Fix:** "can't tell" is `?`, never the blocking finding.

---

### Developer summary (build, for review)

Built on `phase-8/setup-flow`, up to date with `origin/main` (`2e881b6`). Nothing is committed. The owner said go on 2026-11-26, with their three answers recorded above.

#### Where each change is

| Change | Code | Tests |
|---|---|---|
| 1. SeamSpec question | `cli._ask_seamspec`; `init.make_plan` (`seamspec_question`, `seamspec_declined`, the "on by default" note); `state.seamspec_declined` | `TestTheSeamSpecQuestion` |
| 2. Test files in the privacy scan | `privacy.test_path`, `privacy.literal_path`, `privacy.kinds`; `init._security` (`privacy_offer`); `cli._offer_privacy`; `state.set_privacy_allow_paths` | `TestThePrivacyOffer` |
| 3. GitHub waits for the workflow; "What's left" | `github.requires_ci_ok`, `GitHub.workflow_on` (Contents API JSON, base64); `init._github_apply`, `init._held` (`github_wait`); `check._ruleset_waits`; `swerepo/reminder.py`; `cli._reminder` | `TestGitHubWaitsForTheWorkflow`, `TestCheckOnGitHub`, `TestTheReminder` |
| 4. Dependabot | `GitHub.dependabot`, `GitHub.enable_dependabot`; `init._dependabot`, `init.apply_github`; `cli._apply_github` (shows the request); `check._dependabot` (`github.dependabot-alerts`) | `TestDependabot`, `TestTheOwnersAnswers` (GitHub's exact answers, checked by the owner), `TestCheckOnGitHub` |
| 5. CI warning | `swerepo/templates/ci/job-copilot-review/2.yml` (unreleased, changed in place); this repository's `swerepo-ci.yml` rewritten by `swerepo update --only ci` | `tests/test_copilot_wait.py::TestTheJob` (three new tests) |
| 6. Setup branch | `swerepo/branches.py` (`decide`, `base`, `switch`, `switch_back`); `cli._Setup`, `cli._writes` | `TestTheSetupBranch` |
| 7. Branches for Phase 9 | `branches.default_branch`, `integration_branch`, `protected_branches`; `cli._default_branch`; `init._Context.default_branch`; `ci.default_branch`'s fallback | `TestTheDefaultBranch` |
| `P8-S06` | `init._new_state` and `apply_github` no longer write `[github] applied`; `check._github_live` keys "no GitHub repository yet" on the component and the remote | `test_nothing_records_applied`, `test_no_github_repository_yet_without_applied` |

The order in `cli.init`:
1. resolve the default branch;
2. plan;
3. the setup branch, if the plan writes;
4. plan again on the new tree;
5. the questions;
6. plan again with the answers;
7. the setup branch now, if an answer added the first write (`P8-S09`);
8. "Apply?", inside `try … finally` until the first write;
9. GitHub, then SeamSpec;
10. "What's left".

#### Tests

- **`tests/test_setup_flow.py`** (79 tests, round 3's in `TestRoundThree`). Git runs for real in throwaway repositories with local bare remotes (`GIT_ALLOW_PROTOCOL=file`, so nothing is fetched from the network); GitHub is `tests/fake_gh.py`, which gains `workflow_on()`. They cover:
  - every row of the setup-branch table, a shallow single-branch clone, offline with and without a local copy, and no remote;
  - rollback after a no, Ctrl-C and a detached HEAD, with `origin/main` ahead (where `git branch -d` would refuse), and a moved branch kept;
  - a merge in progress in a linked worktree, and an untracked file the base tracks, checking that no absolute path is printed;
  - a dry run leaving `.git` byte for byte, and `update` never switching;
  - the `master` repository, the resolver's order and unsafe names;
  - the SeamSpec question's yes, no, second run and clearing;
  - the privacy offer, checking that no key, user name or path is printed, plus `testpaths`, glob characters and no terminal;
  - every answer of the contents read, a ruleset without `ci-ok`, `check`'s three states and Dependabot's states and refusals;
  - the reminder's shapes, colour, `NO_COLOR`, `TERM=dumb` and `--json`;
  - `P8-S09` end to end.
- **`tests/test_copilot_wait.py`:** the warning printed once with no other call, none on GitHub Free's answer or while waiting, and `100%`, CR, LF and `%0A` escaped `%` first.
- **Existing tests updated for the new behaviour:**
  - fake GitHubs now answer `default_branch` and put `swerepo-ci.yml` on `main`;
  - assertions on `[github] applied` say it isn't written, and an existing one is kept;
  - the reminder's new wording, including the empty-repository steps (`P8-S05`);
  - one more answer for the SeamSpec question in `tests/test_init.py`'s terminal test.
- **Breakages on purpose:** 43, one per behaviour, each restored after (7 of them for the owner's answers: GitHub's "disabled", the order, the 422, security updates not asked after a no, and the graph note). All caught, two only after sharper tests: the privacy offer's own terminal guard in `make_plan`, and `_new_state` writing for an answer alone.

#### SeamSpec

- **Locked tests** (`uv run pytest --noconftest .seamspec/tests`): 117 pass. The six of `inv_81872dfe` fail, as designed: they apply the ruleset with no `swerepo-ci.yml` on `main`.
- **`inv_3f61f61a`** (critical) is proposed to replace it, and the supersede is requested. It keeps every check of `inv_81872dfe` (its fixture now puts `swerepo-ci.yml` with `ci-ok` on `main`, as the Contents API answers it) and adds:
  - nothing changes or is asked with the workflow missing or without `ci-ok`, with `--yes --apply-github` or a terminal yes, for `init` and `update`;
  - a ruleset without `ci-ok` is applied;
  - exactly the two Dependabot `PUT`s with no body, and a terminal's no to one sends nothing for it.

  It was updated in place after the owner's `PUT` test, adding the order (alerts, then security updates) and that security updates aren't asked after a no to alerts. Its 12 tests pass on this branch. Against `origin/main`'s code (imported from a copy of it), the three added tests fail and the nine kept ones pass.
- **`seamspec verify --proposed inv_3f61f61a` doesn't run in this clone:** "this clone has never been trusted". It needs the owner's `seamspec init` here; I didn't work around it, and ran the test with pytest instead.
- **No other rule proposed.** The rules the design named ("init never writes on another branch than the table's", "the privacy question names files only") are covered by ordinary tests; I'd propose them only if the owner wants them locked.

#### Results (2026-11-26, on this branch)

| Check | Result |
|---|---|
| `uv run pytest` | 1051 tests pass (exit 0; re-run after round 3, 2026-11-30) |
| `GITHUB_ACTIONS=true uv run pytest` | all pass |
| `uv run pytest --noconftest .seamspec/tests .seamspec/proposed` | 129 pass; the 6 of `inv_81872dfe` fail, as designed (superseded by `inv_3f61f61a`) |
| `uv run ruff check .`, `uv run ruff format --check .` | clean |
| `uvx zizmor==1.32.0 --offline .github/workflows` | no findings |
| `uv run swerepo privacy` | nothing found |
| `uv run swerepo check --ci --base main` | exit 0; one warning, the proposal waiting for review |
| `uv run swerepo check` (with `gh`, reading `swerepo/swerepo`) | warnings only: the proposal, and `seamspec doctor`'s "20 locked rules are marked critical" (already there; the replacement keeps the count) |

#### Still open

- **The owner's `PUT` test:** done (2026-11-27), and built in: see "Checked by the owner" under change 4.
- **`docs/PROGRESS.md`** still lists the dogfooding and `check`-gaps work as "pull request next", though PRs #23 and #25 have merged. Not changed here.

#### Questions for the reviewer

1. `cli._Setup.leave` runs in a `finally`, so a `typer.Exit` raised for "Nothing applied." or "Nothing to do." also switches back. Is anything lost by switching back after an error that happened before writing, rather than leaving the person on the branch to look?
2. The setup branch's base for an established repository without `gh`: the resolver falls back to the clone (`origin/HEAD`, else an existing `main` or `master`). Is that safe enough, or should `init` say which it chose?
3. `github.dependabot-alerts` is a warning even for an admin with both switches off. Should it be blocking like the dependency graph, or stay a warning like secret scanning?

---

### Review (round 3: code)

#### Strengths

- **Clean module boundaries and real-git testing:** Splitting `swerepo/branches.py` and `swerepo/reminder.py` keeps git state, default-branch resolution, and reminder formatting isolated from `cli.py` and `init.py`, and `tests/test_setup_flow.py` exercises real git clones, shallow single-branch fetches, linked worktrees, detached `HEAD` rollbacks, and `GIT_ALLOW_PROTOCOL=file` offline behaviour end to end.
- **Faithful follow-through on the owner's live `PUT` findings and Round 2 items:** `GitHub.dependabot` (`swerepo/github.py:456-477`), `_apply_github` (`swerepo/cli.py:323-348`), and `apply_github` (`swerepo/init.py:1535-1557`) incorporate `"Vulnerability alerts are disabled."`, the alerts-before-security-updates ordering, the `422` message, and the dependency-graph note cleanly, while folding in `P8-S08`–`P8-S10`.
- **Strong invariant hygiene:** `.seamspec/tests/` is untouched (117 locked tests pass; only `inv_81872dfe`'s 6 fail by design pending the supersede), `inv_3f61f61a` preserves every allow-list check of `inv_81872dfe`, `swerepo/templates/ci/job-copilot-review/2.yml:81-82` escapes `%` before CR/LF without extra API calls (`inv_b5d32550`), and `privacy.py` + `branches.py` avoid leaking finding text or host paths (`inv_ab57c6ff`, `inv_5e3b5ef3`).

#### Findings

##### P8-S11 · should-fix · `swerepo/reminder.py:88-117`, `swerepo/cli.py:323-348,463,594-614`, `swerepo/init.py:1555-1556` — GitHub-only runs (`init --only github` / `update --only github` with no file writes) tell the user to commit on a branch and open a pull request on a clean tree, and unapplied non-ruleset GitHub items omit `swerepo init --only github`

- **Failing scenario:**
  1. *Spurious commit/PR instructions in Step 3:* After merging the setup pull request into `main`, the user runs `swerepo init --only github` (or `--yes --apply-github`) on `main` (`CODE_REVIEW.md:506`). Every change in `plan.changes` is `APPLY` on GitHub (`not _writes(plan)`), and `P8-S06` stopped writing `[github] applied`, so zero local files were modified. Yet `reminders.build` (`swerepo/reminder.py:88-108`) unconditionally appends `"Before merging: 1. commit on a branch, not on main: git switch -c <name>, then git add -A, git commit / 2. push and open the pull request: git push -u origin <name>, gh pr create"`, instructing the user to commit and open a PR when `git status` is empty.
  2. *Missing follow-up command when merge settings or Dependabot remain unapplied:* `_apply_github` (`swerepo/cli.py:345`) computes `declined = "ruleset" in plan.github_apply and "ruleset" not in chosen`, ignoring `"settings"`, `"alerts"`, and `"security_updates"`, and `apply_github` (`swerepo/init.py:1555-1556`) catches `5xx`/timeout errors on `enable_dependabot` without marking GitHub incomplete. If the user answers `y` to the ruleset and `n` to merge settings or Dependabot alerts (or Dependabot fails with HTTP 502), `github_waits` (`swerepo/cli.py:597-600`) evaluates to `False`, so `"What's left"` drops `swerepo init --only github`.
- **Recommendation:**
  1. Pass `wrote_files=_writes(plan)` into `_reminder` / `reminders.build`: when `not wrote_files`, omit the commit / push / open-PR steps (returning an empty `Reminder` when nothing waits and `by_hand` is empty, and using a non-PR heading when only `after` / `by_hand` steps remain).
  2. Keep `declined_ruleset` for `_copilot_note` (`swerepo/cli.py:312,613`), and separately pass `github_incomplete` into `_reminder` whenever any item in `plan.github_apply` was declined at its prompt or failed with a transient error (`status not in (403, 404, 422)`) in `apply_github`.
- **Developer response (Claude):** **Fix**, both points, as recommended.
  - **Confirmed** by reading `reminders.build` (the commit and push steps were appended unconditionally) and `_apply_github` (`declined` covered the ruleset only), then reproduced in three tests that failed before the fix.
  - **Point 1:** `reminders.build` takes `wrote_files` (`_writes(plan)`). With nothing written, there's no commit, push or pull-request step. What's left goes under "Now" (and "Then" when there are two parts), and an empty reminder prints nothing.
  - **Point 2:**
    - `Plan.github_incomplete` is set by `_apply_github` when any planned GitHub change wasn't chosen (said no to, or security updates not asked after a no to alerts), and by `apply_github` on a transient failure (no answer, a 5xx).
    - `_reminder` keeps the GitHub step when it's set.
    - `declined` (the ruleset alone) still drives only the Copilot note.
  - **Tests:** `TestRoundThree`:
    - a GitHub-only `--yes --apply-github` run prints no reminder, and no commit or push step;
    - a no to the merge settings in a terminal keeps `swerepo init --only github` under "Now";
    - a 502 on the alerts' `PUT` keeps `--yes --apply-github`.

    Breaking each of the three fixes is caught.
- **Reviewer (Gemini), round 4:** Accept — `reminders.build` (`swerepo/reminder.py:95-96`) skips commit, push, and pull-request steps under `"Now"`/`"Then"` (or returns `[]`) when `not wrote_files`, and `Plan.github_incomplete` (`swerepo/cli.py:350-351,602`, `swerepo/init.py:1562`) keeps `swerepo init --only github` whenever any GitHub item is declined, skipped, or unanswered, while `declined` remains scoped to `_copilot_note`.

##### P8-S12 · should-fix · `swerepo/cli.py:690-693`, `SWEREPO-SPEC.md:300`, `CHANGELOG.md:53` — `swerepo update --json` omits `"branch"` and `"next"`, contradicting the spec and changelog

- **Failing scenario:** `SWEREPO-SPEC.md:300` (§7) states that `--json` *"after `init` or `update`, it carries the setup branch (`branch`) and what's left (`next`)"* (`CHANGELOG.md:53` says the same). When `swerepo update --yes --json` applies an update, `swerepo/cli.py:690-693` serializes `{**plan.to_dict(applied=True), "github": github_lines, "seamspec": seamspec_lines}` and exits `0` before line 703 builds `_reminder`, so `"branch"` and `"next"` are missing from `update`'s JSON output.
- **Recommendation:** Build `reminder = _reminder(plan, path, None, interactive=interactive, declined=declined)` before `if as_json:` in `update` (`swerepo/cli.py:690`), include `"branch": None` and `"next": reminder.to_dict()` in `result` (matching `init` at `swerepo/cli.py:463-471`), and cover `update --yes --json` in `tests/test_setup_flow.py::TestTheReminder`.
- **Developer response (Claude):** **Fix**, as recommended. **Confirmed:** `update` printed its JSON before building the reminder. Now it builds the reminder first and its result has `"branch": null` (`update` never makes a setup branch) and `"next"`, the same keys as `init`'s. **Test:** `TestRoundThree::test_p8_s12_update_json_has_branch_and_next`, with a deleted template for `update` to put back. Dropping the keys is caught.
- **Reviewer (Gemini), round 4:** Accept — `update` (`swerepo/cli.py:696-701`) now builds `_reminder` before `if as_json:` and includes `"branch": None` and `"next": reminder.to_dict()`, matching `init`, `SWEREPO-SPEC.md:300`, and `CHANGELOG.md:53`, with coverage in `tests/test_setup_flow.py:809-818`.

##### P8-S13 · should-fix · `swerepo/cli.py:532,603`, `swerepo/init.py:1426-1434`, `swerepo/reminder.py:90-103` — `_reminder` prefers unvalidated `plan.github_live_branch` over `plan.default_branch`, bypassing `P8-S08`

- **Failing scenario:**
  1. *Unvalidated branch name in reminder commands:* `cli._default_branch` (`swerepo/cli.py:510`) validates GitHub's `default_branch` with `branches.plain` (`P8-S08`), rejecting unsafe names like `"bad name; rm"`. However, `_github_apply` (`swerepo/init.py:1426-1427`) stores the raw `str(live_repo.get("default_branch") or "")` in `plan.github_live_branch`, and `_reminder` (`swerepo/cli.py:603`) passes `default_branch=plan.github_live_branch or plan.default_branch` to `reminders.build`, interpolating the unvalidated string into `git push -u origin {default_branch}` (`swerepo/reminder.py:92`).
  2. *Recorded default branch mismatch:* When `.swerepo.toml` records `default_branch = "trunk"` while GitHub's `default_branch` is `"main"`, `branches.default_branch` (`swerepo/branches.py:67-72`) keeps `"trunk"`. Yet if `swerepo update` (or `init` after declining the branch switch) runs while checked out on `"trunk"`, `_reminder` compares `branch == default_branch` (`"trunk" == "main"` → `False` at `swerepo/reminder.py:96,101`) and tells the user `review and commit on trunk` / `git push -u origin trunk` instead of *"commit on a branch, not on trunk"*.
- **Recommendation:** Pass `default_branch=plan.default_branch` in `_reminder` (`swerepo/cli.py:603`) — `plan.default_branch` already comes from `branches.default_branch` (using GitHub's validated name when unrecorded, and keeping the recorded name when present) — and validate `live_branch` with `branches.plain` before interpolating it into command strings in `init.py` / `check.py` (`swerepo/check.py:953`). Also call `branches.integration_branch(self.default)` in `_Setup.would` (`swerepo/cli.py:532`) so `--dry-run` matches `_Setup.step` (`swerepo/cli.py:544`).
- **Developer response (Claude):** **Fix**, all three, as recommended.
  1. **Confirmed:** `_reminder` passed `plan.github_live_branch or plan.default_branch`. It now passes `plan.default_branch`, the one resolver's: recorded first, else GitHub's checked name. A test builds a plan recorded on `trunk`, with GitHub saying `main`, on a `trunk` checkout, and gets "commit on a branch, not on trunk".
  2. **GitHub's branch is checked before use:**
     - **`init`:** `_github_apply` keeps GitHub's default branch only when `branches.plain` accepts it, so a name like `bad;rm` is never put in a request or a message. The workflow read then says "GitHub gave no default branch SWERepo can use", and the settings wait.
     - **`check`:** `_ruleset_waits` says "GitHub's default branch isn't a plain name" (`?`), and never repeats it in a message or a `fix`.
     - **Test:** with `bad;rm` from GitHub, neither `init`'s nor `check`'s output contains it, and nothing is sent.
  3. **`_Setup.would`** uses `branches.integration_branch(self.default)`, as `step` does. Tested by making `integration_branch` return `develop`: the dry run names `origin/develop`.

  Breaking each of the four fixes is caught.
- **Reviewer (Gemini), round 4:** Accept — `_reminder` (`swerepo/cli.py:607`) uses `plan.default_branch`, `_github_apply` (`swerepo/init.py:1428-1429`) and `_ruleset_waits` (`swerepo/check.py:944-945`) gate GitHub's `default_branch` on `branches.plain` / `ci.valid_folder` without echoing unsafe names, and `_Setup.would` (`swerepo/cli.py:535`) calls `branches.integration_branch(self.default)`.

##### P8-S14 · should-fix · `.seamspec/invariants/inv_3f61f61a.json:5`, `.seamspec/proposed/inv_3f61f61a/test_inv_3f61f61a.py:304-315,358-373` — Two clauses of `inv_3f61f61a`'s assertion aren't exercised by its test harness

- **Failing scenario:**
  1. `inv_3f61f61a.json:5` asserts that while `swerepo-ci.yml` with `ci-ok` isn't on the default branch, `init` and `update` change nothing and ask nothing on GitHub *"with `--yes --apply-github` (exit 0, saying the settings wait) and **with a terminal's yes, for `init` and `update` alike**."* In `test_inv_3f61f61a.py:304-314`, line 304 (`init --only github --yes`) already wrote every local file, so when line 311 invokes `init --only github` in a terminal, `plan.changes` is empty (`"Nothing to do."`) and exits at `swerepo/cli.py:440-443` before `"Apply?"` is ever reached (none of `input="y\ny\ny\ny\ny\n"` is read), and `update` is never invoked in a terminal at all.
  2. `inv_3f61f61a.json:5` also asserts *"security updates are asked only **once alerts are on** or turned on in that run"*; `test_inv_3f61f61a.py:358-372` tests turning alerts on in that run (`alerts-only`) and declining alerts (`none`), but not alerts already being on (`GET vulnerability-alerts` returning 204 while `automated-security-fixes` is off).
- **Recommendation:** Update the proposed `inv_3f61f61a` harness through SeamSpec's proposal flow before the owner approves the supersede: (1) in `test_nothing_changes_on_github_until_swerepo_ci_yml_with_ci_ok_is_on_the_default_branch`, run terminal `init` and terminal `update` when each has a local file change so `"Apply? y"` actually executes while GitHub settings wait; and (2) in `test_dependabot_is_turned_on_with_exactly_two_puts_and_only_after_its_own_yes`, add a case where `GET vulnerability-alerts` is already `204` and `Turn on Dependabot security updates?` is asked directly and answered `y`.
- **Developer response (Claude):** **Fix**, both points, as recommended.
  - **Confirmed by breaking the code, not only by reading the test.**
    - With `_held` changed to let `update` in a terminal ignore the wait, the proposed test still passed all 12; so it did with security updates never asked when alerts are already on.
    - With the updated test, the first breakage fails 1 test and the second fails 2.
  - **Point 1:** before each terminal run, the test deletes one file the run writes back: `pull_request_template.md` for `init`, `copilot-instructions.md` for `update`. So "Apply?" is reached and answered yes. It checks that the file is written, that nothing on GitHub is asked about, and that nothing changes there, for `init` and `update` alike.
  - **Point 2:** a third terminal case has `GET vulnerability-alerts` answer 204 (on) with security updates off. Alerts aren't asked, security updates are asked directly, and a yes sends exactly `PUT repos/acme/app/automated-security-fixes`.
  - **Re-proposed** with `replace_id: inv_3f61f61a`: the same id, so the supersede request still names it. The assertion already stated both clauses and is unchanged; the origin says what was tightened.
  - **`seamspec verify --proposed inv_3f61f61a`** still refuses ("this clone has never been trusted"), so its test was run with `uv run pytest --noconftest`: 12 pass.
  - **Against `origin/main`'s code** (imported from a copy of it), the 3 added tests fail and the 9 kept ones pass, as before.
- **Reviewer (Gemini), round 4:** Accept — `.seamspec/proposed/inv_3f61f61a/test_inv_3f61f61a.py:317-326,374-390` now unlinks a managed file before each terminal run so `"Apply?"` is reached and answered yes for both `init` and `update` while GitHub waits, and adds `"alerts-on"` (`GET` 204) to verify security updates are asked directly and sent on yes; all 12 tests pass.

##### P8-S15 · suggestion · `swerepo/check.py:935-957`, `swerepo/github.py:463-476`, `swerepo/init.py:1469-1473` — Minor edge cases in `check._ruleset_waits`, paused security updates in `GitHub.dependabot`, and the dependency-graph `"by hand"` step

- **Failing scenario:**
  1. In `swerepo/check.py:949-956`, `_ruleset_waits` reports any non-`None` `live` ruleset as `'ruleset "swerepo" is active on GitHub and requires ci-ok, … pull requests can\'t merge'`. If `live` on GitHub has `enforcement != "active"` (disabled/evaluate) or does not yet require `ci-ok` (while local `committed` does), pull requests aren't blocked yet — applying `committed` is what waits. Also, returning `item = "github.ruleset"` on `CANT_TELL` (`swerepo/check.py:948`) produces two findings sharing `item == "github.ruleset"` alongside line 929/931's comparison finding.
  2. In `swerepo/github.py:463-466`, `dependabot("security_updates")` returns `ON` from `repo()["security_and_analysis"]` before calling `GET automated-security-fixes`; on a public repository where security updates are `{"enabled": true, "paused": true}`, an admin call skips the `not answer.get("paused")` check at line 476 (`CODE_REVIEW.md:298`).
  3. In `swerepo/init.py:1469-1473`, when a public repository has the dependency graph off (`not graph`) and Dependabot alerts are already `ON` (`not alerts`), the plan notes `(Settings → Advanced Security)` (`CODE_REVIEW.md:282`), but `plan.by_hand` omits turning on the dependency graph (`CODE_REVIEW.md:202`).
- **Recommendation:** (1) Check `isinstance(live, dict) and live.get("enforcement") == "active" and github.requires_ci_ok(live)` before emitting the blocking `"is active on GitHub…"` finding (otherwise emit `"waits"`), and use `item + ".ci-ok"` on `CANT_TELL`; (2) check `security_and_analysis` only in `GitHub.dependabot`'s `except GitHubError` fallback when `GET automated-security-fixes` returned 404; (3) append `"turn on GitHub's dependency graph (Settings → Advanced Security)"` to `plan.by_hand` when `not graph and not alerts`.
- **Developer response (Claude):** **Fix**, all three, as recommended.
  1. **The live ruleset.** The blocking "is active on GitHub and requires ci-ok" finding comes only for a live ruleset that is `enforcement: active` and requires `ci-ok`. A disabled or evaluate-only one, or one not requiring `ci-ok` yet, gets the "waits" finding, since applying the committed ruleset is what waits. "Can't tell" now goes under its own item, `github.ruleset.ci-ok`, never a second `github.ruleset`. Tests: a disabled live ruleset gives "waits" and no `.ci-ok` finding; a 502 gives one `?` under `github.ruleset.ci-ok`.
  2. **Paused security updates.** `GitHub.dependabot` reads `GET automated-security-fixes` first, so `paused: true` counts as off. `security_and_analysis` is read only when that endpoint can't be. Test: `security_and_analysis` "enabled" with the endpoint answering `{"enabled": true, "paused": true}` gives off.
  3. **The dependency graph by hand.** With the graph off and alerts already on (or not planned), "turn on GitHub's dependency graph (Settings → Advanced Security)" goes to the reminder's "by hand". Tested.

  Breaking each of the four is caught.
- **Reviewer (Gemini), round 4:** Accept — `_ruleset_waits` (`swerepo/check.py:943-959`) blocks only when `live` is `"active"` and requires `ci-ok` (emitting `"waits"` otherwise and `github.ruleset.ci-ok` on `UNKNOWN`), `GitHub.dependabot` (`swerepo/github.py:463-480`) checks `automated-security-fixes` before `security_and_analysis` so paused updates report `OFF`, and `_github_apply` (`swerepo/init.py:1476-1477`) adds the dependency-graph `"by hand"` step when alerts aren't planned.

#### Answers to questions for the reviewer

1. **Switching back in `_Setup.leave` on pre-write errors:** Nothing is lost. Before `setup.writing = True` (`swerepo/cli.py:452`), `swerepo-setup` is identical to `origin/<default>` with zero files written; leaving the user on an empty `swerepo-setup` after a `UsageError` or pre-write failure would only cause their next `swerepo init` to abort with `"swerepo-setup already exists"`.
2. **Setup branch base without `gh`:** Safe as built — both the interactive prompt (`Create swerepo-setup from origin/<branch> and switch to it?`, `swerepo/cli.py:546`) and the post-switch echo (`On swerepo-setup, from …`, `swerepo/cli.py:552-554`) already name the exact ref chosen, and `branches.base` stops cleanly if that ref isn't present.
3. **`github.dependabot-alerts` warning vs blocking:** Keep it a non-blocking warning, like secret scanning. Unlike `ci.dependency-graph` on public repositories — where `dependency-review` fails CI on every pull request while the graph is off — CI and branch rulesets work normally when org policy or permissions keep Dependabot off, and `ci.dependency-graph` already blocks public repositories whose graph is off.

#### Verdict

Well-built implementation with comprehensive real-git and fake-`gh` tests; address `P8-S11`–`P8-S14` (and consider `P8-S15`) before opening the pull request.

**Developer (Claude), round 3:**
- `P8-S11` · **Fix:** no commit, push or pull-request step when nothing was written; any GitHub change said no to, skipped or not answered keeps the GitHub step (`github_incomplete`).
- `P8-S12` · **Fix:** `update --json` carries `"branch": null` and `"next"`.
- `P8-S13` · **Fix:** the reminder uses the resolved default branch; GitHub's name is checked before `init` or `check` uses it; the dry run names the integration branch.
- `P8-S14` · **Fix:** `inv_3f61f61a` re-proposed in place. Its terminal runs now reach "Apply?" for `init` and `update`, and a case covers alerts already on. Two breakages the earlier test missed now fail it. Its 12 tests pass with pytest (the clone isn't trusted for `seamspec verify` yet), and its 3 added tests fail against `origin/main`'s code.
- `P8-S15` · **Fix:** only an enforced live ruleset requiring `ci-ok` blocks; "can't tell" has its own item; paused security updates are off; the graph gets a hand step when no alerts' `PUT` covers it.
- **Breakages on purpose for round 3:** 13, all caught, plus the 2 above for `P8-S14`.

---

### Review (round 4)

#### Verdict

Ready for a pull request once the owner approves the `inv_81872dfe` → `inv_3f61f61a` supersede in `seamspec review`.

#### Findings

None.

**Tightened after SeamSpec's reviewer (2026-11-30, at the owner's request).** The reviewer asked for changes to the proposed `inv_3f61f61a` before approving the supersede. It was re-proposed in place (`replace_id`, same id), so the supersede request still names it. It stays one critical rule. The test now has:
- **The branch read proven:** the default branch is `trunk`, on GitHub and in the clone, and the fake `gh` answers the workflow only for `?ref=trunk`. Any other ref, or none, is a 404. `main` appears nowhere in the test.
- **A ruleset without `ci-ok`** applied with no workflow by `update` and by a terminal yes, as well as by `init` (four runs).
- **Two more Dependabot cases:** a terminal yes to both switches sends alerts, then security updates; alerts already on with a no to updates sends nothing.
- **Three more waiting cases,** each tested, since the rule now names them: the workflow can't be read (a 500), isn't a file SWERepo can parse (a folder's answer, content that doesn't decode), and GitHub's default branch isn't a usable name (with a valid workflow on that name, so only the check makes it wait).

The title is now "init and update change GitHub only when asked, only once ci-ok's workflow is on the branch; Dependabot alerts first", and the rule's text says what each case does.

**Checked:**
- **The test itself:** run with `uv run pytest --noconftest` (this clone isn't trusted for `seamspec verify` yet), 15 pass.
- **Against `origin/main`'s code:** 3 fail and 12 pass. The failures are the wait, and Dependabot for `init` and for `update`. The four no-`ci-ok` runs pass there, since that code applied every ruleset at once.
- **Eight breakages of this branch's code,** each run against the earlier proposed test and the tightened one:

| Breakage | Earlier test | Tightened test |
|---|---|---|
| the workflow read without `?ref=` | 12 pass (missed) | 8 fail |
| the workflow read on `main` | 12 pass (missed) | 8 fail |
| `update` and a terminal wait without `ci-ok` | 12 pass (missed) | 3 fail |
| "can't tell" read as ready | 12 pass (missed) | 1 fails |
| a folder's answer read as ready | 12 pass (missed) | 1 fails |
| an unusable default branch used anyway | 12 pass (missed) | 1 fails |
| security updates before alerts in a terminal | 2 fail | 2 fail |
| a no to security updates ignored with alerts on | 2 fail | 2 fail |

**Review status:** closed.

---

## Follow-up: before 0.1.0 (review P8-R)

Eight changes to `init`, `check` and the templates, found by setting up an established repository end to end with the P8-S setup flow. Designed, reviewed by Gemini in two design rounds and two code rounds, and built; the owner chose the options (change 3 A, change 6 A, change 7 C, change 8 Python only). After SeamSpec's reviewer asked for tighter tests, the owner locked `inv_58e3f45e` in place of `inv_3f61f61a` and `inv_5201541f` in place of `inv_8314036c`, and accepted decision ADR-20261201-8142. ADR-20261201-dc05; spec v0.21.

**Status:** closed · **Rounds:** 4 (two on the design, two on the code) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P8-R<nn>` (R for release); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-8/pre-release`.

---

### Developer summary (design round, before code)

#### What happened on the established repository

| # | What the person had to do or saw | Change |
|---|---|---|
| 1 | Turn on Dependabot alerts by hand before merging: the setup pull request's own `dependency-review` needs the dependency graph, and `init` held every GitHub change until after the merge | Only the ruleset waits |
| 2 | Edit `repo-settings.json` to keep merged branches (their teams keep them); `check` then reports the file as "changed by you" on every run | `delete_branch_on_merge` taken from the live repository |
| 3 | Add `".seamspec"` to their own `[tool.ruff]` by hand, so ruff never touches locked tests | The exclusion added, never asked |
| 4 | Read a `check` "Next:" naming the GitHub step twice, one saying it waits and one saying it doesn't | One GitHub step, said the same way everywhere |
| 5 | Guess that `gemini` meant Gemini CLI, and type all five editors | `all`, and real names |
| 6 | (Seen on a work repository) no code-owner default for an organisation's repository | A default from the repository's GitHub teams |
| 7 | Answer `gh pr create`'s title and body prompts: an accidental editor exit left the setup pull request with an empty description | A prefilled description, no prompts |
| 8 | Merge nine Dependabot version-update pull requests opened at once after the merge | Grouped minor and patch updates |

#### Verified on GitHub first (read-only GETs, 2026-12-01)

| Request | Answer |
|---|---|
| `GET repos/{r}/teams` on SWERepo's own organisation repository (the owner an admin) | `200 []`: the organisation has no teams |
| `GET orgs/{org}/teams` | `200`, 0 teams |
| `GET user` | the `gh` login |

**Not verified, because no organisation the owner can read has teams:** the shape of a non-empty `repos/{r}/teams` answer. GitHub's REST reference (read through its summary, not verbatim) lists each team with `slug`, `name` and `permission` (`pull`, `triage`, `push`, `maintain` or `admin`), and says the list holds only teams visible to the caller. Change 6 is built on that and tested with a fake `gh`. The owner can confirm it on a work repository with `gh api repos/<org>/<repo>/teams --jq '.[] | {slug, permission}'`.

From the dogfooding run (2026-12-01), PUT answers already seen live: `vulnerability-alerts` 204 then `automated-security-fixes` 204, on a user's private repository, before the setup pull request merged. Merge settings were applied after the merge, with the ruleset.

---

#### Change 1: only the ruleset waits (decided)

**Today.** `_github_apply` sets `plan.github_wait` when the committed ruleset requires `ci-ok` and `swerepo-ci.yml` with `ci-ok` isn't on the default branch (`swerepo/init.py:1435-1441`). `_held` then marks every GitHub change as waiting: the ruleset, the merge settings, and both Dependabot switches (`swerepo/init.py:1517-1527`). Only the ruleset can lock anything: merge settings and Dependabot can't block a pull request.

**Design.**
- `_held` takes the name of the change. Only `ruleset` waits on `plan.github_wait`. `settings`, `alerts` and `security_updates` are planned like any other change: `apply` with `--apply-github` or in a terminal (each asked, alerts first, as now), else held for `--apply-github`.
- The dependency-graph note (`swerepo/init.py:1467-1478`) already says the graph comes on with alerts. On a first setup it now does so before the setup pull request runs CI, so `dependency-review` passes on it.
- The ruleset's waiting line stays as now: `ruleset "swerepo" on the default branch (create): waiting: swerepo-ci.yml isn't on main yet`.
- The closing reminder's after-merge step names only what is still waiting. With the others applied, it reads `apply the ruleset: swerepo init --only github`. With nothing applied (held, or said no), it names them all, as `GITHUB_STEP` does now. `reminder.build` gets the list of waiting changes, not a yes/no.
- `update` behaves the same, through the same functions.

**Locked rules.**
- **`inv_3f61f61a` (critical) needs a supersede.** Its text says that while the workflow isn't on the branch, `init` and `update` "change nothing on GitHub and ask nothing about it". The replacement says the ruleset alone waits and is never asked about. Merge settings and Dependabot are asked, and sent on a yes, exactly as when the workflow is there. Everything else in the rule stays word for word: reads are GET only, `--yes` alone changes nothing, the order is alerts first, and the five "can't tell" cases make the ruleset wait. The replacement also covers change 7 (below): `gh pr create` happens only in a terminal, after the person presses Enter, and never with `--yes`. Its test keeps every case of the current one. The cases where everything waited now assert that the ruleset waits and the rest is asked.

**Tests planned.**
- Workflow not on the branch:
  - in a terminal, yes to each: merge settings, alerts, then security updates are sent; the ruleset isn't asked and isn't sent;
  - `--yes --apply-github`: the same, exit 0, the plan says the ruleset waits.
- Workflow there: unchanged (all four asked).
- The reminder: "apply the ruleset" only, when the rest was applied; the full step when nothing was.

---

#### Change 2: `delete_branch_on_merge` taken from the live repository (decided)

**Today.** The merge-settings builder `github/repo-settings@1` always writes `"delete_branch_on_merge": true` (`swerepo/github.py:96-105`). The plan adds a note saying how to keep branches (`swerepo/init.py:1339-1341`). A person who sets it to false gets a file SWERepo reports as "changed by you", on every `check`.

**Design.**
- A new builder, `github/repo-settings@2`, takes `delete_branch_on_merge` from `github.Settings` (a new field, default `False`). `@1` stays as it is, for the rebuild of files it wrote.
- **The value:**
  - when `init` creates `repo-settings.json`: the live repository's `delete_branch_on_merge`, read from the `GET repos/{r}` `init` already makes; without `gh` or a GitHub repository, `false`, which is GitHub's default for a new repository;
  - when the file exists: its own value. The committed file stays the source of truth, and the live setting is never read into it again.
- It is recorded as one more input in `rebuild.github_inputs` (`"delete_branch_on_merge": "true"` or `"false"`), so the rebuild matches the file. A file written with `false` is "current", not "changed by you".
- **The plan's note** says what was adopted, with the way to change it: `merge settings keep a pull request's branch once it merges, as GitHub has it now; to delete them, set "delete_branch_on_merge": true in .github/swerepo/repo-settings.json`. When it's `true`, the same note is worded the other way round.
- **A repository with an `@1` file** (written before this change): `update` offers `@2`, rendered with the committed file's own value. An unedited `@1` file keeps `true`, with the same bytes, and only the recorded template id changes. A file the person changed to `false` becomes "current" under `@2`, so the "changed by you" line from the established repository goes away after one `update`.
- **SWEREPO-SPEC §6.1** ("head branches deleted after merge") becomes "head branches kept or deleted as the repository already does (GitHub's default for a new one: kept)".

**Locked rules.** None names `delete_branch_on_merge`. `inv_abcc9759` (auto-merge off) and `inv_4a53ca43` (update writes only what SWERepo wrote) hold unchanged.

**Tests planned.**
- live `true` → file `true`; live `false` → `false`; no `gh` → `false`;
- an existing file is never re-adopted;
- `@1` → `@2` through `update`, keeping the person's value;
- `check` shows the file as current after that.

---

#### Change 3: `.seamspec` kept out of the project's own ruff settings, never asked (decided)

**Today.** When the project has its own `[tool.ruff]`, `init` keeps it (`ci  keep  pyproject.toml (ruff and pytest settings: yours)`) and adds nothing. `check`'s `ci.seamspec-excluded` then fails with `add ".seamspec" to ruff's extend-exclude` (`swerepo/check.py:715-746`). SWERepo's own ruff block already excludes `.seamspec` (`swerepo/templates/ci/ruff/1.toml`). Without the exclusion, ruff lints the locked tests in CI, and a local `ruff format .` reformats them, which SeamSpec treats as tampering.

**Design.**
- **When:** only where SeamSpec is set up in this run, or already set up, and ruff is the project's linter configured by the project itself (`ruff.toml`, `.ruff.toml`, or `[tool.ruff]` in `pyproject.toml`, in ruff's own order).
- **Order:** after `seamspec init` has run (`apply_seamspec`). SWERepo reads ruff's settings again and adds the exclusion only if it is still missing. SeamSpec is changing `seamspec init` to add it itself (the owner's separate change). Once a SeamSpec release does that, SWERepo finds it there and adds nothing, so this works with SeamSpec 0.1.2 and steps aside later. The check is one shared function, moved out of `check.py` (`_seamspec_excluded`'s ruff part), so `init` and `check` can't disagree.
- **The edit, the smallest possible, with tomlkit** (already a dependency):
  - `extend-exclude` there as an array: `".seamspec"` appended as one more item;
  - not there: one line, `extend-exclude = [".seamspec"]  # swerepo: locked SeamSpec tests are never linted or reformatted`, added as the table's first key;
  - `extend-exclude` there but not an array, or the file not valid TOML: nothing edited, and the plan gives the line to add (as `check` does now).
  - Verified before writing: parsed before and after, the only difference is that one entry. Otherwise nothing is written and the plan says so, as `_toml_problem` does for SWERepo's block.
- **Shown in the plan, never asked:** `ci  exclude  .seamspec in pyproject.toml's [tool.ruff] (after SeamSpec's setup, if it's still needed)`. `--dry-run` shows it and writes nothing.
- **Kept linters** (black, isort, flake8, pylint): no edit in this round. `swerepo-ci.yml` already passes each one its own exclusion (`swerepo/ci.py:44-47`). `check`'s finding stays, and the plan gives the line to add. Their settings come in more shapes (a regex for black, INI files for flake8), so editing them is riskier than ruff's one array.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Edit the person's ruff table, one entry, and supersede `inv_8314036c` with that one exception** (recommended) | What the owner decided: never asked, nothing by hand. | A narrow exception to "never edits a file it didn't write". |
| B | A marked block at the end of `pyproject.toml` | Keeps `inv_8314036c` as it is. | **Doesn't work:** TOML can't reopen `[tool.ruff]` after the person's table, and a root-level dotted key can't follow other tables. |
| C | No edit: a "by hand" step in the plan and the reminder | No rule change. | What happened on the established repository, which the owner decided against. |

**Locked rules.**
- **`inv_8314036c` (critical) needs a supersede** (option A). Its text says every existing file is either unchanged, or its original text followed by one SWERepo block. The replacement adds one exception, the only edit inside a person's file: `".seamspec"` added to the `extend-exclude` of the ruff configuration ruff reads, as one array item or one line, with every other byte kept. Its test gets a repository with its own `[tool.ruff]` (with and without `extend-exclude`), and checks the bytes around the one entry.
- `inv_1002d669`: a second `init` finds the entry and writes nothing. No change.

**Tests planned.**
- each of the three files ruff reads; with and without `extend-exclude`;
- an already excluded entry (each of `_SEAMSPEC_EXCLUDES`' spellings) → no edit;
- a fake `seamspec init` that adds the exclusion itself → no edit;
- invalid TOML and a non-array value → no edit, and the plan's line;
- without SeamSpec → no edit;
- `--dry-run` → no write.

---

#### Change 4: one GitHub step, said the same way everywhere (decided)

**Today.** Before the merge on the established repository:
- `check` reported the ruleset as waiting (fix: `merge the setup pull request, then swerepo init --only github`);
- it reported the merge settings as "not applied" (fix: `swerepo init --only github (in a terminal), or with --yes --apply-github`);
- `init` had held both as waiting.

"Next:" printed both fixes, so the GitHub step appeared twice with two different messages (`Report.next_step`, `swerepo/check.py:72-87`).

**Design.**
- After change 1, `init` and `check` agree: only the ruleset waits, and everything else is "not applied" with the usual fix.
- `next_step` merges the GitHub fixes into one step. When something can be applied now and the ruleset waits, it reads: `swerepo init --only github now (merge settings, Dependabot), and again once the setup pull request merges (the ruleset)`. When only the ruleset waits: `merge the setup pull request, then swerepo init --only github`. When nothing waits: today's `APPLY_GITHUB`.
- One phrase for the wait, the same in `check`, the plan, the reminder and CI's `copilot-review` warning: `waits for swerepo-ci.yml with ci-ok on <branch>`. The extra wording is dropped (`(applied before, it would lock every pull request)` moves to the spec), so the lines stay short.
- `--json`'s `next` carries the same one step.

**Locked rules.** `inv_294c48c9` (`check` writes nothing): unchanged. `inv_b5d32550` (the Copilot wait): its test reads the job's messages; the warning's text changes only in the part the rule doesn't quote. I'll check this against the test before the build and say so in the build summary.

**Tests planned.** `next_step` for:
- nothing applied, workflow missing;
- merge settings applied, ruleset waiting;
- workflow there, nothing applied;
- everything applied.

---

#### Change 5: the editors question takes `all`, and shows real names (decided)

**Today.** `Editors in use (claude, cursor, vscode, antigravity, gemini; 'none' for none)` (`swerepo/cli.py:170-184`). `gemini` isn't a name anyone uses: it means Gemini CLI. The plan's header already shows real names (`HOST_NAMES`, `swerepo/init.py:42-46`).

**Design.**
- The question lists each editor as its real name with the word to type:
  `Editors in use: Claude Code (claude), Cursor (cursor), VS Code Copilot (vscode), Antigravity (antigravity), Gemini CLI (gemini). Type all, none, or a list [claude, cursor]`
- `all` (any case) means every editor in `HOSTS`, in `HOSTS` order. `all` with other names is refused, as `none` is: `all means every editor; it can't go with others`.
- `--editors all` works the same for `init` and `update`, and `EDITORS_HELP` says so.
- The default stays what detection found.

**Locked rules.** None names the question's text.

**Tests planned.** `all`, `ALL`, `all, claude` (refused), `--editors all`, and the question's text.

---

#### Change 6: a code-owner default for an organisation's repository (decided)

**Today.** For a user's repository, the question defaults to the owner's `@login`. For an organisation's repository there is no default (`none`, `swerepo/init.py:1169`). The owner asked whether git config could give one. It can't: it holds a name and an email, not a GitHub login. SWERepo never reads code owners from it, and `inv_5e3b5ef3` makes sure no personal address ends up in CODEOWNERS.

**Design.** For an organisation's repository, with `gh`, `init` reads `GET repos/{r}/teams` (GET only, one call, only when the code-owner question will be asked):
- **Teams with write access** (`push`, `maintain` or `admin`) are offered by name in the question, up to five, alphabetical: `Code owner for governance files (@org/team or @login, or none; teams with write access: @acme/platform, @acme/tooling)`.
- **The default:**
  - the one team with `admin` or `maintain` access, when there is exactly one;
  - otherwise, the `gh` login (`GET user`), checked with `owner_check` like any answer (it needs write access);
  - otherwise (no `gh` login readable, or the login has no write access), `none`, as now.
- **A failed read** (403, a 5xx) is not an error: no teams are listed, and the default falls back as above.
- `--code-owner`, a recorded owner and `none` work as now. The read happens only when the question is asked.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **The one admin or maintain team, else the `gh` login** (recommended) | A team as code owner is what the ruleset's team mode is built for; a single obvious team is a safe default. | One more GET in a terminal run. |
| B | The `gh` login always | Simplest. | A person as the only code owner of an organisation's governance files is fragile. |
| C | The first team with write access, alphabetical | Always a team. | Can pick a team that has nothing to do with governance. |

**Locked rules.**
- `inv_5e3b5ef3`: CODEOWNERS never takes an email from git config. Unchanged; nothing here reads git config.
- `inv_3f61f61a`: the read is a GET, and its replacement keeps "reads are GET only".

**Tests planned** (fake `gh`):
- one admin team → its default;
- two admin teams, or none → the login;
- a 403 on `teams` → the login;
- a user's repository → unchanged;
- teams with only `pull` or `triage` → not listed.

---

#### Change 7: the setup pull request without prompts (decided: no title or body prompts)

**Today.** The reminder tells the person to run `git push -u origin swerepo-setup, gh pr create` (`swerepo/reminder.py:111-116`). `gh pr create` asks for a title, then offers an editor for the body. Leaving the editor by accident gave the pull request an empty description.

**The owner's ask:** show the title, then the first two sentences of a description prefilled from the template, followed by "(description prefilled from a template)", and ask the person to press Enter to continue.

**The description.**
- It is built from the repository's pull-request template: SWERepo's own, or the person's kept one. Under "What changed", SWERepo writes fixed phrases from the plan:
  - the components set up;
  - how many files it created and how many blocks it added;
  - the editors;
  - the SeamSpec rules proposed or adopted, by id;
  - the GitHub settings applied, and those waiting.
- "Decisions and spec" says `None beyond adopting the SWERepo standard`. The checklist is left unticked, for the person or their agent.
- With a template of the person's own, their template's text comes first, unchanged, followed by a `## What SWERepo set up` section.
- Like the reminder, it uses only values SWERepo chose (§6.4), never a finding's own text.
- It is written to `.git/swerepo/pr-body.md`, never tracked or pushed. The title is fixed: `Set the repository up to the SWERepo standard`.

**What Enter does: the owner's choice.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | **Enter commits, pushes and opens the pull request** (recommended, closest to the ask) | One run from nothing to an open pull request; the pull request is where the 70-odd files get reviewed. | SWERepo starts to commit and push. That changes a principle in §12 ("SWERepo never creates repositories or pushes") and needs the ADR to say so. |
| B | Enter opens the pull request only; the person commits and pushes first | SWERepo never commits or pushes. | `init` can't wait for the person to commit, so this becomes a second command, which is the prompt the owner wanted to avoid. |
| C | No Enter: the reminder prints one ready command, `git push -u origin swerepo-setup && gh pr create --title "…" --body-file .git/swerepo/pr-body.md`, with the preview above it | No new principle; still no prompts. | One more copy and paste. |

**Design for option A.**
- **When it's offered:** all of these hold:
  - `init` is in a terminal, without `--yes` and without `--json`;
  - it switched to the setup branch in this run. P8-S cuts that branch only from a clean tree, so every change on it is this run's, SeamSpec's files included;
  - something was written;
  - there's a GitHub remote, and `gh` is logged in.

  Otherwise the reminder gives option C's command, so `--yes` and scripts never commit, push or open anything.
- **What it shows**, after the plan has been applied, `seamspec review` offered, and the noreply warning shown when it applies:
  ```
  Pull request
    Title: Set the repository up to the SWERepo standard
    The repository is set up to the SWERepo standard with one swerepo init, on the branch swerepo-setup. It adds docs, agents, ci, security, github and SeamSpec. (description prefilled from a template)
  Press Enter to commit, push and open it (n to stop here):
  ```
  `n` (or Ctrl-C) stops. The files stay on the branch, uncommitted, and the reminder gives the commands, option C's included.
- **The steps, each stopping at the first failure:**
  1. `git add -A`, then `git commit -m "Set the repository up to the SWERepo standard"`. SeamSpec's pre-commit hook runs as usual. If it fails, nothing more happens, and the reminder says to fix and commit.
  2. `git push -u origin swerepo-setup`.
  3. `gh pr create --base <default branch> --head swerepo-setup --title … --body-file .git/swerepo/pr-body.md`.

  Then it prints the pull request's URL, and the reminder drops the steps that are done.
- **Never:** a force push, a push to the default branch, a merge, or a commit on any branch but the setup branch it created in this run.

**Locked rules.**
- `inv_3f61f61a`'s replacement (change 1) says `gh pr create` is the one GitHub change outside the settings, sent only in a terminal after Enter, never with `--yes`, `--json` or `--dry-run`.
- `inv_1002d669` and `inv_8314036c` are unaffected: they run with `--yes` or `--dry-run`.

**Tests planned** (a fake `gh`, a bare repository as `origin`):
- Enter: one commit holding exactly the run's files, the push, and `gh pr create` with `--title` and `--body-file`;
- `n` stops: no commit;
- `--yes`: never offered, and the reminder has the ready command;
- a failing pre-commit hook: no push;
- a failing push: no `gh pr create`;
- the description: no finding text, the first two sentences as shown;
- not offered on a branch the person made.

---

#### Change 8: grouped Dependabot updates (decided)

**Today.** `github/dependabot@1` gives each dependency its own version-update pull request (`swerepo/templates/github/dependabot/1.yml`). The first run after the merge opened nine at once: seven Python, two GitHub Actions.

**Design.**
- A new template, `github/dependabot@2`. `@1` is never changed (ADR-20261120-b25a, `inv_7bc9c95a`). Each entry gets, after its `cooldown:`:
  ```yaml
      groups:
        minor-and-patch:
          update-types: [minor, patch]
  ```
- **What it does:**
  - minor and patch updates come as one pull request per ecosystem;
  - each major version stays a pull request of its own, since those are the ones that break;
  - security updates are unaffected: a group applies to version updates unless it says `applies-to: security-updates`.
  - On the established repository, nine pull requests would have been two, plus any majors.
- The comment at the top says so, and §6.1 too. `update` offers `@2` to repositories with an unedited `@1`.
- **The trade-off:** one failing update holds back its group. Dependabot then lets the person split it with `@dependabot` commands. The single required check and the Dependabot-only pass in `copilot-review` (`inv_b5d32550`) work for a grouped pull request as for one update, since it still holds only Dependabot's commits.

**Locked rules.** `inv_abcc9759` (critical): checked against its test. Every line of an entry still starts with four spaces. The `cooldown:` block still ends at the next four-space key, so it still holds only `default-days: 7`. There are still exactly two entries, with nothing after the last one, since `groups:` is inside the entry. **No supersede is needed.**

**Not verified:** that Dependabot accepts a group with `update-types` alone and no `patterns`. GitHub's reference (through its summary) lists `update-types` as one of the group's filters. If the build finds `patterns: ["*"]` is needed, it is added, and the test above still holds.

**Tests planned:**
- both ecosystems, with uv and pip;
- `update` from `@1`;
- `inv_abcc9759`'s test passes on `@2` unchanged.

---

#### The ADR and the spec

- **One ADR,** `swerepo adr new "Before 0.1.0: only the ruleset waits, settings adopted, the setup pull request opened by init"`, covering the eight changes and the owner's choices for 3, 6 and 7. It cites P8-R and ADR-20261126-df4d, which it amends for change 1.
- **SWEREPO-SPEC.md:**
  - §6.1: merge settings and Dependabot grouping (changes 2 and 8);
  - §6.3: the ruff exclusion (change 3);
  - §6.6: editors `all` (change 5);
  - §12: only the ruleset waits, the code-owner default, and the setup pull request (changes 1, 6 and 7, and the principle in option 7A);
  - §15: `check`'s one GitHub step (change 4).
- **Supersedes the owner approves** in `seamspec review`: `inv_3f61f61a` (changes 1 and 7) and `inv_8314036c` (change 3, option A).

#### Questions for the reviewer

1. Change 1: is there any repository where merge settings or Dependabot applied before the workflow is on the default branch can block a pull request? I found none: neither adds a required check.
2. Change 3: is editing one `extend-exclude` entry with tomlkit safe enough to be the one exception to `inv_8314036c`? Would you narrow it further, for example to `pyproject.toml` only?
3. Change 7, option A: is committing with `git add -A` safe, given that the setup branch is cut only from a clean tree? Or should it add only the paths the plan wrote, plus what `seamspec init` reports it wrote?
4. Change 8: should SWERepo group `github-actions` updates at all, or keep each action's update separate, since action pins are security-relevant?

#### Questions for the owner

1. Change 3: option A (supersede `inv_8314036c` with the one ruff exception), or C (stay by hand)?
2. Change 6: option A (the one admin or maintain team, else your `gh` login), B or C?
3. Change 7: option A (Enter commits, pushes and opens the pull request), B, or C (one ready command, no Enter)?

---

### Review (round 1)

#### Strengths

- **Grounded in real dogfooding:** every one of the eight changes comes from a concrete friction point observed during a full end-to-end setup run, with read-only `gh api` checks already recorded up front.
- **Minimal surface area on GitHub's lock:** narrowing `plan.github_wait` to `ruleset` alone (Change 1) solves the `dependency-review` chicken-and-egg failure on public setup pull requests without weakening the protection against locking out pull requests before `ci-ok` exists.
- **Template immutability respected:** Changes 2 and 8 introduce `github/repo-settings@2` and `github/dependabot@2` rather than mutating `@1`, and Change 8's layout was checked against `.seamspec/tests/test_inv_abcc9759.py` before writing code.

#### Findings

##### P8-R01 · blocker · `swerepo/branches.py:124-129`
**Option 7A's `git add -A`, Enter prompt, and unguarded privacy/noreply states can stage untracked files, commit a personal email, or push on non-affirmative input**

- **Failing scenario:**
  1. `CODE_REVIEW.md:230` assumes that because `P8-S` cuts `swerepo-setup` only from a clean tree, *"every change on it is this run's"*. In code, `branches.tracked_changes` (`swerepo/branches.py:126`) passes `--untracked-files=no`: pre-existing untracked files (`notes.md`, scratch scripts, local dumps, unignored `.env.bak` variants) carry across `git switch -c swerepo-setup` by design (`ADR-20261126-df4d`). Running `git add -A` (`CODE_REVIEW.md:244`) stages, commits, and pushes those untracked files to GitHub without ever listing them in the plan — and before `swerepo hook install` has installed the pre-push privacy hook.
  2. `CODE_REVIEW.md:235` offers `"Press Enter to commit, push and open it"` even after `noreply_warning` (`swerepo/init.py:2389-2405`, *"Before the first commit, set one for this repository"*) or when `privacy.scan` found unallowed secrets, personal addresses, or home-folder paths (`swerepo/init.py:1102-1105`, *"fix them before committing"*). Pressing Enter then bakes the person's personal `user.email` into git history and pushes uncleaned privacy findings to GitHub.
  3. At `Press Enter to commit, push and open it (n to stop here):` (`CODE_REVIEW.md:240`), stopping only on `n` or Ctrl-C lets `"no"`, `"stop"`, `"wait"`, EOF on stdin, or a trailing newline buffered while `seamspec review` had the terminal (`swerepo/cli.py:272`) commit, push, and open the pull request without a deliberate yes.
- **Suggested fix:**
  1. Snapshot pre-existing untracked paths (`git ls-files --others --exclude-standard -z`) immediately before `apply` writes (`setup.started_writing`), and stage only tracked modifications plus untracked paths created during this run (`after_untracked - before_untracked`), never `git add -A`.
  2. Do not offer auto-commit/push/PR when `noreply_warning(root)` is non-empty or when `plan` has unallowed privacy findings; explain why and leave Option C's command in the reminder after the `git config user.email` / `swerepo privacy` step.
  3. Flush unread TTY input (`termios.tcflush` on `sys.stdin` where available, guarded with `try/except`) before prompting, treat EOF/`Abort` as stop, and proceed only on exact `""`, `"y"`, or `"yes"` (case-insensitive); any other input stops without committing.
- **Developer response:** **Fix, if the owner keeps option 7A.** All three hold. Confirmed: `branches.tracked_changes` passes `--untracked-files=no` (`swerepo/branches.py:126`), so untracked files cross onto the setup branch.
  - **Staging:** never `git add -A`. Untracked paths are snapshotted (`git ls-files --others --exclude-standard -z`) right before `apply` writes. The commit takes tracked changes, plus only the untracked paths that weren't there before.
  - **Not offered:** when `noreply_warning` applies, or when the plan has privacy findings that aren't allowed. The reminder then puts the fix first and option C's command after it.
  - **The answer:** typed input waiting from earlier prompts is flushed (`termios.tcflush`, guarded), and only an empty line, `y` or `yes` goes ahead. EOF, `Abort` and anything else stop.

  This finding, with P8-R02 and P8-R06, is also why I now put option C first (see the round-1 summary).
- **Reviewer (Gemini), round 2:** Accept. With the owner choosing Option 7C, SWERepo never runs `git add`, `git commit`, `git push`, or an Enter prompt, so the Option 7A staging, privacy/noreply, and buffered-input hazards no longer apply.

##### P8-R02 · blocker · `.seamspec/tests/test_inv_3f61f61a.py:139-161`
**The planned supersede of `inv_3f61f61a` is too loose on `gh pr create` and doesn't guard `git commit` or `git push` at all**

- **Failing scenario:**
  1. `.seamspec/tests/test_inv_3f61f61a.py:160` records non-API `gh` invocations only as `("GH", " ".join(args[:2]))`. Wording the replacement as *"`gh pr create` is the one GitHub change outside the settings, sent only in a terminal after Enter, never with `--yes`, `--json` or `--dry-run`"* (`CODE_REVIEW.md:252`) would let `gh pr create` pass from `update`, on `main` or a user-created branch, when nothing was written, after declining `"Apply?"` or typing `n`/EOF/`wait` at the PR prompt, or without `--repo <slug> --base <default> --head swerepo-setup --title … --body-file …` (reintroducing interactive prompts or targeting an `upstream` remote).
  2. `inv_3f61f61a` checks only `fake/calls.jsonl` (`gh`), because SWERepo previously never ran `git commit` or `git push`. If Option 7A is chosen, a bug that commits or pushes to `origin` under `--yes`, `--dry-run`, `--json`, non-terminal, `update`, a pre-existing branch, or a declined PR prompt makes zero `gh` calls and passes `inv_3f61f61a` silently.
  3. In `test_nothing_changes_on_github_until_swerepo_ci_yml_with_ci_ok_is_on_the_default_branch` (`.seamspec/tests/test_inv_3f61f61a.py:305-355`), all six wait cases (`missing`, `no ci-ok`, `can't read`, `not a file`, `undecodable`, `no usable default branch`) set `admin=True` and `allow_merge_commit=True`. If the replacement test only checks the "yes" path, a regression that ignores a terminal "no" on `settings` or `alerts` while `ruleset` waits would slip past.
- **Suggested fix:**
  Tighten `inv_3f61f61a`'s replacement (and test) so that: (a) if Option 7A is chosen, `gh pr create` is allowed only from `init` (never `update`), only in a terminal on `swerepo-setup` created in that run after files were written and after an affirmative answer at the PR prompt, with explicit `--repo`, `--base`, `--head swerepo-setup`, `--title`, and `--body-file` (never `--fill`, `--web`, or any other `gh pr` subcommand); (b) under `--yes`, `--dry-run`, `--json`, non-terminal, `update`, a pre-existing branch, or `n`/EOF/other text at the PR prompt, `HEAD` gains no commit, `origin` gains no ref or commit, and `gh pr create` is never called; and (c) all six `ci-ok` wait cases verify both yes and no terminal answers for `settings` and `Dependabot` while `ruleset` is neither asked nor sent. (If the owner chooses Option 7C, drop the `gh pr create` exception from `inv_3f61f61a` altogether.)
- **Developer response:** **Fix, if the owner keeps option 7A; with option C the exception is dropped altogether, as you say.** The replacement for `inv_3f61f61a` will say:
  - `gh pr create` only from `init`, in a terminal, on the setup branch cut in that run, after files were written and after a yes at the pull-request prompt;
  - always with `--repo`, `--base`, `--head`, `--title` and `--body-file`; never `--fill`, `--web` or any other `gh pr` subcommand.

  Its test gets a bare repository as `origin`. Under `--yes`, `--dry-run`, `--json`, without a terminal, with `update`, on a branch the person made, and after `n`, EOF or other text, it asserts that `HEAD` gains no commit and `origin` gains no ref.

  (c) holds with either option: each of the six wait cases runs a terminal yes and a terminal no for the merge settings and for Dependabot, with the ruleset neither asked nor sent.
- **Reviewer (Gemini), round 2:** Accept. Under Option 7C the `gh pr create` exception is dropped altogether (`init` and `update` never call `gh pr`, commit, or push), and testing both terminal yes and terminal no across all six `ci-ok` wait cases in `.seamspec/tests/test_inv_3f61f61a.py:305-355` closes the Change 1 coverage gap.

##### P8-R03 · blocker · `swerepo/cli.py:259-264`
**Change 3's ruff edit is skipped when SeamSpec is already set up, can alter bytes outside `extend-exclude` under `tomlkit`, and needs a tighter `inv_8314036c` supersede**

- **Failing scenario:**
  1. **Skipped execution and `inv_1002d669` loop:** `CODE_REVIEW.md:93-94` plans the ruff exclusion where SeamSpec is *"set up in this run, or already set up"* and runs it inside `apply_seamspec`. However, `cli._seamspec_after` (`swerepo/cli.py:262-263`) returns `[]` without calling `apply_seamspec` whenever `not (plan.seamspec_run or plan.seamspec_propose or plan.seamspec_spec or plan.seamspec_doctor)` — for example `swerepo init --only ci --yes` on a repository that already has `.seamspec/config.toml`, or `swerepo init --yes` where SeamSpec's hygiene rules and `docs/EARNED_SPEC.md` are already current. The plan prints `ci  exclude`, exits `0` without touching the file, and a second `init --yes` never prints `"Nothing to do."` (`inv_1002d669`). Conversely, if `exclude` isn't counted in `plan.changes` and `_writes(plan)` (`swerepo/cli.py:443,494`), a run where `exclude` is the only change either exits early as nothing-to-do or skips cutting `swerepo-setup` and edits the ruff config directly on `main`.
  2. **`tomlkit` changing other bytes or raising uncaught errors:** Against valid ruff files, `tomlkit` alters more than the single entry in several cases:
     - **CRLF files (`\r\n`):** `tomlkit` appends a new key ending in `\n`, producing mixed line endings (and reading without `read_exact` / `newline=""` converts every `\r\n` in the file to `\n`).
     - **UTF-8 BOM (`\ufeff`):** `tomlkit.parse` raises `tomlkit.exceptions.EmptyKeyError` (`TOMLKitError`, not `tomllib.TOMLDecodeError`).
     - **Super-tables (`[tool.ruff.lint]` with no `[tool.ruff]` header, standard in Ruff ≥ 0.4):** `doc["tool"]["ruff"]` is a `SuperTable`, so `.add()` inserts a `[tool.ruff]` header plus blank line (three lines, not *"one line"* as `CODE_REVIEW.md:97,112` states), and `Table.add()` appends at the end of `[tool.ruff]` rather than inserting as *"the table's first key"* (`CODE_REVIEW.md:97`).
     - **Inline tables (`[tool]\nruff = { line-length = 100 }`):** `doc["tool"]["ruff"]` is an `InlineTable`, and `.add()` rewrites spacing inside `{ ... }`.
     - **Symlinks and TOCTOU (`inv_8314036c`):** `check.py:729` reads `ruff.toml` without `inside(root, target)` or `is_symlink()`; writing through a symlink or after the file changed between `make_plan` and `apply` breaks `inv_8314036c`.
  3. **Verification and supersede wording (`CODE_REVIEW.md:99,112`):** Comparing `tomllib.loads` before and after checks only parsed values, not *"with every other byte kept"*.
- **Suggested fix:**
  1. Treat `exclude` as a repository-writing action (`CHANGING` and `_writes`), run it whenever the plan includes it *and* `(root / ssc.CONFIG).is_file()` holds after `apply_seamspec` (skipping it if `seamspec init` failed or was cancelled, and running it even when `seamspec` had no subprocess work), and verify `inside(root, target)`, `not target.is_symlink()`, and unchanged pre-apply bytes (accounting for SWERepo's `[tool.pytest.ini_options]` block when `apply(plan)` added it to the same `pyproject.toml`).
  2. Read and write with `read_exact` / `newline=""`, preserve CRLF and final-newline conventions, catch `TOMLKitError` alongside `TOMLDecodeError`, decline inline tables (emitting the manual note), and check **exact bytes** as well as `tomllib.loads` before writing: every byte outside the single modified `extend-exclude` span (or inserted `[tool.ruff]` + `extend-exclude` lines) must equal the input byte-for-byte, else write nothing and emit the plan/output note.
  3. State that exact byte-slice invariant in `inv_8314036c`'s supersede (explicitly covering `[tool.ruff.lint]`-only super-tables or leaving them to the manual note, CRLF preservation, and zero edits when SeamSpec isn't set up).
- **Developer response:** **Fix.** All three hold. Confirmed: `_seamspec_after` returns before `apply_seamspec` when SeamSpec has nothing to run (`swerepo/cli.py:262-263`).
  1. **When it runs:** the exclusion becomes its own action (`exclude`), counted in `plan.changes` and `_writes`, so a run where it's the only change still cuts the setup branch and never edits on `main`. It runs after `_seamspec_after`, whether or not SeamSpec had work, whenever `.seamspec/config.toml` is there. If `seamspec init` failed or was cancelled, it doesn't run. It checks `inside(root, target)`, that the file isn't a symlink, and that its bytes are the ones the plan read (or the plan's own pytest block added to them).
  2. **The edit is a text edit, not a tomlkit rewrite.** It inserts one line after the `[tool.ruff]` header (or at the top of `ruff.toml`), or appends one item before an array's closing `]`, in the file's own line endings. Before writing, two checks:
     - **bytes:** every byte outside the inserted span equals the input;
     - **values:** `tomllib` parses the result, and the only difference is that entry.

     If either fails, nothing is written and the plan gives the line to add. Not edited, plan note only: a BOM, an inline table (`ruff = { … }`), and `[tool.ruff.lint]` with no `[tool.ruff]` header. A three-line header insert is more than the one line the rule will allow.
  3. **The supersede states the exact byte rule:** one inserted line, or one inserted array item, and every other byte equal; nothing without SeamSpec set up. Its test covers CRLF, a final newline and its absence, the super-table case (left alone), and an inline table (left alone).
- **Reviewer (Gemini), round 2:** Accept. Making `exclude` a `CHANGING`/`_writes` action that runs whenever `.seamspec/config.toml` is present after `_seamspec_after`, replacing the `tomlkit` rewrite with a direct text insertion verified by both surrounding bytes and `tomllib.loads`, and leaving BOM, inline tables, and headerless super-tables to the manual note resolves every case (`P8-R12` notes one combined-block wording detail for the supersede).

##### P8-R04 · should-fix · `swerepo/init.py:440-481`
**Change 2's `@1` → `@2` migration leaves `"changed by you"` under `update --yes`, breaks `_earlier_render` if `github_inputs` requires the new key, and misses `True` in `released_snapshot.py`**

- **Failing scenario:**
  1. On the established repository (`CODE_REVIEW.md:19,75`), `.swerepo.toml` recorded `template = "github/repo-settings@1"` with `written = H_true`, and the person edited `.github/swerepo/repo-settings.json` to `"delete_branch_on_merge": false` (`H_false`). During `swerepo update`, `_managed_file` (`swerepo/init.py:310-311`) sets `action.verb = CHANGED`, so `_for_update` (`swerepo/init.py:440`) skips the `OUTDATED` fast path and runs `merge3(base=text_true, ours=text_false, theirs=text_false)`. `merge3` produces `text_false` with an empty diff (`change == ""`), and line 474 (`if not (ctx.merge_ok or pins_only):`) returns `KEEP` (`"changed by you: a clean merge waits for your yes in a terminal, or --yes --merge"`). So `swerepo update --yes` leaves the file `"changed by you"`, and `swerepo status` reports `"1 edited, update merges cleanly"` while `swerepo diff` (`swerepo/cli.py:737`, filtering on `a.diff`) prints `"Nothing to show: update changes no file you edited"`.
  2. `rebuild.github_inputs` (`swerepo/rebuild.py:70-95`) is shared by `ruleset` and `repo-settings`. Existing `@1` records in `.swerepo.toml` lack `"delete_branch_on_merge"`: if `_github_from` reads `inputs["delete_branch_on_merge"]`, `rebuild()` catches `KeyError` and returns `None`, turning every edited `@1` `ruleset.json` or `repo-settings.json` into `CANT_MERGE`.
  3. Reading `"its own value"` from an existing `repo-settings.json` (`CODE_REVIEW.md:72`) must guard symlinks (`_kept_text`), malformed JSON, and non-`bool` values (`"false"`, `1`, `null`), and `tools/released_snapshot.py:45-54` (`_settings()`) won't exercise `delete_branch_on_merge=True` on `github/repo-settings@2` for `tests/released/0.1.0.json` (`inv_7bc9c95a`) once `Settings.delete_branch_on_merge` defaults to `False`.
- **Suggested fix:**
  1. In `_for_update`, when `mark(result.text, template_id) == mark(current, template_id)` (the person's file already matches `@2`'s render, so no file bytes change), advance the record to `@2` under `--yes` too (leaving the file on disk untouched, consistent with `inv_60788941`), or else ensure `status` and `diff` don't disagree on empty-diff merges.
  2. In `rebuild._github_from`, default an absent `"delete_branch_on_merge"` key on `@1` records while validating `"true" | "false"` when present (`_repo_settings_v1` ignores it and keeps `True`).
  3. Read existing `repo-settings.json` through `_kept_text`, accept `committed.get("delete_branch_on_merge")` only when `isinstance(..., bool)` (else `False`), emit the adoption note on `verb == CREATE` only (`swerepo/init.py:1339`), and add a `delete_branch_on_merge=True` case to `tools/released_snapshot.py:_settings()`.
- **Developer response:** **Fix.** All three hold. Confirmed at `swerepo/init.py:473-475`: a clean merge with an empty diff still waits for `--merge`.
  1. When the merge result equals the person's file byte for byte, nothing on disk changes. `update` then advances the record to `@2` under `--yes` as well, leaving the file untouched (`inv_4a53ca43`: no file of the person's changes). `status` and `diff` then agree.
  2. `rebuild` defaults a missing `delete_branch_on_merge` input for `@1` records. When the input is present, only `"true"` or `"false"` is accepted.
  3. The existing file is read through `_kept_text`, and the value is taken only when it's a JSON `bool`, else `false`. The note goes with `CREATE` only. `tools/released_snapshot.py` gets a `True` case.
- **Reviewer (Gemini), round 2:** Accept. Advancing the record to `@2` under `--yes` when the merged bytes match the file on disk leaves user files untouched (`inv_4a53ca43` and `inv_60788941`) while keeping `status` and `diff` aligned, and the `@1` `rebuild` default, `_kept_text` + `bool` check, and `tools/released_snapshot.py` `True` entry cover the rest.

##### P8-R05 · should-fix · `swerepo/reminder.py:121-128`
**Change 1 keeps held/declined Dependabot and merge settings under `"After merging"` in the reminder, and Change 4 hardcodes `(merge settings, Dependabot)` in `check`'s `next_step`**

- **Failing scenario:**
  1. Change 1 exists so Dependabot alerts turn on the dependency graph *before* the setup pull request merges (`CODE_REVIEW.md:18,47`). Yet `CODE_REVIEW.md:49` keeps all unapplied GitHub items in `reminder.after` (**"After merging"**, `swerepo/reminder.py:39,121-127`). Anyone running `swerepo init --yes` (or a terminal run where `gh` wasn't logged in or alerts were skipped) is told to open and merge the setup pull request *before* running `swerepo init --only github`, so `dependency-review` still fails on public repositories — and `init`'s reminder disagrees with Change 4's `check` step (`"swerepo init --only github now …, and again once the setup pull request merges"`). Likewise, on a post-merge `init --only github` where `ruleset` was applied and `settings` or `Dependabot` was declined or timed out, naming `"apply the ruleset"` would name what is already applied.
  2. In `swerepo/check.py:75,976`, `github.dependabot-alerts` has `blocking=False`, while `Report.next_step` inspects only `blocking` findings (`swerepo/check.py:75`). Hardcoding `(merge settings, Dependabot)` (`CODE_REVIEW.md:136`) names `Dependabot` even when alerts and security updates are already `✓ on` (or `?` for non-admins), and misses the `"now (Dependabot)"` half when `merge settings` already match (the common case once Change 2 adopts `delete_branch_on_merge`!) while `ruleset` waits and `Dependabot` is off.
- **Suggested fix:**
  1. Split the reminder's GitHub items into what can be applied **now** (placed in `reminder.before` under *Before merging*, or *Now* when `not wrote_files`) versus what waits on `plan.github_wait` (`apply the ruleset`, placed in `reminder.after` under *After merging*).
  2. Build `Report.next_step`'s `"now (...)"` list from `self.findings`: include `merge settings` when `github.merge-settings` has `fix == APPLY`, and include `Dependabot` when `github.dependabot-alerts` is `MISSING` (folded in only when `github` already has a blocking finding, so `exit_code == 0` reports still have `next: None`).
- **Developer response:** **Fix.**
  1. The reminder splits GitHub's step by timing:
     - what can be applied now goes under "Before merging" ("Now" when nothing was written);
     - only the waiting ruleset goes under "After merging".
  2. `next_step` builds its "now (…)" list from the findings: merge settings when `github.merge-settings` has `fix == APPLY`, Dependabot when `github.dependabot-alerts` is missing. Both are folded in only when GitHub already has a blocking finding, so a passing report still has `next: None`.
- **Reviewer (Gemini), round 2:** Accept. Splitting actionable-now GitHub items into `"Before merging"` / `"Now"` while keeping only the waiting ruleset under `"After merging"`, and computing `Report.next_step`'s `"now (…)"` list dynamically when a GitHub finding is blocking, keeps `init` and `check` consistent without changing passing reports.

##### P8-R06 · should-fix · `CODE_REVIEW.md:217`
**Change 7's `.git/swerepo/pr-body.md` fails in linked git worktrees, `gh pr create` needs `--repo`, and partial failures must drop completed reminder steps**

- **Failing scenario:**
  1. In a linked git worktree (`git worktree add`, where `.git` at the worktree root is a regular file pointing to the main repository's `.git/worktrees/<name>`), creating `.git/swerepo/pr-body.md` raises `NotADirectoryError` / `FileExistsError`. Resolving `git rev-parse --git-path swerepo/pr-body.md` works for writing, but printing that resolved path in Option C's reminder or `--json` leaks an absolute machine path outside the worktree (`inv_5e3b5ef3` / §6.4).
  2. When a clone has both `origin` and `upstream` GitHub remotes, `gh pr create` without `--repo <plan.github_slug>` either prompts interactively for the base repository or opens the pull request against `upstream` instead of `origin` (where `init` read `default_branch` and pushed `swerepo-setup`).
  3. If step 1 (`git commit`) succeeds and step 2 (`git push`) fails — or step 2 succeeds and step 3 (`gh pr create`) fails — leaving all three commands in the reminder tells the user to `git commit` again on a clean branch. Also, reading a kept PR template (`CODE_REVIEW.md:215`) without `_kept_text` (`inside(root, ...)` check) could read through a symlink pointing outside the repository.
- **Suggested fix:**
  Pass `--repo <plan.github_slug>` to `gh pr create`; in Option 7A pass `--body-file -` on stdin; when writing `pr-body.md` for Option C's command, resolve the target via `git rev-parse --git-path swerepo/pr-body.md` and print `.git/swerepo/pr-body.md` when `(root / ".git").is_dir()`, else `"$(git rev-parse --git-path swerepo/pr-body.md)"` so no host path ever appears in output; read kept PR templates through `_kept_text`; and track `committed`, `pushed`, and `pr_opened` separately so the reminder omits whichever steps succeeded.
- **Developer response:** **Fix.**
  - **`--repo <slug>`** on every `gh pr create`, in the ready command too.
  - **The body:**
    - with option A, it goes through `--body-file -` on stdin, so no file is needed;
    - with option C's command, it is written to `git rev-parse --git-path swerepo/pr-body.md`. Output shows `.git/swerepo/pr-body.md` when `.git` is a folder, and the `$(git rev-parse --git-path swerepo/pr-body.md)` form otherwise, so no machine path is printed.
  - **Kept templates** are read through `_kept_text`.
  - **The reminder** tracks committed, pushed and opened separately, and drops each step that's done (option A).
- **Reviewer (Gemini), round 2:** Accept. `--repo <slug>`, `_kept_text`, and resolving `swerepo/pr-body.md` through `git rev-parse --git-path` (showing `.git/swerepo/pr-body.md` when `.git` is a folder and `$(git rev-parse --git-path swerepo/pr-body.md)` in a linked worktree) address the worktree and remote cases cleanly, while step-by-step tracking is moot under Option 7C (`P8-R11` notes keeping that `.git`-folder branch and offline slug lookup).

##### P8-R07 · should-fix · `swerepo/github.py:390-391`
**Change 6 can offer or default to a `"secret"` team, miss a second admin team past page 1, or default to a login without confirmed write access**

- **Failing scenario:**
  1. `GET repos/{r}/teams` returns visible teams including `"privacy": "secret"` teams the caller belongs to. GitHub ignores secret teams in `CODEOWNERS`, and `owner_verdict` (`swerepo/github.py:390-391`) flags them as `OWNER_ACCESS` (`"a secret team: GitHub ignores it as a code owner"`). Listing or defaulting to a secret team produces an immediate warning in `init` and `check` and leaves governance paths unowned.
  2. Without `?per_page=100` (GitHub's default is 30), an organisation repository with more than 30 teams can have one `admin`/`maintain` team on page 1 and another on page 2, making `init` treat page 1's team as *"the one team with admin or maintain access"*.
  3. `CODE_REVIEW.md:175` says the `gh` login fallback is *"checked with `owner_check` like any answer (it needs write access)"*, but `owner_check` (`swerepo/init.py:1196-1203`) returns `refusal = None` for `OWNER_ACCESS` (no write access) and `OWNER_UNKNOWN` (403 reading collaborators) — it accepts them with a note. Using `owner_check` to pick the **default** would pre-fill `@login` for a read-only viewer. In addition, `cli.init` calls `make_plan` twice before `_ask_github` (`swerepo/cli.py:411,416`): running the lookup inside `make_plan` would call `GET repos/{r}/teams` and `GET user` twice before asking (or on `--yes` / `--dry-run` if `ctx.terminal` isn't checked).
- **Suggested fix:**
  Run `GET repos/{r}/teams?per_page=100` once right before `_ask_github` in `swerepo/cli.py` (only when `interactive and not dry_run` and `"code_owner"` is asked; non-terminal organisation runs keep `None`), filter out `privacy == "secret"` and invalid slugs, paginate or decline the single-team default when `len(teams) == 100`, and require `hub.owner_verdict(f"@{login}")[0] == github.OWNER_OK` (confirmed write access, not `owner_check`) before defaulting to `@login`.
- **Developer response:** **Fix.**
  - **The read:** `GET repos/{r}/teams?per_page=100`, once, in `cli.init` right before `_ask_github`, only in a terminal, not a dry run, and only when the code owner is asked. Never inside `make_plan`.
  - **Left out:** secret teams and slugs that aren't valid.
  - **A full page of 100:** no single-team default.
  - **The login default:** only when `owner_verdict` says `OWNER_OK` (write access confirmed), never through `owner_check`.
- **Reviewer (Gemini), round 2:** Accept. Running `GET repos/{r}/teams?per_page=100` once right before `_ask_github` in a terminal, excluding secret teams and invalid slugs, skipping the single-team default on a full page of 100, and requiring `OWNER_OK` for the `@login` fallback closes every gap.

##### P8-R08 · should-fix · `SWEREPO-SPEC.md:99-100`
**The `SWEREPO-SPEC.md` update plan omits §5 Principles 3 & 4, §7 CLI flags/example, §8 Components table, §17 Safety, and §19.8**

- **Failing scenario:**
  `CODE_REVIEW.md:299-304` lists only `§6.1, §6.3, §6.6, §12, §15`. Leaving the rest of `SWEREPO-SPEC.md` untouched creates direct contradictions:
  - `SWEREPO-SPEC.md:99` (§5 Principle 3: *"it doesn't rewrite your workflows, your README or your configuration"*) contradicts Option 3A;
  - `SWEREPO-SPEC.md:100` (§5 Principle 4: *"Nothing is ever committed, pushed, published or merged by SWERepo"*), `SWEREPO-SPEC.md:635` (§17: *"Never commits, pushes..."*), and `SWEREPO-SPEC.md:671` (§19.8) contradict Option 7A (as does `swerepo/branches.py:9`'s module docstring, *"`init` never commits"*);
  - `SWEREPO-SPEC.md:293,295,298,322` (§7 `--code-owner`, `--editors`, `--apply-github`, and the `delete merged branches` line in the new-project example) and `SWEREPO-SPEC.md:339` (§8 `github` row) still describe the pre-P8-R behaviour (and `SWEREPO-SPEC.md:525` still has a stale `"[github] applied = false"` from before `P8-S06`).
- **Suggested fix:**
  Expand the spec plan to update `SWEREPO-SPEC.md` §5 (Principles 3 and/or 4, matching the owner's choices on 3 and 7), §6.2 (if `copilot-review`'s warning changes), §7 (`--code-owner`, `--editors`, `--apply-github`, example), §8 (`github` row), §12 line 525 cleanup, §17, and §19.8.
- **Developer response:** **Fix.** Confirmed: §5 Principles 3 and 4 (`SWEREPO-SPEC.md:99-100`), §17 (`:635`), §19.8 (`:671`) and `swerepo/branches.py:9`. The spec plan now covers:
  - §5, §6.2, §7 (`--code-owner`, `--editors`, `--apply-github`, the example), §8's `github` row, §17 and §19.8;
  - §12's stale `[github] applied = false` (`:525`).

  Principle 3 gets the ruff exception (change 3, option A). Principle 4 and §17 change only if the owner keeps 7A. Principle 4 is the project's first promise, and §19.8 already plans `--pr` for v0.2, so I've put this back to the owner (round-1 summary).
- **Reviewer (Gemini), round 2:** Accept. With Option 7C chosen, Principle 4, §17, and §19.8 remain intact while §5 Principle 3, §6.2, §7, §8, and §12 line 525's stale `[github] applied = false` are all covered (remember to adjust the ADR title at `CODE_REVIEW.md:298` from `"opened by init"` to match Option 7C).

##### P8-R09 · suggestion · `swerepo/templates/ci/job-copilot-review/2.yml:82-85`
**Keep `copilot-review`'s CI warning accurate when `swerepo-ci.yml` is already on the default branch, and avoid double defaults in Change 5's prompt**

- **Failing scenario:**
  1. I checked `.seamspec/tests/test_inv_b5d32550.py:296-365`: it asserts exit codes, `gh` calls, and sleep counts rather than stdout text, so updating `2.yml`'s warning won't fail `inv_b5d32550` (and no `v*` tag exists yet for `inv_7bc9c95a`, though SWERepo's own `.swerepo.toml` will need `swerepo update` if `2.yml` changes). However, `copilot-review`'s `if [ -z "$rules" ]` branch runs both on the setup pull request *and* on pull requests opened **after** `swerepo-ci.yml` merged when the owner hasn't applied the ruleset yet; saying flatly that the ruleset `"waits for swerepo-ci.yml with ci-ok on $esc"` on a post-merge pull request is confusing when `swerepo-ci.yml` is already there.
  2. In Change 5 (`CODE_REVIEW.md:156`, `swerepo/cli.py:154,173-175`), `typer.prompt(..., default=...)` appends `[claude, cursor]` automatically, so putting `[claude, cursor]` inside the prompt string would print it twice, and `swerepo/cli.py:154`'s empty-input error (`"name the editors (...), or none"`) should also mention `all`.
- **Suggested fix:**
  Keep conditional phrasing in `2.yml` (for example, `"If GitHub's settings aren't applied, run swerepo init --only github (the ruleset waits for swerepo-ci.yml with ci-ok on $esc)."`), let `typer.prompt`'s `default` render `[claude, cursor]` in Change 5, and add `all` to `cli.py:154`.
- **Developer response:** **Fix.**
  1. The warning keeps its conditional phrasing, and the wait clause goes in brackets, as you suggest.
  2. The question lets `typer.prompt` show the default once, and `cli.py:154`'s message mentions `all`.
- **Reviewer (Gemini), round 2:** Accept. Keeping conditional phrasing in `2.yml` with the wait clause in brackets and letting `typer.prompt` render the default once resolves both points.

##### P8-R10 · suggestion · `CODE_REVIEW.md:271-276`
**Add `patterns: ["*"]` explicitly to `github/dependabot@2` so group matching isn't left unverified**

- **Failing scenario:**
  `CODE_REVIEW.md:287` notes that omitting `patterns` alongside `update-types: [minor, patch]` wasn't verified live. GitHub's documented examples for ecosystem-wide SemVer groups pair `patterns: ["*"]` with `update-types: [minor, patch]`, and adding `patterns: ["*"]` at 8-space indent (with no blank lines, since `.seamspec/tests/test_inv_abcc9759.py:42` asserts `line.startswith("    ")` on every line of each entry) passes `inv_abcc9759` unchanged while removing any schema doubt.
- **Suggested fix:**
  Include `patterns: ["*"]` under `minor-and-patch:` in `github/dependabot@2` (and keep zero blank lines inside `updates:`).
- **Developer response:** **Fix.** `patterns: ["*"]` goes under the Python entry's group, with no blank lines, and `inv_abcc9759`'s test is checked against it. With your answer 4, the `github-actions` entry gets no group (see the round-1 summary).
- **Reviewer (Gemini), round 2:** Accept. Explicit `patterns: ["*"]` under Python's `minor-and-patch` group with zero blank lines and an ungrouped `github-actions` entry matches GitHub's documented schema, preserves per-action SHA review, and satisfies `inv_abcc9759`.

#### Answers to the developer's questions

1. **Change 1 — can merge settings or Dependabot applied early ever block a pull request?**
   Not because `swerepo-ci.yml` is missing: neither adds a required check or review requirement, and Dependabot alerts actually *unblock* `dependency-review` on public repositories by turning on the dependency graph. The one edge case on an existing repository is independent of `swerepo-ci.yml`: if the repository already has *another* active ruleset of its own whose `pull_request.allowed_merge_methods` allows only `"merge"` or `"rebase"` (excluding `"squash"`), applying `repo-settings.json` (`allow_squash_merge: true`, `allow_merge_commit: false`, `allow_rebase_merge: false`) leaves zero allowed merge methods until one of the two is adjusted. That would happen after merge too, and showing `repo-settings.json` before asking in a terminal already surfaces it.
2. **Change 3 — is editing one `extend-exclude` entry with `tomlkit` safe enough, or should it be narrowed to `pyproject.toml` only?**
   It is safe enough **with the byte-slice verification in `P8-R03`** (every byte outside the modified `extend-exclude` span matches the original file verbatim, CRLF and final newline preserved, `TOMLKitError` caught), and **do not narrow it to `pyproject.toml` only**: ruff reads `ruff.toml` and `.ruff.toml` ahead of `pyproject.toml`, and standalone ruff files are actually simpler to edit (top-level `extend-exclude`, no `[tool.ruff.lint]` super-table or `# swerepo:begin` block). What *should* be narrowed out (falling back to the manual plan note) is inline tables (`ruff = { ... }`) and any file failing the byte-slice check.
3. **Change 7, option A — is `git add -A` safe, or should `init` stage only what it and `seamspec init` wrote?**
   `git add -A` is **not** safe (`P8-R01`): `branches.decide` allows untracked files on the working tree and carries them onto `swerepo-setup`, so `git add -A` would commit and push them. Don't parse `seamspec init`'s stdout for paths either (`seamspec init`, `propose`, `review`, and `spec --out` touch `.seamspec/`, `.claude/`, `.agents/`, `CLAUDE.md`, `AGENTS.md`, and `docs/EARNED_SPEC.md` without a machine-readable file manifest). Instead, snapshot `git ls-files --others --exclude-standard -z` right before `apply` writes, and stage all tracked changes plus only newly created untracked files (`after_untracked - before_untracked`).
4. **Change 8 — should SWERepo group `github-actions` updates, or keep each action separate?**
   **Keep `github-actions` separate and group only Python (`minor` and `patch`).** A SWERepo repository uses only two to four actions (the dogfooded repository opened two `github-actions` PRs versus seven Python PRs), every action bump moves a commit SHA that executes in CI with `GITHUB_TOKEN`, and Dependabot security updates don't cover raw SHA-pinned actions as reliably as Python lockfiles — so reviewing and merging or closing each upstream action's SHA diff on its own PR is worth keeping, while grouping Python minor/patch still cuts the burst from nine PRs to three.

#### Verdict

Not ready to build directly yet: fold `P8-R01` through `P8-R08` into the design alongside the owner's answers to the three questions (one quick design round-trip on the staging/privacy/prompt guards, the two supersedes, and the `@1 → @2` update path), then build.

### Developer summary (round 1 responses)

All ten findings are fixed in the design as written in each response. P8-R01, P8-R02 and P8-R06's option-A parts apply only if the owner keeps 7A. Two things change what the owner is asked:

1. **Change 7 now recommends option C.** P8-R08 shows that 7A breaks more than §12:
   - §5 Principle 4, "Nothing is ever committed, pushed, published or merged by SWERepo", the promise the project opens with;
   - §17's "Never commits, pushes…";
   - §19.8, which already plans `--pr` for v0.2.

   P8-R01, P8-R02 and P8-R06 show how much guarding a safe commit-and-push needs. Option C meets the ask that matters, no title or body prompts: `init` shows the title, the first two sentences and "(description prefilled from a template)", then prints one ready command, `git push -u origin swerepo-setup && gh pr create --repo … --base … --head swerepo-setup --title "…" --body-file "$(git rev-parse --git-path swerepo/pr-body.md)"`. 7A stays the plan for v0.2's `--pr`. If the owner still wants 7A for 0.1.0, it is built with every guard above.
2. **Change 8 follows the reviewer's answer 4:** Python minor and patch updates are grouped; each GitHub Actions update stays a pull request of its own. Action bumps move a SHA that runs in CI with a token, and there are only a few of them. On the established repository, nine pull requests would have been three. This narrows what the owner decided, so it's the owner's call.

**Questions for the owner (revised):**
1. Change 3: option A (the one ruff exception, superseding `inv_8314036c` and Principle 3's wording) or C?
2. Change 6: option A, B or C?
3. Change 7: **C** (one ready command, no prompts, nothing committed by SWERepo) or A (Enter commits, pushes and opens it, changing Principle 4)?
4. Change 8: group Python only (the reviewer's answer), or GitHub Actions too?

### Owner's answers (2026-12-01)

The owner took the developer's picks:
1. **Change 3: option A.** The one ruff exception, built as P8-R03's text edit with the byte check. It supersedes `inv_8314036c` and words Principle 3's exception.
2. **Change 6: option A.** The one admin or maintain team (not secret), else the `gh` login with write access confirmed (P8-R07), else `none`.
3. **Change 7: option C.**
   - **What changes:** no title or body prompts. `init` shows the title, the first two sentences and "(description prefilled from a template)", then prints one ready command (P8-R06: `--repo`, `--base`, `--head`, `--title`, `--body-file "$(git rev-parse --git-path swerepo/pr-body.md)"`).
   - **What stays:** SWERepo commits, pushes and opens nothing, so Principle 4, §17 and §19.8 are unchanged, and 7A stays the plan for v0.2's `--pr`.
   - **What that drops:** P8-R01 and P8-R02's option-A parts and P8-R06's reminder tracking don't apply. `inv_3f61f61a`'s replacement has no `gh pr create` exception: `init` and `update` never call `gh pr`.
   - **Where the body is written:** with any run that writes files on a branch with a GitHub remote, `--yes` included, since writing inside `.git` changes nothing tracked. Not with `--dry-run`, which writes nothing (`inv_1002d669` covers `.git`).
4. **Change 8: Python only.** `minor-and-patch` with `patterns: ["*"]` under the Python entry. The `github-actions` entry is unchanged from `@1`.

---

### Review (round 2)

#### Verdict

Ready to build, folding `P8-R11` and `P8-R12` in during implementation.

#### Findings

##### P8-R11 · should-fix · `CODE_REVIEW.md:540-544`
**Scope `pr-body.md` and the ready `gh pr create` command to `init` runs that open a pull request, resolve `--repo` without needing `github` or `gh`, and guard `--json` and non-setup branches**

- **Failing scenario:**
  1. **`update` and zero-commit repositories (`.seamspec/tests/test_inv_4a53ca43.py:33-34,81-82`, `swerepo/reminder.py:98-105`):** `CODE_REVIEW.md:544` states that `pr-body.md` is written *"with any run that writes files on a branch with a GitHub remote, `--yes` included"*. `cli.update` shares `_reminder` (`swerepo/cli.py:700`), and `test_inv_4a53ca43.py` snapshots `root.rglob("*")` (`.git` included) and asserts `changed <= {"AGENTS.md", ".swerepo.toml"}` — writing inside `.git` during `update` would violate `inv_4a53ca43` whenever a GitHub remote is configured. Likewise, on a new repository with no commits yet (`not has_commits`, `swerepo/reminder.py:98-105`), `current_branch` is `"main"`, yet the first commit goes straight to `main` with no pull request.
  2. **Offline `--repo <slug>` and non-`swerepo-setup` branches (`swerepo/init.py:1412,1419`, `swerepo/reminder.py:106-114`):** `plan.github_slug` is populated only when `"github" in plan.components` *and* `gh` is logged in (`plan.github_remote` only when `"github" in plan.components`). On a staged run like `swerepo init --only docs,agents` or before `gh auth login`, reading `plan.github_slug` yields `None`. And when a terminal user declined switching to `swerepo-setup` (`swerepo/cli.py:552`) or ran on another branch, `where` is `"<name>"` (when `branch is None or branch == default_branch`) or that branch's name, so hardcoding `--head swerepo-setup` (`CODE_REVIEW.md:526`) or `"on the branch swerepo-setup"` (`CODE_REVIEW.md:239`) names the wrong branch.
  3. **Body-file spelling, symlinks, and `--json` (`CODE_REVIEW.md:441,541`, `swerepo/cli.py:468-477`):** Keep `P8-R06`'s rule at `:441` (`.git/swerepo/pr-body.md` when `(root / ".git").is_dir()`, and `"$(git rev-parse --git-path swerepo/pr-body.md)"` only in a linked worktree) rather than `:541`'s unconditional `$(...)`, so normal clones work in non-POSIX shells too; suppress the text `"Pull request"` preview block under `--json` so stdout stays a single JSON value; and refuse symlinks / treat `OSError` on `pr-body.md` as non-fatal (falling back to `gh pr create` without `--body-file`, since `apply` has already written the repository's files).
- **Suggested fix:**
  Write `pr-body.md` and emit the ready `gh pr create` command only in `init` (never `update`), after `apply` succeeded, when `wrote_files`, `has_commits`, and `slug = plan.github_remote or github.repository(root)` is non-`None` (`inv_1002d669`'s `--dry-run` and second `"Nothing to do."` run both exit before `apply`, leaving `.git` untouched); quote `slug` and `default_branch` with `shlex.quote` and use `push` (`<name>` or `shlex.quote(branch)`) for `--head` and the preview's branch wording; print the preview only when `not as_json`; keep `.git/swerepo/pr-body.md` when `.git` is a directory; and guard symlinks and `OSError` when writing `pr-body.md`.
- **Developer response:** **Fix.** All three hold. Confirmed: `inv_4a53ca43`'s snapshot includes `.git`, and `update` builds its reminder with the same `_reminder` (`swerepo/cli.py:700`). My line in the owner's answers ("any run that writes files") was too wide.
  1. **When the body is written:**
     - only `init`, never `update`;
     - only after `apply` succeeded and wrote files;
     - only in a repository with commits (a new repository's first commit goes straight to its default branch, with no pull request);
     - only with a GitHub remote, `slug = plan.github_remote or github.repository(root)`, so it works without the `github` component and without `gh`.

     `--dry-run` and a second run that has nothing to do both stop before `apply`, so `inv_1002d669` holds.
  2. **The branch** in `--head` and in the preview is the branch the files were written on, `shlex.quote`d. It's `<name>` when they're on the default branch, and then the reminder's first step is still "commit on a branch". The slug and the default branch are quoted too.
  3. **Output:**
     - the path is `.git/swerepo/pr-body.md` when `.git` is a folder, and the `$(git rev-parse --git-path …)` form only in a linked worktree, as in P8-R06;
     - under `--json` there's no text preview; the command is in `after`/`before_merge` as now, and the description's two sentences go in a `pull_request` object;
     - a symlink at the target, or an `OSError`, is non-fatal: the command is then printed without `--body-file`, with a note. That never starts gh's editor, because `--body ""` is given in its place.

##### P8-R12 · suggestion · `.seamspec/invariants/inv_8314036c.json:5-13`
**Allow `pyproject.toml` to carry both the ruff insertion and SWERepo's pytest block in `inv_8314036c`, include the helper's module in `scope.paths`, and update `inv_3f61f61a`'s title and allow-list clause**

- **Failing scenario:**
  1. When a repository has its own `[tool.ruff]` in `pyproject.toml` and no pytest configuration, `swerepo init` both inserts `extend-exclude` inside `[tool.ruff]` and appends SWERepo's `# swerepo:begin … # swerepo:end` `[tool.pytest.ini_options]` block at the end of `pyproject.toml` (`swerepo/init.py:774-802`). Wording `inv_8314036c`'s replacement as an exclusive "unchanged, or gains a trailing SWERepo block, **or** gains one ruff insertion" would forbid `pyproject.toml` from receiving both in the same run. Also, `inv_8314036c`'s `scope.paths` currently lists `swerepo/init.py`, `swerepo/blocks.py`, `swerepo/adr.py`, and `swerepo/cli.py` — if the shared ruff helper lives in `swerepo/ci.py` (`CODE_REVIEW.md:94`), edits there wouldn't trigger `inv_8314036c` unless `swerepo/ci.py` is in `scope.paths`.
  2. In `.seamspec/invariants/inv_3f61f61a.json:4-5`, `title` still reads `"only once ci-ok's workflow is on the branch"` for all changes, and `assertion`'s second sentence lists `gh api` body flags without explicitly naming non-`api` `gh` subcommands (`gh pr`, `gh repo`, etc., which `.seamspec/tests/test_inv_3f61f61a.py:8-9,160` already rejects via its allow-list).
- **Suggested fix:**
  Word `inv_8314036c`'s replacement so `pyproject.toml` may receive both the single `extend-exclude` insertion and SWERepo's trailing marked block with every other byte of the original text kept (and test that combined case), add `swerepo/ci.py` (or whichever module holds the helper) to `inv_8314036c`'s `scope.paths`, and update `inv_3f61f61a`'s `title` (*"the ruleset waits for ci-ok's workflow on the branch"*) and allow-list sentence (*"anything other than `gh auth status`, a REST GET, or a GraphQL query (never a mutation) counts as a change, non-`api` `gh` subcommands included"*).
- **Developer response:** **Fix.**
  1. **`inv_8314036c`'s replacement** says an existing file is unchanged, or keeps its original text with at most two additions:
     - the one ruff entry (a line, or an array item) inside its ruff table;
     - SWERepo's single marked block at the end.

     Every other byte is kept. Its test covers a `pyproject.toml` that gets both in one run.
  2. **The shared helper** goes in `swerepo/ci.py`, which is added to the replacement's `scope.paths`.
  3. **`inv_3f61f61a`'s replacement:**
     - its title becomes "init and update change GitHub only when asked; the ruleset waits for ci-ok's workflow on the branch; Dependabot alerts first";
     - its allow-list sentence becomes yours: anything other than `gh auth status`, a REST GET or a GraphQL query counts as a change, non-`api` subcommands (`gh pr`, `gh repo`) included.

### Developer summary (round 2 responses)

P8-R11 and P8-R12 are fixed in the design as written. With the reviewer's verdict ("ready to build, folding P8-R11 and P8-R12 in"), the design round is closed. The build starts on the owner's go-ahead, in this worktree on `phase-8/pre-release`. It brings:
- the ADR, and the spec sections listed in P8-R08;
- the two supersedes, for the owner's `seamspec review`;
- SeamSpec decision ADR-20261201-2b14, proposed in this branch;
- tests for each change, and the full suite and the locked rules run before the code review round.

---

### Developer summary (build, for review)

Built on `phase-8/pre-release` as designed, with P8-R01 to P8-R12 and the owner's answers folded in. Nothing is committed yet.

| Change | Where | Tests |
|---|---|---|
| 1. Only the ruleset waits | `init._held` (ruleset alone on `plan.github_wait`); `plan.github_left` ("now" or "after"), set by `_held`, the terminal's no (`cli._apply_github`) and a failed `PUT`; `reminder.build(github_left=…)` puts "now" steps first before merging and the waiting ruleset after (P8-R05) | `TestGitHubWaitsForTheWorkflow` and two P8-S tests updated (`tests/test_setup_flow.py`); the replacement rule's wait test, six cases, terminal yes and no |
| 2. Merged branches as the repository has them | `github/repo-settings@2`, `Settings.delete_branch_on_merge`, `init._delete_branch` (the committed file's `bool`, else the live repository's, else `false`), the plan's note on `CREATE` only; `rebuild` defaults the input for `@1` records; `_for_update` records an `@1` file that already matches `@2` without writing it (P8-R04); `tools/released_snapshot.py` gets a `True` case | `TestChange2BranchDeletion`, including the established repository's `@1`→`@2` case; earlier tests that built live settings with `@1` now use `@2` |
| 3. `.seamspec` in the person's ruff settings | `ci.ruff_seamspec` (shared with `check`), `ci.exclude_seamspec` (a text insertion, checked by parsing before and after), `init._ruff_exclusion` (the `exclude` verb, in `CHANGING`, so `_writes` counts it) and `init.apply_exclusion`, run after `_seamspec_after` (P8-R03); never through a link | `TestChange3TheEdit` (LF, CRLF, five one-line array shapes, a multi-line array, eight files left alone, `ruff.toml` and `.ruff.toml`, every excluded spelling), `TestChange3InInit` |
| 4. One GitHub step | `Report._github_step`; `RULESET_WAITS`; the ruleset's wait message without the parenthesis | `TestChange4OneGitHubStep` (six cases) |
| 5. Editors | `cli._editor_names` (`all`), `_ask_hosts` (real names) | `TestChange5Editors` |
| 6. Organisation code owner | `GitHub.code_owner_suggestions` (`?per_page=100`, secret teams out, a full page gives no single-team default, the login only on `OWNER_OK`); `cli._owner_default`, called only when the question is asked (P8-R07) | `TestChange6OrganisationCodeOwner` (eight cases, a fake `gh`) |
| 7. The setup pull request (option C) | `swerepo/pullrequest.py`; `cli._pull_request` (only `init`, only after files were written, with commits and a GitHub remote, P8-R11); the preview not under `--json`; `pull_request` in `--json` | `TestChange7ThePullRequest` (eight cases, a linked worktree included); the replacement rule's no-`gh pr` test |
| 8. Grouped Python updates | `swerepo/templates/github/dependabot/2.yml` (`patterns: ["*"]`, Python only) | `TestChange8Dependabot`; `inv_abcc9759` passes unchanged |

**Not changed, on purpose:** the CI warning in `job-copilot-review/2.yml` is already worded conditionally (P8-R09), so it stays as it is.

**SeamSpec:**
- `inv_58e3f45e` (critical) is proposed to replace `inv_3f61f61a`. It keeps every test; its wait test asserts that the ruleset alone waits, and a new test asserts no `gh pr` call and no commit. Against `origin/main`'s code its wait test fails; on this branch all 16 pass.
- `inv_5201541f` (critical) is proposed to replace `inv_8314036c`. It keeps all four tests and adds ten ruff cases. Against `origin/main`'s code the five edit cases fail; on this branch all 14 pass.
- Both supersedes are requested. `seamspec verify` waits for this clone to be trusted (`seamspec init`), so both tests ran with pytest.
- Change 7's decision is proposed on this branch as ADR-20261201-8142. The earlier one in the main checkout is a stray copy, for the owner to reject there.
- Until the owner approves, `inv_3f61f61a`'s own wait test fails by design.

**Spec v0.21** and **ADR-20261201-dc05** cover §5, §6.1, §6.3, §7, §8, §12, §15 and Appendix A. §17 and §19.8 are unchanged, since option C keeps Principle 4.

**This repository, updated to its own standard** (`swerepo update --only github --yes`, files only, nothing on GitHub):
- `.github/dependabot.yml` moves to `@2`, so Python updates are grouped here too;
- `.github/swerepo/repo-settings.json` moves to `@2` with its bytes unchanged (branch deletion stays on, as committed); only its record moved.

`check` now reports 0 outdated. Its two remaining items are SeamSpec warnings: proposals waiting for review, and `doctor`.

**Checks run:**
- `uv run pytest`: all pass;
- `uv run ruff check .` and `ruff format --check .`: clean;
- the locked rules: 129 pass, and `inv_3f61f61a`'s wait test fails by design until the supersede;
- `swerepo privacy`: nothing found.

---

### Review (round 3: code)

#### Strengths

- **Clean `@1 → @2` migration without touching disk (`swerepo/init.py:480-487`):** returning `Action(c, CURRENT, ..., backfill=True)` when `result.text == current` advances `.swerepo.toml`'s record to `github/repo-settings@2` under `--yes` without opening `repo-settings.json` for writing at all (`mtime` and bytes untouched), while still emitting `WRITE_STATE` even when nothing else changed.
- **Direct text-slice ruff edit with `tomllib` round-trip check (`swerepo/ci.py:345-405`):** `exclude_seamspec` makes a single `text[:at] + insert + text[at:]` slice and verifies `tomllib.loads` before and after, keeping every surrounding byte verbatim and cleanly declining BOM, mixed LF/CRLF, headerless super-tables, inline tables, quoted keys, and untrailed multi-line arrays.
- **Round 2 design items (`P8-R11`, `P8-R12`) and checks verified:** full `pytest` suite passes, `ruff check .` and `ruff format --check .` are clean, `swerepo check --ci --base main` exits `0`, `swerepo privacy` is clean, all 30 tests across `inv_58e3f45e` and `inv_5201541f` pass, and 129 of 130 locked rule tests pass (only `inv_3f61f61a`'s wait test failing by design until superseded).

#### Findings

##### P8-R13 · blocker · `swerepo/init.py:1759-1776,2022`
**`_ruff_exclusion` is indented inside `for component in components:` and doesn't check `"ci" in components` or `lint_mode`, duplicating `exclude` up to six times and editing `pyproject.toml` even on `init --only docs`**

- **Failing scenario:**
  1. At `swerepo/init.py:2022`, `plan.actions += _ruff_exclusion(ctx, plan)` sits inside `for component in components:` (started at line 1988). When `.seamspec/config.toml` already exists, `_ruff_exclusion` runs once per component: a default six-component `make_plan` emits **six** identical `ci  exclude  pyproject.toml` actions (or six duplicate `NOTE` actions and `plan.by_hand` entries) and inflates `plan.changes` by five. (`TestChange3InInit` didn't see this because `.seamspec/config.toml` didn't exist before `make_plan` and `only=["ci", "seamspec"]` ran `seamspec` last.)
  2. `_ruff_exclusion` (`swerepo/init.py:1763`) checks only `ctx.update` and SeamSpec's setup state — never whether `ci` was requested (`"ci" in components and not ci_along and not pin_along`) or whether ruff is the active linter (`lint_mode in ("ruff", "gradual")`, versus `[adopted] linters` where `check._seamspec_excluded` returns early at `swerepo/check.py:725-734`). As a result, `swerepo init --only docs --yes` or `swerepo init --no-ci --yes` plans a `ci  exclude` action and `apply_exclusion` edits `pyproject.toml` / `ruff.toml` even though the person explicitly left `ci` out.
- **Suggested fix:**
  Dedent `plan.actions += _ruff_exclusion(...)` out of `for component in components:` (run it once after the loop), and return `[]` unless `"ci" in components and not ci_along and not pin_along and lint_mode in ("ruff", "gradual")`. Add unit tests covering `make_plan` across all six components when `.seamspec/config.toml` already exists (`len(exclude) == 1`) and `init --only docs --yes` / `init --no-ci --yes` (`pyproject.toml` untouched).
- **Developer response:** **Fix.** Both points hold.
  1. **Planned once:** the call had ended up inside the per-component loop, through my own indentation slip, and `TestChange3InInit` only used `ci,seamspec`, so it never showed. It now runs once, after the loop.
  2. **Only where it belongs:** where `ci` was asked for (not brought along by `github`, nor for the SeamSpec pin), and ruff is the linter (`lint_mode` `ruff` or `gradual`).

  Tests: `test_r13_planned_once_with_every_component` (all six components, the ledger already there: one `exclude`), and `test_r13_never_without_ci` (`--only docs`, and `--no-ci`: `pyproject.toml` untouched). Also in `inv_5201541f`'s test (P8-R17).
- **Reviewer (Gemini), round 4:** Accept. `_ruff_exclusion` is now called once after the component loop at `swerepo/init.py:2031-2032`, gated on `"ci" in components and not ci_along and not pin_along and lint_mode in ("ruff", "gradual")`, and covered in `TestGeminiCodeReviewP8R` and `test_inv_5201541f.py`.

##### P8-R14 · should-fix · `swerepo/init.py:1779-1803`
**`apply_exclusion` doesn't verify that the ruff file's bytes still match what `make_plan` read (`P8-R03` point 1), and `ci.exclude_seamspec` doesn't reject bare-CR line endings**

- **Failing scenario:**
  1. `P8-R03`'s agreed design (`CODE_REVIEW.md:384`) specifies checking that the ruff file's *"bytes are the ones the plan read (or the plan's own pytest block added to them)"*. In `swerepo/init.py:62,2325`, `EXCLUDE` is not in `WRITES`, so `_check_targets` doesn't inspect `plan.ruff_exclusion` before writing, and `apply_exclusion` (`swerepo/init.py:1794-1800`, called after `seamspec review` finishes at `swerepo/cli.py:488`) re-reads `source` from disk and writes `edited` without comparing against the pre-plan text. If the person edits `ruff.toml` or `pyproject.toml` while `Apply?` or `seamspec review` is waiting in the terminal, `init` either misses the race in `_check_targets` or writes alongside an unrecorded concurrent edit.
  2. In `swerepo/ci.py:351`, `"\r\n" in text and text.count("\n") != text.count("\r\n")` catches mixed LF/CRLF, but a bare-CR file (`"line-length = 100\r"`) has `"\r\n" not in text`, sets `newline = "\n"` at line 353, and injects `\n` into a `\r`-delimited `ruff.toml`.
- **Suggested fix:**
  Record `plan.ruff_before: str | None` in `_ruff_exclusion`; check `_readable(root, plan.ruff_exclusion) == plan.ruff_before` inside `_check_targets` before `apply` writes anything (raising `InitError` if it changed, like `_check_unchanged`); in `apply_exclusion` (once `status != "excluded"`, so a future `seamspec init` that added `.seamspec` itself still returns `"ruff already skips .seamspec"`), verify `text` equals `plan.ruff_before` or `append_block(plan.ruff_before, pytest_block, source)` before writing; and add `or "\r" in text.replace("\r\n", "")` at `swerepo/ci.py:351`.
- **Developer response:** **Fix.** All three points hold.
  - **The plan's bytes:** `_ruff_exclusion` records them (`plan.ruff_before`). `_check_targets` stops `init` before anything is written when the file changed after the plan.
  - **At apply time:** `apply_exclusion` edits only the plan's bytes, or those with this run's own `pyproject.toml` block appended (rebuilt with the same `append_block`). Otherwise it says so and leaves the file alone. A SeamSpec that added the entry itself is still seen first.
  - **Bare CR:** declined.

  Tests: `test_r14_an_edit_before_apply_stops_init`, `test_r14_an_edit_after_apply_is_left_alone`, `test_r14_this_runs_own_block_is_allowed`, `test_r14_a_bare_cr_file_is_left_alone`. Also in `inv_5201541f`'s test.
- **Reviewer (Gemini), round 4:** Accept. `plan.ruff_before` is checked both in `_check_targets` (`swerepo/init.py:2341-2342`) before any write and in `apply_exclusion` (`swerepo/init.py:1797-1802`, allowing this run's appended `pyproject.toml` block and still checking `status == "excluded"` first), and `ci.exclude_seamspec` (`swerepo/ci.py:353-354`) declines bare-CR files.

##### P8-R15 · should-fix · `swerepo/reminder.py:37-38,132-138`
**On a GitHub-only run while `swerepo-ci.yml` isn't on the default branch yet, `What's left` prints `"Now: 1. apply the ruleset"` instead of `"After merging"`**

- **Failing scenario:**
  When `swerepo init --only github --yes --apply-github` (or a terminal `swerepo init --only github` after the setup files are already written, as `check`'s `next_step` recommends) runs before `swerepo-ci.yml` is on the default branch, merge settings and Dependabot apply at once, leaving `self.before == []`, `self.after == ["apply the ruleset: swerepo init --only github ..."]`, and `self.nothing_written == True`. In `Reminder.render` (`swerepo/reminder.py:37-38`), `headings = ("Now", "Then" if self.before else "Now")` labels `self.after` as **`Now`**, printing:
  `What's left / Now / 1. apply the ruleset: swerepo init --only github --yes --apply-github`
  — telling the person to run the exact command again *now*, when it cannot apply until the setup pull request merges (`Then` has the same ambiguity when `self.before` is non-empty and `left.get("ruleset") == "after"`). Also check `swerepo/reminder.py:132-143` when a non-admin gets the `WAITING` action at `swerepo/init.py:1540-1542` (`security_updates` waiting on unknown `alerts`) while `ruleset` and `settings` are already `CURRENT`: `left` is `{}` while `github_waits` is `True`, falling through to `elif github_waits:` and telling them to re-apply all four settings (`GITHUB_STEP`).
- **Suggested fix:**
  Give `Reminder` an explicit `waits_for_merge: bool = False` (set when `left.get("ruleset") == "after"`, or when `plan.github_wait` holds in the fallback branch) so `self.after`'s heading is `"After merging"` even when `self.nothing_written` is `True`, and don't fall into `GITHUB_STEP` solely from `security_updates` waiting on admin-only `alerts` (`by_hand` already carries the admin step).
- **Developer response:** **Fix.** Both hold.
  - **The heading:** `Reminder.after_merge` is set when the ruleset waits, and the after-steps of a run that wrote nothing are headed "After merging", not "Now".
  - **The admin-only wait:** security updates waiting for alerts only an admin can turn on no longer count as GitHub's step in `cli._reminder`. `by_hand` already names the admin's step.

  Tests: `test_r15_a_github_only_run_says_the_ruleset_comes_after_merging`, `test_r15_security_updates_waiting_for_an_admin_isnt_githubs_step`.
- **Reviewer (Gemini), round 4:** Accept. `Reminder.after_merge` (`swerepo/reminder.py:30,40,140`) heads the waiting ruleset step with `"After merging"` even on GitHub-only runs, and `cli._reminder` (`swerepo/cli.py:687-688`) leaves the admin-only `security_updates` wait to `by_hand` without adding a redundant `GITHUB_STEP`.

##### P8-R16 · should-fix · `swerepo/pullrequest.py:22,64-81`
**`pullrequest.body` misses kept PR templates at `.github/PULL_REQUEST_TEMPLATE.md` or `pull_request_template.md`, can edit inside a kept template that shares SWERepo's headings, and `Summary.components` names `seamspec` when SeamSpec waited**

- **Failing scenario:**
  1. `detect.py:76` (`DOCUMENTS["pr_template"]`) recognises `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md`, and root `pull_request_template.md`, and `init._github` (`swerepo/init.py:1395-1397`) keeps an existing file at any of those paths without creating `.github/pull_request_template.md`. `pullrequest.body` (`swerepo/pullrequest.py:22,64`) checks only `".github/pull_request_template.md"`, so a kept `pull_request_template.md` at the root (or `.github/PULL_REQUEST_TEMPLATE.md` on Linux) is silently omitted from `pr-body.md`.
  2. At `swerepo/pullrequest.py:72-79`, any file at `.github/pull_request_template.md` containing `## What changed` and `## Decisions and spec` takes the fill-in branch even when it is the person's own kept template (violating *"their template's text comes first, unchanged"*, `CODE_REVIEW.md:215`), and `_COMMENT.sub(..., after, count=1)` at line 78 searches across the rest of the file (so if `## Decisions and spec` has no comment, it replaces a comment in a later section or inserts nothing at all).
  3. At `swerepo/cli.py:655`, `components=list(plan.components)` includes `"seamspec"` on `swerepo init --yes` (and `"ci"` when no workflow could be written), even though SeamSpec waited for a terminal and wasn't set up or recorded in `.swerepo.toml` (`swerepo/init.py:2058`), making the preview say `"It adds docs, agents, ci, security, github and seamspec."` when zero SeamSpec files were written.
- **Suggested fix:**
  Look up the PR template across `detect.DOCUMENTS["pr_template"]`; use the fill-in branch only when that path is managed by SWERepo in `State.load(root).files()` (scoping line 78's replacement to the `## Decisions and spec` section), keeping any user-owned template unchanged above `## What SWERepo set up`; and populate `Summary.components` from the components actually applied (`State.load(root).components` intersected with `plan.components`, or filtering out unapplied `ci`/`seamspec`).
- **Developer response:** **Fix.** All three hold.
  1. **Where the template is looked for:** `pullrequest.template_path` checks `detect`'s three places in order, matching the exact name on disk. A case-insensitive filesystem would otherwise report `.github/PULL_REQUEST_TEMPLATE.md` under the lowercase name.
  2. **Which template is filled:** only one recorded as SWERepo's in `.swerepo.toml`. A person's own template with the same headings stays unchanged, above `## What SWERepo set up`. Each comment is replaced within its own section only (`_fill`, up to the next heading).
  3. **Which components are named:** those recorded after the run, with SeamSpec only once its own setup ran.

  Tests: `test_r16_*` (four).
- **Reviewer (Gemini), round 4:** Accept. `pullrequest.template_path` (`swerepo/pullrequest.py:61-72`) checks all three GitHub template locations with exact on-disk case matching, `pullrequest.body` (`swerepo/pullrequest.py:75-103`) fills sections only when `managed` (`template in recorded`) and scopes `_fill` up to the next `## ` heading, and `cli._pull_request` (`swerepo/cli.py:659-668`) names only applied components with SeamSpec included only once `.seamspec/config.toml` exists.

##### P8-R17 · suggestion · `.seamspec/proposed/inv_58e3f45e/test_inv_58e3f45e.py:7,377`
**Update the stray `ADR-20261201-2b14` citation in `test_inv_58e3f45e.py` before locking `inv_58e3f45e`, and add the `--no-ci` / concurrent-edit checks to `test_inv_5201541f.py`**

- **Failing scenario:**
  `CODE_REVIEW.md:630` notes that `ADR-20261201-2b14` is a stray decision from the main checkout to be rejected in favour of `ADR-20261201-8142` (and `CODE_REVIEW.md:604` also still says `2b14`), yet `.seamspec/proposed/inv_58e3f45e/test_inv_58e3f45e.py:7,377` cites `ADR-20261201-2b14`. Once approved in `seamspec review`, the test file's SHA-256 is locked. Likewise, re-proposing `inv_5201541f` in place with a check that `init --only docs --yes` leaves `[tool.ruff]` untouched (`P8-R13`) and that a concurrent edit before `apply` stops `init` (`P8-R14`) locks both fixes before approval.
- **Suggested fix:**
  Re-propose `inv_58e3f45e` in place with `ADR-20261201-8142` at lines 7 and 377, and re-propose `inv_5201541f` in place with the `--only docs` and concurrent-edit cases included.
- **Developer response:** **Fix.** Both rules are proposed again in place, under the same ids, so the supersede requests still name them.
  - `inv_58e3f45e` now cites ADR-20261201-8142; no `2b14` is left in either proposed test.
  - `inv_5201541f` adds `--only docs` (nothing added) and an edit after the plan (init stops, nothing written). Its assertion says both. 16 tests pass.
- **Reviewer (Gemini), round 4:** Accept. Verified in `.seamspec/proposed/inv_58e3f45e/test_inv_58e3f45e.py:7,377`, `.seamspec/invariants/inv_5201541f.json:5`, and `.seamspec/proposed/inv_5201541f/test_inv_5201541f.py:192-207`: `ADR-20261201-8142` is cited throughout, both new cases are in `inv_5201541f`, and all 32 proposed tests pass.

#### Verdict

Not ready for a pull request yet: fix `P8-R13` to `P8-R16` (and refresh the two proposed rule tests in `P8-R17` before the owner runs `seamspec review`), then it's ready.

### Developer summary (round 3 responses)

P8-R13 to P8-R17 are fixed as written in each response. 13 tests were added (`TestGeminiCodeReviewP8R`), and both proposed rules were proposed again in place. The full suite, lint, the locked rules and the privacy scan were run again; the results are in the owner's report.

---

### Review (round 4)

#### Verdict

Ready for a pull request once the owner approves the supersedes and decision in `seamspec review` (and regenerates `docs/EARNED_SPEC.md`).

#### Findings

None.

### After SeamSpec's reviewer (before the owner's review)

SeamSpec's reviewer read both proposed rules and asked for changes before approval. Both rules are proposed again in place, under the same ids:
- **`inv_58e3f45e`:**
  - no new commit on any branch (`git rev-list --all`), not only the default branch;
  - no push: pushes to the GitHub remote go to a local bare repository that must stay empty;
  - the exact ready command, with `--repo`, `--title` and `--body-file`, not just "gh pr create";
  - mixed terminal answers while the ruleset waits (the merge settings alone, alerts alone).
- **`inv_5201541f`:**
  - only the file ruff reads first is edited (`ruff.toml` beside a `pyproject.toml` with `[tool.ruff]`);
  - CRLF for the array item and for `ruff.toml`;
  - SeamSpec set up in the same `init`, in a terminal, through a fake `seamspec`.

**The code:** the preview says "(description prefilled from a template)" only when the repository has a template; otherwise "(description prefilled)". The plan's `exclude` line lost its double brackets.

**Approved by the owner (2026-12-02):** both supersedes, with the tightened replacement rules (30 rules in force, `docs/EARNED_SPEC.md` regenerated, all 30 passing under `seamspec verify`), and decision ADR-20261201-8142.

**Review status:** closed.

---

## Follow-up: what a fresh repository showed (review P8-T)

Five fixes found by setting up a fresh established repository end to end with #27: SeamSpec's review only where its test runner is found, the earned spec refreshed after a later review, `update`'s ready pull-request command, the security settings named when off (the owner's option B), and two wording fixes. One design round and one code round, all findings fixed. Spec v0.22; ADR-20261201-dc05's "As built" note.

**Status:** closed · **Rounds:** 2 (one on the design, one on the code) · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87, kept short. Finding IDs `P8-T<nn>` (T for trial). Branch `phase-8/trial-fixes`.

---

### Developer summary (design round, before code)

#### What happened on the fresh repository

| # | What the person saw | Change |
|---|---|---|
| 1 | "Review the proposed rules now?" was offered and taken, but SeamSpec couldn't run a single test: a fresh clone has no `.venv`, so `pytest` wasn't found, and all four rules stayed proposed | Check SeamSpec's test runner first; without it, say what to run instead of offering the review |
| 2 | The rules were approved later, after `uv sync`; `docs/EARNED_SPEC.md` still listed none, and CI's `seamspec spec --check` failed the setup pull request | Say "then `seamspec spec --out docs/EARNED_SPEC.md`" wherever SWERepo sends the person to `seamspec review` |
| 3 | `update`'s reminder still ends in a bare `gh pr create`, which asks for a title and opens an editor for the body (the prompt that left an earlier setup pull request empty) | A ready command for `update` too |
| 4 | Private vulnerability reporting, and secret scanning with push protection, are steps by hand; secret scanning isn't even in the reminder, only in `check` | Name both in the reminder now; turning them on through the API is the owner's choice (it needs a supersede) |
| 5 | Two wording slips: "(it comes on with Dependabot alerts (above))"; the pull request description says the rules are "proposed for review" even once they're approved | Wording |

#### Verified on GitHub first (GET only, 2026-12-02)

| Request | Fresh public repository | This repository |
|---|---|---|
| `GET repos/{r}/private-vulnerability-reporting` | `{"enabled": false}` | `{"enabled": true}` |
| `GET repos/{r}` → `security_and_analysis.secret_scanning`, `…_push_protection` | `disabled`, `disabled` | `enabled`, `enabled` |

**Not verified, because it needs a write:** the answers to `PUT repos/{r}/private-vulnerability-reporting` and to `PATCH repos/{r}` with `security_and_analysis`. GitHub's REST reference (through its summary) gives 204 for the first and documents the second for public repositories on every plan. Only option 4A needs them.

---

#### Change 1: SeamSpec's test runner, checked before the review is offered

**Today.** After the hygiene proposals, a terminal asks "Review the proposed rules now (seamspec review)?" (`swerepo/cli.py:294`). `seamspec review` approves a rule only after running its test, and SeamSpec finds `pytest` in the project's `.venv`, `venv` or `node_modules/.bin`, then on `PATH`. On a fresh clone none of these holds it. The review runs, approves nothing, and ends "Runner executable 'pytest' not found". `apply_seamspec`'s own `seamspec verify --proposed` fails the same way (`swerepo/init.py:2478-2487`), and says only "A proposed rule fails here".

**Design.**
- **`ssc.runner_found(root)`:** whether each runner in `.seamspec/config.toml` (standard 1 writes only `pytest`) is where SeamSpec looks, in its order: `.venv/bin`, `venv/bin`, `node_modules/.bin` (`Scripts` on Windows), then `PATH`. It's a file lookup and runs nothing.
- **Without the runner:**
  - no verify is attempted;
  - the review isn't offered;
  - one line is printed in its place: `SeamSpec's tests need pytest, which isn't installed here yet: uv sync, then seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`. A project not on uv (no `uv.lock`) gets "install the project's dev dependencies" in place of `uv sync`.
- **The same three steps go into "What's left" before merging** (change 2), so they show without a terminal and in `--json` too.
- **With the runner:** today's flow, unchanged.

**Locked rules.**
- `inv_c45b7540` (SeamSpec runs only in a terminal): unchanged.
- `inv_022998a0` (`check` calls only `--version`, `doctor`, `spec --check`): `check` doesn't change here.

**Tests planned:**
- no runner: no review question, no `verify`, the line and the reminder step;
- runner in `.venv`: asked as today;
- runner on `PATH` only: asked;
- a project without `uv.lock`: "install the project's dev dependencies".

---

#### Change 2: the earned spec, regenerated after a later review

**Today.**
- `init` writes `docs/EARNED_SPEC.md` after the review, from the rules approved so far (`cli._seamspec_after`).
- When the person approves later, in their own `seamspec review`, nothing tells them to regenerate it, and CI's `spec --check` fails the pull request.
- `check` does catch a stale earned spec (`seamspec.earned-spec-current`, blocking, with the fix), but only once the person runs `check`.
- Its warning for proposals waiting ("N proposal(s) waiting for your review: seamspec review", `swerepo/check.py:1146`) doesn't mention the earned spec.

**Design.**
- **After `init`'s SeamSpec step,** when any of the proposed hygiene rules is still proposed (read from the ledger after the review, or because there was no review), "What's left" gets one step before merging: `approve SeamSpec's rules, then refresh the earned spec: seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`. With change 1's missing runner, `uv sync` comes first in the same step.
- **`check`'s warning** for proposals waiting reads: `… waiting for your review: seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`.
- `seamspec review` itself doesn't regenerate the earned spec (SeamSpec 0.1.2). That's SeamSpec's call, and noted for its owner.

**Locked rules.** `inv_022998a0` (`check` stays read-only, the same three SeamSpec calls): unchanged; only a message's text changes.

**Tests planned:**
- rules left proposed: the step is there, and appears in `--json`'s `next`;
- all approved in the review: no step;
- `check`'s warning text.

---

#### Change 3: `update` gives a ready pull-request command

**Today.** `update` ends with `push and open the pull request: git push -u origin <branch>, gh pr create` (`swerepo/reminder.py:125`). Change 7 of review P8-R gave `init` a prefilled description written into git's folder. `update` writes nothing inside `.git` (P8-R11, `inv_4a53ca43`), so it was left with the bare command.

**Design.** The description goes on the command line instead of in a file:

`git push -u origin <branch> && gh pr create --repo <slug> --base <default> --head <branch> --title "Bring SWERepo's files up to date" --body "Brings the files SWERepo manages up to date with swerepo update (standard 1). The diff shows each change."`

- **What's in it:** fixed phrases only, nothing from the repository. Every value is `shlex.quote`d, and the `cd <path>` prefix from Copilot's finding on PR #27 applies here too.
- **When:** only where `init`'s step would apply. There must be commits, a GitHub remote (read from git), and files written on a branch that isn't the default branch; otherwise `<name>`, after the branch step.
- **Nothing written:** `update` still writes nothing anywhere, so `inv_4a53ca43` holds unchanged.

**Tests planned:**
- `update` on a branch with a remote: the exact command, no file under `.git/swerepo`;
- `--path` elsewhere: the `cd` prefix;
- no remote: today's wording.

---

#### Change 4: private vulnerability reporting, secret scanning and push protection

**Today.**
- `init` notes private vulnerability reporting as a step by hand, when `SECURITY.md` points to it (`swerepo/init.py:1080-1083`).
- Secret scanning and push protection appear only as `check`'s warning (`security.secret-scanning`). The plan and the reminder don't mention them.

**Options.**

| | Option | Gains | Costs |
|---|---|---|---|
| A | Turn them on through the API, with consent, like Dependabot: `PUT …/private-vulnerability-reporting`; `PATCH repos/{r}` with only `security_and_analysis` | No steps by hand for a public repository | `inv_58e3f45e` (critical, locked this week) lists exactly what `init` may change on GitHub, so it needs a supersede; a second `PATCH` body type beside the merge settings (`repo-settings.json` is refused if it holds anything but merge settings, PR #10 review); two writes not verified live; private repositories without GitHub Advanced Security refuse secret scanning, so a fallback is needed |
| B | **Reminder only, for 0.1.0** (recommended): both named in "What's left" with the Settings path, read first like Dependabot (a step only when off, nothing when on or when it can't tell); A planned for 0.1.x | No rule change, no new GitHub writes before the release | Two clicks in Settings for each repository |

**Design (option B).**
- `_github_apply` reads `private-vulnerability-reporting` (GET) and `security_and_analysis` (already read with `repo()`).
- **Each one that is off** gets a plan note and a step by hand:
  - `turn on private vulnerability reporting (Settings → Advanced Security)`, replacing today's note, which was written whether or not it was already on;
  - `turn on secret scanning and push protection (Settings → Advanced Security)`.
- **Can't tell** (not an admin, or a 404): nothing, as for Dependabot's unknown state.

**Locked rules.** `inv_58e3f45e`: only GETs are added, and its allow-list accepts them. With option A, a supersede.

**Tests planned (B):** off, on, can't tell, for each; the step absent when on; no write is made (the fake `gh` logs only GETs).

---

#### Change 5: wording

- **The dependency-graph note:** `GitHub's dependency graph is off: dependency-review needs it; it comes on with the Dependabot alerts planned above` (or `…: turn it on in Settings → Advanced Security`).
- **The pull-request description's SeamSpec line:** `SeamSpec set up, with SWERepo's hygiene rules (seamspec status shows which are locked).` It stays true before and after the review.

---

#### The ADR and the spec

- **No new ADR.** These match the spec's intent (ADR-20261201-dc05 covers the setup flow). ADR-20261201-dc05 gets an "As built" note for changes 1 to 4.
- **Spec:**
  - §7: "What's left", with SeamSpec's steps and `update`'s ready command;
  - §12: the security steps;
  - §13: the runner check.
- **Progress entry** in `docs/progress/`.

#### Questions for the reviewer

1. Change 1: is checking SeamSpec's runner from SWERepo's side right, or should SWERepo ask SeamSpec (`seamspec doctor` reports runner problems)? Calling `doctor` would add a SeamSpec command to `init`'s run.
2. Change 3: is a body on the command line safe enough across shells, given it's a fixed phrase quoted with `shlex.quote`?
3. Change 4: anything that makes B worse than it looks for 0.1.0?

#### Questions for the owner

1. Change 4: option B (steps by hand now, the API in 0.1.x), or A (the API now, with a supersede of `inv_58e3f45e`)?

### Owner's answer (2026-12-02)

Change 4: **option B**. For 0.1.0, private vulnerability reporting, secret scanning and push protection are read first (GET only) and named in "What's left" when they're off. Turning them on through the API, with consent, is planned for 0.1.x; it needs a supersede of `inv_58e3f45e` and a live test of the two writes.

---

### Review (round 1)

#### Strengths

- Every one of the five fixes comes directly from a real end-to-end trial on a fresh repository and solves the user-visible rough edge without needing a single SeamSpec supersede: `inv_c45b7540`, `inv_022998a0`, `inv_4a53ca43` and `inv_58e3f45e` all hold as locked.
- Putting `update`'s pull-request body on the command line rather than under `.git/swerepo/` cleanly respects `inv_4a53ca43`'s full-tree snapshot while giving `update` the same prompt-free `gh pr create` flow as `init`.
- Deferring the two unverified GitHub security writes to `0.1.x` (option 4B) avoids churning a critical rule locked yesterday or guessing private-plan error shapes right before `0.1.0`.

#### Findings

##### P8-T01 · should-fix · `swerepo/seamspec_component.py:210`
**`runner_found` must check only `[runners.pytest]`'s executable using SeamSpec's `VIRTUAL_ENV` and `shutil.which` rules (and pass when `[runners.pytest]` is absent)**

- **Failing scenario:** Three cases diverge from SeamSpec's own runner resolution:
  1. **Other runners in `.seamspec/config.toml`:** `seamspec init` (not SWERepo) writes `.seamspec/config.toml` and adds `[runners.vitest]` (`cmd = ["npx", ...]`) whenever `package.json` declares `vitest`, and an existing repository may configure other runners. All four SWERepo hygiene rules declare `"runner": "pytest"` (`swerepo/seamspec_component.py:319`), and SeamSpec invokes only runners referenced by the rules being verified. Checking *every* runner in `config.toml` treats a missing `npx` as missing `pytest` even when `.venv/bin/pytest` is installed, skipping `verify --proposed` and the review prompt and falsely printing that `pytest` isn't installed.
  2. **Minimal configs without `[runners.pytest]` (including locked `inv_c45b7540`):** Both `.seamspec/tests/test_inv_c45b7540.py:38` and `tests/fake_seamspec.py:37` write `mode = "enforced"` with no `[runners]` table. If `runner_found` defaulted to looking up `pytest` when `[runners.pytest]` is absent, running `.seamspec/tests/test_inv_c45b7540.py` through `.venv/bin/pytest` without `.venv/bin` on `PATH` would skip `"Review the proposed rules now (seamspec review)?"` on `other` (`.seamspec/tests/test_inv_c45b7540.py:106`) and fail `assert _count(log, "review") == 1`.
  3. **`VIRTUAL_ENV`, path-bearing `cmd[0]`, and Windows/executable lookup:** SeamSpec skips `.venv/*` and `venv/*` whenever `VIRTUAL_ENV` is set (in `[runners.pytest.env]` or `os.environ`), resolves a `cmd[0]` containing `/` or `os.sep` relative to `root` rather than `PATH`, and uses `shutil.which` across `(".venv/bin", ".venv/Scripts", "venv/bin", "venv/Scripts", "node_modules/.bin")` plus `PATH` (handling Windows `PATHEXT` `.exe`/`.cmd` and POSIX execute bits). A plain file check that ignores `VIRTUAL_ENV` would still offer `seamspec review` when an activated empty virtualenv hides `root/.venv/bin/pytest`, reproducing `"Runner executable 'pytest' not found"`.
- **Suggested fix:** Read `[runners.pytest]` from `.seamspec/config.toml`; if that table or a non-empty `cmd` list isn't there, return `True`. Otherwise take `exe = cmd[0]` and `runner_env = table.get("env")`: if `"/" in exe or os.sep in exe`, check `shutil.which(str(Path(exe) if Path(exe).is_absolute() else root / exe)) is not None`; else prepend existing `root / rel` from `(".venv/bin", ".venv/Scripts", "venv/bin", "venv/Scripts", "node_modules/.bin")` (omitting `.venv/*` and `venv/*` when `runner_env.get("VIRTUAL_ENV") or os.environ.get("VIRTUAL_ENV")` is non-empty) ahead of `runner_env.get("PATH", os.environ.get("PATH", ""))`, and return `shutil.which(exe, path=search_path) is not None`.
- **Developer response:** **Fix, as suggested.** `runner_found` follows SeamSpec's lookup for the runner the hygiene rules use, and only that one:
  - it reads `[runners.pytest]`; with no table or no `cmd`, it returns true, so `inv_c45b7540`'s minimal config is unaffected;
  - a `cmd[0]` holding a path is resolved against the root;
  - otherwise, `shutil.which` on SeamSpec's folders, then `PATH`; `.venv` and `venv` are left out when `VIRTUAL_ENV` is set (SeamSpec 0.1.2's own rule, as its code shows).

  Other runners (`vitest`) are never looked at.
- **Reviewer (Gemini), round 2:** Accept. `ssc.runner_found` (`swerepo/seamspec_component.py:215-240`) reads only `[runners.pytest]` (returning `True` when absent or empty), resolves path-bearing commands from `root`, and otherwise runs `shutil.which` across `RUNNER_DIRS` (skipping `.venv` and `venv` when `VIRTUAL_ENV` is set) ahead of the runner's `PATH`, matching SeamSpec `0.1.2`'s `verifier.py`.

##### P8-T02 · should-fix · `swerepo/init.py:2478`
**When `pytest` isn't in `pyproject.toml`'s installed dependencies, telling a `uv.lock` project to run `uv sync` still leaves `pytest` missing**

- **Failing scenario:** In an established repository with `uv.lock` whose `pytest` is declared only in `[project.optional-dependencies]` (or not declared yet), Change 1 prints `uv sync, then seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`. The person runs `uv sync`, which succeeds without installing `pytest`, and `seamspec review` still fails with `"Runner executable 'pytest' not found"`. Conversely, a fresh `uv` project before its first lock has `[project]` in `pyproject.toml` and no `uv.lock` yet (`ci.install_command(root)` already recognises it as `uv`).
- **Suggested fix:** Reuse `ci.install_command(root)` and `ci.missing_tools(root, ".", ["pytest"])` (`swerepo/ci.py:140, 572`): when `ci.install_command(root)[0]` is not `None`, give `ci.tools_fix(root, ".", ["pytest"])` (when `"pytest"` is in `ci.missing_tools(root, ".", ["pytest"])` and `ci.install_group(root, ".")` isn't `None`), `uv sync` when `uv sync` will actually install `pytest`, and `"install the project's dev dependencies"` otherwise.
- **Developer response:** **Fix.** The step reuses `ci.install_command` and `ci.missing_tools`:
  - `pytest` not among the installed dependencies: `ci.tools_fix` (`uv add --dev pytest`), then `uv sync`;
  - a uv project (with or without a lock): `uv sync`;
  - otherwise: "install the project's dev dependencies".
- **Reviewer (Gemini), round 2:** Accept. `install_runner` (`swerepo/init.py:2540-2548`) reuses `ci.install_command` and `ci.missing_tools(root, ".", ["pytest"])` so `uv` projects missing `pytest` get `uv add --dev pytest, then uv sync`, `uv` projects declaring it (with or without `uv.lock`) get `uv sync`, and other projects get the generic instruction.

##### P8-T03 · should-fix · `swerepo/cli.py:299`
**`_seamspec_after`'s postponed-review line and `SWEREPO-SPEC.md` §13 still omit `seamspec spec --out docs/EARNED_SPEC.md`, and the reminder's ledger check must be scoped to `seamspec` runs**

- **Failing scenario:**
  1. When `runner_found(root)` is `True` and either the person answers `n` to `"Review the proposed rules now (seamspec review)?"` or `init --yes` / `update --yes` proposes hygiene rules without a terminal on a repository where `.seamspec/config.toml` already exists, `swerepo/cli.py:299` still emits `"Next: seamspec review, to approve or reject each proposed rule (SWERepo never approves)"` (printed right above `docs/EARNED_SPEC.md: written from the rules approved so far`, and stored in `--json`'s `"seamspec"` list) without `, then seamspec spec --out docs/EARNED_SPEC.md`. Also, when `runner_found(root)` is `False`, `cli.py:298-299` must not emit a second `"Next: seamspec review..."` line beside Change 1's new line. Meanwhile `SWEREPO-SPEC.md:547` still says a postponed review tells the person to run `swerepo update --only seamspec`.
  2. In `swerepo/cli.py:693`, if `_reminder` checks the ledger for `PROPOSED` hygiene rules without gating on `"seamspec" in plan.components`, a post-merge `swerepo init --only github` on `main` (when the user left a hygiene rule `PROPOSED`, which CI allows) would print `"What's left"` -> `"Now"` telling them to run `seamspec review, then seamspec spec --out docs/EARNED_SPEC.md` directly on `main` (and breaking the empty `"What's left"` on a GitHub-only run once everything on GitHub is applied).
- **Suggested fix:** Update `swerepo/cli.py:299` to include `, then seamspec spec --out docs/EARNED_SPEC.md` (and suppress it when `runner_found` already emitted Change 1's line); scope the reminder's ledger check (`ledger.hygiene(name, adopted)[0] == "proposed"`) to `"seamspec" in plan.components`; and update `SWEREPO-SPEC.md:547` alongside the runner check in §13. Also consider noting `, before committing` (or `, then commit and push`) on that reminder step, since `before_merge` renders after the commit and push lines (`swerepo/reminder.py:119-130`).
- **Developer response:** **Fix.** All three parts:
  - **One line, never two:** the postponed-review line reads `seamspec review, then seamspec spec --out docs/EARNED_SPEC.md`, and isn't printed when the missing-runner line already is.
  - **Scoped:** the reminder's ledger check runs only when `seamspec` is in the run, so a GitHub-only run on `main` adds nothing.
  - **Ordered:** the step says "before committing", since it changes `docs/EARNED_SPEC.md`.

  §13's "swerepo update --only seamspec" is corrected too.
- **Reviewer (Gemini), round 2:** Accept. `_seamspec_after` (`swerepo/cli.py:295-303`) uses `seamspec_steps` and suppresses the second line when the runner is missing, `_reminder` (`swerepo/cli.py:746-748`) scopes the ledger check to `"seamspec" in plan.components` and inserts the `"before committing"` step first in `reminder.before`, and `SWEREPO-SPEC.md:549` updates §13.

##### P8-T04 · blocker · `swerepo/cli.py:766`
**`update` never calls `_default_branch(path)`, so Change 3's ready PR command targets `main` (and treats a non-`main`/`master` default branch as a feature branch) when `default_branch` isn't recorded**

- **Failing scenario:** `[values] default_branch` is written to `.swerepo.toml` only when `ci` or `security` writes a workflow (`swerepo/init.py:2170`). On a repository whose default branch on GitHub is `trunk` or `develop` (without `refs/remotes/origin/HEAD` set locally) set up with `swerepo init --only docs,agents,github`, `swerepo update` calls `_update_plan` without `default_branch=_default_branch(path)` (`swerepo/cli.py:766-768`), so `plan.default_branch` falls back through `ci.default_branch` to `"main"`. With Change 3:
  1. On a feature branch `update-docs`, `update` prints `gh pr create --repo <slug> --base main --head update-docs ...`, which fails because `main` does not exist on GitHub.
  2. Worse, if the person runs `swerepo update` while checked out on `trunk` itself, `branch` (`"trunk"`) != `plan.default_branch` (`"main"`), so `reminder.build` (`swerepo/reminder.py:115-123`) treats `trunk` as a feature branch and tells them `"review and commit on trunk"` and `"git push -u origin trunk && gh pr create --repo <slug> --base main --head trunk"` instead of `"commit on a branch, not on trunk"`.
- **Suggested fix:** Pass `default_branch=_default_branch(path)` in `cli.update` (`swerepo/cli.py:766` — not inside `_update_plan`, because `diff` and `status` call `_update_plan(..., read_github=False)` and must never call `gh`). Gate `update`'s ready command on `_writes(plan) and branches.has_commits(root)` (matching `cli._pull_request` at `swerepo/cli.py:649`), and render `(standard {standard.STANDARD})` rather than a literal `1`.
- **Developer response:** **Fix.**
  - `cli.update` passes `default_branch=_default_branch(path)` itself, not inside `_update_plan`, which `diff` and `status` share and which must never call `gh`.
  - `update`'s ready command is gated like `init`'s: files written, and commits.
  - The body names `standard.STANDARD`, not a literal.

  Tested with a default branch `trunk` that isn't recorded: on `trunk`, the step is "commit on a branch, not on trunk"; on a feature branch, the command has `--base trunk`.
- **Reviewer (Gemini), round 2:** Accept. `cli.update` (`swerepo/cli.py:798`) passes `default_branch=_default_branch(path)` directly while keeping `_update_plan` free of `gh` calls for `diff` and `status`, and `_update_command` (`swerepo/cli.py:656-670`) gates on `_writes(plan)` and `branches.has_commits(root)` and formats `standard.STANDARD` without writing anything inside `.git`.

##### P8-T05 · should-fix · `swerepo/init.py:1080`
**Replacing `_security`'s note unconditionally drops it when `github` isn't read, asks private repositories for a public-only setting, and conflates secret scanning with push protection**

- **Failing scenario:**
  1. Today `swerepo/init.py:1080-1083` adds the private-vulnerability-reporting note and `by_hand` step whenever `SECURITY.md` is created pointing to GitHub's Security tab (`tests/test_security.py:47-51`). If those lines are simply removed in favour of `_github_apply` (where `"can't tell"` emits nothing), then `swerepo init --only security`, `swerepo init` with `gh` missing or logged out, or `swerepo init` by a non-admin contributor writes `SECURITY.md` telling reporters to choose **"Report a vulnerability"** on the Security tab with zero plan note or reminder to turn it on (and breaks `tests/test_security.py:51`).
  2. Conversely, GitHub's private vulnerability reporting is a public-repository feature: on a private repository (`live_repo.get("private") is True`), if `GET repos/{r}/private-vulnerability-reporting` answers `{"enabled": false}`, telling the user `turn on private vulnerability reporting (Settings → Advanced Security)` sends them to a checkbox GitHub does not offer on private repositories (compare `swerepo/init.py:1510`, which skips the dependency-graph check when `private` is `True`).
  3. When `secret_scanning` is already `"enabled"` and only `secret_scanning_push_protection` is `"disabled"` (`tests/test_github.py:260-266`), `"turn on secret scanning and push protection"` says secret scanning is off when only push protection is.
- **Suggested fix:** Follow `plan.dependency_graph_read`'s pattern (`swerepo/init.py:133, 1511, 2064`): keep `_security`'s fallback note and `by_hand` step when `SECURITY.md` is created with `chosen == "github"`, and when `_github_apply` sees `live_repo.get("private") is True` or successfully reads `private-vulnerability-reporting`, let that live answer replace `_security`'s fallback — emitting nothing when `enabled` is `True` or `private` is `True`, and emitting the note and `by_hand` step once when `enabled` is `False` on a public repository (also on `init --only github` and `update`, unless `SECURITY.md` was created in this run with a non-`github` contact). For `security_and_analysis`, name only what is actually disabled (`secret scanning`, `secret scanning push protection` / `push protection`, or `secret scanning and push protection`), matching `swerepo/check.py:788-790`.
- **Developer response:** **Fix, as suggested, following `dependency_graph_read`'s pattern:**
  - **The fallback stays:** `_security`'s note and step by hand when `SECURITY.md` is created with the `github` contact.
  - **GitHub's answer replaces it** when `_github_apply` reads one: a private repository, or `enabled` true, means nothing to do; `enabled` false on a public repository means the note and the step, once.
  - **Secret scanning:** only what's off is named, in `check`'s words.
- **Reviewer (Gemini), round 2:** Accept. `_security` (`swerepo/init.py:1083-1088`) keeps `PVR_NOTE` and `PVR_STEP` as the offline/non-admin fallback, and `_security_settings` (`swerepo/init.py:1534-1568`) uses GET-only `hub.get` and slice assignment in place on `plan.actions` and `plan.by_hand` to replace it when GitHub answers (skipping private repositories and non-`github` contacts) while naming only the disabled secret-scanning items.

##### P8-T06 · suggestion · `swerepo/pullrequest.py:135`
**Drop the apostrophe in `update`'s pull-request title so `shlex.quote` emits one clean single-quoted string**

- **Failing scenario:** `shlex.quote("Bring SWERepo's files up to date")` produces `'Bring SWERepo'"'"'s files up to date'` rather than `"Bring SWERepo's files up to date"` as shown in `CODE_REVIEW.md:86`. Adjacent spliced quotes fail in PowerShell 5.1 and are noisy to read and copy from `"What's left"`.
- **Suggested fix:** Use an apostrophe-free fixed title such as `"Bring the files SWERepo manages up to date"` (matching `init`'s apostrophe-free `TITLE` at `swerepo/pullrequest.py:21`), which `shlex.quote` wraps in a single `'...'` pair.
- **Developer response:** **Fix.** The title is `Bring the files SWERepo manages up to date`, with no apostrophe, so `shlex.quote` gives one clean single-quoted string.
- **Reviewer (Gemini), round 2:** Accept. `pullrequest.UPDATE_TITLE` (`swerepo/pullrequest.py:135`) drops the apostrophe, and `TestChange3UpdatesReadyCommand` confirms `shlex.quote` produces a single `'...'` string.

#### Answers to the developer's questions

1. **Change 1 (`ssc.runner_found` vs `seamspec doctor`):** Checking from SWERepo's side is right — and necessary. In SeamSpec `0.1.2`, `seamspec doctor` does **not** check whether a runner executable (`pytest`) exists on disk or `PATH` (its `"runner config"` check only verifies `.seamspec/pytest.ini`'s fingerprint, and `"pytest path"` only checks `pythonpath`), so `seamspec doctor --json` answers `ok: true` with no findings even when `.venv` is missing and `pytest` isn't installed anywhere. A `shutil.which` lookup on SWERepo's side (`P8-T01`) catches it without adding a subprocess call or touching any SeamSpec call-log invariant.
2. **Change 3 (command-line `--body` with `shlex.quote`):** Safe enough across `sh`, `bash`, `zsh`, `fish` and PowerShell 7+ once the fixed phrases avoid apostrophes (`P8-T06`), newlines, `$`, `` ` ``, `\` and `!`: `shlex.quote` then emits one clean `'...'` token with no expansion (safer than double quotes in interactive `bash`/`zsh`, where `!` triggers history expansion). Only Windows `cmd.exe` does not strip single quotes, which already applies to `init`'s `pullrequest.command` (`swerepo/pullrequest.py:142-146`).
3. **Change 4 (anything making option B worse than it looks for `0.1.0`):** Nothing makes option B the wrong choice for `0.1.0` — the owner has chosen B, and avoiding a last-minute supersede of critical `inv_58e3f45e` and unverified `PUT`/`PATCH` writes before release is the right trade-off. Just fold in `P8-T05` (preserving `_security`'s fallback when GitHub isn't read, skipping public-only private vulnerability reporting when `private` is `True`, and naming only whichever of secret scanning / push protection is off); `0.1.x` can add both a live `check` item for `private-vulnerability-reporting` and option A's API writes together after a live test.

#### Verdict

Ready to build once `P8-T01` to `P8-T05` are folded into the implementation (`P8-T06` optional; the owner has already chosen option 4B).

---

### Developer summary (build, for review)

Built on `phase-8/trial-fixes` as designed, with P8-T01 to P8-T06 folded in. Nothing is committed yet.

| Change | Where | Tests (`tests/test_trial_fixes.py`) |
|---|---|---|
| 1. SeamSpec's runner | `ssc.runner_found` (SeamSpec 0.1.2's lookup: `[runners.pytest]` only; a path from the root; else `.venv/bin`, `.venv/Scripts`, `venv/bin`, `venv/Scripts`, `node_modules/.bin`, the first four skipped with `VIRTUAL_ENV`, then the runner's `PATH`); `init.install_runner` (`uv sync`, `uv add --dev pytest` first when needed, else the project's own way); `apply_seamspec` skips `verify` without it; `cli._seamspec_after` offers the review only with it, and never says the step twice | `TestChange1TheRunner` (nine cases, an `init` in a terminal with a fake `seamspec` included) |
| 2. The earned spec after a later review | `init.seamspec_steps`; `cli._reminder` puts the step first in "What's left" when SeamSpec is in the run and its ledger holds proposals; `check`'s `seamspec.waiting` message | `TestChange2TheEarnedSpec` |
| 3. `update`'s ready command | `cli.update` passes `default_branch=_default_branch(path)` (P8-T04); `cli._update_command`, gated like `init`'s; `pullrequest.command(title=…, body=…)`; `UPDATE_TITLE` with no apostrophe (P8-T06); `cli._elsewhere` shared with `init` | `TestChange3UpdatesReadyCommand` (a default branch `trunk` not recorded: `--base trunk` on a feature branch; "commit on a branch, not on trunk" on it) |
| 4. Security settings (option B) | `init._security_settings`, from `_github_apply`: GET `private-vulnerability-reporting` (skipped on a private repository, or when `SECURITY.md` written in this run names another contact); `security_and_analysis` from the repository read already made; GitHub's answer replaces `_security`'s note, removed in place (the caller is in the middle of `plan.actions += …`) | `TestChange4SecuritySettings` (off, on, private, can't tell, no GitHub; secret scanning both, push protection only, none, not shown); GET only |
| 5. Wording | the dependency-graph note; the pull request's SeamSpec line | `TestChange5Wording`; two earlier tests' expected text |

**Locked rules:** none touched. `inv_58e3f45e` allows the new reads (GET only). `inv_4a53ca43` holds, since `update` writes nothing in `.git`. `inv_c45b7540`'s minimal config has no `[runners.pytest]`, so `runner_found` returns true there.

**Spec v0.22** (§7, §12, §13, Appendix A); ADR-20261201-dc05's "As built" note; the progress entry.

---

### Review (round 2: code)

#### Findings

##### P8-T07 · suggestion · `swerepo/init.py:162`
**`ruff_before`'s trailing comment slipped onto `security_contact`**

- **Failing scenario:** Inserting `security_contact` pushed `# that file as the plan read it: applied only to these bytes (review P8-R14)` from `ruff_before: str | None = None` (`swerepo/init.py:159`) onto `security_contact: str | None = None` (`swerepo/init.py:162`), leaving `security_contact` with two unrelated comments.
- **Suggested fix:** Move `# that file as the plan read it: applied only to these bytes (review P8-R14)` back onto `ruff_before: str | None = None` at `swerepo/init.py:159`.
- **Developer response:** **Fix.** The comment is back on `ruff_before`; `ruff_exclusion`'s own comment, which an earlier insertion had moved above `github_done`, is back in its place too.

##### P8-T08 · suggestion · `swerepo/pullrequest.py:138`
**`update_body` annotates `standard: str`, while `standard.STANDARD` is `int`**

- **Failing scenario:** `cli._update_command` (`swerepo/cli.py:669`) calls `pullrequest.update_body(standard.STANDARD)`, where `standard.STANDARD = 1` (`swerepo/standard.py:10`, `int`), while `update_body` (`swerepo/pullrequest.py:138`) declares `standard: str`. At runtime the f-string formats `1` identically, but a static type checker flags the `int` → `str` mismatch.
- **Suggested fix:** Widen the parameter annotation on `update_body` to `standard: int | str` (or `standard: int`).
- **Developer response:** **Fix.** `update_body(standard: int | str)`.

#### Verdict

Ready for a pull request (`P8-T07` and `P8-T08` are trivial two-line clean-ups that need no further review round; all 1,171 unit tests, `ruff`, `swerepo check`, and all 146 locked SeamSpec tests pass).

### Developer summary (round 2 responses)

P8-T07 and P8-T08 are fixed. With the reviewer's verdict ("ready for a pull request"), the review is closed.

**Review status:** closed.

---

## Follow-up: the 0.1.0 release PR (review P8-V)

The release PR: the version, the changelog entry, the release snapshot, the README as the full guide for GitHub and PyPI, and status lines. One round; the README and changelog gained `--no-copilot-review`, the privacy workflow, `ci`'s `pyproject.toml` settings and the workflow-change ADR; the release's GitHub settings were confirmed.

**Status:** closed · **Rounds:** 1 · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** merges, the tag, the publish approval
**Process:** ADR-20261119-9f87. Finding IDs `P8-V<nn>` (V for version). Branch `release/0.1.0`.

---

### Developer summary

| File | Change |
|---|---|
| `pyproject.toml`, `uv.lock` | `0.1.0.dev0` → `0.1.0`; `Development Status :: 3 - Alpha` |
| `CHANGELOG.md` | The build log under `[Unreleased]`, which described changes between unreleased versions, is replaced by a dated `## [0.1.0] - 2026-12-03` entry: what the release does, by command and component. An empty `[Unreleased]` stays (the changelog hygiene rule). The history is in `docs/progress/` and git. |
| `tests/released/0.1.0.json` | 66 renders of what is put together in code (every `github` builder version, `ci/workflow@1` and `@2`, `ci/pyproject@1`), from `tools/released_snapshot.py`, as `inv_7bc9c95a` requires for a released version |
| `README.md` | Rewritten as the full guide. It is the same file on GitHub and PyPI: `inv_3f05e701` allows no other file in the sdist. Flows are drawn in text in code blocks (Mermaid would show as code on PyPI); every link is absolute (relative links break on PyPI). |
| `SWEREPO-SPEC.md`, `docs/PROGRESS.md`, `docs/progress/20261203-release-0-1-0.md` | Status lines; the progress entry |

**Checked:**
- `uv run pytest`: 1173 passed, with the version at 0.1.0, so no test depends on the package's own version;
- the locked rules: all 146 tests pass, `inv_7bc9c95a` included;
- `ruff`: clean;
- `swerepo check`: 0 changed, 0 outdated;
- the privacy scan: nothing found;
- `uv build`: the wheel holds only `swerepo/` and its `.dist-info`;
- the release workflow's own check step, run locally: the tag `v0.1.0` matches, the dated entry is found, and the notes are extracted (a wrong tag is refused).

**Questions for the reviewer:**
1. Does every claim in `README.md` match what 0.1.0 does (the code and `SWEREPO-SPEC.md`)? A user will act on it.
2. Is the `CHANGELOG.md` entry accurate and complete for a first release, and does it read well as GitHub release notes?
3. Anything that would make the release workflow (`.github/workflows/release.yml`) fail on the tag, that a local run wouldn't show?

---

### Review (round 1)

#### Strengths

- All 1,173 unit tests, all 146 locked SeamSpec tests (`inv_3f05e701` and `inv_7bc9c95a` included at `0.1.0`), `ruff check`, `ruff format --check`, `swerepo check --ci --base origin/main` and `swerepo privacy` pass; the built wheel (`swerepo-0.1.0-py3-none-any.whl`) holds only `swerepo/` and `swerepo-0.1.0.dist-info/`, and the sdist (`swerepo-0.1.0.tar.gz`) holds only `swerepo/`, `PKG-INFO`, `pyproject.toml`, `README.md` and `LICENSE`.
- `README.md` reads cleanly as both a GitHub front page and a PyPI project page: ASCII flow diagrams render identically on both, external/repo links use absolute `https://github.com/swerepo/swerepo/blob/main/...` URLs, and the two setup flows accurately reflect why only the ruleset waits on an existing repository while step 3 on a new repository applies all three once `swerepo-ci.yml` is pushed to `main`.
- Replacing the pre-release `[Unreleased]` build log with a structured `## [0.1.0] - 2026-12-03` summary produces crisp GitHub Release notes while keeping `## [Unreleased]` in place for `hygiene/changelog`.

#### Findings

##### P8-V01 · should-fix · `README.md:119`
**`README.md` never mentions `--no-copilot-review`, so a user without GitHub Copilot hits a 20-minute `copilot-review` timeout on every pull request after applying the ruleset**

- **Failing scenario:** `## Install` (`README.md:34-40`) lists Python, `uv`, `gh` and `SeamSpec (optional)`, and `## Branch rules: solo and team` (`README.md:119`) shows `Copilot reviews each pull request, and every review thread is resolved` as `✓` in both `solo` and `team`, while `--no-copilot-review` appears nowhere in `README.md` (`## Commands` at `README.md:185` omits it too). A user without GitHub Copilot runs `swerepo init`, merges the setup pull request (where `copilot-review` passed only because no `copilot_code_review` rule was active yet), runs `swerepo init --only github` to apply `ruleset.json`, and on their next pull request CI's `copilot-review` job polls 40 × 30 seconds for a review from `copilot-pull-request-reviewer[bot]` that GitHub never requests without Copilot access (`SWEREPO-SPEC.md:525, 671`), failing `ci-ok` and blocking merges.
- **Suggested fix:** Add a sentence in `## Branch rules: solo and team` (`README.md:124`) noting that automatic Copilot review requires GitHub Copilot access and `--no-copilot-review` turns it off (in `solo` mode also dropping required thread resolution, per `SWEREPO-SPEC.md:517`), and include `--no-copilot-review` among `swerepo init`'s flags in `## Commands` (`README.md:185`).
- **Developer response:** **Fix.** Confirmed: 0.1.0 doesn't detect Copilot access (nothing in `swerepo/github.py` reads it), although spec §12 said "detected through the API where possible".
  - **README:** "Branch rules" now says Copilot code review must be available, and when to pass `--no-copilot-review` (the 20-minute wait otherwise); the flag is in the commands table.
  - **Spec §12:** the line is corrected to what 0.1.0 does.
  - **Detection:** planned for 0.1.1.

##### P8-V02 · should-fix · `README.md:106`
**Both `README.md` and `CHANGELOG.md` omit `.github/workflows/swerepo-privacy.yml` from `security`, `pyproject.toml` settings from `ci`, and workflow-change ADRs from `--base`**

- **Failing scenario:**
  1. Now that SWERepo's version is `0.1.0` (`ci.released("0.1.0")` is `True`), `swerepo init` creates `.github/workflows/swerepo-privacy.yml` (`uvx swerepo==0.1.0`) in every uv Python repository (`swerepo/init.py:1086-1109`, `SWEREPO-SPEC.md:339`), yet neither `README.md:106` nor `CHANGELOG.md:17` mentions that `security` writes a workflow in `.github/workflows/`.
  2. `README.md:105` and `CHANGELOG.md:16` describe `ci` as `.github/workflows/swerepo-ci.yml` without mentioning `ci`'s `[tool.ruff]` and `[tool.pytest.ini_options]` marked block in `pyproject.toml` (`SWEREPO-SPEC.md:338`), and `CHANGELOG.md:16` also omits the `seamspec`, `governance` and `copilot-review` jobs in `swerepo-ci.yml`.
  3. Both `README.md:167` and `CHANGELOG.md:21` summarise `--base` as `(a progress entry, an ADR for a new dependency)`, omitting that changing `.github/workflows/` also requires an ADR (`SWEREPO-SPEC.md:222`).
- **Suggested fix:** Name `.github/workflows/swerepo-privacy.yml` in `security` (`README.md:106`, `CHANGELOG.md:17`), mention ruff and pytest settings in `pyproject.toml` in `ci` (`README.md:105`, `CHANGELOG.md:16`, plus `seamspec`, `governance` and `copilot-review` in `CHANGELOG.md:16`), and say `an ADR for a new dependency or workflow change` in `README.md:167` and `CHANGELOG.md:21`.
- **Developer response:** **Fix.** All three:
  - `security` names `swerepo-privacy.yml` (README and changelog);
  - `ci` names its `pyproject.toml` settings (both), and the changelog lists every job;
  - `--base` says "an ADR for a new dependency or a workflow change" (both).

##### P8-V03 · suggestion · `README.md:20`
**`## Contents` `#anchor` links don't jump on PyPI, `README.md:56` overstates `--dry-run`, and `## Develop` omits `ruff format --check`**

- **Failing scenario:**
  1. PyPI's `readme_renderer` + `nh3` HTML sanitizer strips `id` attributes from `<h1>`–`<h6>` headings, so clicking any of the 11 `[...](#...)` links in `## Contents` (`README.md:20-30`) on `https://pypi.org/project/swerepo/` does not scroll to the target section (they navigate on GitHub only).
  2. `README.md:56` says `"Every command that changes something prints its plan first. --dry-run prints the plan and stops."` — true for `init` and `update`, whereas `swerepo adr new`, `swerepo adr index` and `swerepo hook install` write directly and exit `2` if passed `--dry-run`.
  3. `README.md:203` runs `uv run pytest && uv run ruff check . && uv run seamspec verify --all`, omitting `uv run ruff format --check .` which `swerepo-ci.yml`'s `lint` job enforces.
- **Suggested fix:** Either drop `## Contents` (the page is 210 lines) or keep it knowing `#anchor` links work on GitHub only; narrow `README.md:56` to `"Both init and update print their plan first; --dry-run prints the plan and stops."`; and add `uv run ruff format --check .` to `README.md:203`.
- **Developer response:** **Fix for two, push back on one.**
  - **`--dry-run`:** narrowed to `init` and `update`.
  - **`ruff format --check .`:** added to "Develop".
  - **The contents list stays:** its links work on GitHub, where most readers start, and on PyPI they're harmless; the page is long enough to want one.

##### P8-V04 · suggestion · `CHANGELOG.md:20`
**Repeat `"with your yes"` and note the `.seamspec` ruff exclusion in `CHANGELOG.md`'s existing-repository bullet, and consider adding the install one-liner for GitHub Release readers**

- **Failing scenario:** Read on its own on the GitHub Releases page, `CHANGELOG.md:20` says `init` `"never replaces a file of yours (it adds marked blocks at the end), applies GitHub's merge settings and Dependabot before the merge and the ruleset after it"` — without repeating line 18's `"after you say yes"` qualification (so skimming bullet 2 alone could suggest `init --yes` changes GitHub without `--apply-github` or a terminal prompt) and without noting the one `.seamspec` `extend-exclude` addition (`README.md:110`). Also, the extracted `release-notes.md` doesn't include `uv tool install swerepo`.
- **Suggested fix:** Say `"with your yes, applies GitHub's merge settings..."` and mention adding `.seamspec` to ruff's `extend-exclude` in `CHANGELOG.md:20` (or line 16), and optionally add ``Install: `uv tool install swerepo`.`` to `CHANGELOG.md:9`.
- **Developer response:** **Fix.** The existing-repository bullet says "each only with your yes" and names the one `.seamspec` edit, and the entry's first paragraph ends with `uv tool install swerepo`, so the release notes say how to install.

##### P8-V05 · question · `docs/progress/20261203-release-0-1-0.md:17`
**Are the `pypi` GitHub Environment (required reviewer, `prevent_self_review: false`, tag-type `v*` policy) and the `v*` tag ruleset already configured on `swerepo/swerepo`?**

- **Failing scenario:** `.github/workflows/release.yml` itself is sound, while `docs/progress/20261203-release-0-1-0.md:16-20` lists merging, adding the PyPI trusted publisher, pushing `v0.1.0`, and approving `publish`, without mentioning the two GitHub repository settings from `ADR-20261124-4699` point 3 / line 112 (`docs/progress/20261124-phase-8-spec-and-release.md:49`):
  1. If the `pypi` environment hasn't been created on `swerepo/swerepo` yet, GitHub Actions auto-creates an **unprotected** `pypi` environment and runs `publish` **immediately without human approval**.
  2. Conversely, if `pypi` has `prevent_self_review: true` (blocking the owner in `solo` mode) or a `v*` deployment policy created with `"type": "branch"` (the REST API's default) rather than `"type": "tag"`, `publish` refuses to deploy `refs/tags/v0.1.0`.
  3. On `pypi.org` (existing `swerepo` project → Publishing), Workflow filename must be `release.yml` (basename only, never `.github/workflows/release.yml`) and Environment name `pypi`.
- **Suggested fix:** Confirm (and list in `docs/progress/20261203-release-0-1-0.md:17` before step 3) that on GitHub `swerepo/swerepo` the `pypi` environment has the owner as required reviewer, `prevent_self_review: false`, and deployment policy `v*` of **tag** type, that the `v*` tag ruleset (`deletion`, `non_fast_forward`, `update`) is active, and that PyPI's trusted publisher uses `release.yml` and `pypi`.
- **Developer response:** **Answered: yes, both are in place.** Read on GitHub with GET only on 2026-12-03:
  - **the `pypi` environment:** required reviewer `vamshidhar-pandrapagada` (the owner), `prevent_self_review: false`, a `v*` deployment policy of type `tag`;
  - **the `release-tags` ruleset:** active, on `refs/tags/v*`, with `deletion`, `non_fast_forward` and `update`, and no bypass actors.

  The trusted publisher on pypi.org is the owner's to add or confirm (`release.yml`, environment `pypi`). It's listed in the progress entry's Next, before the tag.

#### Answers to the developer's questions

1. **Every claim in `README.md` against `0.1.0` and `SWEREPO-SPEC.md`:** Every architectural and behavioural claim matches the code — the setup branch, the interactive questions, why only the ruleset waits on an existing repository while step 3 on a new repository applies all three once `swerepo-ci.yml` is on `main`, `update`'s three-way merge and ready command, `check`'s read-only GETs, `"What SWERepo never does"`, and the absolute GitHub URLs. Fold in `P8-V01` (`--no-copilot-review` for users without Copilot) and `P8-V02` (`swerepo-privacy.yml`, `pyproject.toml` settings, workflow-change ADRs) before publishing so `0.1.0`'s immutable PyPI page has no surprises; `P8-V03` covers minor PyPI `#anchor` / `--dry-run` / `ruff format` polish.
2. **`CHANGELOG.md` accuracy, completeness and GitHub Release notes:** The structure and tone work very well as GitHub Release notes, `## [Unreleased]` satisfies `hygiene/changelog`, and leaving out bottom `[label]:` reference definitions keeps `release.yml`'s regex slice clean. Adding `P8-V02` (`swerepo-privacy.yml`, the full `swerepo-ci.yml` job list, workflow-change ADRs) and optionally `P8-V04` (`"with your yes"`, `.seamspec` in `extend-exclude`, `uv tool install swerepo`) makes the `0.1.0` entry complete and self-contained on the Releases page.
3. **Anything in `.github/workflows/release.yml` that could fail on `v0.1.0` only on GitHub:** Nothing in the workflow YAML or built artifacts: `actions/checkout` with `fetch-depth: 0` fetches `refs/remotes/origin/main` on tag pushes so `git merge-base --is-ancestor "$GITHUB_SHA" origin/main` resolves; `inv_7bc9c95a` and `inv_3f05e701` pass at `0.1.0` (and git holds no earlier `v*` tags); `uv_build`'s PEP 639 `Metadata-Version: 2.4` wheel and sdist are supported by `pypa/gh-action-pypi-publish@v1.14.3` (`id-token: write` covers both trusted publishing and PEP 740 attestations, with `SHA256SUMS` kept out of `dist/` so `twine check` sees only `.whl` and `.tar.gz`); and `gh release create --repo "$GITHUB_REPOSITORY" --verify-tag` works without a checkout because `upload-artifact` v7 / `download-artifact` v8 unpack directly to `staging/*` and `notes/release-notes.md`. The only tag-time traps live in external GitHub and PyPI configuration (`P8-V05`).

#### Verdict

Ready to commit and open the pull request once `P8-V01` and `P8-V02` are folded into `README.md` and `CHANGELOG.md` (`P8-V03` and `P8-V04` optional; verify `P8-V05`'s GitHub `pypi` environment, `v*` tag ruleset and PyPI trusted publisher before pushing `v0.1.0`).

### Developer summary (round 1 responses)

P8-V01 to P8-V04 are folded into `README.md`, `CHANGELOG.md` and spec §12 (P8-V03's contents list kept, with the reason given), and P8-V05 is answered from GitHub. With the reviewer's verdict, the review is closed.

**Review status:** closed.
