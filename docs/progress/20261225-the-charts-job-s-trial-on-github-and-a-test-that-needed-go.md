# 2026-12-25 · The charts job's trial on GitHub, and a test that needed Go

**Branch:** `fix/after-phase-13-trial`

## Done

- **The `charts` job ran on GitHub's own runners** for the first time, in a draft pull request on a trial monorepo with Python, Go and Rust services, closed without merging. The setup was `swerepo update`, then `swerepo init --only ci,deploy --charts …`: two starter charts (a service and a scheduled job, enforced) and two hand-made ones that only warn. Each hand-made one depends on a public chart, from a different Helm repository each.

| Round | Change | Result |
|---|---|---|
| 1 | Good charts, Helm 4, x86 | passed in 10 seconds; every download matched its checksum; the two repositories got a name each; warnings only on the hand-made charts |
| 2 | A starter chart without its memory limit | `charts` failed, and `ci-ok` with it; the error names the chart, the log the missing limit |
| 3 | Helm 3 (`--helm 3`), on an ARM runner | passed |
| 4 | One wrong character in Helm's checksum | stopped at the download; no check ran |
| 5 | All restored | passed |

- `ci-ok` stayed red in all rounds because `copilot-review` waits until a draft is marked ready, as designed.
- Helm 3 on x86 and Helm 4 on ARM didn't run on GitHub. Their pinned checksums equal the ones Helm publishes.
- Not covered: a network that blocks `get.helm.sh`, `github.com` or `raw.githubusercontent.com`.
- **A test that needed Go:** `test-macos` failed on `main` after [PR #64](https://github.com/swerepo/swerepo/pull/64), since `test_starting_a_service_with_its_chart` ran the real `go`, which GitHub's macOS runners don't have. It uses the staged starters now, as the tests beside it do. SWERepo itself was right to stop.

## Next

- The 0.6.0 release.
