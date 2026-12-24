"""Select standalone native app runtime files without tests or build caches."""
import re
import stat
from pathlib import Path

from .app_catalog import ARTWORK_IDS, CATALOG, REQUIRED_QML, artwork_path
from .bundle_guard import bundle_lock, installed_bundle_guard
from .task_launcher import desktop_entry

COMPAT_RUNTIME = frozenset('apps/compat/' + name for name in (
    '__init__.py', '__main__.py', 'core.py', 'inspect.py', 'identity.py',
    'catalog.py', 'inventory.py', 'prefixes.py', 'recipes.py', 'resources.py', 'setup.py', 'runtime_manager.py', 'binary_details.py', 'elf_launch.py', 'elf_libraries.py', 'experience.py', 'launch_profile.py', 'scoped_inventory.py', 'package_readiness.py', 'components.py', 'vm.py', 'vm_profiles.py', 'firmware.py', 'tpm.py', 'qmp.py', 'qcow.py', 'vm_backup.py',
    'backup.py', 'energy.py', 'engines.py', 'graphics.py', 'measurement.py', 'pressure.py', 'scopes.py',
))

# Selected and copied by the shell installer, not copied a second time by
# native_sources: overlapping parent and child payloads would break staging.
SHARED_KIT_FILES = frozenset({
    'companion-shell/mallow-kit/MallowAction.qml',
    'companion-shell/mallow-kit/SemanticKeys.js',
    'companion-shell/mallow-kit/LayoutOrder.js',
    'companion-shell/mallow-kit/MaterialDecoration.qml',
    'companion-shell/mallow-kit/MaterialFinishPolicy.js',
    'companion-shell/mallow-kit/CrystalFinish.js',
    'companion-shell/mallow-kit/EdgeDetail.js',
})

REQUIRED = COMPAT_RUNTIME | REQUIRED_QML | frozenset({
    *(f'apps/native/icons/{app_id}.svg' for app_id in ARTWORK_IDS),
    'apps/native/app_catalog.py', 'apps/native/launcher.py', 'apps/native/photos_launcher.py',
    'apps/native/files_compat.py', 'apps/native/qml/FilesCompatDialog.qml',
    'apps/native/files_open_with.py', 'apps/native/qml/FilesOpenWithDialog.qml',
    'apps/native/files_launch.py', 'apps/native/files_open_request.py', 'apps/native/files_trash_selection.py',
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
    'apps/native/bundle_guard.py',
    'apps/native/host.py', 'apps/native/theme_reload.py', 'apps/native/shared_js.py', 'apps/native/process_host.py', 'apps/native/native_package.py',
    'apps/native/future_delivery.py', 'apps/native/worker_submission.py',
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
        'MallowLocalBlur.qml', 'MallowPageMotion.qml', 'MallowPressMotion.qml', 'MallowTactileRim.qml', 'MallowContact.js',
        'MallowAdaptivePane.qml', 'MallowSwitch.qml', 'MallowTabBar.qml', 'MallowTabButton.qml',
        'MallowTextArea.qml', 'BlockLayout.js', 'MallowDialogGeometry.js', 'MallowPaneGeometry.js',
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
    for folder in (root/'companion-shell', root/'companion-shell/mallow-kit'):
        try:
            _directory(folder)
        except FileNotFoundError as error:
            raise ValueError(f'missing shared MallowKit directory: {folder.relative_to(root)}') from error
    for relative in sorted(SHARED_KIT_FILES):
        try:
            _regular(root / relative)
        except FileNotFoundError as error:
            raise ValueError(f'missing shared MallowKit file: {relative}') from error
    files = {}

    def add(path):
        _regular(path)
        files[path.relative_to(root).as_posix()] = path

    for child in sorted(native.iterdir()):
        if child.suffix == '.py' or child.name == 'README.ko.md':
            add(child)
    _directory(native / 'icons')
    for app_id in sorted(ARTWORK_IDS):
        icon = artwork_path(root, app_id, 'svg')
        if icon.exists() or icon.is_symlink():
            add(icon)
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


def menu_icons(source):
    """Named PNG fallbacks for clients without xdg-toplevel-icon support."""
    directory = Path(source) / 'apps/native/icons'
    _directory(directory)
    icons = {}
    for app_id in sorted(ARTWORK_IDS):
        png = artwork_path(source, app_id, 'png')
        _regular(png)
        icons[CATALOG[app_id].icon_id + '.png'] = png
    return icons


def menu_entries(source, bundle, python):
    """Render the normal launcher entries for the destination, before copying it."""
    from .app_catalog import available_apps
    from .launcher import desktop_entry as render

    # A venv under HOME can contain Unicode letters too. Keep the launcher's
    # punctuation allowlist and quote only the executable argument in Exec.
    python = Path(python)
    executable = str(python)
    if not re.fullmatch(r'/[\w./ -]+', executable) or '..' in python.parts:
        raise ValueError('Python 실행 경로를 확인하세요. ' + executable)
    exec_arg = (f'"{executable}"' if ' ' in executable else executable).encode('utf-8')
    try_exec = executable.replace(' ', r'\s').encode('utf-8')
    root = str(bundle)
    if not bundle.is_absolute() or '..' in bundle.parts or not root.isprintable():
        raise ValueError('앱 실행 경로를 확인하세요. ' + root)
    working_dir = root.replace('\\', r'\\').replace(' ', r'\s').encode('utf-8')
    entries = {}
    for app in available_apps(source, menu=True):
        entry = render(app.id, Path('/bundle'), Path('/python'))
        if app.id in ARTWORK_IDS:
            entry = entry.replace(f'\nIcon={app.icon}\n'.encode(), f'\nIcon={app.icon_id}\n'.encode(), 1)
        entry = entry.replace(b'\nExec=/python ', b'\nExec=' + exec_arg + b' ')
        entry = entry.replace(b'\nTryExec=/python\n', b'\nTryExec=' + try_exec + b'\n')
        entries[app.desktop_id] = entry.replace(b'\nPath=/bundle\n', b'\nPath=' + working_dir + b'\n')
    return entries
