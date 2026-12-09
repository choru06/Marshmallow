// SPDX-License-Identifier: MIT
.pragma library

// Read state is an observation about a current delivery, never about a
// reusable notification ID alone. Unknown and transient items get no mark.
function deliveryState(note, order, readOrder, currentHistory) {
    if (currentHistory !== true || !note || note.transient || readOrder == null)
        return "unknown";
    const revision = order && order[note.id];
    if (!Number.isFinite(revision) || revision <= 0) return "unknown";
    return readOrder[note.id] === revision ? "read" : "unread";
}

// Non-interactive hints refer to existing controls, never clear a scope or
// acknowledge a notification on behalf of the user.
function emptyHint(searching, composing, unreadOnly, selectedApp, muted, searchOpen) {
    if (composing) return "";
    if (searching) return "검색어를 지우거나 다른 단어로 찾아보세요.";
    if (unreadOnly) return "새 알림만 보기를 끄면 읽은 알림도 볼 수 있습니다.";
    if (muted) return searchOpen ? "검색을 닫고 팝업 켜기를 선택하세요."
        : "팝업 켜기로 다시 알림을 받을 수 있습니다.";
    if (selectedApp) return "전체를 선택하면 다른 앱의 알림도 볼 수 있습니다.";
    return "";
}

// One state for both the existing expiry timer and the painted reading seal.
// A temporary pause is not a persisted notification, nor a running countdown.
function readingWindow(floating, critical, interval, available, held, settling, dismissing) {
    if (floating !== true || available !== true || dismissing === true) return "inactive";
    if (critical === true || interval === 0) return "manual";
    if (!Number.isFinite(interval) || interval <= 0) return "inactive";
    if (held === true) return "held";
    if (settling === true) return "settling";
    return "reading";
}

function readingDescription(state) {
    if (state === "manual") return "자동으로 닫히지 않습니다.";
    if (state === "held") return "읽기 시간이 일시 정지되었습니다.";
    if (state === "settling") return "전환이 끝나면 읽기 시간이 시작됩니다.";
    if (state === "reading") return "읽기 시간이 지나면 자동으로 닫힙니다.";
    return "";
}

// Keep delivery identity independent of the card's presentation lifetime.
function actionTarget(target,generation) {
    return target ? Object.assign({},target,{presentationGeneration:generation}) : null;
}
function samePresentation(expected,current) {
    return !!expected && !!current
        && expected.presentationGeneration===current.presentationGeneration
        && Number.isSafeInteger(current.presentationGeneration);
}
