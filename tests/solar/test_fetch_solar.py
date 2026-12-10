#!/usr/bin/env python3
"""Regression tests for providers/solar/fetch_solar.sh's handling of the weather cache's units.

Run directly (this repo has no test runner):

    python3 tests/solar/test_fetch_solar.py

The real script runs against a temporary config/cache tree with a fake `curl` first on PATH that always
fails, so Open-Meteo is never contacted and nothing real is read or written.

The defect: the weather temperature was taken as Fahrenheit whatever the cache's units, so with a metric
weather profile the infrared estimate lost its temperature term and meta.temp_f / temp_c were wrong.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
SCRIPT = CORE / "providers" / "solar" / "fetch_solar.sh"
FAILURES = []
TS = 1_791_000_000                   # solar noon in these cases: halfway between sunrise and sunset


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


def run(raw=None, current=None):
    """One provider run over the given weather cache files. Returns (IR, norm IR, temp_f, temp_c)."""
    d = Path(tempfile.mkdtemp(prefix="solartest_"))
    cfg, cache, bin_dir = d / "config", d / "cache", d / "bin"
    wx = cache / "shared" / "weather" / "home"
    for p in (cfg / "profiles" / "solar", wx, bin_dir):
        p.mkdir(parents=True)
    (bin_dir / "curl").write_text("#!/bin/sh\nexit 22\n")
    (bin_dir / "curl").chmod(0o755)
    (cfg / "profiles" / "solar" / "home.toml").write_text(
        'profile_id = "home"\nenabled = true\n[location]\nlat = 40.0\nlon = -90.0\ntimezone = "UTC"\n')
    if raw is not None:
        sky = {"dt": TS, "sys": {"sunrise": TS - 20000, "sunset": TS + 20000}, "clouds": {"all": 0}}
        (wx / "raw_current.json").write_text(json.dumps({**sky, **raw}))
    if current is not None:
        (wx / "current.json").write_text(json.dumps(current))
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               GTEX62_CONFIG_DIR=str(cfg), GTEX62_CACHE_DIR=str(cache),
               GTEX62_CONKY_CONFIG_DIR=str(cfg), GTEX62_CONKY_CACHE_DIR=str(cache))
    r = subprocess.run(["bash", str(SCRIPT), "home"], env=env, capture_output=True, text=True, timeout=60)
    out = cache / "shared" / "solar" / "home" / "current.json"
    doc = json.loads(out.read_text()) if out.exists() else None
    shutil.rmtree(d, ignore_errors=True)
    if doc is None:
        print(r.stderr[-300:])
        return None
    return (doc["values"]["IR"], doc["norm"]["IR"], doc["meta"]["temp_f"], doc["meta"]["temp_c"])


def both(units, temp):
    """Raw and normalized weather files as the weather provider writes them."""
    return {"raw": {"main": {"temp": temp}, "request_units": units}, "current": {"units": units, "temp_f": temp}}


def main():
    warm = (78.76, 0.79, 51.44, 10.8)      # 51.44 F, full sun, clear sky
    got = run(**both("imperial", 51.44))
    check("imperial", got == warm, got)
    got = run(**both("metric", 10.8))
    check("metric gives the same estimate and temperatures", got == warm, got)
    got = run(**both("standard", 283.95))
    check("standard (Kelvin) too", got == warm, got)
    got = run(current={"units": "metric", "temp_f": 10.8, "provider_updated_at": "2026-10-03T00:00:00Z"})
    check("no raw file: the normalized file's units are used", got is not None and got[2:] == (51.44, 10.8), got)
    got = run(raw={"main": {"temp": 10.8}}, current={"units": "metric", "temp_f": 10.8})
    check("raw file with no recorded units: the normalized file's are used", got == warm, got)
    got = run(raw={"main": {"temp": 51.44}, "request_units": "imperial"}, current={"units": "metric", "temp_f": 10.8})
    check("the raw temperature goes with the raw file's units", got == warm, got)
    got = run(raw={"main": {"temp": 51.44}}, current={})
    check("no units anywhere: imperial", got == warm, got)
    got = run(raw={"request_units": "metric"}, current={"units": "metric"})
    check("no temperature: 0 F as before, not 0 C", got is not None and (got[0], got[2]) == (65, 0), got)

    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
