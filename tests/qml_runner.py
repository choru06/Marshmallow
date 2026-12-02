#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Qt for Python fallback for systems without a qmltestrunner executable."""
import sys

from PySide6.QtQuickTest import QUICK_TEST_MAIN

if __name__ == "__main__":
    sys.exit(QUICK_TEST_MAIN("Marshmallow", sys.argv))
