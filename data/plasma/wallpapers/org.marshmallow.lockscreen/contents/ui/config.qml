// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami
import "Palettes.js" as Palettes

Kirigami.FormLayout {
    id: form

    property var configDialog
    property var wallpaperConfiguration
    property string cfg_Palette: "Strawberry"
    property string cfg_PaletteDefault: "Strawberry"
    readonly property bool korean: (Qt.uiLanguage || Qt.locale().name).slice(0, 2) === "ko"
    twinFormLayouts: parentLayout

    Controls.ComboBox {
        Kirigami.FormData.label: form.korean ? "팔레트" : "Palette"
        Accessible.name: Kirigami.FormData.label
        implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset,
                                  implicitContentHeight + topPadding + bottomPadding)
        model: Palettes.entries
        textRole: form.korean ? "ko" : "en"
        valueRole: "id"
        currentIndex: Palettes.indexOf(form.cfg_Palette)
        onActivated: index => form.cfg_Palette = Palettes.entries[index].id
    }
}
