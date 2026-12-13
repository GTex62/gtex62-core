# ENV Provider Status

Current implementation state of the two core provider domains behind the ENV panel —
`air` (AQI + pollution) and `solar` (UV + radiation): script locations, output schemas,
configuration, refresh model, and known quirks. Written to close a documentation gap —
`docs/atmos_meters.md` in the OSA suite repo covers panel *layout* (meter geometry, color
bands, theme knobs) but predates and does not track the underlying core cache, and no
core doc existed for either domain. Follows the same `-provider-status.md` structure used
by [Weather Provider Status](weather-provider-status.md) and
[Aviation Provider Status](aviation-provider-status.md), covering both domains in one
doc because they are consumed together as a single suite panel (see Suite Consumption).

Companion docs: [Architecture](architecture.md) (provider pattern, cache layout — its TTL
table's `air`/`solar` rows are corrected by this doc, see Known Quirks), [AirGradient
Provider Design](airgradient-provider-design.md) (the optional indoor view, a third ENV
input: a separate `airgradient` domain, implemented in `providers/airgradient/`, which alternates with the
POLLUTION table; the ENV panel's value column and trend columns are described there and in `gtex62-osa/docs/atmos_meters.md`).

---

## Scope: What "ENV Panel" Means

OSA's ENV panel (module `lua/suite/env.lua`, box title "ATMOS") merges three inputs:

| Input | Core provider? | Domain |
| --- | --- | --- |
| Outdoor air quality (AQI, PM2.5, O3, PM10, NO2, SO2, CO, NH3) | Yes | `air` |
| UV index + solar radiation | Yes | `solar` |
| Pollen (tree/grass/weed/mold) | **No** | static CSV in `gtex62-shared-assets`, day-of-year lookup, no fetch/provider involved |

This doc covers `air` and `solar` only. Pollen has no TTL, no cache staleness, and no
`status.json` — OSA's `env.lua` (`read_pollen()`), and the ENV suite's in its expanded mode, read
`<shared-assets>/data/pollen/pollen_mem_v2.csv` directly by day-of-year and report
`"POLLEN CSV MISSING"` if the file isn't found. If pollen ever needs live data, it would
be a new core provider domain, not part of `air`/`solar`.

---

## `air` Provider

### `providers/air/fetch_air.sh` ✓ COMPLETE

```text
providers/air/fetch_air.sh <profile>
```

Profile default: `home`

Merges two upstream sources into one cache:

- **OpenWeather** Air Pollution API (`/data/2.5/air_pollution`) — baseline. Always
  fetched when `[openweather] enabled = true`. Provides AQI (1–5 category) and raw
  pollutant components in µg/m³ directly.
- **AirNow** — optional overlay when `[airnow] enabled = true` *and* an API key is
  configured. Two separate endpoints, fetched independently:
  - `aq/data` (`AIRNOW_DATA_URL`) — per-pollutant raw concentrations in a bounding box
    around the profile's lat/lon (`distance_miles`), converted to µg/m³.
  - `aq/observation/current/ziplatlong` (`AIRNOW_OBS_URL`) — AirNow's own computed AQI for the
    reporting area, **one row per pollutant** (PM2.5, OZONE, ...) for the newest hour. The overall
    AQI is the highest of those sub-indices, and that is what `airnow.aqi` carries.

Selection logic (`selected` object in `current.json`): OpenWeather components are the
base; any AirNow `aq/data` value present for a pollutant (after the `window_hours` /
`airnow_max_age` filters, from the nearest monitor reporting that pollutant) overlays it. AQI is chosen independently in the *suite* layer
(`env.lua`), not by this script — see Suite Consumption.

#### Cache Location

```text
~/.cache/gtex62-core/shared/air/<profile>/current.json
~/.cache/gtex62-core/shared/air/<profile>/status.json
~/.cache/gtex62-core/shared/air/<profile>/raw_openweather.json
~/.cache/gtex62-core/shared/air/<profile>/raw_airnow_data.json
~/.cache/gtex62-core/shared/air/<profile>/raw_airnow_observation.json
~/.cache/gtex62-core/shared/air/<profile>/fetch.log
```

The three `raw_*.json` files are per-source freshness-gated snapshots (see Refresh
Model) — `current.json` is derived from whichever raw files exist on each run, not
re-fetched every time.

#### Profile

```text
~/.config/gtex62-core/profiles/air/<profile>.toml
```

```toml
profile_id = "home"
baseline_provider = "openweather"
overlay_provider = "airnow"
enabled = true

[location]
# lat / lon / timezone — defaults come from site.toml [location.home]

[cache]
ttl_sec = 900

[openweather]
enabled = true
# api_key — defaults come from site.toml [credentials].openweather_api_key

[airnow]
enabled = true
# api_key — defaults come from site.toml [credentials].airnow_api_key
distance_miles = 25
window_hours = 6
owm_tolerance_sec = 3600
max_age_sec = 7200
```

`baseline_provider` / `overlay_provider` are recorded but not currently branched on by
the script — OpenWeather is always the base and AirNow is always the overlay regardless
of these values. `max_age_sec` (AirNow per-pollutant staleness ceiling) defaults to `3600`
when the key is absent; the shipped example sets `7200` (profiles installed before that carry no
key and keep 3600 until it is added). AirNow data is hourly, stamped at the top of the hour and
published some time after, so a reading is routinely 1 to 2 hours old by the time it is usable;
a 3600 ceiling is borderline even when everything works. `owm_tolerance_sec` is parsed and passed
to the `jq` program but not used by it, so it currently has no effect. It is a leftover from the
per-suite scripts this provider replaced (`gtex62-lcars` and `gtex62-tri-hud`
`scripts/owm_air_fetch.sh`, and `gtex62-osa/docs/atmos_meters.md`, which still describes it): there,
AirNow replaced OpenWeather for a pollutant only if its timestamp was no more than
`AIRNOW_OWM_TOLERANCE` seconds older than the OpenWeather snapshot, with `AIRNOW_MAX_AGE` as the hard
ceiling. The check was not carried into this provider (present since the initial commit). Because
the OpenWeather snapshot is always about "now", restoring it would be a second age limit; at 3600 it
would cancel the 7200 `max_age_sec`.

AirNow marks a raw concentration that is not yet available as `-999` (typically the newest one
to two hours of `aq/data` rows, while the validated `Value` field is already populated). The
script treats a negative or non-numeric `RawConcentration` as missing and uses `Value` instead.
Before that fix (core, 2026-10-07) the `-999` was taken as the reading, rejected as negative, and
the freshest hour was dropped, leaving only older readings that usually failed `max_age_sec`.

Suite TOML binding:

```toml
[profiles]
air = "home"
```

#### `current.json`

```json
{
  "profile": "home",
  "generated_at": "2026-09-09T15:26:39Z",
  "provider_updated_at": "2026-09-09T14:00:00Z",
  "location": { "lat": 40.0, "lon": -90.0, "timezone": "America/Chicago" },
  "openweather": {
    "enabled": true,
    "valid": true,
    "observed_ts": 1788967599,
    "observed_at": "2026-09-09T15:26:39Z",
    "aqi": 1,
    "components": { "co": 153.14, "no": 0.59, "no2": 2.25, "o3": 51.99, "so2": 0.5, "pm2_5": 5.86, "pm10": 6.53, "nh3": 0.44 }
  },
  "airnow": {
    "enabled": true,
    "valid": true,
    "observed_ts": null,
    "observed_at": "",
    "latest_ts": 1788962400,
    "latest_at": "2026-09-09T14:00:00Z",
    "aqi": 32,
    "aqi_ts": 1788962400,
    "aqi_at": "2026-09-09T14:00:00Z",
    "values": {},
    "timestamps": {}
  },
  "selected": { "co": 153.14, "no": 0.59, "no2": 2.25, "o3": 51.99, "so2": 0.5, "pm2_5": 5.86, "pm10": 6.53, "nh3": 0.44 }
}
```

The sample above is a real capture (2026-09-09) showing a common divergence: `airnow.aqi` is
present (from `aq/observation`) while `airnow.values`/`timestamps` are empty — so `selected`
falls back entirely to OpenWeather even though AirNow AQI is being shown elsewhere. Don't assume
a non-null `airnow.aqi` implies any AirNow-sourced pollutant concentration is in `selected`.

Empty `values` has two causes: `aq/data` returned no usable rows, or every usable row failed the
`max_age_sec` ceiling. The second was the usual one until 2026-10-07, because of the `-999`
raw-concentration handling described above; that capture (`latest_at` 86 minutes before
`generated_at`, empty `values`) is consistent with it, though the raw file was not kept. On
2026-10-07 a saved raw file holding PM2.5 from three stations produced an empty overlay under the
old filter and `pm2_5 = 9.7` under the fixed one.

| Key | Description |
| --- | --- |
| `provider_updated_at` | Newest of AirNow AQI ts, AirNow observed ts, AirNow data ts, or OpenWeather observed ts |
| `openweather.aqi` | OpenWeather's own 1–5 AQI category (not AirNow's 0–500 scale) |
| `airnow.aqi` | AirNow AQI (0–500 scale): the highest sub-index among the newest `aq/observation` rows (the overall AQI), independent of `airnow.values`. `-999` rows are ignored. `aqi_ts` is that observation hour |
| `airnow.values` / `airnow.timestamps` | Per-pollutant AirNow concentrations (µg/m³) and their source timestamps, from `aq/data`, filtered to freshest-per-pollutant within `airnow_max_age` |
| `selected` | OpenWeather components overlaid with any available `airnow.values` — the pollutant set the ENV panel actually renders |

#### Unit Conversion

AirNow `aq/data` can report ppb/ppm for some gases; the script converts to µg/m³ before
overlay:

```text
O3  1 ppb  ≈ 1.96  µg/m³
NO2 1 ppb  ≈ 1.88  µg/m³
SO2 1 ppb  ≈ 2.62  µg/m³
CO  1 ppm  ≈ 1145  µg/m³ (1.145 mg/m³)
```

#### Refresh Model

Launcher schedules (`bin/gtex62-core-launch`): initial background refresh at startup,
then a loop every `AIR_TTL` seconds (from `[cache] ttl_sec`, default **900**).

Inside the script, `AIR_TTL` does double duty — it also gates each raw-source fetch
independently via `is_fresh` (mtime of `raw_openweather.json` / `raw_airnow_data.json` /
`raw_airnow_observation.json` against the same TTL), so a launcher cycle that fires
before a raw file has gone stale skips that source's HTTP call and reuses the cached raw
file. "Fresh" means under 80% of `AIR_TTL` (core 0.9.0+): a strict `age < TTL` read a tick-old
cache as still fresh depending on sub-second phase, which could skip every other tick and run the
real cadence at up to 2x (15 minutes of AQI data stretching to 30). The live raw file was
verified rewriting every 900s afterwards. All three raw sources share one TTL; there's no way to give AirNow and OpenWeather
independent cadences.

`current.json` and `status.json` are written to a temp file under `$CACHE_ROOT/tmp` and
`mv`'d into place (core 0.9.0). Before that a direct `jq … > file` left them empty for the
~10-20 ms `jq` took, which OSA's once-a-minute ENV read could catch and hold for a minute.

A missing/empty response for a source deletes its temp file rather than caching a bad
response (`jq -e` shape check gates the `mv`); if *all three* raw files are absent (fresh
install, or all three failed), `status.json` is written `"error"` / `"air fetch failed;
no cache"` and the script exits 0 without writing `current.json`.

### Optional extras: AirNow forecast and NWS air-quality alerts

`providers/air/fetch_air_extras.py` (new in core 0.18.0) runs at the end of every `fetch_air.sh` and writes `extras.json` beside
`current.json`. Its exit status is ignored, so it can never change the air provider's own result. Both parts are opt-in in the air profile:

| Part | Profile | Source | What lands in `extras.json` |
| --- | --- | --- | --- |
| AirNow forecast | `[airnow] forecast = true` (needs AirNow enabled and its key) | `/aq/forecast/current/` by latitude, longitude and `distance_miles` | `forecast`: `rows` (date valid and issued, pollutant, AQI, category, `action_day`, the forecaster's discussion, agency, reporting area), `action_day`, `max_aqi`, `ok`, `fetched_at` |
| NWS alerts | `[nws] alerts = true`, optional `user_agent` | `api.weather.gov/alerts/active?point=lat,lon` (coordinates rounded to 4 decimals, as the NWS requires) | `nws`: `alerts` (event, severity, headline, effective, expires or ends), `ok`, `fetched_at` |
| Outdoor trend | `[trend] outdoor = true` | this provider's own history of the `selected` readings the panel shows (`air_trend.py`, state in `runtime/air/<profile>/trend_state.json`) | `trend`: `computed_at`, `values` (per pollutant `h1_pct` and `h24_pct`: whole percent, `0` under a per-pollutant noise floor, `null` with no comparison sample), `extremes` (per pollutant `hi` and `lo`, the highest and lowest `selected` reading of the last seven days) and `extremes_span_h` |

Only the air-quality, smoke and dust products are kept: Air Quality Alert, Air Stagnation Advisory, Dense Smoke Advisory, Dust Advisory,
Blowing Dust Advisory and Warning, Dust Storm Warning. Test products and cancellations are dropped. The NWS asks every client to send a
User-Agent that identifies it; the default is `gtex62-core (https://github.com/GTex62/gtex62-core)` (keep contact details in a public URL, not
an address). A failed fetch keeps the last good rows with `ok: false` and the old `fetched_at`, so a consumer decides how old is too old; the
AirGradient provider trusts the alerts for 90 minutes and the forecast for 12 hours.

**Outdoor trend.** `[trend] outdoor = true` keeps every air refresh's `selected` readings (PM2.5, PM10, ozone, NO2, SO2, CO, NH3) for 27 hours and
writes the change over the last hour and the last 24 hours: "now" is the median of the last 40 minutes, the comparison the median of the
samples within 20 minutes of an hour ago (30 minutes of a day ago). The sources report hourly at best, so changes arrive in steps.
**Backfill:** the air loop runs only while the suite does, so after a start (or days off) the history would be empty around one hour and
24 hours ago. When it is, the helper seeds it once from the sources' own history (again after 6 hours, or 30 minutes after a failed attempt):
one AirNow `aq/data` request over the last seven days and two hours (the provider's own parameters, a longer window) and one OpenWeather
`air_pollution/history` request, and applies the provider's selection rules to them (`air_backfill.py`: the nearest monitor with a reading under
`max_age_sec`, `RawConcentration` unless it is -999, the unit conversions, OpenWeather as the base and AirNow over it), so the seeded series is
the one the live loop would have recorded. Its own readings always win. Either source may be missing; with neither, the columns read `--`.
ENV's outdoor rows show the cells while `computed_at` is under 90 minutes old, as `+12%`, `-5%`, `0%` or `--`.

**HI and LO.** The same state also keeps the minimum and maximum of every clock hour of each pollutant's `selected` reading for seven days
(`ext` in `trend_state.json`), and `extremes` is the highest and lowest of them (whole hours: the window starts at the hour that contains now minus
seven days); `extremes_span_h` is how many hours back the oldest stored hour reaches (at most 168). The seven days are seeded from the same two
history requests, as an hourly grid (the 15-minute grid for the trend only covers 27 hours), when fewer than 150 of the last 168 hours have a reading:
at a start, after days off, or after an upgrade. That need has its own clock, so it is not held back by a recent trend backfill (again after 6 hours,
or 30 minutes after a failed attempt). A reading folded in twice changes nothing, so the live loop and the history overlap harmlessly. On the author's
check AirNow's `aq/data` returned a full week (970 rows for PM2.5 and ozone within 25 miles) and OpenWeather's history 170 hourly
entries. ENV draws them in the `HI` and `LO` columns, in at most four characters.

**AirNow web-service retirement (2026-09-30).** AirNow retired six services: forecast by ZIP and by latitude/longitude, current observations by
reporting area by ZIP and by latitude/longitude, and the two historical observation services. This provider uses `aq/observation/current/ziplatlong`
and `aq/data`, which remain; the forecast replacement is `/aq/forecast/current/`, which returns the forecast days the agency has issued (today and the next
two on the author's check; it ignores a `date` parameter). The AirGradient advisor uses only today and tomorrow. The forecast reply has no alert as such, only the `actionDay` flag and the discussion text.

---

## `solar` Provider

### `providers/solar/fetch_solar.sh` ✓ COMPLETE

```text
providers/solar/fetch_solar.sh <profile>
```

Profile default: `home`

Not an independent upstream fetch — it's derived from the `weather` domain's cache plus
one live call to Open-Meteo for real UV/radiation when coordinates are available. This is
why `status.json`'s `provider` field reads `"weather-derived"` (see Known Quirks) and why
the profile's `[cache]` section has no equivalent of `air`'s per-source freshness gating:
every run either gets a real reading from Open-Meteo or falls back to a synthetic model,
there's no "reuse yesterday's raw file" path.

On each run:

1. Waits up to 20s (`40 × 0.5s`) for `shared/weather/<weather_profile>/raw_current.json`
   or `current.json` to exist — `status.json` is `"waiting"` if neither ever appears.
2. Calls Open-Meteo (`/v1/forecast?current=uv_index,shortwave_radiation`) with the
   profile's lat/lon, best-effort (`curl -fsS --max-time 8`; failure just leaves the
   synthetic model in place, it does not error the whole run).
3. Computes a synthetic solar model (sun-angle factor from sunrise/sunset in the weather
   cache, cloud factor from `clouds.all`, a day-of-year solar-declination zenith
   calculation) as the fallback for any value Open-Meteo didn't return.

#### Cache Location

```text
~/.cache/gtex62-core/shared/solar/<profile>/current.json
~/.cache/gtex62-core/shared/solar/<profile>/status.json
~/.cache/gtex62-core/shared/solar/<profile>/fetch.log
```

No raw file — Open-Meteo's response is used inline and discarded, not cached to disk.

#### Profile

```text
~/.config/gtex62-core/profiles/solar/<profile>.toml
```

```toml
profile_id = "home"
enabled = true
source = "weather-derived"
weather_profile = "home"

[location]
# lat / lon / timezone — defaults come from site.toml [location.home]
```

The installable `examples/runtime/profiles/solar/home.toml.example` ships
`[cache] refresh_sec = 300` (added with core 0.9.0; earlier copies, including older installed
`profiles/solar/home.toml` files, have no `[cache]` section at all, so the launcher's 300s
default applied). Doctor flags a solar profile without the key as `MISSING` / `FALLBACK TTL`.

Suite TOML binding:

```toml
[profiles]
solar = "home"
```

#### `current.json`

```json
{
  "profile": "home",
  "provider": "weather-derived",
  "source": "openweather-derived",
  "timestamp": 1788967599,
  "generated_at": "2026-09-09T15:31:40Z",
  "provider_updated_at": "2026-09-09T15:26:39Z",
  "weather_profile": "home",
  "location": { "lat": 40.0, "lon": -90.0, "timezone": "America/Chicago" },
  "labels": ["UV", "VI", "IR", "CL", "RAD"],
  "values": { "UV": 4.75, "VI": 30.09, "IR": 43.1, "CL": 63, "RAD": 646 },
  "norm": { "UV": 0.43, "VI": 0.3, "IR": 0.43, "CL": 0.63, "RAD": 0.65 },
  "meta": {
    "source_weather_profile": "home",
    "timestamp": 1788967599,
    "sunrise": 1788953857,
    "sunset": 1788999326,
    "clouds": 63,
    "temp_f": 86.18,
    "temp_c": 30.1,
    "uv_source": "open-meteo"
  }
}
```

| Key | Description |
| --- | --- |
| `values.UV` / `values.RAD` | Real Open-Meteo reading when `meta.uv_source == "open-meteo"`, else the synthetic model's estimate |
| `values.VI` / `values.IR` | Always synthetic (visible/infrared factors) — Open-Meteo has no equivalent field, no real-data path exists for these |
| `values.CL` | Cloud cover %, passed through from the weather cache, not solar-derived at all |
| `meta.temp_f` / `meta.temp_c` | The weather temperature in each unit, converted from the weather cache's own units; the IR estimate uses Fahrenheit. Test: `tests/solar/test_fetch_solar.py` |
| `norm.*` | Same five values normalized 0–1 (UV divided by 11, RAD by 1000, others already 0–1 factors) |
| `meta.uv_source` | `"open-meteo"` or `"synthetic"` — the only field that tells you whether `values.UV`/`RAD` are real or modeled |

#### Refresh Model

Launcher schedules a loop every `SOLAR_TTL` seconds, read from `[cache] refresh_sec`
(**not** `ttl_sec`), default **300**. Every cycle does a live Open-Meteo call when
lat/lon resolve — there is no internal staleness check to skip it, unlike `air`. As with
`air`, `current.json` and `status.json` are written temp-file-then-`mv` (core 0.9.0), so a
reader never catches either empty.

---

## Known Quirks

- **`architecture.md`'s TTL table is wrong for `air`.** It lists both `air` and `solar`
  at 300s. `solar`'s 300s is correct (launcher default); `air`'s real default is **900s**
  (`[cache] ttl_sec`), confirmed by the script's own fallback, the launcher's fallback,
  and the installed `profiles/air/home.toml`. Corrected in that doc's table alongside
  this one landing.
- **`air` and `solar` use different TOML keys for the same concept.** `air` reads
  `[cache] ttl_sec`; `solar` reads `[cache] refresh_sec`. Copying an `air`-style
  `ttl_sec = N` into a solar profile silently does nothing — the launcher falls back to
  300s regardless.
- **Resolved in core 0.9.0 — the installable solar template used to have no `[cache]`
  section**, so there was no discoverable example of the `refresh_sec` key anywhere in
  `examples/runtime/`. The example now ships `[cache] refresh_sec = 300`; profiles installed
  before that still lack it (harmless — same 300s default — but Doctor flags them until the key
  is added by hand, since bootstrap never overwrites an existing profile).
- **`solar`'s `status.json.provider` is hardcoded to `"weather-derived"`**, ignoring the
  profile's actual `source` value — `write_status()` in `fetch_solar.sh` passes the
  literal string, not `$SOURCE`. `current.json.provider` uses the real `$SOURCE` value
  correctly; only the status file's copy is wrong. If `source` is ever changed away from
  `"weather-derived"` in a profile, `status.json` will misreport it.
- **AirNow AQI and AirNow pollutant concentrations can diverge** (see the `current.json`
  sample above) because they come from two independent AirNow endpoints
  (`aq/observation` vs `aq/data`) with their own coverage/latency. A present
  `airnow.aqi` does not guarantee any pollutant in `selected` is AirNow-sourced rather
  than OpenWeather baseline. (Empty `values` with data present in `raw_airnow_data.json` was
  the `-999` raw-concentration bug, fixed 2026-10-07; see Configuration.)
- **`airnow.aqi` was the last observation row, not the overall AQI (fixed 2026-10-08).** The
  observation endpoint returns a row per pollutant; the script kept whichever row it read last,
  which on 2026-10-08 was OZONE (AQI 15) while PM2.5 was 63 (Moderate), so the ENV panel's ANW AQI read
  015 and the ventilation advisor's hazard rule (`airnow.aqi >= 101`) could not have seen a
  PM2.5- or ozone-driven bad air day whenever the other pollutant happened to be listed last. It now
  takes the highest sub-index among the newest rows. `tests/air/test_fetch_air.py` covers it.
- **One monitor per pollutant, chosen by distance.** `aq/data` returns every monitor in the
  bounding box (`distance_miles`). Per pollutant the script keeps the **nearest** monitor that has
  a usable reading under `max_age_sec`, then that monitor's freshest reading (distance is the
  squared planar offset from the profile lat/lon, longitude scaled by cos(lat); monitors without
  coordinates rank last). It does not average monitors, and a nearer monitor with an older
  reading beats a farther one with a newer reading, within `max_age_sec`. Until 2026-10-07 ties
  were broken by response order: two monitors reporting PM2.5 for the same hour (9.7 and
  6.7 ug/m3, 24 and 6 miles away) gave 9.7.
- **`solar` has no error state for a failed Open-Meteo call** — only `curl` success
  toggles `meta.uv_source` between `"open-meteo"` and `"synthetic"`; `status.json` still
  reports `"ok"` either way, since the synthetic fallback always produces a value. A
  suite reading `status.json.state` alone cannot detect "running on the synthetic model
  because Open-Meteo has been down for days."

---

## Suite Consumption

OSA reads both caches via `lua/suite/env.lua`, resolving profiles from `[profiles] air`
/ `[profiles] solar` in the suite TOML (both default `"home"`). Its `refresh()` is
minute-cadenced (`math.floor(os.time() / 60)`), independent of either provider's own TTL
— it just re-reads whatever `current.json`/`status.json` currently hold, once a minute.

`env.lua` layers additional suite-side logic on top of the raw caches:

- **AQI source selection**: prefers `airnow.aqi` when present, with an OpenWeather
  1–5-to-AirNow-band mapping (`owm_aqi_to_airnow`) as a display fallback — this
  selection is suite-side, not written into `air`'s `current.json`.
- **Panel status line** (`DATA // ...`): `"FAULT"` on `air` `status.json.state ==
  "error"`, `"PARTIAL"` if `air`/pollen cache is missing, `"STALE"` if `air`'s
  `provider_updated_at` is older than 7200s — solar staleness is not checked here.
- **Pollen** is merged in from the static CSV (see Scope, above) — no core provider
  involved.

Panel layout, meter geometry, color bands, and theme knobs are OSA-suite concerns
documented in `gtex62-osa/docs/atmos_meters.md`, not here.
