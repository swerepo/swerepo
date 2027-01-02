# Code Review · Phase 14: TypeScript and polyglot monorepos (reviews P14-D, P14-F and P14-T)

SWERepo 0.7.0 is Phase 14 (spec §20): TypeScript and JavaScript projects get what Python, Go and Rust projects have (CI, Dependabot, the commands agents read, services' own docs), alone or beside the other languages. This round designs the changes before any code.

**Status:** design frozen 2026-12-26 after two rounds (P14-D01 to D15) and the owner's three choices; built, code review P14-F round 1 answered (F01 to F08, all fixed, accepted), round 2 answered (F09 to F11, all fixed, accepted), round 3 answered (F12 and F13, fixed, accepted); closed after round 4, with no findings: ready for a pull request; the trial on GitHub since then, review P14-T closed after two rounds (T01 to T03, all fixed, accepted): ready for a pull request · **Developer:** Claude · **Reviewer:** Gemini · **Owner decides:** the options, ties, merges, SeamSpec approvals
**Process:** ADR-20261119-9f87. Finding IDs `P14-D<nn>` (design) and later `P14-F<nn>` (implementation) and `P14-T<nn>` (the trial's fixes); severities `blocker | should-fix | suggestion | question`; responses Fix / Push back / Defer, then Accept / Maintain. Branch `phase-14/design`. Design ADR: ADR-20261226-1e88 (PROPOSED).

Points the owner has already decided are marked **(decided)**. For those, this round designs how, not whether.

---

## Developer summary (design round, before code)

### What 0.7.0 holds

| # | Change | Component |
|---|---|---|
| A | **A Node project:** what counts as one, its package manager, its Node versions | detection, `.swerepo.toml` |
| B | **CI:** install, lint, format, types and tests in `ci/workflow@8` | `ci` |
| C | **npm and pnpm workspaces,** listed members included | `ci` |
| D | **Dependabot** for `npm` (`github/dependabot@5`) | `github` |
| E | **The new-dependency rule** for `package.json` | `docs`, `check` |
| F | **Service boundaries** in TypeScript (`hygiene/service-boundaries@2`) | `docs`, `seamspec` |
| G | **Starting a TypeScript project:** `--start typescript`, the menu, `swerepo add service` | `cli` |
| H | **SeamSpec:** the CI rule for TypeScript, and locked rules written in vitest | `seamspec` |
| I | **Smaller items:** commands, `check`, `.gitignore`, the privacy scan, Helm, observability | several |

**(decided)** by the roadmap: npm and pnpm, vitest and jest, biome, eslint and prettier.

Already on `main` for 0.7.0: agents follow the telemetry contract (ADR-20261226-c09a), and setup names the opt-in parts it didn't ask about (ADR-20261226-c3bb).

### What stays true

1. **SWERepo never edits an existing project's dependencies.** An existing project is checked with the tools it already has. The only exception is a project SWERepo starts itself (ADR-20261208-4d3b).
2. **No existing project turns red on day one** (`inv_197d9002`'s principle): a check the project didn't have before starts as advice, or looks only at what a change touches.
3. **Nothing free-form from `package.json` reaches a workflow.** Script names come from a fixed list and folders are checked by `valid_folder`; a script's text is never copied.
4. **No new Python dependency for SWERepo,** so no YAML parser (it matters for `pnpm-workspace.yaml`, C.2).
5. **Repositories without a Node project see no change:** they stay on `ci/workflow@5` to `@7`, `dependabot@2` to `@4` and `gitignore@2` or `@3`.

### Checked before designing

**Run here** (2026-12-26, Node 26.10.0, npm 11.19.1, offline, in throwaway folders):

| What | Answer |
|---|---|
| `npm ci` with no lock file | exit 1, `EUSAGE` |
| `npm test` with no `test` script | exit 1; `npm run <name> --if-present` exits 0 |
| `npm init -y` | writes a `test` script that prints "no test specified" and **exits 1**, licence ISC and `type: commonjs` |
| `vitest run` (5.1.2) with no tests | exit 1 |
| `node --test` with no tests | **exit 0**, so it proves nothing by itself |
| `node --test` on a `.test.ts` file | runs it, with no build and no extra package |
| `eslint .` (9.39.2) with no configuration | exit 2 |
| `prettier --check .` (3.8.1) with no configuration | runs with its defaults; exit 1 on an unformatted file |
| A type error in a file no test imports | vitest exits **0**; `tsc` (5.9.3) exits 2 |
| A type error behind project references | plain `tsc --noEmit` exits **0**; `tsc -b --noEmit` finds it, exit 1, and leaves only `.tsbuildinfo` files |
| `vitest` without `run`, `CI` unset | with no terminal, as an agent runs it: runs once and ends |
| `vitest run --exclude 'tests/seamspec/**'` | leaves a failing rule there out |
| `prettier --check .` in a subfolder | reads that folder's `.prettierignore`, not the root's; fails on a Helm chart's templates, which aren't plain YAML |
| `prettier --check .` after `swerepo init` | **exit 1 on six files SWERepo wrote**, and on `.seamspec`'s JSON; exit 0 with them in `.prettierignore` |
| `npm ci` from a workspace member's folder | installs that member and what it needs, but **not the root's own tools**: a sibling's build that uses the root's `typescript` fails, exit 127 |
| `npm ci` at the workspace's root, then a script or `npx --no-install tsc` in a member's folder | works: both find the root's tools |
| `npm run build -w packages/common` | works from the root; fails from `apps/web`, since npm reads the path from the current folder |
| `npm install --package-lock-only` | writes the lock file and no `node_modules` |
| A new workspace member, lock file not refreshed | `npm ci` exits 1; exit 0 after `npm install --package-lock-only` at the root |
| A member's tests when a sibling package it uses isn't built | **exit 1**, "Cannot find package … dist/index.js"; exit 0 after `npm run build -w packages/common` |
| `npm run test --workspaces` when one member has no `test` script | exit 1; exit 0 with `--if-present` |
| A starter: `package.json`, `tsconfig.json`, two source files and a vitest test | `npm ci`, `npm start`, `npm test` and `tsc` all pass |

**Read** (npm registry, GitHub, the tools' own documentation):

| What | Answer |
|---|---|
| Current versions | TypeScript 7.1.2, vitest 5.1.2, jest 30.5.2, eslint 10.17.0, prettier 3.10.3, biome 2.6.12, npm 12.2.3, pnpm 12.31.0 |
| typescript-eslint 8.77.0 | accepts `typescript >=4.8.4 <6.1.0`: **not TypeScript 7** |
| Node lines still supported | 22 (until 2027-04-30), 24 (2028-04-30), 26 (LTS since 2026-10-28, until 2029-04-30); 20 ended 2026-04-30 |
| Corepack | not shipped with Node 25 and later; pnpm's CI page says not to use it |
| `actions/setup-node` v7.2.0 | `node-version-file` reads `.nvmrc`, `.node-version` and `package.json`; `cache` needs a lock file, and for pnpm needs pnpm installed first |
| pnpm in CI | uses the frozen lock file by itself. A dependency's install script nobody allowed fails the install from pnpm 11 on (`strictDepBuilds` is true); pnpm 10 skips it with a warning |
| pnpm's own npm package | 12.31.0 has an install script that puts its native program in place; 9, 10 and 11 have none |
| Biome 2 | `files.ignore` is gone: `files.includes` with `!!` patterns; `biome lint` with no path reads the whole folder; its formatter's default is tabs |
| TypeScript 6 defaults | `strict` on; `types` empty, so Node projects need `"types": ["node"]` |
| Node's type stripping | on by default from 22.18; doesn't check types; refuses enums, parameter properties and decorators |
| SeamSpec 0.1.3 (the latest) | runs pytest and **vitest**; jest is planned for its 0.2. It looks for vitest in the **root** `package.json` only, and its rules live in `tests/seamspec/` |
| The 40 locked rules' tests | none names TypeScript, `package.json` or npm |

**Not verified yet.** pnpm, biome, jest and TypeScript 7 aren't on this machine, and nothing was downloaded. The build checks each before relying on it:
- every pnpm command (`pnpm add --lockfile-only` in the starter included), `npm install --global pnpm@<version>` on a runner, and whether pnpm then switches to the version `packageManager` names;
- `biome lint` with no `biome.json`, its exit code for warnings, and whether `biome ci .` objects to JSON files SWERepo and SeamSpec write;
- `jest --ci` with no tests;
- `tsc --noEmit`, `tsc -b --noEmit`, `erasableSyntaxOnly` and `allowImportingTsExtensions` on TypeScript 7;
- `setup-node`'s `cache-dependency-path` and `node-version-file` for a project in a subfolder;
- SeamSpec running its pytest and vitest runners in one repository;
- `npm ci` with npm 12, which has new settings for install scripts;
- Dependabot's `npm` entry for a pnpm workspace.

---

### Change A: a Node project

1. **The stack is `node`** in `.swerepo.toml` (`stack = "node"`), one stack for both languages. Messages say "TypeScript" where the project has a `tsconfig.json`, else "JavaScript". On the command line it is `typescript` (G).
2. **What counts:** a folder with a `package.json`. A `tsconfig.json` alone no longer makes a project: `tests/tsconfig.json` is common and isn't one. Detection keeps its two kinds, `typescript` and `javascript`; both map to the stack `node`.
   - **A root `package.json` that only holds tools isn't a project.** Many repositories keep one for prettier or commit hooks. It is tools only when it has no workspace, no `test`, `start` or `build` script, no `main`, `bin` or `exports`, no vitest or jest, and no JavaScript or TypeScript source at the root outside other projects. Configuration files (`*.config.*`, dotfiles such as `.prettierrc.js`) don't count as source. The plan says so. One function decides, for CI, Dependabot, `.gitignore`, Helm and the hygiene rules, so a Python or Go repository with such a file keeps the templates it has.
3. **Order in one folder:** Python, Go, Rust, then Node (`KIND_ORDER` has them the other way today). A Python or Go project often keeps a `package.json` for prettier or commit hooks. The plan names the one left out, as it does for a Python root with a `go.mod`.
4. **The package manager,** in this order:
   - `packageManager`, or `devEngines.packageManager`, in the project's or its workspace's `package.json`;
   - the lock file: `package-lock.json` or `npm-shrinkwrap.json` is npm, `pnpm-lock.yaml` is pnpm;
   - `yarn.lock`, `bun.lock` or `bun.lockb`, or a `packageManager` naming yarn or bun: not supported, looked for before the next line;
   - none: npm.
   - Two lock files and no `packageManager`: the project gets no jobs, and the plan says which file to remove.
   - **yarn and bun aren't supported in 0.7:** named with the way out that exists today (`[projects] not_covered`, or `[github] extra_required_checks` for the project's own workflow).
5. **Node versions** for the test matrix, following Python's principle (`inv_2c3b6053`: test what the project declares):
   - `.nvmrc` or `.node-version`, in the project's folder, then its workspace's: that version alone, through `node-version-file` with that path (never `package.json`, where it picks one version of a range);
   - else `engines.node`: each supported line it allows, of 22, 24 and 26. If it allows only an ended line, that line, with a warning;
   - else the newest LTS, 26, pinned as `NODE_PIN` and moved by `update`, as Rust's is.
   - Ranges are read by a small reader (`>=`, `^`, `~`, `x`, `||`, hyphens, and two conditions together, such as `>=22.18 <25`). One it can't read takes the last case, with a note.
6. **Recorded** per project: `stack`, `lint`, `manager`, `node` (versions, or `file`), `locked`, `checks` (B.2), `workspace` and `builds` (C). `Project._stack_from` checks each one as strictly as Rust's.

### Change B: CI (`ci/workflow@8`)

1. **The job names don't change:** `lint`, `test` and `test-macos`, with `-<job>` for a listed project. So `ci-ok`, the ruleset and `macos_jobs()` stay as they are.
2. **Which command runs each check.** Teams keep their options in `package.json` scripts, so SWERepo asks there first:

   | Check | The project's script, first found | Else, when the tool is in its dependencies |
   |---|---|---|
   | tests | `test` (not npm's placeholder) | `vitest run`, `jest --ci`; with neither, `npm test`, which fails until there is one |
   | lint | `lint` | `biome lint`, `eslint .` (each only with its own configuration file) |
   | format | `format:check`, `check:format`, `prettier:check` | `biome format`, `prettier --check .` (the same); not when the `lint` script already runs `biome check` or `biome ci` |
   | types | `typecheck`, `type-check`, `check-types` | `tsc --noEmit`, or `tsc -b --noEmit` with project references |

   - A `lint` script that changes files isn't used, since it would repair the problem in CI and pass: `--fix`, `--write`, Biome 1's `--apply` and `--apply-unsafe`, and `-w` after `prettier` (after `npm run` it means a workspace). The tool's own row is used instead.
   - **No test script and no known runner:** the job runs `npm test` and fails, as a Python project with no tests does. The plan says so before anything is applied.
   - A tool runs through `npx --no-install` (`pnpm exec`), so CI never downloads one the project doesn't have.
   - What is recorded is the choice (`checks = ["script:test", "tool:eslint"]`), from a fixed list. The workflow is rebuilt from that.
3. **Types are checked in the `lint` job.** vitest passes with a type error (checked), so without this step a broken TypeScript project is green. `--typecheck` stays Python's. It runs last, so what it writes can't disturb the other checks. A Vue, Svelte or Astro project with no script of its own is left out with a note, since plain `tsc` can't read its files.
4. **Day one:**
   - A check the project already has a script or a configured tool for is required.
   - Types without a script of its own: advisory, until `lint = "strict"`, as Rust's clippy is.
   - No linter at all: `biome lint`, at a version SWERepo pins, on the changed files only, downloaded by `npx` as `uvx` does for ruff. **Not its formatter:** its default is tabs, and touching one line would reformat a whole file.
   - With no changed file it stops before calling biome, which would otherwise read the whole folder. `.seamspec` and `tests/seamspec` are left out of the list. Both as the Python version does.
   - **Prettier and SWERepo's own files:** `prettier --check .` fails on files SWERepo writes (checked), so its setup pull request would turn such a project red. Where CI runs Prettier, the `ci` component adds a marked block to `.prettierignore`, as `security` does to `.gitignore`. It names only SWERepo's own files, `docs/adr/` and `docs/progress/` (where it also writes later), `.seamspec/`, `tests/seamspec/` and a Helm chart's `templates/`, never a whole folder of the person's such as `docs/`. Prettier reads the file only from the folder it runs in (checked), so each project whose format check runs there gets its own.
   - **Biome** formats JSON too, and SWERepo's and SeamSpec's JSON files aren't laid out its way. Its settings are JSON, which SWERepo can't extend with a marked block, so the line to add to `files.includes` (`"!!.github/swerepo"`, `"!!.seamspec"`, `"!!tests/seamspec"`) is one of the steps **before merging** the setup pull request, and `check` reports it (I.2). ESLint reads only JavaScript and TypeScript: only `tests/seamspec` matters.
   - A project SWERepo starts is strict from the first day.
5. **Install:** `npm ci`, or `pnpm install --frozen-lockfile`. With no lock file, `npm install` (or pnpm's), and the plan and `check` say to commit one.
6. **pnpm without a third-party action:** `npm install --global pnpm@<version>`, after `setup-node`. No corepack. The version is the one `packageManager` or `devEngines.packageManager` names, read when the job runs so it can't go stale; else one SWERepo pins.
   - A `+sha512…` ending is removed. What is left must be a version or a range (digits, letters and `. - ^ ~ < > = | *` and spaces only), with at least one digit, so no address, path or tag such as `latest` gets through; otherwise the job fails and says why. It is passed as one quoted word (`"pnpm@$version"`), so a space can't add a second package.
7. **Cache:** npm's through `setup-node`, with `cache-dependency-path` naming the project's or workspace's lock file; none without a lock file. None for pnpm in 0.7, whose cache needs pnpm before Node (question 4).
8. **Dependencies' install scripts** follow the project's own settings. SWERepo adds no `--ignore-scripts`: packages such as `better-sqlite3` need theirs. Jobs keep `contents: read` and `persist-credentials: false`.
9. **No build step** for the project itself (question 3).

### Change C: workspaces

TypeScript monorepos are usually npm or pnpm workspaces: one lock file at the top, many packages below. They are treated as Cargo's are (P12-D10, P12-D23).

1. **A workspace is one project,** at its root, until a member is listed. Its members aren't reported as missing from `--projects`.
2. **Finding members:** npm's `workspaces` in `package.json`; for pnpm, the `packages:` list in `pnpm-workspace.yaml`, read by a small reader for a list of strings, quoted or not, with comments. Other keys (`catalog:`, `allowBuilds:`) are passed over. Both forms of npm's (`[...]` and `{"packages": [...]}`) and exclusions (`!**/test/**`) are read. Anything else in that key: a note, and only the root's jobs.
3. **The root's checks** (its own script is often `turbo run test` or `nx`). With no member listed, the first of these that exists:
   1. the root's own script;
   2. the members' scripts, all at once with `--if-present` (a member without the script would fail the run, checked), when at least one member has it;
   3. the root's tool (`vitest run`, `jest --ci`);
   4. for tests only: `npm test`, which fails, since nothing is tested.
4. **A listed member** has its own jobs. They install the **whole workspace at its root**, as its developers do, and build the siblings there; the member's own checks then run in its folder, as plain `npm run lint` and `npm test`. Installing only the member leaves out the root's shared tools (checked).
5. **Sibling packages are built first.** A service using `packages/common` fails if that isn't built (checked), and nothing in the service's own scripts builds it. So its jobs first run `build --if-present` for each workspace package it uses, directly or through another, in dependency order. SWERepo reads that order from the manifests and records it as `builds`; `check` says when it no longer matches.
   - All four dependency lists count, `devDependencies` too, at every step: a sibling's own build may need another package's.
   - Packages that depend on each other are built in the order of their folders, with a note.
   - Code generation outside `build` (`prisma generate`) isn't guessed: a note in the spec.
6. **When members are listed, the root's own script is left out,** because `turbo run test` would run the listed members twice and can't exclude them. The root's tool is left out for the same reason. The plan says so.
   - Each member that isn't listed and has code gets its own steps in the root's jobs, **run in its folder** as a listed member's are, with the choices of B.2. `AGENTS.md` writes them as `(cd packages/common && npm test)`.
   - A member that has code and no test is named in the plan and by `check`. If none of them has a test, the first one's `npm test` runs and fails; `[projects] not_covered` is the way out, as for any project.
   - A member with no code (shared settings, or only `.d.ts` files) has nothing to check. When only such members are left, or none, the root has no jobs. One function decides, `node_has_own_work`, for CI, Helm and the hygiene rules, as Cargo's does.
7. **Polyglot:** a workspace, a Go module and a Python service in one repository need nothing more. Each is a project of its own stack, as in 0.5.

### Change D: Dependabot (`github/dependabot@5`)

1. An `npm` entry after `cargo`, which covers npm and pnpm. Its folders are a workspace's root once, and each other project's own, with or without a lock file. yarn and bun projects are left out. A root Node project no longer gets the `pip` entry that a repository with no manifest gets.
2. The week-long cooldown (`inv_abcc9759`), and minor and patch updates as one pull request, as for every other ecosystem.
3. `rebuild` keeps building `@2` to `@4` as they were.
4. `workflow_version` asks about Node first: `@8` with a Node project, charts or not; the rest as today.

### Change E: the new-dependency rule

1. A new name in `dependencies`, `optionalDependencies` or `peerDependencies` needs an ADR. `devDependencies` don't.
2. The repository's own packages don't: `workspace:`, `file:` and `link:` inside the repository, and a name that belongs to a member of the same workspace. The members are read at both ends of the comparison, as Cargo's are. Swapping a shared package for a registry one of the same name still needs an ADR.
3. `catalog:` (pnpm) is a normal entry: the name is what counts. For `"x": "npm:real@^1"` the name is `real`.
4. A workspace's unlisted members count with its root, as Cargo's do.
5. **A limit, said in the spec:** front-end projects bundled by Vite often list everything under `devDependencies`, and the rule can't tell which of those reach users.

### Change F: service boundaries

`swerepo check` warns when one service uses another's code, and says where. TypeScript has three ways:

1. **`package.json`:** a dependency on the other project's package name through the workspace, or a `file:` or `link:` path into its folder.
2. **`tsconfig.json`:** `paths` (from `baseUrl` when set), `references` or `extends` into its folder. The file allows comments and trailing commas. The reader takes strings whole first, since `"@orders/*"` contains what looks like the start of a comment.
3. **An import** by relative path, such as `../../orders/src/db`: `import`, `export … from`, `import()` and `require()` in `.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs` and `.cjs` files. The source is read in pieces (comments, strings, the rest), so an import inside a comment or a string doesn't count. Installed and built folders are skipped.

**Members nobody listed.** Today a file in a workspace member that isn't listed belongs to no project, so its imports aren't looked at. From `@2`:
- Such a member's own imports are checked as its workspace's: `packages/common` importing `apps/web` is reported.
- A service using that member isn't reported: `apps/web` using `packages/common` is what the workspace is for.
- A listed member using another listed member is reported, unless `[projects] shared` names it.
- The same for Cargo and uv workspaces, so the rule means one thing.
- Workspaces are found from the repository's files, not from the listed projects. A uv workspace whose root has no project of its own, or a workspace in a subfolder nobody listed, isn't in that list, and its unlisted members would be skipped (reproduced). Such a member is then reported under its own folder's name.

`hygiene/service-boundaries@1` is released, so `@2` carries the new reading. `outgrown` offers it where `@1` is locked and the root or a listed project is Node, or a workspace has a member nobody listed. The rule's scope gains `package.json`, `pnpm-workspace.yaml`, `tsconfig*.json` and the source files; `ci-tests`' gains the first two.

### Change G: starting a TypeScript project

1. **`--start typescript`** and `--start services/web=typescript`; "typescript" in the start menu; `swerepo add service web --lang typescript`.
2. **SWERepo writes the files,** since `npm init -y` leaves a test that fails and no TypeScript (checked). Staged in a temporary folder, then moved, as the others are:
   - `package.json`: private, `type: module`, `engines.node >=22.18`, and the scripts `start`, `test`, `lint`, `format:check` and `typecheck`;
   - `tsconfig.json`: strict, `noEmit`, `types: ["node"]`, `erasableSyntaxOnly` (only the syntax Node runs itself) and `allowImportingTsExtensions` (Node needs `./greeting.ts` written out);
   - `biome.json`: spaces, and `.github/swerepo`, `.seamspec` and `tests/seamspec` left out with Biome 2's `files.includes`;
   - `src/index.ts`, `src/greeting.ts` and `tests/greeting.test.ts`.
3. **Then,** still in the temporary folder, `npm install --package-lock-only --save-dev typescript vitest @biomejs/biome @types/node`: it records the versions and writes the lock file, with no `node_modules` to move (checked). After the move, `npm ci` installs them, as `uv sync` does for Python; a failure there is a note with the command to finish.
4. **Why these tools:**
   - **biome** is one tool for lint and format, and works with TypeScript 7. ESLint's TypeScript rules don't yet (checked). An existing project keeps its ESLint and Prettier.
   - **vitest** is what SeamSpec runs, so rules can be written in TypeScript.
   - **No build step:** Node runs the files directly.
5. **npm,** unless the folder is inside a pnpm workspace. There the same step is `pnpm add --save-dev --lockfile-only …`, so npm isn't needed, and `pnpm` is the tool looked for before starting.
6. **Inside a workspace** it joins as a member: nothing to add when a pattern such as `services/*` already covers it; else one line in `package.json`'s `workspaces`. A `pnpm-workspace.yaml` that would need a new line is refused, with the line to add.
   - The member brings no lock file: the one made in the temporary folder isn't moved. The workspace's own is refreshed after the move (`npm install --package-lock-only`, or `pnpm install --lockfile-only`), or CI's install fails (checked).
   - The line goes into either form of `workspaces`, with every other byte kept, and the result is read back as JSON before anything is written.
7. The menu, `--yes`, `--dry-run` and the single "Apply?" work as they do for the other languages (`inv_5f6d4aff`).

### Change H: SeamSpec

1. **`hygiene/ci-tests@4`** also accepts a Node project's test command: `npm test`, `pnpm test`, or the tool directly. Offered through `outgrown`, as `@3` was for Go and Rust; so are `service-boundaries@2` and `privacy@3`.
   - `--if-present` is accepted only with `--workspaces` or `pnpm -r`, and only while a member has a `test` script. On one project's test it would hide a deleted script.
   - With members listed, each other member that has a test needs its own test step, run in its folder. One tested member doesn't stand for the rest.
   - Flags that run nothing are refused: `--version`, `--help`, `vitest list`, `jest --listTests`, `--passWithNoTests`.
2. **SWERepo's own hygiene rules stay pytest,** in a `.venv` at the root, as in a Go or Rust repository.
3. **Rules in TypeScript, new:** where SeamSpec has its vitest runner on, the `seamspec` job also sets up Node and installs the root project, beside the `.venv`. One function writes these steps for `swerepo-ci.yml` and for the separate `seamspec.yml`, which a Node-only repository gets too. This is the first language besides Python whose code a locked rule can import.
4. **Only at the root:** SeamSpec 0.1.3 looks for vitest in the root's `package.json`. In a monorepo of services it doesn't, and SWERepo says so. Per-service rules wait for SeamSpec's own support, as for Go and Rust.
5. A vitest project's normal tests would also pick up `tests/seamspec/*.test.ts`. The starter's `test` script leaves that folder out (`vitest run --exclude 'tests/seamspec/**'`); in vitest's settings instead, it would hide the rules from SeamSpec too. An existing project gets a note.
6. **`[runners.pytest]` is added beside `[runners.vitest]`,** never in its place.

### Change I: smaller items

1. **Commands** in `AGENTS.md` and `CONTRIBUTING.md` are the ones CI runs, from one function, as `stack_runs` does.
2. **`check`** warns when `node` or `pnpm` isn't installed, when a project has no test, when there is no lock file, and when what CI was built from has changed: the manager, Node versions, scripts, or `builds`. It also says when the project's Biome, ESLint or Prettier would touch `.seamspec` or `tests/seamspec`, whose files are locked by their hash, and gives the line to add. A project whose test command passes with no tests (`node --test`, `--passWithNoTests`) and has none is named too.
3. **`.gitignore`** (`security/gitignore@4`): `node_modules/`, `coverage/`, `*.tsbuildinfo`. Not `dist/`, which some projects commit on purpose.
4. **Privacy** (`hygiene/privacy@3` and `swerepo privacy`): the `author`, `contributors` and `maintainers` a `package.json` declares are allowed, as a crate's are, whether written as text or as an object. An `_authToken`, `_auth` or `_password` in any `.npmrc` with a value in it is reported; `${NPM_TOKEN}` isn't, but a real value given as a default (`${NPM_TOKEN:-abc}`) is. `swerepo privacy` counts `*.test.*` and `*.spec.*` files in every JavaScript and TypeScript ending, and `__tests__/`, as tests.
5. **Helm:** a root Node project counts as deployable.
6. **`docs/OBSERVABILITY.md`:** a JavaScript row, its status read from OpenTelemetry's page during the build.
7. **`prepare-pr`:** the "no tests yet?" step names vitest and jest, which fail with no tests, and `node --test`, which passes.
8. **Wording:** "TypeScript isn't supported yet" goes, from the plan, `check`, the README and the spec.
9. **Speed:** the 40 locked rules take 85 to 115 seconds of a 230-second budget. No test of this phase downloads a package: fixtures are files, and the real installs run on GitHub.

### End to end: a shop with three languages

The root has a pnpm workspace of `apps/web` and `packages/common`; beside it, `services/api` (Go) and `services/forecast` (Python).

1. `swerepo init --projects apps/web,services/api,services/forecast --service-docs`
2. `swerepo-ci.yml` (`@8`):
   - `lint-apps-web`: install the workspace at its root, build `packages/common`, then in `apps/web` the project's `lint`, `format:check` and `typecheck` scripts;
   - `test-apps-web`: the same first two steps, then `pnpm test`, on each Node line `engines` allows;
   - `lint` and `test` for the workspace's root: `packages/common`, the member that isn't listed;
   - the Go and Python jobs exactly as in 0.6; `ci-ok` waits for all of them.
3. `dependabot.yml` (`@5`): `github-actions`, `uv` for `/services/forecast`, `gomod` for `/services/api`, `npm` for `/`.
4. A pull request adding `zod` to `apps/web`'s `dependencies` needs an ADR in `apps/web/docs/adr/`. One adding `@shop/common` doesn't.
5. If `apps/admin` is listed later, `import { db } from "../../web/src/db"` in it gets a boundary warning.

### Locked rules this touches

| Rule | How it holds |
|---|---|
| `inv_7bc9c95a` (released templates never change) | `workflow@8`, `dependabot@5`, `gitignore@4`, `ci-tests@4`, `service-boundaries@2` and `privacy@3` are new versions |
| `inv_2c3b6053` (exactly the declared Python versions) | unchanged; Node's matrix follows its principle |
| `inv_197d9002` (never red on day one) | B.4 follows its principle; a new rule can lock it for Node |
| `inv_d60c0b08` (uv the only Python installer) | its pattern lists pip, pipx, poetry, brew and apt; `npm` and `pnpm` don't match |
| `inv_b55c3d80` (`ci-ok` waits for every job) | the job names are unchanged |
| `inv_abcc9759`, `inv_3a2cee7d` (Dependabot waits a week) | the `npm` entry has the cooldown |
| `inv_406a6a60` (services' ADRs and specs) | Node services get the same docs and per-project dependency rule |
| `inv_bba29144` (Go and Rust CI), `inv_15cd3b49` (charts) | the same jobs, copied to `@8` |
| `inv_5f6d4aff` (starting a project) | unchanged; the same steps for one more language |
| `inv_9744d166` (never editing the person's files) | **needs a supersede.** It names the three workspaces `--start` may add a member to (Cargo, uv, `go.work`). The replacement adds npm's `workspaces` and the npm or pnpm lock file, with a test. Proposed in build step 6; the owner approves it before that commit. The `.prettierignore` block is already allowed: one marked block at the end |
| `inv_db08a94a` (the six hygiene rules work as rendered) | holds for the new versions; run on them in steps 4, 5 and 7 |
| `inv_62d51113` (no personal data) | unchanged here: it is this repository's own |

**Rules the build would propose** (the owner approves): Node CI runs the declared versions and never downloads an undeclared tool; a check the project didn't have never blocks on day one; a listed workspace member builds its siblings first.

### Not in this phase

- yarn, bun and Deno; Vue and Svelte type checks without a script; browser tests (Playwright, Cypress).
- Dockerfiles, bundling and publishing to npm.
- Enterprises that allow only GitHub's own actions: this design adds no new third-party action, but the older gap (`setup-uv`, `golangci-lint-action`) stays under Later.
- SeamSpec's jest runner and per-service rules.

### Build order

1. A and B: detection, records, the workflow. 2. C: workspaces. 3. D and E. 4. F. 5. H. 6. G: start, menu, `add service`, and the supersede of `inv_9744d166`. 7. I, the spec, the README, and a trial on a real TypeScript repository on GitHub before Gemini's code review.

### Questions for the reviewer

1. **Scripts first** (B.2): is asking `package.json`'s scripts before the tools right? The risk is a script that checks less than its name says.
2. **Types inside `lint`,** or a `typecheck` job of its own as Python's opt-in has?
3. **A project's own `build`:** should CI run it when the script exists? Proposed: no. Many need settings CI doesn't have (Next.js, for example), but a broken build then goes unnoticed.
4. **pnpm's cache:** none (proposed), or `pnpm/action-setup`, pinned, for the cache it makes possible?
5. **`builds`** (C.5): is computing the order right, or is there a case where `build --if-present` for each sibling isn't enough?
6. **C.6:** is leaving out the root's `turbo` or `nx` script when a member is listed the right trade?
7. **`peerDependencies`** (E.1): an ADR, as proposed, or not?
8. **Does an unsupported manager (yarn, bun) need more** than being named?
9. **What did "Not verified yet" miss,** and can you confirm any of it?
10. **Anything in §20's Phase 14 this design misses?**

### Owner choices

The owner accepted all three proposals on 2026-12-26.

1. **The starter's tools:** vitest and biome with npm **(decided)**, or vitest with ESLint and Prettier? ESLint's TypeScript rules don't support TypeScript 7 yet, so that choice means starting on TypeScript 6.
2. **Type errors in an existing project without a type-check script:** a warning at first **(decided)**, or required from day one?
3. **yarn and bun:** named but not supported in 0.7 **(decided)**.

---

## Reviewer findings (design round 1)

### What was checked and what wasn't

- **Read in the repository:** `CODE_REVIEW.md`, `docs/adr/ADR-20261226-1e88-typescript-and-javascript-projects-npm-and-pnpm-their-own.md`, `SWEREPO-SPEC.md` (especially §6, §10, §11, §13, §15 and §20), `docs/reviews/phase-12.md`, `swerepo/detect.py`, `swerepo/ci.py`, `swerepo/start.py`, `swerepo/prrules.py`, `swerepo/boundaries.py`, `swerepo/init.py`, `swerepo/seamspec_component.py`, `swerepo/check.py`, `swerepo/github.py`, `swerepo/rebuild.py`, `swerepo/deploy.py`, `swerepo/privacy.py`, `swerepo/commands.py`, the workflow and hygiene templates under `swerepo/templates/`, and all 40 `LOCKED` SeamSpec invariants under `.seamspec/invariants/` (with full test reads of `inv_9744d166`, `inv_db08a94a`, `inv_7bc9c95a`, `inv_d60c0b08` and `inv_5f6d4aff`).
- **Run locally in throwaway folders outside the repository** (Node `26.10.0`, npm `11.19.1`, offline with local `npm pack` tarballs, cleaned up afterwards):
  1. `cd apps/web && npm ci` in an npm workspace where `apps/web` depends on `packages/common` and `packages/common`'s `build` script invokes both a tool in `packages/common`'s `devDependencies` and a tool in the workspace root's `devDependencies` (`P14-D01`);
  2. `npm run build -w packages/common`, `-w @shop/common`, and `-w ../../packages/common` when the working directory is `apps/web` (`P14-D01`);
  3. `cd apps/web && npm ci --include-workspace-root` followed by `npm run build -w @shop/common` (`P14-D01`);
  4. `npm`'s own `npm-package-arg` and `npm-pick-manifest` parsing on `pnpm@10.6.0`, `pnpm@10.6.0+sha512.abcdef1234`, and `pnpm@^10.6.0` (`P14-D05`);
  5. Node `26.10.0` native ESM type stripping (`"type": "module"`) on relative TypeScript imports `./greeting.ts` (exit `0`) versus `./greeting.js` and `./greeting` (both exit `1`, `ERR_MODULE_NOT_FOUND`; `P14-D02`).
- **Checked from official documentation only** (`pnpm`, `biome`, `jest` and `tsc` are not installed on this machine):
  - `pnpm` 10+: `packageManager` `+sha512` suffixes, `manage-package-manager-versions` (enabled by default), `strict-dep-builds` / `onlyBuiltDependencies` / `allowBuilds` default exit status in CI, and `--filter` versus `--dir`;
  - Biome 2.x: `biome lint` without `biome.json`, exit status on warnings (`0` unless `--error-on-warnings`), default target when given no positional path (`.`), and Biome 2.0's removal of `files.ignore` in favour of negated patterns in `files.includes`;
  - Jest: `jest --ci` exit status when no tests match (`1` unless `--passWithNoTests`);
  - TypeScript: `tsc -b --noEmit` support for project references (TypeScript 5.6+, 6.x and 7.x), `erasableSyntaxOnly`, and `allowImportingTsExtensions`;
  - GitHub `actions/setup-node` (`cache-dependency-path` and `node-version-file` path resolution) and Dependabot `package-ecosystem: "npm"` support for `pnpm-lock.yaml`, `pnpm-workspace.yaml` and `catalog:`;
  - OpenTelemetry JavaScript signal status (`opentelemetry.io/docs/languages/js/`): Traces `stable`, Metrics `stable`, Logs `development`.

### Strengths

1. **Right hierarchy for Node CI checks (`Change B.2`–`B.4`).** Asking `package.json` scripts before falling back to declared tools, refusing mutating `--fix` / `--write` scripts, running tools only through `npx --no-install` / `pnpm exec`, and keeping unconfigured type checks and unlinted codebases non-blocking on day one match how real TypeScript repositories work while preserving `inv_197d9002`'s principle.
2. **Workspaces modeled as one project until a member is listed (`Change C.1`, `C.6`).** Matching Cargo's workspace model avoids generating dozens of jobs for internal helper packages while still giving listed services independent `lint-<job>` and `test-<job>` gates under `ci-ok` (`inv_b55c3d80`).
3. **Zero new Python dependencies and zero new third-party GitHub Actions (`What stays true` #4, `Change B.6`).** Keeping SWERepo stdlib-only for JSONC / `pnpm-workspace.yaml` and installing `pnpm` without `pnpm/action-setup` or removed Corepack keeps the supply-chain surface tight.
4. **Backwards compatibility for non-Node repositories (`What stays true` #5, `inv_7bc9c95a`).** Gating `ci/workflow@8`, `github/dependabot@5`, and `security/gitignore@4` on the presence of a Node project ensures Python, Go, Rust, and Helm-enabled repositories keep rendering their released templates byte for byte.
5. **First non-Python language with direct SeamSpec test imports (`Change G.4`, `Change H.3`).** Choosing `vitest` for the TypeScript starter aligns directly with SeamSpec `0.1.3`'s vitest runner.

### Findings

#### P14-D01 · blocker · A listed workspace member running `npm ci` and sibling `builds` from its subfolder omits workspace-root `devDependencies`, breaks `-w <folder>`, and mispoints `setup-node`'s cache

- **Where:** Change C.4–C.5 (`CODE_REVIEW.md:127-128`), Change B.7 (`CODE_REVIEW.md:117`), End-to-end example step 2 (`CODE_REVIEW.md:213-215`), compared with Cargo's `Project.workdir` in `swerepo/ci.py:1303-1305` and `swerepo/ci.py:1597`.
- **What goes wrong:**
  1. **Missing workspace-root `devDependencies`:** Change C.4 runs a listed member's jobs in its subfolder (`working-directory: apps/web`) with `npm ci`. Tested locally with Node `26.10.0` and npm `11.19.1`: `cd apps/web && npm ci` implicitly scopes npm to `-w @shop/web` **without `--include-workspace-root`**, so nothing in the workspace root's `devDependencies` is installed into `node_modules/.bin`. In most npm/pnpm TypeScript monorepos, shared build, lint, and test tools (`typescript`, `tsup`, `biome`, `eslint`, `vitest`) are declared in the workspace root's `devDependencies` rather than duplicated in every member. In our local reproduction, `packages/common`'s `build` script calling a root `devDependencies` binary failed with **exit status 127 (`command not found`)** after `cd apps/web && npm ci`, and **passed (`exit 0`)** once `--include-workspace-root` was added.
  2. **Broken `-w <folder>` / `pnpm --dir <folder>` from a member subfolder:** Tested locally from `apps/web`: `npm run build -w packages/common --if-present` **exited `1`** (`npm error --workspace=packages/common`) because npm resolves a path passed to `-w` relative to the current working directory (`apps/web/packages/common`), not the workspace root. `pnpm --dir packages/common` likewise resolves relative to the current working directory, and `-w <package-name>` / `pnpm --filter <package-name>` cannot address an unnamed workspace member.
  3. **`actions/setup-node` `cache-dependency-path`:** `actions/setup-node` ignores `defaults.run.working-directory` and looks for `package-lock.json` at the repository root by default. A standalone project in `services/web` needs `cache-dependency-path: services/web/package-lock.json`, and a listed member of a workspace at `frontend` (or `.`) needs `frontend/package-lock.json` (or `package-lock.json`), just as `ci._go_jobs` (`swerepo/ci.py:1597`) and `ci._uv_locked` (`swerepo/ci.py:216`) resolve lock paths.
  4. **Workspace `devDependencies` and cycles in `builds`:** A listed service's `lint` and `test` jobs also import workspace packages declared in its **`devDependencies`** (such as `@shop/test-utils` or a local `@shop/eslint-config` with a `build` script), and JS monorepos occasionally have `devDependencies` cycles between internal packages. A naive recursive walk without cycle breaking will loop or crash.
- **Proposed fix:**
  - Run a listed workspace member's jobs from its **workspace root** (`Project.workdir = project.workspace or project.folder`, matching Cargo in `swerepo/ci.py:1303-1305` and local `AGENTS.md` `(cd <workdir> && ...)` commands in `swerepo/init.py:751-754`): install with `npm ci -w <member> --include-workspace-root` (or `pnpm install --frozen-lockfile --filter ./<member>... --filter .`), build each sibling in `builds` with `npm run build -w <sib> --if-present` / `pnpm --dir <sib> run --if-present build`, and run `<member>`'s checks with `-w <member>` / `pnpm --dir <member>` (or `working-directory: <member>` per step after install and sibling builds). If you keep job-level `working-directory: <member>` instead, `npm ci` must pass `--include-workspace-root` and sibling `-w` / `--dir` paths must be computed relative to `<member>`.
  - Point `setup-node`'s `cache-dependency-path` at the project's or its workspace's lock file (`package-lock.json` or `npm-shrinkwrap.json`), and omit `cache: 'npm'` when `locked` is false.
  - Seed `builds` from the listed member's direct workspace `dependencies`, `devDependencies`, `optionalDependencies`, and `peerDependencies`, then transitively follow each sibling's `dependencies`, `optionalDependencies`, and `peerDependencies` in topological order, breaking any cycle deterministically.
- **Developer response:** **Fix,** by a simpler route for the install. I reproduced the first two: with `npm ci` in `apps/web` the root's tools are missing and the sibling's build exits 127, and `-w packages/common` fails from there. My check had only covered a project whose tools were its own. Now the jobs install and build at the workspace's root, and the member's own checks run in its folder (C.4).
  - **The whole workspace is installed,** not `-w <member> --include-workspace-root`. That works too (I tried it), but the plain form is what the developers run, needs no selector for pnpm that neither of us could verify, and costs only time. If the GitHub trial shows it is slow, it can narrow later.
  - Because the checks run in the member's folder, its test command is plain `npm test`, which also removes most of D03's `--if-present` cases.
  - **`builds`: one change to your list.** You follow a sibling's `devDependencies` only at the first step. A sibling's own build can need them (a shared build plugin, say), so all four lists count at every step, and cycles are broken by folder order.
  - `cache-dependency-path` is named, and there is no cache without a lock file (B.7).

#### P14-D02 · blocker · Starting a TypeScript project (`Change G.2`–`G.6`) copies `node_modules/` out of staging, breaks workspace lockfiles, needs Biome 2 / Node ESM starter settings, and requires superseding `inv_9744d166`

- **Where:** Change G.2–G.6 (`CODE_REVIEW.md:161-175`), Locked rules table (`CODE_REVIEW.md:235`), `swerepo/start.py:394-431, 544-621`, `.seamspec/invariants/inv_9744d166.json`, and `.seamspec/tests/test_inv_9744d166.py`.
- **What goes wrong:**
  1. **`_staged_files` copies `node_modules/` (without `.bin` symlinks) into the repository:** Change G.2–G.3 stages the starter in a temporary folder, runs `npm install --save-dev typescript vitest @biomejs/biome @types/node`, and moves the staged files in as the other stacks do. In `swerepo/start.py:567-568, 604-608`, `_staged_files` walks `staging.rglob("*")` for regular non-symlink files and copies every one into the repository. Unlike `uv add --no-sync` or `cargo generate-lockfile`, `npm install` creates `node_modules/` with thousands of files and `.bin/` symlinks: `_start` would drop the `.bin/` symlinks, copy thousands of `node_modules/` files into the repository, and return all of them in `Started.files`.
  2. **Starting inside an npm or pnpm workspace (`Change G.5`–`G.6`):** Running `npm install` in `staging` creates a member-level `package-lock.json` (which conflicts with the workspace's single lock file) and leaves the workspace root's `package-lock.json` or `pnpm-lock.yaml` out of date, so CI's `npm ci` / `pnpm install --frozen-lockfile` fails on the first push. Inside a pnpm workspace (`Change G.5`), `starter_tool` must check `pnpm` rather than `npm`.
  3. **Starter config on Biome 2.x and Node 26 ESM (`Change G.2`, `Change H.5`):**
     - **Biome 2.0 removed `files.ignore`:** `@biomejs/biome` `2.6.12` uses `files.includes` with negated patterns (for example `["**", "!!.seamspec", "!!tests/seamspec"]`); writing Biome 1.x's `files.ignore` fails Biome 2.x config validation on day one.
     - **Node native ESM relative imports:** Tested locally on Node `26.10.0` with `"type": "module"`: `node src/index.ts` succeeds when `src/index.ts` writes `import { greeting } from "./greeting.ts"` (`exit 0`), and fails on `"./greeting.js"` and `"./greeting"` (`exit 1`, `ERR_MODULE_NOT_FOUND`). For `tsc --noEmit` to accept `./greeting.ts`, the starter's `tsconfig.json` must set `"allowImportingTsExtensions": true` alongside `"noEmit": true` and `"erasableSyntaxOnly": true`.
     - **Excluding `tests/seamspec` from vitest (`Change H.5`):** Since Change G.2 writes six files (no `vitest.config.ts`), `"scripts.test"` in `package.json` needs `vitest run --exclude 'tests/seamspec/**'` (or a `vitest` config file) so normal `npm test` actually skips `tests/seamspec/*.test.ts` as H.5 promises.
  4. **Locked rule `inv_9744d166` must be superseded:** The table at `CODE_REVIEW.md:235` implies `inv_9744d166` holds unchanged, but `.seamspec/invariants/inv_9744d166.json` exhaustively enumerates the pre-existing files `init` may edit: marked end blocks, one `.seamspec` entry in ruff settings, and `--start` inside *"a Cargo workspace, a uv workspace or a `go.work` that existed before the run"* (plus updating Cargo's or uv's lock). Editing an existing `package.json`'s `"workspaces"` array and updating a root `package-lock.json` or `pnpm-lock.yaml` is outside `inv_9744d166`'s locked assertion and requires `request_supersede` in the build. Also note that JSON forbids trailing commas (unlike TOML in `start.insert_member`, `swerepo/start.py:423`) and npm allows `"workspaces": {"packages": [...]}`.
- **Proposed fix:**
  - For a standalone start, run `npm install --package-lock-only --save-dev typescript vitest @biomejs/biome @types/node` in `staging` (writing `package.json` and `package-lock.json` with no `node_modules/`), then run `npm ci` in `start._settle` after moving the files in (mirroring Python's `uv add --no-sync` + `uv sync --locked` in `swerepo/start.py:550, 616`).
  - When joining an existing npm or pnpm workspace, stage no member lock file (or unlink it before moving, as Python unlinks `uv.lock` in `swerepo/start.py:554`), insert the member into `package.json` `"workspaces"` with a JSON-verified byte-preserving helper (no trailing commas; array or `{"packages": [...]}`), and settle the workspace lock at `join.folder` (`npm install --package-lock-only` or `pnpm install --lockfile-only`).
  - Write Biome 2's `files.includes` negation syntax, set `"allowImportingTsExtensions": true` and `"erasableSyntaxOnly": true` in `tsconfig.json`, pass `--exclude 'tests/seamspec/**'` in `"scripts.test"`, and plan a supersede of `inv_9744d166` to include npm workspace `package.json` / `package-lock.json` (and `pnpm-lock.yaml` when already covered by `pnpm-workspace.yaml`).
- **Developer response:** **Fix,** all four. `--package-lock-only` does what you say: the lock file, no `node_modules`, and `npm ci` then works. A workspace whose lock file isn't refreshed fails `npm ci` (both tried). G.2, G.3 and G.6 are rewritten.
  - `inv_9744d166`: you are right that its text names the three workspaces, so my table was wrong. A supersede is planned for step 6.
  - `--exclude` goes in the `test` script and not in vitest's settings, where it would also hide the rules from SeamSpec.

#### P14-D03 · blocker · `package.json` projects with no usable test runner, `hygiene/ci-tests@4`'s treatment of `--if-present`, and tooling-only root `package.json` files in polyglot monorepos

- **Where:** Change A.2–A.3 (`CODE_REVIEW.md:78-79`), Change B.2 (`CODE_REVIEW.md:100-105`), Change C.3 & C.6 (`CODE_REVIEW.md:126, 129`), Change H.1 (`CODE_REVIEW.md:179`), Change I.5 (`CODE_REVIEW.md:193`), `swerepo/templates/seamspec/hygiene-ci-tests/3.py:38-47, 175-189, 256-289`, `swerepo/ci.py:1417`, `swerepo/deploy.py:62-67`, and `tests/test_phase13_hygiene.py:68`.
- **What goes wrong:**
  1. **Neither column matches for `tests` in Change B.2:** When a `package.json` has no `test` script (or only `npm init -y`'s `"Error: no test specified"` placeholder) and depends on neither `vitest` nor `jest` (for instance Mocha, Ava, `node --test` not wired to `"test"`, or a fresh `{}` `package.json`), Change B.2 does not say what `test` / `test-<job>` runs. Emitting a test job with no runner breaks `hygiene/ci-tests@4` and makes `ci-ok` falsely green; emitting `npm run test --if-present` on a single project would also pass with zero tests run.
  2. **`--if-present` and workspace roots in `hygiene/ci-tests@4`:** Change C.3 and C.6 legitimately use `--if-present` for workspace fan-out (`npm run test --workspaces --if-present`, `npm run test -w <member> --if-present`, `pnpm -r run --if-present test`, `pnpm --dir <member> run --if-present test`). If `hygiene/ci-tests@4` accepts `--if-present` on an ordinary `npm run test --if-present` / `pnpm run --if-present test` command, an agent can weaken CI on any Node project by adding `--if-present` and deleting `"scripts.test"`. Conversely, if `hygiene/ci-tests@4` rejects `--if-present` everywhere, it fails on SWERepo's own workspace root jobs! In addition, `_root_project` in both `hygiene/ci-tests@4` (`swerepo/templates/seamspec/hygiene-ci-tests/3.py:256-269`) and `hygiene/service-boundaries@2` (`swerepo/templates/seamspec/hygiene-service-boundaries/1.py:438-451`) must return `None` when a root npm or pnpm workspace has all its members listed (`Change C.6`), or both hygiene rules will fail expecting a root project / root `test` job that CI intentionally omitted (`test_inv_db08a94a.py`).
  3. **Tooling-only root `package.json` in a polyglot monorepo:** Go, Rust, and Python monorepos with services under `services/*` often keep a root `package.json` solely for Prettier, Husky, or Commitlint (`{"devDependencies": {"prettier": "...", "husky": "..."}}`, no `workspaces`, no `test`/`start`/`build` scripts, no `main`/`bin`/`exports`, and no root JS/TS source — cf. `tests/test_phase13_hygiene.py:68`, where `{"package.json": "{}\n"}` beside Cargo services expects `deploy.root_is_project(...) is False`). Under Change A.2 ("a folder with a `package.json`"), that root `package.json` becomes a root Node project (`inputs.root = True`): it adds failing/empty root `lint`, `test`, and `test-macos` jobs, **drops** per-service `test-macos-<project>` jobs (`swerepo/ci.py:1417`), and makes the root deployable in Helm (`swerepo/deploy.py:62`).
- **Proposed fix:**
  - When a Node project has no usable `test` script and neither `vitest` nor `jest` in its installed dependencies, still write `npm test` (or `pnpm test`) in its test job — just as a Python project with no tests still runs `uv run pytest` and fails until a real test is added (`SWEREPO-SPEC.md` §6.2) — and emit the plan / `check` note that `npm test` will fail until `"scripts.test"` runs a real test.
  - At the repository root when subfolders hold projects (or like `[tool.ruff]`-only `pyproject.toml` in `tests/test_phase13_hygiene.py:67`), do **not** treat a root `package.json` as a root Node project when it has no workspace (`workspaces` / `pnpm-workspace.yaml`), no `test`/`start`/`build` script, no `main`/`bin`/`exports`, no `vitest`/`jest` dependency, and no JS/TS files at the root outside `NON_PROJECT_DIRS` and other projects; note in the plan that the root `package.json` holds repository tooling only.
  - In `hygiene/ci-tests@4`, allow `--if-present` **only** alongside workspace selectors (`--workspaces`, `--ws`, `-w <member>`, `--workspace=<member>`, `pnpm -r`, `pnpm --recursive`, `pnpm --filter`, `pnpm --dir`, `pnpm -C`), reject `--if-present` on single-project `npm test` / `npm run test` / `pnpm test`, reject masking flags (`--version`, `--help`, `-h`, `vitest list`, `vitest --watch`, `jest --listTests`), and share the exact workspace-all-members-listed check across `ci.py`, `deploy.py`, `hygiene/ci-tests@4`, and `hygiene/service-boundaries@2`.
- **Developer response:** **Fix.** All three gaps are real.
  - With no runner the job runs `npm test` and fails, as Python's does, and the plan says so first (B.2).
  - `--if-present` counts only with a whole-workspace selector. I went one step further than your list: it also needs a member with a `test` script, else the root's job passes having tested nothing (C.3, H.1). `-w` and `--dir` aren't on the list, since no job SWERepo writes needs them any more.
  - A root `package.json` that only holds tools isn't a project (A.2). Two differences from your wording: it applies whether or not there are other projects, since a documentation repository with only prettier shouldn't get a failing test job either; and configuration files don't count as source, or `commitlint.config.js` would make a project of it.

#### P14-D04 · should-fix · Service boundaries (`Change F`): `Repository.owner` drops unlisted root-workspace members, unlisted workspace packages clash with the end-to-end example, and naive comment stripping breaks `tsconfig.json` `paths`

- **Where:** Change F.1–F.3 (`CODE_REVIEW.md:147-157`), End-to-end example (`CODE_REVIEW.md:208-226`), `swerepo/boundaries.py:21, 60-73, 281-283`, and `swerepo/templates/seamspec/hygiene-service-boundaries/1.py:38, 73-86`.
- **What goes wrong:**
  1. **`Repository.owner` returns `None` for unlisted members of a root workspace:** `MANIFESTS` in `swerepo/boundaries.py:21` already includes `"package.json"`. When `"."` is a workspace root in `self.projects` and `packages/common` is an unlisted member, `self.owner("packages/common/src/index.ts")` checks `between = ("packages", "packages/common", ...)`, finds `packages/common/package.json` in `MANIFESTS`, and returns `None` instead of `"."` (`swerepo/boundaries.py:70-72`). Outgoing imports from `packages/common` into a listed service (`apps/web` or `services/api`) are then silently ignored.
  2. **The end-to-end example triggers a false boundary crossing if `packages/common` is owned by `"."`:** In `CODE_REVIEW.md:208-226`, the root pnpm workspace has `apps/web` (listed via `--projects apps/web,services/api,services/forecast`, without `--shared`) and `packages/common` (unlisted, covered by the root's jobs). Because `"."` has jobs of its own for `packages/common`, `projects` is `[".", "apps/web", "services/api", "services/forecast"]` and `shared` is `[]`. If `packages/common` maps to `"."`, `apps/web` depending on `@shop/common` (`workspace:*`) reports **`apps/web uses the root's project (apps/web/package.json)`**, and `hygiene/service-boundaries@2` fails on the design's own end-to-end setup!
  3. **Comment stripping in `tsconfig.json` (`Change F.2`):** Standard `tsconfig.json` `paths` mappings contain `/*` inside JSON string literals — for example `"@orders/*": ["../orders/src/*"]` — and often contain trailing commas. A non-string-aware `/*...*/` regex matches from the `/*` inside `"@orders/*"` across to the `*/` inside `"../orders/src/*"`, corrupting the JSON. In addition, `compilerOptions.paths` targets resolve relative to `compilerOptions.baseUrl` when set (else the `tsconfig.json` folder), and `extends` (string or array of strings in TS 5+) can also reach into another service's folder.
- **Proposed fix:**
  - Teach `Repository` about workspace membership (Cargo, uv, npm, pnpm): an unlisted member `M` of workspace `W` belongs to `W` for **outgoing** checks (so `packages/common` importing `apps/web` or `services/api` is reported), while a listed member of `W` using an **unlisted** member of **its own workspace `W`** is allowed (unless that unlisted member transitively reaches another non-shared project). Using another **listed** member (`apps/admin` importing `apps/web`, as in step 5 of the end-to-end example) still reports a boundary crossing unless the target is in `[projects] shared`.
  - Strip JSONC comments and trailing commas with a single-pass token regex that matches double-quoted strings first (`r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/'`), resolve `compilerOptions.paths` through `compilerOptions.baseUrl` when present, check `extends` as well as `paths` and `references`, and tokenize JS/TS source imports so comments and ordinary strings don't false-match (skipping `node_modules/`, `dist/`, `build/` and `coverage/`).
- **Developer response:** **Fix, except the check through other packages.**
  - 1 holds in the code (`boundaries.py:70-72`), and for Cargo and uv too, so the new reading covers all three (F).
  - 2 doesn't happen today, because the member belongs to no project; it would have, with a simple fix to 1. The two directions are now separate: what the member imports is checked, using it is allowed.
  - 3 is right, and my "removes them first" would have broken on `"@orders/*"`. Strings are read first; `baseUrl` and `extends` are read.
  - **Push back on "unless that unlisted member transitively reaches another project":** that case is already reported once, at the member's own import, where it can be fixed. Reporting it again at every service that uses the member points at the wrong file.

#### P14-D05 · should-fix · Runtime `pnpm@<version>` bootstrap (`Change B.6`) reads untrusted `package.json` on pull requests and must handle `+sha512`, `devEngines` shapes, and runner global prefixes

- **Where:** `What stays true` #3 (`CODE_REVIEW.md:32`), `Read` table (`CODE_REVIEW.md:57`), `Not verified yet` (`CODE_REVIEW.md:67`), Change A.4 (`CODE_REVIEW.md:80-83`), and Change B.6 (`CODE_REVIEW.md:116`).
- **What goes wrong:**
  1. **Untrusted `packageManager` value at job runtime:** Change B.6 reads the pnpm version from `packageManager` *"when the job runs so it can't go stale"* and passes it to `npm install --global pnpm@<version>`. On `pull_request`, `package.json` comes from the PR head: an unvalidated `packageManager` such as `"pnpm@https://..."`, `"pnpm@file:./payload.tgz"`, or shell metacharacters would let a PR execute arbitrary code during the pnpm bootstrap step, violating principle 3.
  2. **`+sha512` suffixes and `devEngines.packageManager` ranges/arrays:** Corepack and pnpm 10+ commonly write `"packageManager": "pnpm@10.6.0+sha512.7f9a..."`, and `devEngines.packageManager` can be either an object or an array of objects whose `version` field is optional or a SemVer range (`">=10.0.0 <11.0.0"`). (Verified locally with npm `11.19.1`'s `npm-pick-manifest` that npm resolves `10.6.0+sha512...` to `10.6.0`, but stripping `+.*` and matching strict SemVer is still simpler and safer.)
  3. **Global install permissions and pnpm self-switching:** Running `npm install --global` before `actions/setup-node` writes to the system Node prefix, which can fail with `EACCES` on self-hosted runners; running `actions/setup-node` first (or installing with `--prefix "$RUNNER_TEMP/pnpm"` and appending `$RUNNER_TEMP/pnpm/bin` to `$GITHUB_PATH`) is always writable. With pnpm 10+'s `manage-package-manager-versions` (on by default), once the exact SemVer from `packageManager` is installed, pnpm will not re-download or switch versions; pass `--no-audit --no-fund --ignore-scripts` to the bootstrap `npm install` itself.
  4. **Correction to `Read` line 57 on pnpm install scripts:** In pnpm 10+, unapproved dependency lifecycle scripts are **skipped with a warning (`exit 0`)** by default unless `strict-dep-builds: true` is configured, rather than failing `pnpm install` outright. Native addons like `better-sqlite3` (`Change B.8`) will only fail later at `pnpm test` if the project hasn't allowlisted them in `onlyBuiltDependencies` / `allowBuilds` — which still respects Change B.8 (*"follow the project's own settings"*), as long as no SWERepo check assumes `pnpm install` itself exits non-zero.
- **Proposed fix:**
  - Run `actions/setup-node` first, then read `packageManager` (project's `package.json`, else workspace's `package.json`) with `node -e`, strip any `+.*` integrity suffix, accept the version **only** if it matches `^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$` (falling back to SWERepo's pinned `PNPM_PIN` when absent, an array/range in `devEngines.packageManager`, or invalid), and install with `npm install --global --no-audit --no-fund --ignore-scripts "pnpm@$version"` (or `--prefix "$RUNNER_TEMP/pnpm"`).
- **Developer response:** **Fix in part.** `setup-node` first, the `+sha512` ending removed, and the value checked (B.6).
  - **The danger is smaller than described.** A pull request that can change `packageManager` can also change the scripts and dependencies the same job runs, and that job has no secrets and a read-only token. I check the value because principle 3 says so and because a bad value should give a clear error.
  - **A range is passed on, not replaced by our pin.** npm reads `^10.6.0` itself. Falling back to a pinned 12 would break a project that asks for `>=10 <11`.
  - **Push back on `--ignore-scripts`:** pnpm 12's npm package has an install script that puts its native program in place. Without it, by its own comments, pnpm keeps placeholders that reach it through Node; whether that works everywhere I couldn't confirm. This is pnpm's own package, at a checked version.
  - **Push back on 4:** you describe pnpm 10. pnpm 11.0 made `strictDepBuilds` true by default, and its documentation says the install then exits non-zero. The current version is 12. The row now says both.

#### P14-D06 · should-fix · Day-one CI and local-agent hazards in `Change B.2`–`B.4` (`tsc -b` emitting files, unconfigured `biome format` / `biome lint`, empty changed-file diffs, and watch-mode `test` scripts)

- **Where:** Change B.2–B.4 (`CODE_REVIEW.md:99-114`), Change I.1 (`CODE_REVIEW.md:189`), and `swerepo/templates/ci/lint-gradual/7.yml:31-38`.
- **What goes wrong:**
  1. **`tsc -b` writes output files without `--noEmit`:** In Change B.2's `types` row, plain `tsc -b` emits `.js`, `.d.ts`, and `.tsbuildinfo` files into the working tree unless every referenced `tsconfig.json` sets `noEmit`, which can fail a later `eslint .` or `prettier --check .` step in the same `lint` job. TypeScript 5.6+, 6.x, and 7.x support `tsc -b --noEmit`.
  2. **Tool-fallback `biome format` and `biome lint` without a `biome.json`:** Change B.2 notes *"(only with its own configuration file)"* next to `prettier --check .`. That guard must apply to **`biome format` and `biome lint` as well** (requiring `biome.json` or `biome.jsonc`, and skipping `tool:biome-format` when `script:lint` already runs `biome check`). Otherwise a project that has `@biomejs/biome` in `devDependencies` without a `biome.json` runs `biome format` with Biome's default **tab** indentation and turns red on day one. Also exclude Prettier's short `-w` flag and Biome 1.x's `--apply` / `--apply-unsafe` alongside `--fix` and `--write`.
  3. **Empty changed-file diff in gradual `biome lint` (`Change B.4`):** In Biome 2.x, invoking `biome lint` with **no positional path arguments** lints the **entire current working directory**! On Linux (`ubuntu-latest`), GNU `xargs` without `-r` executes the command once with no arguments when stdin is empty, which would lint the whole unlinted repository on a docs-only PR.
  4. **Watch-mode `"test": "vitest"` in `AGENTS.md` (`Change I.1`):** Many Vite/Vitest projects set `"scripts": {"test": "vitest"}` (without `run`) or `"react-scripts test"`. GitHub Actions exports `CI=true` so Vitest runs once and exits, whereas a developer or coding agent running `npm test` locally from `AGENTS.md` without `CI=true` enters interactive watch mode and hangs.
- **Proposed fix:**
  - Use `tsc -b --noEmit` for project references, run the type-check step **last** in `lint`, and skip plain `tsc` fallback for `astro` projects (which need `astro check`) alongside `vue` and `svelte` (`Change B.3`).
  - Require `biome.json` / `biome.jsonc` before selecting `tool:biome-lint` or `tool:biome-format`, skip `tool:biome-format` when the chosen `lint` script already runs `biome check`, and reject `-w` (on prettier) and `--apply` / `--apply-unsafe` as mutating flags.
  - Guard gradual `biome lint` with `if [ ! -s "$RUNNER_TEMP/changed" ]; then exit 0; fi` and `xargs -0 -r ... -- < "$RUNNER_TEMP/changed"`, excluding `.seamspec/` and `tests/seamspec/` from the changed-file list (as `swerepo/templates/ci/lint-gradual/7.yml:31-38` does for Python).
  - When `"scripts.test"` invokes `vitest` without `run`/`--run` (or `react-scripts test`), write `CI=true npm test` / `CI=true pnpm test` for local `AGENTS.md` / `verify` commands (while CI keeps plain `npm test` / `pnpm test` so `hygiene/ci-tests@4` stays simple).
- **Developer response:** **Fix 1 to 3, push back on 4.**
  - 1: `tsc -b --noEmit` works on 5.9.3, and it matters more than you say: with references, plain `tsc --noEmit` passes on a broken project. I found nothing about it in TypeScript's documentation, so TypeScript 7 stays on the list to check.
  - 2 and 3: done. `-w` counts only after `prettier`, since after `npm run` it names a workspace.
  - **4:** I tried it. `vitest` with no terminal and `CI` unset runs once and ends, so an agent doesn't hang. A person at a terminal gets the watch mode their team chose. `CI=true npm test` also fails in Windows' own shell. The commands stay as the project has them.

#### P14-D07 · should-fix · SeamSpec vitest support (`Change H.2`–`H.5`) must also cover `seamspec.yml`, preserve `[runners.vitest]` when `[runners.pytest]` is missing, and check Node formatters/linters in `ci.seamspec-excluded`

- **Where:** Change H.2–H.5 (`CODE_REVIEW.md:181-186`), `swerepo/ci.py:1697-1725`, `swerepo/init.py:3538-3565`, `swerepo/seamspec_component.py:293-325, 380-413`, and `swerepo/check.py:1069-1105`.
- **What goes wrong:**
  1. **`.github/workflows/seamspec.yml` refuses Node-only repositories and needs Node setup too:** `init._seamspec_workflow` (`swerepo/init.py:3541-3545`, written in SeamSpec `strict` mode or when `--no-ci` is used) currently checks only `("python", "go", "rust")` and `("go.mod", "Cargo.toml")`, so it refuses to write `seamspec.yml` in a pure Node repository. And because `seamspec/workflow@3` renders `@@seamspec_install@@` directly (`swerepo/templates/seamspec/workflow/3.yml:30`), `ci.seamspec_install` (`swerepo/ci.py:1697-1725`) must emit **both** the root `.venv` with `pytest`/`pytest-xdist` (for SWERepo's pytest hygiene rules, `Change H.2`) **and** `actions/setup-node` + root Node install when `[runners.vitest]` is configured (`Change H.3`), for `guard=True` (`swerepo-ci.yml`) and `guard=False` (`seamspec.yml`) alike.
  2. **`runner_left_out` on a TypeScript root (`swerepo/seamspec_component.py:409`):** When `seamspec init` runs in a root TypeScript + Vitest repository with no `pyproject.toml`, SeamSpec `0.1.3` writes `[runners.vitest]` into `.seamspec/config.toml` and omits `[runners.pytest]`. `runner_left_out` returns `True`, which is right for postponing pytest hygiene proposals until `[runners.pytest]` is added, provided `runner_steps` tells the person to add `[runners.pytest]` **beside** `[runners.vitest]` without overwriting it. Also update `seamspec_component.outgrown` (`swerepo/seamspec_component.py:293-325`) to offer `ci-tests@4`, `service-boundaries@2`, and `privacy@3` (when a tracked `package.json` declares people emails and `privacy@1` or `@2` is locked).
  3. **`check._seamspec_excluded` (`swerepo/check.py:1069-1105`):** `_covers_python` (`swerepo/check.py:1100-1105`) returns `True` on a pure Node repository (`not any(p.kind in ("go", "rust") ...)`), causing `check` to report `? no linter found to check for .seamspec`. Worse, unlike `gofmt` and `rustfmt`, Prettier formats `.seamspec/invariants/*.json` and `tests/seamspec/*.test.ts`, and Biome and ESLint lint/format `tests/seamspec/*.test.ts` (breaking SeamSpec's locked test hashes if run with `--write` / `--fix`).
- **Proposed fix:**
  - Include Node projects in `init._seamspec_workflow`'s `below` / `rootless` checks, and add the conditional Node setup + install steps inside `ci.seamspec_install` when `.seamspec/config.toml` configures `[runners.vitest]`.
  - Update `seamspec_component.outgrown` for `ci-tests@4`, `service-boundaries@2`, and `privacy@3`, and verify `runner_steps` preserves `[runners.vitest]`.
  - In `check._seamspec_excluded`, fix `_covers_python` for Node repositories and inspect root Biome (`biome.json`/`biome.jsonc`), ESLint (`eslint.config.*`/`.eslintrc*`), and Prettier (`.prettierignore`) configurations so `check` reports `~` with the exclusion to add whenever a configured Node tool would touch `.seamspec/` or (when vitest rules exist) `tests/seamspec/`.
- **Developer response:** **Fix,** all three (H.1, H.3, H.6, I.2). `init.py:3541-3545` and `check.py:1159` read as you say.
  - Your third point led to a larger one that neither of us had: `prettier --check .` also fails on **six files SWERepo itself writes** (`AGENTS.md`, `swerepo-ci.yml` and others; tried with 3.8.1). SWERepo's own setup pull request would have turned such a project red. B.4 now adds a block to `.prettierignore`.

#### P14-D08 · should-fix · Dependabot bogus `pip` fallback on Node roots, `pnpm-workspace.yaml` sibling keys and `!` exclusions, `workflow_version` with Helm charts, and merge-base workspace resolution in `prrules.py`

- **Where:** Change C.2 (`CODE_REVIEW.md:125`), Change D.1 (`CODE_REVIEW.md:134`), Change E.1–E.4 (`CODE_REVIEW.md:140-143`), `swerepo/init.py:3003-3056`, `swerepo/ci.py:1399-1402`, and `swerepo/prrules.py:258-388`.
- **What goes wrong:**
  1. **Bogus `pip` entry in `_dependabot_folders` (`swerepo/init.py:3021-3025`):** `other` currently checks only `("go.mod", "Cargo.toml")`. In a root Node repository with no Python files and no `--projects`, `not (other or ctx.listed)` evaluates to `True` and adds `pip` on `/` alongside `npm`! Also, Change D.1 says *"Its folders are those with the lock file"*: if a Node project hasn't committed its lock file yet (`Change B.5`), Dependabot's `npm` ecosystem still works on a `package.json` directory (and `ci.cargo_workspace(root, project) or project` in `swerepo/init.py:3034` adds Cargo folders regardless of `Cargo.lock`).
  2. **`ci.workflow_version` when a Node repository also uses Helm charts (`swerepo/ci.py:1399-1402`):** Today `if inputs.charts: return 7` comes first. In 0.7, a repository with Node **and** charts needs `ci/workflow@8` (carrying `@7`'s `charts` job plus Node jobs), while a Python/Go/Rust repository with charts and **no** Node must stay on `ci/workflow@7` (`inv_7bc9c95a`).
  3. **`pnpm-workspace.yaml` and `package.json` workspace reader (`Change C.2`):** Real `pnpm-workspace.yaml` files frequently contain other top-level keys (`catalog:`, `catalogs:`, `onlyBuiltDependencies:`, `allowBuilds:`), single- or double-quoted globs, inline `#` comments, and negated exclusions (`- '!**/test/**'`). npm `package.json` `"workspaces"` also accepts `{"packages": [...]}` and `!` exclusions. Bailing out whenever `pnpm-workspace.yaml` has `catalog:` or `!` patterns would disable workspace detection on standard pnpm monorepos (even though Change E.3 explicitly supports `catalog:`).
  4. **Merge-base workspace reading and `npm:` aliases in `prrules.py` (`Change E`):** Just as Cargo required `_cargo_workspace_at` and `_cargo_members_at` (`swerepo/prrules.py:258-308`, `P12-F04`/`F10`/`F13`), workspace member lists and member `"name"`s must be read **at each git revision** (`merge_base` versus working tree), `"alias": "npm:real-pkg@^1.0"` values must resolve to `real-pkg` (like Cargo's `package = "..."`), and `prrules._from_shared` (`swerepo/prrules.py:356`) must track `[projects] shared` Node packages so swapping a shared workspace package for an npm registry package of the same name still requires an ADR.
- **Proposed fix:**
  - Add root Node project detection to `other` in `_dependabot_folders`, add `npm` for `node_workspace(root, project) or project` (once per workspace or standalone Node project, skipping unsupported Yarn/Bun projects), and emit `github/dependabot@5` only when `folders["npm"]` is non-empty.
  - Have `ci.workflow_version` return `8` first when `"node" in inputs.stacks`, else `7` when `inputs.charts`, else `6` when `inputs.stacks - {"python"}`, else `5`.
  - In the `pnpm-workspace.yaml` line reader, ignore other top-level YAML keys, parse quoted/unquoted list items and `#` comments under `packages:`, and apply `!` exclusion globs in both `pnpm-workspace.yaml` and `package.json` `"workspaces"` (supporting array and `{"packages": [...]}` forms).
  - Read Node workspace members at each revision in `prrules.py`, unwrap `npm:<name>@...` aliases, and extend `prrules._from_shared` to Node manifests.
- **Developer response:** **Fix,** all four (C.2, D.1, D.4, E.2, E.3). `init.py:2911` and `ci.py:1342` read as you say. On the third, my text already passed over other keys and stopped only on something unusual inside `packages:`; it now says so, and exclusions and both npm forms are read.

#### P14-D09 · suggestion · Node version range reader (`Change A.5`) and workspace-level `.nvmrc` / `.node-version`

- **Where:** Change A.5 (`CODE_REVIEW.md:86-90`, `Read` line 56) and `swerepo/detect.py:345-355`.
- **What goes wrong:** `actions/setup-node`'s `node-version-file` accepts `package.json` too (`CODE_REVIEW.md:56`), where it picks a single version rather than testing every supported line in `engines.node`; and in workspaces, `.nvmrc` or `.node-version` usually sits at the workspace root rather than inside `apps/web/`. Also, `engines.node` commonly uses space-separated AND intersections (`">=22.18.0 <25"` -> `[22, 24]`) as well as `^`, `~`, `x`, `||` and hyphens.
- **Proposed fix:** Pass the explicit path of `.nvmrc` or `.node-version` (checking the project's folder, then its workspace root; never `package.json`) to `node-version-file`, and reuse `detect.poetry_python`'s space-and-`||` range-splitting structure (`swerepo/detect.py:345-355`) for `engines.node` against `(22, 24, 26)`.
- **Developer response:** **Fix** (A.5), as you propose.

#### P14-D10 · suggestion · Privacy scan details (`Change I.4`): `package.json` string/object people fields, `.npmrc` `_auth` / `_password`, and colocated JS/TS test files

- **Where:** Change I.4 (`CODE_REVIEW.md:192`), `swerepo/privacy.py:130-149, 223-233`, and `swerepo/templates/seamspec/hygiene-privacy/2.py:139-156`.
- **What goes wrong:**
  1. `package.json` allows `author` to be a string (`"Name <email> (url)"`) or an object (`{"name": "...", "email": "..."}`), and `contributors` / `maintainers` to be lists of strings or objects.
  2. `.npmrc` files (at the root or in subfolders) can leak credentials via `_auth=...` and `_password=...` as well as `_authToken=...`, while npm supports `${VAR}`, `${VAR:-...}`, and `${VAR:?...}` environment placeholders.
  3. `privacy.test_path` (`swerepo/privacy.py:223-233`) currently matches `tests`/`test`/`testing` folders and `test_*.py` / `*_test.py` / `*_test.go`, missing colocated JS/TS tests (`src/auth.test.ts`, `src/auth.spec.tsx`, `src/__tests__/auth.ts`) for the terminal `allow_paths` offer.
- **Proposed fix:** Parse both string and object forms in `author`, `contributors`, and `maintainers` across tracked `package.json` files (in both `swerepo/privacy.py` and `hygiene/privacy@3`); check `_authToken`, `_auth`, and `_password` in `.npmrc` (allowing `${...}` variable references); and add `__tests__` plus `*.(test|spec).(ts|tsx|mts|cts|js|jsx|mjs|cjs)` to `privacy.test_path`.
- **Developer response:** **Fix** (I.4), with one change: `${VAR:-abc}` isn't always harmless, since the default is a value written in the file. A default that isn't empty is reported. npm's own code reads only `${VAR}` and `${VAR?}`.

#### P14-D11 · suggestion · `detect.py` `ProjectRoot.kind` compatibility (`Change A.1`–`A.3`) and `stack_has_tests` for `node --test` / `--passWithNoTests` (`Change I.2`, `I.7`)

- **Where:** Change A.1–A.3 (`CODE_REVIEW.md:77-79`), Change I.2 & I.7 (`CODE_REVIEW.md:190, 195`), `swerepo/detect.py:55-68, 400-425`, `swerepo/ci.py:1285-1300`, and `tests/test_detect.py:117, 146`.
- **What goes wrong:**
  1. Existing detection tests (`tests/test_detect.py:117, 146`) and `swerepo check --json` consumers expect `Detection.projects` to report `ProjectRoot.kind` as `"typescript"` (when `tsconfig.json` is beside `package.json`) or `"javascript"` (when `package.json` stands alone).
  2. While `vitest run` and `jest --ci` exit `1` when no tests exist, `node --test` and `jest --passWithNoTests` / `vitest --passWithNoTests` exit `0` with zero test files (`CODE_REVIEW.md:40`).
- **Proposed fix:** Keep `KIND_ORDER = ("python", "go", "rust", "typescript", "javascript", "java", "ruby")` in `detect.py` with `tsconfig.json` counting only beside `package.json` (just as `setup.cfg` counts only beside Python source in `swerepo/detect.py:421`), while mapping both `"typescript"` and `"javascript"` to `stack = "node"` in `ci.stack_of` and `.swerepo.toml`. Add a `stack == "node"` branch in `ci.stack_has_tests` looking for `*.(test|spec).*` or JS/TS files under `test/`, `tests/`, or `__tests__/` (excluding `tests/seamspec/` and `node_modules/`) so `init` and `check` warn on empty test suites even under `node --test`.
- **Developer response:** **Fix.** Detection keeps both kinds, and Go and Rust move before them (A.2, A.3). A project whose test command passes with no tests, and which has none, is named (I.2).

### Answers to the ten questions

1. **Scripts first (`B.2`):** **Yes.** Node/TypeScript teams keep tool flags, config paths, `--project` files, and ignore lists in `package.json` scripts; bypassing them turns working repositories red. Keep scripts first, with the guards in `P14-D03` and `P14-D06` (skip mutating flags including `prettier -w` and `--apply`, skip npm's placeholder `test` script, and prefix `CI=true` locally when `"scripts.test"` runs bare `vitest`).
2. **Types inside `lint` vs a `typecheck` job of its own:** **Inside `lint`, as proposed.** Unlike Python's opt-in type checkers, `tsc` is core to TypeScript (both Vitest and Node's native type stripping pass on code that doesn't compile). Running it as the final step of `lint` avoids repeating `setup-node` + `npm ci` + sibling `builds` in an extra job per service, keeps `--typecheck` unambiguously Python's, and still supports day-one advisory warnings (`continue-on-error: true` + `::warning`) via `ci._advisory`.
3. **A project's own `build`:** **No by default, as proposed** (while building workspace siblings it depends on via `build --if-present`, `C.5`). App builds (`next build`, `vite build`, `astro build`) frequently require build-time environment variables, external endpoints, or secrets that a `contents: read` CI job does not have, which would turn existing apps red on day one. Library and service compilation errors in TypeScript are already caught by `tsc --noEmit`.
4. **pnpm's cache:** **None in 0.7 (no `pnpm/action-setup`), as proposed.** `actions/setup-node`'s `cache: 'pnpm'` requires `pnpm` on `PATH` *before* `setup-node` runs, whereas `npm install -g pnpm` needs Node from `setup-node` first. Avoiding a new third-party action is worth more than saving a few seconds on cold pnpm installs; if the GitHub trial shows slow installs, a native `actions/cache` step on `$(pnpm store path --silent)` can be added without any third-party action.
5. **`builds` (`C.5`):** **Computing and recording the dependency order is right**, once the four fixes in `P14-D01` are applied (installing workspace-root `devDependencies`, running `-w` / `--dir` from the workspace root, seeding from the member's `devDependencies` as well as runtime dependencies, and breaking cycles). The one case `build --if-present` does not cover is standalone code generation (`prisma generate`, `graphql-codegen`) when a team didn't wire it into `build`, `prebuild`, or `postinstall` — worth mentioning in a one-line note, not guessing arbitrary script names.
6. **Leaving out the root's `turbo` or `nx` script when a member is listed (`C.6`):** **Yes, it is the right trade.** Running `turbo run test` at the root when `apps/web` is listed would run `apps/web` twice (and fail the root job when `apps/web` fails, duplicating failures across jobs). Add a one-line plan note when a root `turbo`/`nx` script is bypassed because members were listed, so teams know why and can leave members unlisted if they want the root pipeline to own everything.
7. **`peerDependencies` (`E.1`):** **Yes, require an ADR, as proposed** (excluding internal workspace packages). Adding a `peerDependency` obligates every consumer or host runtime to provide that package at runtime, which is an architectural dependency decision just like `dependencies` and `optionalDependencies`.
8. **Unsupported managers (`yarn`, `bun`):** Naming them with `[projects] not_covered` and `[github] extra_required_checks` is enough **provided** `Change A.4` explicitly detects `yarn.lock`, `bun.lock`, `bun.lockb`, and `packageManager: "yarn@..."` / `"bun@..."` *before* the `"none: npm"` fallback (`CODE_REVIEW.md:83`). Otherwise a Yarn or Bun repository without a `packageManager` field falls through to `npm`, gets broken `npm install` CI jobs and a Dependabot `npm` entry, or allows `--start typescript` to drop a `package-lock.json` inside a Yarn/Bun repo.
9. **What `"Not verified yet"` missed, and what is confirmed here:**
   - **Confirmed locally (Node `26.10.0`, npm `11.19.1`):** `cd apps/web && npm ci` omits root `devDependencies` unless `--include-workspace-root` is passed (`P14-D01`); `-w packages/common` fails from `apps/web` (`P14-D01`); `npm` resolves `pnpm@10.6.0+sha512...` (`P14-D05`); Node 26 native ESM type stripping requires `.ts` extensions on relative imports (`P14-D02`).
   - **Confirmed from documentation:** pnpm 10+ `manage-package-manager-versions` is on by default and won't re-switch when the exact `packageManager` version was installed, and pnpm 10+ skips unapproved dependency install scripts with a warning (`exit 0`) unless `strict-dep-builds: true` (`P14-D05`); `biome lint` runs without `biome.json`, exits `0` on warnings, defaults to `.` when given no paths (`P14-D06`), and Biome 2.0 replaced `files.ignore` with negated `files.includes` (`P14-D02`); `jest --ci` exits `1` with no tests; `tsc -b --noEmit` works in TS 5.6+/6/7 (`P14-D06`); Dependabot's `npm` ecosystem supports `pnpm-lock.yaml`, `pnpm-workspace.yaml`, and `catalog:`; OpenTelemetry JS is `stable` / `stable` / `development` for Traces / Metrics / Logs.
   - **Still to verify during the build (missed in the list):**
     1. `pnpm install --frozen-lockfile` from the workspace root with `--filter ./<member>... --filter .` versus unfiltered workspace install;
     2. `actions/setup-node` `cache-dependency-path` and `node-version-file` resolution when jobs use subfolder `working-directory`;
     3. SeamSpec `0.1.3` `seamspec verify --all --ci` running `[runners.pytest]` (SWERepo's 6 hygiene rules) and `[runners.vitest]` (a TypeScript rule in `tests/seamspec/`) together in one repository;
     4. TypeScript 7 (`typescript` 7.x CLI) flag parity on `tsc --noEmit`, `tsc -b --noEmit`, `erasableSyntaxOnly`, and `allowImportingTsExtensions`.
10. **Anything in `SWEREPO-SPEC.md` §20's Phase 14 this design misses?** **No scope item is missing.** Every tool and workflow named in §20 (`npm`, `pnpm`, `vitest`, `jest`, `biome`, `eslint`, `prettier`, polyglot monorepos, and SeamSpec's preset alignment) is covered across Changes A–I. During the build, remember to update `SWEREPO-SPEC.md`'s earlier statements that *"a root Cargo.toml or package.json isn't a root project"* (§6.6 / §11, `swerepo/init.py:725`) alongside §6.1–§6.9, §7, §9, §10, §13 and §15.

### Views on the owner's choices

1. **Starter tools (`vitest` + `biome` with `npm`, vs `vitest` + `ESLint` + `Prettier`):** Prefer **`vitest` and `biome` with `npm` (proposed)**, using Biome 2's `files.includes` configuration (`P14-D02`). It keeps the starter to four devDependencies (`typescript`, `vitest`, `@biomejs/biome`, `@types/node`), works with TypeScript 7 today (whereas `typescript-eslint` `8.77.0` caps at `<6.1.0`), and leaves existing ESLint + Prettier repositories on their own tools.
2. **Type errors in an existing project without a type-check script:** Prefer **a warning (advisory) at first (proposed)**, matching Rust's clippy and Python's `--typecheck` (`inv_197d9002`'s principle). Many existing JS/TS repositories have a `tsconfig.json` used only by editors or Vite that currently fails `tsc --noEmit` on test globals or unused files; requiring `tsc` immediately when the project already defines a `typecheck` script (and on projects SWERepo starts) while making fallback `tsc` advisory until `lint = "strict"` avoids day-one breakage.
3. **`yarn` and `bun`:** Prefer **named as not supported in 0.7 (proposed)**, matching §20's decided scope, with explicit detection of `yarn.lock`, `bun.lock`, `bun.lockb`, and `packageManager: "yarn@..." | "bun@..."` so they are cleanly reported rather than misdetected as `npm` (Question 8).

### Verdict (design round 1)

**Needs another round** before building, to resolve the three blockers (`P14-D01` workspace member install/build working directory and `--include-workspace-root`, `P14-D02` starter staging without `node_modules/` + workspace lock updates + Biome 2/Node ESM config + superseding `inv_9744d166`, and `P14-D03` `package.json` without a test runner + `hygiene/ci-tests@4` `--if-present` rules + tooling-only root `package.json` in polyglot monorepos) and the root-workspace service-boundary semantics (`P14-D04`), along with the owner's three choices.

---

## Developer response (design round 1)

Every finding is answered under it, and the design above now reads as it would be built. Eight are fixed as proposed or by a simpler route (D01, D02, D03, D07 to D11). Three are fixed in part (D04, D05, D06), with the reason for each part I left out.

**Changed without a finding, for you to check:**
1. **`.prettierignore`** (B.4): a project that runs `prettier --check .` would have gone red on SWERepo's own files. Is a marked block right, and is anything like it needed for other tools?
2. **Boundaries in Cargo and uv workspaces** (F): the new reading of members nobody listed applies to them too, so `swerepo check` may show an existing repository a warning it didn't have. It is a warning, and the locked rule `@1` doesn't change.
3. **The root's tool comes after the members' scripts** (C.3): a root with vitest in its `devDependencies` is usually sharing it, not testing with it.

**Your answers to the questions** are taken as given: scripts first, types inside `lint`, no `build` of the project's own, no pnpm cache, the root's `turbo` or `nx` script left out with a note, an ADR for `peerDependencies`. The spec's "a root package.json isn't a root project" is on the list for step 7.

**The owner's three choices:** we agree on all three. They stay open until the owner answers.

---

## Reviewer findings (design round 2)

### What was run, read, and not checked

- **Read in the repository:** the updated `CODE_REVIEW.md` (Changes A to I, the Locked-rules table, each `Developer response` on `P14-D01` to `P14-D11`, and `Developer response (design round 1)`), `docs/adr/ADR-20261226-1e88-typescript-and-javascript-projects-npm-and-pnpm-their-own.md`, `swerepo/fingerprint.py`, `swerepo/blocks.py`, `swerepo/boundaries.py`, `swerepo/deploy.py`, `swerepo/check.py`, `swerepo/seamspec_component.py`, `.github/swerepo/ruleset.json`, and `.seamspec/tests/test_inv_9744d166.py` (lines 1–140, 350–482).
- **Run locally** (Node `26.10.0`, npm `11.19.1`, offline, no repository files touched):
  - Tested `npm-package-arg` and `npm-pick-manifest` on single-argument range and tag specs (`"pnpm@>=10.0.0 <11.0.0"`, `"pnpm@10.6.0 || 12.31.0"`, `"pnpm@latest"`, `"pnpm@-g"`, `"pnpm@10.6.0 evilpkg"`) to verify Change B.6's character allowlist and shell-quoting requirements (`P14-D05`).
- **Checked from official documentation only:**
  - `pnpm` 11 and 12 release documentation: `strictDepBuilds: true` by default (`ERR_PNPM_IGNORED_BUILDS`), `allowBuilds` replacing `onlyBuiltDependencies`, `pnpm` 12's Rust binary setup script, and `pnpm add --save-dev --lockfile-only`;
  - Prettier 3 documentation: `.prettierignore` working-directory resolution in subdirectories and monorepos;
  - Biome 2 documentation: default JSON formatting/linting in tracked dot-folders (`.github/`, `.seamspec/`) and `useBiomeIgnoreFolder` on folder patterns in `files.includes`.
- **Not checked locally** (`pnpm`, `biome`, `jest`, and TypeScript 7 are not installed on this machine): live `pnpm` 12 CLI execution, Biome 2.6.12's exact formatting diff on `.github/swerepo/ruleset.json`, `jest --ci`, TypeScript 7's `tsc -b --noEmit`, and `seamspec verify` running `pytest` and `vitest` together.

### Verdicts on round-1 findings (`P14-D01` to `P14-D11`)

- **`P14-D01`:** **Accept.** Installing the whole workspace at its root and running sibling `builds` there before running the listed member's own checks in its folder (`Change C.4`–`C.5`, `ADR-20261226-1e88` point 4) fixes both the missing workspace-root `devDependencies` (`exit 127`) and the `-w` path-resolution failure cleanly, without relying on unverified pnpm install filters. Following `devDependencies` at every hop of `builds` and breaking cycles by folder order is also better than first-hop-only `devDependencies`, since a sibling's build can depend on an internal build plugin; and `cache-dependency-path` is now explicit in `Change B.7`.
- **`P14-D02`:** **Accept.** `Change G.2`–`G.3` and `G.6` use `--package-lock-only` in staging (no `node_modules/` copied), settle in place afterwards, omit any member lock file when joining a workspace while refreshing the workspace root's lock file, adopt Biome 2's `files.includes`, set `allowImportingTsExtensions` and `erasableSyntaxOnly` in `tsconfig.json`, pass `--exclude 'tests/seamspec/**'` in `"scripts.test"` (`Change H.5`), and schedule superseding `inv_9744d166` in build step 6. (See `P14-D14` for excluding `.github/swerepo` in the starter's `biome.json`, and `P14-D15` for staging inside a pnpm workspace.)
- **`P14-D03`:** **Accept** (with one new interaction raised as `P14-D12`). `Change B.2` runs `npm test` and fails when a Node project has no test script and no known runner; `Change H.1` restricts `--if-present` to whole-workspace selectors when at least one member has a `test` script and rejects `--passWithNoTests` and listing flags; and `Change A.2` excludes tooling-only root `package.json` files whether or not other projects exist and ignores `*.config.*` / dotfiles as source. (Make sure that same A.2 helper also governs `_dependabot_folders` and `gitignore_version`, so a Python or Go repository with a root Prettier/Husky `package.json` stays on `dependabot@2`–`@4` and `gitignore@2`–`@3`.)
- **`P14-D04` (pushback checked):** **Accept.** `Change F` separates outgoing imports of an unlisted workspace member (checked) from a listed service using that member (allowed), and reads strings whole before stripping JSONC comments and trailing commas in `tsconfig.json`. Your pushback on transitive reporting is right: reporting the crossing once at the unlisted member's own import points directly at the offending file rather than repeating it on every caller — see `P14-D13` for the one case (virtual `uv` workspaces and unlisted subfolder workspaces) where `Repository` must scan workspaces directly so that single report isn't skipped.
- **`P14-D05` (pushbacks checked):** **Accept.** Verified all three points:
  1. `pnpm` 11 made `strictDepBuilds` `true` by default (`ERR_PNPM_IGNORED_BUILDS` non-zero exit), while `pnpm` 10 only warns — the updated `Read` table (`CODE_REVIEW.md:62`) accurately states both.
  2. `pnpm` 12's npm package uses an install script to put its native Rust binary in place, so omitting `--ignore-scripts` on the global `pnpm` install is justified.
  3. Passing SemVer ranges like `>=10 <11` through to `npm` works (`npm-package-arg` parses `"pnpm@>=10.0.0 <11.0.0"` as a range on `pnpm`), **provided** the workflow step double-quotes `"pnpm@$version"` as a single shell word and requires at least one digit `[0-9]` (because `Change B.6` allows spaces, letters and `-` in `$version`: unquoted `pnpm@$version` would split `"10.6.0 another-pkg"` into a second package argument to `npm install`, whereas quoted `"pnpm@$version"` stays bound to `pnpm` alone, and requiring a digit rejects tags such as `latest`).
- **`P14-D06` (pushback checked):** **Accept.** Fixes 1–3 are all in `Change B.2`–`B.4` (`tsc -b --noEmit` run last, `Astro` alongside `Vue`/`Svelte`, own configuration required for `biome lint`/`biome format` and format skipped after `biome check`/`biome ci`, `-w` counted as mutating only after `prettier`, and empty-diff + SeamSpec path exclusions on gradual `biome lint`). Your pushback on item 4 holds: Vitest checks TTY as well as `CI`, so non-TTY agent runs exit after one pass, developers at a terminal keep watch mode, and `AGENTS.md` stays free of `CI=true` syntax that fails in Windows shells.
- **`P14-D07`:** **Accept.** `Change H.1`, `H.3`, `H.6`, and `I.2` share one setup function across `swerepo-ci.yml` and `seamspec.yml` (including Node-only repositories), add `[runners.pytest]` beside `[runners.vitest]`, offer all three updated hygiene rules via `outgrown`, and check Biome, ESLint, and Prettier exclusions in `swerepo check`.
- **`P14-D08`:** **Accept.** `Change C.2`, `D.1`, `D.4`, `E.2`, and `E.3` fix the `_dependabot_folders` `pip` fallback, include lockless Node projects while leaving Yarn/Bun out, put `@8` ahead of `@7` when Node and Helm charts coexist, read `pnpm-workspace.yaml` exclusions and sibling keys plus both npm `workspaces` shapes, and read workspace members at both revisions in `prrules.py` with `npm:` alias unwrapping and shared-package swap detection.
- **`P14-D09`:** **Accept.** `Change A.5` passes the explicit `.nvmrc` / `.node-version` path (project folder, then workspace root; never `package.json`) and parses two-condition `engines.node` ranges (`>=22.18 <25`).
- **`P14-D10`:** **Accept.** `Change I.4` handles string and object people fields, checks `_authToken`, `_auth`, and `_password` in any `.npmrc`, and improves on my suggestion by flagging non-empty fallback defaults (`${NPM_TOKEN:-abc}`) while allowing `${NPM_TOKEN}`. (In `privacy.test_path`, include the `.tsx`/`.js`/`.jsx`/`.mts`/`.cts`/`.mjs`/`.cjs` test/spec suffixes alongside `.ts`.)
- **`P14-D11`:** **Accept.** `Change A.2`–`A.3` keeps `typescript` and `javascript` in `Detection` with Go and Rust ahead of them, and `Change I.2` warns when a pass-on-empty test command (`node --test`, `--passWithNoTests`) has no test files.

### Check of the three items changed without a finding

1. **`.prettierignore` marked block (`Change B.4`):** Using a `# swerepo:begin` … `# swerepo:end` block in `.prettierignore` is the right mechanism (`swerepo/fingerprint.py:52` already gives `.prettierignore` `HASH` style, and `inv_9744d166` allows appending one marked block at the end). Two details need care — subfolder Prettier runs (`Change C.4`) and **Biome's JSON formatter** on `.github/swerepo/*.json` and `.seamspec/*.json` — detailed in `P14-D14` below. (ESLint 9/10 flat config only checks JS/TS extensions by default, not `.md`, `.yml`, or `.json`, so SWERepo's own setup files do not break `eslint .`.)
2. **Boundaries in Cargo and uv workspaces (`Change F`):** Applying the same unlisted-member rule to Cargo and uv workspaces is right. `swerepo check`'s `docs.boundaries` is a non-blocking warning (`swerepo/check.py:1066`), and `hygiene/service-boundaries@1` stays unchanged (`inv_7bc9c95a`), so no existing repository turns red while all four workspace managers obey one rule. One code seam in virtual `uv` workspaces and subfolder workspaces needs attention (`P14-D13`).
3. **Order of the root's checks (`Change C.3`):** Putting members' `--if-present` scripts before the root's own tool is right when no members are listed, since monorepos commonly hoist `vitest` or `eslint` in root `devDependencies` for members' own scripts to invoke. Watch the wording of C.3's last two sentences and its interaction with C.6 when some members *are* listed (`P14-D12`).

### New findings (round 2)

#### P14-D12 · should-fix · Workspace root `test` job when some members are listed and the remaining unlisted members are config/types-only (`Change C.3`, `C.6`, `H.1`)

- **Where:** Change C.3 (`CODE_REVIEW.md:141`), Change C.6 (`CODE_REVIEW.md:148`), Change H.1 (`CODE_REVIEW.md:207-209`), and End-to-end step 2 (`CODE_REVIEW.md:235`).
- **Concrete failing case:**
  1. **Partial listing with config-only unlisted packages:** A standard Turborepo or pnpm monorepo has `apps/web` (`"test": "vitest run"`), `apps/api` (`"test": "vitest run"`), and `packages/tsconfig` (`package.json` + `base.json`, no `"test"` script), with `"scripts": {"test": "turbo run test"}` and `"devDependencies": {"vitest": "^5.1.2"}` at the root. The team runs `swerepo init --projects apps/web,apps/api`. Under C.6, `packages/tsconfig` is not listed, so *"every member listed"* is false and the root still gets `lint`, `test`, and `test-macos` jobs. C.6 leaves out the root's `turbo run test` script and looks for unlisted members with a `test` script — finding **none**. Falling back to C.3's *"Else the root's tool"* runs `npx --no-install vitest run` at `.` (re-running `apps/web` and `apps/api` from the wrong working directory); falling back to C.3's *"runs `npm test` and fails"* either runs root `npm test` (`turbo run test`, the very double-run C.6 left out!) or fails `Missing script: "test"` on a fully tested monorepo just because `packages/tsconfig` has no tests.
  2. **C.3's last two sentences when no members are listed:** In C.3 (`CODE_REVIEW.md:141`), *"Else the root's tool. If no member has a `test` script, the job runs `npm test` and fails"* reads as if `"no member has a test script"` overrides `"Else the root's tool"`, which would break a workspace that uses a single root `vitest.config.ts` (`vitest` in root `devDependencies`) with no per-member `"test"` scripts.
  3. **How C.6's per-member `test` step matches `hygiene/ci-tests@4` and `AGENTS.md`:** When unlisted `packages/common` *does* have a `test` script (End-to-end step 2, `CODE_REVIEW.md:235`), if the root `test` job runs `npm run test -w packages/common` / `pnpm --dir packages/common test` (matching a flat root line in `AGENTS.md`, `Change I.1`), then `hygiene/ci-tests@4` must accept `-w <member>` / `--workspace=<member>` and `pnpm --dir <member>` / `pnpm -C <member>` (without `--if-present`). If instead CI uses step-level `working-directory: packages/common` with `run: npm test`, `AGENTS.md` needs `(cd packages/common && npm test)` and `hygiene/ci-tests@4` must require *every* unlisted member with tests to have an unmasked test step (not pass as soon as `any(...)` sees one of two unlisted members tested).
- **Proposed fix:**
  - In C.3 (no listed members), make the fallback order explicit: (1) root `test` script -> (2) `--workspaces` / `pnpm -r` `--if-present` when at least one member has a `test` script -> (3) root `vitest run` / `jest --ci` tool -> (4) `npm test` / `pnpm test` (fails).
  - In C.6 (some members listed), treat tools/config-only workspace members (same criteria as A.2, plus `.d.ts`-only type packages) as having no CI jobs of their own: when every other member is listed, the workspace root gets **no root jobs** (using one `node_has_own_work` helper across `ci.py`, `deploy.py`, `hygiene/ci-tests@4`, and `hygiene/service-boundaries@2`). If an unlisted member with runtime JS/TS source has no `test` script, run `npm test` / `pnpm test` in *that member's folder* (so it fails naming that untested member, never triggering root `turbo` or root `vitest` across listed apps).
  - Pick one explicit representation for C.6's per-member test steps (`working-directory: <member>` + `(cd <member> && ...)` in `AGENTS.md`, or `-w <member>` / `pnpm --dir <member>` accepted without `--if-present` in `hygiene/ci-tests@4`) so CI, `AGENTS.md`, and `hygiene/ci-tests@4` stay in lockstep.
- **Developer response:** **Fix** (C.3, C.6). The order is now a numbered list, and the root's tool is left out when members are listed. Each unlisted member with code runs its checks in its own folder, so there is one form for CI, `AGENTS.md` and the hygiene rule, which asks for a test step for every unlisted member that has tests. **One difference:** you would fail each untested member. I fail only when none of them has a test, and name the rest. Listing two services shouldn't turn a repository red because a third package never had tests, when its own `turbo run test` passed before.

#### P14-D13 · should-fix · Virtual `uv` workspaces and unlisted subfolder workspaces have no entry in `projects`, so `boundaries.py` would skip their unlisted members (`Change F`)

- **Where:** Change F (`CODE_REVIEW.md:173-179`), `swerepo/deploy.py:62-67`, `swerepo/check.py:1045-1066`, `swerepo/seamspec_component.py:146-148, 280-283, 293-325`, `swerepo/boundaries.py:55-73, 102-108`, and `tests/test_phase13_hygiene.py:66`.
- **Concrete failing case:** A repository has a virtual `uv` workspace at the root (`pyproject.toml` with `[tool.uv.workspace] members = ["packages/*", "services/*"]` and no `[project]` table), lists `--projects services/api,services/web`, and leaves `packages/common` unlisted. `deploy.root_is_project` returns `False` (`tests/test_phase13_hygiene.py:66`), so `check._boundaries` (`swerepo/check.py:1045-1048`) and `seamspec_component.boundaries_hold` (`swerepo/seamspec_component.py:281`) pass `projects = ["services/api", "services/web"]` — **`"."` is not in `projects`**. Because `Repository.python()` only loops `for project in self.projects` and `Repository.owner` returns `None` when `"." not in self.projects`, `packages/common/pyproject.toml` depending on `services/web` is never scanned at all (and with D04's transitive check omitted, `services/api -> packages/common -> services/web` passes silently). The same happens for any workspace in an unlisted subfolder `backend/` when `backend/api` and `backend/worker` are listed and `backend/common` is not. Also, `Change F` line 179 says `outgrown` offers `service-boundaries@2` *"where `@1` is locked and a listed project is Node"*, which misses a **root** Node project beside a listed Go or Python service (and `scope_paths` in `seamspec_component.py:130, 146` still lists only Python/Go/Rust files).
- **Proposed fix:**
  - In `boundaries.Repository`, discover workspaces (`Cargo.toml` `[workspace]`, `pyproject.toml` `[tool.uv.workspace]`, `package.json` `workspaces`, `pnpm-workspace.yaml`) from `self.files` directly rather than requiring the workspace root `W` to be in `self.projects`: scan every unlisted member `M` of `W` for outgoing crossings into non-shared projects (`other != W`), reporting `project = W` when `W in self.projects` and `project = M` otherwise (`check._boundaries` and `hygiene/service-boundaries` already format arbitrary folder names cleanly).
  - Have `outgrown` offer `service-boundaries@2` when the root **or** any listed project is Node (or when an unlisted workspace member exists that `@1` didn't scan), and add `**/package.json`, `**/pnpm-workspace.yaml`, `**/tsconfig*.json`, and the JS/TS source extensions to `HYGIENE["service-boundaries"].scope_paths` (and `**/package.json`, `**/pnpm-workspace.yaml` to `HYGIENE["ci-tests"].scope_paths`).
- **Developer response:** **Fix** (F). Reproduced with a uv workspace whose root has no project: `packages/common` depends on `services/web`, and the crossing isn't found. Workspaces are now found from the files, and the offer and the rule's scope are widened as you say.

#### P14-D14 · should-fix · `.prettierignore` placement in subfolder projects / Helm charts, and Biome failing on `.github/swerepo/*.json` (`Change B.4`, `Change G.2`)

- **Where:** `Not verified yet` (`CODE_REVIEW.md:72`), Change B.4 (`CODE_REVIEW.md:124`), Change C.4 (`CODE_REVIEW.md:142`), Change G.2 (`CODE_REVIEW.md:187`), and `.github/swerepo/ruleset.json`.
- **Concrete failing case:**
  1. **Biome fails on `.github/swerepo/ruleset.json` in both the starter and existing Biome projects:** Answered `"Not verified yet"` bullet 2: Biome 2 formats and lints `.json` files in tracked dot-folders (`.github/`, `.seamspec/`) by default. Even with `"indentStyle": "space"` in the starter's `biome.json` (`Change G.2`), SWERepo writes `.github/swerepo/ruleset.json` via Python's `json.dumps(..., indent=2)`, which expands single-element arrays across three lines (`"include": [\n  "~DEFAULT_BRANCH"\n]`), whereas Biome's JSON formatter collapses short arrays onto one line (`"include": ["~DEFAULT_BRANCH"]`). Running `swerepo init --yes --start typescript` (with `github` enabled) therefore fails its own `biome format` step on `.github/swerepo/ruleset.json` on the first commit! And on an existing Biome repository (whose default `indentStyle` is `"tab"`), SWERepo's setup PR adds `.github/swerepo/*.json` and `.seamspec/*.json`, turning `biome check .` / `biome ci .` / `biome format` red on the setup PR unless `biome.json` excludes them before committing.
  2. **Subfolder Prettier and Helm Go templates:** Prettier 3 resolves `.prettierignore` from the **current working directory** where `prettier` runs, without walking up to a root `.prettierignore`. Under `Change C.4`, a listed workspace member (`apps/web`) or standalone subfolder project (`services/web`) runs its format check in its own folder — where `--service-docs` writes `<project>/docs/adr/*`, `<project>/docs/PROGRESS.md`, and `<project>/SPEC.md`, and `--deploy` writes **`<project>/chart/templates/*.yaml`** (Helm `{{ .Values... }}` syntax, which crashes Prettier's YAML parser with a `SyntaxError`). Also, if `.prettierignore` were owned by `security` rather than `ci`, `swerepo init --only ci` would write a failing Prettier job without `.prettierignore`.
- **Proposed fix:**
  - In the starter's `biome.json` (`Change G.2`), exclude `"!!.github/swerepo"` alongside `"!!.seamspec"` and `"!!tests/seamspec"` in `files.includes` (using folder paths without trailing `/**`, so Biome 2's `useBiomeIgnoreFolder` rule doesn't warn on `biome.json`).
  - On an existing Biome repository whose CI runs Biome, add the `biome.json` exclusion (`"!!.github/swerepo"`, `"!!.seamspec"`, `"!!tests/seamspec"`) to `plan.before_merge` ("What's left" before committing the setup PR) as well as `swerepo check`, so the setup PR isn't opened red.
  - Manage `.prettierignore` in the **`ci` component**, write it in each project folder where CI runs Prettier (root, and `<project>/.prettierignore` when `<project>` holds SWERepo service docs or a Helm chart), and list SWERepo's own paths, recorded/starter Helm chart `templates/`, `.seamspec/`, and `tests/seamspec/` (never broad user folders such as `docs/`).
- **Developer response:** **Fix** (B.4, G.2). Checked here: Prettier in a subfolder doesn't read the root's file, and it stops with a syntax error on a chart's templates. The block belongs to `ci`, one per folder where Prettier runs. Biome's part rests on its documentation until it is installed in the build; the starter's own first commit is one of the things the trial must show green.

#### P14-D15 · suggestion · Staging `--start` inside a `pnpm` workspace (`Change G.3`, `G.5`, `G.6`)

- **Where:** Change G.3, G.5, and G.6 (`CODE_REVIEW.md:191, 196-200`).
- **Concrete failing case:** Change G.3 runs `npm install --package-lock-only --save-dev typescript vitest @biomejs/biome @types/node` in staging, while Change G.5 says *"npm, unless the folder is inside a pnpm workspace"*. On a machine where a pnpm monorepo developer has `pnpm` (and `starter_tool` checks `pnpm`), running `npm` in staging either fails if `npm` isn't used/configured for their registry or resolves versions through npm before `pnpm install --lockfile-only` resolves them again at the workspace root.
- **Proposed fix:** When `step.join` is a `pnpm` workspace, stage with `pnpm add --save-dev --lockfile-only typescript vitest @biomejs/biome @types/node` (which updates `package.json` and writes `pnpm-lock.yaml` without creating `node_modules/`), unlink the staged `pnpm-lock.yaml` before moving the member in, and run `pnpm install --lockfile-only` (or `pnpm install`) at `join.folder` in `_settle`.
- **Developer response:** **Fix** (G.5). It also means a pnpm user needs no npm. The command is on the list to verify.

### Verdict (design round 2)

**Ready to build** (once the owner answers the three owner choices), folding `P14-D12` to `P14-D15` and the `"pnpm@$version"` shell-quoting guard from `P14-D05` into the build steps and verifying them in code review `P14-F`. All three round-1 blockers (`P14-D01` to `P14-D03`) and all eleven round-1 findings are resolved in the design.

---

## Developer response (design round 2)

All four new findings are fixed in the design above, D12 with one difference. So are the three notes inside the verdicts: the quoted, digit-bearing pnpm version (B.6), one function for a tools-only `package.json` (A.2), and every test file ending (I.4). No finding is open.

The owner accepted the three proposals on 2026-12-26, so the design is frozen. The build starts with step 1. `P14-D12` to `P14-D15` are checked again in the code review.

---

## Developer summary (implementation)

**Developer:** Claude · **Branch:** `phase-14/design`, in the worktree `.claude/worktrees/v0.2-design`. The design commit is `4d6a7b4`; the build is the commits after it. Read it as `git diff 4d6a7b4 -- . ':!CODE_REVIEW.md'`, or commit by commit with `git log --reverse 4d6a7b4..`.

Built as designed, with the owner's three choices. What the build added or does differently is under **As built** in ADR-20261226-1e88. **First, please say Accept or Maintain on P14-D12 to D15,** which you haven't seen in code:

| Finding | Where it landed |
|---|---|
| D12, a workspace with listed members | `node.has_own_work()` (`swerepo/node.py:392`) decides whether the root has jobs, for CI, Helm and the hygiene rules. Each other member's checks run in its own folder: `ci.node_steps()` (`swerepo/ci.py:1867`) |
| D13, unlisted members of a workspace whose root is no project | `boundaries.unread_before()` (`swerepo/boundaries.py:74`), and workspaces found from the files |
| D14, Prettier and Biome on SWERepo's own files | `init._prettier_ignores()` (`swerepo/init.py:4215`), one block in each folder where Prettier runs; `init._biome_notes()` (line 4190) and `node.biome_left()` (`swerepo/node.py:1055`) |
| D15, starting inside a pnpm workspace | `start._node_add()` and `_node_lock()` (`swerepo/start.py:376`) |

### Step 1: projects and CI (056f233, 78194f6; changes A, B)

- `swerepo/node.py` (new) reads the manager, lock file, Node versions and checks: `read()` (line 814), `manager()` (line 481), `only_tools()` (line 190). Checks are tokens from the fixed list `CHECKS`; a script's text never reaches a workflow.
- `ci/workflow@8`, with the jobs in `ci._node_jobs()` (`swerepo/ci.py:1957`). `workflow_version()` (line 1544) gives `@8` only where there is a Node project.

### Step 2: workspaces (a46d962, 2caa705, 18ecfe5, c036f91; change C)

- `node.workspace_members()` (line 356) and `pnpm_packages()` (line 230), which reads `pnpm-workspace.yaml` without a YAML parser. A pattern it can't read is a note, never a guess.
- SeamSpec's reviewer found two bugs here, both fixed: listing a package later held its neighbours to strict, and `init` crashed on a folder name with a space.

### Step 3: Dependabot and new dependencies (741b60c; changes D, E)

- `github/dependabot@5`, and `package.json` in `prrules`. The workspace is read at both ends of the comparison, so a package of the repository's own needs no ADR until it is swapped for another source of the same name.

### Step 4: service boundaries (dcef037; change F)

- `Repository.node()` (`swerepo/boundaries.py:343`): dependencies, `tsconfig` paths, references and extends, and imports by path (`node_imports()`, line 432). `hygiene/service-boundaries@2` holds the same code word for word.

### Step 5: SeamSpec (0f45d6b; change H)

- `hygiene/ci-tests@4` and `hygiene/charts@2`. `ci.seamspec_node_steps()` (`swerepo/ci.py:2040`) writes Node's setup into `swerepo-ci.yml` and `seamspec.yml` alike.

### Step 6: starting a project (5f1d5ae; change G)

- `--start typescript`, the menu, `add service --lang typescript`; `security/gitignore@4`. `start.insert_member()` (`swerepo/start.py:484`) adds one item to an npm workspace's `workspaces` and keeps every other byte.

### Step 7: smaller items and documents (7ecdc6e; change I)

- `privacy.npm_login()` and `package_people()` (`swerepo/privacy.py:177`, `:151`), `hygiene/privacy@3`; `check._node_projects()` (`swerepo/check.py:1031`), which says when a project moved on since its CI was written.
- `agents/prepare-pr@8`, `github/copilot-instructions@4`, the JavaScript row of `docs/OBSERVABILITY.md`. Spec 0.36, README, changelog.

### After step 7

- `tools/released_snapshot.py` had no Node input, so the snapshot of 0.7.0 would have missed every TypeScript workflow and Dependabot's `npm` entry. Fixed, with a test, in the commit that brings this summary.

### SeamSpec

45 rules are locked. The owner approved these on 2026-12-31, each after at least two rounds with SeamSpec's reviewer:

| Rule | What it holds |
|---|---|
| `inv_8eff8dbe` | the test job runs the Node versions the project declares |
| `inv_11f4c024` | its own scripts and tools; only pnpm and one pinned linter are downloaded besides |
| `inv_8ac24419` | existing code isn't checked whole for what the project never set up |
| `inv_3e2d3610` | a listed workspace package has the packages it uses built first |
| `inv_e57f67c7` | the files SWERepo writes are left out of a project's Prettier |
| `inv_8436cbe6` (critical), in place of `inv_9744d166` | `init` edits no file it didn't write, but for the exceptions it names |

### What was run

- **Seven started projects with the real tools** (npm 11, pnpm 12.30.1, Biome 2.6.12, TypeScript 7.1.2, vitest 5.1.2), each in a fresh clone: a root, a service beside Python, npm and pnpm workspaces, `add service`, a root added later, and one with a chart and SeamSpec. CI's own commands passed in each: install, tests, lint, format and types.
- **Only those runs found** that Biome 2.6 checks YAML and Markdown, that one `biome.json` inside another stops the outer one, that the root's vitest ran the services' tests, and that packages just installed were listed as projects.
- **zizmor 1.32.0** finds nothing in the workflows, but for the pnpm step's marked exception.
- **Deliberate breakages** of step 7's code: 51, each caught by a test.
- 179 new tests in `tests/test_phase14_*.py` and one in `tests/test_released_snapshot.py`. The full suite, `ruff check`, `ruff format --check` and the 45 locked rules pass.

### Not verified here

1. **Nothing of `@8` has run on GitHub.** A trial there comes after this review: the jobs, `setup-node` in a subfolder, pnpm's step on a runner, and Dependabot reading the `npm` entry for a pnpm workspace.
2. **jest was never run.** `jest --ci` follows its documentation.
3. **SeamSpec's own command running vitest and pytest rules together.** A TypeScript rule passed with SeamSpec's vitest settings, run by hand.
4. **npm 12's settings for install scripts,** and Windows.

### For the reviewer

1. **What would you regret?** `ci/workflow@8`, `dependabot@5`, `gitignore@4`, `ci-tests@4`, `service-boundaries@2`, `charts@2`, `privacy@3`, `steps-seamspec-node@1`, `prepare-pr@8` and `copilot-instructions@4` can't be edited once 0.7.0 is out.
2. **Day one:** is there an ordinary npm or pnpm repository that `init` still turns red, or where a job passes though it checks nothing?
3. **The hygiene rules as text:** `ci-tests@4` reads npm's and pnpm's commands without a shell. Look for a lost test it misses, and as hard for a harmless edit it refuses.
4. **`pnpm-workspace.yaml` and `tsconfig.json`** are read by small readers of our own. Is there a common shape they read wrongly, rather than report as unread?
5. **Needless complexity:** `node.py` is 1,149 lines and three hygiene rules hold about 3,600 lines, most of them copied from it, `globs.py`, `detect.py` and `boundaries.py`. Is there something here you would remove, or fold into what was there before?

## Reviewer findings (code round 1)

### What was run, read, and not checked

- **Executed locally (in the worktree and in temporary directories outside the repository, all removed afterwards):**
  - Full test suite (`pytest -n auto -p no:randomly -o addopts="" -q`): **2,715 passed, 1 skipped**.
  - `ruff check .` (clean), `ruff format --check .` (365 files formatted), `swerepo privacy` (nothing found), and `seamspec verify --all` (**45/45 locked invariants passed**, including `inv_8eff8dbe`, `inv_11f4c024`, `inv_8ac24419`, `inv_3e2d3610`, `inv_e57f67c7`, and `inv_8436cbe6`).
  - Standalone reproductions for every finding reported below (`P14-F01` to `P14-F08`), including executing the embedded JavaScript in `swerepo/templates/ci/steps-node-pnpm/8.yml` with local `node` `26.10.0`, checking version ranges with `npm` `11.19.1`'s bundled `npm-package-arg` (offline, no downloads), and testing `swerepo/templates/ci/steps-node-lint-gradual/8.yml`'s `git diff -z --name-only --relative ... ':(top,exclude)...'` command from both a repository root and a workspace member folder.
- **Read in full:**
  - Pre-Phase-14 Part A (`git diff a1d13a0 1b5a98f -- swerepo tests` and `docs/reviews/phase-13-release.md` round 3) and Part B (`git diff 1b5a98f 120d3bf -- . ':!tests/released'`, `ADR-20261226-c09a`, `ADR-20261226-c3bb`).
  - Phase 14 implementation (`git diff 4d6a7b4 -- . ':!CODE_REVIEW.md'`, all 12 commits `056f233..2ede922`, `ADR-20261226-1e88` including *As built*, `SWEREPO-SPEC.md` v0.36, all `@8`/`@5`/`@4`/`@3`/`@2`/`@1` templates, and the six new/replacement SeamSpec rules).
- **Known from documentation only (not installed on `PATH` or not run live here):** `pnpm`, `@biomejs/biome` (1.x and 2.6), `tsc`, `vitest`, and `jest` binaries were not downloaded or run here; GitHub Actions workflows (`ci/workflow@8`) and Dependabot (`github/dependabot@5`) have not been run on GitHub.

---

### Verdicts on earlier findings

#### Before Phase 14 (`P13-R` round 3 and post-`0.6.0` merges on `main`)

- **`P13-R07` (`swerepo/prrules.py:546-589`):** **Accept.** Values files outside a chart's own folder (`elsewhere`) now account for every chart that references them without being marked spent by the first chart in iteration order, while folder-local state in retired charts (`held[folder]`) is counted once per chart folder (`deploy.needs_adr` across that folder's files together) and matched across successor charts via `_unaccounted` augmenting paths (`tests/test_phase13_deploy_rules.py:236-331`).
- **`P13-R08` (`swerepo/chartrule.py:278-347`):** **Accept** for the multi-line quote and arithmetic tracking reported in `P13-R08`: `_places` now threads open quote/subshell state and `HERE_TEXT` vs `HERE_COUNTS` into `_counted`, catching multi-line `$(( ... ))` and `(( ... ))` while allowing `$((failed=0))` inside `<<'EOF'` and `((failed=0))` inside multi-line double quotes. Copilot's PR #67 follow-up in the same diff (`_cut_short` / `A_LOOP`) has an edge case in both directions; since `0.6.0` froze `hygiene/charts@1`, it is reported as `P14-F01` (before Phase 14) below so it can be fixed in `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` before `0.7.0` freezes `@2`.
- **Part B (`1b5a98f..120d3bf`, `ADR-20261226-c09a` and `ADR-20261226-c3bb`):** Checked `_design_wording` (rule 14 with one project, rule 15 after the services rule, `agents/block@8` migration via `swerepo update` preserving team edits) and `_offers` / `_say_offers` (terminal-only, suppressed under `--yes`, `--dry-run`, `--json`, `--only`, `update`, `add service`, empty plans, answered prompts, and the start menu's `"n"` to Helm). Clean; no findings on Part B.

#### Phase 14 design round 2 (`P14-D12` to `P14-D15`)

- **`P14-D12`:** **Accept** (with one subfolder-workspace follow-up in `P14-F03`). `node.has_code`, `node._left`, `node.can_test`, and `node._member_checks` (`swerepo/node.py:346-380, 743-775`) skip type/config-only and `not_covered` members, omit the test step only for untested members beside tested ones (while failing the test job via `script:test` on the first member if none can test), and drop the root workspace's jobs when no unlisted member with code remains. Forwarding `skipped` (`not_covered`) through `ci.workspace_kind` for subfolder workspaces is covered in `P14-F03`.
- **`P14-D13`:** **Accept.** `Uses.workspaces` (`swerepo/boundaries.py:223-246`) discovers Cargo, uv, npm, and pnpm workspaces directly from `self.files` even when the workspace root is not in `self.projects`, allowing listed members of the same workspace to share unlisted sibling packages while attributing outward crossings from unlisted members via `Uses.user`.
- **`P14-D14`:** **Accept** for Biome 2 (see `P14-F07` for Biome 1's `files.include` / `files.ignore` schema). Starter `biome.json` (`swerepo/start.py:714-721`) sets `files.includes` to `["**", "!!.github/swerepo", "!!.seamspec", "!!tests/seamspec", "!**/*.{md,yml,yaml}"]`, and `_biome_notes` (`swerepo/init.py:4190-4212`) warns existing Biome 2 projects in both the plan and `"What's left"`.
- **`P14-D15`:** **Accept.** `ci.seamspec_install` and `ci.seamspec_node_steps` (`swerepo/ci.py:2031-2051`) drive both `swerepo-ci.yml` (`guard=True`) and standalone `.github/workflows/seamspec.yml` (`guard=False`), and `check._seamspec_vitest` (`swerepo/check.py:2013-2031`) checks both workflows for drift.

---

### Strengths

1. **Zero shell-injection surface from `package.json` into workflows.** Recording checks as fixed tokens from `node.CHECKS` (`script:lint`, `tool:tsc-build`, `pinned:biome-lint`, `NodeMember.line`) and validating every deserialized field in `ci.Project._node_from` and `ci.NodeInstall.from_line` guarantees no untrusted string from `package.json` ever reaches YAML.
2. **Strict backward compatibility for non-Node repositories.** Shared `ci/*@8` fragments match `@7` byte for byte, `ci.workflow_version`, `ci.gitignore_version`, and `_dependabot_file` gate `@8`, `gitignore@4`, and `dependabot@5` strictly on Node presence, and all released snapshots (`0.1.0` through `0.6.0`) continue to match.
3. **Thorough locked invariants and AST parity checks.** The six new/replacement SeamSpec rules (`inv_8eff8dbe`, `inv_11f4c024`, `inv_8ac24419`, `inv_3e2d3610`, `inv_e57f67c7`, and critical `inv_8436cbe6`) test observable behaviour end to end, and `test_the_rule_reads_as_swerepo_does` (`tests/test_phase13_hygiene.py:57-73`) enforces AST-level parity between `globs.py`, `detect.py`, `node.py`, `boundaries.py`, and the bundled hygiene templates.
4. **Thoughtful starter ergonomics discovered by real tool trials.** Nested `biome.json` `"root": false`, `!!<subfolder>` exclusions, `vitest run --exclude "tests/seamspec/**"`, and stripping `node_modules` in `detect._git_files` before `.gitignore` is written prevent subtle multi-project collisions.

---

### Answers to "For the reviewer"

1. **What would you regret in the newly frozen templates?**
   Four items in templates that freeze at `0.7.0` should be fixed before tagging:
   - `ci/steps-node-pnpm@8` crashes on a UTF-8 BOM in `package.json`, fails on `devEngines.packageManager.version: "*"`, and doesn't `.trim()` `packageManager` (`P14-F02`).
   - `seamspec/hygiene-ci-tests@4` lets a listed workspace's `test-<workspace>` job pass with zero test commands when its remaining unlisted members are in `not_covered` or have no code (`P14-F03`).
   - `seamspec/hygiene-service-boundaries@2` skips all `tsconfig.json` `references` whenever `"files": []` (Vite's standard TypeScript layout) and misses crossings from a listed service into a root project `.` (`P14-F06`).
   - `seamspec/hygiene-charts@2` inherits `A_LOOP` from `chartrule.py`, rejecting ordinary multi-line `for ... \n do` loops with `continue` and missing `continue` after unquoted words matching `for ... do` (`P14-F01`).
   `ci/workflow@8`, `dependabot@5`, `gitignore@4`, `privacy@3`, `steps-seamspec-node@1`, `prepare-pr@8`, and `copilot-instructions@4` look solid as written.
2. **Day one (false-red repositories or jobs that pass while checking nothing):**
   - **Turns red on day one:** (a) pnpm projects with a UTF-8 BOM in `package.json` or `devEngines.packageManager.version: "*"` (`P14-F02`); (b) pnpm projects whose `lint` / `format:check` scripts invoke sub-scripts with pnpm's standard shorthand `pnpm lint:fmt` instead of `pnpm run lint:fmt`, where `init` misses Prettier/Biome and either omits `.prettierignore` / Biome notes or adds a second whole-repo `prettier --check .` step (`P14-F05`); (c) Prettier repositories once `docs/EARNED_SPEC.md` is generated, because `/docs/EARNED_SPEC.md` is missing from `.prettierignore` while `seamspec spec --check` requires its exact bytes, and Biome 1.x repositories that follow the Biome 2 `files.includes` instruction (`P14-F07`).
   - **Passes while checking nothing:** (a) a subfolder workspace whose remaining member is in `[projects] not_covered` gets `lint-<ws>` and `test-<ws>` jobs that run only `npm ci` (`P14-F03`); (b) `"lint": "pnpm lint:fix"` calling `"lint:fix": "biome check --write ."` or `"eslint --fix ."` slips past `changes_files`, modifying files in CI and exiting `0` (`P14-F05`).
3. **`hygiene/ci-tests@4` reading npm/pnpm commands without a shell:**
   The `shlex.split` command reader handles flags, `--`, `IDLE` / `IDLE_COMMANDS`, `--workspaces` / `-r`, `--if-present` gating, `working-directory:`, and multi-line `cd` cleanly. One gap lets a job with no test steps pass (`P14-F03`, when `_node_tests` returns `[]` for a listed workspace with no unlisted members left). On the strictness side, note that inline environment assignments (`NODE_OPTIONS=--max-old-space-size=4096 npm test`) and multi-package `cd a && npm test` lines before the last line of a `run: |` block are rejected (consistent with how `PYTEST`, `GO_TEST`, and `CARGO_TEST` expect step-level `env:` and `working-directory:`, so no change needed there unless you want to allow leading `KEY=VALUE` words).
4. **`pnpm-workspace.yaml` and `tsconfig.json` custom readers:**
   Both `node.pnpm_packages` and `node.read_jsonc` fail safe (`None`) on anchors, tags, multi-line flow lists, unquoted `!` exclusions, and malformed JSON rather than misreading them. The one edge case found is a leading UTF-8 BOM (`\ufeff`): `node._text` strips it with `utf-8-sig`, whereas `boundaries.Repository.text` reads with `utf-8`, causing `read_jsonc` to return `None` and skip boundary checks on a BOM-prefixed `tsconfig.json` (covered in `P14-F06`: `text.removeprefix("\ufeff")` inside `read_jsonc` makes it self-contained everywhere).
5. **Needless complexity (`node.py` and the ~3,600 lines across three hygiene rules):**
   Keep the three hygiene templates as static standalone files: SeamSpec runs them in the target repository's own `.venv` without `swerepo`, released template versions are immutable anyway, and `test_the_rule_reads_as_swerepo_does` (`tests/test_phase13_hygiene.py:57-73`) already enforces AST parity without a runtime template-assembly layer. Two small simplifications inside `swerepo/` itself are worth making (`P14-F04` and `P14-F08`): folding `ranged` into `outside` for pnpm removes `Runtime.ranged`, `Runtime.pnpm`, and the `moved` special case in `node.py`, and guarding `_stack_projects` when a Python root is present avoids building unused stack projects.

---

### Findings

#### P14-F01 · should-fix · before Phase 14: `chartrule._cut_short` rejects multi-line `for`/`while` loops and misses `continue` after unquoted words matching `for … do`

- **File and line:** `swerepo/chartrule.py:68, 380-393` and `swerepo/templates/seamspec/hygiene-charts/2.py:88, 400-413`.
- **What goes wrong:** In the post-`P13-R` follow-up (`a1d13a0..1b5a98f`), `A_LOOP = re.compile(r"\b(?:while|until|for|select)\b.*?\bdo\b")` requires `do` on the same line as the loop keyword and does not anchor the loop keyword to command position (`FIRST`). That causes errors in both directions:
  1. **Harmless edit refused:** When a team adds an ordinary multi-line loop inside the `charts` job (`for crd in "$chart"/crds/*` on one line, `do` on the next, `[ -f "$crd" ] || continue` inside), `_places` records `'for crd in "$chart"/crds/*'` in `place` without `do`. `A_LOOP.search(...)` fails to match it, so `loops` contains only `LOOP` (`while read -r chart ...`) and `_cut_short` rejects `[ -f "$crd" ] || continue` as leaving charts unchecked.
  2. **Lost check missed:** When a command before `; continue` contains the unquoted words `for` and `do` as ordinary arguments (for example `echo nothing for "$chart" to do; continue` placed before `check values.yaml`, where `_outside_text` leaves `echo nothing for  to do; continue`), `len(A_LOOP.findall(before)) > len(re.findall(r"\bdone\b", before))` evaluates to `1 > 0`, so `_cut_short` treats `continue` as belonging to an inline loop and returns `False` while every chart in `CHARTS` is skipped.
  (`hygiene/charts@1` is already frozen in `0.6.0`, so fix this in `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` before `0.7.0` freezes `@2`.)
- **How to show it:**
  Render a workflow with a chart (`_, wf = ci.render_workflow(store, inputs)`) and `linter = store.latest("deploy", "kube-linter").render({})`:
  1. Insert before `check values.yaml`:
     ```bash
     for crd in "$chart"/crds/*
     do
       [ -f "$crd" ] || continue
       ls "$crd"
     done
     ```
     `chartrule.problems(wf_multiline, linter, {"chart": ("service", set())})` returns ``['`[ -f "$crd" ] || continue` leaves something unchecked']``.
  2. Insert `echo nothing for "$chart" to do; continue` before `check values.yaml`:
     `chartrule.problems(wf_skipped, linter, {"chart": ("service", set())})` returns `[]`.
- **Concrete fix:**
  Match loop headers in `place` at command start without requiring `do` on the same line (`A_LOOP_BLOCK = re.compile(rf"{FIRST}(?:while|until|for|select)\b")`), and for same-line loops in `before` require both `FIRST` before the loop keyword and a command separator before `do` (`A_LOOP_INLINE = re.compile(rf"{FIRST}(?:while|until|for|select)\b[^;&|]*;\s*do\b")`). Mirror in `swerepo/templates/seamspec/hygiene-charts/2.py`.
- **Developer response:** **Fix, done another way.** Both directions reproduced, and a third one of mine: a loop that had already ended on an `if` line excused a `continue` after it. Your two patterns would still miss that one and `while …; do` after `then`, so there is no pattern any more: `_words` walks a line's words and says which are a command's first, and `_in_loop` counts the loops opened and closed by those words only. `_places` uses the same walk, so the two can't disagree. The same text is in `hygiene-charts/2.py`. 6 harmless edits and 6 weakening ones join the tests.

#### P14-F02 · blocker · `ci/steps-node-pnpm@8` crashes on a UTF-8 BOM, fails on `devEngines` version `"*"`, and ignores whitespace around `packageManager`

- **File and line:** `swerepo/templates/ci/steps-node-pnpm/8.yml:8-15` (compared with `swerepo/node.py:103-107, 461-469`).
- **What goes wrong:** `swerepo/node.py` accepts three valid `package.json` shapes as `pnpm` projects and writes `ci/steps-node-pnpm@8` into `swerepo-ci.yml` (and `seamspec.yml`), where the embedded Node script then fails in CI or installs the wrong version. Because `ci/steps-node-pnpm@8` freezes permanently once `0.7.0` ships, this cannot be patched in `@8` later:
  1. **UTF-8 BOM (`\ufeff`):** `node._text` (`swerepo/node.py:105`) decodes `package.json` with `encoding="utf-8-sig"`, stripping a BOM (common from Windows editors and PowerShell), so `swerepo init` succeeds. In `steps-node-pnpm/8.yml:8`, `JSON.parse(require("fs").readFileSync("package.json", "utf8"))` keeps `\ufeff` and throws `SyntaxError: Unexpected token '\ufeff'`.
  2. **`devEngines.packageManager` with `"version": "*"` (or `"x"` / `"X"`):** Enforcing pnpm without pinning a version (`{"devEngines": {"packageManager": {"name": "pnpm", "version": "*"}}}`) is accepted by `node._named_manager`, but `steps-node-pnpm/8.yml:12` requires `/[0-9]/.test(version)` and exits `1` (`package.json names a pnpm that is not a version or a range`).
  3. **Surrounding whitespace in `packageManager`:** `node._named_manager` (`swerepo/node.py:464`) strips `packageManager` (`named.partition("@")[0].strip()`), whereas `/^pnpm@(.+)$/.exec(fields.packageManager ?? "")` on line 10 does not `.trim()` first, so `" pnpm@10.6.0 "` misses the regex and silently installs `PIN` (`12.30.1`) instead of `10.6.0`.
- **How to show it:**
  Write a `package.json` in a temporary directory and run `node.manager(d, ".", ["package.json"])` alongside the `node --input-type=commonjs -e '...'` snippet from `swerepo/templates/ci/steps-node-pnpm/8.yml` (`PIN=12.30.1`):
  - `b'\xef\xbb\xbf{"packageManager": "pnpm@10.6.0"}\n'` → `node.manager` returns `('pnpm', '')`, Node exits `1` with `SyntaxError`.
  - `b'{"devEngines": {"packageManager": {"name": "pnpm", "version": "*"}}}\n'` → `node.manager` returns `('pnpm', '')`, Node exits `1` with `package.json names a pnpm that is not a version or a range`.
  - `b'{"packageManager": " pnpm@10.6.0 "}\n'` → `node.manager` returns `('pnpm', '')`, Node prints `12.30.1` instead of `10.6.0`.
- **Concrete fix:**
  In `swerepo/templates/ci/steps-node-pnpm/8.yml`:
  1. Strip a leading BOM before parsing: `require("fs").readFileSync("package.json", "utf8").replace(/^\uFEFF/, "")`.
  2. Trim `fields.packageManager` before matching: `/^pnpm@(.+)$/.exec((fields.packageManager ?? "").trim())?.[1]`.
  3. If `version` after stripping `+...` and trimming is `""`, `"*"`, `"x"`, or `"X"`, fall back to `process.env.PIN` before the character/digit check.
- **Developer response:** **Fix**, all three, as you suggest: the BOM is stripped, `packageManager` is trimmed, and an empty version, `*`, `x` or `X` falls back to the pin. The tests run the step's own script with Node and compare it with what `node.manager` says of the same file. The rendered workflows pass zizmor again.

#### P14-F03 · blocker · `ci.workspace_kind` omits `skipped` (`not_covered`), causing `check` to fail on covered subfolder workspaces and `init` to write empty CI jobs that pass `hygiene/ci-tests@4`

- **File and line:** `swerepo/ci.py:1343-1351`, `swerepo/check.py:1167`, `swerepo/init.py:1650, 1674`, and `swerepo/templates/seamspec/hygiene-ci-tests/4.py:837-847`.
- **What goes wrong:** Unlike `ci.root_stack` (`swerepo/ci.py:1354`), `init._root_other` (`swerepo/init.py:1805`), and `cli._check_started` (`swerepo/cli.py:1097`), `ci.workspace_kind` (`swerepo/ci.py:1349`) calls `node.has_own_work(root, folder, listed, files)` without `skipped` (`[projects] not_covered`). In a repository with a workspace in a subfolder (e.g. `front/package.json` with `"workspaces": ["apps/*", "packages/*"]`), once every member with code is either in `listed` (`front/apps/web`) or in `not_covered` (`front/packages/legacy`, as SWERepo's own guidance recommends):
  1. `swerepo check` (`swerepo/check.py:1167`) sees `ci.workspace_kind(...) is None` and fails with blocking `MISSING` (`ci.projects:front`: `front/ not covered by any required check`), advising `--projects front/apps/web,front`.
  2. Following that advice, `init._listed_projects` (`swerepo/init.py:1650`) also calls `ci.workspace_kind` without `ctx.not_covered`, so it accepts `front` instead of refusing it — and `node.read` (which *does* pass `ctx.not_covered`) gives `front` `checks = []` and `members = []`, writing `lint-front`, `test-front`, and `test-macos-front` jobs into `swerepo-ci.yml` that run **only `npm ci`** and pass green while checking and testing nothing.
  3. In `swerepo/templates/seamspec/hygiene-ci-tests/4.py:837-847` (frozen once `0.7.0` ships), `_node_tests` returns `[]` when `set(members) & set(listed)` is non-empty and `left` is empty (`[] or [][:1]` is `[]`). `_problems` (`line 901`) then iterates `for folder, members in []:` and reports `[]` (no problems) on a `test-front` job in `ci-ok` that runs zero test commands.
- **How to show it:**
  In a temporary git repo with `front/package.json` (`{"workspaces": ["apps/*", "packages/*"]}`), `front/package-lock.json`, `front/apps/web/{package.json,src/a.js,src/a.test.js}` (with `test` and `lint` scripts), and `front/packages/legacy/{package.json,src/old.js}`:
  1. Run `init.apply(init.make_plan(r, only=["ci"], hosts=[], projects=["front/apps/web"]), r)` and add `not_covered = ["front/packages/legacy"]` under `[projects]` in `.swerepo.toml`.
  2. `run_check(r, only=["ci"])` reports blocking `MISSING` on `ci.projects:front` (`front/ not covered by any required check`).
  3. Run `init.apply(init.make_plan(r, only=["ci"], hosts=[], projects=["front", "front/apps/web"]), r)`: `.github/workflows/swerepo-ci.yml` now contains `lint-front`, `test-front`, and `test-macos-front` whose only `run:` step is `npm ci`, and `hygiene-ci-tests/4.py`'s `_problems(wf, _expected(r))` returns `[]`.
- **Concrete fix:**
  1. Add `skipped: Iterable[str] = ()` to `ci.workspace_kind` and pass `skipped` into `node.has_own_work(root, folder, listed, files, skipped)`; forward `ctx.not_covered` / `skipped` at all three call sites (`swerepo/init.py:1650, 1674` and `swerepo/check.py:1167`), updating the refusal message on `init.py:1652` to match `init.py:1806` (`"whose packages with code are all listed or named as not covered"` when `skipped` contributed, or in general).
  2. In `swerepo/templates/seamspec/hygiene-ci-tests/4.py:845-846`, if `left` is empty for a listed workspace folder (for example if its last unlisted member was deleted or moved to `not_covered` while the workspace remained in `[projects] listed`), return `[(folder, False)]` rather than `[]`, so no expected `test-<project>` job can ever pass the rule without running a test command.
- **Developer response:** **Fix**, both parts, and a third. `workspace_kind` takes the folders not covered, and its three callers give them; the refusal says "whose members are all listed or not covered". In `ci-tests@4` a listed workspace with nothing left to test is held to its own test command, so a job that runs only the install no longer passes. Added: a workspace that is *already* listed when its last other member goes stays listed until somebody changes it, so `check` now says so (a warning) and gives the `swerepo init --projects …` command without it.

#### P14-F04 · should-fix · `node.runtime` misses new registry dependencies in pnpm workspaces when a workspace member shares the name (and falsely flags deleting that member)

- **File and line:** `swerepo/node.py:895-942` (`Runtime`, `Runtime.added_since`, `_entries`, `runtime`) and `swerepo/prrules.py:444-449`.
- **What goes wrong:** In pnpm (v9+), a plain version range without `workspace:` (such as `"pino": "^9.0.0"` or `"@org/logger": "^1.0.0"`) is fetched from the external npm registry even when a workspace member has the same `"name"`. `_entries` (`swerepo/node.py:935`) nevertheless classifies every non-`workspace:` dependency matching a member name as `ranged` rather than `outside` for both npm and pnpm, and `Runtime.added_since` (`swerepo/node.py:908`) checks only `before.tied & self.ranged` when `self.pnpm` is `True`:
  1. **Missed new outside dependency:** In a pnpm workspace containing an internal package whose `"name"` is `"pino"` (or `"@org/logger"`), a PR that adds `"dependencies": {"pino": "^9.0.0"}` (from the npm registry, no `workspace:`) to `services/api/package.json` puts `"pino"` in `self.ranged`. Because `"pino"` was not in `before.tied`, `added_since` returns `set()` and `swerepo check --base main` asks for no ADR.
  2. **False positive when deleting an unused member:** Conversely, if `services/api/package.json` already had `"pino": "^9.0.0"` (from the registry) on `main`, and a PR deletes the unused `packages/pino` folder without touching `services/api/package.json`, `"pino"` moves from `before.ranged` into `self.outside`, and `swerepo check --base main` falsely reports `new dependency pino in services/api needs an ADR`.
- **How to show it:**
  Create a git repo on `main` with `pnpm-workspace.yaml` (`packages/*`, `services/*`), `pnpm-lock.yaml`, `packages/pino/package.json` (`{"name": "pino", "version": "0.1.0"}`), and `services/api/package.json` (`{"name": "@org/api", "dependencies": {}}`), initialized with `only=["docs", "ci"], projects=["services/api"]`:
  - Branch `feat/add-pino` adding `"dependencies": {"pino": "^9.0.0"}` to `services/api/package.json` → `run_check(r, base="main")` emits no `pr.dependencies` finding.
  - Commit `"dependencies": {"pino": "^9.0.0"}` on `main`, branch `feat/rm-local-pino`, and remove `packages/pino/` → `run_check(r, base="main")` reports `MISSING` on `pr.dependencies.services/api` (`new dependency pino in services/api needs an ADR`).
- **Concrete fix:**
  Pass `pnpm = _uses_pnpm(root, workspace)` into `_entries`: when `not pnpm`, a plain range matching `members` is internal (like `tied`); when `pnpm`, a plain range (or `catalog:`) is `outside` at both revisions. Switching `workspace:*` (`before.tied`) to `^1.0.0` (`self.outside`), adding a brand-new `^1.0.0` (`self.outside - before.outside`), and deleting a same-named workspace member (already in `before.outside`) then all work with `self.outside - before.outside` alone, and `Runtime.ranged`, `Runtime.pnpm`, and `moved` can be deleted.
- **Developer response:** **Fix, with one difference.** `ranged`, `pnpm` and `added_since` are gone: a dependency is from outside or it isn't, and the rule compares the two sets. The difference is that pnpm does link a member by a plain version when it is told to, so `links_members` reads `link-workspace-packages` (`.npmrc`) and `linkWorkspacePackages` (`pnpm-workspace.yaml`), and takes a `packageManager` before `pnpm@9`, where it was the default, as linked. Without that, those repositories would be asked for an ADR for their own packages. `.npmrc` is read at the base revision too, so turning linking off counts as what it is. The boundary check had the same question and now uses the same answer, in `hygiene-service-boundaries/2.py` too. pnpm's defaults and settings are from its documentation: not run.

#### P14-F05 · should-fix · `node._expanded` misses pnpm shorthand script calls (`pnpm <script>`) and `-s` / `--silent` flags, breaking Prettier/Biome detection and `--fix` filtering

- **File and line:** `swerepo/node.py:605, 614-626`.
- **What goes wrong:** `_RUNS = re.compile(r"\b(?:npm|pnpm)\s+(?:run|run-script)\s+([\w:.-]+)")` only expands sub-scripts invoked with literal `npm run <name>` or `pnpm run <name>` with no flags in between. Idiomatic pnpm scripts invoke sibling scripts without `run` (`"lint": "pnpm lint:code && pnpm lint:fmt"`, `"test": "pnpm test:unit"`), and both managers accept `-s` / `--silent` (`npm -s run lint:fmt`, `pnpm run -s lint:fmt`). Because `_expanded` does not follow those calls into `known = scripts(data)`:
  1. **Duplicate whole-repo Prettier step or missing `.prettierignore` / Biome notes:** With `"lint": "pnpm lint:code && pnpm lint:fmt"` and `"lint:fmt": "prettier --check ."` (plus `.prettierrc`), `choose_checks` sees `"prettier" not in linted` and adds a redundant `tool:prettier` (`pnpm exec prettier --check .` over the whole repo, even if `lint:fmt` checked `src/`); without `.prettierrc`, `node.uses(..., "prettier")` returns `False`, so `init` omits `.prettierignore` and CI fails on SWERepo's files on day one (likewise `biome_formats` misses `"lint": "pnpm check:biome"` calling `"biome ci ."`).
  2. **Repairing scripts run in CI and pass cleanly:** With `"lint": "pnpm lint:fix"` and `"lint:fix": "biome check --write ."` (or `"eslint --fix ."`), `changes_files(_expanded(data, "lint"))` returns `False`, so CI runs `pnpm run lint`, which rewrites files in place and exits `0`.
  3. **Missed Vitest SeamSpec collision note:** With `"test": "pnpm test:unit"` and `"test:unit": "vitest run"`, `seamspec_component.vitest_takes_rules` returns `False` and never warns that `pnpm test` runs `tests/seamspec/`.
- **How to show it:**
  - `node._script({"scripts": {"lint": "pnpm lint:fix", "lint:fix": "biome check --write ."}}, "lint")` returns `('script:lint', [])` instead of `('', ['its lint script changes files, so CI doesn\'t run it'])`.
  - In a repo with `pnpm-lock.yaml`, `eslint.config.js`, `.prettierrc`, and `scripts = {"test": "pnpm test:unit", "test:unit": "vitest run", "lint": "pnpm lint:code && pnpm lint:fmt", "lint:code": "eslint .", "lint:fmt": "prettier --check ."}` (without `.prettierrc` for the missing-`.prettierignore` variant), `node.choose_checks` adds `tool:prettier` alongside `script:lint` (or without `.prettierrc`, `init` writes no `.prettierignore`), and `ssc.vitest_takes_rules` returns `False`.
- **Concrete fix:**
  In `_expanded` (`swerepo/node.py:614-626`), match `(?:(?P<mgr>npm|pnpm)(?:\s+(?:--silent|-s))*\s+(?:(?P<run>run(?:-script)?)(?:\s+(?:--silent|-s))*\s+)?(?P<name>[\w:.-]+))` and enqueue `m["name"]` when `m["name"] in known` and (`m["run"]` is present or `m["mgr"] == "pnpm"`). Checking `m["name"] in known` ensures built-in pnpm commands (`pnpm exec`, `pnpm install`) are never mistaken for scripts.
- **Developer response:** **Fix.** `_RUNS` follows `npm run`, `npm run-script` and `pnpm run` with `-s` or `--silent` before or after the word, and `pnpm <name>` without it. As before, only a name in the project's own scripts is followed, so `pnpm exec`, `pnpm --filter web fix` and `npm fix` aren't taken for one. All three consequences you list are tested.

#### P14-F06 · should-fix · `boundaries._tsconfig` and `_imports` miss cross-service `references` when `"files": []` (Vite default) and crossings into a root Node project

- **File and line:** `swerepo/boundaries.py:49, 103-107, 374-410, 489-491`, `swerepo/node.py:114-121`, and `swerepo/templates/seamspec/hygiene-service-boundaries/2.py:216-223, 516, 840-876, 956-958`.
- **What goes wrong:** Three boundary-detection gaps affect both `swerepo check` and `hygiene/service-boundaries@2` (which freezes at `0.7.0`):
  1. **Service `tsconfig.json` with `"files": []` (Vite's standard layout):** `_tsconfig` (`swerepo/boundaries.py:387`) reads `references` only when `data.get("files") != []`. Vite (`create-vite` 5.3+) generates every TypeScript app's `services/web/tsconfig.json` as a solution file with `{"files": [], "references": [{"path": "./tsconfig.app.json"}, {"path": "./tsconfig.node.json"}]}`. If `services/web/tsconfig.json` adds `{"path": "../api"}`, `_tsconfig` drops all `references` and reports no crossing. A solution `tsconfig.json` only lists projects *inside its own folder* (`_around(folder, path)`), never a sibling service outside `folder`.
  2. **Crossings from a listed service into a root project (`.`):** `_around(outer, folder)` (`swerepo/boundaries.py:489-491`) returns `True` whenever `outer == "."`. When the repository root `.` is itself a project (e.g. a root monolith plus `--projects services/worker`):
     - In `_tsconfig` (`line 393`), `"references": [{"path": "../.."}]` and `"paths": {"@root/*": ["../../*"]}` resolve `path = "."`, hit `_around(".", "services/worker") == True`, and are skipped.
     - In `_imports` (`line 405`), `_around(found, folder) and _SETTINGS.search(target.rpartition("/")[2])` exempts any target matching `_SETTINGS` (`^\.|\.(?:config|base|shared|preset|setup|workspace|json)(?:\.|$)`) anywhere inside the root project — including application code and data inside `src/`, such as `import users from "../../src/users.json"` or `import { secretLogic } from "../../src/billing.shared.ts"`. Shared repository settings (`../../eslint.config.js`, `../../vitest.shared.ts`) live directly in the enclosing folder `found`, not inside a root project's `src/`.
  3. **UTF-8 BOM in `tsconfig.json`:** `boundaries.Repository.text` (`line 105`) decodes with `encoding="utf-8"` (unlike `node._text`'s `utf-8-sig`), so `read_jsonc` returns `None` on a BOM-prefixed `tsconfig.json`.
- **How to show it:**
  1. In a repo with `services/api/{package.json,tsconfig.json,src/index.ts}` and `services/web/tsconfig.json` containing `{"files": [], "references": [{"path": "./tsconfig.app.json"}, {"path": "../api"}]}`, `boundaries.crossings(r, ["services/api", "services/web"], [], files)` returns `[]`.
  2. In a repo with root project `.` (`package.json` with `start` script, `src/users.json`, `src/billing.shared.ts`) and listed service `services/worker` whose `tsconfig.json` has `{"compilerOptions": {"paths": {"@root/*": ["../../*"]}}, "references": [{"path": "../.."}]}` and whose `src/run.ts` imports `../../src/users.json` and `../../src/billing.shared.ts`, `boundaries.crossings(r, [".", "services/worker"], [], files)` returns `[]`.
- **Concrete fix:**
  1. In `node.read_jsonc`, strip `text = text.removeprefix("\ufeff")` before `_JSONC.sub`.
  2. In `_tsconfig`, keep `references` even when `data.get("files") == []`, and skip a `references` entry only when `data.get("files") == []` (with no `"include"`) *and* the resolved target lies strictly inside `folder` (`_around(folder, path) and path != folder` — a root/workspace solution config listing projects below it). For `paths` and `references`, don't skip `path == "."` via `_around(path, folder)` when `.` is in `self.projects` and `folder != "."`.
  3. In `_imports`, exempt an enclosing folder's settings file only when its resolved path sits directly in `found` (`(resolved.rpartition("/")[0] or ".") == found`) rather than inside `src/` or another subfolder of `found`.
  4. Sync `swerepo/templates/seamspec/hygiene-service-boundaries/2.py` with the updated functions.
- **Developer response:** **Fix**, all three, with two differences.
  - A tsconfig with `"files": []` and no `include` still has its references *inside its own folder* left out, and any other counts.
  - The root as a project: `references` and `paths` into it are crossings now. A *member of the root's own workspace* may still point its tsconfig at the workspace's root, as its packages are built that way; its imports by path into the root's code are reported.
  - Settings are exempt only when the file sits in a folder around the importing one, so `src/users.json` and `src/billing.shared.ts` are crossings. You suggested "directly in the other project's folder"; with that, `services/vitest.shared.ts`, used by two services, would be reported when the root is a project. It is any folder around the importer instead.
  - `read_jsonc` strips the BOM itself. `hygiene-service-boundaries/2.py` is regenerated from the same code.

#### P14-F07 · should-fix · `.prettierignore` omits `docs/EARNED_SPEC.md`, Biome 1.x receives Biome 2 `files.includes` syntax, and `check` drops `ci.seamspec-excluded:*` when a workspace member is listed

- **File and line:** `swerepo/init.py:4171-4212`, `swerepo/node.py:1055-1104`, `swerepo/check.py:1056-1059`.
- **What goes wrong:**
  1. **`docs/EARNED_SPEC.md` omitted from `.prettierignore` (`swerepo/init.py:4171-4187`):** `_laid_out` collects `[files]` and `[blocks]` records plus `{".seamspec", "tests/seamspec", ".github/swerepo"}`, omitting `docs/EARNED_SPEC.md` (which has `a.record = None`). Once rules are approved and `seamspec spec --out docs/EARNED_SPEC.md` writes `docs/EARNED_SPEC.md`, CI's `seamspec` job runs `seamspec spec --check docs/EARNED_SPEC.md` (requiring exact generated bytes) while CI's `lint` job runs `prettier --check .` (which fails on `docs/EARNED_SPEC.md`'s long lines / unescaped angle brackets such as `test-<project>`). Neither job can pass if the other does. (Also note: on day one, starter files like `docs/OBSERVABILITY.md` — whose tables use unpadded `|---|---|---|---|---|` — aren't in `.prettierignore` because they become the team's files; adding a `before_merge` step to run `prettier --write` on newly created starter `.md`/`.yaml` files when CI runs Prettier avoids a day-one red setup PR on repos with custom `.prettierrc` rules like `proseWrap: "always"` or `singleQuote: true`.)
  2. **Biome 1.x given Biome 2's `files.includes` and `!!` syntax (`swerepo/node.py:1066-1080`, `swerepo/init.py:4205-4210`):** `biome_left` detects Biome 1 (`old = isinstance(files, dict) and bool({"include", "ignore"} & set(files))`), yet passes `includes = None` to `_biome_reads` — ignoring Biome 1's `files.include` and `files.ignore` lists (so `{"files": {"include": ["src/**"], "ignore": ["dist"]}}` is misread as formatting the entire repository) — and tells the user to `add "!!.github/swerepo", "!!.seamspec", "!!tests/seamspec" to files.includes in biome.json`. Biome 1 rejects `files.includes` as an unknown schema key and does not support `!!`; in Biome 1, exclusions belong in `files.ignore` without `!`.
  3. **Root workspace with a listed member loses `ci.seamspec-excluded:*` (`swerepo/check.py:1056-1059`):** `_node_projects` passes `project.checks` to `node.reads_locked(ctx.root, project.checks, ctx.detection.files)`. As soon as any member of a root workspace is listed (`--projects apps/web`), the root project's `project.checks` becomes `[]` (its checks live in `project.members`), so `reads_locked` receives `[]` and stops warning that running Biome, Prettier, or ESLint at the root locally will rewrite locked rules in `.seamspec/` or `tests/seamspec/`.
- **How to show it:**
  1. Run `init.apply(init.make_plan(r, hosts=[]), r)` on a Node repo with `"prettier"` in `devDependencies` and `"format:check": "prettier --check ."`: `.prettierignore` lists `/.seamspec/` and `/tests/seamspec/` but not `/docs/EARNED_SPEC.md`.
  2. Run `init.make_plan(r, hosts=[])` on a Node repo with `@biomejs/biome` `^1.9.4` and `biome.json` = `{"files": {"include": ["src/**"], "ignore": ["dist"]}}`: `plan.before_merge` instructs `add "!!.github/swerepo", "!!.seamspec", "!!tests/seamspec" to files.includes in biome.json`.
  3. In a root npm workspace (`workspaces: ["apps/*", "packages/*"]`) with `@biomejs/biome`, `biome.json` = `{}`, `.seamspec/config.toml`, `tests/seamspec/inv_1.test.ts`, listed `apps/web`, and unlisted `packages/common`, run `init` with `only=["ci"], projects=["apps/web"]` and then `run_check(r, only=["ci"])`: no `ci.seamspec-excluded:biome` finding is emitted.
- **Concrete fix:**
  1. Include `standard.EARNED_SPEC` in `files` in `_laid_out` (alongside `.seamspec` and `tests/seamspec`), and when `init` creates starter `.md`/`.yaml` files inside a project where `node.uses(..., "prettier")` is `True`, mention formatting those starter files with Prettier in `plan.before_merge`.
  2. In `biome_left`, when `old` is `True` (`includes is None`), evaluate Biome 1's `files.include` (if a list of strings, only matching paths are read) and `files.ignore` (any matching glob is skipped), return plain paths without `!!`, and name `files.ignore` instead of `files.includes` in `_biome_notes` and `reads_locked`.
  3. In `check._node_projects` (`swerepo/check.py:1057`), pass `[check for _, check in ci.node_steps(project)["lint"]]` (or combine `project.checks` with the root's own `choose_checks(ctx.root, ".")[0]`) into `node.reads_locked`.
- **Developer response:** **Fix**, all three, and your note on starter files.
  1. `/docs/EARNED_SPEC.md` is in the block. Starter files: reproduced with the real Prettier 3.8.1, which refuses `docs/OBSERVABILITY.md` with its default settings already. "Before merging" now gives the command, with the files' names, where CI runs Prettier's check. Run as printed, it turns `prettier --check .` green.
  2. Biome 1 is recognised by its own settings (`files.include`, `files.ignore`), else by `$schema`, else by the version in `package.json`. Its two lists are read, and the advice names plain paths under `files.ignore`. It is not told about Markdown and YAML, which it doesn't read. From Biome's documentation: 1.x was not run here.
  3. `check` uses the root's own tools when its jobs moved to its members, so the warning stays.

#### P14-F08 · suggestion · Guard `init._stack_projects` when Python owns the root, and fold `Runtime.ranged` out of `node.py`

- **File and line:** `swerepo/init.py:1754-1759` and `swerepo/node.py:895-942`.
- **What goes wrong:** In `_stack_projects` (`swerepo/init.py:1755-1758`):
  ```python
  root, _ = _root_other(ctx, ci.install_command(ctx.root)[0], ctx.listed)
  ...
  folders = (ctx.listed or _found_stack_folders(ctx)) if root is None else ctx.listed
  ```
  When the repository root holds a Python project (`ci.install_command(ctx.root)[0]` is not `None`) and `--projects` was not given (`ctx.listed == []`), `root` (`_root_other`) is `None`, so `_stack_projects` falls back to `_found_stack_folders(ctx)` and populates `ci.Project` entries for unlisted Go, Rust, and Node subfolders even though the repository is not rootless and CI gives those subfolders no jobs. `compute_values` masks this with `[] if at_root else found_here`, but `_biome_notes` and `_prettier_ignores` (`swerepo/init.py:4196, 4222`) iterate `_stack_projects(ctx).values()` directly. Checking `if root is None and install is None` in `_stack_projects` keeps `_stack_projects` aligned with `_found_stack_folders`'s contract ("With no root project and none listed"), and pairing it with `P14-F04`'s removal of `Runtime.ranged` trims `node.py` as well.
- **How to show it:**
  In a repo with root `pyproject.toml` (`[project]\nname = "app"\nrequires-python = ">=3.12"\n`) and an unlisted `web/package.json` (`{"prettier": {}, "devDependencies": {"prettier": "3"}}`), `_stack_projects(ctx)` returns `{"web": Project(folder="web", stack="node", ...)}` even though `web` is unlisted and gets no CI jobs (and if a managed file or adopted ADR folder lies under `web/`, `_prettier_ignores` writes `web/.prettierignore` for a project whose CI doesn't run Prettier).
- **Concrete fix:**
  Bind `install = ci.install_command(ctx.root)[0]` on line 1755 of `swerepo/init.py` and change line 1758 to `folders = (ctx.listed or _found_stack_folders(ctx)) if root is None and install is None else ctx.listed`.
- **Developer response:** **Fix**, as suggested. `_stack_projects` no longer returns unlisted folders beside a Python root, and `Runtime.ranged` went with P14-F04.

---

### Verdict (code round 1)

**Not ready for a pull request yet:**

- **Before Phase 14 (`a1d13a0..120d3bf`):** `P13-R07`, `P13-R08`, and Part B (`ADR-20261226-c09a` and `ADR-20261226-c3bb`) are accepted; fix `P14-F01` in `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` before `0.7.0` freezes `hygiene/charts@2`.
- **Phase 14 (`4d6a7b4..2ede922`):** `P14-D12` to `P14-D15` are accepted, and the core architecture and six locked rules are in strong shape. Before opening the pull request (and before freezing `@8`, `ci-tests@4`, `service-boundaries@2`, and `charts@2` in `0.7.0`), fix the two blockers (`P14-F02`, `P14-F03`) and the four Phase 14 `should-fix` items (`P14-F04` to `P14-F07`).

---

## Developer response (code round 1)

All eight findings reproduced before anything was changed, and all eight fixed: none pushed back, none deferred. Four are done differently from your suggestion (F01, F03, F04, F06); the reasons are under each finding. Please look at those first.

### What was run

- The full test suite (exit 0), ruff, `swerepo privacy`, the ADR index, `docs/EARNED_SPEC.md` and the 45 locked rules.
- New tests in `tests/test_phase14_review.py` (59) and 12 more edits for the charts rule in `tests/test_phase13_hygiene.py`.
- 52 deliberate breakages of the new code. Six weren't caught at first by the test files I ran: two were caught by other existing tests, three needed a new test, and one showed a condition that did nothing, now removed.
- The real Prettier 3.8.1 on a repository `swerepo init` had just set up, before and after the printed command.
- zizmor on the workflows with Node that the release snapshot renders: no findings.

### Three tests changed

They stated what the findings changed, so please check that none is weaker:

- `test_versions_are_never_taken_for_paths` read `Runtime.ranged`, which is gone. It still asserts the outside names, and that nothing is unreadable.
- `test_biome_1_names_what_it_ignores_and_reads_no_markdown` expected `!!tests/seamspec` for Biome 1, and now expects `tests/seamspec`.
- One test's made-up `package.json` gave every tool version `1`, which now means Biome 1. It says `2`.

### Not verified here

- pnpm's linking settings and Biome 1 are from their documentation: neither behaviour was run.
- Nothing has run on GitHub yet. The trial is next, after this review.

### Two of your verdicts to look at again

- **`P14-D15`** is accepted for `seamspec_install` and the vitest steps, but D15 was about starting a project *inside a pnpm workspace* (Change G.3, G.5, G.6). The code is in `swerepo/start.py`. Could you confirm the verdict for that?
- **`P13-R08`**'s text describes the multi-line arithmetic. R08 itself was about the words after `in` in a `for` loop being read as names the loop changes. Could you confirm that one too?

---

## Reviewer findings (code round 2)

### What was run, read, and couldn't be checked

- **Ran locally (on `332b6b1`, branch `phase-14/design`):**
  - Full automated suite: `pytest -n auto -p no:randomly -o addopts="" -q` (`2,774 passed, 1 skipped`), `ruff check .` (clean), `ruff format --check .` (366 files formatted), `swerepo privacy` (clean), and `seamspec verify --all` (`45 invariant(s) passed`).
  - Independent reproductions in a temporary directory outside the repository (removed afterwards) for all eight Round 1 findings (`P14-F01` to `P14-F08`), `P14-D15`, and `P13-R08` — including running `ci/steps-node-pnpm@8`'s embedded CommonJS snippet directly with real `node` (`26.10.0`) across BOM-prefixed, whitespace-padded, `+sha512`, and `*` / `x` / empty `devEngines` manifests, and executing `hygiene-ci-tests/4.py`, `hygiene-service-boundaries/2.py`, and `hygiene-charts/2.py` directly against temporary git repositories.
- **Read from code and tool documentation (not executed with the external binaries):**
  - pnpm's `link-workspace-packages` (`.npmrc`), `linkWorkspacePackages` (`pnpm-workspace.yaml`), and pre-v9 default linking semantics, and Biome 1.x's `files.include` / `files.ignore` schema (`pnpm`, `biome`, `tsc`, `vitest`, `jest`, and `prettier` are not installed on `PATH` in this review environment).
- **Couldn't check here:**
  - Live execution of `swerepo-ci.yml` and `seamspec.yml` on GitHub Actions runners, and live `--start typescript` package downloads against `registry.npmjs.org` (offline review).

---

### Verdicts on Round 1 findings (`P14-F01` to `P14-F08`)

- **`P14-F01` (`swerepo/chartrule.py:69, 279-321, 404-405`; `swerepo/templates/seamspec/hygiene-charts/2.py:88, 298-340, 423-424`):** **Accept** (with one follow-up in **`P14-F10`** below). Replacing `A_LOOP` regexes with `_words` and `_in_loop` is cleaner and stronger than the two-regex suggestion: we verified on a rendered `charts` workflow that multi-line `for crd in "$chart"/crds/* \n do … [ -f "$crd" ] || continue` passes, `echo nothing for "$chart" to do; continue` fails, and a loop already closed on an `if` line (`if for x in a; do true; done; then \n continue`) also fails. See **`P14-F10`** for using the same `_words` walk in `_cut_short` (and `REPLACED`) so single-line `case` arms (`deploy/charts/api) continue ;;`) cannot slip past `AT_START` before `hygiene/charts@2` freezes.
- **`P14-F02` (`swerepo/templates/ci/steps-node-pnpm/8.yml:8-12`):** **Accept.** Re-tested the template's CommonJS snippet with real Node `26.10.0`: UTF-8 BOMs are stripped, `packageManager` is trimmed, `+sha512…` build metadata is stripped, and `""`, `"*"`, `"x"`, and `"X"` fall back to `process.env.PIN` while `"pnpm@latest"` and URL/path specs still exit `1`.
- **`P14-F03` (`swerepo/ci.py:1343-1354`, `swerepo/init.py:1650-1654, 1675`, `swerepo/check.py:1169-1178`, `swerepo/templates/seamspec/hygiene-ci-tests/4.py:839-848`):** **Accept.** Re-tested all three paths in temporary repositories: (1) a subfolder workspace whose remaining member is in `[projects] not_covered` reports `OK` in `swerepo check` and is refused by `init --projects`; (2) emptying `test-front` in `swerepo-ci.yml` now fails `hygiene/ci-tests@4` via `or [folder]`; and (3) the extra non-blocking warning in `check._projects_covered` when an *already-listed* workspace loses its last unlisted member prints `swerepo init --projects front/apps/web`, which we ran verbatim and confirmed removes `lint-front` / `test-front` cleanly and leaves `check` and `hygiene/ci-tests@4` green.
- **`P14-F04` (`swerepo/node.py:280-294, 911-973`, `swerepo/prrules.py:378-383, 448`, `swerepo/boundaries.py:355, 500-516`, `swerepo/templates/seamspec/hygiene-service-boundaries/2.py:354-368, 839, 984-1000`):** **Accept** (with one metadata follow-up in **`P14-F09`** below). Removing `Runtime.ranged`, `Runtime.pnpm`, and `added_since` in favour of `links_members` is strictly better than assuming pnpm never links plain versions: it handles `.npmrc` (`link-workspace-packages=true|deep|false`), `pnpm-workspace.yaml` (`linkWorkspacePackages`, taking precedence over `.npmrc` as pnpm 10 does), and `packageManager: "pnpm@8.x"` consistently across both `prrules` (reading `.npmrc` at `merge_base` too) and `boundaries` / `hygiene-service-boundaries@2`. Verified all six combinations in temporary repositories. See **`P14-F09`** for adding `"**/.npmrc"` to `HYGIENE["service-boundaries"].scope_paths`.
- **`P14-F05` (`swerepo/node.py:622-625`):** **Accept.** Re-tested `_RUNS` / `_expanded`: `pnpm fix`, `pnpm -s fix`, `pnpm run --silent fix`, `npm run -s fix`, and `npm --silent run fix` are all expanded when the target name is in `scripts`, while `npm fix`, `pnpm exec fix`, and `pnpm --filter web fix` are left alone. Prettier detection, `--write`/`--fix` filtering, and `vitest_takes_rules` all work through pnpm shorthand calls.
- **`P14-F06` (`swerepo/boundaries.py:374-415`, `swerepo/node.py:118`, `swerepo/templates/seamspec/hygiene-service-boundaries/2.py:216, 858-899`):** **Accept.** Both differences from our suggestion are right and verified against temporary repositories and `hygiene-service-boundaries/2.py`:
  1. Allowing `"files": []` (without `"include"`) to omit only `references` inside its own folder catches Vite solution `tsconfig.json` files referencing `../api` or `../..`, while still letting a root solution `tsconfig.json` list projects below it and letting a member of the root's own workspace reference or alias its workspace root (`path in self.workspaces.get(self.package(folder), ())`) without excusing relative source imports or `../../src/*` path mappings into root code.
  2. Exempting `_SETTINGS` in *any* folder around the importer (`_around(kept or ".", folder)`) rather than only directly inside the target project's root preserves shared config files like `services/vitest.shared.ts` when `.` is also a project, while catching `../../../src/users.json` and `../../../src/billing.shared.ts` because `src` does not wrap `services/web`. `read_jsonc` also strips `\ufeff` directly.
- **`P14-F07` (`swerepo/init.py:4186-4190, 4207-4214, 4240-4249`, `swerepo/node.py:1030-1135`, `swerepo/check.py:1056-1061`):** **Accept.** Re-tested all three parts: `/docs/EARNED_SPEC.md` is in `.prettierignore` and `plan.before_merge` prints the exact `prettier --write …` command for newly created team-owned files (and omits it once they exist); Biome 1 is detected from `files.{include,ignore}`, `$schema`, or `package.json` and receives plain `files.ignore` entries without `!!` or Markdown/YAML exclusions; and `check._node_projects` falls back to `node.choose_checks(ctx.root, ".")[0]` when a root workspace's checks moved to `project.members`, preserving `ci.seamspec-excluded:*`.
- **`P14-F08` (`swerepo/init.py:1757-1762`):** **Accept.** Verified that an unlisted Node subfolder beside a Python root no longer enters `_stack_projects` or receives a stray `.prettierignore`, while `--projects web` still includes it.

---

### Re-checked earlier verdicts (`P14-D15` and `P13-R08`)

- **`P14-D15` (starting a project inside a pnpm workspace — `swerepo/start.py:98-128, 376-385, 438-458, 827-836, 927-929`, `swerepo/cli.py:876-889`, `tests/test_phase14_start.py:287-307`):** **Accept.** Confirmed against the actual starter implementation in `swerepo/start.py`: `Step.tool` and `tool_for` pick `"pnpm"` inside a pnpm workspace (so `npm` need not be installed), `_node_add` runs `pnpm add --save-dev --lockfile-only …` in external staging without touching the repository on failure, `_stage` removes any staged lock/workspace file before moving the package in, `_settle` refreshes the workspace root's `pnpm-lock.yaml` via `pnpm install --lockfile-only`, and folders not covered by `pnpm-workspace.yaml` (or unreadable workspace globs) are refused before writing anything.
- **`P13-R08` (words after `in` in a `for` loop in `chartrule._changes` — `swerepo/chartrule.py:76-80, 368-375`, `swerepo/templates/seamspec/hygiene-charts/1.py` and `2.py`):** **Accept.** Confirmed in `_changes` and `CHANGED`: `for(?=(?P<each>\s+\w+))` binds `match["each"]` strictly to the single loop variable immediately following `for`, and `match["each"] or match["named"]` prevents words after `in` from being scanned. Re-tested on a rendered `charts` job: `for sub in files templates chart failed; do … done` passes, while `for chart in nothing; do … done` is rejected.

---

### Check of the three modified tests

Checked all three in `git diff 24a7caf 332b6b1`; none is weaker than before:

1. **`test_versions_are_never_taken_for_paths`** (`tests/test_phase14_dependencies.py:223-226`): previously asserted `found.outside | {n for _, n in found.ranged} == {"a", "b", "c", "@shop/ui"} and not found.bad`. With `@shop/ui` in the npm workspace (`linked` internal package) and `Runtime.ranged` removed, asserting `found.outside == {"a", "b", "c"} and not found.bad` proves both that none of the four version specs (`1.2.3`, `^1.2.0`, `~1.2.0`, `>=1.0 <2.0`) was misparsed as a path/unreadable entry *and* that `@shop/ui` was recognized as internal rather than outside.
2. **`test_biome_1_names_what_it_ignores_and_reads_no_markdown`** (`tests/test_phase14_smaller.py:145-148`): strengthened to assert Biome 1's actual plain path `"tests/seamspec"` (instead of Biome 2's `"!!tests/seamspec"`) while keeping `"docs/adr/"` excluded so Markdown is still proved unread, complemented by the 10-case `test_biome_1_is_told_in_its_own_words` matrix in `tests/test_phase14_review.py:293-312`.
3. **`_app`** (`tests/test_phase14_smaller.py:27-28`): bumping the fixture's dummy version string from `"1"` to `"2"` keeps the Biome 2 tests testing Biome 2 now that `"1"` selects Biome 1, while Biome 1 is tested dedicatedly in `tests/test_phase14_smaller.py:145` and `tests/test_phase14_review.py:293`.

---

### Check of the four templates that freeze at `0.7.0`

- **`swerepo/templates/ci/steps-node-pnpm/8.yml`:** Clean.
- **`swerepo/templates/seamspec/hygiene-ci-tests/4.py`:** Clean.
- **`swerepo/templates/seamspec/hygiene-service-boundaries/2.py`:** Template code is clean and AST-identical to `swerepo/`; see **`P14-F09`** for the rule's `scope_paths` metadata in `swerepo/seamspec_component.py`.
- **`swerepo/templates/seamspec/hygiene-charts/2.py`:** One gap in `_cut_short` / `REPLACED` where `AT_START` was kept instead of `_words`; see **`P14-F10`**.

---

### Findings

#### P14-F09 · should-fix · `HYGIENE["service-boundaries"].scope_paths` omits `**/.npmrc` after `P14-F04` taught `service-boundaries@2` to read `.npmrc`

- **File and line:** `swerepo/seamspec_component.py:148-150` (compared with `swerepo/node.py:283-290, 911` and `swerepo/templates/seamspec/hygiene-service-boundaries/2.py:64, 357-364`).
- **What goes wrong:** `P14-F04` added `.npmrc` (`node.NPMRC`) to `links_members` in `swerepo/node.py` and `swerepo/templates/seamspec/hygiene-service-boundaries/2.py` (as well as `node.READ_FOR_RUNTIME` and `prrules._Base`), so whether a plain version range in a pnpm workspace (`"pino": "^1.0.0"`) counts as a service-boundary crossing now depends on `link-workspace-packages` in `.npmrc`. However, `HYGIENE["service-boundaries"].scope_paths` in `swerepo/seamspec_component.py:148-150` still lists `"**/package.json"` and `"**/pnpm-workspace.yaml"` without `"**/.npmrc"`. Once `swerepo init` or `swerepo update` proposes `service-boundaries@2` and the owner locks it, `scope_paths` is frozen into `.seamspec/invariants/inv_*.json`: a change that edits `.npmrc` (or `front/.npmrc`) to add `link-workspace-packages=true` turns an existing plain-version entry into a cross-service link without touching `package.json`, yet SeamSpec's file-scoped checks (`seamspec context`, pre-commit verification on changed paths) do not match `.npmrc` to the rule.
- **How to show it:**
  Run:
  ```python
  from swerepo import seamspec_component as ssc
  from swerepo.globs import Glob

  scopes = ssc.HYGIENE["service-boundaries"].scope_paths
  assert any(Glob(s).matches(".npmrc") for s in scopes)
  ```
  It fails (`False`) for both `".npmrc"` and `"front/.npmrc"`.
- **Concrete fix:**
  Add `"**/.npmrc"` alongside `"**/pnpm-workspace.yaml"` in `HYGIENE["service-boundaries"].scope_paths` (`swerepo/seamspec_component.py:149`), and add `"**/.npmrc"` to `test_the_rule_is_run_again_when_a_file_it_reads_changes` (`tests/test_phase14_boundaries.py:339-341`).
- **Developer response:** **Fix**, as suggested: `**/.npmrc` is in the rule's scope, and in the test.

#### P14-F10 · should-fix · `chartrule._cut_short` (and `REPLACED`) still uses `AT_START` instead of `_words`, missing single-line `case` arms (`deploy/charts/api) continue ;;`) in `hygiene/charts@2`

- **File and line:** `swerepo/chartrule.py:67-70, 279-286, 397-407, 428` and `swerepo/templates/seamspec/hygiene-charts/2.py:87-90, 298-305, 416-426, 447`.
- **What goes wrong:** `P14-F01` introduced `_words(bare)` so `_places` and `_in_loop` walk command-initial words identically — including `word.endswith(")") and not re.search(r"[$<>]\(", word)` after a `case` pattern (`deploy/charts/api)`) and `opens` after `elif`, `if`, `while`, `until`, `!`, and `time`. However, `_cut_short` and `REPLACED` still match command starts with `AT_START = r"(?:^|[;&|({]\s*|\b(?:then|else|do)\s+)"` (which omits `case`-arm `)` and `elif`/`!`/`time`/`command`/`builtin`). As a result, while a multi-line `case` arm is caught, an ordinary single-line `case` arm inside the `charts` loop skips charts (or exits `0` early) with zero findings:
  ```bash
  case "$chart" in
    deploy/charts/api) continue ;;
  esac
  ```
  (and likewise `case "$chart" in *) exit 0 ;; esac` or `elif continue; then`). Because `swerepo/templates/seamspec/hygiene-charts/2.py` freezes permanently once `0.7.0` is released, aligning `_cut_short` (and `REPLACED`) with `_words` now closes this gap before `@2` ships.
- **How to show it:**
  Render a workflow with a chart (`plan = init.make_plan(r, hosts=[], helm="3", charts={".": "service"})`), take `wf` and `linter`, and insert before `helm lint`:
  ```bash
  case "$chart" in
    *) continue ;;
  esac
  ```
  `chartrule.problems(edited, linter, {"chart": ("service", set())})` returns `[]` (and likewise for `*) exit 0 ;;`).
- **Concrete fix:**
  Include `"command", "builtin"` in `opens` in `_words` (matching `FIRST`), have `_words` iterate `re.finditer(r"[;&|]+|[^\s;&|]+", bare)` (or add a helper yielding `(word, first, match.end())`), and use that same walk in `_cut_short` (checking `first and word in ("return", "continue", "break", "exit", "exec")`, slicing `bare[:end]` and `bare[end:]`) and for `REPLACED` (`any(first and word in ("alias", "trap", "eval") for word, first in _words(bare))`), removing `CUT_SHORT` and `REPLACED`. Mirror in `swerepo/templates/seamspec/hygiene-charts/2.py`.
- **Developer response:** **Fix**, on `_words` as you suggest, with some differences. Matching the word exactly would still miss `*)continue;;`, `exec>log`, `X=1 continue` and `command -p exit 0`, so `_words` now also gives where each word starts, and a pattern is matched at each command's first word. It allows assignments, `command` and `builtin` before the name, and a redirect right after it. `command` and `builtin` are not in `opens`: after them bash doesn't read `for` as its own, so `command for; continue` would have passed as a loop. Three more while there: a `case` arm's pattern ends at its `)` also with no space after it, `function f {` opens a block, and a command such as `exit-note` isn't taken for `exit`. All three made a harmless edit be refused before.

#### P14-F11 · suggestion · Duplicate item number `2.` in `SWEREPO-SPEC.md` Appendix A (`0.35 → 0.36`)

- **File and line:** `SWEREPO-SPEC.md:984-986`.
- **What goes wrong:** Under `### 0.35 → 0.36`, inserting `2. **Gemini's code review, round 1**` above `2. **Copilot is asked about needless complexity**` left two consecutive items numbered `2.`.
- **How to show it:** Read lines 984–986 of `SWEREPO-SPEC.md` (`1.`, `2.`, `2.`).
- **Concrete fix:** Renumber line 986 from `2. **Copilot is asked about needless complexity**` to `3. **Copilot is asked about needless complexity**`.
- **Developer response:** **Fix.** Renumbered.

---

### Verdict (code round 2)

**Not ready for a pull request yet — two small fixes left (`P14-F09` and `P14-F10`), plus optional `P14-F11`:**

All eight Round 1 findings (`P14-F01` to `P14-F08`) — including the four alternative designs in `F01`, `F03`, `F04`, and `F06` — are **accepted**, none of the three modified tests was weakened, `ci/steps-node-pnpm@8` and `seamspec/hygiene-ci-tests@4` are clean, and both re-checked verdicts (`P14-D15` and `P13-R08`) are **accepted**. Add `"**/.npmrc"` to `HYGIENE["service-boundaries"].scope_paths` (`P14-F09`) and switch `_cut_short` / `REPLACED` onto `_words` in `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` before `0.7.0` freezes `@2` (`P14-F10`), and Phase 14 will be ready for a pull request.

---

## Developer response (code round 2)

All three findings reproduced and fixed. Thank you for the second look at `P14-D15` and `P13-R08`.

- The old and new readings compared on 370 generated lines (37 shapes, 10 commands): 59 more are refused, and one is no longer, `function f { return; }`, which leaves only the team's own function.
- 15 more lines must fail the charts rule, and 7 more harmless edits must pass.
- **A correction to round 1:** some of its deliberate breakages were of the rule's template, and the test that compares the template with SWERepo's own code caught those whatever they did. Repeated without that test, with this round's, three got past. Each has a test now.
- The full test suite (exit 0), ruff, `swerepo privacy`, the ADR index, `docs/EARNED_SPEC.md` and the 45 locked rules.

---

## Reviewer findings (code round 3)

### What was run, read, and couldn't be checked

- **Ran locally (on `c41596d`, branch `phase-14/design`):**
  - Full automated suite: `pytest -n auto -p no:randomly -o addopts="" -q` (`2,774 passed, 1 skipped`), `ruff check .` (clean), `ruff format --check .` (366 files formatted), `swerepo privacy` (clean), and `seamspec verify --all` (`45 invariant(s) passed`).
  - Independent reproductions in a temporary directory outside the repository (removed afterwards) for `P14-F09`, `P14-F10`, and `P14-F11`, plus a 28-case two-direction probe of `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` (and a `/bin/bash` verification of dynamic loop scoping when `continue` runs inside a helper function), and an in-memory validation of the concrete fixes in **`P14-F12`** and **`P14-F13`** against all 49 `HARMLESS` and 67 `WEAKER` tests in `tests/test_phase13_hygiene.py`.
- **Read from code and tool documentation (not executed with external binaries):**
  - pnpm linking settings and Biome 1.x configuration semantics from Round 2 (`pnpm`, `biome`, `tsc`, `vitest`, `jest`, and `prettier` are not installed on `PATH` here).
- **Couldn't check here:**
  - Live execution of `swerepo-ci.yml` and `seamspec.yml` on GitHub Actions runners, and live `--start typescript` package downloads against `registry.npmjs.org` (offline review).

---

### Verdicts on Round 2 findings (`P14-F09` to `P14-F11`)

- **`P14-F09` (`swerepo/seamspec_component.py:147`, `tests/test_phase14_boundaries.py:340`):** **Accept.** Re-ran our `Glob` check against `HYGIENE["service-boundaries"].scope_paths`: both `".npmrc"` and `"front/.npmrc"` now match `"**/.npmrc"`.
- **`P14-F10` (`swerepo/chartrule.py:69-72, 281-298, 411-412, 444, 495`; `swerepo/templates/seamspec/hygiene-charts/2.py:88-91, 300-317, 430-431, 463, 514`):** **Accept** on the `_words` + `_named` design for mid-line commands and single-pattern `case` arms (with two follow-ups in **`P14-F12`** and **`P14-F13`** below before `hygiene/charts@2` freezes). Matching `_NAMED` at each `first` word's offset in `_words` — while keeping `command` and `builtin` out of `opens` so `command for; continue` cannot fake a loop, and using `(?![^\s;&|<>])` so `exit-note` is not mistaken for `exit` — cleanly catches `deploy/charts/api) continue ;;`, `*)continue;;`, `*) exit 0 ;;`, `X=1 continue`, `command -p exit 0`, and `exec>log`, all re-verified in a temporary repository.
- **`P14-F11` (`SWEREPO-SPEC.md:984-986`):** **Accept.** Verified `### 0.35 → 0.36` in Appendix A is now numbered `1.`, `2.`, `3.`.

---

### Check of `_words` with `_places` and `_in_loop`, and of the changed tests

- **`_words` interaction with `_places` and `_in_loop`:**
  - `function one { ls; }`, multi-line `function two {\n ls\n}`, `function three() { ls; }`, `function three () { ls; }`, and `helper() { ls; }` all open `{` as a block in `_places` and pop cleanly on `}`, while `echo function check exit` leaves `names` `False` because `function` was not at `first`.
  - Single-pattern `case` arms with or without a space after `)` (`y)continue;;`, `a)if [ -f x ]; then`, `(y) continue ;;`), command substitutions (`echo $(date) exit`), `[[ ( -d a || -d b ) ]]`, and array assignments (`extra=(--debug)`) all read cleanly in `_places` and `_in_loop`.
  - Multi-alternative `case` patterns separated by `|` (`done|service)`, `if|else)`, `done|for|*) continue ;;`) split on `|` in `_words`, which corrupts `_places` and `_in_loop` whenever an alternative before `)` is a shell keyword — reported in **`P14-F13`**.
- **Changed tests (`git diff a323b09 c41596d -- tests/`):** Only two test files changed (`tests/test_phase13_hygiene.py` added 7 `HARMLESS` and 15 `WEAKER` cases with no deletions or relaxed assertions; `tests/test_phase14_boundaries.py:340` strictly added `"**/.npmrc"` to the required subset). No test became weaker.

---

### Findings

#### P14-F12 · should-fix · `exit`, `exec`, and dynamic `continue` inside a top-level `if`, `case`, or helper function bypass `chartrule._never_reached` (and multi-line helper `return` inside `LOOP` is refused)

- **File and line:** `swerepo/chartrule.py:409-420, 446, 495` and `swerepo/templates/seamspec/hygiene-charts/2.py:428-439, 465, 514`.
- **What goes wrong:**
  1. **Early script exit missed (`place` gate + index-0 `exits` check):** In `_never_reached` (`chartrule.py:446`), `_cut_short(bare, place)` is gated by `and (not place or place[0] in (REPORT, CHECK, LOOP))`, and in `_script_problems` (`chartrule.py:495`), `exits` checks `re.match(r"exit(?![^\s;&|<>])", bare)` (matching only at index `0` of `bare`). Whenever a team adds a multi-line `if`, `case`, or helper function at top level (for example before `while read -r chart ...` to skip chart checks on pull requests or branches), `place[0]` is `'if ...; then'`, `'case ... in'`, or `'preflight() {'` — none of which is in `(REPORT, CHECK, LOOP)`. As a result:
     - `case "${GITHUB_REF:-}" in` / `  refs/pull/*) exit 0 ;;` / `esac` ends the job green before checking any chart, with `problems = []`;
     - `if [ "${GITHUB_EVENT_NAME:-}" = pull_request ]; then` / `  [ -n "$CHARTS" ] && exit 0` (or `command exit 0`, or `exec true`) / `fi` ends the job green with `problems = []`;
     - `preflight() {` / `  [ -n "$CHARTS" ] && exit 0` / `}` / `preflight` (or `skip_it() {\n  continue\n}` called from inside `LOOP`, where `/bin/bash`'s dynamic loop scoping skips the caller's `while read` iteration) also passes with `problems = []`.
     Outside a subshell `(...)` (whose contents `_outside_text` already strips from `bare`), `exit` and `exec` terminate the entire script from any `place`.
  2. **Harmless multi-line helper `return` inside `LOOP` refused:** Conversely, if a team defines a multi-line helper function inside `LOOP` (`helper() {\n  [ -d "$1" ] || return 0\n  ls "$1"\n}`), `place` on `[ -d "$1" ] || return 0` is `(LOOP, "helper() {")`, so `place[0]` is `LOOP` while `_cut_short` (`line 413`) only checks `FUNCTION.match(bare)` on the `return` line itself, rejecting the helper's `return 0` with ``'`[ -d "$1" ] || return 0` leaves something unchecked'``.
- **How to show it:**
  Render a workflow with a chart (`plan = init.make_plan(r, hosts=[], helm="3", charts={".": "service"})`), take `wf` and `linter`, and insert before `while read -r chart kind enforce files; do`:
  ```bash
  case "${GITHUB_REF:-}" in
    refs/pull/*) exit 0 ;;
  esac
  ```
  (or `if [ -n "$CHARTS" ]; then\n  [ -n "$CHARTS" ] && exit 0\nfi`, or `if [ -n "$CHARTS" ]; then\n  exec true\nfi`). `chartrule.problems(edited, linter, {chart_path: ("service", set())})` returns `[]`. Inserting `helper() {\n  [ -d "$1" ] || return 0\n  ls "$1"\n}\nhelper "$chart"` before `check values.yaml` returns ``['`[ -d "$1" ] || return 0` leaves something unchecked']``.
- **Concrete fix:**
  1. In `_cut_short(bare, place)`, let `return` check the innermost enclosing function across `(*place, bare)` rather than only `bare` (`funcs = [b for b in (*place, bare) if FUNCTION.match(_outside_text(b, [])[0])]` and `if funcs and funcs[-1] not in (REPORT, CHECK): continue`), keep the existing `loops` check for `break`/`continue` (which already excuses a team loop anywhere and catches a bare `continue` inside a top-level function), and never excuse `exit` or `exec`.
  2. In `_never_reached` (`chartrule.py:446`), drop `and (not place or place[0] in (REPORT, CHECK, LOOP))` so it becomes `if _cut_short(bare, place):`.
  3. In `_script_problems` (`chartrule.py:495`), match `exits` with `any(_named(EXIT, bare))` (`EXIT = re.compile(_NAMED.format("exit"))`) instead of `re.match(...)`. Mirror in `swerepo/templates/seamspec/hygiene-charts/2.py`.
- **Developer response:** **Fix**, points 1 and 2 as you suggest: `return` is judged by the innermost function it is in, and `exit`, `exec`, `continue` and `break` count wherever they are. Point 3 isn't needed once point 2 is in: every `exit` but the script's own last line is then refused by `_cut_short`. I tried it, and a breakage of that line alone changed nothing. The old line stays for its clearer message, which two tests ask for.

#### P14-F13 · should-fix · `_words` splits `|`-separated `case` patterns (`done|service)`, `done|for|*) continue ;;`) as commands, and `FIRST` treats words after `$(…)` as assignments (`echo $(date) chart=$chart`)

- **File and line:** `swerepo/chartrule.py:73, 281-291` and `swerepo/templates/seamspec/hygiene-charts/2.py:92, 300-310`.
- **What goes wrong:**
  1. **`|` inside a `case` arm pattern (`chartrule.py:286`):** `_words` tokenizes `bare` with `r"[;&|]+|[^\s;&|)]*\)|[^\s;&|)]+"`, splitting on `|` even before an unmatched `)` that closes a `case` pattern (`pat1|pat2)` or `pat1 | pat2)`). Each alternative before the last is yielded as its own word with `first = True`:
     - *Harmless edit refused:* Any `case` arm inside the script whose `|`-separated pattern includes a word matching a shell block keyword (`done|service)`, `fi|cron)`, `if|else)`, `for|service)`, `case|other)`) makes `_places` pop the enclosing `case` block early or push a phantom block, shifting `place` for the rest of the script and failing with ``"`check values.yaml` is moved, or doesn't always run"``.
     - *Lost check missed:* Pairing a closing word and a loop word in one `case` arm (`case "$chart" in\n  done|for|*) continue ;;\nesac`) pops `case` on `done`, pushes a phantom `for` block on `for` (popped by `esac` so all `KEPT` placements remain intact), and makes `_in_loop(before)` return `True`, allowing `continue` to skip every chart in `CHARTS` with `problems = []`.
  2. **Bare `\)\s*` in `FIRST` (`chartrule.py:73`):** Unlike `_words` (`line 291`), which excludes `$()`, `<()`, and `>()` via `not re.search(r"[$<>]\(", word)`, `FIRST` still uses bare `\)\s*`. After `_outside_text` collapses `$(date)` to `$()`, `CHANGED` matches after `$() ` as a new command start and rejects ordinary unquoted log lines such as `echo $(date) chart=$chart` or `echo $(date +%T) kind=$kind` with ``'`echo $(date) chart=$chart` changes what the loop checks, or its result'``.
- **How to show it:**
  Against a rendered `charts` workflow (`wf`, `linter`, `charts_map`):
  - Insert `case "$status" in\n  done|service) echo "ok" ;;\nesac` before `check values.yaml` → refuses with ``["`check values.yaml` is moved, or doesn't always run", …]``.
  - Insert `echo $(date) chart=$chart` before `check values.yaml` → refuses with ``['`echo $(date) chart=$chart` changes what the loop checks, or its result']``.
  - Insert `case "$chart" in\n  done|for|*) continue ;;\nesac` before `check values.yaml` → passes with `[]`.
- **Concrete fix:**
  1. Because `_outside_text` collapses every matched `(...)` pair so its closing `)` is immediately preceded by `(`, any unmatched `)` in `bare` closes a `case` pattern. Match a `case` pattern (including `|`-separated alternatives) as a single token in `_words`:
     ```python
     _PIECE = r"(?:[^\s;&|()]|\(\))+"
     _TOKEN = re.compile(rf"[;&|]+|{_PIECE}(?:\s*\|(?!\|)\s*{_PIECE})*\)|{_PIECE}|\)")
     ```
     and check `not re.search(r"[$<>]\(\)$", word)` for `first`.
  2. In `FIRST` (`chartrule.py:73`), change `\)\s*` to `(?<![$<>]\()\)\s*` so `CHANGED`, `LET`, `REPORTS`, `FOR_ONE`, and `TO_FAIL` don't treat arguments after `$(...)` as a new command. Mirror both in `swerepo/templates/seamspec/hygiene-charts/2.py`.
- **Developer response:** **Fix**, both parts, with your patterns. One thing more in `_WORD`'s neighbourhood: `CHARTS=${CHARTS/a service enforce/}`, which drops a chart, was taken for a setting of one command (`x=y command`) because of the spaces in `${ }`. `_VALUE` reads `${…}` whole now.

---

### Verdict (code round 3)

**Not ready for a pull request yet — fix `P14-F12` and `P14-F13` in `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py` before `0.7.0` freezes `@2`:**

`P14-F09`, `P14-F10`'s `_words` + `_named` approach, and `P14-F11` are **accepted**, and everything outside `chartrule.py` / `hygiene-charts/2.py` is clean and ready. Closing the top-level block `exit`/`exec` gate (`P14-F12`) and `|`-separated `case` patterns + `$(...)` in `FIRST` (`P14-F13`) will make `hygiene/charts@2` ready to freeze and Phase 14 ready for a pull request.

---

## Developer response (code round 3)

Both findings reproduced and fixed. This was the third round with gaps in the same reader, so this time I didn't stop at your examples: the rule's answer was compared with what bash does.

- **How:** the rendered script runs in bash with two charts and stand-ins for `helm`, `kubeconform`, `kube-linter` and `jq`, once with every check passing and four times with one failing. An edit loses something when a check no longer runs, or its failure no longer fails the job.
- **Generated edits:** 1,440 (24 shapes, 15 commands, 4 places). Two kinds are lost in bash and missed by the rule: `until continue; do`, and `read` in a subshell inside the loop, which takes a line meant for the loop. Neither is something a team would write, so the rule stays as it is for them. What it refuses without need is mostly `continue` or `break` outside any loop.
- **Written by hand:** 65 edits a team might make, in 3 places. One was missed, the `${CHARTS/…}` above, and is fixed. What is still refused without need is refused on purpose: `exit 1`, `trap`, `exec`, `set +e`, `alias`.
- 7 more lines must fail the charts rule, and 7 more harmless edits must pass. 15 deliberate breakages of the change are each caught, without the test that compares the two copies.
- The full test suite (exit 0), ruff, `swerepo privacy`, the ADR index, `docs/EARNED_SPEC.md` and the 45 locked rules.

The comparison was run with macOS's bash 3.2. GitHub's runners have bash 5, which the trial uses.

---

## Reviewer findings (code round 4)

### What was run, read, and couldn't be checked

- **Ran locally (on `63d61ab`, branch `phase-14/design`):**
  - Full automated suite: `pytest -n auto -p no:randomly -o addopts="" -q` (`2,774 passed, 1 skipped`), `ruff check .` (clean), `ruff format --check .` (366 files formatted), `swerepo privacy` (clean), `seamspec verify --all` (`45 invariant(s) passed`), and `swerepo check` (clean).
  - Real-bash stand-in harness in a temporary directory outside the repository (removed afterwards): rendered `swerepo-ci.yml` and `.github/swerepo/kube-linter.yaml` for a two-chart repository (`services/api/chart` as `service` with `values.yaml` + `values-prod.yaml`, and `jobs/nightly/chart` as `cron` with `values.yaml`), put executable stand-ins for `helm`, `kubeconform`, and `kube-linter` on `PATH` alongside `/usr/bin/jq`, and ran 35 edited workflows 8 times each under `/bin/bash` `3.2.57` (1 all-passing run checking every tool call and probe exclusion + 7 failure-injection runs across `helm lint`, `helm template`, `kubeconform` invalid JSON and non-zero exit, and `kube-linter` on both charts and `values-prod.yaml`), comparing `/bin/bash`'s actual outcome against both `swerepo/chartrule.py` and `swerepo/templates/seamspec/hygiene-charts/2.py`.
- **Read from code and tool documentation (not executed with external binaries):**
  - Bash 5.x features not present in macOS's `/bin/bash` `3.2.57` (no `bash` 5 binary is installed on this machine): tested 14 Bash 4/5 constructs (`;&`, `;;&`, `${kind,,}`, `${chart^^}`, `|&`, `&>`, `&>>`, `declare -A`, `declare -g`, `declare -n`, `mapfile`, `printf -v`, `shopt -s globstar`) directly against `chartrule.py` / `hygiene-charts/2.py` and Bash 5's documented semantics; plus pnpm linking settings and Biome 1.x configuration semantics from earlier rounds.
- **Couldn't check here:**
  - Live execution of `swerepo-ci.yml` (under GitHub's `ubuntu-latest` Bash 5 runner) and `seamspec.yml` on GitHub Actions, and live `--start typescript` package downloads from `registry.npmjs.org` (covered by the upcoming GitHub trial).

---

### Verdicts on Round 3 findings (`P14-F12` and `P14-F13`)

- **`P14-F12` (`swerepo/chartrule.py:415-419, 452, 501`; `swerepo/templates/seamspec/hygiene-charts/2.py:434-438, 471, 520`):** **Accept.**
  - Re-ran all Round 3 reproductions in the `/bin/bash` stand-in harness and against `chartrule.problems` / `hygiene-charts/2.py`: top-level `case "${GITHUB_REF:-}" in refs/pull/*) exit 0 ;; esac`, `if [ -n "$CHARTS" ]; then [ -n "$CHARTS" ] && exit 0; fi`, `if [ -n "$CHARTS" ]; then exec true; fi`, and `maybe_skip() { continue; }` called inside `LOOP` are all caught, while a multi-line team helper with `return 0` defined inside `LOOP` (`has_crds() { [ -d "$1/crds" ] || return 0; … }`) passes.
  - Checked leaving out point 3 (`exits` on `chartrule.py:501`): confirmed. Once `_never_reached` runs `if _cut_short(bare, place):` unconditionally, every `exit` anywhere in the script other than `line == RESULT` (`exit "$failed"`) is already rejected by `_cut_short`. We also tested inserting a duplicate `exit "$failed"` line earlier in the script: inside a block (`if true; then\n exit "$failed"\nfi`) it fails `KEPT[RESULT] == ()`, and at top level (`place == ()`) it starts at index `0` and fails `exits != [RESULT]` on line 502 with `"the script doesn't end with its result"`. Nothing gets past.
- **`P14-F13` (`swerepo/chartrule.py:74-76, 282-296`; `swerepo/templates/seamspec/hygiene-charts/2.py:93-95, 301-315`):** **Accept.**
  - Re-verified `WORDS` and `FIRST` in `/bin/bash` and against `chartrule`: harmless `case` arms with `|`-separated shell keywords (`done|fi|if|for) … ;;`, `done | x ) ls ;;`, `( fi | for ) ls ;;`) and unquoted command-substitution log lines (`echo $(date -u +%H:%M:%S) chart=$chart kind=$kind`) pass, while `case "$chart" in done|for|*) continue ;; esac` is rejected.
  - Checked the `_VALUE` change (`r"\w+\+?=(?:\$\{[^}]*\}|\$(?!\{)|[^\s;&|$])*\s+"`): verified against `CHARTS=${CHARTS/jobs\/nightly\/chart cron enforce/}`, `CHARTS=${CHARTS/a b/} ; ls`, `CHARTS=${CHARTS/a b/} > /dev/null`, `FOO=${BAR:-a b} failed=0`, and `FOO=$BAR failed=0` (all rejected), alongside harmless per-command environment prefixes `name=${chart/a b/c} ls`, `chart=${chart:-a b} ./ours.sh`, and `FOO=$BAR chart=$chart ./ours.sh` (all allowed).

---

### Real-bash check, the two left-out cases, and the changed tests

- **Agreement on the two cases left as they are (`until continue; do` and `read` in a subshell inside `LOOP`):** **Agree.** Both reproduced in our `/bin/bash` harness, and neither is something a team would plausibly write by accident or as an ordinary shortcut.
- **Unusual edge cases noted without a finding:** Beyond `until continue; do` and `(read -r …)` inside `LOOP`, the only discrepancies between bash and `chartrule` we could construct are similarly contrived shell curiosities that no team would write inadvertently — draining `LOOP`'s standard input into an untracked name (`read -r dummy` with no `<` / `<<<` redirection), putting a file-descriptor redirect on a bare variable assignment with no command (`failed=0 2>/dev/null`, which `FOR_ONE` treats as `x=y command`), nesting inner `{…}` alongside spaces inside an unquoted parameter expansion (`CHARTS=${CHARTS/{a} b/}`), mutating `failed` indirectly through a Bash 4.3+ nameref (`declare -n ref=failed; ref=0`), and, in the harmless direction, shadowing a `READ` name in a helper function with `declare chart="$1"` rather than idiomatic `local chart="$1"` (whereas `local -r chart="$1"` and `declare -A seen=()` on a new name both pass). Leaving the rule free of extra machinery for these is the right trade-off.
- **Changed tests (`git diff 4f4f9ce 63d61ab -- tests/`):** Only `tests/test_phase13_hygiene.py` changed, adding 7 `HARMLESS` and 7 `WEAKER` cases with no removals or relaxed assertions. No test became weaker.

---

### Findings

None.

---

### Verdict (code round 4)

**Ready for a pull request.**

All 13 findings across Rounds 1–3 (`P14-F01` to `P14-F13`), along with the re-checked `P14-D15` and `P13-R08` items, are **accepted** and verified. The templates that freeze in `0.7.0` (`ci/workflow@8`, `ci/steps-node-pnpm@8`, `github/dependabot@5`, `security/gitignore@4`, `seamspec/hygiene-ci-tests@4`, `seamspec/hygiene-service-boundaries@2`, `seamspec/hygiene-charts@2`, and `seamspec/hygiene-privacy@3`) are in strong shape for the GitHub trial and pull request.

---

## Developer response (code round 4)

Nothing to answer: no findings, and all 13 earlier ones are accepted. The review is closed. The unusual lines you list stay as they are, for the reason you give. The trial on GitHub is next, with the owner's yes, then the pull request.

---

## Developer summary (the trial on GitHub, review P14-T)

**Scope.** You last saw Phase 14 at `0d53fef`. This is everything since: eight fixes from a trial on GitHub, before the pull request.

```bash
git diff 0d53fef 2031f4d -- . ':!CODE_REVIEW.md'
```

**The trial.** A private repository, set up with this branch's `swerepo`: a pnpm workspace whose `apps/web` uses a built `packages/common`, `services/mail` (npm, jest, no linter), `services/orders` (Python, uv), and a root `biome.json` that leaves `services` out.

### What it found, and the fixes

| # | What went wrong | Fix |
|---|---|---|
| 1 | The privacy scan and `hygiene/privacy@3` refused jest's `package-lock.json`: npm copies a package's deprecation message into it, its author's address included | An address on a deprecation line of `package-lock.json`, `npm-shrinkwrap.json` or `pnpm-lock.yaml` is allowed (`privacy.lock_note`). Other kinds, and other lines, are still reported |
| 2 | `check --ci` warned on every pull request that pnpm isn't on "this machine's" `PATH`; `golangci-lint` too, since 0.5.0 | The tools are asked about only in a person's `check` (`check._stack_tools`) |
| 3 | A locked rule in TypeScript about a workspace package passed locally and failed in a fresh clone: the `seamspec` job built nothing | The job builds the packages others use, in order (`ci.NodeInstall.builds`, recorded with its inputs) |
| 4 | With no pytest runner in SeamSpec, `init`'s plan still said it proposes the hygiene rules | The plan says nothing is proposed until there is one |
| 5 | Where a workspace's packages are listed, the root's own `lint` script failed on SWERepo's files, and the plan didn't say so | The root's own scripts count for what formatters leave alone (`init._formatted`) |
| 6 | `hygiene/service-boundaries@2` refused the first approved TypeScript rule: SeamSpec keeps it in the root's `tests/seamspec/`, so its import of `apps/web` read as the root using that project | `boundaries` passes over `.seamspec/` and `tests/seamspec/` for TypeScript and JavaScript |
| 7 | `init --only seamspec` said "A proposed rule fails here" when all six passed and SeamSpec only waited for its new `pytest.ini` to be confirmed | It says so, unless SeamSpec also names a failing rule |
| 8 | `services/mail` took the root's `biome.json`, which leaves it out: its lint job checked 0 files and passed | See below |

**Number 8 is a choice.** biome takes the nearest settings. The pinned biome still does, because those settings hold the team's choices: with settings of SWERepo's own, a service could fail on a rule the team turned off. So the job says it out loud instead: a warning when biome reports no file checked, and a note in `init`'s plan and a warning in `check` (`ci.node-lint:<project>`) that name the file and the way out, a `biome.json` holding `{}` in the service. The same note covers a file above that is biome 1's, which the pinned biome 2 refuses.

### What was run

- **On GitHub:** every job green on the pull request, and then on `main` with `test-macos`. The `seamspec` job ran five pytest rules and one vitest rule together. With `{}` added, the mail service's job checked its changed file.
- **Dependabot** read pnpm and the workspace from the `npm` entry; its update of a TypeScript dependency, `pnpm-lock.yaml` included, passed CI.
- **With the real biome 2.6.12:** the new step on a file with errors, left out (a warning, exit 0) and then included (exit 1); and a biome 1 file above, refused.
- **Here:** the full suite, `ruff`, `swerepo privacy` and the 45 locked rules on each commit. Each fix has a test that fails without it.
- **Two assertions changed:** `tests/test_phase12_check.py` now says it runs locally, as the command line does, and checks the `--ci` side too; and the comparison of the privacy rule with the scan, in `tests/test_phase14_smaller.py`, covers `LOCK_NOTE` too.

### Not verified

- npm 12's settings for install scripts, and Windows.
- The new warning on GitHub itself: there the job read its file. The step was run here with the real biome.

### For the reviewer

1. **The gradual lint step** (`ci/steps-node-lint-gradual@8`). It reads biome's own line, `Checked <n> files`, at a pinned version. Can it warn when files were checked, stay silent when none were, or hide a failure? It now pipes through `tee` under `pipefail`.
2. **Number 8's choice.** Would you have the job fail, or lint with settings of its own? Is `node.pinned_unread` wrong for an ordinary `files.includes`?
3. **The boundaries' exception.** Does passing over `tests/seamspec/` lose a real crossing?
4. **The lock files' exception** (`privacy.lock_note`, and its copy in `hygiene/privacy@3`). Can an address somebody here wrote, or a secret, pass through it?
5. **The `seamspec` job's builds.** Is there a workspace where building them turns the job red although no rule needs them?
6. **What freezes at 0.7.0:** anything in these four you would regret: `ci/steps-node-lint-gradual@8`, `seamspec/hygiene-service-boundaries@2`, `seamspec/hygiene-privacy@3`, and the `seamspec` job's steps?

---

## Reviewer findings (trial round 1)

### What was run, what was only read, and what couldn't be checked

- **Ran locally in the worktree (`phase-14/design` at `2031f4d`):**
  - Full test suite (`pytest -n auto -p no:randomly -o addopts="" -q`): **2,804 passed, 1 skipped**.
  - `ruff check .`, `ruff format --check .`, `swerepo privacy`, and `seamspec verify --all` (**45 locked invariants passed**).
  - Read the full diff `git diff 0d53fef 2031f4d -- . ':!CODE_REVIEW.md'` (22 files) and the installed `seamspec 0.1.3` verifier and CLI formatting code (`verifier.py`, `failtext.py`, `cli.py`).
  - Independent reproductions in temporary directories outside the repository (all removed afterwards) for every one of the eight trial fixes:
    - **#1:** `privacy.scan` and `exec()` of rendered `seamspec/hygiene-privacy@3` on `package-lock.json`, `pnpm-lock.yaml`, and `services/mail/npm-shrinkwrap.json` holding third-party deprecation emails, plus negative tests confirming a GitHub token or home-folder path on a `"deprecated":` line, an email on `"resolved":`, and an email on `"deprecated":` in `package.json` are all still flagged.
    - **#2:** `check.run_check(..., local=True)` vs `local=False` (`swerepo check --ci`) on a pnpm project without `pnpm` on `PATH`.
    - **#3:** `init.make_plan` + `init.apply` + `check.run_check` on a pnpm workspace (`apps/web` depending on `packages/common`, with `[runners.vitest]` enabled and `mode = "strict"`), inspecting both `.github/workflows/swerepo-ci.yml` (`seamspec` job) and `.github/workflows/seamspec.yml` (`verify` job), including workspaces with `[projects] not_covered` (`P14-T02`).
    - **#4:** `init.make_plan` and `CliRunner` runs of `swerepo init --only seamspec` on a root TypeScript + Vitest repository whose `.seamspec/config.toml` has `[runners.vitest]` and no `[runners.pytest]`, both with and without an existing locked Vitest rule (`P14-T01`).
    - **#5:** `init.make_plan` on a workspace with `projects=["apps/web"]` whose root `package.json` has `"lint": "biome check ."` and `"format:check": "prettier --check ."`.
    - **#6:** `boundaries.crossings` and `exec()` of rendered `seamspec/hygiene-service-boundaries@2` with TypeScript imports in `tests/seamspec/` and `.seamspec/`, plus reverse/subfolder crossings (`src/main.ts -> apps/web`, `apps/web/src/index.ts -> tests/seamspec/helper.ts`, `apps/admin/tests/seamspec/x.ts -> apps/web`).
    - **#7:** `init.apply_seamspec` against the real `seamspec 0.1.3` CLI in a trusted temporary clone whose `.seamspec/pytest.ini` differed from `.seamspec/fingerprints.json`, both when all proposed rules passed and when `hygiene/changelog` failed.
    - **#8:** Bash execution of rendered `ci/steps-node-lint-gradual@8` against stand-in `npx` scripts (`Checked 1 file`, `Checked 10 files`, `Checked 0 files`, lint failure exit 1, Biome 1 config error exit 1, and a subfolder diff containing only deleted files and `tests/seamspec/` edits), plus `node.pinned_unread` across 14 Biome 2 `files.includes` configurations.
- **Read from documentation only (binaries not installed on this machine; no downloads performed):**
  - `@biomejs/biome@2.6.12` (`Checked <n> file(s)` summary line, `files.includes` `!` vs `!!` scanner behavior, and nested `"root": true` vs `"root": false` behavior), `pnpm`, `tsc`, `vitest`, `jest`, and `prettier` (`node 26.10.0` and `npm 11.19.1` are installed locally).
- **Couldn't check directly:**
  - Live GitHub Actions annotation rendering for `::warning::` on `steps-node-lint-gradual@8`, Windows runners, npm 12 install-script flags, and running the real `@biomejs/biome@2.6.12` binary at the repository root against a nested `{}` vs `{"root": false}` configuration (`P14-T03`).

---

### Assessment of the eight trial fixes

1. **Fix #1 — Deprecation emails in Node lock files (`swerepo/privacy.py:39-40,127-130,159`, `swerepo/templates/seamspec/hygiene-privacy/3.py:37-38,200-202,220`):** Solves the trial failure cleanly. Both `privacy.scan` and `hygiene/privacy@3` ignore only `"email address"` matches on lines matching `^\s*["']?deprecated["']?:\s` inside `package-lock.json`, `npm-shrinkwrap.json`, and `pnpm-lock.yaml` (at the root or in subfolders). Secrets, home-folder paths, emails on other lockfile lines (such as `"resolved":`), and emails on `"deprecated":` in `package.json` itself remain flagged. Breaks nothing else.
2. **Fix #2 — Stack tool `PATH` checks only in local `swerepo check` (`swerepo/check.py:1436,1503-1505`):** Solves the spurious `ci.tools.*` warnings on `swerepo check --ci` (`cli.py:136` passes `local=not ci`), matching how `deploy.tools` (`swerepo/check.py:2266`) and git hook checks (`swerepo/check.py:598`) already behave. Local `swerepo check` still warns when `pnpm`, `go`, `golangci-lint`, `cargo`, `rustfmt`, or `cargo clippy` is missing from the developer's `PATH`. Breaks nothing else.
3. **Fix #3 — Building depended-on workspace packages in the `seamspec` job (`swerepo/node.py:824-835`, `swerepo/ci.py:1193-1223,2051-2065`, `swerepo/check.py:2033-2045`):** Solves the trial failure in both `.github/workflows/swerepo-ci.yml` (`guard=True`) and `.github/workflows/seamspec.yml` (`guard=False`), records the topological build list in `NodeInstall.line` so `swerepo update` rebuilds identically, validates every member path with `node.valid_member`, and updates `check._seamspec_vitest` (`seamspec.vitest-ci`) so missing build steps are flagged as `OUTDATED`. One interaction with `[projects] not_covered` needs a small fix: see **P14-T02**.
4. **Fix #4 — `init` plan when SeamSpec has no `pytest` runner (`swerepo/init.py:3388-3393`):** Partially solves the problem by adding the explanatory `NOTE` action, **but** `_seamspec` still emits `Action(c, PROPOSE, ...)` for every hygiene rule (and populates `plan.seamspec_ask`), which leaves the plan contradicting itself, makes `swerepo init --only seamspec` cut and strand an empty `swerepo-setup` branch when nothing can be written or proposed, and prompts for rule adoption in a TypeScript repo that already locked a Vitest rule: see **P14-T01**.
5. **Fix #5 — Root scripts on workspaces whose packages are listed (`swerepo/init.py:4196-4235,4249-4274`):** Solves the trial problem cleanly. When workspace members are in `[projects] listed`, `_formatted` inspects the root's own `script:*` checks (`choose_checks(ctx.root, ".")`) alongside CI's jobs, so `_prettier_ignores` adds `.prettierignore` and `_biome_notes` warns to exclude SWERepo/SeamSpec files from `biome.json` (`"or the format check in the root's own script fails on them"`). Delegating root scripts like `"pnpm -r run lint"` do not falsely trigger `biome_formats` or `prettier_formats`. Breaks nothing else.
6. **Fix #6 — Passing over `.seamspec/` and `tests/seamspec/` in TypeScript/JavaScript boundary checks (`swerepo/boundaries.py:55,342`, `swerepo/templates/seamspec/hygiene-service-boundaries/2.py:536,832`):** Solves the trial failure without weakening real service boundaries. `_RULES = (".seamspec/", "tests/seamspec/")` is matched against repo-root-relative file paths (`path.startswith(_RULES)`), so subfolder paths like `apps/admin/tests/seamspec/x.ts` are still checked, and because `leads_to` still resolves targets against `self.projects`, a service importing *into* `tests/seamspec/` at a root project (`apps/web -> .`) is still caught. Breaks nothing else.
7. **Fix #7 — Unconfirmed `.seamspec/pytest.ini` during `init --only seamspec` (`swerepo/init.py:4795-4797`):** Verified directly against `seamspec 0.1.3` (`seamspec/cli.py:1008-1016` and `seamspec/core/failtext.py:141-144`) and reproduced in a temporary clone. When `report.config_failures` has `"changed since it was last confirmed"` and every proposed rule passes, SeamSpec omits the summary block (`"1 rule fails:"` / `"<n> rules fail:"` / `"Failed:"`), so `apply_seamspec` accurately reports `"No rule fails here: SeamSpec's settings for running tests changed..."`. When any proposed rule also fails, SeamSpec appends `"1 rule fails:"` (or `"<n> rules fail:"` / `"Failed:"`), matching `r"\brules? fails?\b|^failed:"` under `re.MULTILINE`, so `apply_seamspec` still reports `"A proposed rule fails here"`. Breaks nothing else.
8. **Fix #8 — Gradual Biome step warning, `node.pinned_unread`, `init` note, and `check` warning (`swerepo/templates/ci/steps-node-lint-gradual/8.yml:29-34`, `swerepo/node.py:1111-1130`, `swerepo/ci.py:1890-1892`, `swerepo/init.py:4149,4238-4246`, `swerepo/check.py:1556-1561`):** Detects both an ancestor Biome 2 `biome.json` that excludes the subfolder and an ancestor Biome 1 `biome.json` that `@biomejs/biome@2.6.12` refuses, surfaces it in `init` and `check` (`ci.node-lint:<project>`), and emits an Actions `::warning::` when Biome checks 0 changed files. One detail in the recommended `{}` fix needs checking before `steps-node-lint-gradual@8` freezes: see **P14-T03**.

---

### Answers to "For the reviewer"

1. **The gradual lint step (`ci/steps-node-lint-gradual@8`).**
   - *Can it warn when files were checked?* No. In `@biomejs/biome@2.6.12`, the summary line is `Checked 1 file in <t>.` or `Checked <n> files in <t>.`. Every positive integer `<n> >= 1` starts with a digit in `[1-9]` (`Checked 1`, `Checked 10`, `Checked 250`), so `grep -q "Checked [1-9]"` matches whenever at least one file was checked across one or more `xargs -0` batches.
   - *Can it stay silent when none were?* Only in the completely contrived case where Biome prints `Checked 0 files` *and* somehow also prints the literal text `Checked 1`..`Checked 9` on stdout/stderr — which cannot happen when 0 files are checked under `--no-errors-on-unmatched`, because Biome parses no file and emits no code frame or diagnostic snippet. When git's diff has no added/copied/modified/renamed JS/TS files (for example, a commit that only deletes `.ts` files or only edits `tests/seamspec/`), `[ ! -s "$RUNNER_TEMP/changed" ]` exits `0` before Biome runs, so no false warning is emitted there either.
   - *Can it hide a failure?* No. `set -euo pipefail` is active at the top of the step (`8.yml:11`). If `biome` exits non-zero (a lint violation, an invalid/Biome 1 config, or `npx` failing to fetch), `xargs` exits non-zero (`123` or `124`..`125`), `pipefail` propagates that exit status out of `xargs ... | tee "$RUNNER_TEMP/biome"`, and `set -e` terminates the step immediately before `if ! grep -q` runs (confirmed in bash reproductions: `rc=1` / non-zero and no `::warning::` printed).
2. **Number 8's choice (warn vs fail vs SWERepo's own settings, and `node.pinned_unread` on ordinary `files.includes`).**
   - *Warn vs fail vs SWERepo's own settings:* Warning (paired with the `init` `before_merge` note and `swerepo check`'s `ci.node-lint:<project>` warning) is the right day-one choice. Passing `--config-path` with SWERepo's own Biome settings would silently override rules a team intentionally turned off in its root `biome.json`. Failing the CI job when `Checked 0 files` is printed would turn a legitimate pull request red whenever a commit only touches files the project itself intentionally excluded in `files.includes` (for example, a generated `src/schema.gen.ts` or `vendor/sdk.js` inside that service).
   - *Is `node.pinned_unread` wrong for an ordinary `files.includes`?* Tested across 14 Biome 2 `files.includes` patterns (`["**"]`, `["**", "!dist"]`, `["**", "!**/dist"]`, `["**/*.ts", "**/*.tsx"]`, `["{apps,services}/**"]`, re-inclusions after `!`, force-ignores with `!!`, `["apps/**"]`, `["src/**"]`, `["*.ts"]`, and `["!dist/**"]` without leading `"**"`). `node._biome_reads` matches Biome 2's semantics in every case (including Biome 2's rule that `files.includes` starts empty unless a positive pattern matches first, and that `!!` cannot be re-included). Because `pinned_unread` asks `not any(_biome_reads(...) for source in sources)`, excluding generated subfolders (like `!**/generated/**`) leaves the remaining sources readable and causes no false warning; it warns only when **every** own JS/TS source file in `folder` is excluded by the ancestor `biome.json`. (See **P14-T03** regarding `{}` vs `{"root": false}` in the suggested fix.)
3. **The boundaries' exception (`tests/seamspec/` and `.seamspec/`).**
   - Passing over `.seamspec/` and `tests/seamspec/` at the repository root does not lose any realistic service-boundary crossing. `path.startswith(_RULES)` in `Uses.node` (`swerepo/boundaries.py:342`) only skips *importers* inside root `.seamspec/` and root `tests/seamspec/` (where SeamSpec 0.1 places Vitest rules and where `VITEST_TAKES_RULES` already tells the root project's own test script to `--exclude 'tests/seamspec/**'`). As verified in `/tmp`:
     - Any file inside a service (even `apps/admin/tests/seamspec/x.ts`) importing another service is still caught (`apps/admin uses apps/web`).
     - Any service importing a helper placed in root `tests/seamspec/helper.ts` (when the root holds a project) is still caught (`apps/web uses .`), because `leads_to` checks `self.projects`, not `kept`.
     - The only thing not flagged is a non-SeamSpec `.ts`/`.js` file placed directly inside root `tests/seamspec/` that imports a service — and root cross-service verification tests are what `tests/seamspec/` exists for.
4. **The lock files' exception (`privacy.lock_note` and `hygiene/privacy@3`).**
   - *Can a secret pass through it?* No. `lock_note` / `_lock_note` only gates `"email address"` (`EMAIL`). In `swerepo/privacy.py:159-165`, `HOME` and `SECRETS` still run on every line of a lock file, and in `hygiene/privacy@3:220-224`, `HOME` still runs on every line (and `.npmrc` logins only apply to `.npmrc`). Verified in `/tmp`: a GitHub token and a home-folder path on `"deprecated":` in `package-lock.json` were both reported.
   - *Can an address somebody here wrote pass through it?* Not through normal package authoring: if someone writes `"deprecated": "Contact <personal-email>"` in their own `package.json`, `package.json` is not in `NODE_LOCKS` and fails both `swerepo privacy` and `hygiene/privacy@3` immediately. An author's own email could pass only if someone hand-edited a `"deprecated":` key directly inside a tracked `package-lock.json`, `npm-shrinkwrap.json`, or `pnpm-lock.yaml`, which is not an accident a team makes. (In the opposite direction, `@pnpm/lockfile.fs` writes `pnpm-lock.yaml` with `lineWidth: -1`, so single-line registry deprecation messages stay on the `deprecated:` line; only a multi-line deprecation message containing a literal newline serialized as a YAML block scalar `deprecated: |-` would put an email on the next line, which is rare enough not to complicate `LOCK_NOTE`.)
5. **The `seamspec` job's builds (`ci.NodeInstall.builds`).**
   - Yes — one concrete workspace case turns the `seamspec` job red when `lint` and `test` stay green and no rule needs those packages: workspace members listed in `[projects] not_covered` (**P14-T02**).
   - Two narrower cases worth keeping in mind (no code change needed beyond `P14-T02`):
     1. A package whose `build` script assumes an external codegen step was run separately instead of inside `build` — `SWEREPO-SPEC.md` §6.2 already documents that contract (*"put it in `build`"*), and the workspace's own `lint`/`test` jobs require the same.
     2. In a `pnpm` workspace with `link-workspace-packages=false` in `.npmrc`, `node._siblings` (`swerepo/node.py:394-404`, unlike `boundaries._node_dependencies`) does not check `links_members`, so a plain registry range matching a sibling package's name still schedules `pnpm run --if-present build` for that sibling. For covered workspace packages that is harmless or helpful, so only `not_covered` (`P14-T02`) needs filtering.
6. **What freezes at 0.7.0 (`ci/steps-node-lint-gradual@8`, `seamspec/hygiene-service-boundaries@2`, `seamspec/hygiene-privacy@3`, and the `seamspec` job's steps).**
   - `seamspec/hygiene-service-boundaries@2`: clean and complete; matches `swerepo/boundaries.py` (`_RULES`, `Uses.node`, `_root_project` with `not_covered`), and all embedded self-tests are strong. Nothing to regret.
   - `seamspec/hygiene-privacy@3`: clean and in lockstep with `swerepo/privacy.py` (`LOCK_NOTE`, `NODE_LOCKS`, `package.json` people, `Cargo.toml` authors, `.npmrc` logins, Cargo `CACHEDIR.TAG`). Nothing to regret.
   - `ci/steps-node-lint-gradual@8`: the shell pipeline (`git diff -z` -> `xargs -0 ... 2>&1 | tee` -> `grep -q "Checked [1-9]"`) is solid under `set -euo pipefail`, **except** check the `{}` wording in the `::warning::` message before `@8` freezes (**P14-T03**).
   - `seamspec` job steps (`swerepo/ci.py:2051-2065`): valid YAML and proper `steps.setup.outputs.on == 'true'` guards in both `swerepo-ci.yml` and `seamspec.yml`; fix `[projects] not_covered` filtering in `NodeInstall` (**P14-T02**) so the steps generated and recorded at `0.7.0` don't build excluded packages.

---

### Check that no test became weaker

Checked every test file modified in `0d53fef..2031f4d`:
- `tests/test_phase12_check.py:77-85` (`test_check_reports_missing_local_tools_and_unconfigured_linter`): strictly stronger — previously tested only the default `run_check(root, only=["ci"])`; now asserts both `local=True` (`"ci.tools.go" in findings`) and `local=False` (`"ci.tools.go" not in in_ci and "ci.linter" in in_ci`).
- `tests/test_phase14_smaller.py:97-100`: strictly stronger — adds `LOCK_NOTE` and `NODE_LOCKS` parity assertions to the existing four pattern assertions between `swerepo/privacy.py` and `hygiene-privacy/3.py`.
- All other test edits (`tests/test_phase14_boundaries.py`, `tests/test_phase14_ci.py`, `tests/test_phase14_seamspec.py`, `tests/test_phase14_smaller.py`, `tests/test_seamspec.py`, `tests/test_trial_p12.py`) are pure additions. No test was weakened.

---

### Findings

#### P14-T01 · should-fix · `init._seamspec` still emits `propose` changes when `runner_left_out` is true, cutting an empty `swerepo-setup` branch and asking adoption prompts

- **Where:** `swerepo/init.py:3366-3393` (and callers `swerepo/cli.py:725-727,760,1260-1262`).
- **What goes wrong:** When `.seamspec/config.toml` already exists without `[runners.pytest]` and there is no Python project at the root (`ssc.runner_left_out(ctx.root)` is `True`), `_seamspec` appends the new `NOTE` (`"SeamSpec has no pytest runner...: nothing is proposed until it has one"`), **but** lines 3367–3369 and 3387–3390 still append `Action(c, PROPOSE, ...)` for every applicable hygiene rule and populate `plan.seamspec_ask` when `ctx.terminal and ledger.locked()`. Because `PROPOSE` is in `CHANGING` (`swerepo/init.py:87`) and `cli._writes(plan)` (`swerepo/cli.py:1260-1262`), three things go wrong in practice:
  1. The rendered plan contradicts itself: it lists 4–6 `propose hygiene/...` actions and `4 changes.` right above `note ... nothing is proposed until it has one`.
  2. If a user runs `swerepo init --only seamspec` before `[runners.pytest]` is in `.seamspec/config.toml` (for example, before editing the config or with a typo in `[runners.pytest]`), `_init` sees `_writes(plan) == True`, creates and switches from `main` to `swerepo-setup`, asks `Apply?`, calls `apply(plan, path, writing=setup.started_writing)` which sets `setup.writing = True` before writing zero files (`swerepo/init.py:4655-4656`), proposes zero rules, prints `Applied: 0 file(s) created, 0 block(s) added.`, **leaves the repository stranded on an empty `swerepo-setup` branch** (`setup.leave()` does not switch back once `setup.writing` is `True`), and tells the user to `git add -A` and `git commit`.
  3. In a TypeScript repository where `[runners.vitest]` is active, `[runners.pytest]` is still missing, and the team already locked a TypeScript rule of their own (`ledger.locked()` is non-empty), `plan.seamspec_ask` is populated, so an interactive run prompts `"Does a locked rule of yours already cover hygiene/..."` 4–6 times even though nothing can be proposed in this run.
- **How to show it:**
  1. Create a temporary git repo on `main` with `package.json` (`"devDependencies": {"vitest": "^3.0.0"}`, `"scripts": {"test": "vitest run --exclude 'tests/seamspec/**'"}`), `package-lock.json`, and `.seamspec/config.toml` holding `[runners.vitest]` only; run `swerepo init --yes`, write `docs/EARNED_SPEC.md`, and commit on `main`.
  2. Run `swerepo init --only seamspec --yes`: it prints `On swerepo-setup, from main.`, lists 4 `propose` actions (`4 changes.`) above the `nothing is proposed` note, prints `Applied: 0 file(s) created, 0 block(s) added.` and `Not proposed (...)`, and leaves `git branch --show-current` on `swerepo-setup` with a clean working tree and commit instructions.
  3. Add one locked Vitest rule `.seamspec/invariants/inv_11111111.json` (`"status": "LOCKED"`) and call `make_plan(root, hosts=[], terminal=True)`: `plan.seamspec_ask` is `['privacy', 'adr-index', 'changelog', 'ci-tests']`.
- **Concrete fix:** Check `left_out = ssc.runner_left_out(ctx.root)` in `init._seamspec` (`swerepo/init.py:3356`). When `left_out` is `True` (which is only true once `.seamspec/config.toml` already exists without `[runners.pytest]`; on a fresh repo before `seamspec init` runs, `left_out` is `False`, so `apply_seamspec` and `_reminder` after `seamspec init` still work unchanged):
  - Emit `Action(c, WAITING, None, f"{label}: proposed once SeamSpec has a pytest runner")` (or the `to replace ...` wording for `older and why`) instead of `Action(c, PROPOSE, ...)`, just like the `not ready` branches at lines 3370–3372 and 3384–3386.
  - Do not append to `plan.seamspec_ask`, and do not set `plan.seamspec_spec = True` via the fallback `elif ready:` branch at line 3402 unless `EARNED_SPEC` actually needs refreshing (lines 3398–3401).
  - Include the runner setup steps in the `NOTE` action (e.g. `f"{ssc.NO_RUNNER}: nothing is proposed until it has one ({runner_note(ctx.root)}: {joined(runner_steps(ctx.root))})"`) so that `swerepo init --only seamspec` with no other changes prints the `waiting` rules and the steps, sees `not plan.changes`, and exits `0` without cutting a branch or asking `Apply?`, while keeping `plan.seamspec_propose` (or a dedicated field checked by `cli._reminder` at `swerepo/cli.py:1520`) so a multi-component `init` run that *does* apply files still prints the full `[runners.pytest]` table in `"What's left"`.
- **Developer response:** **Fixed.** Reproduced: a run on `main` ended on an empty `swerepo-setup`. The rules are now `waiting` ("proposed once SeamSpec has a pytest runner"), nothing is asked about them, and a run with nothing else to do makes no change, stays on the branch and prints the steps with the `[runners.pytest]` table. `update` does the same. Two differences from your fix: the steps are printed after the plan rather than put in the note, since the table needs lines of its own; and a run that does write files still ends with "Not proposed (…)" and the steps, as before. The rules that wait are in a field of their own, `Plan.seamspec_no_runner`. Test: `test_with_no_pytest_runner_a_run_changes_nothing_and_gives_the_steps`.

#### P14-T02 · should-fix · The `seamspec` job builds workspace packages excluded in `[projects] not_covered`

- **Where:** `swerepo/node.py:824-835`, `swerepo/ci.py:1202-1208`, `swerepo/init.py:3661-3665`, `swerepo/check.py:2033`.
- **What goes wrong:** `node.installs(root, files)` computes `builds, _ = build_order(root, ".", [".", *workspace_members(root, ".", files)], files)` across **every** workspace member, ignoring `[projects] not_covered`. By contrast, `node.read` (`swerepo/node.py:854-857`) filters `skipped` (`ctx.not_covered`) out of `_left`, so the workspace's own `lint` and `test` jobs skip `not_covered` subtrees. In a monorepo that records legacy or unfinished packages in `[projects] not_covered` (for instance `legacy/old-app` depending on `legacy/old-sdk`, where `old-sdk`'s `build` script fails without external codegen or unmigrated tooling), `lint` and `test` pass, **but the `seamspec` job in `swerepo-ci.yml` and `verify` in `seamspec.yml` emit `pnpm run --if-present build` / `npm run build --if-present` for `legacy/old-sdk` and fail**, even when no SeamSpec rule touches `legacy/*`.
- **How to show it:** Create a pnpm workspace (`packages/*`, `apps/*`, `legacy/*`) where `apps/web` depends on `@acme/common` (`"build": "tsc"`), `legacy/old-app` depends on `@acme/old-sdk` (`"build": "exit 1"`), `.seamspec/config.toml` enables `[runners.vitest]`, and `.swerepo.toml` has `listed = ["apps/web"]` and `not_covered = ["legacy/old-app", "legacy/old-sdk"]`. Run `make_plan` + `apply` for `["ci", "seamspec"]`: `test-apps-web` builds only `packages/common`, whereas `swerepo-ci.yml`'s `seamspec` job and `seamspec.yml`'s `verify` job both include `working-directory: legacy/old-sdk` with `run: pnpm run --if-present build`.
- **Concrete fix:** Add `skipped: Iterable[str] = ()` to `node.installs` and `ci.NodeInstall.of`, and filter `skipped` out of the `targets` passed to `build_order`:
  ```python
  skip = set(skipped)
  targets = [m for m in (".", *workspace_members(root, ".", files)) if m not in skip]
  builds, _ = build_order(root, ".", targets, files)
  ```
  Pass `ctx.not_covered` from `init._seamspec_node` (`swerepo/init.py:3664`) and `ctx.state.projects_not_covered if ctx.state else ()` from `check._seamspec_vitest` (`swerepo/check.py:2033`). (If a covered package still depends on a package in `not_covered`, `build_order` still traverses and builds that dependency, matching `node.read`.)
- **Developer response:** **Fixed** as you propose: `node.installs` and `ci.NodeInstall.of` take `skipped`, from `init` and from `check`. Reproduced first: the job built `legacy/sdk`. A package not covered that a covered one uses is still built, before it. Test: `test_the_seamspec_job_leaves_out_what_is_recorded_as_not_covered`, which also has `check` report the older workflow and `update` bring it along.

#### P14-T03 · should-fix · Recommending `{}` instead of `{"root": false}` below an ancestor Biome 2 `biome.json` can break `biome` runs at the root (and freezes in `steps-node-lint-gradual@8`)

- **Where:** `swerepo/templates/ci/steps-node-lint-gradual/8.yml:31-34` and `swerepo/node.py:1123-1130` (compare `swerepo/start.py:715-719`).
- **What goes wrong:** Both `node.pinned_unread` and the frozen `::warning::` in `ci/steps-node-lint-gradual/8.yml:33` tell the user to create `<folder>/biome.json` with `{}` in it. In Biome 2, `{}` defaults to `"root": true`. When the ancestor `biome.json` is Biome 2's (`not old`) and excluded the subfolder using a single-bang pattern (`["**", "!services"]`) or a positive glob (`["apps/**"]`) — the two cases in `tests/test_phase14_smaller.py:216-217` — rather than a force-ignore (`"!!services"`), Biome 2's filesystem scanner still visits `<folder>/biome.json` whenever Biome runs at the root (such as the root's own `lint` script `"biome check ."` that Fix #5 protects, or a root Node project's CI lint job) and aborts with `Found a nested root configuration, but there's already a root configuration`. That is the exact conflict `swerepo/start.py:715-719` documented and solved for started TypeScript subfolders by writing `{"root": false}` whenever a `biome.json` exists above (`"Below other biome settings it says it isn't the root's, or the project above can't lint... tried with biome 2.6.12"`). (In the GitHub trial, CI did not run Biome at the root because `apps/web` was listed in `--projects`, so a root `biome check .` run wasn't exercised in CI after `{}` was added to `services/mail/biome.json`.)
  - Note the Biome 1 vs Biome 2 split: when the ancestor `biome.json` is **Biome 1's** (`old == True` in `node.pinned_unread`), `{}` *is* needed (with `{"root": false}`, Biome 2 running inside `<folder>` walks up to the root config and fails on Biome 1's keys). By contrast, when `steps-node-lint-gradual@8` reaches line 31 (`Checked 0 files`), `@biomejs/biome@2.6.12` has already accepted the ancestor config, so that ancestor config is always Biome 2's.
- **How to show it:** *(From Biome 2's nested-configuration docs and `swerepo/start.py:715-719`; please verify directly with your cached `@biomejs/biome@2.6.12` binary, since Biome is not installed on this machine.)* In a repo with root `biome.json` set to `{"files": {"includes": ["apps/**"]}}` (or `{"files": {"includes": ["**", "!services"]}}`), `apps/web/src/a.ts`, and `services/mail/src/b.ts`:
  1. Add `services/mail/biome.json` with `{}` and run `biome check .` at the repository root (the root's own `lint` script). Check whether Biome 2.6.12 fails with `Found a nested root configuration`.
  2. Change `services/mail/biome.json` to `{"root": false}` (without `"extends": "//"`), and run both `biome check .` at the root and `(cd services/mail && biome lint --no-errors-on-unmatched -- src/b.ts)`.
- **Concrete fix:** Verify (1) and (2) with `@biomejs/biome@2.6.12` before `ci/steps-node-lint-gradual@8` freezes:
  - If `{"root": false}` allows both the root `biome check .` and the subfolder's `biome lint` to run cleanly (without inheriting the root's `files.includes`), recommend `{"root": false}` in `swerepo/templates/ci/steps-node-lint-gradual/8.yml:33` and in the `not old` branch of `node.pinned_unread` (`swerepo/node.py:1126-1130`), while keeping `{}` for the `old` (Biome 1) branch of `node.pinned_unread` (`swerepo/node.py:1124-1125`).
  - If Biome 2.6.12 instead requires `"!!<folder>"` in the root `biome.json` alongside `{}` (or `{"root": false, "files": {"includes": ["**"]}}`), update the message in `8.yml:33` and `node.pinned_unread` accordingly now while `@8` is still mutable.
- **Developer response:** **Fixed, differently.** The problem is real: with `["apps/**"]` above and `{}` in the service, biome 2.6.12 stops at the root on a nested root configuration. But `{"root": false}` isn't the way out. With `["**", "!services"]` above, the service's own run then checks 0 files again, with or without `"files": {"includes": ["**"]}`; with `["apps/**"]` it works, and the root's run starts checking the service too. `{}` works everywhere once the settings above name the folder as left out, so the advice stays `{}` and adds `"!<folder>"` at the end of `files.includes` above where nothing there names it yet (`node._biome_skips`). The job's warning says both steps.

  I compared SWERepo's reading with the real biome on 51 lists of `files.includes`: whether the service is read, whether the root's run stops, and both again after following the advice. All agree now. Before, six of the first 31 didn't, so your "matches in every case" for `_biome_reads` didn't hold for these:
  - `"!services/"` and `"!./services"` match nothing;
  - a folder's name without `!` (`"services"`) reads nothing in it. `test_what_biome_2_is_told_to_read_by_name_is_not_left_out` assumed it does: its pattern is now `tests/seamspec/**`, with the same assertion, and the bare name has its own;
  - nothing is read again in a folder left out (`"!services", "services/mail/**"`).

  **Found on the way,** in `start.py`, which you cite: a project started under `["**", "!services"]` got `"root": false`, so its own `biome lint` failed with no file to check, on day one. It now says so only where the settings above read its folder, and not below biome 1's (`node.biome_apart`). Tests: `test_biomes_patterns_are_read_as_biome_reads_them`, `test_a_start_the_settings_above_leave_out_lints_by_its_own`, and three more cases for the advice. Not tried: biome 1 itself, which isn't installed here.

---

#### Verdict (trial round 1)

**Not quite ready for a pull request yet — three small `should-fix` items (`P14-T01` to `P14-T03`) should be resolved first**, especially `P14-T02` and `P14-T03` which touch what `0.7.0` records for the `seamspec` job and freezes in `ci/steps-node-lint-gradual@8`. The eight trial fixes themselves are well-targeted, well-tested, and keep all 45 locked invariants and 2,804 tests green.

---

## Developer response (trial round 1)

Three findings, all reproduced and all fixed: T02 as proposed, T01 nearly so, T03 another way, since the real biome showed that the proposed one leaves most services unchecked. Your point 5.2 (`link-workspace-packages=false`) stays as it is, for your reason.

Each fix was undone in turn, nine ways, and a test failed each time. Two existing tests changed their setup and kept every assertion: the one explained under T03, and `test_a_locked_ci_tests_at_1_is_replaced_by_2_where_it_no_longer_fits`, which had a locked Python rule in a SeamSpec with no pytest runner; it has one now, since the replacement would wait otherwise (T01). No locked rule changed.

---

## Reviewer findings (trial round 2)

### What was run, what was only read, and what couldn't be checked

- **Ran locally in the worktree (`phase-14/design` at `eb4f5bc`):**
  - Full test suite (`pytest -n auto -p no:randomly -o addopts="" -q`): **2,834 passed, 1 skipped**.
  - `ruff check .`, `ruff format --check .`, `swerepo privacy`, and `seamspec verify --all` (**45 locked invariants passed**).
  - Read the full diff `git diff 7a2f660 eb4f5bc -- . ':!CODE_REVIEW.md'` across all 13 changed files (`SWEREPO-SPEC.md`, `docs/PROGRESS.md`, `ADR-20261226-1e88`, the progress entry, `swerepo/check.py`, `ci.py`, `cli.py`, `init.py`, `node.py`, `start.py`, `swerepo/templates/ci/steps-node-lint-gradual/8.yml`, and the five test files).
  - Independent temporary-folder reproductions outside the repository (removed afterwards):
    - **P14-T01:** Ran `swerepo init --only seamspec --yes`, `swerepo update --only seamspec --yes`, `--dry-run`, and `--json --dry-run` on a TypeScript + Vitest repository with `[runners.vitest]` and no `[runners.pytest]`, both with `docs/EARNED_SPEC.md` up to date and after adding a locked Vitest rule (`terminal=True`).
    - **P14-T02:** Ran `init`, `check`, and `update` on a pnpm workspace (`apps/web -> @acme/common -> @acme/kit`, plus `legacy/old-app -> @acme/old-sdk` with `"build": "exit 1"`, and `not_covered = ["legacy/old-app", "legacy/old-sdk", "legacy/kit"]`) with `mode = "strict"`, inspecting both `.github/workflows/swerepo-ci.yml` and `.github/workflows/seamspec.yml`.
    - **P14-T03:** Exercised `node._biome_matches`, `_biome_reads`, `_biome_skips`, `biome_apart`, and `pinned_unread` across boundary patterns (`""`, `"!"`, `"!!"`, `"/"`, `"!/"`, `"./"`, `"!./"`, `"!!./"`, brace expansions, nested exclusions, and re-inclusions), simulated following `pinned_unread`'s full advice step by step across five ancestor configs (`["apps/**"]`, `["**", "!services/mail/**"]`, `["**", "!services/*/src"]`, `["**", "!services"]`, `["**", "!services", "services/mail/**"]`), and ran the rendered bash step of `ci/steps-node-lint-gradual@8` against a `Checked 0 files` stand-in `npx` script.
- **Read only / couldn't check directly:**
  - `@biomejs/biome@2.6.12` (and Biome 1) are not installed on this machine, and no packages were downloaded, so Biome's own CLI behavior could not be executed directly here; the empirical 51-case `biome 2.6.12` results encoded in `test_biomes_patterns_are_read_as_biome_reads_them` and `test_a_start_the_settings_above_leave_out_lints_by_its_own` were checked for internal consistency and edge cases in Python.
  - Live GitHub Actions `::warning::` annotation rendering, npm 12 install-script settings, and Windows runners.

---

### Verdicts on round-1 findings

- **P14-T01 (`init._seamspec` with `runner_left_out`) — Accept.** Reproduced at `eb4f5bc`: when `.seamspec/config.toml` has `[runners.vitest]` and no `[runners.pytest]`, applicable rules (new proposals and `older` replacements alike) now emit `WAITING` (`"proposed once SeamSpec has a pytest runner"`) via `Plan.seamspec_no_runner` rather than `PROPOSE`. On a no-op `swerepo init --only seamspec` or `swerepo update --only seamspec`, `plan.changes` is empty, no `swerepo-setup` branch is cut, `--json` stays a single valid JSON document without trailing text, and plain-text output prints the full `[runners.pytest]` table via `_say_runner(plan, path)` after `"Nothing to do."`. When a locked Vitest rule is present, `plan.seamspec_ask` stays `[]` (and if `docs/EARNED_SPEC.md` is stale, `plan.changes` contains only `run docs/EARNED_SPEC.md`), while runs that do write files still report `"Not proposed (...)"` and show the table in `"What's left"`.
- **P14-T02 (`seamspec` job builds and `[projects] not_covered`) — Accept.** Reproduced at `eb4f5bc`: `node.installs` and `ci.NodeInstall.of` now filter `skipped` (`not_covered`) out of the `targets` passed to `build_order`. In a strict-mode pnpm workspace, `legacy/old-sdk` is omitted from both `.github/workflows/swerepo-ci.yml` (`seamspec` job) and `.github/workflows/seamspec.yml` (`verify` job), while `legacy/kit` (depended on by covered `packages/common`) is still built before `packages/common`. `swerepo check` reports an un-updated workflow as `seamspec.vitest` (`outdated`), and `swerepo update` updates both workflows cleanly.
- **P14-T03 (Biome settings above a subfolder: `_biome_matches`, `_biome_reads`, `_biome_skips`, `biome_apart`, `pinned_unread`, and `start._around`) — Accept.** Keeping `{}` in the service's own `biome.json` and adding `"!<below>"` at the end of the ancestor's `files.includes` whenever `not old and not _biome_skips(above, below)` solves what `{"root": false}` failed on in real `biome 2.6.12` (where `{"root": false}` under `["**", "!services"]` still checks 0 files). Checked the Python implementation across edge cases:
  - `_biome_matches` (`swerepo/node.py:1064-1072`) cleanly handles trailing `/`, `!./...`, brace expansion, and the difference between `/**` (requiring a child path segment via `/*`) and `!!.../**` (matching the directory itself), returning `False` safely on degenerate patterns (`""`, `"!"`, `"!!"`, `"/"`, `"./"`).
  - `_biome_skips` (`swerepo/node.py:1089-1098`) walks `[path, *parents][:-1]` (returning `False` cleanly when `path == "."`), modeling directory-level pruning (`["**", "!services", "services/mail/**"]` stays skipped because `services` is pruned, whereas `["**", "!services/mail", "services/**"]` re-includes `services/mail`).
  - `_named` (`swerepo/node.py:1110-1113`) no longer strips `./` after `!` for Biome 2, so a non-matching `"!./.seamspec"` entry in Biome 2 isn't mistaken for an active exclusion by `biome_left`.
  - `pinned_unread` (`swerepo/node.py:1143-1165`) computes `below = folder.removeprefix(prefix)` relative to `place` (handling intermediate `biome.json` files as well as a root one), and following its generated one-step or two-step advice clears `pinned_unread` and leaves `biome_apart(...) == True` in every case tested.
  - `start._around` (`swerepo/start.py:322-323`) and `node.biome_apart` (`swerepo/node.py:1101-1107`) fix the day-one starter bug where starting a TypeScript project inside an excluded folder (`["**", "!services"]`) or below a Biome 1 config previously wrote `"root": false`.

---

### Check of the two changed test setups and the frozen `steps-node-lint-gradual@8` warning

- **`tests/test_phase14_review.py:318-323` (`test_what_biome_2_is_told_to_read_by_name_is_not_left_out`):** Stronger, not weaker. It keeps the `["!!tests/seamspec"]` assertion with `"tests/seamspec/**"` (the pattern Biome 2.6.12 actually reads) and adds a second assertion proving a bare folder name (`"tests/seamspec"`) is not flagged because Biome 2 reads nothing inside it.
- **`tests/test_phase11_ci.py:412-414` (`test_a_locked_ci_tests_at_1_is_replaced_by_2_where_it_no_longer_fits`):** Not weaker. The test sets up an already-locked Python hygiene rule (`test_inv_0002bbbb.py`) in a rootless monorepo to test `seamspec_replace["ci-tests"]`; adding `[runners.pytest]` to its fixture `.seamspec/config.toml` matches a repository that locked a pytest rule, while the no-runner waiting path is tested directly by `test_with_no_pytest_runner_a_run_changes_nothing_and_gives_the_steps`. Every assertion in `test_phase11_ci.py` is preserved.
- **`swerepo/templates/ci/steps-node-lint-gradual/8.yml:31-34`:** Verified by running the rendered bash script:
  `::warning::biome's settings leave out every file changed here, so none was linted. If that isn't meant, give this project a biome.json of its own, with {} in it, and leave its folder out by name in the one above.`
  Emits a single clean GitHub Actions `::warning::` line with safe quoting, states both steps accurately, and qualifies intentional exclusions (`"If that isn't meant..."`). Nothing to regret freezing at `0.7.0`.

---

### New findings

None.

---

#### Verdict (trial round 2)

**Ready for a pull request.** All three round-1 findings (`P14-T01` to `P14-T03`) are resolved and accepted, no test was weakened, the templates freezing at `0.7.0` are sound, and all 45 locked invariants and 2,834 tests pass.

---

## Developer response (trial round 2)

Nothing to answer: no new findings, and T01 to T03 are accepted. The review is closed. The pull request is next, with the owner's yes.
