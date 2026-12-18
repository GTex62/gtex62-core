#!/usr/bin/env python3
"""Tests for providers/airgradient/history.py and events.py with made-up data.

    python3 tests/airgradient/test_history.py

No real readings are used: every series is built here.
"""
import csv
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(CORE / "providers" / "airgradient"))
import events as ev  # noqa: E402
import history as hi  # noqa: E402

FAILURES = []


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


NOW = 1_800_000_000 - 1_800_000_000 % 300 + 240          # four minutes into a bin
M_NOW = int(NOW // 60)
T0 = (int(NOW // 300) - 287) * 300
TRIG = {"co2_ppm": 1000, "voc_index": 250, "pm25_ugm3": 12}


def series(value, minutes=range(1500, -1, -1)):
    """{minute: value}; `value` is a number or a function of "minutes ago"."""
    f = value if callable(value) else (lambda ago: value)
    return {M_NOW - ago: f(ago) for ago in minutes}


def rows(minutes=range(1500, -1, -1), **cols):
    out = []
    for ago in minutes:
        r = {"epoch": (M_NOW - ago) * 60 + 1}
        for k, v in cols.items():
            r[k] = v(ago) if callable(v) else v
        out.append(r)
    return out


def at(found, metric, kind=None):
    return [e for e in found if e["metric"] == metric and (kind is None or e["kind"] == kind)]


def detect(**kw):
    base = dict(indoor={}, indoor_present=set(range(M_NOW - 1500, M_NOW + 1)),
                outdoor_present=set(range(M_NOW - 1500, M_NOW + 1)), windows={}, plugs={}, tags=[])
    base.update(kw)
    return ev.detect(t_from=T0, now=NOW, **base)


# ---------------------------------------------------------------- events
check("a quiet day has no rows", detect(indoor={"co2_ppm": series(lambda a: 500 + a % 3)}) == []
      or all(e["kind"] == "flat" for e in detect(indoor={"co2_ppm": series(lambda a: 500 + a % 3)})))

f = detect(indoor={"voc_index": series(lambda a: 100 + (250 if 200 <= a < 220 else 0) + a % 40)})
spikes = at(f, "voc_index", "spike")
check("a 20 minute peak is one spike", len(spikes) == 1 and not at(f, "voc_index", "step_up"), str(f))
check("spike: peak value and time", spikes and 340 <= spikes[0]["to"] <= 390 and abs(NOW - spikes[0]["t"] - 210 * 60) < 1500,
      str(spikes))

f = detect(indoor={"co2_ppm": series(lambda a: 540 if a > 400 else 405 if a < 380 else 405 + (a - 380) * 135 / 20)})
steps = at(f, "co2_ppm", "step_dn")
check("a drop that holds is one STEP DN", len(steps) == 1, str(f))
check("step values and onset", steps and abs(steps[0]["from"] - 540) < 8 and abs(steps[0]["to"] - 405) < 8
      and abs(NOW - steps[0]["t"] - 395 * 60) <= 600, str(steps))
check("score is the change over the step minimum", steps and abs(steps[0]["score"] - 135 / 80) < 0.2, str(steps))

# a lower spell, a rise, then the drop: the row is dated at the drop, not at the lower spell before the rise
f = detect(indoor={"co2_ppm": series(lambda a: 495 if a > 425 else 540 if a > 400 else 415)})
steps = at(f, "co2_ppm", "step_dn")
check("a drop just after a rise is dated at the drop", len(steps) == 1 and abs(NOW - steps[0]["t"] - 400 * 60) <= 600,
      str([(e["from"], e["to"], (NOW - e["t"]) / 60) for e in steps]))

f = detect(indoor={"nox_index": series(lambda a: 9 if a < 300 else 2)})
check("NOX step up", at(f, "nox_index", "step_up") != [], str(f))
check("a change under the minimum is no row", detect(indoor={"pm25_ugm3": series(lambda a: 4.5 if a < 300 else 3)}) == [])

f = detect(indoor={"co2_ppm": series(lambda a: 500 + (a % 30 if a < 900 else 0))})
check("hours inside the noise floor are FLAT", at(f, "co2_ppm", "flat") != [], str(f))

present = {m for m in range(M_NOW - 1500, M_NOW + 1) if not M_NOW - 800 < m < M_NOW - 380}
f = detect(outdoor_present=present)
g = at(f, "outdoor", "gap")
check("outdoor hole is a GAP with its length", len(g) == 1 and 415 <= g[0]["minutes"] <= 420, str(f))
check("a 20 minute hole is not a GAP", detect(outdoor_present={m for m in present if m} | set(range(M_NOW - 800, M_NOW - 400))
                                              - set(range(M_NOW - 100, M_NOW - 80))) is not None
      and not [e for e in at(detect(outdoor_present=set(range(M_NOW - 1500, M_NOW + 1)) - set(range(M_NOW - 100, M_NOW - 80))),
                             "outdoor")])
g = at(detect(outdoor_present=set(range(M_NOW - 100, M_NOW + 1))), "outdoor", "gap")
check("a hole that started before the window is clipped to it", len(g) == 1 and abs(g[0]["t"] - T0) < 60, str(g))

hole = set(range(M_NOW - 800, M_NOW - 380))
whole_day = set(range(M_NOW - 1500, M_NOW + 1))
f = detect(outdoor_present=whole_day - hole, outdoor_covered=whole_day)
check("a hole another source covers is FILLED, with its length",
      not at(f, "outdoor", "gap") and len(at(f, "outdoor", "filled")) == 1 and 415 <= at(f, "outdoor", "filled")[0]["minutes"] <= 420, str(f))
check("FILLED ranks below a GAP", at(f, "outdoor", "filled")[0]["score"] < ev.SCORE_GAP)
f = detect(outdoor_present=whole_day - hole, outdoor_covered=whole_day - set(range(M_NOW - 500, M_NOW - 490)))
g = at(f, "outdoor", "gap")
check("one minute the fill misses keeps the whole hole a GAP", len(g) == 1 and not at(f, "outdoor", "filled")
      and 415 <= g[0]["minutes"] <= 420, str(f))
check("without outdoor_covered a hole is a GAP, as before", len(at(detect(outdoor_present=whole_day - hole), "outdoor", "gap")) == 1)
check("indoor holes are never FILLED", not at(detect(indoor_present=whole_day - hole, outdoor_covered=whole_day), "indoor", "filled")
      and len(at(detect(indoor_present=whole_day - hole, outdoor_covered=whole_day), "indoor", "gap")) == 1)

win = series(lambda a: 0 if a > 600 else 1 if a > 120 else 0)
win[M_NOW - 400] = 0                                             # a one-minute mis-tap
f = detect(windows=win)
check("window OPENED and CLOSED, mis-tap ignored", [e["kind"] for e in sorted(at(f, "windows"), key=lambda e: e["t"])]
      == ["opened", "closed"], str(f))

plug = series(lambda a: 1 if 300 <= a < 360 and not 320 <= a < 326 else 0)
f = detect(plugs={"htr": plug})
check("one plug session despite a short off spell", sorted(e["kind"] for e in at(f, "htr")) == ["off", "on"], str(f))
check("a plug running since before the data has no ON", at(detect(plugs={"hum": series(1)}), "hum") == [])

tags = [(NOW - 30000, "VACUUM", 1), (NOW - 29700, "VACUUM", 0), (NOW - 29500, "VACUUM", 1), (NOW - 29000, "VACUUM", 0),
        (NOW - 5000, "CHEM", 1), (NOW - 200000, "CHEM", 0)]
f = detect(tags=tags)
check("each tag session is one TAGGED row", len(at(f, "VACUUM")) == 1 and len(at(f, "CHEM")) == 1, str(f))

f = detect(tags=[(NOW - 9000, "VACUUM", 1), (NOW - 8999, "VACUUM", 0), (NOW - 10, "CHEM", 1)])
check("a helper switched for under 30 s makes no row", f == [], str(f))
f = detect(tags=[(NOW - 9000, "VACUUM", 1), (NOW - 5000, "VACUUM", 0), (NOW - 4990, "VACUUM", 1)])
check("a short off does not split a tag session", [e["t"] for e in at(f, "VACUUM")] == [int(NOW - 9000)], str(f))
tap = series(lambda a: 1 if a == 100 else 0)
check("a window mis-tap leaves the strip too",
      set(hi.eventlib.without_mistaps(tap, hi.eventlib.DEFAULTS).values()) == {0})

f = detect(tags=tags, windows=win, indoor={"voc_index": series(lambda a: 500 if 200 <= a < 215 else 100)})
check("ranking: tags first, then by score", [e["keep"] for e in f][:2] == [True, True]
      and [e["score"] for e in f if not e["keep"]] == sorted([e["score"] for e in f if not e["keep"]], reverse=True), str(f))

# ---------------------------------------------------------------- build
engine = rows(minutes=[a for a in range(1400, -1, -1) if not 400 <= a < 820],
              co2_ppm=500.0, voc_index=100.0, nox_index=2.0, pm25_ugm3=lambda a: 30.0 if a == 50 else 3.0, temp_f=70.0,
              dew_point_f=50.0, humidity_pct=35.0, out_temp_f=50.0, out_dew_point_f=40.0, out_pm25_ugm3=7.0)
ha = rows(minutes=range(1500, 29, -1), co2_ppm=600.0, voc_index=110.0, nox_index=2.0, pm25_ugm3=4.0, temp_f=71.0,
          dew_point_f=51.0, humidity_pct=35.0, heater_w=lambda a: 1450.0 if 200 <= a < 230 else 1.0,
          humidifier_w=lambda a: 17.0 if a >= 700 else 0.4, windows_open=lambda a: 1.0 if a < 500 else 0.0,
          ac_cooling=0.0, ac_heating=0.0, ac_fan_running=1.0)
weather = [(NOW - a * 60, 45.0, 36.0) for a in range(1450, 0, -63)]
air = [(NOW - a * 60, 9.0) for a in range(1450, 0, -15)]
d = hi.build(NOW, engine, ha, weather, air, [], TRIG, cfg={"ha_stale_min": 45})

check("288 bins of 5 minutes ending now", d["n"] == 288 and d["bin_s"] == 300 and d["t0"] == T0
      and all(len(v) == 288 for v in d["indoor"].values()) and all(len(o["v"]) == 288 for o in d["outdoor"].values()))


def bin_of(ago):
    return int(((M_NOW - ago) * 60 - T0) // 300)


check("the engine's readings win over Home Assistant's", d["indoor"]["co2_ppm"][bin_of(50)] == 500)
check("Home Assistant fills the hours the engine was off", d["indoor"]["co2_ppm"][bin_of(600)] == 600)
check("particles keep the bin maximum", d["indoor"]["pm25_ugm3"][bin_of(50)] == 30.0)
check("24 h low and high come from the minutes", d["range24"]["pm25_ugm3"] == [3.0, 30.0], str(d["range24"]))
t = d["outdoor"]["temp_f"]
check("outdoor from the engine is not flagged as filled", t["v"][bin_of(50)] == 50.0 and t["fill"][bin_of(50)] == "0")
check("outdoor hole is filled from HA weather", t["v"][bin_of(600)] == 45.0 and t["fill"][bin_of(600)] == "1")
p = d["outdoor"]["pm25_ugm3"]
check("outdoor PM hole is filled from the air history", p["v"][bin_of(600)] == 9.0 and p["fill"][bin_of(600)] == "1")
pm_eng = rows(minutes=range(1400, -1, -1), co2_ppm=500.0, voc_index=100.0, nox_index=2.0, pm25_ugm3=3.0, temp_f=70.0,
              dew_point_f=50.0, humidity_pct=35.0,
              pm10_ugm3=lambda a: 40.0 if a == 50 else 5.0, pm1_ugm3=lambda a: 2.0 if a != 50 else 20.0,
              pm03_per_dl=lambda a: 3000 if a == 50 else 700)
pm_ha = rows(minutes=range(1500, 1400, -1), co2_ppm=600.0, voc_index=110.0, nox_index=2.0, pm25_ugm3=4.0, temp_f=71.0,
             dew_point_f=51.0, humidity_pct=35.0, pm10_ugm3=6.0, pm1_ugm3=3.0, pm03_per_dl=800)
dp = hi.build(NOW, pm_eng, pm_ha, [], [], [], TRIG)
check("PM 10, PM 1 and PM 0.3 are binned like the other channels", all(len(dp["indoor"][m]) == 288 for m in hi.INDOOR_PM),
      str({m: len(dp["indoor"][m]) for m in hi.INDOOR_PM}))
check("the new particle channels keep the bin maximum", dp["indoor"]["pm10_ugm3"][bin_of(50)] == 40.0
      and dp["indoor"]["pm1_ugm3"][bin_of(50)] == 20.0 and dp["indoor"]["pm03_per_dl"][bin_of(50)] == 3000
      and dp["indoor"]["pm10_ugm3"][bin_of(300)] == 5.0)
check("their 24 h low and high", dp["range24"]["pm10_ugm3"] == [5.0, 40.0] and dp["range24"]["pm03_per_dl"] == [700, 3000]
      and dp["range24"]["pm1_ugm3"] == [2.0, 20.0], str({m: dp["range24"][m] for m in hi.INDOOR_PM}))
check("PM 0.3 is a whole count", isinstance(dp["indoor"]["pm03_per_dl"][bin_of(50)], int))
check("Home Assistant's rows fill them where the engine was off", dp["indoor"]["pm10_ugm3"][bin_of(1420)] == 6.0
      and dp["indoor"]["pm03_per_dl"][bin_of(1420)] == 800)
check("no events come from them: the Watch Log is unchanged", not [e for e in dp["events"] if e["metric"] in hi.INDOOR_PM],
      str([e for e in dp["events"] if e["metric"] in hi.INDOOR_PM]))
check("the document keeps its version and the existing channels", dp["v"] == 1 and all(m in dp["indoor"] for m in hi.INDOOR))
log_dir = Path(tempfile.mkdtemp(prefix="histpm_"))
try:
    with open(log_dir / f"inputs-{datetime.fromtimestamp(NOW).strftime('%Y%m%d')}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["epoch", "co2_ppm", "pm25_ugm3", "pm10_ugm3", "pm1_ugm3", "pm03_per_dl"])
        w.writerow([int(NOW) - 120, 500, 3.0, 12.5, 4.5, 910])
    got = hi.load_engine(log_dir, NOW)
    check("the engine's input log rows carry the new channels", len(got) == 1 and got[0]["pm10_ugm3"] == 12.5
          and got[0]["pm1_ugm3"] == 4.5 and got[0]["pm03_per_dl"] == 910.0, str(got))
finally:
    shutil.rmtree(log_dir, ignore_errors=True)
no_fill = hi.build(NOW, engine, ha, [], [], [], TRIG)
check("without a fill source the hole stays a hole", no_fill["outdoor"]["temp_f"]["v"][bin_of(600)] is None)
s = d["strips"]
check("strips: heater, window, humidifier", s["htr"]["bins"][bin_of(215)] == "1" and s["htr"]["bins"][bin_of(300)] == "0"
      and s["win"]["bins"][bin_of(100)] == "1" and s["win"]["bins"][bin_of(900)] == "0"
      and s["hum"]["bins"][bin_of(900)] == "1" and s["hum"]["bins"][bin_of(100)] == "0")
check("after the last HA row the strips are unknown", s["win"]["bins"][-1] == "-")
check("state texts from the newest HA row", s["win"]["state"] == "OPEN" and s["hum"]["state"] == "OFF"
      and s["htr"]["state"] == "OFF" and s["hvac"]["state"] == "FAN", str(s))
check("the fan alone does not fill the HVAC bar", "1" not in s["hvac"]["bins"])
def circ(mode, **kw):
    built = hi.build(NOW, engine, ha, [], [], [], TRIG, fan_mode=mode, **kw)
    return [r["kind"] for r in built["remarks"]].count("hvac_circ")


check("circulation setting is a remark; another setting or old HA data is not",
      (circ("Circulation", cfg={"ha_stale_min": 45}), circ("Auto Low", cfg={"ha_stale_min": 45}), circ("Circulation"))
      == (1, 0, 0))
stale = hi.build(NOW, engine, ha, weather, air, [], TRIG)
check("old HA data gives no state", stale["ha_stale"] and all(v["state"] is None for v in stale["strips"].values()))
check("no HA data at all", hi.build(NOW, engine, [], [], [], [], TRIG)["ha_as_of"] is None)
out_rows = [e for e in d["events"] if e["metric"] == "outdoor" and e["kind"] in ("gap", "filled")]
check("a hole the fill covers completely is a FILLED row, not a GAP", out_rows != [] and all(e["kind"] == "filled" for e in out_rows),
      str(out_rows))
check("its length is the hole in the engine's record", all(e["minutes"] >= 30 for e in out_rows), str(out_rows))
thin = hi.build(NOW, engine, ha, [(NOW - 600 * 60, 45.0, 36.0)], [], [], TRIG, cfg={"ha_stale_min": 45})
thin_rows = [e for e in thin["events"] if e["metric"] == "outdoor" and e["kind"] in ("gap", "filled")]
check("a fill that covers only part of the hole leaves a GAP row, the long hole too",
      thin_rows and all(e["kind"] == "gap" for e in thin_rows) and any(e["minutes"] >= 400 for e in thin_rows), str(thin_rows))
check("no indoor GAP when HA covered it", not [e for e in d["events"] if e["metric"] == "indoor" and e["t"] > NOW - 1000 * 60])
kinds = {r["kind"] for r in d["remarks"]}
check("low humidity remark with its hours", any(r["kind"] == "rh_low" and r["hours"] >= 23 for r in d["remarks"]), str(d["remarks"]))
check("no dew point remark while the dew point stays above the bar", "dp_low" not in kinds, str(d["remarks"]))
dry = rows(minutes=range(1400, -1, -1), co2_ppm=500.0, dew_point_f=lambda a: 40.0 if a % 2 else 60.0, humidity_pct=35.0)
r = hi.build(NOW, dry, [], [], [], [], TRIG)["remarks"]
check("dew point remark follows the humidity one", [x["kind"] for x in r][:2] == ["rh_low", "dp_low"], str(r))
check("it counts minutes, not a run: every other minute under the bar is about 11 hours", r[1]["hours"] == 11 and r[1]["below"] == 45, str(r))
check("dp_low and dp_low_hours are settings", [x["kind"] for x in hi.build(NOW, dry, [], [], [], [], TRIG, cfg={"dp_low_hours": 12})["remarks"]] == ["rh_low"]
      and [x["kind"] for x in hi.build(NOW, dry, [], [], [], [], TRIG, cfg={"dp_low": 35})["remarks"]] == ["rh_low"])
ctx = {"aq_forecast": {"aqi": 112, "pollutant": "PM2.5", "day": "tomorrow"}, "wind": {"wind_dir": 240, "wind_kt": 8.0},
       "nws_events": ["Air Quality Alert", "Air Stagnation Advisory"], "rain_min": 40}
r = hi.build(NOW, engine, ha, [], [], [], TRIG, ctx, reason="Close windows: NWS Air Quality Alert in effect")["remarks"]
check("remarks: forecast, wind, rain, and no repeat of the header", [x["kind"] for x in r] ==
      ["rh_low", "aq_forecast", "nws", "rain", "wind"] and r[2]["event"] == "Air Stagnation Advisory", str(r))
check("the display unit comes from the context, Fahrenheit without one",
      (hi.build(NOW, engine, [], [], [], [], TRIG, {"temp_unit": "C"})["temp_unit"],
       hi.build(NOW, engine, [], [], [], [], TRIG)["temp_unit"]) == ("C", "F"))
check("empty inputs build", hi.build(NOW, [], [], [], [], [], TRIG)["events"] != None)  # noqa: E711
check("JSON safe", json.dumps(d, allow_nan=False) is not None)
check("the file stays small", len(json.dumps(d, separators=(",", ":"))) < 40_000, str(len(json.dumps(d))))

# ---------------------------------------------------------------- 7-day highs
D = dict(hi.DEFAULTS)


def week(metric, *spells):
    """A quiet week with spells of (minutes ago, length in minutes, value)."""
    s = {M_NOW - ago: 5.0 for ago in range(8 * 1440)}
    for ago, length, value in spells:
        s.update({M_NOW - ago + i: value for i in range(length)})
    return {metric: s}


def highs(w, **cfg):
    return hi.week_highs(w, T0, NOW, {**D, **cfg})


three_days = 3 * 1440
got = highs(week("voc_index", (three_days, 12, 420), (three_days - 6, 1, 455)))
check("a sustained high from three days ago: one remark with its peak and time",
      len(got) == 1 and got[0]["kind"] == "high7d" and got[0]["metric"] == "voc_index" and got[0]["value"] == 455
      and got[0]["t"] == (M_NOW - three_days + 6) * 60, str(got))
check("a blip under 5 minutes is not one", highs(week("voc_index", (three_days, 4, 480))) == [])
check("under the bar is not one", highs(week("voc_index", (three_days, 60, 399))) == [])
check("older than seven days has dropped off", highs(week("pm25_ugm3", (7 * 1440 + 60, 30, 90))) == [])
check("nothing while the week's high is still in the 24 hour window",
      highs(week("pm25_ugm3", (three_days, 30, 40), (120, 30, 60))) == [])
got = highs(week("pm25_ugm3", (three_days, 30, 60), (120, 30, 40)))
check("...but an older, higher one is still the week's high", [g["value"] for g in got] == [60], str(got))
got = highs({**week("pm25_ugm3", (three_days, 9, 30)), **week("co2_ppm", (2 * 1440, 9, 1200))})
check("one line per metric", [g["metric"] for g in got] == ["pm25_ugm3", "co2_ppm"], str(got))
check("a bar of 0 switches that line off", highs(week("pm25_ugm3", (three_days, 9, 30)), high7d_pm25=0) == [])
s = week("co2_ppm", (three_days, 12, 1100))
del s["co2_ppm"][M_NOW - three_days + 5]
check("one missing minute does not break a spell", len(highs(s)) == 1)

old = Path(tempfile.mkdtemp(prefix="hist_week_"))
try:
    when = NOW - three_days * 60
    stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M")
    (old / "indoor_1min.csv").write_text("utc_time,co2_ppm,pm25_ugm3,voc_index\n"
                                         + "".join(f"{stamp(when + i * 60)},500,4,410\n" for i in range(10)))
    with open(old / f"inputs-{datetime.fromtimestamp(when).strftime('%Y%m%d')}.csv", "w") as fh:
        fh.write("epoch,co2_ppm,pm25_ugm3,voc_index\n" + f"{int(when // 60 * 60) + 120},500,4,430\n")
    loaded = hi.load_week(old, old, NOW)
    got = highs(loaded)
    check("the week comes from the export and the input logs, the engine's reading winning",
          [(g["metric"], g["value"]) for g in got] == [("voc_index", 430)], str(got))
    doc = hi.collect(NOW, {"history": {"enabled": True}}, old, old, old, "home", {})
    check("...and reaches the history's remarks", any(r["kind"] == "high7d" for r in doc["remarks"]), str(doc["remarks"]))
finally:
    shutil.rmtree(old, ignore_errors=True)

# ---------------------------------------------------------------- loaders
tmp = Path(tempfile.mkdtemp(prefix="hist_"))
try:
    day = datetime.fromtimestamp(NOW).strftime("%Y%m%d")
    cols = ["epoch", "co2_ppm", "out_temp_f", "out_rh", "wx_fresh", "out_pm25", "air_fresh"]
    with open(tmp / f"inputs-{day}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerow([int(NOW) - 120, 500, 50, 80, 0, 14, 0])       # the first row after a pause: old outdoor values
        w.writerow([int(NOW) - 60, 501, 70, 50, 1, 16, 1])
    got = hi.load_engine(tmp, NOW)
    check("stale outdoor values after a pause are dropped", len(got) == 2 and "out_temp_f" not in got[0]
          and "out_pm25_ugm3" not in got[0] and got[1]["out_temp_f"] == 70.0 and got[0]["co2_ppm"] == 500.0, str(got))
    stamp = datetime.fromtimestamp(NOW - 600, timezone.utc)
    (tmp / "indoor_1min.csv").write_text("utc_time,co2_ppm,windows_open\n" + stamp.strftime("%Y-%m-%d %H:%M") + ",480,1\n")
    (tmp / "tags.csv").write_text("utc_time,local_time,tag,state\n" + stamp.strftime("%Y-%m-%dT%H:%M:%SZ") + ",x,vacuum,1\n")
    check("export rows and tags load", hi.load_ha(tmp, NOW)[0]["windows_open"] == 1.0 and hi.load_tags(tmp, NOW)[0][1:] == ("VACUUM", 1))
    check("missing files are empty, not errors", hi.load_ha(tmp / "no", NOW) == [] and hi.load_weather(tmp, NOW) == []
          and hi.load_air_pm(tmp, "home") == [] and hi.load_engine(tmp / "no", NOW) == [])
    doc = hi.collect(NOW, {"history": {"enabled": True, "events": {"co2_step": 1}}}, tmp, tmp, tmp, "home", {"pm_enter": 12})
    check("triggers come from the advisor configuration", doc["triggers"] == TRIG, str(doc["triggers"]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: " + "; ".join(FAILURES))
    sys.exit(1)
print("all history tests passed")
