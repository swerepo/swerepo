---
id: ADR-20261201-8142
title: "In v0.1, init prefills the setup pull request but never commits, pushes or opens it"
status: ACCEPTED
date: 2026-12-01
scopes: ["swerepo/pullrequest.py", "swerepo/reminder.py", "swerepo/cli.py"]
invariants: []
supersedes: null
superseded_by: null
---

# ADR-20261201-8142: In v0.1, init prefills the setup pull request but never commits, pushes or opens it

## Context
Dogfooding on an established repository: gh pr create's title and body prompts left the setup pull request with an empty description. The owner asked for no prompts. Having init commit, push and open the pull request on Enter (option 7A) was weighed against printing one ready command (option C), in review P8-R.

From braindump item `ADR-20261201-dc05`: Owner, 2026-12-01: "Yes, your picks" (change 7, option C) after review P8-R round 1, where option 7A was found to break Principle 4.

## Decision
init writes the pull request's description from the repository's template and what it did, to git's own folder (git rev-parse --git-path swerepo/pr-body.md, never tracked). It shows the title, the first two sentences and "(description prefilled from a template)", and the reminder gives one ready command: git push -u origin <branch> && gh pr create --repo <slug> --base <default> --head <branch> --title "..." --body-file .... SWERepo itself never commits, pushes or opens a pull request in v0.1 (spec §5 Principle 4, §17). Doing that on the person's yes stays the plan for v0.2's --pr (§19.8).

## Enforced Invariants
None.

## Consequences
* No gh pr call from init or update; inv_3f61f61a's replacement (inv_58e3f45e) checks it
* The person runs one pasted command; gh asks nothing because --title and --body-file are given
* v0.2's --pr must bring the guards from P8-R01, P8-R02 and P8-R06: staging only this run's files, refusing after privacy or noreply warnings, an exact yes, --repo, and git-level tests
