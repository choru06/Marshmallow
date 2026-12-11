#!/bin/sh
# SPDX-License-Identifier: MIT
# Launch only inside an already-running, supported Wayland compositor.
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
fail() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -le 1 ] || fail '사용법: standalone/start.sh [--check | --probe | --run | --retry | --recovery-status | --safe-mode | --recovery-ui]'
mode=${1:---check}
case "$mode" in --check|--probe|--run|--retry|--recovery-status|--safe-mode|--recovery-ui) ;; *) fail '사용법: standalone/start.sh [--check | --probe | --run | --retry | --recovery-status | --safe-mode | --recovery-ui]' ;; esac
# Diagnostic-only safe mode is usable from a TTY without a compositor.
if [ "$mode" = --safe-mode ]; then
    export MARSHMALLOW_STANDALONE=1
    command -v python3 >/dev/null || fail 'Python 3가 필요합니다.'
    exec python3 -B "$base/doctor.py"
fi
# A window IPC probe does not start the shell or use its session helpers.
if [ "$mode" != --probe ] && [ "$mode" != --recovery-status ] && [ "$mode" != --recovery-ui ]; then
    for tool in qs python3 busctl; do
        command -v "$tool" >/dev/null || fail "필수 명령을 찾을 수 없습니다: $tool"
    done
fi
case ${WAYLAND_DISPLAY:-} in
    /*) display=$WAYLAND_DISPLAY ;;
    "") fail 'Wayland 세션에서 실행하세요.' ;;
    *) case ${XDG_RUNTIME_DIR:-} in /*) display=$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY ;; *) fail 'XDG_RUNTIME_DIR이 올바르지 않습니다.' ;; esac ;;
esac
[ -S "$display" ] || fail 'Wayland 소켓이 없습니다.'
if [ "$mode" = --recovery-status ]; then
    command -v python3 >/dev/null || fail 'Python 3가 필요합니다.'
    exec python3 -B "$base/standalone/session_start_guard.py" status "$display"
fi
if [ "$mode" = --recovery-ui ]; then
    export MARSHMALLOW_STANDALONE=1
    command -v python3 >/dev/null || fail 'Python 3가 필요합니다.'
    exec python3 -B "$base/standalone/recovery_ui.py" "$display"
fi
backend=${MARSHMALLOW_COMPOSITOR:-}
if [ -z "$backend" ]; then
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then backend=hyprland
    elif [ -n "${NIRI_SOCKET:-}" ]; then backend=niri
    elif [ -n "${WAYFIRE_SOCKET:-}" ]; then backend=wayfire
    else
        case ":$(printf %s "${XDG_CURRENT_DESKTOP:-}" | tr "[:upper:]" "[:lower:]"):" in
            *:marshmallow:*) backend=marshmallow ;;
            *:kde:*|*:plasma:*|*:kwin:*) backend=kwin ;;
            *:labwc:*) backend=labwc ;;
            *) fail '지원하는 Wayland compositor 세션을 감지하지 못했습니다.' ;;
        esac
    fi
fi
case "$backend" in
    hyprland)
        case ${HYPRLAND_INSTANCE_SIGNATURE:-} in ""|*[!A-Za-z0-9_-]*) fail 'Hyprland 인스턴스 값이 올바르지 않습니다.' ;; esac
        case ${XDG_RUNTIME_DIR:-} in /*) ;; *) fail 'XDG_RUNTIME_DIR이 올바르지 않습니다.' ;; esac
        ipc=$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE
        [ -S "$ipc/.socket.sock" ] && [ -S "$ipc/.socket2.sock" ] || fail 'Hyprland IPC 소켓을 찾을 수 없습니다.'
        ;;
    niri)
        case ${NIRI_SOCKET:-} in /*) ;; *) fail 'NIRI_SOCKET에 절대 경로가 필요합니다.' ;; esac
        [ -S "$NIRI_SOCKET" ] || fail 'Niri IPC 소켓을 찾을 수 없습니다.'
        ;;
    wayfire)
        case ${WAYFIRE_SOCKET:-} in /*) ;; *) fail 'WAYFIRE_SOCKET에 절대 경로가 필요합니다.' ;; esac
        [ -S "$WAYFIRE_SOCKET" ] || fail 'Wayfire IPC 소켓이 없습니다. ipc, ipc-rules 플러그인을 확인하세요.'
        ;;
    kwin)
        if [ "$mode" != --probe ]; then
            [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ] || fail 'KWin 세션 버스가 없습니다.'
        fi
        printf "%s\n" 'KWin은 허용된 창 관리 프로토콜이 필요합니다. 권한 확인은 실제 실행 시 수행됩니다.' >&2
        ;;
    labwc)
        printf "%s\n" 'Labwc foreign-toplevel 프로토콜 확인은 실제 실행 시 수행됩니다.' >&2
        ;;
    marshmallow)
        # The native Rust backend uses the current Wayland connection.
        printf "%s\n" 'Marshmallow 창 관리 프로토콜 확인은 실제 실행 시 수행됩니다.' >&2
        ;;
    ext-toplevel)
        printf '%s\n' '표준 Wayland 창 목록 전용 모드: 창 제어는 지원하지 않습니다.' >&2
        ;;
    *) fail "아직 지원하지 않는 compositor: $backend" ;;
esac
daemon=${MARSHMALLOW_DAEMON:-}
if [ -z "$daemon" ]; then
    # Installed bundles ship the daemon beside the QML; source trees use build/.
    if [ -x "$base/bin/marshmallow-daemon" ]; then
        daemon=$base/bin/marshmallow-daemon
    elif [ -x "$base/../build/standalone-rust/release/marshmallow-daemon" ]; then
        daemon=$base/../build/standalone-rust/release/marshmallow-daemon
    else
        daemon=marshmallow-daemon
    fi
fi
command -v "$daemon" >/dev/null || fail 'Rust 데몬을 빌드하거나 MARSHMALLOW_DAEMON을 지정하세요.'
export MARSHMALLOW_STANDALONE=1
export MARSHMALLOW_COMPOSITOR="$backend"
export MARSHMALLOW_DAEMON="$daemon"
if [ "$mode" = --probe ]; then
    command -v timeout >/dev/null || fail 'IPC 진단에는 coreutils timeout이 필요합니다.'
    # A stuck probe may ignore TERM; bound the cleanup grace period too.
    exec timeout --kill-after=2s 20s "$daemon" --probe
fi
printf 'compositor: %s\n' "$backend"
printf 'daemon: %s\n' "$daemon"
if [ "${MARSHMALLOW_CAPTURE_BACKEND:-}" = portal ]; then
    printf '%s\n' '선택 기능: Screenshot Portal (실행 중인 서비스와 PyGObject 필요)'
    set -- nmcli bluetoothctl wpctl swaylock
else
    case "$backend" in
        kwin) set -- spectacle nmcli bluetoothctl wpctl swaylock ;;
        *) set -- grim slurp nmcli bluetoothctl wpctl swaylock ;;
    esac
fi
for tool do
    if command -v "$tool" >/dev/null; then printf '선택 기능: %s 있음\n' "$tool"
    else printf '선택 기능: %s 없음\n' "$tool"; fi
done
if [ "$mode" = --check ]; then
    printf '%s\n' '사전 점검 완료. IPC 응답은 --probe, 실제 UI는 --run에서 확인하세요.'
    exit 0
fi
action=run
[ "$mode" != --retry ] || action=retry
# The Marshmallow session launchers export this when XWayland was requested
# but xwayland-satellite is missing. Post one notice once the shell's
# notification service is up, so X11-only apps do not fail silently. The
# helper runs in the background and never delays the shell.
if [ "$action" = run ] && [ "${MARSHMALLOW_XWAYLAND_MISSING:-}" = 1 ] \
        && [ -r "$base/standalone/xwayland_notice.py" ]; then
    python3 -B "$base/standalone/xwayland_notice.py" </dev/null >/dev/null &
fi
unset MARSHMALLOW_XWAYLAND_MISSING
exec python3 -B "$base/standalone/session_start_guard.py" "$action" "$display"
