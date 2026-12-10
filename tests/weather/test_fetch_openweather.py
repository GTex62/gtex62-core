#!/usr/bin/env python3
"""Regression tests for providers/weather/fetch_openweather.sh's handling of a units change.

Run directly (this repo has no test runner):

    python3 tests/weather/test_fetch_openweather.py

The real script runs against a temporary config/cache tree with a fake `curl` first on PATH, so no
request leaves the machine and nothing real is read or written. The fake answers in whatever units
the URL asks for, or fails.

The defect: current.json took its `units` label from the profile, while the raw response it labelled
was reused by age alone. Switching the profile's units made 52 F read as 52 C until the TTL passed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent.parent
SCRIPT = CORE / "providers" / "weather" / "fetch_openweather.sh"
FAILURES = []

# One moment of weather, in each unit system: (now, forecast low, forecast high).
TEMPS = {"imperial": (52.0, 50.0, 59.0), "metric": (11.1, 10.0, 15.0)}

FAKE_CURL = r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
state = Path(os.environ["FAKE_OWM_DIR"])
url = next(a for a in sys.argv[1:] if a.startswith("http"))
with (state / "calls").open("a") as f:
    f.write(("current" if "/weather?" in url else "forecast") + "\n")
if (state / "down").exists():
    sys.exit(22)
units = url.split("units=")[1].split("&")[0]
now_t, low, high = json.loads((state / "temps.json").read_text())[units]
now = int(time.time())
sky = [{"id": 800, "icon": "01d"}]
if "/weather?" in url:
    print(json.dumps({"dt": now, "name": "Testville", "coord": {"lat": 40.0, "lon": -90.0}, "weather": sky,
                      "main": {"temp": now_t, "humidity": 50, "pressure": 1013},
                      "wind": {"speed": 3, "deg": 90}, "clouds": {"all": 0}}))
else:
    print(json.dumps({"city": {"timezone": 0}, "list": [
        {"dt": now + i * 60, "main": {"temp": t}, "weather": sky, "clouds": {"all": 0}}
        for i, t in enumerate((low, high))]}))
'''


def check(label, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


class Site:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="owmtest_"))
        self.cfg, self.cache = self.dir / "config", self.dir / "cache"
        self.out = self.cache / "shared" / "weather" / "home"
        self.state = self.dir / "fake"
        bin_dir = self.dir / "bin"
        for p in (self.cfg / "profiles" / "weather", self.state, bin_dir):
            p.mkdir(parents=True)
        (bin_dir / "curl").write_text(FAKE_CURL)
        (bin_dir / "curl").chmod(0o755)
        (self.state / "temps.json").write_text(json.dumps(TEMPS))
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                        FAKE_OWM_DIR=str(self.state),
                        GTEX62_CONFIG_DIR=str(self.cfg), GTEX62_CACHE_DIR=str(self.cache),
                        GTEX62_CONKY_CONFIG_DIR=str(self.cfg), GTEX62_CONKY_CACHE_DIR=str(self.cache))
        self.units("imperial")

    def units(self, units):
        (self.cfg / "profiles" / "weather" / "home.toml").write_text(
            'profile_id = "home"\nenabled = true\n[location]\nlat = 40.0\nlon = -90.0\ntimezone = "UTC"\n'
            f'[request]\nunits = "{units}"\ncache_ttl_sec = 300\n[credentials]\nowm_api_key = "x"\n')

    def down(self, is_down=True):
        flag = self.state / "down"
        flag.touch() if is_down else flag.unlink(missing_ok=True)

    def age(self, seconds):
        """Backdate the raw cache files."""
        for p in self.out.glob("raw_*.json"):
            os.utime(p, (time.time() - seconds,) * 2)

    def run(self):
        """One provider run. Returns (current, forecast, status, requests made)."""
        (self.state / "calls").write_text("")
        r = subprocess.run(["bash", str(SCRIPT), "home"], env=self.env, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            print(r.stderr[-300:])
        read = lambda n: json.loads((self.out / n).read_text()) if (self.out / n).exists() else {}
        return (read("current.json"), read("forecast_daily.json"), read("status.json"),
                (self.state / "calls").read_text().split())

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def seen(cur, fc):
    day = (fc.get("days") or [{}])[0]
    return (cur.get("units"), cur.get("temp_f"), fc.get("units"), day.get("low_f"), day.get("high_f"))


def expect(units):
    now_t, low, high = TEMPS[units]
    return (units, now_t, units, min(low, now_t), max(high, now_t))


def main():
    site = Site()
    try:
        cur, fc, st, calls = site.run()
        check("imperial: values and labels", seen(cur, fc) == expect("imperial"), seen(cur, fc))
        cur, fc, st, calls = site.run()
        check("fresh cache in the same units is reused", calls == [], calls)

        site.units("metric")
        cur, fc, st, calls = site.run()
        check("switch to metric refetches both despite a fresh cache", calls == ["current", "forecast"], calls)
        check("switch to metric: values match the label", seen(cur, fc) == expect("metric"), seen(cur, fc))

        site.units("imperial")
        site.down()
        cur, fc, st, calls = site.run()
        check("switch while the fetch fails keeps the cache's own units", seen(cur, fc) == expect("metric"), seen(cur, fc))
        check("...and reports degraded", st.get("state") == "degraded", st)
        site.down(False)
        cur, fc, st, calls = site.run()
        check("next good fetch moves to the new units", seen(cur, fc) == expect("imperial"), seen(cur, fc))

        # Only one of the two files follows the switch: today's high/low must not mix units.
        site.units("metric")
        shutil.copy(site.out / "raw_forecast.json", site.dir / "old_forecast.json")
        site.run()
        shutil.copy(site.dir / "old_forecast.json", site.out / "raw_forecast.json")
        site.down()
        site.age(600)
        cur, fc, st, calls = site.run()
        day = fc["days"][0]
        check("metric current with imperial forecast: no mixing",
              (cur["units"], fc.get("units"), day["low_f"], day["high_f"]) == ("metric", "imperial", 50.0, 59.0),
              seen(cur, fc))
        site.down(False)

        # A cache written before raw files recorded their units.
        site.run()
        for p in site.out.glob("raw_*.json"):
            raw = json.loads(p.read_text())
            raw.pop("request_units", None)
            p.write_text(json.dumps(raw))
        cur, fc, st, calls = site.run()
        check("cache with no recorded units is refetched", calls == ["current", "forecast"], calls)
    finally:
        site.close()

    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
