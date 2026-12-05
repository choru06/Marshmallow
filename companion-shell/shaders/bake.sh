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
command -v sha256sum >/dev/null 2>&1 || { echo 'sha256sum이 필요합니다.' >&2; exit 1; }
temporary=
stamp=
cleanup() {
    [ -z "$temporary" ] || rm -f -- "$temporary"
    [ -z "$stamp" ] || rm -f -- "$stamp"
}
trap cleanup EXIT HUP INT TERM
for shader in liquid motion-blur glass surface-glass; do
    temporary=$(mktemp "$base/.$shader.XXXXXXXX.qsb")
    before=$(sha256sum < "$base/$shader.frag")
    "$baker" --glsl '100 es,120,150' --hlsl 50 --msl 12 -o "$temporary" "$base/$shader.frag"
    test -s "$temporary"
    after=$(sha256sum < "$base/$shader.frag")
    [ "$before" = "$after" ] || { echo '컴파일 중 셰이더 소스가 변경되었습니다.' >&2; exit 1; }
    stamp=$(mktemp "$base/.$shader.XXXXXXXX.stamp")
    printf '%s\n' "$before" "$(sha256sum < "$temporary")" > "$stamp"
    mv -f -- "$temporary" "$base/$shader.frag.qsb"
    temporary=
    mv -f -- "$stamp" "$base/$shader.frag.qsb.stamp"
    stamp=
done
echo 'GPU 액체 연결·모션 블러·유리 굴절·유리 표면 셰이더 준비 완료'
