#!/usr/bin/env bash
set -euo pipefail

PROFILE_ID="${1:-home}"
CONFIG_ROOT="${GTEX62_CONFIG_DIR:-${GTEX62_CONKY_CONFIG_DIR:-$HOME/.config/gtex62-core}}"
CACHE_ROOT="${GTEX62_CACHE_DIR:-${GTEX62_CONKY_CACHE_DIR:-$HOME/.cache/gtex62-core}}"
PROFILE_TOML="$CONFIG_ROOT/profiles/aviation/${PROFILE_ID}.toml"
SITE_TOML="$CONFIG_ROOT/site.toml"
OUT_DIR="$CACHE_ROOT/shared/aviation/${PROFILE_ID}"
CURRENT_JSON="$OUT_DIR/current.json"
STATUS_JSON="$OUT_DIR/status.json"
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
  local note="$2"
  jq -n \
    --arg state "$state" \
    --arg profile "$PROFILE_ID" \
    --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --arg note "$note" \
    '{state:$state, profile:$profile, generated_at:$generated_at, note:$note}' > "$TMP_DIR/aviation_${PROFILE_ID}_status.json.$$"
  mv -f "$TMP_DIR/aviation_${PROFILE_ID}_status.json.$$" "$STATUS_JSON"
}

# Per-field state/last_ok/age_seconds, astro-schema's recommended shape.
# last_ok/age come from the raw cache file's own mtime (mv -f only happens
# on a successful fetch, so mtime IS last-known-good) rather than a
# separately tracked timestamp that could drift from reality.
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
  write_status "error" "missing profile toml"
  exit 0
fi

ENABLED="$(parse_root_value "$PROFILE_TOML" enabled || true)"
if [[ "${ENABLED:-true}" != "true" ]]; then
  write_status "disabled" "profile disabled"
  exit 0
fi

METAR_STATION="$(parse_section_value "$PROFILE_TOML" stations metar || true)"
TAF_STATION="$(parse_section_value "$PROFILE_TOML" stations taf || true)"
STATION_MODEL="$(parse_section_value "$PROFILE_TOML" stations station_model || true)"
METAR_STATION="${METAR_STATION:-$(parse_section_value "$SITE_TOML" aviation metar || true)}"
TAF_STATION="${TAF_STATION:-$(parse_section_value "$SITE_TOML" aviation taf || true)}"
STATION_MODEL="${STATION_MODEL:-$(parse_section_value "$SITE_TOML" aviation station_model || true)}"
METAR_STATION="${METAR_STATION:-$(parse_section_value "$SITE_TOML" aviation primary || true)}"
TAF_STATION="${TAF_STATION:-$(parse_section_value "$SITE_TOML" aviation primary || true)}"
METAR_TTL="$(parse_section_value "$PROFILE_TOML" cache metar_ttl_sec || true)"
TAF_TTL="$(parse_section_value "$PROFILE_TOML" cache taf_ttl_sec || true)"
METAR_STATION="${METAR_STATION:-KMEM}"
TAF_STATION="${TAF_STATION:-$METAR_STATION}"
STATION_MODEL="${STATION_MODEL:-$METAR_STATION}"
METAR_TTL="${METAR_TTL:-600}"
TAF_TTL="${TAF_TTL:-600}"

RAW_METAR="$OUT_DIR/metar_raw.txt"
RAW_TAF="$OUT_DIR/taf_raw.txt"
RAW_STATION_MODEL="$OUT_DIR/station_model_raw.txt"
TMP_METAR="$TMP_DIR/aviation_${PROFILE_ID}_metar.tmp"
TMP_TAF="$TMP_DIR/aviation_${PROFILE_ID}_taf.tmp"
TMP_STATION_MODEL="$TMP_DIR/aviation_${PROFILE_ID}_station_model.tmp"

is_fresh() {
  local path="$1"
  local ttl="$2"
  [[ -f "$path" ]] || return 1
  local mtime
  mtime="$(stat -c %Y "$path" 2>/dev/null || echo 0)"
  # Fresh = under 80% of the TTL, not strictly under it: refresh_loop ticks land one TTL apart
  # and this file's mtime is set slightly after the check, so a strict `age < TTL` can read a
  # tick-old cache as fresh and skip every other tick (real cadence up to 2x TTL).
  [[ $(( $(date +%s) - mtime )) -lt $(( ttl * 4 / 5 )) ]]
}

# Tags each error line with which call produced it and when, so fetch.log
# no longer requires correlating against file mtimes to tell METAR and TAF
# failures apart. curl stays silent (-fsS) on success, so the pipe is a
# no-op then; PIPESTATUS[0] is returned explicitly so the tag/log pipeline
# never masks curl's real exit code.
fetch_metar() {
  local station="$1"
  local out="$2"
  curl -fsS "https://aviationweather.gov/api/data/metar?ids=${station}&format=raw&hours=1" -o "$out" 2>&1 \
    | sed -u "s/^/$(date -u +%Y-%m-%dT%H:%M:%SZ) METAR: /" >> "$LOG_FILE"
  local rc="${PIPESTATUS[0]}"
  # A 2xx with no body (HTTP 204: the API has no report inside hours=1) is a
  # curl success, so the pipe above logs nothing; the caller's -s check then
  # fails silently. Say so here.
  if [[ "$rc" -eq 0 && ! -s "$out" ]]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) METAR: empty response (no report within hours=1; upstream feed stalled?)" >> "$LOG_FILE"
  fi
  return "$rc"
}

fetch_taf() {
  local station="$1"
  local out="$2"
  # format=raw is the endpoint default but named explicitly for parity with
  # the METAR call. hours/sep are gone: aviationweather.gov's TAF endpoint
  # (per its published OpenAPI spec, /data/schema/openapi.yaml) only ever
  # documented ids/bbox/format/metar/time/date for /api/data/taf — hours was
  # never a TAF param (it's a METAR-only param) and sep isn't in the spec
  # either. Both now hard-reject with HTTP 400 "Unexpected query parameter
  # provided". Confirmed live that dropping them doesn't change taf_raw's
  # line-wrapping (still multi-line FM-group text) — moot anyway since
  # nothing downstream parses taf_raw yet.
  curl -fsS "https://aviationweather.gov/api/data/taf?ids=${station}&format=raw" -o "$out" 2>&1 \
    | sed -u "s/^/$(date -u +%Y-%m-%dT%H:%M:%SZ) TAF: /" >> "$LOG_FILE"
  local rc="${PIPESTATUS[0]}"
  if [[ "$rc" -eq 0 && ! -s "$out" ]]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) TAF: empty response (HTTP 2xx, no body)" >> "$LOG_FILE"
  fi
  return "$rc"
}

METAR_STATE="ok"
if ! is_fresh "$RAW_METAR" "$METAR_TTL"; then
  if fetch_metar "$METAR_STATION" "$TMP_METAR" && [[ -s "$TMP_METAR" ]]; then
    mv -f "$TMP_METAR" "$RAW_METAR"
    METAR_STATE="ok"
  else
    rm -f "$TMP_METAR"
    METAR_STATE="error"
  fi
fi

TAF_STATE="ok"
if ! is_fresh "$RAW_TAF" "$TAF_TTL"; then
  if fetch_taf "$TAF_STATION" "$TMP_TAF" && [[ -s "$TMP_TAF" ]]; then
    mv -f "$TMP_TAF" "$RAW_TAF"
    TAF_STATE="ok"
  else
    rm -f "$TMP_TAF"
    TAF_STATE="error"
  fi
fi

if [[ "$STATION_MODEL" != "$METAR_STATION" ]]; then
  if ! is_fresh "$RAW_STATION_MODEL" "$METAR_TTL"; then
    if fetch_metar "$STATION_MODEL" "$TMP_STATION_MODEL" && [[ -s "$TMP_STATION_MODEL" ]]; then
      mv -f "$TMP_STATION_MODEL" "$RAW_STATION_MODEL"
    else
      rm -f "$TMP_STATION_MODEL"
    fi
  fi
else
  RAW_STATION_MODEL="$RAW_METAR"
fi

METAR_TEXT="$(cat "$RAW_METAR" 2>/dev/null || true)"
TAF_TEXT="$(cat "$RAW_TAF" 2>/dev/null || true)"
if [[ -z "$METAR_TEXT" && -z "$TAF_TEXT" ]]; then
  write_status "error" "aviation fetch failed; no cache"
  exit 0
fi

# A raw file that has never been written (e.g. METAR failing on a cold start while TAF
# succeeded, or a separate station_model never fetched) would make --rawfile abort under
# set -e and leave no status.json; /dev/null reads as an empty string instead.
rawfile_or_null() { if [[ -f "$1" ]]; then printf '%s' "$1"; else printf '/dev/null'; fi; }

jq -n \
  --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg metar_station "$METAR_STATION" \
  --arg taf_station "$TAF_STATION" \
  --arg station_model "$STATION_MODEL" \
  --rawfile metar "$(rawfile_or_null "$RAW_METAR")" \
  --rawfile taf "$(rawfile_or_null "$RAW_TAF")" \
  --rawfile station_model_raw "$(rawfile_or_null "$RAW_STATION_MODEL")" \
  '{generated_at:$generated_at, stations:{metar:$metar_station, taf:$taf_station, station_model:$station_model}, metar_raw:$metar, taf_raw:$taf, station_model_raw:$station_model_raw}' > "$TMP_DIR/aviation_${PROFILE_ID}_current.json.$$"
mv -f "$TMP_DIR/aviation_${PROFILE_ID}_current.json.$$" "$CURRENT_JSON"

# Envelope state: "error" only in the total-failure case above (unchanged).
# "degraded" is new — one field failing while the other is fine, matching
# the modem/vpn convention of degraded-for-partial-failure rather than
# masking it as "ok". note names which field and, when available, since when
# (the field's own last_ok) so a human doesn't have to open status.json's
# sub-objects to see what's wrong.
METAR_FIELD_JSON="$(field_status_json "$RAW_METAR" "$METAR_STATE")"
TAF_FIELD_JSON="$(field_status_json "$RAW_TAF" "$TAF_STATE")"

OVERALL_STATE="ok"
NOTE=""
if [[ "$METAR_STATE" == "error" && "$TAF_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  NOTE="metar and taf both failing; serving cached data"
elif [[ "$TAF_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  TAF_LAST_OK="$(jq -r '.last_ok // "unknown"' <<<"$TAF_FIELD_JSON")"
  NOTE="taf fetch failing; serving cached data from $TAF_LAST_OK"
elif [[ "$METAR_STATE" == "error" ]]; then
  OVERALL_STATE="degraded"
  METAR_LAST_OK="$(jq -r '.last_ok // "unknown"' <<<"$METAR_FIELD_JSON")"
  NOTE="metar fetch failing; serving cached data from $METAR_LAST_OK"
fi

jq -n \
  --arg state "$OVERALL_STATE" \
  --arg profile "$PROFILE_ID" \
  --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg note "$NOTE" \
  --argjson metar "$METAR_FIELD_JSON" \
  --argjson taf "$TAF_FIELD_JSON" \
  '{state:$state, profile:$profile, generated_at:$generated_at, note:$note, metar:$metar, taf:$taf}' > "$TMP_DIR/aviation_${PROFILE_ID}_status.json.$$"
mv -f "$TMP_DIR/aviation_${PROFILE_ID}_status.json.$$" "$STATUS_JSON"
