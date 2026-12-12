import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import QtMultimedia
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 음악")
    width: 1000
    height: 740
    minimumHeight: 540
    readonly property var tracks: host.musicRows
    readonly property bool libraryReady: host.musicAvailable && !host.musicBusy && !host.musicRefreshRequired
    property string artist: ""
    property string album: ""
    property string query: ""
    property bool showQueue: false
    property string repeatMode: "off"
    property var queue: []
    property string currentId: ""
    property int generation: 0
    property int navigationEpoch: 0
    property url artwork: ""
    property string playbackMessage: ""
    property string removeId: ""
    readonly property var playlists: host.musicPlaylists
    onPlaylistsChanged: if (playlistDialog && playlistDialog.visible && playlistDialog.selectedId
        && !playlistById(playlists, playlistDialog.selectedId)) playlistDialog.selectedId = ""
    readonly property bool wide: width >= 780
    readonly property var artists: [...new Set(tracks.map(t => t.artist).filter(t => t))]
    readonly property var albums: [...new Set(tracks.filter(t => !artist || t.artist === artist).map(t => t.album).filter(t => t))]
    // One lazy search cache per library observation, never per query.
    readonly property var searchIndex: ({tracks: tracks, keys: []})
    readonly property var filtered: filterTracks(searchIndex, artist, album, query)
    readonly property bool filtersActive: !!artist || !!album || query.trim().length > 0
    readonly property var trackIndex: {
        const byId = ({})
        for (const track of tracks) byId[track.id] = track
        return byId
    }
    readonly property var current: trackIndex[currentId] || ({})
    readonly property var visibleTracks: showQueue ? queue.map(id => trackIndex[id]).filter(t => t) : filtered
    readonly property int queueIndex: queue.indexOf(currentId)

    // A playlist selector is a stable ID, not a row index in a refreshed list.
    function playlistById(rows, id) {
        if (!id) return null
        const matches = rows.filter(row => row && row.id === id)
        return matches.length === 1 ? matches[0] : null
    }
    function playlistIntent(row) {
        if (!row || !row.id || typeof row.name !== "string" || !Array.isArray(row.trackIds)) return null
        return {id:row.id, name:row.name, trackIds:row.trackIds.slice()}
    }
    function samePlaylistIntent(a, b) {
        return !!a && !!b && a.id === b.id && a.name === b.name
            && a.trackIds.length === b.trackIds.length
            && a.trackIds.every((id,i) => id === b.trackIds[i])
    }
    function playlistLoadIntent() {
        if (!playlistDialog.visible || host.musicBusy || host.musicRefreshRequired || playlistName.inputMethodComposing
                || playlistDialog.deleteId) return null
        return playlistIntent(playlistById(playlists, playlistDialog.selectedId))
    }
    function loadPlaylist(expected) {
        const current = playlistLoadIntent()
        if (!samePlaylistIntent(expected, current)) return false
        if (currentId && !current.trackIds.includes(currentId)) unload()
        queue = current.trackIds.slice()
        showQueue = true
        playlistDialog.close()
        return true
    }

    function filterTracks(index, artist, album, query) {
        const needle = query.normalize("NFC").toLowerCase().trim()
        if (needle.includes("\u0000")) return []
        if (!needle && !artist && !album) return index.tracks
        const terms = musicSearchTerms(needle)
        const last = index.last
        // A new filter may reuse the previous candidates only when every
        // old constraint is implied. Quotes and initials are distinct modes.
        const narrower = last && (!last.artist || last.artist === artist)
            && (!last.album || last.album === album)
            && last.terms.every(old => terms.some(term => !!old.initial === !!term.initial
                && term.text.includes(old.text)))
        if (narrower && artist === last.artist && album === last.album
                && terms.length === last.terms.length && terms.every((term, i) =>
                    term.text === last.terms[i].text && term.initial === last.terms[i].initial))
            return last.rows
        const candidates = narrower ? last.indices : null
        const count = candidates ? candidates.length : index.tracks.length
        const result = [], indices = []
        const singleLiteral = terms.length === 1 && !terms[0].initial ? terms[0].text : ""
        for (let position = 0; position < count; ++position) {
            const i = candidates ? candidates[position] : position
            const track = index.tracks[i]
            if ((artist && track.artist !== artist) || (album && track.album !== album)) continue
            if (terms.length) {
                let key = index.keys[i]
                if (key === undefined) {
                    // A boundary cannot manufacture a quoted phrase or join
                    // Korean initials across unrelated metadata fields.
                    key = [track.title, track.artist, track.album].join("\u0000").normalize("NFC").toLowerCase()
                    index.keys[i] = key
                }
                if (singleLiteral ? !key.includes(singleLiteral) : !matchesMusicTerms(index, i, key, terms)) continue
            }
            result.push(track)
            indices.push(i)
        }
        index.last = {artist:artist, album:album, terms:terms, indices:indices, rows:result}
        return result
    }
    function musicSearchTerms(needle) {
        if (!needle) return []
        if (needle.length > 2 && needle.startsWith('"') && needle.endsWith('"'))
            return [{text:needle.slice(1,-1), initial:""}]
        if (!/\s/.test(needle)) return [musicSearchTerm(needle)]
        return [...new Set(needle.split(/\s+/))].map(musicSearchTerm).sort((a,b) => Number(!!a.initial)-Number(!!b.initial)
                    || b.text.length-a.text.length || (a.text < b.text ? -1 : a.text > b.text ? 1 : 0))
    }
    function musicSearchTerm(text) {
        return {text:text, initial:/^[ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ\u1100-\u1112]+$/.test(text)
            ? musicInitialKey(text) : ""}
    }
    function musicInitialKey(key) {
        const initials = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
        return key.replace(/[가-힣\u1100-\u1112]/g, ch => {
            const code = ch.charCodeAt(0)
            return initials[code >= 0xac00 ? Math.floor((code-0xac00)/588) : code-0x1100]
        })
    }
    function matchesMusicTerms(index, i, key, terms) {
        for (const term of terms) {
            if (key.includes(term.text)) continue
            if (!term.initial) return false
            if (!index.initials) index.initials = []
            let projected = index.initials[i]
            if (projected === undefined) projected = index.initials[i] = musicInitialKey(key)
            if (!projected.includes(term.initial)) return false
        }
        return true
    }
    function playSearchResult() {
        if (!visible || !libraryReady || showQueue || search.inputMethodComposing
                || search.text !== query || !query.trim() || !filtered.length
                || openDialog.visible || folderDialog.visible || removeDialog.visible || playlistDialog.visible)
            return false
        if (!startTrack(filtered[0].id, true)) return false
        list.positionViewAtBeginning()
        return true
    }
    function handleSearchKey(event) {
        event.accepted = false
        if ((event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
                || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier
                || search.inputMethodComposing || !search.text.trim()) return
        event.accepted = true
        if (!event.isAutoRepeat) playSearchResult()
    }

    function clearFilters() {
        if (search.inputMethodComposing) return
        search.clear()
        query = ""
        artist = ""
        album = ""
        search.forceActiveFocus()
    }

    function timeText(ms) {
        const seconds = Math.max(0, Math.floor(ms / 1000))
        return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
    }

    function cancelNavigation() { navigationEpoch += 1 }

    onQueueChanged: cancelNavigation()
    onRepeatModeChanged: cancelNavigation()

    function startTrack(id, replaceQueue) {
        cancelNavigation()
        return tryTrack(id, replaceQueue, true)
    }

    function tryTrack(id, replaceQueue, reportFailure) {
        const result = host.musicSource(id)
        if (!result.ok) {
            if (reportFailure) playbackMessage = result.error
            return false
        }
        if (replaceQueue) queue = filtered.map(t => t.id)
        generation += 1
        player.stop()
        player.source = ""
        currentId = id
        artwork = result.art
        playbackMessage = ""
        player.source = result.url
        player.play()
        return true
    }

    // Snapshot a bounded route, not the library itself. Manual navigation
    // never restarts the current track; automatic repeat-all may do so last.
    function step(direction, automatic) {
        cancelNavigation()
        if ((direction !== 1 && direction !== -1) || queueIndex < 0) return
        const wrap = repeatMode === "all"
        const candidates = []
        const count = queue.length
        const maxSteps = wrap && automatic === true ? count : count - 1
        for (let offset = 1; offset <= maxSteps; ++offset) {
            let index = queueIndex + direction * offset
            if (wrap) index = (index + count) % count
            else if (index < 0 || index >= count) break
            candidates.push(queue[index])
        }
        if (!candidates.length) {
            if (automatic === true) playbackMessage = qsTr("대기열이 끝났습니다.")
            return
        }
        advanceNavigation(navigationEpoch, generation, candidates, 0)
    }

    function advanceNavigation(epoch, token, candidates, offset) {
        if (epoch !== navigationEpoch || token !== generation) return
        if (tryTrack(candidates[offset], false, false)) {
            if (offset) playbackMessage = qsTr("재생할 수 없는 %1곡을 건너뛰었습니다.").arg(offset)
            return
        }
        if (offset + 1 === candidates.length) {
            playbackMessage = qsTr("재생할 수 없는 %1곡을 확인했습니다. 파일을 다시 가져오세요.").arg(candidates.length)
            return
        }
        // Yield between filesystem checks so a new command, queue edit or
        // window closure can invalidate the remaining work.
        Qt.callLater(() => advanceNavigation(epoch, token, candidates, offset + 1))
    }
    function shuffleUpcoming() {
        const start = Math.max(0, queueIndex + 1)
        const next = queue.slice()
        for (let i = next.length - 1; i > start; --i) {
            const j = start + Math.floor(Math.random() * (i - start + 1))
            const old = next[i]; next[i] = next[j]; next[j] = old
        }
        queue = next
        playbackMessage = qsTr("다음 재생곡의 순서를 섞었습니다.")
    }
    function moveTrack(id, delta) {
        const next = queue.slice()
        const index = next.indexOf(id)
        const target = index + delta
        if (index < 0 || target < 0 || target >= next.length) return
        next.splice(index, 1)
        next.splice(target, 0, id)
        queue = next
    }
    function playNext(id) {
        if (id === currentId) return
        const next = queue.filter(value => value !== id)
        const index = next.indexOf(currentId)
        next.splice(index + 1, 0, id)
        queue = next
        playbackMessage = qsTr("다음 재생곡으로 추가했습니다.")
    }

    function togglePlay() {
        cancelNavigation()
        if (!currentId) {
            if (visibleTracks.length) startTrack(visibleTracks[0].id, !showQueue)
            else if (tracks.length) {
                showQueue = false
                search.forceActiveFocus()
            } else openDialog.open()
        } else if (player.playing) player.pause()
        else if (player.mediaStatus === MediaPlayer.InvalidMedia) startTrack(currentId, false)
        else if (player.mediaStatus === MediaPlayer.EndOfMedia) startTrack(currentId, false)
        else player.play()
    }

    function unload() {
        cancelNavigation()
        generation += 1
        currentId = ""
        player.stop()
        player.source = ""
        artwork = ""
    }

    onClosing: unload()
    onActiveChanged: if (active) host.refreshMusic()

    Connections {
        target: root.host
        function onMusicChanged() {
            if (root.artist && !root.artists.includes(root.artist)) root.artist = ""
            if (root.album && !root.albums.includes(root.album)) root.album = ""
            root.queue = root.queue.filter(id => !!root.trackIndex[id])
            if (root.currentId && !root.trackIndex[root.currentId]) root.unload()
        }
    }
    MediaPlayer {
        id: player
        objectName: "musicPlayer"
        audioOutput: AudioOutput { id: audio; volume: 0.6 }
        onErrorOccurred: (error, message) => {
            if (root.currentId) root.playbackMessage = qsTr("재생하지 못했습니다: %1").arg(message)
        }
        onMediaStatusChanged: {
            if (mediaStatus !== MediaPlayer.EndOfMedia || !root.currentId) return
            const token = root.generation
            const epoch = root.navigationEpoch
            Qt.callLater(() => {
                if (token !== root.generation || epoch !== root.navigationEpoch
                    || player.mediaStatus !== MediaPlayer.EndOfMedia) return
                if (root.repeatMode === "one") root.startTrack(root.currentId, false)
                else root.step(1, true)
            })
        }
    }
    NativeDialogs.FileDialog {
        id: openDialog
        title: qsTr("음악 파일 가져오기 · 최대 32개")
        fileMode: NativeDialogs.FileDialog.OpenFiles
        nameFilters: [qsTr("음악 (*.mp3 *.flac *.m4a *.ogg *.opus *.wav)")]
        onAccepted: root.host.importMusic(Array.from(selectedFiles))
    }
    NativeDialogs.FolderDialog {
        id: folderDialog
        title: qsTr("음악 폴더 · 바로 아래 최대 256곡")
        onAccepted: root.host.importMusicFolder(selectedFolder)
    }
    MallowConfirmDialog {
        id: removeDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width - 24)
        title: qsTr("라이브러리에서 제거")
        message: qsTr("선택한 곡을 목록에서 제거합니다. 원본 음악 파일은 삭제하지 않습니다.")
        confirmationText: qsTr("제거")
        confirmationEnabled: root.libraryReady
        onAccepted: root.host.removeMusic(root.removeId)
    }
    Dialog {
        id: playlistDialog
        objectName: "musicPlaylistDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 16)
        modal: true
        closePolicy: Popup.CloseOnEscape
        padding: 10
        property string message: ""
        property var deleteSnapshot: null
        readonly property string deleteId: deleteSnapshot ? deleteSnapshot.id : ""
        property var editSnapshot: null
        property string selectedId: ""
        readonly property var selectedRow: root.playlistById(root.playlists, selectedId)
        title: qsTr("재생 목록")
        onOpened: {
            message = ""
            deleteSnapshot = null
            editSnapshot = null
            playlistName.clear()
            selectedId = root.playlists.length ? root.playlists[0].id : ""
            playlistSelector.currentIndex = Qt.binding(() => root.playlists.findIndex(row => row.id === playlistDialog.selectedId))
        }
        background: Rectangle {
            color: root.theme.window
            radius: root.theme.radius
            border.color: root.theme.tint
        }
        header: MallowLabel {
            theme: root.theme
            heading: true
            padding: 10
            text: playlistDialog.title
        }
        contentItem: ColumnLayout {
            spacing: 6
            ComboBox {
                id: playlistSelector
                objectName: "musicPlaylistSelector"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                model: root.playlists
                textRole: "name"
                valueRole: "id"
                Accessible.name: qsTr("저장된 재생 목록")
                currentIndex: root.playlists.findIndex(row => row.id === playlistDialog.selectedId)
                onModelChanged: currentIndex = Qt.binding(() => root.playlists.findIndex(row => row.id === playlistDialog.selectedId))
                onActivated: index => {
                    const row = root.playlists[index]
                    playlistDialog.selectedId = row ? row.id : ""
                    currentIndex = Qt.binding(() => root.playlists.findIndex(row => row.id === playlistDialog.selectedId))
                    playlistDialog.deleteSnapshot = null
                    playlistDialog.editSnapshot = null
                    playlistDialog.message = ""
                    playlistName.clear()
                }
            }
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: playlistDialog.selectedRow
                    ? qsTr("%1곡 · 불러오면 현재 대기열을 바꿉니다.").arg(playlistDialog.selectedRow.trackIds.length)
                    : root.playlists.length ? qsTr("재생 목록을 선택하세요.") : qsTr("저장된 재생 목록이 없습니다.")
                textFormat: Text.PlainText
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton {
                    theme: root.theme
                    objectName: "musicLoadPlaylist"
                    text: qsTr("불러오기")
                    Layout.fillWidth: true
                    enabled: !!root.playlistLoadIntent()
                    property var heldPlaylist: undefined
                    onPressed: heldPlaylist = root.playlistLoadIntent()
                    onCanceled: heldPlaylist = undefined
                    onClicked: {
                        const expected = heldPlaylist === undefined ? root.playlistLoadIntent() : heldPlaylist
                        heldPlaylist = undefined
                        if (!root.loadPlaylist(expected))
                            playlistDialog.message = qsTr("재생 목록이 변경되었습니다. 다시 선택하세요.")
                    }
                }
                MallowButton {
                    theme: root.theme
                    objectName: "musicRemovePlaylist"
                    text: playlistDialog.deleteSnapshot ? qsTr("제거 확인") : qsTr("제거…")
                    Layout.fillWidth: true
                    enabled: (playlistDialog.deleteSnapshot !== null || !!playlistDialog.selectedRow)
                        && root.libraryReady && !playlistName.inputMethodComposing
                    onClicked: {
                        if (!playlistDialog.deleteSnapshot) {
                            const row = playlistDialog.selectedRow
                            if (!row) return
                            playlistDialog.deleteSnapshot = {id:row.id, name:row.name, trackIds:row.trackIds.slice()}
                            playlistDialog.editSnapshot = null
                            playlistDialog.message = qsTr("‘%1’ (%2곡) 목록만 제거합니다. 원본 음악은 유지됩니다.").arg(row.name).arg(row.trackIds.length)
                            return
                        }
                        const old = playlistDialog.deleteSnapshot
                        playlistDialog.deleteSnapshot = null
                        const result = root.host.removeMusicPlaylist(old.id, old.name, old.trackIds)
                        playlistDialog.message = result.ok ? qsTr("재생 목록을 제거했습니다.") : result.error
                    }
                }
            }
            MallowButton {
                theme: root.theme
                visible: playlistDialog.deleteSnapshot !== null
                Layout.fillWidth: true
                text: qsTr("제거 취소")
                onClicked: { playlistDialog.deleteSnapshot = null; playlistDialog.message = "" }
            }
            MallowField {
                id: playlistName
                objectName: "musicPlaylistName"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 80
                placeholderText: qsTr("새 재생 목록 이름")
                Accessible.name: placeholderText
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton {
                    theme: root.theme
                    text: qsTr("편집")
                    Layout.fillWidth: true
                    enabled: !!playlistDialog.selectedRow && !playlistDialog.deleteId && root.libraryReady && !playlistName.inputMethodComposing
                    onClicked: {
                        const row = playlistDialog.selectedRow
                        if (!row) return
                        playlistDialog.editSnapshot = {id:row.id, name:row.name, trackIds:row.trackIds.slice()}
                        playlistName.text = row.name
                        replaceQueue.checked = false
                    }
                }
                MallowButton {
                    theme: root.theme
                    text: qsTr("새 목록")
                    Layout.fillWidth: true
                    visible: playlistDialog.editSnapshot !== null
                    onClicked: { playlistDialog.editSnapshot = null; playlistName.clear() }
                }
            }
            CheckBox {
                id: replaceQueue
                visible: playlistDialog.editSnapshot !== null
                text: qsTr("현재 대기열로 곡 순서 교체")
                Layout.fillWidth: true
                Accessible.name: text
            }
            MallowButton {
                theme: root.theme
                objectName: "musicUpdatePlaylist"
                text: qsTr("변경 저장")
                visible: playlistDialog.editSnapshot !== null
                enabled: !!playlistName.text.trim() && !playlistName.inputMethodComposing && (!replaceQueue.checked || root.queue.length > 0) && root.libraryReady
                Layout.fillWidth: true
                onClicked: {
                    const old = playlistDialog.editSnapshot
                    if (!old) return
                    const result = root.host.updateMusicPlaylist(old.id, old.name, old.trackIds, playlistName.text, root.queue, replaceQueue.checked)
                    playlistDialog.message = result.ok ? qsTr("재생 목록을 변경했습니다.") : result.error
                    if (result.ok) { playlistDialog.editSnapshot = null; playlistName.clear() }
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "musicSavePlaylist"
                visible: playlistDialog.editSnapshot === null
                text: qsTr("현재 대기열 저장 · %1곡").arg(root.queue.length)
                Layout.fillWidth: true
                enabled: root.queue.length > 0 && playlistName.text.trim().length > 0
                    && !playlistName.inputMethodComposing && root.libraryReady && !playlistDialog.deleteId
                onClicked: {
                    const result = root.host.saveMusicPlaylist(playlistName.text, root.queue)
                    playlistDialog.message = result.ok ? qsTr("재생 목록을 저장했습니다.") : result.error
                    if (result.ok) playlistName.clear()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: root.host.musicRefreshRequired || playlistDialog.message.length > 0
                MallowLabel {
                    objectName: "musicPlaylistStatus"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: root.host.musicRefreshRequired ? root.host.musicStatus : playlistDialog.message
                    textFormat: Text.PlainText
                    Accessible.role: root.host.musicRefreshRequired ? Accessible.AlertMessage : Accessible.StaticText
                }
                MallowButton {
                    objectName: "musicPlaylistRefresh"
                    theme: root.theme
                    text: qsTr("다시 읽기")
                    visible: root.host.musicRefreshRequired
                    enabled: !root.host.musicBusy && !playlistName.inputMethodComposing
                    onClicked: if (root.host.refreshMusic()) {
                        playlistDialog.message = qsTr("목록을 다시 읽었습니다.")
                        playlistSelector.forceActiveFocus()
                    }
                }
            }
        }
        footer: MallowButton {
            theme: root.theme
            objectName: "musicClosePlaylist"
            text: qsTr("닫기")
            enabled: !playlistName.inputMethodComposing
            onClicked: playlistDialog.close()
        }
    }
    Shortcut {
        sequences: [StandardKey.Open]
        enabled: root.libraryReady && !openDialog.visible && !folderDialog.visible && !removeDialog.visible && !playlistDialog.visible
        onActivated: openDialog.open()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !openDialog.visible && !folderDialog.visible && !removeDialog.visible && !playlistDialog.visible
        onActivated: { root.showQueue = false; search.forceActiveFocus() }
    }
    Shortcut {
        sequence: "F5"
        enabled: !openDialog.visible && !folderDialog.visible && !removeDialog.visible && !playlistDialog.visible
        onActivated: root.host.refreshMusic()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("음악")
                visible: root.wide
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                objectName: "musicImport"
                text: qsTr("가져오기")
                primary: true
                enabled: root.libraryReady
                onClicked: openDialog.open()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("폴더")
                Accessible.name: qsTr("음악 폴더 가져오기")
                enabled: root.libraryReady
                onClicked: folderDialog.open()
            }
            MallowButton {
                theme: root.theme
                id: queueToggle
                objectName: "musicQueueToggle"
                text: root.showQueue ? qsTr("보관함") : qsTr("대기열")
                onClicked: root.showQueue = !root.showQueue
            }
            MallowButton {
                theme: root.theme
                objectName: "musicOpenPlaylists"
                text: qsTr("목록")
                Accessible.name: qsTr("저장된 재생 목록")
                enabled: root.host.musicAvailable && !root.host.musicBusy
                onClicked: playlistDialog.open()
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: root.wide ? 3 : 2
            visible: !root.showQueue
            columnSpacing: 6
            rowSpacing: 4
            MallowField {
                id: search
                theme: root.theme
                objectName: "musicSearch"
                Layout.columnSpan: root.wide ? 1 : 2
                Layout.fillWidth: true
                maximumLength: 120
                placeholderText: qsTr("제목·아티스트·앨범·초성")
                Accessible.name: qsTr("음악 검색")
                Accessible.description: qsTr("여러 단어와 한글 초성으로 검색합니다. 큰따옴표는 정확한 구절, Enter는 첫 검색 결과 재생입니다.")
                Keys.onPressed: event => root.handleSearchKey(event)
                onTextChanged: if (!inputMethodComposing) root.query = text
                onInputMethodComposingChanged: if (!inputMethodComposing) root.query = text
            }
            ComboBox {
                id: artistFilter
                objectName: "musicArtist"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                model: [qsTr("모든 아티스트")].concat(root.artists)
                currentIndex: Math.max(0, root.artists.indexOf(root.artist) + 1)
                Accessible.name: qsTr("아티스트 필터")
                onActivated: index => { root.artist = index > 0 ? root.artists[index - 1] : ""; root.album = "" }
            }
            ComboBox {
                objectName: "musicAlbum"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                model: [qsTr("모든 앨범")].concat(root.albums)
                currentIndex: Math.max(0, root.albums.indexOf(root.album) + 1)
                Accessible.name: qsTr("앨범 필터")
                onActivated: index => root.album = index > 0 ? root.albums[index - 1] : ""
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !root.showQueue && root.filtersActive
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                objectName: "musicSearchCount"
                text: root.filtered.length
                    ? qsTr("%1 / %2곡").arg(root.filtered.length).arg(root.tracks.length)
                        + (search.activeFocus && root.query.trim() && root.libraryReady && !search.inputMethodComposing
                            ? qsTr(" · Enter 첫 곡 재생") : "")
                    : qsTr("일치하는 곡이 없습니다")
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "musicClearFilters"
                text: qsTr("필터 초기화")
                enabled: !search.inputMethodComposing
                onClicked: root.clearFilters()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "musicShuffle"
                text: qsTr("다음 곡 섞기")
                Layout.fillWidth: true
                enabled: root.queue.length - Math.max(0, root.queueIndex + 1) > 1
                onClicked: root.shuffleUpcoming()
            }
            MallowButton {
                theme: root.theme
                objectName: "musicRepeat"
                text: root.repeatMode === "one" ? qsTr("한 곡 반복") : root.repeatMode === "all" ? qsTr("전체 반복") : qsTr("반복 없음")
                Layout.fillWidth: true
                onClicked: root.repeatMode = root.repeatMode === "off" ? "all" : root.repeatMode === "all" ? "one" : "off"
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                objectName: "musicLibraryStatus"
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                textFormat: Text.PlainText
                text: root.host.musicRefreshRequired ? root.host.musicStatus : (root.playbackMessage || root.host.musicStatus || (root.showQueue ? qsTr("대기열 %1곡").arg(root.queue.length) : qsTr("보관함 %1곡").arg(root.tracks.length)))
                maximumLineCount: 2
                elide: Text.ElideRight
                Accessible.role: root.host.musicRefreshRequired ? Accessible.AlertMessage : Accessible.StaticText
            }
            MallowButton {
                objectName: "musicRefresh"
                theme: root.theme
                text: qsTr("다시 읽기")
                visible: root.host.musicRefreshRequired
                enabled: !root.host.musicBusy && !search.inputMethodComposing
                onClicked: if (root.host.refreshMusic()) {
                    if (root.showQueue) queueToggle.forceActiveFocus()
                    else search.forceActiveFocus()
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 8
            rowSpacing: 6
            ListView {
                id: list
                objectName: "musicTrackList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 600 : -1
                clip: true
                spacing: 4
                model: root.visibleTracks
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    id: row
                    required property var modelData
                    required property int index
                    width: list.width
                    height: implicitHeight
                    spacing: 4
                    MallowButton {
                        id: trackButton
                        theme: root.theme
                        objectName: "musicTrack" + row.index
                        Layout.fillWidth: true
                        Layout.minimumHeight: 64
                        primary: row.modelData.id === root.currentId
                        text: row.modelData.title
                        Accessible.name: qsTr("재생: %1 · %2").arg(text).arg(row.modelData.artist)
                        contentItem: ColumnLayout {
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                text: row.modelData.title
                                textFormat: Text.PlainText
                                color: trackButton.contentInk
                                font.pixelSize: root.theme.body
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                text: [row.modelData.artist, row.modelData.album, root.timeText(row.modelData.duration)].filter(t => t).join(" · ")
                                textFormat: Text.PlainText
                                color: trackButton.secondaryContentInk
                                font.pixelSize: root.theme.caption
                                elide: Text.ElideRight
                            }
                        }
                        onClicked: root.startTrack(row.modelData.id, !root.showQueue)
                    }
                    MallowButton {
                        theme: root.theme
                        text: "+"
                        visible: !root.showQueue
                        enabled: !root.queue.includes(row.modelData.id)
                        Accessible.name: qsTr("대기열에 추가: %1").arg(row.modelData.title)
                        onClicked: root.queue = root.queue.concat([row.modelData.id])
                    }
                    MallowButton {
                        theme: root.theme
                        text: "…"
                        Accessible.name: qsTr("곡 작업: %1").arg(row.modelData.title)
                        onClicked: trackMenu.open()
                        Menu {
                            id: trackMenu
                            MenuItem { text: qsTr("다음에 재생"); enabled: row.modelData.id !== root.currentId; onTriggered: root.playNext(row.modelData.id) }
                            MenuItem { text: qsTr("한 칸 위로"); visible: root.showQueue; enabled: row.index > 0; onTriggered: root.moveTrack(row.modelData.id, -1) }
                            MenuItem { text: qsTr("한 칸 아래로"); visible: root.showQueue; enabled: row.index + 1 < root.queue.length; onTriggered: root.moveTrack(row.modelData.id, 1) }
                        }
                    }
                    MallowButton {
                        theme: root.theme
                        text: "×"
                        enabled: !root.host.musicBusy && (root.showQueue ? row.modelData.id !== root.currentId : root.libraryReady)
                        Accessible.name: root.showQueue ? qsTr("대기열에서 제거") : qsTr("라이브러리에서 제거")
                        onClicked: {
                            if (root.showQueue) root.queue = root.queue.filter(id => id !== row.modelData.id)
                            else { root.removeId = row.modelData.id; removeDialog.open() }
                        }
                    }
                }
            }
            MallowCard {
                theme: root.theme
                Layout.fillWidth: true
                Layout.preferredWidth: root.wide ? 300 : -1
                Layout.alignment: Qt.AlignTop
                implicitHeight: now.implicitHeight + 16
                RowLayout {
                    id: now
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 8
                    Rectangle {
                        color: root.theme.tint
                        radius: root.theme.radius
                        Layout.preferredWidth: root.wide ? 112 : 64
                        Layout.preferredHeight: root.wide ? 112 : 64
                        clip: true
                        Image {
                            id: cover
                            objectName: "musicArtwork"
                            anchors.fill: parent
                            source: root.artwork
                            fillMode: Image.PreserveAspectFit
                            cache: false
                        }
                        MallowLabel {
                            anchors.centerIn: parent
                            theme: root.theme
                            visible: cover.status !== Image.Ready
                            text: "♪"
                            font.pixelSize: 32
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        MallowLabel {
                            theme: root.theme
                            heading: true
                            text: root.current.title || qsTr("재생할 음악")
                            textFormat: Text.PlainText
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            wrapMode: Text.NoWrap
                        }
                        MallowLabel {
                            theme: root.theme
                            text: [root.current.artist, root.current.album].filter(t => t).join(" · ")
                            textFormat: Text.PlainText
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            wrapMode: Text.NoWrap
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel { theme: root.theme; text: root.timeText(player.position) }
            Slider {
                objectName: "musicTimeline"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                enabled: !!root.currentId && player.seekable
                from: 0
                to: Math.max(1, player.duration)
                value: player.position
                onMoved: if (enabled) player.position = Math.round(value)
                Accessible.name: qsTr("재생 위치")
            }
            MallowLabel { theme: root.theme; text: root.timeText(player.duration) }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("이전")
                enabled: root.queueIndex > 0 || (root.repeatMode === "all" && root.queueIndex >= 0 && root.queue.length > 1)
                onClicked: root.step(-1)
            }
            MallowButton {
                theme: root.theme
                objectName: "musicPlayPause"
                Layout.fillWidth: true
                primary: true
                text: player.playing ? qsTr("일시정지") : qsTr("재생")
                onClicked: root.togglePlay()
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("다음")
                enabled: root.queueIndex >= 0 && (root.queueIndex + 1 < root.queue.length || (root.repeatMode === "all" && root.queue.length > 1))
                onClicked: root.step(1)
            }
            MallowButton {
                theme: root.theme
                text: audio.muted ? qsTr("무음") : qsTr("소리")
                Accessible.name: audio.muted ? qsTr("음소거 해제") : qsTr("음소거")
                onClicked: audio.muted = !audio.muted
            }
            Slider {
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: root.theme.target
                from: 0
                to: 1
                value: audio.volume
                onMoved: audio.volume = value
                Accessible.name: qsTr("볼륨")
            }
        }
    }
}
