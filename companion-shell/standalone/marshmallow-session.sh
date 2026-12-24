#!/bin/sh
# SPDX-License-Identifier: MIT
# Prototype login/session launcher for marshmallow-compositor.
# Display managers run it via companion-shell/standalone/marshmallow.desktop
# (Exec=marshmallow-session --native, so install it on PATH under that name)
# and marshmallow-safe-mode.desktop (Exec=marshmallow-session --native --safe-mode).
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)

usage() {
    cat <<'EOF'
Usage: marshmallow-session.sh [--nested | --native] [options]

  --nested   run the compositor in a window inside the current desktop (safe test; default)
             skip config autostart and keep the host D-Bus/systemd environment unchanged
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
  --safe-mode
             with --native, start with built-in default settings, no XWayland and a
             software cursor (also used automatically after an early start failure)
  --recovery-status
             print the recorded native start failures and the next start mode as JSON
  --reset-recovery
             forget recorded start failures so the next login uses your settings again
  --report   print a shareable, read-only diagnostic report (user paths, names, window
             titles, network names, addresses and secrets masked; nothing is uploaded)
  --output PATH
             with --report, save it to a new file with mode 0600 instead (never overwrites)
  --check    report required and optional runtime tools, then exit without starting
             --native also requires DRM card/render nodes, seat access and start recovery
  --dry-run  print the environment and command, execute nothing
  --help     show this help

Environment:
  MARSHMALLOW_COMPOSITOR_BIN  path to marshmallow-compositor (default: shell's bin, then PATH)
  MARSHMALLOW_SHELL_DIR       companion-shell directory containing start.sh
  MARSHMALLOW_DAEMON          optional path to marshmallow-daemon
  MARSHMALLOW_SLEEP_GUARD     set to 0 if another service handles sleep locking
EOF
}

mode=nested
dry=0
takeover=0
check=0
safe=0
recovery=
report=0
output=
xwayland=1
transform=
log_path=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --nested) mode=nested ;;
        --native) mode=native ;;
        --allow-active-takeover) takeover=1 ;;
        --no-xwayland) xwayland=0 ;;
        --safe-mode) safe=1 ;;
        --recovery-status) recovery=status ;;
        --reset-recovery) recovery=reset ;;
        --report) report=1 ;;
        --transform|--log|--output)
            option=$1
            [ "$#" -ge 2 ] || { printf '%s requires a value.\n' "$option" >&2; exit 2; }
            case "$2" in
                ''|--*) printf '%s requires a value.\n' "$option" >&2; exit 2 ;;
            esac
            case "$option" in
                --transform) transform=$2 ;;
                --log) log_path=$2 ;;
                --output) output=$2 ;;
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
if [ "$safe" = 1 ] && [ "$mode" != native ]; then
    echo '--safe-mode requires --native.' >&2
    exit 2
fi
if [ -n "$output" ] && [ "$report" = 0 ]; then
    echo '--output requires --report.' >&2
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
shell_dir=${SHELL_START%/*}
compositor=${MARSHMALLOW_COMPOSITOR_BIN:-}
if [ -z "$compositor" ]; then
    compositor=$shell_dir/bin/marshmallow-compositor
    if [ -z "$SHELL_START" ] || [ ! -f "$compositor" ] || [ ! -x "$compositor" ]; then
        compositor=marshmallow-compositor
    fi
fi
if [ -z "${MARSHMALLOW_DAEMON:-}" ]; then
    if [ -n "$SHELL_START" ] && [ -x "$shell_dir/bin/marshmallow-daemon" ]; then
        MARSHMALLOW_DAEMON=$shell_dir/bin/marshmallow-daemon
    elif [ -n "$SHELL_START" ] && [ -x "$shell_dir/../build/standalone-rust/release/marshmallow-daemon" ]; then
        MARSHMALLOW_DAEMON=$shell_dir/../build/standalone-rust/release/marshmallow-daemon
    else
        MARSHMALLOW_DAEMON=marshmallow-daemon
    fi
fi
export MARSHMALLOW_DAEMON
# Native starts run through the start-failure guard of the selected shell tree.
readable_script() {
    [ -f "$1" ] && [ -r "$1" ] && [ -s "$1" ]
}
start_guard=$shell_dir/standalone/compositor_start_guard.py
missing_helper=
if [ -z "$SHELL_START" ] || ! readable_script "$start_guard"; then
    missing_helper=$start_guard
    start_guard=
fi
managed=
if [ "$mode" = native ] && [ -n "$start_guard" ]; then
    for helper in "$shell_dir/standalone/session_supervisor.py" "$shell_dir/standalone/session_start_guard.py" \
                  "$shell_dir/standalone/start.sh" "$SHELL_START"; do
        if ! readable_script "$helper"; then
            missing_helper=$helper
            break
        fi
    done
    [ -n "$missing_helper" ] || managed=--managed
fi
if [ -n "$recovery" ]; then
    [ -n "$start_guard" ] || { echo 'Start recovery helper not found (set MARSHMALLOW_SHELL_DIR).' >&2; exit 1; }
    command -v python3 >/dev/null 2>&1 || { echo 'python3 is required for start recovery.' >&2; exit 1; }
    exec python3 -B "$start_guard" "$recovery"
fi
if [ "$report" = 1 ]; then
    report_tool=$shell_dir/standalone/diagnostic_report.py
    if [ -z "$SHELL_START" ] || [ ! -f "$report_tool" ] || [ ! -r "$report_tool" ]; then
        echo 'Diagnostic report helper not found (set MARSHMALLOW_SHELL_DIR).' >&2
        exit 1
    fi
    command -v python3 >/dev/null 2>&1 || { echo 'python3 is required for the diagnostic report.' >&2; exit 1; }
    exec python3 -B "$report_tool" ${output:+--output "$output"}
fi

resolve_executable() {
    location=$(command -v "$1" 2>/dev/null) || return 1
    [ -f "$location" ] && [ -x "$location" ] || return 1
    # Preserve the path's components (including symlinks) while making the
    # selection independent of the working directory of spawned clients.
    case "$location" in
        /*) printf '%s\n' "$location" ;;
        *) printf '%s/%s\n' "$(pwd -P)" "$location" ;;
    esac
}

probe_seat() {
    backend=${LIBSEAT_BACKEND:-}
    socket=${SEATD_SOCK:-/run/seatd.sock}
    # A stale socket can still be writable. Connect without requesting a seat.
    if [ "${backend:-seatd}" = seatd ] && [ -S "$socket" ] && python3 -I -B -c '
import socket, sys
with socket.socket(socket.AF_UNIX) as client:
    client.settimeout(1)
    client.connect(sys.argv[1])
' "$socket" 2>/dev/null; then
        printf 'seatd (%s)\n' "$socket"
        return 0
    fi
    [ "${backend:-logind}" = logind ] || return 1
    # Query this session without starting logind or taking control of the seat.
    session=$(busctl --system --auto-start=no --timeout=2s get-property \
        org.freedesktop.login1 /org/freedesktop/login1/session/self \
        org.freedesktop.login1.Session Active Seat 2>/dev/null) || return 1
    case "$session" in
        'b true'*'"/org/freedesktop/login1/seat/'*'"') printf '%s\n' logind ;;
        *) return 1 ;;
    esac
}

# Keep the probe and the managed login in sync with standalone/start.sh.
shell_tools='qs python3 busctl'
if [ "$check" = 1 ]; then
    ready=0
    report_required() {
        if location=$(resolve_executable "$2"); then
            printf 'required: %s: %s\n' "$1" "$location"
        else
            printf 'required: %s: missing (%s)\n' "$1" "$2"
            ready=1
        fi
    }
    report_required marshmallow-compositor "$compositor"
    report_required marshmallow-daemon "$MARSHMALLOW_DAEMON"
    if [ -n "$SHELL_START" ]; then
        printf 'required: shell start.sh: %s\n' "$SHELL_START"
    else
        printf '%s\n' 'required: shell start.sh: missing (set MARSHMALLOW_SHELL_DIR)'
        ready=1
    fi
    for tool in $shell_tools; do report_required "$tool" "$tool"; done
    for tool in swaylock swayidle xwayland-satellite xdg-desktop-portal-wlr wlr-randr grim slurp gammastep wlsunset; do
        if location=$(command -v "$tool" 2>/dev/null); then
            printf 'optional: %s: %s\n' "$tool" "$location"
        elif [ "$tool" = xwayland-satellite ]; then
            printf '%s\n' 'optional: xwayland-satellite: missing (X11-only apps will not open; install the xwayland-satellite package)'
        else
            printf 'optional: %s: missing\n' "$tool"
        fi
    done
    if [ "$mode" = native ]; then
        report_drm() {
            for node in /dev/dri/"$1"[0-9]*; do
                [ -c "$node" ] || continue
                # libseat opens the primary card. EGL needs direct render access.
                if [ "$1" = renderD ]; then
                    [ -r "$node" ] && [ -w "$node" ] || continue
                fi
                printf 'required: /dev/dri/%s*: %s\n' "$1" "$node"
                return 0
            done
            printf 'required: /dev/dri/%s*: missing or inaccessible\n' "$1"
            ready=1
        }
        report_drm card
        report_drm renderD

        if seat=$(probe_seat); then
            printf 'required: seatd/logind: %s\n' "$seat"
        else
            printf '%s\n' 'required: seatd/logind: missing (need a reachable seatd socket or an active logind session with a seat)'
            ready=1
        fi
        if [ -n "$start_guard" ]; then
            printf 'required: start recovery: %s\n' "$start_guard"
        else
            printf '%s\n' 'required: start recovery: missing (standalone/compositor_start_guard.py under MARSHMALLOW_SHELL_DIR)'
            ready=1
        fi
        if [ -z "$managed" ]; then
            printf 'required: session control: missing or unusable (%s)\n' "$missing_helper"
            ready=1
        fi
    else
        cards=0
        for card in /dev/dri/card*; do
            [ -e "$card" ] || continue
            printf 'DRM: %s\n' "$card"
            cards=1
        done
        [ "$cards" = 1 ] || printf '%s\n' 'DRM: /dev/dri/card*: unavailable (needed for native KMS)'
    fi
    exit "$ready"
fi

if [ "$dry" = 0 ]; then
    compositor=$(resolve_executable "$compositor") || { echo "marshmallow-compositor not found (set MARSHMALLOW_COMPOSITOR_BIN)." >&2; exit 1; }
    export MARSHMALLOW_COMPOSITOR_BIN="$compositor"
    [ -n "$SHELL_START" ] || { echo 'Shell launcher not found (set MARSHMALLOW_SHELL_DIR).' >&2; exit 1; }
    # A shipped bundle includes both login artifacts. Do not mistake a
    # partial installation for a custom shell that intentionally runs directly.
    if [ "$mode" = native ] && [ -n "$missing_helper" ] &&
            [ -f "$shell_dir/standalone/marshmallow-session.sh" ] &&
            [ -f "$shell_dir/standalone/marshmallow-safe-mode.desktop" ]; then
        printf 'marshmallow-session: incomplete session bundle; check %s.\n' "$missing_helper" >&2
        exit 1
    fi
    if [ -n "$managed" ]; then
        # The compositor keeps running if --spawn fails. Check before taking
        # the display: these failures precede even the shell's recovery guard.
        for tool in $shell_tools "$MARSHMALLOW_DAEMON"; do
            if ! resolve_executable "$tool" >/dev/null; then
                printf 'marshmallow-session: missing or unusable shell dependency: %s (see --native --check).\n' "$tool" >&2
                exit 1
            fi
        done
    fi
fi

# Display managers need not source Flatpak's login profile. Keep the inherited
# search order, then use the same fallback roots as App Lab and the icon index.
# Pass them to the compositor and its children, not the host activation services.
append_flatpak_export() {
    case "$1" in *:*) return 0 ;; /*) ;; *) return 0 ;; esac
    flatpak_dir=$1
    while [ "${flatpak_dir%/}" != "$flatpak_dir" ]; do flatpak_dir=${flatpak_dir%/}; done
    flatpak_dir=$flatpak_dir/$2
    [ -d "$flatpak_dir" ] || return 0

    flatpak_search=${XDG_DATA_DIRS:-/usr/local/share:/usr/share}
    # Split on colons only, without word splitting or expanding glob characters.
    flatpak_rest=$flatpak_search:
    while [ -n "$flatpak_rest" ]; do
        flatpak_seen=${flatpak_rest%%:*}
        flatpak_rest=${flatpak_rest#*:}
        while [ "${flatpak_seen%/}" != "$flatpak_seen" ]; do flatpak_seen=${flatpak_seen%/}; done
        [ "$flatpak_seen" != "$flatpak_dir" ] || return 0
    done
    export XDG_DATA_DIRS="${flatpak_search%:}:$flatpak_dir"
}
if [ "$mode" = native ]; then
    append_flatpak_export "${XDG_DATA_HOME:-}" flatpak/exports/share
    append_flatpak_export "${HOME:-}" .local/share/flatpak/exports/share
    append_flatpak_export /var/lib flatpak/exports/share
    unset flatpak_dir flatpak_search flatpak_rest flatpak_seen
fi

export XDG_CURRENT_DESKTOP=marshmallow
export XDG_SESSION_DESKTOP=marshmallow
export XDG_SESSION_TYPE=wayland
export MARSHMALLOW_STANDALONE=1
export MARSHMALLOW_COMPOSITOR=marshmallow
# No new session may control its parent, including a nested test session.
unset MARSHMALLOW_SESSION_CONTROL MARSHMALLOW_STARTUP_APPS MARSHMALLOW_SESSION_SAFE_MODE
if [ -n "$managed" ]; then
    # Scope the compositor's logout offer to this managed shell, not a host session.
    export MARSHMALLOW_SHELL_DIR="$shell_dir"
    SHELL_START=$shell_dir/standalone/start.sh
    export MARSHMALLOW_SLEEP_GUARD="${MARSHMALLOW_SLEEP_GUARD:-1}"
else
    unset MARSHMALLOW_SLEEP_GUARD
fi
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
    # Check the compositor's actual child environment, not the requested
    # flags: satellite startup can fail or safe mode can disable XWayland.
    # An absent name is ignored by the imports below. D-Bus cannot unset
    # variables, so overwrite stale X11 values there and unset them in systemd.
    spawn="$spawn"'if [ -z "${DISPLAY:-}" ]; then unset DISPLAY XAUTHORITY; '
    spawn="$spawn"'dbus-update-activation-environment --systemd DISPLAY= XAUTHORITY= >/dev/null 2>&1 || true; '
    spawn="$spawn"'systemctl --user unset-environment DISPLAY XAUTHORITY >/dev/null 2>&1 || true; fi; '
    spawn="$spawn"'dbus-update-activation-environment --systemd WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE DISPLAY '"$cursor_vars$im_vars"' >/dev/null 2>&1 || true; systemctl --user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE DISPLAY '"$cursor_vars$im_vars"' >/dev/null 2>&1 || true; '
    # The compositor runs the config's autostart list here, before the shell.
    # A safe-mode restart (MARSHMALLOW_SESSION_SAFE_MODE=1) skips that list.
    set -- --backend headless --headless-gles --native-output auto auto \
        --render-node auto --native-gbm --input-auto --native-resume
    [ "$takeover" = 1 ] && set -- "$@" --allow-active-takeover
    [ -n "$log_path" ] || log_path=${XDG_STATE_HOME:-$HOME/.local/state}/marshmallow/compositor.log
else
    set -- --backend winit --no-autostart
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
    printf 'session_control=%s\n' "${managed:-none}"
    printf '%s\n' "XDG_CURRENT_DESKTOP=$XDG_CURRENT_DESKTOP" "XDG_SESSION_DESKTOP=$XDG_SESSION_DESKTOP" \
        "XDG_SESSION_TYPE=$XDG_SESSION_TYPE" "MARSHMALLOW_STANDALONE=$MARSHMALLOW_STANDALONE" \
        "MARSHMALLOW_COMPOSITOR=$MARSHMALLOW_COMPOSITOR" "SHELL_START=$SHELL_START"
    printf 'log=%s\n' "${log_path:-terminal}"
    printf 'xwayland=%s\n' "$xwayland_state"
    if [ "$mode" = native ] && [ -n "$start_guard" ]; then
        printf 'recovery=%s\n' "$start_guard"
    else
        printf '%s\n' 'recovery=none'
    fi
    [ "$safe" = 0 ] || printf '%s\n' 'safe_mode=requested'
    printf 'command: '
    shell_quote "$compositor"
    for arg in "$@"; do printf ' '; shell_quote "$arg"; done
    printf '\n'
    exit 0
fi
xwayland_warning='marshmallow-session: xwayland-satellite not found; X11-only apps will not open. Install the xwayland-satellite package, or pass --no-xwayland to silence this.'
if [ "$mode" = native ] && [ -n "$start_guard" ] &&
        { [ -n "$managed" ] || command -v python3 >/dev/null 2>&1; }; then
    # The guard records early failures, retries once in safe mode, keeps the
    # failed start's log and tells the user once the shell is running.
    case "$log_path" in /*) ;; *) log_path=$(pwd -P)/$log_path ;; esac
    # The guard rotates the log, so it also writes the missing-XWayland warning.
    [ "$xwayland_state" = missing ] || xwayland_warning=
    if [ "$safe" = 1 ]; then
        exec python3 -B "$start_guard" run ${managed:+"$managed"} --log "$log_path" --note "$xwayland_warning" --safe-mode -- "$compositor" "$@" </dev/null
    fi
    exec python3 -B "$start_guard" run ${managed:+"$managed"} --log "$log_path" --note "$xwayland_warning" -- "$compositor" "$@" </dev/null
fi
if [ "$safe" = 1 ]; then
    echo 'Safe mode needs python3 and the start recovery helper (set MARSHMALLOW_SHELL_DIR).' >&2
    exit 1
fi
if [ -n "$log_path" ]; then
    mkdir -p -- "$(dirname -- "$log_path")"
    if [ -e "$log_path" ]; then mv -f -- "$log_path" "$log_path.prev"; fi
    [ "$xwayland_state" != missing ] || printf '%s\n' "$xwayland_warning" >>"$log_path"
    exec "$compositor" "$@" >>"$log_path" 2>&1
fi
[ "$xwayland_state" != missing ] || printf '%s\n' "$xwayland_warning" >&2
exec "$compositor" "$@"
