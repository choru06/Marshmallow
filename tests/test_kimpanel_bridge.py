"""Protocol logic tests without a session bus or input method."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))
import kimpanel_bridge as panel


class KimpanelProtocolTests(unittest.TestCase):
    def test_command_lines_bound_records_not_read_chunks(self):
        valid = b'{"action":"select","revision":4,"index":0}'
        limit = panel.MAX_COMMAND_BYTES
        for size in (0, 1, limit - 1, limit, limit + 1, limit * 3):
            raw = b"x" * size + b"\n" + valid + b"\n"
            expected = ([b"x" * size] if size <= limit else []) + [valid]
            for chunk_size in (1, 17, 4096, limit, len(raw)):
                with self.subTest(size=size, chunk_size=chunk_size):
                    decoder = panel.CommandLines()
                    actual = []
                    for i in range(0, len(raw), chunk_size):
                        actual.extend(decoder.feed(raw[i:i+chunk_size]))
                        self.assertLessEqual(len(decoder.buffer), limit)
                    self.assertEqual(actual, expected)

    def test_overlong_suffix_is_never_reinterpreted_as_a_command(self):
        valid = b'{"action":"select","revision":4,"index":0}'
        lines = panel.CommandLines()
        self.assertEqual(list(lines.feed(b"x" * panel.MAX_COMMAND_BYTES)), [])
        self.assertEqual(list(lines.feed(b"x")), [])
        self.assertTrue(lines.discarding)
        self.assertEqual(list(lines.feed(valid + b"\n" + valid[:9])), [])
        self.assertFalse(lines.discarding)
        self.assertEqual(list(lines.feed(valid[9:] + b"\n")), [valid])
        # LF alone frames records; CR within a record is not a delimiter.
        self.assertEqual(list(lines.feed(b"a\rb\n\n")), [b"a\rb", b""])

    def test_bounded_rows_preserve_original_indices(self):
        self.assertEqual(panel.candidate_rows([""], []), [])
        rows = panel.candidate_rows(["", "1"] + ["2"] * 40, ["aux", "한글"] + ["x" * 300] * 40)
        self.assertEqual(len(rows), 32)
        self.assertEqual(rows[1], {"index": 1, "label": "1", "text": "한글"})
        self.assertEqual(len(rows[-1]["text"]), 256)

    def test_candidate_iteration_stops_at_display_cap(self):
        class BoundedInput:
            def __init__(self):
                self.read = 0

            def __len__(self):
                return 100000

            def __iter__(self):
                for index in range(len(self)):
                    self.read += 1
                    if self.read > panel.MAX_CANDIDATES:
                        raise AssertionError("candidate outside the display cap was read")
                    yield str(index)

        labels, texts = BoundedInput(), BoundedInput()
        rows = panel.candidate_rows(labels, texts)
        self.assertEqual(len(rows), panel.MAX_CANDIDATES)
        self.assertEqual(labels.read, panel.MAX_CANDIDATES)
        self.assertEqual(texts.read, panel.MAX_CANDIDATES)
        self.assertEqual(rows[-1], {"index": 31, "label": "31", "text": "31"})
        self.assertEqual(panel.candidate_rows(BoundedInput(), []), [])

    def test_bounded_text_keeps_emoji_and_jamo_clusters_whole(self):
        family = "\U0001F468‍\U0001F469‍\U0001F467"
        self.assertEqual(panel.bounded("a" * 253 + family), "a" * 253)
        self.assertEqual(panel.bounded("a" * 254 + "❤️"), "a" * 254 + "❤️")
        self.assertEqual(panel.bounded("a" * 255 + "❤️"), "a" * 255)
        self.assertEqual(panel.bounded("a" * 255 + "한"), "a" * 255)
        self.assertEqual(panel.bounded("a" * 255 + "\U0001F44D\U0001F3FD"), "a" * 255)
        self.assertEqual(panel.bounded("한" * 300), "한" * 256)
        self.assertEqual(panel.bounded("한", 2), "")

    def test_only_visible_current_candidate_can_be_selected(self):
        rows = panel.candidate_rows(["", "1"], ["aux", "한"])
        payload = {"action": "select", "revision": 4, "index": 1}
        self.assertTrue(panel.valid_action(payload, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action(payload, 5, True, rows, False, False))
        self.assertFalse(panel.valid_action(payload, 4, False, rows, False, False))
        self.assertFalse(panel.valid_action({**payload, "index": 0}, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action({**payload, "index": True}, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action({"action": "Exit", "revision": 4}, 4, True, rows, True, True))
        self.assertTrue(panel.valid_action({"action": "next", "revision": 4}, 4, True, rows, False, True))

    def test_page_and_selection_commands_consume_revision_before_dispatch(self):
        for action in ("prev", "next", "select"):
            with self.subTest(action=action):
                rows = panel.candidate_rows(["1"], ["한"])
                state = {"revision": 4, "lookup": True, "rows": rows, "cursor": 0,
                         "previous": True, "following": True}
                payload = {"action": action, "revision": 4, "index": 0}
                self.assertEqual(panel.consume_lookup_action(payload, state), action)
                self.assertEqual(state["revision"], 5)
                self.assertEqual(state["rows"], [])
                self.assertFalse(state["previous"])
                self.assertFalse(state["following"])
                self.assertEqual(state["lookup"], action != "select")
                self.assertIsNone(panel.consume_lookup_action(payload, state))
                self.assertIsNone(panel.consume_lookup_action({**payload, "revision": 5}, state))

    def test_status_label(self):
        self.assertEqual(panel.method_label("/Fcitx/im:Hangul:icon:description:menu,label=한"), "한")
        self.assertEqual(panel.method_label("/Fcitx/im:English:icon::menu"), "English")
        self.assertEqual(panel.method_label("/Fcitx/other:Other"), "")

    def test_utf16_budget_for_supplementary_characters(self):
        for char in ('😀', '𠀀'):
            with self.subTest(char=char):
                self.assertEqual(panel.bounded(char * 129), char * 128)
                self.assertEqual(panel.bounded('한' * 255 + char), '한' * 255)
                self.assertEqual(panel.bounded('한' * 254 + char), '한' * 254 + char)

    def test_utf16_boundary_preserves_existing_cluster_rules(self):
        for cluster in ('👨‍👩‍👧', '👍🏽', '❤️', '한'):
            with self.subTest(cluster=cluster):
                units = len(cluster.encode('utf-16-le')) // 2
                prefix = '한' * (256 - units)
                self.assertEqual(panel.bounded(prefix + cluster + 'x'), prefix + cluster)
                self.assertEqual(panel.bounded(prefix + '한' + cluster), prefix + '한')

    def test_utf16_boundary_protects_flags_marks_tags_and_hangul_sequences(self):
        clusters = ("🇰🇷", "कि", "1\ufe0f\u20e3", "漢\U000e0100",
                    "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",
                    "ᄒ하", "각", "ᄀ가", "ﾊﾞ", "x\u200c", "\r\n")
        for cluster in clusters:
            units = len(cluster.encode("utf-16-le")) // 2
            for limit in range(1, units):
                with self.subTest(cluster=cluster, limit=limit):
                    self.assertEqual(panel.bounded("a" + cluster + "z", 1 + limit), "a")
            self.assertEqual(panel.bounded("a" + cluster + "z", 1 + units), "a" + cluster)

    def test_regional_indicators_are_paired_not_one_unbounded_cluster(self):
        flags = "🇰🇷🇯🇵🇺🇸"
        for maximum in range(13):
            with self.subTest(maximum=maximum):
                self.assertEqual(panel.bounded(flags, maximum), flags[:2 * (maximum // 4)])
        # A standalone medial Jamo is not a continuation of an ASCII label.
        self.assertEqual(panel.bounded("aᅡ", 1), "a")

    def test_method_label_does_not_cut_before_bounded_sees_continuation(self):
        prefix = "/Fcitx/im:Emoji:icon:description:menu,label="
        self.assertEqual(panel.method_label(prefix + "a" * 23 + "❤️"), "a" * 23)
        self.assertEqual(panel.method_label(prefix + "a" * 22 + "कि"), "a" * 22 + "कि")
        self.assertEqual(panel.method_label(prefix + "a" * 21 + "🇰🇷"), "a" * 21)
        self.assertEqual(panel.method_label(prefix + "a" * 23 + "❤️,other=1"), "a" * 23)

    def test_candidate_fields_fit_qml_limits_without_losing_indices(self):
        rows = panel.candidate_rows(['😀' * 11, '2'], ['𠀀' * 129, '한글'])
        for row in rows:
            self.assertLessEqual(len(row['label'].encode('utf-16-le')) // 2, 20)
            self.assertLessEqual(len(row['text'].encode('utf-16-le')) // 2, 256)
        self.assertEqual(rows[0], {'index': 0, 'label': '😀' * 10, 'text': '𠀀' * 128})
        self.assertEqual(rows[1], {'index': 1, 'label': '2', 'text': '한글'})
        self.assertTrue(panel.valid_action({'action': 'select', 'revision': 1, 'index': 1}, 1, True, rows, False, False))

    def test_method_label_fits_qml_limit(self):
        self.assertEqual(panel.method_label('/Fcitx/im:Emoji:icon:description:menu,label=' + '😀' * 13), '😀' * 12)


class OwnerBridgeTests(unittest.TestCase):
    """Exercise run() with bus/GLib doubles; no session service is started."""
    def exercise(self, scenario, *, input_owner=":1.20"):
        from copy import deepcopy
        from types import ModuleType, SimpleNamespace
        from unittest.mock import Mock, patch

        names = {panel.FCITX: ":1.10", panel.INPUT: input_owner}
        calls, receivers, emitted, sent, idle = [], [], [], [], []
        bus = Mock()
        bus.name_has_owner.side_effect = lambda name: (calls.append(name), bool(names.get(name)))[1]

        class DBusException(Exception):
            pass

        def get_owner(name):
            calls.append(name)
            if not names.get(name):
                raise DBusException(name)
            return names[name]

        bus.get_name_owner.side_effect = get_owner
        bus.request_name.return_value = 1
        bus.add_signal_receiver.side_effect = lambda callback, **kw: receivers.append((callback, kw))
        loop = Mock()
        timer_active = False

        def start_timer(_interval, _callback):
            nonlocal timer_active
            timer_active = True
            return 101

        glib = SimpleNamespace(MainLoop=lambda: loop, timeout_add=Mock(side_effect=start_timer),
                               io_add_watch=Mock(side_effect=[102, 103]), source_remove=Mock(),
                               idle_add=idle.append, IO_IN=1, IO_HUP=2, IO_ERR=4)
        modules = {name: ModuleType(name) for name in ('dbus', 'dbus.bus', 'dbus.service',
                   'dbus.mainloop', 'dbus.mainloop.glib', 'gi', 'gi.repository')}
        dbus = modules['dbus']
        dbus.bus = modules['dbus.bus']
        dbus.service = modules['dbus.service']
        dbus.SessionBus = Mock(return_value=bus)
        dbus.DBusException = DBusException
        dbus.bus.NAME_FLAG_DO_NOT_QUEUE = 4
        dbus.bus.REQUEST_NAME_REPLY_PRIMARY_OWNER = 1

        class Object:
            def __init__(self, *_):
                bus.panel = self

        def signal(*_args, **_kwargs):
            def decorate(fn):
                def invoke(_self, *args):
                    sent.append((fn.__name__, args))
                return invoke
            return decorate

        dbus.service.Object = Object
        dbus.service.method = lambda *_a, **_kw: lambda fn: fn
        dbus.service.signal = signal
        modules['dbus.mainloop.glib'].DBusGMainLoop = Mock()
        modules['gi.repository'].GLib = glib

        def tick():
            nonlocal timer_active
            if timer_active:
                timer_active = glib.timeout_add.call_args.args[1]()
            return timer_active

        def event(signal_name, *args, sender=None):
            for callback, kw in receivers:
                if kw['signal_name'] != signal_name or ('arg0' in kw and kw['arg0'] != args[0]):
                    continue
                callback(*args, **({kw['sender_keyword']: sender} if 'sender_keyword' in kw else {}))

        def flush():
            while idle:
                idle.pop(0)()

        def command(payload):
            import json
            with patch.object(panel.os, 'read', return_value=(json.dumps(payload) + '\n').encode()):
                return glib.io_add_watch.call_args.args[2](None, glib.IO_IN)

        def run_loop():
            scenario(SimpleNamespace(names=names, calls=calls, bus=bus, loop=loop, tick=tick,
                                     glib=glib, timer_active=lambda: timer_active,
                                     event=event, sent=sent, emitted=emitted, flush=flush,
                                     command=command, receivers=receivers))

        loop.run.side_effect = run_loop
        with patch.dict(sys.modules, modules), patch.object(panel.lifecycle, 'parent_guard'), \
                patch.object(panel.lifecycle, 'stopping', False), \
                patch.object(panel.lifecycle, 'emit', side_effect=lambda value: emitted.append(deepcopy(value))), \
                patch.object(panel.os, 'set_blocking'), patch.object(sys, 'stdin', Mock(fileno=Mock(return_value=9))):
            result = panel.run()
        bus.release_name.assert_called_once_with(panel.PANEL)
        bus.close.assert_called_once()
        return result

    def test_ready_bridge_has_no_periodic_timer(self):
        def scenario(f):
            f.glib.timeout_add.assert_not_called()
            self.assertFalse(f.timer_active())
            self.assertEqual(f.sent.count(('PanelCreated2', ())), 1)
        self.assertEqual(self.exercise(scenario), 0)

    def test_late_input_owner_announces_once_and_stops_polling(self):
        def scenario(f):
            self.assertNotIn(('PanelCreated2', ()), f.sent)
            f.names[panel.INPUT] = ':1.20'
            f.event('NameOwnerChanged', panel.INPUT, '', ':1.20')
            self.assertIn(('PanelCreated2', ()), f.sent)
            before = len(f.calls)
            self.assertTrue(f.timer_active())
            self.assertFalse(f.tick())
            self.assertFalse(f.timer_active())
            self.assertEqual(len(f.calls), before)
            self.assertEqual(f.sent.count(('PanelCreated2', ())), 1)
        self.assertEqual(self.exercise(scenario, input_owner=None), 0)

    def test_both_owner_losses_quit_immediately_even_after_reacquire(self):
        for name, owner in ((panel.FCITX, ':1.10'), (panel.INPUT, ':1.20')):
            with self.subTest(name=name):
                def scenario(f):
                    # A release/reacquire can finish before the signal is
                    # dispatched. The queued loss event still ends this bridge.
                    f.event('NameOwnerChanged', name, owner, '')
                    f.loop.quit.assert_called_once()
                    self.assertFalse(f.tick())
                    self.assertEqual(f.sent.count(('PanelCreated2', ())), 1)
                self.assertEqual(self.exercise(scenario), 0)

    def test_disconnect_quits_and_suppresses_queued_state(self):
        def scenario(f):
            f.flush()
            f.event('UpdateAux', 'queued', '', sender=':1.20')
            before = len(f.emitted)
            f.bus.call_on_disconnection.assert_called_once()
            f.bus.call_on_disconnection.call_args.args[0](f.bus)
            f.loop.quit.assert_called_once()
            f.flush()
            self.assertEqual(len(f.emitted), before)
        self.assertEqual(self.exercise(scenario), 0)

    def test_new_owner_cannot_publish_before_loss_event_and_old_action_is_rejected(self):
        def scenario(f):
            f.bus.panel.SetLookupTable(['1'], ['old'], [], False, False, 0, 0, sender=':1.20')
            f.event('ShowLookupTable', True, sender=':1.20')
            f.flush()
            revision = f.emitted[-1]['state']['revision']
            f.names[panel.INPUT] = ':1.21'
            f.bus.panel.SetLookupTable(['1'], ['new'], [], False, False, 0, 0, sender=':1.21')
            f.event('UpdateAux', 'new', '', sender=':1.21')
            f.flush()
            self.assertEqual(f.emitted[-1]['state']['rows'][0]['text'], 'old')
            self.assertEqual(f.emitted[-1]['state']['aux'], '')
            self.assertFalse(f.command({'action': 'select', 'revision': revision, 'index': 0}))
            self.assertNotIn(('SelectCandidate', (0,)), f.sent)
        self.assertEqual(self.exercise(scenario), 0)

    def test_current_owner_can_select_once(self):
        def scenario(f):
            f.bus.panel.SetLookupTable(['1'], ['한글'], [], False, False, 0, 0, sender=':1.20')
            f.event('ShowLookupTable', True, sender=':1.20')
            f.flush()
            command = {'action': 'select', 'revision': f.emitted[-1]['state']['revision'], 'index': 0}
            self.assertTrue(f.command(command))
            self.assertTrue(f.command(command))
            self.assertEqual(f.sent.count(('SelectCandidate', (0,))), 1)
        self.assertEqual(self.exercise(scenario), 0)

    def test_stop_signal_wakes_real_pipe_and_restores_previous_wakeup_fd(self):
        import os
        import select
        import signal
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(sig=sig):
                glib = SimpleNamespace(io_add_watch=Mock(return_value=7), source_remove=Mock(),
                                       IO_IN=1, IO_HUP=2, IO_ERR=4)
                stop = Mock()
                old_handler = signal.signal(sig, lambda *_: None)
                reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
                old_fd = signal.set_wakeup_fd(writer)
                try:
                    with patch.object(panel.lifecycle, 'stopping', False), panel.stop_wakeup(glib, stop):
                        fd, _, callback = glib.io_add_watch.call_args.args
                        signal.raise_signal(sig)
                        self.assertEqual(select.select([fd], [], [], 1)[0], [fd])
                        self.assertTrue(callback(fd, glib.IO_IN))
                        stop.assert_called_once()
                        self.assertEqual(select.select([fd], [], [], 0)[0], [])
                    glib.source_remove.assert_called_once_with(7)
                    self.assertEqual(signal.set_wakeup_fd(writer), writer)
                    with self.assertRaises(OSError):
                        os.fstat(fd)
                finally:
                    signal.set_wakeup_fd(old_fd)
                    signal.signal(sig, old_handler)
                    os.close(reader)
                    os.close(writer)

    def test_stop_wakeup_setup_failure_restores_fd(self):
        import os
        import signal
        from types import SimpleNamespace
        from unittest.mock import Mock

        reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        old = signal.set_wakeup_fd(writer)
        before = len(os.listdir('/proc/self/fd'))
        try:
            glib = SimpleNamespace(io_add_watch=Mock(side_effect=RuntimeError('injected')),
                                   source_remove=Mock(), IO_IN=1, IO_HUP=2, IO_ERR=4)
            with self.assertRaisesRegex(RuntimeError, 'injected'):
                with panel.stop_wakeup(glib, Mock()):
                    self.fail('setup unexpectedly succeeded')
            self.assertEqual(signal.set_wakeup_fd(writer), writer)
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            signal.set_wakeup_fd(old)
            os.close(reader)
            os.close(writer)

    def test_startup_timeout_and_parent_stop_still_work(self):
        from unittest.mock import Mock
        clock = Mock(side_effect=[0, 6])
        ready, stop = Mock(), Mock()
        owners = panel.InputOwners(lambda name: ':1.10' if name == panel.FCITX else None, ready, stop, clock)
        self.assertFalse(owners.tick())
        ready.assert_not_called()
        stop.assert_called_once()
        owners = panel.InputOwners(lambda _: self.fail('stop must not query bus'), ready, stop)
        self.assertFalse(owners.tick(True))
        self.assertEqual(stop.call_count, 2)


if __name__ == "__main__":
    unittest.main()
