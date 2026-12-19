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
| `shared/air/<profile>/{status,current}.json` | the `DATA` line, same rules as OSA; in expanded mode also the AIR box's outdoor values and AQI bars |
| `shared/air/<profile>/extras.json` | expanded mode: the outdoor 1H, 24H, HI and LO columns |
| `shared/solar/<profile>/current.json` | expanded mode: the SOLAR bars |
| `<shared-assets>/data/pollen/pollen_mem_v2.csv` | expanded mode: the pollen table, read the way OSA reads it |

## Look

- The palettes, fonts, 8px grid, box padding and box titles of OSA, Doctor and SitRep. Colors are theme tokens only.
- 1 px lines. No transparency. No alert color: reversed text is the only emphasis.
- The data font has no lowercase and draws nothing for ``! " # & ' ; ? @ \ ` ``, so engine text passes through `upper()` in
  `lua/suite/env.lua`.
- Footer `CORE <version> // ENV <version>`.

## Layout

Two modes, set with `layout.mode` in the suite's `theme/layout.lua` and applied on restart.

| Mode | Frame at scale 1.00 | Boxes |
| --- | --- | --- |
| `standard` (default) | 1080 by 688 | ATMOS, WATCH LOG, REMARKS |
| `expanded` | 1584 by 688 | AIR on the left, then the same three boxes shifted right by the AIR width plus a 16 px gap (504); the CLEAN AIR meter in the header |

Standard is the widget as it has always been, and needs no solar cache or pollen file; the rest of this section and everything
from *Values* on describes it, and holds in expanded mode too. The two sections between (AIR and CLEAN AIR) are expanded mode only,
which needs core 0.23.0 for the meter. The header, ATMOS, WATCH LOG and REMARKS keep their sizes in both modes. The Conky window's `alignment`, `gap_x` and `gap_y` also live in `layout.lua`, one entry per mode
(`layout.placement`), so switching the mode needs no other edit. The shipped entries are centered for both; the wider expanded
widget can reach a neighbour on some monitors, which is for the user to set.

**Header.** Title `ENV`, date and time at the top right (`2026.12.09 // 17:03`), then:

1. `DATA //` — `NOMINAL`, or in this order of precedence: the outdoor air cache in error or missing, (expanded mode only) the
   pollen file missing, the air cache stale, trouble with the sensor (`AG STALE` after 3 minutes without a reading), the
   advisor's alert text, a spike or outdoor notice.
2. `SRC // AG <LABEL> | HA hh:mm` — the profile's room label and the time of the newest Home Assistant row (its date too
   when it is 20 hours old or more).
3. `ADVISOR // <reason> // SINCE hh:mm`.

**ATMOS**: `METRIC | DATA | VALUE`, six sparkline rows (CO2, VOC, NOX, PM2.5, TEMP, DEW), four strips (WIN, HUM, HTR,
HVAC) and a time bar. Row boundary lines run under the METRIC and VALUE cells and end at the DATA column's bars (the build
prompt had short ticks inside the plot area; dropped).

**WATCH LOG** (right, top; the right column in both modes): `TIME | METRIC | EVENT | VALUE`, 8 rows, then the key.

**REMARKS** (right, bottom): short lines.

## AIR (expanded mode)

The box is 488 by 480, left of ATMOS, drawn in OSA's ATMOS-meter look (the same widths, header cells, bars and numbers). Nothing in it
is judged by the widget.

- **Bars** (68 px, left): AQI beside the first two tables (`ANW`, AirNow's AQI, full at 300; `OWM`, OpenWeather's category 1 to 5), SOLAR
  beside the last two (`UV`, `RAD`, the solar cache's normalized values; the numbers are the UV index to one decimal and the radiation).
- **Tables**: `METRIC | SRC | (V) | 1H | 24H | HI | LO`, `SRC` being `OUT` or `IN`. Particulates (PM 2.5 and PM 10 as an `OUT`/`IN`
  pair each, PM 1, PM 0.3), indoor (CO2, VOC, NOX), outdoor gases (OZONE, NO2, SO2, CO, NH3), then pollen (TREE, GRASS, WEED, MOLD with bars).
- **Numbers**: signed whole percent for 1H and 24H, the highest and lowest reading of the last 7 days for HI and LO (OSA's rules;
  the range under an ATMOS VALUE is 24 hours). Indoor numbers come from `status.json` (`trend`, `extremes`), outdoor ones from the air
  provider's `current.json` (`selected`) and `extras.json` (`trend`; blank when it is older than 90 minutes). `---` is a number that is not
  there: the sensor reading is older than 3 minutes, or the outdoor cache older than 2 hours.
- **All rows are kept** where ATMOS shows the same reading (indoor CO2, VOC, NOX and PM 2.5), decided 2026-12-12: the table is where
  to read a number accurately, ATMOS is where to see its trend, and its VALUE column is a quick reference. They must agree, so the
  widget takes one snapshot of the sensor state and the history per drawn frame (`begin_frame()` in `lua/suite/env.lua`) and both boxes
  read from it. They differ only in rounding (the table shows two decimals for PM 2.5, ATMOS a whole number).
- **Pollen** is not a reading: it is today's value on a seasonal curve, read from the shared-assets CSV by day of year, exactly as
  OSA does (`pollen_mem_v2.csv`, `v1` as the fallback; a file without today's row reads as zeros). The header says `POLLEN // SEASONAL`.
  The first design had the engine publish it; the widget reads the file instead because the other suites do, because the engine
  has nothing to add to a lookup, and because pollen should not vanish while the sensor is down. If the file is missing the rows read
  `---` and the `DATA` line says `PARTIAL - POLLEN CSV MISSING`, in the same place as in OSA (after the air cache checks, before `STALE`),
  in expanded mode only. A live pollen source would be a new core provider domain.

## CLEAN AIR meter (expanded mode)

A horizontal line in the header, centered over the ATMOS box, answering one question: which side is cleaner right now? The title is
`CLEAN AIR`, the ends are `INSIDE` (left) and `OUTSIDE` (right), a tick marks the center, and a square marker moves toward the cleaner
side. Above each end is that side's PM index (`PM 17`, `PM 38`), which also covers the cases a single number would not: both sides
clean, or one saturated, show as the two values.

The widget draws `clean_air` from `status.json` and decides nothing: the indices, the 10-minute indoor average, the deadband, the
scale and the staleness belong to the engine (`providers/airgradient/clean_air.py`, rules in `airgradient-provider-design.md`). Without a
fresh `ok` block the ends read `---` and the marker is an outline at the center. The header lines stop 16 px short of the line's left
end, so the `ADVISOR` window is narrower than in standard mode.

It is a comparison of two PM readings and will differ from the AQI bars beside it, which include gases and use the sources' own
averaging. Hence `PM` on the values, and no `AQI` anywhere in the meter. Worded advice stays with the ventilation advisor.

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
  outdoor `FILLED` row in the Watch Log says the engine's own record has a hole there that another source covers; a `GAP`
  row means the plotted line has a hole too. Neither row puts a tick on a trace.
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
- Words: `SPIKE`, `STEP UP`, `STEP DN`, `FLAT`, `GAP`, `FILLED`, `TAGGED` (an activity helper such as vacuuming was switched on).
- `theme.watch.lines` sets the table's lines: `all`, `rows`, `columns`, `border` or `none` (the default). The header and the `KEY`
  bar are not affected.
- Facts only. No row names a cause.

## Remarks

Annotations that do not repeat the header lines, in this order: hours under the humidity line, hours under the dew point line (`DP UNDER 45F FOR 12 H`, in Celsius when the
weather profile is metric; `dp_low` and `dp_low_hours` in the profile's `[history]` set the bar and the hours, so the line can be
moved to wherever dry air starts to bother someone), a bad AirNow forecast, NWS
products the advisor's reason does not already name, rain soon, the highest sustained reading of the last 7 days once it has
left the 24-hour window, wind, and the thermostat's circulation mode. A line too long for the box wraps at ` // ` first. The box
holds 6 lines. When the remarks need more, it steps to the next remark every 5 seconds
(`theme.remarks.scroll_interval_sec`) and wraps around, as Doctor's DCM panel does; nothing moves while they fit.

Each remark starts with a `- ` (`theme.remarks.bullet`) and a line that wraps is indented under its text, so a second line never
reads as a new remark.

## Opening ENV

`scripts/start-conky.sh` starts the engine's `ha_extract.py open <profile>` in the background: it copies the Home Assistant
extract and, only when that is old, asks for the export. Closing and reopening the widget does not copy the database again
within the export's `--min-age`.

## Open Items

- The CLEAN AIR meter's values are PM-only and will not match the AQI bars. A note in the box may be wanted if that confuses.
- Pollen is read by four widgets from one CSV (OSA, LCARS, Tri-HUD, ENV). A `pollen` core domain would make it one reader.

- The advisor does not yet word its verdict by the window state ("close windows" only when they are open). The window state
  is in `history.json`; the advisor does not read it.
- The plug on-thresholds have no hysteresis. Not needed so far.
- **A running humidifier does inflate the indoor PM readings, by a very uneven amount (checked 2026-12-18 against the
  1-minute archive, 09-28 to 12-18).** Plug above 10 W: PM2.5 median 7.3 against 2.8 with it off, PM10 10.0 against 2.7,
  PM0.3 1,586 against 547 per dL. Nine runs of at least 30 minutes, all at medium output (17.2-17.7 W) except one at max:

  | Run start | Hours on | Days idle before | PM2.5 before | PM2.5, first hours of the run |
  | --- | --- | --- | --- | --- |
  | 11-16 17:30 | 8.6 | first | 3.1 | 3.5, 3.7, 3.9 (no effect) |
  | 11-17 08:51 | 2.7 | 0.3 | 2.7 | 4.4, 6.9, 8.5 (max output) |
  | 11-17 16:03 | 11.3 | 0.2 | 3.8 | 4.4, 4.3, 4.1 (no effect) |
  | 11-18 18:17 | 16.9 | 0.6 | 6.9 | 6.9, 7.6, 6.9 (no effect) |
  | 11-26 19:09 | 7.6 | 7.3 | 0.0 | 6.1, 9.2, 10.5 (windows open 44% of it) |
  | 11-27 09:58 | 11.2 | 0.3 | 2.6 | 5.0, 6.8, 9.6, 10.0, 14.0 at hour 6 |
  | 12-17 19:53 | 6.0 | 19.9 | 3.4 | 9.4, 9.6, 8.2 (office door open) |
  | 12-18 08:59 | 3.0 | 0.3 | 3.1 | 4.6, 17.0, 18.6 (door nearly closed) |

  The three November runs of 11-16 to 11-18 raised the room's humidity (RH to 41-47%) with little or no PM2.5 change;
  every run from 11-26 on shows a rise, and the last reaches 20+. Same plug wattage, so the output setting is not the
  explanation. What changed between them is not in the data: tank water age or scale in the unit. The office door is not the explanation: it was fully open in every run except 12-18 (the user, 2026-12-18), so the November and late-November runs differ with the door the same. The door does explain 12-18's higher level (PM2.5 13 to 19 with the door nearly closed, against 6 to 13 on 12-17 at the same wattage). The
  rise grows through a run in three of the nine (11-17 morning, 11-27, 12-18). Outdoor PM2.5 was not subtracted. The
  sensor cannot separate mist from mineral residue; a fresh-water run and a distilled-water run are the planned test.
