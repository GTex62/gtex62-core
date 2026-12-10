#!/usr/bin/env bash
set -euo pipefail

PROFILE_ID="${1:-home}"
CONFIG_ROOT="${GTEX62_CONFIG_DIR:-${GTEX62_CONKY_CONFIG_DIR:-$HOME/.config/gtex62-core}}"
CACHE_ROOT="${GTEX62_CACHE_DIR:-${GTEX62_CONKY_CACHE_DIR:-$HOME/.cache/gtex62-core}}"
PROFILE_TOML="$CONFIG_ROOT/profiles/weather/${PROFILE_ID}.toml"
SITE_TOML="$CONFIG_ROOT/site.toml"
OUT_DIR="$CACHE_ROOT/shared/weather/${PROFILE_ID}"
STATUS_JSON="$OUT_DIR/status.json"
CURRENT_JSON="$OUT_DIR/current.json"
FORECAST_JSON="$OUT_DIR/forecast_daily.json"
RAW_CURRENT="$OUT_DIR/raw_current.json"
RAW_FORECAST="$OUT_DIR/raw_forecast.json"
LOG_FILE="$OUT_DIR/fetch.log"
TMP_DIR="$CACHE_ROOT/tmp"
mkdir -p "$OUT_DIR" "$TMP_DIR"

parse_root_value() {
  local path="$1"
  local key="$2"
  [[ -f "$path" ]] || return 0
  awk -F= -v key="$key" '
    /^[[:space:]]*\[/ { if (in_section) exit; next }
    $0 ~ "^[[:space:]]*" key "[[:space:]]*=" {
      v=$2
      sub(/^[[:space:]]+/, "", v)
      sub(/[[:space:]]+$/, "", v)
      gsub(/^"|"$/, "", v)
      print v
      exit
    }
  ' "$path"
}

parse_section_value() {
  local path="$1"
  local section="$2"
  local key="$3"
  [[ -f "$path" ]] || return 0
  awk -F= -v section="$section" -v key="$key" '
    /^[[:space:]]*\[/ {
      in_section = ($0 == "[" section "]")
      next
    }
    in_section && $0 ~ "^[[:space:]]*" key "[[:space:]]*=" {
      v=$2
      sub(/^[[:space:]]+/, "", v)
      sub(/[[:space:]]+$/, "", v)
      gsub(/^"|"$/, "", v)
      print v
      exit
    }
  ' "$path"
}

write_status() {
  local state="$1"
  local provider_ts="$2"
  local note="$3"
  jq -n \
    --arg state "$state" \
    --arg profile "$PROFILE_ID" \
    --arg provider "openweather" \
    --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --arg provider_updated_at "$provider_ts" \
    --arg note "$note" \
    '{state:$state, profile:$profile, provider:$provider, generated_at:$generated_at, provider_updated_at:$provider_updated_at, note:$note}' > "$TMP_DIR/weather_${PROFILE_ID}_status.json.$$"
  mv -f "$TMP_DIR/weather_${PROFILE_ID}_status.json.$$" "$STATUS_JSON"
}

# Per-field state/last_ok/age_seconds, same convention as
# providers/aviation/fetch_aviation.sh's metar/taf sub-objects (see
# docs/aviation-provider-status.md). last_ok/age come from the raw cache
# file's own mtime (mv -f only happens on a successful fetch, so mtime IS
# last-known-good) rather than a separately tracked timestamp. Ported here
# Aug 31, 2026 to close the gap flagged while writing
# docs/weather-provider-status.md: without this, a stuck-but-present raw
# file read state:"ok" indefinitely regardless of how many fetch attempts
# had actually failed since — the same failure shape as the aviation TAF
# incident, just not yet triggered here.
field_status_json() {
  local path="$1"
  local field_state="$2"
  if [[ -f "$path" ]]; then
    local mtime now
    mtime="$(stat -c %Y "$path" 2>/dev/null || echo 0)"
    now="$(date +%s)"
    jq -n \
      --arg state "$field_state" \
      --arg last_ok "$(date -u -d "@$mtime" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)" \
      --argjson age_seconds "$(( now - mtime ))" \
      '{state:$state, last_ok:$last_ok, age_seconds:$age_seconds}'
  else
    jq -n --arg state "$field_state" '{state:$state, last_ok:null, age_seconds:null}'
  fi
}

if [[ ! -f "$PROFILE_TOML" ]]; then
  write_status "error" "" "missing profile toml"
  exit 0
fi

ENABLED="$(parse_root_value "$PROFILE_TOML" enabled || true)"
if [[ "${ENABLED:-true}" != "true" ]]; then
  write_status "disabled" "" "profile disabled"
  exit 0
fi

PROVIDER="$(parse_root_value "$PROFILE_TOML" provider || true)"
LAT="$(parse_section_value "$PROFILE_TOML" location lat || true)"
LON="$(parse_section_value "$PROFILE_TOML" location lon || true)"
TZ_NAME="$(parse_section_value "$PROFILE_TOML" location timezone || true)"
UNITS="$(parse_section_value "$PROFILE_TOML" request units || true)"
LANG="$(parse_section_value "$PROFILE_TOML" request lang || true)"
TTL="$(parse_section_value "$PROFILE_TOML" request cache_ttl_sec || true)"
API_KEY="$(parse_section_value "$PROFILE_TOML" credentials owm_api_key || true)"
LAT="${LAT:-$(parse_section_value "$SITE_TOML" location.home lat || true)}"
LON="${LON:-$(parse_section_value "$SITE_TOML" location.home lon || true)}"
TZ_NAME="${TZ_NAME:-$(parse_section_value "$SITE_TOML" location.home timezone || true)}"
API_KEY="${API_KEY:-$(parse_section_value "$SITE_TOML" credentials openweather_api_key || true)}"

PROVIDER="${PROVIDER:-openweather}"
UNITS="${UNITS:-imperial}"
LANG="${LANG:-en}"
TTL="${TTL:-300}"

if [[ -z "$API_KEY" || -z "$LAT" || -z "$LON" ]]; then
  write_status "error" "" "missing weather credentials or coordinates"
  exit 0
fi

is_fresh() {
  local path="$1"
  [[ -f "$path" ]] || return 1
  local mtime
  mtime="$(stat -c %Y "$path" 2>/dev/null || echo 0)"
  # Fresh = under 80% of the TTL, not strictly under it: refresh_loop ticks land one TTL apart
  # and this file's mtime is set slightly after the check, so a strict `age < TTL` can read a
  # tick-old cache as fresh and skip every other tick (real cadence up to 2x TTL).
  [[ $(( $(date +%s) - mtime )) -lt $(( TTL * 4 / 5 )) ]] || return 1
  # A response fetched in other units is stale however new it is.
  [[ "$(jq -r '.request_units // empty' "$path" 2>/dev/null)" == "$UNITS" ]]
}

fetch_url() {
  local url="$1"
  local out="$2"
  curl -fsS --max-time 8 "$url" > "$out" 2>>"$LOG_FILE"
}

# The response does not say which units it is in, so the cached copy records the ones requested.
# Fails, leaving the old cache alone, unless the response passes the shape check.
store_raw() {
  local src="$1"
  local out="$2"
  local shape="$3"
  jq -ce --arg u "$UNITS" "if $shape then . + {request_units: \$u} else empty end" "$src" > "$src.units" 2>/dev/null || return 1
  mv -f "$src.units" "$out"
}

TMP_CURRENT="$TMP_DIR/weather_${PROFILE_ID}_current.tmp"
TMP_FORECAST="$TMP_DIR/weather_${PROFILE_ID}_forecast.tmp"
URL_CURRENT="https://api.openweathermap.org/data/2.5/weather?lat=${LAT}&lon=${LON}&units=${UNITS}&lang=${LANG}&appid=${API_KEY}"
URL_FORECAST="https://api.openweathermap.org/data/2.5/forecast?lat=${LAT}&lon=${LON}&units=${UNITS}&lang=${LANG}&appid=${API_KEY}"

# CURRENT_STATE/FORECAST_STATE track only *this run's* fetch attempt outcome
# (unchanged "ok" when TTL-fresh and no attempt was made) — freshness itself
# is reported separately via field_status_json()'s age_seconds, not folded
# into this flag. Same split as aviation's METAR_STATE/TAF_STATE.
CURRENT_STATE="ok"
if ! is_fresh "$RAW_CURRENT"; then
  if fetch_url "$URL_CURRENT" "$TMP_CURRENT" && store_raw "$TMP_CURRENT" "$RAW_CURRENT" '.weather and .main and .wind and .clouds'; then
    rm -f "$TMP_CURRENT"
    CURRENT_STATE="ok"
  else
    rm -f "$TMP_CURRENT" "$TMP_CURRENT.units"
    CURRENT_STATE="error"
  fi
fi

FORECAST_STATE="ok"
if ! is_fresh "$RAW_FORECAST"; then
  if fetch_url "$URL_FORECAST" "$TMP_FORECAST" && store_raw "$TMP_FORECAST" "$RAW_FORECAST" '.list and .city'; then
    rm -f "$TMP_FORECAST"
    FORECAST_STATE="ok"
  else
    rm -f "$TMP_FORECAST" "$TMP_FORECAST.units"
    FORECAST_STATE="error"
  fi
fi

if [[ ! -f "$RAW_CURRENT" || ! -f "$RAW_FORECAST" ]]; then
  write_status "error" "" "weather fetch failed; no cache"
  exit 0
fi

jq -n \
  --slurpfile cur "$RAW_CURRENT" \
  --arg profile "$PROFILE_ID" \
  --arg provider "$PROVIDER" \
  --arg timezone "$TZ_NAME" \
  --arg units "$UNITS" \
  --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  '
  ($cur[0]) as $c |
  {
    profile: $profile,
    provider: $provider,
    generated_at: $generated_at,
    provider_updated_at: (($c.dt // 0) | strftime("%Y-%m-%dT%H:%M:%SZ")),
    location: {
      name: ($c.name // ""),
      lat: ($c.coord.lat // empty),
      lon: ($c.coord.lon // empty),
      timezone: $timezone
    },
    units: ($c.request_units // $units),   # temp_f and wind_mph are in these units despite their names
    temp_f: ($c.main.temp // empty),
    humidity_pct: ($c.main.humidity // empty),
    pressure_hpa: ($c.main.pressure // empty),
    cloud_percent: ($c.clouds.all // empty),
    wind_deg: ($c.wind.deg // empty),
    wind_mph: ($c.wind.speed // empty),
    wx_code: ($c.weather[0].id // empty),
    icon: ($c.weather[0].icon // empty),
    description: ($c.weather[0].description // "")
  }
  ' > "$TMP_DIR/weather_${PROFILE_ID}_current.json.$$"
mv -f "$TMP_DIR/weather_${PROFILE_ID}_current.json.$$" "$CURRENT_JSON"

jq -n \
  --slurpfile fc "$RAW_FORECAST" \
  --slurpfile cur "$RAW_CURRENT" \
  --arg timezone "$TZ_NAME" \
  --arg units "$UNITS" \
  --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  '
  ($fc[0]) as $root |
  ($cur[0]) as $current |
  ($root.city.timezone // 0) as $tz |
  (now + $tz | gmtime | strftime("%Y-%m-%d")) as $today |
  ($root.request_units // $units) as $fc_units |
  {
    generated_at: $generated_at,
    timezone: $timezone,
    units: $fc_units,       # high_f and low_f are in these units despite their names
    days: (
      $root.list
      | map(. + {
          local_dt: (.dt + $tz),
          local_day: ((.dt + $tz) | gmtime | strftime("%Y-%m-%d")),
          local_hour: ((.dt + $tz) | gmtime | strftime("%H") | tonumber)
        })
      | group_by(.local_day)
      | map(select(.[0].local_day >= $today))
      | map(
          ([ .[] | select(.local_hour >= 10 and .local_hour <= 16) ]) as $mid |
          ($mid[0] // .[0]) as $rep |
          ([ .[] | (.weather[0].id // empty) ] | map(tonumber)) as $all_wx |
          (max_by(.main.temp).main.temp) as $raw_hi |
          (min_by(.main.temp).main.temp) as $raw_lo |
          (if ($current.request_units // $units) == $fc_units then $current.main.temp else null end) as $current_temp |
          {
            day_name: ($rep.local_dt | gmtime | strftime("%a") | ascii_upcase),
            date: ($rep.local_dt | gmtime | strftime("%Y-%m-%d")),
            high_f: (
              if .[0].local_day == $today and ($current_temp | type) == "number"
              then ([$raw_hi, $current_temp] | max)
              else $raw_hi
              end
            ),
            low_f: (
              if .[0].local_day == $today and ($current_temp | type) == "number"
              then ([$raw_lo, $current_temp] | min)
              else $raw_lo
              end
            ),
            cloud_percent: ($rep.clouds.all // empty),
            wx_code: (
              def wx_rank($id):
                if $id == null then 999
                elif ($id >= 200 and $id < 300) then 1
                elif ($id == 511) then 2
                elif ($id >= 600 and $id < 700) then 3
                elif (($id >= 500 and $id < 600) or ($id >= 300 and $id < 400)) then 4
                elif ($id >= 700 and $id < 800) then 5
                elif ($id >= 900) then 6
                else 999
                end;
              ([ $all_wx[] | select(wx_rank(.) < 999) ] | sort_by(wx_rank(.), .) | .[0]) //
              (([ $mid[] | (.weather[0].id // empty) ] | group_by(.) | max_by(length)[0]) // ($rep.weather[0].id // empty))
            ),
            icon: (
              ([ $mid[] | (.weather[0].icon // empty | sub("n$";"d")) ]) as $icons |
              if ($icons|length) > 0 then ($icons | group_by(.) | max_by(length)[0]) else ($rep.weather[0].icon // empty | sub("n$";"d")) end
            )
          }
        )
      | .[:6]
    )
  }
  ' > "$TMP_DIR/weather_${PROFILE_ID}_forecast_daily.json.$$"
mv -f "$TMP_DIR/weather_${PROFILE_ID}_forecast_daily.json.$$" "$FORECAST_JSON"

PROVIDER_TS="$(jq -r '.provider_updated_at // empty' "$CURRENT_JSON" 2>/dev/null || true)"

# Envelope state: "error" (both-missing) is handled above and exits early,
# unchanged. "degraded" is new — one field's fetch failed this run while the
# other is fine, matching aviation's modem/vpn-derived convention of
# degraded-for-partial-failure rather than masking it as "ok". note names
# which field and, when available, since when (that field's own last_ok) so
# a human doesn't have to open status.json's sub-objects to see what's wrong.
CURRENT_FIELD_JSON="$(field_status_json "$RAW_CURRENT" "$CURRENT_STATE")"
FORECAST_FIELD_JSON="$(field_status_json "$RAW_FORECAST" "$FORECAST_STATE")"

OVERALL_STATE="ok"
NOTE=""
if [[ "$CURRENT_STATE" == "error" && "$FORECAST_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  NOTE="current and forecast both failing; serving cached data"
elif [[ "$FORECAST_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  FORECAST_LAST_OK="$(jq -r '.last_ok // "unknown"' <<<"$FORECAST_FIELD_JSON")"
  NOTE="forecast fetch failing; serving cached data from $FORECAST_LAST_OK"
elif [[ "$CURRENT_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  CURRENT_LAST_OK="$(jq -r '.last_ok // "unknown"' <<<"$CURRENT_FIELD_JSON")"
  NOTE="current fetch failing; serving cached data from $CURRENT_LAST_OK"
fi

jq -n \
  --arg state "$OVERALL_STATE" \
  --arg profile "$PROFILE_ID" \
  --arg provider "openweather" \
  --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg provider_updated_at "$PROVIDER_TS" \
  --arg note "$NOTE" \
  --argjson current "$CURRENT_FIELD_JSON" \
  --argjson forecast "$FORECAST_FIELD_JSON" \
  '{state:$state, profile:$profile, provider:$provider, generated_at:$generated_at, provider_updated_at:$provider_updated_at, note:$note, current:$current, forecast:$forecast}' > "$TMP_DIR/weather_${PROFILE_ID}_status.json.$$"
mv -f "$TMP_DIR/weather_${PROFILE_ID}_status.json.$$" "$STATUS_JSON"
