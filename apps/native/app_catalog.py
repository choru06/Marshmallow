"""Static app metadata; importing this module never loads Qt or user data."""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class App:
    id: str
    qml: str
    name: str
    ko: str
    generic: str
    icon: str
    categories: str
    keywords: str
    optional: tuple = ()
    packages: str = ''
    store: str = ''
    availability: str = ''
    cleanup: str = ''

    @property
    def desktop_id(self):
        return 'org.marshmallow.' + self.id + '.desktop'


APPS = (
    App('files', 'Files.qml', 'Files', '파일', 'File Manager', 'system-file-manager', 'System;FileTools;FileManager;', 'File;Folder;Explorer;파일;폴더;', cleanup='wait_for_scan'),
    App('notes', 'Notes.qml', 'Notes', '메모', 'Notes', 'accessories-text-editor', 'Office;', 'Note;Markdown;메모;문서;', store='notes_path', availability='notesAvailable', cleanup='close_store'),
    App('photos', 'Photos.qml', 'Photos', '사진', 'Photo Viewer', 'applications-graphics', 'Graphics;Viewer;Photography;', 'Photo;Image;사진;이미지;', cleanup='wait_for_photos'),
    App('pdf', 'Pdf.qml', 'PDF', 'PDF', 'PDF Viewer', 'application-pdf', 'Office;Viewer;', 'PDF;Document;문서;', ('pypdfium2', 'PIL.Image'), 'pypdfium2==5.8.0 Pillow==12.3.0', cleanup='wait_for_pdf'),
    App('calendar', 'Calendar.qml', 'Calendar', '캘린더', 'Calendar', 'office-calendar', 'Office;Calendar;', 'Calendar;Event;일정;달력;', store='calendar_path', availability='calendarAvailable', cleanup='close_calendar'),
    App('tasks', 'Tasks.qml', 'Tasks', '할 일', 'Task Planner', 'view-task', 'Office;ProjectManagement;', 'Task;Todo;할일;프로젝트;', store='tasks_path', availability='tasksAvailable', cleanup='close_tasks'),
    App('calculator', 'Calculator.qml', 'Calculator', '계산기', 'Calculator', 'accessories-calculator', 'Utility;Calculator;', 'Calculator;Math;계산;수학;'),
    App('video', 'VideoPlayer.qml', 'Video', '동영상', 'Video Player', 'applications-multimedia', 'AudioVideo;Video;Player;', 'Video;Subtitle;동영상;자막;', ('PySide6.QtMultimedia',), 'PySide6-Addons==6.12.1'),
    App('music', 'Music.qml', 'Music', '음악', 'Music Player', 'multimedia-player', 'AudioVideo;Audio;Player;', 'Music;Audio;음악;재생;', ('PySide6.QtMultimedia', 'mutagen', 'PIL.Image'), 'PySide6-Addons==6.12.1 mutagen==1.47.0 Pillow==12.3.0', 'music_path', 'musicAvailable', 'close_music'),
    App('processes', 'Processes.qml', 'Task Manager', '작업 관리자', 'System Monitor', 'utilities-system-monitor', 'System;Monitor;', 'CPU;RAM;GPU;프로세스;성능;', cleanup='wait_for_monitor'),
    App('fonts', 'Fonts.qml', 'Fonts', '글꼴', 'Font Viewer', 'preferences-desktop-font', 'Graphics;Viewer;', 'Font;Typography;글꼴;폰트;', store='fonts_path', availability='favoritesAvailable', cleanup='close_fonts'),
    App('reference', 'ReferenceBoard.qml', 'Reference Board', '레퍼런스', 'Reference Board', 'applications-graphics', 'Graphics;', 'Reference;Moodboard;레퍼런스;보드;', ('PIL.Image',), 'Pillow==12.3.0', 'board_path', 'boardAvailable', 'close_board'),
    App('disk', 'DiskAnalyzer.qml', 'Disk Analyzer', '디스크 분석기', 'Disk Analyzer', 'drive-harddisk', 'System;FileTools;', 'Disk;Storage;디스크;용량;', cleanup='close_disk'),
    App('archive', 'ArchiveManager.qml', 'Archive Manager', '압축 관리자', 'Archive Manager', 'package-x-generic', 'Utility;Archiving;', 'ZIP;Archive;압축;해제;', cleanup='close_archive'),
    App('clipboard', 'ClipboardManager.qml', 'Clipboard', '클립보드', 'Clipboard Manager', 'edit-paste', 'Utility;', 'Clipboard;Text;클립보드;텍스트;', cleanup='close_clipboard'),
    App('reader', 'Reader.qml', 'Reader', '리더', 'Feed Reader', 'application-rss+xml', 'Network;News;', 'RSS;Atom;Reader;뉴스;리더;', store='reader_path', availability='readerAvailable', cleanup='close_reader'),
)
GALLERY = App('gallery', 'Gallery.qml', 'Gallery', '갤러리', 'Component Gallery', 'applications-graphics', 'Development;', 'Gallery;MallowKit;')
CATALOG = {app.id: app for app in (*APPS, GALLERY)}
DESKTOP_IDS = frozenset(app.desktop_id for app in APPS)


def smoke_options(app_id, directory):
    """Use only disposable app data for runtime diagnostics."""
    app = CATALOG[app_id]
    directory = Path(directory)
    if app_id == 'files':
        home = directory / 'home'
        home.mkdir(mode=0o700)
        return {'files_home': home, 'favorites_path': directory / 'private/favorites.json'}
    if app.store:
        return {app.store: directory / 'private/store.sqlite3'}
    return {}
