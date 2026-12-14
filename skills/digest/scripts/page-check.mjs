#!/usr/bin/env node
// page-check.mjs: gate a rung 3 HTML page before it goes to the reader, then take its phone screenshot.
//
// Usage:
//   node page-check.mjs <page.html> [shot.png] [--full]
//   node page-check.mjs --layout-only <page.html | http(s)://url>
//       only the layout check below, for ANY HTML deliverable (an app page on a dev server too),
//       run before the first review (brief-sections/layout-check.md); exit 0 clean, 1 overflow
//       or a page that did not load; an ellipsis or a line clamp is a NOTE here, not a failure
//
// Checks (each failure is printed; any failure means exit 1):
//   self-contained   no script, link, img, image, source, video, audio, object, use, form or
//                    input that points at a web address OR at a sibling file (data: and #ids only),
//                    no CSS url() or @import outside the page, and no <iframe> at all.
//                    Plain <a href> links are allowed: they are navigation.
//   phone viewport   a <meta name="viewport" content="width=device-width ..."> tag
//   no dashes        no em or en dash in the visible text (the house style)
//   size             under 2 MB (it travels as one file)
//   runs clean       renders in headless Chrome at 390 px, scale 3, touch on, with no page errors
//   taps work        every [aria-expanded] control and every <details> opens when tapped
//   no network       on load and on tap, the page requests nothing but itself and data: URLs
//   scripts off      loaded once more at 390 px with JavaScript DISABLED (some chat app
//                    viewers on iPhone run CSS and block scripts) and walked by taps
//                    alone: every text must show in some state the taps reach, every tap control
//                    must change what is shown, and no text or picture (<img>, SVG <image>, a
//                    url() background) may exist only when scripts run.
//                    A script may stay as an extra: what it needs carries `hidden` and
//                    `data-js-extra`, so it is out of the page when scripts are off.
//   layout           at 390 px (phone) and 1280 px (desktop): no sideways page scroll, no text
//                    spilling past its own box, and none partly cut off by an ancestor that
//                    hides its overflow (an ellipsis, a line clamp, a fixed height). A box
//                    that scrolls is fine; a fully hidden state (closed accordion or details,
//                    sr-only) is the scripts-off walk's business; pictures are not judged;
//                    [data-layout-ok] skips a subtree placed out of its box on purpose.
//                    (the first measurement of a new layout was the
//                    reviewer's screenshot, a round each.)
// The screenshot is the first phone screen (390x844 at 3x) of the scripts-off load, with CSS
// motion run to its end; --full captures the whole page.
// Stamp: on PASS it writes <page.html>.pagecheck.json next to the page, holding the sha256 of the
// bytes it checked; on FAIL it removes that file. A sender can refuse an
// HTML page unless the stamp matches the page's bytes, so an edit after the
// check needs a new run.
// Exit codes: 0 pass, 1 a check failed, 2 bad usage or missing file.
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { renderToPng } from "./render.mjs";

const CHECKS = ["self-contained", "phone viewport", "no dashes", "size", "runs clean", "taps work", "no network", "scripts off", "layout"];
export const LAYOUT_WIDTHS = [390, 1280];
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

export function staticChecks(html) {
  const fails = [];
  html = html.replace(/<!--[\s\S]*?-->/g, " "); // a commented-out tag is not part of the page
  // The page travels alone as one file, so anything it points at must be inside it:
  // a web address AND a sibling file both break.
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
    .replace(/&mdash;|&#8212;|&#x2014;/gi, "\u2014")
    .replace(/&ndash;|&#8211;|&#x2013;/gi, "\u2013");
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

// The pictures a reader is meant to see: <img> and SVG <image> with a source, and every element
// with a url() background (open or closed, since a computed style exists either way). Runs inside
// the page with scripts on and off; more with scripts on means a script builds them, and some
// iPhone viewers then show none.
function pageImages() {
  if (!document.body) return 0;
  let n = 0;
  for (const el of [document.documentElement, document.body, ...document.body.querySelectorAll("*")]) {
    if (el.closest("template,noscript,[data-js-extra]")) continue;
    const tag = el.tagName.toLowerCase();
    if (tag === "img" ? !!(el.currentSrc || el.getAttribute("src"))
      : tag === "image" ? !!(el.getAttribute("href") || el.getAttribute("xlink:href"))
        : /url\(/.test(getComputedStyle(el).backgroundImage)) n++;
  }
  return n;
}

// The layout check. Runs inside the page; returns a JSON list of {kind, text} (at most 12):
// kind "overflow" (a sideways page, text spilling past its box, text cut by a fixed size) or
// "truncate" (an ellipsis or a line clamp cut it: deliberate in an app's list rows, a failure in a
// digest page). Text is measured by its line boxes (Range.getClientRects). Pictures are not
// judged: a full bleed image, a corner badge or a cropped cover is placed out of its box on
// purpose. Anything under [data-layout-ok] is skipped, and so is what a
// closed <details> or a fully hidden state holds (the scripts-off walk covers reachability).
function pageOverflow() {
  // Failures and notes have their own caps, so twelve deliberate ellipses never hide a real
  // failure further down the page.
  const out = [], counts = { overflow: 0, truncate: 0 };
  const add = (kind, text) => { if (counts[kind] < 12) { counts[kind]++; out.push({ kind, text }); } };
  const root = document.documentElement;
  if (!document.body) return JSON.stringify(out);
  function name(el) {
    const t = (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
    const cls = typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/)[0] : "";
    return el.tagName.toLowerCase() + (el.id ? "#" + el.id : cls) + (t ? ` "${t.slice(0, 40)}"` : "");
  }
  if (root.scrollWidth > root.clientWidth + 1) {
    let widest = null, right = 0;
    for (const el of document.body.querySelectorAll("*")) {
      const r = el.getBoundingClientRect();
      if (r.right > right + 0.5 && r.width > 0 && getComputedStyle(el).position !== "fixed") { right = r.right; widest = el; }
    }
    add("overflow", `the page is ${root.scrollWidth} px wide in a ${root.clientWidth} px window (sideways scroll)` +
      (widest ? `; widest: ${name(widest)} reaches ${Math.round(right)} px` : ""));
  }
  const seeable = (el) => !el.checkVisibility || el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  // Text a closed <details> holds outside its summary returns line boxes though nobody sees it.
  const closedAway = (el) => {
    const d = el.closest("details:not([open])");
    if (!d) return false;
    const sum = d.querySelector(":scope > summary");
    return !(sum && sum.contains(el));
  };
  const ax = (cs, a) => (a === "x" ? cs.overflowX : cs.overflowY);
  const scrolls = (cs, a) => /auto|scroll/.test(ax(cs, a));
  const clips = (cs, a) => /hidden|clip/.test(ax(cs, a));
  const boxOf = (el) => {
    for (let p = el; p && p !== root; p = p.parentElement) {
      if (p instanceof SVGElement && p.tagName.toLowerCase() !== "svg") continue;
      const d = getComputedStyle(p).display;
      if (d !== "inline" && d !== "contents") return p;
    }
    return document.body;
  };
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let n = tw.nextNode(); n && counts.overflow < 12; n = tw.nextNode()) {
    const el = n.parentElement;
    if (!n.nodeValue.trim() || !el || el.closest("script,style,template,title,noscript,[data-layout-ok]")) continue;
    if (!seeable(el) || closedAway(el)) continue;
    range.selectNodeContents(n);
    const rects = [...range.getClientRects()].filter((r) => r.width >= 1 && r.height >= 1);
    if (!rects.length) continue;
    const what = `text "${n.nodeValue.replace(/\s+/g, " ").trim().slice(0, 40)}"`;
    const tolY = Math.max(1, 0.35 * parseFloat(getComputedStyle(el).fontSize || "16"));
    const box = boxOf(el);
    const bcs = getComputedStyle(box), br = box.getBoundingClientRect();
    let reported = false;
    // 1. spilling past its own box (a box that clips or scrolls is judged by 2 instead)
    for (const a of ["x", "y"]) {
      if (reported || clips(bcs, a) || scrolls(bcs, a) || box === document.body) continue;
      const tol = a === "x" ? 1 : tolY;
      const over = Math.max(0, ...rects.map((r) => (a === "x" ? Math.max(r.right - br.right, br.left - r.left) : Math.max(r.bottom - br.bottom, br.top - r.top))));
      if (over > tol) {
        reported = true;
        add("overflow", `${what} spills ${Math.round(over)} px ${a === "x" ? "sideways" : "below or above"} out of its box ${name(box)} (${Math.round(br.width)}x${Math.round(br.height)} px)`);
      }
    }
    if (reported) continue;
    // 2. partly cut off by an ancestor that hides its overflow (a box that scrolls lets you reach it)
    // Judged by what the reader loses. Per axis, the walk up stops at a box that
    // REALLY scrolls on that axis, measured by its scroll range, not read from its style
    // (`overflow-x:auto` computes `overflow-y:auto` on a box with nothing to scroll). A cut by an ellipsis or a line clamp is a NOTE; a
    // cut by any other clipping box counts only when it removes more than the tolerance beyond
    // what the clamps already removed (an app shell's 1 px over a clamped row is no cut).
    const isClamp = (c) => { const cs = getComputedStyle(c); return cs.textOverflow === "ellipsis" || (cs.webkitLineClamp && cs.webkitLineClamp !== "none"); };
    let anyShown = false, byClamp = false, byOther = null;
    for (const r0 of rects) {
      const all = [r0.left, r0.top, r0.right, r0.bottom], clampOnly = all.slice();
      let stopX = false, stopY = false, cutBy = null;
      for (let p = el; p && p !== root && !(stopX && stopY); p = p.parentElement) {
        const cs = getComputedStyle(p);
        const cx = !stopX && clips(cs, "x"), cy = !stopY && clips(cs, "y");
        if (cx || cy) {
          const pr = p.getBoundingClientRect();
          const clamp = isClamp(p);
          const before = all.join();
          for (const box of clamp ? [all, clampOnly] : [all]) {
            if (cx) { box[0] = Math.max(box[0], pr.left); box[2] = Math.min(box[2], pr.right); }
            if (cy) { box[1] = Math.max(box[1], pr.top); box[3] = Math.min(box[3], pr.bottom); }
          }
          // name the first box after whose clip the loss beyond the clamps passes the tolerance:
          // the box that made the cut, not one that trimmed a pixel (qa rounds 4 and 5, LOW)
          if (!clamp && !cutBy && all.join() !== before
              && ((all[2] - all[0]) < (clampOnly[2] - clampOnly[0]) - 1 || (all[3] - all[1]) < (clampOnly[3] - clampOnly[1]) - tolY)) cutBy = p;
        }
        if (scrolls(cs, "x") && p.scrollWidth > p.clientWidth + 1) stopX = true;
        if (scrolls(cs, "y") && p.scrollHeight > p.clientHeight + 1) stopY = true;
      }
      const w = all[2] - all[0], h = all[3] - all[1];
      const cw = clampOnly[2] - clampOnly[0], ch = clampOnly[3] - clampOnly[1];
      if (w >= 2 && h >= 2) anyShown = true;
      if (cw < r0.width - 1 || ch < r0.height - tolY) byClamp = true;
      if ((w < cw - 1 || h < ch - tolY) && !byOther) byOther = cutBy;
    }
    if (anyShown && (byOther || byClamp)) {
      let clamper = null;
      for (let p = el; p && p !== root && !clamper; p = p.parentElement) if (isClamp(p) && clips(getComputedStyle(p), "x")) clamper = p;
      const shown = byOther || clamper;
      add(byOther ? "overflow" : "truncate", `${what} is cut off by ${shown ? name(shown) : "an ancestor"} (` +
        (byOther ? "overflow hidden with a fixed size" : "an ellipsis or a line clamp") + ")");
    }
  }
  return JSON.stringify(out);
}

// Run the layout check at both widths: [{kind, text: "<width> px: <problem>"}]. A page that did
// not load (a refused connection, an HTTP error) is one "overflow" entry: it was never measured
//.
export async function layoutProblems(page, shotBase) {
  const found = [];
  const web = /^https?:\/\//i.test(page);
  for (const width of LAYOUT_WIDTHS) {
    const r = await renderToPng(page, `${shotBase}.layout-${width}.png`, {
      width, scale: 1, mobile: width < 600, height: width < 600 ? 844 : 900,
      collect: `(${pageOverflow.toString()})()`,
    });
    try { rmSync(`${shotBase}.layout-${width}.png`, { force: true }); } catch {}
    if (r.navError) { found.push({ kind: "overflow", text: `${width} px: the page did not load (${r.navError}); nothing was measured` }); continue; }
    if (web && !(r.status >= 200 && r.status < 400)) {
      found.push({ kind: "overflow", text: `${width} px: the page answered HTTP ${r.status || "nothing"}; nothing was measured` });
      continue;
    }
    if (!r.collected) { found.push({ kind: "overflow", text: `${width} px: the layout check returned nothing` }); continue; }
    for (const p of JSON.parse(r.collected)) found.push({ kind: p.kind, text: `${width} px: ${p.text}` });
  }
  return found;
}

// The scripts-off walk. Runs inside the page through DevTools while the page's own scripts are
// disabled, so it is one plain synchronous function: no promise settles in that mode.
// A tap is a hit test at the control's centre, then a click on whatever element is there (the
// control, or something that covers it). The browser's own behaviour does the rest: a summary
// opens its details, a label sets its input.
function scriptsOffWalk(pageTexts, MAX_TAPS, pageImages) {
  const MAX_DEPTH = 24;
  const norm = (t) => t.replace(/\s+/g, " ").trim();
  const texts = pageTexts();
  if (!document.body) return JSON.stringify({ texts: 0, lost: [], controls: 0, dead: [], taps: 0, chars: 0, reach: [], images: 0 });
  const images = pageImages();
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
    // An SVG shape has no click(); a finger on it taps the HTML element that holds it.
    let target = hit;
    while (target && typeof target.click !== "function") target = target.parentElement;
    if (!target) return null;
    const before = picture();
    target.click();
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
    reach: [...new Set(texts.filter((n, i) => seen.has(i)).map((n) => norm(n.nodeValue)))], images,
  });
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const full = args.includes("--full");
  const layoutOnly = args.includes("--layout-only");
  const pos = args.filter((a) => !a.startsWith("--"));
  const bad = args.filter((a) => a.startsWith("--") && a !== "--full" && a !== "--layout-only");
  if (!pos.length || pos.length > 2 || bad.length || (layoutOnly && pos.length !== 1)) {
    console.error("usage: node page-check.mjs <page.html> [shot.png] [--full]\n       node page-check.mjs --layout-only <page.html | http(s)://url>");
    process.exit(2);
  }
  if (layoutOnly) {
    const target = pos[0];
    const web = /^https?:\/\//i.test(target);
    if (!web) { try { readFileSync(target); } catch (e) { console.error(`page-check: cannot read ${target}: ${e.message}`); process.exit(2); } }
    const base = (await import("node:os")).tmpdir() + `/page-check-${process.pid}`;
    let problems;
    try {
      problems = await layoutProblems(target, base);
    } catch (e) {
      console.error(`page-check: FAIL layout check could not run: ${e.message}`);
      process.exit(1);
    }
    // In an app page an ellipsis or a line clamp is usually deliberate: listed, not failed.
    const failing = problems.filter((p) => p.kind !== "truncate");
    for (const p of problems) console.error(`page-check: ${p.kind === "truncate" ? "NOTE truncated" : "FAIL layout"} ${p.text}`);
    console.log(`page-check: layout ${failing.length ? `${failing.length} problems` : "PASS"}` +
      `${problems.length > failing.length ? ` (${problems.length - failing.length} truncated texts noted)` : ""} ${target} at ${LAYOUT_WIDTHS.join(" and ")} px`);
    process.exit(failing.length ? 1 : 0);
  }
  const [page, shot = page.replace(/\.html?$/i, "") + ".phone.png"] = pos;
  let html, size, bytes;
  try {
    bytes = readFileSync(page);
    html = bytes.toString("utf8");
    size = bytes.length;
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
  let imagesWithScripts = null; // the pictures it holds on load while its scripts run
  try {
    const tap = await renderToPng(page, shot.replace(/\.png$/i, "") + ".tap-test.png", {
      width: 390, scale: 1, mobile: true, height: 844, trackRequests: true,
      collect: `(() => {
        const imgs = (${pageImages.toString()})();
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
        return JSON.stringify({ ctl: ctl.length, ok, det: det.length, dok, txt, texts, imgs });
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
    imagesWithScripts = Number.isInteger(t.imgs) ? t.imgs : null;
    try { (await import("node:fs")).rmSync(shot.replace(/\.png$/i, "") + ".tap-test.png", { force: true }); } catch {}
  } catch (e) {
    fails.push(`tap test failed: ${e.message}`);
  }
  // Scripts off: the same page as a viewer that blocks scripts loads it, walked by taps alone.
  // This load also takes the final screenshot, so the phone view is the one the reader will see.
  let offInfo = "scripts off: not checked";
  try {
    const off = await renderToPng(page, shot, {
      width: 390, scale: 3, mobile: true, height: full ? undefined : 844, scriptsOff: true, trackRequests: true,
      collect: `(${scriptsOffWalk.toString()})(${pageTexts.toString()}, 800, ${pageImages.toString()})`,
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
    if (imagesWithScripts !== null && (w.images ?? 0) < imagesWithScripts) {
      fails.push(`scripts off: ${imagesWithScripts - (w.images ?? 0)} of ${imagesWithScripts} images exist only when scripts run (a script builds them, and a viewer that blocks scripts shows none)`);
    }
    if (w.capped) fails.push(`scripts off: the walk stopped at ${w.taps} taps before it tried every control`);
    const self = pathToFileURL(resolve(page)).href;
    for (const u of new Set((off.requests || []).filter((x) => x.split("#")[0] !== self && !/^(data|blob|about):/i.test(x)))) fails.push(`scripts off: the page made a network request: ${u}`);
    offInfo = `scripts off: ${w.texts - w.lost.length} of ${w.texts} texts reachable and ${w.controls - w.dead.length} of ${w.controls} tap controls respond`;
    shotInfo = `${shot} ${off.width}x${off.height}${off.clipped ? " (clipped)" : ""} (scripts off)`;
  } catch (e) {
    fails.push(`scripts-off walk failed: ${e.message}`);
  }
  // Layout: nothing spills or is cut off at the phone and the desktop width.
  let layoutInfo = "layout: not checked";
  try {
    const problems = await layoutProblems(page, shot.replace(/\.png$/i, ""));
    for (const p of problems) fails.push(`layout ${p.text}`); // a digest page is read whole: a cut text fails
    layoutInfo = problems.length ? `layout: ${problems.length} problems` : `layout clean at ${LAYOUT_WIDTHS.join(" and ")} px`;
  } catch (e) {
    fails.push(`layout check failed: ${e.message}`);
  }
  // The stamp proves these exact bytes passed. A page edited while the checks ran is not stamped,
  // and a failing run removes an old stamp, so a stamp never outlives the page it proved.
  const stamp = `${page}.pagecheck.json`;
  const digest = sha256(bytes);
  let stampInfo = "no stamp";
  if (!fails.length) {
    let now = null;
    try { now = sha256(readFileSync(page)); } catch { /* reported below */ }
    if (now !== digest) fails.push("the page changed on disk while it was checked; run page-check again");
  }
  if (!fails.length) {
    try {
      writeFileSync(stamp, JSON.stringify({ tool: "page-check.mjs", result: "PASS", page: resolve(page), sha256: digest,
        bytes: size, checked_at: new Date().toISOString(), checks: CHECKS }, null, 2) + "\n");
      stampInfo = `stamp ${stamp}`;
    } catch (e) {
      fails.push(`could not write the stamp ${stamp} (${e.message})`);
    }
  } else {
    try { rmSync(stamp, { force: true }); } catch { /* nothing to remove, or a read-only folder */ }
  }
  for (const f of fails) console.error(`page-check: FAIL ${f}`);
  console.log(`page-check: ${fails.length ? `${fails.length} failures` : "PASS"} ${page} (${(size / 1024).toFixed(0)} KB), ${tapInfo}, ${offInfo}, ${layoutInfo}, screenshot ${shotInfo}, ${stampInfo}`);
  process.exit(fails.length ? 1 : 0);
}
