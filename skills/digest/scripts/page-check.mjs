#!/usr/bin/env node
// page-check.mjs: gate a rung 3 HTML page before it goes to Zalo, then take its phone screenshot.
//
// Usage:
//   node page-check.mjs <page.html> [shot.png] [--full]
//
// Checks (each failure is printed; any failure means exit 1):
//   self-contained   no script, link, img, image, source, video, audio, object, use, form or
//                    input that points at a web address OR at a sibling file (data: and #ids only),
//                    no CSS url() or @import outside the page, and no <iframe> at all.
//                    Plain <a href> links are allowed: they are navigation.
//   phone viewport   a <meta name="viewport" content="width=device-width ..."> tag
//   no dashes        no em or en dash in the visible text (Zalo's rule)
//   size             under 2 MB (it travels as a Telegram document)
//   runs clean       renders in headless Chrome at 390 px, scale 3, touch on, with no page errors
//   taps work        every [aria-expanded] control and every <details> opens when tapped
//   no network       on load and on tap, the page requests nothing but itself and data: URLs
//   scripts off      loaded once more at 390 px with JavaScript DISABLED (Telegram's viewer on
//                    iPhone runs CSS and blocks scripts, measured 2026-10-05) and walked by taps
//                    alone: every text must show in some state the taps reach, every tap control
//                    must change what is shown, and no text may exist only when scripts run.
//                    A script may stay as an extra: what it needs carries `hidden` and
//                    `data-js-extra`, so it is out of the page when scripts are off.
// The screenshot is the first phone screen (390x844 at 3x) of the scripts-off load, with CSS
// motion run to its end; --full captures the whole page.
// Exit codes: 0 pass, 1 a check failed, 2 bad usage or missing file.
import { readFileSync, statSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { renderToPng } from "./render.mjs";

export function staticChecks(html) {
  const fails = [];
  html = html.replace(/<!--[\s\S]*?-->/g, " "); // a commented-out tag is not part of the page
  // The page travels alone as a Telegram document, so anything it points at must be inside it:
  // a web address AND a sibling file both break (QA round 2: <img src="diagram.png"> passed).
  const LOCAL_OK = /^\s*(data:|blob:|#|about:blank\s*$)/i;
  const TAGS = /<(script|link|img|image|iframe|source|video|audio|embed|object|use|form|input|track)\b([^>]*)>/gi;
  const ATTR = /(?:^|\s)(src|href|xlink:href|data|srcset|imagesrcset|poster|action|formaction)\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))/gi;
  for (const t of html.matchAll(TAGS)) {
    const tag = t[1].toLowerCase();
    for (const a of t[2].matchAll(ATTR)) {
      const val = (a[3] ?? a[4] ?? a[5] ?? "").trim();
      if (!val) continue;
      // srcset candidates are separated by a comma AND whitespace; a data URI has a bare comma inside.
      const parts = /srcset$/i.test(a[1]) ? val.split(/,\s+/).map((v) => v.trim().split(/\s+/)[0]) : [val];
      for (const v of parts) {
        if (!v || LOCAL_OK.test(v)) continue;
        fails.push(/^(https?:)?\/\//i.test(v)
          ? `external ${tag} ${a[1]}: ${v}`
          : `${tag} ${a[1]} points at a file outside the page: ${v} (inline it with scripts/inline-assets.py, or as a data: URI)`);
      }
    }
  }
  if (/<iframe\b/i.test(html)) fails.push("iframe present: a digest page embeds nothing");
  // CSS is checked where CSS lives (style blocks and style attributes), so a script's
  // new URL(...) or a code sample that mentions url(x) is not mistaken for a stylesheet.
  const css = [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1])
    .concat([...html.matchAll(/\sstyle\s*=\s*("([^"]*)"|'([^']*)')/gi)].map((m) => m[2] ?? m[3]))
    .join("\n");
  for (const m of css.matchAll(/(?<![\w.-])url\(\s*['"]?(?!data:|#|['"]?\))([^'")]+)/g)) fails.push(`CSS url() points outside the page: ${m[1].trim()}`);
  for (const m of css.matchAll(/@import\s+(?:url\()?\s*['"]?([^'")\s;]+)/gi)) fails.push(`CSS @import: ${m[1]}`);
  // Network calls are looked for in script code only (script bodies and on* handlers), so a page
  // that shows `fetch(url)` in a code sample still passes; the runtime request log is the real proof.
  const code = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map((m) => m[1])
    .concat([...html.matchAll(/\son[a-z]+\s*=\s*("([^"]*)"|'([^']*)')/gi)].map((m) => m[2] ?? m[3]))
    .join("\n");
  if (/\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|new\s+EventSource|navigator\.sendBeacon|\bimport\s*\(|\bimport\b[^;\n]*?\bfrom\s*["']|\.src\s*=\s*["'`]\s*(https?:)?\/\//.test(code)) {
    fails.push("network call or import in a script (fetch, XHR, WebSocket, EventSource, beacon, import, .src)");
  }
  if (/<meta\b[^>]*http-equiv\s*=\s*["']?refresh/i.test(html)) fails.push("meta refresh: a digest page never redirects");
  const metas = html.match(/<meta\b[^>]*>/gi) || [];
  const viewport = metas.some((m) => /\bname\s*=\s*["']?viewport\b/i.test(m) && /\bcontent\s*=\s*["']?[^>]*width\s*=\s*device-width/i.test(m));
  if (!viewport) fails.push("no phone viewport meta (width=device-width)");
  const visible = html
    .replace(/<script\b[\s\S]*?<\/script>/gi, " ")
    .replace(/<style\b[\s\S]*?<\/style>/gi, " ")
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&mdash;|&#8212;|&#x2014;/gi, "—")
    .replace(/&ndash;|&#8211;|&#x2013;/gi, "–");
  const dashes = (visible.match(/[‒-―]/g) || []).length;
  if (dashes) fails.push(`${dashes} em or en dashes in the visible text`);
  return fails;
}

// The text nodes a reader is meant to see. Runs inside the page, with scripts on and off.
function pageTexts() {
  const out = [];
  if (!document.body) return out;
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const el = n.parentElement;
    if (n.nodeValue.trim() && el && !el.closest("script,style,template,title,noscript,[data-js-extra]")) out.push(n);
  }
  return out;
}

// The scripts-off walk. Runs inside the page through DevTools while the page's own scripts are
// disabled, so it is one plain synchronous function: no promise settles in that mode.
// A tap is a hit test at the control's centre, then a click on whatever element is there (the
// control, or something that covers it). The browser's own behaviour does the rest: a summary
// opens its details, a label sets its input.
function scriptsOffWalk(pageTexts, MAX_TAPS) {
  const MAX_DEPTH = 24;
  const norm = (t) => t.replace(/\s+/g, " ").trim();
  const texts = pageTexts();
  if (!document.body) return JSON.stringify({ texts: 0, lost: [], controls: 0, dead: [], taps: 0, chars: 0, reach: [] });
  // Run CSS motion to its end, so a state is measured as it looks once it has settled. An
  // animation that never ends cannot finish: it is removed and the element shows its own style.
  const settle = () => {
    void document.body.offsetHeight;
    for (const a of document.getAnimations()) {
      try { a.finish(); } catch (e) { try { a.cancel(); } catch (e2) { /* already gone */ } }
    }
  };
  const seeable = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true, checkOpacity: true, checkVisibilityCSS: true });
  // Which texts can be read right now: rendered, not transparent, and not cut to nothing by an
  // ancestor that hides its overflow (a collapsed grid row, a 1 px clip). A box that scrolls counts.
  const shown = () => {
    const clip = new Map();
    const clipOf = (el) => {
      if (!clip.has(el)) {
        const cs = getComputedStyle(el), r = el.getBoundingClientRect();
        clip.set(el, { x: /hidden|clip/.test(cs.overflowX) ? [r.left, r.right] : null, y: /hidden|clip/.test(cs.overflowY) ? [r.top, r.bottom] : null });
      }
      return clip.get(el);
    };
    const range = document.createRange();
    return texts.map((n) => {
      const el = n.parentElement;
      if (!seeable(el)) return false;
      range.selectNodeContents(n);
      for (const r of range.getClientRects()) {
        let l = r.left, t = r.top, rt = r.right, b = r.bottom;
        for (let p = el; p && p !== document.documentElement; p = p.parentElement) {
          const c = clipOf(p);
          if (c.x) { l = Math.max(l, c.x[0]); rt = Math.min(rt, c.x[1]); }
          if (c.y) { t = Math.max(t, c.y[0]); b = Math.min(b, c.y[1]); }
        }
        if (rt - l >= 2 && b - t >= 2 && rt + scrollX > 0 && b + scrollY > 0) return true;
      }
      return false;
    });
  };
  // What is on the page right now: every box that is shown, its colours and its generated
  // content. A box that is not shown counts as "-": the body of a closed details reads 0x0 the
  // first time and its real size later, which would look like a change no tap made.
  const picture = () => {
    const parts = [];
    for (const el of document.body.querySelectorAll("*")) {
      if (!seeable(el)) { parts.push("-"); continue; }
      const cs = getComputedStyle(el), r = el.getBoundingClientRect();
      parts.push([Math.round(r.left + scrollX), Math.round(r.top + scrollY), Math.round(r.width), Math.round(r.height),
        cs.display, cs.visibility, cs.opacity, cs.color, cs.backgroundColor, cs.borderTopColor, cs.transform,
        getComputedStyle(el, "::before").content, getComputedStyle(el, "::after").content,
        el.tagName === "INPUT" && r.width >= 4 ? el.checked : ""].join(","));
    }
    return parts.join("|");
  };
  // The state CSS can hold without a script: open details, checked inputs, open popovers.
  const details = [...document.querySelectorAll("details")];
  const inputs = [...document.querySelectorAll("input[type=checkbox],input[type=radio]")];
  const snap = () => ({ d: details.map((e) => e.open), i: inputs.map((e) => e.checked) });
  const restore = (st) => {
    details.forEach((e, k) => { if (e.open !== st.d[k]) e.open = st.d[k]; });
    inputs.forEach((e, k) => { if (e.checked !== st.i[k]) e.checked = st.i[k]; });
    for (const p of document.querySelectorAll("[popover]")) { try { p.hidePopover(); } catch (e) { /* not open */ } }
    settle();
  };
  // Tap controls: what the markup declares, plus anything else that shows a pointer cursor.
  // A link to an id on the page is navigation, like a web link, so it is not tapped.
  const SEL = 'summary,label,button,input[type=checkbox],input[type=radio],input[type=button],input[type=submit],input[type=reset],a[href="#"],[role=button],[role=tab],[role=switch],[aria-expanded],[aria-controls],[onclick]';
  let ctl = [...document.body.querySelectorAll(SEL)].filter((el) => !el.disabled
    && !(el.tagName === "LABEL" && !el.control)
    && !(el.tagName === "SUMMARY" && !(el.parentElement && el.parentElement.tagName === "DETAILS")));
  for (const el of document.body.querySelectorAll("*")) {
    if (getComputedStyle(el).cursor !== "pointer") continue;
    if (el.parentElement && getComputedStyle(el.parentElement).cursor === "pointer") continue;
    if (el.closest(SEL + ",a[href]") || el.querySelector(SEL + ",a[href]")) continue;
    ctl.push(el);
  }
  ctl = ctl.filter((el) => !ctl.some((o) => o !== el && o.contains(el)));
  const name = (el) => {
    const t = norm(el.getAttribute("aria-label") || el.innerText || el.textContent || el.value || "");
    return el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (t ? ' "' + t.slice(0, 40) + '"' : "");
  };
  const box = (el) => { for (const r of el.getClientRects()) if (r.width >= 4 && r.height >= 4) return r; return null; };
  const canTap = (el) => seeable(el) && !!box(el);
  // Bring the control on screen and find what a finger would land on at its centre.
  const aim = (el) => {
    if (!canTap(el)) return null;
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    const r = box(el);
    if (!r) return null;
    const x = Math.min(Math.max(r.left + r.width / 2, 1), innerWidth - 2);
    const y = Math.min(Math.max(r.top + r.height / 2, 1), innerHeight - 2);
    const hit = document.elementFromPoint(x, y);
    if (!hit) return null;
    const link = hit.closest("a[href]");
    if (link && link.getAttribute("href") !== "#") return null; // a real link leaves the page
    const b = hit.closest("button,input");
    if (b && b.form && (b.type === "submit" || b.type === "image")) return null; // would post a form
    return hit;
  };
  // Tap it. The picture is taken AFTER the scroll, so a sticky bar that moves with the scroll
  // is not mistaken for a change the tap made. Returns null when it cannot be tapped.
  const tap = (el) => {
    const hit = aim(el);
    if (!hit) return null;
    const before = picture();
    hit.click();
    settle();
    return { changed: picture() !== before };
  };
  const radioOf = (c) => { const r = c.tagName === "INPUT" ? c : c.control; return r && r.type === "radio" ? r : null; };
  const seen = new Set(), tried = new Set(), worked = new Set();
  let taps = 0, capped = false;
  // From the state it starts in, tap each control once. A tap that shows text not seen before
  // opens a new state: walk the controls that state adds (the Next label inside an open step).
  const explore = (list, depth) => {
    const base = snap();
    const open = new Set(ctl.filter(canTap));
    for (const c of list) {
      if (taps >= MAX_TAPS) { capped = true; break; }
      restore(base);
      const first = tap(c);
      if (!first) continue;
      taps++;
      tried.add(c);
      let changed = first.changed;
      const r = radioOf(c);
      if (!changed && r && r.checked) {
        // The label of the radio that is already on: pick another one of its group, then come back.
        for (const p of ctl) {
          const pr = radioOf(p);
          if (p === c || !pr || pr === r || pr.name !== r.name || pr.form !== r.form || !tap(p)) continue;
          const back = tap(c);
          changed = !!back && back.changed;
          taps += 2;
          break;
        }
      }
      if (changed) worked.add(c);
      let fresh = false;
      shown().forEach((v, i) => { if (v && !seen.has(i)) { seen.add(i); fresh = true; } });
      if (fresh && depth < MAX_DEPTH) explore(ctl.filter((k) => !open.has(k) && canTap(k)), depth + 1);
    }
    restore(base);
  };
  settle();
  let chars = 0;
  shown().forEach((v, i) => { if (v) { seen.add(i); chars += norm(texts[i].nodeValue).length; } });
  explore(ctl, 0);
  scrollTo(0, 0);
  return JSON.stringify({
    texts: texts.length, lost: texts.filter((n, i) => !seen.has(i)).map((n) => norm(n.nodeValue)),
    controls: tried.size, dead: [...tried].filter((c) => !worked.has(c)).map(name), taps, capped, chars,
    reach: [...new Set(texts.filter((n, i) => seen.has(i)).map((n) => norm(n.nodeValue)))],
  });
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const full = args.includes("--full");
  const pos = args.filter((a) => !a.startsWith("--"));
  const bad = args.filter((a) => a.startsWith("--") && a !== "--full");
  if (!pos.length || pos.length > 2 || bad.length) {
    console.error("usage: node page-check.mjs <page.html> [shot.png] [--full]");
    process.exit(2);
  }
  const [page, shot = page.replace(/\.html?$/i, "") + ".phone.png"] = pos;
  let html, size;
  try {
    html = readFileSync(page, "utf8");
    size = statSync(page).size;
  } catch (e) {
    console.error(`page-check: cannot read ${page}: ${e.message}`);
    process.exit(2);
  }
  const fails = staticChecks(html);
  if (size > 2 * 1024 * 1024) fails.push(`file is ${(size / 1048576).toFixed(1)} MB (limit 2 MB)`);
  let shotInfo = "no screenshot";
  try {
    const r = await renderToPng(page, shot, { width: 390, scale: 3, mobile: true, height: full ? undefined : 844 });
    for (const e of r.jsErrors) fails.push(`page error: ${e}`);
    shotInfo = `${shot} ${r.width}x${r.height}${r.clipped ? " (clipped)" : ""}`;
  } catch (e) {
    fails.push(`render failed: ${e.message}`);
  }
  // Tap test: every control that declares aria-expanded must open when tapped, and every
  // <details> must open. Runs in its own render so the screenshot shows the page as it loads.
  let tapInfo = "no tap controls";
  let withScripts = null; // the texts the page holds while its scripts run
  try {
    const tap = await renderToPng(page, shot.replace(/\.png$/i, "") + ".tap-test.png", {
      width: 390, scale: 1, mobile: true, height: 844, trackRequests: true,
      collect: `(() => {
        const ctl = Array.from(document.querySelectorAll('[aria-expanded]'));
        let ok = 0;
        for (const el of ctl) {
          if (el.getAttribute('aria-expanded') === 'true') el.click();
          el.click();
          if (el.getAttribute('aria-expanded') === 'true') ok++;
        }
        const det = Array.from(document.querySelectorAll('details'));
        let dok = 0;
        for (const d of det) {
          const sum = d.querySelector('summary');
          if (d.open) sum?.click();
          sum?.click();
          if (d.open) dok++;
        }
        const txt = ((document.body && document.body.innerText) || '').trim().length;
        const texts = [...new Set((${pageTexts.toString()})().map((n) => n.nodeValue.replace(/\\s+/g, ' ').trim()))];
        return JSON.stringify({ ctl: ctl.length, ok, det: det.length, dok, txt, texts });
      })()`,
    });
    const t = JSON.parse(tap.collected || "{}");
    if (t.ok < t.ctl) fails.push(`${t.ctl - t.ok} of ${t.ctl} aria-expanded controls did not open on tap`);
    if (t.dok < t.det) fails.push(`${t.det - t.dok} of ${t.det} <details> sections did not open on tap`);
    // A splice that lands inside a comment renders a blank page that passes every other check.
    if (!(t.txt > 0)) fails.push(`the page shows ${t.txt ?? 0} characters of visible text (a blank page; check the HTML splice)`);
    for (const e of tap.jsErrors) fails.push(`page error during the tap test: ${e}`);
    // Runtime proof of self-containment: every request the page made, on load and on tap.
    const self = pathToFileURL(resolve(page)).href;
    const remote = (tap.requests || []).filter((u) => u.split("#")[0] !== self && !/^(data|blob|about):/i.test(u));
    for (const u of [...new Set(remote)]) fails.push(`the page made a network request: ${u}`);
    tapInfo = `${t.ok} of ${t.ctl} tap controls and ${t.dok} of ${t.det} sections open`;
    withScripts = t.texts || null;
    try { (await import("node:fs")).rmSync(shot.replace(/\.png$/i, "") + ".tap-test.png", { force: true }); } catch {}
  } catch (e) {
    fails.push(`tap test failed: ${e.message}`);
  }
  // Scripts off: the same page as Telegram's viewer on iPhone loads it, walked by taps alone.
  // This load also takes the final screenshot, so the phone view is the one he will see.
  let offInfo = "scripts off: not checked";
  try {
    const off = await renderToPng(page, shot, {
      width: 390, scale: 3, mobile: true, height: full ? undefined : 844, scriptsOff: true, trackRequests: true,
      collect: `(${scriptsOffWalk.toString()})(${pageTexts.toString()}, 800)`,
    });
    for (const e of off.jsErrors) fails.push(`scripts off: ${e}`);
    if (!off.collected) throw new Error("the walk returned nothing");
    const w = JSON.parse(off.collected);
    const quote = (list) => list.slice(0, 3).map((x) => JSON.stringify(x.length > 60 ? x.slice(0, 57) + "..." : x)).join(", ") + (list.length > 3 ? ` and ${list.length - 3} more` : "");
    if (!(w.chars > 0)) fails.push(`scripts off: the page shows ${w.chars ?? 0} characters of visible text`);
    if (w.lost?.length) fails.push(`scripts off: ${w.lost.length} of ${w.texts} texts cannot be reached by taps alone: ${quote(w.lost)}`);
    if (w.dead?.length) fails.push(`scripts off: ${w.dead.length} of ${w.controls} tap controls do nothing: ${w.dead.slice(0, 3).join("; ")}${w.dead.length > 3 ? ` and ${w.dead.length - 3} more` : ""}`);
    const reach = new Set(w.reach || []);
    const only = (withScripts || []).filter((x) => !reach.has(x) && !(w.lost || []).includes(x));
    if (only.length) fails.push(`scripts off: ${only.length} texts exist only when scripts run: ${quote(only)}`);
    if (w.capped) fails.push(`scripts off: the walk stopped at ${w.taps} taps before it tried every control`);
    const self = pathToFileURL(resolve(page)).href;
    for (const u of new Set((off.requests || []).filter((x) => x.split("#")[0] !== self && !/^(data|blob|about):/i.test(x)))) fails.push(`scripts off: the page made a network request: ${u}`);
    offInfo = `scripts off: ${w.texts - w.lost.length} of ${w.texts} texts reachable and ${w.controls - w.dead.length} of ${w.controls} tap controls respond`;
    shotInfo = `${shot} ${off.width}x${off.height}${off.clipped ? " (clipped)" : ""} (scripts off)`;
  } catch (e) {
    fails.push(`scripts-off walk failed: ${e.message}`);
  }
  for (const f of fails) console.error(`page-check: FAIL ${f}`);
  console.log(`page-check: ${fails.length ? `${fails.length} failures` : "PASS"} ${page} (${(size / 1024).toFixed(0)} KB), ${tapInfo}, ${offInfo}, screenshot ${shotInfo}`);
  process.exit(fails.length ? 1 : 0);
}
