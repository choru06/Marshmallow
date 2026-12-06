// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import ".." as Shell

// The standalone session's lock choice. swaylock stays the default; the
// Marshmallow lock is opt-in, and can be checked first in a preview that
// never locks anything.
ColumnLayout {
    id: settings
    required property var theme
    property var weather: null
    // standalone/LockRouter.qml, or null outside the standalone session.
    property var lockRouter: null
    readonly property var options: theme.editingOptions || ({})
    readonly property string provider: options.lockProvider === "native" ? "native" : "swaylock"
    readonly property var nativeLock: lockRouter ? lockRouter.nativeLock : null
    readonly property bool nativeAvailable: !!lockRouter && lockRouter.nativeAvailable === true
    property string refusal: ""
    readonly property string statusText: refusal ? refusal
        : !lockRouter ? "이 세션에서는 잠금 방식을 고를 수 없습니다."
        : provider === "native" && nativeAvailable ? "마시멜로 잠금 화면을 사용합니다. 문제가 생기면 다른 TTY에서 ‘loginctl unlock-session’으로 풀 수 있습니다."
        : provider === "native" ? "마시멜로 잠금 화면을 쓸 수 없어 기본 잠금(swaylock)을 사용합니다. " + unavailableText
        : "기본 잠금(swaylock)을 사용합니다."
    readonly property string unavailableText: !nativeLock ? "잠금 화면 모듈(Quickshell 세션 잠금·PAM)을 불러오지 못했습니다."
        : nativeLock.unavailableReason || ""
    spacing: 16

    function choose(value) {
        refusal = "";
        if (value === "native" && !nativeAvailable) {
            refusal = "마시멜로 잠금 화면을 켤 수 없습니다. " + unavailableText;
            return false;
        }
        return typeof theme.setOption === "function" && theme.setOption("lockProvider", value);
    }

    Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: "잠금 화면"
        color: settings.theme.ink
        font.family: settings.theme.fontFamily
        font.weight: Font.DemiBold
        font.pixelSize: settings.theme.typeScale.section
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    // The real lock surface, small and inert: no PAM, no session lock.
    Rectangle {
        objectName: "lockPreviewCard"
        Layout.fillWidth: true
        Layout.maximumWidth: 560
        Layout.alignment: Qt.AlignHCenter
        implicitHeight: Math.round(width * 10 / 16)
        radius: settings.theme.radius
        color: settings.theme.card
        clip: true
        Accessible.role: Accessible.Graphic
        Accessible.name: "잠금 화면 미리 보기"
        LockSurface {
            objectName: "lockPreviewSurface"
            anchors.fill: parent
            theme: settings.theme
            weather: settings.weather
            preview: true
            primary: false
            enabled: false
        }
    }
    Shell.Segmented {
        objectName: "lockProviderChooser"
        Layout.fillWidth: true
        theme: settings.theme
        label: "잠금 방식"
        options: [["swaylock", "기본 잠금(swaylock)"], ["native", "마시멜로 잠금 화면"]]
        current: settings.provider
        onChosen: value => settings.choose(value)
    }
    Flow {
        Layout.fillWidth: true
        spacing: 8
        Shell.TouchButton {
            objectName: "lockOpenPreview"
            theme: settings.theme
            baseHeight: 48
            symbol: "lock"
            text: "크게 미리 보기"
            label: "잠그지 않고 잠금 화면 미리 보기"
            enabled: !!settings.lockRouter
            onClicked: settings.lockRouter.previewOpen = true
        }
    }
    Text {
        objectName: "lockProviderStatus"
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        text: settings.statusText
        color: settings.refusal ? settings.theme.berry : settings.theme.secondary
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        Accessible.role: settings.refusal ? Accessible.AlertMessage : Accessible.StaticText
        Accessible.name: text
    }
}
