#!/bin/sh
# SPDX-License-Identifier: MIT
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 -B "$base/start_here.py" "$@"
