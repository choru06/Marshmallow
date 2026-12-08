"""Disk and network rates use their own observation time, including suspend."""
from pathlib import Path
import unittest
from unittest.mock import call, patch
from apps.native import process_io as io
from apps.native.tests.test_process_io import HEADER, net


class IoClockTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.disk = 100
        self.net = 1000
        self.net_delay = 0.0
        self.disk_delay = 0.0
        self.sampler = io.IoSampler()
        self.enterContext(patch.object(io, '_read', side_effect=self.read))
        self.clock = self.enterContext(patch.object(io.time, 'clock_gettime', side_effect=lambda _: self.now))

    def read(self, path):
        if path.name == 'diskstats':
            self.now += self.disk_delay
            return f'8 0 sda 1 0 {self.disk} 0 2 0 {self.disk} 0 0 0 0\n'
        self.now += self.net_delay
        return HEADER + net(self.net, self.net)

    def sample(self, clock=None):
        args = () if clock is None else (clock,)
        return self.sampler(Path('/fixture'), *args)

    def advance(self, seconds):
        self.now += seconds
        self.disk += 20
        self.net += 400

    def test_network_delay_does_not_dilute_disk_rate(self):
        self.sample(lambda: self.now)
        self.advance(1)
        self.net_delay = 3
        result = self.sample(lambda: self.now)
        self.assertEqual(result['disk']['devices'][0]['first'], 10240.0)
        self.assertEqual(result['network']['devices'][0]['first'], 100.0)

    def test_disk_delay_changes_both_intervals_as_observed(self):
        self.net_delay = 2
        self.sample(lambda: self.now)
        self.advance(1)
        self.disk_delay = 1
        self.net_delay = 0
        result = self.sample(lambda: self.now)
        self.assertEqual(result['disk']['devices'][0]['first'], 2560.0)
        self.assertEqual(result['network']['devices'][0]['first'], 200.0)

    def test_suspend_invalidates_old_rate_and_next_sample_recovers(self):
        self.sample()
        self.advance(60)
        result = self.sample()
        for domain in ('disk', 'network'):
            self.assertIsNone(result[domain]['devices'][0]['first'])
        self.advance(1)
        result = self.sample()
        self.assertEqual(result['disk']['devices'][0]['first'], 10240.0)
        self.assertEqual(result['network']['devices'][0]['first'], 400.0)
        self.assertEqual(self.clock.call_args_list, [call(io.time.CLOCK_BOOTTIME)] * 12)

    def test_clock_failure_is_unknown_until_two_valid_observations(self):
        self.sample()
        self.advance(1)
        self.clock.side_effect = OSError('clock unavailable')
        result = self.sample()
        for domain in ('disk', 'network'):
            self.assertIsNone(result[domain]['devices'][0]['first'])
            self.assertEqual(result[domain]['status'], 'ok')
        self.clock.side_effect = lambda _: self.now
        self.advance(1)
        result = self.sample()
        self.assertIsNone(result['disk']['devices'][0]['first'])
        self.advance(1)
        self.assertEqual(self.sample()['disk']['devices'][0]['first'], 10240.0)

    def test_network_failure_does_not_invalidate_disk_baseline(self):
        self.sample(lambda: self.now)
        self.advance(1)
        read = self.read
        with patch.object(io, '_read', side_effect=lambda p: None if p.name == 'dev' else read(p)):
            result = self.sample(lambda: self.now)
        self.assertEqual(result['network']['status'], 'unavailable')
        self.assertEqual(result['disk']['devices'][0]['first'], 10240.0)
        self.advance(1)
        result = self.sample(lambda: self.now)
        self.assertIsNone(result['network']['devices'][0]['first'])
        self.assertEqual(result['disk']['devices'][0]['first'], 10240.0)

    def test_stalled_observation_is_not_reused_as_rate_baseline(self):
        for domain in ('disk', 'network'):
            with self.subTest(domain=domain):
                self.sampler = io.IoSampler()
                self.disk_delay = self.net_delay = 0
                self.sample()
                self.advance(1)
                setattr(self, 'disk_delay' if domain == 'disk' else 'net_delay', 6.)
                result = self.sample()
                self.assertIsNone(result[domain]['devices'][0]['first'])
                self.disk_delay = self.net_delay = 0
                self.advance(1)
                self.assertIsNone(self.sample()[domain]['devices'][0]['first'])
                self.advance(1)
                self.assertIsNotNone(self.sample()[domain]['devices'][0]['first'])

    def test_clock_failure_at_read_start_invalidates_only_that_domain(self):
        self.sample()
        self.advance(1)
        with patch.object(io.time, 'clock_gettime', side_effect=[float('nan'), self.now, self.now, self.now]):
            result = self.sample()
        self.assertIsNone(result['disk']['devices'][0]['first'])
        self.assertEqual(result['network']['devices'][0]['first'], 400.)
        self.advance(1)
        result = self.sample()
        self.assertIsNone(result['disk']['devices'][0]['first'])
        self.assertEqual(result['network']['devices'][0]['first'], 400.)

    def test_backwards_clock_during_read_invalidates_observation(self):
        self.sample()
        self.advance(1)
        with patch.object(io.time, 'clock_gettime', side_effect=[self.now + 1, self.now, self.now, self.now]):
            self.assertIsNone(self.sample()['disk']['devices'][0]['first'])
        self.advance(1)
        self.assertIsNone(self.sample()['disk']['devices'][0]['first'])
