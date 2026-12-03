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
temporary=$(mktemp "$base/.liquid.XXXXXXXX.qsb")
trap 'rm -f -- "$temporary"' EXIT HUP INT TERM
"$baker" --glsl '100 es,120,150' --hlsl 50 --msl 12 -o "$temporary" "$base/liquid.frag"
test -s "$temporary"
mv -f -- "$temporary" "$base/liquid.frag.qsb"
echo 'GPU 액체 연결 셰이더 준비 완료'
