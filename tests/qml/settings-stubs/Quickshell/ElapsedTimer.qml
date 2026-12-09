// SPDX-License-Identifier: MIT
import QtQuick
QtObject {
    property double sample: 0
    function restart() { const previous=sample; sample=0; return previous/1000; }
    function elapsedMs() { return sample; }
}
