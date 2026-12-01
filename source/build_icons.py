#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Draw the original Marshmallow Paper icons on a 64-unit grid."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape


SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
THEME = ROOT / "data/icons/MarshmallowPaper"
DESIGN = json.loads((SOURCE / "design.json").read_text())
PALETTES = json.loads((SOURCE / "palettes.json").read_text())
CREAM, PINK, MINT, LILAC = (PALETTES[key] for key in ("Cream", "Strawberry", "Mint", "Lavender"))

INDEX = """[Icon Theme]
Name=Marshmallow Paper
Name[ko]=마시멜로 페이퍼
Comment=Folded paper icons for the Marshmallow desktop
Comment[ko]=접은 종이 모양의 마시멜로 데스크톱 아이콘
Inherits=breeze,hicolor
Directories=scalable/apps,scalable/places,scalable/mimetypes
Example=org.kde.dolphin

[scalable/apps]
Size=48
Type=Scalable
MinSize=16
MaxSize=256
Context=Applications

[scalable/places]
Size=48
Type=Scalable
MinSize=16
MaxSize=256
Context=Places

[scalable/mimetypes]
Size=48
Type=Scalable
MinSize=16
MaxSize=256
Context=MimeTypes
"""


def mix(first, second, weight):
    a, b = bytes.fromhex(first[1:]), bytes.fromhex(second[1:])
    return "#" + "".join(f"{round(x + (y - x) * weight):02x}" for x, y in zip(a, b))


def path(d, color):
    return f'<path d="{d}" fill="{color}"/>'


def rect(x, y, width, height, color):
    r = min(width / 2, height / 2, DESIGN["geometry"]["radius"])
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{r:g}" fill="{color}"/>'


def mark(d, color, width):
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


def circle(x, y, radius, color):
    return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}"/>'


def rounded(x, y, w, h):
    r = min(DESIGN["geometry"]["radius"], w / 2, h / 2)
    arc = f"A{r:g} {r:g} 0 0 1 "
    return (f"M{x+r:g} {y}H{x+w-r:g}{arc}{x+w} {y+r:g}V{y+h-r:g}"
            f"{arc}{x+w-r:g} {y+h}H{x+r:g}{arc}{x} {y+h-r:g}V{y+r:g}"
            f"{arc}{x+r:g} {y}Z")


def raised(outline, palette):
    rest = DESIGN["elevation"]["rest"]
    dy, alpha = rest["y"], rest["opacity"]
    shadow = path(outline, palette["ink"])
    return (f'<g opacity="{alpha / 2:g}" transform="translate(0 {dy + 1})">{shadow}</g>'
            f'<g opacity="{alpha:g}" transform="translate(0 {dy})">{shadow}</g>')


def dolphin():
    p = MINT
    back = "M5 23Q5 16 12 16H23Q26 16 29 20L32 23H52Q59 23 59 30V47Q59 53 52 53H12Q5 53 5 46Z"
    front = "M6 31Q6 27 11 27H54Q59 27 59 32V45Q59 53 51 53H14Q6 53 6 45Z"
    return [
        raised(back, p), path(back, p["accent"]),
        rect(14, 22, 37, 17, CREAM["view"]),
        path(front, mix(p["tint"], p["accent"], .15)),
        rect(13, 35, 22, 9, p["view"]),
        path("M27 35H30.5Q35 35 35 39.5V41Z", mix(p["tint"], p["accent"], .32)),
    ]


def launcher():
    p = CREAM
    body = "M7 34C6 22 11 11 22 9C32 6 44 7 51 16C57 24 59 38 53 47C48 55 29 57 18 52C10 49 7 44 7 34Z"
    return [
        raised(body, p), path(body, mix(p["tint"], PINK["tint"], .24)),
        path("M10 40C14 47 22 50 33 50Q47 50 53 42Q51 54 34 54Q15 56 10 45Z",
             mix(p["tint"], PINK["accent"], .14)),
        mark("M15 22Q17 16 24 14", p["view"], 3.5),
        circle(18, 37, 3.4, mix(PINK["tint"], PINK["accent"], .32)),
        circle(46, 36, 3.4, mix(PINK["tint"], PINK["accent"], .32)),
        circle(23, 31, 2.6, p["ink"]), circle(40, 30, 2.6, p["ink"]),
        mark("M28 37Q32 42 36 36", p["ink"], 2.8),
    ]


def settings():
    p = LILAC
    body = rounded(7, 9, 50, 44)
    return [
        raised(body, p), path(body, mix(p["tint"], p["accent"], .18)),
        mark("M18 23H46M18 38H46", p["accent"], 4),
        rect(21, 16, 9, 14, p["view"]), rect(35, 31, 9, 14, p["view"]),
        mark("M25.5 20V24M39.5 35V39", mix(p["tint"], p["accent"], .45), 2.3),
    ]


def discover():
    p = PINK
    body = "M16 12Q16 8 20 8H42Q45 8 45 11V15L52 23Q54 25 54 29V46Q54 50 50 52L40 56H17Q12 56 12 51V27Q12 24 14 21L18 15Z"
    return [
        raised(body, p), path(body, mix(p["tint"], p["accent"], .24)),
        path("M18 15H43L49 24H13Z", p["view"]),
        path("M40 25L47 19L53 25V48Q53 51 49 52L40 56Z", mix(p["tint"], p["accent"], .43)),
        rect(16, 8, 29, 6, p["accent"]),
        path("M26 28Q28 35 34 37Q28 40 26 47Q24 40 18 37Q24 35 26 28Z", p["view"]),
    ]


def terminal():
    p = MINT
    body = rounded(5, 11, 54, 42)
    return [
        raised(body, p), path(body, mix(p["accent"], p["tint"], .27)),
        path("M37 11H43Q49 11 53 15H41Z", p["ink"]),
        mark("M16 25L24 32L16 39", p["card"], 4.8),
        rect(29, 37, 14, 4.5, p["view"]),
    ]


def camera():
    p = PINK
    body = "M6 28Q6 21 13 21H21L24 15Q25 12 29 12H38Q41 12 43 15L47 21H51Q58 21 58 28V44Q58 52 50 52H14Q6 52 6 44Z"
    return [
        raised(body, p), path(body, mix(p["tint"], p["accent"], .24)),
        path("M23 17L25 14Q26 12 29 12H38Q41 12 43 16L45 19H22Z", p["accent"]),
        circle(32, 36, 11, p["view"]), circle(32, 36, 7.2, p["accent"]),
        circle(30, 34, 2.4, p["tint"]), rect(46, 25, 6, 3, p["view"]),
    ]


def editor():
    p = CREAM
    page = "M14 9H37L47 19V46Q47 53 40 53H15Q9 53 9 47V16Q9 9 14 9Z"
    pencil = "M29 45L32 35L48 17Q50 15 52 17L55 20Q57 22 55 24L39 42Z"
    return [
        raised(page, p), path(page, mix(p["tint"], p["view"], .26)),
        path("M37 9L47 19H40Q37 19 37 16Z", mix(p["tint"], p["accent"], .36)),
        mark("M17 26H32M17 34H26", mix(p["tint"], p["accent"], .67), 3.4),
        path(pencil, PINK["accent"]), path("M29 45L32 35L39 42Z", PINK["tint"]),
        path("M29 45L30.5 40L34 43Z", p["ink"]),
        path("M48 17Q50 15 52 17L55 20Q57 22 55 24L53 26L46 19Z", PINK["tint"]),
    ]


def viewer():
    p = MINT
    back = "M11 16L41 10Q46 9 47 14L53 38Q54 43 49 44L19 51Q14 52 13 47L7 23Q6 18 11 16Z"
    front = rounded(13, 17, 44, 37)
    image = rounded(17, 21, 36, 25)
    return [
        raised(back, LILAC), path(back, mix(LILAC["tint"], LILAC["accent"], .33)),
        raised(front, p), path(front, p["card"]), path(image, mix(p["tint"], p["accent"], .14)),
        circle(42, 27, 3.9, CREAM["view"]),
        path("M18 39L25 29Q26 28 27 29L36 41L42 35Q43 34 44 35L50 40Q47 46 40.5 46H29.5Q21 46 18 39Z", p["accent"]),
    ]


def calendar():
    p = PINK
    body = rounded(9, 14, 46, 40)
    return [
        raised(body, p), path(body, mix(CREAM["card"], CREAM["tint"], .32)),
        path("M9.5 26Q11 14 25 14H39Q53 14 54.5 26Z", mix(p["tint"], p["accent"], .64)),
        rect(18, 8, 5, 12, p["ink"]), rect(41, 8, 5, 12, p["ink"]),
        mark("M25 33H39L30 46", p["accent"], 4.8),
    ]


def calculator():
    p = LILAC
    body = rounded(13, 6, 38, 50)
    return [
        raised(body, p), path(body, mix(p["tint"], p["accent"], .44)),
        rect(19, 13, 26, 11, p["card"]),
        circle(23, 32, 3, p["view"]), circle(32, 32, 3, p["view"]),
        circle(23, 42, 3, p["view"]), circle(32, 42, 3, p["view"]),
        rect(38, 29, 6, 16, p["accent"]),
    ]


def browser():
    p = LILAC
    globe = "M32 6A24 24 0 1 1 32 54A24 24 0 1 1 32 6Z"
    return [
        raised(globe, p), circle(32, 30, 24, mix(p["tint"], p["accent"], .42)),
        mark("M32 10C19 18 19 41 32 50M32 10C43 18 45 35 39 45M13 30H50",
             p["view"], 3.4),
        path("M39 37L57 44L48 47L45 56Z", MINT["ink"]),
    ]


def folder():
    p = CREAM
    back = "M5 22Q5 15 12 15H23Q26 15 29 19L31 21H50Q56 21 56 28V44Q56 52 48 52H12Q5 52 5 45Z"
    front = "M7 30Q8 25 13 25H55Q59 25 58 30L55 46Q54 52 48 52H13Q8 52 8 47Z"
    return [
        raised(back, p), path(back, mix(p["tint"], p["accent"], .59)),
        raised(front, p), path(front, mix(p["tint"], p["accent"], .11)),
        path("M47 25H55Q59 25 58 30L57 35Z", mix(p["tint"], p["accent"], .31)),
    ]


def home():
    p = CREAM
    body = "M14 28L32 12L50 28V49Q50 54 45 54H19Q14 54 14 49Z"
    roof = "M5 31Q12 28 20 21L30 12Q32 10 34 12L44 21Q52 28 59 31L55 35Q46 34 32 23Q18 34 9 35Z"
    return [
        raised(body, p), path(body, p["tint"]), path(roof, MINT["accent"]),
        path("M25 54V43Q25 36 32 36Q39 36 39 43V54Z", mix(p["tint"], p["accent"], .57)),
        rect(30.5, 40, 3, 14, mix(p["tint"], p["accent"], .77)),
    ]


def downloads():
    p = MINT
    tray = "M10 30L16 24H23V29H19L15 35H24L27 40H37L40 35H49L45 29H41V24H48L54 30Q56 32 56 36V46Q56 52 50 52H14Q8 52 8 46V36Q8 32 10 30Z"
    return [
        raised(tray, p), path(tray, mix(p["tint"], p["accent"], .42)),
        path("M8 36H24L27 41H37L40 36H56V46Q56 52 50 52H14Q8 52 8 46Z",
             mix(p["tint"], p["accent"], .13)),
        mark("M32 10V30M24 23L32 31L40 23", p["accent"], 5),
    ]


def document(p, lettering):
    page = "M18 7H37L50 20V46Q50 55 41 55H22Q13 55 13 46V16Q13 7 18 7Z"
    return [
        raised(page, p), path(page, mix(p["tint"], p["window"], .27)),
        path("M37 7L50 20H41Q37 20 37 16Z", mix(p["tint"], p["accent"], .41)),
        mark(lettering, p["accent"], 3.4),
    ]


def plain_text():
    return document(CREAM, "M22 28H39M22 35H39M22 42H33")


def markdown():
    return document(LILAC, "M20 40V29L25 35L30 29V40M39 28V40M35 36L39 40L43 36")


# Desktop files can refer to a stable application ID or a generic icon name.
# Each alias is a regular SVG so the installer can verify every installed file.
ICONS = [
    ("앱 메뉴", "apps", launcher, ("org.marshmallow.launcher",)),
    ("브라우저", "apps", browser, ("internet-web-browser", "firefox", "org.mozilla.firefox")),
    ("파일 관리자", "apps", dolphin, ("org.kde.dolphin", "system-file-manager")),
    ("설정", "apps", settings, ("preferences-system", "systemsettings", "org.kde.systemsettings")),
    ("앱 스토어", "apps", discover, ("plasmadiscover", "org.kde.discover")),
    ("터미널", "apps", terminal, ("utilities-terminal", "org.kde.konsole", "konsole")),
    ("화면 캡처", "apps", camera, ("spectacle", "org.kde.spectacle")),
    ("텍스트 편집기", "apps", editor, ("accessories-text-editor", "org.gnome.TextEditor", "kate", "org.kde.kate", "kwrite", "org.kde.kwrite")),
    ("사진 뷰어", "apps", viewer, ("image-viewer", "gwenview", "org.kde.gwenview", "com.interversehq.qView", "org.gnome.Loupe")),
    ("달력", "apps", calendar, ("office-calendar", "korganizer", "org.kde.korganizer", "org.kde.merkuro.calendar", "org.gnome.Calendar")),
    ("계산기", "apps", calculator, ("accessories-calculator", "org.gnome.Calculator", "kcalc", "org.kde.kcalc")),
    ("폴더", "places", folder, ("folder", "folder-blue")),
    ("홈", "places", home, ("user-home", "folder-home")),
    ("다운로드", "places", downloads, ("folder-downloads", "folder-download")),
]

# Dolphin's file view requests MIME icon names, while its sidebar requests place names.
MIME_ICONS = [
    ("디렉터리", "mimetypes", folder, ("inode-directory",)),
    ("텍스트 문서", "mimetypes", plain_text, ("text-plain", "text-x-generic")),
    ("마크다운 문서", "mimetypes", markdown, ("text-markdown", "text-x-markdown")),
]


def svg(title, parts):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">\n'
            '  <!-- SPDX-License-Identifier: MIT · Marshmallow contributors -->\n'
            f'  <title>{escape(title)}</title>\n  ' + '\n  '.join(parts) + '\n</svg>\n')


SHEET_QML = """import QtQuick
import QtQuick.Window
import org.kde.kirigami as Kirigami

Window {
    width: 1280
    height: 856
    visible: true
    flags: Qt.FramelessWindowHint
    FontLoader { id: face; source: @FONT@ }
    component Label: Text {
        property int typeWeight: 510
        color: "@INK@"
        font.family: face.name
        font.variableAxes: ({ "wght": typeWeight })
        font.pixelSize: 18
        verticalAlignment: Text.AlignVCenter
    }
    component Glyph: Kirigami.Icon {
        roundToIconSize: false
        isMask: false
        animated: false
    }
    Rectangle {
        id: sheet
        anchors.fill: parent
        color: "@PAPER@"
        readonly property var icons: @ICONS@
        Label { x: 48; y: 27; text: "Marshmallow Paper"; font.pixelSize: 48; typeWeight: 725 }
        Label {
            anchors.right: parent.right; anchors.rightMargin: 50; y: 55
            text: "앱 11종   ·   장소 3종   ·   파일 형식 3종"; color: "@MUTED@"; font.pixelSize: 17
        }
        Rectangle { x: 50; y: 103; width: 1180; height: 1; color: "@RULE@" }
        Repeater {
            id: large
            model: sheet.icons
            delegate: Item {
                required property var modelData
                required property int index
                readonly property bool ready: big.valid
                x: 40 + (index % 7) * 172
                y: 122 + Math.floor(index / 7) * 146
                width: 168; height: 139
                Glyph { id: big; anchors.horizontalCenter: parent.horizontalCenter; width: 96; height: 96; source: modelData.name }
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter; y: 101
                    text: modelData.title; font.pixelSize: 18; typeWeight: 560
                }
            }
        }
        Rectangle { x: 50; y: 423; width: 1180; height: 1; color: "@RULE@" }
        Label { x: 50; y: 443; text: "실제 크기"; font.pixelSize: 24; typeWeight: 700 }
        Label {
            anchors.right: parent.right; anchors.rightMargin: 50; y: 449
            text: "KDE 아이콘 테마 · 1×"; font.pixelSize: 16; color: "@MUTED@"
        }
        Repeater {
            model: [16, 24, 48]
            delegate: Rectangle {
                id: band
                required property int modelData
                required property int index
                x: 48; y: 495 + index * 84; width: 1184; height: 72; radius: @RADIUS@
                color: index === 1 ? "@DARK@" : "@BAND@"
                Label {
                    x: 20; anchors.verticalCenter: parent.verticalCenter
                    text: band.modelData + " px"; font.pixelSize: 16; typeWeight: 600
                    color: band.index === 1 ? "@PAPER@" : "@MUTED@"
                }
                Repeater {
                    model: sheet.icons
                    delegate: Glyph {
                        required property var modelData
                        required property int index
                        width: band.modelData; height: width
                        x: 115 + index * 77 - width / 2
                        anchors.verticalCenter: parent.verticalCenter
                        source: modelData.name
                    }
                }
            }
        }
        Rectangle { x: 50; y: 762; width: 1180; height: 1; color: "@RULE@" }
        Label { x: 50; y: 785; text: "Dolphin 파일 형식"; font.pixelSize: 20; typeWeight: 640 }
        Repeater {
            model: @MIME@
            delegate: Item {
                required property var modelData
                required property int index
                x: 310 + index * 300; y: 780; width: 262; height: 52
                Glyph { width: 48; height: 48; source: modelData.name }
                Label { x: 63; anchors.verticalCenter: parent.verticalCenter; text: modelData.title; font.pixelSize: 17 }
            }
        }
    }
    Timer {
        interval: 400; running: true
        onTriggered: {
            for (let i = 0; i < large.count; i++) {
                if (!large.itemAt(i).ready) { console.error("Missing icon", sheet.icons[i].name); Qt.exit(2); return }
            }
            sheet.grabToImage(result => Qt.exit(result.saveToFile(@OUTPUT@) ? 0 : 2))
        }
    }
}
"""


def make_sheet():
    """Resolve the shipped names through KDE and render the specimen with Kirigami."""
    with tempfile.TemporaryDirectory(prefix="marshmallow-icons-") as temporary:
        temp = Path(temporary)
        env = os.environ.copy()
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
            directory = temp / key
            directory.mkdir(mode=0o700)
            env[key] = str(directory)
        (temp / "XDG_CONFIG_HOME/kdeglobals").write_text("[Icons]\nTheme=MarshmallowPaper\n")
        env.update(XDG_DATA_DIRS=f"{ROOT / 'data'}:{os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share')}",
                   KDE_SESSION_VERSION="6", XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORMTHEME="kde",
                   QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_SCALE_FACTOR="1")
        env.pop("QT_SCREEN_SCALE_FACTORS", None)
        paths = [THEME / "scalable" / context / (name + ".svg")
                 for _, context, _, names in ICONS + MIME_ICONS for name in names]
        command = ["dbus-run-session", "--", "kiconfinder6", *(p.stem for p in paths), "audio-volume-high"]
        found = subprocess.run(command, env=env, check=True, text=True, stdout=subprocess.PIPE).stdout.splitlines()
        if found[:-1] != [str(p) for p in paths] or not found or "breeze" not in Path(found[-1]).parts:
            raise RuntimeError("KDE could not resolve every icon and its Breeze fallback.")

        output = temp / "Icons.png"
        values = {
            "FONT": json.dumps((ROOT / "typography/SUIT-Variable.ttf").as_uri()),
            "ICONS": json.dumps([{"name": names[0], "title": title} for title, _, _, names in ICONS], ensure_ascii=False),
            "MIME": json.dumps([{"name": names[0], "title": title} for title, _, _, names in MIME_ICONS], ensure_ascii=False),
            "OUTPUT": json.dumps(str(output)),
            "INK": CREAM["ink"], "PAPER": CREAM["view"], "MUTED": CREAM["muted"],
            "RULE": mix(CREAM["ink"], CREAM["view"], .82),
            "BAND": mix(CREAM["tint"], CREAM["view"], .75),
            "DARK": LILAC["ink"], "RADIUS": str(DESIGN["geometry"]["radius"]),
        }
        scene = SHEET_QML
        for key, value in values.items():
            scene = scene.replace(f"@{key}@", value)
        qml = temp / "Specimen.qml"
        qml.write_text(scene)
        subprocess.run(["dbus-run-session", "--", "qml6", str(qml)], env=env, check=True, timeout=30)
        (ROOT / "art/Icons.png").write_bytes(output.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sheet", action="store_true", help="Check KDE theme lookup and render art/Icons.png (Qt 6/Kirigami).")
    args = parser.parse_args()
    for context in ("apps", "places", "mimetypes"):
        (THEME / "scalable" / context).mkdir(parents=True, exist_ok=True)
    (THEME / "index.theme").write_text(INDEX)
    fallback = ROOT / "data/icons/hicolor/scalable/apps/org.marshmallow.launcher.svg"
    for title, context, draw, names in ICONS + MIME_ICONS:
        content = svg(title, draw())
        directory = THEME / "scalable" / context
        for name in names:
            (directory / (name + ".svg")).write_text(content)
        if draw is launcher:
            fallback.parent.mkdir(parents=True, exist_ok=True)
            fallback.write_text(content)
    if args.sheet:
        make_sheet()


if __name__ == "__main__":
    main()
