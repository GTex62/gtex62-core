#!/usr/bin/env python3
# providers/airgradient/ha_extract.py
# The engine's side of the Home Assistant extract: a gzipped JSON of the last 30 hours of raw recorder rows, written on
# the HA machine by scripts/ha-side/airgradient_extract.py onto the share the engine already reads.
#
# The share is a network mount that can hang while the HA machine is down, so the provider never touches it. It starts
# this file as a detached helper that copies the extract to the engine's own runtime directory (only when it changed), and
# reads that local copy. Nothing here contacts Home Assistant.
#
# The helper also asks for the full export (the systemd unit) as a fallback: only after the provider has been off for a
# while, or when the ENV widget is opened, and only when the extract is missing or old. Never on a timer: each export
# copies the whole recorder database. The export's own --min-age guard covers repeated restarts.
#
#   ha_extract.py sync --dest FILE [--src FILE] [--catch-up]
#   ha_extract.py open [PROFILE]          # for a widget that shows Home Assistant data, as it opens
import argparse
import fcntl
import gzip
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ha_resample as rs  # noqa: E402

LOCAL_NAME = "ha_extract.json.gz"
FRESH_SEC = 15 * 60                      # older than this: the HA side is not delivering
UNIT = "gtex62-airgradient-ha-export.service"
MAX_BYTES = 20_000_000


def source_path(profile: dict):
    """[ha_extract] path: where the HA machine's extract appears on this one, or None when not set up."""
    p = (profile.get("ha_extract") or {}).get("path")
    return Path(str(p)).expanduser() if p else None


def wants_export(profile: dict) -> bool:
    """Whether anything here uses Home Assistant history, so a catch-up export is worth asking for."""
    ha = profile.get("ha_export") or {}
    uses = (profile.get("trend") or {}).get("use_ha_export") or (profile.get("history") or {}).get("enabled")
    return bool(ha.get("prefix")) and ha.get("enabled") is not False and bool(uses)


def fresh(path: Path, now: float) -> bool:
    try:
        return now - path.stat().st_mtime < FRESH_SEC
    except OSError:
        return False


def pull(src: Path, dest: Path) -> bool:
    """Copy src over dest when it differs, keeping src's mtime. One puller at a time, so a hung mount leaves one process
    waiting, not a pile of them."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest.with_name(dest.name + ".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        try:
            st = src.stat()
            if st.st_size > MAX_BYTES:
                return False
            if dest.exists() and dest.stat().st_mtime == st.st_mtime and dest.stat().st_size == st.st_size:
                return False
            data = src.read_bytes()
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(data)
            os.utime(tmp, (st.st_atime, st.st_mtime))
            tmp.replace(dest)
            return True
        except OSError:
            return False


def request_export() -> bool:
    """Start the export unit without waiting for it. Does nothing where the unit is not installed."""
    override = os.getenv("GTEX62_HA_EXPORT_CMD")                      # for tests
    if override:
        cmd = override.split()
    else:
        config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        if not (config / "systemd" / "user" / UNIT).exists():
            return False
        cmd = ["systemctl", "--user", "start", "--no-block", UNIT]
    try:
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sync(src, dest: Path, catch_up: bool):
    if src is not None:
        pull(src, dest)
    if catch_up and not fresh(dest, time.time()):
        request_export()


def start(profile: dict, dest: Path, catch_up: bool):
    """From the provider: pull in a detached process and return at once."""
    src = source_path(profile)
    catch_up = catch_up and wants_export(profile)
    if src is None and not catch_up:
        return
    if os.getenv("GTEX62_HA_EXTRACT_SYNC"):                           # for tests
        sync(src, dest, catch_up)
        return
    cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "sync", "--dest", str(dest)]
    cmd += ["--src", str(src)] if src is not None else []
    cmd += ["--catch-up"] if catch_up else []
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


# -----------------------------------------------------------------------
# Reading the local copy
# -----------------------------------------------------------------------

def load(path: Path, profile: dict):
    """{"generated", "rows", "weather", "tags", "fan"} from a local copy of the extract, or None. `rows` have the columns of the
    export's indoor_1min.csv, with `epoch` for the time; the entities come from [ha_export] in the profile."""
    cfg = profile.get("ha_export") or {}
    prefix = cfg.get("prefix")
    if not prefix:
        return None
    try:
        with gzip.open(path, "rb") as f:
            doc = json.loads(f.read(MAX_BYTES * 5))
        if doc.get("v") != 1:
            return None
        entities = doc["entities"]
        begin = float(doc["start"])

        def raw(eid):
            return (entities.get(eid) or {}).get("rows") or [] if eid else []

        series = {}
        for col, suffix in rs.SENSORS:
            eid = prefix + suffix
            values = [(r[0], rs.number(r[1])) for r in raw(eid)]
            if col == "temp_f":
                values, _ = rs.fahrenheit(values, (entities.get(eid) or {}).get("unit"))
            series[col] = ([t for t, _ in values], [v for _, v in values])
        thermostat = [(r[0], r[1], r[2] if len(r) > 2 else {}) for r in raw(cfg.get("thermostat"))]
        extras = {}
        for col, key, convert, decimals in (("heater_w", "heater", rs.number, 2), ("humidifier_w", "humidifier", rs.number, 2),
                                            ("windows_open", "windows_open", rs.onoff, None)):
            values = [(r[0], convert(r[1])) for r in raw(cfg.get(key))]
            extras[col] = ([t for t, _ in values], [v for _, v in values], decimals)

        rows = []
        span = rs.minute_range(series)
        if span:
            first = max(span[0], (int(begin // 60) + 1) * 60)       # the row before the window only seeds the holds
            silence = float(cfg.get("max_silence_sec") or rs.DEFAULT_MAX_SILENCE_SEC)
            for m, row in rs.minute_rows(series, thermostat, extras, first, span[1], silence):
                rows.append(dict(row, epoch=m))

        weather = []
        for r in raw(cfg.get("weather")):
            if r[0] >= begin and len(r) > 2:
                a = rs.weather_fahrenheit(r[2])
                weather.append((float(r[0]), rs.number(a.get("temperature")), rs.number(a.get("dew_point"))))
        tags = []
        for label, eid in (cfg.get("tags") or {}).items():
            for r in raw(eid):
                v = rs.onoff(r[1])
                if v is not None:
                    tags.append((float(r[0]), str(label).upper()[:8], v))
        fan = (float(thermostat[-1][0]), thermostat[-1][2].get("fan_mode")) if thermostat else None
        return {"generated": float(doc.get("generated") or 0), "rows": rows, "weather": weather, "tags": tags, "fan": fan}
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy the Home Assistant extract locally; ask for an export if it is old.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--src", type=Path)
    s.add_argument("--dest", type=Path, required=True)
    s.add_argument("--catch-up", action="store_true")
    o = sub.add_parser("open")
    o.add_argument("profile", nargs="?", default="indoor")
    args = ap.parse_args(argv)
    if args.cmd == "sync":
        sync(args.src, args.dest, args.catch_up)
        return 0
    home = Path.home()
    config = Path(os.getenv("GTEX62_CONFIG_DIR") or os.getenv("GTEX62_CONKY_CONFIG_DIR") or home / ".config" / "gtex62-core")
    cache = Path(os.getenv("GTEX62_CACHE_DIR") or os.getenv("GTEX62_CONKY_CACHE_DIR")
                 or Path(os.getenv("XDG_CACHE_HOME") or home / ".cache") / "gtex62-core")
    try:
        with open(config / "profiles" / "airgradient" / f"{args.profile}.toml", "rb") as f:
            profile = tomllib.load(f)
    except (OSError, ValueError):
        return 0
    sync(source_path(profile), cache / "runtime" / "airgradient" / args.profile / LOCAL_NAME, wants_export(profile))
    return 0


if __name__ == "__main__":
    sys.exit(main())
