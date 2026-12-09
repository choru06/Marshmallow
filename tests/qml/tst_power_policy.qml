// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 640
    Shell.Config { id: config }
    QtObject {
        id: policyStub
        property bool available: true
        property bool busy: false
        property bool watching: false
        property bool inhibited: false
        property bool canProbe: true
        property string message: ""
        function refresh() {}
    }
    Component {
        id: lockCard
        Shell.AutoLockCard { width:320; theme:config; policy:policyStub }
    }
    Component {
        id: powerCard
        Shell.PowerPolicyCard { width:320; theme:config; policy:policyStub }
    }
    Component {
        id: fixture
        Item {
            property alias policy: policy
            property alias monitor: monitor
            property alias devices: devices
            QtObject {
                id: monitor
                property bool ready: true
                property int observedEpoch: 1
                property bool control: true
                property bool actionBusy: false
                property var sessionLifecycle: ({active:true,preparingForSleep:false,lockedHint:false})
                property var deviceFields: ({battery:{present:true,plugged:true,percent:80},
                    powerProfiles:["balanced","power-saver"],powerProfile:"balanced"})
                property var requests: []
                signal deviceActionFinished(var owner,string verb,var result)
                function canRadio(verb) { return control && verb === "power-profile"; }
                function sendRadio(verb,setting,owner) {
                    if (actionBusy || !canRadio(verb)) return false;
                    requests = requests.concat([{verb:verb,setting:setting,owner:owner}]);
                    actionBusy = true;
                    return true;
                }
                function power(plugged, profile) {
                    deviceFields = {battery:{present:true,plugged:plugged,percent:80},
                        powerProfiles:["balanced","power-saver"],powerProfile:profile};
                }
                function finish(ok,profile) {
                    power(deviceFields.battery.plugged,profile);
                    actionBusy = false;
                    deviceActionFinished(requests[requests.length-1].owner,"power-profile",{ok:ok,value:{powerProfile:profile}});
                }
            }
            QtObject {
                id: devices
                property bool mutationBusy: false
                property int token: 0
                property var completions: []
                property var duringAcquire: null
                function beginMutation(owner) {
                    if (mutationBusy) return 0;
                    mutationBusy = true;
                    if (duringAcquire) duringAcquire();
                    return ++token;
                }
                function finishMutation(lease,result) {
                    if (lease !== token) return;
                    completions = completions.concat([result]);
                    mutationBusy = false;
                }
            }
            Shell.PowerPolicyState {
                id: policy
                enabled: true
                monitor: monitor
                deviceState: devices
            }
        }
    }
    TestCase {
        name: "PowerPolicy"
        when: windowShown
        function test_card_draft_and_held_intent_are_not_retargeted() {
            config.pendingOptions=null;
            config.queuedOptions=null;
            config.settingsWritable=true;
            config.applyOptions(config.normalized({autoLockMinutes:0,autoPowerMode:false,animationsEnabled:false}));
            const store=findChild(config,"settingsStore");
            const lock=createTemporaryObject(lockCard,root);
            verify(lock!==null);
            lock.selectedMinutes=5;
            const apply=findChild(lock,"autoLockApply");
            tryVerify(()=>apply.enabled);
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(apply.pressed);
            lock.selectedMinutes=10;
            lock.selectedMinutes=5;
            keyRelease(Qt.Key_Space);
            verify(!config.optionsSaving && config.autoLockMinutes===0);
            keyClick(Qt.Key_Return);
            verify(lock.submitted && config.optionsSaving);
            verify(apply.enabled && !lock.canApply);
            verify(!lock.apply());
            store.finishSave();
            tryVerify(()=>!lock.submitted && config.autoLockMinutes===5);
            verify(lock.saveMessage.includes("저장했습니다"));
            lock.selectedMinutes=10;
            verify(findChild(lock,"autoLockDraft").visible);
            lock.visible=false;
            verify(!lock.apply());
            compare(lock.selectedMinutes,5);
            compare(lock.saveMessage,"");
            lock.visible=true;
            verify(!findChild(lock,"autoLockDraft").visible);
            const power=createTemporaryObject(powerCard,root);
            const toggle=findChild(power,"autoPowerModeToggle");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(toggle.pressed);
            verify(config.setOption("autoPowerMode",true));
            store.finishSave();
            tryCompare(config,"autoPowerMode",true);
            keyRelease(Qt.Key_Space);
            verify(!config.optionsSaving && config.autoPowerMode);
            verify(power.toggle());
            verify(power.submitted && config.optionsSaving);
            store.failSave();
            tryVerify(()=>!power.submitted);
            verify(power.saveMessage.includes("저장하지 못했습니다"));
            verify(config.autoPowerMode);
            power.visible=false;
            verify(!power.toggle());
        }
        function test_power_edge_reversal_during_lease_acquisition() {
            const f = createTemporaryObject(fixture,root);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            d.duringAcquire = () => {
                m.power(true,"balanced");
                m.power(false,"balanced");
            };
            m.power(false,"balanced");
            tryCompare(d,"token",1);
            tryCompare(d,"mutationBusy",false);
            compare(m.requests.length,0);
            compare(d.completions.length,1);
            compare(d.completions[0],null);
            compare(p.busy,false);
            wait(0);
            compare(m.requests.length,0);
        }
        function test_transition_and_confirmation() {
            const f = createTemporaryObject(fixture,root);
            verify(f !== null);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            compare(m.requests.length,0);
            m.power(false,"balanced");
            tryCompare(m,"actionBusy",true);
            compare(m.requests.length,1);
            compare(m.requests[0].setting,"power-saver");
            verify(d.mutationBusy);
            m.deviceActionFinished(null,"power-profile",{ok:true,value:{powerProfile:"power-saver"}});
            verify(p.busy);
            m.finish(true,"balanced");
            tryCompare(p,"busy",false);
            compare(d.completions.length,1);
            verify(!d.completions[0].ok,"an unconfirmed value is not success");
            m.power(false,"power-saver");
            wait(0);
            compare(m.requests.length,1,"no retry or manual override");
            m.power(true,"power-saver");
            tryCompare(m,"actionBusy",true);
            compare(m.requests[1].setting,"balanced");
            m.finish(true,"balanced");
            tryCompare(p,"busy",false);
            compare(d.completions.length,2);
            verify(d.completions[1].ok);
        }
        function test_replacement_device_owns_a_different_lease() {
            const f = createTemporaryObject(fixture,root);
            const other = createTemporaryObject(fixture,root);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            m.power(false,"balanced");
            tryVerify(() => p.busy);
            const oldOwner = m.requests[0].owner;
            compare(other.devices.beginMutation(other),1);
            p.deviceState = other.devices;
            tryVerify(() => !p.busy);
            compare(d.completions.length,1);
            compare(d.completions[0],null);
            verify(!d.mutationBusy);
            m.finish(true,"power-saver");
            verify(other.devices.mutationBusy);
            compare(other.devices.completions.length,0);
            other.devices.finishMutation(1,null);
            // Allow the new instance to establish a baseline before the next edge.
            tryVerify(() => p.baseline !== null && !p.baseline.plugged);
            m.power(true,"power-saver");
            tryVerify(() => p.busy);
            m.deviceActionFinished(oldOwner,"power-profile",{ok:true,value:{powerProfile:"balanced"}});
            verify(p.busy);
            m.finish(true,"balanced");
            tryVerify(() => !p.busy);
            compare(other.devices.completions.length,2);
            verify(other.devices.completions[1].ok);
        }
        function test_epoch_change_discards_the_old_completion() {
            const f = createTemporaryObject(fixture,root);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            m.power(false,"balanced");
            tryVerify(() => p.busy);
            m.observedEpoch++;
            tryVerify(() => !p.busy);
            compare(d.completions.length,1);
            compare(d.completions[0],null);
            m.finish(true,"power-saver");
            wait(0);
            compare(d.completions.length,1);
            compare(m.requests.length,1);
        }
        function test_no_replay_after_loss_or_busy_transition() {
            const f = createTemporaryObject(fixture,root);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            d.mutationBusy = true;
            m.power(false,"balanced");
            tryVerify(() => p.baseline !== null && p.baseline.plugged === false);
            d.mutationBusy = false;
            wait(0);
            compare(m.requests.length,0);
            m.ready = false;
            tryCompare(p,"baseline",null);
            m.power(true,"power-saver");
            m.observedEpoch = 2;
            m.ready = true;
            tryVerify(() => p.baseline !== null && p.baseline.epoch === 2);
            compare(m.requests.length,0);
            p.enabled = false;
            tryCompare(p,"baseline",null);
            m.power(false,"balanced");
            p.enabled = true;
            tryVerify(() => p.baseline !== null && !p.baseline.plugged);
            compare(m.requests.length,0);
        }
        function test_transient_epoch_loss_retires_before_a_same_turn_reply() {
            const f = createTemporaryObject(fixture, root);
            const p = f.policy, m = f.monitor, d = f.devices;
            tryVerify(() => p.baseline !== null);
            m.power(false, "balanced");
            tryVerify(() => p.busy);
            m.observedEpoch++;
            m.observedEpoch--;
            m.finish(true, "power-saver");
            tryVerify(() => !p.busy);
            compare(d.completions.length, 1);
            compare(d.completions[0], null);
            compare(m.requests.length, 1);
        }
    }
}
