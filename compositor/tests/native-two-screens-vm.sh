#!/usr/bin/env bash
# Runs the two-screen native-session test on a real KMS device inside a QEMU
# guest: one virtio-vga-gl device with two heads (max_outputs=2), so the
# guest gets one KMS node with two connectors, fbcon on the first, and a
# matching virgl render node.
#
#   native-two-screens-vm.sh host TEST_BINARY OUT_DIR [TEST]   boot the guest (virtme-ng) and run TEST
#   native-two-screens-vm.sh guest TEST_BINARY OUT_DIR [TEST]  inside the guest: seatd, device discovery, TEST
#   native-two-screens-vm.sh vt-away|vt-back            switch away from the session's VT and back
#   native-two-screens-vm.sh unplug|replug CONNECTOR    force a connector off / back on, with a uevent
#   native-two-screens-vm.sh scanout CONNECTOR          wait until the compositor scans out there
#   native-two-screens-vm.sh dark CONNECTOR             wait until nothing is scanned out there
#   native-two-screens-vm.sh mode CONNECTOR WxH         wait until its CRTC runs a WxH mode
#
# The host needs /dev/kvm, a readable /boot/vmlinuz-$(uname -r), virtme-ng,
# QEMU with the OpenGL display modules and a render node for egl-headless.
# TEST is a test path in TEST_BINARY, by default the two-screen session test;
# touch_pen::native_touch_and_pen_map_to_the_right_screen drives fake (uinput)
# touch and pen devices, keyboard_pointer::native_keyboard_and_mouse_reach_the_session
# a fake keyboard and mouse, and explicit_sync::native_explicit_sync_acquire_and_release
# runs a GBM/GL session with a dmabuf client on the virgl render node. The
# heads are virtio-gpu scanouts, not real panels: see
# compositor/NATIVE-TWO-SCREENS-VM.ko.md for what this does not cover.
set -euo pipefail

script=$(readlink -f "$0")
default_test=native_two_screens_share_one_session

# One line about CONNECTOR from the DRM debugfs state: its CRTC, whether the
# CRTC is active, who allocated the framebuffers on that CRTC's planes, and
# the CRTC's mode.
crtc_facts() {
    awk -v want="$1" '
        function flush() {
            if (sect == "plane" && pcrtc != "" && pcrtc != "(null)" && owner != "") owners[pcrtc] = owners[pcrtc] owner "|"
        }
        /^[^\t]/ { flush(); sect = ""; owner = ""; pcrtc = "" }
        /^plane\[/ { sect = "plane" }
        /^crtc\[/ { sect = "crtc"; cname = substr($0, index($0, ": ") + 2) }
        /^connector\[/ { sect = "conn"; conn = substr($0, index($0, ": ") + 2) }
        sect == "plane" && /^\tcrtc=/ { pcrtc = substr($0, 7) }
        sect == "plane" && /allocated by = / { owner = substr($0, index($0, "= ") + 2) }
        sect == "crtc" && /^\tactive=/ { active[cname] = substr($0, 9) }
        sect == "crtc" && /^\tmode: / { mode[cname] = substr($0, 8) }
        sect == "conn" && /^\tcrtc=/ { crtc[conn] = substr($0, 7) }
        END {
            flush()
            c = crtc[want]
            printf "crtc=%s active=%s owners=%s mode=%s\n", c, active[c], owners[c], mode[c]
        }' "$MM_VM_STATE"
}

# The connector's CRTC is active and every framebuffer on its planes was
# made by the compositor (the process name is cut to 15 characters).
compositor_scans_out() {
    local facts owners
    facts=$(crtc_facts "$1")
    [[ $facts == *" active=1 "* ]] || return 1
    owners=${facts#* owners=}
    owners=${owners%% mode=*}
    [[ -n $owners ]] || return 1
    ! tr '|' '\n' <<< "$owners" | grep -v '^$' | grep -qv '^marshmallow'
}

nothing_scanned_out() {
    local facts
    facts=$(crtc_facts "$1")
    [[ $facts == "crtc= "* || $facts == "crtc=(null) "* || $facts != *" active=1 "* ]]
}

crtc_mode_is() {
    [[ $(crtc_facts "$1") == *" mode=\"$2\""* ]]
}

wait_for() {
    local what=$1 connector=$2 tries=0
    until "$what" "$connector" "${3:-}"; do
        if (( tries++ >= 200 )); then
            echo "$what $connector: timed out; $(crtc_facts "$connector")" >&2
            cat "$MM_VM_STATE" >&2
            return 1
        fi
        sleep 0.05
    done
}

control() {
    local action=$1 connector=${2:-}
    local status="/sys/class/drm/${MM_VM_CARD}-${connector}/status"
    case "$action" in
        vt-away|vt-back)
            local vt=$MM_VM_HOME_VT
            [[ $action == vt-back ]] || vt=$((MM_VM_HOME_VT + 1))
            timeout 10 chvt "$vt"
            ;;
        # Forcing the sysfs status re-probes the connector but sends no
        # uevent, so emit the change event a real hotplug would. A head that
        # QEMU reports connected comes back with "detect"; one that had to
        # be forced on at start comes back with "on".
        unplug) echo off > "$status"; echo change > "/sys/class/drm/${MM_VM_CARD}/uevent" ;;
        replug)
            local value=detect
            [[ " $MM_VM_FORCED " == *" $connector "* ]] && value=on
            echo "$value" > "$status"; echo change > "/sys/class/drm/${MM_VM_CARD}/uevent"
            ;;
        scanout) wait_for compositor_scans_out "$connector" ;;
        dark) wait_for nothing_scanned_out "$connector" ;;
        mode) wait_for crtc_mode_is "$connector" "$3" ;;
        *) echo "unknown control action: $action" >&2; return 2 ;;
    esac
    local facts=""
    [[ -z $connector ]] || facts="$connector: status=$(cat "$status") $(crtc_facts "$connector")"
    echo "native-two-screens-vm: $action -> vt=$(cat /sys/class/tty/tty0/active) $facts" >&2
}

guest() {
    local binary=$1 out=$2 test_name=${3:-$default_test}
    exec > "$out/guest.log" 2>&1
    set -x
    uname -r
    modprobe virtio_gpu || true
    # The input test makes its devices through uinput.
    [[ -e /dev/uinput ]] || modprobe uinput || true
    udevadm settle --timeout=30 || true

    local card="" path
    for path in /sys/class/drm/card[0-9]*; do
        [[ $path == *-* ]] && continue
        if readlink -f "$path/device/driver" | grep -q virtio; then card=${path##*/}; break; fi
    done
    [[ -n $card ]] || { echo "no virtio-gpu KMS device"; return 1; }
    local -a connectors=()
    local forced="" name
    for path in /sys/class/drm/"$card"-*; do
        name=${path##*/"$card"-}
        connectors+=("$name")
        echo "$name: status=$(cat "$path/status") modes=$(tr '\n' ' ' < "$path/modes")"
        if [[ $(cat "$path/status") == connected ]]; then
            # virtio-gpu switches from its fallback mode list to the EDID
            # modes only after the connector was seen disconnected once.
            # Cycle it before the compositor starts so that a replug returns
            # the same list (see native-session-vm.sh). No uevent is sent.
            echo off > "$path/status"
            echo detect > "$path/status"
        fi
        if [[ $(cat "$path/status") != connected ]]; then
            # QEMU does not enable every head by itself: force it on.
            echo on > "$path/status"
            forced+=" $name"
        fi
        echo "$name: status=$(cat "$path/status") modes=$(head -3 "$path/modes" | tr '\n' ' ')"
    done
    (( ${#connectors[@]} == 2 )) || { echo "expected two connectors on $card, found ${connectors[*]}"; return 1; }
    local render
    render=$(basename "$(ls -d /sys/class/drm/"$card"/device/drm/renderD* | head -1)")

    mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug
    local state=""
    for path in /sys/kernel/debug/dri/*; do
        if grep -q virtio_gpu "$path/name" 2>/dev/null; then state=$path/state; break; fi
    done
    [[ -n $state ]] || { echo "no DRM debugfs state for $card"; return 1; }
    cat "$state" > "$out/state-before.txt"

    seatd -l info > "$out/seatd.log" 2>&1 &
    local waited=0
    until [[ -S /run/seatd.sock ]]; do
        (( waited++ < 50 )) || { echo "seatd did not start"; return 1; }
        sleep 0.1
    done

    export MM_VM_CARD=$card MM_VM_STATE=$state MM_VM_FORCED=$forced
    MM_VM_HOME_VT=$(sed 's/^tty//' /sys/class/tty/tty0/active)
    export MM_VM_HOME_VT
    export MARSHMALLOW_TEST_NATIVE_DEVICE=/dev/dri/$card
    MARSHMALLOW_TEST_NATIVE_CONNECTORS=$(IFS=,; echo "${connectors[*]}")
    export MARSHMALLOW_TEST_NATIVE_CONNECTORS
    export MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/$render
    export MARSHMALLOW_TEST_NATIVE_CONTROL=$script
    export LIBSEAT_BACKEND=seatd
    XDG_CACHE_HOME=$(mktemp -d)
    export XDG_CACHE_HOME
    local rc=0
    # --exact with a name that matches nothing runs nothing and passes.
    if [[ $("$binary" "$test_name" --ignored --exact --list | grep -c ': test$') != 1 ]]; then
        echo "no test named $test_name in $binary"
        rc=1
    else
        timeout 600 "$binary" "$test_name" --ignored --exact --nocapture --test-threads=1 || rc=$?
    fi
    cat "$state" > "$out/state-after.txt"
    echo "$rc" > "$out/result"
}

host() {
    local binary out kernel test_name=${3:-$default_test}
    binary=$(readlink -f "$1")
    mkdir -p "$2"
    out=$(readlink -f "$2")
    kernel=/boot/vmlinuz-$(uname -r)
    rm -f "$out/result"
    timeout 720 vng --run "$kernel" --user root --rwdir "$out" --memory 2G --cpus 2 \
        --qemu-opts="-device virtio-vga-gl,max_outputs=2 -display egl-headless" \
        --exec "$script guest $binary $out $test_name" || true
    cat "$out/guest.log" || true
    echo "----- seatd log"
    cat "$out/seatd.log" || true
    [[ -f $out/result ]] || { echo "the guest did not record a test result"; return 1; }
    local rc
    rc=$(cat "$out/result")
    echo "$test_name exit status: $rc"
    [[ $rc == 0 ]]
}

case "${1:-}" in
    host) host "$2" "$3" "${4:-}" ;;
    guest) guest "$2" "$3" "${4:-}" ;;
    vt-away|vt-back) control "$1" ;;
    unplug|replug|scanout|dark) control "$1" "$2" ;;
    mode) control "$1" "$2" "$3" ;;
    *) echo "usage: $0 host|guest TEST_BINARY OUT_DIR [TEST] | vt-away|vt-back | unplug|replug|scanout|dark CONNECTOR | mode CONNECTOR WxH" >&2; exit 2 ;;
esac
