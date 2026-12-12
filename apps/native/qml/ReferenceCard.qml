import QtQuick
import Marshmallow.Kit 1.0

Rectangle {
    id: card
    required property var theme
    required property var row
    required property Item canvas
    required property real zoom
    required property bool selected
    required property bool editable
    signal picked()
    signal focusEntered()
    property bool pointerFocusPending: false
    onActiveFocusChanged: if (activeFocus && visible && enabled && !pointerFocusPending) focusEntered()
    signal moved(int worldX, int worldY)
    signal dragChanged(bool active)
    property real offsetX: 0
    property real offsetY: 0
    property var dragIntent: null
    property double contactGeneration: 0
    readonly property bool contactActive: dragIntent !== null
    readonly property bool presentationActive: visible && enabled && editable
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized

    function contactSnapshot(data, scale, plane, x, y) {
        if (!data || !data.id || !plane || !Number.isFinite(scale) || scale <= 0
                || ![data.revision, data.x, data.y, data.size, x, y].every(Number.isFinite)
                || data.size <= 0 || data.size > 4096 || data.x < 0 || data.y < 0
                || data.x + data.size > 4096 || data.y + data.size > 4096) return null;
        const span = data.size * scale;
        return {generation:contactGeneration,id:data.id, revision:data.revision, x:data.x, y:data.y, size:data.size,
            groupName:String(data.groupName || ""), source:String(data.source || ""),
            zoom:scale, plane:plane, startX:x, startY:y,
            contactX:Math.max(0,Math.min(1,(x-data.x*scale)/span))};
    }
    function sameContact(intent, data, scale, plane, presented) {
        return presented === true && !!intent && !!data && intent.generation === contactGeneration
            && intent.plane === plane
            && intent.id === data.id && intent.revision === data.revision
            && intent.x === data.x && intent.y === data.y && intent.size === data.size
            && intent.zoom === scale && intent.groupName === String(data.groupName || "")
            && intent.source === String(data.source || "");
    }
    function contactOffset(intent, x, y) {
        if (!intent || !Number.isFinite(x) || !Number.isFinite(y)) return null;
        return {
            x:Math.max(-intent.x*intent.zoom,Math.min((4096-intent.size-intent.x)*intent.zoom,x-intent.startX)),
            y:Math.max(-intent.y*intent.zoom,Math.min((4096-intent.size-intent.y)*intent.zoom,y-intent.startY))
        };
    }
    function contactOptics(w, h, at, distance, gloss, texture, allowed) {
        const clamp=v=>Number.isFinite(v)?Math.max(0,Math.min(1,v)):0;
        if (allowed !== true || !Number.isFinite(w) || !Number.isFinite(h)
                || w < 48 || h < 48 || (clamp(gloss) === 0 && clamp(texture) === 0))
            return {visible:false,x:0,width:0,light:0,shade:0};
        const inner=w-24;
        const pressure=clamp(distance/Math.max(12,w*.14));
        const span=inner*(.24+.24*pressure);
        const x=12+Math.max(0,Math.min(inner-span,clamp(at)*inner-span/2));
        return {visible:true,x:x,width:span,light:clamp(gloss)*(.34+.2*pressure),
            shade:clamp(texture)*(.18+.16*pressure)};
    }
    function ownsContact(intent) {
        return sameContact(intent,row,zoom,canvas,presentationActive);
    }
    function beginContact(intent) {
        if (dragIntent || !ownsContact(intent)) return false;
        dragIntent=intent;
        offsetX=0; offsetY=0;
        dragChanged(true);
        if (!ownsContact(intent) || dragIntent !== intent) {
            cancelContact();
            return false;
        }
        return true;
    }
    function updateContact(x,y) {
        if (!ownsContact(dragIntent)) { cancelContact(); return false; }
        const pose=contactOffset(dragIntent,x,y);
        if (!pose) { cancelContact(); return false; }
        offsetX=pose.x; offsetY=pose.y;
        return true;
    }
    function cancelContact() {
        if (!dragIntent) return;
        dragIntent=null;
        offsetX=0; offsetY=0;
        dragChanged(false);
    }
    function finishContact(x,y) {
        if (!updateContact(x,y)) return false;
        const intent=dragIntent;
        const nextX=Math.round(intent.x+offsetX/intent.zoom);
        const nextY=Math.round(intent.y+offsetY/intent.zoom);
        const changed=nextX!==intent.x||nextY!==intent.y;
        cancelContact();
        // dragChanged(false) publishes synchronously. Do not reinterpret a
        // new revision, zoom or preview as the contact that just ended.
        if (!changed || dragIntent || !ownsContact(intent)) return false;
        moved(nextX,nextY);
        return true;
    }
    // A transient loss restored during the same release signal is still
    // a retired presentation. Increment even when no gesture is armed.
    function retireContact() {
        contactGeneration+=1;
        cancelContact();
    }
    onPresentationActiveChanged: if (!presentationActive) retireContact()
    onRowChanged: retireContact()
    onZoomChanged: retireContact()
    onCanvasChanged: retireContact()
    Connections {
        target: card.Window.window
        function onActiveChanged() { if (!card.Window.window || !card.Window.window.active) card.retireContact(); }
    }
    readonly property var contactFinish: contactOptics(width,height,
        dragIntent ? dragIntent.contactX : .5, Math.hypot(offsetX,offsetY),
        theme.glossStrength/100,theme.textureStrength/100,
        contactActive && theme.materialEffectsAllowed === true && !theme.highContrast)
    x: row.x * zoom + offsetX
    y: row.y * zoom + offsetY
    width: row.size * zoom
    height: width
    z: activeFocus ? 2 : selected ? 1 : 0
    color: theme.card
    border.width: selected ? 2 : 1
    border.color: selected ? theme.accent : theme.tint
    radius: Math.min(8, width / 8)
    clip: true
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: row.name + (row.groupName ? " · " + row.groupName : "")
    Accessible.onPressAction: if (presentationActive && !contactActive) picked()
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat && presentationActive && !contactActive) picked(); }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat && presentationActive && !contactActive) picked(); }
    Keys.onSpacePressed: event => { if (!event.isAutoRepeat && presentationActive && !contactActive) picked(); }

    Image {
        anchors.fill: parent
        anchors.margins: 3
        anchors.bottomMargin: caption.visible ? caption.height + 3 : 3
        source: card.row.source
        fillMode: Image.PreserveAspectFit
        cache: false
    }
    Rectangle {
        id: caption
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Math.min(parent.height, 24)
        color: card.theme.card
        visible: card.width >= 90
        Text {
            anchors.fill: parent
            anchors.margins: 3
            text: card.row.name + (card.row.groupName ? " · " + card.row.groupName : "")
            textFormat: Text.PlainText
            color: card.theme.ink
            font.pixelSize: card.theme.caption
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
    }
    // Light stays inside the 3px image mount. Grasping the card spreads
    // the diffuse lip rather than distorting or recolouring the reference.
    Rectangle {
        objectName: "referenceContactLight"
        visible: card.contactFinish.visible && card.contactFinish.light > 0
        x: card.contactFinish.x; y: 1
        width: card.contactFinish.width; height: 1.5; radius: .75
        color: card.theme.dark ? card.theme.ink : "#ffffff"
        opacity: card.contactFinish.light
        antialiasing: true
        enabled: false
        Accessible.ignored: true
    }
    Rectangle {
        objectName: "referenceContactShade"
        visible: card.contactFinish.visible && card.contactFinish.shade > 0
        x: card.width-card.contactFinish.x-card.contactFinish.width
        y: card.height-2.5
        width: card.contactFinish.width; height: 1.5; radius: .75
        color: "#000000"
        opacity: card.contactFinish.shade
        antialiasing: true
        enabled: false
        Accessible.ignored: true
    }
    // Focus is separate from the accent selection border. Two contrasting
    // token strokes stay legible on an arbitrary reference image.
    Rectangle {
        objectName: "referenceFocusRing"
        anchors.fill: parent
        anchors.margins: Math.min(3, card.width / 8)
        color: "transparent"
        radius: Math.max(0, card.radius - anchors.margins)
        border.width: Math.min(2, width / 4)
        border.color: card.theme.window
        visible: card.activeFocus && card.visible && card.enabled
        enabled: false
        Accessible.ignored: true
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.min(2, parent.width / 8)
            radius: Math.max(0, parent.radius - anchors.margins)
            color: "transparent"
            border.width: Math.min(2, width / 4)
            border.color: card.theme.ink
            enabled: false
            Accessible.ignored: true
        }
    }
    MouseArea {
        anchors.fill: parent
        preventStealing: true
        enabled: card.presentationActive
        onPressed: mouse => {
            const point=mapToItem(card.canvas,mouse.x,mouse.y);
            const intent=card.contactSnapshot(card.row,card.zoom,card.canvas,point.x,point.y);
            if (!card.ownsContact(intent)) { mouse.accepted=false; return; }
            card.pointerFocusPending = true;
            try { card.forceActiveFocus(Qt.MouseFocusReason); }
            finally { card.pointerFocusPending = false; }
            if (!card.ownsContact(intent)) { mouse.accepted=false; return; }
            card.picked();
            if (!card.beginContact(intent)) mouse.accepted=false;
        }
        onPositionChanged: mouse => {
            if (!pressed || !card.contactActive) return;
            const point=mapToItem(card.canvas,mouse.x,mouse.y);
            card.updateContact(point.x,point.y);
        }
        onReleased: mouse => {
            if (!card.contactActive) return;
            const point=mapToItem(card.canvas,mouse.x,mouse.y);
            card.finishContact(point.x,point.y);
        }
        onCanceled: card.cancelContact()
    }
}
