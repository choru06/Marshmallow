"""Absence requires an observation from every mapped GPU, not just a header."""
import unittest
from unittest.mock import patch

from apps.native.process_nvidia import parse_mapping, parse_pmon, sample_nvidia_process

MAP = ('0, 00000000:01:00.0, GPU-12345678-1234-1234-1234-123456789abc\n'
       '2, 00000000:03:00.0, GPU-22345678-1234-1234-1234-123456789abc\n')
HEADER = '# gpu pid type sm mem enc dec fb command\n# Idx # C/G % % % % MB name\n'
EMPTY = '0 - - - - - - - -\n'
OTHER = '2 99 G 1 2 3 4 5 private command\n'
TARGET = '0 42 G 10 20 - 0 512 worker\n'
IDENTITY = dict(pid=42, uid=1000, name='worker', startTicks=1, device=2, inode=3)


class NvidiaCoverageTests(unittest.TestCase):
    def parse(self, body):
        return parse_pmon(HEADER + body, 42, parse_mapping(MAP))

    def test_header_only_and_missing_device_are_not_empty(self):
        for body in ('', EMPTY, OTHER, TARGET):
            with self.subTest(body=body):
                self.assertIsNone(self.parse(body))

    def test_complete_observation_without_target_is_empty(self):
        self.assertEqual(self.parse(EMPTY + OTHER), [])
        self.assertEqual(self.parse(EMPTY + '2 - - - - - - - -\n'), [])

    def test_complete_observation_with_target_preserves_privacy(self):
        result = self.parse(TARGET + OTHER)
        self.assertEqual(result, [{'pci': '0000:01:00.0', 'type': 'G',
                                  'metrics': {'sm': 10, 'mem': 20, 'enc': None, 'dec': 0},
                                  'framebuffer': 512, 'unit': 'MB'}])
        self.assertNotIn('private', repr(result))

    def test_empty_marker_cannot_conflict_with_process_rows(self):
        for body in (EMPTY + TARGET, TARGET + EMPTY, EMPTY + EMPTY,
                     EMPTY + '0 99 G 1 2 3 4 5 other\n',
                     '0 - G 10 - - - - -\n',
                     '0 0 G 1 2 3 4 5 unknown\n'):
            with self.subTest(body=body):
                self.assertIsNone(self.parse(body + OTHER))

    def test_sampler_reports_unavailable_and_recovers(self):
        for body, status in (('', 'unavailable'), (EMPTY, 'unavailable'),
                             (TARGET, 'unavailable'), (EMPTY + OTHER, 'empty'),
                             (TARGET + OTHER, 'ok')):
            with self.subTest(body=body), \
                    patch('apps.native.process_nvidia.initial_pid_view', return_value=True), \
                    patch('apps.native.process_nvidia._identity_matches', return_value=True), \
                    patch('apps.native.process_nvidia._run_smi', side_effect=[MAP, HEADER + body, MAP]) as run:
                result = sample_nvidia_process(IDENTITY)
                self.assertEqual(result['status'], status)
                self.assertEqual(bool(result['devices']), status == 'ok')
                self.assertEqual(run.call_count, 2 if status == 'unavailable' else 3)
