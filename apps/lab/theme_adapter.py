#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Create per-launch Qt Widgets / GTK 3 themes without launching applications.

The catalogue supplies fresh, raw Desktop Entry keys. Profiles never contain a
command, shell fragment, environment variable, CSS, or source application path.
``build_launch_plan`` writes only generated cache files; the caller decides when
an explicit user action may execute its argv with its child-only env overrides.

References:
https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html
https://specifications.freedesktop.org/desktop-entry/latest/value-types.html
https://doc.qt.io/qt-6/qapplication.html#styleSheet-prop
https://docs.gtk.org/gtk3/running.html
https://docs.gtk.org/gtk3/class.CssProvider.html
"""
from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from string import Template
import tempfile


DEFAULT_PROFILE = {"engine": "qt", "flavour": "Strawberry", "appearance": "follow",
                   "accent": "", "radius": 16}
ENGINES = ("qt", "gtk3")
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
COLOUR_KEYS = ("window", "view", "card", "tint", "accent", "ink", "muted")
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}\Z")
APP_DIR = Path(__file__).resolve().parent.parent
GTK_TEMPLATE = APP_DIR / "gtk3" / "gtk.css.in"
GENERAL_ESCAPES = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
RESERVED = set("\t\n\r\"'\\><~|&;$*?#()`")
DEPRECATED_CODES = frozenset("dDnNvm")
FILE_CODES = frozenset("fFuU")
WRAPPERS = frozenset({"env", "sh", "bash", "dash", "zsh", "fish", "csh", "tcsh", "ksh",
                      "flatpak", "snap", "pkexec", "sudo", "doas", "su", "runuser", "kdesu",
                      "kdesudo", "bwrap", "firejail", "systemd-run", "gtk-launch", "gio",
                      "xdg-open", "nice", "nohup", "setsid", "ionice", "chrt", "timeout"})
KNOWN_ENGINES = {"org.kde.dolphin": "qt", "org.kde.gwenview": "qt", "org.kde.okular": "qt",
                 "org.kde.konsole": "qt", "org.gnome.Meld": "gtk3", "meld": "gtk3"}
# These projects explicitly document a different primary UI toolkit. Do not use
# broad GTK/Qt categories as a substitute for that evidence.
# https://github.com/GNOME/gnome-text-editor#dependencies
# https://github.com/KDE/neochat/blob/master/CMakeLists.txt
# https://github.com/microsoft/vscode/wiki/Source-Code-Organization
OTHER_TOOLKITS = {"org.gnome.TextEditor": "GTK 4·libadwaita", "org.gnome.TextEditor.Devel": "GTK 4·libadwaita",
                  "org.kde.neochat": "Qt Quick·Kirigami", "code": "Electron", "code-insiders": "Electron"}


class EntryError(ValueError):
    """A launch that cannot safely use this limited adapter."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def validate_profile(profile: dict) -> dict:
    """Validate only theme options and return an independent normalized copy."""
    if not isinstance(profile, Mapping):
        raise ValueError("앱 테마 프로필은 객체여야 합니다.")
    extra = set(profile) - set(DEFAULT_PROFILE)
    if extra:
        raise ValueError("지원하지 않는 테마 설정: " + ", ".join(sorted(map(str, extra))))
    value = {**DEFAULT_PROFILE, **profile}
    if value["engine"] not in ENGINES:
        raise ValueError("앱 테마 방식은 qt 또는 gtk3여야 합니다.")
    if value["flavour"] not in FLAVOURS:
        raise ValueError("앱 테마 팔레트를 확인해 주세요.")
    if value["appearance"] not in ("follow", "light", "dark"):
        raise ValueError("밝기는 follow, light, dark 중에서 선택해 주세요.")
    if not isinstance(value["accent"], str) or (value["accent"] and not HEX_COLOUR.fullmatch(value["accent"])):
        raise ValueError("강조색은 빈 값 또는 #RRGGBB 형식이어야 합니다.")
    if type(value["radius"]) is not int or not 8 <= value["radius"] <= 40:
        raise ValueError("앱 컨트롤의 둥글기는 8~40 사이의 정수여야 합니다.")
    value["accent"] = value["accent"].upper()
    return value


def _plain_text(value, label: str, *, maximum: int = 16384) -> str:
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise EntryError("invalid-desktop-value", label + " 값에 지원하지 않는 문자나 길이가 있습니다.")
    return value


def _desktop_string(value, label: str) -> str:
    """Decode Desktop Entry string escapes once, before Exec tokenization."""
    raw = _plain_text(value, label)
    result = []
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "\\":
            index += 1
            if index == len(raw) or raw[index] not in GENERAL_ESCAPES:
                raise EntryError("ambiguous-escape", label + "의 역슬래시 표기를 안전하게 해석할 수 없습니다.")
            char = GENERAL_ESCAPES[raw[index]]
        result.append(char)
        index += 1
    return _plain_text("".join(result), label)


def _entry_key(entry: Mapping, key: str, default=""):
    if key in entry:
        return entry[key]
    keys = entry.get("keys", {})
    return keys.get(key, default) if isinstance(keys, Mapping) else default


def _exec_tokens(raw: str) -> list[tuple[str, bool]]:
    """Parse complete double-quoted or unquoted arguments, never shell syntax.

    Unlike shlex, single quotes, concatenated quoting, shell escapes outside a
    quoted argument, variable expansion, and command substitutions are rejected.
    The boolean records quoting so undefined quoted field codes can be refused.
    """
    line = _desktop_string(raw, "Exec")
    tokens = []
    index = 0
    while index < len(line):
        if line[index] == " ":
            index += 1
            continue
        quoted = line[index] == '"'
        value = []
        if quoted:
            index += 1
            while index < len(line) and line[index] != '"':
                char = line[index]
                if char == "\\":
                    index += 1
                    if index == len(line) or line[index] not in ('"', "\\", "$", "`"):
                        raise EntryError("ambiguous-escape", "Exec의 따옴표 안 이스케이프를 지원하지 않습니다.")
                    char = line[index]
                elif char in ("$", "`"):
                    raise EntryError("unescaped-reserved-character", "Exec의 달러·백틱 문자는 규격에 맞게 이스케이프해야 합니다.")
                value.append(char)
                index += 1
            if index == len(line):
                raise EntryError("unterminated-quote", "Exec의 큰따옴표가 닫히지 않았습니다.")
            index += 1
            if index < len(line) and line[index] != " ":
                raise EntryError("partial-quote", "인수 전체를 감싼 큰따옴표만 지원합니다.")
        else:
            while index < len(line) and line[index] != " ":
                char = line[index]
                if char in RESERVED:
                    raise EntryError("unquoted-reserved-character", "Exec의 특수문자를 큰따옴표로 감싸야 합니다.")
                value.append(char)
                index += 1
        tokens.append(("".join(value), quoted))
        if len(tokens) > 256:
            raise EntryError("too-many-arguments", "실행 인수가 너무 많습니다.")
    if not tokens or not tokens[0][0]:
        raise EntryError("empty-command", "실행할 명령이 없습니다.")
    return tokens


def _expand_exec(entry: Mapping) -> list[str]:
    """Expand the supported no-files launch subset exactly once."""
    tokens = _exec_tokens(_entry_key(entry, "Exec"))
    name = entry.get("name")
    if name is None:
        name = _desktop_string(_entry_key(entry, "Name"), "Name")
    else:
        name = _plain_text(name, "name")
    raw_keys = entry.get("keys", {})
    icon_value = raw_keys.get("Icon", _entry_key(entry, "Icon", entry.get("icon", ""))) if isinstance(raw_keys, Mapping) else _entry_key(entry, "Icon", entry.get("icon", ""))
    icon = _desktop_string(icon_value, "Icon")
    source = _plain_text(entry.get("desktopFile", ""), "desktopFile")
    replacements = {"c": name, "k": source}
    argv = []
    files_seen = 0
    for number, (token, quoted) in enumerate(tokens):
        result = []
        index = 0
        omit = False
        while index < len(token):
            char = token[index]
            if char != "%":
                result.append(char)
                index += 1
                continue
            index += 1
            if index == len(token):
                raise EntryError("invalid-field-code", "리터럴 % 문자는 %%로 표시해야 합니다.")
            code = token[index]
            index += 1
            if code == "%":
                result.append("%")
                continue
            if number == 0:
                raise EntryError("executable-field-code", "실행 파일 위치의 필드 코드는 지원하지 않습니다.")
            if quoted:
                raise EntryError("quoted-field-code", "큰따옴표 안 필드 코드는 실행 규격에서 동작이 정의되지 않습니다.")
            if code in FILE_CODES:
                files_seen += 1
                if token != "%" + code or files_seen > 1:
                    raise EntryError("ambiguous-file-code", "파일 필드 코드는 단독 인수 하나만 지원합니다.")
                omit = True  # The laboratory opens an application without files.
            elif code == "i":
                if token != "%i":
                    raise EntryError("embedded-icon-code", "%i는 단독 인수로만 사용할 수 있습니다.")
                if icon:
                    argv.extend(["--icon", icon])
                omit = True
            elif code in replacements:
                result.append(replacements[code])
            elif code in DEPRECATED_CODES:
                if token != "%" + code:
                    raise EntryError("embedded-deprecated-code", "다른 인수에 붙은 오래된 필드 코드는 지원하지 않습니다.")
                omit = True
            else:
                raise EntryError("unknown-field-code", "지원하지 않는 실행 필드 코드: %" + code)
        if not omit:
            argv.append("".join(result))
    if not argv or not argv[0] or "=" in argv[0]:
        raise EntryError("invalid-executable", "실행 파일 이름을 확인해 주세요.")
    if "/" in argv[0] and not Path(argv[0]).is_absolute():
        raise EntryError("relative-executable", "상대 경로 실행 파일은 이 실험실에서 지원하지 않습니다.")
    return argv


def _bool_key(entry: Mapping, key: str) -> bool:
    value = _entry_key(entry, key)
    if type(value) is bool:
        return value
    if value is None or (isinstance(value, str) and value in ("", "false")):
        return False
    if isinstance(value, str) and value == "true":
        return True
    raise EntryError("invalid-desktop-boolean", key + " 값이 true 또는 false가 아닙니다.")


def _check_command(command: str, engine: str) -> None:
    name = Path(command).name
    if name in WRAPPERS or command.startswith("/snap/"):
        raise EntryError("launch-wrapper", "별도 실행 도구·셸·샌드박스를 거치는 명령은 테마 실행을 지원하지 않습니다.")
    if re.fullmatch(r"(?:electron\d*|node(?:js)?|wine(?:64)?|java)", name):
        raise EntryError("unsupported-runtime", "이 실행 도구의 화면은 Qt Widgets·GTK 3 테마 적용 대상이 아닙니다.")
    if engine == "qt" and re.fullmatch(r"(?:python(?:\d+(?:\.\d+)*)?|pypy\d*|perl|ruby|php|lua\d*)", name):
        raise EntryError("interpreter-arguments", "인터프리터 앞에 Qt 옵션을 추가할 수 없어 이 명령은 지원하지 않습니다.")


def recommend_engine(entry: dict) -> str | None:
    """Suggest only the small set of toolkit-specific apps documented here.

    A generic GTK/Qt category is insufficient: it cannot distinguish GTK 3 from
    GTK 4, or Qt Widgets from Qt Quick. Unknown apps require an explicit choice.
    """
    app_id = entry.get("id", "")
    if not isinstance(app_id, str):
        return None
    if isinstance(app_id, str) and app_id.endswith(".desktop"):
        app_id = app_id[:-8]
    return KNOWN_ENGINES.get(app_id)


def profile_support(entry: dict, engine: str) -> dict:
    """Return support/reason/argv/cwd without I/O, process creation, or mutation."""
    try:
        if not isinstance(entry, Mapping) or engine not in ENGINES:
            raise EntryError("invalid-request", "앱 정보와 테마 방식을 확인해 주세요.")
        if _entry_key(entry, "Type", "Application") != "Application":
            raise EntryError("not-application", "일반 앱 실행 항목만 지원합니다.")
        app_id = entry.get("id", "")
        if isinstance(app_id, str):
            toolkit = OTHER_TOOLKITS.get(app_id.removesuffix(".desktop"))
            if toolkit:
                raise EntryError("unsupported-toolkit", "이 앱의 주 화면은 " + toolkit + " 기반이므로 이 테마 실행 방식의 적용 대상이 아닙니다.")
        for key, code, message in (
            ("Hidden", "hidden-entry", "숨겨진 실행 항목은 사용할 수 없습니다."),
            ("Terminal", "terminal-entry", "터미널 안에서 실행하는 항목은 테마 실행을 지원하지 않습니다."),
            ("DBusActivatable", "dbus-activation", "D-Bus 활성화 앱은 원래 실행 경로를 사용해야 합니다."),
            ("X-KDE-SubstituteUID", "privileged-entry", "다른 사용자 권한으로 실행하는 항목은 지원하지 않습니다."),
            ("PrefersNonDefaultGPU", "gpu-launch", "별도 GPU 실행 설정이 있는 항목은 원래 실행 경로를 사용해야 합니다."),
        ):
            if _bool_key(entry, key):
                raise EntryError(code, message)
        for key, code, message in (
            ("X-Flatpak", "flatpak-entry", "Flatpak 앱은 호스트 테마 파일을 그대로 사용할 수 없어 지원하지 않습니다."),
            ("X-SnapInstanceName", "snap-entry", "Snap 앱의 테마 실행은 지원하지 않습니다."),
            ("X-DBUS-StartupType", "dbus-activation", "D-Bus 시작 설정이 있는 앱은 원래 실행 경로를 사용해야 합니다."),
        ):
            if _entry_key(entry, key):
                raise EntryError(code, message)
        argv = _expand_exec(entry)
        _check_command(argv[0], engine)
        suggested = recommend_engine(entry)
        if suggested is not None and suggested != engine:
            raise EntryError("engine-mismatch", "이 앱에 알려진 UI 방식은 " + ("Qt Widgets" if suggested == "qt" else "GTK 3") + "입니다.")
        if engine == "qt" and any(arg in ("-stylesheet", "--stylesheet") or arg.startswith(("-stylesheet=", "--stylesheet="))
                                  for arg in argv[1:]):
            raise EntryError("existing-stylesheet", "원래 명령에 스타일시트가 있어 덮어쓰지 않습니다.")
        raw_keys = entry.get("keys", {})
        cwd = (_desktop_string(raw_keys["Path"], "Path") if isinstance(raw_keys, Mapping) and "Path" in raw_keys
               else _plain_text(entry.get("Path", ""), "Path"))
        if cwd and not Path(cwd).is_absolute():
            raise EntryError("relative-working-directory", "상대 작업 폴더는 이 실험실에서 지원하지 않습니다.")
        warnings = ["이미 실행 중인 앱이 요청을 넘겨받으면 기존 모양을 유지할 수 있습니다."]
        warnings.append("Qt Widgets의 기본 컨트롤에 적용하며 Qt Quick·웹 콘텐츠·창 장식은 포함하지 않습니다."
                        if engine == "qt" else "GTK 3 기본 위젯에 적용하며 GTK 4·libadwaita·웹 콘텐츠는 포함하지 않습니다.")
        if suggested is None:
            warnings.append("이 앱의 UI 종류는 확인되지 않았습니다. 선택한 테마 방식은 실험적으로 적용됩니다.")
        if engine == "gtk3":
            warnings.append("앱 자체 CSS가 일부 색을 우선할 수 있고, 앱이 여는 자식 프로세스는 테마 환경을 물려받을 수 있습니다.")
        return {"supported": True, "reason": "로컬 앱용 테마 실행 계획을 만들 수 있습니다.", "code": "supported",
                "argv": argv, "cwd": cwd or None, "warnings": warnings}
    except EntryError as error:
        return {"supported": False, "reason": str(error), "code": error.code,
                "argv": [], "cwd": None, "warnings": []}


def _luminance(colour: str) -> float:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def _contrast(first: str, second: str) -> float:
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _colours(palette: Mapping, accent: str) -> dict:
    if not isinstance(palette, Mapping):
        raise ValueError("해결한 앱 팔레트를 전달해야 합니다.")
    result = {}
    for key in COLOUR_KEYS:
        value = palette.get(key)
        if not isinstance(value, str) or not HEX_COLOUR.fullmatch(value):
            raise ValueError("팔레트의 " + key + " 값은 #RRGGBB 형식이어야 합니다.")
        result[key] = value.upper()
    if accent:
        result["accent"] = accent
    result["on_accent"] = max(("#000000", "#FFFFFF"), key=lambda colour: _contrast(result["accent"], colour))
    # A perfectly legible accent button may still produce an invisible focus
    # outline on a normal input (for example white on the light view). Preserve
    # the chosen fill and use the palette's readable ink for that outline only.
    result["focus"] = (result["accent"] if all(_contrast(result["accent"], result[key]) >= 3
                                              for key in ("window", "view", "card", "tint")) else result["ink"])
    return result


# Native QSS geometry avoids the fixed-corner nine-slice images of the bundled
# global presets. Radius changes therefore affect ordinary buttons and inputs.
QT_CSS = Template("""/* SPDX-License-Identifier: MIT — Marshmallow application laboratory */
QWidget { color: $ink; selection-background-color: $tint; selection-color: $ink; }
QWidget:disabled { color: $muted; }
QMainWindow, QDialog, QMainWindow > .QWidget, QMenuBar, QStatusBar, QToolBar { background: $window; }
QToolBar { border: none; spacing: 4px; padding: 6px; }
QPushButton, QToolButton {
    background: $card; color: $ink; border: 2px solid transparent;
    border-radius: ${control_radius}px; min-height: 44px; min-width: 44px; padding: 0 10px;
}
QPushButton:hover, QToolButton:hover, QPushButton:checked, QToolButton:checked { background: $tint; }
QPushButton:pressed, QToolButton:pressed { background: $tint; border-color: $focus; }
QPushButton:default { background: $accent; color: $on_accent; }
QPushButton:default:hover, QPushButton:default:pressed { background: $accent; color: $on_accent; }
QPushButton:focus, QToolButton:focus { border-color: $focus; }
QPushButton:default:focus { border-color: $on_accent; }
QPushButton:disabled, QToolButton:disabled { background: $card; color: $muted; border-color: transparent; }
QLineEdit, QComboBox {
    background: $view; color: $ink; border: 2px solid transparent;
    border-radius: ${control_radius}px; min-height: 44px; padding: 0 10px;
}
QLineEdit { placeholder-text-color: $muted; }
QLineEdit:focus, QComboBox:focus { border-color: $focus; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { color: $muted; }
/* Preserve the spin box's native frame and arrow controls. Taking over only
   its border hides the native increment/decrement arrows in Qt Fusion. */
QAbstractSpinBox { background: $view; color: $ink; min-height: 44px; }
QAbstractSpinBox QLineEdit { background: transparent; border: none; border-radius: 0; min-height: 0; padding: 0; }
QTextEdit, QPlainTextEdit, QAbstractItemView {
    background: $view; color: $ink; border: 2px solid transparent;
    border-radius: ${radius}px; padding: 6px;
}
QTextEdit:focus, QPlainTextEdit:focus, QAbstractItemView:focus { border-color: $focus; }
QAbstractItemView:disabled { color: $muted; }
QListView::item, QTreeView::item, QTableView::item { border: none; border-radius: 4px; }
QListView::item:selected, QTreeView::item:selected, QTableView::item:selected { background: $tint; color: $ink; }
QListView::item:hover:!selected, QTreeView::item:hover:!selected, QTableView::item:hover:!selected { background: $card; }
QHeaderView::section { background: $card; color: $ink; border: none; padding: 10px; }
QTabWidget::pane { background: $view; border: none; border-radius: ${radius}px; padding: 8px; }
QTabBar::tab { background: $card; color: $ink; border: 2px solid transparent; border-radius: ${control_radius}px; min-height: 40px; padding: 2px 12px; margin: 2px; }
QTabBar::tab:selected { background: $tint; }
QTabBar::tab:focus { border-color: $focus; }
QMenu { background: $view; color: $ink; border: none; border-radius: ${radius}px; padding: 8px; }
QMenu::item { border-radius: ${control_radius}px; padding: 12px 28px; min-height: 24px; }
QMenu::item:selected { background: $tint; color: $ink; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $tint; margin: 6px 10px; }
QCheckBox, QRadioButton { min-height: 48px; spacing: 8px; }
QGroupBox { background: $card; border: 1px solid $tint; border-radius: ${radius}px; margin-top: 16px; padding: 12px; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 5px; }
QScrollBar:vertical { background: $window; width: 18px; margin: 0; border-radius: 9px; }
QScrollBar::handle:vertical { background: $muted; min-height: 48px; border: 4px solid $window; border-radius: 9px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: $window; height: 18px; margin: 0; border-radius: 9px; }
QScrollBar::handle:horizontal { background: $muted; min-width: 48px; border: 4px solid $window; border-radius: 9px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { background: $card; color: $ink; border: none; border-radius: ${tooltip_radius}px; padding: 10px; }
""")


def _gtk_css(colours: dict, radius: int, dark: bool, template: str) -> str:
    # Both variants use the resolved profile: an application's dark preference
    # must not silently reverse an explicitly chosen light launch profile.
    shadow = "#110E10" if dark else "@theme_fg_color"
    rest = f"0 3px 5px alpha({shadow}, 0.09)"
    css = Template(template).substitute(
        colours, ko="앱별 프로필", base_css="gtk-dark.css" if dark else "gtk.css", radius=f"{radius}px",
        target="48px", knob_margin="8px", knob_size="32px",
        rest=rest, panel=f"0 7px 14px alpha({shadow}, 0.105)",
        pressed=f"0 1px 2px alpha({shadow}, 0.06)")
    return css + "\n/* Contrast-aware foreground for a user-selected accent. */\n" + (
        "button.suggested-action, button.suggested-action:hover, button.suggested-action:active,\n"
        "check:checked, check:indeterminate, radio:checked, check:checked:hover,\n"
        "check:indeterminate:hover, radio:checked:hover, switch:checked { color: " + colours["on_accent"] + "; }\n"
        "button:focus, entry:focus, list row:focus, checkbutton:focus, radiobutton:focus,\n"
        "switch:focus, scale:focus trough, spinbutton:focus, modelbutton:focus,\n"
        "combobox button:focus, notebook > header > tabs > tab:focus, expander:focus > title { outline-color: " + colours["focus"] + "; }\n"
        "entry:focus, spinbutton:focus:not(.vertical) { box-shadow: inset 0 0 0 2px " + colours["focus"] + ", " + rest + "; }\n"
        "button.suggested-action:focus { outline-color: " + colours["on_accent"] + "; }\n")


def _atomic_text(path: Path, text: str, root: Path) -> None:
    if not path.parent.resolve().is_relative_to(root):
        raise ValueError("생성할 테마 경로가 지정된 캐시 폴더를 벗어납니다.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.parent.resolve().is_relative_to(root):
        raise ValueError("생성할 테마 경로가 지정된 캐시 폴더를 벗어납니다.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".theme-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def build_launch_plan(entry: dict, profile: dict, output_root, *, dark: bool, palette: dict,
                      environment: dict | None = None) -> dict:
    """Generate cached CSS and return argv/env-delta/cwd; never execute a process.

    ``dark`` and ``palette`` are already resolved by the caller. ``environment``
    supplies PATH and the existing XDG_DATA_DIRS for deterministic planning; it is
    neither changed nor returned wholesale. No source desktop/app file is written.
    """
    normalized = validate_profile(profile)
    if type(dark) is not bool:
        raise ValueError("해결한 밝기 값은 불리언이어야 합니다.")
    support = profile_support(entry, normalized["engine"])
    if not support["supported"]:
        raise EntryError(support["code"], support["reason"])
    parent_env = dict(os.environ if environment is None else environment)
    if not isinstance(parent_env.get("PATH", ""), str):
        raise ValueError("실행 파일 검색 경로를 확인해 주세요.")
    executable = shutil.which(support["argv"][0], path=parent_env.get("PATH", os.defpath))
    if executable is None:
        raise EntryError("missing-executable", "실행 파일을 찾을 수 없습니다: " + support["argv"][0])
    executable = str(Path(executable).absolute())
    _check_command(str(Path(executable).resolve()), normalized["engine"])
    if support["cwd"] and not Path(support["cwd"]).is_dir():
        raise EntryError("missing-working-directory", "앱의 작업 폴더를 찾을 수 없습니다.")
    if _entry_key(entry, "TryExec"):
        candidate = _desktop_string(_entry_key(entry, "TryExec"), "TryExec")
        if not shutil.which(candidate, path=parent_env.get("PATH", os.defpath)):
            raise EntryError("missing-try-exec", "앱이 요구하는 실행 파일을 찾을 수 없습니다.")
    colours = _colours(palette, normalized["accent"])
    root = Path(output_root)
    if not root.is_absolute():
        raise ValueError("테마 캐시 폴더는 절대 경로여야 합니다.")
    root = root.resolve()
    if normalized["engine"] == "gtk3" and os.pathsep in str(root):
        raise ValueError("GTK 테마 캐시 경로에는 경로 구분 문자(:)를 사용할 수 없습니다.")
    template = GTK_TEMPLATE.read_text(encoding="utf-8") if normalized["engine"] == "gtk3" else QT_CSS.template
    digest = hashlib.sha256(json.dumps({"version": 1, "profile": normalized, "dark": dark,
                                       "colours": colours, "template": template},
                                      ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    generated = root / ("theme-" + digest)
    if generated.is_symlink():
        raise ValueError("테마 캐시 폴더가 심볼릭 링크로 바뀌어 생성을 중단했습니다.")
    argv = [executable, *support["argv"][1:]]
    env = {}
    files = []
    if normalized["engine"] == "qt":
        style = generated / "qt.qss"
        # Qt drops rounding entirely when opposing radii exceed the available
        # dimension. Buttons/inputs have a 48px minimum outer height; large
        # panels can retain the full 8..40px profile radius.
        _atomic_text(style, QT_CSS.substitute(colours, radius=normalized["radius"],
                                            control_radius=min(normalized["radius"], 24),
                                            tooltip_radius=min(normalized["radius"], 12)), root)
        files.append(str(style))
        argv[1:1] = ["-stylesheet", str(style)]
    else:
        data_root = generated / "gtk-data"
        theme_name = "MarshmallowLab-" + digest
        css = _gtk_css(colours, normalized["radius"], dark, template)
        for filename in ("gtk.css", "gtk-dark.css"):
            path = data_root / "themes" / theme_name / "gtk-3.0" / filename
            _atomic_text(path, css, root)
            files.append(str(path))
        style = Path(files[1 if dark else 0])
        search = parent_env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        if not isinstance(search, str):
            raise ValueError("GTK 데이터 검색 경로를 확인해 주세요.")
        env = {"GTK_THEME": theme_name + (":dark" if dark else ""),
               "XDG_DATA_DIRS": str(data_root) + os.pathsep + search}
    return {"argv": argv, "env": env, "cwd": support["cwd"], "engine": normalized["engine"],
            "dark": dark, "styleFile": str(style), "generatedFiles": files,
            "warnings": support["warnings"], "profile": normalized, "palette": colours}
