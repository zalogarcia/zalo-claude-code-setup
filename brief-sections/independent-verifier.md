# Brief section: independent verifier

Paste **Part A** and **Part B** below into any brief that delivers something. Part A is
filled in by whoever writes the brief. Part B is copied in with its slots empty, and is
filled in by the worker at the end of its run.

## Why this section exists

A worker cannot verify its own work. It has the same context and the same blind spot, and
it has already decided the thing works. So the verification comes from a separate agent
with fresh context, dispatched at the end of the run, once the work and a draft of the
report are on disk. A rule quoted as a loose sentence is dropped in a long run; a section
with named slots and a closing checklist is not.

---

## Part A: Acceptance criteria (paste into the brief, filled in)

````markdown
## Acceptance criteria

The independent verifier is handed these criteria verbatim. They are written here, before
the work starts, by the person who wants the work, so the worker is not the author of its
own passing grade.

| # | Criterion (observable, not "the code exists") | What would prove it | Expected result |
|---|-----------------------------------------------|---------------------|-----------------|
| 1 |                                               |                     |                 |
| 2 |                                               |                     |                 |

Repo: <path>
VERIFY.md: <path to the repo's `.claude/VERIFY.md`, or `none` (then `/repo-init` makes one)>
Surfaces this touches: <the deploy surfaces, named the way VERIFY.md names them, or `none`>
Live surface: <URL or port, or `none`>
Credentials the verifier needs: <names only, never values, or `none`>

The "What would prove it" column is the SHAPE of the proof (a green deploy of this service,
a form that submits, 43 scenarios passing), not the command. The verifier chooses the
command itself, from `.claude/VERIFY.md`.
````

---

## Part B: Independent verifier (paste into the brief verbatim, slots empty)

````markdown
## Independent verifier (after your draft report is on disk, before your final report)

Your run ends in this order:

1. **Draft report.** Write the full report as it stands to a file, with the
   `## INDEPENDENT VERIFIER` block below still empty. The verifier is the most expensive
   step of a run: if a usage limit ends the run there, the draft is what survives.
2. **Commit** the work, if this brief lets you commit.
3. **Verifier.** ONE dispatch to a fresh context agent, described below.
4. **Final report.** The draft brought up to date, with the verdict pasted in word for word.

Pick the verifier by surface:

- A live UI or browser surface goes to `live-test`.
- Code behaviour, data correctness, wiring, migrations and API responses go to `qa-agent`.
- Both surfaces in one delivery: dispatch both, paste both blocks.

Their return contract, with what each marker means, is `~/.claude/rules/agent-contracts.md`.
When you can, let a different model verify than the one that wrote the work. In a headless
run dispatch in the foreground: a background agent dies when the run ends.

Give a verifier read only access. A signed in browser check runs in a browser context of
its own and leaves no session behind.

### The dispatch prompt has exactly three parts

Build it from these three and stop. Leave out your summary of the change, the list of what
you tested and any sentence that says something works: a verifier that reads your
conclusion inherits it.

1. **The acceptance criteria, verbatim.** Do not reword, reorder or narrow them.
2. **The repo path and the path to its `.claude/VERIFY.md`**, plus the surfaces this
   delivery touches. Not a command.
3. **This instruction, verbatim**:

   "Read the repo's `.claude/VERIFY.md` FIRST. For each surface named above, find the proof
   signal VERIFY.md requires and run THAT. Only if VERIFY.md names nothing for a surface do
   you derive a check from the acceptance criteria, and then say so under 'VERIFY.md gap'.
   Choose every command yourself before you read anything the worker says about what it
   ran. Run each command yourself. Paste the raw output including the exit code, plus the
   run id or deploy id where the proof has one. Judge each criterion against its expected
   result only. If a command cannot run, say which one and why, and do not grade that
   criterion. Emit your contract marker."

Why no command: a real command can run green and prove the wrong thing. If you hand the
verifier your command, the wrong thing is proved twice. A second agent that picks its own
proof is the only thing that catches it.

### What the verifier owes you

Raw output with the exit code for every command, and its contract marker. A return that
says "looks correct" with no output has verified nothing: dispatch once more with the
instruction quoted.

### One re-verify, then report honestly either way

Only an INTRODUCED finding or a check that did not run fails a verdict; a PRE-EXISTING
finding goes to a "Follow ups" list (`~/.claude/brief-sections/review-rounds.md`). A failing
verdict gets ONE fix and ONE re-verify, by a fresh dispatch with the prior verdict pasted
under its own heading. After that you report what you have, a failing verdict included. Do
not soften it and do not run the verifier again hoping for another answer.

### Paste this block into your report, with every slot filled

## INDEPENDENT VERIFIER

Verifier agent: none
Criteria handed over: none
Proof source: none
Proof command (chosen by the verifier): none
Proof run id: none
Verdict marker: ## VERIFIER COULD NOT RUN
Raw output (verbatim, with exit code):
```
none
```
Re-verify: not needed
VERIFY.md gap: none
Could not verify because: n/a

### Closing checklist

- [ ] `Verifier agent:` names `qa-agent` or `live-test`, or `Could not verify because:` says why not.
- [ ] `Criteria handed over:` lists the criterion numbers you pasted verbatim.
- [ ] `Proof source:` is `.claude/VERIFY.md: <signal name>`, or `derived from criteria`.
- [ ] `Proof command` is the command the VERIFIER picked and ran.
- [ ] `Verdict marker:` is the marker the verifier emitted, copied character for character.
- [ ] `Raw output` is the pasted output with its exit code, not a paraphrase.
- [ ] Your opening lines and the `Verdict marker:` line say the same thing. With an issue or
      blocked marker, the opening lines do not say shipped, live or verified.
````
