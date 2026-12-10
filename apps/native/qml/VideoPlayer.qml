import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtQuick.Dialogs as NativeDialogs
import QtMultimedia
import "VideoReview.js" as Review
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
    property int navigationEpoch: 0
    onQueueChanged: cancelNavigation()
    onAutoNextChanged: cancelNavigation()
    onLoopActiveChanged: if (loopActive) cancelNavigation()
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
    property double loopStart: -1
    property double loopEnd: -1
    property bool loopPending: false
    property int subtitleDelay: 0
    property var markers: []
    property double markerRevision: 0
    onMarkersChanged: markerRevision += 1
    property int fitMode: 0
    property bool autoNext: true
    property int subtitleSizeOffset: 0
    readonly property bool loopActive: loaded && player.seekable && Review.validLoop(loopStart, loopEnd, player.duration)
    readonly property string currentName: loaded && currentIndex < queue.length ? queue[currentIndex].name : ""

    function clearLoop() {
        loopStart = -1
        loopEnd = -1
        loopPending = false
        loopTimeout.stop()
    }
    function markStart() {
        if (!loaded || !player.seekable || !Review.validPosition(player.position, player.duration)) return
        cancelNavigation()
        clearLoop()
        loopStart = player.position
        statusText = ""
    }
    function markEnd() {
        if (!loaded || !player.seekable || !Review.validLoop(loopStart, player.position, player.duration)) {
            statusText = qsTr("B는 A보다 0.5초 이상 뒤에 지정하세요.")
            return
        }
        loopEnd = player.position
        statusText = ""
        restartLoop(false)
    }
    function restartLoop(resume) {
        if (!loopActive || loopPending) return
        loopPending = true
        loopTimeout.restart()
        player.position = loopStart
        if (resume) player.play()
    }
    function seekTo(position) {
        if (!loaded || !player.seekable) return
        cancelNavigation()
        const target = Math.round(Math.max(0, Math.min(player.duration, position)))
        if (loopActive && Review.outside(target, loopStart, loopEnd, player.duration)) clearLoop()
        player.position = target
    }
    function changeSubtitleDelay(delta) {
        if (subtitleName.length) subtitleDelay = Review.changeDelay(subtitleDelay, delta)
    }
    function resetSubtitles() {
        subtitleDelay = 0
        host.clearSubtitles()
        subtitleName = ""
        subtitleRevision += 1
        player.activeSubtitleTrack = -1
    }
    function clearReviewDraft() {
        markerLabel.clear()
        timecodeField.clear()
    }
    function addReviewMarker() {
        if (!loaded || !player.seekable || markerLabel.inputMethodComposing || !markerLabel.text.trim()) return
        const next = Review.insertMarker(markers, player.position, player.duration, markerLabel.text)
        if (next) {
            markers = next
            markerLabel.clear()
            statusText = ""
        } else statusText = qsTr("중복 위치 또는 마커 한도(128개)를 확인하세요.")
    }
    function markerActionIntent(marker, action) {
        if (!loaded || !reviewDialog.visible || reviewDialog.composing
                || (action === "seek" && (!player.seekable || !marker
                    || !Review.validPosition(marker.position, player.duration)))) return null
        return Review.markerIntent(markers, marker, generation, markerRevision, action)
    }
    function applyMarkerAction(expected, marker, action) {
        const current = markerActionIntent(marker, action)
        if (!Review.sameMarkerIntent(expected, current)) return false
        if (action === "seek") seekTo(current.position)
        else markers = markers.filter(m => m.position !== current.position || m.label !== current.label)
        return true
    }
    function adjacentReviewMarker(direction) {
        return loaded && player.seekable && reviewDialog.visible && !reviewDialog.composing
            ? Review.adjacentMarker(markers, player.position, player.duration, direction) : null
    }
    function stepReviewMarker(direction) {
        const marker = adjacentReviewMarker(direction)
        return applyMarkerAction(markerActionIntent(marker, "seek"), marker, "seek")
    }
    function markerCopyIntent() {
        return loaded && reviewDialog.visible && !reviewDialog.composing
            ? {generation:generation,index:currentIndex,text:Review.markerReport(currentName, markers)} : null
    }
    function copyReviewMarkers(expected) {
        const current = markerCopyIntent()
        if (!Review.sameMarkerReport(expected, current)) return false
        if (!host.copyVideoReviewText(current.text)) {
            statusText = qsTr("검토 마커를 복사하지 못했습니다.")
            return false
        }
        statusText = qsTr("검토 마커를 복사했습니다.")
        return true
    }
    function seekReviewTimecode() {
        if (!loaded || !player.seekable || timecodeField.inputMethodComposing) return
        const ms = Review.parseTimecode(timecodeField.text, player.duration)
        if (ms >= 0) {
            seekTo(ms)
            statusText = ""
        } else statusText = qsTr("영상 범위 안의 HH:MM:SS.mmm 값을 입력하세요.")
    }
    function unload() {
        cancelNavigation()
        generation += 1
        clearReviewDraft()
        markers = []
        clearLoop()
        currentIndex = -1
        player.stop()
        player.source = ""
        output.clearOutput()
        resetSubtitles()
    }
    function cancelNavigation() {
        navigationEpoch += 1
    }
    function queueActionIntent(index, path, action) {
        if (!Number.isInteger(index) || index < 0 || index >= queue.length
                || typeof path !== "string" || !path || queue[index].path !== path
                || (action !== "play" && action !== "remove")) return null
        return {index, path, action, generation, epoch: navigationEpoch}
    }
    function applyQueueAction(expected, index, path, action) {
        const current = queueActionIntent(index, path, action)
        if (!expected || !current || expected.index !== current.index || expected.path !== current.path
                || expected.action !== current.action || expected.generation !== current.generation
                || expected.epoch !== current.epoch) return false
        if (action === "play") return playIndex(index)
        removeIndex(index)
        return true
    }
    function playIndex(index) {
        cancelNavigation()
        return tryPlayIndex(index, false)
    }
    function tryPlayIndex(index, silent) {
        const result = host.videoSource(index)
        if (!result.ok) {
            if (!silent) statusText = result.error
            return false
        }
        generation += 1
        clearReviewDraft()
        markers = []
        clearLoop()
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
    // A navigation gesture owns the observed queue and current clip. Check
    // one candidate per event-loop turn after a failure, never wrap or remove
    // entries, and never reinterpret an explicit row activation.
    function step(direction, automatic) {
        if (direction !== 1 && direction !== -1) return false
        cancelNavigation()
        const entries = queue.map(row => row.path)
        if (automatic && (!autoNext || loopActive || reviewDialog.visible
                || player.mediaStatus !== MediaPlayer.EndOfMedia)) return false
        const index = currentIndex + direction
        if (index < 0 || index >= entries.length) return false
        advanceNavigation(navigationEpoch, generation, entries, index, direction, automatic === true, 0)
        return true
    }
    function advanceNavigation(epoch, clip, entries, index, direction, automatic, skipped) {
        if (epoch !== navigationEpoch || clip !== generation || entries.length !== queue.length
                || (automatic && (!autoNext || loopActive || reviewDialog.visible
                    || player.mediaStatus !== MediaPlayer.EndOfMedia))) return
        if (index < 0 || index >= entries.length) {
            statusText = qsTr("재생할 수 있는 영상이 없습니다. 파일을 다시 선택하세요.")
            return
        }
        if (queue[index].path !== entries[index]) return
        if (tryPlayIndex(index, true)) {
            if (skipped) statusText = qsTr("읽을 수 없는 영상 %1개를 건너뛰었습니다.").arg(skipped)
            return
        }
        Qt.callLater(() => advanceNavigation(epoch, clip, entries, index + direction, direction, automatic, skipped + 1))
    }
    function addFiles(urls) {
        cancelNavigation()
        const result = host.addVideoFiles(Array.from(urls))
        if (!result.ok) { statusText = result.error; return }
        statusText = ""
        if (loaded && result.refreshed.includes(currentIndex)) {
            // Do not silently resume a different version of the playing file.
            unload()
            statusText = qsTr("영상이 갱신되었습니다. 목록에서 다시 재생하세요.")
            return
        }
        if (!loaded && queue.length) step(1, false)
    }
    function removeIndex(index) {
        if (index < 0 || index >= queue.length) return
        cancelNavigation()
        if (index === currentIndex) unload()
        else if (index < currentIndex) currentIndex -= 1
        host.removeVideo(index)
        statusText = ""
    }
    function togglePlay() {
        cancelNavigation()
        if (!loaded) { if (queue.length) step(1, false); else openDialog.open(); return }
        if (player.playing) player.pause()
        else if (player.mediaStatus === MediaPlayer.InvalidMedia) playIndex(currentIndex)
        else if (player.mediaStatus === MediaPlayer.EndOfMedia) {
            if (loopActive) { restartLoop(true); return }
            generation += 1
            statusText = ""
            if (player.seekable) player.position = 0
            player.play()
        } else {
            if (loopActive && Review.outside(player.position, loopStart, loopEnd, player.duration)) restartLoop(false)
            player.play()
        }
    }
    function seek(delta) {
        seekTo(player.position + delta)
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
    function timeText(ms, precise = false) {
        const seconds = Math.max(0, Math.floor(ms / 1000))
        const pad = n => String(n).padStart(2, "0")
        return pad(Math.floor(seconds / 3600)) + ":" + pad(Math.floor(seconds / 60) % 60) + ":" + pad(seconds % 60)
            + (precise ? "." + String(Math.floor(Math.max(0, ms) % 1000)).padStart(3, "0") : "")
    }
    function loadExternalSubtitle(url, token) {
        if (!loaded || token !== generation) return false
        const result = host.openSubtitles(url)
        if (!result.ok) { statusText = result.error; return false }
        player.activeSubtitleTrack = -1
        subtitleDelay = 0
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

    Timer {
        id: loopClock
        interval: 50
        repeat: true
        running: root.loopActive && player.playing && !root.loopPending
        onTriggered: if (Review.outside(player.position, root.loopStart, root.loopEnd, player.duration)) root.restartLoop(false)
    }
    Timer {
        id: loopTimeout
        interval: 1500
        onTriggered: {
            if (!root.loopPending) return
            root.clearLoop()
            root.statusText = qsTr("구간 이동을 확인하지 못해 반복을 해제했습니다.")
        }
    }

    NativeDialogs.FileDialog {
        id: openDialog
        title: qsTr("동영상 파일 선택")
        fileMode: NativeDialogs.FileDialog.OpenFiles
        nameFilters: [qsTr("동영상 (*.mp4 *.m4v *.mkv *.webm *.mov *.avi *.mpeg *.mpg)"), qsTr("모든 파일 (*)")]
        onAccepted: root.addFiles(selectedFiles)
    }
    NativeDialogs.FileDialog {
        id: subtitleDialog
        title: qsTr("UTF-8 외부 자막 선택 · 평문")
        fileMode: NativeDialogs.FileDialog.OpenFile
        nameFilters: [qsTr("외부 자막 (*.srt *.vtt)")]
        property int targetGeneration: -1
        onAccepted: root.loadExternalSubtitle(selectedFile, targetGeneration)
    }
    MediaPlayer {
        id: player
        objectName: "videoPlayer"
        audioOutput: AudioOutput { id: audio; volume: 0.6 }
        videoOutput: output
        playbackRate: root.speeds[root.speedIndex]
        onPositionChanged: {
            if (root.loopPending && root.loopActive && Review.validPosition(player.position, player.duration)
                    && !Review.outside(player.position, root.loopStart, root.loopEnd, player.duration)) {
                root.loopPending = false
                loopTimeout.stop()
            }
        }
        onSeekableChanged: if (!player.seekable) root.clearLoop()
        onDurationChanged: if (root.loopEnd >= 0 && !Review.validLoop(root.loopStart, root.loopEnd, player.duration)) root.clearLoop()
        onErrorOccurred: (error, message) => {
            root.clearLoop()
            if (root.loaded) root.statusText = qsTr("재생하지 못했습니다: %1").arg(message)
        }
        onMediaStatusChanged: {
            if (player.mediaStatus !== MediaPlayer.EndOfMedia || !root.loaded) return
            const token = root.generation, epoch = root.navigationEpoch
            Qt.callLater(() => {
                if (token !== root.generation || epoch !== root.navigationEpoch
                        || player.mediaStatus !== MediaPlayer.EndOfMedia) return
                const action = Review.endAction(root.loopActive, root.autoNext,
                    root.currentIndex + 1 < root.queue.length, reviewDialog.visible)
                if (action === "loop") root.restartLoop(true)
                else if (action === "next") root.step(1, true)
                else if (action === "hold")
                    root.statusText = qsTr("검토 중인 영상의 재생이 끝났습니다. 검토를 닫고 다음 영상을 선택할 수 있습니다.")
                else root.statusText = root.autoNext ? qsTr("재생 목록이 끝났습니다.") : qsTr("재생이 끝났습니다.")
            })
        }
    }

    Dialog {
        id: reviewDialog
        objectName: "videoReviewDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(480, parent.width - 16)
        height: Math.min(640, parent.height - 16)
        padding: 10
        title: qsTr("재생 검토 도구")
        modal: true
        readonly property bool composing: markerLabel.inputMethodComposing || timecodeField.inputMethodComposing
        closePolicy: composing ? Popup.NoAutoClose : Popup.CloseOnEscape
        onVisibleChanged: if (visible) root.cancelNavigation()
        onClosed: if (root.visible) reviewButton.forceActiveFocus()
        background: Rectangle {
            color: root.theme.window
            radius: root.theme.radius
            border.color: root.theme.tint
        }
        header: MallowLabel {
            theme: root.theme
            heading: true
            padding: 10
            text: reviewDialog.title
        }
        contentItem: ScrollView {
            id: reviewScroll
            objectName: "videoReviewScroll"
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: reviewScroll.availableWidth
                spacing: 6
                MallowLabel {
                    theme: root.theme
                    heading: true
                    Layout.fillWidth: true
                    text: qsTr("A–B 구간 반복")
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("현재 %1\nA %2 · B %3").arg(root.timeText(player.position, true))
                        .arg(root.loopStart < 0 ? "—" : root.timeText(root.loopStart, true))
                        .arg(root.loopEnd < 0 ? "—" : root.timeText(root.loopEnd, true))
                }
                Slider {
                    objectName: "videoReviewTimeline"
                    Layout.fillWidth: true
                    Layout.minimumHeight: root.theme.target
                    enabled: root.loaded && player.seekable && player.duration > 0
                    from: 0
                    to: Math.max(1, player.duration)
                    value: player.position
                    onMoved: if (enabled) root.seekTo(value)
                    Accessible.name: qsTr("검토 중 재생 위치")
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        objectName: "videoReviewBack"
                        text: "−0.5s"
                        Layout.fillWidth: true
                        enabled: root.loaded && player.seekable
                        Accessible.name: qsTr("0.5초 뒤로 이동")
                        onClicked: root.seek(-500)
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoReviewPlay"
                        text: player.playing ? qsTr("일시정지") : qsTr("재생")
                        Layout.fillWidth: true
                        enabled: root.loaded
                        onClicked: root.togglePlay()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoReviewForward"
                        text: "+0.5s"
                        Layout.fillWidth: true
                        enabled: root.loaded && player.seekable
                        Accessible.name: qsTr("0.5초 앞으로 이동")
                        onClicked: root.seek(500)
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        objectName: "videoMarkA"
                        Layout.fillWidth: true
                        text: qsTr("A 지정")
                        enabled: root.loaded && player.seekable
                        onClicked: root.markStart()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoMarkB"
                        Layout.fillWidth: true
                        text: qsTr("B 지정")
                        enabled: root.loaded && player.seekable && root.loopStart >= 0
                        onClicked: root.markEnd()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoClearLoop"
                        Layout.fillWidth: true
                        text: qsTr("해제")
                        enabled: root.loopStart >= 0
                        onClicked: root.clearLoop()
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.statusText.length > 0
                    text: root.statusText
                    textFormat: Text.PlainText
                }
                MallowLabel { theme: root.theme; heading: true; Layout.fillWidth: true; text: qsTr("검토 마커 · 현재 영상에서만 유지") }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: markerLabel
                        objectName: "videoMarkerLabel"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 80
                        placeholderText: qsTr("검토 메모")
                        Accessible.name: placeholderText
                        onAccepted: root.addReviewMarker()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoAddMarker"
                        text: qsTr("마커 추가")
                        enabled: root.loaded && player.seekable && !markerLabel.inputMethodComposing && !!markerLabel.text.trim()
                        onClicked: root.addReviewMarker()
                    }
                }
                MallowButton {
                    theme: root.theme
                    objectName: "videoCopyMarkers"
                    Layout.fillWidth: true
                    text: qsTr("검토 마커 %1개 복사").arg(root.markers.length)
                    Accessible.description: qsTr("현재 영상 이름과 타임코드, 메모를 클립보드에 복사합니다.")
                    enabled: root.loaded && root.markers.length > 0 && !reviewDialog.composing
                    property var heldReport: undefined
                    onPressed: heldReport = root.markerCopyIntent()
                    onCanceled: heldReport = undefined
                    onClicked: {
                        const expected = heldReport === undefined ? root.markerCopyIntent() : heldReport
                        heldReport = undefined
                        root.copyReviewMarkers(expected)
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        objectName: "videoPreviousMarker"
                        Layout.fillWidth: true
                        text: qsTr("이전 마커")
                        enabled: !!root.adjacentReviewMarker(-1)
                        property var heldMarker: undefined
                        onPressed: heldMarker = root.markerActionIntent(root.adjacentReviewMarker(-1), "seek")
                        onCanceled: heldMarker = undefined
                        onClicked: {
                            const marker = root.adjacentReviewMarker(-1)
                            const expected = heldMarker === undefined ? root.markerActionIntent(marker, "seek") : heldMarker
                            heldMarker = undefined
                            root.applyMarkerAction(expected, marker, "seek")
                        }
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoNextMarker"
                        Layout.fillWidth: true
                        text: qsTr("다음 마커")
                        enabled: !!root.adjacentReviewMarker(1)
                        property var heldMarker: undefined
                        onPressed: heldMarker = root.markerActionIntent(root.adjacentReviewMarker(1), "seek")
                        onCanceled: heldMarker = undefined
                        onClicked: {
                            const marker = root.adjacentReviewMarker(1)
                            const expected = heldMarker === undefined ? root.markerActionIntent(marker, "seek") : heldMarker
                            heldMarker = undefined
                            root.applyMarkerAction(expected, marker, "seek")
                        }
                    }
                }
                Repeater {
                    model: root.markers
                    delegate: RowLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        MallowButton {
                            theme: root.theme
                            Layout.fillWidth: true
                            text: root.timeText(modelData.position, true) + " · " + modelData.label
                            enabled: !!root.markerActionIntent(modelData, "seek")
                            property var heldMarker: undefined
                            onPressed: heldMarker = root.markerActionIntent(modelData, "seek")
                            onCanceled: heldMarker = undefined
                            onClicked: {
                                const expected = heldMarker === undefined ? root.markerActionIntent(modelData, "seek") : heldMarker
                                heldMarker = undefined
                                root.applyMarkerAction(expected, modelData, "seek")
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            text: "×"
                            Accessible.name: qsTr("마커 삭제")
                            enabled: !!root.markerActionIntent(modelData, "remove")
                            property var heldMarker: undefined
                            onPressed: heldMarker = root.markerActionIntent(modelData, "remove")
                            onCanceled: heldMarker = undefined
                            onClicked: {
                                const expected = heldMarker === undefined ? root.markerActionIntent(modelData, "remove") : heldMarker
                                heldMarker = undefined
                                root.applyMarkerAction(expected, modelData, "remove")
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: timecodeField
                        objectName: "videoTimecodeField"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 16
                        placeholderText: "00:01:23.500"
                        Accessible.name: qsTr("이동할 타임코드")
                        onAccepted: root.seekReviewTimecode()
                    }
                    MallowButton {
                        theme: root.theme
                        text: qsTr("이동")
                        enabled: root.loaded && player.seekable && !timecodeField.inputMethodComposing
                        onClicked: root.seekReviewTimecode()
                    }
                }
                MallowButton {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.fitMode === 0 ? qsTr("화면: 맞춤") : root.fitMode === 1 ? qsTr("화면: 채우기") : qsTr("화면: 늘이기")
                    onClicked: root.fitMode = (root.fitMode + 1) % 3
                }
                MallowSwitch {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("자동 다음 영상")
                    Accessible.description: qsTr("검토 도구를 열어 둔 동안에는 현재 영상을 유지합니다.")
                    checked: root.autoNext
                    onToggled: root.autoNext = checked
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("검토 도구를 열어 둔 동안에는 영상이 끝나도 다음 영상으로 넘어가지 않습니다.")
                    font.pixelSize: root.theme.caption
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton { theme: root.theme; text: "A−"; Accessible.name: qsTr("외부 자막 축소"); enabled: root.subtitleSizeOffset > -12; onClicked: root.subtitleSizeOffset -= 2 }
                    MallowLabel { theme: root.theme; Layout.fillWidth: true; text: qsTr("외부 자막 크기"); horizontalAlignment: Text.AlignHCenter }
                    MallowButton { theme: root.theme; text: "A+"; Accessible.name: qsTr("외부 자막 확대"); enabled: root.subtitleSizeOffset < 16; onClicked: root.subtitleSizeOffset += 2 }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    heading: true
                    text: qsTr("외부 자막 싱크")
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.subtitleName.length ? qsTr("%1초 · 양수는 늦게 표시").arg((root.subtitleDelay / 1000).toFixed(1))
                        : qsTr("외부 자막(SRT·VTT)을 먼저 여세요.")
                    objectName: "videoSubtitleDelayText"
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        objectName: "videoDelayEarlier"
                        text: "−0.5s"
                        Layout.fillWidth: true
                        enabled: !!root.subtitleName.length && root.subtitleDelay > -10000
                        Accessible.name: qsTr("자막 0.5초 앞당기기")
                        onClicked: root.changeSubtitleDelay(-500)
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoDelayReset"
                        text: qsTr("초기화")
                        Layout.fillWidth: true
                        enabled: !!root.subtitleName.length && root.subtitleDelay !== 0
                        onClicked: root.subtitleDelay = 0
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "videoDelayLater"
                        text: "+0.5s"
                        Layout.fillWidth: true
                        enabled: !!root.subtitleName.length && root.subtitleDelay < 10000
                        Accessible.name: qsTr("자막 0.5초 늦추기")
                        onClicked: root.changeSubtitleDelay(500)
                    }
                }
                MallowButton {
                    theme: root.theme
                    objectName: "videoAudioTrack"
                    Layout.fillWidth: true
                    enabled: root.loaded && player.audioTracks.length > 1
                    text: player.audioTracks.length ? qsTr("오디오 %1 / %2")
                        .arg(player.activeAudioTrack + 1).arg(player.audioTracks.length) : qsTr("오디오 트랙 없음")
                    Accessible.name: qsTr("오디오 트랙 전환: %1").arg(text)
                    onClicked: player.activeAudioTrack = (player.activeAudioTrack + 1) % player.audioTracks.length
                }
            }
        }
        footer: MallowButton {
            theme: root.theme
            text: qsTr("닫기")
            objectName: "videoCloseReview"
            enabled: !reviewDialog.composing
            onClicked: reviewDialog.close()
        }
    }

    Shortcut {
        sequences: [StandardKey.Open]
        enabled: !openDialog.visible && !subtitleDialog.visible && !reviewDialog.visible
        onActivated: openDialog.open()
    }
    Shortcut {
        sequence: "K"
        enabled: !openDialog.visible && !subtitleDialog.visible && !reviewDialog.visible
        onActivated: root.togglePlay()
    }
    Shortcut {
        sequence: "F"
        enabled: !openDialog.visible && !subtitleDialog.visible && !reviewDialog.visible
        onActivated: root.toggleFull()
    }
    Shortcut {
        sequence: "Escape"
        enabled: root.full && !openDialog.visible && !subtitleDialog.visible && !reviewDialog.visible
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
                    fillMode: root.fitMode === 1 ? VideoOutput.PreserveAspectCrop : root.fitMode === 2 ? VideoOutput.Stretch : VideoOutput.PreserveAspectFit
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
                    height: Math.max(0, Math.min(parent.height - 24, subtitle.implicitHeight + 12))
                    clip: true
                    radius: 6
                    color: "#D9000000"
                    visible: root.loaded && root.subtitleName.length > 0 && subtitle.text.length > 0
                    Text {
                        id: subtitle
                        objectName: "videoExternalSubtitle"
                        maximumLineCount: Math.max(1, Math.floor((screen.height - 36) / (font.pixelSize * 1.25)))
                        elide: Text.ElideRight
                        anchors.fill: parent
                        anchors.margins: 6
                        horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: Math.max(12, Math.min(48, screen.width / 32 + root.subtitleSizeOffset))
                        color: "white"
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        text: {
                            const revision = root.subtitleRevision
                            return root.subtitleName.length ? root.host.subtitleAt(Review.subtitlePosition(player.position, root.subtitleDelay)) : ""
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
                            property var heldQueue: undefined
                            onPressed: heldQueue = root.queueActionIntent(row.index, row.modelData.path, "play")
                            onCanceled: heldQueue = undefined
                            onClicked: {
                                const expected = heldQueue === undefined
                                    ? root.queueActionIntent(row.index, row.modelData.path, "play") : heldQueue
                                heldQueue = undefined
                                root.applyQueueAction(expected, row.index, row.modelData.path, "play")
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            text: "×"
                            Accessible.name: qsTr("목록에서 제거: %1").arg(row.modelData.name)
                            property var heldQueue: undefined
                            onPressed: heldQueue = root.queueActionIntent(row.index, row.modelData.path, "remove")
                            onCanceled: heldQueue = undefined
                            onClicked: {
                                const expected = heldQueue === undefined
                                    ? root.queueActionIntent(row.index, row.modelData.path, "remove") : heldQueue
                                heldQueue = undefined
                                root.applyQueueAction(expected, row.index, row.modelData.path, "remove")
                            }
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
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.loopStart >= 0
            text: qsTr("A %1 · B %2").arg(root.timeText(root.loopStart, true)).arg(root.loopActive ? root.timeText(root.loopEnd, true) : qsTr("미지정"))
            objectName: "videoLoopSummary"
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
                onMoved: if (enabled) root.seekTo(value)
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
                onClicked: root.step(-1, false)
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
                onClicked: root.step(1, false)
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
            columns: root.width >= 760 ? 5 : 2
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
                text: root.subtitleName.length ? qsTr("외부 끄기")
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
                text: qsTr("자막 열기")
                Accessible.description: qsTr("UTF-8 SRT와 평문 WebVTT 자막을 지원합니다.")
                enabled: root.loaded
                onClicked: { subtitleDialog.targetGeneration = root.generation; subtitleDialog.open() }
            }
            MallowButton {
                theme: root.theme
                id: reviewButton
                objectName: "videoReview"
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                text: qsTr("검토 도구")
                enabled: root.loaded
                onClicked: reviewDialog.open()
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
