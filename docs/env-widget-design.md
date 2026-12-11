# ENV Widget (`gtex62-env`)

The rules of the ENV suite: what it shows, and who decides it. The data behind it is described in
[airgradient-provider-design.md](airgradient-provider-design.md) (`status.json`, `history.json`, the Home Assistant export and
extract) and [ventilation-advisor-design.md](ventilation-advisor-design.md).

Built December 2026. Where a rule differs from the build prompt it came from, the reason is given.

## Purpose

ENV is a companion suite, opened on demand when the OSA ENV panel shows something of interest. It shows the AirGradient indoor
record of the last 24 hours with the outdoor air beside it: sparklines, device strips, a log of notable changes and remarks.

**The engine gathers knowledge, the widget reports status.** The widget only reads files. Thresholds, event detection,
ranking, resampling and everything to do with Home Assistant belong to the engine. The widget chooses which rows to list,
the words, the scales and the layout. The engine has no live Home Assistant access.

| File read | For |
| --- | --- |
| `shared/airgradient/<profile>/status.json` | current readings, the advisor's result, notices |
| `shared/airgradient/<profile>/history.json` | series, strips, events, remarks |
| `shared/air/<profile>/{status,current}.json` | the `DATA` line only, same rules as OSA |

## Look

- The palettes, fonts, 8px grid, box padding and box titles of OSA, Doctor and SitRep. Colors are theme tokens only.
- 1 px lines. No transparency. No alert color: reversed text is the only emphasis.
- The data font has no lowercase and draws nothing for ``! " # & ' ; ? @ \ ` ``, so engine text passes through `upper()` in
  `lua/suite/env.lua`.
- Footer `CORE <version> // ENV <version>`.

## Layout

Frame 1080 by 688 at scale 1.00.

**Header.** Title `ENV`, date and time at the top right (`2026.12.09 // 17:03`), then:

1. `DATA //` — `NOMINAL`, or in this order of precedence: trouble with the outdoor air cache, trouble with the sensor
   (`AG STALE` after 3 minutes without a reading), the advisor's alert text, a spike or outdoor notice.
2. `SRC // AG <LABEL> | HA hh:mm` — the profile's room label and the time of the newest Home Assistant row (its date too
   when it is 20 hours old or more).
3. `ADVISOR // <reason> // SINCE hh:mm`.

**ATMOS** (left): `METRIC | DATA | VALUE`, six sparkline rows (CO2, VOC, NOX, PM2.5, TEMP, DEW), four strips (WIN, HUM, HTR,
HVAC) and a time bar. Row boundary lines run under the METRIC and VALUE cells and end at the DATA column's bars (the build
prompt had short ticks inside the plot area; dropped).

**WATCH LOG** (right, top): `TIME | METRIC | EVENT | VALUE`, 8 rows, then the key.

**REMARKS** (right, bottom): short lines.

## Values

- Top line: the current reading. PM2.5, TEMP and DEW show `indoor/outdoor`; CO2, VOC and NOX indoor only.
- TEMP and DEW follow `temp_unit` from the engine (the weather profile's units): the label, the numbers, the range and their
  Watch Log values. The data and the plot scales stay Fahrenheit. A range with a minus sign reads `-3 TO 4`.
- Second line: the **indoor** 24-hour low-high, for every row but NOX. The key says `NOW = IN/OUT  24H = IN LO-HI`.
- A number reverses only because the advisor says that input matters. The widget has no thresholds. Nothing reverses in
  shadow mode, and NOX never does.

| Number | Reverses on |
| --- | --- |
| CO2, VOC, indoor PM2.5 | `ventilation.needs` has `co2`, `voc`, `pm` |
| indoor DEW | `ventilation.latched` has `humid` |
| outdoor TEMP, PM2.5, DEW | `ventilation.blocks` has `temp`, `pm_out`, `humid_out` |

## Sparklines

- A rolling 24 hours, 288 five-minute bins, newest at the right edge with a filled square on the indoor trace. Hour labels
  sit at clock hours, so they move left with the data.
- PM2.5 uses each bin's maximum so spikes survive; the others use the mean. Dew point is plotted, not relative humidity.
- Fixed scales (`theme.atmos.rows`): CO2 300 to 1200, VOC 0 to 400, NOX 0 to 20, PM2.5 0 to 20, TEMP 20 to 100, DEW 10 to 80.
- Indoor solid; outdoor dashed (4 on, 2 off), for PM2.5, TEMP and DEW; the advisor's trigger levels dotted (1 on, 3 off), for
  CO2, VOC and PM2.5, from `history.json` `triggers`.
- A hole is drawn as a hole. After the newest sample the missing tail is hatched.
- Outdoor stretches filled from Home Assistant weather or the air provider's history are drawn like measured ones. The
  outdoor `GAP` row in the Watch Log says the engine's own record has a hole there.
- A short vertical mark crosses a trace at each of its events, including events the log has no room to list.

## Strips

Filled while on, on the sparklines' time axis, with the current state in the VALUE column. `--` and hatching when Home
Assistant data is more than 20 minutes old.

| Strip | On | State text |
| --- | --- | --- |
| WIN | the window helper (switched by hand) | `OPEN`, `CLOSED` |
| HUM | humidifier plug above `hum_on_w` | watts, or `OFF` |
| HTR | heater plug above `htr_on_w` | watts, or `OFF` |
| HVAC | heating or cooling | `HEAT`, `COOL`, `FAN`, `IDLE` |

The HVAC bar leaves out the fan (the build prompt included it): in `Circulation` mode the fan starts about every 10 minutes
and would stripe the bar. `FAN` still shows as text, and the setting is a remark.

## Watch Log

- Rows come ranked from the engine; the widget takes the top ones and shows them oldest first.
- More than `theme.watch.rows` events: the last row reads `+N MORE`. Hidden events do not rotate in; one appears only when
  higher-ranked rows age out of the window. None at all: `NO SIGNIFICANT CHANGES`.
- `theme.watch.skip` drops the window, humidifier and heater rows: their strips already show them (the build prompt listed
  them). Removing an entry brings the rows back.
- Words: `SPIKE`, `STEP UP`, `STEP DN`, `FLAT`, `GAP`, `TAGGED` (an activity helper such as vacuuming was switched on).
- Facts only. No row names a cause.

## Remarks

Annotations that do not repeat the header lines, in this order: hours under the humidity line, a bad AirNow forecast, NWS
products the advisor's reason does not already name, rain soon, the highest sustained reading of the last 7 days once it has
left the 24-hour window, wind, and the thermostat's circulation mode. A line too long for the box wraps at ` // ` first. The box
holds 6 lines. When the remarks need more, it steps to the next remark every 5 seconds
(`theme.remarks.scroll_interval_sec`) and wraps around, as Doctor's DCM panel does; nothing moves while they fit.

## Opening ENV

`scripts/start-conky.sh` starts the engine's `ha_extract.py open <profile>` in the background: it copies the Home Assistant
extract and, only when that is old, asks for the export. Closing and reopening the widget does not copy the database again
within the export's `--min-age`.

## Open Items

- The advisor does not yet word its verdict by the window state ("close windows" only when they are open). The window state
  is in `history.json`; the advisor does not read it.
- The plug on-thresholds have no hysteresis. Not needed so far.
- Whether a running humidifier inflates the indoor PM readings has not been checked against the archive.
