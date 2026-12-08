#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || ! -x $1 ]]; then
    echo "Usage: $0 /path/to/marshmallow-compositor [LOG_DIRECTORY]" >&2
    exit 2
fi
binary=$1
runtime=$(mktemp -d)
logs=${2:-$runtime/logs}
mkdir -p "$logs"
pids=()
cleanup() {
    local result=$?
    if ((result)); then tail -n 18 -- "$logs"/*.log >&2 || :; fi
    if ((${#pids[@]})); then kill "${pids[@]}" 2>/dev/null || :; wait || :; fi
    rm -rf -- "$runtime"
}
trap cleanup EXIT
await() {
    for attempt in {1..70}; do if "$@"; then return; fi; sleep .12; done
    printf 'Timed out waiting for %s\n' "$*" >&2
    return 1
}
Xvfb -displayfd 3 -screen 0 1280x800x24 -nolisten tcp 3>"$runtime/display" >"$logs/xvfb.log" 2>&1 &
pids+=("$!")
await test -s "$runtime/display"
export DISPLAY=":$(<"$runtime/display")" XDG_RUNTIME_DIR="$runtime"
unset WAYLAND_DISPLAY WAYLAND_SOCKET
printf '[keyboard]\nlayout = "us"\n' > "$runtime/compositor.toml"
LIBGL_ALWAYS_SOFTWARE=1 "$binary" --backend winit --no-autostart --size 1280x800 --socket card-test --config "$runtime/compositor.toml" >"$logs/compositor.log" 2>&1 &
pids+=("$!")
await test -S "$runtime/card-test"
window=$(timeout 8 xdotool search --sync --onlyvisible --name '^Marshmallow compositor \(nested\)$')
xdotool windowfocus --sync "$window"
export WAYLAND_DISPLAY=card-test
stdbuf -oL wev > "$logs/candidate.log" 2>&1 &
pids+=("$!")
await grep -q 'wl_keyboard.*enter:' "$logs/candidate.log"
stdbuf -oL wev > "$logs/anchor.log" 2>&1 &
pids+=("$!")
await grep -q 'wl_keyboard.*enter:' "$logs/anchor.log"
xdotool key Super_L+Left
await grep -q 'configure: width: 640; height: 800' "$logs/anchor.log"
pixel() { import -window "$window" -crop 1x1+1100+80 -depth 8 rgb:- | od -An -tu1; }
initial=$(pixel)
card_visible() { [[ $(pixel) != "$initial" ]]; }
xdotool key Super_L+Alt_L+a
await card_visible
xdotool mousemove --window "$window" 800 410 keydown Super_L click 1 keyup Super_L
sleep .35
if grep -q 'configure: width: 640; height: 800' "$logs/candidate.log"; then
    echo 'A modified click was incorrectly treated as a card selection' >&2
    exit 1
fi
xdotool mousemove --window "$window" 200 200 click 1 key Super_L+Alt_L+a
await card_visible

# The chooser owns this press. Switching modals must cancel the pick,
# swallow its release and deliver the first later desktop click normally.
count() { grep -c -- "$1" "$2" || :; }
anchor_leaves=$(count 'wl_keyboard.*leave:' "$logs/anchor.log")
offer_pixel=$(pixel)
import -window "$window" "$logs/snap-assist.png"
xdotool mousemove --window "$window" 800 410 mousedown 1 key Super_L+Tab
overview_open() {
    [[ $(count 'wl_keyboard.*leave:' "$logs/anchor.log") -gt $anchor_leaves && $(pixel) != "$offer_pixel" ]]
}
await overview_open
import -window "$window" "$logs/overview.png"
anchor_enters=$(count 'wl_keyboard.*enter:' "$logs/anchor.log")
candidate_enters=$(count 'wl_keyboard.*enter:' "$logs/candidate.log")
xdotool mousemove --window "$window" 1000 410 mouseup 1
sleep .25
if [[ $(count 'wl_keyboard.*enter:' "$logs/anchor.log") -ne $anchor_enters ||
      $(count 'wl_keyboard.*enter:' "$logs/candidate.log") -ne $candidate_enters ]] ||
    grep -q 'configure: width: 640; height: 800' "$logs/candidate.log"; then
    echo 'The old chooser release selected a window' >&2
    exit 1
fi
xdotool key Escape
desktop_restored() {
    [[ $(count 'wl_keyboard.*enter:' "$logs/anchor.log") -gt $anchor_enters && $(pixel) == "$initial" ]]
}
await desktop_restored
import -window "$window" "$logs/desktop-after-overview.png"
anchor_buttons=$(count 'wl_pointer.*button:' "$logs/anchor.log")
xdotool mousemove --window "$window" 200 200 click 1
desktop_click_delivered() { [[ $(count 'wl_pointer.*button:' "$logs/anchor.log") -eq $((anchor_buttons + 2)) ]]; }
await desktop_click_delivered
echo 'Overview dismissed the held Snap Assist card, drained its release and preserved the next desktop click.'

xdotool key Super_L+Alt_L+a
await card_visible
xdotool mousemove --window "$window" 800 410 click 1
await grep -q 'configure: width: 640; height: 800' "$logs/candidate.log"
echo 'The live card accepted a plain click and left the modified click to window commands.'
