#!/usr/bin/env python3
"""Tests for the 30-hour Home Assistant extract: the script that runs on the HA machine
(scripts/ha-side/airgradient_extract.py), the engine's side (providers/airgradient/ha_extract.py), the merge into the
history, and the export's --min-age and lock. A synthetic recorder database; nothing real is read or started.

    python3 tests/airgradient/test_ha_extract.py
"""
import csv
import fcntl
import gzip
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
EXPORT = CORE / "scripts" / "airgradient-ha-export.py"
HA_SIDE = CORE / "scripts" / "ha-side" / "airgradient_extract.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(CORE / "providers" / "airgradient"))
import ha_extract as hx  # noqa: E402
import ha_resample as rs  # noqa: E402
import history as hi  # noqa: E402

spec = importlib.util.spec_from_file_location("ha_side", HA_SIDE)
side = importlib.util.module_from_spec(spec)
spec.loader.exec_module(side)

FAILURES = []


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


NOW = float(int(time.time()) // 60 * 60)
d = Path(tempfile.mkdtemp(prefix="agex_test_"))
DB = d / "ha.db"

SENSOR_BASE = {"carbon_dioxide": 500, "pm0_3": 1000, "pm1": 3, "pm2_5": 4, "pm10": 5, "voc_index": 90,
               "temperature": 22, "humidity": 45, "nox_index": 2}
PROFILE = {"ha_export": {"prefix": "sensor.t_", "thermostat": "climate.t", "weather": "weather.t", "heater": "sensor.heater_w",
                         "humidifier": "sensor.hum_w", "windows_open": "input_boolean.windows",
                         "tags": {"chem": "input_boolean.chem"}}}


def make_db():
    con = sqlite3.connect(DB)
    con.executescript("""
        create table states_meta (metadata_id integer primary key, entity_id text);
        create table state_attributes (attributes_id integer primary key, shared_attrs text);
        create table states (state_id integer primary key, metadata_id integer, state text, last_updated_ts real, attributes_id integer);
        create table statistics_meta (id integer primary key, statistic_id text, unit_of_measurement text);
        create table statistics (id integer primary key, metadata_id integer, start_ts real, mean real, min real, max real);
    """)
    ids = {}

    def state(eid, ts, value, attrs=None):
        if eid not in ids:
            ids[eid] = len(ids) + 1
            con.execute("insert into states_meta values (?,?)", (ids[eid], eid))
        aid = None
        if attrs is not None:
            aid = con.execute("insert into state_attributes (shared_attrs) values (?)", (json.dumps(attrs),)).lastrowid
        con.execute("insert into states (metadata_id,state,last_updated_ts,attributes_id) values (?,?,?,?)",
                    (ids[eid], str(value), ts, aid))

    # 40 hours of readings every other minute (NOx changed once, long before the extract's window)
    for ago in range(40 * 60, -1, -2):
        ts = NOW - ago * 60 - 0.02                       # just before a whole minute
        for suffix, base in SENSOR_BASE.items():
            if suffix == "nox_index":
                continue
            attrs = {"unit_of_measurement": "°C"} if suffix == "temperature" else None
            state("sensor.t_" + suffix, ts, base + (ago % 7) * 0.1, attrs)
    state("sensor.t_nox_index", NOW - 39 * 3600, 2)
    state("climate.t", NOW - 35 * 3600, "heat", {"hvac_action": "idle", "temperature": 70, "current_temperature": 69, "fan_state": "Idle / off", "secret": 1})
    state("climate.t", NOW - 3 * 3600, "heat", {"hvac_action": "heating", "temperature": 70, "current_temperature": 68, "fan_state": "Running / low"})
    state("weather.t", NOW - 32 * 3600, "sunny", {"temperature": 50, "dew_point": 40, "humidity": 60})
    state("weather.t", NOW - 3600, "cloudy", {"temperature": 52, "dew_point": 41, "humidity": 62})
    state("sensor.heater_w", NOW - 38 * 3600, 0.4)
    state("sensor.hum_w", NOW - 5 * 3600, 28.0)
    state("input_boolean.windows", NOW - 36 * 3600, "off")
    state("input_boolean.windows", NOW - 7200 + 30, "on")
    state("input_boolean.chem", NOW - 1800, "on")
    state("input_boolean.chem", NOW - 1500, "off")
    con.commit()
    con.close()


make_db()
before = DB.read_bytes()

# ---------------------------------------------------------------- the HA side
check("the HA script asks for the same nine sensors as the engine", list(side.SUFFIXES) == [s for _, s in rs.SENSORS])
OUT = d / "share" / "extract.json.gz"
cfg = PROFILE["ha_export"]
args = ["--db", str(DB), "--out", str(OUT), "--prefix", "sensor.t_"]
for e in ("climate.t", "weather.t", "sensor.heater_w", "sensor.hum_w", "input_boolean.windows", "input_boolean.chem",
          "input_boolean.nope"):
    args += ["--entity", e]
r = subprocess.run([sys.executable, "-B", str(HA_SIDE), *args], capture_output=True, text=True, timeout=60)
check("it writes the file and names an entity it cannot find", r.returncode == 0 and OUT.exists() and "input_boolean.nope" in r.stderr,
      r.stdout + r.stderr)
check("the database is untouched and no temporary file is left", DB.read_bytes() == before and [p.name for p in OUT.parent.iterdir()] == [OUT.name])
with gzip.open(OUT, "rt") as f:
    doc = json.load(f)
co2 = doc["entities"]["sensor.t_carbon_dioxide"]["rows"]
check("30 hours of rows plus the last one before them", co2[0][0] < doc["start"] <= co2[1][0] and len(co2) < 30 * 30 + 5, str(len(co2)))
check("a value that has not changed for days is still there (NOx, the heater plug)",
      len(doc["entities"]["sensor.t_nox_index"]["rows"]) == 1 and len(doc["entities"]["sensor.heater_w"]["rows"]) == 1)
check("only the attributes the engine reads are copied", set(doc["entities"]["climate.t"]["rows"][-1][2]) <= set(side.ATTRS))
r = subprocess.run([sys.executable, "-B", str(HA_SIDE), "--db", str(d / "none.db"), "--out", str(OUT), "--prefix", "x"],
                   capture_output=True, text=True, timeout=60)
check("a missing database is an error and leaves the last extract alone", r.returncode == 2 and OUT.exists())

# ---------------------------------------------------------------- the engine reads what the export would have
cfg_dir = d / "cfg"
cfg_dir.mkdir()
env = dict(os.environ, GTEX62_CONFIG_DIR=str(cfg_dir), GTEX62_CONKY_CONFIG_DIR=str(cfg_dir))
XOUT = d / "export"
export_cmd = [sys.executable, "-B", str(EXPORT), "--ha-db", str(DB), "--out", str(XOUT), "--prefix", "sensor.t_",
              "--thermostat", "climate.t", "--weather", "weather.t", "--heater", "sensor.heater_w", "--humidifier", "sensor.hum_w",
              "--windows-open", "input_boolean.windows", "--tag", "chem=input_boolean.chem", "--tz", "America/Chicago"]
r = subprocess.run(export_cmd, env=env, capture_output=True, text=True, timeout=120)
exported = {}
for row in csv.DictReader(open(XOUT / "indoor_1min.csv", newline="")):
    exported[int(datetime.strptime(row["utc_time"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())] = row
got = hx.load(OUT, PROFILE)
check("the extract loads", got is not None and r.returncode == 0, r.stderr[-300:])
COLS = [c for c, _ in rs.SENSORS] + ["dew_point_f", "thermostat_setpoint_f", "ac_cooling", "ac_fan_running", "ac_heating",
                                    "heater_w", "humidifier_w", "windows_open"]
num = lambda v: None if v in ("", None) else float(v)
differ = [(row["epoch"], c, row[c], exported.get(row["epoch"], {}).get(c)) for row in got["rows"] for c in COLS
          if row["epoch"] not in exported or num(row[c]) != num(exported[row["epoch"]][c])]
check("every minute and column equals the export's", len(got["rows"]) > 1700 and not differ, f"{len(got['rows'])} rows, {differ[:3]}")
check("it covers the 30 hours and nothing earlier", got["rows"][0]["epoch"] >= doc["start"] and got["rows"][-1]["epoch"] >= NOW - 120)
check("weather and tags come through", [w[1] for w in got["weather"]] == [52.0]
      and [(g[1], g[2]) for g in got["tags"]] == [("CHEM", 1), ("CHEM", 0)], str((got["weather"], got["tags"])))
(d / "bad.gz").write_bytes(b"not gzip")
(d / "cut.gz").write_bytes(OUT.read_bytes()[:100])
check("a damaged, truncated or missing file is None, never an error",
      hx.load(d / "bad.gz", PROFILE) is None and hx.load(d / "cut.gz", PROFILE) is None and hx.load(d / "gone.gz", PROFILE) is None)

# ---------------------------------------------------------------- merge: adds, never replaces
t = got["rows"][-1]["epoch"]
ha = [{"epoch": t, "co2_ppm": 999.0, "voc_index": None}]
rows, weather, tags = hi.merge_extract(NOW, ha, [], [(got["tags"][0][0], "CHEM", 1)], got)
mine = next(r for r in rows if r["epoch"] == t)
check("a cell the export has is kept, a blank one is filled, other minutes are added",
      mine["co2_ppm"] == 999.0 and mine["voc_index"] == got["rows"][-1]["voc_index"] and len(rows) == len(got["rows"]), str(mine))
check("a tag change in both is not doubled", len(tags) == 2 and len(weather) == 1, str(tags))
check("no extract: the export's rows as they are", hi.merge_extract(NOW, ha, [], [], None)[0] is ha)

# ---------------------------------------------------------------- pull and the fallback export
local = d / "runtime" / hx.LOCAL_NAME
check("pull copies the file and keeps its time", hx.pull(OUT, local) and local.read_bytes() == OUT.read_bytes()
      and local.stat().st_mtime == OUT.stat().st_mtime)
check("an unchanged file is not copied again", hx.pull(OUT, local) is False)
check("a missing source (share down) changes nothing", hx.pull(d / "gone", local) is False and local.exists())
with open(local.with_name(local.name + ".lock"), "w") as held:
    fcntl.flock(held, fcntl.LOCK_EX)
    os.utime(OUT, (NOW, NOW))
    check("while one puller is waiting, another returns at once", hx.pull(OUT, local) is False)

mark = d / "asked"
os.environ["GTEX62_HA_EXPORT_CMD"] = f"touch {mark}"
os.utime(OUT, (time.time(), time.time()))
hx.sync(OUT, local, True)
check("a current extract: no export is asked for", not mark.exists())
os.utime(OUT, (time.time() - 3600, time.time() - 3600))
hx.sync(OUT, local, False)
check("an old extract without a catch-up request: none either", not mark.exists())
hx.sync(OUT, local, True)
check("an old extract after a gap: the export is asked for", mark.exists())
mark.unlink()
hx.sync(None, d / "never" / hx.LOCAL_NAME, True)
check("no extract set up: the export is the only source, so it is asked for", mark.exists())
base = {"ha_export": {"prefix": "p"}}
check("only a profile that uses Home Assistant history wants an export",
      not hx.wants_export(base) and not hx.wants_export({"trend": {"use_ha_export": True}})
      and hx.wants_export({**base, "trend": {"use_ha_export": True}}) and hx.wants_export({**base, "history": {"enabled": True}})
      and not hx.wants_export({"ha_export": {"prefix": "p", "enabled": False}, "history": {"enabled": True}}))
del os.environ["GTEX62_HA_EXPORT_CMD"]
os.environ["XDG_CONFIG_HOME"] = str(d / "nounit")
check("no unit installed: nothing is started", hx.request_export() is False)

# ---------------------------------------------------------------- the export's guards
r = subprocess.run(export_cmd + ["--min-age", "10"], env=env, capture_output=True, text=True, timeout=120)
check("--min-age: a recent export is not repeated", r.returncode == 0 and "nothing to do" in r.stdout and "read " not in r.stdout, r.stdout)
mf = json.loads((XOUT / "manifest.json").read_text())
mf["exported_at"] = "2020-01-01T00:00:00Z"
(XOUT / "manifest.json").write_text(json.dumps(mf))
r = subprocess.run(export_cmd + ["--min-age", "10"], env=env, capture_output=True, text=True, timeout=120)
check("...an old one is", r.returncode == 0 and "wrote " in r.stdout, r.stdout + r.stderr)
with open(XOUT / ".export.lock", "w") as held:
    fcntl.flock(held, fcntl.LOCK_EX)
    r = subprocess.run(export_cmd, env=env, capture_output=True, text=True, timeout=120)
check("while an export runs, a second one leaves at once", r.returncode == 0 and "another export is running" in r.stdout, r.stdout)

# ---------------------------------------------------------------- the printed Home Assistant setup
(cfg_dir / "profiles" / "airgradient").mkdir(parents=True)
(cfg_dir / "profiles" / "airgradient" / "indoor.toml").write_text(
    '[ha_export]\nprefix = "sensor.t_"\nthermostat = "climate.t"\nwindows_open = "input_boolean.windows"\n'
    '[ha_export.tags]\nCHEM = "input_boolean.chem"\n[ha_extract]\ntriggers = ["input_boolean.windows", "switch.heater"]\n')
r = subprocess.run([sys.executable, "-B", str(EXPORT), "--print-ha-setup"], env=env, capture_output=True, text=True, timeout=60)
text = r.stdout
check("--print-ha-setup names the profile's entities and triggers",
      r.returncode == 0 and all(s in text for s in ("--prefix sensor.t_", "--entity climate.t", "--entity input_boolean.chem",
                                                    "      - switch.heater", 'minutes: "/5"', "shell_command:")), text + r.stderr)
check("...and never puts the output under www", "/config/www" not in text)

shutil.rmtree(d, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: " + "; ".join(FAILURES))
    sys.exit(1)
print("all HA-extract tests passed")
