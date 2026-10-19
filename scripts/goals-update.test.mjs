#!/usr/bin/env node
/**
 * goals-update.test.mjs: goals-update.mjs against a fake Linear and a fake
 * data source. No network, no real workspace, no real database.
 *
 *   node ~/.claude/scripts/goals-update.test.mjs     prints "N passed, 0 failed"
 */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { FakeLinear, freshState } from "./goals-fake-linear.mjs";
import {
  addDays,
  clientsHealth,
  clientsPath,
  computeClientsWeek,
  computeMembers,
  delta,
  etMidnight,
  ghlEventsFrom,
  makeLinear,
  membersHealth,
  mondayOf,
  monthEnds,
  pathTarget,
  readOnlyFetch,
  setup,
  weekly,
} from "./goals-update.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const results = [];
function test(name, fn) {
  try {
    fn();
    results.push({ name, ok: true });
  } catch (err) {
    results.push({ name, ok: false, err });
  }
}

// ── fixtures ────────────────────────────────────────────────────────────
const cfg = {
  linear: {
    teamKey: "TST",
    initiative: { name: "Test goals", description: "Both goals." },
    states: { next: "Planned", current: "Scheduled", closed: "Published" },
    projectStatus: "In Progress",
  },
  data: { supabaseRef: "fakeref", envFile: "/nonexistent/.env" },
  ob: {
    label: "Product",
    projectName: "Product: 1,000 members by Dec 31",
    start: { date: "2026-10-05", members: 13 },
    target: { date: "2026-12-31", members: 1000 },
    eliteProductIds: ["prod_elite"],
    ledgerStart: "2026-04-15T17:10:00Z",
  },
  agency: {
    label: "Agency",
    projectName: "Agency: 10 new clients a week",
    perWeek: 10,
    start: { date: "2026-10-05" },
    target: { date: "2026-12-31" },
    paidProductIds: ["prod_agency"],
    candidateProductIds: ["prod_maybe"],
    agencyUserId: "agency-user",
    trialCreatedVia: "api",
    internalEmails: ["owner@internal.test"],
    internalDomains: ["internal.test"],
    onboardingCalendarId: "cal-1",
    adminContactIds: ["admin-contact"],
  },
};
const realNumbers = {
  start: { date: "2026-10-05", members: 158 },
  target: { date: "2026-12-31", members: 1000 },
};

function makeData({ extraActive = 0, agencyPaidAt = [] } = {}) {
  const subs = [];
  const events = [];
  const paid = (sid, at, product, cents = 9900) =>
    events.push({
      event_type: "invoice_paid",
      occurred_at: at,
      product_id: product,
      metadata: { subscription_id: sid, amount_paid: cents, amount_due: cents },
    });
  const ended = (sid, at, product) =>
    events.push({
      event_type: "subscription_canceled",
      occurred_at: at,
      product_id: product,
      metadata: { subscription_id: sid },
    });
  const sub = (user, sid, status, product, created, more = {}) =>
    subs.push({
      user_id: user,
      stripe_subscription_id: sid,
      status,
      product_id: product,
      price_id: `price_${product || "x"}`,
      created_at: created,
      canceled_at: null,
      updated_at: created,
      ...more,
    });
  for (let i = 1; i <= 10 + extraActive; i += 1) {
    sub(`u${i}`, `sub_e${i}`, "active", "prod_elite", "2026-06-01T12:00:00Z");
    paid(`sub_e${i}`, "2026-06-01T12:00:05Z", "prod_elite");
  }
  // two members on another product; one row has no product id, only its price
  sub("o1", "sub_o1", "active", "prod_other", "2026-06-02T12:00:00Z", { price_id: "price_other" });
  sub("o2", "sub_o2", "active", null, "2026-06-02T12:00:00Z", { price_id: "price_other" });
  paid("sub_o1", "2026-06-02T12:00:05Z", "prod_other", 4700);
  paid("sub_o2", "2026-06-02T12:00:05Z", "prod_other", 4700);
  // one trial that never paid, one failed payment in retry
  sub("t1", "sub_t1", "trialing", "prod_elite", "2026-10-03T12:00:00Z");
  sub("p1", "sub_p1", "past_due", "prod_elite", "2026-06-01T12:00:00Z");
  paid("sub_p1", "2026-06-01T12:00:05Z", "prod_elite");
  // four members who left, and one who joined in the week of Sep 28
  for (const [n, at] of [
    ["c1", "2026-09-30T15:00:00Z"],
    ["c2", "2026-10-01T15:00:00Z"],
    ["c3", "2026-09-22T15:00:00Z"],
    ["c4", "2026-08-12T15:00:00Z"],
  ]) {
    sub(n, `sub_${n}`, "canceled", "prod_elite", "2026-06-01T12:00:00Z", { canceled_at: at });
    paid(`sub_${n}`, "2026-06-01T12:00:05Z", "prod_elite");
    ended(`sub_${n}`, at, "prod_elite");
  }
  sub("n1", "sub_n1", "active", "prod_elite", "2026-10-01T12:00:00Z");
  paid("sub_n1", "2026-10-01T12:00:05Z", "prod_elite");
  // a checkout that never completed
  sub("x1", "sub_x1", "incomplete_expired", "prod_elite", "2026-09-29T12:00:00Z");

  // agency: one client paid in the week of Sep 28 and renews later, one pays Oct 6
  paid("sub_a1", "2026-09-29T14:00:00Z", "prod_agency", 50000);
  paid("sub_a1", "2026-10-29T14:00:00Z", "prod_agency", 50000);
  paid("sub_a2", "2026-10-06T14:00:00Z", "prod_agency", 50000);
  agencyPaidAt.forEach((at, i) => paid(`sub_extra${i}`, at, "prod_agency", 50000));
  // a first payment on a product nobody confirmed as an agency plan
  paid("sub_m1", "2026-10-05T12:03:59Z", "prod_maybe", 50000);
  // a zero amount invoice is not a payment
  paid("sub_a3", "2026-09-30T14:00:00Z", "prod_agency", 0);

  const onboarding_submissions = [
    { id: "s1", created_at: "2026-10-02T02:01:17Z", created_via: "api", client_email: "jane.doe@customer.test" },
    { id: "s2", created_at: "2026-10-01T21:15:10Z", created_via: "api", client_email: "owner@internal.test" },
    { id: "s3", created_at: "2026-10-01T10:00:00Z", created_via: null, client_email: "paul@customer.test" },
    { id: "s4", created_at: "2026-10-05T11:14:00Z", created_via: "api", client_email: "sam@customer.test" },
  ];
  return { user_subscriptions: subs, subscription_events: events, onboarding_submissions };
}
const ghl = [
  { id: "e1", calendarId: "cal-1", contactId: "admin-contact", appointmentStatus: "showed", startTime: "2026-10-01T09:00:00-04:00" },
  { id: "e2", calendarId: "cal-1", contactId: "c-1", appointmentStatus: "showed", startTime: "2026-10-01T10:00:00-04:00" },
  { id: "e3", calendarId: "cal-1", contactId: "c-2", appointmentStatus: "confirmed", startTime: "2026-10-02T10:00:00-04:00" },
  { id: "e4", calendarId: "cal-1", contactId: "c-3", appointmentStatus: "cancelled", startTime: "2026-10-02T11:00:00-04:00" },
  { id: "e5", calendarId: "other", contactId: "c-4", appointmentStatus: "showed", startTime: "2026-10-02T12:00:00-04:00" },
  { id: "e6", calendarId: "cal-1", contactId: "c-5", appointmentStatus: "showed", startTime: "2026-10-02T13:00:00-04:00", deleted: true },
];
const MON1 = new Date("2026-10-05T13:10:00Z");
const MON2 = new Date("2026-10-12T13:10:00Z");
const count = (fake, kind) => fake.state.calls.filter((c) => c.kind === kind).length;
function world(data = makeData(), stateOverrides = {}) {
  const fake = new FakeLinear(freshState(stateOverrides));
  const run = (now, d = data, opts = {}) => {
    const linear = makeLinear(fake.gql, opts);
    const out = weekly(linear, cfg, d, opts.ghl === undefined ? ghl : opts.ghl, now);
    return { out, linear };
  };
  const doSetup = (opts = {}) => {
    const linear = makeLinear(fake.gql, opts);
    return { out: setup(linear, cfg), linear };
  };
  return { fake, run, doSetup };
}

// ── calendar and targets ────────────────────────────────────────────────
test("weeks run Monday to Sunday in US Eastern", () => {
  assert.equal(mondayOf(MON1), "2026-10-05");
  assert.equal(mondayOf(new Date("2026-10-05T03:00:00Z")), "2026-09-28"); // Sunday 23:00 Eastern
  assert.equal(mondayOf(new Date("2026-10-11T23:00:00Z")), "2026-10-05");
  assert.equal(addDays("2026-10-26", 6), "2026-11-01");
});
test("Eastern midnight moves with daylight saving (Nov 1, 2026)", () => {
  assert.equal(etMidnight("2026-10-26").toISOString(), "2026-10-26T04:00:00.000Z");
  assert.equal(etMidnight("2026-11-02").toISOString(), "2026-11-02T05:00:00.000Z");
  assert.equal((etMidnight("2026-11-02") - etMidnight("2026-10-26")) / 3_600_000, 169);
});
test("the straight line: 158 to 1,000 gives 225, 292, 416, 703, 1,000", () => {
  const r = (ymd) => Math.round(pathTarget(realNumbers, ymd));
  assert.deepEqual(
    ["2026-10-11", "2026-10-18", "2026-10-31", "2026-11-30", "2026-12-31", "2027-02-01"].map(r),
    [225, 292, 416, 703, 1000, 1000],
  );
  assert.equal(Math.round(pathTarget(realNumbers, "2026-10-05", { endOfDay: false })), 158);
  assert.deepEqual(monthEnds("2026-10-05", "2026-12-31"), ["2026-10-31", "2026-11-30", "2026-12-31"]);
});
test("10 a week gives 39, 81 and 126 by the month ends", () => {
  const r = (ymd) => Math.round(clientsPath(cfg.agency, ymd));
  assert.deepEqual(["2026-10-31", "2026-11-30", "2026-12-31"].map(r), [39, 81, 126]);
});
test("delta words carry no minus sign", () => {
  assert.equal(delta(-8), "down 8");
  assert.equal(delta(3.2), "up 3");
  assert.equal(delta(-0.4), "no change");
});

// ── numbers ─────────────────────────────────────────────────────────────
test("members: the live count and the weekly history", () => {
  const data = makeData();
  const m = computeMembers(data.user_subscriptions, data.subscription_events, cfg.ob, MON1);
  assert.equal(m.members, 13); // 10 + 2 other product + 1 new
  assert.equal(m.eliteOrHigher, 11); // the price only row resolves to the other product
  assert.equal(m.trialingOnly, 1);
  assert.equal(m.pastDueOnly, 1);
  assert.equal(m.boundaries.length, 9);
  assert.equal(m.boundaries[8].monday, "2026-10-05");
  assert.equal(m.boundaries[8].count, 14); // the retry member still counts in the history
  assert.equal(m.lastWeekNet, -1); // week of Sep 28: 1 joined, 2 left
  assert.deepEqual(m.weekly.map((w) => w.net), [-1, 0, 0, 0, 0, 0, -1, -1]);
  assert.equal(m.pace4, -0.5);
});
test("members health follows the pace against the needed pace", () => {
  // day one: on the plan line by definition, but losing members is not on track
  assert.equal(membersHealth(realNumbers, 158, -4.25, "2026-10-05"), "offTrack");
  assert.equal(membersHealth(realNumbers, 160, -4, "2026-10-12"), "offTrack");
  assert.equal(membersHealth(realNumbers, 200, 60, "2026-10-12"), "atRisk"); // needs 69.1, 60 is over 70%
  assert.equal(membersHealth(realNumbers, 200, 70, "2026-10-12"), "onTrack");
  assert.equal(membersHealth(realNumbers, 300, 5, "2026-10-12"), "offTrack"); // above the line, pace far short
  assert.equal(membersHealth(realNumbers, 1000, 0, "2026-12-01"), "onTrack");
  assert.equal(membersHealth(realNumbers, 900, 0, "2027-01-04"), "offTrack");
});
test("clients: a week counts first payments only, with trials and calls beside it", () => {
  const data = makeData();
  const w = computeClientsWeek(data, ghl, cfg.agency, "2026-09-28");
  assert.equal(w.paid, 1); // sub_a1; its renewal and the zero invoice do not count
  assert.equal(w.trials, 1); // the internal one and the non api one are left out
  assert.deepEqual(w.calls, { booked: 2, held: 1 }); // admin, cancelled, deleted, other calendar left out
  const cur = computeClientsWeek(data, null, cfg.agency, "2026-10-05");
  assert.equal(cur.paid, 1);
  assert.deepEqual(cur.candidates, { count: 1, cents: 50000 });
  assert.equal(cur.trials, 1);
  assert.equal(cur.calls, null);
  assert.equal(computeClientsWeek(data, null, { ...cfg.agency, paidProductIds: [] }, "2026-09-28").paid, 0);
  assert.equal(clientsHealth(cfg.agency, 10), "onTrack");
  assert.equal(clientsHealth(cfg.agency, 7), "atRisk");
  assert.equal(clientsHealth(cfg.agency, 6), "offTrack");
});
test("calendar events file: the shapes the MCP returns", () => {
  assert.equal(ghlEventsFrom({ events: ghl }).length, 6);
  assert.equal(ghlEventsFrom({ data: { events: ghl } }).length, 6);
  assert.equal(ghlEventsFrom(ghl).length, 6);
  assert.throws(() => ghlEventsFrom({ nothing: 1 }), /no events array/);
});

// ── setup ───────────────────────────────────────────────────────────────
test("setup builds 2 projects, 6 milestones and the initiative, once", () => {
  const { fake, doSetup } = world();
  const first = doSetup();
  assert.equal(fake.state.projects.length, 2);
  assert.deepEqual(fake.state.projects.map((p) => p.targetDate), ["2026-12-31", "2026-12-31"]);
  assert.deepEqual(fake.state.projects.map((p) => p.teamIds), [["team-1"], ["team-1"]]);
  assert.equal(fake.state.milestones.length, 6);
  assert.deepEqual(
    fake.state.milestones.map((m) => m.targetDate),
    ["2026-10-31", "2026-11-30", "2026-12-31", "2026-10-31", "2026-11-30", "2026-12-31"],
  );
  assert.match(fake.state.milestones[5].name, /^December: 126 paying clients$/);
  assert.equal(fake.state.initiatives.length, 1);
  assert.equal(fake.state.links.length, 2);
  assert.equal(first.linear.created.length, 11);
  const before = count(fake, "mutation");
  const second = doSetup();
  assert.equal(count(fake, "mutation"), before);
  assert.equal(second.linear.created.length, 0);
});
test("setup still builds the projects when the plan has no initiatives", () => {
  const { fake, doSetup } = world(makeData(), { initiativesAllowed: false });
  const r = doSetup();
  assert.equal(fake.state.projects.length, 2);
  assert.equal(fake.state.milestones.length, 6);
  assert.equal(fake.state.initiatives.length, 0);
  assert.match(r.out.initiativeNote, /^not available/);
});

// ── the weekly run ──────────────────────────────────────────────────────
test("first run: 2 issues and 1 update per project, nothing to close", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  const { out } = run(MON1);
  assert.equal(fake.state.issues.length, 4);
  const byProject = (p) => fake.state.issues.filter((i) => i.projectId === p.id);
  for (const p of fake.state.projects) {
    const [cur, next] = byProject(p);
    assert.equal(cur.dueDate, "2026-10-11");
    assert.equal(cur.stateId, "st-scheduled");
    assert.equal(next.dueDate, "2026-10-18");
    assert.equal(next.stateId, "st-planned");
    assert.equal(cur.assigneeId, "user-1");
    assert.ok(fake.state.milestones.some((m) => m.id === cur.projectMilestoneId && m.targetDate === "2026-10-31"));
    assert.match(p.content, /^## Scoreboard \(Mon Oct 5\)/);
    assert.match(p.content, /\*\*Goal:\*\*/);
  }
  assert.match(fake.state.issues[0].title, /^Oct 5 to 11: reach 92 members$/);
  assert.match(fake.state.issues[0].description, /Start of week: 13 members/);
  assert.match(fake.state.issues[1].description, /Start of week: set on Monday/);
  assert.match(fake.state.issues[2].title, /^Oct 5 to 11: 10 new paying clients$/);
  assert.equal(fake.state.updates.length, 2);
  assert.deepEqual(fake.state.updates.map((u) => u.health), ["offTrack", "offTrack"]);
  assert.match(fake.state.updates[0].body, /Goal ref: members wk-2026-10-05$/);
  assert.match(fake.state.updates[1].body, /Goal ref: clients wk-2026-10-05$/);
  assert.equal(fake.state.comments.length, 0);
  assert.equal(out.goals.members.closed, null);
  assert.equal(out.goals.clients.update, "posted");
});
test("the text for Telegram: 6 lines or fewer, counts only, no dashes", () => {
  const { run, doSetup } = world();
  doSetup();
  const { out } = run(MON1);
  const lines = out.text.split("\n");
  assert.ok(lines.length <= 6, `${lines.length} lines`);
  assert.equal(lines[0], "Goals, week of Oct 5.");
  assert.match(lines[1], /^Product: 13 of 1,000 members\. Last week: down 1\. Needed: 79 a week\./);
  assert.match(lines[2], /^Agency: 1 new paying clients last week, target 10\. Trials: 1\. Onboarding calls: 1 held, 2 booked\. Off track\.$/);
  assert.match(lines[3], /^Not counted: 1 first payment \(\$500\)/);
  assert.match(lines[4], /^Linear: https:\/\/fake\.linear\/project\//);
  const dashes = new RegExp(`[${String.fromCharCode(0x2013, 0x2014)}]`);
  assert.doesNotMatch(out.text, dashes);
  assert.match(String.fromCharCode(0x2014), dashes);
  assert.doesNotMatch(out.text, /@/);
});
test("a second run in the same week creates nothing", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  const snapshot = JSON.stringify({ ...fake.state, calls: null });
  const before = count(fake, "mutation");
  const { out, linear } = run(MON1);
  assert.equal(count(fake, "mutation"), before);
  assert.deepEqual(linear.writes, []);
  assert.equal(JSON.stringify({ ...fake.state, calls: null }), snapshot);
  assert.equal(out.goals.members.update, "exists");
  assert.equal(out.goals.members.scoreboard, "same");
  assert.deepEqual(out.goals.clients.created, []);
});
test("a run later in the same week refreshes the scoreboard and nothing else", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  const { linear } = run(new Date("2026-10-07T16:00:00Z"));
  assert.deepEqual(linear.writes, ["GoalsProjectScoreboard", "GoalsProjectScoreboard"]);
  assert.equal(fake.state.issues.length, 4);
  assert.equal(fake.state.updates.length, 2);
  assert.equal(fake.state.comments.length, 0);
  assert.match(fake.state.projects[0].content, /^## Scoreboard \(Wed Oct 7\)/);
});
test("next Monday: last week closes as missed with the real number, a new week opens", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  const later = makeData({ extraActive: 2 }); // 15 members on Oct 12
  const { out } = run(MON2, later);
  const [mCur, mNext, cCur, cNext, ...made] = fake.state.issues;
  assert.equal(mCur.title, "Missed: 15 of 92 members, week of Oct 5");
  assert.equal(mCur.stateId, "st-published");
  assert.equal(cCur.title, "Missed: 1 of 10 new clients, week of Oct 5");
  assert.equal(cCur.stateId, "st-published");
  assert.equal(fake.state.comments.length, 2);
  const mComment = fake.state.comments.find((c) => c.issueId === mCur.id).body;
  assert.match(mComment, /^\*\*Missed\.\*\* 15 members on Mon Oct 12\. Target: 92\./);
  assert.match(mComment, /Short by 77\./);
  assert.match(mComment, /Net change in the week: up 2 \(start 13\)\./);
  const cComment = fake.state.comments.find((c) => c.issueId === cCur.id).body;
  assert.match(cComment, /1 new paying clients in the week of Oct 5\. Target: 10\./);
  assert.match(cComment, /Not counted: 1 first payment/);
  // the card made a week ahead moves into play and gets its start number
  assert.equal(mNext.stateId, "st-scheduled");
  assert.match(mNext.description, /Start of week: 15 members/);
  assert.equal(cNext.stateId, "st-scheduled");
  // one new issue per project for the week of Oct 19
  assert.equal(made.length, 2);
  assert.deepEqual(made.map((i) => i.dueDate), ["2026-10-25", "2026-10-25"]);
  assert.deepEqual(made.map((i) => i.stateId), ["st-planned", "st-planned"]);
  assert.equal(fake.state.updates.length, 4);
  assert.deepEqual(out.goals.members.closed.hit, false);
  // and again the same day: nothing new
  const before = count(fake, "mutation");
  const again = run(new Date("2026-10-12T20:00:00Z"), later);
  assert.equal(count(fake, "mutation"), before);
  assert.deepEqual(again.linear.writes, []);
  assert.equal(fake.state.comments.length, 2);
  assert.equal(fake.state.updates.length, 4);
  assert.equal(fake.state.issues.length, 6);
});
test("a week with 10 first payments closes as hit and reads on track", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  const paidAt = Array.from({ length: 9 }, (_, i) => `2026-10-0${(i % 4) + 6}T15:00:00Z`);
  const { out } = run(MON2, makeData({ agencyPaidAt: paidAt })); // sub_a2 + 9 = 10
  const closed = fake.state.issues.find((i) => i.title.startsWith("Hit: 10 of 10 new clients"));
  assert.ok(closed, "the clients week closed as hit");
  assert.equal(out.goals.clients.health, "onTrack");
  assert.equal(fake.state.updates.at(-1).health, "onTrack");
});
test("a crash after the comment does not post a second comment", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  const first = fake.state.issues[0];
  fake.state.comments.push({ id: "c-old", issueId: first.id, body: "x\n\nGoal ref: members wk-2026-10-05 result" });
  run(MON2);
  assert.equal(fake.state.comments.filter((c) => c.issueId === first.id).length, 1);
  assert.equal(first.stateId, "st-published");
});

// ── guards ──────────────────────────────────────────────────────────────
test("only counts reach Linear: no email, name or phone from the data", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  run(MON1);
  run(MON2, makeData({ extraActive: 1 }));
  const sent = JSON.stringify({ ...fake.state, calls: null });
  for (const needle of ["@", "customer.test", "internal.test", "jane", "paul", "sam@", "admin-contact", "sub_", "u1\""]) {
    assert.ok(!sent.includes(needle), `found ${needle} in what was sent to Linear`);
  }
});
test("the client refuses operations and objects it does not own", () => {
  const fake = new FakeLinear();
  const linear = makeLinear(fake.gql);
  assert.throws(() => linear.call("issueDelete", { id: "x" }), /not allowed/);
  assert.throws(() => linear.call("GoalsIssueUpdate", { id: "foreign", input: {} }), /does not own/);
  assert.throws(() => linear.call("GoalsProjectScoreboard", { id: "foreign", input: {} }), /does not own/);
  assert.throws(() => linear.call("GoalsComment", { input: { issueId: "foreign", body: "x" } }), /does not own/);
  assert.equal(count(fake, "mutation"), 0);
});
test("a project with the same name twice stops the run", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  fake.state.projects.push({ ...fake.state.projects[0], id: "dup" });
  assert.throws(() => run(MON1), /more than one project named/);
  assert.equal(fake.state.issues.length, 0);
});
test("dry run reads and computes, and writes nothing", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  const before = count(fake, "mutation");
  const { out, linear } = run(MON1, makeData(), { dryRun: true });
  assert.equal(count(fake, "mutation"), before);
  assert.ok(linear.writes.length >= 6);
  assert.equal(fake.state.issues.length, 0);
  assert.match(out.text, /^Goals, week of Oct 5\./);
});
test("an empty read posts nothing", () => {
  const { fake, run, doSetup } = world();
  doSetup();
  const before = count(fake, "mutation");
  assert.throws(() => run(MON1, { user_subscriptions: [], subscription_events: [], onboarding_submissions: [] }), /empty subscription read/);
  assert.throws(() => run(MON1, { ...makeData(), subscription_events: [] }), /empty subscription read/);
  assert.equal(count(fake, "mutation"), before);
});
test("the weekly run needs the projects from setup", () => {
  const { run } = world();
  assert.throws(() => run(MON1), /run --setup first/);
});
test("the data source can only GET, and only from its own host", () => {
  const seen = [];
  const f = readOnlyFetch("https://fakeref.supabase.co", (url, init) => {
    seen.push([String(url), init.method || "GET"]);
    return "ok";
  });
  assert.equal(f("https://fakeref.supabase.co/rest/v1/t?select=id", { method: "GET" }), "ok");
  for (const method of ["POST", "PATCH", "PUT", "DELETE"]) {
    assert.throws(() => f("https://fakeref.supabase.co/rest/v1/t", { method }), /refused a/);
  }
  assert.throws(() => f("https://api.linear.app/graphql", { method: "GET" }), /another host/);
  assert.equal(seen.length, 1);
});

// ── the command, end to end, with the fake standing in for linear.sh ────
test("command line: setup, a run, and a second run that creates nothing", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "goals-test-"));
  try {
    const cfgFile = path.join(dir, "config.json");
    const dataFile = path.join(dir, "data.json");
    const ghlFile = path.join(dir, "ghl.json");
    const stateFile = path.join(dir, "linear-state.json");
    const createdFile = path.join(dir, "created.json");
    fs.writeFileSync(cfgFile, JSON.stringify(cfg));
    fs.writeFileSync(dataFile, JSON.stringify(makeData()));
    fs.writeFileSync(ghlFile, JSON.stringify({ events: ghl }));
    const fakeCmd = path.join(here, "goals-fake-linear.mjs");
    const base = [
      path.join(here, "goals-update.mjs"),
      "--config", cfgFile,
      "--linear-cmd", fakeCmd,
      "--created-log", createdFile,
      "--now", MON1.toISOString(),
    ];
    const env = { ...process.env, GOALS_FAKE_LINEAR_STATE: stateFile };
    const go = (extra) => spawnSync(process.execPath, [...base, ...extra], { encoding: "utf8", env });
    const s = go(["--setup"]);
    assert.equal(s.status, 0, s.stderr);
    assert.match(s.stdout, /Created in this run: 11/);
    const r1 = go(["--data-fixture", dataFile, "--ghl-events", ghlFile]);
    assert.equal(r1.status, 0, r1.stderr);
    assert.ok(r1.stdout.trim().split("\n").length <= 6);
    assert.match(r1.stdout, /^Goals, week of Oct 5\./);
    const after1 = JSON.parse(fs.readFileSync(stateFile, "utf8"));
    assert.equal(after1.issues.length, 4);
    assert.equal(after1.updates.length, 2);
    const created1 = JSON.parse(fs.readFileSync(createdFile, "utf8"));
    assert.equal(created1.length, 11 + 4 + 2);
    assert.ok(created1.every((c) => c.id && c.type));
    const r2 = go(["--data-fixture", dataFile, "--ghl-events", ghlFile]);
    assert.equal(r2.status, 0, r2.stderr);
    assert.equal(r2.stdout, r1.stdout);
    const after2 = JSON.parse(fs.readFileSync(stateFile, "utf8"));
    assert.equal(after2.issues.length, 4);
    assert.equal(after2.updates.length, 2);
    assert.equal(after2.comments.length, 0);
    assert.equal(
      after2.calls.filter((c) => c.kind === "mutation").length,
      after1.calls.filter((c) => c.kind === "mutation").length,
    );
    assert.equal(JSON.parse(fs.readFileSync(createdFile, "utf8")).length, created1.length);
    // a failing Linear command: exit 1 and no text on stdout
    const bad = spawnSync(
      process.execPath,
      [path.join(here, "goals-update.mjs"), "--config", cfgFile, "--linear-cmd", "/usr/bin/false", "--data-fixture", dataFile, "--now", MON1.toISOString()],
      { encoding: "utf8", env },
    );
    assert.equal(bad.status, 1);
    assert.equal(bad.stdout, "");
    const noCfg = spawnSync(process.execPath, [path.join(here, "goals-update.mjs"), "--config", path.join(dir, "missing.json")], { encoding: "utf8", env });
    assert.equal(noCfg.status, 2);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

const failed = results.filter((r) => !r.ok);
for (const r of failed) {
  console.log(`FAIL ${r.name}\n  ${String(r.err?.message || r.err).split("\n").join("\n  ")}`);
}
console.log(`${results.length - failed.length} passed, ${failed.length} failed`);
process.exit(failed.length ? 1 : 0);
