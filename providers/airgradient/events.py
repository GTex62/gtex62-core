# providers/airgradient/events.py
# Watch Log candidates for the last 24 hours: what changed, when, and how much. Facts only, no causes.
#
# Pure standard library, no I/O. history.py hands in the merged one-minute series; detect() returns structured
# rows ranked for a display that has room for only a few of them. The display owns the words.
#
#   spike     a short peak: up by at least the metric's spike minimum over the 30 minutes before, back within an hour
#   step_up   the level moved by at least the step minimum and held for 30 minutes or more
#   step_dn
#   flat      inside the noise floor for `flat_hours` or longer (CO2 and VOC only)
#   gap       no readings for `gap_min` minutes or more
#   filled    the same hole in the engine's own readings, but another source (Home Assistant weather, the air provider's
#             history) covers every minute of it, so the plotted line has no hole (outdoor only)
#   opened, closed   the window helper
#   on, off          a metered plug's on-session (short off spells inside a session are ignored)
#   tagged           a tag helper was switched on
#
# score is the size of the change as a multiple of the minimum that makes it a row, so metrics compare; keep=True rows
# (tags) are never dropped. Order of the returned list: keep first, then score, then newest.
import statistics

BIN_S = 300
HOLD_BINS = 6          # 30 minutes: the "before" level, and how long a step must hold
SPIKE_MAX_BINS = 12    # a spike is back within an hour
DEDUPE_S = 45 * 60

DEFAULTS = dict(
    co2_step=80, co2_spike=150, voc_step=50, voc_spike=100, pm_step=3, pm_spike=5,
    nox_step=3, nox_spike=3, temp_step=3, dew_step=3,
    flat_hours=6, gap_min=30,
    window_debounce_min=2, plug_merge_min=15, plug_min_min=3, tag_merge_min=15,
    helper_min_sec=30,
)

# metric -> (noise floor, step key, spike key or None)
METRICS = {
    "co2_ppm": (10, "co2_step", "co2_spike"),
    "voc_index": (5, "voc_step", "voc_spike"),
    "nox_index": (1, "nox_step", "nox_spike"),
    "pm25_ugm3": (0.5, "pm_step", "pm_spike"),
    "temp_f": (0.5, "temp_step", None),
    "dew_point_f": (0.5, "dew_step", None),
}
FLAT_METRICS = ("co2_ppm", "voc_index")

# Scores of the rows that are not a measured change.
SCORE_WINDOW = 2.0
SCORE_GAP = 2.0
SCORE_FILLED = 1.0
SCORE_PLUG = 1.0
SCORE_FLAT = 0.5


def bins_of(series, first_bin, last_bin):
    """(medians, maxima) of a {minute: value} series per 5-minute bin; None where a bin has no reading."""
    grouped = {}
    for minute, v in series.items():
        b = minute * 60 // BIN_S
        if first_bin <= b <= last_bin and v is not None:
            grouped.setdefault(b, []).append(v)
    med, top = [], []
    for b in range(first_bin, last_bin + 1):
        vs = grouped.get(b)
        med.append(statistics.median(vs) if vs else None)
        top.append(max(vs) if vs else None)
    return med, top


def _median(values, need):
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if len(vals) >= need else None


def find_spikes(med, top, minimum):
    """[(start, end, peak_index, baseline, peak)] in bin indices; end is the first bin back near the baseline."""
    out, i, n = [], HOLD_BINS, len(med)
    while i < n:
        base = _median(med[i - HOLD_BINS:i], 3)
        if base is None or top[i] is None or top[i] - base < minimum:
            i += 1
            continue
        j = i + 1
        while j < n and top[j] is not None and top[j] - base > minimum / 2.0:
            j += 1
        returned = j < n and top[j] is not None
        if returned and j - i <= SPIKE_MAX_BINS:
            k = max(range(i, j), key=lambda x: top[x])
            out.append((i, j, k, base, top[k]))
        i = j + 1
    return out


def _onset(med, first, last, before, after, sign, floor):
    """The bin where a step began: take the first bin halfway to the new level, then walk back while the readings are still
    clear of the old one. Searching forward for any departure instead would date a drop from a low spell that preceded a
    rise just before it."""
    def moved(x, amount):
        return med[x] is not None and sign * (med[x] - before) > amount

    lo, hi = first - HOLD_BINS, min(len(med), last + HOLD_BINS)
    onset = next((x for x in range(lo, hi) if moved(x, 0.5 * abs(after - before))), first)
    while onset > lo and moved(onset - 1, max(floor, 0.2 * abs(after - before))):
        onset -= 1
    return onset


def find_steps(med, minimum, floor, skip):
    """[(onset_index, before, after)]: places where the 30 minutes after differ from the 30 minutes before by `minimum`
    or more. `skip` holds the bin indices that belong to spikes."""
    n = len(med)
    cands = []
    for i in range(HOLD_BINS, n - HOLD_BINS + 1):
        if i in skip:
            continue
        pre, post = _median(med[i - HOLD_BINS:i], 3), _median(med[i:i + HOLD_BINS], HOLD_BINS - 1)
        if pre is not None and post is not None and abs(post - pre) >= minimum:
            cands.append((i, 1 if post > pre else -1))
    out, k = [], 0
    while k < len(cands):
        first, sign = cands[k]
        last = first
        while k + 1 < len(cands) and cands[k + 1][1] == sign and cands[k + 1][0] - last <= HOLD_BINS:
            k += 1
            last = cands[k][0]
        k += 1
        before = _median(med[first - HOLD_BINS:first], 3)
        after = _median(med[last:last + HOLD_BINS], 3)
        if before is None or after is None or abs(after - before) < minimum or (after - before) * sign <= 0:
            continue
        out.append((_onset(med, first, last, before, after, sign, floor), before, after))
    return out


def find_flats(med, floor, hours):
    """[(start_index, end_index, value)] for each stretch of at least `hours` that stays within the noise floor, without a hole."""
    need = int(hours * 3600 // BIN_S)
    out, start, lo, hi = [], None, None, None
    for i, v in enumerate(med + [None]):
        if v is not None and start is not None and max(hi, v) - min(lo, v) <= floor:
            lo, hi = min(lo, v), max(hi, v)
            continue
        if start is not None and i - start >= need:
            out.append((start, i, statistics.median(med[start:i])))
        start, lo, hi = (None, None, None) if v is None else (i, v, v)
    return out


def metric_events(metric, series, t_from, now, cfg):
    floor, step_key, spike_key = METRICS[metric]
    first_bin = (min(series) * 60 // BIN_S) if series else 0
    first_bin = max(first_bin, int(t_from // BIN_S) - HOLD_BINS * 2)
    last_bin = int(now // BIN_S)
    if not series or last_bin <= first_bin:
        return []
    med, top = bins_of(series, first_bin, last_bin)

    def when(i):
        return (first_bin + i) * BIN_S

    found, skip = [], set()
    if spike_key:
        for start, end, peak_i, base, peak in find_spikes(med, top, cfg[spike_key]):
            skip.update(range(start - HOLD_BINS, end + HOLD_BINS))
            found.append({"t": when(peak_i), "metric": metric, "kind": "spike", "from": base, "to": peak,
                          "score": (peak - base) / cfg[spike_key]})
    for onset, before, after in find_steps(med, cfg[step_key], floor, skip):
        found.append({"t": when(onset), "metric": metric, "kind": "step_up" if after > before else "step_dn",
                      "from": before, "to": after, "score": abs(after - before) / cfg[step_key]})
    # one row per cluster: the largest change within 45 minutes wins
    kept = []
    for e in sorted(found, key=lambda x: -x["score"]):
        if all(abs(e["t"] - k["t"]) > DEDUPE_S for k in kept):
            kept.append(e)
    if metric in FLAT_METRICS:
        for start, end, value in find_flats(med, floor, cfg["flat_hours"]):
            if when(end) > t_from:                      # one that began before the window is clipped to it
                kept.append({"t": max(when(start), t_from), "metric": metric, "kind": "flat", "from": value, "to": value,
                             "score": SCORE_FLAT})
    return [e for e in kept if t_from <= e["t"] <= now]


def gap_events(label, present, t_from, now, cfg, covered=None):
    """Holes of `gap_min` minutes or more in the set of minutes that have a reading. A hole that began before the window is
    clipped to it. With `covered` (minutes another source fills), a hole it covers completely is a `filled` row, not a
    `gap`: the record has a hole but the plotted line does not."""
    out = []
    first, last = int(t_from // 60), int(now // 60)
    start = None
    for m in range(first, last + 2):
        if m <= last and m not in present:
            start = m if start is None else start
        elif start is not None:
            if m - start >= cfg["gap_min"]:
                filled = covered is not None and all(k in covered for k in range(start, m))
                out.append({"t": start * 60, "metric": label, "kind": "filled" if filled else "gap", "minutes": m - start,
                            "score": SCORE_FILLED if filled else SCORE_GAP})
            start = None
    return out


def _runs(series):
    """[[first_minute, last_minute, value]] of consecutive known minutes holding one value; a hole ends a run."""
    runs = []
    for m in sorted(series):
        v = series[m]
        if v is None:
            continue
        if runs and runs[-1][2] == v and m - runs[-1][1] <= 5:
            runs[-1][1] = m
        else:
            runs.append([m, m, v])
    return runs


def _steady(series, min_min):
    """The runs without those shorter than min_min (mis-taps). The newest run stays: it may still be growing."""
    runs = _runs(series)
    return [r for i, r in enumerate(runs) if r[1] - r[0] + 1 >= min_min or i + 1 == len(runs)]


def without_mistaps(series, cfg):
    """The window helper's {minute: 1|0} without the minutes of its mis-taps."""
    steady = _steady(series, cfg["window_debounce_min"])
    return {m: v for m, v in series.items() if any(first <= m <= last and v == held for first, last, held in steady)}


def window_events(series, t_from, now, cfg):
    """Changes of the window helper (1 = open). A state shorter than the debounce is a mis-tap and is ignored."""
    steady = _steady(series, cfg["window_debounce_min"])
    out = []
    for prev, cur in zip(steady, steady[1:]):
        t = cur[0] * 60
        if prev[2] != cur[2] and t_from <= t <= now:
            out.append({"t": t, "metric": "windows", "kind": "opened" if cur[2] else "closed", "score": SCORE_WINDOW})
    return out


def plug_events(label, series, t_from, now, cfg):
    """ON and OFF of a plug's on-sessions from a {minute: 1|0} series."""
    sessions = []
    for first, last, v in _runs(series):
        if v != 1:
            continue
        if sessions and first - sessions[-1][1] <= cfg["plug_merge_min"]:
            sessions[-1][1] = last
        else:
            sessions.append([first, last])
    known = sorted(m for m, v in series.items() if v is not None)
    out = []
    for first, last in sessions:
        if last - first + 1 < cfg["plug_min_min"]:
            continue
        # no ON when the session was already running at the first known minute, no OFF while it still is
        if known and first > known[0] and t_from <= first * 60 <= now:
            out.append({"t": first * 60, "metric": label, "kind": "on", "score": SCORE_PLUG})
        if known and last < known[-1] and t_from <= (last + 1) * 60 <= now:
            out.append({"t": (last + 1) * 60, "metric": label, "kind": "off", "score": SCORE_PLUG})
    return out


def tag_events(changes, t_from, now, cfg):
    """changes: [(epoch, label, 1|0)]. One row each time a tag helper is switched on. A state held for less than
    helper_min_sec is a mis-tap: it is ignored, so it neither makes a row nor splits a session."""
    by_label = {}
    for t, label, v in sorted(changes, key=lambda c: c[0]):
        by_label.setdefault(label, []).append((t, v))
    out = []
    for label, seq in by_label.items():
        state, last_on = None, -1e12
        for (t, v), until in zip(seq, [x[0] for x in seq[1:]] + [now]):
            if until - t < cfg["helper_min_sec"]:
                continue
            if v == 1 and state != 1 and t - last_on > cfg["tag_merge_min"] * 60:
                if t_from <= t <= now:
                    out.append({"t": int(t), "metric": label, "kind": "tagged", "score": 0.0, "keep": True})
                last_on = t
            state = v
    return out


def rank(found, limit=40):
    ordered = sorted(found, key=lambda e: (not e.get("keep"), -e["score"], -e["t"]))[:limit]
    for e in ordered:
        e["keep"] = bool(e.get("keep"))
        e["score"] = round(e["score"], 2)
        for k in ("from", "to"):
            if k in e:
                e[k] = round(e[k], 1)
    return ordered


def detect(indoor, indoor_present, outdoor_present, windows, plugs, tags, t_from, now, cfg=None, outdoor_covered=None):
    """indoor: {metric: {minute: value}}; *_present: sets of minutes with a reading; windows: {minute: 1|0};
    plugs: {label: {minute: 1|0}}; tags: [(epoch, label, 1|0)]; outdoor_covered: minutes the outdoor line has a value
    (measured or filled). Returns the ranked candidate list."""
    c = {**DEFAULTS, **(cfg or {})}
    found = []
    for metric in METRICS:
        found += metric_events(metric, indoor.get(metric) or {}, t_from, now, c)
    found += gap_events("indoor", indoor_present, t_from, now, c)
    found += gap_events("outdoor", outdoor_present, t_from, now, c, outdoor_covered)
    found += window_events(windows or {}, t_from, now, c)
    for label, series in (plugs or {}).items():
        found += plug_events(label, series, t_from, now, c)
    found += tag_events(tags or [], t_from, now, c)
    return rank(found)
