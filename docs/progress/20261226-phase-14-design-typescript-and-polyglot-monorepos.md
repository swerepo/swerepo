# 2026-12-26 · Phase 14 design: TypeScript and polyglot monorepos

**Branch:** `phase-14/design`

## Done

- The design for 0.7.0, before any code, in `CODE_REVIEW.md` (review P14-D): Node projects with npm or pnpm, CI, workspaces, Dependabot, the dependency and boundary rules, `--start typescript`, and SeamSpec's vitest runner.
- ADR-20261226-1e88, accepted.
- npm, vitest, eslint, prettier, `tsc` and Node's test runner tried in throwaway folders; what couldn't be tried is listed as not verified.
- Round 1 answered: 11 findings, 8 fixed and 3 fixed in part. Found while answering: `prettier --check .` fails on files SWERepo writes, so `.prettierignore` gets a block.
- Round 2: Gemini accepted all 11 answers and said ready to build. Its four new findings (D12 to D15) are in the design.
- The owner accepted the three proposals: vitest and biome with npm in new projects, type errors as a warning at first, yarn and bun not supported in 0.7. The design is frozen.

## Next

- Build step 1: detecting Node projects, their records, and `ci/workflow@8`.
