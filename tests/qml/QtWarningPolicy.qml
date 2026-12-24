// SPDX-License-Identifier: MIT
import QtQml

QtObject {
    // Let only this exact Qt message reach qml_test_result.py as a visible,
    // counted QWARN. A trailing newline is extra text too: use the absolute
    // end of input, not the regular expression engine's end-of-line anchor.
    readonly property var unexpected: /^(?!QUnifiedTimer::stopAnimationDriver: driver is not running(?![\s\S]))[\s\S]*/
}
