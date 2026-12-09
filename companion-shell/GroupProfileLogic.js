// SPDX-License-Identifier: MIT
.pragma library

function validName(name) {
    return typeof name==="string" && (name==="" || /^[a-z0-9_-]{1,32}$/.test(name));
}
function validBounds(b) {
    return Array.isArray(b) && b.length===4 && b.every(n=>Number.isInteger(n)&&n>=0&&n<=10000)
        && b[0]<b[2] && b[1]<b[3];
}
function validKeys(keys) {
    return Array.isArray(keys)&&keys.length<=16&&keys.every(k=>typeof k==="string"&&k.length>0&&k.length<=128);
}
function validReply(reply) {
    if (!reply||reply.ok!==true||typeof reply.enabled!=="boolean"||!Array.isArray(reply.profiles)
            ||reply.profiles.length>17) return false;
    if (!reply.enabled) return reply.profiles.length===0;
    if (!reply.profiles.length||!reply.profiles[0]||reply.profiles[0].name!=="") return false;
    const names=new Set();
    for (const p of reply.profiles) {
        if (!p||!validName(p.name)||names.has(p.name)||!["saved","missing","invalid"].includes(p.status)
                ||!validKeys(p.save)||!validKeys(p.launch)||!validKeys(p.restore)||!Array.isArray(p.members)) return false;
        if (p.revision!==undefined&&!validRevision(p.revision)) return false;
        names.add(p.name);
        if (p.status!=="saved") {
            if (p.workspace!==0||p.members.length!==0) return false;
            continue;
        }
        if (!Number.isInteger(p.workspace)||p.workspace<1||p.workspace>9||p.members.length<2||p.members.length>32) return false;
        const ids=new Set();
        for (const m of p.members) {
            if (!m||typeof m.appId!=="string"||!m.appId.length||m.appId.length>256||ids.has(m.appId)
                    ||!validBounds(m.bounds)||typeof m.allowed!=="boolean") return false;
            ids.add(m.appId);
        }
    }
    return true;
}
function exactIndex(rows,name) { return rows.findIndex(p=>p.name===name); }
function selectIndex(rows,name) {
    const i=rows.findIndex(p=>p.name===name);
    return i>=0?i:rows.length?0:-1;
}
function displayId(value) {
    // Format controls in client-supplied app IDs must not spoof visual labels.
    return value.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd");
}
function statusLabel(status) {
    return status==="saved"?"저장됨":status==="missing"?"비어 있음":"파일 확인 필요";
}

function validMarker(value) {
    return typeof value==="string"&&/^[0-9a-f]{16}$/.test(value);
}
function validRevision(value) {
    return value==="missing"||value==="invalid"||validMarker(value);
}
function validControl(reply,profile) {
    return !!reply&&reply.ok===true&&reply.profile===profile&&validName(profile)
        &&Number.isInteger(reply.workspace)&&reply.workspace>=1&&reply.workspace<=9
        &&validRevision(reply.revision)&&validMarker(reply.epoch)&&typeof reply.canLaunch==="boolean"
        &&typeof reply.summary==="string"&&reply.summary.length<=320
        &&Number.isInteger(reply.count)&&reply.count>=0&&reply.count<=32
        &&((reply.count===0&&reply.target===""&&reply.summary==="")
            ||(reply.count>=2&&validMarker(reply.target)&&reply.summary.length>0));
}
function canControl(profile,live,operation) {
    if (!profile||!validControl(live,profile.name)||profile.revision!==live.revision
            ||live.revision==="invalid") return false;
    if (operation==="save") return live.count>=2;
    if (operation==="launch"||operation==="auto-start") return profile.name!==""&&live.canLaunch
        &&profile.status==="saved"&&profile.workspace===live.workspace;
    if (operation==="restore") return profile.status==="saved"&&profile.workspace===live.workspace;
    return false;
}
function validOutcome(reply,operation) {
    return !!reply&&reply.ok===true&&reply.operation===operation
        &&Number.isInteger(reply.count)&&reply.count>=0&&reply.count<=32
        &&(operation==="launch"||reply.count>=2);
}
function autoReply(reply,context,operation) {
    if (!context||!reply||reply.ok!==true||reply.profile!==context.profile
            ||!validMarker(reply.job)|| (context.job!==""&&context.job!==reply.job)
            ||!Number.isInteger(reply.total)||reply.total!==context.total
            ||!Number.isInteger(reply.ready)||reply.ready<0||reply.ready>reply.total
            ||!Number.isInteger(reply.launched)||reply.launched<0||reply.launched>reply.total
            ||(context.launched!==undefined&&context.launched!==reply.launched)) return false;
    if (operation==="auto-start") return reply.status==="waiting";
    if (operation==="auto-poll") return reply.status==="waiting"||(reply.status==="restored"&&reply.ready===reply.total);
    if (operation==="auto-cancel") return reply.status==="cancelled";
    return false;
}
function errorLabel(code) {
    const labels={
        "control-unavailable":"현재 Wayland 세션에서 제어 기능을 사용할 수 없어요.",
        "denied":"컴포지터 제어 권한이 없어요.",
        "busy":"잠금, 입력 잡기 또는 진행 중인 동작이 끝난 뒤 다시 시도하세요.",
        "stale-session":"컴포지터 세션이 바뀌었어요. 다시 확인하세요.",
        "stale-workspace":"작업 공간이 바뀌었어요. 다시 확인하세요.",
        "invalid-search":"검색어 또는 필터가 올바르지 않아요.",
        "stale-target":"저장할 그룹이 바뀌었어요. 다시 확인하세요.",
        "stale-profile":"저장 파일이 바뀌었어요. 새로고침하세요.",
        "missing-or-ambiguous":"필요한 창이 없거나 같은 앱 ID의 창이 여러 개예요.",
        "pending-window":"아직 열리는 중인 창이 있어요.",
        "geometry-conflict":"영역이 겹치거나 창 크기 제한에 맞지 않아요.",
        "window-ineligible":"현재 작업 공간에 가시 자유 창이 필요해요.",
        "workspace-or-fullscreen":"저장된 작업 공간에서 전체화면을 종료한 뒤 요청하세요.",
        "allowlist-or-ambiguous":"허용 목록에 없는 앱 또는 중복 앱 ID가 있어요.",
        "auto-in-progress":"다른 작업 환경 복원이 진행 중이에요. 먼저 완료하거나 취소하세요.",
        "auto-ended":"자동 복원 요청이 종료됐어요. 작업 공간, 잠금 또는 시간 제한을 확인하세요.",
        "stale-job":"이전 복원 요청이에요. 다시 확인하세요.",
        "rate-limited":"확인 요청 간격이 너무 짧아요. 상태를 다시 확인하세요.",
        "auto-timeout":"30초 안에 창이 준비되지 않았어요. 실행된 앱은 그대로 유지됩니다.",
        "ambiguous-window":"같은 앱 ID의 창이 여러 개 발견되어 자동 복원을 중단했어요.",
        "launch-cooldown":"최근에 이미 실행을 요청했어요.",
        "timeout":"응답 시간이 초과됐어요. 작업이 적용됐을 수도 있으니 먼저 상태를 확인하세요."
    };
    return Object.prototype.hasOwnProperty.call(labels,code)?labels[code]:"요청을 확인하지 못했어요. 현재 상태를 다시 확인하세요.";
}
