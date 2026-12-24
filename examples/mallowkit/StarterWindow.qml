// SPDX-License-Identifier: MIT
import QtQuick
import Marshmallow.Kit 1.0
import "../../apps/native/qml/Marshmallow/Kit/BlockLayout.js" as Blocks

MallowWindow {
    // Use the kit's grid ranks as reading-width caps, not screen breakpoints.
    readonly property real gutter: theme.spacing[3]
    readonly property real railWidth: Blocks.columnsFor("compact") * theme.target + 2 * gutter
    readonly property real readingWidth: Blocks.columnsFor("expanded") * theme.target
    width: readingWidth + 2 * gutter
}
