// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell/standalone" as Standalone

// Exercise the production authentication controller with deterministic
// PAM and session-lock doubles. No real credentials or unlock requests.
TestCase {
    id: test
    name: "LockAuthLifecycle"

    Component {
        id: lockComponent
        QtObject {
            property bool locked: false
            property bool secure: false
        }
    }
    Component {
        id: pamComponent
        QtObject {
            property bool active: false
            property bool responseRequired: false
            property string message: ""
            property bool messageIsError: false
            property bool throwResponse: false
            property bool failStart: false
            property var abortCallback: null
            property int aborts: 0
            property int responses: 0
            function start() {
                if (failStart) return false;
                active = true;
                return true;
            }
            function abort() {
                aborts++;
                active = false;
                responseRequired = false;
                if (abortCallback) abortCallback();
            }
            function respond(value) {
                if (throwResponse) throw new Error("fixture response failure");
                responses++;
                responseRequired = false;
            }
        }
    }
    Component {
        id: fieldComponent
        QtObject { property string text: "" }
    }
    Component {
        id: controllerComponent
        Standalone.LockScreenController {}
    }

    property var lock: null
    property var pam: null
    property var field: null
    property var control: null

    function init() {
        lock = createTemporaryObject(lockComponent, test);
        pam = createTemporaryObject(pamComponent, test);
        field = createTemporaryObject(fieldComponent, test);
        control = createTemporaryObject(controllerComponent, test, {sessionLock: lock, pam: pam});
        verify(control.lock());
        lock.secure = true;
    }
    function begin() {
        field.text = "fixture";
        verify(control.submit(field));
        verify(control.authenticating);
        verify(control.deadline.running);
    }
    function prompt() {
        pam.responseRequired = true;
        control.pamMessage();
    }
    function complete(result) {
        pam.active = false;
        pam.responseRequired = false;
        control.pamCompleted(result);
    }
    function retireLock() {
        lock.secure = false;
        lock.locked = false;
    }
    function verifyRetryable() {
        verify(control.locked);
        verify(control.canSubmit);
        verify(!control.authenticating);
        verify(!control.deadline.running);
        verify(!pam.active);
        compare(field.text, "");
    }

    function test_errorAndCompletionSettledOnce() {
        begin();
        const revision = control.attempt;
        control.pamError("tryAuthFailed");
        const specific = control.message;
        verify(specific.indexOf("다시 시도") >= 0);
        control.pamCompleted("error");
        compare(control.message, specific);
        compare(control.attempt, revision + 1);
        compare(pam.aborts, 1);
        verifyRetryable();
    }
    function test_reentrantAbortCompletion() {
        begin();
        const revision = control.attempt;
        pam.abortCallback = () => control.pamCompleted("error");
        control.pamError("tryAuthFailed");
        compare(control.attempt, revision + 1);
        compare(pam.aborts, 1);
        verifyRetryable();
    }
    function test_retiredLockCancelsConversation() {
        begin();
        retireLock();
        compare(field.text, "");
        verify(!pam.active);
        verify(!control.authenticating);
        verify(!control.deadline.running);
        verify(control.lock());
        lock.secure = true;
        control.pamCompleted("success");
        verifyRetryable();
        begin();
        prompt();
        complete("success");
        verify(!control.locked);
    }
    function test_logindUnlockCancelsConversation() {
        begin();
        verify(control.sessionUnlockRequested());
        verify(!control.locked);
        verify(!control.deadline.running);
        compare(field.text, "");
        lock.secure = false;
        verify(control.lock());
        lock.secure = true;
        control.pamCompleted("success");
        verifyRetryable();
    }
    function test_responseExceptionAllowsRetry() {
        begin();
        pam.throwResponse = true;
        prompt();
        verify(control.messageIsError);
        verifyRetryable();
        pam.throwResponse = false;
        begin();
        prompt();
        compare(field.text, "");
        complete("success");
        verify(!control.locked);
    }
    function test_unownedSignalsDoNotChangeLock() {
        const revision = control.attempt;
        control.pamError("internal");
        control.pamCompleted("success");
        pam.message = "obsolete";
        control.pamMessage();
        verifyRetryable();
        compare(control.attempt, revision);
        compare(control.message, "");
    }
    function test_retryPenaltyOnlyBelongsToCurrentLock() {
        for (let i = 0; i < 3; ++i) {
            begin();
            prompt();
            complete("failed");
        }
        verify(control.waiting);
        verify(!control.canSubmit);
        verify(control.retryTick.running);
        retireLock();
        verify(control.lock());
        lock.secure = true;
        verifyRetryable();
        compare(control.failures, 0);
        verify(!control.retryTick.running);
    }
    function test_secondaryPromptAndSuccess() {
        begin();
        prompt();
        compare(pam.responses, 1);
        pam.message = "인증 코드:";
        prompt();
        verify(control.secondaryPrompt);
        compare(control.message, pam.message);
        field.text = "fixture-code";
        verify(control.submit(field));
        compare(pam.responses, 2);
        compare(field.text, "");
        complete("success");
        verify(!control.locked);
    }
    function test_failedStartAllowsRetry() {
        pam.failStart = true;
        field.text = "fixture";
        verify(!control.submit(field));
        verifyRetryable();
    }
}
