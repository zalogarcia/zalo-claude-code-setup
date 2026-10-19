#!/usr/bin/env node
/**
 * goals-fake-linear.mjs: an in-memory Linear for goals-update.test.mjs.
 *
 * It answers the named operations goals-update.mjs sends (GoalsContext,
 * GoalsProjects, GoalsProjectState and the mutations) and keeps every object in
 * one plain state object, so a test can count what a run created.
 *
 * As a module: new FakeLinear(state).gql(query, variables).
 * As a command (a stand-in for linear.sh): goals-fake-linear.mjs gql <query-file>
 * [variables-file], with the state kept in the JSON file named by
 * GOALS_FAKE_LINEAR_STATE. Exit 1 with a message on stderr for an unknown
 * operation, the way linear.sh reports a GraphQL error.
 */
import fs from "node:fs";
import { pathToFileURL } from "node:url";

export function freshState(overrides = {}) {
  return {
    seq: 0,
    initiativesAllowed: true,
    viewer: { id: "user-1" },
    teams: [
      {
        id: "team-1",
        key: "TST",
        states: [
          { id: "st-idea", name: "Idea", type: "backlog" },
          { id: "st-planned", name: "Planned", type: "unstarted" },
          { id: "st-scheduled", name: "Scheduled", type: "started" },
          { id: "st-published", name: "Published", type: "completed" },
          { id: "st-canceled", name: "Canceled", type: "canceled" },
        ],
      },
    ],
    projectStatuses: [
      { id: "ps-progress", name: "In Progress", type: "started" },
      { id: "ps-done", name: "Completed", type: "completed" },
    ],
    initiatives: [],
    links: [],
    projects: [],
    milestones: [],
    issues: [],
    comments: [],
    updates: [],
    calls: [],
    ...overrides,
  };
}

export class FakeLinear {
  constructor(state = freshState()) {
    this.state = state;
    this.gql = this.gql.bind(this);
  }

  id(prefix) {
    this.state.seq += 1;
    return `${prefix}-${this.state.seq}`;
  }

  gql(query, variables = {}) {
    const s = this.state;
    const m = /^\s*(query|mutation)\s+(\w+)/.exec(query);
    if (!m) throw new Error("fake Linear: unnamed operation");
    const [, kind, name] = m;
    s.calls.push({ kind, name });
    const v = variables;
    switch (name) {
      case "GoalsContext":
        return {
          data: {
            viewer: s.viewer,
            teams: {
              nodes: s.teams
                .filter((t) => t.key === v.teamKey)
                .map((t) => ({ id: t.id, key: t.key, states: { nodes: t.states } })),
            },
            projectStatuses: { nodes: s.projectStatuses },
          },
        };
      case "GoalsInitiatives":
        if (!s.initiativesAllowed) throw new Error("fake Linear: initiatives are not on this plan");
        return { data: { initiatives: { nodes: s.initiatives } } };
      case "GoalsProjects":
        return {
          data: {
            projects: {
              nodes: s.projects.map((p) => ({ id: p.id, name: p.name, url: p.url, slugId: p.slugId })),
            },
          },
        };
      case "GoalsProjectState": {
        const p = s.projects.find((x) => x.id === v.id);
        if (!p) throw new Error("fake Linear: project not found");
        const stateOf = (id) => s.teams.flatMap((t) => t.states).find((st) => st.id === id);
        return {
          data: {
            project: {
              id: p.id,
              name: p.name,
              url: p.url,
              description: p.description,
              content: p.content,
              targetDate: p.targetDate,
              initiatives: {
                nodes: s.links
                  .filter((l) => l.projectId === p.id)
                  .map((l) => s.initiatives.find((i) => i.id === l.initiativeId)),
              },
              projectMilestones: {
                nodes: s.milestones
                  .filter((x) => x.projectId === p.id)
                  .map((x) => ({ id: x.id, name: x.name, targetDate: x.targetDate })),
              },
              issues: {
                nodes: s.issues
                  .filter((i) => i.projectId === p.id)
                  .map((i) => ({
                    id: i.id,
                    identifier: i.identifier,
                    title: i.title,
                    description: i.description,
                    dueDate: i.dueDate,
                    url: i.url,
                    state: stateOf(i.stateId),
                    projectMilestone: i.projectMilestoneId ? { id: i.projectMilestoneId } : null,
                    comments: {
                      nodes: s.comments
                        .filter((c) => c.issueId === i.id)
                        .map((c) => ({ id: c.id, body: c.body })),
                    },
                  })),
              },
              projectUpdates: {
                nodes: s.updates
                  .filter((u) => u.projectId === p.id)
                  .map((u) => ({
                    id: u.id,
                    body: u.body,
                    health: u.health,
                    createdAt: u.createdAt,
                    url: u.url,
                  })),
              },
            },
          },
        };
      }
      case "GoalsInitiativeCreate": {
        if (!s.initiativesAllowed) throw new Error("fake Linear: initiatives are not on this plan");
        const ini = { id: this.id("ini"), name: v.input.name, url: `https://fake.linear/initiative/${v.input.name}`, input: v.input };
        s.initiatives.push(ini);
        return { data: { initiativeCreate: { success: true, initiative: ini } } };
      }
      case "GoalsInitiativeLink": {
        const link = { id: this.id("link"), ...v.input };
        s.links.push(link);
        return { data: { initiativeToProjectCreate: { success: true, initiativeToProject: { id: link.id } } } };
      }
      case "GoalsProjectCreate": {
        const id = this.id("proj");
        const p = { id, slugId: id, url: `https://fake.linear/project/${id}`, ...v.input };
        s.projects.push(p);
        return { data: { projectCreate: { success: true, project: { id, name: p.name, url: p.url, slugId: id } } } };
      }
      case "GoalsProjectScoreboard": {
        const p = s.projects.find((x) => x.id === v.id);
        if (!p) throw new Error("fake Linear: project not found");
        Object.assign(p, v.input);
        p.scoreboardWrites = (p.scoreboardWrites || 0) + 1;
        return { data: { projectUpdate: { success: true, project: { id: p.id } } } };
      }
      case "GoalsMilestoneCreate": {
        const ms = { id: this.id("ms"), ...v.input };
        s.milestones.push(ms);
        return { data: { projectMilestoneCreate: { success: true, projectMilestone: { id: ms.id, name: ms.name, targetDate: ms.targetDate } } } };
      }
      case "GoalsIssueCreate": {
        const n = s.issues.length + 1;
        const issue = { id: this.id("issue"), identifier: `TST-${n}`, url: `https://fake.linear/issue/TST-${n}`, ...v.input };
        s.issues.push(issue);
        return { data: { issueCreate: { success: true, issue: { id: issue.id, identifier: issue.identifier, title: issue.title, url: issue.url } } } };
      }
      case "GoalsIssueUpdate": {
        const issue = s.issues.find((x) => x.id === v.id);
        if (!issue) throw new Error("fake Linear: issue not found");
        Object.assign(issue, v.input);
        return { data: { issueUpdate: { success: true, issue: { id: issue.id, identifier: issue.identifier, title: issue.title } } } };
      }
      case "GoalsComment": {
        const c = { id: this.id("comment"), ...v.input, url: "https://fake.linear/comment" };
        s.comments.push(c);
        return { data: { commentCreate: { success: true, comment: { id: c.id, url: c.url } } } };
      }
      case "GoalsUpdateCreate": {
        const u = { id: this.id("update"), ...v.input, createdAt: "2026-01-01T00:00:00Z", url: "https://fake.linear/update" };
        s.updates.push(u);
        return { data: { projectUpdateCreate: { success: true, projectUpdate: { id: u.id, url: u.url, health: u.health } } } };
      }
      default:
        throw new Error(`fake Linear: unknown operation ${name}`);
    }
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) {
  const [, , sub, queryFile, varsFile] = process.argv;
  const stateFile = process.env.GOALS_FAKE_LINEAR_STATE;
  if (sub !== "gql" || !queryFile || !stateFile) {
    console.error("usage: GOALS_FAKE_LINEAR_STATE=<file> goals-fake-linear.mjs gql <query-file> [variables-file]");
    process.exit(2);
  }
  const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : freshState();
  try {
    const fake = new FakeLinear(state);
    const out = fake.gql(
      fs.readFileSync(queryFile, "utf8"),
      varsFile ? JSON.parse(fs.readFileSync(varsFile, "utf8")) : {},
    );
    fs.writeFileSync(stateFile, JSON.stringify(state));
    console.log(JSON.stringify(out));
  } catch (err) {
    console.error(`linear.sh: ${err.message}`);
    process.exit(1);
  }
}
