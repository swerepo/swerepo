# 2026-12-26 · Agents follow docs/OBSERVABILITY.md

**Branch:** `feat/observability-rule`

## Done

- **With observability on, `AGENTS.md` has one more rule** (ADR-20261226-c09a): agents building a service, or adding an endpoint, a queue consumer, a scheduled job or a call to another service, wire in the telemetry `docs/OBSERVABILITY.md` describes in the same pull request. Until now only the debugging runbook named the file.
- It is the block's last rule, 14 or 15, and comes and goes with `--observability` and `--no-observability`. `agents/block@8` stays the latest, so a repository without observability sees no update; `swerepo update` brings the rule to one that turned it on with 0.6.0, and keeps the team's own lines.
- Tests in `tests/test_phase13_observability.py`; spec §6.5, §6.6 (0.34), README and changelog.

## Next

- The owner's decision on `copilot-review` passing when Copilot was unable to review; v0.7's design, Phase 14.
