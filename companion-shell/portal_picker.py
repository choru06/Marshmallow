# SPDX-License-Identifier: MIT
"""Optional XDG FileChooser for explicit, local image selection.

No service activation during discovery; never retry a submitted request.
The connection and Request handle belong to this invocation only.
"""
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from urllib.parse import unquote, urlsplit

PORTAL = 'org.freedesktop.portal.Desktop'
DESKTOP = '/org/freedesktop/portal/desktop'
CHOOSER = 'org.freedesktop.portal.FileChooser'
REQUEST = 'org.freedesktop.portal.Request'
BUS = 'org.freedesktop.DBus'
BUS_PATH = '/org/freedesktop/DBus'
TITLES = {'palette': '사진에서 색 추천', 'wallpaper': '바탕화면 사진'}
EXTENSIONS = ('png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif')


class PortalUnavailable(Exception):
    """Discovery failed before any file selection request was submitted."""


def patterns(kind):
    extensions = EXTENSIONS + (('svg',) if kind == 'wallpaper' else ())
    return ['*.' + extension for ext in extensions for extension in (ext, ext.upper())]


def local_selection(value):
    if not isinstance(value, str) or not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Invalid local path')
    path = Path(value)
    if not path.is_absolute():
        raise ValueError('Absolute local path required')
    return path


def selected_uri(response):
    code, results = response
    if type(code) is not int or code != 0 or not isinstance(results, dict):
        raise ValueError('Selection cancelled or denied')
    uris = results.get('uris')
    if not isinstance(uris, (list, tuple)) or len(uris) != 1 or not isinstance(uris[0], str):
        raise ValueError('Expected a single file URI')
    uri = uris[0]
    if any(ord(c) < 32 or ord(c) == 127 for c in uri):
        raise ValueError('Invalid file URI')
    parsed = urlsplit(uri)
    if parsed.scheme != 'file' or parsed.netloc not in ('', 'localhost') or parsed.query or parsed.fragment:
        raise ValueError('Only local files are supported')
    return local_selection(unquote(parsed.path, errors='strict'))


def request_file(connection, Gio, GLib, kind):
    def call(name, path, interface, method, signature, args, reply, timeout=2000):
        return connection.call_sync(name, path, interface, method,
                                    GLib.Variant(signature, args) if signature else None,
                                    GLib.VariantType(reply), Gio.DBusCallFlags.NO_AUTO_START,
                                    timeout, None).unpack()

    # Pin the running owner, not the well-known name that may be reassigned.
    # Probe the interface before asking the user to select a file.
    try:
        owner, = call(BUS, BUS_PATH, BUS, 'GetNameOwner', '(s)', (PORTAL,), '(s)')
        version, = call(owner, DESKTOP, 'org.freedesktop.DBus.Properties', 'Get',
                        '(ss)', (CHOOSER, 'version'), '(v)')
    except GLib.Error as error:
        raise PortalUnavailable() from error
    sender = connection.get_unique_name()
    if (not isinstance(owner, str) or not re.fullmatch(r':[0-9]+\.[0-9]+', owner)
            or type(version) is not int or version < 1
            or not isinstance(sender, str) or not re.fullmatch(r':[0-9]+\.[0-9]+', sender)):
        raise PortalUnavailable()
    token = 'mm_' + secrets.token_hex(16)
    path = DESKTOP + '/request/' + sender[1:].replace('.', '_') + '/' + token
    loop = GLib.MainLoop()
    responses = []
    expired = False
    timer = None
    submitted = False

    def received(_connection, name, object_path, interface, member, parameters, _data):
        if name == owner and object_path == path and interface == REQUEST and member == 'Response' and not responses:
            responses.append(parameters.unpack())
            loop.quit()

    def timeout():
        nonlocal expired
        expired = True
        loop.quit()
        return False

    subscription = connection.signal_subscribe(owner, REQUEST, 'Response', path, None,
                                               Gio.DBusSignalFlags.NONE, received, None)
    try:
        options = {
            'handle_token': GLib.Variant('s', token),
            'multiple': GLib.Variant('b', False),
            'modal': GLib.Variant('b', False),
            'filters': GLib.Variant('a(sa(us))', [('Images', [(0, p) for p in patterns(kind)])]),
        }
        submitted = True
        handle, = call(owner, DESKTOP, CHOOSER, 'OpenFile', '(ssa{sv})',
                       ('', TITLES[kind], options), '(o)', timeout=4000)
        if handle != path:
            raise ValueError('Unexpected portal request handle')
        if not responses:
            timer = GLib.timeout_add(90000, timeout)
            loop.run()
        if expired or not responses:
            raise ValueError('Portal selection timed out')
        return selected_uri(responses[0])
    except GLib.Error as error:
        # A request may already be displayed even if OpenFile raised.
        raise ValueError('Portal selection failed') from error
    finally:
        if timer is not None and not expired:
            GLib.source_remove(timer)
        connection.signal_unsubscribe(subscription)
        if submitted and not responses:
            try:
                call(owner, path, REQUEST, 'Close', None, None, '()', timeout=1000)
            except GLib.Error:
                pass


def portal_select(kind):
    address = os.environ.get('DBUS_SESSION_BUS_ADDRESS')
    if not address:
        raise PortalUnavailable()
    try:
        from gi.repository import Gio, GLib
    except (ImportError, ValueError) as error:
        raise PortalUnavailable() from error
    try:
        connection = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
    except GLib.Error as error:
        raise PortalUnavailable() from error
    try:
        return request_file(connection, Gio, GLib, kind)
    finally:
        try:
            connection.close_sync(None)
        except GLib.Error:
            pass


def pick_image(kind):
    if kind not in TITLES:
        raise ValueError('Unknown image picker')
    try:
        return portal_select(kind)
    except PortalUnavailable:
        # No user interaction was requested from the portal. Zenity is an
        # optional fallback, never a second dialog after refusal or timeout.
        result = subprocess.run(['zenity', '--file-selection', '--title=' + TITLES[kind],
                                 '--filename=' + str(Path.home()) + '/',
                                 '--file-filter=Images | ' + ' '.join(patterns(kind))],
                                check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, encoding='utf-8', errors='strict', timeout=100,
                                env={**os.environ, 'LC_ALL': 'C'})
        return local_selection(result.stdout.removesuffix('\n'))


if __name__ == '__main__':
    try:
        if sys.argv[1:] != ['wallpaper']:
            raise ValueError('Unknown picker request')
        print(pick_image('wallpaper'), flush=True)
    except FileNotFoundError:
        sys.exit(127)
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit(1)
