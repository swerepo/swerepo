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
- Not run yet, since nothing was downloaded: pnpm, biome and jest themselves.

## Next

- Build step 2: npm and pnpm workspaces.
