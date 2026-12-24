# SPDX-License-Identifier: MIT
"""Check the compositor's read-only status/windows replies around Super+E.

The guest starts empty. Window IDs are stack indices, not durable identities.
Even a focused window with the right app ID does not prove its folder contents;
check the seeded HOME entry separately.
"""


def _positive(value):
    return type(value) is int and value > 0


def _snapshot(sample, expected):
    if not isinstance(sample, dict):
        raise ValueError("missing compositor snapshot")
    status, listing = sample.get("status"), sample.get("windows")
    if any(not isinstance(reply, dict) or reply.get("ok") is not True for reply in (status, listing)):
        raise ValueError("compositor did not acknowledge both requests")
    if (not isinstance(status.get("socket"), str) or not status["socket"]
            or status.get("backend") not in ("winit", "native-kms")
            or status.get("locked") is not False or not _positive(status.get("output_count"))
            or not _positive(status.get("workspace"))):
        raise ValueError("expected an unlocked test session with an active output")
    windows = listing.get("windows")
    if (not isinstance(windows, list) or len(windows) != int(expected is not None)
            or type(status.get("window_count")) is not int or status["window_count"] != len(windows)
            or "focused_app_id" not in status or status["focused_app_id"] != expected):
        raise ValueError("unexpected window count or focused application")
    if expected is not None:
        row = windows[0]
        if (not isinstance(row, dict) or row.get("app_id") != expected
                or row.get("focused") is not True or row.get("minimized") is not False
                or row.get("scratchpad") is not False or row.get("workspace") != status["workspace"]
                or not all(_positive(row.get(key)) for key in ("id", "workspace", "width", "height"))):
            raise ValueError("expected one focused, unminimized file manager on the active workspace")
    return status["socket"], status["backend"], status["workspace"]


def validate(before, after, settled, expected_app_id):
    """Return the final row, or reject stale, inconsistent or duplicate windows."""
    if not isinstance(expected_app_id, str) or not expected_app_id.strip():
        raise ValueError("missing expected application ID")
    session = _snapshot(before, None)
    for sample in (after, settled):
        if _snapshot(sample, expected_app_id) != session:
            raise ValueError("compositor socket, backend or workspace changed")
    return settled["windows"]["windows"][0]
