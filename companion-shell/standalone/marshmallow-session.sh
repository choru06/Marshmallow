#!/bin/sh
# SPDX-License-Identifier: MIT
# Prototype login/session launcher for marshmallow-compositor.
# Display managers run it via companion-shell/standalone/marshmallow.desktop
# (Exec=marshmallow-session --native, so install it on PATH under that name).
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)

usage() {
    cat <<'EOF'
Usage: marshmallow-session.sh [--nested | --native] [options]

  --nested   run the compositor in a window inside the current desktop (safe test; default)
             keep the host D-Bus/systemd activation environment unchanged
  --native   run on KMS/libinput from a TTY or display manager (prototype)
  --allow-active-takeover
             accepted for compatibility with --native; taking over the console
             or greeter's display is already the compositor's default
  --no-xwayland
             disable automatic xwayland-satellite support
  --transform VALUE
             pass the output transform to the compositor (for example, 90)
  --log PATH redirect compositor output to PATH, rotating the old file to PATH.prev
             (native default: $XDG_STATE_HOME/marshmallow/compositor.log,
              or $HOME/.local/state/marshmallow/compositor.log; nested: terminal)
  --check    report required and optional runtime tools, then exit without starting
  --dry-run  print the environment and command, execute nothing
  --help     show this help

Environment:
  MARSHMALLOW_COMPOSITOR_BIN  path to marshmallow-compositor (default: PATH lookup)
  MARSHMALLOW_SHELL_DIR       companion-shell directory containing start.sh
  MARSHMALLOW_DAEMON          optional path to marshmallow-daemon
EOF
}

mode=nested
dry=0
takeover=0
check=0
xwayland=1
transform=
log_path=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --nested) mode=nested ;;
        --native) mode=native ;;
        --allow-active-takeover) takeover=1 ;;
        --no-xwayland) xwayland=0 ;;
        --transform|--log)
            option=$1
            [ "$#" -ge 2 ] || { printf '%s requires a value.\n' "$option" >&2; exit 2; }
            case "$2" in
                ''|--*) printf '%s requires a value.\n' "$option" >&2; exit 2 ;;
            esac
            case "$option" in
                --transform) transform=$2 ;;
                --log) log_path=$2 ;;
            esac
            shift
            ;;
        --check) check=1 ;;
        --dry-run) dry=1 ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done
if [ "$takeover" = 1 ] && [ "$mode" != native ]; then
    echo '--allow-active-takeover requires --native.' >&2
    exit 2
fi

# Resolve both source-tree and separately installed launchers. Do not parse ls
# output: bundle names and user paths may contain whitespace or shell syntax.
SHELL_START=
if [ -n "${MARSHMALLOW_SHELL_DIR:-}" ] && [ -f "$MARSHMALLOW_SHELL_DIR/start.sh" ] && [ -r "$MARSHMALLOW_SHELL_DIR/start.sh" ]; then
    SHELL_START=$MARSHMALLOW_SHELL_DIR/start.sh
elif [ -f "$base/../start.sh" ] && [ -r "$base/../start.sh" ]; then
    SHELL_START=$base/../start.sh
else
    latest_bundle=
    for bundle in "${XDG_DATA_HOME:-$HOME/.local/share}"/marshmallow-standalone/*; do
        [ -f "$bundle/companion-shell/start.sh" ] && [ -r "$bundle/companion-shell/start.sh" ] || continue
        # POSIX find compares mtimes without relying on the non-POSIX test -nt.
        # Equal mtimes select the later candidate in the shell's sorted glob.
        if [ -z "$latest_bundle" ] || [ -z "$(find "$latest_bundle" -prune -newer "$bundle" -print)" ]; then
            latest_bundle=$bundle
        fi
    done
    if [ -n "$latest_bundle" ]; then
        SHELL_START=$latest_bundle/companion-shell/start.sh
    else
        for directory in /usr/local/share/marshmallow/companion-shell /usr/share/marshmallow/companion-shell; do
            if [ -f "$directory/start.sh" ] && [ -r "$directory/start.sh" ]; then
                SHELL_START=$directory/start.sh
                break
            fi
        done
    fi
fi
compositor=${MARSHMALLOW_COMPOSITOR_BIN:-marshmallow-compositor}
if [ -z "${MARSHMALLOW_DAEMON:-}" ]; then
    shell_dir=${SHELL_START%/*}
    if [ -n "$SHELL_START" ] && [ -x "$shell_dir/bin/marshmallow-daemon" ]; then
        MARSHMALLOW_DAEMON=$shell_dir/bin/marshmallow-daemon
    elif [ -n "$SHELL_START" ] && [ -x "$shell_dir/../build/standalone-rust/release/marshmallow-daemon" ]; then
        MARSHMALLOW_DAEMON=$shell_dir/../build/standalone-rust/release/marshmallow-daemon
    else
        MARSHMALLOW_DAEMON=marshmallow-daemon
    fi
fi
export MARSHMALLOW_DAEMON

resolve_compositor() {
    location=$(command -v "$1" 2>/dev/null) || return 1
    [ -f "$location" ] && [ -x "$location" ] || return 1
    # Preserve the path's components (including symlinks) while making the
    # selection independent of the working directory of spawned clients.
    case "$location" in
        /*) printf '%s\n' "$location" ;;
        *) printf '%s/%s\n' "$(pwd -P)" "$location" ;;
    esac
}

if [ "$check" = 1 ]; then
    ready=0
    report_required() {
        if location=$(command -v "$2" 2>/dev/null); then
            printf 'required: %s: %s\n' "$1" "$location"
        else
            printf 'required: %s: missing (%s)\n' "$1" "$2"
            ready=1
        fi
    }
    if location=$(resolve_compositor "$compositor"); then
        printf 'required: marshmallow-compositor: %s\n' "$location"
    else
        printf 'required: marshmallow-compositor: missing (%s)\n' "$compositor"
        ready=1
    fi
    report_required marshmallow-daemon "$MARSHMALLOW_DAEMON"
    if [ -n "$SHELL_START" ]; then
        printf 'required: shell start.sh: %s\n' "$SHELL_START"
    else
        printf '%s\n' 'required: shell start.sh: missing (set MARSHMALLOW_SHELL_DIR)'
        ready=1
    fi
    for tool in qs python3 busctl; do report_required "$tool" "$tool"; done
    for tool in xwayland-satellite xdg-desktop-portal-wlr wlr-randr grim slurp gammastep wlsunset; do
        if location=$(command -v "$tool" 2>/dev/null); then
            printf 'optional: %s: %s\n' "$tool" "$location"
        elif [ "$tool" = xwayland-satellite ]; then
            printf '%s\n' 'optional: xwayland-satellite: missing (X11-only apps will not open; install the xwayland-satellite package)'
        else
            printf 'optional: %s: missing\n' "$tool"
        fi
    done
    cards=0
    for card in /dev/dri/card*; do
        [ -e "$card" ] || continue
        printf 'DRM: %s\n' "$card"
        cards=1
    done
    [ "$cards" = 1 ] || printf '%s\n' 'DRM: /dev/dri/card*: unavailable (needed for native KMS)'
    exit "$ready"
fi

if [ "$dry" = 0 ]; then
    compositor=$(resolve_compositor "$compositor") || { echo "marshmallow-compositor not found (set MARSHMALLOW_COMPOSITOR_BIN)." >&2; exit 1; }
    export MARSHMALLOW_COMPOSITOR_BIN="$compositor"
    [ -n "$SHELL_START" ] || { echo 'Shell launcher not found (set MARSHMALLOW_SHELL_DIR).' >&2; exit 1; }
fi

export XDG_CURRENT_DESKTOP=marshmallow
export XDG_SESSION_DESKTOP=marshmallow
export XDG_SESSION_TYPE=wayland
export MARSHMALLOW_STANDALONE=1
export MARSHMALLOW_COMPOSITOR=marshmallow
# Set again below only when this launch has no X11 support; never inherit it.
unset MARSHMALLOW_XWAYLAND_MISSING
# Cursor size default (a user-supplied value wins); the theme is propagated only when set.
XCURSOR_SIZE="${XCURSOR_SIZE:-24}"
export XCURSOR_SIZE
cursor_vars=XCURSOR_SIZE
if [ -n "${XCURSOR_THEME:-}" ]; then
    export XCURSOR_THEME
    cursor_vars="$cursor_vars XCURSOR_THEME"
fi

# Input method for Wayland and XWayland clients. Only when fcitx5 is installed,
# and a user-supplied value always wins.
im_vars=
if command -v fcitx5 >/dev/null 2>&1; then
    GTK_IM_MODULE="${GTK_IM_MODULE:-fcitx}"
    QT_IM_MODULE="${QT_IM_MODULE:-fcitx}"
    XMODIFIERS="${XMODIFIERS:-@im=fcitx}"
    export GTK_IM_MODULE QT_IM_MODULE XMODIFIERS
    im_vars=' GTK_IM_MODULE QT_IM_MODULE XMODIFIERS'
fi

shell_quote() {
    printf "'"
    printf '%s' "$1" | sed "s/'/'\\\\''/g"
    printf "'"
}

# Quote the assignment as shell data, including quotes, dollars and backticks in
# installation paths. The spawn command also stays usable outside this process.
spawn="SHELL_START=$(shell_quote "$SHELL_START"); "
if [ "$mode" = native ]; then
    # The user bus and systemd user manager are shared with the host in a
    # nested session. Publishing its temporary socket there would redirect
    # host service activation even after the nested compositor exits.
    # Only the actual login session publishes its activation environment.
    spawn="$spawn"'dbus-update-activation-environment --systemd WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE DISPLAY '"$cursor_vars$im_vars"' >/dev/null 2>&1 || true; systemctl --user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE DISPLAY '"$cursor_vars$im_vars"' >/dev/null 2>&1 || true; '
    # Native KMS refuses to combine with the config autostart list.
    set -- --backend headless --no-autostart --headless-gles --native-output auto auto \
        --render-node auto --native-gbm --input-auto --native-resume
    [ "$takeover" = 1 ] && set -- "$@" --allow-active-takeover
    [ -n "$log_path" ] || log_path=${XDG_STATE_HOME:-$HOME/.local/state}/marshmallow/compositor.log
else
    set -- --backend winit
fi
spawn="$spawn"'sh "$SHELL_START" --run'
[ -z "$transform" ] || set -- "$@" --transform "$transform"
xwayland_state=off
if [ "$xwayland" = 1 ]; then
    if command -v xwayland-satellite >/dev/null 2>&1; then
        xwayland_state=on
        set -- "$@" --xwayland-satellite
    else
        # Say so instead of letting X11-only apps fail silently. The shell
        # launcher (start.sh --run) turns this into a desktop notification.
        xwayland_state=missing
        export MARSHMALLOW_XWAYLAND_MISSING=1
    fi
fi
set -- "$@" --spawn "$spawn"

if [ "$dry" = 1 ]; then
    printf 'mode=%s\n' "$mode"
    printf '%s\n' "XDG_CURRENT_DESKTOP=$XDG_CURRENT_DESKTOP" "XDG_SESSION_DESKTOP=$XDG_SESSION_DESKTOP" \
        "XDG_SESSION_TYPE=$XDG_SESSION_TYPE" "MARSHMALLOW_STANDALONE=$MARSHMALLOW_STANDALONE" \
        "MARSHMALLOW_COMPOSITOR=$MARSHMALLOW_COMPOSITOR" "SHELL_START=$SHELL_START"
    printf 'log=%s\n' "${log_path:-terminal}"
    printf 'xwayland=%s\n' "$xwayland_state"
    printf 'command: '
    shell_quote "$compositor"
    for arg in "$@"; do printf ' '; shell_quote "$arg"; done
    printf '\n'
    exit 0
fi
xwayland_warning='marshmallow-session: xwayland-satellite not found; X11-only apps will not open. Install the xwayland-satellite package, or pass --no-xwayland to silence this.'
if [ -n "$log_path" ]; then
    mkdir -p -- "$(dirname -- "$log_path")"
    if [ -e "$log_path" ]; then mv -f -- "$log_path" "$log_path.prev"; fi
    [ "$xwayland_state" != missing ] || printf '%s\n' "$xwayland_warning" >>"$log_path"
    exec "$compositor" "$@" >>"$log_path" 2>&1
fi
[ "$xwayland_state" != missing ] || printf '%s\n' "$xwayland_warning" >&2
exec "$compositor" "$@"
