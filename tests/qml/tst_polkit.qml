// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

// The standalone polkit agent's dialog and gate, driven by a stand-in for
// Quickshell.Services.Polkit's AuthFlow. No real polkit request is made and
// the responses below are fixture strings, not credentials.
Item {
    id: root
    width: 720
    height: 780
    Shell.Config { id: config }

    QtObject { id: userA; property int id: 1000; property string name: "mallow"; property string displayName: "마시멜로"; property bool isGroup: false }
    QtObject { id: userB; property int id: 0; property string name: "root"; property string displayName: "root"; property bool isGroup: false }

    Component {
        id: flowComponent
        QtObject {
            property string message: "시스템 설정을 바꾸려면 인증이 필요합니다."
            property var identities: [userA, userB]
            property var selectedIdentity: userA
            property bool isResponseRequired: false
            property string inputPrompt: ""
            property bool responseVisible: false
            property string supplementaryMessage: ""
            property bool supplementaryIsError: false
            property bool isCompleted: false
            property bool isCancelled: false
            property bool isSuccessful: false
            // Fixture bookkeeping only.
            property var submitted: []
            property int cancelCount: 0
            signal authenticationSucceeded()
            signal authenticationFailed()
            signal authenticationRequestCancelled()
            function request(prompt, echo) {
                inputPrompt = prompt;
                responseVisible = echo;
                isResponseRequired = true;
            }
            function submit(value) {
                submitted = submitted.concat([value]);
                isResponseRequired = false;
                inputPrompt = "";
            }
            function fail() {
                authenticationFailed();
                request("Password: ", false);
            }
            function succeed() {
                isSuccessful = true;
                isCompleted = true;
                authenticationSucceeded();
            }
            function cancelAuthenticationRequest() {
                cancelCount += 1;
                isCancelled = true;
                isCompleted = true;
                authenticationRequestCancelled();
            }
        }
    }

    Standalone.PolkitPrompt {
        id: prompt
        anchors.fill: parent
        focus: true
        theme: config
        flow: null
        shown: flow !== null
    }

    Component {
        id: hostDouble
        QtObject {
            required property var theme
            property string outputName: ""
        }
    }
    Component {
        id: gateComponent
        Standalone.PolkitAgentGate { theme: config }
    }

    TestCase {
        name: "PolkitAgent"
        when: windowShown

        property var flow: null

        function find(name) {
            const item = findChild(prompt, name);
            verify(item, name);
            return item;
        }
        function open(echo) {
            flow = createTemporaryObject(flowComponent, root);
            prompt.flow = flow;
            flow.request(echo ? "PIN: " : "Password: ", echo === true);
            tryVerify(() => find("polkitResponse").activeFocus, 2000, "the response field takes keyboard focus");
            // Pointer tests aim at a button's centre: wait out the entrance pose.
            tryVerify(() => !prompt.settling, 3000, "the dialog finishes arriving");
        }
        function typeText(value) {
            for (let i = 0; i < value.length; ++i) keyClick(value[i]);
        }
        // One key of the dialog's own on-screen keyboard.
        function tapKey(name) {
            const cap = find("touchKey-" + name);
            verify(cap.visible && cap.enabled, name);
            verify(cap.width >= 48 && cap.height >= 48, name + " is a 48 px touch target");
            // A layout switch replaces the grid's delegates on the next polish.
            waitForPolish(cap.parent);
            mouseClick(cap);
        }
        // Which item holds the keyboard focus, so that a failure names it.
        function focusOwner() {
            const item = prompt.Window.activeFocusItem;
            if (!item) return "nothing";
            return item.objectName !== "" ? item.objectName : String(item);
        }
        function openKeyboard() {
            mouseClick(find("polkitKeyboardToggle"));
            const keyboard = find("polkitKeyboard");
            tryVerify(() => prompt.keyboardOpen && keyboard.item !== null && keyboard.height > 100, 2000,
                      "the keyboard opened");
            return keyboard;
        }
        function init() {
            root.width = 720;
            root.height = 780;
            prompt.forceActiveFocus();
        }
        function cleanup() {
            prompt.flow = null;
            flow = null;
        }

        function test_request_is_shown() {
            open(false);
            compare(find("polkitTitle").text, "관리자 인증");
            compare(find("polkitMessage").text, "시스템 설정을 바꾸려면 인증이 필요합니다.");
            compare(find("polkitIdentity").text, "마시멜로 (mallow)");
            const field = find("polkitResponse");
            compare(field.label, "암호");
            compare(field.echoMode, TextInput.Password);
            compare(field.text, "");
            verify(!find("polkitConfirm").enabled, "an empty response cannot be submitted");
            verify(!find("polkitFeedback").visible);
            for (const name of ["polkitCancel", "polkitConfirm", "polkitResponse"]) {
                verify(find(name).height >= 48, name + " is a 48 px touch target");
            }
        }

        function test_blank_message_and_other_prompts_still_explain() {
            flow = createTemporaryObject(flowComponent, root, {message: ""});
            prompt.flow = flow;
            flow.request("PIN: ", true);
            compare(find("polkitMessage").text, "이 작업에는 관리자 권한이 필요합니다.");
            compare(find("polkitResponse").label, "PIN");
            compare(find("polkitResponse").echoMode, TextInput.Normal);
        }

        function test_enter_forwards_the_response_and_clears_the_field() {
            open(false);
            typeText("fixture1");
            verify(find("polkitConfirm").enabled);
            keyClick(Qt.Key_Return);
            compare(flow.submitted, ["fixture1"]);
            compare(find("polkitResponse").text, "", "the response is not kept after submitting");
            verify(prompt.waiting);
            verify(!find("polkitConfirm").enabled, "no second submit while polkit checks");
            compare(find("polkitConfirm").text, "확인 중…");
        }

        function test_confirm_button_forwards_the_response() {
            open(false);
            typeText("fixture2");
            mouseClick(find("polkitConfirm"));
            compare(flow.submitted, ["fixture2"]);
            compare(find("polkitResponse").text, "");
        }

        function test_escape_cancels_and_clears() {
            open(false);
            typeText("partial");
            keyClick(Qt.Key_Escape);
            compare(flow.cancelCount, 1);
            compare(flow.submitted, []);
            compare(find("polkitResponse").text, "");
        }

        function test_cancel_button_cancels() {
            open(false);
            typeText("partial");
            mouseClick(find("polkitCancel"));
            compare(flow.cancelCount, 1);
            compare(find("polkitResponse").text, "");
        }

        function test_failure_shows_a_notice_and_allows_retry() {
            open(false);
            typeText("wrong");
            keyClick(Qt.Key_Enter);
            flow.supplementaryMessage = "Authentication failure";
            flow.supplementaryIsError = true;
            flow.fail();
            const feedback = find("polkitFeedback");
            verify(feedback.visible);
            compare(feedback.text, "암호가 맞지 않습니다. 다시 입력해 주세요.");
            compare(feedback.Accessible.role, Accessible.AlertMessage);
            compare(find("polkitResponse").text, "");
            verify(!prompt.waiting);
            tryVerify(() => find("polkitResponse").activeFocus, 2000, "focus returns to the field to retry");
            typeText("right");
            keyClick(Qt.Key_Return);
            compare(flow.submitted, ["wrong", "right"]);
            flow.succeed();
            compare(find("polkitResponse").text, "");
        }

        function test_feedback_settles_without_translating_the_password_control() {
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false}));
            open(false);
            const field = find("polkitResponse");
            flow.supplementaryMessage = "Authentication failure";
            flow.supplementaryIsError = true;
            flow.fail();
            const feedback = find("polkitFeedback");
            verify(feedback.visible);
            verify(feedback.mapToItem(feedback.parent, 0, 0).y < feedback.y);
            compare(field.mapToItem(field.parent, 0, 0).y, field.y);
            compare(feedback.opacity, 1);
            config.applyOptions(config.normalized({reducedMotion: true}));
            fuzzyCompare(feedback.mapToItem(feedback.parent, 0, 0).y, feedback.y, 0.01);
            compare(feedback.Accessible.role, Accessible.AlertMessage);
        }

        function test_supplementary_info_is_shown() {
            open(false);
            flow.supplementaryMessage = "지문을 읽혀도 됩니다.";
            flow.supplementaryIsError = false;
            compare(find("polkitFeedback").text, "지문을 읽혀도 됩니다.");
            verify(find("polkitFeedback").Accessible.role !== Accessible.AlertMessage);
        }

        function test_response_is_cleared_when_hidden_or_replaced() {
            open(false);
            typeText("leftover");
            prompt.shown = false;
            compare(find("polkitResponse").text, "", "hiding clears the field");
            prompt.shown = Qt.binding(() => prompt.flow !== null);
            open(false);
            typeText("leftover");
            const previous = flow;
            open(false);
            verify(flow !== previous);
            compare(find("polkitResponse").text, "", "a new request starts empty");
            typeText("leftover");
            flow.succeed();
            compare(find("polkitResponse").text, "", "completion clears the field");
        }

        function test_retired_request_cannot_receive_actions() {
            open(false);
            const field = find("polkitResponse");
            typeText("fixture");
            // Model cancellation before completion or removal of the flow.
            flow.isCancelled = true;
            verify(flow.isResponseRequired);
            compare(field.text, "");
            verify(!field.enabled);
            verify(!find("polkitConfirm").enabled);
            verify(!find("polkitSwitchIdentity").enabled);
            verify(!find("polkitCancel").enabled);
            field.text = "fixture";
            verify(!prompt.submit());
            verify(!prompt.chooseNextIdentity());
            prompt.cancel();
            compare(flow.submitted, []);
            compare(flow.selectedIdentity, userA);
            compare(flow.cancelCount, 0);
        }

        function test_hidden_request_cannot_receive_actions() {
            open(false);
            typeText("fixture");
            try {
                prompt.shown = false;
                const field = find("polkitResponse");
                compare(field.text, "");
                verify(!field.enabled);
                field.text = "fixture";
                verify(!prompt.submit());
                verify(!prompt.chooseNextIdentity());
                prompt.cancel();
                compare(flow.submitted, []);
                compare(flow.selectedIdentity, userA);
                compare(flow.cancelCount, 0);
            } finally {
                prompt.shown = Qt.binding(() => prompt.flow !== null);
            }
        }

        function test_prompt_changes_discard_partial_response() {
            open(false);
            const field = find("polkitResponse");
            for (const change of [
                () => flow.inputPrompt = "OTP:",
                () => flow.responseVisible = true,
                () => flow.selectedIdentity = userB,
                () => flow.isResponseRequired = false
            ]) {
                field.text = "fixture";
                change();
                compare(field.text, "");
                verify(!prompt.submit());
                compare(flow.submitted, []);
            }
            flow.request("PIN:", true);
            field.text = "1234";
            verify(prompt.submit());
            compare(flow.submitted, ["1234"]);
        }
        function test_revision_observer_cannot_submit_old_response_or_act_on_new_challenge() {
            open(false);
            const field = find("polkitResponse");
            field.text = "fixture";
            let attempted = false, submitted = false, switched = false;
            const observe = () => {
                if (attempted) return;
                attempted = true;
                submitted = prompt.submit();
                prompt.cancel();
                switched = prompt.chooseNextIdentity();
            };
            prompt.promptRevisionChanged.connect(observe);
            try {
                flow.inputPrompt = "OTP:";
                verify(attempted);
                verify(!submitted);
                verify(!switched);
                compare(flow.cancelCount, 0);
                compare(flow.selectedIdentity, userA);
                compare(flow.submitted, []);
                compare(field.text, "");
            } finally { prompt.promptRevisionChanged.disconnect(observe); }
            field.text = "fresh";
            verify(prompt.submit());
            compare(flow.submitted, ["fresh"]);
        }

        function test_failure_observer_sees_cleared_response() {
            open(false);
            const field = find("polkitResponse");
            field.text = "fixture";
            let attempted = false, submitted = false;
            const observe = () => {
                attempted = true;
                submitted = prompt.submit();
            };
            prompt.failuresChanged.connect(observe);
            try {
                flow.authenticationFailed();
                verify(attempted);
                verify(!submitted);
                compare(flow.submitted, []);
                compare(field.text, "");
            } finally { prompt.failuresChanged.disconnect(observe); }
            field.text = "fresh";
            verify(prompt.submit());
            compare(flow.submitted, ["fresh"]);
        }

        function test_reentrant_prompt_change_during_clear_does_not_send_old_response() {
            open(false);
            const field = find("polkitResponse");
            field.text = "fixture";
            const change = () => {
                if (field.text === "") {
                    flow.inputPrompt = "OTP:";
                    flow.responseVisible = true;
                }
            };
            field.textChanged.connect(change);
            try {
                verify(!prompt.submit());
                compare(flow.submitted, []);
                compare(field.text, "");
            } finally { field.textChanged.disconnect(change); }
            field.text = "1234";
            verify(prompt.submit());
            compare(flow.submitted, ["1234"]);
        }

        function test_reentrant_prompt_change_when_waiting_does_not_submit() {
            open(false);
            const field = find("polkitResponse");
            field.text = "fixture";
            const change = () => {
                if (prompt.waiting) flow.inputPrompt = "OTP:";
            };
            prompt.waitingChanged.connect(change);
            try {
                verify(!prompt.submit());
                compare(flow.submitted, []);
                compare(field.text, "");
                verify(!prompt.waiting);
            } finally { prompt.waitingChanged.disconnect(change); }
            field.text = "1234";
            verify(prompt.submit());
            compare(flow.submitted, ["1234"]);
        }

        function test_held_cancel_cannot_cancel_replacement_flow() {
            open(false);
            const previous=flow, button=find("polkitCancel");
            mousePress(button);
            verify(button.pressed);
            flow=createTemporaryObject(flowComponent,root);
            prompt.flow=flow;
            flow.request("Password: ",false);
            mouseRelease(button);
            compare(previous.cancelCount,0);
            compare(flow.cancelCount,0);
            mouseClick(button);
            compare(flow.cancelCount,1);
        }
        function test_held_account_choice_cannot_cycle_replacement_identity() {
            open(false);
            const button=find("polkitSwitchIdentity");
            mousePress(button);
            verify(button.pressed);
            flow.selectedIdentity=userB;
            flow.selectedIdentity=userA;
            mouseRelease(button);
            compare(flow.selectedIdentity,userA);
            mouseClick(button);
            compare(flow.selectedIdentity,userB);
        }
        function test_cancel_rechecks_request_after_waiting_signal() {
            open(false);
            const previous=flow;
            const replacement=createTemporaryObject(flowComponent,root);
            prompt.waiting=true;
            const change=()=>{if(!prompt.waiting) prompt.flow=replacement;};
            prompt.waitingChanged.connect(change);
            try {
                prompt.cancel();
                compare(previous.cancelCount,0);
                compare(replacement.cancelCount,0);
            } finally { prompt.waitingChanged.disconnect(change); }
        }

        function test_other_identity_can_be_chosen() {
            open(false);
            typeText("partial");
            mouseClick(find("polkitSwitchIdentity"));
            compare(flow.selectedIdentity, userB);
            compare(find("polkitIdentity").text, "root");
            compare(find("polkitResponse").text, "");
        }

        function test_portrait_stacks_and_landscape_shares_a_row() {
            open(false);
            const confirm = find("polkitConfirm");
            const cancel = find("polkitCancel");
            tryVerify(() => Math.abs(confirm.mapToItem(root, 0, 0).y - cancel.mapToItem(root, 0, 0).y) < 1);
            root.width = 360;
            root.height = 720;
            tryVerify(() => confirm.mapToItem(root, 0, 0).y + confirm.height <= cancel.mapToItem(root, 0, 0).y + 1,
                      2000, "the main action comes first in one column");
            root.width = 780;
            root.height = 300;
            const panel = find("polkitPanel");
            tryVerify(() => panel.height <= root.height - 32 + 0.5, 2000, "a short landscape screen keeps the dialog on screen");
        }

        function test_the_on_screen_keyboard_types_and_submits_the_response() {
            open(false);
            const toggle = find("polkitKeyboardToggle");
            const panel = find("polkitPanel");
            const field = find("polkitResponse");
            compare(toggle.text, "화면 자판");
            verify(toggle.enabled && toggle.height >= 48);
            verify(!prompt.keyboardOpen, "closed until it is asked for");
            compare(find("polkitKeyboard").item, null);
            compare(panel.y, Math.round((root.height - panel.height) / 2));

            const keyboard = openKeyboard();
            compare(toggle.text, "자판 닫기");
            verify(field.activeFocus, "the keyboard focus stays in the field");
            compare(keyboard.y + keyboard.height, root.height);
            tryVerify(() => panel.y === Math.round((root.height - prompt.keyboardInset - panel.height) / 2), 2000,
                      "the dialog is centred above the keys");
            verify(panel.y >= 0 && panel.y + panel.height <= keyboard.y, "nothing of the dialog is under the keys");

            tapKey("p");
            tapKey("w");
            tapKey("shift");
            tapKey("D");
            compare(field.text, "pwD");
            verify(find("touchKey-d"), "Shift holds for one letter");
            tapKey("delete");
            compare(field.text, "pw");
            compare(field.echoMode, TextInput.Password);
            verify(field.activeFocus);
            verify(find("polkitConfirm").enabled);
            tapKey("accept");
            compare(flow.submitted, ["pw"]);
            compare(field.text, "", "the response is not kept after submitting");
            verify(prompt.waiting);
            verify(prompt.keyboardOpen, "the keyboard stays for another try");

            // While polkit checks, no key can be pressed.
            verify(!toggle.enabled);
            verify(!find("touchKey-x").enabled);

            flow.fail();
            tryVerify(() => field.enabled, 2000, "the field can be typed into again");
            compare(focusOwner(), "polkitResponse", "focus returns to the field to retry");
            verify(prompt.keyboardOpen);
            compare(field.text, "");
            tapKey("x");
            compare(field.text, "x");

            // The keyboard's own "닫기" key puts it away and keeps what was typed.
            tapKey("hide");
            tryVerify(() => !prompt.keyboardOpen && keyboard.item === null && keyboard.height === 0, 2000);
            compare(toggle.text, "화면 자판");
            compare(field.text, "x");
            tryVerify(() => panel.y === Math.round((root.height - panel.height) / 2), 2000, "the dialog is centred again");
            typeText("y");
            keyClick(Qt.Key_Return);
            compare(flow.submitted, ["pw", "xy"]);
        }

        function test_focus_returns_to_the_field_whatever_held_it_before() {
            // An earlier request ended on the Cancel button, which kept the keyboard focus.
            open(false);
            mouseClick(find("polkitCancel"));
            compare(flow.cancelCount, 1);

            open(false);
            compare(focusOwner(), "polkitResponse");
            typeText("wrong");
            keyClick(Qt.Key_Return);
            verify(prompt.waiting);
            flow.fail();
            tryVerify(() => find("polkitResponse").enabled, 2000, "the field can be typed into again");
            compare(focusOwner(), "polkitResponse", "focus returns to the field to retry");
            typeText("right");
            keyClick(Qt.Key_Return);
            compare(flow.submitted, ["wrong", "right"]);

            // And the same after a try sent with the Confirm button.
            flow.fail();
            tryVerify(() => find("polkitResponse").enabled, 2000);
            typeText("again");
            mouseClick(find("polkitConfirm"));
            compare(flow.submitted, ["wrong", "right", "again"]);
            flow.fail();
            tryVerify(() => find("polkitResponse").enabled, 2000);
            compare(focusOwner(), "polkitResponse", "focus returns to the field after the button was used");
        }

        function test_a_stray_tap_leaves_the_keyboard_focus_in_the_field() {
            open(false);
            typeText("a");
            // Beside the card: the veil takes the tap and nothing happens.
            mouseClick(prompt, 12, 12);
            compare(flow.cancelCount, 0);
            compare(focusOwner(), "polkitResponse", "a tap beside the card took the keyboard focus");
            typeText("b");
            compare(find("polkitResponse").text, "ab");
        }

        function test_a_tap_on_the_keys_while_polkit_checks_changes_nothing() {
            open(false);
            openKeyboard();
            const field = find("polkitResponse");
            tapKey("p");
            tapKey("accept");
            compare(flow.submitted, ["p"]);
            verify(prompt.waiting);
            const before = focusOwner();
            mouseClick(find("touchKey-x"));
            compare(field.text, "");
            compare(flow.submitted, ["p"]);
            compare(focusOwner(), before, "a tap on an unavailable key moved the keyboard focus");
            flow.fail();
            tryVerify(() => field.enabled, 2000, "the field can be typed into again");
            compare(focusOwner(), "polkitResponse", "focus returns to the field to retry");
            tapKey("x");
            compare(field.text, "x");
        }

        function test_an_empty_response_is_not_submitted_from_the_on_screen_keyboard() {
            open(false);
            openKeyboard();
            tapKey("accept");
            compare(flow.submitted, []);
            verify(!prompt.waiting);
            tapKey("a");
            tapKey("delete");
            tapKey("accept");
            compare(flow.submitted, []);
        }

        function test_the_on_screen_keyboard_closes_with_the_request() {
            open(false);
            const keyboard = openKeyboard();
            tapKey("s");
            compare(find("polkitResponse").text, "s");
            flow.succeed();
            tryVerify(() => !prompt.keyboardOpen && keyboard.item === null && keyboard.height === 0, 2000,
                      "no key is left once the request is over");
            compare(find("polkitResponse").text, "");

            // The next request starts as the first one did.
            open(false);
            verify(!prompt.keyboardOpen);
            compare(find("polkitKeyboardToggle").text, "화면 자판");
            compare(keyboard.item, null);

            // Cancelling puts it away as well.
            openKeyboard();
            mouseClick(find("polkitCancel"));
            compare(flow.cancelCount, 1);
            tryVerify(() => !prompt.keyboardOpen && keyboard.item === null, 2000);
        }

        function test_the_keyboard_button_is_reached_with_tab() {
            open(false);
            const toggle = find("polkitKeyboardToggle");
            keyClick(Qt.Key_Tab);
            verify(toggle.activeFocus, "Tab goes from the field to the keyboard button");
            keyClick(Qt.Key_Space);
            tryVerify(() => prompt.keyboardOpen, 2000);
            tryVerify(() => find("polkitResponse").activeFocus, 2000, "opening hands the keyboard focus back to the field");
            typeText("k");
            compare(find("polkitResponse").text, "k");
        }

        function test_a_small_screen_keeps_the_field_above_the_keys() {
            open(false);
            root.width = 360;
            root.height = 640;
            const panel = find("polkitPanel");
            const field = find("polkitResponse");
            const keyboard = find("polkitKeyboard");
            // The button itself may have scrolled out of reach of a pointer here.
            prompt.toggleKeyboard();
            tryVerify(() => keyboard.item !== null && keyboard.height > 100, 2000, "the keyboard opened");
            verify(keyboard.height <= root.height - 200, "the keys leave room for the dialog");
            tryVerify(() => panel.y >= 0 && panel.y + panel.height <= keyboard.y, 2000, "the dialog stays above the keys");
            tryVerify(() => {
                const top = field.mapToItem(root, 0, 0).y;
                return top >= panel.y && top + field.height <= panel.y + panel.height;
            }, 2000, "the field being typed into is in view");
            tapKey("a");
            compare(field.text, "a");

            // Shorter still: the keys give way and scroll, the field stays in view.
            root.width = 780;
            root.height = 320;
            tryVerify(() => keyboard.height > 0 && keyboard.height <= root.height - 200, 2000);
            tryVerify(() => panel.y >= 0 && panel.y + panel.height <= keyboard.y, 2000);
            tryVerify(() => {
                const top = field.mapToItem(root, 0, 0).y;
                return top >= panel.y - 1 && top + field.height <= panel.y + panel.height + 1;
            }, 2000, "the field is scrolled into view");
            compare(field.text, "a");
        }

        function test_no_agent_outside_the_standalone_session() {
            const gate = createTemporaryObject(gateComponent, root, {hostComponent: hostDouble, standaloneMode: false});
            compare(gate.host, null, "Plasma keeps its own agent");
            gate.standaloneMode = true;
            verify(gate.host !== null);
            compare(gate.host.theme, config);
            gate.outputName = "DP-2";
            compare(gate.host.outputName, "DP-2");
            gate.standaloneMode = false;
            compare(gate.host, null);
        }

        function test_missing_polkit_module_only_warns() {
            ignoreWarning(/Marshmallow: polkit authentication agent unavailable/);
            const gate = createTemporaryObject(gateComponent, root,
                {source: Qt.resolvedUrl("missing-polkit-host.qml"), standaloneMode: true});
            compare(gate.host, null);
            verify(gate.unavailableReason !== "");
        }
    }
}
