# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import measurement as m
from apps.compat.core import CompatError

ROLLUP = "Rss: 100 kB\nPss: 60 kB\nPrivate_Clean: 10 kB\nPrivate_Dirty: 20 kB\nSwapPss: 5 kB\n"


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.uid = os.getuid()
        self.addCleanup(patch.stopall)
        patch("apps.compat.measurement.caller_uid", return_value=self.uid).start()
        self.make_process(123)
        self.make_process(456)

    def make_process(self, pid, start=100, cpu=10):
        folder = self.root / str(pid)
        folder.mkdir(exist_ok=True)
        (folder / "status").write_text(f"Tgid:\t{pid}\nUid:\t" + "\t".join([str(self.uid)] * 4) + "\n")
        self.write_stat(pid, start, cpu)
        (folder / "smaps_rollup").write_text(ROLLUP)
        return folder

    def write_stat(self, pid, start=100, cpu=10, state="S"):
        fields = ["0"] * 22
        fields[0] = state
        fields[1] = "1"
        fields[11] = str(cpu)
        fields[17] = "1"
        fields[19] = str(start)
        fields[21] = "25"
        (self.root / str(pid) / "stat").write_text(f"{pid} (weird ) name) " + " ".join(fields) + "\n")

    def snap(self, pids=(123, 456)):
        return m.snapshot(pids, root=self.root)

    def timed(self, change=lambda i: None, duration=4, interval=2):
        now = [0]
        calls = [0]
        def sleep(delta):
            now[0] += delta
            calls[0] += 1
            change(calls[0])
        return m.measure([123, 456], duration, interval, root=self.root,
                         clock=lambda: now[0], sleep=sleep, boot_clock=lambda: now[0])

    def test_pss_and_optional_swap(self):
        result = self.snap()
        self.assertEqual(result["aggregate"]["pss_bytes"], 120 * 1024)
        self.assertEqual(result["aggregate"]["rss_bytes"], 200 * 1024)
        self.assertEqual(result["aggregate"]["swap_pss_bytes"], 10 * 1024)
        (self.root / "456" / "smaps_rollup").write_text(ROLLUP.split("SwapPss")[0])
        self.assertIsNone(self.snap()["aggregate"]["swap_pss_bytes"])

    def test_strict_rollup(self):
        for raw in (ROLLUP + "Pss: 60 kB\n", ROLLUP.replace("60 kB", "-1 kB"),
                    ROLLUP.replace("60 kB", "101 kB"), ROLLUP.replace("60 kB", "60 MB"),
                    ROLLUP.replace("60 kB", "9999999999999999999 kB"),
                    ROLLUP.replace("Private_Dirty: 20 kB\n", "")):
            self.assertIsNone(m.parse_rollup(raw))

    def test_partial_never_sums_remaining_processes(self):
        (self.root / "456" / "smaps_rollup").unlink()
        result = self.snap()
        self.assertIsNone(result["aggregate"])
        self.assertEqual(result["processes"][0]["status"], "observed")
        self.assertEqual(result["processes"][1]["status"], "unavailable")

    def test_thread_id_and_mixed_uid_refused(self):
        path = self.root / "123" / "status"
        path.write_text(f"Tgid: 999\nUid: " + " ".join([str(self.uid)] * 4))
        with self.assertRaises(CompatError):
            self.snap()
        path.write_text(f"Tgid: 123\nUid: {self.uid} {self.uid} {self.uid} {self.uid + 1}\n")
        with self.assertRaises(CompatError):
            self.snap()

    def test_non_ascii_process_name_does_not_hide_valid_identity(self):
        path = self.root / "123" / "status"
        path.write_bytes(b"Name:\t\xff\n" + path.read_bytes())
        self.assertEqual(self.snap()["status"], "complete-observation")
        path.write_bytes(path.read_bytes().replace(b"Tgid:\t123", b"Tgid:\t12\xff"))
        with self.assertRaises(CompatError):
            self.snap()

    def test_zombie_refused(self):
        self.write_stat(123, state="Z")
        with self.assertRaises(CompatError):
            self.snap()

    def test_symlink_and_fifo_not_read(self):
        path = self.root / "123" / "smaps_rollup"
        path.unlink()
        path.symlink_to(self.root / "456" / "smaps_rollup")
        self.assertIsNone(self.snap()["aggregate"])
        path.unlink()
        os.mkfifo(path)
        self.assertIsNone(self.snap()["aggregate"])

    def test_directory_link_refused(self):
        (self.root / "789").symlink_to(self.root / "123")
        with self.assertRaises(CompatError):
            self.snap([789])

    def test_pid_and_interval_limits(self):
        for pids in ([], [True], [1], [123, 123], list(range(2, 20))):
            with self.assertRaises(CompatError):
                self.snap(pids)
        for duration, interval in ((1, 1), (601, 1), (120, 1), (5, 2), (10, 0), (True, 1)):
            with self.assertRaises(CompatError):
                m.validate_interval(duration, interval)

    def test_peak_and_cpu_delta(self):
        def change(i):
            self.write_stat(123, cpu=10 + i * 5)
            self.write_stat(456, cpu=10 + i * 10)
            (self.root / "123" / "smaps_rollup").write_text(ROLLUP.replace("60 kB", "80 kB" if i == 1 else "70 kB"))
        result = self.timed(change)
        self.assertEqual(result["status"], "completed-observations")
        self.assertEqual(result["complete_samples"], 3)
        self.assertEqual(result["sampled_peak_pss_bytes"], 140 * 1024)
        self.assertEqual(result["cpu_seconds"], 30 / os.sysconf("SC_CLK_TCK"))
        self.assertFalse(result["true_peak_verified"])

    def test_pid_reuse_and_exit_discard(self):
        def change(i):
            self.write_stat(456, start=200)
        result = self.timed(change)
        self.assertEqual(result["status"], "process-set-incomplete")
        self.assertIsNone(result["sampled_peak_pss_bytes"])
        self.assertIsNone(result["cpu_seconds"])

    def test_directory_replacement_discards(self):
        def change(i):
            (self.root / "456").rename(self.root / "old")
            self.make_process(456)
        result = self.timed(change)
        self.assertEqual(result["status"], "process-set-incomplete")

    def test_counter_regression_discards(self):
        result = self.timed(lambda _: self.write_stat(123, cpu=2))
        self.assertEqual(result["status"], "counter-regressed")
        self.assertIsNone(result["cpu_seconds"])

    def test_suspend_before_next_sample_discards_measurement(self):
        now = [0]
        boot = [0]
        def sleep(delta):
            now[0] += delta
            boot[0] += delta + 30
        with patch("apps.compat.measurement.group_sample", wraps=m.group_sample) as sample:
            result = m.measure([123], 4, 2, root=self.root, clock=lambda: now[0],
                               boot_clock=lambda: boot[0], sleep=sleep)
        self.assertEqual(result["status"], "suspend-or-clock-discontinuity")
        self.assertEqual(result["complete_samples"], 1)
        self.assertIsNone(result["cpu_seconds"])
        self.assertEqual(sample.call_count, 1)

    def test_suspend_during_sample_discards_observation(self):
        boot = [0]
        original = m.group_sample
        def sample(*args):
            result = original(*args)
            boot[0] += 30
            return result
        with patch("apps.compat.measurement.group_sample", side_effect=sample):
            result = m.measure([123], 4, 2, root=self.root, clock=lambda: 0,
                               boot_clock=lambda: boot[0])
        self.assertEqual(result["status"], "suspend-or-clock-discontinuity")
        self.assertEqual(result["complete_samples"], 0)
        self.assertIsNone(result["sampled_peak_pss_bytes"])

    def test_late_sample_no_catchup(self):
        now = [0]
        def sleep(delta):
            now[0] += delta + 2
        result = m.measure([123], 4, 2, root=self.root, clock=lambda: now[0], sleep=sleep, boot_clock=lambda: now[0])
        self.assertEqual(result["status"], "sampling-deadline-missed")
        self.assertEqual(result["complete_samples"], 1)

    def test_cli_json_and_no_background(self):
        with patch("apps.compat.measurement.snapshot", return_value=self.snap()), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(m.main(["snapshot", "--pid", "123", "--pid", "456"]), 0)
            self.assertEqual(json.loads(out.getvalue())["aggregate"]["pss_bytes"], 120 * 1024)

    def test_real_child_exit_invalidates_measurement(self):
        if not Path("/proc/self/smaps_rollup").exists():
            self.skipTest("kernel lacks rollup")
        with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            now = [0]
            def sleep(delta):
                now[0] += delta
                child.stdin.close()
                child.wait(timeout=5)
            result = m.measure([child.pid], 2, 1, clock=lambda: now[0], sleep=sleep, boot_clock=lambda: now[0])
            self.assertEqual(result["status"], "process-set-incomplete")
            self.assertEqual(result["complete_samples"], 1)
            self.assertIsNone(result["sampled_peak_pss_bytes"])

    def test_real_self_proc_snapshot(self):
        if not Path("/proc/self/smaps_rollup").exists():
            self.skipTest("kernel lacks rollup")
        result = m.snapshot([os.getpid()])
        self.assertEqual(result["status"], "complete-observation")
        self.assertGreater(result["aggregate"]["pss_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
