# 2026-12-13 · Every change to behaviour comes with a test

**Branch:** `agents/tests-with-behaviour-changes`

## Done

- Rule 5 of the `AGENTS.md` block SWERepo writes now starts with "Every change to behaviour, bug fixes included, comes with a test that covers it." (`agents/block@7`, ADR-20261213-ee68). The rules asked agents to run the suite and never weaken a test, but not to write one.
- The test on the block's versions checks that `@7` changes rule 5 only. Spec revision 0.30 (§6.6, Appendix A) and the changelog.

## Next

- It ships with the next release. This repository's own `AGENTS.md` gets it with the `swerepo update` already planned.
