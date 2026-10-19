#!/usr/bin/env python3
"""Tests for fourpart.py, the WHY, WHAT, HOW, WHAT IF check.

Usage: python3 fourpart.test.py      exit 0 when every case passes

The good plan is ../example-plan-spec.json. The bad plan on disk is
../fixtures/plan-missing-what-if.json; the other bad plans are built in memory from the good one.
No board is generated and no PDF is rendered: the two scripts must refuse a bad plan before that.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import fourpart  # noqa: E402

GOOD = SKILL / "example-plan-spec.json"
BAD = SKILL / "fixtures" / "plan-missing-what-if.json"
results = []


def case(name: str, ok: bool, detail: str = "") -> None:
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""))


def run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HERE / script), *args], capture_output=True, text=True, check=False)


def mutated(fn) -> list:
    spec = copy.deepcopy(good)
    fn(spec["videos"][0])
    return fourpart.check(spec)


good = json.loads(GOOD.read_text())

# 1. the good plan passes, as a function and as a command
case("good plan: check() returns no problem", fourpart.check(good) == [], str(fourpart.check(good)))
r = run("fourpart.py", str(GOOD))
case("good plan: fourpart.py exits 0 and says PASSED", r.returncode == 0 and "4 PART CHECK PASSED" in r.stdout, r.stderr)

# 2. the fixture on disk fails, and names the video and the part
r = run("fourpart.py", str(BAD))
case("fixture without WHAT IF: fourpart.py exits 1", r.returncode == 1, f"exit {r.returncode}")
case("fixture without WHAT IF: names video 7 and the WHAT IF beat", "video 7 (LF7): no WHAT IF beat" in r.stderr, r.stderr)
case("fixture without WHAT IF: names the missing draw step", "video 7 (LF7): no draw step in WHAT IF" in r.stderr, r.stderr)

# 3. both scripts refuse the fixture and write nothing
before = sorted(p.name for p in BAD.parent.iterdir())
r = run("write-beats.py", str(BAD))
case("write-beats.py refuses the fixture (exit 2)", r.returncode == 2 and "nothing was written" in r.stderr, r.stderr)
out_pdf = BAD.parent / "should-not-exist.pdf"
r = run("build-pdf.py", str(BAD), str(out_pdf))
case("build-pdf.py refuses the fixture (exit 2)", r.returncode == 2 and "no PDF was built" in r.stderr, r.stderr)
case("the refusals wrote no file", sorted(p.name for p in BAD.parent.iterdir()) == before and not out_pdf.exists())

# 4. each part, when its beats are removed, fails by name
for part in fourpart.PARTS:
    errs = mutated(lambda v, part=part: v.__setitem__("beats", [b for b in v["beats"] if b["part"] != part]))
    case(f"no {fourpart.LABEL[part]} beat fails", any(f"no {fourpart.LABEL[part]} beat" in x for x in errs), str(errs))

# 5. each part, when it has no drawn step, fails by name
for part in fourpart.PARTS:
    errs = mutated(lambda v, part=part: v.__setitem__("draw", [d for d in v["draw"] if d["part"] != part]))
    case(f"no drawn step in {fourpart.LABEL[part]} fails", any(f"no draw step in {fourpart.LABEL[part]}" in x for x in errs), str(errs))


def point_only(v):
    for d in v["draw"]:
        if d["part"] == "what if":
            d["step"] = "none"
    for b in v["beats"]:
        if b["part"] == "what if":
            b["s"] = ""


errs = mutated(point_only)
case("a part with only a point at step (\"none\") fails", any("no draw step in WHAT IF" in x for x in errs), str(errs))

# 6. a missing or unknown part on a beat or a draw step fails
errs = mutated(lambda v: v["beats"][0].pop("part"))
case("a beat with no part fails", any("beat 1 has no part" in x for x in errs), str(errs))
errs = mutated(lambda v: v["draw"][0].__setitem__("part", "intro"))
case("a draw step with an unknown part fails", any("draw step 1 has no part" in x for x in errs), str(errs))

# 7. the order is fixed
errs = mutated(lambda v: v.__setitem__("beats", list(reversed(v["beats"]))))
case("beats out of order fail", any("the order is WHY, WHAT, HOW, WHAT IF" in x and "beat" in x for x in errs), str(errs))
errs = mutated(lambda v: v.__setitem__("draw", list(reversed(v["draw"]))))
case("draw steps out of order fail", any("the order is WHY, WHAT, HOW, WHAT IF" in x and "draw step" in x for x in errs), str(errs))

# 8. at most 3 beats per part
errs = mutated(lambda v: v["beats"].extend([{"part": "what if", "t": "x", "s": ""}] * 3))
case("more than 3 beats in a part fails", any("WHAT IF beats (at most 3 per part)" in x for x in errs), str(errs))


# 9. a beat's circled number must be a draw step of the same part
def wrong_step(v):
    first_what = next(b for b in v["beats"] if b["part"] == "what")
    first_what["s"] = "①"  # step 1 is drawn in WHY


errs = mutated(wrong_step)
case("a beat pointing at another part's step fails", any("is WHAT but its step ① is drawn in WHY" in x for x in errs), str(errs))
errs = mutated(lambda v: v["beats"][0].__setitem__("s", "⑨"))
case("a beat pointing at a step that is not drawn fails", any("points at step ⑨" in x for x in errs), str(errs))

# 10. part spellings, and specs the rule does not apply to yet
case("\"WHAT IF\", \"what_if\" and \"What-If?\" all read as what if",
     [fourpart.norm(x) for x in ("WHAT IF", "what_if", "What-If?")] == ["what if"] * 3)
ideas = {"kind": "ideas", "videos": [{"num": 1, "code": "LF1", "title": "t", "hook": "h"}]}
case("a stage 1 ideas spec with no beats is not checked", fourpart.check(ideas) == [])
legacy = copy.deepcopy(good)
for v in legacy["videos"]:
    for item in v["beats"] + v["draw"]:
        item.pop("part")
case("a plan with no parts at all fails for every video",
     len({x.split(":")[0] for x in fourpart.check(legacy)}) == len(legacy["videos"]))

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
