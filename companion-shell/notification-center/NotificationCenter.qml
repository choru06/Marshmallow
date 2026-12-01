// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: center
    readonly property bool busy: request.running
    signal opened()
    signal failed(string reason)

    function open(): void {
        if (!busy) request.running = true;
    }

    Process {
        id: request
        command: ["python3", Quickshell.shellPath("notification-center/open_history.py")]
        onExited: code => {
            if (code === 0) center.opened();
            else if (code === 2) center.failed("Plasma 알림 서비스가 실행 중인지 확인하세요.");
            else if (code === 3) center.failed("Plasma 패널에 알림 위젯을 추가하거나 시스템 트레이에서 알림을 켜 주세요.");
            else center.failed("Plasma 알림 센터를 열 수 없습니다. 시스템 트레이의 알림을 확인하세요.");
        }
    }
}
