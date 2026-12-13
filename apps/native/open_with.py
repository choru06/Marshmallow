"""Read-only "open with another app" candidates from installed desktop entries.

No Qt, GIO or subprocess. This only reads XDG ``applications`` directories
and ``mimeapps.list`` files and never launches anything: callers show the
returned rows and keep their own confirmation before any launch. Parsing is
split into pure functions so it can be tested without a desktop session.

Lookup and precedence follow the Rust ``default-apps`` helper
(companion-shell/standalone/rust/src/default_apps.rs): the same mimeapps.list
order, removals that apply to their own list and less important ones, and
the first installed default of the most important list. The Python apps
cannot call that helper in-process, so the read-only part is mirrored here.
"""
import os
from pathlib import Path
import shutil
from threading import Lock
import unicodedata

# Small, explicit suffix table. shared-mime-info names, as used by MimeType=.
_SUFFIX_MIME = {
    '.txt': 'text/plain', '.log': 'text/x-log', '.md': 'text/markdown',
    '.markdown': 'text/markdown', '.csv': 'text/csv', '.json': 'application/json',
    '.py': 'text/x-python', '.js': 'application/javascript', '.qml': 'text/x-qml',
    '.rs': 'text/rust', '.toml': 'application/toml', '.yaml': 'application/x-yaml',
    '.yml': 'application/x-yaml', '.ini': 'text/plain', '.xml': 'application/xml',
    '.html': 'text/html', '.htm': 'text/html', '.css': 'text/css',
    '.obj': 'model/obj', '.mtl': 'model/mtl', '.gltf': 'model/gltf+json',
    '.glb': 'model/gltf-binary', '.usda': 'model/vnd.usda', '.blend': 'application/x-blender',
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
    '.gif': 'image/gif', '.bmp': 'image/bmp', '.svg': 'image/svg+xml', '.tif': 'image/tiff',
    '.tiff': 'image/tiff', '.heic': 'image/heif', '.avif': 'image/avif',
    '.pdf': 'application/pdf', '.zip': 'application/zip', '.tar': 'application/x-tar',
    '.tgz': 'application/x-compressed-tar', '.gz': 'application/gzip',
    '.bz2': 'application/x-bzip2', '.xz': 'application/x-xz', '.zst': 'application/zstd',
    '.7z': 'application/x-7z-compressed', '.rar': 'application/vnd.rar',
    '.mp3': 'audio/mpeg', '.flac': 'audio/flac', '.ogg': 'audio/ogg', '.wav': 'audio/x-wav',
    '.mp4': 'video/mp4', '.mkv': 'video/x-matroska', '.webm': 'video/webm',
    '.odt': 'application/vnd.oasis.opendocument.text',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    '.hwp': 'application/x-hwp', '.hwpx': 'application/hwp+zip',
}
_TAR_SUFFIX = {
    '.gz': 'application/x-compressed-tar', '.bz2': 'application/x-bzip2-compressed-tar',
    '.xz': 'application/x-xz-compressed-tar', '.zst': 'application/x-zstd-compressed-tar',
}
# A handler of the parent type also accepts these (shared-mime-info sub-class-of).
_PARENTS = {
    'application/json': 'application/javascript', 'application/javascript': 'text/plain',
    'application/xml': 'text/plain', 'application/toml': 'text/plain',
    'application/x-yaml': 'text/plain', 'model/gltf+json': 'application/json',
    'application/x-compressed-tar': 'application/gzip',
    'application/x-bzip2-compressed-tar': 'application/x-bzip2',
    'application/x-xz-compressed-tar': 'application/x-xz',
    'application/x-zstd-compressed-tar': 'application/zstd',
    'application/hwp+zip': 'application/zip',
}
OCTET = 'application/octet-stream'
MAX_ENTRY_BYTES = 64 * 1024
MAX_ENTRIES_PER_ROOT = 4096
MAX_DEPTH = 3
MAX_ROWS = 50
MAX_LABEL = 160


def guess_mime(path):
    """MIME type from the file name only; no content is read."""
    name = os.path.basename(os.fsdecode(path) if not isinstance(path, str) else path).casefold()
    stem, dot, suffix = name.rpartition('.')
    if not dot or not stem:
        return OCTET
    suffix = '.' + suffix
    if suffix in _TAR_SUFFIX and stem.endswith('.tar'):
        return _TAR_SUFFIX[suffix]
    return _SUFFIX_MIME.get(suffix, OCTET)


def mime_family(mime):
    """The type itself, then its parents (text/* also accepts text/plain)."""
    chain, seen = [], set()
    while mime and mime not in seen and len(chain) < 8:
        chain.append(mime)
        seen.add(mime)
        mime = _PARENTS.get(mime) or ('text/plain' if mime.startswith('text/') else '')
    return tuple(chain)


def _clean_label(value):
    text = ''.join(ch for ch in value if unicodedata.category(ch) not in ('Cc', 'Cf', 'Cs'))
    return text.strip()[:MAX_LABEL]


def _split_list(value):
    return [item.strip() for item in value.split(';') if item.strip()]


def parse_desktop_entry(text):
    """Return the [Desktop Entry] group's keys; later duplicate keys are ignored."""
    group, keys = None, {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            if group == 'Desktop Entry':
                break
            group = line[1:-1]
            continue
        if group != 'Desktop Entry' or '=' not in line:
            continue
        key, value = line.split('=', 1)
        keys.setdefault(key.strip(), value.strip())
    return keys


def _locales(env):
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = env.get(name, '')
        if value and value not in ('C', 'POSIX') and not value.startswith('C.'):
            base = value.split('.', 1)[0].split('@', 1)[0]
            language = base.split('_', 1)[0]
            return tuple(dict.fromkeys((base, language)))
    # The Marshmallow UI is Korean first.
    return ('ko',)


def _localized(keys, name, locales):
    for locale in locales:
        value = keys.get(f'{name}[{locale}]')
        if value:
            return value
    return keys.get(name, '')


def _executable(value):
    if not value:
        return True
    if os.path.isabs(value):
        return os.path.isfile(value) and os.access(value, os.X_OK)
    return shutil.which(value) is not None


def exec_program(value):
    """The program of an Exec line (first word, quotes removed); '' if unusable."""
    value = value.strip()
    if value.startswith('"'):
        end = value.find('"', 1)
        program = value[1:end] if end > 0 else ''
    else:
        program = value.split(None, 1)[0] if value else ''
    # A field code or an environment assignment is not a program name.
    if not program or program.startswith('%') or '=' in program:
        return ''
    return program


def desktop_app(desktop_id, keys, env):
    """A launchable Application row and its MIME types, or None to ignore it.

    The Exec program and TryExec must exist; ``shown`` is False for
    NoDisplay or OnlyShowIn/NotShowIn entries, which only a default may use.
    """
    program = exec_program(keys.get('Exec', ''))
    if (keys.get('Type') != 'Application' or keys.get('Hidden', '').lower() == 'true'
            or not program or not _executable(program) or not _executable(keys.get('TryExec', ''))):
        return None
    desktops = {item.casefold() for item in env.get('XDG_CURRENT_DESKTOP', '').split(':') if item}
    only = {item.casefold() for item in _split_list(keys.get('OnlyShowIn', ''))}
    hidden_in = {item.casefold() for item in _split_list(keys.get('NotShowIn', ''))}
    shown = (keys.get('NoDisplay', '').lower() != 'true'
             and not (only and not only & desktops) and not hidden_in & desktops)
    label = _clean_label(_localized(keys, 'Name', _locales(env))) or desktop_id
    icon = _clean_label(keys.get('Icon', ''))
    return {'id': desktop_id, 'name': label, 'icon': icon, 'shown': shown,
            'mimeTypes': tuple(_split_list(keys.get('MimeType', '')))}


def parse_mimeapps(text):
    """Groups of a mimeapps.list: Default/Added/Removed, each mime -> ids."""
    sections = {'Default Applications': {}, 'Added Associations': {}, 'Removed Associations': {}}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = sections.get(line[1:-1])
            continue
        if current is None or '=' not in line:
            continue
        mime, value = line.split('=', 1)
        current.setdefault(mime.strip(), _split_list(value))
    return {'default': sections['Default Applications'], 'added': sections['Added Associations'],
            'removed': sections['Removed Associations']}


def _absolute_home(env, name, default):
    value = env.get(name, '')
    if value and os.path.isabs(value):
        return Path(value)
    home = env.get('HOME', '')
    return Path(home) / default if home and os.path.isabs(home) else None


def data_roots(env):
    """XDG data directories, highest precedence first; relative entries are ignored."""
    roots = []
    home = _absolute_home(env, 'XDG_DATA_HOME', '.local/share')
    if home is not None:
        roots.append(home)
    system = env.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
    roots.extend(Path(item) for item in system.split(':') if os.path.isabs(item))
    return tuple(dict.fromkeys(roots))


def mimeapps_files(env):
    """mimeapps.list lookup order of the XDG MIME applications specification."""
    desktops = [item.casefold() for item in env.get('XDG_CURRENT_DESKTOP', '').split(':') if item]
    names = [f'{desktop}-mimeapps.list' for desktop in desktops] + ['mimeapps.list']
    dirs = []
    config = _absolute_home(env, 'XDG_CONFIG_HOME', '.config')
    if config is not None:
        dirs.append(config)
    dirs.extend(Path(item) for item in (env.get('XDG_CONFIG_DIRS') or '/etc/xdg').split(':')
                if os.path.isabs(item))
    dirs.extend(root / 'applications' for root in data_roots(env))
    return tuple(directory / name for directory in dict.fromkeys(dirs) for name in names)


def _read_small(path):
    try:
        with open(path, 'rb') as stream:
            data = stream.read(MAX_ENTRY_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_ENTRY_BYTES:
        return None
    return data.decode('utf-8', 'replace')


def _scan_applications(root, depth=0, prefix='', budget=None):
    """Yield (desktop id, file path); subdirectories become id prefixes."""
    budget = [MAX_ENTRIES_PER_ROOT] if budget is None else budget
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError:
        return
    for entry in entries:
        if budget[0] <= 0:
            return
        budget[0] -= 1
        try:
            if entry.name.endswith('.desktop') and entry.is_file():
                yield prefix + entry.name, entry.path
            elif depth < MAX_DEPTH and entry.is_dir(follow_symlinks=False):
                yield from _scan_applications(entry.path, depth + 1, prefix + entry.name + '-', budget)
        except OSError:
            continue


def installed_apps(env):
    """desktop id -> app row; a user entry masks a system entry of the same id."""
    apps, seen = {}, set()
    for root in data_roots(env):
        for desktop_id, path in _scan_applications(root / 'applications'):
            if desktop_id in seen:
                continue
            seen.add(desktop_id)
            text = _read_small(path)
            if text is None:
                continue
            row = desktop_app(desktop_id, parse_desktop_entry(text), env)
            if row is not None:
                apps[desktop_id] = row
    return apps


def _stamp(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)


_CACHE_LOCK = Lock()
_CACHE = {}


def _catalog(env):
    """Cache the scanned catalog until an applications dir or list file changes."""
    keys = ('HOME', 'XDG_DATA_HOME', 'XDG_DATA_DIRS', 'XDG_CONFIG_HOME', 'XDG_CONFIG_DIRS',
            'XDG_CURRENT_DESKTOP', 'LC_ALL', 'LC_MESSAGES', 'LANG')
    lists = mimeapps_files(env)
    stamp = (tuple(env.get(key, '') for key in keys),
             tuple(_stamp(root / 'applications') for root in data_roots(env)),
             tuple(_stamp(path) for path in lists))
    with _CACHE_LOCK:
        cached = _CACHE.get('catalog')
        if cached is not None and cached[0] == stamp:
            return cached[1]
    apps = installed_apps(env)
    parsed = []
    for path in lists:
        text = _read_small(path) if _stamp(path) is not None else None
        if text is not None:
            parsed.append(parse_mimeapps(text))
    value = (apps, tuple(parsed))
    with _CACHE_LOCK:
        _CACHE['catalog'] = (stamp, value)
    return value


def rank_candidates(mime, apps, mimeapps, *, limit=MAX_ROWS):
    """Pure ranking: the mimeapps.list default first, then added, then declared.

    Each type of the family is resolved as default-apps resolves one type,
    the exact type before its parents. Rows other than the default must be
    shown in menus (no NoDisplay, OnlyShowIn or NotShowIn exclusion).
    """
    default, associated = None, []
    for kind in mime_family(mime):
        removed = set()
        for lists in mimeapps:
            # Removals apply to their own list and less important ones.
            removed.update(lists['removed'].get(kind, ()))
            for desktop_id in lists['added'].get(kind, ()):
                if desktop_id not in removed and desktop_id in apps:
                    associated.append(desktop_id)
        associated.extend(sorted(
            (app['id'] for app in apps.values()
             if kind in app['mimeTypes'] and app['id'] not in removed),
            key=lambda desktop_id: (apps[desktop_id]['name'].casefold(), desktop_id)))
        if default is None:
            default = next((desktop_id for lists in mimeapps
                            for desktop_id in lists['default'].get(kind, ()) if desktop_id in apps), None)
    order = ([default] if default else []) + [item for item in associated if apps[item]['shown']]
    rows = []
    for desktop_id in dict.fromkeys(order):
        app = apps[desktop_id]
        rows.append({'id': desktop_id, 'name': app['name'], 'icon': app['icon'],
                     'default': desktop_id == default})
        if len(rows) >= limit:
            break
    return rows


def open_with_candidates(path, *, env=None, mime=None, limit=MAX_ROWS):
    """{'mime', 'apps': [{'id', 'name', 'icon', 'default'}]}; never raises for I/O."""
    env = os.environ if env is None else env
    mime = mime or guess_mime(path)
    if mime == OCTET:
        return {'mime': mime, 'apps': []}
    try:
        apps, mimeapps = _catalog(env)
    except (OSError, ValueError, RecursionError):
        return {'mime': mime, 'apps': []}
    return {'mime': mime, 'apps': rank_candidates(mime, apps, mimeapps, limit=limit)}
