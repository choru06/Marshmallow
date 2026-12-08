#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

if [[ $# != 1 || ! -x $1 ]]; then
    echo "Usage: $0 /path/to/marshmallow-compositor" >&2
    exit 2
fi

work=$(mktemp -d)
pids=()
cleanup() {
    local result=$?
    if (( result != 0 )); then
        tail -n 25 "$work"/*.log >&2 || true
    fi
    if ((${#pids[@]})); then
        kill "${pids[@]}" 2>/dev/null || true
        wait || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT

await() {
    for attempt in {1..200}; do
        if "$@"; then return 0; fi
        sleep .1
    done
    printf 'Timed out waiting for %s\n' "$*" >&2
    return 1
}

Xvfb -displayfd 3 -screen 0 1280x800x24 -nolisten tcp 3>"$work/display" >"$work/xvfb.log" 2>&1 &
pids+=("$!")
await test -s "$work/display"
export DISPLAY=":$(<"$work/display")" XDG_RUNTIME_DIR="$work"
unset WAYLAND_DISPLAY WAYLAND_SOCKET

printf '[keyboard]\nlayout = "us"\n' > "$work/config.toml"
LIBGL_ALWAYS_SOFTWARE=1 WINIT_UNIX_BACKEND=x11 "$1" --backend winit --socket focus-test \
    --config "$work/config.toml" >"$work/winit.log" 2>&1 &
pids+=("$!")
window=$(timeout 10 xdotool search --sync --onlyvisible --name '^Marshmallow compositor \(nested\)$')
await test -S "$work/focus-test"
xmessage -name focus-other other >"$work/xmessage.log" 2>&1 &
pids+=("$!")
other=$(timeout 10 xdotool search --sync --onlyvisible --classname '^focus-other$')
WAYLAND_DISPLAY=focus-test stdbuf -oL wev >"$work/wev.log" 2>&1 &
pids+=("$!")
await grep -q 'wl_keyboard.*enter:' "$work/wev.log"

xdotool windowfocus --sync "$window" keydown Shift_L
await grep -q 'key: 50; state: 1' "$work/wev.log"
xdotool windowfocus --sync "$other" keyup Shift_L
xdotool windowfocus --sync "$window" key a
await grep -Eq 'sym:[[:blank:]]+[aA][[:blank:]]' "$work/wev.log"
grep -q 'key: 50; state: 0' "$work/wev.log"
grep -Eq 'sym:[[:blank:]]+a[[:blank:]]' "$work/wev.log"

# Keep the physical button pressed while the host window loses focus.
# The nested client must see the synthesized release before X sends mouseup.
xdotool mousemove --window "$window" 640 400
await grep -q 'wl_pointer.*enter:' "$work/wev.log"
xdotool mousedown 1
await grep -Fq 'button: 272 (left), state: 1' "$work/wev.log"
xdotool windowfocus --sync "$other"
await grep -Fq 'button: 272 (left), state: 0' "$work/wev.log"

xdotool mouseup 1
xdotool windowfocus --sync "$window" click 1
two_left_button_releases() {
    [[ $(grep -Fc 'button: 272 (left), state: 0' "$work/wev.log") == 2 ]]
}
await two_left_button_releases
