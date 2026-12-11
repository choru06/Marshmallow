// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 320; height: 240
    EverydayTheme { id: fixtureTheme }
    Component {
        id: specimen
        Item {
            id: outer
            width: 260; height: 180
            property alias probe: pull
            property alias innerCount: innerLock.count
            property alias outerCount: outerLock.count
            property bool replaceOnAcquire: false
            property bool replaceOnHolding: false
            property bool replaceOnRelease: false
            property bool replaceOnViews: false
            Shell.ScrollContactLock {
                id: outerLock
                presentationActive: true
                dragging: false
            }
            function acquireScrollLock(immediate) { return outerLock.acquire(immediate); }
            function releaseScrollLock(token) { outerLock.release(token); }
            Item {
                id: inner
                anchors.fill: parent
                Shell.ScrollContactLock {
                    id: innerLock
                    presentationActive: true
                    dragging: false
                }
                function acquireScrollLock(immediate) {
                    const token = innerLock.acquire(immediate);
                    if (outer.replaceOnAcquire) {
                        outer.replaceOnAcquire = false;
                        pull.unhold();
                        pull.hold();
                    }
                    return token;
                }
                function releaseScrollLock(token) { innerLock.release(token); }
                Item {
                    id: target
                    width: 100; height: 60
                    Shell.PointerPull {
                        id: pull
                        control: target
                        theme: fixtureTheme
                        pressed: false
                        follows: false
                        onLockedViewsChanged: {
                            if (outer.replaceOnViews && lockedViews.length === 1) {
                                outer.replaceOnViews = false;
                                unhold();
                                hold();
                            }
                        }
                        onHoldingChanged: {
                            if (holding && outer.replaceOnHolding) {
                                outer.replaceOnHolding = false;
                                unhold();
                                hold();
                            } else if (!holding && outer.replaceOnRelease) {
                                outer.replaceOnRelease = false;
                                hold();
                            }
                        }
                    }
                }
            }
        }
    }
    TestCase {
        name: "PointerLeaseOwner"
        when: windowShown
        function check(fixture,count) {
            compare(fixture.innerCount,count);
            compare(fixture.outerCount,count);
            compare(fixture.probe.holding,count>0);
            compare(fixture.probe.lockedViews.length,count*2);
        }
        function test_reentrant_hold_replacement_data() {
            return [{tag:"acquire",flag:"replaceOnAcquire"},
                {tag:"holding",flag:"replaceOnHolding"},{tag:"release",flag:"replaceOnRelease"},
                {tag:"views",flag:"replaceOnViews"}];
        }
        function test_reentrant_hold_replacement(data) {
            const fixture = createTemporaryObject(specimen,root);
            verify(fixture !== null);
            if (data.flag === "replaceOnRelease") {
                fixture.probe.hold();
                check(fixture,1);
                fixture[data.flag] = true;
                fixture.probe.unhold();
            } else {
                fixture[data.flag] = true;
                fixture.probe.hold();
            }
            check(fixture,1);
            fixture.probe.unhold();
            check(fixture,0);
        }
    }
}
