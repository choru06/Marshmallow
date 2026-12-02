// SPDX-License-Identifier: MIT
import QtQuick
import QtCore
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid

WallpaperItem {
    id: root

    // The official Breeze lock screen uses the complementary text color for its clock.
    Kirigami.Theme.inherit: false
    Kirigami.Theme.colorSet: Kirigami.Theme.Complementary
    // A wallpaper is normally unfocused. Window.active would pause it all the
    // time; use real visibility instead. Plasma exposes no occlusion API here.
    readonly property bool presentationActive: visible && Window.window !== null
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    accentColor: presentation.accentColor
    loading: presentation.loading

    WallpaperView {
        id: presentation
        anchors.fill: parent
        configuration: root.configuration
        // Read-only: the touch shell's weather scene choices (see ShellSettings.qml).
        shellSettingsUrl: StandardPaths.writableLocation(StandardPaths.GenericConfigLocation) + "/marshmallow-touch.json"
        presentationActive: root.presentationActive
        clockColor: Kirigami.Theme.textColor
        systemReducedMotion: Kirigami.Units.longDuration <= 0
    }
}
