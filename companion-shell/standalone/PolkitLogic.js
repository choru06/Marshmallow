// SPDX-License-Identifier: MIT
.pragma library

// Pure helpers for the standalone polkit authentication agent. Nothing here
// ever receives the response (password) the user types.

var FAILED_NOTICE = "암호가 맞지 않습니다. 다시 입력해 주세요.";
var DEFAULT_MESSAGE = "이 작업에는 관리자 권한이 필요합니다.";

function text(value) {
    return value === undefined || value === null ? "" : String(value).trim();
}

// polkit's message for the action; a blank one still explains the dialog.
function actionMessage(message) {
    return text(message) || DEFAULT_MESSAGE;
}

// Quickshell's Identity: displayName (full name), name/string (account), id.
function identityLabel(identity) {
    if (!identity) return "";
    const display = text(identity.displayName);
    const account = text(identity.name) || text(identity.string);
    let label = display || account;
    if (display && account && display !== account) label = display + " (" + account + ")";
    if (!label && identity.id !== undefined && identity.id !== null) label = String(identity.id);
    if (!label) return "";
    return identity.isGroup === true ? label + " 그룹" : label;
}

function identityCount(flow) {
    const list = flow && flow.identities;
    return list && typeof list.length === "number" ? list.length : 0;
}

// The identity after the selected one, wrapping around; null when there is
// nothing else to choose.
function nextIdentity(flow) {
    const count = identityCount(flow);
    if (count < 2) return null;
    let index = -1;
    for (let i = 0; i < count; ++i) if (flow.identities[i] === flow.selectedIdentity) index = i;
    return flow.identities[(index + 1) % count];
}

// PAM prompts usually read "Password: " in the system language. The common
// password prompts become the Korean field label; anything else (a PIN or a
// token request) is shown as PAM wrote it, without the trailing colon.
function promptLabel(inputPrompt, responseVisible) {
    const raw = text(inputPrompt).replace(/[:：]\s*$/, "").trim();
    if (!raw || /^(password|passwort|mot de passe|contraseña|암호|비밀번호)$/i.test(raw))
        return responseVisible ? "응답" : "암호";
    return raw;
}

// A dialog only for a live request to an agent that is ours.
function dialogShown(registered, flow) {
    return registered === true && !!flow && flow.isCompleted !== true && flow.isCancelled !== true;
}

function canSubmit(flow, response, waiting) {
    return dialogShown(true, flow) && flow.isResponseRequired === true
        && waiting !== true && String(response || "").length > 0;
}

// The failed-attempt notice wins; otherwise polkit/PAM's own message.
function feedback(failures, supplementaryMessage, supplementaryIsError) {
    const supplementary = text(supplementaryMessage);
    if (failures > 0) return {text: FAILED_NOTICE, error: true, detail: supplementaryIsError === true ? "" : supplementary};
    if (supplementary) return {text: supplementary, error: supplementaryIsError === true, detail: ""};
    return {text: "", error: false, detail: ""};
}

// The output in use, else the first live one. An existing dialog stays
// on its current screen object until that object leaves the topology.
function screenFor(screens, outputName, current) {
    if (!screens || !screens.length) return null;
    let preferred = null, first = null;
    for (let i = 0; i < screens.length; ++i) {
        const screen = screens[i];
        if (!screen) continue;
        if (screen === current) return screen;
        if (!first) first = screen;
        if (!preferred && screen.name === outputName) preferred = screen;
    }
    return preferred || first;
}

// Only a live presentation generation owns a button contact. No response
// text, prompt content or credential is ever copied into this token.
function actionRevision(live, enabled, visible, revision) {
    return live===true&&enabled===true&&visible===true&&Number.isSafeInteger(revision) ? revision : null;
}
function beginAction(revision) { return {revision,retired:revision===null}; }
function observeAction(held,revision) {
    return !held||held.retired||held.revision===revision ? held : {revision:held.revision,retired:true};
}
function acceptsAction(held,revision) {
    return revision!==null&&(!held||(!held.retired&&held.revision===revision));
}
