# 2026-12-26 · Phase 14 design: TypeScript and polyglot monorepos

**Branch:** `phase-14/design`

## Done

- The design for 0.7.0, before any code, in `CODE_REVIEW.md` (review P14-D): Node projects with npm or pnpm, CI, workspaces, Dependabot, the dependency and boundary rules, `--start typescript`, and SeamSpec's vitest runner.
- ADR-20261226-1e88, accepted.
- npm, vitest, eslint, prettier, `tsc` and Node's test runner tried in throwaway folders; what couldn't be tried is listed as not verified.
- Round 1 answered: 11 findings, 8 fixed and 3 fixed in part. Found while answering: `prettier --check .` fails on files SWERepo writes, so `.prettierignore` gets a block.
- Round 2: Gemini accepted all 11 answers and said ready to build. Its four new findings (D12 to D15) are in the design.
- The owner accepted the three proposals: vitest and biome with npm in new projects, type errors as a warning at first, yarn and bun not supported in 0.7. The design is frozen.

- Build step 1 (changes A and B): TypeScript and JavaScript projects with npm or pnpm are found at the root or listed with `--projects`, recorded, and given lint, test and macOS jobs by `ci/workflow@8`. Every other repository keeps the workflow version it has. A root `package.json` that only holds tools is no longer a project. Where CI runs Prettier, `.prettierignore` gets a marked block naming the files SWERepo writes. The generated workflow's own audit (zizmor) flagged the pnpm step, which would have turned every pnpm project red: marked as deliberate.
- Four SeamSpec rules on step 1, approved by the owner on 2026-12-31 after two rounds with SeamSpec's reviewer: the declared Node versions, the project's own scripts and tools, existing code not checked whole, and Prettier passing over SWERepo's files.
- Build step 2 (change C): npm and pnpm workspaces. A workspace is one project at its root until a member is listed. A listed member gets its own jobs: the whole workspace is installed at its root, the packages it uses are built first, in order, and its checks run in its folder. The root's jobs then check the other members, each in its folder. `swerepo check` says when the workspace changed since the workflow was written. Tried for real with npm: without the builds the example app's tests fail, with them they pass.
- Fixed on the way, a bug of step 1: `swerepo check` told an unlisted TypeScript folder to be recorded as not covered, when `--projects` can give it jobs.
- Fixed after SeamSpec's reviewer read step 2's rules: listing a package after the first setup held its neighbours' old code to a linter and types they never had set up, since the root's recorded "strict" was carried over. The choice is made again then, unless the person, or a new repository, had chosen it.
- Fixed after its second read: `swerepo init` crashed when the only packages left in a workspace had folder names that can't go into a workflow, such as one with a space. `init` and `check` now name such a package as not covered.
- Four SeamSpec rules on workspaces, approved by the owner on 2026-12-31 after two rounds with SeamSpec's reviewer: three replace step 1's rules whose wording had no workspaces, one is new (the packages a listed one uses are built first).
- Build step 3 (changes D and E): Dependabot gets an `npm` entry, which covers pnpm too: a workspace once at its root, each other project its own folder, with the same week-long wait. A new name in a `package.json`'s `dependencies`, `optionalDependencies` or `peerDependencies` needs an ADR; `devDependencies` and the repository's own packages don't.
- Build step 4 (change F): `swerepo check` warns when a TypeScript or JavaScript project uses another's code, by a `package.json`, a `tsconfig*.json` or an import by path. A workspace's package nobody listed may be used by its workspace, and what it uses itself is now checked, for Cargo and uv too. `hygiene/service-boundaries@2` carries the same reading, word for word, and is offered where the locked `@1` reads too little. Settings at the root that every project extends aren't a use, nor is a workspace's own tsconfig listing its packages.
- Fixed on the way, a bug of step 2: a pnpm workspace with no lock file yet was taken for npm's, which can't install `workspace:` packages.
- Build step 5 (change H): `hygiene/ci-tests@4` holds a Node project's own test command, in its own folder, and each other tested package of a workspace with listed ones; `--if-present` counts only where it can't hide a deleted script. Where SeamSpec's vitest runner is on, its CI job also sets Node up and installs the root's package, in `swerepo-ci.yml` and `seamspec.yml` alike, and `swerepo check` says when that no longer matches. `hygiene/charts@2` counts a Node project at the root. Both rules are offered only where the locked version reads too little. SeamSpec 0.1.3 leaves no pytest table to uncomment in a vitest project, so `init` prints the one to add beside it.
- Fixed on the way, a bug of step 1: with every crate of the root's Cargo workspace listed, a `package.json` beside it got no jobs from `init`, while `check` counted it as the root's project.
- Build step 6 (change G): `--start typescript`, the menu and `add service --lang typescript` write a small project with npm, vitest, biome and `tsc`, and no build step. Inside an npm workspace it joins it, by one item in `workspaces`; inside a pnpm workspace that names the folder it uses pnpm, and one that doesn't name it is refused with the line to add. `security/gitignore@4` leaves out `node_modules/` where there is a Node project.
- Tried for real in fresh clones, with packages the owner allowed (none younger than 7 days): a root, a service beside Python, npm and pnpm workspaces, `add service`, a root added later, and one with a Helm chart and SeamSpec set up. CI's own commands passed in each.
- Found only by those runs, and fixed: biome 2.6 also checks YAML and Markdown, so SWERepo's own files turned a new project's first build red (the starter's biome now keeps to code and JSON); one `biome.json` inside another stops the outer one unless it says it isn't the root's; the root's vitest ran the services' tests; and packages `npm ci` had just installed were listed as projects.
- The pnpm version in the workflow is now 12.30.1: 12.31.0 was younger than the 7 days we ask of everyone else (Gemini's point).
- Fixed on the way: `--start` crashed on a folder that already held a JavaScript project.
- The rule `inv_8436cbe6` replaces `inv_9744d166`, approved by the owner on 2026-12-31 after four rounds with SeamSpec's reviewer: every old test kept, npm's and pnpm's cases added, and its words on lock files, a missing members list and several starts corrected to what the code does.
- Not run yet: jest, and SeamSpec's own command running rules in vitest and pytest together (a TypeScript rule passed with SeamSpec's vitest settings, run by hand). Step 7's trial does the second.
- Build step 7 (change I), the smaller items:
  - The privacy scan reports an npm login in any `.npmrc`, allows the people a `package.json` names, and knows TypeScript's and JavaScript's test files. `hygiene/privacy@3` does the first two, and is offered only where a `package.json` names an address.
  - `swerepo check` says when a Node project moved on since its CI was written, when it has no lock file, and when biome, prettier or eslint would rewrite locked rules.
  - Where CI runs biome's format check, `init` now also names Markdown and YAML, which biome checks from 2.6 on, for services too, and only what the settings don't leave out already. Tried with the real biome: with the line added, it finds nothing in SWERepo's files.
  - A JavaScript row in `docs/OBSERVABILITY.md` (OpenTelemetry's own status, read on 2026-12-31), which test runners pass with no tests in `prepare-pr@8`, and the owner's line on needless complexity in `copilot-instructions@4`.
  - The spec, the README and the changelog cover the whole phase.
  - 51 deliberate breakages of this step's code were each caught by its tests.
- Found while preparing the code review: `tools/released_snapshot.py` had no Node input, so the snapshot of 0.7.0 would have held no TypeScript workflow, and a later change to one would have gone unnoticed. It now covers `ci/workflow@8` and `github/dependabot@5`, with a test.
- Gemini's code review, round 1 (P14-F): eight findings, two of them blockers, all reproduced and all fixed.
  - pnpm's install step failed in CI on `package.json` files that `init` accepts (a byte-order mark, a pnpm version of `*`).
  - A workspace whose other packages are not covered got jobs that only installed and passed. It gets none now, and the locked rule refuses such a job.
  - Also: new registry packages missed in a pnpm workspace, scripts run through pnpm's short form, service boundaries towards a project at the root, `docs/EARNED_SPEC.md` and Prettier, Biome 1's own settings, and the charts rule's reading of loops.
  - 59 new tests and 12 more edits for the charts rule. 52 deliberate breakages: the six that got past at first led to three new tests and one needless condition removed.
- Gemini's round 2: all eight fixes accepted, three small findings, all fixed.
  - The charts rule missed a command that isn't a line's first word, such as `*) continue ;;` in a `case`.
  - A change to `.npmrc` now runs the service boundaries rule again, and a number in the spec was there twice.
  - Some of round 1's breakages had been caught only by the test that compares two copies of the code. Repeated without it, three got past; each has a test now.
- Gemini's round 3: round 2's fixes accepted, two findings, both in the charts rule and both fixed.
  - A way out of the script before its loop over the charts passed, and so did some `case` patterns with `|`.
  - The rule's answer was compared with what bash does on 1,440 generated edits and 65 written by hand, with stand-ins for the chart tools. That found one more gap, a chart taken out of the list with `${CHARTS/…}`, now fixed.
- Gemini's round 4: no findings, ready for a pull request. The review (P14-F) is closed: 13 findings in four rounds, all fixed and accepted.
- **The trial on GitHub,** in a private repository: a pnpm workspace, a service tested with jest and a Python service. CI passed on its first run, jest and pnpm's step included. Eight findings, all fixed with a test each:
  - The privacy scan refused jest's lock file: npm copies a package's deprecation message into it, its author's address included.
  - The `governance` job warned on every pull request that pnpm wasn't on "this machine's" `PATH`, as it has for `golangci-lint` since 0.5.0.
  - A locked rule in TypeScript about a workspace package passed locally and would have failed in CI: the `seamspec` job didn't build the packages it uses.
  - Without SeamSpec's pytest runner, `init`'s plan still listed the hygiene rules as proposed.
  - Where a workspace's packages are listed, the root's own `lint` script went red on SWERepo's files and the plan didn't say so.
  - `hygiene/service-boundaries@2` refused the first approved rule in TypeScript: SeamSpec keeps it in the root's `tests/seamspec/`, so its import of a listed package read as the root using that package.
  - `init --only seamspec` said "A proposed rule fails here" when all six passed and SeamSpec was only waiting for its new `pytest.ini` to be confirmed.
  - A service with no linter took the root's `biome.json`, which leaves `services` out: its lint job checked 0 files and passed (Copilot's review of the trial). The job, the plan and `check` now say so.
- **Gemini's review of those fixes (P14-T), round 1:** three findings, all reproduced and fixed.
  - Without SeamSpec's pytest runner, `init --only seamspec` cut a setup branch, wrote nothing and left the person on it. It now changes nothing and prints the steps.
  - The `seamspec` job built packages recorded as not covered, which may not build.
  - The `{}` advice for a service biome leaves out could stop biome at the root. Gemini's `{"root": false}` checked nothing in most cases, so the advice now names a second step where one is needed.
  - Comparing 51 settings with the real biome 2.6.12 also showed SWERepo reading some patterns differently, and a project started in a folder the root's settings leave out failing its own lint job. Both fixed.
- Gemini's round 2: all three accepted, no new findings, ready for a pull request. The review (P14-T) is closed.
- **Copilot's review of the pull request** ([#73](https://github.com/swerepo/swerepo/pull/73)): fifteen findings, all fixed, with `tests/test_phase14_copilot.py` failing on the code before.
  - Which package a dependency is on is now one function, for CI's builds, the new-dependency rule and the boundaries: within the version asked for, as npm 11 and pnpm 12 decided it in 41 offline installs.
  - CI could test a Node version the project refuses, trust a `lint` whose `prelint` repairs the code, and skip a member that only holds tests.
  - The privacy scan missed a login in quotes with a `#`, and pnpm's `${NAME-default}`.
  - Found on the way: pnpm 11 and later read no such settings from `.npmrc`.
- SeamSpec ran five rules in pytest and one in vitest together, on the owner's machine after the owner's approval and in CI.
- On the trial's `main` (2027-01-01): CI passed, `test-macos` included. Dependabot read all three ecosystems; for npm it recognised pnpm and the workspace, and its update of a TypeScript dependency, `pnpm-lock.yaml` included, passed the jobs CI runs on a pull request.
- Not tried on GitHub: npm 12's settings for install scripts, and Windows, which SWERepo's CI doesn't run.

## Next

- Merging the pull request for Phase 14; then 0.7.0.
