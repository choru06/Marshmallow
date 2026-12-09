"""Opt-in Intel device telemetry via read-only DRM queries and perf counters."""
import ctypes
import fcntl
import os
import platform
import re
import stat
import struct
import time
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from .process_gpu import pci_key

MAX_BLOB = 8192
MAX_ENGINES = 32
MAX_BYTES = 2**53-1
SYSCALLS = {'x86_64':298, 'aarch64':241}
CLASSES = ('rcs','bcs','vcs','vecs','ccs')


def _abi_supported():
    return platform.system() == 'Linux' and platform.machine() in SYSCALLS and struct.calcsize('P') == 8


def _text(path):
    try:
        with path.open('rb') as stream:
            data = stream.read(129)
        return data.decode('ascii').strip() if len(data)<=128 else ''
    except (OSError, UnicodeError):
        return ''


def _entries(blob, header, stride, limit):
    if not header <= len(blob) <= MAX_BLOB:
        return None
    count, = struct.unpack_from('=I',blob)
    if count > limit or len(blob)!=header+count*stride or any(blob[4:header]):
        return None
    return [blob[header+i*stride:header+(i+1)*stride] for i in range(count)]


def parse_regions(blob, driver):
    if driver not in ('i915','xe'):
        return None,None
    rows = _entries(blob,16 if driver=='i915' else 8,88,32)
    if rows is None:
        return None,None
    seen=set(); total=used=0; known=True
    for row in rows:
        kind,instance,_,size,value=struct.unpack_from('=HHIQQ',row)
        if kind not in (0,1) or (kind,instance) in seen:
            return None,None
        seen.add((kind,instance))
        if kind==0:
            continue
        if not 0<size<=MAX_BYTES or not 0<=value<=size:
            return None,None
        total+=size
        # i915 hides free bytes as total; Xe hides used bytes as zero.
        # Even an actual zero is ambiguous without a proven capability.
        amount=size-value if driver=='i915' else value
        known=known and amount>0
        used+=amount
    return (used if known else None,total) if 0<total<=MAX_BYTES else (None,None)


def parse_xe_engines(blob):
    rows=_entries(blob,8,32,MAX_ENGINES)
    if rows is None:
        return []
    seen=set()
    for row in rows:
        kind,instance,gt,pad=struct.unpack_from('=HHHH',row)
        if pad or kind>=len(CLASSES) or instance>255 or gt>15 or (kind,instance,gt) in seen:
            return []
        seen.add((kind,instance,gt))
    return sorted(seen)


def _drm_query(fd,driver,kind):
    # UAPI: DRM_IOCTL_I915_QUERY / DRM_IOCTL_XE_DEVICE_QUERY, fixed layouts.
    if driver=='i915':
        item=ctypes.create_string_buffer(struct.pack('=QiIQ',4,0,0,0))
        arg=bytearray(struct.pack('=IIQ',1,0,ctypes.addressof(item)))
        fcntl.ioctl(fd,0xc0106479,arg)
        length=struct.unpack_from('=i',item.raw,8)[0]
        if not 0<length<=MAX_BLOB:
            return b''
        buf=ctypes.create_string_buffer(length)
        struct.pack_into('=iIQ',item,8,length,0,ctypes.addressof(buf))
        fcntl.ioctl(fd,0xc0106479,arg)
        return buf.raw if struct.unpack_from('=i',item.raw,8)[0]==length else b''
    arg=bytearray(struct.pack('=QIIQQQ',0,kind,0,0,0,0))
    fcntl.ioctl(fd,0xc0286440,arg)
    length=struct.unpack_from('=I',arg,12)[0]
    if not 0<length<=MAX_BLOB:
        return b''
    buf=ctypes.create_string_buffer(length)
    struct.pack_into('=Q',arg,16,ctypes.addressof(buf))
    fcntl.ioctl(fd,0xc0286440,arg)
    return buf.raw if struct.unpack_from('=I',arg,12)[0]==length else b''


def pmu_specs(pmu,driver,engines):
    if driver=='i915':
        result=[]
        try:
            with os.scandir(pmu/'events') as entries:
                for i,entry in enumerate(entries):
                    if i>=512:
                        return []
                    match=re.fullmatch(r'((?:rcs|bcs|vcs|vecs|ccs)[0-9]{1,3})-busy',entry.name)
                    if not match:
                        continue
                    value=re.fullmatch(r'config=0x([0-9a-fA-F]{1,16})',_text(pmu/'events'/entry.name))
                    if value and _text(pmu/'events'/(entry.name+'.unit'))=='ns':
                        result.append((match[1],int(value[1],16),None))
        except OSError:
            return []
        return sorted(result) if len(result)<=MAX_ENGINES and len({r[1] for r in result})==len(result) else []
    formats={'event':'config:0-11','gt':'config:60-63','engine_class':'config:20-27','engine_instance':'config:12-19'}
    if any(_text(pmu/'format'/k)!=v for k,v in formats.items()):
        return []
    active=re.fullmatch(r'event=0x0*2',_text(pmu/'events/engine-active-ticks'))
    total=re.fullmatch(r'event=0x0*3',_text(pmu/'events/engine-total-ticks'))
    if not active or not total:
        return []
    result=[]
    for kind,instance,gt in engines:
        mask=(gt<<60)|(kind<<20)|(instance<<12)
        result.append((f'gt{gt}/{CLASSES[kind]}{instance}',mask|2,mask|3))
    return result


@lru_cache(maxsize=1)
def _perf_syscall():
    # Keep the library/function alive; use_errno remains thread-local.
    libc=ctypes.CDLL(None,use_errno=True)
    syscall=libc.syscall
    syscall.restype=ctypes.c_long
    return syscall


def _open_event(event_type,config,cpu,group=-1,paired=False):
    # perf_event_attr VER0, counting only; no sampling or mmap.
    attr=ctypes.create_string_buffer(64)
    struct.pack_into('=IIQQQQQ',attr,0,event_type,64,config,0,0,3|(8 if paired else 0),0)
    fd=_perf_syscall()(ctypes.c_long(SYSCALLS[platform.machine()]),ctypes.byref(attr),
                    ctypes.c_int(-1),ctypes.c_int(cpu),ctypes.c_int(group),ctypes.c_ulong(8))
    if fd<0:
        raise OSError(ctypes.get_errno(),'perf event unavailable')
    return fd


def _counter(fd,paired):
    size=40 if paired else 24
    data=os.read(fd,size)
    if len(data)!=size:
        return None
    fields=struct.unpack('=5Q' if paired else '=3Q',data)
    if paired:
        count,enabled,running,active,total=fields
        return (active,enabled,running,total) if count==2 else None
    return fields


def engine_percent(before,after,paired):
    if before is None or after is None:
        return None
    delta=[b-a for a,b in zip(before,after)]
    if min(delta)<0 or delta[1]<=0 or delta[1]!=delta[2]:
        return None  # reject multiplexing or counter reset, do not extrapolate
    denom=delta[3] if paired else delta[2]
    return round(100*delta[0]/denom,1) if denom>0 and delta[0]<=denom else None


def _observation_clock():
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return float('nan')


def _sample_engines(pmu,driver,engines):
    # sysfs event-source names are symlinks. Pin the directory they refer
    # to so discovery cannot mix attributes of two successive devices.
    try:
        pinned = os.open(pmu, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return []
    try:
        samples = _sample_pinned_engines(Path(f'/proc/self/fd/{pinned}'), driver, engines)
        try:
            current = os.path.samestat(os.fstat(pinned), pmu.stat())
        except OSError:
            current = False
        if not current:
            return [dict(sample, percent=None) for sample in samples]
        return samples
    finally:
        os.close(pinned)


def _sample_pinned_engines(pmu,driver,engines):
    typ=_text(pmu/'type'); mask=_text(pmu/'cpumask')
    if not re.fullmatch(r'[0-9]{1,9}',typ) or not re.fullmatch(r'[0-9]{1,6}(?:-[0-9]{1,6})?(?:,[0-9]{1,6}(?:-[0-9]{1,6})?)*',mask):
        return []
    cpu=int(re.split('[-,]',mask)[0]); specs=pmu_specs(pmu,driver,engines)
    samples = {name: None for name, _, _ in specs}
    with ExitStack() as stack:
        opened=[]
        for name,active,total in specs:
            paired=total is not None
            try:
                # A paired event is usable only when both descriptors open.
                # Roll back an incomplete group before trying another engine.
                with ExitStack() as group:
                    leader=_open_event(int(typ),active,cpu,paired=paired)
                    group.callback(os.close,leader)
                    if paired:
                        follower=_open_event(int(typ),total,cpu,group=leader,paired=True)
                        group.callback(os.close,follower)
                    stack.enter_context(group.pop_all())
                opened.append((name,leader,paired))
            except OSError:
                continue
        if not opened:
            return [{'name':name,'percent':None} for name in samples]
        def read(fd,paired):
            try:
                return _counter(fd,paired)
            except OSError:
                return None
        start = _observation_clock()
        before=[read(fd,paired) for _,fd,paired in opened]
        wait_start = _observation_clock()
        if 0 <= wait_start - start < 5:
            time.sleep(0.35)
            wait_end = _observation_clock()
            if 0.1 <= wait_end - wait_start and wait_end - start <= 5:
                after = [read(fd,paired) for _,fd,paired in opened]
                end = _observation_clock()
                # Include both counter sweeps, and suspended time, in the
                # observation interval. Never publish a partly stale sweep.
                if 0 <= end - wait_end and end - start <= 5:
                    for a,b,(name,_,paired) in zip(before,after,opened):
                        samples[name] = engine_percent(a,b,paired)
        # A known engine without a valid observation is unknown, not absent.
        return [{'name':name,'percent':value} for name,value in samples.items()]


def query_intel(root,card,driver,*,dev_root=Path('/dev/dri'),pmu_root=Path('/sys/bus/event_source/devices')):
    empty={'engines':[],'vramUsedBytes':None,'vramTotalBytes':None}
    if not _abi_supported() or driver not in ('i915','xe') or not re.fullmatch(r'card[0-9]{1,6}',card):
        return empty
    pinned = None
    try:
        device=(root/card/'device').resolve(strict=True)
        pinned = os.open(device, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        observed = os.fstat(pinned)
        pci=pci_key(device.name)
        if pci is None or _text(device/'vendor').lower()!='0x8086' or (device/'driver').resolve(strict=True).name!=driver:
            return empty
        # Match the actual character device against the sysfs node; no symlink opens.
        names=[]
        with os.scandir(device/'drm') as entries:
            for i,entry in enumerate(entries):
                if i>=128:
                    return empty
                if re.fullmatch(r'renderD[0-9]{1,6}',entry.name):
                    names.append(entry.name)
        for node in sorted(names)+[card]:
            dev=_text(device/'drm'/node/'dev')
            if not re.fullmatch(r'226:[0-9]{1,6}',dev):
                continue
            try:
                fd=os.open(dev_root/node,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
            except OSError:
                continue
            try:
                info=os.fstat(fd)
                if not stat.S_ISCHR(info.st_mode) or f'{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}'!=dev:
                    continue
                try:
                    used,total=parse_regions(_drm_query(fd,driver,1),driver)
                except OSError:
                    used=total=None
                try:
                    engines=parse_xe_engines(_drm_query(fd,driver,0)) if driver=='xe' else []
                except OSError:
                    engines=[]
                break
            finally:
                os.close(fd)
        else:
            used=total=None; engines=[]
        name=driver+'_'+pci.replace(':','_')
        pmu=pmu_root/name
        if driver=='i915' and pci=='0000:00:02.0' and not pmu.exists():
            pmu=pmu_root/'i915'
        samples=_sample_engines(pmu,driver,engines)
        if ((root/card/'device').resolve(strict=True)!=device
                or not os.path.samestat(observed, device.stat())
                or (device/'driver').resolve(strict=True).name!=driver):
            return empty
        return {'engines':samples,'vramUsedBytes':used,'vramTotalBytes':total}
    except (OSError,ValueError,OverflowError,RuntimeError):
        return empty
    finally:
        if pinned is not None:
            os.close(pinned)
