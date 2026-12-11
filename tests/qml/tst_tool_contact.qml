// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 400
    height: 420
    EverydayTheme { id: theme }
    Shell.ToolPage {
        id: page
        width: 380
        height: 300
        Item { implicitHeight: 100; implicitWidth: 320 }
        Shell.TouchButton {
            id: button
            width: 320
            theme: theme
            text: "복사"
        }
        Item { implicitHeight: 650; implicitWidth: 320 }
        Shell.ToolField {
            id: lower
            width: 320
            theme: theme
            label: "값"
        }
    }
    Shell.ScrollContactLock {
        id: reentryLock
        presentationActive: true
        dragging: false
        property bool replaceOnAcquire: false
        property bool replaceOnBegin: false
        property bool replaceOnRelease: false
        property var replacement: 0
        onCountChanged: {
            if (replaceOnAcquire && count===1) {
                replaceOnAcquire=false;
                reset();
                replacement=acquire(false);
            } else if (replaceOnRelease && count===0) {
                replaceOnRelease=false;
                replacement=acquire(true);
            }
        }
        onLockedChanged: if (replaceOnBegin && locked) {
            replaceOnBegin=false;
            reset();
            replacement=acquire(true);
        }
    }
    SignalSpy { id: lockStarts; target: reentryLock; signalName: "lockStarted" }
    SignalSpy { id: clicks; target: button; signalName: "clicked" }
    TestCase {
        name: "ToolContact"
        when: windowShown
        function init() {
            button.enabled = true;
            button.visible = true;
            root.forceActiveFocus();
            page.scroller.cancelFlick();
            page.scroller.contentY = page.scroller.originY;
            clicks.clear();
            wait(20);
        }
        function test_reentrant_lock_publication_preserves_new_contact() {
            reentryLock.reset();
            lockStarts.clear();
            reentryLock.replaceOnAcquire=true;
            compare(reentryLock.acquire(true),0);
            verify(reentryLock.replacement>0);
            compare(reentryLock.count,1);
            verify(!reentryLock.locked);
            compare(lockStarts.count,0);
            reentryLock.release(reentryLock.replacement);
            reentryLock.replaceOnBegin=true;
            compare(reentryLock.acquire(true),0);
            compare(reentryLock.count,1);
            verify(reentryLock.locked);
            compare(lockStarts.count,1);
            reentryLock.release(reentryLock.replacement);
            compare(reentryLock.count,0);
        }
        function test_release_observer_keeps_new_episode() {
            reentryLock.reset();
            lockStarts.clear();
            const first = reentryLock.acquire(true);
            verify(first > 0);
            reentryLock.replaceOnRelease = true;
            reentryLock.release(first);
            verify(reentryLock.replacement > first);
            compare(reentryLock.count,1);
            verify(reentryLock.locked);
            compare(lockStarts.count,2);
            reentryLock.release(first);
            compare(reentryLock.count,1);
            reentryLock.release(reentryLock.replacement);
            compare(reentryLock.count,0);
            verify(!reentryLock.locked);
        }
        function test_real_press_uses_existing_pointer_pull_lock() {
            mousePress(button, 20, 20);
            tryCompare(page, "interactionLocks", 1);
            verify(page.scroller.interactive);
            tryCompare(page.scroller, "interactive", false);
            const before = page.scroller.contentY;
            page.revealAfterLayout();
            verify(page.revealPending);
            compare(page.scroller.contentY, before);
            mouseRelease(button, 20, 20);
            tryCompare(page, "interactionLocks", 0);
            compare(page.scroller.interactive, true);
            compare(clicks.count, 1);
        }
        function test_hidden_or_disabled_control_releases_lock() {
            mousePress(button, 20, 20);
            tryCompare(page.scroller, "interactive", false);
            button.enabled = false;
            tryCompare(page, "interactionLocks", 0);
            compare(page.scroller.interactive, true);
            mouseRelease(root, 20, 20);
            compare(clicks.count, 0);
        }
        function test_quick_touch_drag_keeps_scrolling() {
            const touch = touchEvent(root);
            const p = button.mapToItem(root, 24, 24);
            touch.press(0, root, p.x, p.y).commit();
            for (let i=1;i<=5;i++) {
                touch.move(0, root, p.x, p.y - 20*i).commit();
                wait(10);
            }
            touch.release(0, root, p.x, p.y - 100).commit();
            tryVerify(() => page.scroller.contentY > page.scroller.originY);
            tryCompare(page, "interactionLocks", 0);
            verify(page.scroller.interactive);
            compare(clicks.count, 0);
        }
        function test_hidden_page_drops_old_lease_and_new_contact_stays_locked() {
            const stale=page.acquireScrollLock(true);
            verify(stale>0);
            page.visible=false;
            tryCompare(page,"interactionLocks",0);
            page.visible=true;
            tryVerify(()=>page.presentationActive);
            const fresh=page.acquireScrollLock(true);
            verify(fresh>stale);
            page.releaseScrollLock(stale);
            compare(page.interactionLocks,1);
            verify(!page.scroller.interactive);
            page.releaseScrollLock(fresh);
            verify(page.scroller.interactive);
        }
        function test_focus_reveal_is_deferred_until_final_release() {
            const before = page.scroller.contentY;
            const a = page.acquireScrollLock(true);
            const b = page.acquireScrollLock(true);
            lower.forceActiveFocus(Qt.TabFocusReason);
            verify(page.revealPending);
            compare(page.scroller.contentY, before);
            page.releaseScrollLock(a);
            page.releaseScrollLock(a);
            compare(page.scroller.contentY, before);
            page.releaseScrollLock(b);
            tryVerify(() => page.scroller.contentY > before);
        }
    }
}
