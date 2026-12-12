#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Build both executables from the same committed source included in the archive.
set -euo pipefail
repo=$(git -C "$(dirname -- "$0")" rev-parse --show-toplevel)
revision=$(git -C "$repo" rev-parse --verify HEAD)
dest=${1:-"$repo/dist"}
mkdir -p -- "$dest"
dest=$(cd -- "$dest" && pwd -P)
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo "Build the binary release on x86_64 Linux. Other targets can use laptop.py install --build." >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
name="Marshmallow-Laptop-${revision:0:8}"
root="$work/$name"
mkdir "$root"
git -C "$repo" archive "$revision" -- \
    laptop.py manage.py touch_session.py touch_rollback.py LICENSE THIRD_PARTY.md \
    apps art source typography companion-shell protocols compositor \
    data/kwin/tabbox/org.marshmallow.switcher/contents/fonts \
    docs/TOUCH-SESSION.ko.md docs/UPDATES.ko.md docs/SESSION-COMFORT.ko.md \
    docs/STANDALONE.ko.md docs/SESSION-PROFILES.ko.md docs/UPDATE-RECOVERY.ko.md \
    docs/COMPOSITOR.ko.md docs/LAPTOP.ko.md tests/shell_smoke.py tests/motion_report.py \
    | tar -x -C "$root"
cp "$root/docs/LAPTOP.ko.md" "$root/README.ko.md"
printf '%s\n' "$revision" > "$root/REVISION"
target=${CARGO_TARGET_DIR:-"$work/target"}
mkdir -p -- "$target"
target=$(cd -- "$target" && pwd -P)
cd "$root"
python3 -B -c 'from pathlib import Path; import laptop, sys; laptop.build(Path(sys.argv[1]))' "$target"
mkdir prebuilt
for program in marshmallow-compositor marshmallow-daemon; do
    strip -o "prebuilt/$program" "$target/release/$program"
done
(
    cd prebuilt
    sha256sum marshmallow-compositor marshmallow-daemon > SHA256SUMS
)
tar -C "$work" --owner=0 --group=0 -czf "$work/$name.tar.gz" "$name"
cd "$dest"
# Refuse to overwrite an existing release.
set -C
cat "$work/$name.tar.gz" > "$name.tar.gz"
sha256sum "$name.tar.gz" > "$name.tar.gz.sha256"
cat "$name.tar.gz.sha256"
