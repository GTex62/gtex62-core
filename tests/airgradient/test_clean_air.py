#!/usr/bin/env python3
"""Tests for providers/airgradient/clean_air.py with made-up numbers.

    python3 tests/airgradient/test_clean_air.py
"""
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(CORE / "providers" / "airgradient"))
import clean_air as ca  # noqa: E402

FAILURES = []


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


def idx25(c):
    return ca.sub_index(c, ca.PM25, 10)


def idx10(c):
    return ca.sub_index(c, ca.PM10, 1)


def samples(pm25, pm10=None, minutes=10, now=10_000):
    out = []
    for ago in range(minutes, -1, -1):
        out = ca.push(out, now - ago * 60, pm25, pm10, 10)
    return out


# --- the breakpoints (40 CFR 58 App. G Table 2, 2024) -------------------------------------------------------------------
check("PM2.5 4.3 is 24, the worked example", idx25(4.3) == 24, str(idx25(4.3)))
check("PM2.5 0 is 0", idx25(0) == 0)
check("PM2.5 band edges", [idx25(c) for c in (9.0, 9.1, 35.4, 35.5, 55.4, 55.5, 125.4, 125.5, 225.4, 225.5, 325.4)]
      == [50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500],
      str([idx25(c) for c in (9.0, 9.1, 35.4, 35.5, 55.4, 55.5, 125.4, 125.5, 225.4, 225.5, 325.4)]))
check("PM2.5 is truncated to 0.1 like the EPA does: 9.05 is still Good", idx25(9.05) == 50, str(idx25(9.05)))
check("PM2.5 above the table stays at 500", idx25(999) == 500)
check("PM2.5 negative reads as 0", idx25(-1.5) == 0)
check("PM10 band edges", [idx10(c) for c in (0, 54, 55, 154, 155, 254, 255, 354, 355, 424, 425, 604)]
      == [0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500],
      str([idx10(c) for c in (0, 54, 55, 154, 155, 254, 255, 354, 355, 424, 425, 604)]))
check("PM10 above the table stays at 500", idx10(5000) == 500)
check("no number, no index", idx25(None) is None and idx10("x") is None and idx25(float("nan")) is None)

# --- a side's index -----------------------------------------------------------------------------------------------------
check("the larger sub-index wins: PM10 200 beats PM2.5 3", ca.index(3, 200) == idx10(200) and idx10(200) > idx25(3))
check("PM2.5 usually dominates", ca.index(30, 40) == idx25(30), str(ca.index(30, 40)))
check("without PM10 a side is its PM2.5 index", ca.index(30, None) == idx25(30) and ca.index(30, 500, False) == idx25(30))
check("without PM2.5 there is no index, even with PM10", ca.index(None, 100) is None)

# --- smoothing ----------------------------------------------------------------------------------------------------------
s = ca.push([], 1000, 5.0, 8.0, 10)
s = ca.push(s, 1060, 7.0, None, 10)
check("push keeps readings and rounds them", s == [[1000, 5.0, 8.0], [1060, 7.0, None]], str(s))
s = ca.push(s, 1000 + 11 * 60, 1.0, 1.0, 10)
check("readings older than the window drop out", [x[0] for x in s] == [1060, 1660], str(s))
check("garbage in the saved state is ignored", ca.push("x", 5, 1, 1, 10) == [[5, 1.0, 1.0]]
      and ca.push([[1], None, "a", [1, 2, 3, 4]], 5, 1, 1, 10) == [[5, 1.0, 1.0]])
spike = samples(2.0, 3.0)
spike = ca.push(spike, 10_000 + 30, 60.0, 80.0, 10)
block = ca.compute(spike, 4.0, 5.0, True)
check("one spike is averaged into ten minutes, not drawn at full height", abs(block["position"]) < 1 and block["indoor"] < idx25(60),
      str(block))

# --- the block ----------------------------------------------------------------------------------------------------------
b = ca.compute(samples(0.0, 0.0), 4.3, 3.0, True)
check("clean inside, a little dirtier outside: marker left of center", b["state"] == "ok" and b["indoor"] == 0
      and b["outdoor"] == 24 and b["delta"] == -24 and b["position"] == -0.48, str(b))
b = ca.compute(samples(50.0, 60.0), 5.0, 6.0, True)
check("dirtier inside: marker right of center", b["position"] > 0 and b["delta"] > 0, str(b))
b = ca.compute(samples(4.0, 4.0), 4.0, 4.0, True)
check("equal sides park at the center", b["position"] == 0.0 and b["delta"] == 0 and not b["saturated"], str(b))
b = ca.compute(samples(4.0, 4.0), 4.5, 4.5, True)
check("a difference under the deadband reads 0 but the delta is reported", b["position"] == 0.0 and b["delta"] != 0
      and abs(b["delta"]) < ca.DEFAULTS["deadband"], str(b))
b = ca.compute(samples(0.0, 0.0), 6.0, 6.0, True)
check("a difference past the deadband moves the marker in proportion", b["delta"] == -33 and b["position"] == -0.66, str(b))
b = ca.compute(samples(5.0, 5.0), 100.0, 100.0, True)
check("smoke outside: full deflection, saturated, the sub-indices still say how much", b["position"] == -1.0
      and b["saturated"] and b["outdoor"] > 150 and b["delta"] < -100, str(b))
b = ca.compute(samples(100.0, 100.0), 4.0, 4.0, True)
check("smoke inside: full deflection the other way", b["position"] == 1.0 and b["saturated"], str(b))
b = ca.compute(samples(0.0, 0.0), 4.3, 3.0, True, {"full_scale": 100, "deadband": 30})
check("the scale and the deadband come from the configuration", b["position"] == 0.0 and b["full_scale"] == 100
      and b["deadband"] == 30, str(b))

b = ca.compute(samples(0.0, 0.0), 4.3, 3.0, False)
check("old outdoor data is stale: the values stay, no position", b["state"] == "stale" and b["position"] == 0.0
      and b["indoor"] == 0 and b["outdoor"] == 24 and not b["saturated"], str(b))
check("no outdoor PM2.5 is missing", ca.compute(samples(1.0, 1.0), None, 5.0, True)["state"] == "missing")
check("no indoor PM2.5 is missing", ca.compute(samples(None, 3.0), 4.0, 5.0, True)["state"] == "missing"
      and ca.compute([], 4.0, 5.0, True)["state"] == "missing" and ca.compute(None, 4.0, 5.0, True)["state"] == "missing")
b = ca.compute(samples(1.0, 1.0), None, None, True)
check("a missing block still carries the thresholds and a centered position", b["position"] == 0.0 and b["delta"] is None
      and b["full_scale"] == 50 and b["deadband"] == 5, str(b))

# PM10 counts only when both sides have it
b = ca.compute(samples(5.0, 300.0), 5.0, None, True)
check("outdoor PM10 missing: indoor PM10 is not held against it", b["state"] == "ok" and b["delta"] == 0, str(b))
b = ca.compute(samples(5.0, 300.0), 5.0, 10.0, True)
check("both PM10 present: a dirty indoor PM10 shows", b["delta"] > 0, str(b))
b = ca.compute(samples(5.0, None), 5.0, 300.0, True)
check("indoor PM10 missing: outdoor PM10 is not held against it", b["delta"] == 0, str(b))

# --- configuration ------------------------------------------------------------------------------------------------------
check("defaults", ca.config(None) == {**ca.DEFAULTS, "enabled": True}, str(ca.config(None)))
cfg = ca.config({"full_scale": 80, "deadband": 3, "window_min": 5, "enabled": False})
check("profile values override", cfg == {"full_scale": 80.0, "deadband": 3.0, "window_min": 5.0, "enabled": False}, str(cfg))
check("bad values fall back", ca.config({"full_scale": "x", "deadband": -1, "window_min": True, "enabled": "no"})
      == {**ca.DEFAULTS, "enabled": True})

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: " + "; ".join(FAILURES))
    sys.exit(1)
print("all clean_air tests passed")
