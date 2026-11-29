#!/usr/bin/env bash
# Runs inside the CI emulator job: installs the debug APK, checks that the Python bridge of the 6.1
# interface starts, then takes one screenshot per main page of the 6.1 interface (dark, a few light)
# and one of the classic screen, into ./screens (with a logcat extract and summary.md).
#
# Usage: bash android/scripts/screens.sh <apk path> [package]
#
# Pass/fail does not read WebView text (uiautomator sees little of it). It reads the app's own log
# lines (tag MudaForkUi, versions only, never data):
#   «bridge ready python=… api=…» / «bridge failed <class>: <message>»   WebUiActivity, after ui_init
#   «page connected»                                                      the page sent its hello
#   «classic engine shown version=…» / «classic engine failed …»         the classic screen
#   «layout route=… top=… statusBar=… tabBottom=… navBar=… viewport=WxH overflow=N insets=host|fallback verdict=…»
#       the page, after each render and each bar change: where its title and tab bar are (device px), and
#       how many of its elements are wider than their box or reach past the screen's sides (overflow)
# Fails (exit 1, one-line reason) when the bridge is not ready within SCREENS_BRIDGE_WAIT_S (90 s),
# the page never connects, the classic engine fails, the 6.1 shots are all the same picture, or a page
# is drawn under the system bars (title above the status bar's height, tab bar below the viewport minus
# the navigation bar, or the host's bar sizes never reached the page), or any page reports overflow > 0
# (a button label past its outline, an icon outside its button, a row wider than the screen). Home and a
# profile's settings are also opened once at font size 1.5 on a 360 dp wide screen, the size that showed it.
# Pages are opened by intent extras (ROUTE = a hash route such as «more/profiles», THEME = light|dark),
# so no tap position is guessed. Bounded: every adb call has a timeout and the run stops taking
# shots after SCREENS_BUDGET_S (420 s). It never needs a Discord token (the app has none).
#
# SCREENS_CLASSIC_WALK=1 also walks the classic screen top to bottom at three font sizes, RTL and the
# Give-harem choice (many more shots, several minutes): only when the classic screen changed.
set -u

APK="${1:?apk path required}"
PKG="${2:-com.mudafork.android}"
ACTIVITY="com.mudaremote.android.MainActivity"
OUT="${SCREENS_DIR:-screens}"
MAX_SHOTS=14
BUDGET_S="${SCREENS_BUDGET_S:-420}"
BRIDGE_WAIT_S="${SCREENS_BRIDGE_WAIT_S:-90}"
TAG="MudaForkUi"
EXTRA_ROUTE="com.mudaremote.android.ROUTE"
EXTRA_THEME="com.mudaremote.android.THEME"
EXTRA_CLASSIC="com.mudaremote.android.CLASSIC"

mkdir -p "$OUT"
ROWS="$OUT/.rows"
: > "$ROWS"

log() { echo "[screens] $*"; }

# Every adb call is bounded, so a hung device cannot eat the job's 20 minutes.
adb() { timeout "${ADB_TIMEOUT_S:-30}" adb "$@"; }   # timeout runs the adb binary, not this function

over_budget() { [ "$SECONDS" -ge "$BUDGET_S" ]; }

row() { printf '| %s | %s | %s |\n' "$1" "$2" "$3" >> "$ROWS"; }

# ---------------------------------------------------------------- device helpers

W=1080
H=2400

measure_screen() {
  local size
  size="$(adb shell wm size 2>/dev/null | tr -d '\r' | sed -n 's/.*: *\([0-9]*\)x\([0-9]*\).*/\1 \2/p' | tail -n 1)"
  if [ -n "$size" ]; then
    W="${size% *}"
    H="${size#* }"
  fi
  log "screen ${W}x${H}"
}

shot() {
  # $1 = output file
  adb exec-out screencap -p > "$1" 2>/dev/null
  if [ ! -s "$1" ]; then rm -f "$1"; log "screencap failed for $1"; return 1; fi
  return 0
}

restore_device() {
  command adb shell settings put system font_scale 1.0 >/dev/null 2>&1
  command adb shell settings put global debug.force_rtl 0 >/dev/null 2>&1
  command adb shell wm size reset >/dev/null 2>&1
  command adb shell wm density reset >/dev/null 2>&1
}

# The app's own lines (tag MudaForkUi) since the last «logcat -c».
ui_log() { adb logcat -d -s "$TAG:*" 2>/dev/null | tr -d '\r' | grep -v '^-----'; }

# Wait up to $2 s for a MudaForkUi line matching the ERE $1; prints the line. Returns 1 on timeout.
wait_log() {
  local pattern="$1" limit="$2" start="$SECONDS" line
  while [ $((SECONDS - start)) -lt "$limit" ]; do
    line="$(ui_log | grep -E "$pattern" | tail -n 1)"
    if [ -n "$line" ]; then echo "$line"; return 0; fi
    sleep 2
  done
  return 1
}

# WebView console errors (chromium tag) since the last «logcat -c»: a count, for the summary.
console_errors() {
  adb logcat -d -s "chromium:*" 2>/dev/null | grep -c -E 'CONSOLE.*(Uncaught|Error|error)' || true
}

# Everything that explains a failed start, into $OUT/logcat-$1.txt (no token is ever logged).
dump_diagnostics() {
  local file="$OUT/logcat-$1.txt" pid
  pid="$(adb shell pidof "$PKG" 2>/dev/null | tr -d '\r')"
  {
    echo "== MudaForkUi lines"
    ui_log
    echo "== crash buffer"
    adb logcat -d -b crash 2>/dev/null | tr -d '\r' | tail -n 200
    echo "== app process: ${pid:-not running}"
    if [ -n "$pid" ]; then adb logcat -d --pid="$pid" 2>/dev/null | tr -d '\r' | tail -n 400; fi
    echo "== python / chaquopy / AndroidRuntime / linker / WebView console"
    adb logcat -d 2>/dev/null | tr -d '\r' \
      | grep -E -i "chaquopy|python|AndroidRuntime|UnsatisfiedLink|dlopen|linker|FATAL|CONSOLE|$PKG" | tail -n 400
  } > "$file" 2>&1
  log "diagnostics saved to $file"
}

# One line for why the bridge did not come up.
bridge_reason() {
  local failed fatal pid
  failed="$(ui_log | grep -E 'bridge failed' | tail -n 1 | sed 's/^.*bridge failed/bridge failed/')"
  if [ -n "$failed" ]; then echo "$failed"; return; fi
  fatal="$(adb logcat -d -b crash 2>/dev/null | tr -d '\r' | grep -E 'Exception|Error' | head -n 1 | sed 's/^.*: *\([A-Za-z.]*\(Exception\|Error\)\)/\1/')"
  pid="$(adb shell pidof "$PKG" 2>/dev/null | tr -d '\r')"
  if [ -n "$fatal" ]; then echo "the app crashed: $fatal"; return; fi
  if [ -z "$pid" ]; then echo "no bridge line in ${BRIDGE_WAIT_S} s and the app process is gone"; return; fi
  echo "no «bridge ready» line in ${BRIDGE_WAIT_S} s (app still running: Python start hung?)"
}

RESULT="FAIL"
REASON="not finished"
BRIDGE_LINE=""
finish() {
  # $1 = exit code; writes summary.md (the CI step adds it to the job summary).
  local count
  count="$(find "$OUT" -maxdepth 1 -name '*.png' | wc -l)"
  {
    echo "### Android emulator screens"
    echo
    echo "**$RESULT**: $REASON"
    echo
    echo "- bridge: \`${BRIDGE_LINE:-none}\`"
    echo "- screenshots: $count, time: ${SECONDS} s"
    echo
    echo "| Shot | Status | Notes |"
    echo "|---|---|---|"
    cat "$ROWS"
  } > "$OUT/summary.md"
  rm -f "$ROWS"
  cat "$OUT/summary.md"
  restore_device
  log "$RESULT: $REASON"
  exit "$1"
}

fail() { RESULT="FAIL"; REASON="$1"; finish 1; }

# ---------------------------------------------------------------- the 6.1 interface (WebView)

# Opens the 6.1 interface on a route (empty = home) in a theme; waits for the page's hello.
launch_ui() {
  # $1 = route, $2 = theme
  local args=()
  [ -n "$1" ] && args+=(--es "$EXTRA_ROUTE" "$1")
  [ -n "$2" ] && args+=(--es "$EXTRA_THEME" "$2")
  adb shell am force-stop "$PKG" >/dev/null 2>&1
  adb logcat -c >/dev/null 2>&1
  adb shell am start -W -n "$PKG/$ACTIVITY" "${args[@]}" >/dev/null 2>&1
  wait_log 'page connected|bridge failed' 25 >/dev/null || return 1
  ui_log | grep -q 'bridge failed' && return 2
  sleep 3            # the page asks for its data after hello; let it paint
  return 0
}

# Reads the page's last «layout» line; prints a note, returns 1 when the page is under the system bars.
layout_check() {
  local line top sb tab nb vh src ov
  line="$(wait_log ' layout route=' 6 | sed 's/^.* layout route=/layout route=/')"
  if [ -z "$line" ]; then echo "no layout line"; return 1; fi
  num() { echo "$line" | sed -n "s/.* $1=\([0-9-]*\).*/\1/p"; }
  top="$(num top)"; sb="$(num statusBar)"; tab="$(num tabBottom)"; nb="$(num navBar)"
  vh="$(echo "$line" | sed -n 's/.* viewport=[0-9]*x\([0-9]*\).*/\1/p')"
  src="$(echo "$line" | sed -n 's/.* insets=\([a-z]*\).*/\1/p')"
  ov="$(num overflow)"
  if [ -z "$top" ] || [ -z "$sb" ] || [ -z "$tab" ] || [ -z "$nb" ] || [ -z "$vh" ] || [ -z "$ov" ]; then echo "bad layout line: $line"; return 1; fi
  if [ "$src" != "host" ]; then echo "bar sizes never reached the page ($line)"; return 1; fi
  if [ $((top + 2)) -lt "$sb" ]; then echo "title under the status bar (top=$top statusBar=$sb)"; return 1; fi
  if [ $((tab - 2)) -gt $((vh - nb)) ]; then echo "tab bar under the navigation bar (tabBottom=$tab viewport=$vh navBar=$nb)"; return 1; fi
  if [ "$ov" -gt 0 ]; then echo "$ov element(s) overflow their box or the screen"; return 1; fi
  echo "layout ok (top=$top/$sb tab=$tab/$((vh - nb)) overflow=0)"
}

# One shot row with the layout verdict; counts LAYOUT_FAILS.
shot_with_layout() {
  # $1 = name
  local note status="ok"
  if ! note="$(layout_check)"; then status="FAIL"; LAYOUT_FAILS=$((LAYOUT_FAILS + 1)); fi
  if shot "$OUT/$1.png"; then row "$1" "$status" "$note; console errors: $(console_errors)"; else row "$1" "FAIL" "screencap failed"; fi
}

page_shot() {
  # $1 = route (empty = home), $2 = theme, $3 = name prefix (default webui-<theme>)
  local route="$1" theme="$2" name rc errs
  if over_budget; then row "${route:-home} ($theme)" "skipped" "time budget used"; return 0; fi
  name="${3:-webui-$theme}-$(echo "${route:-home}" | tr '/' '_')"
  launch_ui "$route" "$theme"; rc=$?
  errs="$(console_errors)"
  if [ "$rc" -ne 0 ]; then
    shot "$OUT/$name.png" || true
    row "$name" "FAIL" "$( [ "$rc" -eq 2 ] && echo 'bridge failed' || echo 'page never connected') (console errors: $errs)"
    PAGE_FAILS=$((PAGE_FAILS + 1))
    return 1
  fi
  shot_with_layout "$name"
}

# Frame statistics of fast flings on the Logs list (the page with the most rows).
fling_logs() {
  local i
  over_budget && return 0
  launch_ui "logs" "dark" || return 0
  adb shell dumpsys gfxinfo "$PKG" reset >/dev/null 2>&1
  for i in 1 2 3 4 5 6; do adb shell input swipe $((W / 2)) $((H * 70 / 100)) $((W / 2)) $((H * 25 / 100)) 120 >/dev/null 2>&1; sleep 0.4; done
  for i in 1 2 3 4 5 6; do adb shell input swipe $((W / 2)) $((H * 25 / 100)) $((W / 2)) $((H * 70 / 100)) 120 >/dev/null 2>&1; sleep 0.4; done
  adb shell dumpsys gfxinfo "$PKG" > "$OUT/webui-gfx-logs.txt" 2>&1
  grep -hE "Total frames rendered|Janky frames|90th percentile|99th percentile" "$OUT/webui-gfx-logs.txt" \
    > "$OUT/webui-gfx-summary.txt" 2>/dev/null || true
  cat "$OUT/webui-gfx-summary.txt" 2>/dev/null || true
}

# ---------------------------------------------------------------- the classic screen (native)

# The classic screen: MainActivity with the CLASSIC extra (without it, it opens the 6.1 interface).
launch_app() {
  adb shell am force-stop "$PKG" >/dev/null 2>&1
  sleep 1
  adb shell am start -W -n "$PKG/$ACTIVITY" --ez "$EXTRA_CLASSIC" true >/dev/null 2>&1
  wait_for_render
}

# First render = the "Profiles" card title is on screen (or give up after ~60 s and go on).
wait_for_render() {
  local i
  for i in $(seq 1 30); do
    if ui_dump | grep -q 'text="Profiles"'; then
      log "first render after about $((i * 2)) s"
      sleep 2
      return 0
    fi
    sleep 2
  done
  log "first render not confirmed; continuing"
  return 1
}

ui_dump() {
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
  adb exec-out cat /sdcard/ui.xml 2>/dev/null
}

swipe_up() {   # content moves up: about 70% of the screen
  adb shell input swipe $((W / 2)) $((H * 78 / 100)) $((W / 2)) $((H * 8 / 100)) 450 >/dev/null 2>&1
}

swipe_down() {
  adb shell input swipe $((W / 2)) $((H * 20 / 100)) $((W / 2)) $((H * 80 / 100)) 250 >/dev/null 2>&1
}

scroll_top() {
  local i
  for i in 1 2 3 4 5 6 7 8 9 10 11 12; do swipe_down; done
  sleep 1
}

# Print "x y" of the visible node whose text is exactly $1 (topmost one, never under the dock).
find_text() {
  ui_dump | python3 -I -c '
import html, re, sys
xml = sys.stdin.read()
want, height = sys.argv[1], int(sys.argv[2])
best = None
for m in re.finditer(r"<node [^>]*>", xml):
    node = m.group(0)
    t = re.search(r" text=\"([^\"]*)\"", node)
    if not t:
        continue
    got = html.unescape(t.group(1))
    if want.endswith("*"):
        if not got.startswith(want[:-1]):
            continue
    elif got != want:
        continue
    b = re.search(r"bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", node)
    if not b:
        continue
    x1, y1, x2, y2 = map(int, b.groups())
    cy = (y1 + y2) // 2
    if cy <= 0 or cy > height * 88 // 100:
        continue
    if best is None or cy < best[1]:
        best = ((x1 + x2) // 2, cy)
if best:
    print("%d %d" % best)
' "$1" "$H"
}

# Tap the text $1; scrolls down up to 8 times looking for it. Returns 1 when it was not found.
tap_text() {
  local pos tries=0
  while [ "$tries" -le 8 ]; do
    pos="$(find_text "$1")"
    if [ -n "$pos" ]; then
      adb shell input tap $pos >/dev/null 2>&1
      sleep 1.5
      return 0
    fi
    swipe_up
    sleep 0.8
    tries=$((tries + 1))
  done
  log "text not found: $1"
  return 1
}

# ---------------------------------------------------------------- the walk

walk() {
  # $1 = file prefix (fs100, fs130, rtl)
  local prefix="$1" limit="${2:-$MAX_SHOTS}" i file sum prev=""
  scroll_top
  for i in $(seq 1 "$limit"); do
    file="$(printf '%s/%s-%02d.png' "$OUT" "$prefix" "$i")"
    shot "$file" || break
    sum="$(md5sum < "$file" | cut -d' ' -f1)"
    if [ "$sum" = "$prev" ]; then
      rm -f "$file"          # the screen did not move: the bottom was reached
      break
    fi
    prev="$sum"
    swipe_up
    sleep 0.8
  done
  log "walk $prefix done: $(ls "$OUT" | grep -c "^$prefix-") shots"
}

# Expand the «Main & alts» group (tap its header), then walk with it open, so long switch titles and
# descriptions are on the shots (the group starts collapsed after every launch).
walk_expanded() {
  # $1 = file prefix
  scroll_top
  # the header is found by the start of its description (the name alone also matches the filter chip)
  if tap_text "The first token is the main*"; then
    walk "$1" 24
  else
    log "could not expand Main & alts for $1"
  fi
}

# Scroll down until the visible text $1 (exact, or a prefix when it ends with *) is on screen. Returns 1 when never found.
reveal_text() {
  local tries=0
  while [ "$tries" -le 10 ]; do
    if [ -n "$(find_text "$1")" ]; then return 0; fi
    swipe_up
    sleep 0.8
    tries=$((tries + 1))
  done
  log "text not found: $1"
  return 1
}

# A short upward drag (about a quarter of the screen), to leave room under a row that was just found.
nudge_up() {
  adb shell input swipe $((W / 2)) $((H * 60 / 100)) $((W / 2)) $((H * 35 / 100)) 350 >/dev/null 2>&1
  sleep 0.8
}

# The «Give harem» choice (a collapsible list; only the number of the chosen kind shows under it):
# switch the harem give on (the choice and its numbers stay hidden while it is off), then capture the
# row collapsed, expanded, and after choosing each kind. Files: harem-1-collapsed ... harem-5-pages.
capture_harem_choice() {
  scroll_top
  if ! tap_text "The first token is the main*"; then
    log "could not expand Main & alts for the harem choice"
    return 1
  fi
  if ! tap_text "Alts give harem pages to the main"; then
    log "could not find the harem switch"
    return 1
  fi
  reveal_text "Give when my harem reaches" || return 1
  shot "$OUT/harem-1-collapsed.png" || true
  tap_text "Give when my harem reaches" || return 1
  shot "$OUT/harem-2-expanded.png" || true
  tap_text 'Characters ($mmi)' && shot "$OUT/harem-3-characters.png" || true
  tap_text "Give when my harem reaches" && tap_text 'Harem value ($mmrk)' && shot "$OUT/harem-4-value.png" || true
  tap_text "Give when my harem reaches" && tap_text 'Pages ($mm)' && shot "$OUT/harem-5-pages.png" || true
  log "harem choice shots: $(ls "$OUT" | grep -c '^harem-')"
}

# ---------------------------------------------------------------- the classic deep walk (opt-in)

classic_walk() {
  launch_app

  # 1) normal font
  walk fs100

  # 1b) the Give-harem choice: collapsed, expanded, and after choosing each kind; then a fresh launch
  capture_harem_choice || true
  launch_app

  # 2) header action «Keep running», then one dialog (Rename on a profile)
  scroll_top
  if tap_text "Keep running"; then
    shot "$OUT/keep-running-tap.png" || true
  fi
  scroll_top
  if tap_text "Rename"; then
    shot "$OUT/dialog-rename.png" || true
    adb shell input keyevent KEYCODE_BACK >/dev/null 2>&1
    sleep 1
  fi

  # 3) frame statistics for a scripted scroll down and up
  adb shell dumpsys gfxinfo "$PKG" reset >/dev/null 2>&1
  scroll_top
  for i in 1 2 3 4 5 6; do swipe_up; sleep 0.3; done
  for i in 1 2 3 4 5 6; do swipe_down; sleep 0.3; done
  adb shell dumpsys gfxinfo "$PKG" framestats > "$OUT/gfx.txt" 2>&1

  # 4) large system font
  adb shell settings put system font_scale 1.3 >/dev/null 2>&1
  sleep 2
  launch_app
  walk fs130
  walk_expanded fs130-open
  adb shell settings put system font_scale 1.0 >/dev/null 2>&1

  # 4b) a larger font still (1.5): long titles must wrap, never clip, with the group closed and open
  adb shell settings put system font_scale 1.5 >/dev/null 2>&1
  sleep 2
  launch_app
  walk fs150
  walk_expanded fs150-open
  adb shell settings put system font_scale 1.0 >/dev/null 2>&1

  # 5) right-to-left layout
  adb shell settings put global debug.force_rtl 1 >/dev/null 2>&1
  sleep 2
  launch_app
  walk rtl
  adb shell settings put global debug.force_rtl 0 >/dev/null 2>&1
}

# ---------------------------------------------------------------- main

adb wait-for-device
adb shell input keyevent KEYCODE_WAKEUP >/dev/null 2>&1
adb shell wm dismiss-keyguard >/dev/null 2>&1
# Phone-like screen: 1080 x 2400 at 420 dpi.
adb shell wm size 1080x2400 >/dev/null 2>&1
adb shell wm density 420 >/dev/null 2>&1
adb shell settings put system font_scale 1.0 >/dev/null 2>&1
adb shell settings put global debug.force_rtl 0 >/dev/null 2>&1
measure_screen

log "installing $APK"
if ! ADB_TIMEOUT_S=240 adb install -r -g "$APK"; then
  fail "the APK did not install"
fi
adb shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS >/dev/null 2>&1

# 1) health: the default launch opens the 6.1 interface; its bridge must say «ready».
log "waiting up to ${BRIDGE_WAIT_S} s for «bridge ready»"
adb logcat -c >/dev/null 2>&1
adb shell am start -W -n "$PKG/$ACTIVITY" >/dev/null 2>&1
BRIDGE_LINE="$(wait_log 'bridge (ready|failed)' "$BRIDGE_WAIT_S" | sed 's/^.*\(bridge \(ready\|failed\)\)/\1/')"
case "$BRIDGE_LINE" in
  "bridge ready"*) log "$BRIDGE_LINE" ;;
  *)
    REASON_LINE="$(bridge_reason)"
    BRIDGE_LINE="${BRIDGE_LINE:-$REASON_LINE}"
    dump_diagnostics bridge
    shot "$OUT/bridge-not-ready.png" && row "bridge-not-ready" "FAIL" "see logcat-bridge.txt" || true
    fail "the Python bridge did not start: $REASON_LINE"
    ;;
esac
if ! wait_log 'page connected' 25 >/dev/null; then
  dump_diagnostics page
  shot "$OUT/page-not-connected.png" && row "page-not-connected" "FAIL" "see logcat-page.txt" || true
  fail "the bridge is ready but the page never sent its hello (WebView or page script failed)"
fi
sleep 3
LAYOUT_FAILS=0
shot_with_layout "webui-dark-home"

# 2) the 6.1 pages by route, dark (the default theme). 7 shots with home.
PAGE_FAILS=0
for route in settings settings/main-and-alts logs more more/profiles more/updates; do
  page_shot "$route" dark || true
done

# 2b) large text on a narrow phone (the owner's 6.1.0 report): font size 1.5 at 360 dp (density 480),
# home and a profile's settings (its «Account token» group first). Restored right after.
adb shell settings put system font_scale 1.5 >/dev/null 2>&1
adb shell wm density 480 >/dev/null 2>&1
sleep 2
page_shot "" dark webui-fs150 || true
page_shot "settings" dark webui-fs150 || true
adb shell settings put system font_scale 1.0 >/dev/null 2>&1
adb shell wm density 420 >/dev/null 2>&1
sleep 1
[ "$PAGE_FAILS" -gt 0 ] && dump_diagnostics pages

fling_logs || true
adb shell dumpsys meminfo "$PKG" > "$OUT/webui-mem.txt" 2>&1

# 3) the classic screen (the fallback): one shot, and its own engine line.
CLASSIC_LINE=""
if ! over_budget; then
  adb shell am force-stop "$PKG" >/dev/null 2>&1
  adb logcat -c >/dev/null 2>&1
  adb shell am start -W -n "$PKG/$ACTIVITY" --ez "$EXTRA_CLASSIC" true >/dev/null 2>&1
  CLASSIC_LINE="$(wait_log 'classic engine (shown|failed)' 45 | sed 's/^.*\(classic engine\)/\1/')"
  sleep 2
  shot "$OUT/classic.png" || true
  case "$CLASSIC_LINE" in
    "classic engine shown"*) row "classic" "ok" "$CLASSIC_LINE" ;;
    *) row "classic" "FAIL" "${CLASSIC_LINE:-no classic engine line in 45 s}"; dump_diagnostics classic ;;
  esac
  adb shell dumpsys meminfo "$PKG" > "$OUT/classic-mem.txt" 2>&1
fi

# 4) opt-in: the classic screen top to bottom (font sizes, RTL, the harem choice).
if [ "${SCREENS_CLASSIC_WALK:-0}" = "1" ] && ! over_budget; then
  classic_walk
  row "classic walk" "done" "$(ls "$OUT" | grep -cE '^(fs|rtl|harem)') shots"
fi

# ---------------------------------------------------------------- verdict

ls -l "$OUT"
DARK_DISTINCT="$(find "$OUT" -maxdepth 1 -name 'webui-dark-*.png' -exec md5sum {} + 2>/dev/null | cut -d' ' -f1 | sort -u | wc -l)"
if [ "$PAGE_FAILS" -gt 0 ]; then
  fail "$PAGE_FAILS 6.1 page(s) did not open (see the table and logcat-pages.txt)"
fi
if [ "$LAYOUT_FAILS" -gt 0 ]; then
  fail "$LAYOUT_FAILS 6.1 page(s) drawn under the system bars or overflowing (see the table)"
fi
if [ "$DARK_DISTINCT" -lt 3 ]; then
  fail "only $DARK_DISTINCT different 6.1 pictures: the pages did not render (blank WebView?)"
fi
case "$CLASSIC_LINE" in
  "classic engine shown"*) ;;
  *) fail "the classic screen did not show the engine version: ${CLASSIC_LINE:-no line}" ;;
esac
RESULT="PASS"
REASON="bridge ready, $DARK_DISTINCT distinct 6.1 pages clear of the system bars with nothing overflowing (also at font 1.5), classic engine shown"
finish 0
