"""Static native app metadata. This module does not import Qt or open user data."""
from dataclasses import dataclass
from pathlib import Path
import stat


@dataclass(frozen=True)
class App:
    id: str
    qml: str
    name: str
    ko: str
    generic: str = ""
    icon: str = ""
    categories: str = ""
    keywords: str = ""
    optional: tuple[tuple[str, str], ...] = ()
    menu: bool = True
    companion_files: tuple[str, ...] = ()
    local_file_types: tuple[str, ...] = ()

    @property
    def icon_id(self):
        return self.desktop_id.removesuffix(".desktop")

    @property
    def desktop_id(self):
        return f"org.marshmallow.{self.id}.desktop"

    @property
    def files(self):
        return (f"qml/{self.qml}", *self.companion_files)

    def is_available(self, root):
        native = Path(root) / "apps/native"
        try:
            return all(stat.S_ISREG((native / name).lstat().st_mode) for name in self.files)
        except (FileNotFoundError, NotADirectoryError):
            return False


_MULTIMEDIA = ("PySide6.QtMultimedia", "PySide6-Addons==6.12.1")
_IMAGE = ("PIL.Image", "Pillow==12.3.0")

_SHIPPED = (
    App("files", "Files.qml", "Files", "파일", "File Manager", "system-file-manager",
        "System;FileTools;FileManager;", "File;Folder;Explorer;파일;폴더;",
        local_file_types=("inode/directory",)),
    App("notes", "Notes.qml", "Notes", "메모", "Notes", "accessories-text-editor",
        "Office;", "Note;Markdown;메모;문서;"),
    App("calendar", "Calendar.qml", "Calendar", "캘린더", "Calendar", "office-calendar",
        "Office;Calendar;", "Calendar;Event;일정;달력;"),
    App("tasks", "Tasks.qml", "Tasks", "할 일", "Task Planner", "view-task",
        "Office;ProjectManagement;", "Task;Todo;할일;프로젝트;"),
    App("calculator", "Calculator.qml", "Calculator", "계산기", "Calculator",
        "accessories-calculator", "Utility;Calculator;", "Calculator;Math;계산;수학;"),
    App("video", "VideoPlayer.qml", "Video", "동영상", "Video Player", "applications-multimedia",
        "AudioVideo;Video;Player;", "Video;Subtitle;동영상;자막;", optional=(_MULTIMEDIA,)),
    App("music", "Music.qml", "Music", "음악", "Music Player", "multimedia-player",
        "AudioVideo;Audio;Player;", "Music;Audio;음악;재생;",
        optional=(_MULTIMEDIA, ("mutagen", "mutagen==1.47.0"), _IMAGE)),
    App("processes", "Processes.qml", "Task Manager", "작업 관리자", "System Monitor",
        "utilities-system-monitor", "System;Monitor;", "CPU;RAM;GPU;프로세스;성능;"),
    App("reference", "ReferenceBoard.qml", "Reference Board", "레퍼런스", "Reference Board",
        "applications-graphics", "Graphics;", "Reference;Moodboard;레퍼런스;보드;", optional=(_IMAGE,)),
    App("archive", "ArchiveManager.qml", "Archive Manager", "압축 관리자", "Archive Manager",
        "package-x-generic", "Utility;Archiving;", "ZIP;Archive;압축;해제;"),
    App("reader", "Reader.qml", "Reader", "리더", "Feed Reader", "application-rss+xml",
        "Network;News;", "RSS;Atom;Reader;뉴스;리더;"),
    App("photos", "Photos.qml", "Photos", "사진", "Photo Viewer", "image-x-generic",
        "Graphics;Photography;", "Photo;Image;사진;이미지;",
        local_file_types=("image/png", "image/jpeg", "image/webp", "image/bmp")),
    App("pdf", "Pdf.qml", "PDF", "PDF", "PDF Viewer", "application-pdf",
        "Office;Viewer;", "PDF;Document;문서;", optional=(("pypdfium2", "pypdfium2==5.8.0"), _IMAGE)),
    App("fonts", "Fonts.qml", "Fonts", "글꼴", "Font Browser", "preferences-desktop-font",
        "Utility;Graphics;", "Fonts;Typeface;Glyph;글꼴;폰트;"),
    App("compat", "CompatCenter.qml", "Compatibility Center", "앱 센터", menu=False),
    App("gallery", "Gallery.qml", "Gallery", "갤러리", menu=False),
)

# These products become available when their independent ports supply the payload.
_PENDING = (
    App("disk", "DiskAnalyzer.qml", "Disk Analyzer", "디스크 분석기", "Disk Analyzer",
        "drive-harddisk", "System;FileTools;", "Disk;Storage;디스크;용량;",
        companion_files=("disk_host.py", "disk_scan.py", "qml/DiskBreakdown.qml")),
    App("clipboard", "ClipboardManager.qml", "Clipboard", "클립보드", "Clipboard Manager",
        "edit-paste", "Utility;", "Clipboard;Text;클립보드;텍스트;",
        companion_files=("clipboard_host.py", "clipboard_history.py")),
)

CATALOG = {app.id: app for app in (*_SHIPPED, *_PENDING)}
APPS = tuple(app for app in CATALOG.values() if app.menu)
DESKTOP_IDS = frozenset(app.desktop_id for app in APPS)
# Scope this rollout to the three approved artworks. Other apps keep their
# installed theme icons. The app id doubles as the XDG icon name.
ARTWORK_IDS = frozenset({"files", "notes", "photos"})
ARTWORK_SIZE = 96


def artwork_path(root, app_id, extension):
    if app_id not in ARTWORK_IDS or extension not in ("svg", "png"):
        return None
    return Path(root) / "apps/native/icons" / f"{app_id}.{extension}"


REQUIRED_QML = frozenset(f"apps/native/qml/{app.qml}" for app in _SHIPPED)


def available_apps(root, *, menu=False):
    apps = APPS if menu else CATALOG.values()
    return tuple(app for app in apps if app.is_available(root))
