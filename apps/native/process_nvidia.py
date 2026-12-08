"""Explicit host-PID NVIDIA pmon snapshot, never expose other processes."""
import os
import re
from .process_gpu import pci_key, _run_smi, MAX_OUTPUT, _number
from .process_stop import read_identity, _same

MAP_ARGS = ('--query-gpu=index,pci.bus_id,uuid', '--format=csv,noheader,nounits')
PMON_ARGS = ('pmon','-s','um','-c','1')
METRICS = ('sm','mem','enc','dec','jpg','ofa')


def parse_mapping(text):
    if not text or len(text)>MAX_OUTPUT:
        return None
    result={}; seen_pci=set(); seen_uuid=set()
    for line in text.splitlines():
        fields=[v.strip() for v in line.split(',')]
        if len(fields)!=3:
            return None
        index=_number(fields[0],65535); pci=pci_key(fields[1]); uuid=fields[2].lower()
        if (index is None or pci is None or not re.fullmatch(r'gpu-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',uuid)
                or index in result or pci in seen_pci or uuid in seen_uuid or len(result)>=16):
            return None
        result[index]=(pci,uuid); seen_pci.add(pci); seen_uuid.add(uuid)
    return result or None


def parse_pmon(text,pid,mapping):
    if not text or len(text)>MAX_OUTPUT or not mapping:
        return None
    header=units=None; rows={}; observed_devices=set(); empty_devices=set()
    for line in text.splitlines():
        line=line.strip()
        if not line:
            continue
        if line.startswith('#'):
            parts=line[1:].split()
            if parts and parts[0]=='gpu':
                if header is not None or len(set(parts))!=len(parts) or parts[:3]!=['gpu','pid','type'] or parts[-1]!='command':
                    return None
                if not set(parts[3:-1]) <= set(METRICS+('fb','ccpm')) or 'sm' not in parts or 'fb' not in parts:
                    return None
                header=parts
            elif parts and parts[0]=='Idx':
                if not header or units is not None or len(parts)!=len(header):
                    return None
                units=dict(zip(header,parts))
                if any(units[k]!='%' for k in METRICS if k in units) or units['fb'] not in ('MB','MiB'):
                    return None
            else:
                return None
            continue
        if header is None or units is None:
            return None
        # Command is opaque and discarded, including all other process data.
        fields=line.split(None,len(header)-1)
        if len(fields)!=len(header):
            return None
        # The validated header fixes the GPU and PID columns. Do not build
        # a field map for another process or an empty GPU row.
        index=_number(fields[0],65535)
        if index not in mapping:
            return None
        if fields[1]=='-':
            if index in observed_devices or any(value != '-' for value in fields[1:]):
                return None
            observed_devices.add(index)
            empty_devices.add(index)
            continue
        if index in empty_devices:
            return None
        observed_devices.add(index)
        observed=_number(fields[1],2**31-1)
        if not observed:
            return None
        if observed!=pid:
            continue
        values=dict(zip(header,fields))
        if index in rows or values['type'] not in ('C','G','C+G','M','M+C','O'):
            return None
        rows[index]={'pci':mapping[index][0],'type':values['type'],
                     'metrics':{k:_number(values[k],100) for k in METRICS if k in values},
                     'framebuffer':_number(values['fb'],2**32-1),'unit':units['fb']}
    # A header or partial device sample is not evidence of absence.
    if not header or not units or observed_devices != mapping.keys():
        return None
    return [rows[k] for k in sorted(rows)]


def initial_pid_view():
    # Linux initial PID namespace inode; unfamiliar kernels fail closed.
    try:
        return (os.readlink('/proc/self')==str(os.getpid()) and
                os.readlink('/proc/self/ns/pid')=='pid:[4026531836]')
    except OSError:
        return False


def _identity_matches(identity):
    try:
        uid=os.getuid()
        current=read_identity(identity['pid'])
        return uid>0 and uid==os.geteuid()==current['uid'] and _same(current,identity) and current['state'] not in ('Z','X','x')
    except (OSError,ValueError,KeyError):
        return False


def sample_nvidia_process(identity):
    result={'status':'unavailable','devices':[]}
    if not initial_pid_view() or not _identity_matches(identity):
        return result
    before=parse_mapping(_run_smi(MAP_ARGS))
    if before is None:
        return result
    rows=parse_pmon(_run_smi(PMON_ARGS),identity['pid'],before)
    if rows is None:
        return result
    after=parse_mapping(_run_smi(MAP_ARGS))
    if before!=after or not _identity_matches(identity):
        return result
    return {'status':'ok' if rows else 'empty','devices':rows}
