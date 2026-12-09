# SPDX-License-Identifier: MIT
"""Bounded direct import metadata; never load or run an inspected program."""
import re
import struct

MAX_PE_SECTIONS = 96
MAX_PROGRAM_HEADERS = 256
MAX_IMPORTS = 256
MAX_DYNAMIC = 4096
MAX_NAME = 256
NAME = re.compile(rb'[A-Za-z0-9_+@.~-]{1,255}')
LOADER = re.compile(rb'/[A-Za-z0-9_+@./~-]{1,254}')


def read_at(stream, size, offset, length):
    if offset < 0 or length < 0 or offset + length > size:
        raise ValueError('outside file')
    stream.seek(offset)
    raw = stream.read(length)
    if len(raw) != length:
        raise ValueError('short read')
    return raw


def mapped_range(mappings, address, length):
    # Only unambiguous file-backed sections/segments, not zero-filled memory.
    matches = [(offset + address - start, span - (address - start))
               for start, offset, span in mappings
               if start <= address < start + span and length <= start + span - address]
    if len(matches) != 1:
        raise ValueError('unmapped or ambiguous address')
    return matches[0]


def library_name(stream, size, offset, remaining):
    raw = read_at(stream, size, offset, min(MAX_NAME, remaining))
    name, sep, _ = raw.partition(b'\0')
    if not sep or not NAME.fullmatch(name):
        raise ValueError('unsupported library name')
    return name.decode('ascii')


def pe_details(stream, size, offset):
    result = {'kind': 'pe', 'status': 'unavailable', 'libraries': [], 'managed_hint': None}
    try:
        coff = read_at(stream, size, offset, 24)
        if coff[:4] != b'PE\0\0':
            return result
        sections = struct.unpack_from('<H', coff, 6)[0]
        optional_size = struct.unpack_from('<H', coff, 20)[0]
        if not 1 <= sections <= MAX_PE_SECTIONS or not 2 <= optional_size <= 4096:
            return result
        opt = read_at(stream, size, offset + 24, optional_size)
        magic = struct.unpack_from('<H', opt)[0]
        base = {0x10b: 96, 0x20b: 112}.get(magic)
        if base is None or len(opt) < base:
            return result
        count = struct.unpack_from('<I', opt, base - 4)[0]
        if count > (len(opt) - base) // 8:
            return result
        table = read_at(stream, size, offset + 24 + optional_size, 40 * sections)
        mappings = []
        for i in range(sections):
            _, address, span, start = struct.unpack_from('<IIII', table, 40 * i + 8)
            if span:
                if start + span > size or address + span > 2**32:
                    return result
                mappings.append((address, start, span))

        def directory(index):
            return struct.unpack_from('<II', opt, base + index * 8) if index < count else (0, 0)

        clr, clr_size = directory(14)
        managed = False
        if clr or clr_size:
            if not clr or clr_size < 72:
                return result
            location, _ = mapped_range(mappings, clr, 72)
            managed = struct.unpack('<I', read_at(stream, size, location, 4))[0] >= 72
            if not managed:
                return result
        address, length = directory(1)
        names = set()
        if address or length:
            if not address or length < 20 or length > 20 * (MAX_IMPORTS + 1):
                return result
            location, _ = mapped_range(mappings, address, length)
            imports = read_at(stream, size, location, length)
            for pos in range(0, length - 19, 20):
                descriptor = imports[pos:pos + 20]
                if not any(descriptor):
                    break
                name_address = struct.unpack_from('<I', descriptor, 12)[0]
                name_offset, remaining = mapped_range(mappings, name_address, 1)
                names.add(library_name(stream, size, name_offset, remaining).lower())
            else:
                return result
        return dict(result, status='parsed', libraries=sorted(names), managed_hint=managed)
    except (ValueError, struct.error, OSError):
        return result


def elf_details(stream, size, *, search_paths=False):
    result = {'kind': 'elf', 'status': 'unavailable', 'libraries': [], 'interpreter': None}
    try:
        ident = read_at(stream, size, 0, 16)
        if ident[:4] != b'\x7fELF' or ident[4] not in (1, 2) or ident[5] not in (1, 2) or ident[6] != 1:
            return result
        wide = ident[4] == 2
        order = '<' if ident[5] == 1 else '>'
        header_fmt = order + ('HHIQQQIHHHHHH' if wide else 'HHIIIIIHHHHHH')
        header = struct.unpack(header_fmt, read_at(stream, size, 16, struct.calcsize(header_fmt)))
        phoff, ehsize, phentsize, phnum = header[4], header[7], header[8], header[9]
        segment_fmt = order + ('IIQQQQQQ' if wide else 'IIIIIIII')
        if (ehsize != 16 + struct.calcsize(header_fmt) or phentsize != struct.calcsize(segment_fmt)
                or not 1 <= phnum <= MAX_PROGRAM_HEADERS or phoff < ehsize):
            return result
        table = read_at(stream, size, phoff, phnum * phentsize)
        mappings, dynamic, interpreter = [], None, None
        for i in range(phnum):
            fields = struct.unpack_from(segment_fmt, table, i * phentsize)
            if wide:
                kind, _, offset, address, _, span, memory, _ = fields
            else:
                kind, offset, address, _, span, memory, _, _ = fields
            if offset + span > size:
                return result
            if kind == 1 and span:
                if span > memory or address + span > 2**(64 if wide else 32):
                    return result
                mappings.append((address, offset, span))
            elif kind == 2:
                if dynamic is not None:
                    return result
                dynamic = (offset, span)
            elif kind == 3:
                if interpreter is not None or not 2 <= span <= MAX_NAME:
                    return result
                value = read_at(stream, size, offset, span)
                if value[-1:] != b'\0' or not LOADER.fullmatch(value[:-1]):
                    return result
                interpreter = value[:-1].decode('ascii')
        names = set()
        paths = {}
        if dynamic is not None:
            fmt = order + ('qQ' if wide else 'iI')
            step = struct.calcsize(fmt)
            offset, length = dynamic
            if not step <= length <= step * MAX_DYNAMIC or length % step:
                return result
            raw = read_at(stream, size, offset, length)
            needed, string_table, string_size = [], None, None
            path_offsets = {}
            for tag, value in struct.iter_unpack(fmt, raw):
                if tag == 0:
                    break
                if tag == 1:
                    needed.append(value)
                    if len(needed) > MAX_IMPORTS:
                        return result
                elif search_paths and tag in (15, 29):
                    if tag in path_offsets:
                        return result
                    path_offsets[tag] = value
                elif tag == 5:
                    if string_table is not None:
                        return result
                    string_table = value
                elif tag == 10:
                    if string_size is not None:
                        return result
                    string_size = value
            else:
                return result
            if needed or path_offsets:
                if string_table is None or not string_size:
                    return result
                location, _ = mapped_range(mappings, string_table, string_size)
                window = None
                # Dense DT_NEEDED strings usually share the same few bytes
                # of the string table. Keep the original small/sparse path;
                # never read an entire potentially huge string table.
                if len(needed) >= 4:
                    first, last = min(needed), max(needed)
                    if last >= string_size:
                        return result
                    span = min(string_size, last + MAX_NAME) - first
                    if span <= MAX_NAME * len(needed):
                        try:
                            window = read_at(stream, size, location + first, span)
                        except (OSError, ValueError):
                            # On a failed bulk read, retry the exact old reads.
                            pass
                if window is None:
                    for index in needed:
                        if index >= string_size:
                            return result
                        names.add(library_name(stream, size, location + index, string_size - index))
                else:
                    # Apply the same MAX_NAME, NUL and NAME grammar directly
                    # to each subrange, without allocating overlapping slices.
                    for index in needed:
                        start = index - first
                        end = window.find(b'\0', start, start + MAX_NAME)
                        if end < 0 or not NAME.fullmatch(window, start, end):
                            return result
                        names.add(window[start:end].decode('ascii'))
                for tag, index in path_offsets.items():
                    if index >= string_size:
                        return result
                    raw = read_at(stream, size, location + index, min(4097, string_size - index))
                    value, sep, _ = raw.partition(b'\0')
                    if not sep or len(value) > 4096:
                        return result
                    decoded = value.decode('utf-8')
                    if decoded and not decoded.isprintable():
                        return result
                    paths['rpath' if tag == 15 else 'runpath'] = decoded
        if search_paths:
            result.update(search_paths=paths, dynamic=dynamic is not None, load_segments=bool(mappings))
        return dict(result, status='parsed', libraries=sorted(names), interpreter=interpreter)
    except (ValueError, struct.error, OSError):
        return result


def dependency_hints(details):
    """Map observed metadata to preparation topics, never installation recipes."""
    hints = []
    def add(key, message):
        hints.append({'id': key, 'message': message})
    names = set(details.get('libraries', []))
    if details.get('kind') == 'pe' and details.get('status') == 'parsed':
        if names & {'d3d8.dll', 'd3d9.dll', 'd3d10.dll', 'd3d10_1.dll', 'd3d10core.dll', 'd3d11.dll', 'dxgi.dll'}:
            add('dxvk', 'Direct3D 8–11/DXGI import: Wine 기본 그래픽 또는 DXVK와 Vulkan 지원을 확인하세요.')
        if names & {'d3d12.dll', 'd3d12core.dll'}:
            add('vkd3d', 'Direct3D 12 import: VKD3D-Proton, DXGI 및 Vulkan 지원을 확인하세요.')
        if names & {'ddraw.dll', 'd3dim.dll', 'd3dimm.dll', 'd3dx9_43.dll', 'xinput1_3.dll', 'xaudio2_7.dll'}:
            add('legacy-directx', '레거시 DirectX 구성 요소 import: 해당 게임의 공식 요구 사항을 확인하세요.')
        if any(re.fullmatch(r'(?:msvcp|msvcr|vcruntime|concrt)[0-9]+(?:_[0-9]+)?\.dll', name) for name in names):
            add('vc-runtime', 'Visual C++ 런타임 import: 앱 요구 버전 및 x86/x64 구성을 확인하세요.')
        if details.get('managed_hint') or 'mscoree.dll' in names:
            add('dotnet', 'CLR/.NET 힌트: .NET Framework 또는 현대 .NET 요구 버전을 확인하세요. Mono 호환은 미검증입니다.')
        if 'vulkan-1.dll' in names:
            add('vulkan', 'Vulkan import: Wine/호스트 Vulkan 드라이버를 확인하세요.')
    elif details.get('kind') == 'elf' and details.get('status') == 'parsed':
        if details.get('interpreter'):
            add('guest-loader', 'ELF 인터프리터가 지정되어 있습니다. 게스트 CPU/ABI에 맞는 로더와 sysroot를 확인하세요.')
        if any(name.startswith('libvulkan.so') for name in names):
            add('vulkan', 'Vulkan 공유 라이브러리 요구: 게스트/호스트 드라이버 구성을 확인하세요.')
        if any(name.startswith(('libGL.so', 'libEGL.so', 'libGLES')) for name in names):
            add('opengl', 'OpenGL/EGL 공유 라이브러리 요구: 그래픽 드라이버 구성을 확인하세요.')
    elif details.get('kind') == 'apk':
        abis = set(details.get('abis') or [])
        native = {'x86_64': {'x86_64', 'x86'}, 'x86': {'x86'},
                  'aarch64': {'arm64-v8a', 'armeabi-v7a', 'armeabi'}}.get(details.get('host'))
        if native and abis and not abis & native:
            add('android-abi', 'APK의 네이티브 ABI와 호스트 CPU 계열이 다릅니다. Android 이미지 및 변환 지원을 확인하세요.')
    return hints
