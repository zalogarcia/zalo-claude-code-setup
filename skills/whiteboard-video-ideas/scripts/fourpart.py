#!/usr/bin/env python3
"""The 4 part structure of every whiteboard video: WHY, WHAT, HOW, WHAT IF (Zalo, 2026-10-05).

Shared by write-beats.py and build-pdf.py, and a check on its own:

    python3 fourpart.py <spec.json>      exit 0 pass, 1 fail (one line per problem), 2 usage

A filming plan ("kind": "plan") must carry a "part" on every beat and on every draw step:
"why", "what", "how" or "what if". An ideas spec is checked only once one of its videos carries
a part (stage 1 ideas have no beats yet). The rules, per video:
  1. every beat has a part, the parts run in order (WHY, WHAT, HOW, WHAT IF) and each of the
     4 parts has 1 to 3 beats;
  2. every draw step has a part, the draw order runs through the parts in the same order and
     each of the 4 parts has at least one step he really draws (a circled number, not "none");
  3. a circled number on a beat names a draw step of the SAME part.
The definition of the structure is ../four-part-structure.md.
"""
import json
import sys
from pathlib import Path

PARTS = ("why", "what", "how", "what if")
LABEL = {"why": "WHY", "what": "WHAT", "how": "HOW", "what if": "WHAT IF"}
GLOSS = {"why": "the problem", "what": "the idea", "how": "the steps", "what if": "the outcome"}
MAX_BEATS = 3  # per part; more than this and the video no longer fits one PDF page
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
NOT_DRAWN = (None, "", "none")


def norm(part) -> str:
    """Canonical part key, or an empty string when the value is not one of the 4 parts."""
    if not isinstance(part, str):
        return ""
    key = " ".join(part.lower().replace("_", " ").replace("-", " ").replace("?", " ").split())
    return key if key in PARTS else ""


def has_parts(spec: dict) -> bool:
    """True when the spec is a filming plan, or any beat or draw step already carries a part."""
    if spec.get("kind") == "plan":
        return True
    for v in spec.get("videos", []):
        for item in list(v.get("beats", [])) + list(v.get("draw", [])):
            if isinstance(item, dict) and "part" in item:
                return True
    return False


def grouped(items: list) -> list:
    """[(part, [items])] in the fixed part order, parts with no item left out."""
    return [(p, [i for i in items if norm(i.get("part")) == p]) for p in PARTS
            if any(norm(i.get("part")) == p for i in items)]


def _order_errors(name: str, kind: str, items: list) -> list:
    errs, last = [], 0
    for n, item in enumerate(items, 1):
        p = norm(item.get("part"))
        if not p:
            got = item.get("part")
            errs.append(f"{name}: {kind} {n} has no part (got {got!r}; use why, what, how or what if)")
            continue
        idx = PARTS.index(p)
        if idx < last:
            errs.append(f"{name}: {kind} {n} is {LABEL[p]} after {LABEL[PARTS[last]]}; "
                        "the order is WHY, WHAT, HOW, WHAT IF")
        last = max(last, idx)
    return errs


def check_video(v: dict) -> list:
    name = f"video {v.get('num', '?')} ({v.get('code', '?')})"
    beats, draw = v.get("beats", []), v.get("draw", [])
    errs = _order_errors(name, "beat", beats) + _order_errors(name, "draw step", draw)
    for p in PARTS:
        n = sum(1 for b in beats if norm(b.get("part")) == p)
        if n == 0:
            errs.append(f"{name}: no {LABEL[p]} beat (each of the 4 parts needs at least 1)")
        elif n > MAX_BEATS:
            errs.append(f"{name}: {n} {LABEL[p]} beats (at most {MAX_BEATS} per part)")
        drawn = [d for d in draw if norm(d.get("part")) == p and d.get("step") not in NOT_DRAWN]
        if not drawn:
            errs.append(f"{name}: no draw step in {LABEL[p]} (he draws at least one thing in each part)")
    step_part = {d.get("step"): norm(d.get("part")) for d in draw if d.get("step") not in NOT_DRAWN}
    for n, b in enumerate(beats, 1):
        bp = norm(b.get("part"))
        for ch in b.get("s", "") or "":
            if ch not in CIRCLED or not bp:
                continue
            if ch not in step_part:
                errs.append(f"{name}: beat {n} points at step {ch}, which is not in the draw order")
            elif step_part[ch] and step_part[ch] != bp:
                errs.append(f"{name}: beat {n} is {LABEL[bp]} but its step {ch} is drawn in {LABEL[step_part[ch]]}")
    return errs


def check(spec: dict) -> list:
    """Every problem as one line; an empty list means the spec follows the 4 parts."""
    if not has_parts(spec):
        return []
    errs = []
    for v in spec.get("videos", []):
        errs += check_video(v)
    return errs


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    if not path.exists():
        print(f"FAILED: no spec at {path}", file=sys.stderr)
        return 2
    spec = json.loads(path.read_text())
    if not has_parts(spec):
        print(f"SKIPPED: {path.name} is not a filming plan and carries no parts yet")
        return 0
    errs = check(spec)
    if errs:
        for line in errs:
            print(f"FAILED: {line}", file=sys.stderr)
        print(f"4 PART CHECK FAILED: {len(errs)} problem(s) in {path.name}", file=sys.stderr)
        return 1
    n = len(spec.get("videos", []))
    print(f"4 PART CHECK PASSED: {n} of {n} videos in {path.name} have WHY, WHAT, HOW and WHAT IF, "
          "in beats and in the draw order")
    return 0


if __name__ == "__main__":
    sys.exit(main())
