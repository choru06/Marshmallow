"""Explicit selected-process DRM client telemetry, never whole-device totals."""
import os
import re
import time
from pathlib import Path
from .process_gpu import pci_key
from .processes import MAX_STAT, parse_stat
from .process_stop import _bounded_read, MAX_STATUS

SCAN_BUDGET_NS = 750_000_000
MAX_FDINFO = 16384
MAX_FDS = 256
MAX_CLIENTS = 32
MAX_FIELDS = 32
MAX_COUNTER = 2**64-1
MAX_BYTES = 2**53-1
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


_MEMORY_VALUE = re.compile(r'([0-9]{1,20})(?:\s+(KiB|MiB))?')
_FIELD = re.compile(r'drm-(engine-capacity|engine|total-cycles|cycles|resident|memory)-([a-zA-Z0-9_-]{1,32})')
_ENGINE_VALUE = re.compile(r'([0-9]{1,20})\s+ns')
_MEMORY_SCALE = {None:1, 'KiB':1024, 'MiB':1048576}


def _uint(value, limit=MAX_COUNTER):
    if not (1 <= len(value) <= 20 and value.isascii() and value.isdecimal()):
        return None
    n = int(value)
    return n if n <= limit else None


def _bytes(value):
    m = _MEMORY_VALUE.fullmatch(value)
    if not m:
        return None
    n = int(m[1]) * _MEMORY_SCALE[m[2]]
    return n if n <= MAX_BYTES else None


def parse_fdinfo(text):
    # Ordinary fdinfo records have no DRM driver field. Avoid splitting
    # them or attempting PCI/counter parsing, but validate every candidate.
    if len(text) > MAX_FDINFO or 'drm-driver:' not in text:
        return None
    fields = {}
    for line in text.splitlines():
        if not line.startswith('drm-'):
            continue
        key, sep, value = line.partition(':')
        if not sep:
            continue
        if key in fields:
            return None
        fields[key] = value.strip()
    driver = fields.get('drm-driver')
    pci = pci_key(fields.get('drm-pdev', ''))
    client = _uint(fields.get('drm-client-id', ''))
    if driver not in ('i915','xe','amdgpu') or pci is None or client is None:
        return None
    data = {k:{} for k in ('time','cycles','total','capacity','memory')}
    aliases = {}
    for key,value in fields.items():
        m = _FIELD.fullmatch(key)
        if not m:
            continue
        kind, name = m.groups()
        if kind == 'engine':
            match = _ENGINE_VALUE.fullmatch(value)
            # The engine grammar already validated the decimal digits.
            n = int(match[1]) if match else MAX_COUNTER + 1
            data['time'][name]=n if n <= MAX_COUNTER else None
        elif kind == 'engine-capacity':
            n = _uint(value, 256)
            data['capacity'][name]=n if n else None
        elif kind in ('cycles','total-cycles'):
            n = _uint(value)
            # Retain invalid explicit fields as unknown, not absent.
            data['cycles' if kind == 'cycles' else 'total'][name]=n
        elif kind == 'resident':
            n = _bytes(value)
            # Invalid explicit resident values must not be replaced by aliases.
            data['memory'][name]=n
        elif driver == 'amdgpu':
            n = _bytes(value)
            if n is not None:
                aliases[name]=n
    for name,n in aliases.items():
        data['memory'].setdefault(name,n)
    data['memory']={k:v for k,v in data['memory'].items() if v is not None}
    if any(len(v)>MAX_FIELDS for v in data.values()):
        return None
    return dict(data,driver=driver,pci=pci,client=client)


def _key(row):
    return row['driver'],row['pci'],row['client']


def _percent(a,b,name):
    if a is None or a['fds'].isdisjoint(b['fds']):
        return None
    elapsed=b['stamp']-a['stamp']
    cap=b['capacity'].get(name,1)
    if not 100_000_000 <= elapsed <= 5_000_000_000 or cap is None or cap != a['capacity'].get(name,1):
        return None
    # Cycle utilization and elapsed-time activity are different metrics.
    # If either observation advertises a cycle domain, require two valid
    # pairs; a disappearing or malformed field must not change the metric.
    if any(name in x[k] for x in (a,b) for k in ('cycles','total')):
        if not all(x[k].get(name) is not None for x in (a,b) for k in ('cycles','total')):
            return None
        delta=b['cycles'][name]-a['cycles'][name]
        denom=(b['total'][name]-a['total'][name])*cap
    elif a['time'].get(name) is not None and b['time'].get(name) is not None:
        delta=b['time'][name]-a['time'][name]
        denom=elapsed*cap
    else:
        return None
    return round(100*delta/denom,1) if denom>0 and 0<=delta<=denom else None


def compare_clients(before,after):
    old={_key(row):row for row in before}
    result=[]
    for row in sorted(after,key=_key)[:MAX_CLIENTS]:
        previous=old.get(_key(row))
        engines=[{'name':name,'percent':_percent(previous,row,name)}
                 for name in sorted(row['time'].keys()|row['cycles'].keys()|row['total'].keys())[:MAX_FIELDS]]
        memory=[{'region':name,'bytes':size} for name,size in sorted(row['memory'].items())]
        result.append({'driver':row['driver'],'pci':row['pci'],'engines':engines,'memory':memory})
    return result


def _verify(directory,identity):
    owner=os.fstat(directory)
    uid=os.getuid()
    if uid==0 or uid!=os.geteuid() or identity['uid']!=uid or owner.st_uid!=uid or (owner.st_dev,owner.st_ino)!=(identity['device'],identity['inode']):
        raise ValueError('not current user identity')
    row=parse_stat(_bounded_read(directory,'stat',MAX_STAT),identity['pid'],os.sysconf('SC_PAGE_SIZE'),include_cpu=True)
    if row['startTicks']!=identity['startTicks'] or row['name']!=identity['name'] or row['state'] in ('Z','X','x'):
        raise ValueError('process changed')
    status=_bounded_read(directory,'status',MAX_STATUS)
    uids=[line.split()[1:] for line in status.splitlines() if line.startswith('Uid:')]
    if len(uids)!=1 or uids[0]!=[str(uid)]*4 or os.fstat(directory).st_uid!=uid:
        raise ValueError('uid changed')


def _observation_clock():
    # Include suspended time, not wall-clock adjustments.
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def scan_clients(identity,root=Path('/proc')):
    pid=identity['pid']
    if type(pid) is not int or not 0<pid<=2**31-1:
        raise ValueError('invalid pid')
    deadline=_observation_clock()+SCAN_BUDGET_NS
    directory=os.open(root/str(pid),DIR_FLAGS)
    try:
        _verify(directory,identity)
        if _observation_clock()>=deadline:
            return [],True
        fdinfo=os.open('fdinfo',DIR_FLAGS,dir_fd=directory)
        try:
            clients={}; limited=False
            with os.scandir(fdinfo) as entries:
                for i,entry in enumerate(entries):
                    if i>=MAX_FDS or _observation_clock()>=deadline:
                        limited=True;break
                    if not re.fullmatch(r'[0-9]{1,10}',entry.name):
                        continue
                    try:
                        text=_bounded_read(fdinfo,entry.name,MAX_FDINFO)
                        # Timestamp the read, not the cost of parsing it.
                        stamp=_observation_clock()
                        if stamp>=deadline:
                            limited=True;break
                        row=parse_fdinfo(text)
                        if _observation_clock()>=deadline:
                            limited=True;break
                    except (OSError,ValueError):
                        limited=True;continue
                    if row is None:
                        if 'drm-driver:' in text:
                            limited=True
                        continue
                    key=_key(row)
                    if key in clients:
                        clients[key]['fds'].add(int(entry.name));continue
                    if len(clients)>=MAX_CLIENTS:
                        limited=True;continue
                    row.update(stamp=stamp,fds={int(entry.name)})
                    clients[key]=row
            _verify(directory,identity)
            return list(clients.values()),limited or _observation_clock()>=deadline
        finally:
            os.close(fdinfo)
    finally:
        os.close(directory)


def sample_client_gpu(identity,root=Path('/proc')):
    result={'pid':identity['pid'],'name':identity['name'],'clients':[],'status':'unavailable'}
    try:
        before,limited_a=scan_clients(identity,root)
        # A complete scan with no DRM clients has no counters to compare.
        # Only skip sampling when absence was verified; incomplete reads
        # still need the second observation and retain their limited status.
        if not before and not limited_a:
            result['status']='empty'
            return result
        time.sleep(0.35)
        after,limited_b=scan_clients(identity,root)
    except (OSError,ValueError):
        return result
    result['clients']=compare_clients(before,after)
    result['status']='limited' if limited_a or limited_b else 'ok' if result['clients'] else 'empty'
    return result
