#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Deterministic tests of the read-only soak sampler."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

import perf_probe as probe


def record(parent=0, ticks=0, start=100, rss_pages=256, threads=1, fds=2):
    return dict(parent=parent, ticks=ticks, start=start, rss_pages=rss_pages, threads=threads, fds=fds)


class ProbeTests(unittest.TestCase):
    def test_proc_stat_handles_spaces_and_parentheses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stat"
            fields = ["S"] + ["0"] * 21
            for index, value in ((1, 42), (11, 10), (12, 15), (17, 3), (19, 99), (21, 256)):
                fields[index] = str(value)
            path.write_text("100 (private name ) with spaces) " + " ".join(fields))
            self.assertEqual(probe.read_stat(path), dict(parent=42, ticks=25, threads=3, start=99, rss_pages=256))
            path.write_text("malformed")
            self.assertIsNone(probe.read_stat(path))

    def test_tree_only_includes_target_descendants(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            for pid, parent in ((100, 1), (101, 100), (102, 101), (200, 1)):
                entry = proc / str(pid)
                (entry / "fd").mkdir(parents=True)
                (entry / "fd" / "0").touch()
                fields = ["S"] + ["0"] * 21
                fields[1], fields[17], fields[19], fields[21] = str(parent), "1", str(pid), "256"
                (entry / "stat").write_text(str(pid) + " (private) " + " ".join(fields))
            (proc / "self").mkdir()
            result = probe.process_tree(100, proc)
            self.assertEqual(set(result), {100, 101, 102})
            self.assertEqual(result[101]["fds"], 1)
            self.assertEqual(probe.process_tree(999, proc), {})
            self.assertEqual(probe.process_tree(100, proc, uid=-1), {})

    def test_cpu_only_counts_unchanged_process_identity_and_rss_is_summed(self):
        previous = {10: record(ticks=100), 11: record(ticks=100)}
        current = {10: record(ticks=200, threads=4), 11: record(ticks=999, start=200), 12: record(fds=None)}
        value = probe.sample(current, previous, 5, 2, 4096, 100)
        self.assertEqual(value["cpu_percent"], 50)
        self.assertEqual(value["rss_mib"], 3)
        self.assertEqual(value["threads"], 6)
        self.assertEqual(value["children"], 2)
        self.assertIsNone(value["fds"])
        self.assertNotIn("pid", value)

    def run_collection(self, snapshots, duration=2):
        elapsed = [0]
        output = []
        sequence = iter(snapshots)
        code = probe.collect(10, duration, 1, output.append,
                             snapshot=lambda _: next(sequence), clock=lambda: elapsed[0],
                             sleep=lambda value: elapsed.__setitem__(0, elapsed[0] + value),
                             page_size=4096, clock_ticks=100)
        return code, output

    def test_collection_reports_rss_peak_and_delta(self):
        code, output = self.run_collection([{10: record(rss_pages=256)}, {10: record(rss_pages=768)},
                                            {10: record(rss_pages=512)}])
        self.assertEqual(code, 0)
        self.assertEqual(len(output), 4)
        self.assertEqual(output[-1]["rss_peak_mib"], 3)
        self.assertEqual(output[-1]["rss_delta_mib"], 1)
        self.assertEqual(output[-1]["reason"], "completed")

    def test_reused_pid_stops_without_reporting_other_process(self):
        code, output = self.run_collection([{10: record()}, {10: record(start=200)}])
        self.assertEqual(code, 1)
        self.assertEqual(output[-1]["reason"], "process-replaced")
        self.assertEqual(output[-1]["samples"], 1)
        code, output = self.run_collection([{}])
        self.assertEqual(code, 1)
        self.assertEqual(output[-1]["reason"], "process-unavailable")

    def test_cli_refuses_unbounded_or_invalid_arguments(self):
        for args in (["--pid", "0"], ["--pid", "1", "--interval", "0"],
                     ["--pid", "1", "--duration", "172801"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.main(args)


if __name__ == "__main__":
    unittest.main()
