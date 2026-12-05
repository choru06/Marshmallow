#!/bin/sh
# SPDX-License-Identifier: MIT
# Called by a compositor's own gesture binding after recognition.
set -eu
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || { echo 'usage: gesture.sh apps|windows|controls|dock|dismiss [output]' >&2; exit 2; }
case "$1" in apps|windows|controls|dock|dismiss) ;; *) echo 'invalid gesture' >&2; exit 2 ;; esac
[ "${MARSHMALLOW_STANDALONE:-}" = 1 ] || { echo 'standalone session required' >&2; exit 1; }
base=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
exec qs ipc --path "$base/shell.qml" call marshmallow gesture "$1" "${2:-}"
