#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""선택한 Qt Widgets 앱을 Marshmallow 스타일로 한 번 실행합니다."""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--flavour', choices=['Strawberry', 'Cream', 'Lavender', 'Mint'],
                        default='Strawberry', help='적용할 색상')
    parser.add_argument('--run', action='store_true', help='앱을 실제로 실행')
    parser.add_argument('--dark', action='store_true', help='이 앱에 어두운 색상 사용')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()

    command = args.command
    if command[:1] == ['--']:
        command = command[1:]
    if not command:
        parser.error('실행할 앱을 -- dolphin처럼 지정해 주세요.')
    executable = shutil.which(command[0])
    if not executable:
        sys.exit('앱을 찾지 못했습니다: ' + command[0])
    variant = args.flavour + ('Dark' if args.dark else '')
    style = Path(__file__).resolve().parent / 'styles' / f'{variant}.qss'
    if not style.is_file():
        sys.exit('스타일 파일을 찾지 못했습니다: ' + str(style))
    argv = [executable, '-stylesheet', str(style), *command[1:]]
    print(shlex.join(argv), flush=True)
    if args.run:
        os.execv(executable, argv)
    print('미리보기입니다. 실행하려면 --run을 지정하세요.')


if __name__ == '__main__':
    main()
