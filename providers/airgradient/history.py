# providers/airgradient/history.py
# The last 24 hours, for a display that draws them: shared/airgradient/<profile>/history.json.
#
# Opt-in ([history] enabled = true in the airgradient profile). It is a separate file from status.json so that readers of the
# current values stay light. Everything here is read from files; nothing contacts the device, Home Assistant or AirNow.
#
# Sources, the first one named winning:
#   indoor        the engine's own per-minute input logs, then the Home Assistant export (indoor_1min.csv) for the minutes
#                 the engine was not running
#   outdoor temp  the input logs (only rows whose weather was fresh), then HA's weather entity (about hourly)
#   outdoor PM    the input logs (only rows whose air data was fresh), then the air provider's own 27-hour history
#   strips, tags  the Home Assistant export
#   7-day highs   the same indoor sources over a week, for a remark about something rare that has left the 24-hour window
# Where "the Home Assistant export" is named, the 30-hour extract (ha_extract.py) adds the minutes and rows the export does
# not have yet; it never replaces one the export has.
#
# The window is 288 five-minute bins ending with the bin that holds "now". A bin is the mean of its readings, the maximum
# for particles (a spike must survive). A bin without readings is null: nothing is bridged across a hole.
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import events as eventlib
import ventilation_advisor as va

BIN_S = 300
N_BINS = 288
LOOKBACK_S = 30 * 3600          # the events need some history from before the window
WEEK_S = 7 * 86400
HIGHS = (("pm25_ugm3", "high7d_pm25"), ("voc_index", "high7d_voc"), ("co2_ppm", "high7d_co2"))   # metric, its bar

DEFAULTS = dict(
    hum_on_w=5,                     # a plug counts as running above this many watts
    htr_on_w=100,
    ha_stale_min=20,                # older HA data than this: strip states are unknown
    rh_low=40, rh_low_hours=6,      # remark: hours of the window under this relative humidity
    dp_low=45, dp_low_hours=6,      # remark: hours of the window under this indoor dew point (Fahrenheit, like the series)
    forecast_min_aqi=101,
    high7d_pm25=25, high7d_voc=400, high7d_co2=1000,   # remark a 7-day high at or above this (0 = never) ...
    high7d_min=5,                                      # ... that held for at least this many minutes
    wx_bridge_min=150, wx_hold_min=90,   # HA weather is about hourly: interpolate up to this gap, hold this long after the last
    pm_hold_min=30,                      # the air history is every 15 minutes or so
)

INDOOR = ("co2_ppm", "voc_index", "nox_index", "pm25_ugm3", "temp_f", "dew_point_f")
INDOOR_EXTRA = ("humidity_pct",)
# The other particle channels, for a display's AIR table and for anyone who wants their series and 24-hour range. They are
# binned and ranged like the rest but are not run through the event detection, so the Watch Log does not change.
INDOOR_PM = ("pm10_ugm3", "pm1_ugm3", "pm03_per_dl")
OUTDOOR = ("pm25_ugm3", "temp_f", "dew_point_f")
USE_MAX = {"pm25_ugm3"} | set(INDOOR_PM)          # a particle spike must survive the binning
DECIMALS = {"co2_ppm": 0, "voc_index": 0, "nox_index": 1, "pm25_ugm3": 2, "temp_f": 1, "dew_point_f": 1,
            "pm10_ugm3": 2, "pm1_ugm3": 2, "pm03_per_dl": 0}


def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _epoch(s, fmt):
    try:
        return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _rounded(v, metric):
    if v is None:
        return None
    d = DECIMALS.get(metric, 2)
    return int(round(v)) if d == 0 else round(v, d)


# -----------------------------------------------------------------------
# Loaders: each returns an empty result on any problem; a missing source only leaves its part blank
# -----------------------------------------------------------------------

def _utc_minute(s):
    """The export's "YYYY-MM-DD HH:MM" (UTC) as an epoch; fromisoformat is several times faster than strptime."""
    try:
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def tail_csv(path: Path, max_bytes: int):
    """Rows (dicts) from the end of a CSV, without reading the whole file."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            header = f.readline().decode("utf-8", "replace").strip().split(",")
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()                                  # drop the partial line
            lines = f.read().decode("utf-8", "replace").splitlines()
        return [dict(zip(header, row)) for row in csv.reader(lines) if len(row) >= len(header)]
    except (OSError, ValueError, csv.Error):
        return []


def load_engine(log_dir: Path, now: float):
    """Rows of the input logs covering the lookback: [{epoch, indoor..., out_*}]."""
    rows = []
    names = sorted({datetime.fromtimestamp(now - back * 86400).strftime("%Y%m%d") for back in range(3)})
    for day in names:
        try:
            with open(log_dir / f"inputs-{day}.csv", newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    t = _num(r.get("epoch"))
                    if t is None or not now - LOOKBACK_S <= t <= now:
                        continue
                    row = {"epoch": t}
                    for m in INDOOR + INDOOR_EXTRA + INDOOR_PM:
                        row[m] = _num(r.get(m))
                    # the first row after a pause still carries the old outdoor values, marked not fresh: leave them out
                    if r.get("wx_fresh") == "1":
                        row["out_temp_f"] = _num(r.get("out_temp_f"))
                        dew = va.dewpoint_f(row["out_temp_f"], _num(r.get("out_rh")))
                        row["out_dew_point_f"] = dew
                    if r.get("air_fresh") == "1":
                        row["out_pm25_ugm3"] = _num(r.get("out_pm25"))
                    rows.append(row)
        except (OSError, ValueError, csv.Error):
            continue
    return rows


def load_ha(export_dir: Path, now: float):
    """The export's one-minute rows covering the lookback."""
    rows = []
    for r in tail_csv(export_dir / "indoor_1min.csv", 600_000):
        t = _epoch(r.get("utc_time"), "%Y-%m-%d %H:%M")
        if t is None or not now - LOOKBACK_S <= t <= now:
            continue
        row = {"epoch": t}
        for k in INDOOR + INDOOR_EXTRA + INDOOR_PM + ("heater_w", "humidifier_w", "windows_open", "ac_cooling", "ac_heating",
                                          "ac_fan_running"):
            row[k] = _num(r.get(k))
        rows.append(row)
    return rows


def load_week(log_dir: Path, export_dir: Path, now: float, extract=None):
    """{metric: {minute: value}} of the last seven days for the metrics in HIGHS: the export, then what the extract adds,
    then the engine's own readings over both. Columns are picked by position: this is read once a minute."""
    start = now - WEEK_S
    week = {m: {} for m, _ in HIGHS}

    def read(path, max_bytes, epoch_of, tcol, overwrite):
        try:
            size = path.stat().st_size
            with open(path, "rb") as f:
                header = f.readline().decode("utf-8", "replace").strip().split(",")
                if size > max_bytes:
                    f.seek(size - max_bytes)
                    f.readline()
                lines = f.read().decode("utf-8", "replace").splitlines()
            it = header.index(tcol)
            cols = [(week[m], header.index(m)) for m, _ in HIGHS if m in header]
            for row in csv.reader(lines):
                if len(row) < len(header):
                    continue
                t = epoch_of(row[it])
                if t is None or not start <= t <= now:
                    continue
                minute = int(t // 60)
                for series, i in cols:
                    v = _num(row[i])
                    if v is not None and (overwrite or minute not in series):
                        series[minute] = v
        except (OSError, ValueError, csv.Error):
            pass

    read(export_dir / "indoor_1min.csv", 1_600_000, _utc_minute, "utc_time", False)
    for r in (extract or {}).get("rows", []):
        if start <= r["epoch"] <= now:
            for m, _ in HIGHS:
                if r.get(m) is not None:
                    week[m].setdefault(int(r["epoch"] // 60), r[m])
    for back in range(7, -1, -1):
        day = datetime.fromtimestamp(now - back * 86400).strftime("%Y%m%d")
        read(log_dir / f"inputs-{day}.csv", 10_000_000, _num, "epoch", True)
    return week


def load_weather(export_dir: Path, now: float):
    """[(epoch, temp_f, dew_point_f)] from HA's weather entity."""
    out = []
    for r in tail_csv(export_dir / "outdoor_weather.csv", 200_000):
        t = _epoch(r.get("utc_time"), "%Y-%m-%dT%H:%M:%SZ")
        if t is not None and now - LOOKBACK_S <= t <= now:
            out.append((t, _num(r.get("temperature")), _num(r.get("dew_point"))))
    return sorted(out, key=lambda x: x[0])


def load_fan(export_dir: Path, now: float):
    """(epoch, fan_mode) of the thermostat's newest change in the export, or None."""
    for r in reversed(tail_csv(export_dir / "thermostat.csv", 20_000)):
        t = _epoch(r.get("utc_time"), "%Y-%m-%dT%H:%M:%SZ")
        if t is not None and t <= now:
            return t, r.get("fan_mode") or None
    return None


def load_tags(export_dir: Path, now: float):
    """[(epoch, label, 1|0)] from tags.csv, all of it (a tag switched on long ago must still be known as on)."""
    out = []
    for r in tail_csv(export_dir / "tags.csv", 200_000):
        t = _epoch(r.get("utc_time"), "%Y-%m-%dT%H:%M:%SZ")
        v = _num(r.get("state"))
        if t is not None and t <= now and r.get("tag") and v is not None:
            out.append((t, str(r["tag"]).upper()[:8], int(v)))
    return out


def load_air_pm(cache_root: Path, air_profile: str):
    """[(epoch, PM2.5)] from the air provider's own history (kept when its profile has [trend] outdoor = true)."""
    try:
        with open(cache_root / "runtime" / "air" / air_profile / "trend_state.json", encoding="utf-8") as f:
            samples = (json.load(f).get("samples") or {}).get("pm2_5") or []
        return sorted((float(t), float(v)) for t, v in samples)
    except (OSError, ValueError, TypeError, AttributeError):
        return []


# -----------------------------------------------------------------------
# Building
# -----------------------------------------------------------------------

def _binned(series, t0, metric):
    """N_BINS values from a {minute: value} series."""
    groups = [[] for _ in range(N_BINS)]
    for minute, v in series.items():
        i = int((minute * 60 - t0) // BIN_S)
        if 0 <= i < N_BINS and v is not None:
            groups[i].append(v)
    agg = max if metric in USE_MAX else (lambda vs: sum(vs) / len(vs))
    return [_rounded(agg(g), metric) if g else None for g in groups]


def _fill_weather(values, flags, samples, t0, now, cfg, metric):
    for i in range(N_BINS):
        if values[i] is not None:
            continue
        t = min(t0 + i * BIN_S + BIN_S / 2.0, now)
        before = next((s for s in reversed(samples) if s[0] <= t), None)
        after = next((s for s in samples if s[0] >= t), None)
        v = None
        if before and after and after[0] - before[0] <= cfg["wx_bridge_min"] * 60:
            span = after[0] - before[0]
            v = before[1] if span == 0 else before[1] + (after[1] - before[1]) * (t - before[0]) / span
        elif before and t - before[0] <= cfg["wx_hold_min"] * 60:
            v = before[1]
        if v is not None:
            values[i] = _rounded(v, metric)
            flags[i] = "1"


def _fill_pm(values, flags, samples, t0, now, cfg):
    for i in range(N_BINS):
        if values[i] is not None:
            continue
        start, end = t0 + i * BIN_S, min(t0 + (i + 1) * BIN_S, now)
        inside = [v for t, v in samples if start <= t < end]
        if not inside:
            held = [v for t, v in samples if 0 <= start - t <= cfg["pm_hold_min"] * 60]
            inside = held[-1:]
        if inside:
            values[i] = _rounded(max(inside), "pm25_ugm3")
            flags[i] = "1"


def _strip(series, t0):
    """A string of N_BINS: "1" on at any time in the bin, "0" off, "-" unknown."""
    seen = ["-"] * N_BINS
    for minute, v in series.items():
        i = int((minute * 60 - t0) // BIN_S)
        if 0 <= i < N_BINS and v is not None:
            if v:
                seen[i] = "1"
            elif seen[i] == "-":
                seen[i] = "0"
    return "".join(seen)


def _flag(v):
    return None if v is None else int(bool(v))


def ha_series(rows, cfg):
    """({minute: 1|0|None} per strip, last row with data, its epoch) from the export's rows."""
    win, hum, htr, hvac = {}, {}, {}, {}
    last = None
    for r in rows:
        if all(r.get(m) is None for m in ("co2_ppm", "pm25_ugm3")):
            continue                                  # Home Assistant was not recording: its held states mean nothing
        m = int(r["epoch"] // 60)
        win[m] = _flag(r.get("windows_open"))
        w = r.get("humidifier_w")
        hum[m] = None if w is None else int(w > cfg["hum_on_w"])
        w = r.get("heater_w")
        htr[m] = None if w is None else int(w > cfg["htr_on_w"])
        cool, heat = r.get("ac_cooling"), r.get("ac_heating")
        hvac[m] = None if cool is None and heat is None else int(bool(cool) or bool(heat))
        if last is None or r["epoch"] > last["epoch"]:
            last = r
    return {"win": win, "hum": hum, "htr": htr, "hvac": hvac}, last


def _states(last, stale, cfg):
    """The text at the end of each strip, from the newest HA row; None when that row is too old to say."""
    out = {"win": {"state": None}, "hum": {"state": None, "watts": None}, "htr": {"state": None, "watts": None},
           "hvac": {"state": None}}
    if last is None or stale:
        return out
    if last.get("windows_open") is not None:
        out["win"]["state"] = "OPEN" if last["windows_open"] else "CLOSED"
    w = last.get("humidifier_w")
    if w is not None:
        on = w > cfg["hum_on_w"]
        out["hum"] = {"state": "ON" if on else "OFF", "watts": int(round(w)) if on else None}
    w = last.get("heater_w")
    if w is not None:
        on = w > cfg["htr_on_w"]
        out["htr"] = {"state": "ON" if on else "OFF", "watts": int(round(w)) if on else None}
    if any(last.get(k) is not None for k in ("ac_cooling", "ac_heating", "ac_fan_running")):
        out["hvac"]["state"] = ("HEAT" if last.get("ac_heating") else "COOL" if last.get("ac_cooling")
                                else "FAN" if last.get("ac_fan_running") else "IDLE")
    return out


def week_highs(week, t0, now, cfg):
    """One remark per metric whose highest sustained reading of the last seven days reached its bar. Nothing while that
    reading is still inside the 24-hour window (t0 onwards): the display shows it there already."""
    out = []
    for metric, key in HIGHS:
        bar = cfg[key]
        if bar <= 0:
            continue
        best, run = None, []                    # run: [(minute, value)] at or above the bar
        series = week.get(metric) or {}
        for minute in sorted(series) + [None]:
            v = None if minute is None else series[minute]
            over = v is not None and v >= bar and minute * 60 >= now - WEEK_S
            if over and (not run or minute - run[-1][0] <= 2):
                run.append((minute, v))
                continue
            if run and run[-1][0] - run[0][0] + 1 >= cfg["high7d_min"]:
                peak = max(run, key=lambda x: x[1])
                if best is None or peak[1] > best[1]:
                    best = peak
            run = [(minute, v)] if over else []
        if best and best[0] * 60 < t0:
            out.append({"kind": "high7d", "metric": metric, "value": _rounded(best[1], metric), "t": best[0] * 60})
    return out


def remarks(humidity, context, t0, cfg, reason="", highs=(), fan_mode=None, dew_point=None):
    """Structured annotations that the header lines do not already carry. `context` holds nws_events, aq_forecast,
    rain_min and wind ({wind_dir, wind_kt}); `reason` is the advisor's current reason text."""
    out = []
    low = sum(1 for m, v in humidity.items() if v is not None and m * 60 >= t0 and v < cfg["rh_low"])
    if low // 60 >= cfg["rh_low_hours"]:
        out.append({"kind": "rh_low", "hours": low // 60, "below": cfg["rh_low"]})
    # the same count as rh_low (minutes in the window under the bar, not necessarily in a row), on the indoor dew point, so
    # the two read as a pair
    dry = sum(1 for m, v in (dew_point or {}).items() if v is not None and m * 60 >= t0 and v < cfg["dp_low"])
    if dry // 60 >= cfg["dp_low_hours"]:
        out.append({"kind": "dp_low", "hours": dry // 60, "below": cfg["dp_low"]})
    fc = context.get("aq_forecast") or {}
    aqi = _num(fc.get("aqi"))
    if fc and (fc.get("action_day") or (aqi is not None and aqi >= cfg["forecast_min_aqi"])):
        out.append({"kind": "aq_forecast", "day": fc.get("day"), "pollutant": fc.get("pollutant"),
                    "aqi": None if aqi is None else int(round(aqi)), "action_day": bool(fc.get("action_day"))})
    for event in context.get("nws_events") or []:
        if str(event) not in (reason or ""):
            out.append({"kind": "nws", "event": str(event)})
    rain = _num(context.get("rain_min"))
    if rain is not None and rain > 0 and "rain" not in (reason or "").split("|")[0]:
        out.append({"kind": "rain", "minutes": int(round(rain))})
    out.extend(highs)
    wind = context.get("wind") or {}
    kt = _num(wind.get("wind_kt"))
    if kt is not None:
        out.append({"kind": "wind", "dir": wind.get("wind_dir"), "kt": int(round(kt))})
    if str(fan_mode or "").lower().startswith("circ"):
        out.append({"kind": "hvac_circ"})          # the setting, not the fan's own on/off cycles
    return out


def build(now, engine, ha, weather, air_pm, tags, triggers, context=None, cfg=None, event_cfg=None, reason="", week=None, fan_mode=None):
    """Everything in history.json except profile and timestamps, from already loaded rows."""
    c = {**DEFAULTS, **(cfg or {})}
    context = context or {}
    t0 = (int(now // BIN_S) - (N_BINS - 1)) * BIN_S

    indoor = {m: {} for m in INDOOR + INDOOR_EXTRA + INDOOR_PM}
    for rows in (ha, engine):                         # the engine's own readings overwrite Home Assistant's
        for r in rows:
            minute = int(r["epoch"] // 60)
            for m in indoor:
                if r.get(m) is not None:
                    indoor[m][minute] = r[m]

    ind_bins = {m: _binned(indoor[m], t0, m) for m in INDOOR + INDOOR_PM}
    range24 = {}
    for m in INDOOR + INDOOR_PM:
        vals = [v for minute, v in indoor[m].items() if minute * 60 >= t0]
        range24[m] = [_rounded(min(vals), m), _rounded(max(vals), m)] if vals else None

    outdoor, outdoor_now = {}, {}
    for m in OUTDOOR:
        series = {int(r["epoch"] // 60): r["out_" + m] for r in engine if r.get("out_" + m) is not None}
        values = _binned(series, t0, m)
        flags = ["0"] * N_BINS
        if m == "pm25_ugm3":
            _fill_pm(values, flags, air_pm, t0, now, c)
        else:
            col = 1 if m == "temp_f" else 2
            samples = [(s[0], s[col]) for s in weather if s[col] is not None]
            _fill_weather(values, flags, samples, t0, now, c, m)
        outdoor[m] = {"v": values, "fill": "".join(flags)}
        outdoor_now[m] = next((v for v in reversed(values[-18:]) if v is not None), None)    # at most 90 minutes old

    strip_series, last = ha_series(ha, c)
    strip_series["win"] = eventlib.without_mistaps(strip_series["win"], {**eventlib.DEFAULTS, **(event_cfg or {})})
    ha_as_of = None if last is None else int(last["epoch"])
    stale = ha_as_of is None or now - ha_as_of > c["ha_stale_min"] * 60
    strips = _states(last, stale, c)
    for name, series in strip_series.items():
        strips[name]["bins"] = _strip(series, t0)

    indoor_present = set(indoor["co2_ppm"])
    outdoor_present = {int(r["epoch"] // 60) for r in engine
                       if r.get("out_temp_f") is not None or r.get("out_pm25_ugm3") is not None}
    # the minutes the plotted outdoor line has a value, measured or filled: a hole in the engine's record that these cover
    # is a FILLED row, not a GAP
    covered = set()
    for i in range(N_BINS):
        if any(outdoor[m]["v"][i] is not None for m in OUTDOOR):
            covered.update(range(int((t0 + i * BIN_S) // 60), int((t0 + (i + 1) * BIN_S) // 60)))
    found = eventlib.detect({m: indoor[m] for m in INDOOR}, indoor_present, outdoor_present, strip_series["win"],
                            {"hum": strip_series["hum"], "htr": strip_series["htr"]}, tags, t0, now, event_cfg, covered)

    return {
        "v": 1, "now": int(now), "t0": t0, "bin_s": BIN_S, "n": N_BINS,
        "ha_as_of": ha_as_of, "ha_stale": stale,
        "temp_unit": context.get("temp_unit") or "F",       # what to show; the series here are Fahrenheit
        "triggers": triggers,
        "indoor": ind_bins, "range24": range24,
        "outdoor": outdoor, "outdoor_now": outdoor_now,
        "strips": strips, "events": found,
        "remarks": remarks(indoor["humidity_pct"], context, t0, c, reason, week_highs(week or {}, t0, now, c),
                           None if stale else fan_mode, indoor["dew_point_f"]),
    }


def numbers(section, defaults):
    """The numeric keys of a TOML table that `defaults` knows."""
    return {k: v for k, v in (section or {}).items()
            if k in defaults and isinstance(v, (int, float)) and not isinstance(v, bool)}


def merge_extract(now, ha, weather, tags, extract):
    """The export's rows with the extract's added: a new minute is appended, a blank cell is filled, nothing is replaced."""
    if not extract:
        return ha, weather, tags
    by_minute = {int(r["epoch"] // 60): dict(r) for r in ha}
    for r in extract["rows"]:
        if not now - LOOKBACK_S <= r["epoch"] <= now:
            continue
        have = by_minute.setdefault(int(r["epoch"] // 60), {"epoch": r["epoch"]})
        for k, v in r.items():
            if have.get(k) is None:
                have[k] = v
    seen = {int(w[0]) for w in weather}
    weather = sorted(weather + [w for w in extract["weather"] if int(w[0]) not in seen and now - LOOKBACK_S <= w[0] <= now],
                     key=lambda w: w[0])
    known = {(int(t), label) for t, label, _ in tags}
    tags = tags + [g for g in extract["tags"] if (int(g[0]), g[1]) not in known and g[0] <= now]
    return [by_minute[m] for m in sorted(by_minute)], weather, tags


def collect(now, profile, log_dir, export_dir, cache_root, air_profile, advisor_overrides, context=None, reason="",
            extract=None):
    """Load every source and build. `profile` is the airgradient profile TOML as a dict; `extract` is ha_extract.load()."""
    section = profile.get("history") or {}
    thresholds = {**va.DEFAULTS, **(advisor_overrides or {})}
    triggers = {"co2_ppm": thresholds["co2_enter"], "voc_index": thresholds["voc_need"],
                "pm25_ugm3": thresholds["pm_enter"]}
    ha, weather, tags = merge_extract(now, load_ha(export_dir, now), load_weather(export_dir, now),
                                      load_tags(export_dir, now), extract)
    fans = [f for f in (load_fan(export_dir, now), (extract or {}).get("fan")) if f and f[0] <= now]
    return build(now, load_engine(log_dir, now), ha, weather, load_air_pm(cache_root, air_profile), tags, triggers, context,
                 numbers(section, DEFAULTS), numbers(section.get("events"), eventlib.DEFAULTS), reason,
                 load_week(log_dir, export_dir, now, extract),
                 max(fans, key=lambda f: f[0])[1] if fans else None)
