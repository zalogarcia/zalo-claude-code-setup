# Brief section: review rounds that end

Paste the block below into any brief whose delivery goes through a code review (qa-agent,
qa-audit, or a reviewer from another model family) before it ships. It is the shared
review vocabulary of this setup: `~/.claude/agents/qa-agent.md`, the qa-audit workflow and
`~/.claude/rules/agent-contracts.md` use exactly these words.

## Why this section exists

A review loop does not converge by itself. Old bugs keep starting new rounds, each round
re-reads the whole diff, and the fix for round 3 adds the finding of round 4. Rounds end
when only new bugs can block, when a re-review reads only the new diff, and when round 4
is a design question instead of another fix list.

---

## Review rounds (paste into the brief)

````markdown
## Review rounds and risk tier

**Risk tier first.** The changed paths set the tier, not the author. Put the tier and the
paths that decided it in the PR body and the report.

- `docs` (only Markdown or comments, plans, ship records): run the gates (lint, links) and
  merge. No review agents.
- `standard`: one review with no INTRODUCED finding above LOW. A change over 150 lines, a
  new feature or a data deletion path gets the full `/qa-loop`.
- `sensitive` (billing and pricing; sign in, roles, permissions, tenant isolation, RLS;
  migrations; CI and deploy workflows; installers and auto updaters; bulk messages to
  customers): the standard bar, plus a deep pass (the qa-audit workflow or a second
  reviewer from another model family), plus the owner's explicit OK before the merge,
  given after they saw the tier and the deciding paths.

**Layout before review.** Anything a person will look at is measured before round 1:
`~/.claude/brief-sections/layout-check.md`.

**Finding origin.** Every review finding carries `INTRODUCED` (the defect is on a line
the diff adds or changes, or the diff newly makes it reachable) or `PRE-EXISTING` (git
blame puts it on the base, and the diff does not make it worse). Only INTRODUCED findings
can block a ship. PRE-EXISTING ones go to a "Follow ups" list in the report and never
start a fix round. An untagged finding: tag it yourself with `git blame` against the base
before you fix anything.

**Bug class.** Every finding names its class in a few words and lists EVERY site of that
class in the diff. Fix every site in one round, not the one line that was quoted.

**Flaky tests and property tests.** A test that passes only some of the time is a bug, in
the test or in the code. No fixed sleep as a wait for state, and no re-runs until it goes
green (a test runner retry option, a rerun plugin, a retry loop). Wait on the condition
itself (fake timers, an awaited event, `vi.waitFor` or `expect.poll`, or a loop that
re-checks the state until a deadline), or find the cause and fix it, or delete the test
and write down why in the commit. Code that handles money, parses outside input or must be
idempotent gets a property test (fast-check, Hypothesis) beside its example tests. A
reviewer files a fixed sleep used as a wait, or a runner retry, that the diff adds to a
test as an INTRODUCED MEDIUM finding, and such code with no property test as LOW. A retry
setting passed to the code under test (`retry: false` in a query client) is not a re-run.
`~/.claude/hooks/flaky-test-nudge.py` warns the author when an edit adds one.

**Rounds.** Round 1 reviews the full diff against its base. Round 2 and later review ONLY
the incremental diff since the last reviewed head (`git diff <last reviewed head>..HEAD`),
with the previous findings pasted in by title, and never re-report a finding that was
already reported or resolved. The dispatch names the round, the last reviewed head and the
diff. Keep a short table of rounds in the report (below), so the number comes from the
record and not from memory.

**The verdict line decides.** Every qa-agent return ends in one line: `VERDICT: PASS`,
`VERDICT: FINDINGS critical=a high=b medium=c low=d`, `VERDICT: REEVALUATE` or
`VERDICT: BLOCKED`. Nothing above LOW is a pass. A return with no such last line counts as
no review: run it again, and never write the line in by hand.

**Round 2 asks the structure question.** When rounds 1 and 2 both have findings, stop
before round 3 and compare their bug classes:
- Round 2 found a class round 1 already found: do not start round 3 as a fix round. Name
  the structured source of truth that removes the class (a parsed field, a typed record, a
  state the code owns) and change to it. Designs that derive truth from free text or from
  clocks are the usual root.
- Round 2's classes are new: write one line that says why they are not one class, and go
  on to round 3.

**After round 3 without a pass,** the reviewer stops listing fixes and returns
`RE-EVALUATE APPROACH` with the shape of the problem. Do not start round 4 as another fix
round: change the structure, or hand the same problem to another model family with the
diagnosis attached, or stop and report.

**Throwaway branches.** A branch that only changes files in a `scratch` or `spike` folder
usually needs one round, not a loop. A sensitive path keeps its full bar.

**How to revert.** Every PR body states how to revert it in one step (flag off first, then
code), with the exact command.

**Report these lines:**

```
Risk tier: <docs|standard|sensitive> (deciding paths: ...)
Rounds to pass: <n> (or "not passed after <n>, RE-EVALUATE APPROACH")
How to revert: <one step, exact command>

### Review rounds
| round | reviewer | head | origin | severity | class | outcome |
|---|---|---|---|---|---|---|
| 1 | qa-agent | abc1234 | INTRODUCED | HIGH | async reply paints a stale location | fixed |
| 1 | qa-agent | abc1234 | PRE-EXISTING | MEDIUM | unbounded list query | follow-up |
```

`outcome` is one of `fixed`, `rejected` (the finding was wrong; say why in one line below
the table), `intentional` (the behaviour is wanted), `not-mattering` (real but not worth a
change) or `follow-up` (PRE-EXISTING). One row per finding, every round.
````
