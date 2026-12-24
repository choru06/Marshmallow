"""Classify archive failures into stable codes and Korean messages (no Qt).

Extraction is staged and published with one no-replace rename, so a failure
normally leaves nothing behind. The result says so explicitly, or names the
hidden staging folder that could not be removed.
"""
import errno
import os
import zipfile
import zlib

from .archive_fs import CopyCancelled

ARCHIVE_MESSAGES = {
    'cancelled': '작업을 중단했습니다.',
    'exists': '같은 이름의 대상이 있습니다. 기존 파일은 덮어쓰지 않았습니다.',
    'no-space': '대상 폴더의 여유 공간이 부족합니다.',
    'permission': '권한이 없어 원본을 읽거나 대상 폴더에 쓸 수 없습니다.',
    'changed': '작업 중에 원본이나 대상 폴더가 바뀌었습니다. 다시 선택하세요.',
    'unsafe-path': 'ZIP 안에 대상 폴더 밖을 가리키는 경로, 링크 또는 겹치는 이름이 있어 풀지 않았습니다.',
    'encrypted': '암호가 걸린 ZIP은 풀 수 없습니다. 다른 앱으로 열어 보세요.',
    'unsupported': '지원하지 않는 ZIP 기능(ZIP64, 분할 압축, 압축 방식 등)이 들어 있습니다. 다른 앱으로 열어 보세요.',
    'unsupported-format': 'ZIP 파일만 풀 수 있습니다. 이 형식은 다른 앱으로 열어 보세요.',
    'unsupported-source': '링크, 특수 파일 또는 다른 장치에 걸친 폴더는 압축하지 않습니다.',
    'too-large': 'ZIP 크기, 항목 수 또는 경로 길이 한도를 넘습니다.',
    'corrupt': 'ZIP 파일이 손상됐습니다(목록, 헤더, 압축 데이터 또는 CRC 오류).',
    'staging-left': '작업이 실패했고 임시 폴더를 지우지 못했습니다. 남은 폴더를 확인한 뒤 직접 지우세요.',
    'unverified': '결과는 공개됐지만 동기화 또는 정리를 확인하지 못했습니다. 자동 재시도하지 마세요.',
    'failed': '작업 실패 · 경로, 권한, 원본 변경, ZIP 형식 및 용량 한도를 확인하세요. 자동 재시도하지 마세요.',
}
# What a failed job leaves, by job. Extraction is staged and removed on
# failure; read-only jobs never write. Creation keeps its generic message.
LEFT_BY_JOB = {
    'extract': '풀던 내용은 대상 폴더에 남기지 않았습니다.',
    'read': '파일을 쓰지 않았습니다.',
}
# Historical ValueError texts of archive_zip/archive_catalog, checked in order.
_DETAILS = (
    ('ZIP required', 'unsupported-format'),
    ('link or special file', 'unsafe-path'), ('path component', 'unsafe-path'),
    ('conflicting ZIP paths', 'unsafe-path'), ('duplicate ZIP entry', 'unsafe-path'),
    ('truncated ZIP name', 'unsafe-path'),
    ('special files and nested mounts', 'unsupported-source'),
    ('encrypted', 'encrypted'),
    ('limit', 'too-large'),
    ('nonempty', 'corrupt'),
    # 'source changed or unsupported' is an identity check of the chosen file.
    ('source changed', 'changed'),
    ('unsupported', 'unsupported'),
    ('changed', 'changed'),
    ('ZIP', 'corrupt'), ('unexpected', 'corrupt'),
)
# Codes for which another installed app may still open the source file.
_ALTERNATIVE_CODES = frozenset({'unsupported-format', 'unsupported', 'encrypted', 'corrupt', 'too-large'})


def archive_error_code(error):
    if isinstance(error, CopyCancelled):
        return 'cancelled'
    if getattr(error, 'leftover', ''):
        return 'staging-left'
    if isinstance(error, FileExistsError):
        return 'exists'
    if isinstance(error, (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error)):
        return 'corrupt'
    if isinstance(error, OSError):
        code = error.errno
        if code in (errno.ENOSPC, errno.EDQUOT):
            return 'no-space'
        if isinstance(error, PermissionError) or code in (errno.EACCES, errno.EPERM, errno.EROFS):
            return 'permission'
        if isinstance(error, (FileNotFoundError, NotADirectoryError)) or code == errno.ESTALE:
            return 'changed'
        return 'failed'
    if isinstance(error, (ValueError, NotImplementedError)):
        detail = str(error)
        return next((code for text, code in _DETAILS if text in detail), 'failed')
    return 'failed'


def archive_failure(error, *, job='', open_with=None):
    """{'code', 'message', 'leftover', 'openWith'} for one failed archive job.

    job is 'extract', 'read' (inspect/verify) or '' when unknown, e.g. creation.
    """
    code = archive_error_code(error)
    leftover = getattr(error, 'leftover', '') or ''
    message = ARCHIVE_MESSAGES[code]
    if code == 'staging-left':
        message = f'{message} 남은 폴더: {os.path.basename(leftover)}'
    elif code not in ('cancelled', 'exists') and job in LEFT_BY_JOB:
        message = f'{message} {LEFT_BY_JOB[job]}'
    if open_with is None:
        open_with = getattr(error, 'open_with', None)
    if code not in _ALTERNATIVE_CODES or not isinstance(open_with, dict):
        open_with = {'mime': '', 'apps': []}
    return {'code': code, 'message': message, 'leftover': leftover, 'openWith': open_with}


def unsupported_format(source, *, env=None):
    """The result for a non-ZIP extraction source, with installed alternatives."""
    from .open_with import open_with_candidates

    return archive_failure(ValueError('ZIP required'),
                           open_with=open_with_candidates(source, env=env))


def with_open_with(work, source, *, env=None):
    """Wrap a worker job: a failure on the source records installed alternatives."""
    def run():
        try:
            return work()
        except (OSError, ValueError, RuntimeError, EOFError, zlib.error, NotImplementedError) as error:
            if archive_error_code(error) in _ALTERNATIVE_CODES:
                from .open_with import open_with_candidates

                try:
                    error.open_with = open_with_candidates(source, env=env)
                except (AttributeError, TypeError):
                    pass
            raise
    return run
