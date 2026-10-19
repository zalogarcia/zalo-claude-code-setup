#!/usr/bin/env node
/**
 * goals-update.mjs: two business goals kept in Linear by one weekly run.
 *
 *   node goals-update.mjs --setup     once: the initiative, the 2 projects and
 *                                     their monthly milestones (safe to repeat)
 *   node goals-update.mjs             the weekly run (Mondays): read the real
 *                                     numbers, close last week's issue as hit or
 *                                     missed, open this week's and next week's,
 *                                     refresh each project's scoreboard, post one
 *                                     project update with a health status, and
 *                                     print a text of 6 lines or fewer
 *
 *   --ghl-events <file>   JSON with the onboarding calendar events (read with the
 *                         leadconnector MCP get-calendar-events); without it the
 *                         onboarding call line says "not read"
 *   --dry-run             read and compute, write nothing to Linear
 *   --now <iso>           pretend it is this instant (tests)
 *   --config <file>       default ~/.config/goals/config.json
 *   --data-fixture <file> rows from a JSON file instead of the database (tests)
 *   --linear-cmd <path>   default linear.sh beside this script (tests pass a fake)
 *   --created-log <file>  append every object this run creates, with its id
 *   --json                print the computed numbers as JSON instead of the text
 *
 * Goal 1 ("members"): accounts with an active paid subscription, on any plan,
 * against a straight line from the start number to the target number.
 * Goal 2 ("clients"): new paying clients per week (the week a first payment
 * lands), with trial signups and onboarding calls reported beside it.
 *
 * Every id, name and number that is private lives in the config file, never in
 * this repo. The database is read with PostgREST GETs only: the fetch wrapper
 * refuses any other method and any other host. Linear is reached ONLY through
 * linear.sh gql, so the API key never enters this process.
 *
 * Safe to run twice: a week's issue carries "Goal ref: <goal> wk-<monday>" in
 * its description and a project update carries the same line in its body; the
 * run looks for them before it creates anything. Only counts go to Linear: no
 * names, emails or phone numbers.
 *
 * Exit: 0 ok, 1 a read or a Linear call failed (nothing half posted on a failed
 * read), 2 usage or config.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const TZ = "America/New_York";
const DAY_MS = 86_400_000;

// ── calendar (weeks run Monday to Sunday, US Eastern) ───────────────────
const partsFmt = new Intl.DateTimeFormat("en-CA", {
  timeZone: TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  hourCycle: "h23",
  weekday: "short",
});
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function etParts(date) {
  const p = Object.fromEntries(
    partsFmt.formatToParts(date).map((x) => [x.type, x.value]),
  );
  return {
    ymd: `${p.year}-${p.month}-${p.day}`,
    hour: Number(p.hour),
    weekday: WEEKDAYS.indexOf(p.weekday),
  };
}
const ymdToUtcNoon = (ymd) => new Date(`${ymd}T12:00:00Z`);
export function addDays(ymd, n) {
  return new Date(ymdToUtcNoon(ymd).getTime() + n * DAY_MS)
    .toISOString()
    .slice(0, 10);
}
export const daysBetween = (a, b) =>
  Math.round((ymdToUtcNoon(b) - ymdToUtcNoon(a)) / DAY_MS);
/** The instant a calendar day starts in US Eastern (handles both offsets). */
export function etMidnight(ymd) {
  for (const offset of [4, 5]) {
    const t = new Date(`${ymd}T00:00:00Z`);
    t.setUTCHours(offset);
    const p = etParts(t);
    if (p.ymd === ymd && p.hour === 0) return t;
  }
  throw new Error(`no Eastern midnight for ${ymd}`);
}
export function mondayOf(date) {
  const p = etParts(date);
  return addDays(p.ymd, -p.weekday);
}
const shortFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  month: "short",
  day: "numeric",
});
const dowFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  weekday: "short",
});
export const shortDate = (ymd) => shortFmt.format(ymdToUtcNoon(ymd));
const dowDate = (ymd) => `${dowFmt.format(ymdToUtcNoon(ymd))} ${shortDate(ymd)}`;
const monthName = (ymd) =>
  new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "long" }).format(
    ymdToUtcNoon(ymd),
  );
const num = (n) => Math.round(n).toLocaleString("en-US");
export function delta(n) {
  const r = Math.round(n);
  if (r === 0) return "no change";
  return r > 0 ? `up ${num(r)}` : `down ${num(-r)}`;
}
const HEALTH_WORDS = {
  onTrack: "On track",
  atRisk: "At risk",
  offTrack: "Off track",
};
const weekRange = (monday) => {
  const sunday = addDays(monday, 6);
  const a = shortDate(monday);
  const b = shortDate(sunday);
  return a.split(" ")[0] === b.split(" ")[0]
    ? `${a} to ${b.split(" ")[1]}`
    : `${a} to ${b}`;
};

// ── goal 1: members ─────────────────────────────────────────────────────
/** The straight line from the start number to the target, at the END of `ymd`. */
export function pathTarget(ob, ymd, { endOfDay = true } = {}) {
  const total = daysBetween(ob.start.date, ob.target.date) + 1;
  const elapsed = daysBetween(ob.start.date, ymd) + (endOfDay ? 1 : 0);
  const share = Math.min(1, Math.max(0, elapsed / total));
  return ob.start.members + (ob.target.members - ob.start.members) * share;
}
/** One target per calendar month from the start month to the target month. */
export function monthEnds(startYmd, targetYmd) {
  const out = [];
  let [y, m] = startYmd.split("-").map(Number);
  for (;;) {
    const last = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
    const end = last > targetYmd ? targetYmd : last;
    out.push(end);
    if (end >= targetYmd) return out;
    m += 1;
    if (m === 13) {
      m = 1;
      y += 1;
    }
  }
}

export function computeMembers(rows, events, ob, now) {
  const elite = new Set(ob.eliteProductIds || []);
  const priceMap = new Map();
  for (const r of rows) {
    if (r.product_id && r.price_id) priceMap.set(r.price_id, r.product_id);
  }
  const productOf = (r) => r.product_id || priceMap.get(r.price_id) || "unknown";

  // live count: the exact number, as of this read
  const users = new Map();
  for (const r of rows) {
    const u = users.get(r.user_id) || {};
    if (r.status === "active") {
      u.active = true;
      if (elite.has(productOf(r))) u.elite = true;
    }
    if (r.status === "trialing") u.trialing = true;
    if (r.status === "past_due") u.pastDue = true;
    users.set(r.user_id, u);
  }
  const all = [...users.values()];
  const live = {
    members: all.filter((u) => u.active).length,
    eliteOrHigher: all.filter((u) => u.elite).length,
    trialingOnly: all.filter((u) => !u.active && u.trialing).length,
    pastDueOnly: all.filter((u) => !u.active && !u.trialing && u.pastDue).length,
  };

  // history: a subscription counts from its first paid invoice until the
  // payment system ends it (best available: one in payment retry still counts)
  const ev = new Map();
  for (const e of events) {
    const sid = e.metadata?.subscription_id;
    if (!sid) continue;
    const at = new Date(e.occurred_at);
    const rec = ev.get(sid) || {};
    if (e.event_type === "invoice_paid" && Number(e.metadata?.amount_paid) > 0) {
      if (!rec.firstPaid || at < rec.firstPaid) rec.firstPaid = at;
    }
    if (e.event_type === "subscription_canceled") {
      if (!rec.ended || at > rec.ended) rec.ended = at;
    }
    ev.set(sid, rec);
  }
  const ledgerStart = new Date(ob.ledgerStart || 0);
  const spans = [];
  for (const r of rows) {
    const rec = ev.get(r.stripe_subscription_id) || {};
    const created = new Date(r.created_at);
    let start = null;
    if (created < ledgerStart && ["active", "past_due", "canceled"].includes(r.status)) {
      start = created;
    } else if (rec.firstPaid) {
      start = rec.firstPaid;
    } else if (["active", "past_due"].includes(r.status)) {
      start = created;
    }
    if (!start) continue;
    let end = null;
    if (!["active", "past_due", "trialing", "incomplete"].includes(r.status)) {
      const fallback = r.canceled_at || r.updated_at;
      end = rec.ended || (fallback ? new Date(fallback) : null);
    }
    spans.push({ user: r.user_id, start, end });
  }
  const countAt = (t) =>
    new Set(
      spans
        .filter((s) => s.start <= t && (!s.end || s.end > t))
        .map((s) => s.user),
    ).size;
  const thisMonday = mondayOf(now);
  const boundaries = [];
  for (let k = 8; k >= 0; k -= 1) {
    const ymd = addDays(thisMonday, -7 * k);
    boundaries.push({ monday: ymd, count: countAt(etMidnight(ymd)) });
  }
  const weekly = boundaries
    .slice(1)
    .map((b, i) => ({ week: boundaries[i].monday, net: b.count - boundaries[i].count }));
  const avg = (list) => list.reduce((a, w) => a + w.net, 0) / (list.length || 1);
  return {
    ...live,
    boundaries,
    weekly,
    lastWeekNet: weekly[weekly.length - 1].net,
    pace4: avg(weekly.slice(-4)),
    pace8: avg(weekly),
  };
}

/**
 * Health is the pace against the pace still needed, not the position on the
 * plan line: on day one the count sits on the line by definition, and a
 * shrinking count there is not "on track".
 */
export function membersHealth(ob, members, pace, todayYmd) {
  if (members >= ob.target.members) return "onTrack";
  if (todayYmd > ob.target.date) return "offTrack";
  const weeksLeft = (daysBetween(todayYmd, ob.target.date) + 1) / 7;
  const needed = (ob.target.members - members) / weeksLeft;
  if (pace >= needed) return "onTrack";
  return pace >= 0.7 * needed ? "atRisk" : "offTrack";
}

// ── goal 2: new paying clients per week ─────────────────────────────────
const isInternal = (email, agency) => {
  const e = String(email || "").trim().toLowerCase();
  return (
    (agency.internalEmails || []).includes(e) ||
    (agency.internalDomains || []).some((d) => e.endsWith(`@${d}`))
  );
};
/** Subscriptions whose FIRST paid invoice, on one of the products, is in [from, to). */
export function firstPayments(events, productIds, from, to) {
  const ids = new Set(productIds || []);
  if (ids.size === 0) return { count: 0, cents: 0 };
  const first = new Map();
  for (const e of events) {
    if (e.event_type !== "invoice_paid" || !ids.has(e.product_id)) continue;
    const cents = Number(e.metadata?.amount_paid) || 0;
    const sid = e.metadata?.subscription_id;
    if (cents <= 0 || !sid) continue;
    const at = new Date(e.occurred_at);
    const seen = first.get(sid);
    if (!seen || at < seen.at) first.set(sid, { at, cents });
  }
  const inWindow = [...first.values()].filter((f) => f.at >= from && f.at < to);
  return {
    count: inWindow.length,
    cents: inWindow.reduce((a, f) => a + f.cents, 0),
  };
}
export function computeClientsWeek(data, ghlEvents, agency, monday) {
  const from = etMidnight(monday);
  const to = etMidnight(addDays(monday, 7));
  const inWeek = (iso) => {
    const t = new Date(iso);
    return t >= from && t < to;
  };
  const paid = firstPayments(data.subscription_events, agency.paidProductIds, from, to);
  const candidates = firstPayments(
    data.subscription_events,
    agency.candidateProductIds,
    from,
    to,
  );
  const trials = (data.onboarding_submissions || []).filter(
    (s) =>
      s.created_via === agency.trialCreatedVia &&
      !isInternal(s.client_email, agency) &&
      inWeek(s.created_at),
  ).length;
  let calls = null;
  if (ghlEvents) {
    const admin = new Set(agency.adminContactIds || []);
    const mine = ghlEvents.filter(
      (e) =>
        e.calendarId === agency.onboardingCalendarId &&
        !e.deleted &&
        !admin.has(e.contactId) &&
        !["cancelled", "canceled", "invalid"].includes(
          String(e.appointmentStatus || "").toLowerCase(),
        ) &&
        e.startTime &&
        inWeek(e.startTime),
    );
    calls = {
      booked: mine.length,
      held: mine.filter(
        (e) => String(e.appointmentStatus || "").toLowerCase() === "showed",
      ).length,
    };
  }
  return { monday, paid: paid.count, candidates, trials, calls };
}
export function clientsHealth(agency, lastWeekPaid) {
  if (lastWeekPaid >= agency.perWeek) return "onTrack";
  return lastWeekPaid >= 0.7 * agency.perWeek ? "atRisk" : "offTrack";
}
/** Clients owed from the start date to the END of `ymd`, at perWeek. */
export const clientsPath = (agency, ymd) =>
  (agency.perWeek * Math.max(0, daysBetween(agency.start.date, ymd) + 1)) / 7;

// ── the read only data source ───────────────────────────────────────────
function readEnvFile(file) {
  if (!fs.existsSync(file)) return {};
  return Object.fromEntries(
    fs
      .readFileSync(file, "utf8")
      .split("\n")
      .filter((line) => /^[A-Z_]+=/.test(line))
      .map((line) => {
        const i = line.indexOf("=");
        return [line.slice(0, i), line.slice(i + 1).replace(/^["']|["']$/g, "").trim()];
      }),
  );
}
const expandHome = (p) => p.replace(/^~(?=$|\/)/, os.homedir());

/** A fetch that can only GET, and only from the one database host. */
export function readOnlyFetch(base, realFetch = globalThis.fetch) {
  const host = new URL(base).host;
  return (input, init = {}) => {
    const method = (init.method || "GET").toUpperCase();
    if (method !== "GET") throw new Error(`read only data source refused a ${method}`);
    if (new URL(String(input)).host !== host) {
      throw new Error("read only data source refused another host");
    }
    return realFetch(input, init);
  };
}
export async function fetchData(cfg, fetchImpl) {
  const env = {
    ...readEnvFile(expandHome(cfg.data.envFile)),
    ...Object.fromEntries(
      Object.entries(process.env).filter(([, v]) => typeof v === "string" && v),
    ),
  };
  const base = env.SUPABASE_URL || env.VITE_SUPABASE_URL;
  const key = env.SUPABASE_SERVICE_ROLE_KEY;
  if (!base || !key) {
    throw new Error("missing SUPABASE_URL (or VITE_SUPABASE_URL) or SUPABASE_SERVICE_ROLE_KEY");
  }
  if (!base.includes(cfg.data.supabaseRef)) {
    throw new Error("refusing: the database URL is not the configured project");
  }
  const get = fetchImpl || readOnlyFetch(base);
  const headers = key.startsWith("sb_secret_")
    ? { apikey: key }
    : { apikey: key, Authorization: `Bearer ${key}` };
  async function all(table, query) {
    const rows = [];
    for (let from = 0; ; from += 1000) {
      const res = await get(`${base}/rest/v1/${table}?${query}`, {
        method: "GET",
        headers: { ...headers, Range: `${from}-${from + 999}`, "Range-Unit": "items" },
      });
      if (!res.ok) throw new Error(`${table}: HTTP ${res.status}`);
      const page = await res.json();
      rows.push(...page);
      if (page.length < 1000) return rows;
    }
  }
  return {
    user_subscriptions: await all(
      "user_subscriptions",
      "select=user_id,status,product_id,price_id,stripe_subscription_id,created_at,canceled_at,updated_at&order=created_at.asc,id.asc",
    ),
    subscription_events: await all(
      "subscription_events",
      "select=event_type,occurred_at,product_id,metadata&order=occurred_at.asc,id.asc",
    ),
    onboarding_submissions: await all(
      "onboarding_submissions",
      `agency_user_id=eq.${cfg.agency.agencyUserId}&select=id,created_at,created_via,client_email&order=created_at.asc`,
    ),
  };
}
export function ghlEventsFrom(json) {
  const found =
    json?.events || json?.data?.events || json?.result?.events || (Array.isArray(json) ? json : null);
  if (!Array.isArray(found)) throw new Error("--ghl-events: no events array in the file");
  return found;
}

// ── Linear, through linear.sh gql only ──────────────────────────────────
const Q = {
  GoalsContext: `query GoalsContext($teamKey: String!) { viewer { id } teams(filter: {key: {eq: $teamKey}}) { nodes { id key states { nodes { id name type } } } } projectStatuses { nodes { id name type } } }`,
  GoalsInitiatives: `query GoalsInitiatives { initiatives(first: 50) { nodes { id name url } } }`,
  GoalsProjects: `query GoalsProjects { projects(first: 50) { nodes { id name url slugId } } }`,
  GoalsProjectState: `query GoalsProjectState($id: String!) { project(id: $id) { id name url description content targetDate initiatives(first: 10) { nodes { id name } } projectMilestones(first: 20) { nodes { id name targetDate } } issues(first: 60) { nodes { id identifier title description dueDate url state { id name type } projectMilestone { id } comments(first: 10) { nodes { id body } } } } projectUpdates(first: 20) { nodes { id body health createdAt url } } } }`,
  GoalsInitiativeCreate: `mutation GoalsInitiativeCreate($input: InitiativeCreateInput!) { initiativeCreate(input: $input) { success initiative { id name url } } }`,
  GoalsInitiativeLink: `mutation GoalsInitiativeLink($input: InitiativeToProjectCreateInput!) { initiativeToProjectCreate(input: $input) { success initiativeToProject { id } } }`,
  GoalsProjectCreate: `mutation GoalsProjectCreate($input: ProjectCreateInput!) { projectCreate(input: $input) { success project { id name url slugId } } }`,
  GoalsProjectScoreboard: `mutation GoalsProjectScoreboard($id: String!, $input: ProjectUpdateInput!) { projectUpdate(id: $id, input: $input) { success project { id } } }`,
  GoalsMilestoneCreate: `mutation GoalsMilestoneCreate($input: ProjectMilestoneCreateInput!) { projectMilestoneCreate(input: $input) { success projectMilestone { id name targetDate } } }`,
  GoalsIssueCreate: `mutation GoalsIssueCreate($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { id identifier title url } } }`,
  GoalsIssueUpdate: `mutation GoalsIssueUpdate($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) { success issue { id identifier title } } }`,
  GoalsComment: `mutation GoalsComment($input: CommentCreateInput!) { commentCreate(input: $input) { success comment { id url } } }`,
  GoalsUpdateCreate: `mutation GoalsUpdateCreate($input: ProjectUpdateCreateInput!) { projectUpdateCreate(input: $input) { success projectUpdate { id url health } } }`,
};

/** gql(query, variables) -> response JSON, by running `linear.sh gql`. */
export function linearShTransport(cmd) {
  return (query, variables) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "goals-gql-"));
    try {
      const qf = path.join(dir, "q.graphql");
      const vf = path.join(dir, "v.json");
      fs.writeFileSync(qf, query);
      fs.writeFileSync(vf, JSON.stringify(variables || {}));
      const r = spawnSync(cmd, ["gql", qf, vf], { encoding: "utf8", timeout: 60_000 });
      if (r.status !== 0) {
        throw new Error(`Linear call failed: ${(r.stderr || "").trim() || `exit ${r.status}`}`);
      }
      return JSON.parse(r.stdout);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  };
}

/**
 * The only mutations this script can send. An update is accepted only for a
 * project this run resolved by its configured name, or for an issue it found
 * by its "Goal ref" line, so nothing else in the workspace can be changed.
 */
export function makeLinear(gql, { dryRun = false, created = [] } = {}) {
  const ownedProjects = new Set();
  const ownedIssues = new Set();
  const writes = [];
  function call(name, variables) {
    const query = Q[name];
    if (!query) throw new Error(`Linear operation not allowed: ${name}`);
    const isMutation = query.startsWith("mutation");
    if (isMutation) {
      if (name === "GoalsProjectScoreboard" && !ownedProjects.has(variables.id)) {
        throw new Error("refusing to update a project this run does not own");
      }
      if (name === "GoalsIssueUpdate" && !ownedIssues.has(variables.id)) {
        throw new Error("refusing to update an issue this run does not own");
      }
      if (name === "GoalsComment" && !ownedIssues.has(variables.input.issueId)) {
        throw new Error("refusing to comment on an issue this run does not own");
      }
      writes.push(name);
      if (dryRun) return null;
    }
    const r = gql(query, variables || {});
    if (!r || !r.data) throw new Error(`Linear returned no data for ${name}`);
    const payload = Object.values(r.data)[0];
    if (isMutation && !payload?.success) throw new Error(`Linear did not confirm ${name}`);
    return r.data;
  }
  const note = (type, obj, extra = {}) =>
    created.push({ type, id: obj.id, ...extra, url: obj.url || null, at: new Date().toISOString() });
  return {
    call,
    writes,
    created,
    ownProject: (id) => ownedProjects.add(id),
    ownIssue: (id) => ownedIssues.add(id),
    note,
  };
}

// ── text that goes to Linear (counts only) ──────────────────────────────
const ref = (goal, monday) => `Goal ref: ${goal} wk-${monday}`;
const OWN_NOTE = "This page is rewritten every Monday by goals-update.mjs. Edits made by hand are lost.";

export function membersTexts(cfg, m, todayYmd) {
  const ob = cfg.ob;
  const weeksLeft = Math.max(0, (daysBetween(todayYmd, ob.target.date) + 1) / 7);
  const needed = weeksLeft > 0 ? Math.ceil((ob.target.members - m.members) / weeksLeft - 1e-9) : 0;
  const months = monthEnds(ob.start.date, ob.target.date);
  const health = membersHealth(ob, m.members, m.pace4, todayYmd);
  const summary = `${num(m.members)} of ${num(ob.target.members)} members. Needed: ${num(needed)} net new a week. Now: ${delta(m.pace4)} a week.`.slice(0, 255);
  const gap = ob.target.members - m.members;
  const content = [
    `## Scoreboard (${dowDate(todayYmd)})`,
    "",
    `- **Goal:** ${num(ob.target.members)} members by ${shortDate(ob.target.date)}`,
    `- **Today:** ${num(m.members)} members`,
    `- **Needed pace:** ${num(needed)} net new members a week`,
    `- **Current pace:** ${delta(m.pace4)} a week (average of the last 4 weeks)`,
    `- **Gap:** ${num(Math.max(0, gap))} members in ${num(Math.max(0, daysBetween(todayYmd, ob.target.date) + 1))} days`,
    `- **Status:** ${HEALTH_WORDS[health]}`,
    "",
    "## Targets",
    "",
    `- **Each week:** ${num((ob.target.members - ob.start.members) / ((daysBetween(ob.start.date, ob.target.date) + 1) / 7))} net new members`,
    ...months.map(
      (end) =>
        `- **End of ${monthName(end)}:** ${num(pathTarget(ob, end))}${end === ob.target.date ? " (the quarter and the year)" : ""}`,
    ),
    "",
    "## Last 8 weeks",
    "",
    ...m.weekly.map((w) => `- Week of ${shortDate(w.week)}: ${delta(w.net)}`),
    "",
    "## How it is counted",
    "",
    "- A member is an account with an active paid subscription, on any plan. Free accounts, trials and cancelled accounts do not count.",
    "- Today's number is exact. The weekly changes are rebuilt from payment records, so a member in payment retry still counts there until the subscription ends.",
    `- Also today: ${num(m.eliteOrHigher)} on Elite or higher, ${num(m.trialingOnly)} in a trial, ${num(m.pastDueOnly)} with a failed payment in retry.`,
    "",
    OWN_NOTE,
  ].join("\n");
  const curMonday = mondayOf(etMidnight(todayYmd));
  const update = [
    `**${num(m.members)} of ${num(ob.target.members)} members** (${dowDate(todayYmd)}).`,
    "",
    `- Last week: ${delta(m.lastWeekNet)}`,
    `- Pace, last 4 weeks: ${delta(m.pace4)} a week`,
    `- Needed now: ${num(needed)} net new a week`,
    `- Next targets: ${num(pathTarget(ob, addDays(curMonday, 6)))} by ${dowDate(addDays(curMonday, 6))}, ${num(pathTarget(ob, months.find((e) => e >= todayYmd) || ob.target.date))} by ${shortDate(months.find((e) => e >= todayYmd) || ob.target.date)}`,
    "",
    `Elite or higher: ${num(m.eliteOrHigher)}. In a trial: ${num(m.trialingOnly)}. Failed payment, in retry: ${num(m.pastDueOnly)}.`,
    "",
    ref("members", curMonday),
  ].join("\n");
  return { summary, content, update, health, needed };
}

const callsLine = (calls) =>
  calls ? `${num(calls.held)} held, ${num(calls.booked)} booked` : "not read";
const candidateLine = (c) =>
  c.count > 0
    ? `Not counted: ${num(c.count)} first payment${c.count === 1 ? "" : "s"} ($${num(c.cents / 100)}) on a payment product that is not confirmed as an agency plan.`
    : null;

export function clientsTexts(cfg, weeks, todayYmd) {
  const agency = cfg.agency;
  const { last, current, recent, sinceStart } = weeks;
  const health = clientsHealth(agency, last.paid);
  const months = monthEnds(agency.start.date, agency.target.date);
  const yearTarget = clientsPath(agency, agency.target.date);
  const recentTotal = recent.reduce((a, w) => a + w.paid, 0);
  const summary = `${num(last.paid)} new paying clients last week. Target: ${num(agency.perWeek)} a week. ${num(sinceStart)} of ${num(yearTarget)} since ${shortDate(agency.start.date)}.`.slice(0, 255);
  const notCounted = [candidateLine(last.candidates), candidateLine(current.candidates)].filter(Boolean);
  const content = [
    `## Scoreboard (${dowDate(todayYmd)})`,
    "",
    `- **Goal:** ${num(agency.perWeek)} new paying clients every week`,
    `- **Last week:** ${num(last.paid)}`,
    `- **This week so far:** ${num(current.paid)}`,
    `- **Needed pace:** ${num(agency.perWeek)} a week`,
    `- **Current pace:** ${num(recentTotal / (recent.length || 1))} a week (average of the last ${recent.length} weeks)`,
    `- **Since ${shortDate(agency.start.date)}:** ${num(sinceStart)} of ${num(clientsPath(agency, addDays(current.monday, 6)))} due by ${dowDate(addDays(current.monday, 6))}`,
    `- **Status:** ${HEALTH_WORDS[health]}`,
    ...(notCounted.length ? ["", ...notCounted] : []),
    "",
    "## Targets",
    "",
    `- **Week:** ${num(agency.perWeek)}`,
    `- **Month:** about ${num((agency.perWeek * 52) / 12)}`,
    `- **Quarter:** ${num(agency.perWeek * 13)}`,
    `- **Year:** ${num(agency.perWeek * 52)}`,
    ...months.map(
      (end) => `- **By the end of ${monthName(end)}:** ${num(clientsPath(agency, end))} since ${shortDate(agency.start.date)}`,
    ),
    "",
    "## Beside the number",
    "",
    `- Trials started last week: ${num(last.trials)}. This week so far: ${num(current.trials)}`,
    `- Onboarding calls last week: ${callsLine(last.calls)}`,
    "",
    "## How it is counted",
    "",
    "A new client counts in the week the first payment lands. A trial start or an onboarding call does not count; both are shown beside the number.",
    "",
    OWN_NOTE,
  ].join("\n");
  const update = [
    `**${num(last.paid)} new paying clients last week.** Target: ${num(agency.perWeek)} a week.`,
    "",
    `- This week so far: ${num(current.paid)}`,
    `- Last ${recent.length} weeks: ${num(recentTotal)} in total`,
    `- Trials started last week: ${num(last.trials)}`,
    `- Onboarding calls last week: ${callsLine(last.calls)}`,
    `- Since ${shortDate(agency.start.date)}: ${num(sinceStart)} of ${num(yearTarget)} by ${shortDate(agency.target.date)}`,
    ...(notCounted.length ? ["", ...notCounted] : []),
    "",
    ref("clients", current.monday),
  ].join("\n");
  return { summary, content, update, health, notCounted };
}

// ── the two steps ───────────────────────────────────────────────────────
function resolveContext(linear, cfg) {
  const d = linear.call("GoalsContext", { teamKey: cfg.linear.teamKey });
  const team = d.teams.nodes[0];
  if (!team) throw new Error(`team ${cfg.linear.teamKey} not found`);
  const stateId = (name, type) => {
    const s =
      team.states.nodes.find((x) => x.name.toLowerCase() === name.toLowerCase()) ||
      team.states.nodes.find((x) => x.type === type);
    if (!s) throw new Error(`no workflow state "${name}" on team ${team.key}`);
    return s.id;
  };
  const status = d.projectStatuses.nodes.find(
    (s) => s.name.toLowerCase() === cfg.linear.projectStatus.toLowerCase(),
  );
  return {
    viewerId: d.viewer.id,
    teamId: team.id,
    states: {
      next: stateId(cfg.linear.states.next, "unstarted"),
      current: stateId(cfg.linear.states.current, "started"),
      closed: stateId(cfg.linear.states.closed, "completed"),
    },
    projectStatusId: status?.id,
  };
}
const GOALS = (cfg) => [
  { key: "members", cfg: cfg.ob },
  { key: "clients", cfg: cfg.agency },
];
function findProjects(linear, cfg) {
  const nodes = linear.call("GoalsProjects").projects.nodes;
  const out = {};
  for (const g of GOALS(cfg)) {
    const hits = nodes.filter((p) => p.name === g.cfg.projectName);
    if (hits.length > 1) throw new Error(`more than one project named "${g.cfg.projectName}"`);
    if (hits[0]) {
      out[g.key] = hits[0];
      linear.ownProject(hits[0].id);
    }
  }
  return out;
}
const milestonePlan = (cfg) => ({
  members: monthEnds(cfg.ob.start.date, cfg.ob.target.date).map((end) => ({
    name: `${monthName(end)}: ${num(pathTarget(cfg.ob, end))} members`,
    targetDate: end,
    description: `Members at the end of ${monthName(end)} on the straight line to ${num(cfg.ob.target.members)}.`,
  })),
  clients: monthEnds(cfg.agency.start.date, cfg.agency.target.date).map((end) => ({
    name: `${monthName(end)}: ${num(clientsPath(cfg.agency, end))} paying clients`,
    targetDate: end,
    description: `New paying clients since ${shortDate(cfg.agency.start.date)} by the end of ${monthName(end)}, at ${num(cfg.agency.perWeek)} a week.`,
  })),
});

export function setup(linear, cfg, log = () => {}) {
  const ctx = resolveContext(linear, cfg);
  const projects = findProjects(linear, cfg);
  const firstText = {
    members: `Goal: ${num(cfg.ob.target.members)} members by ${shortDate(cfg.ob.target.date)}. The scoreboard is written by the first weekly run.`,
    clients: `Goal: ${num(cfg.agency.perWeek)} new paying clients every week. The scoreboard is written by the first weekly run.`,
  };
  for (const g of GOALS(cfg)) {
    if (projects[g.key]) {
      log(`project exists: ${g.cfg.projectName}`);
      continue;
    }
    const d = linear.call("GoalsProjectCreate", {
      input: {
        name: g.cfg.projectName,
        description: firstText[g.key],
        content: firstText[g.key],
        teamIds: [ctx.teamId],
        leadId: ctx.viewerId,
        startDate: g.cfg.start.date,
        targetDate: g.cfg.target.date,
        ...(ctx.projectStatusId ? { statusId: ctx.projectStatusId } : {}),
      },
    });
    if (!d) continue;
    projects[g.key] = d.projectCreate.project;
    linear.ownProject(projects[g.key].id);
    linear.note("project", projects[g.key], { name: g.cfg.projectName });
    log(`project created: ${g.cfg.projectName}`);
  }
  const plan = milestonePlan(cfg);
  const states = {};
  for (const g of GOALS(cfg)) {
    const p = projects[g.key];
    if (!p) continue;
    states[g.key] = linear.call("GoalsProjectState", { id: p.id }).project;
    const have = states[g.key].projectMilestones.nodes;
    for (const [i, ms] of plan[g.key].entries()) {
      if (have.some((x) => x.targetDate === ms.targetDate)) continue;
      const d = linear.call("GoalsMilestoneCreate", {
        input: { projectId: p.id, sortOrder: i, ...ms },
      });
      if (d) {
        linear.note("milestone", d.projectMilestoneCreate.projectMilestone, {
          name: ms.name,
          project: g.cfg.projectName,
        });
        log(`milestone created: ${ms.name}`);
      }
    }
  }
  // the yearly level: one initiative that holds both projects, when the plan has them
  let initiative = null;
  let initiativeNote = "ok";
  try {
    initiative = linear
      .call("GoalsInitiatives")
      .initiatives.nodes.find((x) => x.name === cfg.linear.initiative.name);
    if (!initiative) {
      const d = linear.call("GoalsInitiativeCreate", {
        input: {
          name: cfg.linear.initiative.name,
          description: cfg.linear.initiative.description,
          status: "Active",
          ownerId: ctx.viewerId,
          targetDate: cfg.ob.target.date,
        },
      });
      if (d) {
        initiative = d.initiativeCreate.initiative;
        linear.note("initiative", initiative, { name: cfg.linear.initiative.name });
        log(`initiative created: ${cfg.linear.initiative.name}`);
      }
    }
    for (const g of GOALS(cfg)) {
      const p = projects[g.key];
      if (!initiative || !p) continue;
      if ((states[g.key]?.initiatives?.nodes || []).some((x) => x.id === initiative.id)) continue;
      const d = linear.call("GoalsInitiativeLink", {
        input: { initiativeId: initiative.id, projectId: p.id },
      });
      if (d) {
        linear.note("initiative link", d.initiativeToProjectCreate.initiativeToProject, {
          name: `${cfg.linear.initiative.name} holds ${g.cfg.projectName}`,
        });
        log(`initiative linked: ${g.cfg.projectName}`);
      }
    }
  } catch (err) {
    initiativeNote = `not available: ${err.message}`;
    log(`initiative skipped: ${err.message}`);
  }
  return { projects, initiative, initiativeNote };
}

/** Linear may re-flow markdown it stores, so compare the words, not the markup. */
const sameText = (a, b) =>
  String(a || "").replace(/[\s*_\\-]/g, "") === String(b || "").replace(/[\s*_\\-]/g, "");
const findByRef = (issues, goal, monday) =>
  issues.find((i) => (i.description || "").includes(ref(goal, monday)));
const milestoneFor = (state, ymd) =>
  state.projectMilestones.nodes
    .filter((m) => m.targetDate >= ymd)
    .sort((a, b) => a.targetDate.localeCompare(b.targetDate))[0]?.id;

export function weekly(linear, cfg, data, ghlEvents, now, log = () => {}) {
  if (!data.user_subscriptions?.length || !data.subscription_events?.length) {
    throw new Error("refusing to post a scoreboard from an empty subscription read");
  }
  const todayYmd = etParts(now).ymd;
  const cur = mondayOf(now);
  const prev = addDays(cur, -7);
  const next = addDays(cur, 7);
  const ctx = resolveContext(linear, cfg);
  const projects = findProjects(linear, cfg);
  for (const g of GOALS(cfg)) {
    if (!projects[g.key]) throw new Error(`project "${g.cfg.projectName}" not found: run --setup first`);
  }

  // numbers
  const m = computeMembers(data.user_subscriptions, data.subscription_events, cfg.ob, now);
  const week = (monday) => computeClientsWeek(data, ghlEvents, cfg.agency, monday);
  const recent = [4, 3, 2, 1].map((k) => week(addDays(cur, -7 * k)));
  const last = recent[recent.length - 1];
  const current = week(cur);
  const sinceStart = firstPayments(
    data.subscription_events,
    cfg.agency.paidProductIds,
    etMidnight(cfg.agency.start.date),
    now,
  ).count;
  const mt = membersTexts(cfg, m, todayYmd);
  const ct = clientsTexts(cfg, { last, current, recent, sinceStart }, todayYmd);

  const plan = {
    members: {
      texts: mt,
      title: (monday) =>
        `${weekRange(monday)}: reach ${num(pathTarget(cfg.ob, addDays(monday, 6)))} members`,
      body: (monday, isCurrent) =>
        [
          `**Target:** ${num(pathTarget(cfg.ob, addDays(monday, 6)))} members by ${dowDate(addDays(monday, 6))}.`,
          isCurrent ? `Start of week: ${num(m.members)} members` : "Start of week: set on Monday",
          "",
          "A member is an account with an active paid subscription, on any plan. The number is read on the Monday after the week ends.",
          "",
          ref("members", monday),
        ].join("\n"),
      close: (issue, monday) => {
        const target = Math.round(pathTarget(cfg.ob, addDays(monday, 6)));
        const startMatch = /Start of week: ([\d,]+) members/.exec(issue.description || "");
        const start = startMatch ? Number(startMatch[1].replace(/,/g, "")) : null;
        const hit = m.members >= target;
        return {
          hit,
          title: `${hit ? "Hit" : "Missed"}: ${num(m.members)} of ${num(target)} members, week of ${shortDate(monday)}`,
          comment: [
            `**${hit ? "Hit" : "Missed"}.** ${num(m.members)} members on ${dowDate(todayYmd)}. Target: ${num(target)}.`,
            hit ? `Over by ${num(m.members - target)}.` : `Short by ${num(target - m.members)}.`,
            start === null
              ? `Net change in the week: ${delta(m.lastWeekNet)} (from payment records).`
              : `Net change in the week: ${delta(m.members - start)} (start ${num(start)}).`,
            "",
            `${ref("members", monday)} result`,
          ].join("\n"),
        };
      },
    },
    clients: {
      texts: ct,
      title: (monday) => `${weekRange(monday)}: ${num(cfg.agency.perWeek)} new paying clients`,
      body: (monday) =>
        [
          `**Target:** ${num(cfg.agency.perWeek)} new paying clients by ${dowDate(addDays(monday, 6))}.`,
          "",
          "A client counts in the week the first payment lands. Trial starts and onboarding calls are reported beside it.",
          "",
          ref("clients", monday),
        ].join("\n"),
      close: (issue, monday) => {
        const w = week(monday);
        const hit = w.paid >= cfg.agency.perWeek;
        const extra = candidateLine(w.candidates);
        return {
          hit,
          title: `${hit ? "Hit" : "Missed"}: ${num(w.paid)} of ${num(cfg.agency.perWeek)} new clients, week of ${shortDate(monday)}`,
          comment: [
            `**${hit ? "Hit" : "Missed"}.** ${num(w.paid)} new paying clients in the week of ${shortDate(monday)}. Target: ${num(cfg.agency.perWeek)}.`,
            `Trials started: ${num(w.trials)}. Onboarding calls: ${callsLine(w.calls)}.`,
            ...(extra ? [extra] : []),
            "",
            `${ref("clients", monday)} result`,
          ].join("\n"),
        };
      },
    },
  };

  const result = { week: cur, goals: {} };
  for (const g of GOALS(cfg)) {
    const p = projects[g.key];
    const spec = plan[g.key];
    const state = linear.call("GoalsProjectState", { id: p.id }).project;
    const issues = state.issues.nodes;
    const did = { closed: null, created: [], moved: null, update: "exists", scoreboard: "same" };

    // 1. close last week's issue as hit or missed
    const lastIssue = findByRef(issues, g.key, prev);
    if (lastIssue && !["completed", "canceled"].includes(lastIssue.state.type)) {
      linear.ownIssue(lastIssue.id);
      const c = spec.close(lastIssue, prev);
      const marker = `${ref(g.key, prev)} result`;
      if (!lastIssue.comments.nodes.some((x) => (x.body || "").includes(marker))) {
        linear.call("GoalsComment", { input: { issueId: lastIssue.id, body: c.comment } });
      }
      linear.call("GoalsIssueUpdate", {
        id: lastIssue.id,
        input: { title: c.title, stateId: ctx.states.closed },
      });
      did.closed = { issue: lastIssue.identifier, hit: c.hit };
      log(`${g.key}: closed ${lastIssue.identifier} as ${c.hit ? "hit" : "missed"}`);
    }

    // 2. this week's issue (open it, or move next week's card into play)
    const curIssue = findByRef(issues, g.key, cur);
    if (!curIssue) {
      const d = linear.call("GoalsIssueCreate", {
        input: {
          teamId: ctx.teamId,
          projectId: p.id,
          projectMilestoneId: milestoneFor(state, addDays(cur, 6)),
          title: spec.title(cur),
          description: spec.body(cur, true),
          dueDate: addDays(cur, 6),
          stateId: ctx.states.current,
          assigneeId: ctx.viewerId,
        },
      });
      if (d) {
        linear.note("issue", d.issueCreate.issue, {
          name: d.issueCreate.issue.title,
          identifier: d.issueCreate.issue.identifier,
          project: g.cfg.projectName,
        });
        did.created.push(d.issueCreate.issue.identifier);
      } else did.created.push("(dry run)");
    } else if (["backlog", "unstarted"].includes(curIssue.state.type)) {
      linear.ownIssue(curIssue.id);
      linear.call("GoalsIssueUpdate", {
        id: curIssue.id,
        input: { stateId: ctx.states.current, description: spec.body(cur, true) },
      });
      did.moved = curIssue.identifier;
    }

    // 3. next week's issue
    if (!findByRef(issues, g.key, next)) {
      const d = linear.call("GoalsIssueCreate", {
        input: {
          teamId: ctx.teamId,
          projectId: p.id,
          projectMilestoneId: milestoneFor(state, addDays(next, 6)),
          title: spec.title(next),
          description: spec.body(next, false),
          dueDate: addDays(next, 6),
          stateId: ctx.states.next,
          assigneeId: ctx.viewerId,
        },
      });
      if (d) {
        linear.note("issue", d.issueCreate.issue, {
          name: d.issueCreate.issue.title,
          identifier: d.issueCreate.issue.identifier,
          project: g.cfg.projectName,
        });
        did.created.push(d.issueCreate.issue.identifier);
      } else did.created.push("(dry run)");
    }

    // 4. the scoreboard at the top of the project
    if (!sameText(state.description, spec.texts.summary) || !sameText(state.content, spec.texts.content)) {
      linear.call("GoalsProjectScoreboard", {
        id: p.id,
        input: { description: spec.texts.summary, content: spec.texts.content },
      });
      did.scoreboard = "written";
    }

    // 5. one project update per week, with the health status
    if (!state.projectUpdates.nodes.some((u) => (u.body || "").includes(ref(g.key, cur)))) {
      const d = linear.call("GoalsUpdateCreate", {
        input: { projectId: p.id, body: spec.texts.update, health: spec.texts.health },
      });
      if (d) {
        linear.note("project update", d.projectUpdateCreate.projectUpdate, {
          name: `${g.cfg.projectName}, week of ${shortDate(cur)}, ${spec.texts.health}`,
        });
      }
      did.update = "posted";
    }
    result.goals[g.key] = { url: p.url, health: spec.texts.health, ...did };
  }

  // the text for Telegram: 6 lines or fewer, counts only
  const lines = [
    `Goals, week of ${shortDate(cur)}.`,
    `${cfg.ob.label}: ${num(m.members)} of ${num(cfg.ob.target.members)} members. Last week: ${delta(m.lastWeekNet)}. Needed: ${num(mt.needed)} a week. ${HEALTH_WORDS[mt.health]}.`,
    `${cfg.agency.label}: ${num(last.paid)} new paying clients last week, target ${num(cfg.agency.perWeek)}. Trials: ${num(last.trials)}. Onboarding calls: ${callsLine(last.calls)}. ${HEALTH_WORDS[ct.health]}.`,
    ...(ct.notCounted.length ? [ct.notCounted[ct.notCounted.length - 1]] : []),
    `Linear: ${projects.members.url}`,
    `${projects.clients.url}`,
  ];
  result.numbers = {
    members: { ...m, health: mt.health, needed: mt.needed },
    clients: { last, current, recent, sinceStart, health: ct.health },
  };
  result.text = lines.join("\n");
  return result;
}

// ── command line ────────────────────────────────────────────────────────
function arg(name, fallback = null) {
  const i = process.argv.indexOf(`--${name}`);
  return i === -1 ? fallback : process.argv[i + 1];
}
const flag = (name) => process.argv.includes(`--${name}`);

async function main() {
  const scriptDir = path.dirname(fileURLToPath(import.meta.url));
  const configPath = expandHome(arg("config", "~/.config/goals/config.json"));
  if (!fs.existsSync(configPath)) {
    console.error(`goals-update: no config at ${configPath}`);
    return 2;
  }
  const cfg = JSON.parse(fs.readFileSync(configPath, "utf8"));
  const now = arg("now") ? new Date(arg("now")) : new Date();
  if (Number.isNaN(now.getTime())) {
    console.error("goals-update: --now must be an ISO date");
    return 2;
  }
  const created = [];
  const linear = makeLinear(
    linearShTransport(expandHome(arg("linear-cmd", path.join(scriptDir, "linear.sh")))),
    { dryRun: flag("dry-run"), created },
  );
  const log = (line) => console.error(`goals-update: ${line}`);
  const saveCreated = () => {
    const file = arg("created-log");
    if (!file || created.length === 0) return;
    const before = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : [];
    fs.writeFileSync(file, `${JSON.stringify([...before, ...created], null, 2)}\n`);
  };
  try {
    if (flag("setup")) {
      const r = setup(linear, cfg, log);
      console.log(
        [
          ...Object.values(r.projects).map((p) => `${p.name}: ${p.url}`),
          `Initiative: ${r.initiative ? r.initiative.url : r.initiativeNote}`,
          `Created in this run: ${created.length}`,
        ].join("\n"),
      );
      return 0;
    }
    const data = arg("data-fixture")
      ? JSON.parse(fs.readFileSync(arg("data-fixture"), "utf8"))
      : await fetchData(cfg);
    const ghl = arg("ghl-events")
      ? ghlEventsFrom(JSON.parse(fs.readFileSync(arg("ghl-events"), "utf8")))
      : null;
    const r = weekly(linear, cfg, data, ghl, now, log);
    for (const [key, g] of Object.entries(r.goals)) {
      log(
        `${key}: closed ${g.closed ? `${g.closed.issue} ${g.closed.hit ? "hit" : "missed"}` : "none"}, created ${g.created.join(" ") || "none"}, update ${g.update}, scoreboard ${g.scoreboard}`,
      );
    }
    console.log(flag("json") ? JSON.stringify(r.numbers, null, 2) : r.text);
    return 0;
  } catch (err) {
    console.error(`goals-update: ${err.message}`);
    return 1;
  } finally {
    saveCreated();
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) {
  process.exitCode = await main();
}
