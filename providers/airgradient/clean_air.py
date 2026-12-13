# providers/airgradient/clean_air.py
# The CLEAN AIR meter's value: which side is cleaner right now, indoors or outdoors, published in status.json as `clean_air`.
#
# Pure standard library, no I/O: the provider (fetch_airgradient.py) keeps the indoor samples in its own state file, calls
# push() on every good reading and compute() for status.json. A display only draws the result; every threshold lives here.
#
# What it compares: a PM-only AQI sub-index on each side. PM2.5 and PM10 are each turned into an index with the EPA's
# linear interpolation (40 CFR Part 58 Appendix G, Table 2, as amended in 2024), and a side's index is the larger of the
# two. The ozone and other gases in the outdoor AQI are left out on purpose: the indoor sensor cannot measure them, and the
# comparison has to be like for like. It is a comparison of two PM readings, not an official AQI (that uses 24-hour averages
# or NowCast).
#
# The meter shows the difference in index points, indoor minus outdoor, never the ratio: a ratio runs to infinity when the
# indoor sensor reads 0. A negative difference means the inside is cleaner.
#   position  the difference over `full_scale` points, from -1 to 1. Smaller than `deadband` points reads 0, so sensor jitter
#             does not move the marker.
#   indoor    averaged over the last `window_min` minutes, so one cooking spike does not swing the meter.
#   PM10      counts only when both sides have it (indoor PM10 is a raw reading and the outdoor one often a model's), so
#             both sides are always indexed the same way.
#
# state: "ok"; "missing" when a side has no PM2.5; "stale" when the outdoor reading is older than the caller allows.
import math

# (concentration low, concentration high, index low, index high), ug/m3. Hazardous ends at the concentration for index 500.
PM25 = ((0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150), (55.5, 125.4, 151, 200),
        (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500))
PM10 = ((0, 54, 0, 50), (55, 154, 51, 100), (155, 254, 101, 150), (255, 354, 151, 200), (355, 424, 201, 300),
        (425, 604, 301, 500))

DEFAULTS = dict(
    full_scale=50,      # index points that move the marker to the end: a whole "Good" band
    deadband=5,         # smaller differences read as equal; about 1 ug/m3 of PM2.5 in the Good band is 5.6 points
    window_min=10,      # minutes of indoor readings averaged
)


def num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def config(section):
    """DEFAULTS with the numeric keys of a profile's [clean_air] table laid over them, plus `enabled` (default true)."""
    section = section if isinstance(section, dict) else {}
    cfg = dict(DEFAULTS)
    for k in DEFAULTS:
        v = num(section.get(k))
        if v is not None and v > 0:
            cfg[k] = v
    cfg["enabled"] = section.get("enabled", True) is not False
    return cfg


def _round(x):
    return int(math.floor(x + 0.5))


def sub_index(c, table, per_unit):
    """The AQI of one concentration. Like the EPA, the concentration is truncated first (PM2.5 to 0.1, PM10 to 1:
    `per_unit` is 10 or 1), which also closes the gaps between the bands. Above the table it stays at 500."""
    c = num(c)
    if c is None:
        return None
    c = math.floor(max(0.0, c) * per_unit + 1e-9) / per_unit
    if c >= table[-1][1]:
        return table[-1][3]
    for lo, hi, i_lo, i_hi in table:
        if c <= hi:
            return _round((i_hi - i_lo) / (hi - lo) * (c - lo) + i_lo)
    return table[-1][3]


def index(pm25, pm10, with_pm10=True):
    """A side's PM index: the larger of its PM2.5 and PM10 sub-indices. None without a PM2.5 reading."""
    i25 = sub_index(pm25, PM25, 10)
    if i25 is None:
        return None
    if with_pm10:
        i10 = sub_index(pm10, PM10, 1)
        if i10 is not None:
            return max(i25, i10)
    return i25


def push(samples, now, pm25, pm10, window_min):
    """The indoor samples [[time, pm25, pm10], ...] kept for the rolling mean, with this reading added and the old ones gone."""
    keep = [s for s in (samples if isinstance(samples, list) else [])
            if isinstance(s, list) and len(s) == 3 and num(s[0]) is not None and 0 <= now - s[0] <= window_min * 60]
    p25, p10 = num(pm25), num(pm10)
    keep.append([int(now), None if p25 is None else round(p25, 2), None if p10 is None else round(p10, 2)])
    return keep


def _mean(samples, pos):
    vals = [s[pos] for s in samples if num(s[pos]) is not None]
    return sum(vals) / len(vals) if vals else None


def compute(samples, out_pm25, out_pm10, outdoor_fresh, cfg=None):
    """The `clean_air` block for status.json. `samples` are the indoor readings from push(); the outdoor values are the
    air provider's selected PM2.5 and PM10; `outdoor_fresh` says the outdoor data is recent enough to compare."""
    c = {**DEFAULTS, **(cfg or {})}
    block = {"state": "missing", "indoor": None, "outdoor": None, "delta": None, "position": 0.0, "saturated": False,
             "full_scale": c["full_scale"], "deadband": c["deadband"]}
    in25, in10 = _mean(samples or [], 1), _mean(samples or [], 2)
    out25, out10 = num(out_pm25), num(out_pm10)
    if in25 is None or out25 is None:
        return block
    both = in10 is not None and out10 is not None
    indoor, outdoor = index(in25, in10, both), index(out25, out10, both)
    block.update(indoor=indoor, outdoor=outdoor, delta=indoor - outdoor)
    if not outdoor_fresh:
        block["state"] = "stale"
        return block
    delta = indoor - outdoor
    block["state"] = "ok"
    if abs(delta) >= c["deadband"]:
        block["position"] = round(max(-1.0, min(1.0, delta / c["full_scale"])), 3)
    block["saturated"] = abs(delta) >= c["full_scale"]
    return block
