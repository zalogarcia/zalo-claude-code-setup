#!/usr/bin/env node
// Tests for diagram.mjs, page-check.mjs and render.mjs.
// Run: node ~/.claude/skills/digest/scripts/visual.test.mjs   (about 40 s: it renders in Chrome)
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { validate, buildHtml } from "./diagram.mjs";
import { staticChecks } from "./page-check.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const EX = join(HERE, "../templates/examples");
const TMP = mkdtempSync(join(tmpdir(), "digest-visual-test-"));
let passed = 0, failed = 0;
const check = (name, cond, detail = "") => {
  if (cond) passed++;
  else { failed++; console.log(`FAIL ${name} ${detail}`); }
};
const run = (args) => spawnSync(process.execPath, args, { encoding: "utf8", timeout: 120000 });
const flow = (rows, extra = {}) => ({ template: "flow", title: "T", rows, ...extra });

// validate()
check("v01 good flow", validate(flow([[{ id: "a", label: "A" }], [{ id: "b", label: "B" }]])).length === 0);
check("v02 missing title", validate({ template: "flow", rows: [[{ id: "a" }]] }).some((e) => /title/.test(e)));
check("v03 unknown template", validate({ template: "pie", title: "T" }).some((e) => /template/.test(e)));
check("v04 em dash refused", validate(flow([[{ id: "a", label: "A — B" }]])).some((e) => /dash/.test(e)));
check("v05 en dash refused", validate(flow([[{ id: "a", label: "1–4" }]])).some((e) => /dash/.test(e)));
check("v06 duplicate id", validate(flow([[{ id: "a" }], [{ id: "a" }]])).some((e) => /duplicate/.test(e)));
check("v07 edge to unknown node", validate(flow([[{ id: "a" }]], { edges: [{ from: "a", to: "zz" }] })).some((e) => /unknown node zz/.test(e)));
check("v08 five lanes refused", validate({ template: "sequence", title: "T", lanes: [1, 2, 3, 4, 5].map((i) => ({ id: `l${i}` })), messages: [{ from: "l1", to: "l2" }] }).some((e) => /at most 4/.test(e)));
check("v09 message to unknown lane", validate({ template: "sequence", title: "T", lanes: [{ id: "a" }, { id: "b" }], messages: [{ from: "a", to: "c" }] }).some((e) => /unknown lane c/.test(e)));
check("v10 compare needs items", validate({ template: "compare", title: "T", before: {}, after: { items: [] } }).some((e) => /before.items/.test(e)));

// buildHtml() escapes spec text and turns backticks into code
const html = buildHtml(flow([[{ id: "a", label: "<img src=x onerror=alert(1)>", detail: "id `aaaa1111`" }]]));
check("b01 label escaped", html.includes("&lt;img src=x onerror=alert(1)&gt;") && !html.includes("<img src=x"));
check("b02 backticks become code", html.includes("<code>aaaa1111</code>"));
check("b03 edge JSON cannot close the script", !buildHtml(flow([[{ id: "a" }], [{ id: "b" }]], { edges: [{ from: "a", to: "b", label: "</script><b>x" }] })).includes("</script><b>x"));

// diagram.mjs renders the four examples clean
for (const t of ["flow", "sequence", "compare", "map"]) {
  const out = join(TMP, `${t}.png`);
  const r = run([join(HERE, "diagram.mjs"), join(EX, `${t}.json`), out]);
  check(`d-${t} renders clean`, r.status === 0 && existsSync(out) && /clean/.test(r.stdout), `${r.status} ${r.stdout}${r.stderr}`);
}
// a spec whose labelled edge must run down the side fails with a warning (exit 1)
const crowded = flow([[{ id: "a", label: "A" }, { id: "x", label: "X" }], [{ id: "m", label: "Middle box spans the row" }], [{ id: "b", label: "B" }, { id: "y", label: "Y" }]], {
  edges: [{ from: "a", to: "b", label: "skips a row" }],
});
writeFileSync(join(TMP, "crowded.json"), JSON.stringify(crowded));
let r = run([join(HERE, "diagram.mjs"), join(TMP, "crowded.json"), join(TMP, "crowded.png")]);
check("d-crowded warns and exits 1", r.status === 1 && /layout warning/.test(r.stderr), `${r.status} ${r.stderr}`);
// a dash in the spec is a spec error (exit 2), nothing is rendered
writeFileSync(join(TMP, "dash.json"), JSON.stringify(flow([[{ id: "a", label: "A — B" }]])));
r = run([join(HERE, "diagram.mjs"), join(TMP, "dash.json"), join(TMP, "dash.png")]);
check("d-dash exits 2", r.status === 2 && !existsSync(join(TMP, "dash.png")), `${r.status}`);
// the intermediate html never overwrites a page with the same base name
writeFileSync(join(TMP, "same.html"), "<p>page</p>");
r = run([join(HERE, "diagram.mjs"), join(EX, "compare.json"), join(TMP, "same.png")]);
check("d-no page clobber", r.status === 0 && existsSync(join(TMP, "same.diagram.html")) && spawnSync("cat", [join(TMP, "same.html")], { encoding: "utf8" }).stdout === "<p>page</p>");

// page-check static checks
const base = '<meta name="viewport" content="width=device-width, initial-scale=1">';
check("p01 clean page passes", staticChecks(base + "<p>hi</p>").length === 0);
check("p02 external script", staticChecks(base + '<script src="https://cdn.x/y.js"></script>').length === 1);
check("p03 external stylesheet", staticChecks(base + '<link rel="stylesheet" href="https://fonts.x/css">').length === 1);
check("p04 protocol-relative src", staticChecks(base + '<img src="//cdn.x/a.png">').length === 1);
check("p05 css url()", staticChecks(base + "<style>body{background:url(https://x/y.png)}</style>").length === 1);
check("p06 @import", staticChecks(base + '<style>@import "https://x/y.css";</style>').length === 1);
check("p07 plain link allowed", staticChecks(base + '<a href="https://blackumbrella.app/trial">trial</a>').length === 0);
check("p08 em dash in text", staticChecks(base + "<p>a — b</p>").some((f) => /dash/.test(f)));
check("p09 dash inside a script is fine", staticChecks(base + "<script>const s='—'</script>").length === 0);
check("p10 missing viewport", staticChecks("<p>hi</p>").some((f) => /viewport/.test(f)));
check("p11 network call", staticChecks(base + "<script>fetch('/x')</script>").some((f) => /network/.test(f)));
check("p12 iframe", staticChecks(base + '<iframe src="a.html"></iframe>').some((f) => /iframe/.test(f)));

// page-check CLI: the example page passes, a page with a dead toggle fails
r = run([join(HERE, "page-check.mjs"), join(EX, "page.html"), join(TMP, "page.png")]);
check("c01 example page passes", r.status === 0 && /PASS/.test(r.stdout) && existsSync(join(TMP, "page.png")), `${r.status} ${r.stdout}${r.stderr}`);
writeFileSync(join(TMP, "dead.html"), base + '<button aria-expanded="false">More</button><p>text</p>');
r = run([join(HERE, "page-check.mjs"), join(TMP, "dead.html"), join(TMP, "dead.png")]);
check("c02 dead toggle fails", r.status === 1 && /did not open on tap/.test(r.stderr), `${r.status} ${r.stderr}`);
writeFileSync(join(TMP, "err.html"), base + "<script>throw new Error('boom')</script>");
r = run([join(HERE, "page-check.mjs"), join(TMP, "err.html"), join(TMP, "err.png")]);
check("c03 page error fails", r.status === 1 && /boom/.test(r.stderr), `${r.status} ${r.stderr}`);
r = run([join(HERE, "page-check.mjs")]);
check("c04 no args exits 2", r.status === 2);

// render.mjs: phone mode size and bad usage
r = run([join(HERE, "render.mjs"), join(EX, "page.html"), join(TMP, "phone.png"), "--width", "390", "--scale", "3", "--height", "844", "--mobile"]);
check("r01 phone shot is 1170x2532", r.status === 0 && /1170x2532/.test(r.stdout), `${r.status} ${r.stdout}${r.stderr}`);
r = run([join(HERE, "render.mjs"), join(EX, "page.html")]);
check("r02 missing out exits 2", r.status === 2);
r = run([join(HERE, "render.mjs"), join(EX, "page.html"), join(TMP, "x.png"), "--width", "0"]);
check("r03 bad width exits 2", r.status === 2);

// QA round 1 regressions
const twoByTwo = flow([[{ id: "a", label: "A" }, { id: "b", label: "B" }], [{ id: "c", label: "C" }, { id: "d", label: "D" }]]);
writeFileSync(join(TMP, "2x2.json"), JSON.stringify(twoByTwo));
r = run([join(HERE, "diagram.mjs"), join(TMP, "2x2.json"), join(TMP, "2x2.png")]);
check("q01 2x2 default edges render clean", r.status === 0, `${r.status} ${r.stderr}`);
writeFileSync(join(TMP, "w.json"), JSON.stringify({ ...flow([[{ id: "a", label: "A" }]]), width: '1080px" onload="alert(1)' }));
r = run([join(HERE, "diagram.mjs"), join(TMP, "w.json"), join(TMP, "w.png")]);
check("q02 string width is a spec error", r.status === 2 && /width must be a number/.test(r.stderr), `${r.status} ${r.stderr}`);
writeFileSync(join(TMP, "dopen.html"), base + "<details open><summary>A</summary>a</details><details><summary>B</summary>b</details>");
r = run([join(HERE, "page-check.mjs"), join(TMP, "dopen.html"), join(TMP, "dopen.png")]);
check("q03 details open passes", r.status === 0 && /2 of 2 sections/.test(r.stdout), `${r.status} ${r.stdout}${r.stderr}`);
// A splice that lands inside the template's header comment hides the whole page (2026-10-04).
writeFileSync(join(TMP, "blank.html"), base + "<!-- a splice cut here <main><h1>Hidden</h1><p>All of it.</p>");
r = run([join(HERE, "page-check.mjs"), join(TMP, "blank.html"), join(TMP, "blank.png")]);
check("q04 a blank page fails", r.status === 1 && /0 characters of visible text/.test(r.stderr), `${r.status} ${r.stdout}${r.stderr}`);
const bypasses = [
  '<script type="module">import c from "https://esm.sh/canvas-confetti"</script>',
  '<script>import("https://x.y/z.js")</script>',
  '<svg><image href="https://x.y/a.png"/></svg>',
  '<video poster="https://x.y/p.png"></video>',
  '<form action="https://x.y/post"></form>',
  '<meta http-equiv="refresh" content="0;url=https://x.y">',
  "<script>new EventSource('/s')</script>",
  "<script>new Image().src = 'https://x.y/t.gif'</script>",
];
bypasses.forEach((b, i) => check(`q04.${i} bypass caught`, staticChecks(base + b).length >= 1, b));
check("q05a reversed viewport attrs ok", staticChecks('<meta content="width=device-width, initial-scale=1" name="viewport"><p>x</p>').length === 0);
check("q05b unquoted viewport ok", staticChecks("<meta name=viewport content=width=device-width><p>x</p>").length === 0);
writeFileSync(join(TMP, "net.html"), base + "<p>x</p><script>var i=document.createElement('img'); i.src=['http:','','127.0.0.1:9','x.png'].join('/'); document.body.appendChild(i);</script>");
r = run([join(HERE, "page-check.mjs"), join(TMP, "net.html"), join(TMP, "net.png")]);
check("q06 runtime network request caught", r.status === 1 && /made a network request: http:\/\/127\.0\.0\.1:9/.test(r.stderr), `${r.status} ${r.stderr}`);
writeFileSync(join(TMP, "busy.html"), base + "<p>x</p><script>while(true){}</script>");
const profilesBefore = spawnSync("sh", ["-c", "ls -d \"$TMPDIR\"digest-render-* 2>/dev/null | wc -l"], { encoding: "utf8" }).stdout.trim();
r = run([join(HERE, "render.mjs"), join(TMP, "busy.html"), join(TMP, "busy.png"), "--timeout-ms", "4000"]);
const live = spawnSync("sh", ["-c", "pgrep -f digest-render- | wc -l"], { encoding: "utf8" }).stdout.trim();
const profilesAfter = spawnSync("sh", ["-c", "ls -d \"$TMPDIR\"digest-render-* 2>/dev/null | wc -l"], { encoding: "utf8" }).stdout.trim();
check("q07 hung page times out and leaves nothing", r.status === 1 && /timed out/.test(r.stderr) && live === "0" && profilesAfter === profilesBefore, `${r.status} live=${live} profiles ${profilesBefore}->${profilesAfter}`);

// QA round 2 regressions
writeFileSync(join(TMP, "sib.png"), "x");
writeFileSync(join(TMP, "rel.html"), base + '<link rel="stylesheet" href="kit.css"><img src="sib.png"><script src="kit.js"></script>');
check("q08 sibling-file references fail statically", staticChecks(base + '<img src="sib.png"><link rel="stylesheet" href="kit.css"><script src="kit.js"></script>').filter((f) => /points at a file outside the page/.test(f)).length === 3);
r = run([join(HERE, "page-check.mjs"), join(TMP, "rel.html"), join(TMP, "rel.png")]);
check("q09 sibling-file page fails the gate", r.status === 1 && /points at a file outside the page: sib\.png/.test(r.stderr), `${r.status} ${r.stderr}`);
check("q10 fetch( in prose passes", staticChecks(base + "<p>The worker calls <code>fetch(url)</code> once.</p>").length === 0);
check("q11 fetch( in a script fails", staticChecks(base + "<script>fetch('/x')</script>").length === 1);
check("q12 poster after a data src is caught", staticChecks(base + '<video src="data:video/mp4;base64,AA" poster="http://127.0.0.1:9/p.png"></video>').length === 1);
check("q13 css url to a sibling fails", staticChecks(base + "<style>body{background:url(bg.png)}</style>").length === 1);
check("q14 svg url(#id) is fine", staticChecks(base + '<svg><rect fill="url(#g)"/></svg><style>.a{fill:url(#g)}</style>').length === 0);

// QA round 3 regressions
const px = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
check("q15 srcset of data URIs passes", staticChecks(base + `<img src="data:image/png;base64,${px}" srcset="data:image/png;base64,${px} 1x, data:image/png;base64,${px} 2x">`).length === 0);
check("q16 new URL(location.href) in a script passes", staticChecks(base + "<script>var u = new URL(location.href); var o = URL.createObjectURL(new Blob([]));</script>").length === 0);
check("q17 url( in prose or a code sample passes", staticChecks(base + "<p>Set <code>background: url(hero.png)</code> in the CSS.</p>").length === 0);
check("q18 url( in a style attribute to a sibling fails", staticChecks(base + '<div style="background:url(hero.png)">x</div>').length === 1);

check("q19 a commented-out img is ignored", staticChecks(base + '<!-- <img src="old.png"> --><p>x</p>').length === 0);

// Scripts off (2026-10-05). Telegram's viewer on iPhone runs CSS and blocks scripts, so the gate
// loads the page once more with JavaScript disabled and walks it by taps alone.
const gate = (name, body) => {
  writeFileSync(join(TMP, `${name}.html`), base + body);
  return run([join(HERE, "page-check.mjs"), join(TMP, `${name}.html`), join(TMP, `${name}.png`)]);
};
const full = (r, texts) => {
  const m = /scripts off: (\d+) of (\d+) texts reachable and (\d+) of (\d+) tap controls respond/.exec(r.stdout);
  return r.status === 0 && !!m && m[1] === m[2] && m[3] === m[4] && (texts === undefined || Number(m[2]) === texts);
};
const out = (r) => `${r.status} ${r.stdout}${r.stderr}`;
// The old kit's shape: a button that opens its panel from a click handler.
r = gate("needs-js", '<button id="b" aria-expanded="false">Step 1</button><div id="m" hidden><p>The detail of step 1.</p></div>' +
  "<script>var b=document.getElementById('b'),m=document.getElementById('m');b.addEventListener('click',function(){m.hidden=!m.hidden;b.setAttribute('aria-expanded',String(!m.hidden));});</script>");
check("n01 a page that needs scripts fails: its text cannot be reached", r.status === 1 && /scripts off: 1 of 2 texts cannot be reached by taps alone: "The detail of step 1\."/.test(r.stderr), out(r));
check("n02 a page that needs scripts fails: its control does nothing", r.status === 1 && /scripts off: 1 of 1 tap controls do nothing: button#b "Step 1"/.test(r.stderr), out(r));
// The new kit's shape: details, a checkbox and radio tabs, all driven by :checked.
const cssOnly = "<style>.pick{position:absolute;opacity:0}.panel{display:none}.pick:checked+label+.panel{display:block}#more{display:none}#c:checked~#more{display:block}</style>" +
  "<details><summary>Section</summary><p>Section text.</p></details>" +
  '<input type="checkbox" id="c"><label for="c">Show more</label><p id="more">More text.</p>' +
  '<div><input class="pick" type="radio" name="t" id="ta" checked><label for="ta">Tab A</label><div class="panel">Panel A.</div>' +
  '<input class="pick" type="radio" name="t" id="tb"><label for="tb">Tab B</label><div class="panel">Panel B.</div></div>';
r = gate("css-only", cssOnly);
check("n03 a CSS only page passes with every text reached and every control live", full(r, 8), out(r));
// A stepper: step 2 has no head, so only the Next label inside step 1 leads to it.
const stepper = "<style>.pick{position:absolute;opacity:0}.body{display:none}.pick:checked~.body{display:block}</style>" +
  '<input class="pick" type="radio" name="s" id="s0" checked>' + [1, 2, 3].map((k) =>
    `<div><input class="pick" type="radio" name="s" id="s${k}">${k === 1 ? '<label for="s1">Start</label>' : ""}<div class="body"><p>Body ${k}.</p>` +
    `${k < 3 ? `<label for="s${k + 1}">Next</label>` : '<label for="s0">Done</label>'}</div></div>`).join("");
r = gate("stepper", stepper);
check("n04 a radio stepper is walked through its Next labels", full(r, 7), out(r));
r = gate("js-built", '<div id="app"></div><script>document.getElementById("app").textContent="Built by a script."</script>');
check("n05 text that a script builds fails", r.status === 1 && /scripts off: 1 texts exist only when scripts run: "Built by a script\."/.test(r.stderr), out(r));
r = gate("extra-ok", '<p>Text.</p><details><summary>More</summary><p>Body.</p></details><button id="p" hidden data-js-extra>Play</button><script>document.getElementById("p").hidden=false</script>');
check("n06 a script extra that stays hidden with scripts off passes", full(r, 3), out(r));
r = gate("extra-dead", '<p>Text.</p><button id="p">Play</button><script>document.getElementById("p").onclick=function(){document.title="x"}</script>');
check("n07 a visible button that needs a script fails", r.status === 1 && /scripts off: 1 of 1 tap controls do nothing: button#p "Play"/.test(r.stderr), out(r));
r = gate("fade-js", '<style>.rv{opacity:0;transition:opacity .3s}.rv.in{opacity:1}</style><p>Top.</p><p class="rv">Fades in from a script.</p><script>document.querySelector(".rv").classList.add("in")</script>');
check("n08 text that a script fades in fails", r.status === 1 && /scripts off: 1 of 2 texts cannot be reached by taps alone: "Fades in from a script\."/.test(r.stderr), out(r));
r = gate("css-motion", "<style>@keyframes rise{from{opacity:0}}p{animation:rise .4s both}.more{display:grid;grid-template-rows:0fr;transition:grid-template-rows .35s}.more>div{overflow:hidden}#c:checked~.more{grid-template-rows:1fr}</style>" +
  '<p>Animated in by CSS.</p><input type="checkbox" id="c"><label for="c">Open</label><div class="more"><div><p>Slides open by CSS.</p></div></div>');
check("n09 CSS motion (an entry animation, a transition) passes", full(r, 3), out(r));
r = gate("fake-link", '<p>Text.</p><a href="#" id="menu">Menu</a><div id="list" hidden>Item</div><script>document.getElementById("menu").onclick=function(){document.getElementById("list").hidden=false;return false}</script>');
check("n10 a link that only a script handles fails", r.status === 1 && /tap controls do nothing: a#menu "Menu"/.test(r.stderr) && /cannot be reached by taps alone: "Item"/.test(r.stderr), out(r));
r = gate("div-click", '<style>.cardx{cursor:pointer}</style><p>Text.</p><div class="cardx" id="k">Open the card</div><script>document.getElementById("k").addEventListener("click",function(){document.body.append("More, made on demand.")})</script>');
check("n11 a div that looks tappable and needs a script fails", r.status === 1 && /tap controls do nothing: div#k "Open the card"/.test(r.stderr), out(r));
// The box of a closed details body reads 0x0 once and its real size later. The first tap of a
// walk must not take that for a change the tap made (the old kit's Play button passed this way).
r = gate("dead-first", '<button id="p">Play</button><details><summary>More</summary><div><p>Body.</p></div></details><script>document.getElementById("p").onclick=function(){document.title="x"}</script>');
check("n13 a dead button tapped first, next to a closed section, fails", r.status === 1 && /scripts off: 1 of 2 tap controls do nothing: button#p "Play"/.test(r.stderr), out(r));
r = run([join(HERE, "page-check.mjs"), join(EX, "page.html"), join(TMP, "kit.png")]);
check("n12 the kit page passes with scripts off, every text and control counted", full(r) && /\(scripts off\)/.test(r.stdout), out(r));
r = run([join(HERE, "render.mjs"), join(TMP, "css-only.html"), join(TMP, "off.png"), "--width", "390", "--height", "844", "--mobile", "--scripts-off"]);
check("r04 render --scripts-off renders", r.status === 0 && /390x844/.test(r.stdout), out(r));

rmSync(TMP, { recursive: true, force: true });
console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
