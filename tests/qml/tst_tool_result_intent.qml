// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 320
    EverydayTheme { id: theme }
    Shell.ToolResult {
        id: result
        width: 400
        theme: theme
        valid: true
        value: "12.5 cm"
        detail: "길이"
        copyValue: "12.5"
    }
    SignalSpy { id: copies; target: result; signalName: "copyRequested" }
    TestCase {
        name: "ToolResultIntent"
        when: windowShown
        function init() {
            result.visible = true;
            result.enabled = true;
            result.valid = true;
            result.value = "12.5 cm";
            result.detail = "길이";
            result.copyValue = "12.5";
            result.copyLabel = "계산 결과 복사";
            result.cancelCopy();
            result.copyNeedsRetry = false;
            copies.clear();
        }
        function button() { return findChild(result, "copyResult"); }
        function test_replaced_result_requires_a_new_click() {
            const b = button();
            verify(b && b.width >= 48 && b.height >= 48);
            mousePress(b);
            verify(result.copyHeld);
            result.copyValue = "99";
            result.value = "99 cm";
            // Returning to the previous number must not restore old intent.
            result.copyValue = "12.5";
            result.value = "12.5 cm";
            mouseRelease(b);
            compare(copies.count, 0);
            compare(b.text, "다시 복사");
            verify(b.Accessible.name.includes("다시 복사"));
            mouseClick(b);
            compare(copies.count, 1);
            compare(copies.signalArguments[0][0], "12.5");
            compare(b.text, "복사");
        }
        function test_meaning_change_without_payload_change_is_not_copied() {
            const b = button();
            mousePress(b);
            result.detail = "변경된 단위";
            mouseRelease(b);
            compare(copies.count, 0);
            verify(result.copyNeedsRetry);
            b.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(copies.count, 1);
            compare(copies.signalArguments[0][0], "12.5");
        }
        function test_opening_contact_cannot_copy_a_new_result() {
            const b=button();
            result.copyNeedsRetry=true;
            let changed=false;
            const replace=()=>{
                if(changed || result.copyNeedsRetry)return;
                changed=true;
                result.copyValue="99";
                result.value="99 cm";
                result.copyValue="12.5";
                result.value="12.5 cm";
            };
            result.copyNeedsRetryChanged.connect(replace);
            try {
                mousePress(b);
                mouseRelease(b);
            } finally { result.copyNeedsRetryChanged.disconnect(replace); }
            verify(changed);
            compare(copies.count,0);
            verify(result.copyNeedsRetry);
            mouseClick(b);
            compare(copies.count,1);
            compare(copies.signalArguments[0][0],"12.5");
        }
        function test_direct_activation_and_hidden_cancellation() {
            const b = button();
            b.click();
            compare(copies.count, 1);
            mousePress(b);
            result.visible = false;
            mouseRelease(b);
            result.visible = true;
            compare(copies.count, 1);
            b.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(copies.count, 2);
        }
    }
}
