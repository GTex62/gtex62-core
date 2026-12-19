# Ventilation Advisor (Open / Close Windows)

Engine-side classification that compares indoor AirGradient readings against outdoor
air and weather data and produces a single verdict: do conditions favor opening the
windows, keeping them closed, or does it not matter. It is the "Ventilation Advisor" section of
`airgradient-provider-design.md`, which owns the `status.json` schema and the display; this
document owns the rules, thresholds and reference code.

OSA displays the verdict and raises the alert. It does not compute it.

Revision 4 (2026-10-07): outdoor PM now has two source tiers (AirNow station readings drive every
PM rule; OpenWeather's modelled PM drives only the hard-close); pollen is a soft drawback that can
only weigh against an existing need; the indoor-humidity rule uses outdoor dew point when it is
available; rules return a structured result with the alert text; everything is time-based
(epoch seconds) instead of sample-based; visible alerts are limited to need-based advice, hazards
and indoor humidity. Revision 3 added the humidity trip, hysteresis, dwell and the sustain filter,
and demoted VOC to an annotation. Checked against seven days of history (Oct 1 to Oct 7, 9,840
one-minute samples); thresholds are still defaults to be tuned (see Open Items).

---

## Inputs

| Side | Fields | Source |
| --- | --- | --- |
| Indoor | `co2_ppm`, `voc_index`, `pm.pm25_ugm3`, `temp_f`, `humidity_pct` | `shared/airgradient/<profile>/status.json` |
| Indoor (derived) | `dp_rise_30`: indoor dew point now minus dew point at exactly 30 minutes ago (F), interpolated | engine keeps a 30-minute dew point history |
| Outdoor air | `airnow.aqi` (the overall AQI: the highest pollutant sub-index, as the air provider has computed it since 2026-10-08); `selected.pm2_5` and `.pm10` (AirNow where present, else OpenWeather); `openweather.components.pm2_5` and `.pm10` | `shared/air/<air_profile>/current.json` |
| Outdoor weather | `temp_f`, `humidity_pct` | `shared/weather/<weather_profile>/current.json` |
| Outdoor weather hazards | thunder and rain now: OpenWeather `wx_code` (200s thunder; 300s and 500s drizzle and rain) while `wx_fresh`, or present weather in the METAR (TS, RA, DZ, SH, VCTS; a report under 90 minutes old); expected: present weather in the TAF groups (FM, BECMG, TEMPO, PROB) that start within the look-ahead (`[advisor] storm_lookahead_min`, default 180) | `shared/weather/<weather_profile>/current.json`, `shared/aviation/<aviation_profile>/current.json` (`metar_raw`, `taf_raw`; the TAF is ignored if that cache is over 2 hours old) |
| Outdoor air products | NWS Air Quality Alert, Dense Smoke Advisory, Air Stagnation Advisory and the dust products in effect at the site; AirNow's forecast for the reporting area (forecast AQI per pollutant, the action day flag) | `shared/air/<air_profile>/extras.json`, from the air provider's optional extras (see `env-provider-status.md`); the NWS part is trusted for 90 minutes, the forecast for 12 hours |
| Wind direction | OpenWeather `wind_deg` while `wx_fresh`, else the METAR wind (variable or calm = unknown); for forecast rain, the wind of the TAF group that carries the rain | same files |

The provider turns these into `ts_min` and `rain_min` (minutes until thunder or rain at the site: 0 means under way, absent means
none expected) and `wind_deg` / `rain_wind_deg`; the advisor itself stays pure. `[advisor] window_facing_deg` (the compass direction
the windows face; 180 for south) switches the rain rules on, and `wind_side_deg` (default 90) is the half-angle that counts as
"toward the windows". The TAF and METAR describe the airport, not the house; OpenWeather is closer to the site, so it is used first for
rain now and for the wind direction.
| Pollen (optional) | `tree`, `grass`, `weed`, `mold` (0 to 100 seasonal index) | `pollen_mem_v2.csv`, day-of-year lookup, path from the profile TOML (see below) |

**Outdoor PM source.** `pm_source` is `airnow` when `airnow.values.pm2_5` is present and `owm`
otherwise (`selected.*` falls back to OpenWeather's modelled value). AirNow readings come from
monitoring stations and, in the site owner's experience in this region, are the better source;
OpenWeather's number is a model. Rules therefore use them differently:

- Hard-close (rule 1) trips on **either** source: the `selected` value or OpenWeather's own
  component, whichever is higher (`owm_pm25`/`owm_pm10` in the reference code). An AirNow reading
  can be up to 2 hours old (`max_age_sec = 7200`) while OpenWeather's model is current, and a fast
  event such as smoke must not be masked by an older, calmer station reading. Recency does not make
  the model the better estimate of ordinary conditions, which is why it never drives the soft rules.
- The soft PM comparisons (indoor PM need relative to outdoor, outdoor PM drawback) run only with
  `pm_source = airnow`. With OpenWeather alone they are skipped and the indoor PM need falls back to
  its absolute trigger.
- On 2026-10-07 at 21:57 CDT OpenWeather showed PM2.5 13.3 while the AirNow stations in the search
  radius showed 6.7 to 9.7 for the latest hour (6.4 to 10.9 over the previous five); applying the soft rules to the OpenWeather number would have called
  for `CLOSE` with clean indoor air.

**Freshness.** Each outdoor input has its own flag so a stale one only switches off the rules that
need it:

- `air_fresh`: `generated_at` of the air cache is under 2 hours old (the provider is alive).
  `provider_updated_at` is not used: it is AirNow's hourly observation timestamp, which routinely
  lags by an hour or more while OpenWeather values are current.
- `wx_fresh`: `provider_updated_at` of the weather cache is under 30 minutes old (its TTL is 5
  minutes).
- Not `air_fresh`: hard-close and the soft PM rules are skipped. Not `wx_fresh`: the outdoor
  temperature, free-cooling and dew point rules are skipped. Indoor rules always run.

**Pollen file.** The profile TOML key `pollen_csv` defaults to
`$GTEX62_SHARED_ASSETS/data/pollen/pollen_mem_v2.csv` (`~/.config/conky/gtex62-shared-assets` when
the variable is unset), the same default `env.lua` uses. A missing file turns pollen off, silently
apart from one log line. The advisor must read v2 (v1 and v2 disagree on mold).

HVAC state (`hvac_action`, setpoint) is not an input: the advisor has no Home Assistant access (the export
tool's thermostat and zone files are for analysis, and the only live use of Home Assistant's data is the trend history in the
provider). See Open Items.

---

## Verdicts

| Verdict | Meaning | Reason text starts | Shows an alert |
| --- | --- | --- | --- |
| `OPEN` | Indoor air needs ventilating and nothing outside argues against it | "Open windows: " | yes |
| `BRIEF` | Indoor need exists but outdoor conditions, pollen or humidity are a drawback | "Air out briefly (5-10 min): " | yes |
| `CLOSE`, class `hazard` | Outdoor air is hazardous | "Close windows: outdoor air quality is poor" | yes |
| `CLOSE`, class `humidity` | Indoor humidity is high and outdoor air is not clearly drier | "Close windows: humidity 73%" | yes |
| `CLOSE`, class `advisory` | Only soft drawbacks (outdoor too hot, cold, humid, or dusty by AirNow) and no need | "Keep windows closed: " | **no** (logged only) |
| `NEUTRAL` | Either is fine | "Fine either way" | no |

The verdict means "conditions favor", not "windows are currently open". There is no window
sensor, so the advisor cannot know the actual window state. Advisory `CLOSE` is kept in the verdict
and the shadow log, but it does not raise the banner: a 95 F afternoon with good indoor air is not
worth telling anyone about.

---

## Rules (evaluated in this order)

1. **Hard close**: outdoor AQI >= 101, outdoor PM2.5 >= 35.5 ug/m3, or outdoor PM10 >= 155, from
   either PM source. Verdict is `CLOSE` (class `hazard`) regardless of indoor readings or pollen. If
   indoor CO2 is also >= 1000, the message adds "use an air purifier or a very short airing".
   Skipped unless `air_fresh`.
1b. **Weather hard close** (the user's site rules; thunder needs no configuration, rain needs the window
   direction):
   - **Thunderstorm** now (METAR or OpenWeather) or in the TAF within the look-ahead (default 180 minutes):
     `CLOSE` class `hazard`, `CLOSE WIN // STORM`. A storm front can swing the wind violently, so no wind
     direction is consulted.
   - **Rain** (rain, drizzle or showers) **now** with the wind coming from within 90 degrees of the direction the
     windows face (`window_facing_deg`; a south-facing office is 180, so any wind from the southern half):
     `CLOSE` class `hazard`, `CLOSE WIN // RAIN`. Variable or unknown wind counts as the window side. Rain now
     with the wind from the other half is a note only ("raining: a wind shift could blow rain in"): airing out
     is still fine, but watch the radar.
   - **Rain forecast** (TAF) within the look-ahead with the forecast wind toward the windows: a soft drawback
     ("rain expected within N min with the wind toward the windows"), so a need is `BRIEF` instead of `OPEN`;
     otherwise a note ("rain expected within N min").
   - Without `window_facing_deg` rain is only ever a note; thunder still closes.
1a. **NWS hard close**: an NWS Air Quality Alert, Dense Smoke Advisory, Dust Storm Warning, Blowing Dust Warning or Advisory, or Dust Advisory is in
   effect at the site (most urgent first). `CLOSE` class `hazard`, `CLOSE WIN // NWS AIR QUALITY`, `NWS DENSE SMOKE`, `NWS DUST STORM`,
   `NWS BLOWING DUST` or `NWS DUST`, whatever the indoor readings. An Air Stagnation Advisory is only a note ("NWS air stagnation advisory"), and
   so is an AirNow forecast for today or tomorrow with the action day flag or an AQI of 101 or more ("AirNow forecast tomorrow: PM2.5 112 (action day)").
2. **Indoor humidity trip** (indoor data only):
   - Enter when indoor RH >= 70%, **or** indoor RH >= 66% with the dew point up 4 F or more in 30
     minutes.
   - Release when RH < 66% **and** the 30-minute dew point rise is below 2 F.
   - If outdoor air is clearly drier (outdoor dew point at least 2 F below indoor, `wx_fresh`), the
     moisture is better vented than trapped: no verdict yet, rule 3 counts it as a need
     ("indoor RH 73% and drier outside"). This is the morning-shower case.
   - Otherwise (outdoor not drier, or no outdoor weather): `CLOSE` class `humidity`. If need is
     severe (CO2 >= 1500 or VOC >= 250) it is `BRIEF` instead.
3. **Indoor need** (any one triggers):
   - CO2 >= 1000 ppm
   - VOC index >= 250 (severe; see *VOC* below)
   - indoor PM2.5 >= 9 ug/m3 **and**, when `pm_source = airnow`, at least 3 ug/m3 above outdoor PM2.5
   - indoor RH >= 60% (or the humidity trip is active) and outdoor dew point at least 2 F lower than
     indoor dew point
   - indoor > 78 F and outdoor at least 5 F cooler, inside the 55 to 85 F band (free cooling)
4. **Outdoor drawbacks** (soft, any one counts):
   - outdoor temperature above 85 F or below 55 F
   - outdoor dew point at least 2 F above indoor dew point while indoor RH >= 50%
   - outdoor PM2.5 above 9 ug/m3 and at least 3 ug/m3 above indoor PM2.5 (`pm_source = airnow` only)
   - pollen: tree or grass at or above `pollen_threshold` (default 80), **only when a need exists**
5. **Combine**: need and no drawback is `OPEN`. Need with a drawback is `BRIEF`, except that severe
   need (CO2 >= 1500 or VOC >= 250) is `OPEN` regardless. No need but a drawback is `CLOSE` (class
   `advisory`). Neither is `NEUTRAL`.
6. **Pollen annotation**: the message always appends any category at or above 50, e.g.
   `| pollen: mold 91, weed 65`. Mold and weed are annotations only by default.

Severity is `severe` when CO2 >= 1500 or VOC >= 250, else `normal`. It exists so that a growing
problem under an unchanged verdict can start a new alert (see Alert behavior).

**VOC.** The AirGradient VOC index is relative to a baseline the sensor learns over about
120 hours, so an absolute threshold is a poor trigger. Over the week the index sat at 150 or
above for 4,060 of 9,840 minutes (41%); the daily median was 160 to 191 on Oct 1 to 3. It also
climbs smoothly for hours with CO2 and PM flat, which looks like the sensor's own scaling and
not a real source. A VOC of 150 to 249 is therefore shown as an annotation only. 250 or higher
still counts as need: that was 455 minutes (4.6%) in six runs, two of them long (Oct 1
21:16 to Oct 2 01:58, peak 475; Oct 4 20:35 to 23:12, peak 310), and the sustain filter drops the
shortest. If those match a real activity the advice to ventilate is right; if not, they are the
sensor's scaling and this line may need to rise. VOC has no release hysteresis in v1 (a release
near 200 would change the replay, so it waits for shadow data); only the dwell limits flapping.

**Why pollen is soft.** The values come from a static seasonal curve, not a measurement, and the
curve cannot see today's rain or wind. Live pollen sources were evaluated and set aside: they cost
money, local values are not free, and they are not very accurate; a local sensor means expense and
setup. Hazards outweigh pollen, and so does a severe need; pollen only tips a marginal case from
`OPEN` toward `BRIEF`. It never raises an alert by itself (nothing is weighed against a need that
does not exist). Tree and grass are the defaults because mold is at or above 80 for about 130 days
a year in `pollen_mem_v2.csv` (mid-June to early November) and would otherwise weigh against the
windows for a third of the year. `pollen_categories` in the profile TOML can change the set.

Compare **dew point**, not relative humidity: RH depends on temperature, so 70% RH outside
at 60 F is drier air than 55% RH inside at 73 F. The same applies to the humidity trip's second
clause: it watches dew point rise (moisture added), because RH alone also moves when the
temperature does. Observed example: on 2026-10-07 RH went from 63% to 73% between 06:15 and
06:48 while the temperature rose only 1 F and the dew point rose from 57.0 F to 62.0 F.

The absolute floors (9 ug/m3 PM2.5, 1000 ppm CO2, 55 to 85 F, 70% RH) are what keep the advisor
from nagging when everything is already good: outdoor PM2.5 of 5 versus indoor 2 is not worth
an alert. The numbers follow common guidelines (the EPA "Good" ceiling for PM2.5, the usual
1000 ppm CO2 comfort line) and are meant to be tuned. Every number above is a key in the profile
TOML, so tuning during the shadow week needs no code change; the reference code's `DEFAULTS`
dictionary lists them.

---

## Alert behavior

- **Alert on verdict change only**, not on every poll. A change of verdict, severity going from
  `normal` to `severe` under the same verdict, or a `hazard` with a different alert text (outdoor air to
  thunderstorm, say; an advisory `CLOSE` that becomes a hazard) starts a new alert.
- **Hysteresis** so values near a threshold do not flap: enter `OPEN` for CO2 at >= 1000
  but leave it below 800; enter on indoor PM2.5 >= 9 but leave below 6; humidity trip as in
  rule 2.
- **Minimum dwell** of 600 seconds before the published verdict can change again. A hard-close
  therefore can lag a hazard by up to 10 minutes after a previous change.
- **Sustain filter**: CO2, PM2.5 and VOC use the minimum over the last 180 seconds (the window
  `(t - 180 s, t]`; at one-minute samples that is exactly 3 samples). The window must hold at least
  two samples spanning 60 seconds or more; until then the three values are unavailable and the need
  rules are skipped (the humidity trip and the hard-close still run). A single-minute spike cannot
  trigger an alert (a one-minute CO2 reading of 1,004 on Oct 2 would otherwise have).
- **Dew point rise**: indoor dew point now minus the value at exactly `t - 1800 s`, linearly
  interpolated between the two surrounding samples, which must be no more than 120 seconds apart.
  With no bracket (first 30 minutes, or after an outage) the rise is 0. A tolerance wider than
  this changes results: at 08:29 on 2026-10-07 the rise is 3.93 F against the 4 F trigger, and a
  lookback that picks a nearby sample instead of interpolating fires a minute early.
- **Gaps**: if the time between two good readings exceeds 600 seconds, the sustain window and the
  dew point history are cleared rather than bridged. Latches and the dwell clock are kept.
- **Time**: all arithmetic is epoch seconds. Local datetimes break at the DST change (2026-11-01).
- **Disabled/degraded**: the advisor is not stepped. The last verdict is held and the alert cap
  keeps running; OSA shows `AG STALE` once the reading is 3 minutes old.
- **Partial readings**: the provider carries individual missing fields forward (see the provider
  document); a field with no value inside its maximum age reaches the advisor as null, and every
  rule that needs it is skipped.
- **Alert visibility**: only `OPEN`, `BRIEF`, `CLOSE`/`hazard` and `CLOSE`/`humidity` are visible,
  for at most 3600 seconds from the change or escalation. On the 281-minute VOC episode of Oct 1 the
  alert would have been visible for the first 60 minutes only.

- **Notices are separate.** The provider can also publish event notices (`PM SPIKE`, `VOC SPIKE`, facts about a sudden change; see the
  provider document). They do not feed the verdict, the dwell or the alert cap, and the advisor's alert text always takes the
  `DATA //` line first.

### Alert line text (29 characters or fewer)

Built in the same pass as the verdict, from structured needs, not by parsing the reason string.
When several needs are active the first of this list names the alert: CO2, VOC, PM2.5, humidity,
free cooling.

| Condition | Text |
| --- | --- |
| `OPEN`, CO2 | `OPEN WIN // CO2 1150 PPM` |
| `OPEN`, VOC | `OPEN WIN // VOC 263` |
| `OPEN`, indoor PM | `OPEN WIN // PM2.5 14.6` |
| `OPEN`, humid and outdoor drier | `OPEN WIN // HUMID, DRIER OUT` |
| `OPEN`, free cooling | `OPEN WIN // COOLER OUTSIDE` |
| `BRIEF` | `BRIEF OPEN //`, a space, then the same short need (`DRIER OUT` for humidity) |
| `BRIEF`, humidity trip with severe need | `BRIEF OPEN // CO2 1700 PPM` or `BRIEF OPEN // VOC 270` |
| `CLOSE`, hazard | `CLOSE WIN // OUTDOOR AIR` |
| `CLOSE`, humidity | `CLOSE WIN // HUMID INSIDE` |
| `CLOSE`, hazard, thunder | `CLOSE WIN // STORM` |
| `CLOSE`, hazard, NWS product | `CLOSE WIN // NWS AIR QUALITY`, `NWS DENSE SMOKE`, `NWS DUST STORM`, `NWS BLOWING DUST`, `NWS DUST` |
| `CLOSE`, hazard, rain toward the windows | `CLOSE WIN // RAIN` |
| `CLOSE`, advisory, `NEUTRAL` | none |

The earlier `HUMID OUTSIDE` text is gone: outdoor air being more humid is now only an advisory
drawback, and a humidity trip with wetter outdoor air reads `HUMID INSIDE`, which is true either way.

---

## Output

The advisor's result is written under `ventilation` in `status.json`; the field list is in
`airgradient-provider-design.md`. The reference code returns a dictionary with `verdict`,
`severity`, `reason`, `cls` (`hazard`, `humidity`, `need`, `advisory`, `none`), `needs` and `blocks`
(code lists), `notes` (annotations) and `alert_text`; the stateful wrapper adds `since`, and its
`alert(t)` method returns `visible`, `text` and `expires_at`.

`needs` (`co2`, `pm`, `voc`) and `blocks` (`temp`, `humid_out`, `pm_out`) say which inputs are behind the published verdict. The
provider publishes them with `latched`, and the ENV suite reverses those numbers; they follow the same sustain, hysteresis and
dwell as the verdict, so a display needs no debounce of its own.

Every temperature input and threshold is Fahrenheit. `temp_unit = 'C'` (set by the provider when the weather profile asks for
metric) changes only the wording of `reason`.

---

## Reference implementation (tested)

This is the code the acceptance test and the synthetic cases below were run against. It is the
specification: the production module may be structured differently but must give the same results.
Inputs `out` and `pollen` are optional; `None` outdoor data means indoor-only.

```python
import math

DEFAULTS = dict(
    dwell_s=600, sustain_s=180, warm_s=60, reset_gap_s=600,
    rise_lag_s=1800, rise_gap_s=120, alert_cap_s=3600,
    hard_aqi=101, hard_pm25=35.5, hard_pm10=155,
    co2_enter=1000, co2_leave=800, co2_severe=1500,
    voc_need=250, voc_note=150,
    pm_enter=9, pm_leave=6, pm_margin=3,
    rh_enter=70, rh_floor=66, rise_enter=4, rise_leave=2,
    rh_need=60, rh_block=50, dp_margin=2,
    cool_indoor=78, cool_delta=5, out_hot=85, out_cold=55,
    pollen_note=50, pollen_threshold=80, pollen_categories=('tree', 'grass'),
    window_facing_deg=None, wind_side_deg=90,
    temp_unit='F',     # 'C' only changes the wording: every temperature input and threshold is Fahrenheit
)

# National Weather Service products that close the windows (event name, the words on the alert line), most urgent first.
NWS_HARD = (
    ('Air Quality Alert', 'NWS AIR QUALITY'),
    ('Dense Smoke Advisory', 'NWS DENSE SMOKE'),
    ('Dust Storm Warning', 'NWS DUST STORM'),
    ('Blowing Dust Warning', 'NWS BLOWING DUST'),
    ('Blowing Dust Advisory', 'NWS BLOWING DUST'),
    ('Dust Advisory', 'NWS DUST'),
)

def num(x):
    """JSON null, strings, bools and NaN all become None."""
    ok = isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    return float(x) if ok else None

def dewpoint_f(temp_f, rh):
    temp_f, rh = num(temp_f), num(rh)
    if temp_f is None or rh is None or rh <= 0:
        return None
    c = (temp_f - 32) / 1.8
    a, b = 17.62, 243.12
    g = math.log(rh / 100.0) + a * c / (b + c)
    return (b * g / (a - g)) * 1.8 + 32

def angle_diff(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)

def wind_on_windows(wind_deg, c=DEFAULTS):
    """Would rain be blown in? True when the wind comes from within wind_side_deg of the direction the
    windows face; unknown or variable wind counts as yes (the cautious answer). None when the profile
    does not say which way the windows face."""
    facing = num(c['window_facing_deg'])
    if facing is None:
        return None
    d = num(wind_deg)
    return True if d is None else angle_diff(d, facing) <= c['wind_side_deg']

def humid_trip(rh, rise, latched, c=DEFAULTS):
    """Entry: RH >= 70, or RH >= 66 with dew point up >= 4F in 30 min.
    Release (hysteresis): RH < 66 and dew point rise < 2F."""
    if rh >= c['rh_enter'] or (rh >= c['rh_floor'] and rise >= c['rise_enter']):
        return True
    return latched and (rh >= c['rh_floor'] or rise >= c['rise_leave'])

def advise(ind, out=None, latched=frozenset(), pollen=None, cfg=None):
    """Pure rule evaluation. `ind` holds sustained co2/pm25/voc (None while the
    sustain window is not yet warm), instantaneous temp_f/rh, and dp_rise_30.
    `out` (all keys optional): nws_events (the National Weather Service air-quality, smoke and dust products active at the site),
    aq_forecast (AirNow's forecast: aqi, pollutant, action_day), ts_min and rain_min (minutes until thunder / rain at the site, 0 = now,
    absent = none expected), wind_deg and rain_wind_deg (wind now / in the forecast rain period), aqi, pm25, pm10 (the air cache's `selected` values), pm_source
    ('airnow'|'owm'), owm_pm25, owm_pm10 (OpenWeather's own components), air_fresh, temp_f, rh,
    wx_fresh. Returns a structured dict."""
    c = {**DEFAULTS, **(cfg or {})}
    o = out or {}
    co2, voc, pm = num(ind.get('co2')), num(ind.get('voc')), num(ind.get('pm25'))
    rh, tin = num(ind.get('rh')), num(ind.get('temp_f'))
    rise = num(ind.get('dp_rise_30')) or 0.0

    air_ok = bool(o.get('air_fresh'))
    aqi, o25, o10 = num(o.get('aqi')), num(o.get('pm25')), num(o.get('pm10'))
    # The hazard rule trips on either source: an hours-old station reading must not mask a
    # current modelled spike (smoke, dust).
    hz25 = max((x for x in (o25, num(o.get('owm_pm25'))) if x is not None), default=None)
    hz10 = max((x for x in (o10, num(o.get('owm_pm10'))) if x is not None), default=None)
    # Soft PM comparisons need a station reading; OpenWeather's modelled PM only feeds hard-close.
    soft_pm = air_ok and o.get('pm_source') == 'airnow' and o25 is not None
    otemp, orh = num(o.get('temp_f')), num(o.get('rh'))
    wx_ok = bool(o.get('wx_fresh')) and otemp is not None
    dp_in = dewpoint_f(tin, rh)
    dp_out = dewpoint_f(otemp, orh) if wx_ok else None
    drier = dp_in is not None and dp_out is not None and dp_out <= dp_in - c['dp_margin']
    wetter = dp_in is not None and dp_out is not None and dp_out >= dp_in + c['dp_margin']

    def hi(x, t):
        return x is not None and x >= t

    severe = hi(co2, c['co2_severe']) or hi(voc, c['voc_need'])
    sev = 'severe' if severe else 'normal'
    celsius = c['temp_unit'] == 'C'
    unit = 'C' if celsius else 'F'

    def res(verdict, reason, cls, needs=(), blocks=(), notes=(), alert=''):
        return dict(verdict=verdict, severity=sev, reason=reason, cls=cls,
                    needs=[n[0] for n in needs], blocks=[b[0] for b in blocks],
                    notes=list(notes), alert_text=alert)

    # 1. hard close: outdoor air hazardous (never overridden)
    if air_ok and (hi(aqi, c['hard_aqi']) or hi(hz25, c['hard_pm25']) or hi(hz10, c['hard_pm10'])):
        why = 'Close windows: outdoor air quality is poor'
        if hi(co2, c['co2_enter']):
            why += ' (CO2 is high; use an air purifier or a very short airing)'
        pm_hazard = hi(hz25, c['hard_pm25']) or hi(hz10, c['hard_pm10'])
        return res('CLOSE', why, 'hazard', blocks=[('pm_out',)] if pm_hazard else (),
                   alert='CLOSE WIN // OUTDOOR AIR')

    # 1a. hard close: an NWS air-quality, smoke or dust product is in effect at the site
    nws = [e for e in (o.get('nws_events') or []) if isinstance(e, str)]
    for event, words in NWS_HARD:
        if event in nws:
            return res('CLOSE', f'Close windows: NWS {event} in effect', 'hazard', alert='CLOSE WIN // ' + words)

    # 1b. hard close: thunder now or expected (the wind can shift violently), or rain now with the wind
    # blowing onto the windows. Rain with the wind away from them is only a note (see 5).
    ts, rain = num(o.get('ts_min')), num(o.get('rain_min'))
    if ts is not None:
        when = 'now' if ts <= 0 else f"expected within {ts:.0f} min"
        return res('CLOSE', 'Close windows: thunderstorm ' + when, 'hazard', alert='CLOSE WIN // STORM')
    if rain is not None and rain <= 0 and wind_on_windows(o.get('wind_deg'), c):
        return res('CLOSE', 'Close windows: raining with the wind toward the windows', 'hazard',
                   alert='CLOSE WIN // RAIN')

    # 2. indoor humidity trip (needs no outdoor data)
    tripped = rh is not None and humid_trip(rh, rise, 'humid' in latched, c)
    if tripped and not drier:
        why = f"humidity {rh:.0f}%" + (f" (dew point {rise * 5 / 9 if celsius else rise:+.0f}{unit} in 30 min)" if rise >= 2 else '')
        if severe:
            first = f"CO2 {co2:.0f} PPM" if hi(co2, c['co2_severe']) else f"VOC {voc:.0f}"
            bad = [(k,) for k, v, limit in (('co2', co2, c['co2_severe']), ('voc', voc, c['voc_need']))
                   if hi(v, limit)]
            return res('BRIEF', 'Air out briefly (5-10 min): CO2/VOC high; but ' + why, 'need', needs=bad,
                       alert='BRIEF OPEN // ' + first)
        return res('CLOSE', 'Close windows: ' + why, 'humidity', alert='CLOSE WIN // HUMID INSIDE')

    # 3. indoor need: (code, long text, short text for the alert line)
    needs = []
    if hi(co2, c['co2_enter']) or ('co2' in latched and hi(co2, c['co2_leave'])):
        needs.append(('co2', f"CO2 {co2:.0f} ppm", f"CO2 {co2:.0f} PPM"))
    if hi(voc, c['voc_need']):
        needs.append(('voc', f"VOC index {voc:.0f}", f"VOC {voc:.0f}"))
    if (hi(pm, c['pm_enter']) or ('pm' in latched and hi(pm, c['pm_leave']))) \
            and (not soft_pm or pm >= o25 + c['pm_margin']):
        needs.append(('pm', f"indoor PM2.5 {pm:.1f}", f"PM2.5 {pm:.1f}"))
    # humid indoors (tripped, or RH >= 60) and outdoor air clearly drier: ventilate.
    # A tripped humidity with drier outdoor air lands here instead of rule 2.
    if drier and rh is not None and (tripped or rh >= c['rh_need']):
        needs.append(('humid', f"indoor RH {rh:.0f}% and drier outside", 'DRIER OUT'))

    # 4. outdoor drawbacks (soft)
    blocks = []
    if wx_ok:
        if wetter and rh is not None and rh >= c['rh_block']:
            blocks.append(('humid_out', 'outdoor air is more humid'))
        if otemp > c['out_hot'] or otemp < c['out_cold']:
            blocks.append(('temp', f"outdoor {(otemp - 32) * 5 / 9 if celsius else otemp:.0f}{unit}"))
        elif tin is not None and tin > c['cool_indoor'] and otemp <= tin - c['cool_delta']:
            needs.append(('cool', 'free cooling available', 'COOLER OUTSIDE'))
    if soft_pm and o25 > c['pm_enter'] and pm is not None and o25 >= pm + c['pm_margin']:
        blocks.append(('pm_out', f"outdoor PM2.5 {o25:.0f}"))
    if rain is not None and rain > 0 and wind_on_windows(o.get('rain_wind_deg', o.get('wind_deg')), c):
        blocks.append(('rain', f"rain expected within {rain:.0f} min with the wind toward the windows"))

    # 5. pollen: annotation always; a soft drawback only when there is a need to weigh it against
    pol = pollen or {}
    notes = []
    if rain is not None and not any(b[0] == 'rain' for b in blocks):
        notes.append('raining: a wind shift could blow rain in' if rain <= 0 else f"rain expected within {rain:.0f} min")
    if hi(voc, c['voc_note']) and voc < c['voc_need']:
        notes.append(f"VOC index {voc:.0f} (relative, informational)")
    if 'Air Stagnation Advisory' in nws:
        notes.append('NWS air stagnation advisory')
    fc = o.get('aq_forecast') or {}
    fc_aqi = num(fc.get('aqi'))
    if fc.get('action_day') or (fc_aqi is not None and fc_aqi >= 101):
        label = (fc.get('pollutant') or 'AQI') + ('' if fc_aqi is None else f" {fc_aqi:.0f}")
        day = f" {fc['day']}" if fc.get('day') in ('today', 'tomorrow') else ''
        notes.append(f"AirNow forecast{day}: {label}" + (' (action day)' if fc.get('action_day') else ''))
    high = {k: num(pol.get(k)) for k in ('tree', 'grass', 'weed', 'mold')}
    shown = sorted(((k, v) for k, v in high.items() if v is not None and v >= c['pollen_note']),
                   key=lambda kv: -kv[1])
    if shown:
        notes.append('pollen: ' + ', '.join(f"{k} {v:.0f}" for k, v in shown))
    pol_hi = [(k, high[k]) for k in c['pollen_categories'] if high.get(k) is not None
              and high[k] >= c['pollen_threshold']]
    if needs and pol_hi:
        blocks.append(('pollen', 'pollen is high (' + ', '.join(f"{k} {v:.0f}" for k, v in pol_hi) + ')'))

    tail = (' | ' + '; '.join(notes)) if notes else ''
    need_txt = ', '.join(n[1] for n in needs)
    block_txt = ', '.join(b[1] for b in blocks)

    def short(verdict):
        code, _, s = needs[0]
        return 'HUMID, DRIER OUT' if (code == 'humid' and verdict == 'OPEN') else s

    # 6. combine
    if needs and (not blocks or severe):
        return res('OPEN', 'Open windows: ' + need_txt + tail, 'need', needs, blocks, notes,
                   'OPEN WIN // ' + short('OPEN'))
    if needs:
        return res('BRIEF', f'Air out briefly (5-10 min): {need_txt}; but {block_txt}' + tail, 'need',
                   needs, blocks, notes, 'BRIEF OPEN // ' + short('BRIEF'))
    if blocks:
        return res('CLOSE', 'Keep windows closed: ' + block_txt + tail, 'advisory', needs, blocks, notes)
    return res('NEUTRAL', 'Fine either way' + tail, 'none', notes=notes)


class Advisor:
    """Stateful wrapper: sustain window, hysteresis latches, minimum dwell, alert cap.
    All times are epoch seconds (never local datetimes: DST)."""

    def __init__(self, cfg=None):
        self.c = {**DEFAULTS, **(cfg or {})}
        self.latched = set()
        self.verdict, self.severity, self.reason = 'NEUTRAL', 'normal', 'Fine either way'
        self.cls, self.alert_text, self.notes = 'none', '', []
        self.needs, self.blocks = [], []         # codes behind the published verdict, for the display
        self.since = self.alert_since = self.last_t = None
        self.samples, self.dps = [], []          # [t, co2, pm25, voc] / [t, dew_point]

    def to_state(self):
        return {k: (sorted(v) if isinstance(v, set) else v) for k, v in vars(self).items() if k != 'c'}

    @classmethod
    def from_state(cls, st, cfg=None):
        a = cls(cfg)
        a.__dict__.update(st)
        a.latched = set(st.get('latched', []))
        return a

    def _rise(self, t):
        """Dew point now minus dew point at exactly t-30min, interpolated; None if no bracket."""
        target = t - self.c['rise_lag_s']
        a = max((x for x in self.dps if x[0] <= target), key=lambda x: x[0], default=None)
        b = min((x for x in self.dps if x[0] >= target), key=lambda x: x[0], default=None)
        if a is None or b is None or b[0] - a[0] > self.c['rise_gap_s']:
            return None
        then = a[1] if b[0] == a[0] else a[1] + (b[1] - a[1]) * (target - a[0]) / (b[0] - a[0])
        return self.dps[-1][1] - then

    def step(self, t, ind, out=None, pollen=None):
        """Feed one good reading. Returns 'change' (published verdict changed: alert fires),
        'escalate' (same verdict, severity normal -> severe), or None."""
        c = self.c
        if self.last_t is not None:
            if t <= self.last_t:
                return None                                   # duplicate or clock stepped back
            if t - self.last_t > c['reset_gap_s']:
                self.samples, self.dps = [], []               # outage: do not bridge it
        self.last_t = t

        dp = dewpoint_f(ind.get('temp_f'), ind.get('rh'))
        horizon = c['rise_lag_s'] + c['rise_gap_s']
        if dp is not None:
            self.dps = [x for x in self.dps if t - x[0] <= horizon] + [[t, dp]]
        self.samples = [s for s in self.samples if t - s[0] < c['sustain_s']] \
            + [[t, num(ind.get('co2')), num(ind.get('pm25')), num(ind.get('voc'))]]

        warm = len(self.samples) >= 2 and t - self.samples[0][0] >= c['warm_s']
        def low(i):
            vals = [s[i] for s in self.samples if s[i] is not None]
            return min(vals) if warm and vals else None
        co2, pm, voc = low(1), low(2), low(3)

        rise = (self._rise(t) if dp is not None else None) or 0.0
        rh = num(ind.get('rh'))
        for name, v, enter, leave in (('co2', co2, c['co2_enter'], c['co2_leave']),
                                      ('pm', pm, c['pm_enter'], c['pm_leave'])):
            if v is None:
                continue
            if v >= enter:
                self.latched.add(name)
            elif v < leave:
                self.latched.discard(name)
        if rh is not None:
            (self.latched.add if humid_trip(rh, rise, 'humid' in self.latched, c)
             else self.latched.discard)('humid')

        r = advise(dict(co2=co2, pm25=pm, voc=voc, temp_f=ind.get('temp_f'), rh=rh, dp_rise_30=rise),
                   out, frozenset(self.latched), pollen, c)
        if r['verdict'] == self.verdict:
            escalated = (self.severity == 'normal' and r['severity'] == 'severe' and r['verdict'] != 'NEUTRAL') \
                or (r['cls'] == 'hazard' and r['alert_text'] != self.alert_text)
            self.reason, self.severity, self.cls, self.alert_text = \
                r['reason'], r['severity'], r['cls'], r['alert_text']
            self.notes = r['notes']
            self.needs, self.blocks = r['needs'], r['blocks']
            if escalated:
                self.alert_since = t
                return 'escalate'
            return None
        if self.since is None or t - self.since >= c['dwell_s']:
            self.verdict, self.severity, self.reason = r['verdict'], r['severity'], r['reason']
            self.cls, self.alert_text, self.notes = r['cls'], r['alert_text'], r['notes']
            self.needs, self.blocks = r['needs'], r['blocks']
            self.since = self.alert_since = t
            return 'change'
        return None

    def alert(self, t):
        """What OSA should show. Visible for need-based verdicts, hazard CLOSE and humidity CLOSE,
        for at most alert_cap_s after the verdict changed or severity escalated."""
        shown = self.verdict in ('OPEN', 'BRIEF') or (self.verdict == 'CLOSE' and self.cls in ('hazard', 'humidity'))
        if not (shown and self.alert_text and self.alert_since is not None):
            return dict(visible=False, text='', expires_at=None)
        exp = self.alert_since + self.c['alert_cap_s']
        return dict(visible=t < exp, text=self.alert_text if t < exp else '', expires_at=exp)
```

---

## Acceptance test

**Fixtures:** `tests/airgradient/fixtures/week_1min.csv` (9,840 one-minute samples, 2026-10-01
00:00 to 10-07 19:59 local, columns include `utc_time`) and
`tests/airgradient/fixtures/expected_verdict_changes.csv`.

**Replay:** step the data forward at one-minute intervals, indoor-only (`out=None`), feeding
`co2_ppm`, `pm25_ugm3`, `voc_index`, `temp_f`, `humidity_pct` and time from `utc_time` as epoch
seconds. The published verdict changes (`step` returns `'change'`) must equal
`expected_verdict_changes.csv` in time, verdict **and reason text**: 18 changes, 469 minutes `OPEN`,
294 `CLOSE`, 9,077 `NEUTRAL`.

If the engine polls every 30 to 60 seconds the production code uses the same time windows; the
replay still steps one minute at a time. Run the same replay with each minute's reading repeated at
+30 seconds: the same 18 changes must result (the reference code does; in the table's minute
resolution they are identical). The tests must also pass with the state written to JSON and read
back before every step.

Sensitivity worth knowing before changing anything: a sustain window of 1, 2, 4 or 5 samples gives
22, 20, 16 and 16 changes; a dwell of 9 or 11 minutes keeps 18 changes but moves their times.

**Synthetic cases (also required):**

- CO2 1250 with clean outdoor air is `OPEN`; with outdoor AQI 154 it is `CLOSE` (hazard); with 90 F
  and 70% RH outside it is `BRIEF` (and `OPEN` at CO2 1700).
- Indoor RH 64% with drier outdoor air is `OPEN`; dusty outdoor air by AirNow with clean indoor air
  is `CLOSE` (advisory, no alert).
- Indoor RH 73% alone is `CLOSE` (humidity), `BRIEF` if CO2 is also 1700; RH 67% with the dew point
  up 5 F is `CLOSE`, while RH 65% with the same rise is `NEUTRAL`.
- Indoor RH 73% with outdoor 66 F / 55% RH is `OPEN` (`HUMID, DRIER OUT`); with outdoor 78 F / 80%
  it is `CLOSE`; with drier outdoor air at 95 F it is `BRIEF`.
- VOC 180 alone is `NEUTRAL` with an annotation; VOC 270 is `OPEN`.
- Outdoor 95 F or 40 F with good indoor air is advisory `CLOSE` (not visible).
- OpenWeather-only PM2.5 13 with AQI 43 is `NEUTRAL`; OpenWeather-only PM2.5 40 is `CLOSE`
  (hazard). Stale air data skips the hazard rule; stale weather skips the temperature rules.
- CO2 1100 with tree pollen 85 is `BRIEF`; with weed or mold at 95 it stays `OPEN`; with CO2 1600
  it stays `OPEN`; pollen alone is `NEUTRAL`; a hazard stays `CLOSE`.
- Null, string or zero values in any outdoor field, and null indoor readings, never raise and never
  produce a verdict from the missing field.
- CO2 900 is `NEUTRAL` unless the CO2 latch is set, then `OPEN`; likewise PM2.5 7 with the PM latch.
- No alert text is ever longer than 29 characters (worst realistic cases are 25).
- A 20-minute outage inside the week resets the windows without raising and does not change the
  other transitions.

The week exercises only the VOC and humidity paths and one PM burst; the synthetic cases carry the
rest. The outdoor rules have not seen real history yet (see Open Items).

---

## Replay against seven days of real data

Run: 2026-10-01 00:00 through 2026-10-07 19:59 local, 9,840 one-minute samples from the
AirGradient history exports (CO2, PM2.5, VOC, temperature, humidity). Outdoor data was not
available for most of that period, so the replay is indoor-only. The stateful `Advisor` was used,
with the 10-minute dwell and 3-minute sustain filter.

| Episode | Verdict | Reason | What was happening |
| --- | --- | --- | --- |
| 10-01 21:18 to 10-02 01:59 | `OPEN` | VOC 338 (peak 475) | long VOC episode, cause unknown |
| 10-03 13:03 to 13:44 | `CLOSE` | humidity 70% (dew point +4 F in 30 min) | midday humidity rise |
| 10-04 11:49 to 14:31 | `CLOSE` | humidity 70% | humid midday; RH at or above 70% for 59 minutes |
| 10-04 19:07 to 19:17 | `OPEN` | VOC 250 | brief VOC spike |
| 10-04 20:37 to 23:13 | `OPEN` | VOC 263 (peak 310) | second long VOC episode, cause unknown |
| 10-06 11:03 to 11:15 | `OPEN` | indoor PM2.5 9.4 | vacuum burst |
| 10-06 20:08 to 20:18 | `OPEN` | VOC 257 | brief VOC spike |
| 10-07 06:39 to 07:16 | `CLOSE` | humidity 70% (dew point +4 F in 30 min) | morning humidity climb; showers 06:00 to 09:00 (indoor source); user closed the window |
| 10-07 08:30 to 09:24 | `CLOSE` | humidity 69% (dew point +4 F in 30 min) | second humidity hump (CO2 898); shower |

The two shower episodes would have been `OPEN` with the outdoor weather available at the time if
outdoor air was drier by 2 F of dew point or more; they stay `CLOSE` in this replay because it is
indoor-only. That is the one place where a live replay is expected to differ from this table.

Eighteen verdict changes in seven days (469 minutes `OPEN`, 294 minutes `CLOSE`, 9,077
`NEUTRAL`), versus the first draft's rules, which would have shown `OPEN` for 4,060 minutes on
the VOC rule alone. The CO2 rule never fired, correctly: CO2 reached 1,000 for a single minute
all week. The 19:28 window opening on 10-07 produced no alert, because CO2 was only about 620
ppm and humidity was normal, so there was no need to ventilate.

Tuning notes from the replays: the humidity trip's second clause originally fired at 65% RH
(10-07 11:45), which was too sensitive, so its RH floor was raised from 63% to 66%; and the
sustain filter was added after a single one-minute CO2 reading of 1,004 (10-02 13:46) produced
an `OPEN` alert.

---

## Observations that shaped the rules (2026-10-06 to 15)

- **Opening a window moves everything at once.** The 19:28 opening on 10-07 took CO2 from 619
  to 471 ppm (about 10 air changes per hour from a curve fit), VOC from 162 to 20, and RH
  down about 4 points, while PM2.5 rose 1.8x, PM10 2.1x and PM0.3 1.7x. The CO2/PM trade-off
  is real and recurring.
- **What a night with the windows open all night looks like here (2026-10-07 to 08, window state
  confirmed by the user afterwards; AC idle, setpoint 76 F, outdoor 61 to 64 F, outdoor PM2.5 7 to 9).**
  CO2 stayed at 457 to 551 ppm, about 500 to 530 through the night and creeping up to about 565 by 09:00,
  never falling to the roughly 420 to 470 that a daytime opening reaches; the room cooled from 75.7 to
  68.5 F; the indoor dew point fell only about 3 F (58.5 to 56.4) toward the outdoor 54 to 55; indoor PM2.5
  drifted up from 3.0 to 4.5 (PM10 about 7.6 and PM0.3 about 1,300 near midnight, against about 5 and 950
  on the closed-window night of 10-06). So an all-night opening reads as CO2 near the outdoor night-time
  level (assumed to be itself close to 500 ppm; it was not measured), not as a CO2 drop, and the
  distinguishing signals were the particle counts and the temperature slide, not CO2. A morning CO2 of
  600 or more then comes from being in the room (a step from about 565 to 610 at 09:25 when the room was
  occupied), not from the windows. This is why the CO2 rule is "insurance" and why CO2 alone cannot say
  whether the windows are open.
- **What closing the windows looks like (2026-10-08, closed at 15:38Z; midday, outdoor PM2.5 12 to 16, outdoor
  76 to 85 F, user at the desk).** With the windows open CO2 had been easing slowly (603 to 568 ppm over an hour);
  it bottomed out about 12 minutes after closing and then climbed (568 to about 700 over the next hour, with the
  room occupied). Particle counts fell about 10 percent over the next half hour (PM0.3 about 1,120 to about
  1,000; PM10 6.1 to about 5.5), a weak, slow signal because indoor PM stayed far below outdoor even with the
  windows open (indoor PM2.5 3.6 against 14 to 16 outdoors). Indoor temperature kept rising throughout (71.6 to
  73.9 F) because the outdoor air was warming, so by day it does not separate open from closed as it does at
  night. An hour later RH and dew point jumped together with CO2 (RH 59.8 to 65.9 percent, dew point 57.5 to
  61.4 F, 16:30 to 16:50Z), an indoor moisture source with the windows closed: the advisor moved to `BRIEF`
  ("indoor RH 60% and drier outside") on its own rules, which is what the humidity-with-outdoor-data rule is for.
- **The air handler measurably lowers CO2 (analysis of the Home Assistant archive, 2026-09-28 to 10-08, 14,900
  minutes; thermostat `climate.thermostat_cave`).** While the AC is cooling for more than half of a half hour,
  CO2 falls about 18 to 20 ppm per hour (median 13 to 15) in every time band; while the AC is idle it drifts up
  +3 (night), +10 (day) and +14 (evening) ppm per hour. The thermostat is in `Circulation` fan mode, so with the
  AC idle the fan pulses on its own, about 3 minutes on and 7 off (a 10-minute cycle, roughly 30 percent duty), and
  runs continuously while cooling; there are too few windows with the circulation fan alone at 50 percent duty or
  more to measure its effect. Net, a cooling hour moves CO2 about 25 to 35 ppm relative to an idle one: real and
  consistent, but an order of magnitude smaller than an open window (CO2 619 to 471 ppm in about 8 minutes on
  10-07). It also does not explain a night's baseline by itself: the nights with the most AC time (99 to 191
  minutes) ended around 533 to 546 ppm at 07:00, the AC-idle nights around 486 to 500, and the last (open-window,
  AC-idle) night 529, so occupancy earlier in the evening, window state and outdoor night-time CO2 (which can sit
  above a closed room's level) are mixed in and cannot be separated from this data. A ceiling fan turned to high at
  17:23Z on 10-08 changed nothing visible (CO2 607 to 627 over the next ten minutes): it stirs the room, it does not
  exchange air. For analysis, the AC and fan state should be inputs next to the sensor data.
- **CO2 cannot detect every window opening.** On the morning of 10-07 CO2 rose while the window
  was open (565 to 742 ppm), probably because someone was in the room. Humidity was the signal
  that showed it.
- **In this room, humidity and VOC are the working triggers.** Over the week CO2 stayed under
  700 except for a 917 peak on 10-07 and a one-minute 1,004; PM2.5 reached 9 only during the
  vacuum; RH reached 70% in five runs on three days. The CO2 and PM lines are insurance for an
  occupied or dusty room, not rules that will fire often here.
- **Three of the seven nights carry an outdoor-air signature** (night median PM10 5.0 to 6.0 and
  PM0.3 757 to 1,023, versus PM10 1.0 to 2.5 on the other four): the nights ending the mornings
  of 10-01, 10-04 and 10-07. CO2 fell 47 and 111 ppm over the first two and rose 24 ppm over the
  third. This is a pattern, not proof of window state.
- **Indoor moisture sources look like outdoor humidity.** On 10-07 showers between 06:00 and
  09:00 (bathroom door faces the sensor, bathroom exhaust fan inoperable) produced both humidity
  episodes, with dew point up about 5 F at nearly constant temperature. The humidity trip cannot
  tell this from humid outdoor air without outdoor data; with it, rule 2 now sends an indoor source
  with drier outdoor air to `OPEN`.
- **The AC changes temperature and humidity by itself.** Cooling at 07:12 to 08:02 on 10-07
  dropped the temperature 3.3 F and the dew point 5.7 F; RH sat at 53 to 54% while it ran on
  10-06 evening. Humidity rules should be read with `hvac_action` in mind.
- **Particulates do not clear quickly in this room once they are in.** After the 20:41 step on
  10-06, PM held roughly flat from about 22:00 to 05:30 (PM2.5 about 2.9, PM10 about 5,
  PM0.3 about 950). CO2 stopped falling at about 23:15 and then crept up, which fits the user's
  recollection of closing the window for the night; but that recollection of window state
  across the week is not fully reliable, and flat PM could also mean continuing outdoor
  infiltration, so this is not yet a clean closed-room decay measurement.

- **A sealed room does not decay, and an opened one clears in minutes (2026-10-14 to 15, window state and
  times reported by the user).** Windows closed all night, user in the room until about 03:00, then out until about
  10:40; AC cycling, setpoint 75 then 74 F. CO2 climbed from about 590 (18:00) to 798 ppm (02:30) with the user in
  the room. With the room empty it fell only while the AC ran (784 to 747, about 25 ppm per hour from 03:00 to
  04:45) and otherwise sat at 750 to 780 for eight hours, creeping up about 5 ppm per hour (748 at 05:00, 773 at
  10:30): no decay toward outdoor air at all. After re-entry it rose about 3 ppm per minute (773 to 836 in
  about 25 minutes). At 11:10 the user opened a window and set the ceiling fan to high (outdoor 84 to 86 F at 49 to 54%
  RH, wind from 240 degrees at 8 knots gusting 17, from the KMEM METAR): CO2 went 820, 688 (+2 min), 630 (+4),
  540 (+10), 502 (+12), and settled at about 490 (+13 to 16); VOC 198 to 20; RH 61 to 53%; temperature 75.1
  to 77.5 F (the indoor dew point barely moved, 60.8 to about 59 F, so the RH fall was the warming, not drier
  air); PM2.5 2.6 to 5.2. So the overnight plateau was an absence of fresh air, not a source or a slow
  sensor: the AC recirculates room air and brings in almost none. The rise to about 750 to 800 is what a day of
  occupancy adds to a closed room, and only outside air removes it. It also explains why morning CO2 was 400s
  with windows open or in cooler weather and 600 to 770 now. The advisor stayed NEUTRAL throughout (CO2 never
  reached `co2_enter` = 1000), so on days like this a lower `co2_enter` (about 800) would have said OPEN
  earlier; to be considered in the post-DST review rather than changed now. Wind direction is logged
  (`out_wind_*` columns) but not yet related to the clearing rate; this is a single test, with a window and a
  high ceiling fan together.

- **Closed window, same afternoon (2026-10-15, times from the user).** The window was shut at 11:37 local with the user at the
  desk, the ceiling fan on high, the AC idle (the Cave thermostat, in the second-floor hallway, read 75.5 F against a
  setpoint of 76 while the room sensor read 78 F). CO2 rose from about 490 at about 12 ppm per minute (500, 548 at +4 min,
  597 at +8, 629 at +13, 651 at +17) and levelled at about 655 from 11:56: a time constant of about 6 minutes, so the
  closed room still exchanged air quickly with something (the rest of the house through the door and the AC return, or
  leakage). It was therefore not a sealed room, and it levelled well below the 750 to 780 of the empty overnight plateau.
  The door state was not recorded at the time; the user confirms the office door is always open and has never been shut, so this and every other observation in this section was taken with the door open to the hallway. That points to the open door (the hallway, stairwell and balcony) as the path that exchanged air with the house while the window was shut. Whether the room trades air with the house or with outdoors, and how much the fan
  matters, is not yet separated; a repeat with the door shut (never measured) and the fan off would show it.
- **A shower, and a second airing (same afternoon).** A 30 minute shower from about 12:35 to 13:05 raised the indoor RH
  from 56 to 66% and the dew point from 61.8 to 67.3 F while CO2 went from 726 to about 805 ppm. The advisor changed to
  `BRIEF` at 13:03 ("indoor RH 65% and drier outside"; alert text `BRIEF OPEN // DRIER OUT`, the first alert shown with
  `shadow = false`) and back to `CLOSE` at 13:13: exactly the 10 minute dwell, while the windows were open and CO2 was
  still 673. Opening the windows at 13:10 took CO2 from 803 to 501 ppm in 16 minutes, the dew point from 67.6 to 62.6 F
  (RH 66 to 56%), VOC from 235 to 39, and the room temperature not at all (79.8 to 79.5 F, outdoor 90 F). The A/C started
  cooling at 13:08:36 (the thermostat reading rose to 76.5 F with the shower's heat) and ran for the whole airing, so this
  decay includes the AC, and the dew point fall includes its dehumidifying; the earlier 11:10 test, with the AC idle,
  is the clean one. Site layout (from the user): the office is over the garage; outside its door a hallway is open to the first floor on one
  side (stairwell and a balcony), so warm, CO2-laden house air rises up the stairs and, with the right air flow, fills
  the office area. That is consistent with a closed-window office that still trades air quickly with the house, with the
  room sensor reading about 4 F warmer than the Cave thermostat (which sits in the second-floor hallway between the stairs and the balcony, across from the stairs, where air from the first floor reaches it first, so the Cave zone is controlled by hallway air rather than office air; the house also has Main and Bed thermostats in Home Assistant, not yet exported), and with an empty-room overnight plateau near 750 (the
  the other adult in the house, who with a cat is the only other CO2 source, asleep downstairs; a guess, not measured); it is not yet separated from fan and door effects. The NOx index never exceeded 6 in 17 days, but that
  does not rule the garage out as a VOC source (see the VOC sources entry below). Note on the outdoor figures: temperature and RH come from OpenWeather's current conditions for the
  site coordinates (the weather provider), and the wind from the KMEM METAR (an airport about 13 miles away, flat and
  open). The site is a heavily wooded lot with tall trees, so the wind at the windows is certainly lower than the METAR
  and the shaded air is probably cooler than reported (the room did not warm at all with a reported 90 F outside). Trees
  would raise the local humidity, not lower it. In the 11:10 test the indoor dew point stayed at or below the reported
  outdoor figure (a dew point near 65 F; indoor 60.8 to about 59 F), so the reported humidity may read high compared
  with the air at the window; not settled, and the AC confounds the second airing. Watch it in the post-DST review,
  because the "drier outside" rule depends on it.

- **A cold-front morning with the windows open (2026-10-16, times from the user).** The office windows face south. After
  a night with the room empty and the AC idle but the air handler fan running continuously (CO2 fell slowly, 608 at 04:00
  to 581 at 06:20, about 10 ppm per hour, the opposite of the previous night's creep), the user opened the windows at 06:25
  with the ceiling fan on low. The front had already passed: reported outdoor 68 F, 77% RH (a dew point near 61 F, only
  1 to 2 F below the 62 F of the previous afternoon, so the drier air lagged the wind shift), wind from 350 degrees at 14
  knots (METAR). With the wind from the north the south-facing windows are on the leeward side, and the CO2 floor
  (where the occupant's output balances the exchange, user at the desk) was about 520 ppm, about 100 above outdoor air,
  against about 480 on 10-15 when the southwest wind blew straight in with the fan on high. As the METAR wind rose to 16
  knots gusting 28 the floor fell to about 470 (07:06 local); the user felt the air arrive in gusts. The room cooled only
  0.9 F in the first hour (75.2 to 74.3 F) with 65 to 67 F outside, and the outdoor dew point fell to about 57.5 F, about 2 F
  below the room's 59 F. The advisor stayed `NEUTRAL` (no need: CO2 under 1000, RH 59%); a cool, dry morning by itself is
  not a trigger in the current rules. The METAR wind is the airport's open-field wind; what matters at the windows is
  its direction relative to them as well as its speed, and the log has no window orientation, so this stays an annotation
  for the review, not an input.

- **The sensor recalibrates itself (2026-10-16).** The AirGradient's CO2 sensor has automatic baseline correction (ABC) set to 8 days
  (`select.cave_airgradient_cave_co2_automatic_baseline_duration`): it treats the lowest reading of each period as fresh air
  (about 400 ppm) and shifts its baseline to match. The hourly statistics show the daily minimum at 400 to 440 through
  September, then 350 to 385 on 09-23 to 09-25 and 369 on 09-28 (below any real outdoor level, so the sensor was reading low by
  several tens of ppm), then 481 to 525 from 09-29 to 10-03. The step up of about 100 ppm that this document attributes to the AC
  and closed windows on 09-28 may therefore include an ABC correction; the two are not separated. Since then the open-window
  floors (380 to 405 ppm, 2026-10-16) agree with outdoor air. A long run of closed-window AC days (no reading near 400 in the
  period) makes ABC pull the baseline down, so CO2 would read low; to be considered in the review (a longer period, or a
  manual calibration after a long airing). The setting was left alone while the data set is being collected.

- **The room holds its heat (2026-10-16).** After more than six hours of open windows with a CO2 time constant of a few minutes
  (the air is replaced every 6 to 8 minutes), the room fell only from 75.2 to 71.9 F, about 0.5 F per hour, while the outdoor air
  fell from 68 to 61 F: the gap widened from 7 to 11 F. The air carries almost no heat; the structure, the furnishings, the open
  hallway to the warm first floor and, the user believes, heat stored in the garage below (the office is over the garage, and the
  user reports it gets very cold in winter, which would be the same coupling in reverse) supply it. No garage temperature is
  recorded anywhere (Home Assistant has none), so the garage effect is a hypothesis. Consequence for the rules: the free-cooling
  need (`cool_indoor` 78 F, `cool_delta` 5 F) describes air that is cooler, not a room that will follow it; expect a night of open
  windows to lower this room by only a few degrees.

- **A full night of open windows in cool weather (2026-10-16 to 17, user reports; door open, ceiling fan low, windows open since
  06:25 on the 16th, room empty overnight).** Room temperature 71.9 F at 18:00, 68.6 at 00:00, 66.9 at 04:00, 65.7 at 06:00 and
  64.4 at 10:00, while the outdoor air fell from 61 F to 54 F at midnight and a low of 51 F at 06:00 to 08:00 (Home Assistant's
  weather entity). That is 7.5 F in 16 hours, about 0.45 F per hour, and the 13 to 15 F gap to the outdoor air never closed. A rate
  of 0.45 F per hour against a gap of about 15 F is a thermal time constant of roughly 30 to 35 hours (rough: the open hallway and
  the warm first floor keep supplying heat). CO2 stayed at 413 to 439 ppm all night, the outdoor level, so with the room empty
  nothing accumulates and the open windows hold it at the floor. The indoor dew point stayed at 46 to 50 F (RH 44 to 54%, rising only
  because the room cooled). The advisor changed to an advisory `CLOSE` at 01:27 when the outdoor temperature fell below 55 F (never
  shown) and stayed quiet, which suits a comfort question the occupant decides. The provider was not running from 01:43 to 11:45
  local (machine off); the indoor record for that stretch comes from the Home Assistant export.

- **The office against the rest of the house (same night, from the zone thermostats exported 2026-10-16).** Downstairs windows
  closed, only the office windows open. Temperature in F at 18:00, 00:00, 06:00 and 10:00: Main zone 74.4, 72.4, 70.4, 70.4;
  Bedroom zone 74.4, 73.4, 71.4, 70.4; hallway (the Cave thermostat, mode off) 71.4, 70.4, 68.4, 67.4; office sensor 71.9,
  68.6, 65.7, 64.4, while the outdoor air fell from 61 to 51 F. Main and Bedroom lost about 4 F in 16 hours (about 0.25 F per
  hour against a 20 F gap, a time constant near 80 hours: a well insulated house with a lot of mass), the hallway also about
  4 F, the office 7.5 F, ending 6 F below Main and Bedroom. The office is the weak spot, as the user suspects (least insulated
  room, over the unconditioned garage, cold through the floor in winter), but this night cannot separate the floor from the open
  windows, which only the office had. A winter comparison with the windows shut (office against hallway and Main), or a garage
  temperature sensor, would. The garage door openers (myQ) once reported the garage temperature but dropped off the network
  and Home Assistant's myQ support ended in 2023, so they are not a data source today.

- **Heat rising from downstairs, with the office windows as an outflow (2026-10-18, the user's reading).** The Cave (upstairs) unit is
  normally left off in winter: the heat that rises from the first floor, up the stairs and across the open balcony hallway usually
  warms the upstairs enough. With the office windows open there is an exit at the top, so more warm air should flow through the
  office on its way out, and with the wind from the north the south-facing windows are on the leeward side, where the wind pulls
  air out. If so, the replacement air for the office enters low in the house (leaks, doors) rather than through the office
  windows, so the office CO2 reflects the house air: it sat at the outdoor level (about 430 ppm) in a north wind. On 10-18 at about
  10:14 the Main and Bedroom thermostats were switched from cool to heat (setpoints 68 and 70); by 10:30 Bedroom had risen 1.1 F,
  Main 0.1 F and the hallway (Cave thermostat) 0.1 F, while the office sensor rose 1.8 F in 18 minutes, which sun through the open south
  windows (clear sky), the occupant and a steady 340 W on the "Computers" plug (not confirmed to be in the office) can also
  explain. The user could feel the heat at the balcony within about 20 minutes. A second AirGradient downstairs (planned for the Great Room)
  would show whether the house air is at the office's level (flow through the house) or not; a tissue or smoke test at the
  window would show the direction of the air. By the 09:54 local METAR (14:54Z) the wind had shifted from the north to 130 degrees at 3 knots, with a clear TAF (the
  windward side of south-facing windows, but light).

- **Where things are in the office, and what the first hour of downstairs heat showed (2026-10-18, from the user's photos).** The
  AirGradient stands on a wire shelf against a side wall, about 4 to 5 feet from the desk and some 15 feet from the south windows,
  out of direct sun; a ceiling supply register (the office is ducted to the Cave unit, whose fan still pulses in Circulation mode
  with the unit off) is about 8 to 10 feet away on the same side; the PC tower stands right at the windows in the sun, drawing
  about 340 W; the room has sheer curtains and a cat tree at the windows; the Cave thermostat is on the hallway wall at the head of
  the stairs, opposite the open balcony. After the Main and Bedroom thermostats were switched to heat at about 10:14, the hallway
  (Cave unit off) read 63.4 F until about 10:29, then 64.5 at 10:39 and 65.5 at 10:51: heat from downstairs reached the
  hallway in about 25 minutes and then added about 1 F per 12 minutes. The office sensor rose faster (59.5 F at 10:10 to 64.9 at 10:57,
  then back to 63.7 at 11:13), so the sun and the computer, not only the hallway, drive it. The Cave fan's pulses leave a
  small signature in the office sensor (over the last day: CO2 falls about 0.3 ppm per minute with the fan on and rises about 0.2
  ppm per minute with it off; temperature and humidity show nothing), so the register does not dominate what the sensor reads.

- **Closed windows after three open days, and an opening in dry southeast air (2026-10-19, times from the user).** The office windows were
  closed at about 01:38 on 10-19 (Main and Bedroom heating to 68 and 70 F, Cave unit off, door open). Over the next 8.5 hours the CO2
  stayed at 467 to 485 ppm, creeping up about 2 ppm per hour (the previous closed-window AC nights sat at 750): the house air was
  low in CO2, probably flushed through the stairwell by three days of open windows. At 16:30 the windows were opened again with
  the fan low, outdoor 72.8 F, RH 32% (dew point near 46 F), wind from 130 degrees at 6 knots (the window side, but light), clear TAF.
  CO2 fell from 589 to 492 in 18 minutes and flattened near 495 with the occupant at the desk; RH went from 49 to 42% and the dew
  point from 50.6 to 46.6 F; the room temperature did not change (70.8 to 71.0 F, outdoor air slightly warmer). Occupied CO2 floors
  so far: about 430 at 17 knots gusting 26 from the north (leeward), 470 to 520 at 14 to 16 knots from the north, about 495 at 6
  knots from the southeast (windward). The windward 6 knots matches the leeward 14 to 16, and the stronger leeward wind is lower, so
  speed seems to matter at least as much as direction, with the stack effect from the downstairs heat possibly adding at light wind;
  three runs, not a measurement of either. The Main and Bedroom thermostats now run heat through the cooler night hours and hold
  the downstairs near 70 F.

- **A calm night with the windows open, and a short closed spell (2026-10-19 to 20, times from the user).** Windows open all night,
  ceiling fan low, room empty, downstairs heating to about 70 F, METAR wind 3 to 6 knots (east, then north). The CO2 sat at 426 at
  19:00, then 465 to 515 from 22:00 to 08:30 (469 to 474 after 02:30), against 413 to 439 on the windy north night of 10-16 to 17
  (10 to 13 knots): with the room empty the open-window floor followed the wind speed, about 420 ppm when windy and about 470 to 500 when
  calm. The room cooled from 71.2 F to 62 F by 08:30 and the dew point stayed at 46 to 48 F. The windows were closed from 09:00 to 09:50
  with the occupant at the desk: CO2 rose from 479 to 520 ppm, about 0.8 ppm per minute, against about 12 ppm per minute in a sealed room
  (10-16, 11:37), so the open door and the heated house remove most of the occupant's CO2 even with the windows shut; after the
  reopening at 09:50 (wind 4 knots from the east-northeast) it stayed near 515. Sampling note: the per-minute file's fan flag read 1 at
  every :00 and :30 sample because the Cave fan pulses (on at about :08, :18, :28 for three minutes) line up with those minutes; use all
  minutes, not samples at fixed minutes, when reading it.

- **A second calm night, and an unexplained VOC event (2026-10-20 to 21, times from the user and the logs).** Windows open all night, fan
  low, room empty: CO2 451 to 499 ppm (median 471) from 22:00 to 08:00 with 4 to 7 mph of wind (Home Assistant's weather entity),
  again above the windy-night floor of about 420; at 11:42 on the 21st the METAR was calm (00000KT) and the occupied reading 554.
  At 17:36 on the 20th the VOC index went from 34 to 229 and to 485 by 17:40, with CO2, PM and NOx flat, then fell slowly
  (376 at 18:00, 251 at 18:20, 98 at 19:00). Windows were open, wind from the east-northeast at 6 to 7 knots, the heat idle
  (fans only); the occupant did nothing indoors that would explain it, smelled nothing, and there is no industry nearby. A fall with a time
  constant of about 25 minutes is much slower than the room's air exchange (CO2 settles in 6 to 8 minutes), which favors a source that kept
  releasing or vapor coming back off surfaces over a single passing plume from far away, but the cause is unknown (the other adult
  in the house may have used cleaning spray, an aerosol, a candle or cooking oil; not asked). The advisor treated it as a severe need and
  showed `OPEN WIN // VOC 387` from 17:38 to 18:19 local, the first alert shown from a real event. The VOC line (250 for `OPEN`) therefore
  does fire on real spikes here, not only on the sensor's own scaling.

- **Outdoor chemical cleaning, and a VOC alert that pointed the wrong way (2026-10-23, times and sequence from the user).** The user
  power washed the outside of the house with a soap and chemical mix (described by the user as non-toxic and harmless to foliage and
  animals; not verified): the mix is applied and soaks on the house and windows, then a rinse with water plus more chemicals (a little after 12:00),
  then a final water rinse (finished 14:00 to 14:30). The office windows were closed at 11:45 and reopened at 15:53. The VOC index rose
  from 53 (11:30) to 101 (11:45), 122 (12:00), 203 (12:30), 242 (13:30) and a peak of 268 near 14:25, then eased to 261 by 15:30, while CO2
  stayed at 467 to 570 ppm and PM, NOx and temperature showed nothing: it began with the soaking on and around the windows, rose while
  the rinsing went on, and stabilized when the final rinse ended. The user smelled the cleaning agent inside the house; spray around the
  soffits, windows and doors gets in. The advisor changed to `OPEN` (VOC 250, severe) at 13:42 and the alert would have shown for its
  60 minutes, telling the occupant to open the windows while the source was just outside them: the advisor reads only indoor VOC and cannot tell
  an indoor from an outdoor source (there is no outdoor VOC input). After the reopening the index fell from 260 to 188 (15:56), 140
  (15:58), 115 (16:00) and 87 (16:02), a time constant of about 6 to 7 minutes, the room's own air-exchange speed (the same as CO2): the
  vapor was in the air, not stuck on the surfaces, and the verdict returned to `NEUTRAL` at 15:54. It then held at 85 to 96, above the 34 to 53
  seen before, while the window air still smelled of the agent from the wet and drying soffits and frames. The user suspects the vapor moves up
  through the house like heat and gathers in the office, the highest point; that fits the stack flow described above and would make the office the
  last place the infiltrating air passes. A sensor downstairs (the planned Great Room unit) would show whether the vapor arrives there first,
  and by how long. Options for the advisor, none built: a manual "outdoor chemical work" hold that suppresses a VOC-driven `OPEN` for a set time;
  comparing the office VOC with a second sensor; or leaving it to the occupant, who knows when the house is being washed.

- **Possible VOC sources: the garage and cooking (open question, 2026-10-23, from the user).** The garage is directly under the office. When
  the truck starts, its exhaust enters the garage before the user drives out and closes the door; on 10-20 the user came home about
  17:37, when the VOC went from 34 to 485 in eight minutes, with the engine running only 10 to 20 seconds in the garage. A cold-start puff is rich
  in unburned fuel vapor and the sensor is very sensitive to hydrocarbons; the slow fall (a time constant near 25 minutes) fits closed
  garage air seeping up through the floor and the gaps around ducts, and the stack effect pulls air in at the low points of the house, the garage
  included. On 10-23 there was also water with cleaning agent inside the garage doors, which smelled of it, under the office. Against this:
  the NOx index did not move (it is relative and the amount reaching the office may be tiny) and CO2 and PM stayed flat on 10-20; Home
  Assistant records no garage entry (the garage lights run on a schedule; the only manual presses are on 10-17 and 10-21). Cooking is the
  other candidate: the user cooks in the early evening, some days about 17:00 and some about 21:00, on an induction stove top (no combustion
  products, but heated oil and food give off VOCs); of the 11 episodes of VOC at 250 or more since 10-01, eight began between 19:05 and 22:40,
  two in the afternoon (10-06 14:03, 10-12 15:39) and one at 17:37 on 10-20. Not enough to separate them: the user will note arrivals,
  departures in the truck, and cooking and cleaning times for a while, to line up with the VOC.

- **Smoke in the room, and a cooking test (2026-10-24, times and setup from the user).** At about 18:49 local, brief smoke in the room (before
  the cooking): PM0.3 went from about 1,090 to 15,802 per dL, PM2.5 from 4.9 to 98.9 and PM10 to 130.6 in about two minutes (18:51), while VOC
  moved only from 107 to 118; the counts fell back with a time constant near 7 minutes and were at the 1,200 baseline by 19:30. The advisor
  said `OPEN` (`indoor PM2.5 66.9`) at 18:52 and `NEUTRAL` at 19:08. Cooking skirt steaks and chicken in a grill pan on the induction stove
  top, about 19:45 to 20:30, with the kitchen window open and the downdraft exhaust fan (ducted outside, under the kitchen window) on auto,
  running while the unit was on: PM0.3 rose from about 1,130 to 1,900 (peak 1,976 at 20:27, about 70%), PM2.5 from 5.4 to 8.7, PM10 from
  6.5 to 13.5, CO2 stayed at 438 to 447, and VOC stayed at the 112 baseline for about 20 minutes, then climbed from 20:03 (152 at 20:06, 264 at
  20:18, 305 at 20:30, probably as the pan and oil heated) and fell to 142 by 21:00. The advisor said `OPEN` (`VOC index 251`, severe) from
  20:19 to 20:45. The office is two floors above the kitchen, so cooking reaches it through the stairwell even with a window and a ducted
  fan; the fan also depressurizes the house a little, and with the window shut the make-up air would come from other leaks, possibly the garage
  below the office (not tested). The exhaust outlet sits below the open kitchen window, so some of the exhausted air may come back in
  (not tested). Compared with the 10-20 VOC event (34 to 485 in about eight minutes with no particle change), cooking gives a slow VOC rise
  (about 25 minutes) together with a particle rise, so the 10-20 event does not look like cooking; the garage, a cleaning product or an aerosol
  remain the candidates. A kitchen-fan-on or cooking time next to a VOC spike with no particles would be worth a closer look.

### The DST review (2026-11-01)

Done on the day of the change, from the per-minute HA export (49,700 minutes from 2026-09-28) and the engine's own logs
(22,000 rows from 2026-10-08, 160 verdict events).

- **The change itself.** The suite ran through the fall-back hour (07:00Z). Every timestamp the engine uses is epoch seconds, and it
  showed: no gap marker, no bad dwell (the 10-minute dwell is exact on both sides), no spurious trend or notice, and the HA export's
  `utc_time` is continuous. One thing to know when reading the exports: `local_time` repeats for the 01:xx hour (once in CDT, once in
  CST), so anything that joins or sorts these files must key on `utc_time` or `epoch`, never on `local_time`. The two "offline" gaps in
  the verdict log (10-31 05:56Z to 15:49Z, 11-01 09:58Z to 18:08Z) are the suite being closed, not the clock.
- **CO2.** One minute at or above 1000 ppm in 34 days (1004, 10-02), 75 minutes at or above 800 and 6 at or above 900. Since 10-17
  the office has not passed 579 ppm on any day. `co2_enter` (1000) has therefore never been the deciding rule. A line at 800 would
  have been crossed in eight short episodes (09-28, 10-02, 10-07 twice, 10-08, 10-15 three times), the longest 29 minutes, the
  highest 1004, and none since 10-15.
- **VOC.** 17 episodes of 250 or more (1,037 minutes of 49,700). Two thirds of those minutes fall between 20:00 and 24:00 local, a
  smaller group in the afternoon (13:00 to 18:00), none between 02:00 and 13:00. Only 23% occurred while the AC was cooling (the AC cools
  15% of all minutes), so the AC is not the cause. The hour-of-day pattern says when, not what; the garage, cooking and cleaning
  remain separate candidates. From 10-20 to 10-31, seven VOC episodes produced an `OPEN` verdict (`Open windows: VOC index 250` or more).
- **Humidity.** One `CLOSE humidity` event since the log began (11-01, 70%). Indoor RH reached 73% on 10-03, 10-04 and 10-07, before
  the log began, and has been at most 68% since, apart from today.
- **Notice detector replay.** The PM and VOC notice rules, run over all 49,700 per-minute rows, give eight notices in 34 days: seven VOC
  and one PM (the 10-24 smoke puff). Each falls inside one of the 17 VOC episodes above (the PM one is the 10-24 smoke puff); the
  slow 10-23 VOC rise (the power wash) did not trigger one. Four VOC notices ran to the 60-minute cap (episodes longer than an hour).
  No notice fired outside an episode.
- **Trend columns.** Hour-over-hour, CO2 reads `0%` or within 10% 94% of the time; PM2.5 reads `0%` 79% of the time; VOC is the noisiest
  (30% `0%`, 10% beyond 50%). Day-over-day the particle columns are large far more often (PM1 and PM10 beyond 50% about half the time,
  PM2.5 30%), because the room is near zero most of the time and small absolute changes are big percentages. The noise floors work;
  the large numbers are real changes against a small base, not noise.
- **Outdoor PM2.5.** At 9 ug/m3 or more (`pm_enter`) in 42% of samples, at 12 or more in 19%, at 35 or more never (maximum 24.7). With
  the 55 to 85 F band this makes `CLOSE advisory` the verdict for 51% of the time (11,150 of 21,965 rows): 6,631 rows by PM alone,
  1,956 by temperature alone, 1,220 by both and 1,343 by neither of those (other advisory reasons; not broken down).
  The 9 ug/m3 line is the top of the EPA `Good` band (AQI 50); it is the largest single input to how often the advisor says "keep
  closed".
- **The first real weather-rule night (10-31 to 11-01).** Rain with the wind toward the windows, then a thunderstorm: eight hard
  `CLOSE` events, thunder reported 11 minutes ahead by the TAF, then `thunderstorm now`. The wind was from the east all night (METAR
  70 to 110 degrees, OpenWeather 60 to 120), which is 70 to 110 degrees off the south-facing windows: exactly on the
  `wind_side_deg` line (90). The verdict moved between `CLOSE` ("rain with the wind toward the windows") and `NEUTRAL` ("raining: a
  wind shift could blow rain in") three times in five hours (04:59, 08:00 and 08:49Z), each switch held at least the 10-minute dwell,
  so the display never flickered. No real bug; it is what a wind along the facade looks like at a hard 90-degree edge.
- **Decisions (2026-11-01).** `pm_enter` set to 12 in the author's live profile (`[advisor.thresholds]`; the shipped default stays 9) to
  see how it works out: it is one number used both for the outdoor PM2.5 that blocks `OPEN` and for the indoor PM2.5 that asks for it,
  so both moved, and `pm_leave` stayed 6. `co2_enter` stays 1000, `wind_side_deg` stays 90. The user, at the desk, saw the storm
  alert and used it to open a radar view; rain coming in through windows left open is the case the weather rules are for.
- **Not done:** no NWS air-quality product has been seen yet (the first live one will test rule 1a), and neither summer heat and
  humidity nor winter cold has been tested.

### A glass cleaner and leaf blowers (2026-11-03)

Two VOC events on one day, both with the office windows in known states (the user's notes are in `window_events.txt`).

- **Foam glass cleaner on the bathroom mirror, about 01:15 local (07:15Z), windows fully open, ceiling fan low.** VOC went 39 to 175
  to 465 in two minutes and peaked at 488 at 07:22Z; the index tops out at 500, so the peak may have been clipped, and the plateau
  of 484 to 470 until 07:27Z is partly the sensor's range, not the room. PM2.5 stayed at 3 to 5 and PM0.3 at 1,100 to 1,500 although
  the user saw mist: the sensor responded to the vapor and not to the droplets. This is the same signature as the 10-20 event (34 to
  485 in eight minutes, no particle change), which a spray cleaner now explains better than the garage or cooking. The user
  partly closed the windows (about 50%, fan low) at about 07:29Z because of a chance of rain (CO2 460 to 495 at 07:30Z). From the
  488 peak: 300 at 28 minutes, 244 (half) at about 34, 150 at 49, 105 at 68 (and flat there for 20 minutes), 60 at 2 h 19 min. The floor
  was 24 to 38 before the event with the windows fully open and about 60 afterward with them half open.
- **Leaf blowers next door, morning.** The user smelled exhaust and closed the office windows at about 08:00 CST (14:00Z) and
  opened them fully at about 11:00 CST (17:00Z). VOC began to rise at 13:30 to 14:00Z (43, 57), reached 181 at 15:00Z and 294 at
  15:15Z, and fell to 147 by 16:50Z. While the windows were closed PM2.5 and PM0.3 fell (PM0.3 from about 1,250 to 570) and CO2 crept up
  (421 to 484): less outdoor air coming in, the occupant breathing, and an outdoor VOC source leaking through the closed windows.
  Within 10 minutes of opening them VOC fell from 147 to 65. The provider was off from 07:41Z to 16:59Z, so no verdict was logged;
  the VOC level alone was at or above the 250 `OPEN` line from about 15:12 to 15:40Z, with the cause outside the window.
- **What it shows.** The advisor reads indoor VOC only, so an outdoor source (exhaust, cleaning, spraying, painting) next to the windows
  makes `Open windows: VOC` point the wrong way, as the open item on outdoor chemical work already says; this is the first measured case.
  It also cannot tell whether the windows are already open (during the cleaner spike they were), which a window contact sensor would fix.
  Neither is built. Particles do not help: the sensor's PM channels show neither exhaust nor spray vapor.

### Where the sensor sits, and what a vent does to it (2026-11-07)

- The user says the AirGradient is under a ceiling vent, with a plastic inlay on the top shelf that probably blocks direct airflow onto
  the unit (this replaces the 10-18 note that put the register 8 to 10 feet away). On 11-07 the heat came on and the windows were
  closed at about 06:30 CST; the Cave thermostat went to heat at 06:34:40. The office sensor read 61.7 F at 06:30 and 75.1 F at 07:00
  (the `ac_heating` flag set from about 06:40) while the Cave thermostat's own reading was 67.5 F; by mid-morning, with the vent off,
  the sensor was back to 65.5 F. RH fell from 58% to 43% over the same half hour.
- What it affects: RH (the humidity trip at 70% and the 60% need) moves opposite to the air's temperature, so warm supply air makes
  it read low and cold AC air near the sensor would make it read high; the dew point barely changes, so the dew-point-rise leg of the
  trip and the "drier outside" comparison are the sturdier inputs. The free-cooling need (`cool_indoor` 78 F) needs the indoor
  temperature above 78 F and could be hidden by cold AC air at the sensor; the AC has not run since this was noticed, so that is
  unmeasured. CO2, VOC and particles are not affected.
- To do when the AC runs: compare the sensor's temperature to the Cave thermostat's during cooling cycles and decide whether the
  `cool_indoor` rule needs a different input (the thermostat reading is already in the HA export).

### Evening particle bursts and the soldering setup (2026-11-08)

- With the seven-day HI and LO on the panel, the week's PM0.3 high stood out: three evening bursts, Tue 11-03 20:07 to 21:25 local (77 minutes at 2,000 or more, peak 4,133), Wed 11-04 at 20:41 (4 minutes, 2,868) and Fri 11-06 at 20:27 to 20:32 (6 minutes, peak 4,159 with PM2.5 23.9, PM10 42.7 and PM1 21.8, VOC and CO2 unchanged; PM0.3 387 to 4,159 and back to 742 within 20 minutes). The
  10-24 cooking test peaked near 1,900 PM0.3 and 8.7 PM2.5. The bursts are 2 to 4 times larger, short, and all fall between 20:00 and 21:30; the data does not say what caused them.
- The user has set up a soldering station in the office (moved from the Cave exercise room) and names soldering smoke, or other smoke, as candidates. The date of the move is not recorded, so the three bursts are not attributed. A soldering session with a VOC rise of its own (flux) and
  particles together would be a new signature, to compare with the cleaner (VOC only) and the leaf blowers (VOC only) in the observations above.
- Checked on 2026-11-10 against the thermostat exports and the other evenings. The user does not remember an event at those times and says anything substantial would have been mentioned.
  - The furnace is ruled out. The user's point: the first runs of the heaters give off a smell that fades and does not return. None of the three thermostats was heating at the burst times (the Cave thermostat in the office did not run at all between 10-27 and 11-07; the Main
    zone did not run on the evenings of 11-03 to 11-05; the bedroom zone ran once on 11-06, at 23:08, nearly three hours after the peak). The sensor's response to a first run is a VOC rise with no particle change: on 10-27 at 16:08, the first run of the season for the Cave thermostat
    (the Main zone started the same minute), VOC went from 34 to 106 within 12 minutes and to 186 by 16:50 while PM0.3 stayed at 520 to 720 (1,100 before) and the sensor climbed from 74 to 79 to 81 F; on 10-18 (the first run of the Main and bedroom zones) VOC went from 34 to 47; on 11-07 at 06:34
    (the Cave thermostat's first run in 11 days) VOC stayed between 109 and 125. The bursts of 11-04 and 11-06 were particles with VOC flat.
  - The three peaks fall within 14 minutes of each other (20:27, 20:28, 20:41), and the maximum on 11-05 is at 20:48 (1,004, small). Nothing since 11-06 has been larger than 1,386 (11-09, 18:17).
  - The cool evening air entering through open windows is not what separates these nights: outdoor air was cooler than indoor on almost every evening since 10-16 (by 6 to 30 F) without a burst, including 11-05 (12 F) and 11-07 (30 F). Indoor PM2.5 at the peaks (15, 16 and 23) was well above the regional outdoor value
    (8.1, 3.8 and 3.2), which points to a source near the house, indoors or next door. A neighbor's fire or a local plume would not show in the regional AirNow value.
  - Still unattributed. If another burst comes, the useful facts are the time, what was going on in or near the house, and whether the windows were open.

### An open window can be an exhaust, not an intake (2026-11-09)

- The office windows were opened at 09:57 CST in calm air (outdoors 58 to 63 F, humidity 72 to 62%, PM2.5 11.5 to 12.4), fan on low. After 50 minutes the indoor sensor showed no outside air:
  CO2 stayed at the house level (590 before, 609 at 10:00, 581 at 10:44; outdoor is about 420), indoor PM2.5 stayed at 2 to 3 while the outdoor value was 4 times higher, and the temperature rose from 64.0 to 68.8 F between 10:08 and 10:30,
  with the outdoor air at 58 to 63 F.
- The Main (downstairs) thermostat was heating from 09:58 to 10:24; the Cave thermostat, upstairs, did not engage, so no vent heat reached the sensor (the user's point). The office sensor began to rise about 10 minutes after the Main zone started and peaked about 6 minutes
  after it stopped. The user's explanation: with the office windows open, warm air from downstairs rises through the house and leaves through them (a stack effect), so the office is flushed with house air, not outside air. The make-up air then comes in somewhere else, through leaks or other windows,
  not through the office window (the other windows are kept closed). The data fits; it cannot show the path itself.
- The user adds that this is how they have heated the office for years: one window, partially open, gives the warm air from the downstairs main unit an exhaust point and starts the flow of heat into the office. A window opened in the heating season is therefore sometimes for heat, not for air, and
  a partly open window is enough for it.
- What it means for the advice: in the heating season, with the downstairs zone running and only the office window open, an `OPEN` verdict for CO2 or VOC may not deliver outside air to the room. The sensor can show it afterwards (CO2 not falling toward the outdoor level, indoor PM not following outdoor PM). Per the scope of the advisor
  this is recorded as an observation, not a rule: the advisor cannot see the windows, the downstairs zone's effect on airflow or the make-up air path.

### Dry indoor air: no rule for it (2026-11-14)

- Every humidity rule in the advisor looks for too much moisture (rule 2's trip at RH 70, or 66 with a dew-point rise of 4 F in 30 minutes, and the "drier outdoors" comparisons). Nothing looks for too little. In the first cold spell of the year (outdoor dew points near 30 F, 11-13 and 11-14) the house dried out:
  the sensor read RH 33 to 51% on 11-13 and 34 to 52% on 11-14, with the dew point at 43 to 48 F. The sensor's RH reads low while the ceiling vent heats it (68.8 to 74.8 F at 12:12 on 11-14 took RH from 41% to 35% with the dew point flat at 44 to 45 F); the dew point
  is the steadier number, and 44 to 45 F at the room's 70 F is about 38 to 41% RH.
- The user's comfort line: when RH drops to the 30% range they have to use moisturizing lotion, or the skin dries, cracks and itches.
- A shower (about 13:10 to 13:45 on 11-14) took the dew point from 44.5 to 52.5 F (RH 40 to 52%). The user opened the window at 13:53 CST with outdoor air at 52.9 F, RH 46% (dew point about 33 F); in 3 minutes the dew point was down to 48.3 F and VOC from 300 to 194.
  An open window on a cold dry day removes the shower's moisture and then keeps drying the room, a drawback the advisor does not see (the verdict was an advisory `CLOSE` for the outdoor temperature only).
- Recorded as a gap, not a rule (per the scope of the advisor). The user's idea for the next conky suite: an advisory that indoor RH is low, shown in the separate area for advisories and things worth a look, not in the hazard banner. A dew-point reading (or RH
  at the room's temperature) would be the better input than the sensor's RH while the vent heats the sensor.
- Duration matters more than a single low reading (user, 2026-11-18): the skin dries when RH stays under 40% for a long time, and one reading in the 30s is not enough. How long it takes is unknown (the user guesses it could be as much as 24 hours), so a future advisory
  should count hours under a threshold over a rolling window rather than react to the instantaneous value. The sensor's RH gives these hours per day under 40%: none from 11-05 to 11-12, then 5.8 (11-13), 11.6 (11-14), 14.8 (11-15), 12.1 (11-16) and 8.2 (11-17,
  with the humidifier running from the morning). The first dry-skin report (11-14, about 13:50) came after about 16.6 hours of cumulative time under 40%, the first such hours in over a week. That is one data point. The user expects more than 10 hours a day under 40% for two or more days
  in a cold spell, and will report when the skin dries so the threshold (hours, window length) can be set from several cases. A humidifier on some days, and the vent heating the sensor, both change the count; a dew-point-based RH at the room's temperature would be steadier.

### Window state and how long an opening takes (2026-11-19)

Prompted by a look at another project (ClimateAdvisor, a Home Assistant integration that schedules the thermostat; it has no humidity, dew point, VOC or PM logic). Two of its ideas fit this advisor, which stays advisory only and decides on comfort and air quality, not energy cost.

- The first clean flush with the `windows_open` helper (humidifier off, office windows opened about 11:15 to 11:20 CST, helper on at 11:22:31, outdoor 72 F, dew point about 52 F, RH 49%):
  - CO2 538 to about 405 ppm, VOC 201 to 28, PM2.5 about 10 to 3 and PM10 about 15 to 4 were at their floor by about 11:50, 30 to 35 minutes after the opening.
  - Dew point (47.4 to 51.8 F) and temperature (68.5 to 71.8 F) took 45 to 60 minutes to reach the outdoor values.
  - Rule of thumb for now, to be confirmed: about 30 minutes for CO2, VOC and dust, about 60 for temperature and humidity.
  - This is one clean event; earlier ones have only hand-noted times. A duration goes into the advice only after several logged openings (wind, the indoor to outdoor gap and which windows are open will all move it, so a range is likely).
- The stop signal is better as convergence than as a time: close or stop advising `OPEN` when indoor CO2 (and VOC) is within a small margin of the outdoor-driven floor, which the advisor can already see. A duration then becomes a hint in the text ("about 30 minutes for the air, about an hour for temperature and humidity"), not the rule. The margin is not chosen yet.
- Window state: the advisor cannot see whether the windows are open (see the Open Items). The helper is not a live input. The export reads a snapshot of the HA database at boot and once a day, and the toggle is tapped 2 to 7 minutes after the real opening. It stays ground truth for scoring, not an advisor input.
  The advisor should infer an opening from the air: a CO2 or VOC step with the indoor dew point and temperature moving toward outdoor (as at 11:20 on 11-19). The inference cannot tell an open window from other ventilation, so scoring it against the helper's events is the way to tune it.
- User's refinement (2026-11-19): do not poll for the toggle all the time. When the data shows a clearing trend, poll for the window state then, to get an accurate reading. That needs a way to read HA's state on demand, which the engine does not have today (see Open Items); until it does, the analysis uses the helper's recorded events after the fact.
- What window state would allow: no `OPEN` banner while the windows are already open, a "close now" notice when the outdoor air turns worse than the indoor air, and waiting out the settling period before judging the effect of an opening. Per the scope of the advisor these are advisories, built only after the logged openings show the inference is reliable.
- Not taken from ClimateAdvisor: forecast-based day classes, pre-heat and pre-cool, time-of-use and energy cost, learned house models, controlling the thermostat. Taken as ideas to score, not rules: auditing the advisor's own verdicts against what the air did afterward (log misses, do not write rules from them).
- A "close by" time was considered and dropped (user, 2026-11-19): the existing `CLOSE` verdicts for AQI, smoke and NWS/OWM events already cover the cases that matter, and a time-based nudge would be a second source of close advice.
- Idea instead, not built (user, 2026-11-19): when a `CLOSE` warning fires, look at the window toggle once and change only the wording: `Close windows - <event>` when open, `Keep windows closed - <event>` when already closed, the current text when the state is unknown. The verdict does not change. Constraints: the alert line is 29 characters or fewer, so long event names need the shortening the existing alert lines use; the toggle is manual, so a forgotten tap gives the wrong wording (low harm).
  How the engine would get the state is open: a pull triggered by the core at that moment, or the HA side writing a small JSON (window state, timestamp) when the event conditions exist, for the engine to read. The HA-side file avoids giving the engine HA access, but where HA can write and the engine can read is not checked, and a stale timestamp must count as unknown. (The HA-side "now" file for this is designed in `airgradient-provider-design.md`, Open Items, 2026-12-09; gated on the next widget's sketch.)

### What the sensor's own calibration does to the readings (2026-11-20)

Prompted by the AirGradient firmware (status.json shows 3.7.1 on 2026-11-20; the HA firmware entity's history shows the unit went from 3.7.0 to 3.7.1 at 18:45 CST on 2026-11-14, not on 11-20; the 11-20 13:32 entry in HA's activity log is the integration reloading when the user enabled the diagnostic entities, and shows "up to date") and by the unit's disabled diagnostic settings: NOx index learning offset, VOC index learning offset and CO2 automatic baseline calibration (ABC). The points below come from how these sensors are generally documented, not from this unit's settings, which have not been read yet.

- The VOC and NOx indexes are relative, not absolute. The Sensirion algorithm learns what is normal for the recent past and calls that 100 (VOC); the learning offset is the time constant of that adaptation (the library default is 12 hours; past events are forgotten after about twice the constant). The unit's values, read from HA on 2026-11-20 after the user enabled the diagnostic entities: VOC and NOx learning offset 120 hours (5 days) each, CO2 automatic baseline duration 8 days.
  The user set these at the unit's initial setup (some are defaults), so they are the values the whole data set, and the advisor's VOC thresholds, were collected under; the firmware update did not set them. HA recorded the values only from the moment they were enabled, so there is no history, but there is no sign of a change either. Whether the update changed anything else in how the indexes are computed is not known.
  With a 5-day constant the baseline is dominated by the last week or so, which was mostly a closed room with the humidifier (11-14 to 11-18); it is not a 12 to 24 hour memory. VOC sat at 82 to 124 on the night of 11-19 to 11-20 with the windows open, and fell to 12 to 18 at midday (27 to 35 on the 11-19 flush); those numbers mean "compared with the learned baseline", not absolute levels, and the
  readings so far are not fully explained by it.
  Comparing VOC (or NOx) across days is shaky when the window pattern changes. The advisor's use of VOC (a rise against recent hours, with the 250 line) is the use it measures best. This also weakens the earlier reading that VOC tracks the dew point: the closed room and the running humidifier set the baseline too.
- The CO2 sensor's ABC assumes the lowest reading of each period (typically 8 days) was outdoor air at about 400 ppm. Outdoor CO2 is more likely 420 or higher, so a floor of 378 to 382 ppm (the 7-day low shown by the widget was 378 at 13:09 on 11-19) can mean the sensor reads 30 to 50 ppm low at the bottom. No advisor threshold is near that (the `co2_enter` candidates are 800 to 1000), but a low reading does not mean air cleaner than outdoors.
- A firmware update, a change of the learning offsets or a change of ABC would start a new series for VOC, NOx and possibly CO2; the readings around such a change are not comparable with earlier days. Leave the settings alone while the window and humidifier data is being collected.
- The 11-14 update restarted the VOC algorithm (checked 2026-11-20 against the 1-minute export). The unit was gone for one minute at 18:46 CST; VOC read 118 before it, then 9, 48, 72, 87, 95 and about 100 by 18:55, the start-up ramp of the index, with the dew point flat at 45 F. NOx showed no restart (1 before and after), and CO2 was continuous. The VOC baseline has been relearning since, with a 5-day constant, from a period that was mostly dry (dew point 42 to 45 F on 11-15 to 11-18).
- Before and after at the same dew point is not a clean comparison. The VOC median by dew point was 43 (42 to 44 F) and 64 (44 to 46 F) before the update and 80 and 128 after, with no humidifier running in the first 40 hours after it, but the pre-update samples at those dew points come almost entirely from the cold spell of 11-13 and 11-14, so the samples are few and differ in other ways.
  Daily VOC maxima were 250 to 488 before and 191 to 359 after (11-15 to 11-20), so the 250 line has not been shown wrong. Treat 11-14 18:46 as a break in the VOC series, and look again once the baseline has had a week.
- Within the data after the update, at the same dew point the window state matters most and the humidifier little. At 44 to 46 F: closed room with the humidifier on 139, humidifier off 119, windows open 56. At 46 to 48 F: humidifier on 162, windows open 88. At 48 to 54 F with the windows open: 62 to 94. At 42 to 44 F, humidifier on 86 and off 93.
  The closed room, not the humidifier or the moisture, is what VOC follows, which matches the sensor's index being relative to a baseline learned mostly in a closed room. NOx stayed at 1 to 3 in every closed-room day on either side of the update and rose to 5 to 10 only with the windows open (11-19 and 11-20, dew point 48 to 54 F), which looks like outdoor air.
- Reading the settings without USB: HA's AirGradient diagnostic entities (disabled by default) record into the HA database once enabled, so the export could carry them. Whether the unit's local server publishes its configuration has not been checked.
- Data quality before mid-October (user's account, 2026-11-20): the unit used to roam to the Great Room AP, too far for a steady signal, and sent missing or mismatched data. The user blocked its MAC on the Great Room and Closet APs (date not remembered, before the 10-25 12:14 config backups) and it has stayed on the Office AP since, or is offline; it cannot roam. A second cause was a loose power plug on the Office AP, replaced with a MeanWell unit
  (probably 10-31 at 15:42, the 3-minute gap; the Closet and Great Room units about 11-11 23:33). The 1-minute export shows about 24 gaps (including about ten on 10-12 and the unit reboots on 10-12 and 10-13) from 09-28 to 10-31, then one unexplained 3-minute gap (11-11 23:32) and the 11-14 firmware reboot, plus a one-minute gap near 03:02 on most nights that is not power.
  The first observations behind the rules, and the seven-day replay (10-06 to 10-15), were collected in the unstable period; missing minutes are visible in the data, mismatched values are not. Analysis since late October is clean.

---

### The humidifier, the activity helpers and window state (2026-12-18)

Prompted by a dry spell: indoor RH under 40% for 17 hours (dry skin; the user ranks humidity above the particle reading), outdoor 48 F with a 32 F dew point, the humidifier running, indoor PM2.5 about 17. The verdict was `BRIEF`, reason "Air out briefly (5-10 min): indoor PM2.5 17.2; but outdoor 48F". The only drawback it could name was the outdoor temperature; it did not see that the room was dry, that the outdoor air was drier still, that the humidifier was the likely source of the particles, or whether the windows were already open. Design only, nothing is built.

What changed since the 2026-11-19 section: the helper is no longer tapped "late relative to a daily snapshot". The 30-hour extract reaches this machine within about 5 minutes (since 2026-12-10), and it carries the humidifier plug's watts, the window helper and the two activity helpers (vacuuming, chemical cleaning). The 2026-11-19 caveat that window state "is not a live input" is superseded for the advisor; what remains is the human lag of tapping a helper (minutes) and the 15-minute freshness limit below.

**Inputs.** The newest sample of each, from the extract, each valid while its extract is no more than 15 minutes old (the widget's own limit; older or missing is "unknown" and the advisor behaves as it does today):
- Humidifier plug watts; "on" above `hum_on_w` (10 W; the same threshold the ENV widget's HUM strip uses).
- The window helper (on = open).
- The vacuuming helper, and the time it last went off.
- The chemical-cleaning helper.

**1. Humidifier on.** The goal while it runs is indoor RH above 40%. Evidence that it raises the particle counts, unevenly (PM2.5 median 7.3 on against 2.8 off; per-run rises from nothing to +14; see `env-widget-design.md`, Open Items) is not evidence that the particles are a hazard.
- A need list made only of PM2.5 is not a reason to air out while the plug is on. The verdict is `NEUTRAL` and the reason says why: "Indoor PM2.5 17.2, RH 41%: humidifier on, keep windows closed". It does not raise the alert banner (the existing alert visibility rule: only need-based `OPEN`/`BRIEF` and hazard or humidity `CLOSE` show).
- The hold has a ceiling: above indoor PM2.5 35 (a value to be set; the outdoor hazard line is 35.5) the particles count as a need again, humidifier or not.
- A CO2 or VOC need is unchanged. `BRIEF`/`OPEN` as before, with the humidifier noted ("humidifier on") so the occupant sees why airing will cost humidity.
- Outdoor air wetter than indoor air (outdoor dew point at least `dp_margin`, 2 F, above the indoor one) while the plug is on and indoor RH is under 40%: opening would help the humidity, so say so: "outdoor air is wetter".
- Compare dew points, not RH (the rule the advisor already follows). The 12-18 case shows why: outdoor RH was about 55% against indoor 41.6%, and still outdoor air at a 32 F dew point would pull the room's dew point (41.7 F) down, to roughly 25% RH at 66 F. A statement that "outdoor RH is higher, so open" would have been wrong.
- If the humidifier's particles turn out to be minerals or tank water (the fresh-water and distilled-water test is pending), the hold stays but matters less. The plug watts are the only signal; the advisor does not try to tell mist from dust.

**2. Window state, wording only.** The verdict class does not change; the words do, from the helper's state:
- Need present, windows closed: "Air out briefly..." as today.
- Need present, windows open: no `OPEN`/`BRIEF` banner; the reason says "windows open" (the need is already being met, and the effect takes about 30 minutes, see 2026-11-19).
- Hazard `CLOSE` (smoke, NWS, storm, rain) with windows open: "Close windows - <event>"; with windows closed: "Keep windows closed - <event>" (no banner needed). Unknown state: today's text. The 29-character alert limit applies.
- A forgotten tap gives the wrong wording, with low harm.

**3. Activity helpers.**
- Vacuuming on, and for 15 minutes after it goes off: the PM need is held, since the dust halves in 3 to 4 minutes and reaches baseline about 15 minutes after the vacuum stops (11-20: 205 to 223 W on the humidifier's plug, which the central vacuum was plugged into that afternoon, so the plug watts are not a humidifier signal then; the helper marks it). CO2 and VOC are unchanged.
- Chemical cleaning on: nothing is suppressed. A VOC need after cleaning is the one the user wants to hear about, and with the windows closed the advisor says to open them. (The carpet foam cleaner added about +85 VOC, back to baseline in about 2 hours.)
- The ENV Watch Log already marks the tag (`TAGGED`); this adds the use of the same toggles by the advisor.

**4. The door.** Not tracked, and not planned: a helper that must be clicked every time is easy to forget. The user will keep the office door mostly closed while the humidifier runs (an open door defeats the humidifier, and the 12-17 and 12-18 runs showed the same plug, at the same wattage, holding PM2.5 near 9 with the door open and near 18 with it nearly closed (baseline about 3); the user confirms 12-18 was the only day with the door mostly closed, every other run had it fully open). A smaller air volume means CO2 climbs faster, so the existing CO2 need (`co2_enter` 1000) is the check on a closed room; CO2 was 557 at the time. A door contact sensor would remove the clicking and is the one possible hardware step, not recommended before the next few days of data.

**5. Dry outdoor air as a drawback (agreed by the user, 2026-12-18).** When indoor RH is under about 40% and the outdoor dew point is at least `dp_margin` below the indoor one, add a soft drawback ("outdoor air is drier") to the verdict. It would soften `OPEN` to `BRIEF`; severe CO2 or VOC would still say `BRIEF`. This is the mirror of the existing "outdoor air is more humid" drawback and needs no new input; it works with the humidifier off as well, and closes part of the gap recorded in "Dry indoor air: no rule for it" (2026-11-14). Not built.

**Scope.** Advisory only, as before: one new weight (humidifier), one wording change (window state), one hold (vacuum) and one soft drawback (dry outdoor air). No rule changes a hazard `CLOSE` into anything softer.

**Acceptance cases to add when built:**
- Plug 17 W, indoor PM2.5 17, CO2 560, VOC 94, RH 41: `NEUTRAL`, reason names the humidifier.
- The same with CO2 1100: `BRIEF`/`OPEN` as before, with the humidifier noted.
- Plug 17 W, PM2.5 40: the particle need returns.
- Plug 0 W (or extract more than 15 minutes old): today's behavior.
- Windows open, need present: no `OPEN` banner; hazard `CLOSE` reads "Close windows - ...".
- Vacuuming off 10 minutes ago, PM2.5 12: held; at 20 minutes: need as normal.
- Chemical cleaning on, VOC 300: `OPEN`/`BRIEF` as normal.
- Outdoor 48 F at 55% RH (dew point about 32 F), indoor 66 F at 41.6% (dew point 41.7 F): "outdoor air is drier", not "wetter".
- Indoor RH 36%, outdoor dew point 10 F below indoor, need is PM2.5 only, humidifier off: `BRIEF` with "outdoor air is drier"; with CO2 1600 the verdict is still `BRIEF`.
- Indoor RH 45%, outdoor drier: no dry-air drawback.

**Order.** After the fresh-tap-water and distilled-water runs, so the hold's wording reflects what the particles are: window-state wording first, then the humidifier weight, then the dry-outdoor-air drawback, then the vacuum hold.

## Open Items

- Thresholds are defaults. The DST review (above) found the VOC 250 line, the humidity thresholds and the notice rules sound for this
  autumn, and `co2_enter` and `pm_enter` as the two candidates to change; the user decides. A different season (hot, humid summer;
  cold winter) is still untested.
- The outdoor rules (humidity with drier outdoor air, free cooling, AirNow PM comparisons, pollen weighing) have had only a
  few weeks of real conditions, mostly mild, dry autumn days; a hot, humid summer and a cold winter are untested.
- AirNow's overlay was usually empty in the air cache until 2026-10-07: the air provider took
  AirNow's `RawConcentration = -999` (not yet available) instead of `Value` and discarded the newest
  hour. Fixed in `fetch_air.sh`, with `max_age_sec = 7200` in the example profile (see
  `env-provider-status.md`). The provider also picks the nearest monitor per pollutant now.
  `pm_source` is `owm` only when AirNow has nothing under 2 hours old.
- NOx index (1 to 6 all week) is not used; it is logged by the provider design but never
  approached a level worth an alert.
- Pollen stays on the static seasonal curve unless a live source becomes free and accurate
  enough to justify the change; that would be a new core provider domain, not part of `air`.
- `pollen_mem_v1.csv` and `pollen_mem_v2.csv` disagree on mold (v1 peaks earlier and
  declines sooner); the advisor reads v2, the same file `env.lua` reads.
- A window contact sensor and `hvac_action` from Home Assistant would let the advisor say "close the
  windows" only when they are actually open, and allow a "windows open while the AC is cooling"
  alert. The engine still has no live Home Assistant access, but since 2026-12-10 the 30-hour extract (provider document) brings
  the window helper and `hvac_action` to this machine within about 5 minutes. The advisor does not read them yet: the wording by
  window state is not built (see "Window state and how long an opening takes", 2026-11-19, for how late the helper is tapped). The design for the window wording, the humidifier weight and the vacuum hold is in "The humidifier, the activity helpers and window state" (2026-12-18).
- Outdoor chemical work (cleaning, spraying, painting) next to the windows makes a VOC-driven `OPEN` point the wrong
  way, because the advisor reads only indoor VOC. The 2026-11-03 leaf-blower morning is the first measured case (see the observations). Options (a manual hold, a second sensor, leaving it to the occupant)
  are in the observations; none is built.
- The weather rules read the METAR, the TAF and OpenWeather's condition code, which describe an airport or a model cell,
  not the house; the window direction is a single setting (`window_facing_deg`) while a house has windows on several sides.
- `co2_enter` (1000) never fired in the author's closed-window AC days, when the office sat at 750 to 850 ppm; a lower
  value (about 800) would have said `OPEN` earlier. The DST review found it would have fired in eight short episodes, none since 10-15.
