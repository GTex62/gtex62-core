# providers/airgradient/ha_resample.py
# Home Assistant's change-only records turned into one row per minute. Shared by scripts/airgradient-ha-export.py (which
# reads the whole recorder database) and ha_extract.py (which reads the 30-hour extract written on the HA machine), so
# the two can never disagree about the same minute.
#
# Each minute holds the value as of its START (the last reading strictly before it). Home Assistant writes a row only when
# a value changes, so a reading is held until the next change and goes blank on "unavailable"/"unknown". A whole minute is
# blank when none of the fast sensors has recorded for max_silence_sec: Home Assistant, the recorder or the device was
# down, and holding a value would invent a steady room.
#
# Pure standard library, no I/O.
import bisect

import ventilation_advisor as va

DEFAULT_MAX_SILENCE_SEC = 900
FAST_SENSORS = ("co2_ppm", "pm25_ugm3", "pm10_ugm3", "pm1_ugm3", "pm03_per_dl")
# column -> HA entity suffix after the prefix
SENSORS = [("co2_ppm", "carbon_dioxide"), ("pm03_per_dl", "pm0_3"), ("pm1_ugm3", "pm1"), ("pm25_ugm3", "pm2_5"),
           ("pm10_ugm3", "pm10"), ("voc_index", "voc_index"), ("temp_f", "temperature"),
           ("humidity_pct", "humidity"), ("nox_index", "nox_index")]


def number(state):
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


def onoff(state):
    return 1 if state == "on" else (0 if state == "off" else None)


def fahrenheit(rows, unit):
    """(rows, unit) with a Celsius temperature series converted."""
    if unit and "C" in unit:
        return [(t, None if v is None else v * 9.0 / 5.0 + 32.0) for t, v in rows], "F (converted from C)"
    return rows, unit


def weather_fahrenheit(attrs):
    """A weather entity's attributes with temperature and dew_point in Fahrenheit."""
    if "C" not in str(attrs.get("temperature_unit") or ""):
        return attrs
    out = dict(attrs)
    for key in ("temperature", "dew_point"):
        v = number(out.get(key))
        if v is not None:
            out[key] = round(v * 9.0 / 5.0 + 32.0, 1)
    return out


def minute_range(series):
    """(first minute that has a prior reading, end) as epochs for range(start, end, 60); None without readings."""
    have = [s for s in series.values() if s[0]]
    if not have:
        return None
    first = min(s[0][0] for s in have)
    last = max(s[0][-1] for s in have)
    return (int(first // 60) + 1) * 60, int(last // 60) * 60 + 60


def minute_rows(series, thermostat, extras, start, end, max_silence_sec=DEFAULT_MAX_SILENCE_SEC):
    """Yield (minute_epoch, {column: value}).

    series      {sensor column: ([ts], [value|None])}, in time order
    thermostat  [(ts, state, attributes)] of the main thermostat, in time order
    extras      {column: ([ts], [value|None], decimals|None)} for other held values (plug watts, the window helper); they
                are not blanked by silence, since they change rarely
    """
    alive = sorted(ts for col in FAST_SENSORS for ts in series.get(col, ([], []))[0])
    t_ts = [t for t, _, _ in thermostat]
    for m in range(start, end, 60):
        k = bisect.bisect_left(alive, m) - 1
        recording = k >= 0 and m - alive[k] <= max_silence_sec
        row = {}
        for col, _ in SENSORS:
            ts, vs = series.get(col, ([], []))
            i = bisect.bisect_left(ts, m) - 1              # last reading strictly before the minute starts
            row[col] = round(vs[i], 2) if recording and i >= 0 and vs[i] is not None else None
        dp = va.dewpoint_f(row["temp_f"], row["humidity_pct"])
        row["dew_point_f"] = None if dp is None else round(dp, 2)
        sp = cool = fan = heat = None
        j = bisect.bisect_left(t_ts, m) - 1
        if j >= 0:
            a = thermostat[j][2]
            sp = a.get("temperature")
            action = a.get("hvac_action")
            cool = 1 if action == "cooling" else (0 if action else None)
            heat = 1 if action == "heating" else (0 if action else None)
            fs = a.get("fan_state")
            fan = None if not fs else (1 if str(fs).lower().startswith("running") else 0)
        row.update(thermostat_setpoint_f=sp, ac_cooling=cool, ac_fan_running=fan, ac_heating=heat)
        for col, (ts, vs, decimals) in extras.items():
            i = bisect.bisect_left(ts, m) - 1
            v = vs[i] if i >= 0 else None
            row[col] = v if v is None or decimals is None else round(v, decimals)
        yield m, row
