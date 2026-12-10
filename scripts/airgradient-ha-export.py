#!/usr/bin/env python3
"""Archive Home Assistant's history for the AirGradient indoor sensors, and keep a rolling window of it.

Home Assistant keeps raw sensor history for only 10 days (`recorder: purge_keep_days: 10`) and keeps
running while this machine is off, so it holds the nights the engine's own shadow log cannot. This tool
copies what HA has into plain CSV files in the engine's persistent data root, merging with anything
already archived so that a re-run after HA has purged old rows never loses them. Run on a systemd user
timer (boot + 2.5 minutes, then daily; systemd/user/gtex62-airgradient-ha-export.timer) it is a catch-up job:
whatever HA still has that the archive lacks is added.

It reads HA's recorder database READ-ONLY, through a private copy: the database file and its write-ahead
log are copied to a temporary directory first, so nothing on the HA side is opened, locked or modified.
The live provider reads its CSVs only as optional extras (trend history, the 24-hour history); this tool is the only
writer of them.

    python3 scripts/airgradient-ha-export.py [--profile indoor] [--out DIR] [--keep-months N] [--min-age MINUTES]
    python3 scripts/airgradient-ha-export.py [--profile indoor] --print-ha-setup

Every run copies the whole database, so runs are guarded: only one at a time (a lock in the output folder), and with
--min-age (the systemd unit passes it) nothing is done when the last successful export is that recent.

--print-ha-setup prints what to add to Home Assistant so that it writes the small 30-hour extract the engine reads
between exports (scripts/ha-side/airgradient_extract.py, [ha_extract] in the profile). It reads no database.

Settings come from the `[ha_export]` section of the airgradient profile TOML
(~/.config/gtex62-core/profiles/airgradient/<profile>.toml; see indoor.toml.example), and any command-line
flag overrides them. `prefix` (the entity id prefix of the AirGradient sensors) has no default and must be set.

Writes, under <data_root>/airgradient/<profile>/ha_export/ (data_root from core.toml, default
~/.local/share/gtex62-core):

    indoor_1min.csv        the nine AirGradient sensors resampled to one row per minute, plus dew point,
                           and the thermostat's setpoint, whether the AC was cooling and whether the air
                           handler's fan was running (it pulses on its own in "Circulation" mode), and whether it
                           was heating (`ac_heating`, from the same thermostat as `ac_cooling`)
    outdoor_weather.csv    HA's own outdoor weather entity (temperature, humidity, dew point, ...), as recorded;
                           temperature and dew point converted to Fahrenheit when HA records Celsius
    thermostat.csv         thermostat state changes
    zone_thermostats.csv   optional: state changes of other zones' thermostats (one row per change, an `entity`
                           column), for comparing the rooms of a house with the AirGradient room
    heater_power.csv       optional: the power (W) of a metered space heater, one row per change of the plug's power
                           sensor; indoor_1min.csv then also gets a `heater_w` column (the heater's power as of each
                           minute start), so heater on-time and level line up with the room's readings
    humidifier_power.csv   optional: the same for a metered humidifier (one row per change of the plug's power sensor);
                           indoor_1min.csv then also gets a `humidifier_w` column
    windows_open.csv       optional: state changes of an on/off helper that says the windows are open (an `input_boolean`
                           toggle, or any entity whose state is "on"/"off"), one row per change (1 = on, 0 = off);
                           indoor_1min.csv then also gets a `windows_open` column (1/0 as of each minute start, blank
                           before the helper's first recorded state)
    tags.csv               optional: state changes of the on/off helpers listed in [ha_export.tags] (LABEL = entity), such as
                           toggles switched on while vacuuming or cleaning with chemicals: utc_time, local_time, tag, state
    statistics_hourly.csv  HA's long-term hourly statistics (kept indefinitely) for the nine sensors
    archive/               rows that have aged out of the rolling window, one gzip per file per month
    manifest.json          what was exported, from where, coverage, retention and units

Rolling window: the CSVs above hold the last `keep_months` months (default 12, so there is always a
year of data to analyze, a full seasonal cycle). Older rows are moved, not deleted, into
archive/<name>-YYYY-MM.csv.gz and merged into an existing month file if there is one. `keep_months = 0`
keeps everything live. The tool never deletes an archive file.

Resampling: each minute holds the value as of its START (the last reading strictly before it), the same
convention as tests/airgradient/fixtures/week_1min.csv, so a replay built from this export lines up with the
validated fixture. Home Assistant writes a row only when a value CHANGES, so a reading is held until the next
change (NOx can hold one value for 10 hours), so a sensor is held until its next change and goes blank on an
"unavailable"/"unknown" state. Whole minutes are blank when none of the fast sensors (CO2 and the particle
channels, which record every minute or two) has recorded anything for --max-silence-sec (default 15 minutes):
Home Assistant, the recorder or the device was down, and holding a value would invent a steady room.
"""
import argparse
import csv
import fcntl
import gzip
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import tomllib
import calendar
from datetime import date, datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

HOME = Path.home()
CORE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE / "providers" / "airgradient"))
from ha_resample import DEFAULT_MAX_SILENCE_SEC, SENSORS, fahrenheit, minute_range, minute_rows, weather_fahrenheit  # noqa: E402

DEFAULT_KEEP_MONTHS = 12
WEATHER_ATTRS = ("temperature", "humidity", "dew_point", "pressure", "wind_speed", "wind_bearing", "visibility")
TOOL = "airgradient-ha-export 1"


def load_toml(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except Exception:
        return {}


def default_out(profile):
    cfg_root = Path(os.getenv("GTEX62_CONFIG_DIR") or os.getenv("GTEX62_CONKY_CONFIG_DIR") or HOME / ".config" / "gtex62-core")
    data_root = (load_toml(cfg_root / "core.toml").get("paths") or {}).get("data_root") or str(HOME / ".local" / "share" / "gtex62-core")
    return Path(data_root).expanduser() / "airgradient" / profile / "ha_export", cfg_root


def default_tz(cfg_root):
    name = ((load_toml(cfg_root / "site.toml").get("location") or {}).get("home") or {}).get("timezone")
    if name and ZoneInfo:
        try:
            return ZoneInfo(name), name
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo, "system local"


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(db: Path, tmp: Path):
    """Copy the database and its WAL/SHM into `tmp` so it can be read without touching HA's files."""
    last_err = None
    for _ in range(3):
        try:
            dest = tmp / db.name
            shutil.copy2(db, dest)
            for suffix in ("-wal", "-shm"):
                src = Path(str(db) + suffix)
                if src.exists():
                    shutil.copy2(src, Path(str(dest) + suffix))
            con = sqlite3.connect(str(dest))
            con.execute("pragma query_only = on")
            con.execute("select count(*) from states_meta").fetchone()   # fails now if the copy is inconsistent
            return con, "snapshot"
        except sqlite3.DatabaseError as exc:   # copied mid-write: try again
            last_err = exc
            time.sleep(1)
    # Last resort: read the original in place, immutable (ignores the WAL, so the newest minutes may be missing)
    con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
    return con, f"immutable (snapshot failed: {last_err})"


def metadata_id(con, entity_id):
    r = con.execute("select metadata_id from states_meta where entity_id = ?", (entity_id,)).fetchone()
    return r[0] if r else None


def numeric_states(con, mid):
    """(ts, value) per recorded change; value is None for unknown/unavailable, which blanks the hold."""
    rows = []
    for ts, s in con.execute("select last_updated_ts, state from states where metadata_id = ? and last_updated_ts is not null "
                             "order by last_updated_ts", (mid,)):
        try:
            rows.append((ts, float(s)))
        except (TypeError, ValueError):
            rows.append((ts, None))
    return rows


def onoff_states(con, mid):
    """(ts, 1/0) per recorded change of an on/off entity; None for unknown/unavailable, which blanks the hold."""
    out = []
    for ts, s in con.execute("select last_updated_ts, state from states where metadata_id = ? and last_updated_ts is not null "
                             "order by last_updated_ts", (mid,)):
        out.append((ts, 1 if s == "on" else (0 if s == "off" else None)))
    return out


def unit_of(con, mid):
    r = con.execute("select a.shared_attrs from states s join state_attributes a on a.attributes_id = s.attributes_id "
                    "where s.metadata_id = ? order by s.last_updated_ts desc limit 1", (mid,)).fetchone()
    try:
        return json.loads(r[0]).get("unit_of_measurement") if r and r[0] else None
    except ValueError:
        return None


def attr_states(con, mid):
    out = []
    for ts, st, raw in con.execute("select s.last_updated_ts, s.state, a.shared_attrs from states s "
                                   "left join state_attributes a on a.attributes_id = s.attributes_id "
                                   "where s.metadata_id = ? and s.last_updated_ts is not null order by s.last_updated_ts", (mid,)):
        try:
            attrs = json.loads(raw) if raw else {}
        except ValueError:
            attrs = {}
        out.append((ts, st, attrs))
    return out


def read_rows(path: Path, header):
    """Rows of a (possibly gzipped) CSV as {key-less list in header order}; [] if absent."""
    if not path.exists():
        return []
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="", encoding="utf-8") as f:
        return [[row.get(h, "") for h in header] for row in csv.DictReader(f)]


def write_rows(path: Path, header, rows):
    tmp = path.with_name(path.name + ".tmp")
    if path.suffix == ".gz":
        with open(tmp, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
                io.TextIOWrapper(gz, newline="", encoding="utf-8") as text:
            w = csv.writer(text)
            w.writerow(header)
            w.writerows(rows)
    else:
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
    tmp.replace(path)


def merge_rows(existing_rows, new_rows, header, key_cols):
    """Per-cell merge keyed on key_cols: a new value wins, but a blank never erases an archived value."""
    kidx = [header.index(k) for k in key_cols]
    merged = {}
    for row in existing_rows:
        merged[tuple(str(row[i]) for i in kidx)] = list(row)
    for row in new_rows:
        key = tuple(str(row[i]) for i in kidx)
        new = ["" if v is None else v for v in row]
        old = merged.get(key)
        merged[key] = new if old is None else [n if n != "" else o for n, o in zip(new, old)]
    return [r for _, r in sorted(merged.items(), key=lambda kv: kv[0])]


def months_back(d: date, n: int) -> date:
    y, m = d.year, d.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def archive_listing(archive_dir: Path):
    """{file name: data rows} for every archive file (they are small, so counting them each run is cheap)."""
    out = {}
    for p in sorted(archive_dir.glob("*.csv.gz")) if archive_dir.exists() else []:
        try:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                out[p.name] = max(sum(1 for _ in f) - 1, 0)
        except OSError:
            out[p.name] = None
    return out


def merge_csv(path: Path, header, new_rows, key_cols, time_col, cutoff=None, archive_dir=None):
    """Merge new_rows into `path`. Rows whose date (first 10 characters of `time_col`) is before `cutoff`
    (YYYY-MM-DD) are moved into archive_dir/<stem>-YYYY-MM.csv.gz instead of staying live. Returns
    (live rows, {archive file name: rows moved or merged this run})."""
    merged = merge_rows(read_rows(path, header), new_rows, header, key_cols)
    tcol = header.index(time_col)
    archived = {}
    live = merged
    if cutoff:
        live = [r for r in merged if str(r[tcol])[:10] >= cutoff]
        expired = [r for r in merged if str(r[tcol])[:10] < cutoff]
        months = {}
        for r in expired:
            months.setdefault(str(r[tcol])[:7], []).append(r)
        archive_dir.mkdir(parents=True, exist_ok=True)
        for month, rs in sorted(months.items()):
            ap = archive_dir / f"{path.stem}-{month}.csv.gz"
            write_rows(ap, header, merge_rows(read_rows(ap, header), rs, header, key_cols))   # archive first,
            archived[ap.name] = len(rs)
    write_rows(path, header, live)                                                          # then trim live
    return live, archived


def export_age_min(out: Path):
    """Minutes since the last successful export, from the manifest; None when there is none."""
    try:
        stamp = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["exported_at"]
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (time.time() - then) / 60.0


def ha_setup(profile: dict) -> str:
    """The shell_command and automation that make Home Assistant write the extract for this profile's entities."""
    cfg = profile.get("ha_export") or {}
    extract = profile.get("ha_extract") or {}
    entities = [cfg.get(k) for k in ("thermostat", "weather", "heater", "humidifier", "windows_open")]
    entities = [e for e in entities if e] + [e for e in (cfg.get("tags") or {}).values() if e]
    triggers = extract.get("triggers") or ([cfg["windows_open"]] if cfg.get("windows_open") else [])
    command = ["python3 /config/gtex62/airgradient_extract.py", "--out /config/gtex62/airgradient_extract.json.gz",
               f"--prefix {cfg.get('prefix')}"] + [f"--entity {e}" for e in entities]
    lines = ["# 1. Copy gtex62-core/scripts/ha-side/airgradient_extract.py to /config/gtex62/airgradient_extract.py",
             "",
             "# 2. In configuration.yaml (add the entry under shell_command: if there is one), then restart Home Assistant",
             "shell_command:", "  gtex62_airgradient_extract: >-"] + ["    " + c for c in command]
    lines += ["", "# 3. A new automation: Settings > Automations & scenes > Create automation > Edit in YAML",
              "alias: gtex62 AirGradient extract", "triggers:", '  - trigger: time_pattern', '    minutes: "/5"']
    if triggers:
        lines += ["  - trigger: state", "    entity_id:"] + [f"      - {e}" for e in triggers] + ['    to: ["on", "off"]']
    lines += ["actions:", '  - delay: "00:00:35"      # the recorder writes to the database every 30 s',
              "  - action: shell_command.gtex62_airgradient_extract", "mode: queued", "max: 3", "",
              "# 4. In the engine's profile, where the share shows that file:", "# [ha_extract]",
              '# path = "~/.local/ha-config/gtex62/airgradient_extract.json.gz"']
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--profile", default="indoor")
    ap.add_argument("--ha-db", type=Path, default=None, help="Home Assistant recorder database (default ~/.local/ha-config/home-assistant_v2.db)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--prefix", default=None, help="entity id prefix of the AirGradient sensors, e.g. sensor.<device>_ (required)")
    ap.add_argument("--thermostat", default=None, help="climate entity for setpoint and AC state (optional)")
    ap.add_argument("--zone-thermostat", action="append", default=None, dest="zone_thermostats",
                    help="climate entity of another zone, repeatable (optional; written to zone_thermostats.csv)")
    ap.add_argument("--weather", default=None, help="outdoor weather entity (optional)")
    ap.add_argument("--heater", default=None, help="power sensor (W) of a plug that meters a space heater (optional; adds heater_w and heater_power.csv)")
    ap.add_argument("--humidifier", default=None, help="power sensor (W) of a plug that meters a humidifier (optional; adds humidifier_w and humidifier_power.csv)")
    ap.add_argument("--windows-open", default=None, dest="windows_open",
                    help="on/off helper (e.g. input_boolean.office_windows_open) that says the windows are open (optional; adds windows_open and windows_open.csv)")
    ap.add_argument("--tag", action="append", default=None, dest="tags", metavar="LABEL=ENTITY",
                    help="on/off helper marking an activity, repeatable (optional; written to tags.csv)")
    ap.add_argument("--keep-months", type=int, default=None, help="months kept live; older rows are archived (default 12, 0 = keep all live)")
    ap.add_argument("--max-silence-sec", type=float, default=None,
                    help="blank a minute when none of the fast sensors has recorded for this long (default 900)")
    ap.add_argument("--tz", default=None, help="IANA time zone for the local_time column (default: site.toml, else system)")
    ap.add_argument("--min-age", type=float, default=0, metavar="MINUTES",
                    help="do nothing if the last successful export is newer than this")
    ap.add_argument("--print-ha-setup", action="store_true", help="print the Home Assistant side of the 30-hour extract and exit")
    ap.add_argument("--today", default=None, help=argparse.SUPPRESS)   # YYYY-MM-DD, for tests: the date the window is measured from
    args = ap.parse_args(argv)

    out_default, cfg_root = default_out(args.profile)
    profile = load_toml(cfg_root / "profiles" / "airgradient" / f"{args.profile}.toml")
    cfg = profile.get("ha_export") or {}
    if args.print_ha_setup:
        if not cfg.get("prefix"):
            print("set [ha_export] prefix and the entities in the airgradient profile first", file=sys.stderr)
            return 2
        print(ha_setup(profile))
        return 0
    if cfg.get("enabled") is False:
        print("ha_export is disabled in the profile ([ha_export] enabled = false)")
        return 0

    def pick(cli, key, default=None):
        return cli if cli is not None else cfg.get(key, default)
    ha_db = Path(str(pick(args.ha_db, "ha_db", HOME / ".local" / "ha-config" / "home-assistant_v2.db"))).expanduser()
    args.prefix = pick(args.prefix, "prefix")
    args.thermostat = pick(args.thermostat, "thermostat")
    args.weather = pick(args.weather, "weather")
    args.heater = pick(args.heater, "heater")
    args.humidifier = pick(args.humidifier, "humidifier")
    args.windows_open = pick(args.windows_open, "windows_open")
    tags = dict(t.split("=", 1) for t in args.tags if "=" in t) if args.tags is not None else (cfg.get("tags") or {})
    args.tags = {str(k).upper()[:8]: str(v) for k, v in tags.items() if v}
    zones = pick(args.zone_thermostats, "zone_thermostats", [])
    args.zone_thermostats = [str(z) for z in (zones if isinstance(zones, list) else [zones]) if z]
    args.max_silence_sec = float(pick(args.max_silence_sec, "max_silence_sec", DEFAULT_MAX_SILENCE_SEC))
    keep_months = int(pick(args.keep_months, "keep_months", DEFAULT_KEEP_MONTHS))
    if not args.prefix:
        print("no sensor entity prefix: set [ha_export] prefix in the airgradient profile or pass --prefix", file=sys.stderr)
        return 2
    if keep_months < 0:
        print("keep_months must be 0 or more", file=sys.stderr)
        return 2
    if args.out:
        out = args.out
    elif cfg.get("out"):
        out = Path(str(cfg["out"])).expanduser()
    else:
        out = out_default
    tzname_cfg = args.tz or cfg.get("tz")
    if tzname_cfg and ZoneInfo:
        tz, tzname = ZoneInfo(tzname_cfg), tzname_cfg
    else:
        tz, tzname = default_tz(cfg_root)
    args.ha_db = ha_db
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".export.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another export is running; nothing to do")
            return 0
        age = export_age_min(out)
        if args.min_age > 0 and age is not None and 0 <= age < args.min_age:
            print(f"last export {age:.0f} minutes ago (--min-age {args.min_age:g}); nothing to do")
            return 0
        return run_export(args, out, tz, tzname, keep_months)


def run_export(args, out, tz, tzname, keep_months):
    if not args.ha_db.exists():
        print(f"Home Assistant database not found: {args.ha_db} (is the mount up?)", file=sys.stderr)
        return 2
    today = date.fromisoformat(args.today) if args.today else datetime.now(tz).date()
    cutoff = months_back(today, keep_months).isoformat() if keep_months else None
    archive_dir = out / "archive"

    tmp = Path(tempfile.mkdtemp(prefix="agha_"))
    try:
        con, how = snapshot(args.ha_db, tmp)
        print(f"read {args.ha_db} via {how}")
        series, units, entities = {}, {}, {}
        for col, suffix in SENSORS:
            eid = args.prefix + suffix
            mid = metadata_id(con, eid)
            if mid is None:
                print(f"  missing entity: {eid}")
                continue
            rows = numeric_states(con, mid)
            unit = unit_of(con, mid)
            if col == "temp_f":
                rows, unit = fahrenheit(rows, unit)
            series[col] = ([t for t, _ in rows], [v for _, v in rows])
            units[col], entities[col] = unit, eid
        if not series:
            print("no AirGradient entities found; check --prefix", file=sys.stderr)
            return 3

        # thermostat: setpoint + whether the AC was cooling, held until the next change
        tmid = metadata_id(con, args.thermostat) if args.thermostat else None
        thermo = attr_states(con, tmid) if tmid is not None else []

        # metered space heater: its power held until the next change, like the thermostat
        hmid = metadata_id(con, args.heater) if args.heater else None
        heater = numeric_states(con, hmid) if hmid is not None else []
        h_ts, h_vals = [t for t, _ in heater], [v for _, v in heater]
        if args.heater and hmid is None:
            print(f"heater {args.heater} not found in the recorder database", file=sys.stderr)
        if args.heater:
            entities["heater_w"], units["heater_w"] = args.heater, (unit_of(con, hmid) if hmid is not None else None)

        # metered humidifier: the same
        umid = metadata_id(con, args.humidifier) if args.humidifier else None
        humid = numeric_states(con, umid) if umid is not None else []
        u_ts, u_vals = [t for t, _ in humid], [v for _, v in humid]
        if args.humidifier and umid is None:
            print(f"humidifier {args.humidifier} not found in the recorder database", file=sys.stderr)
        if args.humidifier:
            entities["humidifier_w"], units["humidifier_w"] = args.humidifier, (unit_of(con, umid) if umid is not None else None)

        # windows-open helper (on/off), held until the next change; blank before its first recorded state
        wmid_open = metadata_id(con, args.windows_open) if args.windows_open else None
        wopen = onoff_states(con, wmid_open) if wmid_open is not None else []
        w_ts, w_vals = [t for t, _ in wopen], [v for _, v in wopen]
        if args.windows_open and wmid_open is None:
            print(f"windows_open {args.windows_open} not found in the recorder database (create the helper and toggle it once)", file=sys.stderr)
        if args.windows_open:
            entities["windows_open"], units["windows_open"] = args.windows_open, "1 = on (windows open), 0 = off"

        start_min, end_min = minute_range(series)
        header = ["local_time", "utc_time"] + [c for c, _ in SENSORS] + ["dew_point_f", "thermostat_setpoint_f", "ac_cooling", "ac_fan_running", "ac_heating"]
        if args.heater:
            header.append("heater_w")
        if args.humidifier:
            header.append("humidifier_w")
        if args.windows_open:
            header.append("windows_open")
        extras = {}
        if args.heater:
            extras["heater_w"] = (h_ts, h_vals, 2)
        if args.humidifier:
            extras["humidifier_w"] = (u_ts, u_vals, 2)
        if args.windows_open:
            extras["windows_open"] = (w_ts, w_vals, None)
        rows = [[datetime.fromtimestamp(m, tz).strftime("%Y-%m-%d %H:%M"), datetime.fromtimestamp(m, timezone.utc).strftime("%Y-%m-%d %H:%M")]
                + [row[c] for c in header[2:]]
                for m, row in minute_rows(series, thermo, extras, start_min, end_min, args.max_silence_sec)]
        merged_indoor, arch = merge_csv(out / "indoor_1min.csv", header, rows, ["utc_time"], "utc_time", cutoff, archive_dir)
        moved = dict(arch)

        # outdoor weather entity, as recorded; temperature and dew point in Fahrenheit like the indoor columns
        wmid = metadata_id(con, args.weather) if args.weather else None
        wrows = []
        for ts, st, a in (attr_states(con, wmid) if wmid is not None else []):
            a = weather_fahrenheit(a)
            wrows.append([iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), st] + [a.get(k) for k in WEATHER_ATTRS])
        w_header = ["utc_time", "local_time", "condition"] + list(WEATHER_ATTRS)
        merged_weather = None
        if args.weather:
            merged_weather, arch = merge_csv(out / "outdoor_weather.csv", w_header, wrows, ["utc_time"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        trows = [[iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), st, a.get("hvac_action"),
                  a.get("temperature"), a.get("current_temperature"), a.get("fan_mode"), a.get("fan_state")] for ts, st, a in thermo]
        merged_thermo = None
        if args.thermostat:
            merged_thermo, arch = merge_csv(out / "thermostat.csv", ["utc_time", "local_time", "mode", "hvac_action", "setpoint", "current_temperature", "fan_mode", "fan_state"],
                                            trows, ["utc_time"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        merged_zones = None
        if args.zone_thermostats:
            zrows = []
            for zid in args.zone_thermostats:
                zmid = metadata_id(con, zid)
                for ts, st, a in (attr_states(con, zmid) if zmid is not None else []):
                    zrows.append([iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), zid, st, a.get("hvac_action"),
                                  a.get("temperature"), a.get("current_temperature"), a.get("fan_mode"), a.get("fan_state")])
                if zmid is None:
                    print(f"zone thermostat {zid} not found in the recorder database", file=sys.stderr)
            zrows.sort(key=lambda r: (r[0], r[2]))
            merged_zones, arch = merge_csv(out / "zone_thermostats.csv",
                                           ["utc_time", "local_time", "entity", "mode", "hvac_action", "setpoint", "current_temperature", "fan_mode", "fan_state"],
                                           zrows, ["utc_time", "entity"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        merged_heater = None
        if args.heater:
            hrows = [[iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), None if v is None else round(v, 2)] for ts, v in heater]
            merged_heater, arch = merge_csv(out / "heater_power.csv", ["utc_time", "local_time", "watts"], hrows, ["utc_time"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        merged_humid = None
        if args.humidifier:
            urows = [[iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), None if v is None else round(v, 2)] for ts, v in humid]
            merged_humid, arch = merge_csv(out / "humidifier_power.csv", ["utc_time", "local_time", "watts"], urows, ["utc_time"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        merged_wopen = None
        if args.windows_open:
            orows = [[iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), v] for ts, v in wopen]
            merged_wopen, arch = merge_csv(out / "windows_open.csv", ["utc_time", "local_time", "windows_open"], orows, ["utc_time"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        merged_tags = None
        if args.tags:
            grows = []
            for label, eid in sorted(args.tags.items()):
                gmid = metadata_id(con, eid)
                if gmid is None:
                    print(f"tag {label}: {eid} not found in the recorder database (create the helper and toggle it once)", file=sys.stderr)
                    continue
                grows += [[iso(ts), datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S"), label, v]
                          for ts, v in onoff_states(con, gmid) if v is not None]
            grows.sort(key=lambda r: (r[0], r[2]))
            merged_tags, arch = merge_csv(out / "tags.csv", ["utc_time", "local_time", "tag", "state"], grows,
                                          ["utc_time", "tag"], "utc_time", cutoff, archive_dir)
            moved.update(arch)

        srows = []
        for sid, unit, st_ts, mean, mn, mx in con.execute(
                "select m.statistic_id, m.unit_of_measurement, s.start_ts, s.mean, s.min, s.max from statistics s "
                "join statistics_meta m on m.id = s.metadata_id where m.statistic_id like ? order by m.statistic_id, s.start_ts",
                (args.prefix + "%",)):
            srows.append([sid, iso(st_ts), datetime.fromtimestamp(st_ts, tz).strftime("%Y-%m-%d %H:%M"), mean, mn, mx, unit])
        merged_stats, arch = merge_csv(out / "statistics_hourly.csv",
                                       ["statistic_id", "start_utc", "start_local", "mean", "min", "max", "unit"], srows,
                                       ["statistic_id", "start_utc"], "start_utc", cutoff, archive_dir)
        moved.update(arch)
        con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    def span(rs, col):
        v = [r[col] for r in rs if r[col] not in ("", None)]
        return {"rows": len(rs), "first": min(v) if v else None, "last": max(v) if v else None}
    manifest = {
        "tool": TOOL, "exported_at": iso(time.time()), "source_db": str(args.ha_db), "read_method": how,
        "timezone": tzname, "files": {k: v for k, v in {
            "indoor_1min.csv": span(merged_indoor, 1),
            "outdoor_weather.csv": span(merged_weather, 0) if merged_weather is not None else None,
            "thermostat.csv": span(merged_thermo, 0) if merged_thermo is not None else None,
            "zone_thermostats.csv": span(merged_zones, 0) if merged_zones is not None else None,
            "heater_power.csv": span(merged_heater, 0) if merged_heater is not None else None,
            "humidifier_power.csv": span(merged_humid, 0) if merged_humid is not None else None,
            "windows_open.csv": span(merged_wopen, 0) if merged_wopen is not None else None,
            "tags.csv": span(merged_tags, 0) if merged_tags is not None else None,
            "statistics_hourly.csv": span(merged_stats, 1)}.items() if v is not None},
        "retention": {"keep_months": keep_months, "cutoff": cutoff, "archive_dir": "archive",
                      "moved_this_run": moved, "archive_files": archive_listing(archive_dir)},
        "entities": entities, "units": units,
        "resample": f"value held as of the start of each minute (last reading strictly before it), as in the test fixture; Home Assistant records changes only, so a reading is held until the next change; blank after an unavailable state, and blank for whole minutes when none of the fast sensors recorded in the previous {int(args.max_silence_sec)} s",
        "note": "Merged on every run: rows already archived are kept even after Home Assistant purges them (it keeps raw history "
                "for 10 days). No outdoor PM or AQI exists in Home Assistant; those are only in the engine's own inputs-*.csv log.",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    for name, info in manifest["files"].items():
        print(f"  {name:22s} {info['rows']:6d} rows  {info['first']} -> {info['last']}")
    if cutoff:
        n = len(manifest["retention"]["archive_files"])
        print(f"  rolling window: last {keep_months} months (from {cutoff}); {n} archive file(s) in {archive_dir}"
              + (f"; moved this run: {sum(moved.values())} rows into {len(moved)} file(s)" if moved else ""))
    return 0


if __name__ == "__main__":
    # A copy taken while Home Assistant is writing can look fine at first and fail on a later page ("database disk image is
    # malformed"): take a fresh snapshot and read again (the systemd unit would otherwise wait 15 minutes to retry).
    for attempt in range(3):
        try:
            sys.exit(main())
        except sqlite3.DatabaseError as exc:
            print(f"database read failed ({exc}); retrying with a fresh snapshot", file=sys.stderr)
            if attempt == 2:
                raise
            time.sleep(5)
