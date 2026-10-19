#!/usr/bin/env node
// Tests for ~/.claude/workflows/fable-insights.js
//
// The workflow source is wrapped in an async function with stubbed workflow
// globals, so the real control flow runs offline against scripted agent
// outcomes. No agent, no token, no filesystem.
//
// Run:  node ~/.claude/workflows/fable-insights.test.mjs
//
// What this file gates (2026-09-19, the four defects the workflow's own Verify
// stage returned trustworthy:false over):
//   - selection states its own bias, and a sampled run is never called complete
//   - the manifest's counts reconcile, and a folded record is loud, not silent
//   - the friction taxonomy carries the categories the `other` bucket revealed
//   - verification_quality is derived from counts and cannot contradict the
//     friction log in its own row
// plus the run-integrity properties that were already right:
//   - a dead analyzer carries an error class and both attempts
//   - a dead agent is retried once on the other model tier
//   - stub batches run BEFORE the analysis wave and get a rescue pass
//   - coverage is reported against stated denominators
// and (2026-10-13 P1) the Verify stage's Fable wall handling:
//   - a walled Fable is probed first and not called; a null answer is re-probed
//   - the pending block names the cause (fable_limit) and the verify-only command
//   - the return carries the exact verify prompt and schema
//   - limit messages classify as fable_limit / usage_limit with the raw prefix kept
//   - the run history (missing weeks, window gap) is said in a log line

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = fs.readFileSync(path.join(HERE, "fable-insights.js"), "utf8");
const BODY = SRC.replace(/^export const/m, "const");

const parallelStub = async (thunks) =>
  Promise.all(
    thunks.map((t) =>
      Promise.resolve()
        .then(() => t())
        .catch(() => null),
    ),
  );

const pipelineStub = async (items, ...stages) =>
  Promise.all(
    items.map(async (item, i) => {
      let acc = item;
      for (const s of stages) {
        try {
          acc = await s(acc, item, i);
        } catch {
          return null;
        }
      }
      return acc;
    }),
  );

function runWorkflow({ agentFn, args }) {
  const logs = [];
  const prompts = [];
  const wrapped = async (prompt, opts) => {
    prompts.push({ prompt, opts });
    return agentFn(prompt, opts);
  };
  const fn = new Function(
    "agent",
    "parallel",
    "pipeline",
    "log",
    "phase",
    "args",
    `return (async () => {\n${BODY}\n})();`,
  );
  const promise = fn(
    wrapped,
    parallelStub,
    pipelineStub,
    (m) => logs.push(String(m)),
    () => {},
    args,
  );
  return { logs, prompts, promise };
}

const session = (id, over = {}) => ({
  id,
  path: `/tmp/${id}.jsonl`,
  transcript_dir: "dev",
  start: "2026-09-14",
  last_activity: "2026-09-18",
  lines: 500,
  bytes: 900000,
  user_msgs: 10,
  typed_msgs: 10,
  repos_touched: ["delta-agents"],
  primary_repo: "delta-agents",
  in_progress: false,
  carried_over: false,
  ...over,
});

const FACET = {
  goal: "ship the thing",
  outcome: "fully_achieved",
  outcome_evidence: "deploy green",
  satisfaction: "satisfied",
  session_type: "deploy_ship",
  friction: [],
  done_claims: 2,
  done_claims_with_fresh_evidence: 2,
  verification_evidence: "ECS image tag matched the pushed SHA",
  brief_summary: "shipped",
  validates_prior_work: "",
  deferred_verification: false,
};

function manifestOf(selected, over = {}) {
  const substantive = over.substantive_count ?? selected.length;
  return {
    generated_on: "2026-09-19",
    window_start: "2026-09-12",
    window_end: "2026-09-19",
    manifest_path: "/tmp/manifest-7d-2026-09-19.json",
    candidate_total: substantive + (over.trivial_count ?? 0),
    accounted_total: substantive + (over.trivial_count ?? 0),
    substantive_count: substantive,
    trivial_count: over.trivial_count ?? 0,
    selected,
    not_selected_ids: [],
    stub_target_count: over.stub_target_count ?? 0,
    trivial_clusters: [],
    excluded: [],
    script_error: "",
    sampling: {
      method: "census",
      population: substantive,
      selected: selected.length,
      coverage_pct: 100,
      seed: "2026-09-19",
      strata: [],
      bias_statement: "Census: every substantive session in the window was analysed.",
    },
    ...over,
  };
}

let pass = 0;
let fail = 0;
function check(name, cond, detail) {
  if (cond) {
    pass += 1;
    console.log(`  ok   ${name}`);
  } else {
    fail += 1;
    console.log(`  FAIL ${name}${detail ? ` :: ${detail}` : ""}`);
  }
}

console.log("fable-insights.js");

// 1. Full census run: dates come from last_activity, coverage is complete.
{
  const seen = [];
  const agentFn = async (prompt, opts) => {
    seen.push(opts.label);
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1"), session("bbbbbbbb-2")], {
        trivial_count: 1,
        stub_target_count: 1,
      });
    if (opts.label.startsWith("stubs:"))
      return {
        sessions: [
          { session_id: "cccccccc-3", gist: "asked a thing", category: "quick_question" },
        ],
      };
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("full census run is complete", out.coverage.complete === true, JSON.stringify(out.coverage));
  check("full census run is not flagged partial", out.partial_run === false);
  check("true coverage is 100%", out.coverage.true_coverage_pct === 100);
  check("sample coverage is 100% on a census", out.coverage.sample_coverage_pct === 100);
  check(
    "facet date uses last_activity, with the first-message date kept as provenance",
    out.facets[0].date === "2026-09-18" && out.facets[0].started_on === "2026-09-14",
    JSON.stringify({ date: out.facets[0].date, started_on: out.facets[0].started_on }),
  );
  check(
    "stubs run before the analysis wave",
    seen.indexOf("stubs:batch1") < seen.findIndex((l) => l.startsWith("analyze:")),
    seen.join(","),
  );
  check(
    "window is carried into the return",
    out.manifest_counts.window_start === "2026-09-12" &&
      out.manifest_counts.window_end === "2026-09-19",
  );
  check("manifest path is carried into the return", out.manifest_path.includes("manifest-7d"));
  check("no PARTIAL RUN line on a clean census", !logs.some((l) => l.startsWith("PARTIAL RUN:")));
}

// 2. An analyzer dead on both tiers: the placeholder carries the error class and
//    both attempts, and the run reports itself partial.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1"), session("bbbbbbbb-2")]);
    if (opts.label.includes("aaaaaaaa"))
      throw new Error("Claude AI usage limit reached for this session");
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  const dead = out.facets.find((f) => f.failed);
  check("dead analyzer produces a placeholder", Boolean(dead));
  check("placeholder carries the error class", dead.error_class.includes("usage_limit"), dead.error_class);
  check("placeholder records both attempts", dead.attempts.length === 2, JSON.stringify(dead.attempts));
  check("run is flagged partial", out.partial_run === true);
  check("facet coverage is halved", out.coverage.facet_coverage_pct === 50, `${out.coverage.facet_coverage_pct}`);
  check("failed list names the session", out.failed.includes("aaaaaaaa-1"));
}

// 3. An analyzer that dies on the primary model but recovers on the fallback.
{
  let attempts = 0;
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")]);
    if (opts.label.includes("aaaaaaaa")) {
      attempts += 1;
      if (attempts === 1) return null;
      return { ...FACET };
    }
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("dead analyzer is retried once", attempts === 2, `${attempts}`);
  check("recovered analyzer yields a real facet", out.facets[0].failed === undefined);
  check("recovery is labelled with the fallback model", out.facets[0].analyzed_by === "fable", out.facets[0].analyzed_by);
  check("recovered run is complete", out.coverage.complete === true);
}

// 4. Stub batch dies on both tiers, the small-batch rescue pass covers it.
//    (2026-08-28: all 5 batches died and 43 of 43 trivial sessions were lost.)
{
  const seen = [];
  const agentFn = async (prompt, opts) => {
    seen.push(opts.label);
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], { trivial_count: 4, stub_target_count: 4 });
    if (opts.label.startsWith("stubs:batch")) return null;
    if (opts.label.startsWith("stubs:rescue")) {
      const m = prompt.match(/stub_targets'\]\[(\d+):(\d+)\]/);
      const ids = [];
      for (let i = Number(m[1]); i < Number(m[2]); i += 1) ids.push(`tttttttt-${i}`);
      return { sessions: ids.map((id) => ({ session_id: id, gist: "g", category: "machine_lane" })) };
    }
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("rescue pass ran", seen.some((l) => l.startsWith("stubs:rescue")), seen.join(","));
  check("rescue recovered every trivial session", out.stubs.length === 4, `${out.stubs.length}`);
  check("stub coverage is 100% after rescue", out.coverage.stub_coverage_pct === 100);
  check("stub failures are recorded for diagnosis", out.manifest_counts.stub_failures.length > 0);
}

// 5. Stubs lost for good: coverage says so loudly and they land in `failed`.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], { trivial_count: 2, stub_target_count: 2 });
    if (opts.label.startsWith("stubs:")) return null;
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("lost stubs make the run partial", out.partial_run === true);
  check("stub coverage is 0%", out.coverage.stub_coverage_pct === 0);
  check(
    "true coverage counts stubs in the denominator",
    out.coverage.true_coverage_pct === 33.3,
    `${out.coverage.true_coverage_pct}`,
  );
  check("lost stubs are counted, not dropped", out.coverage.stub_denominator === 2 && out.coverage.stubs === 0);
  check("a PARTIAL RUN line is logged", logs.some((l) => l.startsWith("PARTIAL RUN:")), logs.join(" | ").slice(0, 200));
}

// 6. DEFECT 1: a sampled run states its bias, is never called complete, and
//    names what it did not look at.
{
  const selected = [
    session("aaaaaaaa-1", { band: "deep", weight: 1 }),
    session("bbbbbbbb-2", { band: "mid", weight: 5 }),
  ];
  const sampling = {
    method: "stratified",
    population: 10,
    selected: 2,
    coverage_pct: 20,
    seed: "2026-09-19",
    strata: [
      { name: "deep", population: 1, drawn: 1, weight: 1, draw: "census" },
      { name: "mid", population: 5, drawn: 1, weight: 5, draw: "seeded random" },
      { name: "light", population: 4, drawn: 0, weight: null, draw: "not sampled" },
    ],
    bias_statement:
      "STRATIFIED SAMPLE, NOT A CENSUS: 2 of 10 substantive sessions (20%). The deep band (the 1 largest transcripts by bytes) is a census, every one analysed at weight 1.0.",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf(selected, {
        substantive_count: 10,
        sampling,
        not_selected_ids: ["s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10"],
      });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a sampled run is NOT complete even with zero failures", out.coverage.complete === false);
  check("a sampled run is flagged partial", out.partial_run === true);
  check("sample coverage names the real denominator", out.coverage.sample_coverage_pct === 20, `${out.coverage.sample_coverage_pct}`);
  check("substantive population is carried, not the sample size", out.coverage.substantive_population === 10);
  check("the bias statement is in the returned output", String(out.sampling.bias_statement).includes("NOT A CENSUS"));
  check("the bias statement is logged where a human reads it", logs.some((l) => l.startsWith("SAMPLING:") && l.includes("NOT A CENSUS")), logs.join(" | ").slice(0, 300));
  check("the unanalysed sessions are named, not silently dropped", out.manifest_counts.skipped_ids.length === 8);
  check("skipped_by_sampling reconciles with the population", out.manifest_counts.skipped_by_sampling === 8);
  check("the PARTIAL RUN line states the sample coverage", logs.some((l) => l.startsWith("PARTIAL RUN:") && l.includes("20%")), logs.filter((l) => l.startsWith("PARTIAL RUN:")).join(""));
}

// 6b. 2026-09-27 P1: every facet carries bytes, band and weight, so the week
//     total can be rebuilt from the facets file alone.
{
  const selected = [
    session("aaaaaaaa-1", { band: "deep", weight: 1, bytes: 9000000 }),
    session("bbbbbbbb-2", { band: "mid", weight: 5, bytes: 300000 }),
  ];
  const sampling = {
    method: "stratified",
    population: 10,
    selected: 2,
    coverage_pct: 20,
    seed: "s",
    strata: [
      { name: "deep", population: 1, drawn: 1, weight: 1, draw: "census" },
      { name: "mid", population: 5, drawn: 1, weight: 5, draw: "seeded random" },
      { name: "light", population: 4, drawn: 0, weight: null, draw: "not sampled" },
    ],
    bias_statement: "STRATIFIED SAMPLE, NOT A CENSUS: 2 of 10. The deep band (the 1 largest) is a census. The mid band is a seeded random draw of 1 of 5 at weight 5.",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf(selected, { substantive_count: 10, sampling, not_selected_ids: ["s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10"] });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    if (opts.label === "verify:aggregate")
      return { trustworthy: true, saturated_fields: [], invented_slugs: [], sampling_honest: true, verdict: "clean" };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check(
    "every facet carries bytes, band and weight",
    out.facets.length === 2 &&
      out.facets.every((f) => Number.isInteger(f.bytes) && typeof f.band === "string" && typeof f.weight === "number"),
    JSON.stringify(out.facets.map((f) => ({ id: f.session_id, bytes: f.bytes, band: f.band, weight: f.weight }))),
  );
  check("an honest stratified record passes the sampling check", out.sampling_check.ok === true, JSON.stringify(out.sampling_check));
  check("an honest record leaves the verifier's verdict alone", out.verification.trustworthy === true && out.verification.sampling_honest === true);
  check("no SAMPLING CONTRADICTS line on an honest record", !logs.some((l) => l.startsWith("SAMPLING CONTRADICTS MANIFEST")));
}

// 6c. 2026-09-27 P1: the deep stratum said "census of the band" at weight 2.475
//     while 40 of its 99 sessions were drawn. The check is deterministic and
//     overrides a verifier that calls the sampling honest.
{
  const selected = [];
  for (let i = 0; i < 4; i += 1) selected.push(session(`dddddddd-${i}`, { band: "deep", weight: 2.475 }));
  for (let i = 0; i < 2; i += 1) selected.push(session(`mmmmmmmm-${i}`, { band: "mid", weight: 4.95 }));
  for (let i = 0; i < 2; i += 1) selected.push(session(`llllllll-${i}`, { band: "light", weight: 5 }));
  const sampling = {
    method: "stratified",
    population: 30,
    selected: 8,
    coverage_pct: 26.7,
    seed: "s",
    strata: [
      { name: "deep", population: 10, drawn: 4, weight: 2.5, draw: "census of the band" },
      { name: "mid", population: 10, drawn: 2, weight: 5, draw: "seeded random" },
      { name: "light", population: 10, drawn: 2, weight: 5, draw: "seeded random" },
    ],
    bias_statement: "STRATIFIED SAMPLE, NOT A CENSUS: 8 of 30. The deep band (the 4 largest transcripts by bytes) is a census.",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf(selected, { substantive_count: 30, sampling });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    if (opts.label === "verify:aggregate")
      return { trustworthy: true, saturated_fields: [], invented_slugs: [], sampling_honest: true, verdict: "all clean" };
    return null;
  };
  const { promise, logs, prompts } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a census label on a partial draw fails the sampling check", out.sampling_check.ok === false && out.sampling_check.errors.some((e) => e.includes("deep")), JSON.stringify(out.sampling_check));
  check("a weight that disagrees with its stratum is named", out.sampling_check.errors.some((e) => e.includes("weight")), JSON.stringify(out.sampling_check.errors));
  check("the contradiction is logged loudly at manifest time", logs.some((l) => l.startsWith("SAMPLING CONTRADICTS MANIFEST")), logs.join(" | ").slice(0, 300));
  check("the verifier sees the deterministic check", prompts.some((p) => p.opts.label === "verify:aggregate" && p.prompt.includes("sampling_check")));
  check("the check overrides a verifier that called the sampling honest", out.verification.sampling_honest === false && out.verification.trustworthy === false, JSON.stringify(out.verification));
  check("the overridden verdict leads with the contradiction", String(out.verification.verdict).startsWith("SAMPLING CONTRADICTS MANIFEST"), String(out.verification.verdict).slice(0, 120));
}
{
  // the same contradiction with the verifier dead: still loud, never clean
  const selected = [session("dddddddd-0", { band: "deep", weight: 2 }), session("mmmmmmmm-0", { band: "mid", weight: 2 })];
  const sampling = {
    method: "stratified", population: 4, selected: 2, coverage_pct: 50, seed: "s",
    strata: [
      { name: "deep", population: 2, drawn: 1, weight: 2, draw: "census of the band" },
      { name: "mid", population: 2, drawn: 1, weight: 2, draw: "seeded random" },
    ],
    bias_statement: "STRATIFIED SAMPLE, NOT A CENSUS: 2 of 4. The deep band is a census.",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf(selected, { substantive_count: 4, sampling });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("with the verifier dead, a contradiction still marks the run untrustworthy", out.verification.trustworthy === false && out.verification.sampling_honest === false, JSON.stringify(out.verification));
}
{
  // stratified records without band or weight cannot be weighted
  const sampling = {
    method: "stratified", population: 4, selected: 1, coverage_pct: 25, seed: "s",
    strata: [
      { name: "deep", population: 1, drawn: 1, weight: 1, draw: "census" },
      { name: "mid", population: 3, drawn: 0, weight: null, draw: "not sampled" },
    ],
    bias_statement: "STRATIFIED SAMPLE, NOT A CENSUS: 1 of 4. The deep band (the 1 largest) is a census.",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")], { substantive_count: 4, sampling });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("a stratified record with no band fails the check", out.sampling_check.ok === false && out.sampling_check.errors.some((e) => e.includes("band")), JSON.stringify(out.sampling_check));
}
{
  // the script's own self-check result is carried and honoured
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], { sampling_check: { ok: false, errors: ["the deep stratum is labelled 'census' but drew 40 of 99"] } });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("a failed script self-check is carried into the check", out.sampling_check.ok === false && out.sampling_check.errors.some((e) => e.includes("40 of 99")), JSON.stringify(out.sampling_check));
  check("a census run whose sampling check failed is not complete", out.coverage.complete === false && out.partial_run === true, JSON.stringify(out.coverage));
}
{
  // QA 2026-09-27 round 1: 137/16 = 8.5625. Python writes 8.562 (half-to-even),
  // a JS rounding would say 8.563; both are honest and neither may fail.
  const mk = (w) => {
    const selected = [session("dddddddd-0", { band: "deep", weight: 1 })];
    for (let i = 0; i < 16; i += 1) selected.push(session(`llllllll-${i}`, { band: "light", weight: w }));
    return {
      selected,
      sampling: {
        method: "stratified", population: 138, selected: 17, coverage_pct: 12.3, seed: "s",
        strata: [
          { name: "deep", population: 1, drawn: 1, weight: 1, draw: "census" },
          { name: "light", population: 137, drawn: 16, weight: w, draw: "seeded random" },
        ],
        bias_statement: `STRATIFIED SAMPLE, NOT A CENSUS: 17 of 138. The light band is a seeded random draw of 16 of 137 at weight ${w}.`,
      },
    };
  };
  for (const [w, honest] of [[8.562, true], [8.563, true], [8.564, false]]) {
    const { selected, sampling } = mk(w);
    const agentFn = async (prompt, opts) => {
      if (opts.label.startsWith("manifest")) return manifestOf(selected, { substantive_count: 138, sampling });
      if (opts.label.startsWith("analyze:")) return { ...FACET };
      return null;
    };
    const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
    check(`weight ${w} for 137/16 is ${honest ? "accepted" : "rejected"}`, out.sampling_check.ok === honest, JSON.stringify(out.sampling_check));
  }
}
{
  // QA 2026-09-27 round 2: the bias statement is checked clause by clause.
  const base = {
    method: "stratified", population: 10, selected: 2, coverage_pct: 20, seed: "s",
    strata: [
      { name: "deep", population: 1, drawn: 1, weight: 1, draw: "census" },
      { name: "mid", population: 5, drawn: 1, weight: 5, draw: "seeded random" },
      { name: "light", population: 4, drawn: 0, weight: null, draw: "not sampled" },
    ],
  };
  const sel = [session("aaaaaaaa-1", { band: "deep", weight: 1, bytes: 9 }), session("bbbbbbbb-2", { band: "mid", weight: 5, bytes: 3 })];
  const run1 = async (statement) => {
    const agentFn = async (prompt, opts) => {
      if (opts.label.startsWith("manifest")) return manifestOf(sel, { substantive_count: 10, sampling: { ...base, bias_statement: statement } });
      if (opts.label.startsWith("analyze:")) return { ...FACET };
      return null;
    };
    return (await runWorkflow({ agentFn, args: { days: 7 } }).promise).sampling_check;
  };
  const head = "STRATIFIED SAMPLE, NOT A CENSUS: 2 of 10. The deep band (the 1 largest) is a census.";
  let sc = await run1(`${head} The mid band (5 sessions) was analysed in full, every one at weight 1.0.`);
  check("a sampled band called 'analysed in full' is caught", !sc.ok && sc.errors.some((e) => e.includes("mid band complete")), JSON.stringify(sc));
  sc = await run1(`${head} The mid band is a seeded random draw of 1 of 5 at weight 1.0.`);
  check("a wrong weight in the statement is caught", !sc.ok && sc.errors.some((e) => e.includes("at weight 1.0, but")), JSON.stringify(sc));
  sc = await run1(head);
  check("a statement that drops a sampled band is caught", !sc.ok && sc.errors.some((e) => e.includes("mid band's draw")), JSON.stringify(sc));
  sc = await run1(`${head} The mid band is a seeded random draw of 1 of 5 at weight 5. The mid band is seeded random: multiply a count there by its weight before reading it as a week total, and never read a band analysed in full as the week's rate.`);
  check("the script's own closing sentence is not read as a census claim", sc.ok, JSON.stringify(sc));
}
{
  // QA 2026-09-27 round 2: the script exits 3 on a failed self-check. A relay
  // that zeroes the counts and invents a method must still fail the check.
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([], {
        substantive_count: 0,
        candidate_total: 0,
        accounted_total: 0,
        script_error: "SAMPLING SELF-CHECK FAILED: the deep stratum is labelled 'census of the band' but drew 40 of 99",
        sampling: { method: "error", population: 0, selected: 0, strata: [], bias_statement: "" },
      });
    if (opts.label === "verify:aggregate")
      return { trustworthy: true, saturated_fields: [], invented_slugs: [], sampling_honest: true, verdict: "clean" };
    return null;
  };
  const { promise, prompts } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a relayed exit-3 fails the sampling check whatever method the relay wrote", out.sampling_check.ok === false && out.sampling_check.errors.some((e) => e.includes("SELF-CHECK FAILED")), JSON.stringify(out.sampling_check));
  check("the exit-3 run is not honest or trustworthy", out.verification.sampling_honest === false && out.verification.trustworthy === false, JSON.stringify(out.verification));
  check("the script error is in manifest_counts", String(out.manifest_counts.script_error).includes("SELF-CHECK FAILED"));
  const m = prompts.find((p) => p.opts.label === "manifest");
  check("the manifest agent is told to relay the summary on exit 3", m && m.prompt.includes("exits 3") && m.prompt.includes("summary file IS written"));
}
{
  // QA 2026-09-27 round 1: a census whose relay lost a record fails the check
  // and must not call itself complete.
  const sampling = { method: "census", population: 3, selected: 2, coverage_pct: 100, seed: "s", strata: [], bias_statement: "Census." };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1"), session("bbbbbbbb-2")], { substantive_count: 3, sampling });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("a census that fails its sampling check is not complete", out.sampling_check.ok === false && out.coverage.complete === false && out.partial_run === true, JSON.stringify({ sc: out.sampling_check, cov: out.coverage }));
}

// 6d. 2026-09-27 P1: empty_fields flagged 80 of 80 rows because two keys carry
//     "" by design. The field check ignores the sentinels and reports required
//     keys that are ABSENT, which the old check could not see.
{
  const noFriction = { ...FACET };
  delete noFriction.friction;
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1"), session("bbbbbbbb-2"), session("cccccccc-3", { primary_repo: "", repos_touched: [] })]);
    if (opts.label.includes("aaaaaaaa")) return { ...FACET };
    if (opts.label.includes("bbbbbbbb")) return noFriction;
    if (opts.label.includes("cccccccc")) return { ...FACET, goal: "" };
    return null;
  };
  const { promise, prompts } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  const rows = out.field_check;
  const byId = Object.fromEntries(rows.map((r) => [r.session_id, r]));
  check("a clean facet with the two by-design empty strings is not flagged", !byId["aaaaaaaa-1"], JSON.stringify(rows));
  check("a facet missing a required key is flagged as absent", byId["bbbbbbbb-2"] && byId["bbbbbbbb-2"].absent.includes("friction"), JSON.stringify(rows));
  check("a genuinely empty analyst field is flagged", byId["cccccccc-3"] && byId["cccccccc-3"].empty.includes("goal"), JSON.stringify(rows));
  check("manifest-side empty repos are not an analysis failure", byId["cccccccc-3"] && !byId["cccccccc-3"].empty.includes("primary_repo"), JSON.stringify(rows));
  check("the verifier gets the field check, not the old empty_fields", prompts.some((p) => p.opts.label === "verify:aggregate" && p.prompt.includes("field_check") && !p.prompt.includes("empty_fields")));
}

// 7. DEFECT 2a: counts that do not reconcile are loud and make the run partial.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], {
        candidate_total: 671,
        accounted_total: 439,
        substantive_count: 1,
        trivial_count: 141,
        stub_target_count: 0,
      });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a reconciliation gap is logged loudly", logs.some((l) => l.startsWith("MANIFEST RECONCILIATION FAILED")), logs.join(" | ").slice(0, 200));
  check("the gap is quantified in the log", logs.some((l) => l.includes("232 sessions are unexplained")), logs.filter((l) => l.startsWith("MANIFEST")).join(""));
  check("a reconciliation gap makes the run partial", out.partial_run === true);
  check("reconciliation_ok is false in the return", out.manifest_counts.reconciliation_ok === false);
  check("both totals survive into the return", out.manifest_counts.candidate_total === 671 && out.manifest_counts.accounted_total === 439);
}

// 8. DEFECT 2b: a record that stands in for a group is detected as a fold.
//    This is the literal 2026-09-19 shape.
{
  const folded = {
    id: "dev-claude-telegram-bridge-devi-watch-scratch/* (232 transcripts)",
    reason:
      "DEVIATION FROM SPEC, DISCLOSED: these 232 candidates classify as trivial but the full manifest exceeded this response's output-token limit",
  };
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], { excluded: [folded] });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a folded exclusion is detected", out.manifest_counts.folded_exclusions.length === 1, JSON.stringify(out.manifest_counts.folded_exclusions));
  check("the fold is logged loudly", logs.some((l) => l.startsWith("MANIFEST FOLD DETECTED")), logs.join(" | ").slice(0, 200));
  check("a fold makes the run partial", out.partial_run === true);
  check(
    "a real session id is not mistaken for a fold",
    (() => {
      const uuid = "a28c8821-c2be-4986-9e46-5094bab0f9f6";
      return !out.manifest_counts.folded_exclusions.some((e) => e.id === uuid);
    })(),
  );
}

// 9. DEFECT 2c: machine-lane clusters keep their full count on the way through.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], {
        trivial_count: 373,
        stub_target_count: 2,
        trivial_clusters: [
          {
            group: "dev-claude-telegram-bridge-devi-watch-scratch ~10 lines",
            count: 232,
            represented_by: ["r1", "r2"],
          },
        ],
      });
    if (opts.label.startsWith("stubs:"))
      return {
        sessions: [
          { session_id: "r1", gist: "poller", category: "machine_lane" },
          { session_id: "r2", gist: "poller", category: "machine_lane" },
        ],
      };
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("the trivial count is the true count, not the gisted count", out.manifest_counts.trivial === 373);
  check("the cluster and its size survive into the return", out.manifest_counts.trivial_clusters[0].count === 232);
  check("only the representatives were gisted", out.coverage.stub_denominator === 2 && out.stubs.length === 2);
}

// 10. DEFECT 3: the taxonomy carries the categories the `other` bucket revealed.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")]);
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, prompts } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  const analyze = prompts.find((p) => p.opts.label.startsWith("analyze:"));
  const enumValues = analyze.opts.schema.properties.friction.items.properties.type.enum;
  const added = [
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
  ];
  check("every proposed category is in the facet schema enum", added.every((t) => enumValues.includes(t)), JSON.stringify(enumValues));
  check("the v1 types are all still there", ["claude_bug", "overclaimed_verification", "tooling_breakage", "usage_limit", "wrong_approach", "environment", "user_change_of_mind", "hook_by_design", "post_delivery_defect", "other"].every((t) => enumValues.includes(t)));
  check("every category is defined for the analyst in the prompt", added.every((t) => analyze.prompt.includes(t + " =")), added.filter((t) => !analyze.prompt.includes(t + " =")).join(","));
  check("the taxonomy version is returned so deltas are not computed across the change", out.taxonomy_version === 2, `${out.taxonomy_version}`);
  check("the verifier is given the pinned list to check against", prompts.some((p) => p.opts.label === "verify:aggregate" && p.prompt.includes("schema_guess")));
}

// 11. DEFECT 4: verification_quality is derived from counts and cannot
//     contradict the friction log in its own row.
{
  const rows = [
    { name: "no claims at all", facet: { done_claims: 0, done_claims_with_fresh_evidence: 0 }, expect: "none_needed", repaired: false },
    { name: "every claim evidenced", facet: { done_claims: 3, done_claims_with_fresh_evidence: 3 }, expect: "ground_truth", repaired: false },
    { name: "some evidenced", facet: { done_claims: 4, done_claims_with_fresh_evidence: 1 }, expect: "partial", repaired: false },
    { name: "none evidenced", facet: { done_claims: 2, done_claims_with_fresh_evidence: 0 }, expect: "claimed_only", repaired: false },
    {
      name: "ground_truth contradicted by its own overclaim friction",
      facet: {
        done_claims: 2,
        done_claims_with_fresh_evidence: 2,
        friction: [{ type: "overclaimed_verification", detail: "d", root_cause: "r", avoidable: true }],
      },
      expect: "partial",
      repaired: true,
    },
    {
      name: "evidenced above claims is clamped",
      facet: { done_claims: 1, done_claims_with_fresh_evidence: 9 },
      expect: "ground_truth",
      repaired: true,
    },
  ];
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf(rows.map((r, i) => session(`row${i}-aaaa`)));
    if (opts.label.startsWith("analyze:")) {
      const i = Number(opts.label.match(/row(\d)/)[1]);
      return { ...FACET, friction: [], ...rows[i].facet };
    }
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  for (const r of rows) {
    const f = out.facets.find((x) => x.session_id.startsWith(`row${rows.indexOf(r)}-`));
    check(`verification_quality: ${r.name}`, f.verification_quality === r.expect, `${f.verification_quality} wanted ${r.expect}`);
    check(`  repair flag: ${r.name}`, Boolean(f.verification_quality_repaired) === r.repaired, f.verification_quality_repaired);
  }
  check(
    "no row can be ground_truth while logging an overclaim",
    !out.facets.some((f) => f.verification_quality === "ground_truth" && (f.friction || []).some((x) => x.type === "overclaimed_verification")),
  );
  check("the derivation inputs travel with the verdict", out.facets[1].verification_quality_derived_from.done_claims === 3);
  check("repairs are logged", logs.some((l) => l.includes("repaired mechanically")), logs.join(" | ").slice(0, 200));
  check("the analyst is not asked to judge verification_quality", !Object.keys(FACET).includes("verification_quality"));
}

// 12. DEFECT 4b: the useless `project` field is gone; repo attribution is
//     mechanical and comes from the manifest, not from the analyst.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([
        session("aaaaaaaa-1", { transcript_dir: "dev", repos_touched: ["delta-agents", "claude-telegram-bridge"], primary_repo: "delta-agents" }),
      ]);
    if (opts.label.startsWith("analyze:")) return { ...FACET, project: "dev" };
    return null;
  };
  const { promise, prompts } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  const analyze = prompts.find((p) => p.opts.label.startsWith("analyze:"));
  check("the facet schema has no analyst-supplied project field", !Object.keys(analyze.opts.schema.properties).includes("project"));
  check("primary_repo is attached from the manifest", out.facets[0].primary_repo === "delta-agents");
  check("repos_touched is attached from the manifest", out.facets[0].repos_touched.length === 2);
  check("the transcript directory is kept as provenance only", out.facets[0].transcript_dir === "dev");
  check("the analyst is told not to return a repo field", analyze.prompt.includes("Do NOT return a project or repo field"));
  check("the verifier sees repo spread, not the directory slug", prompts.some((p) => p.opts.label === "verify:aggregate" && p.prompt.includes("primary_repos")));
}

// 13. carried_over sessions are kept and flagged, not dropped or re-dated.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("old-1", { start: "2026-09-05", last_activity: "2026-09-17", carried_over: true })]);
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("carried-over session is kept", out.facets.length === 1);
  check("carried-over session is dated by last activity", out.facets[0].date === "2026-09-17");
  check("carried-over session keeps its true start", out.facets[0].started_on === "2026-09-05");
  check("carried-over ids are reported", out.manifest_counts.carried_over_ids.includes("old-1"));
}

// 14. Manifest dead on both tiers aborts with the error classes attached.
{
  const agentFn = async () => {
    throw new Error("model claude-fable-5 is inaccessible");
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("no manifest aborts the run", out.error.includes("manifest agent failed twice"));
  check("abort carries the error class", JSON.stringify(out.error_attempts).includes("model_inaccessible"), JSON.stringify(out.error_attempts));
  check("abort is not reported as coverage", out.coverage.complete === false && out.partial_run === true);
}

// 15. A scan that found nothing, and a script that errored, are NOT complete
//     runs. (Found by the independent verifier, 2026-09-19: pct(0,0) is 100 and
//     an empty population used to call itself a census, so a broken scan
//     returned coverage.complete true with zero facets.)
{
  const empty = {
    ...manifestOf([]),
    candidate_total: 0,
    accounted_total: 0,
    substantive_count: 0,
    trivial_count: 0,
    stub_target_count: 0,
    sampling: {
      method: "empty",
      population: 0,
      selected: 0,
      coverage_pct: 0,
      seed: "2026-09-19",
      strata: [],
      bias_statement: "EMPTY SCAN: no substantive session was found in the window.",
    },
  };
  const agentFn = async (prompt, opts) =>
    opts.label.startsWith("manifest") ? empty : null;
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a zero-candidate scan is not a complete run", out.coverage.complete === false, JSON.stringify(out.coverage));
  check("a zero-candidate scan is flagged partial", out.partial_run === true);
  check("an empty scan is logged loudly", logs.some((l) => l.startsWith("EMPTY SCAN:")), logs.join(" | ").slice(0, 200));
  check("an empty scan returns no facets", out.facets.length === 0);
}
{
  const broken = {
    ...manifestOf([]),
    candidate_total: 0,
    accounted_total: 0,
    substantive_count: 0,
    trivial_count: 0,
    stub_target_count: 0,
    script_error: "PermissionError: [Errno 13] Permission denied: '/Users/zalo/.claude/projects'",
  };
  const agentFn = async (prompt, opts) =>
    opts.label.startsWith("manifest") ? broken : null;
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a failed scan script is not a complete run", out.coverage.complete === false);
  check("a failed scan script is flagged partial", out.partial_run === true);
  check("the script error is logged loudly", logs.some((l) => l.startsWith("MANIFEST SCRIPT ERROR:")), logs.join(" | ").slice(0, 200));
}
{
  // A script error on a run that DID scan sessions still blocks completeness.
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1")], { script_error: "selected count disagrees with sampling.selected" });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("a script error blocks completeness even with facets in hand", out.coverage.complete === false && out.facets.length === 1);
}

// 16. A manifest relay that dropped records is loud. The selected array is the
//     last thing in the chain that still travels through an agent's output
//     budget, and the script publishes how many it drew, so the two must agree.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest"))
      return manifestOf([session("aaaaaaaa-1"), session("bbbbbbbb-2")], {
        substantive_count: 10,
        sampling: {
          method: "stratified",
          population: 10,
          selected: 8,
          coverage_pct: 80,
          seed: "s",
          strata: [],
          bias_statement: "STRATIFIED SAMPLE, NOT A CENSUS: 8 of 10.",
        },
      });
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, logs } = runWorkflow({ agentFn, args: { days: 7 } });
  const out = await promise;
  check("a short relay is detected", out.manifest_counts.relay_ok === false);
  check("the relay gap is quantified", out.manifest_counts.relay_expected === 8 && out.manifest_counts.relay_received === 2);
  check("a short relay is logged loudly", logs.some((l) => l.startsWith("MANIFEST RELAY TRUNCATED")), logs.join(" | ").slice(0, 200));
  check("a short relay makes the run partial", out.partial_run === true);
}
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")]);
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  check("a complete relay is not flagged", out.manifest_counts.relay_ok === true && out.coverage.complete === true);
}

// 17. The manifest agent runs the script; it does not scan the corpus itself.
{
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")], { trivial_count: 2, stub_target_count: 2 });
    if (opts.label.startsWith("stubs:")) return { sessions: [{ session_id: "t1", gist: "g", category: "machine_lane" }, { session_id: "t2", gist: "g", category: "machine_lane" }] };
    if (opts.label.startsWith("analyze:")) return { ...FACET };
    return null;
  };
  const { promise, prompts } = runWorkflow({ agentFn, args: { days: 7, cap: 40, exclude_session_id: "own-uuid" } });
  await promise;
  const m = prompts.find((p) => p.opts.label === "manifest");
  check("the manifest agent is told to run the scan script", m.prompt.includes("session-manifest.py"));
  check("the cap and window are passed to the script", m.prompt.includes("--days 7") && m.prompt.includes("--cap 40"));
  check("the audit's own session is excluded by id", m.prompt.includes("--exclude own-uuid"));
  check("the manifest agent is told to relay verbatim, not to analyse", m.prompt.includes("VERBATIM"));
  check(
    "stub batches read their slice from the manifest file, not from the workflow's output",
    prompts.some((p) => p.opts.label.startsWith("stubs:") && p.prompt.includes("stub_targets'][0:2]")),
    prompts.filter((p) => p.opts.label.startsWith("stubs:")).map((p) => p.prompt.slice(0, 200)).join(" | "),
  );
}

// 18. 2026-10-13 P1: the Verify stage hit the Fable wall twice and the record
//     said "empty_return". A wall reaches the script as a NULL, so the stage
//     probes the wall state itself, and a pending block says how to finish.
const VERDICT = { trustworthy: true, saturated_fields: [], invented_slugs: [], sampling_honest: true, verdict: "clean week" };
const WALLED = { fable_walled: true, until: "2026-10-15T14:00:01.000Z", read_ok: true };
const OPEN = { fable_walled: false, until: "", read_ok: true };
const NEXT_STEP =
  "python3 ~/.claude/scripts/fable-verify.py --facets ~/.claude/usage-data/fable-facets-weekly-2026-09-19.json --engine auto";
// Scripted outcomes by label; an Error value is thrown, anything else returned.
const scripted = (byLabel, manifestOver = {}) => async (prompt, opts) => {
  if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")], manifestOver);
  if (opts.label.startsWith("analyze:")) return { ...FACET };
  if (Object.prototype.hasOwnProperty.call(byLabel, opts.label)) {
    const v = byLabel[opts.label];
    if (v instanceof Error) throw v;
    return v;
  }
  return null;
};
{
  const { promise, prompts, logs } = runWorkflow({ agentFn: scripted({ "fable-wall:verify": WALLED, "verify:aggregate": VERDICT }), args: { days: 7 } });
  const out = await promise;
  const labels = prompts.map((p) => p.opts.label);
  check("a walled probe skips the fable verifier call", !labels.includes("verify:aggregate"), labels.join(","));
  check("the wall probe runs on opus, never on fable", prompts.some((p) => p.opts.label === "fable-wall:verify" && p.opts.model === "opus"));
  check(
    "a walled probe returns a pending verification filed as fable_limit",
    out.verification.pending === true && out.verification.unavailable === true && out.verification.error_class === "fable_limit",
    JSON.stringify(out.verification),
  );
  check("the pending block carries the reset time", out.verification.fable_until === "2026-10-15T14:00:01.000Z", out.verification.fable_until);
  check("the pending block carries the exact verify-only command", out.verification.next_step === NEXT_STEP, out.verification.next_step);
  check(
    "the UNVERIFIED log line names the cause and the next step",
    logs.some((l) => l.startsWith("Verify: UNVERIFIED") && l.includes("fable_limit") && l.includes("2026-10-15T14:00:01.000Z") && l.includes(NEXT_STEP)),
    logs.filter((l) => l.startsWith("Verify")).join(" | "),
  );
  check("a pending verify is never logged as a clean verdict", !logs.some((l) => l.startsWith("Verify: clean")));
}
{
  // fable answers null, the re-probe finds the wall: the cause is named
  const { promise, prompts } = runWorkflow({
    agentFn: scripted({ "fable-wall:verify": OPEN, "verify:aggregate": null, "fable-wall:verify-recheck": WALLED }),
    args: { days: 7 },
  });
  const out = await promise;
  check("a null fable answer is re-probed", prompts.some((p) => p.opts.label === "fable-wall:verify-recheck"));
  check(
    "a null fable answer with a walled re-probe is fable_limit, not empty_return",
    out.verification.pending === true && out.verification.error_class === "fable_limit" && out.verification.fable_until === WALLED.until && out.verification.next_step === NEXT_STEP,
    JSON.stringify(out.verification),
  );
}
{
  // fable answers null, no wall on the re-probe: empty_return, still pending
  const out = await runWorkflow({
    agentFn: scripted({ "fable-wall:verify": OPEN, "verify:aggregate": null, "fable-wall:verify-recheck": OPEN }),
    args: { days: 7 },
  }).promise;
  check(
    "a null fable answer without a wall is empty_return, pending, with the next step",
    out.verification.pending === true && out.verification.error_class === "empty_return" && out.verification.fable_until === "" && out.verification.next_step === NEXT_STEP,
    JSON.stringify(out.verification),
  );
}
{
  // a thrown limit message keeps its class and its raw prefix
  const msg = "You've reached your Fable limit. Switch to another model, or manage usage credits at https://claude.ai/settings/usage";
  const out = await runWorkflow({
    agentFn: scripted({ "fable-wall:verify": OPEN, "verify:aggregate": new Error(msg), "fable-wall:verify-recheck": OPEN }),
    args: { days: 7 },
  }).promise;
  check(
    "a thrown Fable-limit message is filed as fable_limit with the raw prefix beside it",
    out.verification.error_class === "fable_limit" && out.verification.error_detail === msg.slice(0, 80),
    JSON.stringify(out.verification),
  );
}
{
  // fable answers: the verdict is used and says which family gave it
  const { promise, prompts } = runWorkflow({ agentFn: scripted({ "fable-wall:verify": OPEN, "verify:aggregate": VERDICT }), args: { days: 7 } });
  const out = await promise;
  const sent = prompts.find((p) => p.opts.label === "verify:aggregate");
  check("a fable answer carries verifier_family fable", out.verification.verifier_family === "fable" && out.verification.verdict === "clean week", JSON.stringify(out.verification));
  check("a fable answer is not pending", !out.verification.pending && !out.verification.unavailable);
  check("no re-probe runs when fable answered", !prompts.some((p) => p.opts.label === "fable-wall:verify-recheck"));
  check("the return carries the exact verify prompt that was sent", typeof out.verify_prompt === "string" && sent && out.verify_prompt === sent.prompt);
  check(
    "the return carries the verify schema",
    out.verify_schema && sent && out.verify_schema === sent.opts.schema &&
      ["trustworthy", "saturated_fields", "invented_slugs", "sampling_honest", "verdict"].every((k) => out.verify_schema.required.includes(k)),
    JSON.stringify(out.verify_schema && out.verify_schema.required),
  );
}
{
  // a walled week still returns the prompt and schema, so the script can run
  const out = await runWorkflow({ agentFn: scripted({ "fable-wall:verify": WALLED }), args: { days: 7 } }).promise;
  check(
    "a pending verify still returns verify_prompt and verify_schema",
    typeof out.verify_prompt === "string" && out.verify_prompt.includes("## The data") && out.verify_schema && Array.isArray(out.verify_schema.required),
  );
}
{
  // a dead probe (null) is an unknown state and does not block the verifier
  const { promise, prompts } = runWorkflow({ agentFn: scripted({ "verify:aggregate": VERDICT }), args: { days: 7 } });
  const out = await promise;
  check("a dead probe agent counts as not walled", prompts.some((p) => p.opts.label === "verify:aggregate") && out.verification.verifier_family === "fable", JSON.stringify(out.verification));
}
{
  // a probe that throws is treated the same way
  const out = await runWorkflow({
    agentFn: scripted({ "fable-wall:verify": new Error("socket hang up"), "verify:aggregate": VERDICT }),
    args: { days: 7 },
  }).promise;
  check("a probe that throws counts as not walled", out.verification.verifier_family === "fable" && !out.verification.pending, JSON.stringify(out.verification));
}
{
  // the deterministic sampling check still overrides a walled, pending verify
  const sampling = { method: "census", population: 3, selected: 1, coverage_pct: 100, seed: "s", strata: [], bias_statement: "Census." };
  const out = await runWorkflow({
    agentFn: scripted({ "fable-wall:verify": WALLED }, { substantive_count: 3, sampling }),
    args: { days: 7 },
  }).promise;
  check(
    "a sampling contradiction overrides a pending verify and keeps it pending",
    out.verification.pending === true && out.verification.trustworthy === false && out.verification.sampling_honest === false &&
      String(out.verification.verdict).startsWith("SAMPLING CONTRADICTS MANIFEST") && out.verification.error_class === "fable_limit",
    JSON.stringify(out.verification),
  );
}

// 19. 2026-10-13 P1: classifyError names limit walls. Pulled out of the source
//     so the exact function the workflow runs is the one tested.
{
  const m = SRC.match(/function classifyError\(err\) \{[\s\S]*?\n\}\n/);
  const classifyError = m ? new Function(`${m[0]}\nreturn classifyError;`)() : () => "missing";
  const cases = [
    ["You've reached your Fable limit. Switch to another model, or manage usage credits", "fable_limit"],
    ["You've hit your session limit · resets 2pm (America/New_York)", "usage_limit"],
    ["You're out of usage credits", "usage_limit"],
    ["Claude AI usage limit reached for this session", "usage_limit"],
    ["rate_limit_error: too many requests", "usage_limit"],
    ["429 Too Many Requests", "usage_limit"],
    ["model claude-fable-5 is inaccessible", "model_inaccessible"],
    ["529 overloaded_error", "overloaded"],
    ["the request timed out", "timeout"],
    ["", "empty_return"],
  ];
  for (const [msg, want] of cases) {
    const got = classifyError(msg ? new Error(msg) : msg);
    check(`classifyError("${msg.slice(0, 40)}") is ${want}`, got === want, got);
  }
  check("an unknown message keeps its text in the class", classifyError(new Error("Something Odd")).startsWith("unknown:something odd"));
}
{
  // the raw prefix travels with the class on an analyzer's attempt record
  const msg = "You've hit your session limit · resets 2pm (America/New_York) and this tail is longer than eighty characters";
  const agentFn = async (prompt, opts) => {
    if (opts.label.startsWith("manifest")) return manifestOf([session("aaaaaaaa-1")]);
    if (opts.label.startsWith("analyze:") || opts.label.startsWith("retry:")) throw new Error(msg);
    return null;
  };
  const out = await runWorkflow({ agentFn, args: { days: 7 } }).promise;
  const dead = out.facets.find((f) => f.failed);
  check(
    "an analyzer's attempts carry the class and the first 80 characters of the message",
    dead && dead.attempts.every((a) => a.error_class === "usage_limit" && a.error_detail === msg.slice(0, 80)),
    JSON.stringify(dead && dead.attempts),
  );
}

// 20. 2026-10-13 P1: the 10-04 run wrote a manifest and nothing else, and no
//     later run said so. The manifest script reports the history; the
//     workflow says it in a log line and returns it.
{
  const history = {
    previous_runs: [
      { date: "2026-09-27", manifest: true, facets: true, report: true },
      { date: "2026-10-04", manifest: true, facets: false, report: false },
    ],
    missing_runs: ["2026-10-04"],
    gap_days: 2,
    previous_window_end: "2026-10-04",
  };
  const { promise, logs } = runWorkflow({
    agentFn: scripted({}, { ...history, window_start: "2026-10-06", window_end: "2026-10-13", generated_on: "2026-10-13" }),
    args: { days: 7 },
  });
  const out = await promise;
  const line = logs.find((l) => l.startsWith("RUN HISTORY:")) || "";
  check("a missing week is named in a RUN HISTORY log line", line.includes("MISSING WEEK(S) 2026-10-04"), logs.filter((l) => l.startsWith("RUN HISTORY")).join(" | "));
  check("the window gap is named with its dates", line.includes("WINDOW GAP of 2 day(s)") && line.includes("(2026-10-04)") && line.includes("(2026-10-06)"), line);
  check(
    "run_history is in the return",
    out.run_history && out.run_history.reported === true && out.run_history.missing_runs[0] === "2026-10-04" && out.run_history.gap_days === 2 && out.run_history.previous_runs.length === 2,
    JSON.stringify(out.run_history),
  );
  check("the next step names this run's facets file", out.verification.next_step && out.verification.next_step.includes("fable-facets-weekly-2026-10-13.json"), out.verification.next_step);
}
{
  const { promise, logs } = runWorkflow({
    agentFn: scripted({}, { previous_runs: [{ date: "2026-09-12", manifest: true, facets: true, report: true }], missing_runs: [], gap_days: 0, previous_window_end: "2026-09-12" }),
    args: { days: 7 },
  });
  const out = await promise;
  check("a clean history says no missing week", logs.some((l) => l === "RUN HISTORY: 1 previous run(s), no missing week, no window gap."), logs.filter((l) => l.startsWith("RUN HISTORY")).join(" | "));
  check("a clean history returns empty missing_runs and gap 0", out.run_history.missing_runs.length === 0 && out.run_history.gap_days === 0);
}
{
  const { promise, logs } = runWorkflow({ agentFn: scripted({}), args: { days: 7 } });
  const out = await promise;
  check("a relay without previous_runs is said out loud, not read as clean", logs.some((l) => l.startsWith("RUN HISTORY NOT REPORTED")), logs.filter((l) => l.startsWith("RUN HISTORY")).join(" | "));
  check("an unreported history is marked unreported in the return", out.run_history.reported === false);
}
{
  const { promise, prompts } = runWorkflow({ agentFn: scripted({}), args: { days: 7 } });
  await promise;
  const m = prompts.find((p) => p.opts.label === "manifest");
  check(
    "the manifest schema lets the relay carry the run history",
    ["previous_runs", "missing_runs", "gap_days", "previous_window_end"].every((k) => m.opts.schema.properties[k]),
  );
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail === 0 ? 0 : 1);
