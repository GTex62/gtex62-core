#!/usr/bin/env python3
"""Replay history.json for real past days and print the Watch Log candidates, for judging the event
thresholds by eye. Not part of run-tests.sh: it reads this machine's logs, and nothing it prints
belongs in the repo.

    python3 tests/airgradient/replay_history.py YYYYMMDD [YYYYMMDD ...]
    python3 tests/airgradient/replay_history.py --dir /path/to/ha_export YYYYMMDD

Each day is replayed as of 23:59 local. The directory holds inputs-YYYYMMDD.csv and the export's
CSVs; without --dir it is [advisor] log_dir of the airgradient profile. Reads only.
"""
import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    import tomllib
except ImportError:
    import tomli as tomllib

CORE = Path(__file__).resolve().parent.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(CORE / "providers" / "airgradient"))
import history as hi  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("days", nargs="+", metavar="YYYYMMDD")
ap.add_argument("--profile", default="indoor")
ap.add_argument("--dir", help="folder with the input logs and the export CSVs")
args = ap.parse_args()

cfg_root = Path(os.environ.get("GTEX62_CONFIG_DIR") or Path.home() / ".config" / "gtex62-core")
try:
    profile = tomllib.loads((cfg_root / "profiles" / "airgradient" / f"{args.profile}.toml").read_text())
except (OSError, ValueError):
    profile = {}
folder = args.dir or (profile.get("advisor") or {}).get("log_dir")
if not folder or not Path(folder).expanduser().is_dir():
    print("no data directory here: nothing to replay (give --dir)")
    sys.exit(0)
folder = Path(folder).expanduser()
thresholds = (profile.get("advisor") or {}).get("thresholds") or {}

# the provider reads only the tail of each export file; a past day needs the whole file
_tail = hi.tail_csv
hi.tail_csv = lambda path, _n: _tail(path, 1 << 30)


def clock(t):
    return datetime.fromtimestamp(t).strftime("%H:%M")


def value(e):
    if e["kind"].startswith("step"):
        return f"{e['from']:g} > {e['to']:g}"
    if e["kind"] in ("spike", "flat"):
        return f"{e['to']:g}"
    if e["kind"] == "gap":
        return f"{e['minutes'] / 60:.1f} H"
    return ""


bad = []
for day in args.days:
    now = datetime.strptime(day + " 23:59", "%Y%m%d %H:%M").timestamp()
    doc = hi.collect(now, profile, folder, folder, Path("/nonexistent"), "home", thresholds)
    known = sum(v is not None for v in doc["indoor"]["co2_ppm"])
    print(f"\n== {day}: indoor bins {known}/{doc['n']}")
    if not known:
        print("   no data")
        continue
    shown = doc["events"][:7]
    for e in sorted(shown, key=lambda e: e["t"]):
        print(f"   {clock(e['t'])}  {e['metric']:<12} {e['kind']:<8} {value(e):<14} score {e['score']:g}")
    if len(doc["events"]) > len(shown):
        print(f"   +{len(doc['events']) - len(shown)} more")
    for r in doc["remarks"]:
        if r["kind"] == "high7d":
            print(f"   remark: 7D HIGH {r['metric']} {r['value']:g} at {datetime.fromtimestamp(r['t']):%a %m-%d %H:%M}")
    # invariants that must hold for any day
    if any(not doc["t0"] <= e["t"] <= doc["now"] for e in doc["events"]):
        bad.append(f"{day}: an event outside the 24 hour window")
    if any(len(v) != doc["n"] for v in doc["indoor"].values()) \
            or any(len(o["v"]) != doc["n"] or len(o["fill"]) != doc["n"] for o in doc["outdoor"].values()) \
            or any(len(s["bins"]) != doc["n"] for s in doc["strips"].values()):
        bad.append(f"{day}: a series that is not {doc['n']} long")

print()
for line in bad:
    print("[FAIL] " + line)
sys.exit(1 if bad else 0)
