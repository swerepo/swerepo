---
id: ADR-20261209-a596
title: Wording and steps from the Phase 12 blank-repository trials
status: ACCEPTED            # PROPOSED | ACCEPTED | SUPERSEDED | REJECTED
date: 2026-12-09
scopes: ["swerepo/cli.py", "swerepo/init.py", "swerepo/reminder.py", "swerepo/pullrequest.py"]
invariants: []              # SeamSpec rule ids that enforce it, if any
supersedes: null
superseded_by: null
---

# ADR-20261209-a596: Wording and steps from the Phase 12 blank-repository trials

## Context

The owner tried 0.5.0.dev0 on two blank repositories (2026-12-09): one Python project with a Go service added later,
and a monorepo of four services in three languages. Both worked end to end, but these places misled or failed:

1. The security contact question refused a GitHub login without saying `github` is the word for GitHub's private
   vulnerability reporting.
2. The start menu's "The command these answers equal: …" was printed again at the very end, which read as the whole
   run's command, though it leaves out every later answer (editors, contact, mode, code owner).
3. A new repository's "What's left" gave `gh repo create --source . --push`. `gh` refuses that without a visibility
   flag, so the step failed as written; `check` already gave a working form.
4. `swerepo add service`'s pull request description read like `init`'s: "SeamSpec set up", "Editors: …", a count of
   SWERepo's files only, and "Its ADR: `swerepo adr new …`", a command where a record belongs, since the description
   is written before the ADR exists.
5. The Go module question offered the folder's name with no word on what a module path is.
6. Dependabot opened four pull requests about a minute after the first push. Each failed `dependency-review`, and so
   `ci-ok`, because `swerepo init --only github`, which turns Dependabot alerts and with them the dependency graph on,
   came later in "What's left".
7. `init` always cuts `swerepo-setup` from the default branch (ADR-20261126-df4d). Run from a branch of the person's
   own, it said nothing about that branch's commits being left out.

## Decision

1. The contact refusal quotes the answer and says: "Give 'github' for GitHub's private vulnerability reporting (the
   word itself, not a login), an email address, a link (https://…) or 'placeholder'". On a private repository it never
   suggests `github`, which it would then refuse, and `github` and `placeholder` are taken in any case (review
   P12-T04).
2. The menu's line is labelled for what it is, "The start menu's answers as flags: …", and at the end "(later
   questions are asked each time)". SWERepo doesn't gather every answer into one command.
3. A new repository's step is `gh repo create --source . --remote origin --private --push`, with `--public` named for
   GitHub Free, as `_first_push` already did.
4. Where CI runs `dependency-review`, a new repository's GitHub step says to run it right after the push, before
   Dependabot's first pull requests run CI, and the next step says to re-run the failed jobs of any opened before.
5. `add service`'s description counts the service's own files and SWERepo's (created, rewritten, blocks added), leaves
   out the editors and SeamSpec, and says "Its ADR, still to write before merging: `swerepo adr new "…"`, then name
   it here." Without SWERepo's template it keeps its own headings, "What changed" and "Decisions and spec", and a
   merged file counts as rewritten (review P12-T05).
6. Before the Go module question, one line says a module path is usually the repository's address without `https://`
   (`github.com/<owner>/<repository>`), and that the folder-name default builds and tests the same but can't be fetched
   by others. SWERepo doesn't ask `gh` for a login to guess the address: that would be a network call in a question.
7. Run from a branch that isn't the integration branch, the default branch or the one it writes on, `init` says before
   asking: "You're on <branch>: swerepo-setup is cut from <base>, never from <branch>, so what is committed only on
   <branch> won't be in it." Where it cuts from is unchanged.

**Alternatives considered:**
- **Gather every answer into the command it equals.** Complete, but each question would need threading through the
  run; the menu's answers are the ones people repeat.
- **`init` re-runs Dependabot's failed checks after applying GitHub's settings.** It would act on pull requests the
  person didn't open; a step in "What's left" leaves that to them.
- **Cut `swerepo-setup` from the branch checked out.** It would change ADR-20261126-df4d's rule, which keeps the setup
  pull request free of unrelated work.

## Enforced Invariants

None. The tests in `tests/test_trial_p12.py` and the updated ones beside them cover each point; none is a rule worth
locking on its own.

## Consequences

- Both trials' steps run as written, in order, from a blank folder.
- Not done here: a warning when a new ADR, progress entry or spec still holds template text (offered, not decided),
  and CI that runs only the jobs of the services a pull request touches (an idea for 0.6).
