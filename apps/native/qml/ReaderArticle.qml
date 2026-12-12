import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "Marshmallow/Kit/MallowDialogGeometry.js" as Geometry

MallowCard {
    id: panel
    required property var article
    property bool actionsEnabled: true
    signal markRead(bool unread)
    signal star(bool starred)
    signal original()
    required property int readingSize
    required property bool canPrevious
    required property bool canNext
    required property int position
    required property int total
    signal sizeRequested(int value)
    signal previous()
    signal next()
    implicitHeight: 220
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        MallowLabel {
            theme: panel.theme
            heading: true
            objectName: "readerArticleTitle"
            Layout.fillWidth: true
            text: panel.article.title || qsTr("읽을 기사를 선택하세요.")
            wrapMode: Text.WrapAnywhere
            maximumLineCount: 3
            elide: Text.ElideRight
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            objectName: "readerArticlePosition"
            text: [panel.position > 0 ? qsTr("%1 / %2번째 기사").arg(panel.position).arg(panel.total) : "",
                   panel.article.published || ""].filter(value => value).join(" · ")
            visible: text.length > 0
            font.pixelSize: panel.theme.caption
            wrapMode: Text.WrapAnywhere
            maximumLineCount: 1
            elide: Text.ElideRight
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton { theme: panel.theme; objectName: "readerPreviousArticle"; text: "‹"; Accessible.name: qsTr("이전 기사 (Alt+Left)"); enabled: panel.canPrevious; onClicked: panel.previous() }
            MallowButton { theme: panel.theme; objectName: "readerNextArticle"; text: "›"; Accessible.name: qsTr("다음 기사 (Alt+Right)"); enabled: panel.canNext; onClicked: panel.next() }
            MallowButton { theme: panel.theme; text: "A−"; Accessible.name: qsTr("글자 축소"); enabled: panel.readingSize > 12; onClicked: panel.sizeRequested(panel.readingSize - 2) }
            MallowLabel { theme: panel.theme; text: panel.readingSize + "px"; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter }
            MallowButton { theme: panel.theme; text: "A+"; Accessible.name: qsTr("글자 확대"); enabled: panel.readingSize < 36; onClicked: panel.sizeRequested(panel.readingSize + 2) }
        }
        ScrollView {
            id: articleScroll
            objectName: "readerArticleScroll"
            property string displayedArticleId: ""
            Component.onCompleted: displayedArticleId = panel.article.id || ""
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            contentHeight: body.implicitHeight
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            focusPolicy: panel.article.id && contentHeight > availableHeight + 1 ? Qt.StrongFocus : Qt.NoFocus
            Accessible.name: qsTr("기사 본문")
            Accessible.description: qsTr("방향키, Page Up, Page Down, Home, End로 읽기")
            Keys.onPressed: event => {
                if (event.modifiers !== Qt.NoModifier || !contentItem || !panel.article.id
                        || contentHeight <= availableHeight + 1) {
                    event.accepted = false
                    return
                }
                const command = event.key === Qt.Key_Home ? "home" : event.key === Qt.Key_End ? "end"
                    : event.key === Qt.Key_Up ? "up" : event.key === Qt.Key_Down ? "down"
                    : event.key === Qt.Key_PageUp ? "pageUp" : event.key === Qt.Key_PageDown ? "pageDown" : ""
                if (!command) { event.accepted = false; return }
                contentItem.cancelFlick()
                contentItem.contentY = Geometry.scrollTarget(contentItem.originY,
                    contentHeight, availableHeight, contentItem.contentY, command)
                event.accepted = true
            }
            Text {
                id: body
                objectName: "readerArticleBody"
                width: articleScroll.availableWidth
                text: panel.article.id ? (panel.article.body || qsTr("피드에 본문이 없습니다.")) : ""
                textFormat: Text.PlainText
                color: panel.theme.ink
                font.pixelSize: panel.readingSize
                wrapMode: Text.WrapAnywhere
                lineHeight: 1.35
            }
            Connections {
                target: panel
                function onArticleChanged() {
                    const nextId = panel.article.id || ""
                    if (nextId === articleScroll.displayedArticleId) return
                    articleScroll.displayedArticleId = nextId
                    const viewport = articleScroll.contentItem
                    if (!viewport) return
                    // A new article cannot inherit the previous article's
                    // kinetic scroll. Same-id metadata changes retain it.
                    viewport.cancelFlick()
                    if (articleScroll.displayedArticleId === nextId
                            && articleScroll.contentItem === viewport)
                        viewport.contentY = viewport.originY
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !!panel.article.id
            MallowButton {
                theme: panel.theme
                objectName: "readerMarkRead"
                enabled: panel.actionsEnabled
                Layout.fillWidth: true
                text: panel.article.unread ? qsTr("읽음") : qsTr("읽지 않음")
                Accessible.name: panel.article.unread ? qsTr("읽은 기사로 표시") : qsTr("읽지 않은 기사로 표시")
                onClicked: panel.markRead(!panel.article.unread)
            }
            MallowButton {
                theme: panel.theme
                objectName: "readerStar"
                enabled: panel.actionsEnabled
                text: panel.article.starred ? "★" : "☆"
                Accessible.name: panel.article.starred ? qsTr("즐겨찾기 해제") : qsTr("즐겨찾기 추가")
                onClicked: panel.star(!panel.article.starred)
            }
            MallowButton {
                theme: panel.theme
                text: qsTr("원문")
                enabled: panel.actionsEnabled && !!panel.article.link
                Accessible.name: qsTr("외부 브라우저에서 원문 열기")
                onClicked: panel.original()
            }
        }
    }
}
