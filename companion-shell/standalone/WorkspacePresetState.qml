// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQml
import "WorkspacePresetLogic.js" as Logic

QtObject {
    id: state
    required property var backend
    property var slots: [null,null,null]
    property int selectedSlot: 0
    readonly property var preset: slots[selectedSlot]
    readonly property var slotChoices: slots.map((entry,index)=>({id:index,label:Logic.slotLabel(entry,index)}))
    readonly property string presetName: Logic.slotName(preset)
    readonly property bool canRename: !busy && !backend.actionBusy && preset!==null
        && Logic.plan(preset,backend.snapshot)!==null
    function validName(name) { return Logic.normalizedName(name)!==null; }
    function rename(index,expected,name) {
        if (publicationBusy() || !canRename || index!==selectedSlot || expected!==preset || !validName(name)) return false;
        slots=Logic.renameSlot(slots,index,expected,name);
        message=presetName ? "배치 이름을 바꿨어요." : "기본 배치 이름을 사용해요.";
        return true;
    }
    readonly property var summary: Logic.slotSummary(preset,backend.snapshot)
    readonly property bool canForget: !busy && preset!==null
    property bool busy: false
    property var remaining: []
    property var pendingEntry: null
    property var pendingOwner: null
    property int restoreGeneration: 0
    // No property notifications while reserving a dispatch. A signal from
    // queue/owner publication may stop the transaction synchronously.
    readonly property var dispatchGate: ({advancing:false, finishing:false, candidate:null, starting:null, observing:false})
    property bool acknowledged: false
    property int confirmed: 0
    property int total: 0
    property string message: ""
    readonly property bool supported: Logic.supported(backend.snapshot)
    readonly property var captureCandidate: Logic.capture(backend.snapshot)
    readonly property bool canSave: !busy && !backend.actionBusy && captureCandidate!==null
    readonly property bool canRestore: !busy && !backend.actionBusy && preset!==null && Logic.plan(preset,backend.snapshot)!==null
    readonly property int savedCount: summary.saved
    function publicationBusy() {
        return !!dispatchGate.starting || dispatchGate.advancing || dispatchGate.finishing || dispatchGate.observing;
    }
    function selectSlot(index) {
        if (publicationBusy() || busy || !Logic.validSlot(index)) return false;
        if (selectedSlot!==index) {
            selectedSlot=index;
            message="";
        }
        return true;
    }
    function forget() {
        if (publicationBusy() || !canForget) return false;
        slots=Logic.replaceSlot(slots,selectedSlot,null);
        message="선택한 배치의 기억을 지웠어요.";
        return true;
    }
    function save() {
        if (publicationBusy() || !canSave) return false;
        const candidate=Logic.capture(backend.snapshot);
        if (!candidate) return false;
        candidate.name=Logic.slotName(preset);
        slots=Logic.replaceSlot(slots,selectedSlot,candidate);
        message="창 " + savedCount + "개의 작업 공간을 기억했어요.";
        return true;
    }
    function startCurrent(intent) {
        return !intent.retired && backend===intent.backend && preset===intent.preset
            && selectedSlot===intent.slot && backend.snapshot
            && backend.snapshot.sessionEpoch===intent.epoch
            && Logic.observeRestoreQueue(intent.entries,backend.snapshot)===intent.entries;
    }
    function restore() {
        if (!canRestore || publicationBusy()) return false;
        const changes=Logic.restoreQueue(preset,backend.snapshot);
        if (!changes) return false;
        const intent={backend:backend,preset:preset,slot:selectedSlot,epoch:preset.sessionEpoch,
            entries:changes,retired:false};
        dispatchGate.starting=intent;
        let launch=false;
        try {
            if (!changes.length) {
                message="이미 기억한 작업 공간에 있어요.";
                return true;
            }
            restoreGeneration++;
            if (startCurrent(intent)) remaining=changes.slice();
            if (startCurrent(intent)) confirmed=0;
            if (startCurrent(intent)) total=changes.length;
            if (startCurrent(intent)) busy=true;
            if (startCurrent(intent)) message="작업 공간 복원 중 · 0/" + total;
            launch=startCurrent(intent) && busy;
            if (!launch) finish("창 배치 또는 요청이 바뀌어 복원을 중단했어요. 현재 배치를 확인하세요.");
        } finally { dispatchGate.starting=null; }
        if (launch) advance();
        return true;
    }
    function finish(text) {
        if (dispatchGate.finishing) return;
        dispatchGate.finishing=true;
        try {
            if (dispatchGate.candidate) dispatchGate.candidate.retired=true;
            if (dispatchGate.starting) dispatchGate.starting.retired=true;
            observationDeadline.stop();
            pendingEntry=null;
            pendingOwner=null;
            acknowledged=false;
            remaining=[];
            message=text;
            // Publish idle last; do not allow a new restore to be erased
            // by the previous transaction's cleanup.
            busy=false;
        } finally { dispatchGate.finishing=false; }
    }
    function stop() {
        if (dispatchGate.starting) dispatchGate.starting.retired=true;
        if (busy) finish("복원을 중단했어요. 전달된 이동은 적용될 수 있어요.");
    }
    function invalidate() {
        slots=Logic.replaceSlot(slots,selectedSlot,null);
        if (busy) finish("창 또는 작업 공간이 바뀌어 복원을 중단했어요. 다시 기억하세요.");
        else message="창 또는 작업 공간이 바뀌었어요. 다시 기억하세요.";
    }
    function checkSnapshot() {
        const starting=dispatchGate.starting;
        if (starting && !startCurrent(starting)) starting.retired=true;
        const candidate=dispatchGate.candidate;
        if (candidate && !candidate.retired) {
            const observed=backend===candidate.backend
                && backend.snapshot && backend.snapshot.sessionEpoch===candidate.epoch
                ? Logic.observeRestoreEntry(candidate.entry,backend.snapshot) : null;
            if (!observed || observed.arrived===true) candidate.retired=true;
        }
        if (dispatchGate.finishing) return;
        // Validate every slot, not only the selected one. Once a target
        // disappears, a later snapshot must never resurrect its checkpoint.
        const before=slots;
        const retained=Logic.retainSlots(before,backend.snapshot);
        if (retained!==before) {
            const lostSelected=!!before[selectedSlot] && !retained[selectedSlot];
            slots=retained;
            if (lostSelected) { invalidate(); return; }
            if (!busy) message="다른 배치의 창 또는 작업 공간이 바뀌어 기억을 지웠어요.";
        }
        if (dispatchGate.starting) return;
        // Record an acknowledged arrival first. observe only schedules
        // advance via callLater, so no next move can precede this check.
        observe();
        // Reject an observed conflict immediately, even while another move
        // is pending. A later return to the old workspace must not silently
        // revive the original restore transaction.
        if (!busy) return;
        const observed=Logic.observeRestoreTransaction(remaining,pendingEntry,backend.snapshot);
        if (!observed) {
            finish("창 배치가 바뀌어 복원을 중단했어요. 전달된 이동은 적용될 수 있어요.");
            return;
        }
        if (observed.remaining!==remaining) remaining=observed.remaining;
        if (observed.pending!==pendingEntry) pendingEntry=observed.pending;
    }
    function scheduleAdvance() {
        const generation=restoreGeneration;
        Qt.callLater(() => { if (busy && generation===restoreGeneration) advance(); });
    }
    function advance() {
        if (!busy || pendingEntry || publicationBusy()) return;
        dispatchGate.advancing=true;
        try { advanceOwned(); }
        finally {
            dispatchGate.candidate=null;
            dispatchGate.advancing=false;
        }
    }
    function dispatchCurrent(candidate) {
        return busy && !candidate.retired && restoreGeneration===candidate.generation
            && backend===candidate.backend && backend.snapshot
            && backend.snapshot.sessionEpoch===candidate.epoch;
    }
    function abortDispatch(candidate) {
        // Do not finish an unrelated, newer transaction.
        if (busy && restoreGeneration===candidate.generation)
            finish("창 배치 또는 요청이 바뀌어 복원을 중단했어요. 현재 배치를 확인하세요.");
    }
    function advanceOwned() {
        const changes=Logic.plan(preset,backend.snapshot);
        if (changes===null) { invalidate(); return; }
        if (!remaining.length) {
            finish(changes.length ? "일부 창이 다시 이동했어요. 현재 배치를 확인하세요." : "작업 공간 복원을 확인했어요.");
            return;
        }
        const entry=remaining[0];
        const candidate={entry:entry, backend:backend, epoch:preset.sessionEpoch,
            generation:restoreGeneration, retired:false};
        const step=Logic.restoreStep(entry,backend.snapshot);
        // A previously arrived entry needs no dispatch; do not arm a
        // movement candidate for that no-op case.
        if (step==="move") dispatchGate.candidate=candidate;
        remaining=remaining.slice(1);
        if (!dispatchCurrent(candidate)) { abortDispatch(candidate); return; }
        if (step==="stale") {
            finish("다른 작업 공간으로 이동한 창이 있어 복원을 중단했어요. 현재 배치를 확인하세요.");
            return;
        }
        if (step==="done") {
            confirmed++;
            if (!dispatchCurrent(candidate)) return;
            message="작업 공간 복원 중 · " + confirmed + "/" + total;
            if (dispatchCurrent(candidate)) scheduleAdvance();
            return;
        }
        if (backend.actionBusy) { finish("다른 창 작업 중이라 복원을 중단했어요."); return; }
        pendingEntry=entry;
        if (!dispatchCurrent(candidate)) { abortDispatch(candidate); return; }
        // Each move owns its own acknowledgement, not the shared state object.
        const owner={};
        pendingOwner=owner;
        if (!dispatchCurrent(candidate)) { abortDispatch(candidate); return; }
        acknowledged=false;
        if (!dispatchCurrent(candidate) || pendingEntry!==entry || pendingOwner!==owner
                || backend.actionBusy || Logic.restoreStep(entry,backend.snapshot)!=="move") {
            abortDispatch(candidate);
            return;
        }
        const expected={appId:entry.appId,from:entry.sourceWorkspaceRef,fromOutput:entry.sourceOutput,
            output:entry.output,sessionEpoch:candidate.epoch};
        // The command is now owned by the existing per-move ack contract.
        // A synchronous successful observation inside the backend call
        // must not be interpreted as a pre-dispatch revocation.
        dispatchGate.candidate=null;
        if (!candidate.backend.moveToWorkspace(entry.id,entry.workspaceRef,owner,expected) && busy && pendingOwner===owner)
            finish("이동을 시작하지 못했어요. 현재 배치를 확인하세요.");
    }
    function ownsPending(owner,generation) {
        return busy && generation===restoreGeneration && !!owner && pendingOwner===owner && !!pendingEntry;
    }
    function acknowledge(owner,verb,ok,text) {
        const generation=restoreGeneration;
        if (verb!=="move-workspace-ref" || !ownsPending(owner,generation) || acknowledged) return;
        if (!ok) { finish(text || "이동을 완료하지 못했어요."); return; }
        acknowledged=true;
        // An acknowledgement observer may stop or observe arrival immediately.
        // Do not arm a timer for a move that no longer owns the request.
        if (!ownsPending(owner,generation) || !acknowledged) return;
        observationDeadline.restart();
        if (ownsPending(owner,generation) && acknowledged) observe();
    }
    function observe() {
        if (dispatchGate.observing || !busy || !pendingEntry || !acknowledged || !Logic.observed(pendingEntry,backend.snapshot)) return;
        const generation=restoreGeneration;
        dispatchGate.observing=true;
        try {
            observationDeadline.stop();
            if (!busy || generation!==restoreGeneration) return;
            pendingEntry=null;
            if (!busy || generation!==restoreGeneration) return;
            pendingOwner=null;
            if (!busy || generation!==restoreGeneration) return;
            acknowledged=false;
            if (!busy || generation!==restoreGeneration) return;
            confirmed++;
            if (!busy || generation!==restoreGeneration) return;
            message="작업 공간 복원 중 · " + confirmed + "/" + total;
            if (busy && generation===restoreGeneration) scheduleAdvance();
        } finally { dispatchGate.observing=false; }
    }
    readonly property Timer observationDeadline: Timer {
        interval: 5000
        onTriggered: if (state.busy) state.finish("이동을 확인하지 못했어요. 현재 배치를 확인하세요.")
    }
    readonly property Connections backendEvents: Connections {
        target: state.backend
        function onSnapshotChanged() { state.checkSnapshot(); }
        function onActionFinished(owner,verb,ok,message) {
            state.acknowledge(owner,verb,ok,message);
        }
    }
}
