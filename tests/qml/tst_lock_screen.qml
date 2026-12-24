// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

// The Marshmallow lock's decisions with doubles for WlSessionLock and
// PamContext. No compositor lock, no PAM and no real password is involved.
TestCase {
    id: test
    name: "LockScreen"
    when: windowShown
    width: 900
    height: 700
    visible: true

    Shell.Config { id: config }
    readonly property var store: findChild(config, "settingsStore")

    Component {
        id: sessionLockDouble
        // WlSessionLock: `locked` is the request, `secure` the compositor's answer.
        QtObject {
            property bool locked: false
            property bool secure: false
            property bool refuse: false
            // A synchronous refusal (no ext-session-lock-v1) and the end of a
            // lock both leave `secure` false, as Quickshell reports them.
            onLockedChanged: {
                if (locked && refuse) locked = false;
                if (!locked) secure = false;
            }
        }
    }
    Component {
        id: pamDouble
        QtObject {
            property bool active: false
            property bool responseRequired: false
            property string message: ""
            property bool messageIsError: false
            property int starts: 0
            property int aborts: 0
            property int responses: 0
            property string lastResponse: ""
            property bool failStart: false
            property bool throwStart: false
            function start() {
                if (throwStart) throw new Error("pam module crashed");
                starts += 1;
                if (failStart) return false;
                active = true;
                return true;
            }
            function respond(text) { responses += 1; lastResponse = text; responseRequired = false; }
            function abort() { aborts += 1; active = false; }
            // PAM asks for the password, as pam_unix's conversation does.
            function ask(prompt) { message = prompt; messageIsError = false; responseRequired = true; }
            function finish() { active = false; }
        }
    }
    Component {
        id: controllerComponent
        Standalone.LockScreenController {}
    }
    Component {
        id: delayedLockSnapshot
        QtObject {
            // Hold the derived controller observation while the underlying
            // handle changes, rather than recursively writing a Qt binding.
            required property QtObject sessionLock
            property bool locked: false
            property bool secure: false
            readonly property bool unlockRequested: false
            readonly property var lockEpoch: ({value: 0})
            readonly property string state: locked ? secure ? "secure" : "pending" : "unlocked"
            signal lockFailed(string reason)
            signal lockEnded()
            function lock() { return locked; }
        }
    }
    Component {
        id: surfaceComponent
        Standalone.LockSurface { width: 900; height: 700; theme: config }
    }
    Component {
        id: nativeLockDouble
        QtObject {
            property bool available: true
            property string unavailableReason: ""
            property QtObject controller: null
            property int locks: 0
            function lock() { locks += 1; return controller.lock(); }
            function sessionUnlockRequested() { return controller.sessionUnlockRequested(); }
        }
    }
    Component {
        id: routerComponent
        Standalone.LockRouter { theme: config; helper: "/fixture/bridge.py"; suspendTimeoutMs: 200 }
    }

    property var lock: null
    property var pam: null
    property var control: null
    property var surface: null

    function init() {
        failOnWarning(/.*/);
        config.pendingOptions = null;
        config.queuedOptions = null;
        config.settingsWritable = true;
        config.applyOptions(config.normalized({}));
        lock = createTemporaryObject(sessionLockDouble, test);
        pam = createTemporaryObject(pamDouble, test);
        control = createTemporaryObject(controllerComponent, test, {sessionLock: lock, pam: pam});
        surface = createTemporaryObject(surfaceComponent, test, {controller: control});
        verify(surface);
    }

    // Type into the surface the way a user does, then press Enter.
    function typeText(text) {
        for (const character of text) keyClick(character);
    }
    function typeAndSubmit(text) {
        surface.field.forceActiveFocus();
        typeText(text);
        compare(surface.field.text, text);
        keyClick(Qt.Key_Return);
    }
    // The password must never stay in any string property after a submit.
    function verifyNoCopy(object, secret) {
        for (const key in object) {
            const value = object[key];
            if (typeof value === "string") verify(value.indexOf(secret) < 0, key + " keeps the password");
        }
    }

    function test_lock_seal_reports_only_confirmed_state_and_keeps_input_stable() {
        const seal = findChild(surface, "lockConfirmedSeal");
        const label = findChild(surface, "lockStatusLabel");
        verify(!seal.visible);
        compare(surface.lockPresentation, "unconfirmed");
        verify(control.lock());
        compare(surface.lockPresentation, "pending");
        compare(label.text, "잠금 확인 중");
        verify(!seal.visible);
        const before = surface.field.mapToItem(surface, 0, 0);
        lock.secure = true;
        compare(surface.lockPresentation, "secure");
        compare(label.text, "잠금됨");
        verify(seal.visible);
        compare(surface.field.mapToItem(surface, 0, 0), before);
        surface.showPassword = true;
        typeAndSubmit("fixture");
        verify(!surface.showPassword);
        verify(lock.locked);
        pam.ask("Password: ");
        control.pamMessage();
        pam.finish();
        control.pamCompleted("failed");
        compare(surface.lockPresentation, "secure");
        verify(seal.visible);
        compare(surface.field.mapToItem(surface, 0, 0), before);
        verify(control.sessionUnlockRequested());
        compare(surface.lockPresentation, "unconfirmed");
        verify(!seal.visible);
        const preview = createTemporaryObject(surfaceComponent, test, {preview:true, controller:null});
        compare(preview.lockPresentation, "preview");
        verify(!findChild(preview, "lockConfirmedSeal").visible);
    }
    function test_local_keyboard_requires_confirmed_lock_and_uses_existing_pam_field() {
        verify(control.lock());
        const toggle = findChild(surface, "lockKeyboardToggle");
        verify(toggle && !toggle.enabled);
        lock.secure = true;
        tryVerify(() => toggle.enabled);
        mouseClick(toggle);
        const tap = name => {
            const button = findChild(surface, "touchKey-" + name);
            verify(button && button.visible && button.enabled, name);
            verify(button.width >= 48 && button.height >= 48, name);
            // A layout switch replaces the grid delegates on the next polish.
            waitForPolish(button.parent);
            mouseClick(button);
        };
        tap("shift");
        tap("A");
        tap("x");
        tap("delete");
        tap("language");
        for (const key of ["ㅎ", "ㅏ", "ㄴ", "ㄱ", "ㅡ", "ㄹ"]) tap(key);
        compare(surface.field.text, "A한글");
        tap("delete");
        compare(surface.field.text, "A한그");
        tap("ㄹ");
        tap("symbols");
        tap("1");
        compare(surface.field.text, "A한글1");
        const panel = findChild(surface, "lockKeyboard");
        for (const size of [Qt.size(360,640),Qt.size(720,340)]) {
            surface.width = size.width;
            surface.height = size.height;
            tryVerify(() => {
                const p = surface.field.mapToItem(surface, 0, 0);
                return p.y >= 0 && p.y + surface.field.height <= panel.y && panel.y + panel.height <= surface.height;
            });
        }
        surface.width = 900;
        surface.height = 700;
        wait(30);
        tap("accept");
        compare(pam.starts, 1);
        pam.ask("Password: ");
        control.pamMessage();
        compare(surface.field.text, "");
        verifyNoCopy(surface, "A한글1");
        verify(!toggle.enabled);
        verify(!findChild(surface,"touchKey-accept"));
    }

    function test_lock_keyboard_forgets_shift_and_cancels_held_key_on_unlock() {
        verify(control.lock());
        lock.secure = true;
        const toggle = findChild(surface, "lockKeyboardToggle");
        verify(toggle);
        mouseClick(toggle);
        mouseClick(findChild(surface,"touchKey-shift"));
        const key = findChild(surface,"touchKey-A");
        verify(key);
        mousePress(key);
        verify(control.sessionUnlockRequested());
        mouseRelease(surface, 10, 10);
        verify(control.lock());
        lock.secure = true;
        compare(surface.field.text, "");
        mouseClick(toggle);
        verify(findChild(surface,"touchKey-a"));
        verify(!findChild(surface,"touchKey-A"));
    }

    function test_compact_lock_keeps_touch_targets_and_scrollable_prompt() {
        surface.width = 220;
        surface.height = 140;
        control.lock();
        lock.secure = true;
        const grid = findChild(surface, "lockInputGrid");
        const viewport = findChild(surface, "lockPromptViewport");
        const toggle = findChild(surface, "lockTogglePassword");
        const submit = findChild(surface, "lockSubmit");
        tryCompare(grid, "compact", true);
        tryCompare(viewport, "interactive", true);
        wait(20);
        for (const item of [surface.field, toggle, submit]) {
            verify(item.width >= 48 && item.height >= 48);
            const point = item.mapToItem(viewport.contentItem, 0, 0);
            verify(point.x >= 0 && point.x + item.width <= viewport.width + 1);
        }
        verify(toggle.y > surface.field.y);
        verify(submit.y > surface.field.y);
        submit.forceActiveFocus(Qt.TabFocusReason);
        tryVerify(() => {
            const p = submit.mapToItem(viewport, 0, 0);
            return p.y >= -1 && p.y + submit.height <= viewport.height + 1;
        });
        surface.field.forceActiveFocus(Qt.TabFocusReason);
        tryVerify(() => surface.field.mapToItem(viewport, 0, 0).y >= -1);
        typeAndSubmit("compact");
        compare(pam.starts, 1);
        verify(lock.locked);
    }

    function test_feedback_and_password_visibility_do_not_reflow_permanent_controls() {
        control.lock();
        lock.secure = true;
        const viewport = findChild(surface, "lockPromptViewport");
        const grid = findChild(surface, "lockInputGrid");
        const toggle = findChild(surface, "lockTogglePassword");
        const submit = findChild(surface, "lockSubmit");
        const notice = findChild(surface, "lockMessage");
        for (const width of [900, 340, 220, 120]) {
            surface.width = width;
            surface.height = 700;
            surface.field.forceActiveFocus();
            wait(20);
            verify(!viewport.interactive);
            const before = [surface.field, toggle, submit].map(item => item.mapToItem(surface,0,0));
            const beforeSize = [surface.field, toggle, submit].map(item => Qt.size(item.width,item.height));
            const beforeViewport = viewport.y;
            const beforeGrid = grid.y;
            const beforeCompact = grid.compact;
            for (const state of [true,false]) {
                surface.showPassword = state;
                surface.capsLockLikely = state;
                control.message = state ? "인증 모듈에서 추가 정보를 요청했습니다. ".repeat(5) : "";
                control.messageIsError = state;
                control.secondaryPrompt = state;
                wait(30);
                compare(viewport.y,beforeViewport);
                compare(grid.y,beforeGrid);
                compare(grid.compact,beforeCompact);
                compare(viewport.contentY,0);
                for (let i=0;i<3;i++) {
                    const item = [surface.field,toggle,submit][i];
                    compare(item.mapToItem(surface,0,0),before[i]);
                    compare(Qt.size(item.width,item.height),beforeSize[i]);
                }
                compare(notice.visible,state);
            }
            for (const item of [surface.field,toggle,submit])
                verify(item.width >= 48 && item.height >= 48);
        }
    }

    function test_output_resize_keeps_the_focused_unlock_control_visible() {
        verify(control.lock());
        lock.secure = true;
        const viewport = findChild(surface, "lockPromptViewport");
        const submit = findChild(surface, "lockSubmit");
        submit.forceActiveFocus(Qt.TabFocusReason);
        verify(submit.activeFocus);

        surface.width = 220;
        surface.height = 140;
        tryCompare(viewport, "interactive", true);
        tryVerify(() => {
            const position = submit.mapToItem(viewport, 0, 0);
            return position.y >= -1 && position.y + submit.height <= viewport.height + 1;
        });
        verify(submit.activeFocus);
        compare(surface.lockPresentation, "secure");
        compare(pam.starts, 0);
    }

    function test_hidden_output_and_retired_reply_do_not_confirm_or_unlock_replacement() {
        verify(control.lock());
        lock.secure = true;
        surface.showPassword = true;
        typeAndSubmit("fixture");
        compare(pam.starts, 1);
        verify(!surface.showPassword);

        surface.visible = false;
        verify(!findChild(surface, "lockConfirmedSeal").visible);
        lock.locked = false;
        compare(pam.aborts, 1);
        compare(surface.field.text, "");

        const replacement = createTemporaryObject(surfaceComponent, test, {
            controller: control, width: 220, height: 140
        });
        verify(replacement);
        verify(control.lock());
        compare(replacement.lockPresentation, "pending");
        const seal = findChild(replacement, "lockConfirmedSeal");
        verify(!seal.visible);
        control.pamCompleted("success"); // Callback from the retired attempt.
        compare(replacement.lockPresentation, "pending");
        verify(lock.locked);
        verify(!seal.visible);

        lock.secure = true;
        compare(replacement.lockPresentation, "secure");
        verify(seal.visible);
        compare(replacement.field.text, "");
        compare(pam.starts, 1);
        compare(pam.responses, 0);
    }

    function test_lock_is_reported_only_after_compositor_confirms() {
        compare(control.state, "unlocked");
        verify(control.lock());
        verify(lock.locked);
        compare(control.state, "pending", "a request is not a lock");
        lock.secure = true;
        compare(control.state, "secure");
    }

    function test_wrong_password_stays_locked_and_clears_field() {
        control.lock();
        lock.secure = true;
        typeAndSubmit("wrong-guess");
        compare(pam.starts, 1);
        verify(control.authenticating);
        verify(surface.field.readOnly, "no edits while PAM checks");
        pam.ask("Password: ");
        control.pamMessage();
        compare(pam.responses, 1);
        compare(pam.lastResponse, "wrong-guess");
        compare(surface.field.text, "", "cleared as soon as PAM has it");
        verifyNoCopy(control, "wrong-guess");
        verifyNoCopy(surface, "wrong-guess");
        pam.finish();
        control.pamCompleted("failed");
        verify(lock.locked);
        compare(control.state, "secure");
        compare(control.failures, 1);
        verify(control.messageIsError);
        compare(surface.field.text, "");
        verify(!control.authenticating);
        verify(!surface.field.readOnly);
        tryCompare(surface.field, "activeFocus", true);
    }

    function test_error_feedback_keeps_input_fixed_and_respects_motion_preferences() {
        config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false,
            motionDistance: 12, motionStrength: 1, fades: true}));
        control.lock();
        lock.secure = true;
        const pose = findChild(surface, "lockErrorTransition");
        const prompt = findChild(surface, "lockPrompt");
        const before = surface.field.mapToItem(surface, 0, 0);
        typeAndSubmit("fixture");
        pam.ask("Password: ");
        control.pamMessage();
        pam.finish();
        control.pamCompleted("failed");
        verify(control.messageIsError && lock.locked);
        verify(pose.running);
        fuzzyCompare(surface.field.mapToItem(surface, 0, 0).x, before.x, 0.001);
        fuzzyCompare(surface.field.mapToItem(surface, 0, 0).y, before.y, 0.001);
        compare(prompt.scale, 1);
        compare(findChild(surface, "lockMessage").opacity, 1);
        config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
        tryCompare(pose, "running", false);
        compare(pose.poseY, 0);
        compare(pose.poseScale, 1);
        verify(!surface.motionAllowed);
        verify(lock.locked);
        compare(surface.field.text, "");
        verify(surface.field.activeFocus);
    }

    function test_success_unlocks() {
        control.lock();
        lock.secure = true;
        typeAndSubmit("correct");
        pam.ask("Password: ");
        control.pamMessage();
        compare(surface.field.text, "");
        lock.secure = false; // the compositor ends the lock only after unlock
        control.pamCompleted("success");
        verify(!lock.locked);
        compare(control.state, "unlocked");
        compare(control.failures, 0);
    }

    function test_pam_success_cannot_unlock_relocked_generation_during_cleanup() {
        control.lock();
        lock.secure = true;
        typeAndSubmit("fixture");
        pam.ask("Password: ");
        control.pamMessage();
        let replaced = false;
        function relockDuringRetirement() {
            if (control.attemptOpen || replaced) return;
            replaced = true;
            lock.locked = false;
            lock.locked = true;
            lock.secure = true;
        }
        control.attemptOpenChanged.connect(relockDuringRetirement);
        try {
            control.pamCompleted("success");
            verify(replaced);
            verify(lock.locked, "retired PAM success cannot unlock a replacement");
            verify(lock.secure);
            verify(!control.attemptOpen);
        } finally { control.attemptOpenChanged.disconnect(relockDuringRetirement); }
    }

    function test_errors_during_authentication_stay_locked() {
        control.lock();
        lock.secure = true;
        for (const result of ["error", "maxTries", "unexpected", undefined]) {
            typeAndSubmit("secret");
            pam.ask("Password: ");
            control.pamMessage();
            pam.finish();
            control.pamCompleted(result);
            verify(lock.locked, "result " + result);
            compare(surface.field.text, "");
            control.clearRetry();
        }
        for (const error of ["startFailed", "tryAuthFailed", "internal"]) {
            typeAndSubmit("secret");
            control.pamError(error);
            verify(lock.locked, "error " + error);
            verify(control.messageIsError);
            compare(surface.field.text, "");
        }
        // A start failure, even an exception from the module, never unlocks.
        pam.failStart = true;
        typeAndSubmit("secret");
        verify(lock.locked);
        verify(!control.authenticating);
        pam.failStart = false;
        pam.throwStart = true;
        typeAndSubmit("secret");
        verify(lock.locked);
        verify(!control.authenticating);
        compare(surface.field.text, "");
    }

    function test_repeated_failures_wait_before_retry() {
        control.lock();
        lock.secure = true;
        for (let i = 0; i < 3; ++i) {
            typeAndSubmit("guess" + i);
            pam.ask("Password: ");
            control.pamMessage();
            pam.finish();
            control.pamCompleted("failed");
        }
        compare(control.failures, 3);
        verify(control.waiting);
        verify(!control.canSubmit);
        verify(surface.messageIsError);
        verify(surface.message.indexOf("초") > 0);
        surface.field.forceActiveFocus();
        typeText("x");
        compare(surface.field.text, "", "input waits for the delay");
        const starts = pam.starts;
        keyClick(Qt.Key_Return);
        compare(pam.starts, starts);
    }

    function test_retry_budget_advances_only_on_timer_and_retires_on_unlock() {
        control.lock();
        lock.secure = true;
        control.failures = 2;
        typeAndSubmit("guess");
        pam.ask("Password: ");
        control.pamMessage();
        pam.finish();
        control.pamCompleted("failed");
        compare(control.retryTicksRemaining, 8);
        compare(control.retrySeconds, 2);
        // Deterministic timer ticks, with no dependency on Date.now.
        for (let tick = 1; tick < 8; ++tick) {
            control.advanceRetry();
            compare(control.retryTicksRemaining, 8 - tick);
            verify(control.waiting);
            verify(!control.canSubmit);
            compare(control.retrySeconds, Math.ceil((8 - tick) / 4));
        }
        control.advanceRetry();
        compare(control.retrySeconds, 0);
        verify(!control.waiting);
        verify(control.canSubmit);
        verify(!control.retryTick.running);
        compare(control.message, "");
        control.advanceRetry(); // stale timer callback cannot underflow
        compare(control.retryTicksRemaining, 0);

        typeAndSubmit("guess2");
        pam.ask("Password: ");
        control.pamMessage();
        pam.finish();
        control.pamCompleted("failed");
        compare(control.retryTicksRemaining, 16);
        verify(control.sessionUnlockRequested());
        compare(control.retryTicksRemaining, 0);
        verify(!control.retryTick.running);
        control.lock();
        lock.secure = true;
        control.advanceRetry();
        verify(control.canSubmit);
        compare(control.retrySeconds, 0);
    }

    function test_secondary_prompt_is_shown_and_answered() {
        control.lock();
        lock.secure = true;
        typeAndSubmit("password");
        pam.ask("Password: ");
        control.pamMessage();
        pam.ask("인증 코드:");
        control.pamMessage();
        verify(control.secondaryPrompt);
        compare(surface.message, "인증 코드:");
        verify(!surface.field.readOnly);
        typeAndSubmit("123456");
        compare(pam.responses, 2);
        compare(pam.lastResponse, "123456");
        compare(surface.field.text, "");
        pam.message = "확인 중";
        pam.messageIsError = false;
        control.pamMessage();
        compare(surface.message, "확인 중");
    }

    function test_keyboard_first_typing_escape_and_empty_submit() {
        control.lock();
        lock.secure = true;
        // Typing anywhere goes to the field.
        surface.forceActiveFocus();
        surface.field.focus = false;
        verify(!surface.field.activeFocus);
        keyClick(Qt.Key_A);
        verify(surface.field.activeFocus);
        compare(surface.field.text, "a");
        keyClick(Qt.Key_Escape);
        compare(surface.field.text, "");
        keyClick(Qt.Key_Return);
        compare(pam.starts, 0, "an empty field never starts PAM");
        verify(control.message !== "");
        // Caps Lock is inferred from an unshifted capital letter.
        keyClick("B");
        verify(surface.capsLockLikely);
        keyClick("b");
        verify(!surface.capsLockLikely);
    }

    function test_logind_unlock_request_and_compositor_refusal() {
        compare(control.sessionUnlockRequested(), false, "nothing to unlock");
        control.lock();
        lock.secure = true;
        typeAndSubmit("half-typed");
        verify(control.sessionUnlockRequested());
        verify(!lock.locked);
        compare(pam.aborts > 0, true);
        compare(control.state, "unlocked");
        // A compositor that refuses at once: lock() reports failure.
        lock.refuse = true;
        verify(!control.lock());
        compare(control.state, "unlocked");
        // A later refusal (ext_session_lock_v1.finished) is reported, never
        // treated as locked, and never as an unlock by the user.
        lock.refuse = false;
        const failed = createTemporaryObject(signalSpy, test, {target: control, signalName: "lockFailed"});
        const ended = createTemporaryObject(signalSpy, test, {target: control, signalName: "lockEnded"});
        verify(control.lock());
        lock.locked = false;
        compare(failed.count, 1);
        compare(control.state, "unlocked");
        // A confirmed lock that the compositor ends is reported separately.
        verify(control.lock());
        lock.secure = true;
        lock.locked = false;
        compare(ended.count, 1);
    }
    Component { id: signalSpy; SignalSpy {} }

    function test_preview_never_authenticates() {
        const preview = createTemporaryObject(surfaceComponent, test, {controller: null, preview: true});
        preview.field.forceActiveFocus();
        typeText("not-checked");
        keyClick(Qt.Key_Return);
        compare(preview.field.text, "");
        verify(preview.message.indexOf("미리 보기") === 0);
        compare(pam.starts, 0);
        verify(findChild(preview, "lockClock").text !== "");
        verify(findChild(preview, "lockDate").text.indexOf("년") > 0);
    }

    // ---- provider routing ------------------------------------------------
    function makeRouter(available) {
        const nativeLock = createTemporaryObject(nativeLockDouble, test, {controller: control, available: available});
        return createTemporaryObject(routerComponent, test, {nativeLock: nativeLock});
    }

    function test_swaylock_is_default_and_unavailable_native_falls_back() {
        const router = makeRouter(true);
        compare(config.lockProvider, "swaylock");
        compare(router.effective, "swaylock");
        verify(!router.handles("lock"), "default keeps the swaylock bridge path");
        compare(router.lockForSleep(), "unavailable");
        verify(!lock.locked);
        config.applyOptions({lockProvider: "native"});
        compare(router.effective, "native");
        // PAM or the session lock protocol missing: swaylock path unchanged.
        router.nativeLock.available = false;
        compare(router.effective, "swaylock");
        verify(!router.handles("lock"));
        verify(!router.handles("suspend"));
        router.nativeLock = null;
        compare(router.lockState, "unavailable");
        verify(!router.handles("lock"));
    }

    function test_native_lock_request_and_compositor_refusal_fallback() {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        verify(router.handles("lock"));
        verify(router.request("lock"));
        verify(lock.locked);
        compare(router.lockState, "pending");
        lock.secure = true;
        compare(router.lockState, "secure");
        compare(router.pending, "");
        compare(router.lastRequest, [], "no swaylock while the native lock holds");
        // A refused lock falls back to the unchanged swaylock bridge request.
        control.sessionUnlockRequested();
        lock.secure = false;
        lock.refuse = true;
        verify(router.request("lock"));
        compare(router.lastRequest, ["session", "lock"]);
    }

    function test_suspend_waits_for_secure_lock() {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        verify(router.request("suspend"));
        verify(lock.locked);
        compare(router.pending, "suspend");
        compare(router.lastRequest, [], "never suspend before the compositor confirms");
        lock.secure = true;
        compare(router.lastRequest, ["session", "suspend-locked"]);
        compare(router.pending, "");
    }

    function suspendCommands(router) {
        // Only the in-memory Quickshell Process doubles can receive a command.
        const workers = Array.from(router.data)
            .map(item => findChild(item, "bridgeWorker")).filter(Boolean);
        compare(workers.length, 2);
        return workers.filter(worker => worker.command.length).map(worker => worker.command[4]);
    }

    function test_suspend_is_tied_to_the_current_lock_attempt_data() {
        return [{tag: "unlock-and-relock"}, {tag: "replace-session-lock"},
                {tag: "relock-during-publication"}, {tag: "expired-before-timer"},
                {tag: "expired-refusal-before-timer"}];
    }
    function test_suspend_is_tied_to_the_current_lock_attempt(data) {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        const notices = createTemporaryObject(signalSpy, test, {target: router, signalName: "notice"});
        if (data.tag !== "relock-during-publication") {
            verify(router.request("suspend"));
            compare(router.pending, "suspend");
            compare(suspendCommands(router), []);
        }

        let liveLock = lock;
        function relock() {
            verify(router.sessionRequest("unlock"));
            verify(!lock.locked);
            compare(router.lockForSleep(), "pending");
            lock.secure = true;
        }
        switch (data.tag) {
        case "unlock-and-relock":
            relock();
            break;
        case "replace-session-lock":
            liveLock = createTemporaryObject(sessionLockDouble, test, {locked: true});
            control.sessionLock = liveLock;
            liveLock.secure = true;
            break;
        case "relock-during-publication":
            // The already-secure path may clear pending synchronously,
            // before it calls the helper.
            verify(control.lock());
            lock.secure = true;
            function relockOnClear() {
                if (router.pending === "") relock();
            }
            router.pendingChanged.connect(relockOnClear);
            try { verify(router.request("suspend")); }
            finally { router.pendingChanged.disconnect(relockOnClear); }
            break;
        case "expired-before-timer":
        case "expired-refusal-before-timer":
            // Keep Qt from delivering the timer event; the compositor can
            // confirm/refuse first when event delivery has been delayed.
            sleep(router.suspendTimeoutMs + 30);
            compare(router.pending, "suspend");
            if (data.tag === "expired-refusal-before-timer") lock.locked = false;
            else lock.secure = true;
            break;
        }

        compare(suspendCommands(router), [], "an old consent never starts either helper");
        compare(router.pending, "");
        compare(notices.count, 1);
        verify(notices.signalArguments[0][0].includes("절전하지 않았습니다."));
        if (!liveLock.locked) liveLock.locked = true;
        liveLock.secure = true;
        compare(router.lockState, "secure");
        compare(suspendCommands(router), []);
        verify(router.request("suspend"), "a fresh explicit request may use the already-secure lock");
        compare(suspendCommands(router), ["suspend-locked"]);
        compare(notices.count, 1);
        verify(liveLock.locked);
    }

    function test_suspend_rechecks_actual_lock_at_handoff_data() {
        return [{tag: "confirmed-lock-ended", wasSecure: true, duringNotice: false},
                {tag: "fallback-lock-state-changed", wasSecure: false, duringNotice: false},
                {tag: "fallback-notice-relocked", wasSecure: false, duringNotice: true}];
    }
    function test_suspend_rechecks_actual_lock_at_handoff(data) {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        lock.locked = data.wasSecure;
        lock.secure = data.wasSecure;
        const snapshot = createTemporaryObject(delayedLockSnapshot, test,
            {sessionLock: lock, locked: data.wasSecure, secure: data.wasSecure});
        router.nativeLock.controller = snapshot;
        const notices = createTemporaryObject(signalSpy, test, {target: router, signalName: "notice"});
        let changed = false;
        function changeRawLock() {
            if (changed) return;
            changed = true;
            lock.locked = !data.wasSecure;
            lock.secure = !data.wasSecure;
        }
        function cleared() {
            if (router.pending === "") changeRawLock();
        }
        const trigger = data.duringNotice ? router.notice : router.pendingChanged;
        const handler = data.duringNotice ? changeRawLock : cleared;
        trigger.connect(handler);
        const accepted = router.request("suspend");
        trigger.disconnect(handler);

        verify(accepted);
        verify(changed);
        compare(snapshot.locked, data.wasSecure);
        compare(lock.locked, !data.wasSecure);
        compare(suspendCommands(router), [], "no helper may use a stale lock observation");
        compare(notices.count, data.duringNotice ? 2 : 1);
        verify(notices.signalArguments[notices.count - 1][0].includes("절전하지 않았습니다."));
        compare(router.pending, "");
    }

    function test_confirmed_suspend_can_use_fallback_for_a_current_refusal_data() {
        return [{tag: "synchronous", immediate: true}, {tag: "asynchronous", immediate: false}];
    }
    function test_confirmed_suspend_can_use_fallback_for_a_current_refusal(data) {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        const notices = createTemporaryObject(signalSpy, test, {target: router, signalName: "notice"});
        lock.refuse = data.immediate;
        verify(router.request("suspend"));
        if (!data.immediate) {
            compare(suspendCommands(router), []);
            lock.locked = false;
        }
        compare(suspendCommands(router), ["suspend"]);
        compare(router.pending, "");
        compare(notices.count, 1);
    }

    function test_suspend_publication_cannot_redirect_to_replacement() {
        config.applyOptions({lockProvider:"native"});
        const router=makeRouter(true);
        const previous=router.nativeLock;
        const replacement=createTemporaryObject(nativeLockDouble,test,{controller:control});
        function replaceOnPending() {
            if (router.pending === "suspend") router.nativeLock=replacement;
        }
        router.pendingChanged.connect(replaceOnPending);
        try {
            verify(router.request("suspend"));
            compare(previous.locks,0);
            compare(replacement.locks,0);
            compare(router.pending,"");
            compare(router.lastRequest,[]);
        } finally { router.pendingChanged.disconnect(replaceOnPending); }
        verify(router.request("suspend"));
        compare(replacement.locks,1);
        lock.secure=true;
        compare(router.lastRequest,["session","suspend-locked"]);
    }
    function test_pending_suspend_cannot_follow_replaced_lock_provider() {
        config.applyOptions({lockProvider:"native"});
        const router=makeRouter(true);
        verify(router.request("suspend"));
        const replacement=createTemporaryObject(nativeLockDouble,test,{controller:control});
        router.nativeLock=replacement;
        compare(router.pending,"");
        lock.secure=true;
        compare(router.lastRequest,[]);
        verify(lock.locked);
        // A new explicit request, not a retired one, may suspend.
        verify(router.request("suspend"));
        compare(router.lastRequest,["session","suspend-locked"]);
    }
    function test_pending_suspend_is_retired_when_provider_is_disabled() {
        config.applyOptions({lockProvider:"native"});
        const router=makeRouter(true);
        verify(router.request("suspend"));
        router.nativeLock.available=false;
        compare(router.pending,"");
        router.nativeLock.available=true;
        lock.secure=true;
        compare(router.lastRequest,[]);
        verify(lock.locked);
    }
    function test_pending_suspend_cannot_follow_replaced_controller() {
        config.applyOptions({lockProvider:"native"});
        const router=makeRouter(true);
        verify(router.request("suspend"));
        const otherLock=createTemporaryObject(sessionLockDouble,test);
        const otherPam=createTemporaryObject(pamDouble,test);
        const other=createTemporaryObject(controllerComponent,test,{sessionLock:otherLock,pam:otherPam});
        router.nativeLock.controller=other;
        compare(router.pending,"");
        otherLock.locked=true;
        otherLock.secure=true;
        compare(router.lastRequest,[]);
        verify(lock.locked);
    }
    function test_unconfirmed_suspend_is_dropped_and_stays_locked() {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        const notices = createTemporaryObject(signalSpy, test, {target: router, signalName: "notice"});
        verify(router.request("suspend"));
        tryCompare(router, "pending", "", 2000);
        compare(router.lastRequest, []);
        verify(lock.locked, "an unconfirmed lock is kept, never undone");
        compare(notices.count, 1);
        lock.secure = true;
        compare(router.lastRequest, [], "a late confirmation does not suspend");
    }

    Component {
        id: settingsComponent
        Standalone.LockScreenSettings { width: 640; theme: config }
    }
    function test_settings_opt_in_needs_an_available_native_lock() {
        const router = makeRouter(false);
        router.nativeLock.unavailableReason = "PAM 설정 없음";
        const page = createTemporaryObject(settingsComponent, test, {lockRouter: router});
        compare(page.provider, "swaylock");
        verify(findChild(page, "lockPreviewSurface").preview, "the card is a preview, not a lock");
        verify(!page.choose("native"));
        verify(page.statusText.indexOf("PAM 설정 없음") >= 0);
        compare(config.lockProvider, "swaylock");
        router.nativeLock.available = true;
        verify(page.choose("native"));
        compare(config.editingOptions.lockProvider, "native");
        store.finishSave();
        compare(config.lockProvider, "native");
        compare(page.provider, "native");
        compare(lock.locked, false, "choosing the provider never locks");
        mouseClick(findChild(page, "lockOpenPreview"));
        verify(router.previewOpen);
        compare(lock.locked, false, "the preview never locks");
        verify(page.choose("swaylock"));
        store.finishSave();
        compare(config.lockProvider, "swaylock");
    }

    function test_sleep_guard_keeps_pending_native_lock_data() {
        return [{tag: "provider-switch", retire: "provider"},
                {tag: "capability-loss", retire: "capability"}];
    }

    function test_sleep_guard_keeps_pending_native_lock(data) {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        compare(router.lockForSleep(), "pending");
        compare(router.nativeLock.locks, 1);
        if (data.retire === "provider")
            config.applyOptions({lockProvider: "swaylock"});
        else
            router.nativeLock.available = false;
        compare(router.effective, "swaylock");
        verify(lock.locked);
        compare(router.lockState, "pending");
        compare(router.lockForSleep(), "pending");
        compare(router.nativeLock.locks, 1);
        compare(router.lastRequest, []);
        lock.secure = true;
        compare(router.lockForSleep(), "secure");
        compare(router.nativeLock.locks, 1);
        verify(router.sessionRequest("unlock"));
        verify(!lock.locked);
        compare(router.lockForSleep(), "unavailable");
        compare(router.nativeLock.locks, 1);
    }

    function test_sleep_guard_ipc_and_logind_requests() {
        config.applyOptions({lockProvider: "native"});
        const router = makeRouter(true);
        compare(router.lockForSleep(), "pending");
        compare(router.lockState, "pending");
        lock.secure = true;
        compare(router.lockForSleep(), "secure");
        verify(router.sessionRequest("unlock"));
        verify(!lock.locked);
        compare(router.lockState, "unlocked");
        verify(router.sessionRequest("lock"));
        verify(lock.locked);
        verify(!router.sessionRequest("bogus"));
    }
}
