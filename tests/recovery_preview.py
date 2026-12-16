# SPDX-License-Identifier: MIT
"""One deliberate scale preview per disposable managed HEADLESS-1 login."""
import fcntl
from pathlib import Path
import time

from recovery_loss import check_pair, ipc, restart


# Only the staged shell entry point gains a driver. Settings, the Quickshell
# Process and its pipes, the Rust --outputctl worker and wlr-randr are real.
# Drive control signals, not physical gestures. No IPC-supplied output or scale.
HOOK = """
        function previewTest(action: string): string {
            const scene = root.sceneFor("settings");
            if (!scene || scene.targetScreen?.name !== "HEADLESS-1") return "wrong-output";
            if (action === "open") {
                if (!scene.openPage("settings")) return "refused";
                scene.focusSetting("displaySettingsHeading");
                return "opened";
            }
            const view = scene.sheetItem;
            if (!view?.pageReady || view.shown !== "settings") return "loading";
            let c = view.findNamed(view, "displaySettingsHeading");
            while (c && typeof c.applyDisplayDraft !== "function") c = c.parent;
            if (!c || !view.pageContains(c) || !c.settings || !c.displayOpen
                    || c.displayOutputs.length !== 1 || c.editableOutput?.name !== "HEADLESS-1")
                return "loading";
            const pending = c.displayRequest?.output === "HEADLESS-1"
                && c.displayRequest.scale === 1.25 && !c.displayDecisionSent && c.remainingSeconds > 0;
            const original = c.displayDraftEditable && c.editableOutput.scale === 1;
            // finishDisplay also latches the decision after an error.
            // Require a positive worker event AND a fresh preview.
            const ended = c.displayDraftEditable && c.displayDecisionSent && !c.displayStale;
            const reverted = ended && original
                && c.displayMessage === qsTranslate("Controls", "이전 설정으로 되돌렸습니다.");
            if (action === "close" && reverted && scene.closeSheet()) return "closed";
            if (action === "state") {
                if (pending) return c.remainingSeconds <= 3 ? "expiring" : "pending";
                if (original) return reverted ? "reverted" : "original";
                if (ended && c.editableOutput.scale === 1.25
                        && c.displayMessage === qsTranslate("Controls", "변경을 유지했습니다.")) return "kept";
                return "waiting";
            }
            if (action === "apply" && original) {
                const scale = c.findControl(c, "displayDraftScale");
                const apply = c.findControl(c, "displayDraftApply");
                if (!scale?.visible || !scale.enabled || !scale.model.includes(1.25)) return "refused";
                scale.activated(scale.model.indexOf(1.25));
                if (!apply?.visible || !apply.enabled || c.draftDisplayScale !== 1.25) return "refused";
                apply.click();
                if (c.displayRequest?.scale === 1.25) return "started";
            }
            if (action === "keep" && pending) {
                const keep = c.findControl(c, "displayKeep");
                if (!keep?.visible || !keep.enabled) return "refused";
                keep.click();
                if (c.displayDecisionSent) return "sent";
            }
            return "refused";
        }
"""


def instrument(shell):
    source = Path(__file__).resolve().parents[1] / "companion-shell/shell.qml"
    if shell.is_symlink() or shell.stat().st_nlink != 1 or shell.samefile(source):
        raise AssertionError("expected a private shell copy")
    anchor = "        function activeOutput(): string { return root.activeOutput; }"
    text = shell.read_text()
    if text.count(anchor) != 1 or "previewTest(" in text:
        raise AssertionError("ambiguous staged IPC entry point")
    shell.write_text(text.replace(anchor, anchor + HOOK))


def output(session):
    # Independent compositor state, not the confirmation UI or a second
    # invocation of the helper's own parser. Never touch the nested host.
    if session.display is not None:
        raise AssertionError("preview requires a headless login")
    session.check()
    reply = session.msg("outputs")
    rows = reply["outputs"]
    if reply["ok"] is not True or len(rows) != 1:
        raise AssertionError("expected one virtual output")
    row = rows[0]
    if not (row["name"] == "HEADLESS-1" and row["make"] == "Marshmallow"
            and row["model"] == "Headless" and row["transform"] == "Normal"
            and row["primary"] is True and type(row["scale"]) in (int, float)
            and min(row["width"], row["height"], row["refresh_mhz"]) > 0):
        raise AssertionError("unexpected virtual output")
    return row


def busy(session):
    # Only the detached worker holds this lock while awaiting confirmation.
    with session.control.with_name("output.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def now():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def restored(session, original, started):
    # Start the clock *before* Apply. Even an early pending event plus a
    # completely stalled shell cannot pass by waiting out the 15 s timeout.
    session.wait("restored display and released worker lock",
                 lambda: output(session) == original and not busy(session), timeout=8)
    if now() - started >= 13:
        raise AssertionError("rollback too late to distinguish loss from timeout")


def unanswered(session, pair, original, changed, started):
    # Read-only observations only until the full Rust confirmation deadline.
    # Sample the live worker and real output even in the final three seconds.
    def countdown():
        check_pair(session, pair)
        state = ipc(session, "previewTest", "state")
        if state not in ("pending", "expiring") or output(session) != changed or not busy(session):
            raise AssertionError("preview did not survive to the end of the countdown")
        if state == "expiring":
            return True
        time.sleep(.5)
        return False

    session.wait("unanswered preview in final three seconds", countdown, timeout=17)
    if now() - started < 12:
        raise AssertionError("countdown advanced too early")
    session.wait("positive automatic rollback receipt",
                 lambda: ipc(session, "previewTest", "state") == "reverted", timeout=8)
    if not 15 <= now() - started < 25 or output(session) != original or busy(session):
        raise AssertionError("invalid unattended rollback time, output or lease")
    check_pair(session, pair)


def exercise(session, pair, *, decision):
    if decision not in ("loss", "keep", "idle"):
        raise ValueError("unknown preview trial")
    original = output(session)
    if original["scale"] != 1:
        raise AssertionError("fresh login must start at 100%")
    changed = dict(original, scale=1.25)

    def send(action, expected):
        check_pair(session, pair)
        if ipc(session, "previewTest", action) != expected:
            raise AssertionError(f"no acknowledgement for {action}")

    def state(name):
        session.wait(f"Settings: {name}", lambda: ipc(session, "previewTest", "state") == name)

    send("open", "opened")
    state("original")
    started = now()
    send("apply", "started")
    state("pending")
    if output(session) != changed or not busy(session):
        raise AssertionError("preview was not applied by a pending worker")
    if decision == "idle":
        unanswered(session, pair, original, changed, started)
        send("close", "closed")
        return pair
    keep = decision == "keep"
    if keep:
        send("keep", "sent")
        state("kept")
        if output(session) != changed or busy(session):
            raise AssertionError("Keep did not finish before shell loss")
    elif now() - started >= 5:
        raise AssertionError("insufficient time left to observe crash rollback")
    # For Keep, deliberately restart only after the transaction has finished.
    replacement = restart(session, pair, "shell", after_crash=None if keep else
                          lambda: restored(session, original, started))
    check_pair(session, replacement)
    if output(session) != (changed if keep else original) or busy(session):
        raise AssertionError("wrong display state after replacement shell became ready")
    return replacement
