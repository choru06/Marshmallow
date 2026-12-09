#!/bin/sh
# SPDX-License-Identifier: MIT
# Prototype login/session launcher for marshmallow-compositor.
# Display managers run it via companion-shell/standalone/marshmallow.desktop
# (Exec=marshmallow-session, so install it on PATH under that name).
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)

usage() {
    cat <<'EOF'
Usage: marshmallow-session.sh [--nested | --native] [--allow-active-takeover] [--dry-run] [--help]

  --nested   run the compositor in a window inside the current desktop (safe test; default)
  --native   run on KMS/libinput from a TTY or display manager (prototype)
  --allow-active-takeover
             pass through to the compositor with --native (needs compositor support)
  --dry-run  print the environment and command, execute nothing
  --help     show this help

Environment:
  MARSHMALLOW_COMPOSITOR_BIN  path to marshmallow-compositor (default: PATH lookup)
EOF
}

mode=nested
dry=0
takeover=0
for arg in "$@"; do
    case "$arg" in
        --nested) mode=nested ;;
        --native) mode=native ;;
        --allow-active-takeover) takeover=1 ;;
        --dry-run) dry=1 ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
if [ "$takeover" = 1 ] && [ "$mode" != native ]; then
    echo '--allow-active-takeover requires --native.' >&2
    exit 2
fi

SHELL_START="$base/../start.sh"
compositor=${MARSHMALLOW_COMPOSITOR_BIN:-marshmallow-compositor}
if [ "$dry" = 0 ]; then
    command -v "$compositor" >/dev/null 2>&1 || { echo "marshmallow-compositor not found (set MARSHMALLOW_COMPOSITOR_BIN)." >&2; exit 1; }
    [ -f "$SHELL_START" ] || { echo "Shell launcher not found: $SHELL_START" >&2; exit 1; }
fi

export XDG_CURRENT_DESKTOP=marshmallow
export XDG_SESSION_DESKTOP=marshmallow
export XDG_SESSION_TYPE=wayland
export MARSHMALLOW_STANDALONE=1
export MARSHMALLOW_COMPOSITOR=marshmallow

spawn="sh \"$SHELL_START\" --run"
if [ "$mode" = native ]; then
    # Native KMS refuses to combine with the config autostart list.
    set -- --backend headless --no-autostart --headless-gles --native-output auto auto \
        --render-node auto --native-gbm --input-auto --native-resume
    [ "$takeover" = 1 ] && set -- "$@" --allow-active-takeover
else
    set -- --backend winit
fi
set -- "$@" --spawn "$spawn"

if [ "$dry" = 1 ]; then
    echo "mode=$mode"
    for name in XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE MARSHMALLOW_STANDALONE MARSHMALLOW_COMPOSITOR; do
        eval "echo \"$name=\$$name\""
    done
    printf 'command: %s' "$compositor"
    for arg in "$@"; do printf " '%s'" "$arg"; done
    printf '\n'
    exit 0
fi
exec "$compositor" "$@"
