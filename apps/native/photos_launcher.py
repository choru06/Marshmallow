"""Opt-in registration of the native Photos app and local image open handler."""
import argparse
import os
from pathlib import Path
import sys

from .task_launcher import (safe_path, data_home, manage_entry, PHOTO_DESKTOP_ID)


def desktop_entry(repo, python):
    root, executable = safe_path(repo), safe_path(python)
    return ('[Desktop Entry]\nType=Application\nName=Marshmallow Photos\n'
            'Name[ko]=마시멜로 사진\nGenericName=Photo Viewer\n'
            'GenericName[ko]=사진 뷰어\nComment=Browse and edit local photos\n'
            'Comment[ko]=사진 보기와 편집\n'
            f'Exec={executable} -E -s -B -m apps.native photos -- %f\n'
            f'TryExec={executable}\nPath={root}\n'
            'Icon=applications-graphics\nTerminal=false\nCategories=Graphics;Viewer;Photography;\n'
            'MimeType=image/png;image/jpeg;image/webp;image/bmp;\n'
            'Keywords=Photo;Image;Picture;\nKeywords[ko]=사진;이미지;그림;\n').encode('utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'register', 'remove'))
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError('run as the desktop user, not root')
        repo = Path(__file__).resolve().parents[2]
        python = Path(sys.executable)
        if args.action == 'register' and (not python.is_file() or not os.access(python, os.X_OK)
                                           or not (repo/'apps/native/qml/Photos.qml').is_file()):
            raise ValueError('native app or interpreter missing')
        result = manage_entry(data_home(), desktop_entry(repo, python), args.action,
                              desktop_id=PHOTO_DESKTOP_ID)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print({'registered': '등록됨', 'absent': '등록되지 않음',
           'conflict': '다른 등록 또는 사용자 수정 파일: 변경하지 않았습니다.'}[result])
    return int(result == 'conflict')


if __name__ == '__main__':
    sys.exit(main())
