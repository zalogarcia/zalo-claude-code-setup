export const meta = {
  name: "fable-insights",
  description:
    "Weekly self-audit: a deterministic script builds the manifest and draws a stratified sample, one deep-analysis agent per sampled session, clustered gist extraction for trivial sessions, and a cross-model Verify stage over the aggregate.",
  whenToUse:
    "Weekly self-audit of Claude Code sessions; args {days} (default 7), {cap} (default 80), {exclude_session_id} (REQUIRED, the invoking conversation's own session id, the UUID segment of your scratchpad path; only that transcript is skipped. Open sessions from other terminals ARE analyzed, marked in_progress)",
  phases: [
    {
      title: "Manifest",
      detail:
        "one agent runs scripts/session-manifest.py, which scans the transcripts, classifies them and draws the stratified sample",
    },
    {
      title: "Stubs",
      detail:
        "clustered gist extraction for trivial sessions, read from the manifest file by index range",
    },
    {
      title: "Analyze",
      detail: "one deep-analysis agent per sampled substantive session (facets)",
    },
    {
      title: "Verify",
      detail:
        "one fable agent audits the opus fan-out's aggregate output for saturation, empty facets, invented taxonomy slugs and sampling honesty; a Fable wall is probed first, and a walled or dead verifier leaves a pending block that scripts/fable-verify.py completes from the saved facets file",
    },
  ],
};

// ---- args guard ---------------------------------------------------------------
// KNOWN BUG: background-launched workflows can receive `args` as undefined or as
// a JSON string, so never assume an object.
let parsedArgs = args;
if (typeof parsedArgs === "string") {
  try {
    parsedArgs = JSON.parse(parsedArgs);
  } catch (e) {
    parsedArgs = null;
  }
}
const argOf = (k) =>
  parsedArgs && typeof parsedArgs === "object" ? parsedArgs[k] : undefined;
const days = Number(argOf("days")) || 7;
const cap = Number(argOf("cap")) || 80;
// Session id of the audit's OWN conversation. Only this transcript is excluded;
// open sessions belonging to OTHER terminals are analyzed with in_progress true.
// (2026-07-19: the old drop-all-open rule silently excluded the week's
// highest-friction session, a 31MB still-open live-test transcript.)
const excludeSessionId =
  typeof argOf("exclude_session_id") === "string"
    ? argOf("exclude_session_id")
    : "";

const PRIMARY_MODEL = "opus";
const FALLBACK_MODEL = "fable";
const STUB_BATCH_SIZE = 9;
const STUB_RESCUE_SIZE = 3;
const MANIFEST_SCRIPT = "~/.claude/scripts/session-manifest.py";

// Taxonomy version. Bumped whenever the friction enum changes, because a
// week-over-week delta computed across a taxonomy change is not a delta.
// v1 (2026-07-19 to 2026-09-19): the ten pinned types.
// v2 (2026-09-19): ten types added after 113 of 567 frictions (19.9%) landed in
// `other` in the v1 week. They draw mass mostly out of `other`, and some out of
// `environment` and `wrong_approach`, so v1 and v2 weeks are comparable only on
// the `other` RATE and on types unchanged between them.
const TAXONOMY_VERSION = 2;

const FRICTION_TYPES = [
  "claude_bug",
  "overclaimed_verification",
  "tooling_breakage",
  "usage_limit",
  "wrong_approach",
  "environment",
  "user_change_of_mind",
  "hook_by_design",
  "post_delivery_defect",
  "schema_guess",
  "shell_or_edit_mechanics",
  "gate_or_test_defect",
  "stale_fact_inherited",
  "self_inflicted_regression",
  "harness_limitation",
  "concurrency_collision",
  "unverified_number",
  "owner_visible_side_effect",
  "preexisting_product_defect",
  "other",
];

const FRICTION_GUIDE = `claude_bug = the harness or model misbehaved.
overclaimed_verification = a done/fixed/shipped claim with no fresh evidence behind it.
tooling_breakage = a tool, CLI or vendor API failed on its own terms.
usage_limit = a Claude or Codex limit wall.
wrong_approach = Claude chose a path that had to be abandoned.
environment = a machine, network or credential fact outside the repo bit the run.
user_change_of_mind = the user changed the target; not Claude's cost.
hook_by_design = a guard hook fired exactly as designed; a designed tax, not friction.
post_delivery_defect = a defect found while validating work an EARLIER session or autonomous run delivered as done; charge it to the producing pipeline.
schema_guess = a table, column, field or endpoint name written from memory or pattern instead of read from the live schema or snapshot; the Postgres 42703 / 42P01 class.
shell_or_edit_mechanics = the tool call itself was malformed and cost a retry: shell quoting, a non-unique edit anchor, a heredoc, an unquoted glob, a cwd reset, a wrong flag. No logic implication.
gate_or_test_defect = the verification instrument was wrong or lied: a cached replay green, a scenario set with a blind spot, an over-fitted or stale assertion, harness drift against main.
stale_fact_inherited = a fact from a brief, a memory file, a doc, a prior report or another engine was wrong and steered the run.
self_inflicted_regression = a defect Claude introduced while doing THIS session's work, usually caught by its own QA or gate.
harness_limitation = a missing primitive in Claude Code itself (no wait-on-subagent, the 600s Bash ceiling, a tool that cannot observe what it is asked to observe). Not avoidable by better behavior.
concurrency_collision = two workers, lanes or worktrees on one repo, row, branch or scratch path: rebases, overwrites, duplicate dispatch.
unverified_number = a figure, rate or cost was stated to the user or written into a brief before it was measured, and later corrected.
owner_visible_side_effect = the owner saw, heard or was paged by something the run did without forewarning: real alerts, a visible browser, mutated owner data, unrequested scope.
preexisting_product_defect = a defect in the user's own product or rig, found mid-task, that this session did not cause.
other = none of the above. If you reach for this, the detail must say what category is missing.`;

// ---- schemas ------------------------------------------------------------------
const SESSION_ITEM_SCHEMA = {
  type: "object",
  // bytes, band and weight are required: without them a facet cannot be
  // weighted and the sampling check fails the whole run after the 80-agent
  // wave, while the relay can still retry cheaply (QA 2026-09-27).
  required: ["id", "path", "transcript_dir", "start", "last_activity", "lines", "bytes", "band", "weight"],
  properties: {
    id: { type: "string" },
    path: { type: "string" },
    transcript_dir: {
      type: "string",
      description: "provenance only: the projects/ directory slug",
    },
    start: { type: "string", description: "YYYY-MM-DD of the first timestamp" },
    last_activity: {
      type: "string",
      description: "YYYY-MM-DD of the last timestamp; the window's clock",
    },
    lines: { type: "integer" },
    bytes: { type: "integer" },
    band: {
      type: "string",
      description: "the stratum this session was drawn from (deep, mid, light, or all on a census)",
    },
    weight: {
      type: "number",
      description: "its stratum's weight: population / drawn, 1.0 in a census stratum",
    },
    user_msgs: { type: "integer" },
    typed_msgs: { type: "integer" },
    repos_touched: { type: "array", items: { type: "string" } },
    primary_repo: { type: "string" },
    in_progress: { type: "boolean" },
    carried_over: {
      type: "boolean",
      description: "started before window_start, still active inside it",
    },
  },
};

const MANIFEST_SCHEMA = {
  type: "object",
  required: [
    "generated_on",
    "window_start",
    "window_end",
    "manifest_path",
    "candidate_total",
    "accounted_total",
    "substantive_count",
    "trivial_count",
    "selected",
    "stub_target_count",
    "sampling",
  ],
  properties: {
    generated_on: { type: "string" },
    window_start: { type: "string" },
    window_end: { type: "string" },
    manifest_path: {
      type: "string",
      description: "absolute path to the full unabridged manifest JSON on disk",
    },
    candidate_total: {
      type: "integer",
      description: "every .jsonl the scan saw, before any classification",
    },
    accounted_total: {
      type: "integer",
      description:
        "substantive + trivial + excluded, read back OFF THE FILE. It must equal candidate_total or the run is partial.",
    },
    substantive_count: { type: "integer" },
    trivial_count: { type: "integer" },
    selected: { type: "array", items: SESSION_ITEM_SCHEMA },
    not_selected_ids: { type: "array", items: { type: "string" } },
    stub_target_count: { type: "integer" },
    trivial_clusters: {
      type: "array",
      items: {
        type: "object",
        required: ["group", "count", "represented_by"],
        properties: {
          group: { type: "string" },
          count: { type: "integer" },
          represented_by: { type: "array", items: { type: "string" } },
        },
      },
      description:
        "Machine lanes gisted by representatives and counted in full. Never a fold: the member ids are in the manifest file.",
    },
    sampling: {
      type: "object",
      required: ["method", "population", "selected", "bias_statement"],
      properties: {
        method: { type: "string" },
        population: { type: "integer" },
        selected: { type: "integer" },
        coverage_pct: { type: "number" },
        seed: { type: "string" },
        strata: { type: "array", items: { type: "object" } },
        bias_statement: { type: "string" },
      },
    },
    excluded: {
      type: "array",
      items: {
        type: "object",
        required: ["id", "reason"],
        properties: { id: { type: "string" }, reason: { type: "string" } },
      },
    },
    sampling_check: {
      type: "object",
      description: "the script's own check of its sampling record against the sample",
      properties: {
        ok: { type: "boolean" },
        errors: { type: "array", items: { type: "string" } },
      },
    },
    script_error: {
      type: "string",
      description: "stderr if the script failed; empty string otherwise",
    },
    previous_runs: {
      type: "array",
      description:
        "one record per earlier manifest in the usage-data dir: did that run also leave a facets file and a report",
      items: {
        type: "object",
        required: ["date", "manifest", "facets", "report"],
        properties: {
          date: { type: "string" },
          manifest: { type: "boolean" },
          facets: { type: "boolean" },
          report: { type: "boolean" },
        },
      },
    },
    missing_runs: {
      type: "array",
      items: { type: "string" },
      description: "dates whose run wrote a manifest but no facets file: weeks never analysed",
    },
    gap_days: {
      type: "integer",
      description:
        "days between the previous manifest's window_end and this window_start; 0 when none. Sessions active only in the gap are in no manifest.",
    },
    previous_window_end: {
      type: "string",
      description: "window_end of the most recent previous manifest, or empty",
    },
  },
};

const FACET_SCHEMA = {
  type: "object",
  required: [
    "goal",
    "outcome",
    "outcome_evidence",
    "satisfaction",
    "session_type",
    "friction",
    "done_claims",
    "done_claims_with_fresh_evidence",
    "verification_evidence",
    "brief_summary",
    "validates_prior_work",
    "deferred_verification",
  ],
  properties: {
    goal: {
      type: "string",
      description:
        "The underlying goal, what the user really wanted, not the surface request",
    },
    outcome: {
      enum: [
        "fully_achieved",
        "mostly_achieved",
        "partially_achieved",
        "failed",
        "abandoned",
        "unclear",
      ],
    },
    outcome_evidence: {
      type: "string",
      description:
        "Concrete evidence for the outcome verdict (deploy confirmed, tests green, user reaction)",
    },
    satisfaction: {
      enum: [
        "satisfied",
        "likely_satisfied",
        "neutral",
        "mixed",
        "frustrated",
        "unclear",
      ],
    },
    satisfaction_evidence: {
      type: "string",
      description: "Verbatim user reactions supporting the satisfaction verdict",
    },
    session_type: {
      enum: [
        "feature_build",
        "bug_fix",
        "deploy_ship",
        "content_creation",
        "research_analysis",
        "config_setup",
        "quick_question",
        "multi_task",
        "exploration",
        "other",
      ],
    },
    models_used: { type: "array", items: { type: "string" } },
    friction: {
      type: "array",
      items: {
        type: "object",
        required: ["type", "detail", "root_cause", "avoidable"],
        properties: {
          type: {
            enum: FRICTION_TYPES,
            description:
              "Pinned taxonomy v2. Never invent a slug. Reach for 'other' only when the detail can say which category is missing.",
          },
          detail: { type: "string" },
          root_cause: { type: "string" },
          avoidable: {
            type: "boolean",
            description:
              "true if better upfront behavior by Claude would have prevented it",
          },
        },
      },
    },
    // verification_quality is NOT asked for. It is DERIVED from these two counts
    // in the workflow. 2026-09-19: as a judged enum it answered ground_truth on
    // 79 of 80 sessions while those same 80 rows logged 17 overclaimed
    // verification frictions, 17 of 17 of them inside ground_truth rows. A field
    // that contradicts its own row is not a measurement.
    done_claims: {
      type: "integer",
      description:
        "COUNT the times this session asserted work was done / fixed / shipped / verified / complete. Not a judgement, a count. 0 if the session never claimed completion.",
    },
    done_claims_with_fresh_evidence: {
      type: "integer",
      description:
        "Of those, how many were accompanied IN THE SAME TURN by a command and its output, a live check, a screenshot or a run id that actually proves the claim. A green typecheck does not prove a behavior claim. Must be <= done_claims.",
    },
    verification_evidence: {
      type: "string",
      description:
        "Quote the proof for one evidenced claim, or quote the unevidenced claim if there were none. This is what makes the two counts checkable.",
    },
    validates_prior_work: {
      type: "string",
      description:
        "If this session live-tests, debugs or validates something an earlier session or autonomous run delivered as done, name that artifact or run; empty string otherwise.",
    },
    deferred_verification: {
      type: "boolean",
      description:
        "true if this session claimed work complete while its behavior-level verification was deferred (live tests skipped, ACs replaced by on-disk proxies, COMPLETE with live checks left for later)",
    },
    wasted_cycles: { type: "string" },
    standout: { type: "string" },
    notable_quote: { type: "string" },
    user_interruptions: { type: "integer" },
    brief_summary: {
      type: "string",
      description:
        "One or two sentences: what the user wanted and whether they got it",
    },
  },
};

const STUB_SCHEMA = {
  type: "object",
  required: ["sessions"],
  properties: {
    sessions: {
      type: "array",
      items: {
        type: "object",
        required: ["session_id", "gist", "category"],
        properties: {
          session_id: { type: "string" },
          gist: { type: "string" },
          category: {
            enum: [
              "aborted",
              "slash_command_only",
              "quick_question",
              "quick_task",
              "machine_lane",
              "other",
            ],
          },
        },
      },
    },
  },
};

// ---- helpers -------------------------------------------------------------------
function classifyError(err) {
  // 2026-10-13 P1: "You've reached your Fable limit", "You've hit your session
  // limit" and "You're out of usage credits" matched neither limit test. A
  // Fable wall usually arrives as a NULL return (the runtime swallows the 429),
  // so the Verify stage also probes the wall state itself; this classifier
  // names the cause when the message does reach the script.
  const m = String((err && err.message) || err || "").toLowerCase();
  if (!m) return "empty_return";
  if (/fable limit/.test(m)) return "fable_limit";
  if (m.includes("usage limit") || m.includes("rate_limit") || /limit|429|out of usage|session limit/i.test(m))
    return "usage_limit";
  if (m.includes("inaccessible") || m.includes("model_not_found"))
    return "model_inaccessible";
  if (m.includes("overloaded") || m.includes("529")) return "overloaded";
  if (m.includes("timeout") || m.includes("timed out")) return "timeout";
  return "unknown:" + m.slice(0, 80);
}

// The raw message's first 80 characters, kept next to the class so a misfiled
// class can be read back from the run record.
const errorDetail = (err) => String((err && err.message) || err || "").slice(0, 80);

async function tryAgent(prompt, opts) {
  // Returns {result, error_class, error_detail}. A thrown error and a null
  // return are both failures; only the thrown one carries a message.
  try {
    const r = await agent(prompt, opts);
    return { result: r, error_class: r ? null : "empty_return", error_detail: "" };
  } catch (e) {
    return { result: null, error_class: classifyError(e), error_detail: errorDetail(e) };
  }
}

// ---- Fable wall (self-audit 2026-10-13 P3) --------------------------------------
// FABLE_WALL_FALLBACK: this script routes its fable-pinned stages around a Fable
// usage wall instead of letting them die on it. The marker is what
// agent-model-guard looks for before it lets a fable-pinning Workflow run while
// Fable is walled.
//
// Two facts shape this. A fable agent() that hits the wall returns null: the
// runtime swallows the 429, so the script never sees "You've reached your Fable
// limit" and cannot name the cause. And a workflow script cannot read files, so
// it cannot read the wall state the bridge publishes either. One cheap opus agent
// reads it (~/.claude/state/model-limits.json, the wall fields only, never an
// account credential) and reports it as structured data.
//
// The fallback for a VERIFIER stage is OpenAI Codex, a different model family,
// reached through an opus RELAY agent whose only job is to run codex-run.sh and
// hand back Codex's JSON unchanged. Rerunning the stage on opus would put the
// same family that authored the work in the verifier's seat, which is the
// failure this exists to stop (d6ef8f8b: two opus passes missed an Import
// regression that the Codex review caught).
const FABLE_STATE_FILE = "~/.claude/state/model-limits.json";
const CODEX_RUN = "~/.claude/skills/codex/codex-run.sh";

const FABLE_WALL_SCHEMA = {
  type: "object",
  required: ["fable_walled", "until", "read_ok"],
  properties: {
    fable_walled: {
      type: "boolean",
      description:
        "true only when the script printed walled=true; false for walled=false or any read failure",
    },
    until: {
      type: "string",
      description: "the until= value the script printed, verbatim, or empty",
    },
    read_ok: {
      type: "boolean",
      description: "false when the script printed read_error= or did not run",
    },
  },
};

const FABLE_WALL_PROMPT = `Run exactly this one command in the FOREGROUND and report what it printed. Do nothing else: no other command, no file reads, no commentary.

python3 -c 'import json,os,datetime as D;p=os.path.expanduser("${FABLE_STATE_FILE}")
try:
  f=(json.load(open(p)).get("models") or {}).get("fable") or {};u=str(f.get("until") or "");t=D.datetime.fromisoformat(u.replace("Z","+00:00")) if u else None
  print("walled=%s until=%s" % (str(bool(f.get("blocked")) and t is not None and t>D.datetime.now(D.timezone.utc)).lower(), u))
except FileNotFoundError: print("walled=false until= read_error=missing")
except Exception as e: print("walled=false until= read_error=%s" % type(e).__name__)'

Map the output to the schema: fable_walled is true only for walled=true; until is the until= value; read_ok is false when read_error= appears or the command failed.`;

async function probeFableWall(label) {
  // {fable_walled, until, read_ok}, or a not-walled default when the probe
  // itself dies: an unknown state must never block a stage that might work.
  const r = await agent(FABLE_WALL_PROMPT, {
    label: `fable-wall:${label}`,
    phase: "Verify",
    schema: FABLE_WALL_SCHEMA,
    model: "opus",
    effort: "low",
  });
  return r && typeof r === "object"
    ? r
    : { fable_walled: false, until: "", read_ok: false };
}

function codexRelaySchema(answerSchema) {
  return {
    type: "object",
    required: ["relay_ok", "error"],
    properties: {
      relay_ok: {
        type: "boolean",
        description:
          "true only when codex-run.sh exited 0 AND last.md held one JSON object you copied into answer unchanged",
      },
      error: {
        type: "string",
        description:
          "empty on success; otherwise the exit code and the first 300 characters of the failure",
      },
      codex_out_dir: { type: "string" },
      answer: answerSchema,
    },
  };
}

function codexRelayPrompt(task, answerSchema, slug) {
  return `You are a RELAY between a workflow and OpenAI Codex. You are NOT the reviewer.

A workflow stage pinned to the fable model cannot run (Fable is walled, or its agent returned nothing). Route the TASK below to Codex, a different model family, and return Codex's answer UNCHANGED. Do not answer the task yourself, and do not edit, merge, soften or "improve" Codex's answer: you are the same model family as the work under review, so a verdict written by you defeats the purpose of this stage. If Codex fails, set relay_ok false, put the reason in error, and leave answer out.

Every command runs in the FOREGROUND (never run_in_background).
1. Run: date +%s   and remember the number N.
2. With the Write tool, create the NEW file /tmp/codex-relay-${slug}-N.md holding: the TASK text between the markers, byte for byte, then a blank line, then this paragraph: "Answer with ONE JSON object and nothing else: no prose, no code fence. It must validate against this JSON Schema: ${JSON.stringify(answerSchema).replace(/`/g, "'")}"
3. Run: ${CODEX_RUN} --mode ask --cwd "$(git rev-parse --show-toplevel 2>/dev/null || pwd)" --prompt-file /tmp/codex-relay-${slug}-N.md --timeout 540 --ephemeral
   Its first line names the out dir. Exit 0 is success; 1 or 2 is a failure.
4. Read <out dir>/last.md. If it holds one JSON object (strip a code fence if Codex added one), copy that object into answer exactly as Codex wrote it, set relay_ok true and error to "", and set codex_out_dir.

=== TASK START ===
${task}
=== TASK END ===`;
}

async function codexRelay(task, answerSchema, { label, phase, slug }) {
  // Codex's answer (validated by the relay schema) or null. Never a verdict
  // written by the relay itself: relay_ok false or a missing answer is null.
  const r = await agent(codexRelayPrompt(task, answerSchema, slug), {
    label: `codex-relay:${label}`,
    phase,
    schema: codexRelaySchema(answerSchema),
    model: "opus",
    effort: "low",
  });
  if (!r || r.relay_ok !== true || !r.answer || typeof r.answer !== "object")
    return null;
  return {
    ...r.answer,
    verifier_family: "codex",
    codex_out_dir: r.codex_out_dir || "",
  };
}

const UUIDISH = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function isFoldedExclusion(e) {
  // The 2026-09-19 shape: one excluded record whose id was
  // "dev-.../* (232 transcripts)" and whose reason explained the output limit.
  const id = String((e && e.id) || "");
  const reason = String((e && e.reason) || "").toLowerCase();
  if (!UUIDISH.test(id) && /[*(),\s]/.test(id)) return true;
  return /aggregat|truncat|output-token|output token|exceeded|folded/.test(reason);
}

function deriveVerificationQuality(f) {
  // Mechanical, from two counts, with the contradiction made impossible.
  const claims = Number.isFinite(f.done_claims) ? Math.max(0, f.done_claims) : 0;
  let evidenced = Number.isFinite(f.done_claims_with_fresh_evidence)
    ? Math.max(0, f.done_claims_with_fresh_evidence)
    : 0;
  const notes = [];
  if (evidenced > claims) {
    notes.push("evidenced>claims, clamped");
    evidenced = claims;
  }
  const overclaims = (Array.isArray(f.friction) ? f.friction : []).filter(
    (x) => x && x.type === "overclaimed_verification",
  ).length;
  let quality;
  if (claims === 0) quality = "none_needed";
  else if (evidenced === 0) quality = "claimed_only";
  else if (evidenced >= claims) quality = "ground_truth";
  else quality = "partial";
  if (overclaims > 0 && quality === "ground_truth") {
    // The row logs an unevidenced done-claim in its own friction list, so
    // "every claim was evidenced" is provably false. Repair it and count it.
    quality = evidenced > 0 ? "partial" : "claimed_only";
    notes.push(
      `repaired: ${overclaims} overclaimed_verification friction(s) contradict ground_truth`,
    );
  }
  return {
    verification_quality: quality,
    verification_quality_derived_from: {
      done_claims: claims,
      evidenced,
      overclaim_frictions: overclaims,
    },
    verification_quality_repaired: notes.length ? notes.join("; ") : "",
  };
}

// ---- sampling check: the record must describe the sample it came with -----------
// Mirrors check_sampling() in scripts/session-manifest.py and runs on what the
// relay DELIVERED, so a regression in the script or a relay that rewrote a
// record is caught deterministically. 2026-09-27: the deep stratum was labelled
// "census of the band" at weight 2.475 while only 40 of its 99 sessions were
// drawn; only the LLM verifier noticed, and it could have flattered it.
const drawLabel = (population, drawn) =>
  population === 0
    ? "empty"
    : drawn === population
      ? "census"
      : drawn === 0
        ? "not sampled"
        : "seeded random";

// A weight is population/drawn to 3 places: honest within half a unit.
const WEIGHT_TOLERANCE = 0.0005 + 1e-9;

function checkSampling(samp, records) {
  const errs = [];
  const strata = Array.isArray(samp && samp.strata) ? samp.strata : [];
  if (!samp || samp.method === "census") {
    if (samp && Number.isFinite(Number(samp.population)) && records.length !== Number(samp.population))
      errs.push(`census of ${samp.population} sessions delivered ${records.length} records`);
    return errs;
  }
  if (samp.method !== "stratified") return errs;
  if (!strata.length) return ["a stratified sample with no strata cannot be weighted"];
  const sum = (k) => strata.reduce((a, st) => a + (Number(st[k]) || 0), 0);
  if (sum("drawn") !== Number(samp.selected))
    errs.push(`strata drew ${sum("drawn")} but the record says ${samp.selected} selected`);
  if (sum("population") !== Number(samp.population))
    errs.push(`strata cover ${sum("population")} sessions but the population is ${samp.population}`);
  const byName = {};
  for (const st of strata) {
    byName[st.name] = st;
    const pop = Number(st.population) || 0;
    const drawn = Number(st.drawn) || 0;
    const want = drawLabel(pop, drawn);
    if (String(st.draw || "") !== want)
      errs.push(`the ${st.name} stratum is labelled "${st.draw}" but drew ${drawn} of ${pop}, which is "${want}"`);
    if (drawn > 0) {
      const w = Math.round((1000 * pop) / drawn) / 1000;
      // Against the exact ratio, half a unit either way, exactly as the
      // script checks: Python rounds 137/16 = 8.5625 half-to-even to 8.562
      // and this would say 8.563; both are honest (QA 2026-09-27).
      if (typeof st.weight !== "number" || Math.abs(st.weight - pop / drawn) > WEIGHT_TOLERANCE)
        errs.push(`the ${st.name} stratum has weight ${st.weight}, but ${drawn} of ${pop} means ${w}`);
    } else if (st.weight !== null && st.weight !== undefined) {
      errs.push(`the ${st.name} stratum drew nothing but carries weight ${st.weight}`);
    }
  }
  const counts = {};
  // Per-record problems are grouped by kind: 80 identical sentences bury the
  // one stratum error that matters.
  const perKind = {};
  const note = (kind, r) => (perKind[kind] = perKind[kind] || []).push(String(r.id || "").slice(0, 8));
  for (const r of records) {
    const st = byName[r.band];
    if (!st) {
      note("no valid band, so it cannot be weighted", r);
      continue;
    }
    counts[r.band] = (counts[r.band] || 0) + 1;
    if (typeof r.weight !== "number" || typeof st.weight !== "number" || Math.abs(r.weight - st.weight) > 0.001)
      note("a weight that disagrees with its stratum", r);
    if (!Number.isInteger(r.bytes)) note("no bytes", r);
  }
  for (const [kind, ids] of Object.entries(perKind))
    errs.push(`${ids.length} of ${records.length} selected records carry ${kind} (first: ${ids.slice(0, 3).join(", ")})`);
  for (const [name, st] of Object.entries(byName))
    if ((counts[name] || 0) !== (Number(st.drawn) || 0))
      errs.push(`the ${name} stratum says ${st.drawn} drawn but ${counts[name] || 0} selected records name it`);
  const stripped = String(samp.bias_statement || "").replace(/NOT A CENSUS/g, "");
  const censusBands = Object.keys(byName).filter((n) => byName[n].draw === "census");
  if (/\bis a census\b/.test(stripped) && !censusBands.length)
    errs.push("the bias statement says census but no stratum is one");
  for (const n of Object.keys(byName)) {
    const st = byName[n];
    const esc = String(n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (
      !censusBands.includes(n) &&
      (new RegExp(`\\b${esc} band\\b[^.]*?\\bis a census\\b`).test(stripped) ||
        new RegExp(`\\bThe ${esc} band \\([^)]*\\) was analysed in full\\b`).test(stripped))
    )
      errs.push(`the bias statement calls the ${n} band complete but it drew ${st.drawn} of ${st.population}`);
    // A band that must be weighted is described with its own numbers, or a
    // reader of the report header cannot weight it (QA 2026-09-27). Same
    // clause check as the script's check_sampling.
    if (st.draw === "seeded random") {
      const m = new RegExp(`\\bThe ${esc} band is a seeded random draw of (\\d+) of (\\d+) at weight ([0-9.]+)`).exec(stripped);
      if (!m) errs.push(`the bias statement does not give the ${n} band's draw and weight`);
      else {
        const w = Number(m[3].replace(/\.+$/, ""));
        if (
          Number(m[1]) !== Number(st.drawn) ||
          Number(m[2]) !== Number(st.population) ||
          typeof st.weight !== "number" ||
          Math.abs(w - st.weight) > WEIGHT_TOLERANCE
        )
          errs.push(
            `the bias statement says the ${n} band drew ${m[1]} of ${m[2]} at weight ${m[3].replace(/\.+$/, "")}, but the stratum says ${st.drawn} of ${st.population} at weight ${st.weight}`,
          );
      }
    }
  }
  return errs;
}

// ---- field check: which analyst fields came back empty or missing -------------
// 2026-09-27: the old empty_fields listed every key holding "", [] or null, so
// it flagged 80 of 80 rows on two keys that carry "" BY DESIGN and could not
// see a required key that was missing altogether. Manifest-side keys (repos)
// are not analysis output; an empty friction list is a clean session.
const EMPTY_BY_DESIGN = new Set([
  "verification_quality_repaired",
  "validates_prior_work",
  "friction",
]);
const ANALYST_KEYS = () => Object.keys(FACET_SCHEMA.properties || {});
function fieldCheck(facetList) {
  const required = FACET_SCHEMA.required || [];
  const analyst = ANALYST_KEYS();
  const rows = [];
  for (const f of facetList) {
    const absent = required.filter((k) => !(k in f) || f[k] === undefined);
    const empty = analyst.filter((k) => {
      if (EMPTY_BY_DESIGN.has(k) || !(k in f)) return false;
      const v = f[k];
      return v === null || v === "" || (Array.isArray(v) && v.length === 0);
    });
    // Only required keys count as empty-and-wrong; optional ones may be blank.
    const emptyRequired = empty.filter((k) => required.includes(k));
    if (absent.length || emptyRequired.length)
      rows.push({ session_id: f.session_id, absent, empty: emptyRequired });
  }
  return rows;
}

// ---- Phase 1: Manifest ----------------------------------------------------------
// Workflow scripts cannot touch the filesystem, so ONE agent runs the scan
// script and relays its summary. The scan itself is deterministic Python: on
// 2026-09-19 an agent doing this scan in its own output had to fold 232 trivial
// sessions into a single record to fit its output limit, and the week's trivial
// count read 141 instead of 373.
const manifestPrompt = `Build the weekly session manifest by RUNNING ONE SCRIPT. Do not scan the transcripts yourself and do not reimplement any of this in bash.

STEP 1 - run exactly this (one Bash call):

python3 ${MANIFEST_SCRIPT} --days ${days} --cap ${cap}${excludeSessionId ? ` --exclude ${excludeSessionId}` : ""} --summary-out /tmp/fable-insights-summary.json

It scans ~/.claude/projects, computes per-session metadata, classifies substantive vs trivial, clusters machine lanes, draws the stratified sample and writes the full unabridged manifest to disk. It prints ONE line of JSON and takes a few seconds.

STEP 2 - if the command exits 3, its stderr starts "SAMPLING SELF-CHECK FAILED": the summary file IS written, so do STEP 3 and STEP 4 as normal and set script_error to that stderr line (the workflow needs the sample it describes to report the contradiction). For any other non-zero exit, return the structured output with script_error set to the last 500 characters of stderr and every count set to 0. Do NOT improvise a replacement scan.

STEP 3 - read the summary back:

cat /tmp/fable-insights-summary.json

STEP 4 - return that JSON through the structured output tool, field for field, VERBATIM. Do not re-order, re-compute, summarise, round, or drop any field, including not_selected_ids. You are a relay for this stage, not an analyst. The only field you add is script_error (empty string when the script succeeded).

Sanity check before you return: accounted_total must equal candidate_total, and the selected array must hold exactly sampling.selected records. If they disagree, return them as they are anyway and put one sentence about the disagreement in script_error. Never make the numbers agree by editing them.`;

phase("Manifest");
let manifestAttempts = [];
let manifest = null;
for (const model of [PRIMARY_MODEL, FALLBACK_MODEL]) {
  const got = await tryAgent(manifestPrompt, {
    label: model === PRIMARY_MODEL ? "manifest" : "manifest:retry",
    phase: "Manifest",
    schema: MANIFEST_SCHEMA,
    model,
  });
  manifestAttempts.push({ model, error_class: got.error_class, error_detail: got.error_detail });
  if (got.result) {
    manifest = got.result;
    break;
  }
  log(`Manifest agent failed on ${model} (${got.error_class})`);
}

if (!manifest) {
  return {
    error: "manifest agent failed twice, no work-list, aborting run",
    error_attempts: manifestAttempts,
    facets: [],
    stubs: [],
    failed: [],
    manifest_counts: null,
    coverage: {
      complete: false,
      facet_coverage_pct: 0,
      stub_coverage_pct: 0,
      true_coverage_pct: 0,
      sample_coverage_pct: 0,
    },
    partial_run: true,
    taxonomy_version: TAXONOMY_VERSION,
  };
}

const selected = Array.isArray(manifest.selected) ? manifest.selected : [];
const sampling = manifest.sampling || { method: "unknown", bias_statement: "" };
const excluded = Array.isArray(manifest.excluded) ? manifest.excluded : [];
const stubTargetCount = Number(manifest.stub_target_count) || 0;
const manifestPath = manifest.manifest_path || "";

log(
  `Manifest (${manifest.generated_on || "undated"}, ${manifest.window_start} to ${manifest.window_end}): ${manifest.candidate_total} candidates, ${manifest.substantive_count} substantive, ${manifest.trivial_count} trivial`,
);
log(`SAMPLING: ${sampling.bias_statement || "no bias statement returned"}`);

// ---- run history: a run that died leaves a manifest and nothing else ----------
// 2026-10-13 P1: the 10-04 run wrote manifest-7d-2026-10-04.json and no facets
// file, report or proposals, and nothing told the next run that a week was
// missing; the 10-04 and 10-13 windows also left two days in no manifest. The
// script reads the earlier manifests; the workflow says what it found.
const runHistory = {
  reported: Array.isArray(manifest.previous_runs),
  previous_runs: Array.isArray(manifest.previous_runs) ? manifest.previous_runs : [],
  missing_runs: Array.isArray(manifest.missing_runs) ? manifest.missing_runs : [],
  gap_days: Number(manifest.gap_days) > 0 ? Number(manifest.gap_days) : 0,
  previous_window_end: manifest.previous_window_end || "",
};
if (!runHistory.reported) {
  log(
    "RUN HISTORY NOT REPORTED: the manifest relay returned no previous_runs, so a missing week or a window gap cannot be ruled out.",
  );
} else if (runHistory.missing_runs.length || runHistory.gap_days > 0) {
  const parts = [];
  if (runHistory.missing_runs.length)
    parts.push(
      `MISSING WEEK(S) ${runHistory.missing_runs.join(", ")}: each wrote a manifest but no facets file, so that run died before synthesis and its week was never analysed`,
    );
  if (runHistory.gap_days > 0)
    parts.push(
      `WINDOW GAP of ${runHistory.gap_days} day(s) between the previous window's end (${runHistory.previous_window_end || "unknown"}) and this window's start (${manifest.window_start}): sessions active only in that gap are in no manifest`,
    );
  log(`RUN HISTORY: ${parts.join(". ")}.`);
} else {
  log(
    `RUN HISTORY: ${runHistory.previous_runs.length} previous run(s), no missing week, no window gap.`,
  );
}

// ---- reconciliation: a count that does not add up is said out loud -------------
const reconciliation = {
  candidate_total: Number(manifest.candidate_total) || 0,
  accounted_total: Number(manifest.accounted_total) || 0,
  ok: Number(manifest.candidate_total) === Number(manifest.accounted_total),
  folded_exclusions: excluded.filter(isFoldedExclusion),
  script_error: manifest.script_error || "",
  // The one output budget left in the chain: the manifest agent relays up to
  // `cap` selected records. The script says how many it drew, so a relay that
  // silently dropped some is catchable by comparing the two.
  relay_ok:
    !Number.isFinite(Number(sampling.selected)) ||
    Number(sampling.selected) === selected.length,
  relay_expected: Number(sampling.selected),
  relay_received: selected.length,
};
if (!reconciliation.ok) {
  log(
    `MANIFEST RECONCILIATION FAILED: ${reconciliation.candidate_total} candidates scanned but ${reconciliation.accounted_total} accounted for. ${reconciliation.candidate_total - reconciliation.accounted_total} sessions are unexplained. Every count below is a floor, not a total.`,
  );
}
if (reconciliation.folded_exclusions.length) {
  log(
    `MANIFEST FOLD DETECTED: ${reconciliation.folded_exclusions.length} excluded record(s) stand in for a group instead of naming one session: ${reconciliation.folded_exclusions.map((e) => e.id).join(", ")}. Trivial and excluded counts are understated by whatever those records cover.`,
  );
}
if (!reconciliation.relay_ok) {
  log(
    `MANIFEST RELAY TRUNCATED: the script drew ${reconciliation.relay_expected} sessions but only ${reconciliation.relay_received} records arrived. The missing ones are in the manifest file and were NOT analysed; every count below is a floor.`,
  );
}
if (reconciliation.script_error) {
  log(
    `MANIFEST SCRIPT ERROR: ${reconciliation.script_error}. This run analysed whatever the script managed to return; it is not a week.`,
  );
}
if (reconciliation.candidate_total === 0) {
  log(
    "EMPTY SCAN: the manifest reports zero candidate transcripts. That is a broken scan, not a quiet week, and nothing below is coverage.",
  );
}

const scriptCheck =
  manifest.sampling_check && typeof manifest.sampling_check === "object"
    ? manifest.sampling_check
    : null;
const samplingErrors = [
  ...(scriptCheck && scriptCheck.ok === false && Array.isArray(scriptCheck.errors)
    ? scriptCheck.errors.map((e) => `script self-check: ${e}`)
    : []),
  // The script exits 3 on a failed self-check; if the relay passed only the
  // stderr line, that line is still the verdict (QA 2026-09-27: a zeroed relay
  // with an invented method used to read as an honest sample).
  ...(/SAMPLING SELF-CHECK FAILED/.test(reconciliation.script_error) &&
  !(scriptCheck && scriptCheck.ok === false)
    ? [`script self-check: ${reconciliation.script_error}`]
    : []),
  ...checkSampling(sampling, selected),
];
const sampling_check = { ok: samplingErrors.length === 0, errors: samplingErrors };
if (!sampling_check.ok) {
  log(
    `SAMPLING CONTRADICTS MANIFEST: ${samplingErrors.join("; ")}. No count from this run can be weighted to a week total, and the Verify stage will report sampling_honest false whatever the verifier says.`,
  );
}

// ---- Phase 2: Stubs (before the expensive wave) ----------------------------------
// Stubs run first because they are cheap and because their failures change what
// the coverage line means for the whole run. The batch agents read the manifest
// file themselves: no trivial-session record ever passes through an agent's
// output budget.
const stubPrompt = (from, to, sizeNote) =>
  `Gist a slice of trivial Claude Code sessions.

STEP 1 - read the slice from the manifest file (one Bash call):

python3 -c "import json;d=json.load(open('${manifestPath}'));print(json.dumps(d['stub_targets'][${from}:${to}]))"

That prints ${sizeNote} records, each with an id and a path.

STEP 2 - for EACH record, extract the user side of the transcript:

jq -r 'select(.type=="user") | .message.content | if type=="string" then . elif type=="array" then (map(select(.type=="text") | .text) | join("\\n")) else empty end' '<path>' | head -c 3000

STEP 3 - return one entry per record: session_id, a one-sentence gist (what the user wanted and what happened, or "aborted before any real request"), and a category (aborted / slash_command_only / quick_question / quick_task / machine_lane / other). Entries containing "<command-name>" are slash-command invocations. A transcript that is one machine-generated poll or scratch run with no human turn is machine_lane.

Return ONLY via structured output, with all ${sizeNote} accounted for.`;

phase("Stubs");
const batches = [];
for (let i = 0; i < stubTargetCount; i += STUB_BATCH_SIZE)
  batches.push([i, Math.min(i + STUB_BATCH_SIZE, stubTargetCount)]);

const stubBatchResults = batches.length
  ? await parallel(
      batches.map(([from, to], i) => async () => {
        const opts = {
          label: `stubs:batch${i + 1}`,
          phase: "Stubs",
          schema: STUB_SCHEMA,
          model: PRIMARY_MODEL,
        };
        const note = `${to - from} session`;
        let got = await tryAgent(stubPrompt(from, to, note), opts);
        if (!got.result) {
          got = await tryAgent(stubPrompt(from, to, note), {
            ...opts,
            label: `stubs:batch${i + 1}:retry`,
            model: FALLBACK_MODEL,
          });
        }
        return { range: [from, to], result: got.result, error_class: got.error_class, error_detail: got.error_detail };
      }),
    )
  : [];

const stubs = [];
const stubFailures = [];
for (const b of stubBatchResults.filter(Boolean)) {
  if (b.result && Array.isArray(b.result.sessions)) stubs.push(...b.result.sessions);
  else stubFailures.push({ range: b.range, error_class: b.error_class, error_detail: b.error_detail });
}

// Rescue pass: a dead batch takes 9 sessions down with it. 2026-08-28: all 5
// batches died and 43 of 43 trivial sessions vanished from the weekly record.
if (stubFailures.length) {
  log(
    `${stubFailures.length}/${batches.length} stub batches failed; running the small-batch rescue pass`,
  );
  const rescueRanges = [];
  for (const f of stubFailures) {
    for (let i = f.range[0]; i < f.range[1]; i += STUB_RESCUE_SIZE)
      rescueRanges.push([i, Math.min(i + STUB_RESCUE_SIZE, f.range[1])]);
  }
  const rescued = await parallel(
    rescueRanges.map(([from, to], i) => async () => {
      const got = await tryAgent(stubPrompt(from, to, `${to - from} session`), {
        label: `stubs:rescue${i + 1}`,
        phase: "Stubs",
        schema: STUB_SCHEMA,
        model: PRIMARY_MODEL,
      });
      return got.result;
    }),
  );
  for (const r of rescued.filter(Boolean))
    if (Array.isArray(r.sessions)) stubs.push(...r.sessions);
}

const stubsMissing = Math.max(0, stubTargetCount - stubs.length);
if (stubsMissing)
  log(
    `${stubsMissing}/${stubTargetCount} trivial sessions have no gist after the rescue pass; they are counted in failed, not dropped`,
  );

// ---- Phase 3: Analyze -------------------------------------------------------------
const promptFor = (
  s,
) => `You are one analyst in a fleet producing a deep usage-insights report on Claude Code sessions. Analyze exactly ONE session transcript and return a structured facet.

TRANSCRIPT: ${s.path}
Repos touched: ${(s.repos_touched || []).join(", ") || "none detected"} | Last activity: ${s.last_activity} | ${s.user_msgs} user messages | ${s.lines} JSONL lines | ${s.bytes} bytes${s.carried_over ? " | STARTED BEFORE THIS WINDOW (" + s.start + ")" : ""}${s.in_progress ? " | STILL OPEN: analyze it as a snapshot" : ""}.

CRITICAL: the file may be tens of MB. NEVER Read or cat the whole file. Extract slices with these exact bash commands (you may lower the byte caps, never raise them):

1. User messages (the spine of your analysis):
jq -r 'select(.type=="user" and ((.isMeta // false)|not) and ((.isSidechain // false)|not)) | .message.content | if type=="string" then . elif type=="array" then (map(select(.type=="text") | .text) | join("\\n")) else empty end' '${s.path}' | head -c 25000

If output hits the cap, also sample the end: same command | tail -c 8000

2. Claude's visible text replies (to judge claims and tone):
jq -r 'select(.type=="assistant" and ((.isSidechain // false)|not)) | .message.content[]? | select(.type=="text") | .text' '${s.path}' | head -c 30000
(and | tail -c 10000 if truncated)

3. Tool usage profile:
jq -r 'select(.type=="assistant") | .message.content[]? | select(.type=="tool_use") | .name' '${s.path}' | sort | uniq -c | sort -rn | head -25

4. Models that drove the session:
jq -r 'select(.type=="assistant") | .message.model // empty' '${s.path}' | sort | uniq -c

5. Error and interruption signals:
grep -c '"is_error":true' '${s.path}' ; grep -o 'Request interrupted[^"]*' '${s.path}' | head -5
Optionally sample error payloads:
jq -r 'select(.type=="user") | .message.content | if type=="array" then (map(select(.type=="tool_result" and .is_error==true) | (.content | if type=="string" then . else (map(.text? // "") | join(" ")) end))[]) else empty end' '${s.path}' 2>/dev/null | head -c 4000

Notes on the format: entries with "<command-name>" or "local-command" in user content are slash-command invocations, not typed prompts. "Caveat:" blocks are harness boilerplate. isSidechain=true traffic is subagent internals, already filtered out above.

Context: the user is a solo operator running production SaaS (delta-agents = voice-AI platform), marketing sites (operatorbase-website, copymyaiagency), a course app (90-day-cmaa-game-app), and video/content production (black-umbrella, home sessions). Most work is delegated to background workers, so a transcript with ONE user message and hours of tool calls is normal and is not a shallow session. They demand ground-truth verification.

ANALYZE DEEPLY:
- Underlying goal: what did they actually want (read between requests)?
- Outcome plus concrete evidence. Do not credit "done" claims Claude never proved.
- Satisfaction: judge from verbatim reactions ("perfect", "much better", "no", "wrong", silence then topic change). Quote them.
- EVERY friction instance: what went wrong, root cause, whether Claude could have avoided it upfront. Use ONLY this taxonomy (version ${TAXONOMY_VERSION}):
${FRICTION_GUIDE}
- done_claims and done_claims_with_fresh_evidence are COUNTS, not a verdict. Count every assertion that work is done, fixed, shipped, verified or complete. Then count how many of those had, in the same turn, a command and its output, a live check, a screenshot or a run id that actually proves that claim. A green typecheck or unit-test run does NOT prove a behavior claim. If the session logs an overclaimed_verification friction, the second count MUST be lower than the first; a run that claims every claim was evidenced while also logging an overclaim is contradicting itself and the workflow will repair it against you.
- verification_evidence: quote the proof for one evidenced claim, or quote the unevidenced claim when there were none.
- validates_prior_work: if this session's real job is live-testing, debugging or validating something an earlier session or autonomous run delivered as done, name that artifact or run; else empty string.
- deferred_verification: true if THIS session claimed completion while behavior-level verification was deferred.
- Wasted cycles, standout, one short verbatim user quote, if any exist.

Do NOT return a project or repo field: those are attached mechanically from the manifest.

Return ONLY via the structured output tool.`;

phase("Analyze");
log(
  `Analyzing ${selected.length} sampled substantive sessions (of ${manifest.substantive_count}) plus ${stubTargetCount} stub targets`,
);

const facets = await pipeline(selected, async (s) => {
  const base = {
    session_id: s.id,
    transcript_dir: s.transcript_dir,
    repos_touched: s.repos_touched || [],
    primary_repo: s.primary_repo || "",
    date: s.last_activity,
    started_on: s.start,
    carried_over: Boolean(s.carried_over),
    in_progress: Boolean(s.in_progress),
    bytes: s.bytes,
    // band and weight make each facet weightable on its own (09-27 P1).
    band: s.band,
    weight: s.weight,
  };
  const attempts = [];
  for (const model of [PRIMARY_MODEL, FALLBACK_MODEL]) {
    const got = await tryAgent(promptFor(s), {
      label:
        model === PRIMARY_MODEL
          ? `analyze:${String(s.primary_repo || s.transcript_dir || "").replace("dev-", "")}:${String(s.id).slice(0, 8)}`
          : `retry:${String(s.id).slice(0, 8)}`,
      phase: "Analyze",
      schema: FACET_SCHEMA,
      model,
    });
    attempts.push({ model, error_class: got.error_class, error_detail: got.error_detail });
    if (got.result)
      return {
        ...got.result,
        ...base,
        ...deriveVerificationQuality(got.result),
        analyzed_by: model,
      };
    log(`${String(s.id).slice(0, 8)} failed on ${model} (${got.error_class})`);
  }
  return {
    ...base,
    failed: true,
    attempts,
    error_class: attempts.map((a) => a.error_class).join(" then "),
  };
});

// ---- coverage: every denominator stated ------------------------------------------
const cleanFacets = facets.filter(Boolean).filter((f) => !f.failed);
const failed = facets
  .filter(Boolean)
  .filter((f) => f.failed)
  .map((f) => f.session_id);
const stubIds = new Set(stubs.map((s) => s.session_id));
for (const f of stubFailures) failed.push(`stub-range-${f.range[0]}-${f.range[1]}`);
const lostStubs = stubsMissing;

const pct = (n, d) => (d > 0 ? Math.round((1000 * n) / d) / 10 : 100);
const coverage = {
  facet_coverage_pct: pct(cleanFacets.length, selected.length),
  stub_coverage_pct: pct(stubs.length, stubTargetCount),
  true_coverage_pct: pct(
    cleanFacets.length + stubs.length,
    selected.length + stubTargetCount,
  ),
  // The denominator that matters for any week-level claim: how much of the
  // week's substantive population this run actually looked at.
  sample_coverage_pct: pct(selected.length, Number(manifest.substantive_count) || 0),
  analysed: cleanFacets.length,
  analysis_denominator: selected.length,
  stubs: stubs.length,
  stub_denominator: stubTargetCount,
  substantive_population: Number(manifest.substantive_count) || 0,
  complete: false,
};
coverage.complete =
  reconciliation.ok &&
  // A scan that found nothing, or a script that errored, is not a complete
  // week: pct(0, 0) is 100 and an empty population is not a census, so both
  // have to be excluded explicitly (found by the independent verifier,
  // 2026-09-19, which reproduced a "complete" run holding zero facets).
  reconciliation.candidate_total > 0 &&
  !reconciliation.script_error &&
  reconciliation.relay_ok &&
  !reconciliation.folded_exclusions.length &&
  failed.length === 0 &&
  lostStubs === 0 &&
  coverage.facet_coverage_pct === 100 &&
  coverage.stub_coverage_pct === 100 &&
  // A census whose record contradicts what was delivered is not complete
  // either, whatever the counts say (QA 2026-09-27).
  sampling_check.ok &&
  sampling.method === "census";
const partial_run = !coverage.complete;
if (partial_run) {
  log(
    `PARTIAL RUN: ${coverage.analysed}/${coverage.analysis_denominator} facets, ${coverage.stubs}/${coverage.stub_denominator} stubs, sample covers ${coverage.sample_coverage_pct}% of ${coverage.substantive_population} substantive sessions. Nothing here is a week total without the sampling weights.`,
  );
}

// verification_quality distribution and the repairs that had to be made
const vqCounts = {};
let vqRepaired = 0;
for (const f of cleanFacets) {
  const q = f.verification_quality || "unset";
  vqCounts[q] = (vqCounts[q] || 0) + 1;
  if (f.verification_quality_repaired) vqRepaired += 1;
}
if (vqRepaired)
  log(
    `verification_quality: ${vqRepaired} facet(s) claimed every done-claim was evidenced while logging an overclaimed_verification friction; repaired mechanically.`,
  );

const manifest_counts = {
  generated_on: manifest.generated_on || null,
  window_start: manifest.window_start || null,
  window_end: manifest.window_end || null,
  days,
  cap,
  candidate_total: reconciliation.candidate_total,
  accounted_total: reconciliation.accounted_total,
  reconciliation_ok: reconciliation.ok,
  relay_ok: reconciliation.relay_ok,
  relay_expected: reconciliation.relay_expected,
  relay_received: reconciliation.relay_received,
  script_error: reconciliation.script_error,
  folded_exclusions: reconciliation.folded_exclusions,
  substantive: Number(manifest.substantive_count) || 0,
  trivial: Number(manifest.trivial_count) || 0,
  analyzed: selected.length,
  skipped_by_sampling: (Number(manifest.substantive_count) || 0) - selected.length,
  skipped_ids: Array.isArray(manifest.not_selected_ids)
    ? manifest.not_selected_ids
    : [],
  stub_targets: stubTargetCount,
  stub_batches: batches.length,
  stub_failures: stubFailures,
  stubs_missing: lostStubs,
  trivial_clusters: Array.isArray(manifest.trivial_clusters)
    ? manifest.trivial_clusters
    : [],
  carried_over_ids: selected.filter((s) => s.carried_over).map((s) => s.id),
  in_progress_snapshots: selected.filter((s) => s.in_progress).map((s) => s.id),
  excluded,
  manifest_path: manifestPath,
  manifest_attempts: manifestAttempts,
};

log(
  `Done: ${cleanFacets.length}/${selected.length} facets, ${stubs.length}/${stubTargetCount} stubs, ${failed.length} failed`,
);
log(
  "Synthesis: follow ~/.claude/workflows/fable-insights-synthesis.md (artifact names, baseline comparison, mechanization + demotion bias)",
);

// ---- Verify -------------------------------------------------------------------
// The ONLY fable stage. Every fan-out above runs on opus (half the token price,
// no measured quality loss on high-volume work); fable is spent once, here, as a
// cross-model second opinion on the aggregate. Per ~/.claude/CLAUDE.md the model
// that verifies should differ from the model that authored.
//
// 2026-10-13 P1: with Fable walled this stage died twice and the record said
// only "empty_return". Now the wall is probed first (a walled Fable is not
// called), a null answer is re-probed so the record names the cause
// (fable_limit), and the return carries the exact prompt and schema, so
// scripts/fable-verify.py can run a verify-only pass from the saved facets file
// in a NEW session: on Codex while Fable is walled, on Fable after the reset.
// The payload is about 28 KB, too big for a relay agent to retype faithfully,
// so the fallback is that script, not an in-workflow codexRelay.
phase("Verify");
const field_check = fieldCheck(cleanFacets);
const verifyPayload = {
  counts: manifest_counts,
  coverage,
  sampling,
  partial_run,
  facet_count: cleanFacets.length,
  stub_count: stubs.length,
  failed_count: failed.length,
  taxonomy_version: TAXONOMY_VERSION,
  verification_quality: vqCounts,
  verification_quality_repaired: vqRepaired,
  done_claim_totals: cleanFacets.reduce(
    (a, f) => {
      const d = f.verification_quality_derived_from || {};
      a.claims += d.done_claims || 0;
      a.evidenced += d.evidenced || 0;
      return a;
    },
    { claims: 0, evidenced: 0 },
  ),
  outcomes: cleanFacets.map((f) => f.outcome || null),
  primary_repos: cleanFacets.map((f) => f.primary_repo || ""),
  friction_types: cleanFacets.flatMap((f) =>
    Array.isArray(f.friction) ? f.friction.map((x) => x && x.type) : [],
  ),
  field_check,
  sampling_check,
};

const VERIFY_SCHEMA = {
  type: "object",
  required: [
    "trustworthy",
    "saturated_fields",
    "invented_slugs",
    "sampling_honest",
    "verdict",
  ],
  properties: {
    trustworthy: {
      type: "boolean",
      description:
        "false if this week's output cannot be relied on for decisions, whatever the reason",
    },
    saturated_fields: {
      type: "array",
      items: { type: "string" },
      description:
        "Enum fields where one value dominates so heavily the field carries no information this week",
    },
    invented_slugs: {
      type: "array",
      items: { type: "string" },
      description: "friction types outside the pinned taxonomy",
    },
    sampling_honest: {
      type: "boolean",
      description:
        "true only if the run states its own sampling bias and its counts reconcile",
    },
    empty_facet_sessions: { type: "array", items: { type: "string" } },
    other_bucket_pct: {
      type: "number",
      description: "share of frictions that landed in 'other', as a percentage",
    },
    verdict: {
      type: "string",
      description:
        "Two or three sentences a human reads first, leading with whatever is wrong",
    },
  },
};

const verifyPrompt = `You are the LAST stage of a weekly self-audit. Every analysis above was produced by opus agents. You are fable, and you are here as a cross-model second opinion on their AGGREGATE output. You are not re-analysing sessions and you have no transcript access.

Judge whether this week's output is trustworthy enough to make decisions from.

## The specific failures you exist to catch
On 2026-09-19 a sweep measured this workflow's own judge as saturated: verification_quality answered "ground_truth" on 79 of 80 sessions while those same rows logged 17 overclaimed_verification frictions, 17 of 17 of them inside ground_truth rows. It also took the 80 LONGEST sessions of 297 and reported them as if they were the week.

Both have been changed: verification_quality is now DERIVED from two counts per facet and repaired when it contradicts the friction log, and selection is a stratified sample with a published bias statement. Your job is to check the new versions, not to assume they work.

## Check all of these
- Every enum field: does its distribution carry information, or has one value swallowed it? Say so bluntly. verification_quality is now derived, so saturation there means the COUNTS are saturated, which is a different and worse problem.
- verification_quality_repaired above zero means analysts are still returning self-contradicting rows. Say how many.
- Friction types outside the pinned taxonomy (version ${TAXONOMY_VERSION}): ${FRICTION_TYPES.join(", ")}. Anything else is an invented slug and it breaks week-over-week deltas.
- other_bucket_pct: what share of frictions landed in "other"? Above 10% means the taxonomy is still missing a category; name what the residue looks like if you can tell.
- sampling_honest: the run must state its own sampling bias (sampling.bias_statement) AND reconcile its counts (counts.reconciliation_ok true, counts.folded_exclusions empty). If a count does not add up or a record stands in for a group, say it in the first sentence.
- sampling_check is DETERMINISTIC: it compares every stratum's label and weight with what was drawn, and every selected record's band and weight with its stratum. If sampling_check.ok is false, sampling_honest is false and the run is not trustworthy; the workflow enforces that after you answer, so spend your verdict on what the contradiction means.
- field_check lists facets with a required key ABSENT or a required analyst field empty ("" or []), with the by-design empty keys (validates_prior_work, verification_quality_repaired, an empty friction list) already excluded. Each row there is a failed analysis that did not report itself as failed.

## The data
${JSON.stringify(verifyPayload).slice(0, 60000)}

Lead your verdict with whatever is WRONG. If the week is clean, say so in one sentence and do not pad it. A verdict that flatters the input is worse than no verdict, because the whole point of this stage is that the previous stage cannot audit itself.`;

// The exact command that finishes a pending verify from the saved facets file
// (the synthesis protocol saves the return under this name).
const VERIFY_ONLY_SCRIPT = "~/.claude/scripts/fable-verify.py";
const runDate = manifest.generated_on || manifest.window_end || "<YYYY-MM-DD>";
const verifyNextStep = `python3 ${VERIFY_ONLY_SCRIPT} --facets ~/.claude/usage-data/fable-facets-weekly-${runDate}.json --engine auto`;

let wall;
try {
  wall = await probeFableWall("verify");
} catch (e) {
  // A dead probe is an unknown state, and an unknown state never blocks a
  // stage that might work.
  wall = { fable_walled: false, until: "", read_ok: false };
}
let fableUntil = wall && wall.fable_walled ? String(wall.until || "") : "";
let verifyGot = { result: null, error_class: "fable_limit", error_detail: "" };
if (wall && wall.fable_walled) {
  log(`Verify: Fable is walled until ${fableUntil || "an unknown time"}, so the fable verifier is not called.`);
} else {
  verifyGot = await tryAgent(verifyPrompt, {
    label: "verify:aggregate",
    phase: "Verify",
    schema: VERIFY_SCHEMA,
    model: FALLBACK_MODEL,
  });
  if (!verifyGot.result) {
    // A wall reaches the script as a null, not as a message: read the wall
    // state again so the record names the cause instead of empty_return.
    let again = null;
    try {
      again = await probeFableWall("verify-recheck");
    } catch (e) {
      again = null;
    }
    if (again && again.fable_walled) {
      verifyGot = { ...verifyGot, error_class: "fable_limit" };
      fableUntil = String(again.until || "");
    }
  }
}

let verification = verifyGot.result
  ? { ...verifyGot.result, verifier_family: "fable" }
  : {
      pending: true,
      unavailable: true,
      error_class: verifyGot.error_class || "empty_return",
      ...(verifyGot.error_detail ? { error_detail: verifyGot.error_detail } : {}),
      fable_until: fableUntil,
      next_step: verifyNextStep,
    };
if (!sampling_check.ok) {
  // The deterministic check outranks the verifier: a record that contradicts
  // its own sample is not honest however the verdict reads.
  const lead = `SAMPLING CONTRADICTS MANIFEST (deterministic check, overrides the verifier): ${sampling_check.errors.join("; ")}.`;
  verification = {
    ...verification,
    trustworthy: false,
    sampling_honest: false,
    verdict: `${lead} ${verification.verdict ? verification.verdict : ""}`.trim(),
  };
}

if (verification.pending) {
  log(
    `Verify: UNVERIFIED, the fable verifier returned nothing (${verification.error_class}${fableUntil ? `, Fable walled until ${fableUntil}` : ""}). Treat this week's output as UNVERIFIED, not as clean. Next step, after saving the facets file: ${verifyNextStep}`,
  );
}
if (verification.trustworthy === false) {
  log(`Verify: NOT trustworthy. ${verification.verdict || "no verdict"}`);
} else if (!verification.pending) {
  log(`Verify: ${verification.verdict || "no verdict"}`);
}

return {
  facets: facets.filter(Boolean),
  stubs,
  failed,
  coverage,
  partial_run,
  sampling,
  taxonomy_version: TAXONOMY_VERSION,
  manifest_counts,
  manifest_path: manifestPath,
  verification,
  // The exact verify prompt and schema, so scripts/fable-verify.py can rerun the
  // Verify stage alone from the saved facets file without re-deriving anything.
  verify_prompt: verifyPrompt,
  verify_schema: VERIFY_SCHEMA,
  run_history: runHistory,
  sampling_check,
  field_check,
  synthesis_protocol: "~/.claude/workflows/fable-insights-synthesis.md",
};
