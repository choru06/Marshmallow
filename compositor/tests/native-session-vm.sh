#!/usr/bin/env bash
# Runs the native-session regression test on a real KMS device inside a
# QEMU guest (virtio-vga-gl, so the guest gets a KMS node with fbcon on it
# and a matching virgl render node).
#
#   native-session-vm.sh host TEST_BINARY OUT_DIR [TEST]   boot the guest (virtme-ng) and run TEST; without TEST,
#                                                          the session test and then the sleep extras, one guest each
#   native-session-vm.sh guest TEST_BINARY OUT_DIR [TEST]  inside the guest: seatd, device discovery, test
#   native-session-vm.sh vt-away|vt-back|unplug|replug|unplug-quiet|replug-quiet|freeze   control helper the test calls
#
# The host needs /dev/kvm, a readable /boot/vmlinuz-$(uname -r), virtme-ng,
# QEMU with the OpenGL display modules and a render node for egl-headless.
set -euo pipefail

script=$(readlink -f "$0")
test_name=native_session_survives_vt_switches_lock_hotplug_and_sleep
sleep_extras_test=sleep_extras::native_session_wake_handles_quiet_hotplug_vt_switch_and_freeze

# The CRTC is active and every framebuffer on a plane was made by someone
# other than the compositor (fbcon's is made at boot).
console_owns_crtc() {
    local owners
    grep -A2 '^crtc\[' "$MM_VM_STATE" | grep -q 'active=1' || return 1
    owners=$(grep 'allocated by' "$MM_VM_STATE") || return 1
    ! grep -q marshmallow <<< "$owners"
}

control() {
    local status="/sys/class/drm/${MM_VM_CARD}-${MM_VM_CONNECTOR}/status"
    case "$1" in
        # fbcon puts its own framebuffer back on the CRTC on the other VT, so
        # the return has to take the CRTC over again. Check that it did.
        vt-away)
            timeout 10 chvt "$((MM_VM_HOME_VT + 1))"
            local tries=0
            until console_owns_crtc; do
                (( tries++ < 40 )) || { echo "the console did not take the CRTC back" >&2; grep -A12 '^plane\[' "$MM_VM_STATE" >&2; return 1; }
                sleep 0.05
            done
            ;;
        vt-back) timeout 10 chvt "$MM_VM_HOME_VT" ;;
        # Forcing the sysfs status re-probes the connector but sends no
        # uevent, so emit the change event a real hotplug would.
        unplug) echo off > "$status"; echo change > "/sys/class/drm/${MM_VM_CARD}/uevent" ;;
        replug) echo detect > "$status"; echo change > "/sys/class/drm/${MM_VM_CARD}/uevent" ;;
        # The same without the uevent: only a probe of the compositor's own
        # (after a system wake) can notice the change.
        unplug-quiet) echo off > "$status" ;;
        replug-quiet) echo detect > "$status" ;;
        # Freeze user space for real through the kernel's freezer test
        # (pm_test=freezer: processes only, no device suspends, thaw after
        # the test delay). A real device suspend hangs this guest. Exit 77
        # where the kernel offers no freezer test.
        freeze)
            if [[ ! -w /sys/power/pm_test ]] || ! grep -qw freeze /sys/power/state; then
                echo "native-session-vm: freeze unavailable: state=[$(cat /sys/power/state)] pm_test=$([[ -e /sys/power/pm_test ]] && echo present || echo missing)" >&2
                return 77
            fi
            local start elapsed rc=0
            start=$(date +%s%N)
            echo freezer > /sys/power/pm_test
            echo freeze > /sys/power/state || rc=$?
            echo none > /sys/power/pm_test
            elapsed=$(( ($(date +%s%N) - start) / 1000000 ))
            echo "native-session-vm: freeze -> rc=$rc elapsed=${elapsed}ms" >&2
            dmesg | grep -iE 'freezing|suspend debug|restarting tasks' | tail -6 >&2 || true
            # The freezer test holds the frozen system for seconds; a quick
            # return means it did not run.
            (( rc == 0 && elapsed >= 4000 )) || { echo "the freezer test did not run" >&2; return 1; }
            dmesg | grep -q 'suspend debug: Waiting' || { echo "no freezer test in the kernel log" >&2; return 1; }
            ;;
        *) echo "unknown control action: $1" >&2; return 2 ;;
    esac
    echo "native-session-vm: $1 -> vt=$(cat /sys/class/tty/tty0/active) connector=$(cat "$status") modes=$(tr '\n' ' ' < "${status%/status}/modes")" >&2
}

guest() {
    local binary=$1 out=$2 test=${3:-$test_name}
    exec > "$out/guest.log" 2>&1
    set -x
    modprobe virtio_gpu || true
    udevadm settle --timeout=30 || true

    local card="" path
    for path in /sys/class/drm/card[0-9]*; do
        [[ $path == *-* ]] && continue
        if readlink -f "$path/device/driver" | grep -q virtio; then card=${path##*/}; break; fi
    done
    [[ -n $card ]] || { echo "no virtio-gpu KMS device"; return 1; }
    local connector=""
    for path in /sys/class/drm/"$card"-*; do
        if [[ $(cat "$path/status") == connected ]]; then connector=${path##*/"$card"-}; break; fi
    done
    [[ -n $connector ]] || { echo "no connected connector on $card"; return 1; }
    # virtio-gpu builds its first mode list from driver fallbacks (1280x800 at
    # 75 Hz) and switches to the EDID modes (1280x800 at 60 Hz) only after the
    # connector was seen disconnected once. Cycle it before the compositor
    # starts, so that the replug in the test returns the same mode list. No
    # uevent is sent, so fbcon keeps its CRTC active.
    echo off > "/sys/class/drm/$card-$connector/status"
    echo detect > "/sys/class/drm/$card-$connector/status"
    head -3 "/sys/class/drm/$card-$connector/modes"
    local render
    render=$(basename "$(ls -d /sys/class/drm/"$card"/device/drm/renderD* | head -1)")

    # The start-up path under test takes the CRTC over from fbcon, so make
    # sure the console really left it active.
    mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug
    local state=""
    for path in /sys/kernel/debug/dri/*; do
        if grep -q virtio_gpu "$path/name" 2>/dev/null; then state=$path/state; break; fi
    done
    [[ -n $state ]] || { echo "no DRM debugfs state for $card"; return 1; }
    grep -A2 '^crtc\[' "$state" | tee "$out/crtc-before.txt"
    grep -q 'active=1' "$out/crtc-before.txt" || { echo "the console left no active CRTC on $card"; return 1; }

    seatd -l info > "$out/seatd.log" 2>&1 &
    local waited=0
    until [[ -S /run/seatd.sock ]]; do
        (( waited++ < 50 )) || { echo "seatd did not start"; return 1; }
        sleep 0.1
    done

    export MM_VM_CARD=$card MM_VM_CONNECTOR=$connector MM_VM_STATE=$state
    MM_VM_HOME_VT=$(sed 's/^tty//' /sys/class/tty/tty0/active)
    export MM_VM_HOME_VT
    export MARSHMALLOW_TEST_NATIVE_DEVICE=/dev/dri/$card
    export MARSHMALLOW_TEST_NATIVE_CONNECTOR=$connector
    export MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/$render
    export MARSHMALLOW_TEST_NATIVE_CONTROL=$script
    export LIBSEAT_BACKEND=seatd
    XDG_CACHE_HOME=$(mktemp -d)
    export XDG_CACHE_HOME
    local rc=0
    # --exact with a name that matches nothing runs nothing and passes.
    if [[ $("$binary" "$test" --ignored --exact --list | grep -c ': test$') != 1 ]]; then
        echo "no test named $test in $binary"
        rc=1
    else
        timeout 600 "$binary" "$test" --ignored --exact --nocapture --test-threads=1 || rc=$?
    fi
    echo "$rc" > "$out/result"
}

# Boots one guest (virtme-ng) that runs TEST and reports its result.
boot() {
    local binary=$1 out=$2 test=$3 kernel
    mkdir -p "$out"
    kernel=/boot/vmlinuz-$(uname -r)
    rm -f "$out/result"
    timeout 720 vng --run "$kernel" --user root --rwdir "$out" --memory 2G --cpus 2 \
        --qemu-opts="-device virtio-vga-gl -display egl-headless" \
        --exec "$script guest $binary $out $test" || true
    cat "$out/guest.log" || true
    echo "----- seatd log"
    cat "$out/seatd.log" || true
    [[ -f $out/result ]] || { echo "the guest did not record a result for $test"; return 1; }
    local rc
    rc=$(cat "$out/result")
    echo "$test exit status: $rc"
    [[ $rc == 0 ]]
}

host() {
    local binary out
    binary=$(readlink -f "$1")
    mkdir -p "$2"
    out=$(readlink -f "$2")
    if [[ -n ${3:-} ]]; then
        boot "$binary" "$out" "$3"
        return
    fi
    # Without TEST: the session test, then the sleep extras in a guest of
    # their own, so neither inherits the other's VT, connector or seat state.
    local rc=0
    boot "$binary" "$out" "$test_name" || rc=1
    echo "===== second guest: $sleep_extras_test"
    boot "$binary" "$out/sleep-extras" "$sleep_extras_test" || rc=1
    return "$rc"
}

case "${1:-}" in
    host) host "$2" "$3" "${4:-}" ;;
    guest) guest "$2" "$3" "${4:-}" ;;
    vt-away|vt-back|unplug|replug|unplug-quiet|replug-quiet|freeze) control "$1" ;;
    *) echo "usage: $0 host|guest TEST_BINARY OUT_DIR [TEST] | vt-away|vt-back|unplug|replug|unplug-quiet|replug-quiet|freeze" >&2; exit 2 ;;
esac
