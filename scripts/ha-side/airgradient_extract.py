#!/usr/bin/env python3
"""Runs ON the Home Assistant machine, not on the machine with the widgets.

Writes the last 30 hours of raw recorder rows for the named entities (plus, per entity, the last row before
that, so a value that has not changed in a while is still known) to one gzipped JSON file in /config, which
the gtex62-core engine reads over the share it already has. The recorder database is opened read-only; the
file is written under a temporary name and renamed into place. Standard library only.

    python3 /config/gtex62/airgradient_extract.py --out /config/gtex62/airgradient_extract.json.gz \\
        --prefix sensor.<airgradient device>_ --entity climate.<thermostat> --entity input_boolean.<windows> ...

`gtex62-core/scripts/airgradient-ha-export.py --print-ha-setup` prints the shell_command and automation for
your own entities. Do not put the output under /config/www: that folder is served without a login.
"""
import argparse
import gzip
import json
import os
import sqlite3
import sys
import time

# the nine AirGradient sensors, after --prefix
SUFFIXES = ("carbon_dioxide", "pm0_3", "pm1", "pm2_5", "pm10", "voc_index", "temperature", "humidity", "nox_index")
# attributes kept per row, for the entities whose attributes matter
ATTR_DOMAINS = ("climate.", "weather.")
ATTRS = ("hvac_action", "temperature", "current_temperature", "fan_mode", "fan_state", "humidity", "dew_point", "temperature_unit")


def parse_attrs(raw):
    try:
        doc = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def entity_rows(con, mid, start, with_attrs):
    """[[ts, state]] or [[ts, state, attributes]] from the last row before `start` onwards."""
    select = ("select s.last_updated_ts, s.state, a.shared_attrs from states s "
              "left join state_attributes a on a.attributes_id = s.attributes_id where s.metadata_id = ? "
              if with_attrs else "select s.last_updated_ts, s.state, null from states s where s.metadata_id = ? ")
    before = con.execute(select + "and s.last_updated_ts < ? order by s.last_updated_ts desc limit 1", (mid, start)).fetchall()
    after = con.execute(select + "and s.last_updated_ts >= ? order by s.last_updated_ts", (mid, start)).fetchall()
    rows = []
    for ts, state, raw in before + after:
        row = [ts, state]      # full precision: rounding could move a reading across a minute boundary
        if with_attrs:
            attrs = parse_attrs(raw)
            row.append({k: attrs[k] for k in ATTRS if k in attrs})
        rows.append(row)
    return rows


def unit_of(con, mid):
    r = con.execute("select a.shared_attrs from states s left join state_attributes a on a.attributes_id = s.attributes_id "
                    "where s.metadata_id = ? order by s.last_updated_ts desc limit 1", (mid,)).fetchone()
    return parse_attrs(r[0]).get("unit_of_measurement") if r else None


def extract(db, entities, hours, now):
    start = now - hours * 3600
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=20, isolation_level=None)
    try:
        con.execute("pragma query_only = on")
        con.execute("begin")                                  # one consistent view across the queries
        out, missing = {}, []
        for eid in entities:
            r = con.execute("select metadata_id from states_meta where entity_id = ?", (eid,)).fetchone()
            if r is None:
                missing.append(eid)
                continue
            out[eid] = {"unit": unit_of(con, r[0]), "rows": entity_rows(con, r[0], start, eid.startswith(ATTR_DOMAINS))}
        con.execute("rollback")
    finally:
        con.close()
    return {"v": 1, "generated": round(now, 1), "start": round(start, 1), "entities": out, "missing": missing}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Extract recent recorder rows for the gtex62-core engine.")
    ap.add_argument("--db", default="/config/home-assistant_v2.db")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prefix", help="entity id prefix of the AirGradient sensors")
    ap.add_argument("--entity", action="append", default=[], help="another entity to include, repeatable")
    ap.add_argument("--hours", type=float, default=30.0)
    args = ap.parse_args(argv)
    entities = ([args.prefix + s for s in SUFFIXES] if args.prefix else []) + args.entity
    if not entities:
        print("nothing to extract: give --prefix and/or --entity", file=sys.stderr)
        return 2
    if not os.path.exists(args.db):
        print(f"recorder database not found: {args.db}", file=sys.stderr)
        return 2
    doc = extract(args.db, entities, args.hours, time.time())
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    tmp = f"{args.out}.{os.getpid()}.tmp"
    try:
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as f:
            json.dump(doc, f, separators=(",", ":"))
        os.replace(tmp, args.out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    rows = sum(len(e["rows"]) for e in doc["entities"].values())
    print(f"{rows} rows for {len(doc['entities'])} entities -> {args.out}")
    if doc["missing"]:
        print("not in the recorder: " + ", ".join(doc["missing"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
