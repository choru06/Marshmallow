#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Count direct pin executions and exposed windows before the first one maps."""
from collections import Counter
import re
import shutil
import unittest

from test_dock_activation import DockLoginFixture, ROOT


class DockRepeatTests(DockLoginFixture):
    driver = "dock_repeat.qml"
    events = ("Exec", "Window", "InvalidWindow", "InvalidClient")
    stages = ("FIRED", "MAPPED")
    marker = re.compile(r"(?:^|\s)qml: MM_DOCK_REPEAT_(FIRED|MAPPED)$")
    failure_marker = "MM_DOCK_REPEAT_FAIL"

    def install_target(self, home, tools, desktop):
        desktop.write_text("[Desktop Entry]\nType=Application\nName=Mallow Dock Target\n"
                           "Exec=dock-direct\n")
        # Count each detached process before loading Qt. Even an extra Exec
        # that cannot map a window must fail the duplicate-launch regression.
        direct = tools / "dock-direct"
        direct.write_text("""#!/bin/sh
set -eu
exec >/dev/null 2>&1
echo '"Exec"' >> "$HOME/events"
exec /usr/bin/python3 -B "$HOME/dock_repeat_client.py"
""")
        direct.chmod(0o700)
        for script in ("dock_repeat_client.py", "dock_activation_client.py"):
            shutil.copy(ROOT / "tests" / script, home)

    def check_launches(self, case, expected):
        rows, details = self.run_login(case)
        self.assertEqual(Counter(rows), {"Exec": expected, "Window": expected}, details)

    def test_single_click(self):
        self.check_launches("first", 1)

    def test_rapid_clicks_before_mapping(self):
        self.check_launches("rapid", 1)

    def test_explicit_new_window_before_mapping(self):
        self.check_launches("explicit", 2)

    def test_ordinary_retry_after_interval(self):
        self.check_launches("retry", 2)


if __name__ == "__main__":
    unittest.main()
