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
- Not run yet, since nothing was downloaded: pnpm, biome and jest themselves, and SeamSpec running rules in vitest and pytest together.

## Next

- Build step 6 (change G): `--start typescript`, the menu and `add service`. Its starter's `test` script leaves `tests/seamspec/` out. It replaces the locked rule `inv_9744d166`, which the owner approves before that commit.
