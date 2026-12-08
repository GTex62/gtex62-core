#!/usr/bin/env bash
# Tests for bin/gtex62-core-bootstrap-runtime's suite bindings, against a synthetic tree built
# from a copy of core's bootstrap and templates (nothing real is touched). Runs every case under
# each awk flavor found (gawk, mawk). Exit status is non-zero on any failure.
# Usage: tests/bootstrap/run-tests.sh
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE="$(cd "$HERE/../.." && pwd)"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0; FAIL=0; FLAVOR=""; OUT=""
check() { # check <name> <command...>
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    PASS=$((PASS + 1))
  else
    FAIL=$((FAIL + 1)); printf '  FAIL [%s] %s\n' "$FLAVOR" "$name"
  fi
}
said() { grep -qF -- "$1" <<<"$OUT"; }

declare -A DIR=([osa]=gtex62-osa [sitrep]=gtex62-sitrep [doctor]=gtex62-doctor
                [clean-e]=gtex62-clean-suite-e [tech-hud-e]=gtex62-tech-hud-e)

# fresh <suite_id...>   a new tree holding core and those suites
fresh() {
  rm -rf "${TMP:?}/home"
  CONKY="$TMP/home/.config/conky"
  RT="$TMP/home/.config/gtex62-core"
  mkdir -p "$CONKY/gtex62-core/bin" "$CONKY/gtex62-core/examples"
  cp "$CORE/bin/gtex62-core-bootstrap-runtime" "$CONKY/gtex62-core/bin/"
  cp -r "$CORE/examples/runtime" "$CONKY/gtex62-core/examples/"
  local id
  for id in "$@"; do suite "$CONKY/${DIR[$id]}" "$id"; done
}
suite() { mkdir -p "$1"; printf 'suite_id = "%s"\n' "$2" > "$1/suite.toml"; }
boot() {
  OUT="$(env -u CONKY_SUITE_DIR -u GTEX62_SUITE_DIR -u GTEX62_CONFIG_DIR -u GTEX62_CONKY_CONFIG_DIR \
    HOME="$TMP/home" PATH="$TMP/awk:$PATH" bash "$CONKY/gtex62-core/bin/gtex62-core-bootstrap-runtime" "$@" 2>&1)"
}
repo_of() { sed -n 's/^suite_repo = "\(.*\)".*/\1/p' "$RT/suites/$1.toml"; }
points_at() { [[ "$(repo_of "$1")" == "$2" && "$(sed -n 's/^suite_manifest = "\(.*\)"/\1/p' "$RT/suites/$1.toml")" == "$2/suite.toml" ]]; }
no_binding() { [[ ! -e "$RT/suites/$1.toml" ]]; }
backups() { find "$RT/suites" -name "$1.toml.bak-*" | wc -l; }
snapshot() { find "$RT" -type f -exec md5sum {} + | sort; }
# point <suite_id> <folder>   rewrite a binding's folder the way the old bug did
point() { sed -i -e "s|^suite_repo = .*|suite_repo = \"$2\"|" -e "s|^suite_manifest = .*|suite_manifest = \"$2/suite.toml\"|" "$RT/suites/$1.toml"; }

run_cases() {
  local first id before

  for first in "${!DIR[@]}"; do
    fresh "${!DIR[@]}"
    boot --suite-dir "$CONKY/${DIR[$first]}"
    for id in "${!DIR[@]}"; do
      check "all installed, $first first: $id has its own folder" points_at "$id" "$CONKY/${DIR[$id]}"
    done
  done

  fresh tech-hud-e
  boot --suite-dir "$CONKY/gtex62-tech-hud-e"
  check "one suite: its binding is written" points_at tech-hud-e "$CONKY/gtex62-tech-hud-e"
  for id in osa sitrep doctor clean-e; do check "one suite: no binding for $id" no_binding "$id"; done
  check "one suite: site.toml still installed" test -f "$RT/site.toml"
  suite "$CONKY/gtex62-osa" osa
  boot --suite-dir "$CONKY/gtex62-osa"
  check "suite added later gets its own folder" points_at osa "$CONKY/gtex62-osa"

  fresh tech-hud-e
  suite "$CONKY/my osa & co" osa
  boot --suite-dir "$CONKY/my osa & co"
  check "folder name with spaces and &" points_at osa "$CONKY/my osa & co"

  fresh tech-hud-e
  suite "$TMP/home/elsewhere/renamed-osa" osa
  boot --suite-dir "$TMP/home/elsewhere/renamed-osa/"
  check "renamed folder outside the conky root is used" points_at osa "$TMP/home/elsewhere/renamed-osa"
  check "its neighbors in the conky root are still found" points_at tech-hud-e "$CONKY/gtex62-tech-hud-e"

  fresh osa tech-hud-e
  boot
  check "no arguments: osa" points_at osa "$CONKY/gtex62-osa"
  check "no arguments: tech-hud-e is not pointed at osa" points_at tech-hud-e "$CONKY/gtex62-tech-hud-e"
  fresh tech-hud-e
  boot
  check "no arguments, no osa: tech-hud-e found" points_at tech-hud-e "$CONKY/gtex62-tech-hud-e"
  check "no arguments, no osa: no osa binding" no_binding osa

  fresh osa tech-hud-e
  suite "$CONKY/aaa-osa-old" osa
  boot --suite-dir "$CONKY/gtex62-tech-hud-e"
  check "the standard folder name beats a copy" points_at osa "$CONKY/gtex62-osa"
  fresh tech-hud-e
  suite "$CONKY/osa-one" osa; suite "$CONKY/osa-two" osa
  boot --suite-dir "$CONKY/gtex62-tech-hud-e"
  check "two copies, neither standard: nothing written" no_binding osa
  check "two copies, neither standard: warned" said "several folders hold suite osa"

  fresh "${!DIR[@]}"
  boot --suite-dir "$CONKY/gtex62-osa"
  before="$(snapshot)"
  boot --suite-dir "$CONKY/gtex62-osa"
  check "second run changes nothing" test "$(snapshot)" = "$before"

  # Repair of a binding that holds a different suite.
  printf '[panels]\nnotes = true\n' >> "$RT/suites/osa.toml"
  point osa "$CONKY/gtex62-tech-hud-e"
  boot --suite-dir "$CONKY/gtex62-doctor"
  check "wrong suite: repaired" points_at osa "$CONKY/gtex62-osa"
  check "wrong suite: reported" said "holds suite 'tech-hud-e', not 'osa'"
  check "wrong suite: user settings kept" grep -qx 'notes = true' "$RT/suites/osa.toml"
  check "wrong suite: one backup" test "$(backups osa)" -eq 1
  check "wrong suite: backup holds the old path" grep -qF "$CONKY/gtex62-tech-hud-e" "$RT"/suites/osa.toml.bak-*

  point sitrep "$CONKY/gtex62-osa"
  sed -i "s|^suite_manifest = .*|suite_manifest = \"$TMP/custom.toml\"|" "$RT/suites/sitrep.toml"
  boot --suite-dir "$CONKY/gtex62-sitrep"
  check "custom manifest: folder repaired" test "$(repo_of sitrep)" = "$CONKY/gtex62-sitrep"
  check "custom manifest: left as written" grep -qF "suite_manifest = \"$TMP/custom.toml\"" "$RT/suites/sitrep.toml"

  # Everything else is left alone.
  fresh osa tech-hud-e
  boot --suite-dir "$CONKY/gtex62-osa"
  suite "$TMP/home/dev/osa-fork" osa
  point osa "$TMP/home/dev/osa-fork"
  before="$(snapshot)"
  boot --suite-dir "$CONKY/gtex62-osa"
  check "another copy of the same suite: untouched" test "$(snapshot)" = "$before"
  check "another copy of the same suite: no warning" bash -c '! grep -q "^warn" <<<"$1"' _ "$OUT"

  point osa "$TMP/home/unmounted/osa"
  before="$(snapshot)"
  boot --suite-dir "$CONKY/gtex62-osa"
  check "missing folder: untouched" test "$(snapshot)" = "$before"
  check "missing folder: warned" said "suite_repo folder not found"
  check "missing folder: says where the suite is" said "suite osa was found at $CONKY/gtex62-osa"

  mkdir -p "$TMP/home/plain"
  point osa "$TMP/home/plain"
  before="$(snapshot)"
  boot --suite-dir "$CONKY/gtex62-osa"
  check "folder without suite.toml: untouched" test "$(snapshot)" = "$before"
  check "folder without suite.toml: warned" said "no suite.toml in suite_repo"

  fresh osa tech-hud-e
  boot --suite-dir "$CONKY/gtex62-osa"
  point osa "$CONKY/gtex62-tech-hud-e"
  rm -rf "$CONKY/gtex62-osa"
  before="$(snapshot)"
  boot --suite-dir "$CONKY/gtex62-tech-hud-e"
  check "wrong suite, right one not installed: untouched" test "$(snapshot)" = "$before"
  check "wrong suite, right one not installed: warned" said "holds suite 'tech-hud-e'"
}

FLAVORS=0
for awk_bin in gawk mawk; do
  path="$(command -v "$awk_bin")" || continue
  FLAVOR="$awk_bin"; FLAVORS=$((FLAVORS + 1))
  mkdir -p "$TMP/awk"; ln -sfn "$path" "$TMP/awk/awk"
  run_cases
done
[[ "$FLAVORS" -gt 0 ]] || { FLAVOR=awk; mkdir -p "$TMP/awk"; run_cases; }

printf '%d passed, %d failed\n' "$PASS" "$FAIL"
[[ "$FAIL" -eq 0 ]]
