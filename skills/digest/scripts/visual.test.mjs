#!/usr/bin/env node
// Tests for diagram.mjs, page-check.mjs and render.mjs.
// Run: node ~/.claude/skills/digest/scripts/visual.test.mjs   (about 40 s: it renders in Chrome)
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync, existsSync, rmSync, readFileSync, copyFileSync } from "node:fs";
import { createHash } from "node:crypto";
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
check("v04 em dash refused", validate(flow([[{ id: "a", label: "A \u2014 B" }]])).some((e) => /dash/.test(e)));
check("v05 en dash refused", validate(flow([[{ id: "a", label: "1\u20134" }]])).some((e) => /dash/.test(e)));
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
writeFileSync(join(TMP, "dash.json"), JSON.stringify(flow([[{ id: "a", label: "A \u2014 B" }]])));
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
check("p07 plain link allowed", staticChecks(base + '<a href="https://acme.example/trial">trial</a>').length === 0);
check("p08 em dash in text", staticChecks(base + "<p>a \u2014 b</p>").some((f) => /dash/.test(f)));
check("p09 dash inside a script is fine", staticChecks(base + "<script>const s='\u2014'</script>").length === 0);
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

// The stamp: written on PASS with the sha256 of the page, never on FAIL, and a failing
// run removes an old one. A sender can check it and send a page only
// with a stamp that matches its bytes.
const stampOf = (p) => { try { return JSON.parse(readFileSync(`${p}.pagecheck.json`, "utf8")); } catch { return null; } };
copyFileSync(join(EX, "page.html"), join(TMP, "stamped.html"));
r = run([join(HERE, "page-check.mjs"), join(TMP, "stamped.html"), join(TMP, "stamped.png")]);
const st = stampOf(join(TMP, "stamped.html"));
check("s01 PASS writes a stamp with the page's sha256", r.status === 0 && st && st.tool === "page-check.mjs" && st.result === "PASS"
  && st.sha256 === createHash("sha256").update(readFileSync(join(TMP, "stamped.html"))).digest("hex") && /stamp /.test(r.stdout), `${r.status} ${JSON.stringify(st)}`);
check("s02 FAIL writes no stamp", !existsSync(join(TMP, "dead.html.pagecheck.json")) && !existsSync(join(TMP, "err.html.pagecheck.json")));
writeFileSync(join(TMP, "dead.html.pagecheck.json"), JSON.stringify({ tool: "page-check.mjs", result: "PASS", sha256: "old" }));
r = run([join(HERE, "page-check.mjs"), join(TMP, "dead.html"), join(TMP, "dead.png")]);
check("s03 a failing run removes an old stamp", r.status === 1 && !existsSync(join(TMP, "dead.html.pagecheck.json")), `${r.status}`);
// A page whose photos come only from a script (a JS map used as url() backgrounds).
writeFileSync(join(TMP, "script-photos.html"), base + '<p>Plan</p><div class="ph" data-k="a"></div><script>const IMG={a:"data:image/gif;base64,R0lGODlhAQABAAAAACw="};document.querySelectorAll(".ph").forEach(function(d){d.style.backgroundImage="url(\'"+IMG[d.dataset.k]+"\')";d.textContent="Photo "+d.dataset.k})</script>');
r = run([join(HERE, "page-check.mjs"), join(TMP, "script-photos.html"), join(TMP, "script-photos.png")]);
check("s04 a page whose photos need a script fails and gets no stamp", r.status === 1 && !existsSync(join(TMP, "script-photos.html.pagecheck.json")), `${r.status} ${r.stderr}`);
// The same shape with no caption text: only the picture count can catch it.
const GIF = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
writeFileSync(join(TMP, "photos-only.html"), base + `<style>.ph{width:90px;height:90px}</style><p>Plan with photos.</p><div class="ph" data-k="a"></div><div class="ph" data-k="b"></div><script>const IMG={a:"${GIF}",b:"${GIF}"};document.querySelectorAll(".ph").forEach(function(d){d.style.backgroundImage="url('"+IMG[d.dataset.k]+"')"})</script>`);
r = run([join(HERE, "page-check.mjs"), join(TMP, "photos-only.html"), join(TMP, "photos-only.png")]);
check("s05 pictures that exist only when scripts run fail", r.status === 1 && /2 of 2 images exist only when scripts run/.test(r.stderr) && !existsSync(join(TMP, "photos-only.html.pagecheck.json")), `${r.status} ${r.stderr}`);
writeFileSync(join(TMP, "photos-static.html"), base + `<style>.ph{width:90px;height:90px;background-image:url("${GIF}")}</style><p>Plan with photos.</p><div class="ph"></div><img src="${GIF}" alt="p" width="20" height="20"><details><summary>More</summary><div class="ph"></div></details>`);
r = run([join(HERE, "page-check.mjs"), join(TMP, "photos-static.html"), join(TMP, "photos-static.png")]);
check("s06 pictures in the HTML and CSS pass, closed details included", r.status === 0 && stampOf(join(TMP, "photos-static.html")), `${r.status} ${r.stdout}${r.stderr}`);
// A tap whose centre lands on an SVG icon (no click() there) taps the HTML element holding it.
writeFileSync(join(TMP, "svg-tap.html"), base + '<p>Top.</p><details><summary style="display:block"><svg width="100%" height="40" viewBox="0 0 10 10"><rect width="10" height="10"/></svg></summary><p>Inside.</p></details>');
r = run([join(HERE, "page-check.mjs"), join(TMP, "svg-tap.html"), join(TMP, "svg-tap.png")]);
check("s07 a tap that lands on an SVG icon opens its summary", r.status === 0 && !/click is not a function/.test(r.stderr), `${r.status} ${r.stdout}${r.stderr}`);

// render.mjs: phone mode size and bad usage
r = run([join(HERE, "render.mjs"), join(EX, "page.html"), join(TMP, "phone.png"), "--width", "390", "--scale", "3", "--height", "844", "--mobile"]);
check("r01 phone shot is 1170x2532", r.status === 0 && /1170x2532/.test(r.stdout), `${r.status} ${r.stdout}${r.stderr}`);
r = run([join(HERE, "render.mjs"), join(EX, "page.html")]);
check("r02 missing out exits 2", r.status === 2);
r = run([join(HERE, "render.mjs"), join(EX, "page.html"), join(TMP, "x.png"), "--width", "0"]);
check("r03 bad width exits 2", r.status === 2);

// more regressions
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
// A splice that lands inside the template's header comment hides the whole page.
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

// more regressions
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

// more regressions
const px = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
check("q15 srcset of data URIs passes", staticChecks(base + `<img src="data:image/png;base64,${px}" srcset="data:image/png;base64,${px} 1x, data:image/png;base64,${px} 2x">`).length === 0);
check("q16 new URL(location.href) in a script passes", staticChecks(base + "<script>var u = new URL(location.href); var o = URL.createObjectURL(new Blob([]));</script>").length === 0);
check("q17 url( in prose or a code sample passes", staticChecks(base + "<p>Set <code>background: url(hero.png)</code> in the CSS.</p>").length === 0);
check("q18 url( in a style attribute to a sibling fails", staticChecks(base + '<div style="background:url(hero.png)">x</div>').length === 1);

check("q19 a commented-out img is ignored", staticChecks(base + '<!-- <img src="old.png"> --><p>x</p>').length === 0);

// Scripts off. Some chat app viewers on iPhone run CSS and block scripts, so the gate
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

// Layout: overflow at 390 and 1280 px.
const VP = '<meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:16px;font:16px/1.4 sans-serif}</style>';
const layout = (name, body) => {
  writeFileSync(join(TMP, `${name}.html`), VP + body);
  return run([join(HERE, "page-check.mjs"), "--layout-only", join(TMP, `${name}.html`)]);
};
r = layout("lay-word", '<div style="width:120px;border:1px solid #000">Internationalization_configuration_documentation</div>');
check("l01 a long word in a narrow card spills sideways ", r.status === 1 && /390 px: text "Internationalization[^"]*" spills \d+ px sideways/.test(r.stderr), out(r));
r = layout("lay-ellipsis", '<div style="width:100px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">A badge label that is far too long</div>');
check("l02 ellipsis text is a NOTE in --layout-only (deliberate in app list rows), not a failure",
  r.status === 0 && /NOTE truncated 390 px: text "A badge[^"]*" is cut off by div/.test(r.stderr) && /truncated texts noted/.test(r.stdout), out(r));
r = layout("lay-tall", '<div style="width:200px;height:40px">One line, then a second line, then a third line that does not fit in forty pixels.</div>');
check("l03 text past a fixed height spills below", r.status === 1 && /spills \d+ px below or above/.test(r.stderr), out(r));
r = layout("lay-wide", '<table style="width:900px"><tr><td>Wide table cell</td></tr></table>');
check("l04 a table wider than the phone makes the page scroll sideways at 390 only",
  r.status === 1 && /390 px: the page is 9\d\d px wide/.test(r.stderr) && !/1280 px: the page/.test(r.stderr), out(r));
r = layout("lay-clean", '<h1 style="line-height:1;font-size:40px">Tight heading</h1>'
  + '<pre style="overflow:auto;max-width:200px">a_very_long_code_line_that_scrolls_inside_its_own_box_and_is_fine()</pre>'
  + '<div style="max-height:0;overflow:hidden">Closed accordion body</div>'
  + '<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Screen reader only</span>'
  + '<div style="width:200px;overflow-wrap:anywhere">Internationalization_configuration_documentation</div>'
  + '<p>Plain paragraph text that wraps normally inside the body.</p>');
check("l05 scrolling boxes, closed states, sr-only text, tight headings and wrapped words pass", r.status === 0 && /layout PASS/.test(r.stdout), out(r));
r = layout("lay-svg", '<svg width="100" height="40" viewBox="0 0 100 40"><text x="0" y="25" font-size="16">A label far too long for the box</text></svg>');
check("l06 SVG text cut by its svg box is reported", r.status === 1 && /cut off by svg/.test(r.stderr), out(r));
r = run([join(HERE, "page-check.mjs"), "--layout-only"]);
check("l07 --layout-only needs one page", r.status === 2, out(r));
// closed details, placed pictures and an opt-out pass; a fixed height cut fails
r = layout("lay-round1", '<details><summary>More</summary>Bare text in a closed section</details>'
  + '<figure style="margin:0 16px"><img style="margin:0 -16px;width:calc(100% + 32px);height:40px;display:block" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="></figure>'
  + '<div style="position:relative;width:120px;height:60px;overflow:hidden"><img style="width:300px;height:200px" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="></div>'
  + '<div data-layout-ok style="width:80px;white-space:nowrap">A deliberately wide label here</div>');
check("l09 closed details, full bleed and cropped pictures, and [data-layout-ok] pass", r.status === 0 && /layout PASS/.test(r.stdout), out(r));
r = layout("lay-cut", '<div style="width:200px;height:22px;overflow:hidden">First line of text, then more words that wrap onto a second line</div>');
check("l10 text cut by a fixed height with overflow hidden fails", r.status === 1 && /FAIL layout 390 px: text "First line[^"]*" is cut off by div .*fixed size/.test(r.stderr), out(r));
// notes never hide a failure (own caps), and a cut by an outer fixed-height box is a failure
r = layout("lay-many-notes", Array.from({ length: 13 }, (_, i) => `<div style="width:200px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Row ${i} preview text that is far too long for its row</div>`).join("")
  + '<div style="width:80px">Internationalization_settings</div>');
check("l13 thirteen ellipsis notes do not hide a spill after them", r.status === 1 && /FAIL layout 390 px: text "Internationalization_settings" spills/.test(r.stderr), out(r));
r = layout("lay-outer-cut", '<div style="height:28px;overflow:hidden;width:220px"><div>Title line</div><div style="width:200px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Preview text that is far too long</div></div>');
check("l14 an ellipsis line cut by an outer fixed-height row fails", r.status === 1 && /FAIL layout 390 px: text "Preview text[^"]*" is cut off by div .*fixed size/.test(r.stderr), out(r));
// judged by what the reader loses: a list that scrolls under a clipped app shell
const rows = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join("");
const shell = '<style>.shell{height:100vh;overflow:hidden;display:flex;flex-direction:column}.bar{height:30px;line-height:30px}.list{flex:1;overflow-y:auto;min-height:0}.r{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:30px}</style>';
r = layout("lay-dash", shell + '<div class="shell"><div class="bar">Inbox</div><div class="list">' + rows(60, (i) => `<div class="r">Row ${i} preview text that is far too long to fit in a phone row</div>`) + "</div></div>");
check("l15 ellipsis rows in a scrolling list under a clipped app shell are notes, not failures", r.status === 0 && /layout PASS \(\d+ truncated texts noted\)/.test(r.stdout), out(r));
r = layout("lay-dash-plain", shell + '<div class="shell"><div class="list">' + rows(60, (i) => `<div>Row ${i} gypsy</div>`) + "</div></div>");
check("l16 plain rows a list scrolls to are not cut by the shell above it", r.status === 0 && /layout PASS/.test(r.stdout), out(r));
r = layout("lay-subtol", '<div style="height:20px;overflow:hidden;width:200px"><div style="line-height:24px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">A preview line that is far too long</div></div>');
check("l17 an outer box trimming a clamped row by less than the tolerance keeps it a note", r.status === 0 && /truncated texts noted/.test(r.stdout), out(r));
// reach is measured by a real scroll range, and the FAIL names the box that cut
r = layout("lay-pre", '<div style="height:120px;overflow:hidden"><pre style="overflow-x:auto;margin:0">' + rows(20, (i) => `line ${i} of the pre block\n`) + "</pre></div>");
check("l18 a box with overflow-x auto and nothing to scroll does not hide a fixed-height cut above it", r.status === 1 && /FAIL layout 390 px: text "line 0[^"]*" is cut off/.test(r.stderr), out(r));
r = layout("lay-name", '<div class="rowcut" style="height:30px;overflow:hidden"><div class="card" style="overflow:hidden;border-radius:8px"><p style="margin:0">Long copy that wraps onto several lines in a narrow phone column of text here and more words.</p></div></div>');
check("l19 the FAIL names the box that cut the text", r.status === 1 && /cut off by div\.rowcut/.test(r.stderr) && !/cut off by div\.card/.test(r.stderr), out(r));
r = layout("lay-name2", '<div class="rowcut" style="height:12px;overflow:hidden"><div class="card" style="overflow:hidden;line-height:1"><p style="margin:0;font-size:24px">Heading text here</p></div></div>');
check("l20 a box that trims a pixel is not named over the box that made the cut", r.status === 1 && /cut off by div\.rowcut/.test(r.stderr) && !/cut off by div\.card/.test(r.stderr), out(r));
r = run([join(HERE, "page-check.mjs"), "--layout-only", "http://127.0.0.1:59391/app/inbox"]);
check("l11 a URL nothing answers fails: the page was never measured", r.status === 1 && /did not load/.test(r.stderr), out(r));
{
  const portFile = join(TMP, "srv.port");
  const srv = spawn(process.execPath, ["-e", `const s=require("http").createServer((q,a)=>{a.writeHead(404,{"content-type":"text/html"});a.end("<p>Not found</p>")});s.listen(0,"127.0.0.1",()=>require("fs").writeFileSync(${JSON.stringify(portFile)},String(s.address().port)))`], { stdio: "ignore" });
  const t0 = Date.now();
  while (!existsSync(portFile) && Date.now() - t0 < 20000) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50);
  const port = existsSync(portFile) ? readFileSync(portFile, "utf8") : "0";
  r = run([join(HERE, "page-check.mjs"), "--layout-only", `http://127.0.0.1:${port}/missing`]);
  srv.kill();
  check("l12 an HTTP 404 page fails: the route never loaded", r.status === 1 && /answered HTTP 404/.test(r.stderr), out(r));
}
r = run([join(HERE, "page-check.mjs"), join(TMP, "lay-ellipsis.html"), join(TMP, "lay-ellipsis.png")]);
check("l08 the full gate fails on layout too and writes no stamp",
  r.status === 1 && /FAIL layout 390 px/.test(r.stderr) && !existsSync(join(TMP, "lay-ellipsis.html.pagecheck.json")), out(r));

rmSync(TMP, { recursive: true, force: true });
console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
