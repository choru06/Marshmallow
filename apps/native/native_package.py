"""Select standalone native app runtime files without tests or build caches."""
import errno
import fcntl
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from .app_catalog import REQUIRED_QML
from .task_launcher import desktop_entry

COMPAT_RUNTIME = frozenset('apps/compat/' + name for name in (
    '__init__.py', '__main__.py', 'core.py', 'inspect.py', 'identity.py',
    'catalog.py', 'inventory.py', 'prefixes.py', 'recipes.py', 'resources.py', 'setup.py', 'runtime_manager.py', 'binary_details.py', 'elf_launch.py', 'elf_libraries.py', 'experience.py', 'launch_profile.py', 'scoped_inventory.py', 'package_readiness.py', 'components.py', 'vm.py', 'vm_profiles.py', 'firmware.py', 'tpm.py', 'qmp.py', 'qcow.py', 'vm_backup.py',
    'backup.py', 'energy.py', 'engines.py', 'graphics.py', 'measurement.py', 'pressure.py', 'scopes.py',
))

REQUIRED = COMPAT_RUNTIME | REQUIRED_QML | frozenset({
    'apps/native/app_catalog.py', 'apps/native/launcher.py', 'apps/native/photos_launcher.py',
    'apps/native/files_compat.py', 'apps/native/qml/FilesCompatDialog.qml',
    'apps/native/files_open_request.py', 'apps/native/files_trash_selection.py',
    'apps/native/qml/FilesPreviewDialog.qml', 'apps/native/qml/FilesSplitPane.qml',
    'apps/native/files_batch.py',
    'apps/native/files_trash.py', 'apps/native/files_standard_trash.py', 'apps/native/qml/FilesTrashDialog.qml',
    'apps/native/compat_center.py', 'apps/native/compat_host.py',
    'apps/native/compat_discovery.py', 'apps/native/compat_launcher.py', 'apps/native/compat_wine.py',
    'apps/native/qml/CompatDiscoveryDialog.qml', 'apps/native/qml/CompatSetupDialog.qml', 'apps/native/qml/CompatDiagnosticDialog.qml', 'apps/native/qml/CompatDependencySummary.qml',
    'apps/native/qml/CompatWineRecipeEditor.qml', 'apps/native/qml/CompatExperiencePanel.qml', 'apps/native/qml/CompatComponentPanel.qml', 'apps/native/qml/CompatRepairDialog.qml', 'apps/native/qml/CompatLaunchProfileFields.qml', 'apps/native/qml/CompatScopedDialog.qml', 'apps/native/qml/CompatPackageReadinessPanel.qml', 'apps/native/qml/CompatElfLibrariesPanel.qml',
    'apps/native/compat_vm.py', 'apps/native/qml/CompatVMDialog.qml',
    'apps/native/qml/CompatVMControlDialog.qml',
    'apps/native/__init__.py', 'apps/native/__main__.py', 'apps/native/core.py',
    'apps/native/diagnostic.py',
    'apps/native/host.py', 'apps/native/theme_reload.py', 'apps/native/shared_js.py', 'apps/native/process_host.py', 'apps/native/native_package.py',
    'apps/native/future_delivery.py',
    'apps/native/files_properties.py', 'apps/native/qml/FilesPropertiesDialog.qml',
    'apps/native/files_zip.py', 'apps/native/files_png_box.py', 'apps/native/files_png_preview.py',
    'apps/native/music_core.py', 'apps/native/music_host.py',
    'apps/native/video_core.py', 'apps/native/video_host.py',
    'apps/native/qml/VideoReview.js',
    'apps/native/reader_core.py', 'apps/native/reader_host.py', 'apps/native/reader_network.py',
    'apps/native/reader_opml.py', 'apps/native/qml/ReaderArticle.qml',
    'apps/native/board_core.py', 'apps/native/board_host.py',
    'apps/native/qml/ReferenceCard.qml',
    'apps/native/notes_files.py', 'apps/native/notes_store.py',
    'apps/native/photo_history.py', 'apps/native/photos.py', 'apps/native/photos_host.py',
    'apps/native/qml/Photos.qml', 'apps/native/qml/PhotosTools.qml',
    'apps/native/pdf_core.py', 'apps/native/pdf_host.py', 'apps/native/pdf_render_cache.py',
    'apps/native/qml/Pdf.qml', 'apps/native/qml/PdfTools.qml',
    'apps/native/task_launcher.py', 'apps/native/processes.py', 'apps/native/process_stop.py',
    'apps/native/archive_catalog.py', 'apps/native/archive_fs.py',
    'apps/native/archive_host.py', 'apps/native/archive_zip.py',
    'apps/native/font_catalog.py', 'apps/native/fonts_host.py',
    'apps/native/qml/FontPreview.qml',
    'apps/native/disk_host.py', 'apps/native/disk_scan.py',
    'apps/native/qml/DiskAnalyzer.qml', 'apps/native/qml/DiskBreakdown.qml',
    'apps/native/calendar_core.py', 'apps/native/calendar_host.py',
    'apps/native/qml/CalendarEditor.qml',
    'apps/native/task_store.py', 'apps/native/tasks_host.py',
    'apps/native/qml/TaskEditor.qml',
    'apps/native/planning_backup.py', 'apps/native/planning_backup_host.py',
    'apps/native/qml/PlanningBackupDialog.qml', 'apps/native/qml/PlanningDateDialog.qml',
    'apps/native/qml/PlanningDiscardDialog.qml',
    'apps/native/clipboard_history.py', 'apps/native/clipboard_host.py', 'apps/native/qml/ClipboardManager.qml',
    'apps/native/process_io.py', 'apps/native/qml/ResourceIoPanel.qml',
    'apps/native/process_resources.py', 'apps/native/process_tree.py', 'apps/native/process_gpu.py',
    'apps/native/process_intel.py', 'apps/native/process_nvidia.py', 'apps/native/process_drm.py',
    'apps/native/process_gpu_refresh.py', 'apps/native/process_view.py',
    'apps/native/intents.py', 'apps/native/qml/ResourceDialog.qml',
    'apps/native/qml/ResourceGraph.qml',
    'apps/native/qml/Marshmallow/Kit/qmldir', 'source/design.json',
    *('apps/native/qml/Marshmallow/Kit/' + name for name in (
        'MallowWindow.qml', 'MallowLabel.qml', 'MallowButton.qml', 'MallowCard.qml',
        'MallowConfirmDialog.qml', 'MallowField.qml', 'MallowInputWell.qml', 'MallowMaterialSurface.qml',
        'MallowLocalBlur.qml', 'MallowPageMotion.qml', 'MallowPressMotion.qml', 'MallowTactileRim.qml', 'MallowKeys.js', 'MallowContact.js',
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
    for folder in (root/'apps', native, qml, root/'source', root/'apps/compat'):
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
    for relative in sorted(COMPAT_RUNTIME):
        add(root / relative)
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
