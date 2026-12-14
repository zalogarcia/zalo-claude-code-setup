---
description: 'Deepen a brief before work starts ("deeper, not bigger"): name the goal beyond the goal, what a top expert would do that the brief does not ask for, the rawest data, the expert''s methods and tools, and the outside check that proves the result, then rewrite the brief with Goal beyond, Method and Outside judge lines. Use before dispatching an analysis, strategy or research brief, or when the user says "deepen". Not for bug fixes, narrow edits or creative spec work unless they ask.'
---

# /deepen: deeper, not bigger

A pass over a brief BEFORE any work starts. It makes the job deeper (better method, rawer data, a real proof) without making it bigger (no new deliverables). Source: Felix Rieseberg, "How to be more ambitious: A tutorial for humans with models" (2026-10-13).

## When it runs

- **By default:** analysis, strategy and research briefs, meaning work that ends in a decision or a meeting. Run it on the brief file before you dispatch the agent.
- **On request ("deepen"):** any brief. On creative briefs skip Step 1: Felix says altitude "works less well for creative endeavors".
- **Never:** bug fixes, narrow edits, mechanical jobs, or work owned by a skill with its own spec.

## Steps

1. **Altitude.** Write the goal one level above the asked job in one line ("keep the apps crash free", not "fix this crash"). One level only. Do not widen the job to it: it goes in the brief as `Goal beyond:` so the worker aims its method at it.
2. **Depth.** Answer the four questions in writing:
   1. What would the best professional in this field do here that the brief does not ask for?
   2. What is the rawest material they would start from? Raw rows, logs, transcripts, recordings, not summaries or dashboards. Name the exact source and how to read it.
   3. Which methods and tools would they use? Name the method, not a role. "Models often switch vocabulary without actually switching methods", so each method must change a step the worker does.
   4. What, other than the model, would show the result is right? A tool the worker runs, a recount by script, the same claim tested on data the job did not use (another week, a held out window), or a live rig.
3. **Range.** Rewrite the job as verbs, not nouns: not "a report" but "get the user to a yes or no on X with evidence they can check in 2 minutes". Name 2 to 4 fields by the METHOD each brings. One must be an adversary: what a skeptic does to break the conclusion. Methods, never role play ("do what a short seller does", not "write like a short seller").
4. **Rewrite the brief.** Keep its scope, limits and acceptance criteria exactly as they were. Add one section of at most about 15 lines:
   - `Goal beyond:` the line from Step 1 (skip it on creative briefs).
   - `Method:` the raw sources from 2.2 and the methods from 2.3 and Step 3, as steps.
   - `Outside judge:` the check from 2.4. The worker runs it on its own result and pastes the output in its report.

## Guards

- **Scope.** The pass deepens the method and the proof. It never adds a deliverable. A step that would add a deliverable, a cost, a write, a schedule or a message to anyone goes to the user as a question before the dispatch.
- **Stop rules stay.** The 3+ Fixes Rule (`~/.claude/rules-ref/problem-solving.md`), `~/.claude/hooks/loop-detector.py` and the gates are unchanged. A harder goal is fine; repeating a failed fix is not.
- **Targets.** Hard targets (a number, a deadline) go in only when the user set them.
- **Not a verifier.** The Outside judge is the worker's own check on its result. The independent verifier (`~/.claude/brief-sections/independent-verifier.md`) still runs after it.

## Output

The brief file with the added section. Tell the user only when the pass raised a question under Guards; otherwise dispatch as normal.
