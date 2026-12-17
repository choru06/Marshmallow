#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Negative controls for the disposable editor witness; never inject input."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from recovery_editor import EDITOR_ID, _Draft, _title


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.trace = io.StringIO()
        capture = redirect_stdout(self.trace)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        self.proc = Mock(pid=42, poll=Mock(return_value=None))
        self.session = Mock()
        self.draft = _Draft(self.session, self.proc)
        self.window = dict(id=1, app_id=EDITOR_ID, focused=True, workspace=1,
                           minimized=False, scratchpad=False, width=640, height=400,
                           title=_title(42, 0, True))
        self.windows = [self.window]
        self.sent = []
        self.backend = "winit"
        self.output = dict(name="HEADLESS-1", make="Marshmallow", model="Headless",
                           primary=True, width=1200, height=800)
        self.outputs = [self.output]

        def msg(name):
            if name == "windows":
                return dict(ok=True, windows=self.windows)
            if name == "outputs":
                return dict(ok=True, outputs=self.outputs)
            self.assertEqual(name, "status")
            active = next((row for row in self.windows if row["focused"]), {})
            return dict(ok=True, locked=False, workspace=1, window_count=len(self.windows),
                        focused_app_id=active.get("app_id"), focused_title=active.get("title"),
                        backend=self.backend, socket="mm-recovery", output_count=len(self.outputs))

        def wait(label, test, timeout=25):
            for _ in range(5):
                if value := test():
                    return value
            raise TimeoutError(label)

        self.msg = msg
        self.session.msg.side_effect = msg
        self.session.wait.side_effect = wait
        self.session.display._send.side_effect = lambda _, key: self.sent.append(key)

    def private_headless(self):
        tmp = tempfile.TemporaryDirectory(prefix="mm-rec-")
        self.addCleanup(tmp.cleanup)
        work = self.session.work = Path(tmp.name)
        self.session.display = None
        self.backend = "headless"
        self.session.shell = work / "data/pkg/companion-shell/shell.qml"
        daemon = self.session.shell.parent / "bin/marshmallow-daemon"
        daemon.parent.mkdir(parents=True)
        daemon.touch()
        self.session.env = dict(XDG_RUNTIME_DIR=str(work / "runtime"),
                                WAYLAND_DISPLAY="mm-recovery",
                                DBUS_SESSION_BUS_ADDRESS=f"unix:path={work}/bus",
                                MARSHMALLOW_DAEMON=str(daemon))
        return daemon

    @staticmethod
    def keyboard_reply(**ack):
        base = dict(version=1, kind="virtual-keyboard", ok=True)
        records = [dict(base, ready=True), dict(base, **ack)]
        return subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, records)) + "\n")

    @patch("recovery_editor.subprocess.run")
    def test_headless_uses_only_one_fixed_digit_with_matching_ready_and_ack(self, run):
        daemon = self.private_headless()

        def send(args, **kwargs):
            self.assertEqual(args, [daemon, "--virtual-keyboard"])
            self.assertEqual(kwargs["cwd"], self.session.work)
            self.assertEqual(kwargs["env"], self.session.env)
            request = json.loads(kwargs["input"])
            self.assertEqual(request, dict(kind="key", name="1", id=1))
            self.window.update(title=_title(42, 1, True))
            return self.keyboard_reply(id=1)

        run.side_effect = send
        self.draft.verify()
        run.assert_called_once()
        self.assertEqual(self.sent, [])

    @patch("recovery_editor.subprocess.run")
    def test_headless_waits_for_consecutive_observations_before_single_send(self, run):
        self.private_headless()
        original = self.session.msg.side_effect
        observations = 0

        def observe(name):
            nonlocal observations
            if name == "windows":
                observations += 1
                if observations == 2:
                    # Compositor reported another version between status and
                    # windows. This must reset a previously good sample.
                    return dict(ok=True, windows=[dict(self.window, title="different")])
            if name == "outputs":
                self.assertEqual(observations, 4)
            return original(name)

        def send(*args, **kwargs):
            self.assertEqual(observations, 5)  # includes final guard
            self.window.update(title=_title(42, 1, True))
            return self.keyboard_reply(id=1)

        self.session.msg.side_effect = observe
        run.side_effect = send
        self.draft.verify()
        run.assert_called_once()
        self.assertEqual(self.draft.samples["before:title-changed"], 1)
        self.assertEqual(self.draft.samples["after:editor"], 1)
        self.assertNotIn("different", self.trace.getvalue())

    @patch("recovery_editor.subprocess.run")
    def test_headless_final_read_lost_after_outputs_never_dispatches_or_retries(self, run):
        self.private_headless()
        original = self.session.msg.side_effect

        def observe(name):
            if name == "outputs":
                self.window.update(focused=False)
            return original(name)

        self.session.msg.side_effect = observe
        with self.assertRaisesRegex(RuntimeError, "dispatch"):
            self.draft.verify()
        self.assertEqual(self.draft.samples["dispatch:no-app-focus"], 1)
        self.window.update(focused=True)
        with self.assertRaisesRegex(RuntimeError, "no further edit"):
            self.draft.verify()
        run.assert_not_called()

    def final_titles(self, status_title, window_title, *, every=False):
        """Return these titles only across the observation following outputs."""
        self.private_headless()
        original = self.session.msg.side_effect
        counts, armed = [], False
        listings = 0

        def observe(name):
            nonlocal armed, listings
            result = original(name)
            if name == "outputs":
                counts.append(listings)
                armed = every or len(counts) == 1
            elif name == "status" and armed:
                return dict(result, focused_title=status_title)
            elif name == "windows":
                listings += 1
                if armed:
                    armed = False
                    return dict(result, windows=[dict(self.window, title=window_title)])
            return result

        self.session.msg.side_effect = observe
        return counts

    @patch("recovery_editor.subprocess.run")
    def test_headless_reobserves_current_editor_exposure_without_resending(self, run):
        ready = _title(42, 0, True)
        covered = _title(42, 0, False) + "011"
        for status, windows, reason in ((covered, covered, "qt-idle-011"),
                                        (ready, covered, "editor-title-changed"),
                                        (covered, ready, "editor-title-changed")):
            with self.subTest(reason=reason, status=status):
                self.window.update(title=ready)
                self.session.msg.side_effect = self.msg
                counts = self.final_titles(status, windows)
                run.reset_mock()

                def send(*args, **kwargs):
                    self.assertEqual(counts, [2, 5])  # observe twice again after disagreement
                    self.window.update(title=_title(42, 1, True))
                    return self.keyboard_reply(id=1)

                run.side_effect = send
                draft = _Draft(self.session, self.proc)
                draft.verify()
                run.assert_called_once()
                self.assertEqual(draft.samples["dispatch:" + reason], 1)
                self.assertEqual(draft.samples["dispatch:editor"], 1)

    @patch("recovery_editor.subprocess.run")
    def test_headless_reobservation_is_bounded_without_a_key(self, run):
        counts = self.final_titles(_title(42, 0, True), _title(42, 0, False) + "011", every=True)
        with self.assertRaises(TimeoutError):
            self.draft.verify()
        self.assertEqual(counts, [2, 5])
        run.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "no further edit"):
            self.draft.verify()

    @patch("recovery_editor.subprocess.run")
    def test_headless_target_loss_during_reobservation_is_terminal(self, run):
        counts = self.final_titles(_title(42, 0, True), _title(42, 0, False) + "011")
        original = self.session.msg.side_effect
        listings = 0

        def unfocus(name):
            nonlocal listings
            result = original(name)
            if name == "windows":
                listings += 1
                if listings == 4:
                    return dict(result, windows=[dict(self.window, focused=False)])
            return result

        self.session.msg.side_effect = unfocus
        with self.assertRaisesRegex(RuntimeError, "changed during dispatch observation"):
            self.draft.verify()
        self.assertEqual((listings, counts), (4, [2]))
        self.assertEqual(self.draft.samples["before:focus-changed"], 1)
        run.assert_not_called()

    @patch("recovery_editor.subprocess.run")
    def test_headless_unverified_final_titles_fail_without_reobservation(self, run):
        ready = _title(42, 0, True)
        inactive = _title(42, 0, False) + "100"
        for status, windows in ((ready, "other title"), (ready, _title(43, 0, False) + "011"),
                                (ready, _title(42, 1, False) + "011"),
                                (ready, inactive), (inactive, inactive)):
            with self.subTest(status=status, windows=windows):
                self.session.msg.side_effect = self.msg
                counts = self.final_titles(status, windows)
                with self.assertRaisesRegex(RuntimeError, "not confirmed at dispatch"):
                    _Draft(self.session, self.proc).verify()
                self.assertEqual(counts, [2])
        run.assert_not_called()

    @patch("recovery_editor.subprocess.run")
    def test_headless_never_sends_on_stale_or_inactive_qt_receipt(self, run):
        self.private_headless()
        for title, reason in ((_title(42, 0, False) + "101", "qt-idle-101"),
                              (_title(42, 0, False) + "private", "qt-idle"),
                              (_title(42, 1, True), "wrong-receipt")):
            with self.subTest(reason=reason):
                self.window.update(title=title)
                with self.assertRaises(TimeoutError):
                    self.draft.verify()
                self.assertEqual(self.draft.samples["before:" + reason], 5)
        self.assertNotIn("private", self.trace.getvalue())
        run.assert_not_called()

    @patch("recovery_editor.subprocess.run")
    def test_headless_denies_changed_backend_output_or_connection_before_fork(self, run):
        self.private_headless()
        for self.backend, self.outputs in (("native-kms", [self.output]), ("headless", []),
                                           ("headless", [self.output, self.output]),
                                           ("headless", [dict(self.output, name="eDP-1")]),
                                           ("headless", [dict(self.output, model="Headless GLES")])):
            with self.subTest(backend=self.backend, outputs=self.outputs):
                with self.assertRaises(RuntimeError):
                    _Draft(self.session, self.proc).verify()
        self.backend, self.outputs = "headless", [self.output]
        for key, value in (("WAYLAND_DISPLAY", "/not-ours"), ("WAYLAND_SOCKET", "8"),
                           ("DISPLAY", ":0"), ("MARSHMALLOW_DAEMON", "/not-ours")):
            with self.subTest(key=key), patch.dict(self.session.env, {key: value}):
                with self.assertRaises(RuntimeError):
                    _Draft(self.session, self.proc).verify()
        self.session.check.side_effect = RuntimeError("private login retired")
        with self.assertRaisesRegex(RuntimeError, "login retired"):
            self.draft.verify()
        run.assert_not_called()

    @patch("recovery_editor.subprocess.run")
    def test_headless_receipt_must_be_current_unique_and_backed_by_edit(self, run):
        self.private_headless()
        for reply in (self.keyboard_reply(id=2), self.keyboard_reply(id=True),
                      self.keyboard_reply(id=1, ready=True),
                      subprocess.CompletedProcess([], 0, "not-json\n"),
                      subprocess.TimeoutExpired(["helper"], 5),
                      self.keyboard_reply(id=1)):
            with self.subTest(reply=reply):
                run.reset_mock(side_effect=True)
                if isinstance(reply, subprocess.TimeoutExpired):
                    run.side_effect = reply
                else:
                    run.return_value = reply
                draft = _Draft(self.session, self.proc)
                with self.assertRaises((RuntimeError, TimeoutError)):
                    draft.verify()
                with self.assertRaises(RuntimeError):
                    draft.verify()  # must not retry a request whose outcome is uncertain
                run.assert_called_once()

    @patch("recovery_editor.subprocess.run")
    def test_headless_never_uses_a_fallback_switch_shortcut(self, run):
        self.private_headless()
        with self.assertRaises(RuntimeError):
            self.draft.verify(recovery=True)
        run.assert_not_called()

    def test_no_key_on_lost_focus_or_unexpected_editor(self):
        for change in (dict(title=_title(43, 0, True)), dict(title=_title(42, 0, False)),
                       dict(title=_title(42, 1, True)), dict(app_id="different"),
                       dict(minimized=True), dict(workspace=2), dict(width=0)):
            with self.subTest(change=change):
                self.windows = [dict(self.window, **change)]
                with self.assertRaises(TimeoutError):
                    self.draft.verify()
        self.windows = [self.window, dict(self.window)]
        with self.assertRaises(TimeoutError):
            self.draft.verify()
        self.assertFalse(self.sent)

    def test_lost_receipt_fails_without_retrying_the_key(self):
        with self.assertRaises(TimeoutError):
            self.draft.verify()
        self.assertEqual(self.sent, ["1"])

    def test_editor_exit_cannot_pass_with_residual_window(self):
        self.proc.poll.return_value = 0
        with self.assertRaises(RuntimeError):
            self.draft.verify()
        self.assertFalse(self.sent)

    def test_unrelated_foreground_window_does_not_authorize_a_switch(self):
        self.windows.append(dict(self.window, id=2, app_id="other", title="unrelated"))
        self.window.update(focused=False, title=_title(42, 0, False))
        with self.assertRaises(TimeoutError):
            self.draft.verify(recovery=True)
        self.assertFalse(self.sent)

    def test_switch_only_from_recovery_then_require_new_edit(self):
        recovery = dict(self.window, id=2, app_id="recovery", title="마시멜로 복구 — Recovery")
        self.window.update(focused=False, title=_title(42, 0, False))
        self.windows.append(recovery)

        def send(_, key):
            self.sent.append(key)
            if key == "Super_L+Alt_L+Tab":
                recovery.update(focused=False, id=1)
                self.window.update(focused=True, id=2, title=_title(42, 0, True))
            else:
                self.window.update(title=_title(42, 1, True))

        self.session.display._send.side_effect = send
        with self.assertRaises(TimeoutError):
            self.draft.verify()
        self.draft.verify(recovery=True)
        self.assertEqual(self.sent, ["Super_L+Alt_L+Tab", "1"])


if __name__ == "__main__":
    unittest.main()
