# SPDX-License-Identifier: MIT
"""Optional XDG FileChooser for explicit, local image selection.

No service activation during discovery; never retry a submitted request.
The connection and Request handle belong to this invocation only.
"""
from itertools import product
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit

PORTAL = 'org.freedesktop.portal.Desktop'
DESKTOP = '/org/freedesktop/portal/desktop'
CHOOSER = 'org.freedesktop.portal.FileChooser'
SCREENSHOT = 'org.freedesktop.portal.Screenshot'
REQUEST = 'org.freedesktop.portal.Request'
BUS = 'org.freedesktop.DBus'
BUS_PATH = '/org/freedesktop/DBus'
TITLES = {'palette': '사진에서 색 추천', 'wallpaper': '바탕화면 사진'}
EXTENSIONS = ('png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif')
REQUEST_TIMEOUT = 90.0


class PortalUnavailable(Exception):
    """Discovery failed before any file selection request was submitted."""


class PortalCancelled(ValueError):
    pass


def patterns(kind):
    extensions = EXTENSIONS + (('svg',) if kind == 'wallpaper' else ())
    # Literal variants work with both portal and Zenity glob implementations.
    return ['*.' + ''.join(case) for ext in extensions
            for case in product(*[(char, char.upper()) for char in ext])]


def local_selection(value):
    if not isinstance(value, str) or not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Invalid local path')
    path = Path(value)
    if not path.is_absolute():
        raise ValueError('Absolute local path required')
    return path


def response_pair(response):
    if (not isinstance(response, (tuple, list)) or len(response) != 2
            or type(response[0]) is not int or response[0] not in (0, 1, 2)
            or not isinstance(response[1], dict)):
        raise ValueError('Invalid portal response')
    return response[0], response[1]


def single_value(reply):
    if not isinstance(reply, (tuple, list)) or len(reply) != 1:
        raise ValueError('Invalid portal reply')
    return reply[0]


def selected_uri(response):
    code, results = response_pair(response)
    if code != 0:
        raise ValueError('Selection cancelled or denied')
    uris = results.get('uris')
    if not isinstance(uris, (list, tuple)) or len(uris) != 1 or not isinstance(uris[0], str):
        raise ValueError('Expected a single file URI')
    uri = uris[0]
    # urlsplit strips leading spaces and loses empty query/fragment markers.
    if (uri[:5].lower() != 'file:' or '?' in uri or '#' in uri
            or any(ord(c) < 32 or ord(c) == 127 for c in uri)):
        raise ValueError('Invalid file URI')
    parsed = urlsplit(uri)
    if parsed.scheme != 'file' or parsed.netloc not in ('', 'localhost') or parsed.query or parsed.fragment:
        raise ValueError('Only local files are supported')
    if re.search(r'%(?![0-9a-fA-F]{2})', parsed.path):
        raise ValueError('Invalid file URI escape')
    return local_selection(unquote(parsed.path, errors='strict'))


def dbus_call(connection, Gio, GLib):
    def call(name, path, interface, method, signature, args, reply, timeout=2000):
        return connection.call_sync(name, path, interface, method,
                                    GLib.Variant(signature, args) if signature else None,
                                    GLib.VariantType(reply), Gio.DBusCallFlags.NO_AUTO_START,
                                    timeout, None).unpack()
    return call


def probe_interface(connection, Gio, GLib, interface, minimum):
    call = dbus_call(connection, Gio, GLib)

    # Pin the running owner, not the well-known name that may be reassigned.
    # Probe the interface before asking the user to select a file.
    try:
        owner = single_value(call(BUS, BUS_PATH, BUS, 'GetNameOwner', '(s)', (PORTAL,), '(s)'))
        sender = connection.get_unique_name()
        if (not isinstance(owner, str) or not re.fullmatch(r':[0-9]+\.[0-9]+', owner)
                or not isinstance(sender, str) or not re.fullmatch(r':[0-9]+\.[0-9]+', sender)):
            raise PortalUnavailable()
        version = single_value(call(owner, DESKTOP, 'org.freedesktop.DBus.Properties', 'Get',
                                    '(ss)', (interface, 'version'), '(v)'))
    except (GLib.Error, TypeError, ValueError, NotImplementedError) as error:
        raise PortalUnavailable() from error
    if type(version) is not int or version < minimum:
        raise PortalUnavailable()
    return owner, sender


def request_portal(connection, Gio, GLib, interface, minimum, method, signature,
                   prefix, options, parse, cancelled=None, *, pinned=None):
    call = dbus_call(connection, Gio, GLib)
    owner, sender = probe_interface(connection, Gio, GLib, interface, minimum)
    # Multi-request sessions may only continue with their original portal and
    # caller. Existing single-request consumers do not need to supply a pin.
    if pinned is not None and (owner, sender) != pinned:
        raise ValueError('Portal service changed')
    if cancelled is not None and cancelled():
        raise PortalCancelled()
    token = 'mm_' + secrets.token_hex(16)
    path = DESKTOP + '/request/' + sender[1:].replace('.', '_') + '/' + token
    loop = GLib.MainLoop()
    responses = []
    deadline = None
    timer = None
    submitted = False
    owner_subscription = None
    owner_lost = False
    malformed = False

    def owner_changed(_connection, name, object_path, interface, member, parameters, _data):
        nonlocal owner_lost
        if (name, object_path, interface, member) != (BUS, BUS_PATH, BUS, 'NameOwnerChanged'):
            return
        try:
            values = parameters.unpack()
            if (not isinstance(values, (tuple, list)) or len(values) != 3
                    or not all(isinstance(value, str) for value in values)):
                raise ValueError('Invalid owner change')
            service, old, new = values
        except (GLib.Error, TypeError, ValueError, NotImplementedError):
            # Exceptions escaping a GLib callback may not stop the main loop.
            owner_lost = True
            loop.quit()
            return
        if service == PORTAL and old == owner and new != owner:
            owner_lost = True
            loop.quit()

    def received(_connection, name, object_path, interface, member, parameters, _data):
        nonlocal malformed
        if (not owner_lost and not malformed and name == owner and object_path == path
                and interface == REQUEST and member == 'Response' and not responses):
            try:
                responses.append(response_pair(parameters.unpack()))
            except (GLib.Error, TypeError, ValueError, NotImplementedError):
                # Reject an invalid terminal signal immediately. Do not allow
                # a later response to turn this request into a success.
                malformed = True
            loop.quit()

    def poll():
        # GLib's relative timers exclude suspend. Recheck a boottime
        # deadline even when no response is delivered after resume.
        try:
            elapsed = time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline
        except OSError:
            elapsed = True
        if elapsed or (cancelled is not None and cancelled()):
            loop.quit()
        # Keep the source registered until finally removes it.
        return True

    subscription = connection.signal_subscribe(owner, REQUEST, 'Response', path, None,
                                               Gio.DBusSignalFlags.NONE, received, None)
    try:
        # Watch the well-known name before submitting. Recheck it after
        # subscription so a replacement during discovery cannot go unnoticed.
        owner_subscription = connection.signal_subscribe(
            BUS, BUS, 'NameOwnerChanged', BUS_PATH, PORTAL,
            Gio.DBusSignalFlags.NONE, owner_changed, None)
        current = single_value(call(BUS, BUS_PATH, BUS, 'GetNameOwner', '(s)', (PORTAL,), '(s)'))
        if current != owner or owner_lost:
            raise ValueError('Portal service changed')
        if cancelled is not None and cancelled():
            raise PortalCancelled()
        options = {**options, 'handle_token': GLib.Variant('s', token)}
        deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + REQUEST_TIMEOUT
        submitted = True
        handle = single_value(call(owner, DESKTOP, interface, method, signature,
                                   (*prefix, options), '(o)', timeout=2000 if cancelled is not None else 4000))
        if cancelled is not None and cancelled():
            raise PortalCancelled()
        if handle != path:
            raise ValueError('Unexpected portal request handle')
        if (not responses and not owner_lost and not malformed
                and time.clock_gettime(time.CLOCK_BOOTTIME) < deadline):
            timer = GLib.timeout_add(100 if cancelled is not None else 1000, poll)
            loop.run()
        if cancelled is not None and cancelled():
            raise PortalCancelled()
        if owner_lost:
            raise ValueError('Portal service changed')
        if malformed:
            raise ValueError('Invalid portal response')
        if not responses or time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
            raise ValueError('Portal selection timed out')
        # A response and a name change can be queued together. Do not return
        # a selection from an owner that has already been replaced.
        current = single_value(call(BUS, BUS_PATH, BUS, 'GetNameOwner', '(s)', (PORTAL,), '(s)'))
        if current != owner or owner_lost:
            raise ValueError('Portal service changed')
        if cancelled is not None and cancelled():
            raise PortalCancelled()
        if time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
            raise ValueError('Portal selection timed out')
        return parse(responses[0])
    except (GLib.Error, TypeError, NotImplementedError) as error:
        # A request may already be displayed even if OpenFile raised.
        raise ValueError('Portal selection failed') from error
    finally:
        if timer is not None:
            GLib.source_remove(timer)
        if owner_subscription is not None:
            connection.signal_unsubscribe(owner_subscription)
        connection.signal_unsubscribe(subscription)
        if submitted and not responses:
            try:
                call(owner, path, REQUEST, 'Close', None, None, '()', timeout=1000)
            except (GLib.Error, TypeError, ValueError, NotImplementedError):
                pass


def request_file(connection, Gio, GLib, kind):
    options = {
        'multiple': GLib.Variant('b', False),
        'modal': GLib.Variant('b', False),
        'filters': GLib.Variant('a(sa(us))', [('Images', [(0, p) for p in patterns(kind)])]),
    }
    return request_portal(connection, Gio, GLib, CHOOSER, 1, 'OpenFile', '(ssa{sv})',
                          ('', TITLES[kind]), options, selected_uri)


def screenshot_uri(response):
    code, results = response_pair(response)
    if code == 1:
        raise PortalCancelled()
    if code != 0:
        raise ValueError('Screenshot denied or failed')
    return selected_uri((0, {'uris': [results.get('uri')]}))


def request_screenshot(connection, Gio, GLib, cancelled):
    return request_portal(connection, Gio, GLib, SCREENSHOT, 2, 'Screenshot', '(sa{sv})',
                          ('',), {'interactive': GLib.Variant('b', True)}, screenshot_uri, cancelled)


def with_portal(operation):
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
        return operation(connection, Gio, GLib)
    finally:
        try:
            connection.close_sync(None)
        except GLib.Error:
            pass


def portal_select(kind):
    return with_portal(lambda connection, Gio, GLib: request_file(connection, Gio, GLib, kind))


def portal_screenshot(cancelled):
    return with_portal(lambda connection, Gio, GLib: request_screenshot(connection, Gio, GLib, cancelled))


def screenshot_available():
    try:
        with_portal(lambda connection, Gio, GLib: probe_interface(connection, Gio, GLib, SCREENSHOT, 2))
        return True
    except PortalUnavailable:
        return False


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
