"""Select standalone native app runtime files without tests or build caches."""
import errno
import fcntl
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from .task_launcher import desktop_entry
from .app_catalog import CATALOG

REQUIRED = frozenset({
    'apps/native/app_catalog.py', 'apps/native/launcher.py', 'apps/native/diagnostic.py',
    *('apps/native/qml/' + app.qml for app in CATALOG.values()),
    'apps/native/archive_fs.py', 'apps/native/archive_zip.py',
    'apps/native/archive_catalog.py', 'apps/native/archive_host.py', 'apps/native/qml/ArchiveManager.qml',
    'apps/native/__init__.py', 'apps/native/__main__.py', 'apps/native/core.py',
    'apps/native/host.py', 'apps/native/process_host.py', 'apps/native/native_package.py',
    'apps/native/task_launcher.py', 'apps/native/processes.py', 'apps/native/process_stop.py',
    'apps/native/process_io.py', 'apps/native/qml/ResourceIoPanel.qml',
    'apps/native/calculation_notebook.py', 'apps/native/qml/CalculatorNotebook.qml',
    'apps/native/qml/NoteOutline.js', 'apps/native/qml/Notes.qml',
    'apps/native/process_resources.py', 'apps/native/process_tree.py', 'apps/native/process_gpu.py',
    'apps/native/process_intel.py', 'apps/native/process_nvidia.py', 'apps/native/process_drm.py',
    'apps/native/process_gpu_refresh.py',
    'apps/native/files.py', 'apps/native/files_host.py', 'apps/native/files_transfer.py',
    'apps/native/files_open.py', 'apps/native/files_preview.py', 'apps/native/files_image_preview.py',
    'apps/native/files_places.py', 'apps/native/files_tabs.py',
    'apps/native/qml/Files.qml', 'apps/native/qml/FilesSplitPane.qml',
    'apps/native/app_runtime.py', 'apps/native/photo_history.py', 'apps/native/photos.py',
    'apps/native/photos_host.py', 'apps/native/photos_launcher.py',
    'apps/native/notes_files.py', 'apps/native/notes_store.py',
    'apps/native/qml/Photos.qml', 'apps/native/qml/PhotosTools.qml',
    'apps/native/pdf_core.py', 'apps/native/pdf_host.py',
    'apps/native/qml/Pdf.qml', 'apps/native/qml/PdfTools.qml',
    'apps/native/calendar_core.py', 'apps/native/calendar_host.py',
    'apps/native/qml/Calendar.qml', 'apps/native/qml/CalendarEditor.qml',
    'apps/native/task_store.py', 'apps/native/tasks_host.py', 'apps/native/planning_backup.py',
    'apps/native/planning_backup_host.py', 'apps/native/qml/PlanningBackupDialog.qml',
    'apps/native/qml/Tasks.qml', 'apps/native/qml/TaskEditor.qml',
    'apps/native/font_catalog.py',
    'apps/native/fonts_host.py',
    'apps/native/qml/FontPreview.qml',
    'apps/native/qml/Fonts.qml',
    'apps/native/disk_host.py',
    'apps/native/disk_scan.py',
    'apps/native/qml/DiskAnalyzer.qml',
    'apps/native/qml/DiskBreakdown.qml',
    'apps/native/clipboard_history.py',
    'apps/native/clipboard_host.py',
    'apps/native/qml/ClipboardManager.qml',
    'apps/native/qml/Reader.qml',
    'apps/native/qml/ReaderArticle.qml',
    'apps/native/reader_core.py',
    'apps/native/reader_host.py',
    'apps/native/reader_network.py',
    'apps/native/reader_opml.py',
    'apps/native/qml/VideoPlayer.qml',
    'apps/native/qml/VideoReview.js',
    'apps/native/video_core.py',
    'apps/native/video_host.py',
    'apps/native/music_core.py',
    'apps/native/music_host.py',
    'apps/native/qml/Music.qml',
    'apps/native/board_core.py',
    'apps/native/board_host.py',
    'apps/native/qml/ReferenceBoard.qml',
    'apps/native/qml/ReferenceCard.qml',
    'apps/native/intents.py', 'apps/native/qml/Processes.qml', 'apps/native/qml/ResourceDialog.qml',
    'apps/native/qml/ResourceGraph.qml',
    'apps/native/qml/Marshmallow/Kit/qmldir', 'source/design.json',
    *('apps/native/qml/Marshmallow/Kit/' + name for name in (
        'MallowWindow.qml', 'MallowLabel.qml', 'MallowButton.qml', 'MallowCard.qml',
        'MallowConfirmDialog.qml', 'MallowField.qml', 'MallowMaterialSurface.qml',
        'MallowLocalBlur.qml', 'MallowPageMotion.qml', 'MallowPressMotion.qml', 'MallowKeys.js',
    )),
})


def _directory(path):
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f'not a native source directory: {path}')


def _regular(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f'not a regular native source file: {path}')


def native_sources(root):
    root = Path(root)
    native = root / 'apps/native'
    qml = native / 'qml'
    for folder in (root/'apps', native, qml, root/'source'):
        _directory(folder)
    files = {}

    def add(path):
        _regular(path)
        files[path.relative_to(root).as_posix()] = path

    for child in sorted(native.iterdir()):
        if child.suffix == '.py' or child.name == 'README.ko.md':
            add(child)
    pending = [qml]
    while pending:
        folder = pending.pop()
        _directory(folder)
        for child in sorted(folder.iterdir()):
            if child.name == '__pycache__':
                continue
            mode = child.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f'symlink in native QML tree: {child}')
            if stat.S_ISDIR(mode):
                pending.append(child)
            elif child.suffix in ('.qml', '.js') or child.name == 'qmldir':
                add(child)
    add(root/'source/design.json')
    missing = REQUIRED - files.keys()
    if missing:
        raise ValueError('missing native runtime files: ' + ', '.join(sorted(missing)))
    return files


def managed_entry(bundle):
    # Distinguish receipt-owned entries from manual task_launcher registrations.
    return desktop_entry(bundle, Path('/usr/bin/python3')) + b'X-Marshmallow-Managed=standalone\n'


@contextmanager
def bundle_lock(base, *, exclusive):
    """Stable directory lock shared by installed apps and installer mutations."""
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def installed_bundle_guard(root):
    root = Path(root)
    if root.parent.name == 'marshmallow-standalone':
        before = root.lstat()
        if not stat.S_ISDIR(before.st_mode):
            raise ValueError("installed bundle is not a directory")
        with bundle_lock(root.parent, exclusive=False):
            after = root.lstat()
            if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise BlockingIOError(errno.EAGAIN, "installed bundle changed during startup")
            yield
    else:
        yield
