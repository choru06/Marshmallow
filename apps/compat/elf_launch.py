# SPDX-License-Identifier: MIT
"""Bounded executable ELF and explicit QEMU interpreter-prefix validation."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import platform
import re
import stat
import struct

from .core import CompatError
from .identity import file_stamp, optional_fingerprint

MAX_HEADERS = 256
LOADER = re.compile(rb'/[A-Za-z0-9_./+~-]{1,254}')
NATIVE = {
    'x86_64': (62, 64, 'little'), 'amd64': (62, 64, 'little'),
    'x86': (3, 32, 'little'), 'i386': (3, 32, 'little'), 'i486': (3, 32, 'little'),
    'i586': (3, 32, 'little'), 'i686': (3, 32, 'little'),
    'aarch64': (183, 64, 'little'), 'arm64': (183, 64, 'little'),
    'arm': (40, 32, 'little'), 'armv7l': (40, 32, 'little'), 'armv6l': (40, 32, 'little'),
    'ppc': (20, 32, 'big'), 'ppc64': (21, 64, 'big'), 'ppc64le': (21, 64, 'little'),
    's390x': (22, 64, 'big'), 'm68k': (4, 32, 'big'), 'sparc64': (43, 64, 'big'),
    'riscv32': (243, 32, 'little'), 'riscv64': (243, 64, 'little'),
    'loongarch64': (258, 64, 'little'),
}


@contextmanager
def _open_elf(actual):
    # O_PATH observes the inode without triggering a device/FIFO open.
    pinned = os.open(actual, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        expected = file_stamp(before)
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_stamp(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            # Own the raw descriptor even if constructing the stream fails.
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                yield stream, before
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def executable_elf(path):
    """Recognize an executable-shaped ELF; not a full kernel/ABI check."""
    try:
        actual = Path(path).resolve(strict=True)
        with _open_elf(actual) as (stream, before):
            size = before.st_size
            def read(offset, length):
                if offset < 0 or length < 0 or offset + length > size:
                    raise ValueError('out of bounds')
                stream.seek(offset)
                data = stream.read(length)
                if len(data) != length:
                    raise ValueError('short read')
                return data
            ident = read(0, 16)
            if (ident[:4] != b'\x7fELF' or ident[4] not in (1, 2) or ident[5] not in (1, 2)
                    or ident[6] != 1 or ident[7] not in (0, 3) or ident[8:11] in (b'AI\x01', b'AI\x02')):
                raise ValueError('invalid ident')
            wide, endian = ident[4] == 2, 'little' if ident[5] == 1 else 'big'
            order = '<' if endian == 'little' else '>'
            fmt = order + ('HHIQQQIHHHHHH' if wide else 'HHIIIIIHHHHHH')
            header = struct.unpack(fmt, read(16, struct.calcsize(fmt)))
            kind, machine, version, entry, phoff, _, _, eh, phsize, count = header[:10]
            phfmt = order + ('IIQQQQQQ' if wide else 'IIIIIIII')
            if (kind not in (2, 3) or version != 1 or entry == 0 or machine == 0
                    or eh != 16 + struct.calcsize(fmt) or phsize != struct.calcsize(phfmt)
                    or not 1 <= count <= MAX_HEADERS or phoff < eh):
                raise ValueError('invalid header')
            interpreter, entry_mapped, executable = None, False, False
            for fields in struct.iter_unpack(phfmt, read(phoff, count * phsize)):
                if wide:
                    t, flags, offset, address, _, span, memory, _ = fields
                else:
                    t, offset, address, _, span, memory, flags, _ = fields
                if span and offset + span > size:
                    raise ValueError('invalid segment')
                if t == 1:
                    if span > memory or address + memory > 2**(64 if wide else 32):
                        raise ValueError('invalid load segment')
                    executable |= bool(flags & 1 and span)
                    # PPC64 ELFv1 entry may refer to a function descriptor.
                    entry_mapped |= bool(address <= entry < address + span and (flags & 1 or machine == 21))
                elif t == 3:
                    if interpreter is not None or not 2 <= span <= 256:
                        raise ValueError('invalid interpreter')
                    raw = read(offset, span)
                    if (raw[-1:] != b'\0' or not LOADER.fullmatch(raw[:-1])
                            or any(part in (b'', b'.', b'..') for part in raw[1:-1].split(b'/'))):
                        raise ValueError('invalid interpreter path')
                    interpreter = raw[:-1].decode('ascii')
            if not entry_mapped or not executable:
                raise ValueError('entry not mapped')
            after = os.fstat(stream.fileno())
            expected = (str(actual), *file_stamp(before))
            if file_stamp(after) != expected[1:] or optional_fingerprint(path) != expected:
                raise ValueError('file changed')
            return {'abi': (machine, 64 if wide else 32, endian), 'interpreter': interpreter,
                    'identity': expected}
    except (OSError, ValueError, RuntimeError, struct.error) as exc:
        raise CompatError('실행 가능한 ELF 구조 또는 로더 경로를 확인하지 못했습니다.') from exc


def native_match(details, host=None):
    return details['abi'] == NATIVE.get((host or platform.machine()).lower())


def native_permission(path, identity):
    if identity[4] & 0o6000 or not os.access(path, os.X_OK):
        raise CompatError('실행 권한이 있는 비특권 ELF 파일을 선택해 주세요.')
    try:
        if os.getxattr(path, 'security.capability'):
            raise CompatError('파일 capability가 있는 ELF는 지원하지 않습니다.')
    except OSError as exc:
        if exc.errno not in (errno.ENODATA, errno.ENOTSUP):
            raise CompatError('파일 capability를 확인할 수 없습니다.') from exc
    if optional_fingerprint(path) != identity:
        raise CompatError('ELF 파일이 변경되었습니다.')


def native_identities(path, *, host=None):
    details = executable_elf(path)
    if not native_match(details, host):
        raise CompatError('호스트와 동일한 CPU/class/byte order의 ELF만 직접 실행합니다.')
    native_permission(path, details['identity'])
    identities = [(str(path), False, details['identity'])]
    if details['interpreter']:
        loader = details['interpreter']
        loaded = executable_elf(loader)
        if loaded['abi'] != details['abi'] or loaded['interpreter'] is not None:
            raise CompatError('호스트 ELF 로더가 일치하지 않습니다.')
        native_permission(loader, loaded['identity'])
        identities.append((loader, False, loaded['identity']))
    return tuple(identities)


def sysroot_identities(path, value):
    if not isinstance(value, str) or not os.path.isabs(value) or len(value) > 4096 or '\0' in value:
        raise CompatError('게스트 sysroot의 절대 경로를 지정해 주세요.')
    try:
        root = Path(value).resolve(strict=True)
        info = root.stat()
        if (root == Path('/') or not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
                or info.st_mode & 0o022 or not os.access(root, os.R_OK | os.X_OK)):
            raise ValueError('invalid sysroot')
        root_fp = optional_fingerprint(root, directory=True)
        if root_fp != (str(root), info.st_dev, info.st_ino, info.st_uid, info.st_mode):
            raise ValueError('changed sysroot')
        details = executable_elf(path)
        identities = [(str(path), False, details['identity']), (str(root), True, root_fp)]
        if details['interpreter']:
            loader = root / details['interpreter'].lstrip('/')
            actual = loader.resolve(strict=True)
            if not actual.is_relative_to(root):
                raise ValueError('loader outside sysroot')
            loaded = executable_elf(loader)
            if (loaded['abi'] != details['abi'] or loaded['interpreter'] is not None
                    or not Path(loaded['identity'][0]).is_relative_to(root)):
                raise ValueError('loader ABI mismatch')
            identities.append((str(loader), False, loaded['identity']))
        if any(optional_fingerprint(p, directory=d) != fp for p, d, fp in identities):
            raise ValueError('changed sysroot evidence')
        return str(root), tuple(identities)
    except (OSError, ValueError, RuntimeError) as exc:
        raise CompatError('게스트 sysroot 또는 일치하는 ELF 로더를 확인하지 못했습니다.') from exc


def sysroot_report(target, root):
    """Read-only loader preflight, independent of QEMU command availability."""
    from .core import checked_file
    path = checked_file(target, None)
    resolved, captured = sysroot_identities(path, root)
    return {'target': str(path), 'sysroot': resolved,
            'loader': captured[2][0] if len(captured) == 3 else None,
            'status': 'loader-reviewed' if len(captured) == 3 else 'no-pt-interp',
            'verification': 'loader-metadata-only',
            'warning': 'PT_INTERP와 파일 identity만 확인했습니다. 게스트 라이브러리 및 실제 실행 호환성은 미검증입니다.'}
