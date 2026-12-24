import QtQuick
import QtQuick.Controls
import "../../../../../companion-shell/ThemeCatalog.js" as Catalog

TabBar {
    id: control
    required property var theme
    readonly property real baseInset: Catalog.controlSpacing(theme.spacing)[0]
    spacing: baseInset
    padding: baseInset
    // Natural label widths are independent of the assigned visual widths.
    // Qt TabBar flicks automatically when the explicit tab widths overflow.
    readonly property var naturalWidths: {
        const result=[];
        for(let i=0;i<count;i++){
            const tab=itemAt(i);
            result.push(tab ? tab.implicitWidth : theme.target);
        }
        return result;
    }
    function allocate(widths, available, gap, target) {
        const safe=v=>Number.isFinite(v)?Math.max(0,v):0;
        const minimum=safe(target);
        const natural=widths.map(w=>Math.max(minimum,safe(w)));
        const total=natural.reduce((sum,w)=>sum+w,0)+safe(gap)*Math.max(0,natural.length-1);
        const extra=natural.length ? Math.max(0,safe(available)-total)/natural.length : 0;
        return {naturalTotal:total,widths:natural.map(w=>w+extra)};
    }
    readonly property var widthPlan: allocate(naturalWidths,availableWidth,spacing,theme.target)
    // An implicit-width bar cannot derive its width from assigned tab widths.
    implicitWidth: allocate(naturalWidths,0,spacing,theme.target).naturalTotal + leftPadding + rightPadding
    background: Rectangle {
        readonly property color edgeInk: control.theme.ink
        color: control.theme.card
        readonly property real inset: Math.min(control.leftPadding, control.rightPadding,
                                              control.topPadding, control.bottomPadding)
        radius: Catalog.controlFaceRadius(control.theme, width, height, inset)
        border.width: Catalog.controlStroke(control.theme.spacing, false)
        border.color: control.theme.highContrast === true ? control.theme.ink
            : Qt.rgba(edgeInk.r, edgeInk.g, edgeInk.b, control.theme.dark === true ? 0.14 : 0.08)
    }
}
