# Changelog

All notable changes to `gtex62-core` are documented here. Dates are per-entry
(when that piece of work landed), not per-release — several 0.1.0 entries
predate this file and are backfilled from existing docs.

**Scope note:** this file was started covering only the network/pfSense-family
provider domains (`pfsense`, `ap`, `vpn`, `modem`) — backfilled from
[docs/network-providers-roadmap.md](docs/network-providers-roadmap.md),
[docs/pfsense-provider-status.md](docs/pfsense-provider-status.md), and
[docs/ap-provider-status.md](docs/ap-provider-status.md). As of 0.6.0/0.6.1 it
also carries live entries for other domains as they land (`media`,
`aviation`) — new work on any provider gets an entry here going forward,
regardless of family. Most pre-0.6.0 history for providers outside the
original pfSense family (weather, solar, astro, `mtr`, etc.) still predates
this file and has not been backfilled — see each domain's own
`docs/<domain>-provider-status.md` where one exists.

---

## 0.24.0 — 2026-12-18

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The footer reads the version from your own `~/.config/gtex62-core/core.toml`: change its `version`
line to `"0.24.0"` to show the new one.

### Added

- `airgradient`: a `dp_low` remark in `history.json`, `{kind, hours, below}`, for the hours of the last 24 the indoor dew point
  was under `dp_low` (default 45, Fahrenheit like the series), shown when it reaches `dp_low_hours` (default 6). It counts
  minutes in the window the same way as `rh_low`, not a run, and follows it in the list so the two read as a pair. Settings in
  `[history]` of the airgradient profile (raise `dp_low` to be told sooner, lower it for later). `gtex62-env` 0.2.3 adds the words.

---

## 0.23.2 — 2026-12-16

The `aviation` provider says why a METAR or TAF fetch came back empty, and survives a cold start with no METAR cached. Nothing
else changes: the cache files, states and schemas are as before.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The footer reads the version from your own `~/.config/gtex62-core/core.toml`: change its `version`
line to `"0.23.2"` to show the new one.

### Changed

- `aviation`: when aviationweather.gov answers a METAR or TAF request with no body (HTTP 204: no report inside the window the
  provider asks for, as in a feed-wide stall), `fetch.log` now gets an `empty response` line tagged `METAR:` or `TAF:`. Before, curl
  counted the 204 as a success and nothing was logged; the field still went `state: "error"` and the envelope `degraded`, with the
  cached text served, exactly as now. See `docs/aviation-provider-status.md`, Known Quirks, Dec 16, 2026.

### Fixed

- `aviation`: with no `metar_raw.txt` at all and the METAR fetch failing (a first run during a stall, with the TAF fetched), the
  `current.json` build aborted on the missing file and no `status.json` was written. A raw file that does not exist now reads as an
  empty string: `status.json` is written as `degraded` with that field's `last_ok` and `age_seconds` as `null`. The same applied to
  a separate `station_model` that had never been fetched.

### Related, in the suites

OSA (suite repo) now judges the METAR and TAF from the time inside each report: a time that is 90 minutes (METAR) or 7 hours (TAF)
out of date is drawn reversed and `DATA //` reads `STALE`, and a report past 3 or 12 hours is replaced by an `EXPIRED` line. It needs
nothing from this release.

---

## 0.23.1 — 2026-12-13

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The footer reads the version from your own `~/.config/gtex62-core/core.toml`: change its `version`
line to `"0.23.1"` to show the new one.

### Changed

- `airgradient`: an outdoor hole in the engine's own record that Home Assistant weather or the air provider's history covers
  completely is now a `filled` event in `history.json`, not a `gap`. The plotted line had no hole, so a `GAP` row in the Watch
  Log was confusing. A hole that is only partly covered stays a `gap`. `filled` scores 1.0, below a `gap`. Suites that print the
  event kind in capitals show `FILLED` without a change; `gtex62-env` 0.2.1 adds the word and keeps it off the traces.

---

## 0.23.0 — 2026-12-13

Engine support for the expanded mode of the `gtex62-env` suite: a CLEAN AIR meter that says which side, indoors or
outdoors, is cleaner right now, and PM 10, PM 1 and PM 0.3 in the 24-hour history. Suites that do not read the new
fields are not affected.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The `clean_air` block appears in `status.json` after the next provider run. It is on by default; to
tune or turn it off, see `[clean_air]` in `examples/runtime/profiles/airgradient/indoor.toml.example`. The suites' footer reads the
version from your own `~/.config/gtex62-core/core.toml`, which the bootstrap does not rewrite once it exists: change its
`version` line to `"0.23.0"` to show the new one.

### Added

- `airgradient`: `clean_air` in `status.json`: the indoor PM readings of the last 10 minutes against the outdoor ones from the air
  cache, each side as a PM-only AQI sub-index (EPA breakpoints, 40 CFR Part 58 Appendix G, Table 2, as amended in 2024), and the
  difference as a marker position from -1 to 1 with a deadband and a full scale (`[clean_air]`: `full_scale` 50, `deadband` 5,
  `window_min` 10, `enabled`). The outdoor side is stale by the advisor's `air_max_age_sec`. A comparison of two PM readings, not
  an official AQI. Rules in `docs/airgradient-provider-design.md`.
- `airgradient`: `history.json` carries `pm10_ugm3`, `pm1_ugm3` and `pm03_per_dl` as series (bin maximum) and 24-hour ranges. They
  are not run through the event detection, so the Watch Log does not change.
- `examples/runtime/suites/env.toml.example` names the `solar` profile and lists `solar` as optional (the SOLAR bars of the
  suite's expanded mode). The launcher already refreshes the solar cache for every suite.

---

## 0.22.2 — 2026-12-10

Two more fixes for Celsius setups, in the `weather` and `solar` domains. Nothing visible changes for `imperial`.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The first weather run after updating fetches again, whatever the age of the cache.

### Fixed

- `weather`: after a change of `[request] units`, a cached response fetched in the old units was labelled with the new ones
  until it expired (longer if the next fetch failed), so 52 F could be read, and logged, as 52 C. The raw cache files now
  record the units they were requested in, a mismatch forces a refetch, and today's high and low no longer take a current
  temperature in other units.
- `solar`: with a `metric` or `standard` weather profile the temperature was taken as Fahrenheit, so the infrared estimate
  was wrong, as were `meta.temp_f` and `meta.temp_c`.

### Added

- `weather`: `forecast_daily.json` records its `units`.

---

## 0.22.1 — 2026-12-10

Fixes the `airgradient` domain for Celsius setups: with the weather profile on `units = "metric"`, the advisor read outdoor
Celsius as Fahrenheit and could advise wrongly. Nothing changes for `imperial`.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. If Home Assistant records Celsius and you use the 30-hour extract, copy
`scripts/ha-side/airgradient_extract.py` to the Home Assistant machine again.

### Fixed

- `airgradient`: outdoor temperature from a `metric` or `standard` weather profile is converted to Fahrenheit before the advisor,
  the input log and `history.json` use it.
- `airgradient`: Home Assistant weather recorded in Celsius is converted in the export and the extract, as the indoor sensor
  already was. Rows archived before this stay as they were.

### Added

- `weather`: `current.json` records its `units`.
- `airgradient`: `temp_unit` in `status.json` and `history.json`; the advisor words temperatures in Celsius for metric setups
  (the ENV suite 0.1.1 shows them that way).

---

## 0.22.0 — 2026-12-10

Engine support for the new `gtex62-env` suite, an indoor air console for the AirGradient sensor: the last 24 hours in
`history.json`, a ranked log of what changed, and Home Assistant data a few minutes old instead of a day. Everything new is opt-in.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. If you installed the Home Assistant export timer, copy the service file again (it gained `--min-age 10`):

```bash
cp systemd/user/gtex62-airgradient-ha-export.service ~/.config/systemd/user/
systemctl --user daemon-reload
```

For the ENV suite, see its README and the new keys in `examples/runtime/profiles/airgradient/indoor.toml.example`.

### Added

- `airgradient`: `shared/airgradient/<profile>/history.json` (`[history] enabled`): 24 hours of indoor and outdoor series, window,
  humidifier, heater and HVAC strips, ranked events and remarks. Rules in `docs/airgradient-provider-design.md`.
- `airgradient`: a 30-hour extract written on the Home Assistant machine (`scripts/ha-side/airgradient_extract.py`, `[ha_extract]`);
  `airgradient-ha-export.py --print-ha-setup` prints what to add to Home Assistant. It also fills the trend columns.
- `airgradient`: `ventilation.needs`, `blocks` and `latched` in `status.json`.
- Export: on/off helpers marking an activity (`[ha_export.tags]`, written to `tags.csv`), `--min-age` and a lock against
  overlapping runs.
- A catch-up export is requested after the provider has been off, or when ENV opens, if the extract is not current.
- Runtime binding template for the `gtex62-env` suite (`examples/runtime/suites/env.toml.example`), and
  `docs/env-widget-design.md`.

---

## 0.21.2 — 2026-12-08

Fixes the launcher's cleanup for suites with more than one window and adds the runtime binding template for the `gtex62-lcars-e` suite
(`examples/runtime/suites/lcars-e.toml.example`). Patch bump, nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite so it runs under the new launcher.

### Added

- Runtime binding template for the `gtex62-lcars-e` suite (`examples/runtime/suites/lcars-e.toml.example`).

### Fixed

- Launcher: stopping a suite with two or more windows ended its cleanup with an error and left the launcher's and the windows' PID files behind. The same happened if it stopped
  before any window had started.

---

## 0.21.1 — 2026-12-08

Fixes the disk figures in the `system` provider and adds the runtime binding template for the `gtex62-tri-hud-e` suite
(`examples/runtime/suites/tri-hud-e.toml.example`). Patch bump, nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite so its refresh loop runs the new provider script.

### Fixed

- `system`: a disk that is not mounted now reports zeros in `storage.json`. Its empty mount-point folder reported the root filesystem's size and use under the disk's name, so
  OSA's `DISK // ... OFFLINE` line never appeared. A path inside a mounted disk (for example in `WD_BLACK_PATH`) now reads as not mounted; use the mount point.
- `system`: the disk check has a two-second limit, so a network share that stops answering no longer holds up `current.json`.

---

## 0.21.0 — 2026-12-08

Core support for `gtex62-tech-hud-e`: the local UTC offset and the OS install age in `current.json`, and a calendar event list that core now generates itself. Also a
bootstrap fix for installs with more than one suite, the pfBlockerNG IP block count on pfSense 2.9.0, and optional AirGradient Home Assistant export columns. Minor bump: new
fields in the time and system `current.json`; nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. If you installed more than one suite before this release, run `~/.config/conky/gtex62-core/bin/gtex62-core-bootstrap-runtime` once to repair their
bindings. If you use the AirGradient HA export, copy the new timer over:

```bash
cp ~/.config/conky/gtex62-core/systemd/user/gtex62-airgradient-ha-export.timer ~/.config/systemd/user/
systemctl --user daemon-reload
```

Display side: `gtex62-tech-hud-e` 0.1.0 uses the new time and system fields and the generated event list.

**time: the local UTC offset is now in `current.json` (2026-12-07).** New field `local.offset_min`: the local offset from UTC in minutes (`-360` for CST), so a suite no longer needs `date +%z` for it. Additive. Added for tech-hud-e's 24-hour bezel.

**bootstrap: each suite binding now gets its own suite's folder (2026-12-07).** `gtex62-core-bootstrap-runtime` wrote every `suites/<id>.toml` with the folder of whichever suite ran it (or `gtex62-osa` when run by hand), so on a fresh install a second suite could launch the first one's windows. A binding now uses the passed suite folder only if its `suite.toml` has that `suite_id`, else a neighboring folder that does (the standard folder name wins over copies); a suite that is not installed gets no binding.
**If you installed more than one suite before this change,** run `~/.config/conky/gtex62-core/bin/gtex62-core-bootstrap-runtime` once. A binding whose folder holds a different suite is repaired: only `suite_repo` and `suite_manifest` change, after a `.bak-<time>` copy. A missing folder, or one with no `suite.toml`, is reported and left alone. Test: `tests/bootstrap/run-tests.sh`.

**calendar: the event list is now generated by core (2026-12-07).** `events_cache.txt` (moon phases, equinoxes, solstices, DST changes) was only ever copied from a legacy suite, so it ended in 2027 and a fresh install had none. New `providers/calendar/generate_events.py` rewrites it on each calendar refresh for last year through next year, in the profile's timezone. Needs PyEphem (already used by `orb` and `astro`); without it the existing file is kept. A profile that sets its own `[events] cache_file` is not touched. `extra_events_file` entries merge in as before.

**system: OS install age is now in `current.json` (2026-12-07).** New field `os.root_birth_ts`: the root filesystem's birth time in epoch seconds (`stat -c %W /`), or `0` where it is not recorded. Suites compute the age themselves. Additive, so existing consumers are unaffected. Added for tech-hud-e's SYS panel.

**airgradient: a windows-open helper in the HA export (2026-11-19, optional).** `[ha_export] windows_open = "input_boolean.office_windows_open"` (or `--windows-open`) adds a `windows_open` column (1 = on, 0 = off, blank before the helper's first state or while it is unavailable) to `indoor_1min.csv` and writes `windows_open.csv`
(one row per change). The helper is created and flipped in Home Assistant by the occupant; the engine only reads its recorded states, as it does for the thermostats and plugs, and never writes to HA. An existing export gains the column on the next run.
Nothing in the live provider or display uses it. Test: `test_ha_export.py`.

**airgradient: a metered humidifier in the HA export (2026-11-16, optional).** `[ha_export] humidifier = "sensor.<plug>_current_consumption"` (or `--humidifier`) adds a `humidifier_w` column to `indoor_1min.csv` and writes `humidifier_power.csv`
(one row per change of the plug's power sensor), the same way `heater` does, so the humidifier's run time and draw can be lined up with the room's humidity, dew point, VOC and particles. An existing export gains the column on the next run.
Nothing in the live provider or display uses it. Test: `test_ha_export.py`.

**airgradient: a thin bin no longer blocks the 24H column (2026-11-12).** The 24H change compares now with the 10-minute bin from a day ago, and a bin with fewer than 4 readings does not count. A provider that started late in a bin (here 2 readings at 19:39) kept that thin bin when it seeded its history from Home Assistant, so the 24H column read "--" for 10 minutes, exactly one day after every restart. The backfill now replaces an existing bin that has fewer than 4 readings with the fuller one. Test: `test_trend.py`.

**pfblockerng: IP block count works again on pfSense 2.9.0 (2026-11-12).** 2.9.0 (FreeBSD 16) relabeled pf rules from `USER_RULE: pfB_…` to `descr=pfB_… auto rule`, so `fetch_pfblockerng.sh`'s awk matched nothing and `pfb_ip_total` read 0. The pattern now accepts both labels. The value is still pf's since-boot packet count, so it restarts near 0 after a firewall reboot (the 2.9.0 upgrade reboot reset it).

**airgradient: the HA export timer fires 2.5 minutes after boot, not 5 (2026-11-10).** `OnBootSec=150s` in `systemd/user/gtex62-airgradient-ha-export.timer`, so the 1H and 24H
columns fill from Home Assistant's history about 4 minutes after a boot instead of 6. If the Home Assistant mount is not up yet the run fails and the service retries 15 minutes
later (`RestartSec=15min`). Installed units need the new timer copied over (`systemctl --user daemon-reload`).

**airgradient: a metered space heater in the HA export (2026-11-08, optional).** `[ha_export] heater = "sensor.<plug>_current_consumption"` (or `--heater`) adds a `heater_w`
column to `indoor_1min.csv` (the plug's power in watts as of each minute start, blank while the plug is unavailable) and writes `heater_power.csv` (one row per change of the
plug's power sensor), so the heater's on-time and level can be lined up with the room's readings. Nothing in the live provider or display uses it. Test: `test_ha_export.py`.

**airgradient: the HA export reaches the week's HI and LO after an upgrade (2026-11-08).** With `[trend] use_ha_export = true`, an export the provider had already read
before 0.20.0 was not folded into the new seven-day HI and LO until a new export landed (the next daily one); the first look at an export since the upgrade now folds it
(state flag `ext_ha`). Found when the week's PM0.3 HI read 4,058 on the panel and Home Assistant's per-minute export had 4,159 for the same burst. Test: `test_fetch_airgradient.py`.

---

## 0.20.0 — 2026-11-08

Seven-day HI and LO for the ENV panel: the highest and lowest reading of the last seven days, for the AirGradient indoor readings and, with the existing outdoor trend option,
for the outdoor readings. Minor bump: new fields in the airgradient `status.json` and in the air provider's `extras.json`; nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The indoor week is filled at once from the engine's own input logs and, with `[trend] use_ha_export = true`, the Home Assistant export. The
outdoor week appears with `[trend] outdoor = true` in the air profile and is filled from AirNow and OpenWeather on the next air refresh. Display side: `gtex62-osa` 0.9.0 draws
the `HI` and `LO` columns.

**airgradient: the highest and lowest reading of the last seven days (2026-11-08).** `trend.py` keeps the minimum and maximum of every clock hour
for each metric (7 days, in the provider's state file) and `status.json` gains `extremes` (`{metric: {"hi", "lo"}}`, the raw readings, not
medians) and `extremes_span_h` (how many hours back the oldest stored hour reaches, at most 168). The hours are seeded once from the engine's own
`inputs-*.csv` logs of the last eight days and again whenever a new Home Assistant export lands (with `[trend] use_ha_export = true`, the last nine days of
`indoor_1min.csv`); folding the same readings in twice changes nothing, so the sources can overlap. Display side: `gtex62-osa` draws `HI` and `LO`
columns after `24H`. Tests: new cases in `test_trend.py` and `test_fetch_airgradient.py`.

**air: the same HI and LO for the outdoor readings (2026-11-08, with `[trend] outdoor = true`).** `air_trend.py` keeps the minimum and maximum of every
clock hour of each `selected` reading for seven days (`ext` in `runtime/air/<profile>/trend_state.json`) and `extras.json`'s `trend` gains `extremes`
(`{pollutant: {"hi", "lo"}}`) and `extremes_span_h`. The week is seeded from AirNow's `aq/data` and OpenWeather's `air_pollution/history`, one request each, now over
seven days instead of 28 hours (the trend's 15-minute grid still covers 27 hours, the hourly grid for HI and LO the whole week); it is asked for whenever fewer than
150 of the last 168 hours have a reading, on its own 6-hour clock (30 minutes after a failure), so an upgrade fills the week at once. Tests: new cases in
`test_air_trend.py` and `test_air_extras.py`.

---

## 0.19.0 — 2026-10-28

Outdoor trend for the ENV panel: the air provider can report the change in each outdoor reading over the last hour and the last 24 hours, seeded
from AirNow's and OpenWeather's history at start. Minor bump: a new optional profile key and new fields in `extras.json`; nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. The trend is off until you add `[trend]` with `outdoor = true` to the air profile (see
`examples/runtime/profiles/air/home.toml.example`). Display side: `gtex62-osa` 0.8.0 draws it in the outdoor rows' `1H` and `24H` columns.

**air: one-hour and 24-hour trend for the outdoor readings (opt-in, 2026-10-28).** `[trend] outdoor = true` in the air profile makes
`fetch_air_extras.py` keep the `selected` readings (PM2.5, PM10, ozone, NO2, SO2, CO, NH3) for 27 hours (new `providers/air/air_trend.py`,
state in `runtime/air/<profile>/trend_state.json`) and write `trend` into `extras.json`: the change over the last hour and the last 24 hours in
whole percent, `0` under a per-pollutant noise floor, `null` without a comparison sample. When the history is empty around one hour or 24 hours
ago (a start, or days off) it is seeded once from the sources' own history (new `providers/air/air_backfill.py`: one AirNow `aq/data` request over 28 hours
and one OpenWeather `air_pollution/history` request, the provider's own selection rules applied; retried after 6 hours, or 30 minutes after a failure), so
both columns work right after a boot. `gtex62-osa` draws them in the outdoor rows' 1H and 24H columns. Tests: `tests/air/test_air_trend.py`,
`test_air_backfill.py` and new cases in `test_air_extras.py`.

---

## 0.18.0 — 2026-10-26

Optional AirNow forecast and National Weather Service air-quality alerts for the air provider, used by the AirGradient advisor.
Minor bump: a new optional helper, new profile keys and new fields in the air cache; nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. Both extras are off until you add them to the air profile (see `examples/runtime/profiles/air/home.toml.example`):
`forecast = true` under `[airnow]` and an `[nws]` section with `alerts = true`.

**air: optional AirNow forecast and NWS air-quality alerts, and the advisor uses them (2026-10-26).** New `providers/air/fetch_air_extras.py`
(run at the end of `fetch_air.sh`, its exit status ignored) writes `extras.json` beside the air `current.json`: with `[airnow] forecast = true`
today's AirNow forecast from `/aq/forecast/current/` (AQI per pollutant, category, the action day flag, the discussion); with `[nws] alerts = true`
the National Weather Service air-quality, smoke and dust products active at the site (Air Quality Alert, Dense Smoke Advisory, Air Stagnation
Advisory, the dust products) from `api.weather.gov`, identified by a User-Agent that names gtex62-core's public repository. The AirGradient advisor gets
rule 1a: an NWS Air Quality Alert, Dense Smoke Advisory or dust product is a hard `CLOSE` (`CLOSE WIN // NWS AIR QUALITY`, ...); a stagnation advisory and an
AirNow action day or forecast AQI of 101 or more are notes; with `[notices]` on they also appear on the DATA line (`NWS AIR QUALITY ALERT`,
`AQI ACTION DAY: PM2.5 112`). The input log gains `out_nws_events` and `out_aq_forecast_aqi`. AirNow retired six web services on 2026-09-30 (forecast by ZIP and by
latitude/longitude, and four observation services); the provider's own calls were not among them (`env-provider-status.md`). Tests:
`tests/air/test_air_extras.py` and new advisor and provider cases.

---

## 0.17.0 — 2026-10-27

Optional event notices for the AirGradient indoor air: the provider reports a sudden PM2.5 or VOC jump as a fact for the ENV
panel's DATA line. Minor bump: a new `status.json` field and a new optional profile section; nothing to migrate.

### Upgrading

```bash
cd ~/.config/conky/gtex62-core
git pull
```

Then restart your suite. Notices are off until you add `[notices] enabled = true` to the airgradient profile (see
`examples/runtime/profiles/airgradient/indoor.toml.example`). Display side: `gtex62-osa` 0.7.0 shows them.

**airgradient: event notices for the DATA line (opt-in, 2026-10-26).** New optional `[notices] enabled = true` in the profile. The provider
(new module `providers/airgradient/notices.py`, built on the trend history) writes `notices` to `status.json`: `PM SPIKE // 2.5: 99` when PM2.5 is
at least 3 times its baseline and up at least 10 ug/m3, and `VOC SPIKE // 485` when the VOC index is up at least 150 over its baseline
(baseline: the median of the 10-minute bins from 40 to 10 minutes ago, so slow climbs never count and nothing fires on a fresh start). A notice holds
until the reading is back to normal against the baseline it started with, and for at most 60 minutes. Facts only: the text never guesses a cause.
Independent of the advisor, whose own alert text takes the DATA line when it has one. Tests: `tests/airgradient/test_notices.py` and new provider cases.

---

## 0.16.0 — 2026-10-26

The AirGradient provider now reports how each indoor reading has changed over the last hour and the last 24 hours, for the
ENV panel's new trend columns, and can fill that history from Home Assistant after a boot. Minor bump: new `status.json`
fields and a new optional profile section; nothing to migrate.

### Upgrading

Pull the latest and restart your suite:

```bash
cd ~/.config/conky/gtex62-core
git pull
```

The trend block appears on its own (`null` values for the first hour after the provider starts, except the 24-hour change,
which is seeded from the input logs). To use Home Assistant history for the first hour as well, set up the HA export (see
`docs/airgradient-provider-design.md`, *History outside the engine*) and add `[trend] use_ha_export = true` to the
airgradient profile. Display side: `gtex62-osa` 0.6.0 draws the new columns.

**airgradient: one-hour and 24-hour trend in `status.json` (2026-10-26).** A reading alone does not say whether the air is
getting better or worse. The provider now keeps a short history (the last 10 minutes of readings plus a median per 10-minute
bin for 40 hours, in its state file) and writes a `trend` block: for CO2, PM1, PM2.5, PM10, PM0.3, VOC and NOx the change
over the last hour and the last 24 hours in whole percent, `0` under a per-metric noise floor, `null` when there is no
comparison point (the provider was not running then, so the one-hour value is `null` for the first hour after a boot).
New module `providers/airgradient/trend.py`; tests `tests/airgradient/test_trend.py` and new cases in
`test_fetch_airgradient.py`. Outdoor rows have no trend yet.

**airgradient trend: fill the history from Home Assistant (opt-in, 2026-10-26).** New `[trend] use_ha_export = true` in the profile
(off by default; needs the HA export): the provider reads the tail of the export's `indoor_1min.csv` whenever it changes and fills
the 10-minute bins it has no readings for, so the one-hour column works about 6 minutes after a boot (the export's timer
fires at boot plus 5 minutes) instead of after an hour. The provider's own readings always win. `status.json` gains
`trend_from_ha`, `true` while a displayed number was compared against a Home Assistant bin. The provider also seeds its history
from the per-minute input logs of today and the previous two days on a fresh start, so the 24-hour change works at once.

---

## 0.15.0 — 2026-10-24

A modem T2/T4/SYNC banner alert, plus the AirGradient advisor and export follow-ups and a GitHub traffic
retry since 0.14.0. Minor bump: new user-visible behavior (a new alert condition and new modem status fields,
two advisor `CLOSE` rules, new optional export files and columns).

### Alerts / modem: new `modem-resync` CAUTION alert for T2/T4/SYNC events

`fetch_modem.py` now reports which of **T2 / T4 / SYNC** DOCSIS events landed inside its
trailing window (`recent_resync_types`, a list in `T2`, `T4`, `SYNC` order; `[]` when quiet,
`null` on a failed poll) plus the newest one's offset-corrected epoch
(`recent_resync_last_epoch`). `fetch_alerts.sh` raises `modem-resync` (CAUTION,
`T2/T4/SYNC EVENT DETECTED`, INFO children `SEEN: T4+SYNC` / `LAST EVENT <n>MIN AGO`) while
any such row is inside that window, and clears on its own once the log has been quiet that
long. `alert_log.txt` BREACH lines carry the kinds as a trailing `(T4+SYNC)`.

Why now: the pattern recurred — 2026-09-12 (T2+T4+SYNC), 2026-10-12 (T4+SYNC) and
2026-10-19 (T4), each a real re-registration that tripped the SEVERE kill-switch alert.
The kill switch says nothing works; this says the modem lost sync with the CMTS. T4 appeared
in all three. Deliberately blunt: no rate/baseline tracking (that machinery is for the chronic
T3 trickle); a poll with no fresh modem evidence ages out against the window rather than
latching or clearing early. No new config keys. Five new regression cases in
`providers/modem/test_fetch_modem_regressions.py` built from the real 10/12 and 10/19 rows.


### GitHub: retry a transient traffic-API failure once

`fetch_github_traffic.py` retries a failed `gh api .../traffic/clones` call once, after a
3s backoff, before counting it as a real failure. The `OnBootSec=10m`-triggered run hit a
transient failure twice in three days (2026-10-10: all 11 repos; 2026-10-12: one repo),
each time with `gh auth`/rate-limit clean. A second, persistent failure still logs to
`fetch.log` and reports `state:"error"` exactly as before; see
`docs/doctor-missing-conditions.md`'s GITHUB entry.

**Correction (2026-10-24):** this entry first blamed the network not being fully up this
early in boot. The failures were two different things. 2026-10-10 and 2026-10-17 (all repos)
were boots with no login yet: `gh`'s token lives in gnome-keyring, which unlocks at login, so
when the `OnBootSec=10m` timer fired `gh` failed at once (journal: `SystemPrompter exited
status 1`, `gkr-pam` could not unlock; on 10-17 the login came 67 minutes after the fetch).
A retry 3s later cannot help with that. 2026-10-12 (one repo, login one minute after boot)
was an ordinary transient, which the retry does cover. Booting and logging in as usual is
not affected, so there is nothing further to fix; only an unattended boot sees a failing
GITHUB entry until the next daily run after login.


**airgradient export: a heating flag (2026-10-18).** `indoor_1min.csv` gains `ac_heating` (1 while the main thermostat's
`hvac_action` is `heating`, 0 otherwise, blank without a thermostat state), beside `ac_cooling`, so winter analyses can line
heating up with the sensor minute by minute. Files written without the column are upgraded in place. Other zones' heating
stays in `zone_thermostats.csv` (`hvac_action`). Test: `test_ha_export.py`.

**airgradient advisor: thunder and rain close the windows (2026-10-16).** The advisor knew nothing about the weather overhead, so
it could say to open the windows in a thunderstorm. New rule 1b (after the poor-air hard close): thunder now (METAR present
weather, OpenWeather condition code) or in the TAF within `[advisor] storm_lookahead_min` (default 180) is a hard `CLOSE`
(`CLOSE WIN // STORM`) whatever the wind does, since a storm front swings it. Rain now is a hard `CLOSE` (`CLOSE WIN // RAIN`)
only with the wind from within `wind_side_deg` (default 90) of `window_facing_deg`, the direction the windows face (unset by
default: without it rain is a note, "raining: a wind shift could blow rain in"); rain in the TAF with the forecast wind toward the
windows is a soft drawback (`BRIEF` instead of `OPEN`), otherwise a note. The input log gains `out_rain_min`, `out_ts_min`
and `out_wind_deg`. An advisory `CLOSE` that turns into a hazard under the same verdict (or one hazard replacing another)
now starts a new alert; before, only a change of verdict did. The reference code in the design doc is updated with the
module. Tests: `test_advisor.py`, `test_fetch_airgradient.py` (TAF and METAR parsing, end to end).

**airgradient export: other zones' thermostats (2026-10-16).** A house heats and cools by zone, and the room with the
sensor is rarely the room with the thermostat (the stairwell hallway can read 4 F cooler than the office above the garage).
New optional `[ha_export] zone_thermostats = ["climate.<zone>", ...]` (or repeatable `--zone-thermostat`) writes every
state change of those climate entities (mode, action, setpoint, current temperature, fan mode and state) to
`zone_thermostats.csv`, one row per change with an `entity` column, merged on re-runs, aged into the monthly archive like
the other files. A named entity missing from the recorder is reported on stderr and skipped. Nothing else changes: the
main `thermostat` still drives the per-minute `ac_*` columns. Tests: `test_ha_export.py`.

---

### Upgrading

Pull the latest and restart your suite; nothing is required. The `modem-resync` alert needs no config. Optional new keys:
`[advisor] storm_lookahead_min` / `wind_side_deg` / `window_facing_deg` and `[ha_export] zone_thermostats` (see their
entries above).

## 0.14.0 — 2026-10-09

Rounds out the AirGradient provider after 0.13.x: a Home Assistant history export that runs itself, gap markers in
the shadow log, logs moved out of the disposable cache, the air handler's fan state and outdoor wind recorded for
analysis. All of it is optional and logging-only; no advisor rule changed. Minor bump: new behavior and a changed log
location.

**airgradient: the input log records outdoor wind (2026-10-08).** Whether open windows actually ventilate depends on
the breeze (the two calmest nights on record were the two nights CO2 stayed near 500 with the windows open). The
per-minute `inputs-*.csv` gains `out_wind_kt`, `out_wind_gust_kt`, `out_wind_dir`, `out_wind_variable`, `metar_obs`
(parsed from the METAR in the aviation cache: an observation with direction and gusts, from KMEM, about 13 miles away,
so the regional breeze, not the wind at the windows) and `out_wind_mph_owm` (OpenWeather, for comparison). Logging only:
no advisor rule uses wind. The launcher passes the aviation profile as a fourth argument (defaults to `home`). A day's
file started under the older header is rewritten once with the new columns (old rows padded); earlier days keep their
old header, so read the logs by column name.

**airgradient: the shadow logs move out of the cache (2026-10-08).** `verdict_log.txt` and the per-minute `inputs-*.csv`
(the outdoor PM/AQI record exists nowhere else) were written under the cache root's `runtime/`, which the architecture
docs call safe to delete. They now go to `[advisor] log_dir`, default `<data_root>/airgradient/<profile>/logs/` (data root:
`$GTEX62_DATA_DIR`, else `core.toml` `[paths] data_root`, else `~/.local/share/gtex62-core`). Advisor state and the lock
stay in the cache. `log_dir` can point anywhere, for example next to the Home Assistant archive. Existing logs are not
moved automatically: copy `verdict_log.txt` and `inputs-*.csv` from `~/.cache/gtex62-core/runtime/airgradient/<profile>/`.
Pruning old input logs only ever removes `inputs-*.csv`, so sharing a folder with other files is safe. Tests assert the
new locations and that they never write to the real data root.

**airgradient: gap markers in the shadow log, and a Home Assistant history export (2026-10-08).** The provider only
runs while the suite does, so its log has holes wherever the machine is off. It now writes a `gap` line to
`verdict_log.txt` whenever a hole longer than `[advisor] gap_log_sec` (default 300 s) ends: `offline` (the provider was
not running) or `unreachable` (it ran but could not read the device), with start, end and duration. New
`scripts/airgradient-ha-export.py` archives Home Assistant's indoor history (which HA keeps raw for only 10 days) into
`<data_root>/airgradient/<profile>/ha_export/`: a one-minute series in the same convention as the replay fixture
(checked equal on all 9,840 overlapping minutes), the outdoor weather entity, thermostat changes and hourly statistics.
It reads HA's database read-only through a private copy and merges with earlier exports, so re-running after the purge
keeps old rows. Optional and offline: nothing live depends on it. Tests: `tests/airgradient/test_ha_export.py` and new
gap-marker cases in `test_fetch_airgradient.py`; design notes in `airgradient-provider-design.md`.

**airgradient: the export records the air handler's fan (2026-10-08).** `indoor_1min.csv` gains `ac_fan_running` and
`thermostat.csv` gains `fan_mode` and `fan_state`: a central system in "Circulation" mode pulses its fan (about 3 minutes
on, 7 off) even when the AC is idle, and CO2 behaves differently with the fan and AC running (see
`ventilation-advisor-design.md`). Older files are upgraded in place (old rows blank where Home Assistant no longer has
the data); older monthly archives keep their old header and merge without loss.

**airgradient: the Home Assistant export now runs itself, with a rolling 12-month window (2026-10-08).** New user timer
`systemd/user/gtex62-airgradient-ha-export.timer` (boot + 5 minutes, then daily; the service retries every 15 minutes if
the HA mount is down) runs the export as a catch-up job. Settings come from a new optional `[ha_export]` section of the
airgradient profile (nothing runs without it); `prefix` is required, so the tool no longer carries one install's entity
names as defaults. The live CSVs hold `keep_months` months (default 12, 0 = all); older rows are moved, never deleted,
into `ha_export/archive/<file>-YYYY-MM.csv.gz`, merged per month. The provider's `log_keep_days` default rises from 60 to
365 so its own outdoor record (which exists nowhere else) lasts as long as the archive window. Tests: retention,
boundary, archive-merge, never-delete, profile-config and override cases in `test_ha_export.py`.

### Upgrading

Pull the latest and restart your suite. If you use the AirGradient provider:

- Existing shadow logs are not moved: copy `verdict_log.txt` and `inputs-*.csv` from
  `~/.cache/gtex62-core/runtime/airgradient/<profile>/` to the new `log_dir` (default
  `<data_root>/airgradient/<profile>/logs/`), or point `[advisor] log_dir` at the folder you already use.
- The Home Assistant export is opt-in: add an `[ha_export]` section (with `prefix`) to the airgradient profile, then
  install the user timer from `systemd/user/` (see `airgradient-provider-design.md`).

---

## 0.13.1 — 2026-10-08

Fixes the `air` provider's `airnow.aqi`, which was the last pollutant row AirNow listed rather than the overall AQI.
Patch bump: a bug fix, nothing to migrate.

### `air`: `airnow.aqi` is now the overall AQI

AirNow's observation endpoint returns one row per pollutant for the newest hour; `fetch_air.sh` kept whichever it read
last. On 2026-10-08 that was OZONE (AQI 15) while PM2.5 was 63 (Moderate), so the ENV panel showed `ANW 015` and the
ventilation advisor's hard-close (`airnow.aqi >= 101`) had a blind spot: a bad PM2.5 or ozone day would have been missed
whenever the other pollutant was listed last. It now takes the highest AQI among the newest rows (the overall AQI),
ignoring AirNow's `-999` marker. Visible effect: the ANW AQI on the ENV panel (and in any suite reading `airnow.aqi`)
can read higher than before, correctly. `tests/air/test_fetch_air.py` is new: it runs the real script offline against
scratch trees and covers the AQI selection plus the earlier `-999`, nearest-monitor and `max_age_sec` fixes, which had no
test. `ventilation-advisor-design.md` also records what an all-night open-window night looks like in this room (CO2 stays
near the outdoor night level; particle counts and the temperature slide are the distinguishing signals).

---

## 0.13.0 — 2026-10-08

Adds the AIRGRADIENT row to the Doctor provider (its 22nd domain), gives the airgradient provider a
`partial` state, and makes the suite templates ship the domain fully off. Minor bump: a new Doctor row and
provider state. Nothing to migrate unless you use AirGradient, in which case add the two lines below to your
installed `suites/doctor.toml` (bootstrap never rewrites an installed suite file). Pairs with
`gtex62-doctor` 0.2.0 (the row's display and QRH procedures) and `gtex62-osa` 0.4.1 (indoor view in the new
state).

### Doctor: the AIRGRADIENT row

`fetch_doctor.sh` gains `do_airgradient()` (dual-gated and profile-gated like MODEM, 30s TTL), taking the
PROVIDERS row that had been reserved for it: 22 domains, `AGR` gauge, `AIRGRAD` in the DOMAIN column (88px
against `AIRGRADIENT`'s 92px). Four procedures: `AIRGRADIENT HOST NOT SET` (error), `AIRGRADIENT UNREACHABLE`
(degraded), `AIRGRADIENT FIELDS MISSING` (partial) and `AIRGRADIENT NOT RUNNING` (stale: the loop stopped; a
dead device never makes the file stale, so the generic "check API key / network" text would be wrong). The
provider rewrites its file on every run, so Doctor's row engine raises WARN from the provider's own `state`.

To keep to Doctor's "fixed at the source" rule (it never reads nested fields), the airgradient provider now
reports `state:"partial"`, note `fields unavailable: ...`, when compensated PM2.5, temperature or humidity have
had no value for longer than the carry window (not during the first window after it starts). OSA keeps
showing the indoor view in that state.

`suites/doctor.toml.example` now names and lists `airgradient` (still off unless the `core.toml` flag is set).
To match in an installed copy, add `airgradient = "indoor"` under `[profiles]` and `"airgradient"` to
`[domains]`. Tests: `tests/airgradient/test_doctor_row.py`; docs: `doctor-design.md`,
`doctor-missing-conditions.md`, `airgradient-provider-design.md`.

### `airgradient` is off by default everywhere

The domain already shipped disabled in the engine (`[providers] airgradient = false`, and a missing key counts
as false), but `examples/runtime/suites/osa.toml.example` bound it and listed it in `[domains]`, so a fresh OSA
install was pre-wired for a device most installs do not have. The template now carries the binding as a comment
with the four enable steps and does not list the domain; `indoor.toml.example` says the same at the top.
Existing installs are unaffected, and enabling it is unchanged: the `core.toml` flag, the device address, and
the binding plus the `[domains]` entry.

---

## 0.12.0 — 2026-10-07

Adds the `airgradient` provider domain (indoor air quality plus a ventilation advisor) and fixes the
`air` provider's AirNow overlay, which was usually empty. Minor bump: a new opt-in domain. To use it,
run `gtex62-core-bootstrap-runtime` (installs `profiles/airgradient/indoor.toml`), set the device
address in it, set `[providers] airgradient = true` in `core.toml`, and bind `airgradient = "indoor"`
and list the domain in the suite's `suites/<id>.toml`. Existing installs also need
`[airnow] max_age_sec = 7200` added to their `profiles/air/<profile>.toml` to get the full `air` fix
(the code fix applies regardless; the shipped example now sets it). Nothing else to migrate.

### New `airgradient` domain

`providers/airgradient/` polls an AirGradient ONE's local HTTP API (no cloud, no SSH), scales the
readings and writes `shared/airgradient/<profile>/status.json`; the advisor
(`ventilation_advisor.py`) turns them, with the outdoor air and weather caches and the seasonal
pollen curve, into an `OPEN` / `BRIEF` / `CLOSE` / `NEUTRAL` verdict with a ready-to-display alert
string. Opt-in and dual-gated like vpn/ap/modem: the `core.toml` flag plus the suite listing
`airgradient` in its `[domains]`. Ships in shadow mode: verdicts are computed and logged, never shown.
Firmware 3.7.0 intermittently drops temperature, humidity and compensated PM2.5 from a response; the
provider carries the last values forward for up to 10 minutes rather than failing or using raw PM.
Tests: `tests/airgradient/run-tests.sh` (replay of a week of real data against
`tests/airgradient/fixtures/`, synthetic rule cases, a fake device). Design:
[docs/airgradient-provider-design.md](docs/airgradient-provider-design.md) and
[docs/ventilation-advisor-design.md](docs/ventilation-advisor-design.md). The OSA display shipped the same
day in `gtex62-osa`; the launcher wiring has run live. Not yet done: the doctor row.

### `air`: AirNow overlay was usually empty

AirNow's `aq/data` marks a not-yet-available raw concentration as `-999` on the newest one to two hours
of rows while the validated `Value` is populated. `providers/air/fetch_air.sh` took
`RawConcentration // Value`, so the sentinel won, failed the `>= 0` check and the freshest hour was
dropped; the remaining readings were usually older than `max_age_sec` (3600), so `airnow.values` was empty
and `selected` fell back to OpenWeather's modelled PM even with fresh station data in
`raw_airnow_data.json`. Now a negative or non-numeric raw concentration is treated as missing and `Value`
is used. `examples/runtime/profiles/air/home.toml.example` also sets `[airnow] max_age_sec = 7200`
(hourly data is routinely 1 to 2 hours old when published); profiles installed earlier keep the 3600
default until the key is added. Visible effect: ENV panel pollutant values now come from AirNow stations
when a reading under `max_age_sec` exists, instead of always from OpenWeather. Found while designing the
AirGradient ventilation advisor.

The per-pollutant monitor choice also changed from first-listed to the **nearest** monitor (with a
reading under `max_age_sec`, then that monitor's freshest reading): two monitors reporting PM2.5 for the
same hour had given the 24-mile one (9.7) over the 6-mile one (6.7). `owm_tolerance_sec` is parsed but
unused (noted in [docs/env-provider-status.md](docs/env-provider-status.md)).

---

## 0.11.0 — 2026-09-30

Adds `lua/runtime/fonts.lua`, a shared font-availability check for suite theme files: `fc-list`
detection (`font_installed`) plus a preferred/fallback picker (`pick_font`), cached once per
machine under `runtime/font_cache.txt` since the shell-out is slow and the answer doesn't change
within a session. Minor bump: a new runtime helper only, loaded the same optional way as
`lua/runtime/window.lua` (`pcall(dofile, CORE_DIR .. "/lua/runtime/fonts.lua")`) — no provider or
domain changes, nothing to migrate.

Surfaced during the `gtex62-tech-hud-e` conversion audit: tech-hud's own (suite-local)
`theme-core.lua` already had this exact mechanism to protect two non-redistributable commercial
fonts (`Eurostile LT Std`, `Berthold City`) with open-source fallbacks (Orbitron, Roboto
Condensed, Rajdhani, Exo 2). OSA and SitRep reference the same commercial font
(`theme.fonts.title = "Eurostile LT Std"`) with no detection and no fallback at all — they only
render correctly because the font happens to be installed locally. This module is the fix,
available for any suite to adopt on its own schedule; it does not change OSA's or SitRep's theme
files by itself.

Font *choice* (which families to prefer per role, which open fallback to use, any per-font
metric correction) stays suite-owned, in the suite's own theme file — this module only answers
"is this font installed," not "what should this look like."

---

## 0.10.0 — 2026-09-27

Adds the suite launcher, `bin/gtex62-conkystart`. Minor bump: a new entry point, no provider or
domain changes, and nothing to migrate in an existing live config. It does not replace the
untracked `~/.local/bin/conkystart` by itself; repointing that alias is a manual step (README,
Bootstrap and Launch).

### Suite launcher

`bin/gtex62-conkystart` lists the installed suites and asks for **one main suite plus any
companions**, then prompts once per distinct palette catalog and once for the wallpaper, and starts
each suite through its own front door, main first. Needs only bash, POSIX awk and coreutils.

- Suites sharing a byte-identical palette catalog share one prompt (grouped by file hash, so OSA,
  SitRep and Doctor get one 63-name prompt; clean-suite-e has its own). Names are listed through the
  manifest's `[theme] palette_catalog_syntax` (`nested-table` or `assigned-keys`); a suite that
  declares neither, or one that lists zero names, is left to prompt for itself.
- More than one main suite is refused, matching the front doors' own exclusivity. Companions are the
  suites whose `suite.toml` sets `[launch] companion = true` (SitRep, Doctor).
- Legacy suites, which have no manifest, are passed through to their own script
  (`scripts/launch-*.sh` if present, else `scripts/start-conky.sh`) with no overrides.
- Choices reach each suite as `GTEX62_CONKY_PALETTE_OVERRIDE` / `GTEX62_CONKY_WALLPAPER_OVERRIDE`;
  any override inherited from the caller is removed first. The remembered last choice is the prompt
  default, else the manifest default.
- `--dry-run` does every prompt and prints the ordered plan, starting nothing. `--conky-root DIR` (or
  `GTEX62_CONKY_ROOT`) scans another tree. A front door that fails does not stop the rest; it is named
  and the launcher exits 1.

Menu discovery sorts plain suite names. Globbing `*/` sorts with the trailing slash, which listed
`gtex62-clean-suite-e` before `gtex62-clean-suite` and made numbered selection pick the wrong suite;
caught by a real-tree dry run and fixed before release.

### Manifest keys it relies on

`[theme] palette_catalog_syntax` and `[launch] companion`, both documented in
`docs/legacy-suite-conversion-guide.md` and set in the current OSA, SitRep, Doctor and clean-suite-e
manifests. A manifest without them still works: no `[launch]` means a main suite, no syntax means
the suite prompts for its own palette.

### Tests

`tests/conkystart/run-tests.sh` runs the launcher against a synthetic tree whose fake front doors only
log what they receive, so nothing can start or stop a real suite, under both gawk and mawk (76
checks each). The launcher was also deliberately broken 25 ways and the tests caught every one. See
`docs/core-launcher-design.md`, Path to Completion.

**Status at release:** verified by those tests and by `--dry-run` against the real tree. A real
multi-suite launch (OSA + SitRep + Doctor, then clean-suite-e + Doctor, then one legacy suite) had not
been run at release. All three were run for real afterwards (2026-09-27) and passed.

---

## 0.9.1 — 2026-09-24

Doctor refinements and one provider cadence fix, on top of 0.9.0. Patch bump: no new domain and
nothing to migrate in an existing live config. `gtex62-doctor` v0.1.0 requires this release: it
reads the `STARTING` state and the `fast_track` flag added here.

### Doctor: cold-start grace (STARTING)

`fetch_doctor.sh` reports a domain as `state:"starting"` (no NOTE, no highlight, no entry) for a
short window after launcher start when its cache predates the launch or is absent and would
otherwise read STALE/MISSING. Window: TTL + 30s, capped at 60s; launch time is the mtime of
`runtime/pids/<suite>-launcher.pid`. A provider's own non-ok state, the TTL-fallback `MISSING`, and
a domain absent from the suite's `[domains]` are never graced; after the window the normal NOTE
and PROC fire. See `docs/doctor-design.md`, State Vocabulary.

### Doctor: `fast_track` derived from TTL

`fetch_doctor.sh` sets `fast_track` for any duration row whose TTL is under
`FAST_TRACK_TTL_SEC` (10s), replacing the hardcoded NET/SYSTEM/TIME list. Today that is NET,
SYSTEM, TIME and NETWORK, so NETWORK's AGE is now blank like the others (it would only flicker
through 0..TTL). The suite reads the flag for both the blank AGE and DCM gauge eligibility rather
than keeping its own threshold, so `gtex62-doctor` requires this change. See `docs/doctor-design.md`.

### Weather-family refresh cadence

`fetch_openweather.sh`, `fetch_air.sh` and `fetch_aviation.sh` have their own per-file
`is_fresh` skip check, the same strict `age < TTL` shape fixed in 0.9.0 for AP, Pi-hole, router,
pfBlockerNG, pfSense status, VPN, MTR and MODEM. It skips or fetches depending on sub-second
phase (roughly 30-50% of single-launcher start times would skip every other tick, up to 2x the
TTL), hidden in practice because OSA, SitRep and Doctor land on different phases. Fresh now means
under 80% of the TTL. Verified on the live raw files: weather 290-300s on a 300s TTL, aviation
598-601s on 600s, air 900s on 900s, with no skipped ticks.

---

## 0.9.0 — 2026-09-24

Adds the `doctor` provider for `gtex62-doctor` and two provider-behavior fixes found while
building it. Minor bump: a new domain, a new `status.json` schema and a launcher toggle that is now
load-bearing. Nothing to migrate in an existing live config. To use the Doctor suite, rerun
`gtex62-core-bootstrap-runtime` (or the suite's `start-conky.sh`) so `suites/doctor.toml` is
installed. **0.8.1 was never tagged; its changes ship in this release.**

### `doctor` provider

Additive: nothing existing changes behavior, and
the launcher only starts it for a suite that lists `"doctor"` in its `[domains]`.

- **`providers/doctor/fetch_doctor.sh`.** Reads every other domain's cache and mtime,
  `core.toml`'s `[providers]` flags, each profile TOML and `site.toml`, and writes
  `shared/doctor/{profile}/status.json` (schema in the script's header comment). Emits
  per-row STATE/TTL/AGE/NOTE, a `ttl_fallback` flag (a profile lacking the key the launcher
  parses its TTL from), QRH `proc` titles plus `detail` for every actionable condition,
  and the RUNTIME/CONFIG panel data. Pure computation over already-cached files — no SSH,
  no gate, same shape as `fetch_alerts.sh`.
- **Launcher wiring (`bin/gtex62-core-launch`).** `[doctor] enabled` is now load-bearing (it
  was an inert placeholder), gated on the launching suite listing `"doctor"` in `[domains]`.
  `DOCTOR_TTL` defaults to 5s; no `profiles/doctor/*.toml` ships.
- **`examples/runtime/suites/doctor.toml.example`** — a profile for every domain, and a
  `required` list covering all of them plus `doctor`.
- **`profiles/solar/home.toml.example` now ships `[cache] refresh_sec = 300`.** It had no cache key, so
  a fresh bootstrap made Doctor flag SOLAR's TTL as running on the launcher default.
- **Docs.** `doctor-design.md` records the settled decisions and the remaining open
  questions; the four QRH procedures the provider needs (DOMAIN NOT LISTED, FALLBACK TTL,
  PFSENSE SUBCACHE DEGRADED, UNRECOGNIZED NOTE) live in `gtex62-doctor/docs/doctor-qrh.md`.

### Provider refresh cadence fix

Providers with an in-script "skip if the cache is fresh" check (AP, Pi-hole, router,
pfBlockerNG, pfSense status, VPN, MTR, MODEM) were refreshing at 1.5-2x their configured TTL.
`refresh_loop` ticks land exactly one TTL apart, but the cache file's mtime trails the tick by
the fetch's own runtime, so a strict `age < TTL` read every tick-old cache as still fresh and
skipped every other tick. Observed on AP (TTL 120): a rewrite every 181s, and with two suites'
launchers running at once the phases interleaved into the same 1.5x pattern.

- The skip check now applies only when the cache is under 80% of its TTL (`age < TTL * 4/5`).
  A second launcher's tick, which lands well inside that window, still skips, so duplicate
  fetches stay deduplicated. Verified live: AP now rewrites every 120s, Pi-hole and router
  every 60s.
- Left alone: `fetch_pfsense_ifaces.sh` (1s TTL, sub-second polling) and the arp/leases/history
  riders inside `fetch_pfsense.sh`.

### Atomic cache writes

Providers wrote several cache files with a direct `jq ... > file`, which empties the file for
the ~10-20 ms `jq` takes to run. OSA's WXR and env modules decode their inputs once a minute, so
a read landing in that window blanked a panel (the WXR forecast table) until the next minute.

- WEATHER (`current.json`, `forecast_daily.json`, `status.json`), AVIATION (`current.json`,
  `status.json`), AIR (`current.json`, `status.json`) and SOLAR (`current.json`, `status.json`)
  now write to a temp file under `$CACHE_ROOT/tmp` and `mv -f` it into place, as their raw files
  already did. So do the `write_status` writers in MTR, NET, ASTRO, CALENDAR, CONNECT, NETWORK,
  SYSTEM and TIME (19 sites, 12 scripts). The `jq` and the `mv` are separate statements, so a
  failing `jq` still aborts under `set -e` and leaves the old file.
- Verified against an isolated copy of the live cache: polling the weather files during a
  rewrite saw 222 empty samples before and 0 after, and a `jq` that dies mid-write left the old
  file intact (it emptied it before) for the weather forecast, TIME's status and SOLAR's
  if-wrapped write.
- Not changed: the pfSense, VPN and AP error/disabled/gate-stub writes (rare, not on a hot read
  path).
- A `jq` failure now leaves its `$CACHE_ROOT/tmp/<provider>_<profile>_<file>.json.<pid>` behind.

---

## 0.8.1 — 2026-09-20

Two MEDIA changes: an idle-cost fast-path, and a fix for lyrics going blank when the library
write fails. Patch bump: no schema, config, or `state`-value changes, and nothing for
consumers or live configs to migrate (`lyrics_last_hit.json` is a new ephemeral cache file
that nothing else reads).

- **MEDIA idle fast-path (`providers/media/fetch_lyrics.sh`, `fetch_lyrics.py`).** Every
  poll cycle (5s default) started Python and imported `requests` — ~130 ms of a ~160 ms
  cycle — even with no player running. `fetch_lyrics.sh` now asks
  `timeout 5 playerctl status` first and, when nothing is Playing/Paused, writes the same
  `inactive` `lyrics.json`/`status.json` pair from bash and exits without starting Python.
  Any doubt (odd profile id, write failure) falls through to `fetch_lyrics.py`, which stays
  the source of truth. Idle cycle ~176 → ~39 ms wall, ~170 → ~20 ms CPU. The status the
  wrapper already read is handed to Python in `GTEX62_MEDIA_PLAYER_STATUS` (used when set;
  a direct `fetch_lyrics.py` run still asks `playerctl` itself), so a cycle with a player
  doesn't query it twice — a first version of the fast-path did, costing ~30 ms per
  playing cycle; playing cycles are back to the pre-change ~297 ms. Output is
  byte-identical to before (modulo `generated_at`) for no player, `playerctl` missing,
  status `Stopped`, hung `playerctl`, playing, and paused. No config, schema, or cache-file
  change. Context: [docs/media-event-driven-design.md](docs/media-event-driven-design.md).
- **MEDIA: fixed lyrics going blank after a fetch whose library write fails or is skipped
  (`providers/media/fetch_lyrics.py`).** When the NAS was unreachable, read-only, or
  `enable_local = false`, a successful online fetch was published for one cycle and then
  replaced by `searching` with no lines for the next five, violating
  [lyrics-library-design.md](docs/lyrics-library-design.md#failure-handling)'s "not a blank
  widget" — and every 30 s the provider re-queried lrclib/lyrics.ovh, where one failed
  re-fetch replaced the lyrics it already had with `not_found`, cached for 12 h. The last hit
  is now kept in a new sidecar, `shared/media/<profile>/lyrics_last_hit.json` (display lines
  plus the raw fetched text). While it is the only copy — library write skipped or failed, or
  the library unreachable — those lyrics are served with **no re-fetch**, and neither a failed
  lookup, being offline, nor `enable_online = false` can downgrade them. The skipped library
  write is retried from the stored text once the library is writable again (at most once per
  30 s), so the track still reaches the library without a re-fetch. Deleting a library file
  with the NAS up still forces a fresh lookup. Cost: one small file write per online hit; the
  local-hit, miss, and instrumental paths are unchanged. Write-up, reproduction, and
  verification in
  [docs/2026-09-20-lyrics-publish-then-searching-bug.md](docs/2026-09-20-lyrics-publish-then-searching-bug.md).

---

## 0.8.0 — 2026-09-19

Provider on/off mechanics cleaned up and documented. Minor bump: **breaking for existing
live configs** — the Pi-hole flag moved (see the first bullet), and gtex62-sitrep 0.3.1+
reads the new key, so it needs core 0.8.0 (an older core or un-migrated `core.toml`
shows the PI-HOLE panel as DISABLED).

- **Pi-hole flag promoted to top-level `[providers]`.** `pihole` moved out of
  `[providers.pfsense]` into `[providers]` in `core.toml` / `core.toml.example`;
  `bin/gtex62-core-launch` reads `providers pihole`, and gtex62-sitrep's `pihole.lua`
  reads the same key. **Migration:** move `pihole = ...` in your live `core.toml`
  (an un-migrated file reads as `false` and silently stops Pi-hole polling). The launcher
  and SitRep change must land together — SitRep reading the new key against an
  un-migrated launcher (or the reverse) shows Pi-hole enabled off a stale cache. The
  `[pihole]` profile section and `shared/pfsense/{profile}/pihole.json` path are unchanged.
- **`pihole` is now suite-gated.** Like vpn/ap/modem/alerts/mtr, the launcher only starts
  it when the launching suite lists `"pihole"` in `suites/<id>.toml` `[domains]`.
  `sitrep.toml.example` (and a live `sitrep.toml`) need `"pihole"` added or Pi-hole
  stops under SitRep; OSA doesn't list it, so it no longer polls Pi-hole.
- **New profile examples:** `profiles/system/local.toml.example` (`enabled = true`) and
  `profiles/mtr/pi5.toml.example` (`enabled = false`). Neither shipped before, so a
  fresh bootstrap had no installed profile for either; a missing MTR profile is treated
  as disabled.
- **NET's `enabled` check aligned to the other domains.** `fetch_net.sh` disabled only on a
  literal `false`; it now disables on anything other than `true`, like every other
  fetch script. Identical for a missing key, `true` and `false`; differs only for
  malformed values (`yes`, `True`, a trailing inline comment), which used to leave NET on.
- **Docs:** README gains § Provider Toggles (which flags live in `core.toml`, the `[domains]`
  suite-gating requirement, profile `enabled` for everything else, GITHUB's profile-only
  toggle, ORB's missing mechanism, and why `core.toml` is partial by design);
  `core.toml.example` comments corrected; `doctor-design.md` updated to 21 domains
  (PIHOLE promoted out of the PFSENSE row) and a footer that points at README § Provider
  Toggles instead of a file path.

---

## 0.7.0 — 2026-09-17

New `gtex62-doctor` design work (core-side provider audit) closed every confirmed
"silent gap" — a domain reporting `state:"ok"` while something underneath it was
actually wrong — at the source, across six domains. Minor bump: schema-additive
(`vpn.json` gains one field, `fetch_alerts.sh`'s `load_json()` gains an optional
parameter) and behavior-additive (`state:"degraded"` now fires in several cases that
previously stayed `"ok"`), no breaking changes to any existing field or consumer.

- **VPN (`providers/vpn/fetch_vpn.sh`) — two conditions closed.** A lone failed tunnel
  ping (`tunnel_latency_ms:null`) while `health` was still `HEALTHY`/`STALE` previously
  had no signal anywhere; `state` now goes `"degraded"` for exactly that case, with a
  note naming when the ping last succeeded (`tunnel_latency_last_ok_epoch`, new field,
  carried forward across polls the same way `killswitch` already was). A failed `wg
  show` dump (sudoers misconfiguration, or the `wg` binary missing) previously relied
  on `health` going `"DEAD"` as the only signal — `state` now elevates for this too,
  but deliberately gated on `connectionstate == "Connected"` rather than on `health ==
  "DEAD"` directly, since `health` also reads `"DEAD"` on an entirely ordinary
  voluntary disconnect (PIA tears the `wgpia0` interface down on disconnect, which
  would make the wg dump fail too, for a non-alarming reason) — gating on `health`
  alone would have flagged every routine disconnect as `"degraded"`. Confirmed the two
  conditions can't collide: a failed wg dump already forces `health:"DEAD"`, which is
  exactly what excludes the tunnel-ping check from also firing, so at most one note
  fragment appears per poll. Verified against the real shipped code across 11 total
  scenarios (4 for the tunnel-ping case, 7 for the wg-dump case), including the
  critical false-positive check: a normal disconnect with the wg dump also failing
  stays `"ok"`.
- **MODEM (`providers/modem/fetch_modem.py`) — three conditions closed.**
  `connectivity_state.status` (the CM1000's own DOCSIS registration state) can read a
  genuine problem value while the scrape itself succeeds cleanly — found by
  cross-checking `gtex62-sitrep`'s `pf.lua`, whose DOCSIS header line treats this exact
  field as the *primary* modem-health signal, not `status.json`'s own `state`. A fully
  unlocked `upstream_channels` array (modem can't transmit upstream at all) previously
  rendered as a plausible `US AVG 0.0DBMV` in SitRep's own display rather than a
  missing-data marker. A parse failure on either channel table (`usTable`/
  `d31dsTable` coming back empty — `parse_channel_table()`'s existing "not found"/"no
  rows"/"header mapping incomplete" notes) previously logged a note with no state
  change. All three now elevate `state` to `"degraded"`; none collide with each other
  or with the pre-existing (still unelevated, and correctly so) case of a
  `connectivity_state` row that's *missing* from the table entirely, which is a
  different condition from a present-but-bad value. Verified against the real shipped
  code across 13 scenarios total.
- **AIR (`providers/air/fetch_air.sh`) — one condition closed.**
  `openweather.valid`/`airnow.valid` can independently go `false` while the other
  source still resolves a timestamp, leaving `state:"ok"` with nothing indicating
  which AQI source was actually down — distinct from AIR's existing `"partial"` state,
  which only fires when *neither* source resolves one. Now elevates to `"degraded"`
  naming the failed source, gated on that source actually being enabled
  (`OWM_ENABLED`/`airnow_active`, not the always-true jq payload `enabled` field) so a
  site that never configured AirNow doesn't get falsely flagged. Verified live against
  OSA's real, unmodified `env.lua`: `"degraded"` renders identically to the pre-existing
  `"partial"` state (`DATA // NOMINAL`, both cases) — `gtex62-osa` untouched.
- **CONNECT (`providers/connectivity/fetch_connectivity.sh`) — one condition closed.**
  `status.json`'s `state` was unconditionally `"ok"` regardless of whether the
  speedtest itself succeeded; a failed run only ever surfaced in `current.json`'s
  nested `speedtest.state`. Now follows it: `speedtest.state:"error"` elevates to
  `"degraded"`; `speedtest.state:"disabled"` (never enabled in the profile — a config
  choice, not a failure) still reads `"ok"`.
- **NETWORK (`providers/network/fetch_network.sh`) — one condition closed.**
  `wan_ip`/`dns`/`gateway` could each independently come back null with no signal
  beyond the absent value. Now elevates to `"degraded"`, naming exactly which field(s)
  (scoped to these three only — `lan_ip` has the same gap and isn't covered).
- **`providers/alerts/fetch_alerts.sh` — `load_json()` gains an `ok_states` tuple**
  (default unchanged, `("ok",)`), required by the VPN/MODEM fixes above: its
  killswitch-blocking (VPN) and T3-burst (MODEM) detection both gated on a strict
  `state == "ok"` read, which would have silently frozen them for as long as any new
  `"degraded"` reason held — for MODEM's DOCSIS-registration case, potentially the
  entire length of a real outage, exactly what T3-burst tracking exists to help
  corroborate. Only the VPN/MODEM call sites widen to `("ok", "degraded")`; every other
  call site (pfsense status, pihole, ap_status, ap_clients, mtr) keeps the strict
  default, since their degraded/error states genuinely do mean "don't trust this poll."
  Verified live against an isolated cache root, both directions: a `"degraded"` VPN/
  MODEM cache still gets freshly evaluated (killswitch-blocking `since`/T3 baseline
  both advance); a genuinely `"error"` cache is still correctly ignored (state held,
  not corrupted).
- **`examples/runtime/core.toml.example` — `mtr` added to `[providers]`.** Already
  defaulted safely to disabled via the launcher's own bash fallback
  (`MTR_ENABLED="${MTR_ENABLED:-false}"`), but was silently absent from the template
  unlike its four siblings (`vpn`/`ap`/`modem`/`alerts`) — now documented explicitly.
- **`examples/runtime/profiles/github/default.toml.example` — GITHUB now actually
  ships disabled, not just documented as such.** Two bugs, found together: the file
  was named `default.toml` (no `.example` suffix), so `gtex62-core-bootstrap-runtime`'s
  `find ... -name '*.example'` never installed it — dead template, invisible to
  bootstrap. And its `enabled` key was `true` — meaningful here because GITHUB has no
  `core.toml [providers]` flag at all (confirmed by grep — it runs on a systemd timer,
  `gtex62-github-traffic.timer`, entirely outside `gtex62-core-launch`), so this
  profile's own `enabled` key is GITHUB's *only* toggle, and `fetch_github_traffic.py`
  defaults to `enabled = true` when the profile file is absent — meaning a fresh clone
  shipped GITHUB on by default despite looking like it should follow the same
  false-by-default convention as its siblings. Fixed both: renamed to the correct
  `.example` suffix and set `enabled = false`.
- **New design docs**: `docs/doctor-design.md` and `docs/doctor-missing-conditions.md`
  — full design and per-domain verification for the not-yet-built `gtex62-doctor`
  suite (provider health table for every core domain in one place). All six fixes
  above trace back to gaps this design pass found while confirming each domain's
  `state` field would be trustworthy enough for that widget to rely on without a
  domain-specific exception. Both docs carry the full evidence and live-verification
  detail for every fix in this entry, the same role `docs/network-providers-roadmap.md`
  plays for the network/pfSense-family entries elsewhere in this file.

## 0.6.5 — 2026-09-13

- **`alert_log.txt` records which sub-condition(s) triggered a `comcast-degraded` breach
  (`providers/alerts/fetch_alerts.sh`).** Previously a plain `BREACH CAUTION comcast-degraded
  COMCAST DEGRADED` line didn't say whether it was the T3 burst side, the gateway loss side, or
  both — reconstructing that after the fact meant cross-referencing `banner.json`'s live
  `children[]` before it cleared back to empty, which a real live episode (two breach/clear
  cycles within a few minutes, Sept 13) showed doesn't always leave enough time. `log()` gains
  an optional `detail` parameter, appended as a trailing `(...)`: `(LOSS)`, `(T3)`, or
  `(T3+LOSS)`. Scoped to `comcast-degraded` only — the one condition with more than one
  possible cause; `CLEAR` lines never carry it, since nothing is currently breached at that
  point to attribute it to. Verified live against all three cases.
- Full session log: [Network Providers Roadmap](docs/network-providers-roadmap.md)'s
  Sept 12/13, 2026 entry (also covers the first-ever T2/T4/SYNC DOCSIS event sighting that day,
  discussed and explicitly deferred pending a second occurrence).

## 0.6.4 — 2026-09-10

- **Fixed a real false-positive burst alert from 0.6.3, same day it shipped
  (`providers/modem/fetch_modem.py`, `providers/alerts/fetch_alerts.sh`).** The
  new delta-tracking burst baseline was overwritten to whatever
  `recent_t3_timeouts` read on every poll, including `0` — so when the same
  chronic, intermittently-recurring row genuinely went quiet and then
  recurred once more, `compute_recent_t3()` correctly reported its *entire*
  lifetime count again (108, in the real case that triggered this), and
  diffing that against a baseline that had just been reset to `0` produced a
  false `T3: +108 IN 1MIN` — the same "collapsed row lifetime count, not a
  fresh tally" confusion resurfacing one layer deeper, at the delta level
  instead of the raw total level. Fix: `compute_recent_t3()` now also
  returns `since_epoch` (a raw comparable anchor, alongside the existing
  human `elapsed_label`), surfaced as `recent_t3_since_epoch` in
  `status.json`. `fetch_alerts.sh` tracks `t3_last_seen_since_epoch`
  alongside the count/timestamp baseline and only trusts a delta as a real
  burst signal when the current anchor matches the baseline's (i.e.
  provably the same row reappearing) — a `0` reading no longer touches the
  baseline at all, so a quiet gap of any length can't wipe out what's known
  about a lineage that might reappear. Verified live by replaying the exact
  real sequence that produced the false alert (backed up, restored after):
  same lineage resurfacing now correctly computes the honest small delta
  instead of the full historical total; a genuine burst on the same
  resurfacing lineage still fires correctly with the honest delta shown; a
  brand-new/different lineage's first sighting stays conservative (no
  burst) while a continued burst on it is still caught the next poll. 2 new
  regression cases lock in `since_epoch`'s identity semantics — 19 cases
  total in `test_fetch_modem_regressions.py`, all pass.
- Full session log: [Network Providers Roadmap](docs/network-providers-roadmap.md)'s
  Sept 10, 2026 Follow-up #2 entry.

## 0.6.3 — 2026-09-10

- **`comcast-degraded`'s T3 side replaced entirely: flat lifetime-total threshold
  -> delta-rate burst detection (`providers/alerts/fetch_alerts.sh`).**
  `recent_t3_timeouts >= comcast_degraded_t3_threshold` (flat, was 5) couldn't
  distinguish a genuine active burst from a long-running mild trickle — both
  looked identical (big number, CAUTION), because the total only ever grows
  for as long as something lands at least once an hour. Observed live: a
  trickle averaging ~2.5/hr stayed continuously breached for 40+ hours.
  Replaced with a tracked delta (`t3_last_seen_count`/`t3_last_seen_at` in
  `state.json`) normalized to a rate (`delta ÷ hours_since_last_poll`, not a
  raw per-poll delta, so an irregular real polling gap doesn't distort it) —
  burst fires when that rate crosses `comcast_degraded_t3_burst_count` within
  `comcast_degraded_t3_burst_window_min` (default 5 within 5min = 60/hr,
  replacing `comcast_degraded_t3_threshold` entirely). Caught before shipping
  a wrong default: at the normal ~5min poll cadence, one single isolated
  trickle hit computes to ~12/hr from measurement granularity alone, so the
  threshold has to sit clearly above that floor. Two INFORMATIONAL children
  now when active — `comcast-degraded-t3-burst` (`T3: +8 IN 10MIN`) and
  `comcast-degraded-t3-total` (`T3: 93 TOTAL FOR 14:05`, unchanged) — where a
  pure trickle no longer raises this alert at all; that context lives solely
  on SitRep's WAN panel `T3 X N TOTAL` line instead. Verified live against
  real cache files (backed up, restored byte-identical after): cold-start,
  a real trickle shape correctly produces no alert (the exact case the old
  threshold wrongly fired on), a real burst shape correctly produces both
  children, clean clear, reset-to-zero, and the stale-data force-expire
  (0.6.2) still works under the renamed field.
- Full session log: [Network Providers Roadmap](docs/network-providers-roadmap.md)'s
  Sept 10, 2026 entry.

## 0.6.2 — 2026-09-09

- **New `comcast-degraded` CAUTION alert condition (Sept 7, 2026,
  `providers/alerts/fetch_alerts.sh`).** Closes the last open item from the
  `network-health` investigation in
  [Network Providers Roadmap](docs/network-providers-roadmap.md) — sustained WAN
  packet loss (read from pfSense's existing dpinger quality data, no new
  sampling loop) now surfaces as its own alert: `comcast_degraded_loss_pct_threshold`
  (default 25%) sustained for `comcast_degraded_loss_duration_sec` (default
  300s/5min). New `[alerts]` keys in `examples/runtime/core.toml.example`. See
  [SitRep Architecture](docs/sitrep-architecture.md) § Alert Banner Watcher for
  the full condition definition.
- **T3-timeout alert anchor reworked from wall-clock `SINCE <HH:MM>` to elapsed
  `FOR <H:MM>` (Sept 8, 2026, `providers/modem/fetch_modem.py` +
  `providers/alerts/fetch_alerts.sh`).** Matches the loss sub-condition's existing
  duration idiom (`GATEWAY: <pct>% FOR <N>MIN`) so both `comcast-degraded`
  children read the same way — was `T3: <n> TOTAL SINCE <HH:MM>`, now
  `T3: <n> TOTAL FOR <H:MM>`. `elapsed_label` is offset-corrected (uses the
  same self-calibrated `clock_offset_sec` the Sept 6/7 T3-undercount fix
  introduced) and spans a day boundary as plain hours, not a date. `None` when
  the T3 total is `0` — nothing to anchor.
- **Force-expire the `comcast-degraded-t3` sub-condition on a stale modem
  `status.json` (Sept 8, 2026, `providers/alerts/fetch_alerts.sh`).** Prevents
  the T3 child from displaying a frozen count/anchor against a modem cache
  that's stopped updating (e.g. modem unreachable) — same
  stuck-but-present-cache failure shape as the aviation TAF and weather
  no-partial-failure-state fixes in 0.6.1, this time on the alerts side rather
  than a provider's own `status.json`.
- 3 new regression cases (offset-correction, uncapped-past-24h, none-when-zero)
  added to `providers/modem/test_fetch_modem_regressions.py`; all 17 cases
  pass. Live-verified: `T3: 93 TOTAL FOR 14:05` against a real, still-ongoing
  condition.
- Full session logs: [Network Providers Roadmap](docs/network-providers-roadmap.md)'s
  "Modem-Level Corroboration Provider" section, Sept 7 and Sept 8, 2026 entries.

## 0.6.1 — 2026-08-31

- **Aviation provider (`providers/aviation/fetch_aviation.sh`) — TAF stuck-data
  fix.** `taf_raw.txt` had been frozen at issue time `140251Z` for 18 days
  while METAR kept updating normally and `status.json` reported `"ok"`
  throughout. Root-caused to aviationweather.gov's `/api/data/taf` endpoint
  now hard-rejecting the `hours=0&sep=true` query params with HTTP 400
  ("Unexpected query parameter provided") — confirmed against the endpoint's
  published OpenAPI spec (`/data/schema/openapi.yaml`), which only documents
  `ids`/`bbox`/`format`/`metar`/`time`/`date` for that endpoint; `hours` was
  never a TAF param (METAR-only) and `sep` isn't in the spec either. METAR's
  own params were unaffected, which is why only TAF went stale. Two fixes:
  - TAF fetch now requests `?ids=${station}&format=raw` (no `hours`/`sep`).
    Verified live: TAF updates to a current issue time again; confirmed
    dropping `sep=true` doesn't change `taf_raw`'s line-wrapping (still
    multi-line FM-group text) — moot regardless, since nothing downstream
    parses `taf_raw` yet (grepped both `gtex62-core` and `gtex62-sitrep`).
  - A failed TAF (or METAR) fetch was previously silently swallowed — the
    tmp file was discarded, the old cache left untouched, and `status.json`
    only went non-`"ok"` when *both* fields were empty, so a stuck TAF alone
    never surfaced. `status.json` now carries per-field `metar`/`taf`
    sub-objects (`state`/`last_ok`/`age_seconds`, matching
    `docs/astro-provider-status.md`'s recommended staleness block), derived from each
    raw cache file's own mtime rather than a separately tracked timestamp.
    The envelope `state` goes `"degraded"` (matching the existing modem/vpn
    convention for a partial failure) when exactly one field is failing,
    with `note` naming which field and since when. `fetch.log` lines are now
    tagged `METAR:`/`TAF:` with a timestamp, so failures no longer require
    correlating against file mtimes to tell which call produced them.
    Verified live: simulated a forced TAF failure (old rejected params,
    aged cache past TTL) and confirmed the cache file was left untouched,
    `status.json` showed `state: "degraded"`, `taf.state: "error"` with the
    correct `last_ok`/`age_seconds`, and the log line was tagged `TAF:`.
  - Provider-side only — does not touch WXR/SitRep display logic. Adding
    staleness validation on that side (so a stale-but-`"ok"`-looking TAF gets
    caught at render time too) is a separate, later task; nothing in
    `gtex62-sitrep` reads aviation's `taf_raw`/`status.json` yet.
- **Weather provider (`providers/weather/fetch_openweather.sh`) — same
  no-partial-failure-state gap found and fixed proactively.** Found while
  writing `docs/weather-provider-status.md` (new doc, same session — see
  `docs/README.md`'s Provider Reference section): `status.json`'s `"ok"`
  write fired unconditionally once both raw cache files existed on disk,
  checking presence, not freshness — the identical failure shape as the
  aviation TAF incident above, just not yet triggered by a real upstream
  break. Ported the aviation fix directly: `field_status_json()` (identical
  helper) plus `CURRENT_STATE`/`FORECAST_STATE` tracking around the
  current-conditions and forecast fetches. `status.json` gains `current`/
  `forecast` sub-objects (`state`/`last_ok`/`age_seconds`) and a `"degraded"`
  state for a single-field failure, with `note` naming which field and
  since when; the early-exit stub paths (missing profile/disabled/missing
  credentials, and the cold-start total-failure case) are unchanged. Verified
  live against a scratch cache root: both-fields-fresh → `"ok"`; one field
  stale with its fetch forced to fail (bogus API key, real 401) →
  `"degraded"` with the correct `note` and the stale raw file's mtime
  confirmed unchanged; cold-start with no raw files → `"error"`, no
  `current`/`forecast` keys, confirming the early-exit path untouched. See
  [docs/weather-provider-status.md](docs/weather-provider-status.md) §
  Known Quirks / History. Provider-side only, same scope note as the
  aviation fix above — WXR/SitRep display-side staleness validation remains
  a separate follow-up for both domains.
- **MTR provider (`providers/mtr/fetch_mtr.sh`) — RUNNING state never
  clearing after the script exits.** SitRep's WAN panel kept showing "MTR
  (PI5) HH:MM" (still counting) even after `mtr_overnight_log.sh` was
  manually killed on Pi5, and survived a full SitRep restart too. Two bugs
  in the Aug 24 reconfirm mechanism:
  - **Self-match (root cause).** The confirm step's `pgrep -f
    mtr_overnight_log.sh >/dev/null 2>&1` had its redirect embedded inside
    the quoted remote SSH command, which forces sshd's shell to fork a
    child for `pgrep` instead of exec-replacing into it — so the parent
    wrapper shell survived with that same command text as its own
    `/proc/PID/cmdline`, which `pgrep -f` (full-cmdline match) then
    matched. The confirm check unconditionally reported "running"
    regardless of the real process state; it could never have detected a
    dead process, at any cadence. Fixed by moving the redirect to the
    local `ssh` invocation instead of the remote command string, so the
    remote side stays a single bare `pgrep -f ...` and the shell
    exec-replaces cleanly (only `pgrep`'s own self-exclusion applies).
  - **Cadence.** The confirm only ran every `reconfirm_interval_sec`
    (default 1800s/30min) since the last successful check, so even with
    self-match fixed, a manual kill or Pi5 reboot could go unnoticed for
    up to 30 minutes, and a SitRep restart inherited whatever the interval
    gate last decided rather than re-verifying. Removed the interval gate
    — confirm now runs on every poll while `running=true`, bounded to once
    per `cache_ttl_sec` by the existing file-age guard, which also makes
    restart-survival unconditional (the first poll after any restart is
    just an ordinary poll under the same rule). Dropped the now-dead
    `reconfirm_interval_sec` knob from the script and from the live
    `profiles/mtr/pi5.toml`.
  - Confirm/reconfirm still only clears the display on a dead process — it
    never restarts the script itself; that stays gated on the SEVERE
    `gateway-offline` trigger being active, unchanged from the original
    design.
  - Verified live: confirmed the real process was already dead via direct
    `ps` on Pi5, watched `mtr_state.json` self-correct to `running:false`
    on the next poll after deploying the fix, stayed cleared with no
    restart triggered while the trigger was inactive.

## 0.6.0 — 2026-08-28

- **Lyrics-library provider (`providers/media/fetch_lyrics`)** — promotes
  `gtex62-tech-hud`'s `music.lua` lyrics logic (local-check → online-fetch →
  write-through → publish) to a shared core provider. Config is global
  (`site.toml [media.lyrics]`), not per-profile, unlike every other current
  provider. Implements the design doc's Write-Through Safety section:
  create-only writes, per-writer temp files, rename-time re-check, no-replace
  hardlink rename with check-then-rename fallback, empty-payload rejection,
  close-error detection, and orphaned-temp sweep, plus persistent
  cross-invocation fetch/miss throttling. Wired into `gtex62-core-launch` the
  same way as `vpn`/`ap`/`modem`/`alerts` (`core.toml [providers] media`,
  default off in the example template). Verified live against the real
  NAS-backed library and real tracks.
- **`killswitch_mode` added to `vpn.json` (`providers/vpn/fetch_vpn.sh`)** —
  distinguishes PIA's Advanced Kill Switch from the regular VPN Kill Switch,
  which the existing `piavpnFwdrt`-sourced killswitch field can't do since it
  renders identically for both modes while Connected (and `piactl` has no
  killswitch get/set type at all). Read instead from PIA's own
  `/opt/piavpn/etc/settings.json` tri-state string (`off`/`auto`/`on`),
  world-readable — no sudoers rule needed. See
  `docs/network-providers-roadmap.md` § Killswitch Mode Detection — Advanced
  vs. Regular for the full investigation.
- **New SEVERE alert: Advanced Kill Switch blocking traffic
  (`providers/alerts/fetch_alerts.sh`)** — fires "KS BLOCKING TRAFFIC" when
  `vpn.json`'s new `killswitch_mode == "on"` and `connectionstate !=
  "Connected"`, sustained ≥ `advanced_killswitch_duration_sec` (default 10s).
  Same watcher-framework pattern as every other condition (duration-tracked
  `since`/`alerted` `state.json` fields, BREACH/CLEAR logging,
  severity-sorted queue entry); same visible symptom as `gateway-offline`
  but a distinct cause, so it gets its own message rather than blending into
  a Comcast-outage read. Message text measured via real cairo
  `text_extents` against the actual render font and alert-banner column
  width to confirm it fits. Reads `vpn.json` via a new `VPN_PROFILE_ID` arg,
  no new SSH/gate. Live-tested against a real Advanced-mode PIA install: no
  false trigger while Connected, fires at the 10s gate on a real
  disconnect, clears immediately on reconnect.
- Minor housekeeping in this same undocumented window, not independently
  bump-worthy: the pihole example TTL lowered to 60s to match the live
  config change, and doc notes on pfSense-conversion completion.
  (The fast pfSense interface poller that landed alongside the 0.5.0 bump
  is already fully described in the entry below and isn't repeated here.)
- **(2026-08-31) `recent_t3_timeouts` undercount fix
  (`providers/modem/fetch_modem.py`)** — not independently bump-worthy (bugfix,
  no schema change). `recent_t3_timeouts` was observed stuck at `0` across
  three real T3 sync-loss episodes despite genuine events well inside the
  trailing window. Root cause: `compute_recent_t3()` dropped any matching row
  outright when `docsDevEvLastTime` was unparseable (the modem's own "Time
  Not Established" placeholder on a still-updating row) — no fallback, even
  when `docsDevEvFirstTime` was valid. Live cross-check ruled out the
  originally-suspected cause (a `docsDevEvId`/text matching gap for
  `82000200`) — the old text-substring pattern already matched that event's
  real text correctly. Fixed by: (1) `matches_t3()` now matches by DOCSIS
  event ID first (`82000200`, `82000500`, both confirmed live) with a
  `"t3 time-out"` text-substring fallback for undiscovered future variants,
  dropping the old bare `"ucd invalid or channel unusable"` pattern that was
  actually a *different*, non-T3 event (`85000200`) inflating the count; (2)
  `compute_recent_t3()` now falls back to `docsDevEvFirstTime` when
  `docsDevEvLastTime` is unparseable, before excluding the row — safe
  because `FirstTime` <= real `LastTime` always, so it can only recover a
  true positive. Verified against a live modem capture plus synthetic
  regression cases. See `docs/network-providers-roadmap.md` § Modem-Level
  Corroboration Provider, Session Log — Aug 31, 2026.

## 0.5.0 — 2026-08-25

- **Per-VLAN instantaneous traffic rate (`providers/pfsense/fetch_pfsense.sh`)** — closes
  the one open question from `gtex62-osa/design/osa-design-notes.md`'s NET-panel-redesign
  scoping: checked live via SSH whether pfSense tracks per-VLAN sub-interface traffic in
  its own RRD. It does — `/var/db/rrd/{wan,lan,opt1..opt5}-traffic.rrd` exist and are
  live-updating (`opt1`–`opt5` confirmed mapping to `HOME`/`IOT`/`GUEST`/`INFRA`/`CAM` via
  `config.xml`'s `<interfaces>` block) — but per the scoping conclusion this doesn't reopen
  the decision: the instantaneous-diff approach still wins on the recorded tradeoffs (no
  new SSH round-trip, no new gate, no unverified dependency). `status.json`'s
  `interfaces.<VLAN>` objects gain `rate_ibytes_per_sec`/`rate_obytes_per_sec` (bytes, not
  bits — matches the existing `ibytes`/`obytes` naming) and `prev_fetched_at`, computed by
  diffing each cycle's freshly-collected counters against the *previous* `status.json`'s
  values before that file is overwritten — no new SSH call, gate, or cache file. 32-bit-wrap
  guard per direction (`now_bytes >= prev_bytes`, else `null` for that direction only, not a
  garbage negative); both rate fields `null` whenever there's no usable previous sample
  (cold start, or a prior cycle that landed on a degraded/error/disabled stub, which omits
  `interfaces` entirely) — same convention as `wg`/handshake fields elsewhere. Verified
  live: two real poll cycles ~44s apart produced sane, differing rates (hand-checked against
  raw counter deltas); a forced missing-`status.json` cold start produced `null`/`null`/`null`
  for all six VLANs; a forced prior degraded stub (no `interfaces` key) produced the same
  clean null result on the next real cycle; a forged one-direction counter regression
  (simulated wrap) nulled only that direction while the other computed correctly, with
  `prev_fetched_at` still populated. Also folds the already-stale `0.4.0` `gateway.loss_pct`/
  `latency_ms`/`latency_stddev_ms` fields and the `gateway_history.json` domain into
  `docs/pfsense-provider-status.md`'s schema block and Domain Table, which had drifted from
  this changelog. `gtex62-osa` untouched this session — the NET panel build against this
  field is a separate follow-up.
- **`docs/sitrep-relocation-plan.md` archived as superseded** — SitRep was built out as its
  own sibling repo, `gtex62-sitrep`, rather than relocated into `gtex62-core/widgets/` as
  that plan described. Moved to `docs/archive/sitrep-relocation-plan.md` with a superseded
  notice at the top; every cross-reference to it across this changelog and `docs/` updated
  to the new path, and prose asserting something the archival now falsifies (e.g.
  `docs/pfsense-provider-status.md` claiming `lua/suite/pf.lua` doesn't exist yet and the
  relocation is still blocked) corrected in place. Documentation-only, no schema/provider
  change on its own.
- **Fast interface byte-counter poller split out
  (`providers/pfsense/fetch_pfsense_ifaces.sh`)** — new sibling script to
  `fetch_pfsense.sh`, collecting only the 6 VLAN `netstat -I` byte counters
  on an independent ~1s TTL (`ifaces_cache_ttl_sec`) into a new
  `shared/pfsense/{profile}/ifaces.json`, gated independently
  (`runtime/pfsense_ifaces`) so a fast-poll SSH failure can't trip the
  shared `runtime/pfsense` gate that `status.json`'s CPU/MEM/gateway/ARP/
  leases/history depend on, and vice versa. `fetch_pfsense.sh`'s own
  `status.json` interfaces collection is unchanged — still 60s, untouched.
  Rate computation (diff, 32-bit-wrap guard, null-on-cold-start) duplicated
  from `fetch_pfsense.sh` into the new script, diffed against
  `ifaces.json`'s own previous sample. Investigated how
  `gtex62-tech-hud`'s `pf_widget.lua` sustains its own 1s interface poll
  before choosing an approach: no ControlMaster/multiplexing anywhere in
  its scripts or `~/.ssh/config` — a fresh SSH connection every poll.
  Live-measured against the real box: 5 fresh handshakes averaged ~0.12s
  each (vs ~0.01–0.02s with ControlMaster tested the same way); the full
  new script's end-to-end cycle averaged ~0.38s over 5 runs — both
  comfortably inside the 1s budget, so the simpler tech-hud-matching
  approach was kept over adding a persistent control socket. Wired into
  `bin/gtex62-core-launch` and `core.toml` (`[providers.pfsense] ifaces`)
  the same shape as the other pfSense-family flags. Verified live:
  cold-start nulls, a ~2s-later run's rates matching the raw counter delta
  by hand, same-second re-run TTL skip, and gate independence in both
  directions (forced trip on the new gate left `runtime/pfsense`
  untouched and `fetch_pfsense.sh` still returned `state: "ok"`).
  Reviewed before commit; two fixes applied: `fetched_at` changed from
  `int(time.time())` to a float in this script only (cold-start guard's
  `isinstance()` widened to `(int, float)` to match) — at 60s cadence
  integer-second rounding is noise, but at ~1s cadence it could round a
  real ~1.05s gap to a 1s or 2s `delta_t`, up to a ~2x rate error;
  `fetch_pfsense.sh`'s own int copy is deliberately left unchanged, not
  re-synced. And `bin/gtex62-core-launch`'s `refresh_loop` gained a
  name-keyed 0.5s minimum inter-cycle sleep for `pfsense-ifaces-*`
  (its generic 0.05s floor otherwise risked back-to-back SSH attempts
  during a slow-but-succeeding 2-4s stretch) — every other provider's
  0.05s floor is unchanged. `gtex62-osa`'s `M.vlan_bidir_rows()` now reads
  `ifaces.json` instead of `status.json` (that repo's own change, tracked
  independently) — without it the fast poller would have shipped unused.
  See `docs/pfsense-provider-status.md`'s Aug 25, 2026 "Review pass"
  entry for full detail.

## 0.4.0 — 2026-08-24

- **Modem `connectivity_state`/`boot_state` (`providers/modem/fetch_modem.py`)**
  — parses two more rows out of the CM1000's `startup_procedure_table`
  (already-scraped alongside the upstream/downstream channel tables),
  matched by row label (case-insensitive), not position/count — the table
  carries other rows (Acquire Downstream Channel, Configuration File,
  Security, IP Provisioning Mode) that aren't part of this schema and are
  deliberately ignored rather than misread. Both new fields land in
  `status.json` as `{status, comment}` objects, additive alongside the
  existing channel/`recent_t3_timeouts` fields. Verified live against the
  real modem: a fresh run succeeds (`state: "ok"`, no note), both fields
  populate (`status: "OK"`, `comment: "Operational"` for each).
- **Real VPN tunnel latency (`providers/vpn/fetch_vpn.sh`)** — new
  `tunnel_latency_ms` field in `vpn.json`, sourced from a single ICMP echo
  (`ping -I <iface> -c1 -W1 1.1.1.1`) sent through the tunnel interface
  itself, sampled once per the existing 10s `cache_ttl_sec` cycle alongside
  the rest of the payload. No pre-computed source exists for this: `piactl`
  has no latency/ping subcommand, and PIA's own per-region `LatencyTracker`
  is internal daemon RPC state used for its GUI region picker only, not
  reachable via `piactl` or a readable file (confirmed live). Pings a
  public target, not the VPN endpoint IP — confirmed live that PIA excludes
  the endpoint's own IP from the tunnel's routes, so pinging it via `-I`
  would silently take the same physical path as an untunneled ping and just
  re-measure the WAN link instead of the tunnel. `1.1.1.1` matches the
  standing ping targets already used elsewhere in this codebase
  (`fetch_net.sh`, `fetch_connectivity.sh`); no sudo needed (`ping` carries
  `cap_net_raw=ep`). Degrades to `null` with a note on failure, same
  pattern as the existing `wg show` dump block; reuses the profile's
  already-resolved `$IFACE`, no second hardcoded interface name
  introduced. Verified live: a normal sample (~22-24ms across several
  runs), a fake-interface probe, and a real `piactl` disconnect/reconnect
  cycle (confirming `wgpia0` is fully torn down on disconnect, not left
  idle) — all three degrade/recover cleanly.
- **Live dpinger loss%/latency + RRD gateway-loss history
  (`providers/pfsense/fetch_pfsense.sh`)** — two net-new, additive outputs
  piggybacked on the existing pfSense SSH session (same pattern as the
  ARP/DHCP-lease piggyback already there), per this session's live
  investigation of what's actually available on the box for real WAN
  loss%/latency data. (1) Live loss/latency for the GATEWAY panel's
  real-time bar: globs `/var/run/dpinger_WAN_DHCP~*.sock` (survives the
  bound WAN IP changing on DHCP renewal — the literal `~` after
  `WAN_DHCP` can't match `WAN_DHCP6`'s socket, so no separate v6 exclusion
  is needed) and reads dpinger's own rolling 60s average off the socket
  (~2-3ms, confirmed live). Adds `gateway.loss_pct`/`gateway.latency_ms`/
  `gateway.latency_stddev_ms` to `status.json`, additive alongside the
  existing `gateway.online`/`ip` — neither touched nor renamed. (2)
  Duration-window history for the alert banner's future percentage-based
  gateway condition: `rrdtool fetch` against pfSense's own
  `WAN_DHCP-quality.rrd` (already written for its Status > Monitoring
  graphs, not new tooling) at 1-min resolution, default 1200s/20min window
  — margin over the design notes' aspirational "≥25% for >15min" condition
  without hardcoding that 15min figure into collection. Own TTL-gated
  piggyback (default 60s, matching the RRD's native step) writes a
  separate `gateway_history.json`, kept apart from `status.json` since
  it's a window of samples, not a point value. IPv4 (`WAN_DHCP`) only,
  matching the single-WAN-link framing of the design notes' gateway
  condition; `WAN_DHCP6` can be added the same way later if ever needed.
  Both tested live against the real box. Verified no existing consumer
  breaks: no SitRep Lua reads `status.json`'s `gateway{}` object yet (only
  a static placeholder in `pf.lua`'s GATEWAY meter, untouched), and
  `fetch_alerts.sh`'s SEVERE gateway-offline trigger reads only
  `gateway.online`, unaffected — SitRep-side Lua and alert-banner logic
  are untouched, collection only.
- **WAN gateway reachability check now pings public resolvers, not the WAN
  gateway IP (`providers/pfsense/fetch_pfsense.sh`)** — `status.json`'s
  `gateway.online` check was pinging the ISP-side WAN gateway IP directly.
  On this Comcast link that address never answers ICMP as standing ISP
  policy (confirmed: 100% loss across repeated manual pings while actual
  internet access was fully healthy), making it a false-positive-prone
  target regardless of real link health. Now pings `8.8.8.8`/`1.1.1.1`
  instead, same defaults already used by
  `providers/connectivity/fetch_connectivity.sh`, with a fallback target
  so one dropped packet doesn't read as an outage. The WAN gateway IP is
  kept only for the informational `status.json` `ip` field, not as the
  reachability target.
- **Remaining six providers wired into `gtex62-core-launch`** — closes the
  "never wired into the launcher" gap flagged in
  [docs/pfsense-provider-status.md § Provider Enable/Disable](docs/pfsense-provider-status.md#provider-enabledisable):
  `vpn`, `ap`, `modem`, `router`, `pihole`, `pfblockerng` now each get their
  own gated `initial_refresh`/`refresh_loop` call, same shape as the
  `providers.pfsense.status` wiring already in place. Each script itself was
  not touched — this session only added the launcher's call sites (profile
  resolution, cache-TTL read matching each script's own `cache_ttl_sec`
  convention, suite-scoped PID/stamp files, `core.toml`-gated enable check).
  `router`/`pihole`/`pfblockerng` reuse the existing `PFSENSE_PROFILE`/
  `PFSENSE_PROFILE_TOML` vars rather than adding new ones, since those three
  scripts already read `profiles/pfsense/{profile}.toml` same as `status`.
  `vpn`/`ap`/`modem` get their own profile vars (`local`/`main_router`/
  `local`, matching `suites/sitrep.toml [profiles]`). TTL defaults mirror
  each script's own fallback exactly: `router` 60s, `pihole`/`pfblockerng`/
  `modem` 300s, `vpn` 10s, `ap` 120s (with the same profile→`site.toml`
  fallback `fetch_ap.sh` itself uses). `core.toml`'s `[providers]`/
  `[providers.pfsense]` comments updated to drop the now-stale
  "schema-only"/"not yet wired" language for these six flags; `alerts`
  remains schema-only (out of scope — no launcher call site to gate yet).
  The six scripts' own build/verification is not re-litigated here — see
  their original dated entries below (VPN, modem, router, pfBlockerNG,
  Pi-hole, AP) and
  [docs/ap-provider-status.md](docs/ap-provider-status.md) for AP. Verified
  live: restarted the running SitRep launcher, confirmed all six now-wired
  cache files (`vpn.json`, `ap_status.json`/`ap_clients.json`, `status.json`
  under `shared/modem/`, `router.json`, `pihole.json`, `pfblockerng.json`)
  populate with `state: "ok"` on first fetch, then watched `generated_at`
  advance across multiple real cycles at each provider's configured
  interval (10s/60s/120s/300s) without disturbing the already-running
  `pfsense.status` domain or any other suite provider.
- **`alerts` wired into `gtex62-core-launch`** — closes the gap flagged in
  `gtex62-sitrep`'s "Wire header alert-banner column to real banner.json
  data" commit (`banner.json` only advanced on a manual `fetch_alerts.sh`
  run; SitRep's header would drift to `STALE` a couple minutes after). Same
  shape as the six above: its own `ALERTS_PROFILE` (`suites/sitrep.toml`'s
  `profiles.alerts`, default `main_router`, already declared from the prior
  SitRep-side session), a `profiles/alerts/{profile}.toml` `cache_ttl_sec`
  lookup, suite-scoped stamp/PID files, `core.toml`-gated
  `initial_refresh`/`refresh_loop` calls. Two things this domain doesn't
  share with the other six: no `profiles/alerts/*.toml` ships (the lookup
  is real, not skipped, so one just works if added later — but today it
  always falls through to the 60s default), and `fetch_alerts.sh` has no
  `cache_ttl_sec` concept of its own to mirror (it recomputes from scratch
  every invocation — "safe to re-run on any cadence" per its own header
  comment) — 60s was chosen to match the fallback already used on the
  SitRep display side (`pf.lua`'s `header_alert_lines()`, prior session),
  so the two stay in step rather than diverging. `core.toml`'s
  `[providers]` comment (both the tracked `examples/runtime/core.toml.example`
  and the live runtime copy) and `docs/pfsense-provider-status.md` updated
  to drop the "schema-only" language for this flag. `fetch_alerts.sh`
  itself was not touched. Verified: the real `run_locked`/`refresh_loop`
  functions (extracted verbatim from the edited launcher) run against an
  isolated scratch cache tree — `banner.json`'s `generated_at` advanced on
  every cycle at the configured interval, matching the write-stamp exactly
  each time. Not restarted against the live desktop launcher this session
  (that would have killed the running conky window) — the extracted-function
  test exercises the identical `refresh_loop` → `run_locked` →
  `fetch_alerts.sh` → `banner.json` path, just against a throwaway cache
  root instead of the live one.
- **PID-file scoping fix — `NET_LOOP_PID_FILE`/`ORB_LOOP_PID_FILE`
  (`bin/gtex62-core-launch`)** — every other domain's refresh-loop PID file
  is suite-scoped (`${SUITE_ID}-<domain>-refresh.pid`); `net` and `orb` were
  the only two named by profile instead (`net-${NET_PROFILE}-refresh.pid`,
  `orb-${ORB_PROFILE}-refresh.pid`), so two suites sharing a profile id
  (e.g. OSA and SitRep both defaulting to `net=local`/`orb=home`) shared the
  same PID file. Effect: launching the second suite silently killed and
  re-adopted the first suite's already-running net/orb loop via
  `cleanup_pidfile()` at startup, and closing whichever suite currently
  "owned" the file then killed that shared loop on its `EXIT` trap —
  staling out the other suite's net/orb widgets until something relaunched
  to re-adopt it. Fixed by folding `${SUITE_ID}` into both filenames
  (`${SUITE_ID}-net-refresh.pid`, `${SUITE_ID}-orb-refresh.pid`), matching
  every other domain's pattern exactly. The profile-scoped `name` passed
  into `refresh_loop`/`run_locked` (lock dir + stamp file) is unchanged —
  net/orb keep the same cross-suite cache-dedup behavior `pfsense` already
  has when two suites reference the same profile id. Verified live: with
  OSA already running, launched SitRep alongside it — SitRep got its own
  `sitrep-net-refresh.pid`/`sitrep-orb-refresh.pid`, OSA's
  `net-local-refresh.pid`/`orb-home-refresh.pid` and their live loop PIDs
  were untouched throughout, and quitting SitRep left OSA's net/orb loop
  running unaffected.
- **Alert banner watcher (`providers/alerts/fetch_alerts.sh`)** — new
  cross-cutting provider, no SSH/gate of its own: reads `status.json`,
  `pihole.json`, `ap_status.json`, `ap_clients.json` (all
  `shared/pfsense/{profile}/`), applies threshold/duration logic from
  `core.toml`'s new `[alerts]` section, writes a severity-sorted,
  parent/child-grouped queue to `shared/alerts/{profile}/banner.json` plus a
  transition-only text log at `shared/alerts/{profile}/alert_log.txt`. Five
  conditions: gateway offline (SEVERE, duration-gated — a boolean-duration
  proxy for the not-yet-built `network-health` provider's real loss-%),
  Pi-hole inactive (CAUTION, duration-gated), AP MAC/IP mismatch (CAUTION,
  instant, reuses `ap_clients.json`'s `mismatch_total`), unidentified IP
  (CAUTION, instant, summed from `unknown[]`), AP offline (SEVERE, instant,
  per AP). `providers.alerts` added to `[providers]` as schema-only (matches
  `vpn`/`ap`/`modem` — not wired into `gtex62-core-launch`). See
  [docs/sitrep-architecture.md § Alert Banner Watcher](docs/sitrep-architecture.md#alert-banner-watcher)
  for full schema and verification.
- **devices.toml device inventory** — new MAC-keyed device inventory at
  `~/.config/gtex62-core/devices.toml` (co-located with `core.toml`, outside
  both repos same as it). Covers all 5 VLANs (51 devices: 6 User, 25 IoT, 1
  Guest, 9 Infra, 10 Cameras). MAC/IP/VLAN/name/hostname sourced from the
  network design PDF, `display_name` from the legacy `ap_ipmap.csv`. Two
  known-offline WLEDs have no MAC — keyed `"ip:<addr>"` instead, with an
  explicit `mac = ""`. Validated against live `arp.json`/`leases.json`: 38
  of 49 MAC-bearing devices confirmed present with matching IP, 0
  mismatches; 11 documented devices not currently in ARP (flagged
  idle/aged-out, not confirmed offline). See
  [docs/pfsense-provider-status.md](docs/pfsense-provider-status.md) §
  Device Inventory.
- **devices.toml wired into fetch_ap.sh** — `fetch_ap.sh`'s AP-client join
  now keys on MAC against `devices.toml` (all 5 VLANs) instead of IP
  against the core-owned `ap_ipmap.csv` copy, which is now retired but left
  untouched on disk. The Python CSV `load_ipmap()` was replaced with
  `load_devicemap()` (stdlib `tomllib`), joined on `mac.lower()`.
  `ap_clients.json`'s schema and the `0.0.0.0`/`172.29.*` IP pre-filter are
  unchanged — only the lookup key changed. Live cross-check: pre- and
  post-change scripts run back-to-back against the real APs matched
  byte-for-byte on every known client's mac/ip/name across all 3 APs.
- **Bootstrap architecture fix** — `gtex62-core-bootstrap-runtime`
  previously installed `examples/runtime/suites/osa.toml.example`
  unconditionally, even for a core-only run with no suite dir present —
  silently writing an `enabled = true` `suites/osa.toml` pointing at a
  nonexistent path. The `suites/*` template install now skips when
  `SUITE_DIR` is empty or not a real directory. New
  `scripts/bootstrap-runtime-root.sh` — the canonical, directly-runnable
  core-only entrypoint (thin exec into `bin/gtex62-core-bootstrap-runtime`);
  only safe to add once the skip fix landed, since without it a bare
  core-only run would still fabricate the OSA suite entry. Confirmed
  `install_template()`'s existing skip-if-exists logic was already
  safe/idempotent — installing core-only then adding a suite later doesn't
  clobber anything already on disk.
- **README: core-only bootstrap path documented** — the "Bootstrap and
  Launch" section now documents `scripts/bootstrap-runtime-root.sh`
  alongside the existing suite-delegated bootstrap path; previously only
  the latter was documented.
- **devices.toml.example bootstrap template** — the real `devices.toml` is
  excluded from the repo and the template system (same convention as
  `core.toml`/`site.toml`), which meant a fresh clone + bootstrap produced
  no `devices.toml` at all, silently breaking AP client naming and MSMTCH
  detection for anyone not already running this exact setup. New
  `examples/runtime/devices.toml.example` matches the real schema: five
  `[vlan.*]` sections (user/iot/guest/infra/cameras), MAC-keyed devices with
  hostname/name/display_name/ip/mac fields, and the `ip:`-prefixed key
  pattern for no-MAC placeholder entries — populated with sanitized/fake
  placeholder data only. Picked up automatically by `install_template()`'s
  existing skip-if-exists logic. Verified: fresh bootstrap generates a
  `devices.toml` that parses cleanly (5 vlans, 8 placeholder devices);
  bootstrap against a directory with an existing `devices.toml` leaves it
  byte-for-byte unchanged.
- **MSMTCH — AP client MAC/IP mismatch detection** — `fetch_ap.sh` now
  flags AP clients whose MAC is known in `devices.toml` but whose live IP
  doesn't match the documented one. `load_devicemap()` was extended (not
  duplicated) to also return each device's documented IP. `ap_clients.json`
  gains a per-AP `mismatches[]` array (mirrors the existing `unknown[]`
  pattern, holding `{mac, ip, documented_ip, name}`) plus a network-wide
  `mismatch_total`. The two `ip:`-keyed no-MAC placeholder entries are
  skipped, same as the existing join. Verified live against all 3 APs:
  `mismatch_total` is 0 everywhere (current known-good state); confirmed
  the count increments correctly via a simulated mismatch against a
  scratch copy of `devices.toml` (real file untouched throughout). See
  [docs/ap-provider-status.md](docs/ap-provider-status.md) § MSMTCH.

## 0.3.0 — 2026-08-19

- **Provider enable/disable schema** — `[providers]` / `[providers.pfsense]`
  added to `core.toml` (and `examples/runtime/core.toml.example`): top-level
  `vpn`/`ap`/`modem` flags, nested `status`/`router`/`pihole`/`pfblockerng`
  flags for the pfSense sub-domains. All default `false`; a missing
  `core.toml` behaves identically to all-false. Portability feature — most
  users of this widget won't own all four device classes, and even within
  pfSense, Pi-hole/pfBlockerNG are optional packages some won't have.
  Only `providers.pfsense.status` is actually wired up yet: `bin/gtex62-core-
  launch` now reads it and skips both the `initial_refresh` and
  `refresh_loop` calls for `fetch_pfsense.sh` entirely when `false` — not
  fetched-and-discarded, not invoked at all. `fetch_pfsense.sh` itself is
  unchanged; the gate lives solely at the launcher's call site. The other
  six flags (`vpn`/`ap`/`modem`/`router`/`pihole`/`pfblockerng`) are schema-
  only for now — `fetch_router.sh`, `fetch_pfblockerng.sh`, `fetch_pihole.sh`,
  `fetch_vpn.sh`, `fetch_modem.sh`, and `fetch_ap.sh` are built and verified
  (see their own sessions above) but were never wired into
  `gtex62-core-launch` in the first place, so there's nothing yet for those
  flags to gate — a separate task. See
  [docs/pfsense-provider-status.md](docs/pfsense-provider-status.md) §
  Provider Enable/Disable for detail and
  [docs/archive/sitrep-relocation-plan.md](docs/archive/sitrep-relocation-plan.md) § Provider
  Enable/Disable for the SitRep-side display-state design (four states —
  Disabled/Unconfigured/degraded-states/Healthy — not yet implementable in
  code since `lua/suite/pf.lua` doesn't exist and the relocation is still
  blocked on ARP/DHCP collection).
- **Parser note found during verification:** the shared `parse_toml_section_
  value` awk helper (used by `gtex62-core-launch` and others) does not strip
  trailing `#` comments — `key = false # comment` parses as
  `"false       # comment"`, not a clean `false`. Not a problem for anything
  wired up today (only the comment-free `status` key is read), but worth
  knowing before wiring the `pihole` flag later: the comment noting Pi-hole's
  Pi5 hosting was placed on its own line above `pihole = false` in both
  `core.toml` files specifically to avoid this, rather than trailing the
  line as first drafted.
- **ARP + DHCP lease collection** — `arp.json`/`leases.json` added to
  `providers/pfsense/fetch_pfsense.sh`, piggybacked on its existing SSH
  session and gate (no new session, no new gate) but written on their own
  independent, slower cadence via a new `arp_cache_ttl_sec` TTL (default
  180s) checked before the SSH call — the ARP+DHCP awk commands are only
  appended to the remote command, and the two files only rewritten, when
  due, so an off-cycle round never clobbers still-valid cached entries with
  an empty stub. Raw data only — no `devices.toml` join/classification yet,
  deliberately held for its own session. Found and fixed a real bug during
  live cross-check: pfSense reports unresolved ARP neighbors as
  `? (ip) at (incomplete) on iface expired [ethernet]`, which the original
  `/\(/` filter let through as a garbage row (mac field became the
  interface name); fixed with `$3=="at" && $4!="(incomplete)"`. Verified
  live: 46 clean ARP entries and 18 lease entries, both exact matches
  against raw SSH output; confirmed the three domains already sharing this
  session (`status.json`, `router.json`, `pfblockerng.json`) unaffected.
  See [docs/pfsense-provider-status.md](docs/pfsense-provider-status.md) §
  arp.json / § leases.json.

## 0.2.0 — 2026-08-19

New provider domains: VPN and modem. Minor bump — new functionality, no
breaking changes to existing providers or schemas.

- **VPN provider** — `providers/vpn/fetch_vpn.sh` → `shared/vpn/{profile}/vpn.json`.
  PIA WireGuard, local-only (no SSH target, no gate — `piactl`/`wg` polled
  directly on-host). Fields split by actual source: `piactl` for
  `connectionstate`/`region`/`protocol`/`vpnip`; `wg show <iface> dump` for
  `interface`/handshake/`transfer` (requires a narrowly-scoped passwordless
  sudoers rule, `/etc/sudoers.d/gtex62-core-vpn`, exact-string-matched to one
  command); PIA's policy routing table (`ip route show table piavpnFwdrt`)
  for `killswitch`, independent of both — `piactl get killswitch`/`publicip`
  were tested and confirmed **not supported** despite third-party docs
  claiming otherwise. `killswitch` is only re-derived while `Connected` and
  held at its last-known value otherwise, since a voluntary disconnect
  clears the routing table by design (making an empty table indistinguishable
  from "killswitch off" by inspection alone) — verified live across all four
  states, including both forced-drop scenarios (killswitch on and off).
  `health` (`HEALTHY`/`STALE`/`DEAD`) classified from handshake age against
  the confirmed 25s keepalive interval (60s/180s thresholds, hardcoded and
  verified — not yet scaled by `keepalive_interval_seconds` pending a
  reason to).
- **Modem provider** — `providers/modem/fetch_modem.py` + thin
  `fetch_modem.sh` wrapper → `shared/modem/{profile}/status.json`. First
  HTTP-auth transport in the engine (Netgear CM1000 admin UI, scraped
  through pfSense's NAT-to-VIP path to `192.168.100.1` — not SSH, not a
  local CLI). Schema: `modem_ip`, `upstream_channels[]`,
  `downstream_ofdm_channels[]`, `recent_t3_timeouts`,
  `event_log_window_minutes`. `recent_t3_timeouts` sums `docsDevEvCounts`
  across matching event rows, not a row count — the modem de-duplicates
  repeated identical events into one row with a repeat counter, so counting
  rows undercounts by roughly 10x. No health classification field yet — a
  one-day reference read isn't a long enough baseline to trust SNR/power/
  uncorrectable thresholds against. Credentials live in
  `[credentials].password` in the profile TOML, same place every other
  provider's credentials already live (outside both git repos); the
  committed template ships `password = "CHANGE_ME"` so a fresh bootstrap
  fails loudly instead of silently never authenticating. Live cross-check
  against the real modem caught and fixed two bugs the docs alone couldn't
  surface: `DocsisStatus.asp`'s `#Current_systemtime` field is dead
  placeholder JS (never wired to live data on this firmware), and real
  event timestamps read `"YYYY-MM-DD, HH:MM:SS"` — comma-separated, not any
  of the originally-guessed formats. Does not touch `pf-ssh-gate.sh` or its
  state at all (different transport, different device); whether it should
  is an open question, not resolved this round.

## 0.1.0 — 2026-04-25 through 2026-08-19

Initial engine baseline through the pfSense-family and AP provider domains.

- **pfSense base domain** (2026-05-12) — `providers/pfsense/fetch_pfsense.sh`
  → `shared/pfsense/{profile}/status.json`. VLAN interface counters, CPU%,
  MEM%, and gateway reachability via a single batched SSH session.
  `pf-ssh-gate.sh` circuit breaker shipped alongside it — portable
  (state dir from env vars, no `conky-env.sh` dependency), 5-tier backoff
  (3s → 10s → 30s → 120s → 600s), `GATE_STATE_DIR` override so other
  domains can run independent gates against the same script.
- **Router/system domain** (2026-08-18) — `fetch_router.sh` → `router.json`
  (named to avoid colliding with `providers/system/`'s own `current.json`
  for the *host* machine). Uptime, load, pfSense version, hw model, BIOS.
  Found and fixed a real bug while porting the legacy reference script: its
  boot-time regex greedily matched `usec` instead of `sec` in
  `sysctl -n kern.boottime`, producing ~56 years of garbage uptime. Live
  cross-check matched exactly on every other field.
- **pfBlockerNG domain** (2026-08-18) — `fetch_pfblockerng.sh` →
  `pfblockerng.json`. IP block total, DNSBL hits/pct, resolver query total.
  Gated independently (`runtime/pfblockerng`) despite sharing the `pf` host
  with the base domain — heavier/slower queries must not trip the breaker
  for the faster poll. Live cross-check: exact match, no drift.
- **Pi-hole domain** (2026-08-18) — `fetch_pihole.sh` → `pihole.json`.
  Active state, load, query/blocked totals, distinct domains blocked.
  Separate SSH target (`pi5`, not `pf`) and separate gate
  (`runtime/pihole`) — `pf-ssh-gate.sh` gained its `GATE_STATE_DIR`
  override specifically to support this, backward compatible. Live
  cross-check matched exactly except expected load-average sampling drift.
- **AP provider** (2026-08-19) — `providers/ap/fetch_ap.sh` →
  `ap_status.json` / `ap_clients.json`. Zyxel WBE530 fleet; password auth
  via `sshpass` (permanent hardware constraint — no key-based SSH on this
  hardware), own gate (`runtime/ap`). Collapsed the legacy 3-sessions-per-AP
  poll to one session per AP. Live cross-check against both legacy scripts:
  model/CPU%/client-count and all known-client names matched exactly across
  all 3 APs, including a raw-vs-filtered client-count discrepancy that
  reproduced identically on old and new code (preserved as-is, not a
  porting bug).
