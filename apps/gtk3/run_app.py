#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""GTK 3 앱 한 개를 Marshmallow 테마로 열거나 한글 미리보기를 표시합니다."""
import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flavour", choices=("Strawberry", "Cream", "Lavender", "Mint"),
                        default="Strawberry", help="색상 (기본 딸기우유)")
    parser.add_argument("--dark", action="store_true", help="GTK 3 어두운 색상 사용")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- 뒤에 실행할 GTK 3 앱과 인수")
    args = parser.parse_args()
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        command = [sys.executable, str(HERE / "preview.py")]

    theme = f"Marshmallow-{args.flavour}"
    filename = "gtk-dark.css" if args.dark else "gtk.css"
    if not (HERE / "themes" / theme / "gtk-3.0" / filename).is_file():
        parser.exit(1, f"{theme} 테마를 찾을 수 없습니다. apps/gtk3/build.py를 실행하세요.\n")
    env = os.environ.copy()
    search = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    env.update(GTK_THEME=theme + (":dark" if args.dark else ""), XDG_DATA_DIRS=str(HERE) + os.pathsep + search)
    try:
        os.execvpe(command[0], command, env)
    except FileNotFoundError:
        parser.exit(127, f"실행 파일을 찾을 수 없습니다 ({command[0]}).\n")
    except OSError as error:
        parser.exit(126, f"앱을 열 수 없습니다 ({error}).\n")


if __name__ == "__main__":
    main()
