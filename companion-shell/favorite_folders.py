# SPDX-License-Identifier: MIT
"""Validate explicitly chosen local directories before saving or opening them."""
import json
import os
from pathlib import Path
import re
import sys


class FolderError(ValueError):
    pass


def checked_path(value):
    if (not isinstance(value, str) or not value.startswith('/') or value.startswith('//')
            or len(value) > 4096 or re.search(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]', value)):
        raise FolderError('로컬 폴더의 절대 경로를 확인하세요.')
    value = value.rstrip('/') or '/'
    if '//' in value or any(part in ('.', '..') for part in value.split('/')):
        raise FolderError('로컬 폴더의 절대 경로를 확인하세요.')
    try:
        if len(value.encode('utf-8')) > 4096:
            raise FolderError('폴더 경로가 너무 깁니다.')
    except UnicodeError as error:
        raise FolderError('폴더 경로를 확인하세요.') from error
    return Path(value)


def directory(value):
    path = checked_path(value)
    try:
        target = path.resolve(strict=True)
        checked_path(str(target))
        if not target.is_dir() or not os.access(target, os.R_OK | os.X_OK):
            raise FolderError('읽을 수 있는 폴더를 선택하세요.')
        return target
    except (OSError, RuntimeError) as error:
        raise FolderError('폴더를 확인할 수 없습니다. 연결 상태나 경로를 확인하세요.') from error


def validate(value):
    return {'path': str(directory(value))}


def resolve(value):
    target = directory(value)
    if str(target) != value:
        raise FolderError('폴더 경로가 변경되었습니다. 즐겨찾기를 다시 등록하세요.')
    return {'uri': target.as_uri()}


def main(args):
    if len(args) == 2 and args[0] == 'validate':
        return validate(args[1])
    if len(args) == 2 and args[0] == 'resolve':
        return resolve(args[1])
    raise FolderError('폴더 요청을 확인하세요.')


if __name__ == '__main__':
    try:
        print(json.dumps({'ok': True, 'value': main(sys.argv[1:])}, ensure_ascii=True))
    except FolderError as error:
        print(json.dumps({'ok': False, 'message': str(error)}, ensure_ascii=True))
        sys.exit(1)
