#!/usr/bin/env python3
"""Tests for providers/airgradient/fetch_airgradient.py against a fake AirGradient device.

Run directly (this repo has no test runner):

    python3 tests/airgradient/test_fetch_airgradient.py

Everything happens in a temporary config/cache tree; the real runtime config and caches are never
touched and no real device is contacted. The provider is loaded in-process once per scenario with
`time.time` replaced, because the advisor's windows and dwell are time-based.
"""
import csv
import http.server
import importlib.util
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
SCRIPT = CORE / "providers" / "airgradient" / "fetch_airgradient.py"
FAILURES = []
os.environ["GTEX62_HA_EXPORT_CMD"] = "true"      # never start this machine's real export unit
os.environ["GTEX62_HA_EXTRACT_SYNC"] = "1"       # pull the HA extract in-process


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


# ---------------------------------------------------------------------------
# Fake device: serves whatever PAYLOAD / MODE say
# ---------------------------------------------------------------------------
FULL = {
    "pm01": 2.17, "pm02": 6.67, "pm10": 2.5, "pm02Compensated": 2.2,
    "pm003Count": 664.4, "pm005Count": 200.0, "pm01Count": 28.0, "pm02Count": 2, "pm50Count": 0, "pm10Count": 0,
    "pm01Standard": 5.1, "pm02Standard": 6.6, "pm10Standard": 6.6,
    "atmp": 25.9, "atmpCompensated": 25.9, "rhum": 56.35, "rhumCompensated": 56.35,
    "rco2": 695.67, "tvocIndex": 100.92, "tvocRaw": 31028.42, "noxIndex": 1.4, "noxRaw": 17701.75,
    "boot": 0, "bootCount": 0, "wifi": -67, "ledMode": "co2", "serialno": "3cdc75bcc200",
    "firmware": "3.7.0", "model": "I-9PSL",
}
OMIT = ("atmp", "atmpCompensated", "rhum", "rhumCompensated", "pm02Compensated")
STATE = {"payload": dict(FULL), "mode": "ok"}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if STATE["mode"] == "500":
            self.send_response(500); self.end_headers(); return
        if STATE["mode"] == "garbage":
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html>not json</html>"); return
        body = json.dumps(STATE["payload"]).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{server.server_address[1]}"


def set_payload(**changes):
    p = dict(FULL)
    for k, v in changes.items():
        if v is None:
            p.pop(k, None)
        else:
            p[k] = v
    STATE["payload"], STATE["mode"] = p, "ok"


def free_port_host():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return f"127.0.0.1:{port}"


# ---------------------------------------------------------------------------
# Scenario scaffolding
# ---------------------------------------------------------------------------
BASE_T = (int(time.time()) + 10_000) // 60 * 60     # in the future so a real status.json mtime is never "fresh"


class Scenario:
    def __init__(self, toml_extra="", host=None, ttl=0, advisor_extra="shadow = true", profile_toml=True,
                 label="", air=None, wx=None, pollen_csv=None, enabled=True, advisor_enabled=True, data_env=True, aviation=None):
        self.dir = Path(tempfile.mkdtemp(prefix="agtest_"))
        self.cfg, self.cache = self.dir / "config", self.dir / "cache"
        (self.cfg / "profiles" / "airgradient").mkdir(parents=True)
        (self.cache / "shared").mkdir(parents=True)
        self.t = BASE_T
        self.data_env = data_env
        if profile_toml:
            lab = f'label = "{label}"\n' if label else ""
            pol = ""
            if pollen_csv:
                pol = f'[advisor.pollen]\nenabled = true\ncsv = "{pollen_csv}"\nthreshold = 80\ncategories = ["tree", "grass"]\n'
            (self.cfg / "profiles" / "airgradient" / "indoor.toml").write_text(
                f'profile_id = "indoor"\nenabled = {str(enabled).lower()}\n{lab}cache_ttl_sec = {ttl}\n\n'
                f'[device]\nhost = "{host if host is not None else HOST}"\ntimeout_sec = 2\n\n'
                f'[advisor]\nenabled = {str(advisor_enabled).lower()}\n{advisor_extra}\nlog_inputs = true\n\n{pol}{toml_extra}\n',
                encoding="utf-8")
        self.set_outdoor(air, wx)
        if aviation is not None:
            d = self.cache / "shared" / "aviation" / "home"; d.mkdir(parents=True, exist_ok=True)
            (d / "current.json").write_text(json.dumps({"metar_raw": aviation}))

    def set_outdoor(self, air=None, wx=None):
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        if air is not None:
            d = self.cache / "shared" / "air" / "home"; d.mkdir(parents=True, exist_ok=True)
            doc = {"generated_at": iso(self.t), "airnow": {"aqi": air.get("aqi"), "values": air.get("values", {})},
                   "openweather": {"components": {"pm2_5": air.get("owm_pm25"), "pm10": air.get("owm_pm10")}},
                   "selected": {"pm2_5": air.get("pm25"), "pm10": air.get("pm10")}}
            (d / "current.json").write_text(json.dumps(doc))
        if wx is not None:
            d = self.cache / "shared" / "weather" / "home"; d.mkdir(parents=True, exist_ok=True)
            (d / "current.json").write_text(json.dumps({"provider_updated_at": iso(self.t), **wx}))

    def load(self):
        os.environ["GTEX62_CONFIG_DIR"], os.environ["GTEX62_CACHE_DIR"] = str(self.cfg), str(self.cache)
        os.environ["GTEX62_SHARED_ASSETS"] = str(self.dir / "assets")   # never read this machine's pollen file
        if self.data_env:
            os.environ["GTEX62_DATA_DIR"] = str(self.dir / "data")       # never write to the real data root
        else:
            os.environ.pop("GTEX62_DATA_DIR", None)
        sys.argv = ["fetch_airgradient.py", "indoor", "home", "home"]
        spec = importlib.util.spec_from_file_location("fetch_airgradient_t", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(SCRIPT.parent))
        spec.loader.exec_module(mod)
        mod.time = types.SimpleNamespace(time=lambda: self.t, sleep=time.sleep)
        return mod

    def run(self, advance=0):
        self.t += advance
        mod = self.load()
        rc = mod.main()
        return rc

    def status(self):
        return json.loads((self.cache / "shared" / "airgradient" / "indoor" / "status.json").read_text())

    @property
    def log_dir(self):
        return self.dir / "data" / "airgradient" / "indoor" / "logs"

    @property
    def state_dir(self):
        return self.cache / "runtime" / "airgradient" / "indoor"

    def done(self):
        shutil.rmtree(self.dir, ignore_errors=True)


iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))

# ---------------------------------------------------------------------------
# 1. A complete response: scaling, envelope, shadow mode
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario(label="cave")
check("run returns 0", sc.run() == 0)
s = sc.status()
check("state ok, complete response lists no carried fields", s["state"] == "ok" and s["carried_fields"] == [])
check("label is upper-cased", s["label"] == "CAVE")
check("CO2/VOC/NOx floored", (s["co2_ppm"], s["voc_index"], s["nox_index"]) == (695, 100, 1), str((s["co2_ppm"], s["voc_index"], s["nox_index"])))
check("PM2.5 is the compensated value, never raw pm02", s["pm"]["pm25_ugm3"] == 2.2, str(s["pm"]))
check("PM0.3 is pm003Count rounded", s["pm"]["pm03_per_dl"] == 664)
check("temperature converted to F, humidity kept", (s["temp_f"], s["humidity_pct"]) == (78.6, 56.35))
check("dew point computed (Magnus)", abs(s["dew_point_f"] - 61.8) < 0.1, str(s["dew_point_f"]))
check("device block filled", s["device"] == {"host": HOST, "serialno": "3cdc75bcc200", "model": "I-9PSL", "firmware": "3.7.0"})
check("generated_at and attempted_at set", s["generated_at"] == iso(sc.t) == s["attempted_at"])
v = s["ventilation"]
check("ventilation block present and NEUTRAL", v["verdict"] == "NEUTRAL" and v["class"] == "none" and v["shadow"] is True)
check("no outdoor caches: all outdoor flags false", v["outdoor"] == {"pm_source": None, "air_fresh": False, "wx_fresh": False}, str(v["outdoor"]))
check("state is engine-private under runtime/; the input log is in the data root; neither is in shared/",
      (sc.state_dir / "advisor_state.json").exists() and any(sc.log_dir.glob("inputs-*.csv"))
      and not list(sc.state_dir.glob("inputs-*.csv")) and not (sc.state_dir / "verdict_log.txt").exists())
check("advisor state never lands in the shared cache",
      not list((sc.cache / "shared" / "airgradient" / "indoor").glob("advisor_state*")))
rows = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))
check("input log has a header and one row", len(rows) == 1 and rows[0]["co2_ppm"] == "695" and rows[0]["complete"] == "1")
sc.run(advance=10)
check("two runs in the same minute still log one input row",
      len(list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))) == 1)

# ---------------------------------------------------------------------------
# 2. Partial responses (firmware 3.7.0 drops five fields together)
# ---------------------------------------------------------------------------
set_payload(**{k: None for k in OMIT})
sc.run(advance=60)
s = sc.status()
check("partial response is still state ok", s["state"] == "ok")
check("compensated fields carried forward, not replaced by raw",
      (s["pm"]["pm25_ugm3"], s["temp_f"], s["humidity_pct"]) == (2.2, 78.6, 56.35), str(s["pm"]))
check("carried_fields lists them with their age",
      sorted(c["field"] for c in s["carried_fields"]) == ["humidity_pct", "pm25_ugm3", "temp_f"]
      and all(c["age_sec"] == 60 for c in s["carried_fields"]), str(s["carried_fields"]))
check("dew point still derived from carried inputs", s["dew_point_f"] is not None)
check("generated_at advances on a partial response", s["generated_at"] == iso(sc.t))
rows = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))
check("input log marks the response incomplete", rows[-1]["complete"] == "0")

sc.run(advance=700)        # beyond carry_max_age_sec (600)
s = sc.status()
check("carried fields expire after carry_max_age_sec: null, never raw",
      (s["pm"]["pm25_ugm3"], s["temp_f"], s["humidity_pct"], s["dew_point_f"]) == (None, None, None, None), str(s))
check("expired fields are not listed as carried", s["carried_fields"] == [])
check("...and the provider reports state partial, naming the fields", s["state"] == "partial" and s["note"] == "fields unavailable: pm25_ugm3, temp_f, humidity_pct", f"{s['state']} {s['note']!r}")
check("partial still publishes readings and a verdict", s["co2_ppm"] == 695 and s["ventilation"] is not None)
check("required fields and PM1/PM10 still reported", s["co2_ppm"] == 695 and s["pm"]["pm10_ugm3"] == 2.5)
set_payload()
sc.run(advance=30)
check("full response restores everything", sc.status()["pm"]["pm25_ugm3"] == 2.2 and sc.status()["carried_fields"] == [])
check("...and state returns to ok", sc.status()["state"] == "ok" and sc.status()["note"] == "")
sc.done()

sc = Scenario()
set_payload(**{k: None for k in OMIT})
sc.run()
s = sc.status()
check("partial response with nothing to carry: ok, nulls, no crash",
      s["state"] == "ok" and s["pm"]["pm25_ugm3"] is None and s["temp_f"] is None and s["dew_point_f"] is None)
check("verdict computed from what is available", s["ventilation"]["verdict"] == "NEUTRAL")
check("startup grace: unavailable fields right after enabling are not yet partial", s["state"] == "ok" and s["note"] == "")
sc.done()

# ---------------------------------------------------------------------------
# 3. Failures: degraded, hold
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario()
sc.run()
good = sc.status()
STATE["mode"] = "500"
sc.run(advance=30)
s = sc.status()
check("HTTP 500: degraded", s["state"] == "degraded", s["note"])
check("degraded keeps last readings and does not move generated_at",
      s["co2_ppm"] == good["co2_ppm"] and s["generated_at"] == good["generated_at"] and s["attempted_at"] == iso(sc.t))
check("degraded keeps the verdict block", s["ventilation"]["verdict"] == good["ventilation"]["verdict"])
STATE["mode"] = "garbage"
sc.run(advance=30)
check("non-JSON response: degraded", sc.status()["state"] == "degraded")
set_payload(rco2=None)
sc.run(advance=30)
check("missing required field: degraded and the note names it", sc.status()["state"] == "degraded" and "rco2" in sc.status()["note"])
set_payload(serialno=None)
sc.run(advance=30)
check("missing serialno: degraded", sc.status()["state"] == "degraded")
set_payload()
sc.run(advance=30)
check("recovery: ok again with a fresh generated_at", sc.status()["state"] == "ok" and sc.status()["generated_at"] == iso(sc.t))
sc.done()

sc = Scenario(host=free_port_host())
sc.run()
s = sc.status()
check("unreachable device on the very first run: degraded stub, null readings, no crash",
      s["state"] == "degraded" and s["co2_ppm"] is None and s["generated_at"] is None and s["ventilation"] is None, str(s["state"]))
sc.done()

# ---------------------------------------------------------------------------
# 4. Configuration states
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario(profile_toml=False)
sc.run()
check("missing profile TOML: error", sc.status()["state"] == "error")
sc.done()
sc = Scenario(host="")
sc.run()
check("no device host: error with a pointer to the key", sc.status()["state"] == "error" and "host" in sc.status()["note"])
sc.done()
sc = Scenario(enabled=False)
sc.run()
check("enabled = false: disabled, device never contacted", sc.status()["state"] == "disabled")
sc.done()
sc = Scenario(ttl=30)
sc.run()
first = sc.status()["generated_at"]
os.utime(sc.cache / "shared" / "airgradient" / "indoor" / "status.json", (time.time(), time.time()))
sc.t = int(time.time())
sc.run()
check("fresh cache (under 80% of the TTL) is not refetched", sc.status()["generated_at"] == first)
sc.done()

# ---------------------------------------------------------------------------
# 5. Advisor through the provider: shadow vs live, outdoor inputs, pollen, thresholds
# ---------------------------------------------------------------------------
def drive(sc, steps, **payload):
    set_payload(**payload)
    for _ in range(steps):
        sc.run(advance=60)
    return sc.status()


clean_air = dict(aqi=40, pm25=3.0, pm10=5.0, owm_pm25=9.0, owm_pm10=10.0, values={"pm2_5": 3.0})
clean_wx = dict(temp_f=76.0, humidity_pct=50)   # inside the 55-85 F band, not 5 F cooler than the 78.6 F room

sc = Scenario(advisor_extra="shadow = true", air=clean_air, wx=dict(temp_f=20.0, humidity_pct=50, units="metric"))
s = drive(sc, 4, rco2=1200)
v = s["ventilation"]
check("metric weather: 20 C counts as 68 F, so the window advice is not blocked", v["verdict"] == "OPEN" and v["blocks"] == [],
      v["reason"])
check("...and status.json asks for Celsius while keeping Fahrenheit values", (s["temp_unit"], s["temp_f"]) == ("C", 78.6), str(s.get("temp_unit")))
sc = Scenario(advisor_extra="shadow = true", air=clean_air, wx=dict(temp_f=5.0, humidity_pct=50, units="metric"))
v = drive(sc, 4, rco2=900)["ventilation"]
check("...and a cold metric day is worded in Celsius", "outdoor 5C" in v["reason"], v["reason"])

sc = Scenario(advisor_extra="shadow = true", air=clean_air, wx=clean_wx)
s = drive(sc, 4, rco2=1200)
v = s["ventilation"]
check("shadow: the advisor computes OPEN", v["verdict"] == "OPEN" and v["class"] == "need", v["reason"])
check("shadow: no alert is ever shown", v["alert_visible"] is False and v["alert_text"] == "" and v["shadow"] is True)
check("outdoor flags populated from the air and weather caches",
      v["outdoor"] == {"pm_source": "airnow", "air_fresh": True, "wx_fresh": True}, str(v["outdoor"]))
log = (sc.log_dir / "verdict_log.txt").read_text().splitlines()
check("verdict change is logged with its reason and outdoor flags",
      len(log) == 1 and "\tchange\tOPEN\tneed\t" in log[0] and "pm_source=airnow" in log[0], str(log))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx)
s = drive(sc, 4, rco2=1200)
v = s["ventilation"]
check("live: alert visible with the engine-built text", v["alert_visible"] is True and v["alert_text"] == "OPEN WIN // CO2 1200 PPM", str(v))
check("live: alert expires 60 minutes after the change", v["alert_expires_at"] == iso(BASE_T + 120 + 3600), str(v["alert_expires_at"]))
STATE["mode"] = "500"
sc.run(advance=60)
v2 = sc.status()["ventilation"]
check("device failure holds the verdict and the alert", sc.status()["state"] == "degraded" and v2["verdict"] == "OPEN" and v2["alert_visible"] is True)
sc.run(advance=3600)
check("the 60-minute cap keeps running while degraded", sc.status()["ventilation"]["alert_visible"] is False)
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=dict(clean_air, aqi=150, values={}), wx=clean_wx)
s = drive(sc, 3, rco2=1200)
check("outdoor AQI 150: CLOSE hazard, text built by the engine",
      s["ventilation"]["verdict"] == "CLOSE" and s["ventilation"]["alert_text"] == "CLOSE WIN // OUTDOOR AIR", str(s["ventilation"]))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=dict(clean_air, pm25=8.0, owm_pm25=45.0, values={"pm2_5": 8.0}), wx=clean_wx)
s = drive(sc, 3)
check("hazard trips on OpenWeather PM even when the AirNow value is calm", s["ventilation"]["verdict"] == "CLOSE" and s["ventilation"]["class"] == "hazard")
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx)
sc.t += 0
# stale air cache (generated 3 hours before the run) must switch the outdoor rules off
sc.set_outdoor(air=dict(aqi=300, pm25=3.0, pm10=5.0, owm_pm25=9.0, owm_pm10=10.0, values={}))
d = sc.cache / "shared" / "air" / "home" / "current.json"
doc = json.loads(d.read_text()); doc["generated_at"] = iso(sc.t - 3 * 3600); d.write_text(json.dumps(doc))
s = drive(sc, 3, rco2=500)
check("stale air cache: hazard rule skipped and air_fresh false",
      s["ventilation"]["verdict"] == "NEUTRAL" and s["ventilation"]["outdoor"]["air_fresh"] is False, str(s["ventilation"]))
sc.done()

pol_csv = Path(tempfile.mkdtemp(prefix="agpollen_")) / "pollen.csv"
pol_csv.write_text("doy,tree,grass,weed,mold\n" + "".join(f"{d},85,10,65,91\n" for d in range(1, 367)))
sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx, pollen_csv=str(pol_csv))
s = drive(sc, 4, rco2=1200)
v = s["ventilation"]
check("high tree pollen turns OPEN into BRIEF", v["verdict"] == "BRIEF" and v["alert_text"] == "BRIEF OPEN // CO2 1200 PPM", str(v["verdict"]))
check("pollen annotation published", any(a.startswith("pollen:") for a in v["annotations"]), str(v["annotations"]))
sc.done()
shutil.rmtree(pol_csv.parent, ignore_errors=True)

sc = Scenario(advisor_extra="shadow = false", toml_extra="[advisor.thresholds]\nco2_enter = 900\n", air=clean_air, wx=clean_wx)
s = drive(sc, 4, rco2=950)
check("a threshold overridden in the profile TOML takes effect", s["ventilation"]["verdict"] == "OPEN")
sc.done()

# ---------------------------------------------------------------------------
# 6. State robustness
# ---------------------------------------------------------------------------
sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx)
drive(sc, 4, rco2=1200)
(sc.state_dir / "advisor_state.json").write_text("{not json")
set_payload()
sc.run(advance=60)
s = sc.status()
check("corrupt advisor_state.json: starts from NEUTRAL and carries on", s["state"] == "ok" and s["ventilation"]["verdict"] == "NEUTRAL", str(s["ventilation"]))
check("corrupt state is logged", "advisor_state.json" in (sc.cache / "shared" / "airgradient" / "indoor" / "fetch.log").read_text())
check("a good state file is rewritten", json.loads((sc.state_dir / "advisor_state.json").read_text())["v"] == 1)
sc.done()

sc = Scenario(advisor_enabled=False, air=clean_air, wx=clean_wx)
sc.run()
s = sc.status()
check("advisor disabled: readings still published, ventilation null", s["state"] == "ok" and s["ventilation"] is None and s["co2_ppm"] == 695)
sc.done()

# ---------------------------------------------------------------------------
# 7. Gap markers in the shadow log
# ---------------------------------------------------------------------------
def gap_lines(sc):
    f = sc.log_dir / "verdict_log.txt"
    return [l.split("\t") for l in f.read_text().splitlines() if "\tgap\t" in l] if f.exists() else []


set_payload()
sc = Scenario(air=clean_air, wx=clean_wx)
sc.run()
sc.run(advance=60)
check("steady polling writes no gap marker", gap_lines(sc) == [])
t_before = sc.t
sc.run(advance=8 * 3600)
g = gap_lines(sc)
check("first run after an 8-hour shutdown writes one 'offline' marker", len(g) == 1 and g[0][6].startswith("kind=offline"), str(g))
check("...naming when it started, when it ended and how long (8h 0m)",
      iso(t_before) in g[0][5] and iso(sc.t) in g[0][5] and "(8h 0m)" in g[0][5] and g[0][6] == "kind=offline gap_sec=28800", g[0][5] if g else "")
sc.run(advance=60)
check("...and only one: the next run adds nothing", len(gap_lines(sc)) == 1)
sc.run(advance=200)
check("a short blip (200 s between runs) is not a gap", len(gap_lines(sc)) == 1)

# device down for ten minutes while the provider keeps running: 'unreachable', not 'offline'
STATE["mode"] = "500"
for _ in range(10):
    sc.run(advance=60)
down_start = sc.t - 9 * 60
set_payload()
sc.run(advance=60)
g = gap_lines(sc)
check("device down 10 minutes then back: one 'unreachable' marker (and not 'offline')",
      len(g) == 2 and g[1][6].startswith("kind=unreachable"), str(g[1:] ))
check("...which says the provider was running", "could not read the device" in g[1][5], g[1][5] if len(g) > 1 else "")
STATE["mode"] = "500"
for _ in range(2):
    sc.run(advance=60)
set_payload()
sc.run(advance=60)
check("a two-minute device blip is not marked", len(gap_lines(sc)) == 2)
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx)
sc.run()
STATE["mode"] = "500"
sc.run(advance=60)
set_payload()
sc.run(advance=10 * 3600)
g = gap_lines(sc)
check("shutdown during which the device was already down: one marker, 'offline'", len(g) == 1 and g[0][6].startswith("kind=offline"), str(g))
sc.done()

# ---------------------------------------------------------------------------
# 8. Where the logs live
# ---------------------------------------------------------------------------
set_payload()
shared = Path(tempfile.mkdtemp(prefix="agshared_"))
(shared / "indoor_1min.csv").write_text("utc_time\n2026-10-01 00:00\n")
(shared / "manifest.json").write_text("{}")
(shared / "inputs-20200101.csv").write_text("epoch\n1\n")
os.utime(shared / "inputs-20200101.csv", (1_577_836_800, 1_577_836_800))
sc = Scenario(advisor_extra=f'shadow = true\nlog_dir = "{shared}"', air=clean_air, wx=clean_wx)
drive(sc, 4, rco2=1200)
check("[advisor] log_dir is honored: input log and verdict log go there", any(shared.glob("inputs-2*.csv")) and (shared / "verdict_log.txt").exists(),
      str(sorted(p.name for p in shared.iterdir())))
check("...and not into the default data-root folder or the runtime folder",
      not sc.log_dir.exists() and not list(sc.state_dir.glob("inputs-*.csv")))
check("pruning old input logs removes only inputs-*.csv: the export's files that share the folder are untouched",
      not (shared / "inputs-20200101.csv").exists() and (shared / "indoor_1min.csv").read_text() == "utc_time\n2026-10-01 00:00\n"
      and (shared / "manifest.json").read_text() == "{}")
check("the advisor state and lock stay in the engine-private runtime folder",
      (sc.state_dir / "advisor_state.json").exists() and not (shared / "advisor_state.json").exists())
sc.done()
shutil.rmtree(shared, ignore_errors=True)

sc = Scenario(data_env=False, air=clean_air, wx=clean_wx)
(sc.cfg / "core.toml").write_text(f'[paths]\ndata_root = "{sc.dir / "coredata"}"\n')
sc.run(); sc.run(advance=60)
check("without GTEX62_DATA_DIR, core.toml [paths] data_root decides: logs in <data_root>/airgradient/<profile>/logs",
      any((sc.dir / "coredata" / "airgradient" / "indoor" / "logs").glob("inputs-*.csv")),
      str(sorted(str(p.relative_to(sc.dir)) for p in sc.dir.rglob("inputs-*.csv"))))
sc.done()

real_home_logs = Path.home() / ".local" / "share" / "gtex62-core" / "airgradient" / "indoor" / "logs"
check("none of these tests wrote into the real data root", not real_home_logs.exists())

# ---------------------------------------------------------------------------
# 9. Outdoor wind for the input log (METAR primary, OpenWeather second column)
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario()
mod = sc.load()
NOW = 1_791_480_000                                   # 2026-10-08 16:00:00Z
pw = lambda raw, now=NOW: mod.parse_metar_wind(raw, now)
w = pw("METAR KMEM 081654Z 05004KT 10SM CLR 29/10 A3006 RMK AO2 SLP175 T02890100 $")
check("METAR wind: from 050 at 4 kt, no gust, observation time parsed",
      (w["wind_dir"], w["wind_kt"], w["wind_gust_kt"], w["wind_variable"]) == (50, 4.0, None, 0) and w["metar_obs"] == "2026-10-08T16:54:00Z", str(w))
w = pw("METAR KMEM 081654Z AUTO 27015G25KT 10SM CLR 29/10 A3006")
check("gusts parsed (270 at 15 gusting 25), AUTO reports handled", (w["wind_dir"], w["wind_kt"], w["wind_gust_kt"]) == (270, 15.0, 25.0), str(w))
w = pw("SPECI KMEM 081654Z 00000KT 10SM CLR 29/10 A3006")
check("calm (00000KT): speed 0 and no direction", (w["wind_kt"], w["wind_dir"]) == (0.0, None), str(w))
w = pw("METAR KMEM 081654Z VRB03KT 10SM CLR 29/10 A3006")
check("variable wind (VRB03KT): speed kept, no direction, flagged", (w["wind_kt"], w["wind_dir"], w["wind_variable"]) == (3.0, None, 1), str(w))
w = pw("METAR XXXX 081654Z 05008MPS CAVOK 20/10 Q1015")
check("metres per second are converted to knots", abs(w["wind_kt"] - 15.6) < 0.1, str(w))
w = pw("METAR KMEM 081654Z 10SM CLR 29/10 A3006")
check("a report with no wind group: no wind, observation time still set", "wind_kt" not in w and w["metar_obs"] == "2026-10-08T16:54:00Z", str(w))
check("empty, missing and non-string input give nothing and never raise", pw("") == {} and pw(None) == {} and pw(123) == {} and pw("garbage text")  == {})
w = mod.parse_metar_wind("METAR KMEM 302355Z 05004KT 10SM CLR", 1_790_899_200 + 60)   # now = 2026-10-01 00:01Z
check("a report from the last minutes of the previous month is dated to that month", w["metar_obs"] == "2026-09-30T23:55:00Z", str(w))
sc.done()

# the log columns, and the header migration of a file started by an older version
set_payload()
raw = lambda sc_: "METAR KMEM %s 05004KT 10SM CLR 29/10 A3006" % time.strftime("%d%H%MZ", time.gmtime(sc_.t - 600))
sc = Scenario(air=clean_air, wx=dict(clean_wx, wind_mph=4.61))
sc.set_outdoor(wx=dict(clean_wx, wind_mph=4.61))
dav = sc.cache / "shared" / "aviation" / "home"; dav.mkdir(parents=True, exist_ok=True)
(dav / "current.json").write_text(json.dumps({"metar_raw": raw(sc)}))
sc.run(); sc.run(advance=60)
r = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))[-1]
check("input log rows carry METAR wind and OpenWeather speed",
      r["out_wind_kt"] == "4.0" and r["out_wind_dir"] == "50" and r["out_wind_gust_kt"] == "" and r["out_wind_mph_owm"] == "4.61" and r["metar_obs"].endswith("Z"), str({k: r[k] for k in r if "wind" in k or k == "metar_obs"}))
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx)
sc.log_dir.mkdir(parents=True, exist_ok=True)
day = time.strftime("%Y%m%d", time.localtime(sc.t + 60))
oldcols = ["epoch", "utc", "co2_ppm", "verdict"]
with open(sc.log_dir / f"inputs-{day}.csv", "w", newline="") as fh:
    w_ = csv.writer(fh); w_.writerow(oldcols); w_.writerow([1, "2026-10-08T00:00:00Z", 500, "NEUTRAL"])
sc.run(advance=60)
rows_m = list(csv.DictReader(open(sc.log_dir / f"inputs-{day}.csv")))
check("a file started under an older header is rewritten once under the current one: old row kept and padded, new row aligned",
      len(rows_m) == 2 and rows_m[0]["co2_ppm"] == "500" and rows_m[0]["out_wind_kt"] == "" and rows_m[1]["co2_ppm"] != "" and list(rows_m[0])[-1] == "out_aq_forecast_aqi", str(list(rows_m[0])[-3:]))
sc.run(advance=60)
check("later rows keep appending under the migrated header", len(list(csv.DictReader(open(sc.log_dir / f"inputs-{day}.csv")))) in (2, 3))
sc.done()

# no aviation cache at all: the log still works, wind columns blank
sc = Scenario(air=clean_air, wx=clean_wx)
sc.run(); sc.run(advance=60)
r = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))[-1]
check("without an aviation cache the wind columns are blank and nothing breaks", r["out_wind_kt"] == "" and r["metar_obs"] == "" and r["co2_ppm"] != "")
sc.done()

# Concurrency: a second writer while the lock is held backs off
sc = Scenario()
import fcntl
sc.state_dir.mkdir(parents=True, exist_ok=True)
holder = open(sc.state_dir / "lock", "w"); fcntl.flock(holder, fcntl.LOCK_EX)
sc.run()
check("a run while another holds the lock exits without writing",
      not (sc.cache / "shared" / "airgradient" / "indoor" / "status.json").exists() or sc.status()["generated_at"] is None)
fcntl.flock(holder, fcntl.LOCK_UN); holder.close()
sc.run(advance=1)
check("and works normally once the lock is free", sc.status()["state"] == "ok")
sc.done()

# ---------------------------------------------------------------------------
# 10. Weather hazards: thunder and rain now (METAR, OpenWeather) and expected (TAF), wind against the windows
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario()
mod = sc.load()
flags = mod.wx_token_flags
check("present weather: RA, -RA, +TSRA, VCTS, VCSH, DZ are weather; BR, FG, SN, BKN020, KMEM are not",
      flags("RA") == (False, True) and flags("-RA") == (False, True) and flags("+TSRA") == (True, True) and flags("VCTS") == (True, False)
      and flags("VCSH") == (False, True) and flags("DZ") == (False, True) and flags("BR") == (False, False) and flags("FG") == (False, False)
      and flags("SN") == (False, False) and flags("BKN020") == (False, False) and flags("KMEM") == (False, False) and flags("") == (False, False))
NOWW = 1_792_155_000                                  # 2026-10-16 12:50:00Z
mw = lambda raw: mod.parse_metar_weather(raw, NOWW)
check("METAR present weather: thunder and rain found, the remarks section ignored",
      mw("METAR KMEM 161254Z 35013G27KT 3SM -TSRA BKN023 18/12 A3014 RMK AO2")["ts"] is True
      and mw("METAR KMEM 161254Z 35013KT 10SM BKN023 18/12 A3014 RMK AO2 RAB05")["rain"] is False
      and mw("METAR KMEM 161254Z 35013KT 4SM RA BR OVC010 18/12 A3014")["rain"] is True and mw("")  == {})
TAF1 = ("TAF KMEM 161120Z 1612/1718 18010KT P6SM SCT040\n FM161700 19012KT P6SM BKN030\n TEMPO 1618/1621 4SM -TSRA BKN025CB\n"
        " PROB30 1620/1623 VRB25G40KT 1SM +TSRA\n FM170000 36010KT P6SM SCT050")
per = mod.parse_taf(TAF1, NOWW)
check("TAF: five groups, FM replaces the prevailing period, TEMPO and PROB are windows of their own",
      len(per) == 5 and per[1]["start"] - per[0]["start"] == 5 * 3600 and per[0]["end"] == per[1]["start"], str(per))
check("TAF: a group without a wind takes the prevailing one; VRB gives none; TS and rain flagged",
      per[2]["wind_deg"] == 190 and per[2]["ts"] and per[2]["rain"] and per[3]["wind_deg"] is None and per[3]["ts"] and per[4]["wind_deg"] == 360)
o3 = mod.taf_outlook(TAF1, NOWW, 3 * 3600)
o6 = mod.taf_outlook(TAF1, NOWW, 6 * 3600)
check("TAF look-ahead: the 18Z thunder is 4.5 h away: outside 3 h, inside 6 h, with the wind of that group",
      o3 == {"ts_min": None, "rain_min": None, "rain_wind_deg": None} and o6["ts_min"] == 310.0 and o6["rain_min"] == 310.0 and o6["rain_wind_deg"] == 190, str((o3, o6)))
check("TAF already over, empty or garbage: nothing, and never raises",
      mod.taf_outlook(TAF1, 1_792_400_000, 3 * 3600) == {} and mod.taf_outlook("", NOWW, 3600) == {} and mod.taf_outlook(None, NOWW, 3600) == {}
      and mod.parse_taf("garbage in, garbage out", NOWW) == [])
sc.done()


def hours(sc_, **kw):
    return dict(kw)


def ddhh(t):
    g = time.gmtime(t)
    return "%02d%02d" % (g.tm_mday, g.tm_hour)


def aviation_cache(sc_, metar=None, taf=None, age=0):
    d = sc_.cache / "shared" / "aviation" / "home"; d.mkdir(parents=True, exist_ok=True)
    iso_ = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    (d / "current.json").write_text(json.dumps({"generated_at": iso_(sc_.t - age), "metar_raw": metar, "taf_raw": taf}))


def taf_with(sc_, wx_group, start_min, wind="18010KT", base_wind="18010KT"):
    """A TAF issued an hour ago, valid 24 h, with one TEMPO group starting at the first hour boundary at least `start_min`
    minutes from now (TAF times are whole hours; this keeps the test independent of the time of day)."""
    t0 = -(-(sc_.t + 60 * start_min) // 3600) * 3600
    iss = time.gmtime(sc_.t - 3600)
    return ("TAF KMEM %02d%02d%02dZ %s/%s %s P6SM SCT040\n TEMPO %s/%s %s %s" %
            (iss.tm_mday, iss.tm_hour, iss.tm_min, ddhh(sc_.t - 3600), ddhh(sc_.t + 23 * 3600), base_wind,
             ddhh(t0), ddhh(t0 + 7200), wind, wx_group))


ONFACE = "shadow = false\nwindow_facing_deg = 180"
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=500, wind_deg=200))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("raining with the wind from the south toward south-facing windows: hard CLOSE, alert shown, even with a CO2 need",
      v["verdict"] == "CLOSE" and v["class"] == "hazard" and v["alert_visible"] and v["alert_text"] == "CLOSE WIN // RAIN", str(v))
cols = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))[-1]
check("the weather inputs are in the input log", cols["out_rain_min"] == "0.0" and cols["out_ts_min"] == "" and cols["out_wind_deg"] == "200.0", str(cols))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=500, wind_deg=20))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("raining with the wind from the north: airing is still advised, with a wind-shift note",
      v["verdict"] == "OPEN" and "raining: a wind shift could blow rain in" in v["reason"], str(v))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=502, wind_deg=270))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("wind from the west is exactly 90 degrees from a south window: still the window side", v["alert_text"] == "CLOSE WIN // RAIN", str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=502, wind_deg=269.0 - 180 + 180 - 180))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("wind from 89 degrees (north-east side, 91 from the windows): not the window side", v["alert_text"] != "CLOSE WIN // RAIN", str(v))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=dict(clean_wx, wx_code=500, wind_deg=200))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("without window_facing_deg rain is only a note", v["verdict"] == "OPEN" and "raining: a wind shift" in v["reason"], str(v))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=211, wind_deg=20))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("OpenWeather thunderstorm: hard CLOSE regardless of the wind direction",
      v["verdict"] == "CLOSE" and v["alert_text"] == "CLOSE WIN // STORM" and "thunderstorm now" in v["reason"], str(v))
sc.done()
sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=dict(clean_wx, wx_code=211))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("thunder closes even with no window direction configured", v["alert_text"] == "CLOSE WIN // STORM", str(v))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar="METAR KMEM %s 18010KT 3SM +TSRA BKN020 24/20 A2990" % time.strftime("%d%H%MZ", time.gmtime(sc.t - 600)), taf=None)
v = drive(sc, 3, rco2=1200)["ventilation"]
check("a METAR thunderstorm closes even when OpenWeather says clear", v["alert_text"] == "CLOSE WIN // STORM", str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar="METAR KMEM %s 18010KT 3SM +TSRA BKN020 24/20 A2990" % time.strftime("%d%H%MZ", time.gmtime(sc.t - 3 * 3600)), taf=None)
v = drive(sc, 3, rco2=1200)["ventilation"]
check("a METAR more than 90 minutes old is not 'now'", v["verdict"] == "OPEN", str(v))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-TSRA BKN025CB", 90))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("TAF thunder 90 minutes out: hard CLOSE, 'expected within', minutes counted from now",
      v["alert_text"] == "CLOSE WIN // STORM" and "expected within" in v["reason"], str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-TSRA BKN025CB", 240))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("TAF thunder four hours out is beyond the 180 minute look-ahead", v["verdict"] == "OPEN", str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE + "\nstorm_lookahead_min = 360", air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-TSRA BKN025CB", 240))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("storm_lookahead_min = 360 brings it in", v["alert_text"] == "CLOSE WIN // STORM", str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-TSRA BKN025CB", 90), age=4 * 3600)
v = drive(sc, 3, rco2=1200)["ventilation"]
check("an aviation cache more than 2 hours old is not trusted for the TAF", v["verdict"] == "OPEN", str(v))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-RA BKN025", 60, wind="19012KT"))
v = drive(sc, 12, rco2=1200)["ventilation"]       # past the 10 minute dwell: the first minutes published CLOSE (block, no sustained CO2 yet)
check("TAF rain expected with the forecast wind toward the windows: a soft drawback, so BRIEF not OPEN",
      v["verdict"] == "BRIEF" and "rain expected within" in v["reason"] and "toward the windows" in v["reason"], str(v))
sc.done()
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=800, wind_deg=200))
aviation_cache(sc, metar=None, taf=taf_with(sc, "-RA BKN025", 60, wind="36012KT"))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("TAF rain with the forecast wind from the north: OPEN, with a note", v["verdict"] == "OPEN" and "rain expected within" in v["reason"], str(v))
sc.done()

# an advisory CLOSE that becomes a hazard under the same verdict still raises an alert
sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, temp_f=92.0, wx_code=800, wind_deg=200))
drive(sc, 4, rco2=450)
v1 = sc.status()["ventilation"]
sc.set_outdoor(wx=dict(clean_wx, temp_f=92.0, wx_code=211, wind_deg=200))
drive(sc, 2, rco2=450)
v2 = sc.status()["ventilation"]
check("a hot-outside advisory CLOSE shows nothing, then a thunderstorm under the same verdict raises the STORM alert",
      v1["verdict"] == "CLOSE" and v1["class"] == "advisory" and not v1["alert_visible"] and v2["class"] == "hazard"
      and v2["alert_visible"] and v2["alert_text"] == "CLOSE WIN // STORM", str((v1, v2)))
sc.done()

sc = Scenario(advisor_extra=ONFACE, air=clean_air, wx=dict(clean_wx, wx_code=500, wind_deg=200))
sc.set_outdoor(wx=dict(clean_wx, wx_code=500, wind_deg=200))
(sc.cache / "shared" / "weather" / "home" / "current.json").write_text(json.dumps(
    {"provider_updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(sc.t - 7200)), **clean_wx, "wx_code": 500, "wind_deg": 200}))
v = drive(sc, 3, rco2=1200)["ventilation"]
check("a stale weather cache is not used for 'raining now'", v["verdict"] == "OPEN", str(v))
sc.done()

# ---------------------------------------------------------------------------
# 11. Trend columns: the one-hour and 24-hour change in status.json
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario(air=clean_air, wx=clean_wx)
sc.run()
t0 = sc.status()
check("first reading: the trend block exists with every metric None",
      isinstance(t0.get("trend"), dict) and set(t0["trend"]) == {"co2_ppm", "pm1_ugm3", "pm25_ugm3", "pm10_ugm3", "pm03_per_dl", "voc_index", "nox_index"}
      and all(v == {"h1_pct": None, "h24_pct": None} for v in t0["trend"].values()), str(t0.get("trend")))
for _ in range(10):
    sc.run(advance=60)
check("ten minutes in: still no one-hour change", sc.status()["trend"]["co2_ppm"]["h1_pct"] is None)
set_payload(rco2=500)
for _ in range(60):
    sc.run(advance=60)
set_payload(rco2=700)
for _ in range(14):
    sc.run(advance=60)
tr_ = sc.status()["trend"]
check("an hour later with CO2 up from 500 to 700: +40%, and a steady metric reads 0%", tr_["co2_ppm"]["h1_pct"] == 40 and tr_["voc_index"]["h1_pct"] == 0, str(tr_["co2_ppm"]) + str(tr_["voc_index"]))
check("the 24-hour change is still None (no data from yesterday)", tr_["co2_ppm"]["h24_pct"] is None)
st_ = json.loads((sc.cache / "runtime" / "airgradient" / "indoor" / "advisor_state.json").read_text())
check("the trend history lives in the provider state, and stays small", "trend" in st_ and len(json.dumps(st_["trend"])) < 60000, str(len(json.dumps(st_.get("trend", {})))))
sc.done()

# trend history seeded from yesterday's input log: the 24-hour change works on the first reading
sc = Scenario(air=clean_air, wx=clean_wx)
sc.log_dir.mkdir(parents=True, exist_ok=True)
set_payload(rco2=600)
yday = time.strftime("%Y%m%d", time.localtime(sc.t + 60 - 86400))
with open(sc.log_dir / f"inputs-{yday}.csv", "w", newline="") as fh:
    w_ = csv.writer(fh)
    w_.writerow(["epoch", "utc", "co2_ppm", "pm25_ugm3", "pm10_ugm3", "pm1_ugm3", "pm03_per_dl", "voc_index", "nox_index"])
    for k in range(0, 40):                                              # 20 minutes of 30 s rows around this time yesterday
        t_ = sc.t + 60 - 86400 - 600 + 30 * k
        w_.writerow([int(t_), "", 400, 3.0, 5.0, 2.0, 800, 50, 1])
for _ in range(3):
    sc.run(advance=60)
tr2 = sc.status()["trend"]
check("seeded from yesterday's input log: the 24-hour change (400 then, 600 now = +50%) is there on the first reading, the one-hour change is not",
      tr2["co2_ppm"]["h24_pct"] == 50 and tr2["co2_ppm"]["h1_pct"] is None, str(tr2["co2_ppm"]))
sc.done()

# the seven-day HI and LO, seeded from the input logs of the last days
sc = Scenario(air=clean_air, wx=clean_wx)
sc.log_dir.mkdir(parents=True, exist_ok=True)
set_payload(rco2=600)
for back, co2_ in ((5, 1200), (2, 350)):
    day_ = time.strftime("%Y%m%d", time.localtime(sc.t + 60 - back * 86400))
    with open(sc.log_dir / f"inputs-{day_}.csv", "w", newline="") as fh:
        w_ = csv.writer(fh)
        w_.writerow(["epoch", "utc", "co2_ppm", "pm25_ugm3", "pm10_ugm3", "pm1_ugm3", "pm03_per_dl", "voc_index", "nox_index"])
        for k in range(0, 10):
            w_.writerow([int(sc.t + 60 - back * 86400 + 30 * k), "", co2_, 3.0, 5.0, 2.0, 800, 50, 1])
sc.run(advance=60)
sc.run(advance=60)
ex_ = sc.status()
check("the week's HI and LO come from the input logs of the last days (CO2 1200 five days ago, 350 two days ago, 600 now)",
      ex_["extremes"]["co2_ppm"] == {"hi": 1200.0, "lo": 350.0}, str(ex_.get("extremes", {}).get("co2_ppm")))
check("the span says the history reaches back about five days", 100 <= ex_["extremes_span_h"] <= 130, str(ex_.get("extremes_span_h")))
sc.run(advance=60)
check("a later reading keeps them (state), without reading the logs again", sc.status()["extremes"]["co2_ppm"]["hi"] == 1200.0)
sc.done()
sc = Scenario(air=clean_air, wx=clean_wx)
sc.run()
e0 = sc.status()
check("a fresh install: extremes are the first reading, span 1", e0["extremes"]["co2_ppm"]["hi"] == e0["extremes"]["co2_ppm"]["lo"] and e0["extremes_span_h"] == 1, str(e0.get("extremes_span_h")))
sc.done()

# ---------------------------------------------------------------------------
# 12. Trend history from Home Assistant's export (opt-in: [trend] use_ha_export)
# ---------------------------------------------------------------------------
def ha_csv(sc_, minutes_back, co2):
    d = sc_.dir / "data" / "airgradient" / "indoor" / "ha_export"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "indoor_1min.csv", "w", newline="") as fh:
        w_ = csv.writer(fh)
        w_.writerow(["local_time", "utc_time", "co2_ppm", "pm03_per_dl", "pm1_ugm3", "pm25_ugm3", "pm10_ugm3", "voc_index", "temp_f", "humidity_pct", "nox_index"])
        for k in range(minutes_back, 5, -1):                      # up to 5 minutes before the provider's first reading
            t_ = sc_.t + 60 - 60 * k
            w_.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(t_)), time.strftime("%Y-%m-%d %H:%M", time.gmtime(t_)),
                         co2, 800, 4.0, 5.0, 6.0, 50, 75.0, 50.0, 1])
    return d / "indoor_1min.csv"


set_payload(rco2=600)
sc = Scenario(air=clean_air, wx=clean_wx, toml_extra="[trend]\nuse_ha_export = true\n")
ha_csv(sc, 120, 400)
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
check("with [trend] use_ha_export the one-hour change is there on the first reading (CO2 400 an hour ago, 600 now = +50%), and says it came from HA",
      st_["trend"]["co2_ppm"]["h1_pct"] == 50 and st_["trend_from_ha"] is True, str(st_["trend"]["co2_ppm"]) + str(st_.get("trend_from_ha")))
check("the week's HI and LO took the export too (CO2 400 an hour ago is the LO, 600 now the HI)", st_["extremes"]["co2_ppm"] == {"hi": 600.0, "lo": 400.0}, str(st_["extremes"]["co2_ppm"]))
# a state kept from before the seven-day HI and LO: the export it already read has not been folded into them yet
state_file = sc.cache / "runtime" / "airgradient" / "indoor" / "advisor_state.json"
old_ = json.loads(state_file.read_text())
old_["trend"].pop("ext", None)
old_["trend"].pop("ext_ha", None)
state_file.write_text(json.dumps(old_))
sc.run(advance=60)
st_ = sc.status()
check("an upgrade: the export the provider had already read (same file, no new export) is folded into the HI and LO once",
      st_["extremes"]["co2_ppm"]["lo"] == 400.0 and json.loads(state_file.read_text())["trend"].get("ext_ha") is True, str(st_["extremes"]["co2_ppm"]))
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx)
ha_csv(sc, 120, 400)
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
check("without the option the export is ignored: no one-hour change, trend_from_ha false", st_["trend"]["co2_ppm"]["h1_pct"] is None and st_["trend_from_ha"] is False, str(st_["trend"]["co2_ppm"]))
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx, toml_extra="[trend]\nuse_ha_export = true\n")
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
check("option on but no export file yet: no error, nothing from HA", st_["state"] == "ok" and st_["trend"]["co2_ppm"]["h1_pct"] is None and st_["trend_from_ha"] is False)
ha_csv(sc, 120, 400)
for _ in range(2):
    sc.run(advance=60)
st_ = sc.status()
check("the export appears later: the next reading picks it up", st_["trend"]["co2_ppm"]["h1_pct"] == 50 and st_["trend_from_ha"] is True, str(st_["trend"]["co2_ppm"]))
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx, toml_extra="[trend]\nuse_ha_export = true\n")
ha_csv(sc, 130, 400)
for _ in range(70):
    sc.run(advance=60)
st_ = sc.status()
check("an hour later the comparison bin is the provider's own (600 then, 600 now): 0%, and the HA flag goes away",
      st_["trend"]["co2_ppm"]["h1_pct"] == 0 and st_["trend_from_ha"] is False, str(st_["trend"]["co2_ppm"]) + str(st_.get("trend_from_ha")))
sc.done()

# the export reader on its own
sc = Scenario()
mod = sc.load()
p_ = sc.dir / "x.csv"
p_.write_text("local_time,utc_time,co2_ppm,voc_index,temp_f\n2026-10-26 11:00,2026-10-26 16:00,420,50,70\nbroken line\n2026-10-26 11:01,2026-10-26 16:01,,51,70\n2026-10-26 11:02,not a time,430,52,70\n")
rows_ = mod.ha_history_rows(p_, 0)
check("the HA export reader: valid rows only, blank cells are None, a missing file or junk gives []",
      len(rows_) == 2 and rows_[0][1]["co2_ppm"] == 420.0 and rows_[1][1]["co2_ppm"] is None and rows_[0][0] == 1_793_030_400
      and mod.ha_history_rows(sc.dir / "nope.csv", 0) == [], str(rows_))
sc.done()

# ---------------------------------------------------------------------------
# 13. Event notices (opt-in: [notices] enabled)
# ---------------------------------------------------------------------------
set_payload()
sc = Scenario(air=clean_air, wx=clean_wx, toml_extra="[notices]\nenabled = true\n")
for _ in range(75):
    sc.run(advance=60)
st_ = sc.status()
check("calm for an hour with notices on: an empty notices list", st_["notices"] == [], str(st_["notices"]))
set_payload(pm02Compensated=95.0, tvocIndex=400)
for _ in range(4):
    sc.run(advance=60)
st_ = sc.status()
types_ = {n["type"]: n for n in st_["notices"]}
check("PM2.5 jumps to 95 and VOC to 400: a PM SPIKE and a VOC SPIKE notice, each with its text, start and expiry",
      set(types_) == {"pm_spike", "voc_spike"} and types_["pm_spike"]["text"] == "PM SPIKE // 2.5: 95" and types_["voc_spike"]["text"] == "VOC SPIKE // 400"
      and types_["pm_spike"]["since"].endswith("Z") and types_["pm_spike"]["expires_at"].endswith("Z"), str(st_["notices"]))
set_payload()
for _ in range(12):
    sc.run(advance=60)
check("back to normal: the notices clear", sc.status()["notices"] == [], str(sc.status()["notices"]))
sc.done()

set_payload()
sc = Scenario(air=clean_air, wx=clean_wx)
for _ in range(75):
    sc.run(advance=60)
set_payload(pm02Compensated=95.0, tvocIndex=400)
for _ in range(4):
    sc.run(advance=60)
check("without [notices] the list is always empty, spike or not", sc.status()["notices"] == [])
sc.done()

# ---------------------------------------------------------------------------
# 14. The air provider's extras: NWS air-quality products and AirNow's forecast
# ---------------------------------------------------------------------------
def write_extras(sc_, nws=None, forecast=None, age=0):
    d = sc_.cache / "shared" / "air" / "home"; d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(sc_.t - age))
    doc = {"profile": "home"}
    if nws is not None:
        doc["nws"] = {"ok": True, "fetched_at": stamp, "alerts": [{"event": e, "effective": "2026-10-26T09:00:00-05:00", "expires": "2026-10-27T06:00:00-05:00"} for e in nws]}
    if forecast is not None:
        today_ = time.strftime("%Y-%m-%d", time.localtime(sc_.t))
        tomorrow_ = time.strftime("%Y-%m-%d", time.localtime(sc_.t + 86400))
        later_ = time.strftime("%Y-%m-%d", time.localtime(sc_.t + 3 * 86400))
        rows_ = [{"pollutant": forecast.get("pollutant", "PM2.5"), "aqi": forecast["aqi"], "action_day": bool(forecast.get("action_day")),
                  "date_valid": forecast.get("date", today_)}]
        if forecast.get("extra_rows"):
            rows_ += [{"pollutant": "OZONE", "aqi": 160, "action_day": True, "date_valid": later_}]
        doc["forecast"] = {"ok": True, "fetched_at": stamp, "action_day": any(r["action_day"] for r in rows_), "rows": rows_}
    (d / "extras.json").write_text(json.dumps(doc))


set_payload(rco2=1200)
sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx, toml_extra="[notices]\nenabled = true\n")
write_extras(sc, nws=["Air Quality Alert", "Air Stagnation Advisory"], forecast=dict(aqi=112, action_day=True))
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
v_ = st_["ventilation"]
check("an NWS Air Quality Alert in the air extras: hard CLOSE with its alert text, shown (shadow off)",
      v_["verdict"] == "CLOSE" and v_["class"] == "hazard" and v_["alert_text"] == "CLOSE WIN // NWS AIR QUALITY" and v_["alert_visible"], str(v_))
texts_ = [n["text"] for n in st_["notices"]]
check("the products and the action day also become notices (facts that outlast the 60 minute alert cap)",
      "NWS AIR QUALITY ALERT" in texts_ and "NWS AIR STAGNATION ADVISORY" in texts_ and "AQI ACTION DAY: PM2.5 112" in texts_, str(texts_))
check("each NWS notice carries the product's own effective and expiry times", [n for n in st_["notices"] if n["type"] == "nws"][0]["expires_at"] == "2026-10-27T06:00:00-05:00")
row_ = list(csv.DictReader(open(next(sc.log_dir.glob("inputs-*.csv")))))[-1]
check("the input log records the NWS events and the forecast AQI", row_["out_nws_events"] == "Air Quality Alert;Air Stagnation Advisory" and row_["out_aq_forecast_aqi"] == "112", str({k: row_[k] for k in ("out_nws_events", "out_aq_forecast_aqi")}))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx, toml_extra="[notices]\nenabled = true\n")
write_extras(sc, nws=["Air Quality Alert"], forecast=dict(aqi=112, action_day=True), age=7200)
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
check("an NWS fetch more than 90 minutes old is not trusted (no hard close, no notice); the forecast, under 12 hours old, still is",
      st_["ventilation"]["verdict"] == "OPEN" and [n["text"] for n in st_["notices"]] == ["AQI ACTION DAY: PM2.5 112"], str((st_["ventilation"]["verdict"], st_["notices"])))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx, toml_extra="[notices]\nenabled = true\n")
write_extras(sc, forecast=dict(aqi=120, action_day=True, date=time.strftime("%Y-%m-%d", time.localtime(BASE_T + 86400)), extra_rows=True))
for _ in range(3):
    sc.run(advance=60)
st_ = sc.status()
check("a forecast for tomorrow is labelled so; a forecast three days out (an action day too) is ignored",
      "AirNow forecast tomorrow: PM2.5 120 (action day)" in st_["ventilation"]["reason"] and "OZONE" not in st_["ventilation"]["reason"]
      and [n["text"] for n in st_["notices"]] == ["ACTION DAY TMRW: PM2.5 120"], str((st_["ventilation"]["reason"], st_["notices"])))
sc.done()

sc = Scenario(advisor_extra="shadow = false", air=clean_air, wx=clean_wx)
write_extras(sc, nws=[], forecast=dict(aqi=64))
for _ in range(3):
    sc.run(advance=60)
check("an empty alert list and a moderate forecast change nothing", sc.status()["ventilation"]["verdict"] == "OPEN" and "AirNow" not in sc.status()["ventilation"]["reason"])
sc.done()

# ---------------------------------------------------------------------------
# history.json for the ENV display: only when asked for, about once a minute, never in the way
# ---------------------------------------------------------------------------
def hist_path(sc_):
    return sc_.cache / "shared" / "airgradient" / "indoor" / "history.json"


set_payload()
sc = Scenario(air=clean_air, wx=clean_wx)
sc.run()
check("no [history] table: no history.json", not hist_path(sc).exists())
v_ = sc.status()["ventilation"]
check("status.json carries the advisor's codes and latches", all(isinstance(v_[k], list) for k in ("needs", "blocks", "latched")), str(v_))
sc.done()

sc = Scenario(air=clean_air, wx=clean_wx, toml_extra="[history]\nenabled = true\n")
sc.run()
h_ = json.loads(hist_path(sc).read_text())
check("[history] enabled: history.json with 288 five-minute bins ending in the current reading",
      h_["v"] == 1 and h_["n"] == 288 and len(h_["indoor"]["co2_ppm"]) == 288 and h_["indoor"]["co2_ppm"][-1] == 695
      and h_["profile"] == "indoor" and h_["generated_at"] == iso(sc.t), str((h_["v"], h_["indoor"]["co2_ppm"][-3:])))
os.utime(hist_path(sc), (sc.t, sc.t))          # the scenario clock is not the filesystem's
first_ = hist_path(sc).read_text()
sc.run(advance=30)
check("...not rebuilt 30 seconds later", hist_path(sc).read_text() == first_)
sc.run(advance=30)
check("...rebuilt after a minute", json.loads(hist_path(sc).read_text())["generated_at"] == iso(sc.t))
os.utime(hist_path(sc), (sc.t, sc.t))
STATE["mode"] = "500"
sc.run(advance=60)
check("an unreachable device still refreshes the history (the hole is part of it)",
      json.loads(hist_path(sc).read_text())["generated_at"] == iso(sc.t))
set_payload()
hist_path(sc).unlink()
hist_path(sc).mkdir()                          # make the write fail
check("a failing history write leaves the run and status.json untouched",
      sc.run(advance=60) == 0 and sc.status()["state"] == "ok" and sc.status()["generated_at"] == iso(sc.t))
sc.done()

# ---------------------------------------------------------------------------
# The HA machine's 30-hour extract: pulled to the runtime directory, filling the trend history and the strips
# ---------------------------------------------------------------------------
import gzip

set_payload()
extract_dir = Path(tempfile.mkdtemp(prefix="agtest_share_"))
extract_file = extract_dir / "extract.json.gz"
sc = Scenario(air=clean_air, wx=clean_wx,
              toml_extra=f'[history]\nenabled = true\n[trend]\nuse_ha_export = true\n[ha_export]\nprefix = "sensor.t_"\n'
                         f'windows_open = "input_boolean.w"\n[ha_extract]\npath = "{extract_file}"\n')


def entity(rows):
    return {"unit": None, "rows": rows}


with gzip.open(extract_file, "wt") as f:
    start = sc.t - 30 * 3600
    json.dump({"v": 1, "generated": sc.t, "start": start, "entities": {
        "sensor.t_carbon_dioxide": entity([[start + i * 120, str(600 + i % 3)] for i in range(30 * 30)]),
        "input_boolean.w": entity([[start - 60, "off"], [sc.t - 3600, "on"]])}}, f)
for _ in range(4):
    sc.run(advance=60)          # the trend compares a few current readings with an hour ago
    os.utime(hist_path(sc), (sc.t, sc.t))
st_ = sc.status()
h_ = json.loads(hist_path(sc).read_text())
check("the extract is copied into the engine's runtime directory", (sc.state_dir / "ha_extract.json.gz").exists())
check("the history takes the hours the provider missed, and the window state, from it",
      sum(v is not None for v in h_["indoor"]["co2_ppm"]) > 270 and h_["strips"]["win"]["state"] == "OPEN" and not h_["ha_stale"],
      str((h_["strips"]["win"]["state"], h_["ha_stale"])))
check("the 1H trend is filled from it within minutes, marked as Home Assistant's", st_["trend"]["co2_ppm"]["h1_pct"] is not None
      and st_["trend_from_ha"], str((st_["trend"].get("co2_ppm"), st_["trend_from_ha"])))
sc.done()
shutil.rmtree(extract_dir, ignore_errors=True)

# ---------------------------------------------------------------------------
# CLEAN AIR meter: status.json "clean_air"
# ---------------------------------------------------------------------------
set_payload(pm02Compensated=1.0, pm10=2.0)
sc = Scenario(air=dict(pm25=4.3, pm10=3.0))
sc.run()
ca_ = sc.status()["clean_air"]
check("clean_air: the block has every key", set(ca_) == {"state", "indoor", "outdoor", "delta", "position", "saturated",
                                                         "full_scale", "deadband"}, str(ca_))
check("clean_air: PM sub-indices of both sides, the difference and the marker position",
      (ca_["state"], ca_["indoor"], ca_["outdoor"], ca_["delta"], ca_["position"]) == ("ok", 6, 24, -18, -0.36), str(ca_))
check("clean_air: the indoor readings are kept in the engine-private state, not in status.json",
      len(json.loads((sc.state_dir / "advisor_state.json").read_text())["clean_air"]["samples"]) == 1
      and "samples" not in ca_)
set_payload(pm02Compensated=90.0, pm10=100.0)
sc.run(advance=30)
ca_ = sc.status()["clean_air"]
check("clean_air: a spike is averaged with the earlier reading, not shown at full height",
      ca_["state"] == "ok" and 6 < ca_["indoor"] < 160, str(ca_))
sc.run(advance=11 * 60)
ca_ = sc.status()["clean_air"]
check("clean_air: eleven minutes later the spike has left the average", ca_["indoor"] > 160 and ca_["position"] == 1.0,
      str(ca_))
sc.run(advance=3 * 3600)
ca_ = sc.status()["clean_air"]
check("clean_air: the air data three hours old (past [advisor.outdoor] air_max_age_sec) is stale, values kept",
      ca_["state"] == "stale" and ca_["position"] == 0.0 and ca_["outdoor"] == 24, str(ca_))
sc.done()

set_payload()
sc = Scenario()
sc.run()
ca_ = sc.status()["clean_air"]
check("clean_air: no outdoor air cache is missing, never a guess",
      ca_["state"] == "missing" and ca_["indoor"] is None and ca_["position"] == 0.0, str(ca_))
sc.done()

set_payload()
sc = Scenario(air=dict(pm25=4.3, pm10=3.0), toml_extra="[clean_air]\nfull_scale = 100\ndeadband = 1\n")
sc.run()
ca_ = sc.status()["clean_air"]
check("clean_air: the scale and the deadband come from the profile", ca_["full_scale"] == 100 and ca_["deadband"] == 1, str(ca_))
sc.done()

set_payload()
sc = Scenario(air=dict(pm25=4.3, pm10=3.0), toml_extra="[clean_air]\nenabled = false\n")
sc.run()
check("clean_air: disabled in the profile, the block is null and no samples are kept",
      sc.status()["clean_air"] is None
      and "clean_air" not in json.loads((sc.state_dir / "advisor_state.json").read_text()))
sc.done()

set_payload()
sc = Scenario(air=dict(pm25=4.3, pm10=3.0))
sc.run()
STATE["mode"] = "500"
sc.run(advance=60)
ca_ = sc.status()["clean_air"]
check("clean_air: while the device is unreachable the carried block says stale", ca_["state"] == "stale", str(ca_))
sc.done()

server.shutdown()
print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: " + "; ".join(FAILURES))
    sys.exit(1)
print("all provider tests passed")
