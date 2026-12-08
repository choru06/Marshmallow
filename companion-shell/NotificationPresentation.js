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
