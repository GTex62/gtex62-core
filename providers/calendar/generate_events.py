#!/usr/bin/env python3
"""Write events_cache.txt: moon phases, equinoxes, solstices and DST changes.

Covers last year, this year and next year in the given timezone. Needs
PyEphem; exits non-zero without touching the file if it is not installed.
Ported from gtex62-tech-hud's scripts/event_update.py.

Usage: generate_events.py <out_path> [timezone]
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ephem


def local_date(moment, tz):
    utc = ephem.Date(moment).datetime().replace(tzinfo=timezone.utc)
    return utc.astimezone(tz).date().isoformat()


def seasonal_events(year, tz):
    spring = ephem.next_equinox(ephem.Date(f"{year}/1/1"))
    summer = ephem.next_solstice(spring)
    autumn = ephem.next_equinox(summer)
    winter = ephem.next_solstice(autumn)
    yield local_date(spring, tz), "Vernal Equinox", "Equinox"
    yield local_date(summer, tz), "Summer Solstice", "Solstice"
    yield local_date(autumn, tz), "Autumnal Equinox", "Equinox"
    yield local_date(winter, tz), "Winter Solstice", "Solstice"


def moon_phase_events(year, tz):
    phases = (
        ("New Moon", ephem.next_new_moon),
        ("First Quarter", ephem.next_first_quarter_moon),
        ("Full Moon", ephem.next_full_moon),
        ("Third Quarter", ephem.next_last_quarter_moon),
    )
    end = ephem.Date(f"{year + 1}/1/1")
    for name, next_phase in phases:
        moment = next_phase(ephem.Date(f"{year}/1/1"))
        while moment < end:
            yield local_date(moment, tz), name, "Moon Phase"
            moment = next_phase(ephem.Date(moment + 1.0 / 1440.0))


def dst_events(year, tz):
    # The first day whose noon is on the other side of a change.
    day = datetime(year, 1, 1, 12, tzinfo=tz)
    previous = bool(day.dst())
    found = set()
    while day.year == year:
        current = bool(day.dst())
        if current != previous:
            name = "DST Start" if current else "DST End"
            if name not in found:
                found.add(name)
                yield day.date().isoformat(), name, "DST"
        previous = current
        day += timedelta(days=1)


def main():
    out_path = sys.argv[1]
    try:
        tz = ZoneInfo(sys.argv[2])
    except Exception:
        # No usable zone name: fall back to the machine's own zone.
        try:
            with open("/etc/localtime", "rb") as handle:
                tz = ZoneInfo.from_file(handle)
        except Exception:
            tz = timezone.utc

    this_year = datetime.now(tz).year
    events = set()
    for year in (this_year - 1, this_year, this_year + 1):
        events.update(seasonal_events(year, tz))
        events.update(moon_phase_events(year, tz))
        events.update(dst_events(year, tz))

    tmp = f"{out_path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as handle:
        for event in sorted(events):
            handle.write("|".join(event) + "\n")
    os.replace(tmp, out_path)


if __name__ == "__main__":
    main()
