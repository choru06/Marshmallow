import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtQuick.Dialogs as NativeDialogs
import QtMultimedia
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 동영상")
    width: 1040
    height: 720
    minimumHeight: 540
    readonly property var queue: host.videoQueue
    property int currentIndex: -1
    property int generation: 0
    property bool queueVisible: true
    property string statusText: ""
    property string subtitleName: ""
    property int subtitleRevision: 0
    property bool wasMaximized: false
    readonly property bool full: visibility === Window.FullScreen
    readonly property bool wide: width >= 800
    readonly property bool loaded: currentIndex >= 0
    readonly property var speeds: [0.5, 0.75, 1, 1.25, 1.5, 2]
    property int speedIndex: 2
    readonly property string currentName: loaded && currentIndex < queue.length ? queue[currentIndex].name : ""

    function resetSubtitles() {
        host.clearSubtitles()
        subtitleName = ""
        subtitleRevision += 1
        player.activeSubtitleTrack = -1
    }
    function unload() {
        generation += 1
        currentIndex = -1
        player.stop()
        player.source = ""
        output.clearOutput()
        resetSubtitles()
    }
    function playIndex(index) {
        const result = host.videoSource(index)
        if (!result.ok) { statusText = result.error; return false }
        generation += 1
        player.stop()
        player.source = ""
        output.clearOutput()
        resetSubtitles()
        currentIndex = index
        statusText = ""
        player.source = result.value
        player.play()
        return true
    }
    function addFiles(urls) {
        const result = host.addVideoFiles(Array.from(urls))
        if (!result.ok) { statusText = result.error; return }
        statusText = ""
        if (!loaded && queue.length) playIndex(0)
    }
    function removeIndex(index) {
        if (index < 0 || index >= queue.length) return
        if (index === currentIndex) unload()
        else if (index < currentIndex) currentIndex -= 1
        host.removeVideo(index)
        statusText = ""
    }
    function togglePlay() {
        if (!loaded) { if (queue.length) playIndex(0); else openDialog.open(); return }
        if (player.playing) player.pause()
        else if (player.mediaStatus === MediaPlayer.InvalidMedia) playIndex(currentIndex)
        else if (player.mediaStatus === MediaPlayer.EndOfMedia) {
            generation += 1
            statusText = ""
            if (player.seekable) player.position = 0
            player.play()
        } else player.play()
    }
    function seek(delta) {
        if (loaded && player.seekable)
            player.position = Math.max(0, Math.min(player.duration, player.position + delta))
    }
    function toggleFull() {
        if (full) {
            if (wasMaximized) showMaximized()
            else showNormal()
        } else {
            wasMaximized = visibility === Window.Maximized
            showFullScreen()
        }
    }
    function timeText(ms) {
        const seconds = Math.max(0, Math.floor(ms / 1000))
        const pad = n => String(n).padStart(2, "0")
        return pad(Math.floor(seconds / 3600)) + ":" + pad(Math.floor(seconds / 60) % 60) + ":" + pad(seconds % 60)
    }
    function loadExternalSubtitle(url, token) {
        if (!loaded || token !== generation) return false
        const result = host.openSubtitles(url)
        if (!result.ok) { statusText = result.error; return false }
        player.activeSubtitleTrack = -1
        subtitleName = result.value
        subtitleRevision += 1
        statusText = ""
        return true
    }
    function cycleSubtitle() {
        if (subtitleName.length) {
            resetSubtitles()
            return
        }
        const count = player.subtitleTracks.length
        if (count) player.activeSubtitleTrack = player.activeSubtitleTrack + 1 < count ? player.activeSubtitleTrack + 1 : -1
    }
    onClosing: unload()

    NativeDialogs.FileDialog {
        id: openDialog
        title: qsTr("동영상 파일 선택")
        fileMode: NativeDialogs.FileDialog.OpenFiles
        nameFilters: [qsTr("동영상 (*.mp4 *.m4v *.mkv *.webm *.mov *.avi *.mpeg *.mpg)"), qsTr("모든 파일 (*)")]
        onAccepted: root.addFiles(selectedFiles)
    }
    NativeDialogs.FileDialog {
        id: subtitleDialog
        title: qsTr("UTF-8 SRT 자막 선택")
        fileMode: NativeDialogs.FileDialog.OpenFile
        nameFilters: [qsTr("SRT 자막 (*.srt)")]
        property int targetGeneration: -1
        onAccepted: root.loadExternalSubtitle(selectedFile, targetGeneration)
    }
    MediaPlayer {
        id: player
        objectName: "videoPlayer"
        audioOutput: AudioOutput { id: audio; volume: 0.6 }
        videoOutput: output
        playbackRate: root.speeds[root.speedIndex]
        onErrorOccurred: (error, message) => {
            if (root.loaded) root.statusText = qsTr("재생하지 못했습니다: %1").arg(message)
        }
        onMediaStatusChanged: {
            if (mediaStatus !== MediaPlayer.EndOfMedia || !root.loaded) return
            const token = root.generation
            Qt.callLater(() => {
                if (token !== root.generation || player.mediaStatus !== MediaPlayer.EndOfMedia) return
                if (root.currentIndex + 1 < root.queue.length) root.playIndex(root.currentIndex + 1)
                else root.statusText = qsTr("재생 목록이 끝났습니다.")
            })
        }
    }

    Shortcut {
        sequence: StandardKey.Open
        enabled: !openDialog.visible && !subtitleDialog.visible
        onActivated: openDialog.open()
    }
    Shortcut {
        sequence: "K"
        enabled: !openDialog.visible && !subtitleDialog.visible
        onActivated: root.togglePlay()
    }
    Shortcut {
        sequence: "F"
        enabled: !openDialog.visible && !subtitleDialog.visible
        onActivated: root.toggleFull()
    }
    Shortcut {
        sequence: "Escape"
        enabled: root.full && !openDialog.visible && !subtitleDialog.visible
        onActivated: root.toggleFull()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.full ? 0 : 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            visible: !root.full
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                heading: true
                text: root.currentName || qsTr("동영상")
                textFormat: Text.PlainText
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
            }
            MallowButton {
                theme: root.theme
                objectName: "videoOpen"
                text: qsTr("열기")
                onClicked: openDialog.open()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("목록")
                primary: root.queueVisible
                Accessible.name: qsTr("재생 목록 표시 전환")
                onClicked: root.queueVisible = !root.queueVisible
            }
        }

        GridLayout {
            columns: root.wide ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            columnSpacing: 8
            rowSpacing: 6
            Rectangle {
                id: screen
                color: "#000000"
                radius: root.full ? 0 : root.theme.radius
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 100
                Layout.preferredWidth: root.wide ? 700 : -1
                clip: true
                VideoOutput {
                    id: output
                    objectName: "videoOutput"
                    anchors.fill: parent
                    fillMode: VideoOutput.PreserveAspectFit
                    endOfStreamPolicy: VideoOutput.KeepLastFrame
                }
                Text {
                    anchors.centerIn: parent
                    width: parent.width - 24
                    text: qsTr("로컬 동영상을 열어 재생하세요.")
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    color: "white"
                    font.pixelSize: root.theme.body
                    visible: !root.loaded
                }
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 12
                    width: Math.min(parent.width - 20, subtitle.implicitWidth + 24)
                    height: subtitle.implicitHeight + 12
                    radius: 6
                    color: "#D9000000"
                    visible: root.loaded && root.subtitleName.length > 0 && subtitle.text.length > 0
                    Text {
                        id: subtitle
                        objectName: "videoExternalSubtitle"
                        anchors.fill: parent
                        anchors.margins: 6
                        horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: Math.max(16, Math.min(32, screen.width / 32))
                        color: "white"
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        text: {
                            const revision = root.subtitleRevision
                            return root.subtitleName.length ? root.host.subtitleAt(player.position) : ""
                        }
                        Accessible.name: text
                    }
                }
            }
            ColumnLayout {
                visible: root.queueVisible && !root.full
                Layout.fillWidth: true
                Layout.fillHeight: root.wide
                Layout.preferredWidth: root.wide ? 260 : -1
                Layout.preferredHeight: root.wide ? -1 : 112
                spacing: 4
                MallowLabel {
                    theme: root.theme
                    text: qsTr("재생 목록 · %1개").arg(root.queue.length)
                    Layout.fillWidth: true
                    font.bold: true
                }
                ListView {
                    id: list
                    objectName: "videoQueue"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: root.queue
                    ScrollBar.vertical: ScrollBar {}
                    delegate: RowLayout {
                        id: row
                        required property int index
                        required property var modelData
                        width: list.width
                        height: implicitHeight
                        MallowButton {
                            theme: root.theme
                            objectName: "videoPlay" + row.index
                            Layout.fillWidth: true
                            Layout.preferredWidth: 48
                            text: row.modelData.name
                            Accessible.name: qsTr("재생: %1").arg(row.modelData.name)
                            primary: row.index === root.currentIndex
                            onClicked: root.playIndex(row.index)
                        }
                        MallowButton {
                            theme: root.theme
                            text: "×"
                            Accessible.name: qsTr("목록에서 제거: %1").arg(row.modelData.name)
                            onClicked: root.removeIndex(row.index)
                        }
                    }
                }
            }
        }

        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: text.length > 0
            text: root.statusText || (player.mediaStatus === MediaPlayer.LoadingMedia ? qsTr("불러오는 중…") : "")
            textFormat: Text.PlainText
            objectName: "videoStatus"
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                text: root.timeText(player.position)
                font.pixelSize: root.theme.caption
            }
            Slider {
                id: timeline
                objectName: "videoTimeline"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                enabled: root.loaded && player.seekable && player.duration > 0
                from: 0
                to: Math.max(1, player.duration)
                value: player.position
                onMoved: if (enabled) player.position = Math.round(value)
                Accessible.name: qsTr("재생 위치")
            }
            MallowLabel {
                theme: root.theme
                text: root.timeText(player.duration)
                font.pixelSize: root.theme.caption
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: root.width >= 640 ? 6 : 3
            columnSpacing: 4
            rowSpacing: 4
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: qsTr("이전")
                enabled: root.currentIndex > 0
                onClicked: root.playIndex(root.currentIndex - 1)
            }
            MallowButton {
                theme: root.theme
                objectName: "videoPlayPause"
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                primary: true
                text: player.playing ? qsTr("일시정지") : qsTr("재생")
                Accessible.name: player.playing ? qsTr("일시 정지") : qsTr("재생")
                onClicked: root.togglePlay()
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: qsTr("다음")
                enabled: root.currentIndex >= 0 && root.currentIndex + 1 < root.queue.length
                onClicked: root.playIndex(root.currentIndex + 1)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: "−10s"
                enabled: timeline.enabled
                Accessible.name: qsTr("10초 뒤로 이동")
                onClicked: root.seek(-10000)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: "+10s"
                enabled: timeline.enabled
                Accessible.name: qsTr("10초 앞으로 이동")
                onClicked: root.seek(10000)
            }
            MallowButton {
                theme: root.theme
                objectName: "videoFullscreen"
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: root.full ? qsTr("창 모드") : qsTr("전체화면")
                onClicked: root.toggleFull()
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: root.width >= 640 ? 4 : 2
            columnSpacing: 4
            rowSpacing: 4
            MallowButton {
                theme: root.theme
                objectName: "videoSpeed"
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: root.speeds[root.speedIndex] + "×"
                Accessible.name: qsTr("재생 속도 %1배 · 변경").arg(root.speeds[root.speedIndex])
                onClicked: root.speedIndex = (root.speedIndex + 1) % root.speeds.length
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: root.subtitleName.length ? qsTr("SRT 끄기")
                    : player.activeSubtitleTrack < 0 ? qsTr("자막 끔") : qsTr("자막 %1").arg(player.activeSubtitleTrack + 1)
                objectName: "videoSubtitleToggle"
                enabled: root.loaded && (root.subtitleName.length > 0 || player.subtitleTracks.length > 0)
                Accessible.name: root.subtitleName.length ? qsTr("외부 자막 끄기") : qsTr("내장 자막 전환")
                onClicked: root.cycleSubtitle()
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: qsTr("SRT 열기")
                enabled: root.loaded
                onClicked: { subtitleDialog.targetGeneration = root.generation; subtitleDialog.open() }
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton {
                    theme: root.theme
                    text: audio.muted ? qsTr("음소거") : qsTr("소리")
                    Accessible.name: audio.muted ? qsTr("음소거 해제") : qsTr("음소거")
                    onClicked: audio.muted = !audio.muted
                }
                Slider {
                    Layout.fillWidth: true
                    Layout.minimumHeight: root.theme.target
                    Layout.minimumWidth: 48
                    from: 0
                    to: 1
                    value: audio.volume
                    onMoved: audio.volume = value
                    Accessible.name: qsTr("볼륨")
                    objectName: "videoVolume"
                }
            }
        }
    }
}
