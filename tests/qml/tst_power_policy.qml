// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 640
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
                    deviceActionFinished(policy,"power-profile",{ok:ok,value:{powerProfile:profile}});
                }
            }
            QtObject {
                id: devices
                property bool mutationBusy: false
                property int token: 0
                property var completions: []
                function beginMutation(owner) {
                    if (mutationBusy) return 0;
                    mutationBusy = true;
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
    }
}
