#!/bin/sh
# SPDX-License-Identifier: MIT
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
baker=
for name in qsb-qt6 qsb6 qsb /usr/lib/qt6/bin/qsb /usr/lib64/qt6/bin/qsb /usr/lib/qt6/qsb; do
    if command -v "$name" >/dev/null 2>&1; then baker=$(command -v "$name"); break; fi
done
if [ -z "$baker" ]; then
    echo 'Qt 6 Shader Tools(qsb)가 필요합니다. 셸 기본 모션은 계속 사용할 수 있습니다.' >&2
    exit 1
fi
temporary=
trap 'if [ -n "$temporary" ]; then rm -f -- "$temporary"; fi' EXIT HUP INT TERM
for shader in liquid motion-blur glass; do
    temporary=$(mktemp "$base/.$shader.XXXXXXXX.qsb")
    "$baker" --glsl '100 es,120,150' --hlsl 50 --msl 12 -o "$temporary" "$base/$shader.frag"
    test -s "$temporary"
    mv -f -- "$temporary" "$base/$shader.frag.qsb"
    temporary=
done
echo 'GPU 액체 연결·모션 블러·유리 굴절 셰이더 준비 완료'
