# 2026-12-25 · Clearer Helm setup, from the owner's walkthrough

**Branch:** `fix/helm-walkthrough`

## Done

The owner set Helm up live with `swerepo init --only deploy` on a trial monorepo. What was unclear there is fixed, each with a test:

- **The question** was "Which projects are deployed with Helm? service, cron (a scheduled job), or none". It now asks how each project runs and says what each answer does. The start menu and `swerepo add service` ask the same way.
- **Its suggestion** follows the folder's name: `services/cron-service` suggests `cron`. It was always `service`, so pressing Enter gave a scheduled job the wrong chart.
- **The plan** says when a file rewritten for what was asked also gets a newer template's text, as `AGENTS.md` and Copilot's instructions did.
- **`swerepo check`** no longer shows Helm missing on a laptop as a gap: CI checks the charts.
- **A chart without a `values.yaml`** passes `check`, as it passes `helm lint --strict`. One that reads a missing value still fails in the `charts` job.

ADR-20261223-8c26 ("As built") and spec §6.9 and §15 say so.

## Next

- The 0.6.0 release.
