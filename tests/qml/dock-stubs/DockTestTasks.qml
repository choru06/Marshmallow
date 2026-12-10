// SPDX-License-Identifier: MIT
import QtQuick

QtObject {
    id: tasks
    property bool canClose: true
    property bool standalone: false
    property bool exactAppIds: false
    property var appIds: []
    property var appCounts: ({})
    property var attentionIds: []
    property var activated: []
    property var closed: []
    property var activationOwner: null
    property string activationOutput: ""
    property var lastRect: null
    property int windowRevision: 0
    property var cards: []
    property var cardActions: []
    function windowCards(id, rect) { return cards; }
    function requestWindow(id, key, close) {
        if (!cards.some(card => card.key === key)) return false;
        cardActions = cardActions.concat([{id: id, key: key, close: close}]);
        return true;
    }
    property var anchorCalls: []
    property var actionOrder: []
    function publishAppAnchor(id, rect, delegate) {
        anchorCalls = anchorCalls.concat([{id:id,visible:delegate.visible,width:delegate.width,height:delegate.height,
            shown:delegate.visible, rect:rect}]);
        actionOrder = actionOrder.concat(["anchor"]);
        return true;
    }
    function activateApp(id, rect, owner, output) {
        actionOrder = actionOrder.concat(["activate"]);
        activated = activated.concat([id]);
        lastRect = rect;
        activationOwner = owner || null;
        activationOutput = output || "";
        return true;
    }
    function closeApp(id) { closed = closed.concat([id]); return true; }
}
