pragma Singleton
import QtQml

QtObject {
    property var applications: ({values: [
        {id: "firefox", name: "Firefox", genericName: "웹 브라우저", keywords: ["인터넷"], categories: ["Network"]},
        {id: "org.kde.kate", name: "Kate", genericName: "텍스트 편집기", keywords: ["editor"], categories: ["Utility"]},
        {id: "org.kde.dolphin", name: "파일", genericName: "파일 관리자", keywords: ["문서"], categories: ["Utility"]},
        {id: "hidden", name: "숨김", noDisplay: true, keywords: [], categories: []}
    ]})
}
