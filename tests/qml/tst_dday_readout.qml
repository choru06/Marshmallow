// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
Item {
    id: root
    width: 640; height: 480
    Shell.Config { id: config }
    Shell.DdayWidget {
        id: card
        theme: config
        width: 160
        height: implicitHeight
        today: new Date(2026, 11, 8, 12)
    }
    TestCase {
        name: "DdayReadout"
        when: windowShown
        function test_large_number_keeps_every_digit() {
            config.applyOptions(config.normalized({ddayDate:"9999-12-31",ddayTitle:"긴 목표일 이름",textScale:1.3,animationsEnabled:false}));
            const label = findChild(card,"widgetDdayReadout");
            verify(label !== null);
            tryVerify(() => label.text.length >= 8);
            tryCompare(card,"stacked",true);
            tryVerify(() => label.width > 0 && label.contentWidth <= label.width + 1);
            verify(!label.truncated);
            compare(label.text,card.dayLabel);
            verify(card.label.includes(String(card.days)));
            verify(card.height >= 48);
            card.width = 600;
            tryCompare(card,"stacked",false);
            verify(!label.truncated);
        }
    }
}
