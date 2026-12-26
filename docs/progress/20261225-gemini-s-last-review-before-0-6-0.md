# 2026-12-25 · Gemini's last review before 0.6.0

**Branch:** `chore/pre-0.6.0-review`

## Done

Gemini reviewed what changed since its last look at Phase 13 (review P13-R, [closed](../reviews/phase-13-release.md) after three rounds). It accepted the fix of P13-F10 and found eight things. All were real and are fixed, with tests that failed before:

- **P13-R01, the charts rule** (`swerepo/chartrule.py`, `hygiene/charts@1`): it refused harmless edits (a comment after a command, a helper's `local chart`) and missed lost checks (`|| true` before a report, a step-level `if:`, a result changed in arithmetic). Also closed: a `continue-on-error` with an expression.
- **P13-R02, `pr.deploy`:** a chart split from a shared one that stays is new, so its stored state needs an ADR; a service renamed with its chart needs none.
- **P13-R03, `--start` with `--charts`:** two cases ran a starter and then stopped with an error. Both are refused before anything starts, and naming a recorded project beside a started root is no longer refused.
- **P13-R04:** a test holds the list of templates chosen by content to what a plain Python repository is given.
- **P13-R05, the charts rule again** (round 2): it took printed text for changes (`echo "let us check chart=$chart"`), and missed `--exclude` on kube-linter's own line and a `report` in a pipe. The causes are fixed, and 82 edits, harmless and not, are tried in one test.
- **P13-R06, `pr.deploy`** (round 2): one shared chart's volume no longer accounts for the volumes of both charts that replace it.
- **P13-R07 and P13-R08** (round 3): the fix of R06 asked for an ADR when two charts share a values file, and the charts rule took the words a `for` goes through for the one it sets. Gemini's verdict was ready to release once R07 is fixed; it hasn't seen these two fixes.

Copilot then found nine more on [PR #67](https://github.com/swerepo/swerepo/pull/67), in three reviews, all fixed with tests that failed before:

- the charts rule missed `$((failed=0))` inside a text of several lines, where bash still runs it (in a here-document too);
- two charts using a values file that sits in one of them: an edit to it asked for an ADR;
- a shared chart's two volumes, one to each of two renamed services, asked for one too;
- the charts rule refused `|& tee` where `2>&1 | tee` is fine;
- what matching retired charts held is now one pool, so three services renamed from two charts find their three volumes;
- storage a shared chart turned on in two of its files counted twice, so splitting it asked for no ADR;
- the charts rule missed arithmetic that goes on over several lines;
- a chart moved into the folder of its own values file asked for an ADR;
- the pool gave volumes out first come, first served, so a renamed service could be left without the one it needed. It now gives them out as well as they can be.

After the third review the charts rule was compared with bash itself on 1,704 generated snippets. Of the 785 that lose a failure, it misses none (nine at first, `x=($((failed=0)))`). It also showed ordinary edits still refused, now allowed: `failed=1` on a line of its own, and `continue`, `break` or `return` in a loop or function of the team's own.

ADR-20261223-8c26 ("As built") says so. No locked rule changed.

## Next

- The 0.6.0 release.
