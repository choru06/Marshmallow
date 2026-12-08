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
xdotool mousemove --window "$window" 800 410 click 1
await grep -q 'configure: width: 640; height: 800' "$logs/candidate.log"
echo 'The live card accepted a plain click and left the modified click to window commands.'
