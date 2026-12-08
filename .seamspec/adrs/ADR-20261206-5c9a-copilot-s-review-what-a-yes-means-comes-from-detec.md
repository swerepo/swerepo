---
id: ADR-20261206-5c9a
title: "Copilot's review: what a yes means comes from detection (required, advisory, or default no)"
status: ACCEPTED
date: 2026-12-06
scopes: ["swerepo/init.py", "swerepo/github.py", "swerepo/cli.py"]
invariants: []
supersedes: null
superseded_by: null
---

# ADR-20261206-5c9a: Copilot's review: what a yes means comes from detection (required, advisory, or default no)

## Context
v0.3 (Phase 10 design, review P10-D) adds an advisory Copilot setting because some organisations bill Copilot to each person: with 0.2.0's required wait, a pull request whose author has no credits left could never merge. To keep 0.2.0 records and the locked rule inv_e2e894f0 unchanged, the choice is recorded as [github] copilot_review (true/false) plus copilot_advisory, and the terminal question stays "Copilot reviews pull requests here? [Y/n]". Question 7 asked what a yes should mean by default.

From braindump item `ADR-20261204-8a90`: Owner, 2026-12-05, answering Phase 10 design question 7: "Accept four cases" (the reviewer's and developer's recommendation, CODE_REVIEW.md P10-D01 point 2 and answer 7).

From braindump item `ADR-20261204-8a90`: Owner, 2026-12-05, answering Phase 10 design question 7: "Accept four cases". Revised after SeamSpec's reviewer: the settings read is admin-only, an unread branch's rules mean required (the code now does so), and inv_85e2dc65 named next to inv_ebe83d45. Replaces the earlier proposal ADR-20261205-aaa4 (and its copy ADR-20261205-1912 in the main checkout): reject those.

## Decision
A yes takes the detected kind. Required: an active copilot_code_review rule on a protected branch (an organisation's included), a 200 from copilot/code-review/settings (read only when the person is a repository admin), or GitHub couldn't tell, including any protected branch whose rules couldn't be read (as in 0.2.0, P9-D07/P9-D12). Advisory: every protected branch's rules and the last 30 pull requests were read, no rule or 200 was found, and Copilot reviewed one of them. The default is no (off) only when every protected branch's rules and the pull requests were read and showed no Copilot; a y there means required. The line before the question shows the evidence; --copilot-advisory / --no-copilot-advisory override it.

## Enforced Invariants
None.

## Consequences
* Couldn't-tell never turns into off or advisory: 0.2.0's fallback to required stays, and a branch whose rules couldn't be read counts as couldn't-tell even when the pull requests showed no Copilot (an organisation's rule there may ask for it).
* Organisations whose Copilot reviews come from each person's own Copilot get advisory with one Enter, so a person with no Copilot credits can still merge.
* No new terminal question: the terminal answers of inv_ebe83d45, and of inv_85e2dc65 that is proposed to replace it, keep lining up.
* Advisory is visibility, not a lock: an author can avoid Copilot's review, and the pull request shows a warning (spec section 17).
