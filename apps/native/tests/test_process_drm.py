import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import process_drm as drm
from apps.native.process_drm import parse_fdinfo, compare_clients, sample_client_gpu, scan_clients


def fdinfo(driver='i915', client=4, extra='drm-engine-render: 100000000 ns\ndrm-resident-local0: 64 KiB\n'):
    return f'pos: 0\ndrm-driver: {driver}\ndrm-pdev: 0000:01:00.0\ndrm-client-id: {client}\n' + extra


def fixture(root, pid=42):
    p = root / str(pid); p.mkdir(); (p/'fdinfo').mkdir()
    fields = ['S'] + ['0']*21; fields[19]='123'; fields[21]='1'
    (p/'stat').write_text(f'{pid} (worker) ' + ' '.join(fields))
    (p/'status').write_text('Uid:\t'+'\t'.join([str(os.getuid())]*4)+'\n')
    st=p.stat()
    return p, dict(pid=pid, uid=os.getuid(), startTicks=123, name='worker', device=st.st_dev, inode=st.st_ino)


class DrmTests(unittest.TestCase):
    def test_non_drm_fdinfo_skips_line_splitting(self):
        class Ordinary(str):
            def splitlines(self):
                raise AssertionError('non-DRM record split unnecessarily')
        with patch.object(drm, 'pci_key', side_effect=AssertionError('no PCI field')):
            self.assertIsNone(drm.parse_fdinfo(Ordinary('pos: 0\nflags: 0100002\nino: 43\n')))
        # A substring in a non-DRM field must not invent a client.
        self.assertIsNone(drm.parse_fdinfo('note: drm-driver: i915\n'))

    def test_client_identity_key_computed_once_per_row(self):
        a = drm.parse_fdinfo('drm-driver: i915\ndrm-pdev: 0000:01:00.0\ndrm-client-id: 4\n'
                             + ''.join(f'drm-engine-render{i}: 100000000 ns\n' for i in range(8)))
        b = dict(a, time={name: 200000000 for name in a['time']})
        a.update(stamp=1_000_000_000, fds={3, 4})
        b.update(stamp=2_000_000_000, fds={4, 5})
        with patch.object(drm, '_key', wraps=drm._key) as key:
            result = drm.compare_clients([a], [b])
        self.assertEqual([v['percent'] for v in result[0]['engines']], [10.] * 8)
        self.assertLessEqual(key.call_count, 3)
        b['fds'] = {9}
        self.assertTrue(all(v['percent'] is None for v in drm.compare_clients([a], [b])[0]['engines']))

    def test_i915_time_capacity_and_resident(self):
        a=parse_fdinfo(fdinfo(extra='drm-engine-render: 100000000 ns\ndrm-engine-capacity-render: 2\n'))
        b=parse_fdinfo(fdinfo(extra='drm-engine-render: 500000000 ns\ndrm-engine-capacity-render: 2\ndrm-resident-local0: 64 KiB\n'))
        a['stamp']=1_000_000_000; b['stamp']=2_000_000_000
        a['fds']={3}; b['fds']={3}
        row=compare_clients([a],[b])[0]
        self.assertEqual(row['engines'], [{'name':'render','percent':20.0}])
        self.assertEqual(row['memory'], [{'region':'local0','bytes':65536}])
        self.assertNotIn('client', row)

    def test_xe_cycles_capacity_and_zero(self):
        def make(busy,total,stamp):
            x=parse_fdinfo(fdinfo('xe',extra=f'drm-cycles-ccs: {busy}\ndrm-total-cycles-ccs: {total}\ndrm-engine-capacity-ccs: 4\ndrm-resident-vram0: 2 MiB\n'))
            x.update(stamp=stamp,fds={5});return x
        a,b=make(100,1000,1_000_000_000),make(500,1200,2_000_000_000)
        self.assertEqual(compare_clients([a],[b])[0]['engines'][0]['percent'],50.)
        self.assertEqual(compare_clients([a],[make(100,1200,2_000_000_000)])[0]['engines'][0]['percent'],0.)
        self.assertEqual(compare_clients([a],[b])[0]['memory'][0]['bytes'],2*1048576)

    def test_unknown_regression_reuse_and_capacity(self):
        a=parse_fdinfo(fdinfo()); a.update(stamp=1_000_000_000,fds={3})
        for extra,fd,stamp in [('drm-engine-render: 1 ns\n',3,2_000_000_000),('drm-engine-render: 900000000 ns\n',4,2_000_000_000),('drm-engine-render: 900000000 ns\n',3,1_000_000_001),('drm-engine-render: 900000000 ns\ndrm-engine-capacity-render: 2\n',3,2_000_000_000)]:
            b=parse_fdinfo(fdinfo(extra=extra)); b.update(stamp=stamp,fds={fd})
            self.assertIsNone(compare_clients([a],[b])[0]['engines'][0]['percent'])

    def test_bad_fields_and_memory_alias(self):
        self.assertIsNone(parse_fdinfo('pos: 0\n'))
        self.assertIsNone(parse_fdinfo(fdinfo(extra='drm-client-id: 5\n')))
        self.assertIsNone(parse_fdinfo(fdinfo('unknown')))
        self.assertIsNone(parse_fdinfo('x'*16385))
        a=parse_fdinfo(fdinfo('amdgpu',extra='drm-memory-vram: 2 MiB\ndrm-resident-vram: 1 MiB\ndrm-resident-gtt: 3 KB\n'))
        self.assertEqual(a['memory'],{'vram':1048576})
        a=parse_fdinfo(fdinfo(extra='drm-engine-render: 3 ns\ndrm-engine-capacity-render: 0\n'))
        self.assertIsNone(a['capacity']['render'])

    def test_scan_duplicate_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p, identity=fixture(root)
            (p/'fdinfo/3').write_text(fdinfo()); (p/'fdinfo/4').write_text(fdinfo())
            (p/'fdinfo/5').symlink_to(p/'fdinfo/3')
            rows,limited=scan_clients(identity,root)
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['fds'],{3,4});self.assertTrue(limited)

    def test_identity_mismatch_and_scan_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,identity=fixture(root)
            for i in range(257): (p/'fdinfo'/str(i)).write_text('pos: 0\n')
            self.assertEqual(scan_clients(identity,root),([],True))
            self.assertEqual(sample_client_gpu(dict(identity,startTicks=124),root)['status'],'unavailable')
            self.assertEqual(sample_client_gpu(dict(identity,uid=os.getuid()+1),root)['status'],'unavailable')

    def test_complete_empty_scan_returns_without_sampling_delay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p,identity=fixture(root)
            (p/'fdinfo/3').write_text('pos: 0\n')
            before=len(os.listdir('/proc/self/fd'))
            with patch('apps.native.process_drm.scan_clients', wraps=scan_clients) as scan, \
                    patch('apps.native.process_drm.time.sleep') as wait:
                result=sample_client_gpu(identity,root)
                self.assertEqual(result, {'pid':42,'name':'worker','clients':[],'status':'empty'})
                scan.assert_called_once_with(identity,root)
                wait.assert_not_called()
            self.assertEqual(len(os.listdir('/proc/self/fd')),before)
            # A subsequent explicit refresh must observe newly opened clients.
            (p/'fdinfo/4').write_text(fdinfo())
            with patch('apps.native.process_drm.time.sleep') as wait:
                self.assertEqual(sample_client_gpu(identity,root)['status'],'ok')
                wait.assert_called_once_with(0.35)

    def test_incomplete_empty_scan_still_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p,identity=fixture(root)
            entry=p/'fdinfo/3'
            entry.write_text(fdinfo('unsupported'))
            before=len(os.listdir('/proc/self/fd'))
            with patch('apps.native.process_drm.scan_clients', wraps=scan_clients) as scan, \
                    patch('apps.native.process_drm.time.sleep', side_effect=lambda _: entry.write_text(fdinfo())) as wait:
                result=sample_client_gpu(identity,root)
            self.assertEqual(scan.call_count,2)
            wait.assert_called_once_with(0.35)
            self.assertEqual(result['status'],'limited')
            self.assertEqual(len(result['clients']),1)
            self.assertIsNone(result['clients'][0]['engines'][0]['percent'])
            self.assertEqual(len(os.listdir('/proc/self/fd')),before)

    def test_sample_real_fixture_and_disappearance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,identity=fixture(root)
            (p/'fdinfo/3').write_text(fdinfo())
            now = [1_000_000_000]

            def advance(_):
                (p/'fdinfo/3').write_text(fdinfo(extra='drm-engine-render: 200000000 ns\n'))
                now[0] += 1_000_000_000

            with patch('apps.native.process_drm.time.sleep', side_effect=advance), patch('apps.native.process_drm._observation_clock', side_effect=lambda: now[0]):
                result=sample_client_gpu(identity,root)
            self.assertEqual(result['status'],'ok');self.assertEqual(result['clients'][0]['engines'][0]['percent'],10.)
            with patch('apps.native.process_drm.time.sleep', side_effect=lambda _: (p/'stat').unlink()):
                self.assertEqual(sample_client_gpu(identity,root)['status'],'unavailable')


class DrmObservationClockTests(unittest.TestCase):
    def setUp(self):
        from apps.native import process_drm as drm
        self.drm = drm
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.proc, self.identity = fixture(self.root)
        self.entry = self.proc / 'fdinfo/3'
        self.entry.write_text(fdinfo())
        self.now = 1_000_000_000

    def clock(self, clock_id):
        self.assertEqual(clock_id, self.drm.time.CLOCK_BOOTTIME)
        return self.now

    def test_suspend_gap_rejects_both_time_and_cycle_utilization(self):
        for driver, first, second in (
                ('i915', 'drm-engine-render: 100000000 ns\n', 'drm-engine-render: 200000000 ns\n'),
                ('xe', 'drm-cycles-render: 100\ndrm-total-cycles-render: 1000\n',
                 'drm-cycles-render: 200\ndrm-total-cycles-render: 1200\n')):
            with self.subTest(driver=driver):
                self.now = 1_000_000_000
                self.entry.write_text(fdinfo(driver, extra=first))

                def resume(_):
                    self.now += 60_000_000_000
                    self.entry.write_text(fdinfo(driver, extra=second + 'drm-resident-local0: 64 KiB\n'))

                with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
                     patch.object(self.drm.time, 'monotonic_ns', side_effect=[1_000_000_000, 2_000_000_000]), \
                     patch.object(self.drm.time, 'sleep', side_effect=resume):
                    result = sample_client_gpu(self.identity, self.root)
                self.assertEqual(result['status'], 'ok')
                self.assertIsNone(result['clients'][0]['engines'][0]['percent'])
                self.assertEqual(result['clients'][0]['memory'], [{'region': 'local0', 'bytes': 65536}])

    def test_late_read_is_not_admitted_and_not_reported_empty(self):
        read = self.drm._bounded_read

        def delayed(directory, name, limit):
            data = read(directory, name, limit)
            if name == '3':
                self.now += 1_000_000_000
            return data

        with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
             patch.object(self.drm, '_bounded_read', side_effect=delayed):
            self.assertEqual(scan_clients(self.identity, self.root), ([], True))

    def test_initial_identity_verification_consumes_scan_budget(self):
        verify = self.drm._verify

        def delayed(*args):
            verify(*args)
            self.now += 1_000_000_000

        with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
             patch.object(self.drm, '_verify', side_effect=delayed), \
             patch.object(self.drm, 'parse_fdinfo', wraps=parse_fdinfo) as parse:
            self.assertEqual(scan_clients(self.identity, self.root), ([], True))
            parse.assert_not_called()

    def test_late_final_identity_verification_marks_scan_limited(self):
        verify = self.drm._verify
        count = 0

        def delayed(*args):
            nonlocal count
            verify(*args)
            count += 1
            if count == 2:
                self.now += 1_000_000_000

        with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
             patch.object(self.drm, '_verify', side_effect=delayed):
            rows, limited = scan_clients(self.identity, self.root)
        self.assertEqual(count, 2)
        self.assertTrue(limited)
        self.assertEqual(len(rows), 1)

    def test_parse_cost_does_not_shift_observation_timestamp(self):
        def delayed(text):
            self.now += 100_000_000
            return parse_fdinfo(text)

        with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
             patch.object(self.drm.time, 'monotonic_ns', side_effect=lambda: self.now), \
             patch.object(self.drm, 'parse_fdinfo', side_effect=delayed):
            rows, limited = scan_clients(self.identity, self.root)
        self.assertFalse(limited)
        self.assertEqual(rows[0]['stamp'], 1_000_000_000)

    def test_late_row_preserves_only_earlier_timely_clients(self):
        (self.proc / 'fdinfo/4').write_text(fdinfo(client=8))
        read = self.drm._bounded_read
        count = 0

        def delayed(directory, name, limit):
            nonlocal count
            data = read(directory, name, limit)
            if name in ('3', '4'):
                count += 1
                if count == 2:
                    self.now += 1_000_000_000
            return data

        with patch.object(self.drm.time, 'clock_gettime_ns', side_effect=self.clock), \
             patch.object(self.drm, '_bounded_read', side_effect=delayed):
            rows, limited = scan_clients(self.identity, self.root)
        self.assertTrue(limited)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['stamp'], 1_000_000_000)


class DrmParserFastPathTests(unittest.TestCase):
    def test_decimal_and_unit_boundaries_keep_unknown_fields(self):
        maximum = str(drm.MAX_COUNTER)
        over = str(drm.MAX_COUNTER + 1)
        raw = fdinfo('amdgpu', extra=(
            f'drm-engine-max: {maximum} ns\n'
            f'drm-engine-over: {over} ns\n'
            'drm-engine-space: 12\u2003ns\n'
            'drm-engine-unicode: １２ ns\n'
            'drm-cycles-unicode: ١٢\n'
            'drm-total-cycles-long: 000000000000000000000\n'
            'drm-engine-capacity-valid: 256\n'
            'drm-engine-capacity-over: 257\n'
            'drm-memory-vram: 1 MiB\n'
            'drm-resident-vram: 9007199254740992\n'
            'drm-resident-valid: 9007199254740991\n'))
        row = parse_fdinfo(raw)
        self.assertEqual(row['time'], {'max': drm.MAX_COUNTER, 'over': None,
                                      'space': 12, 'unicode': None})
        self.assertEqual(row['cycles'], {'unicode': None})
        self.assertEqual(row['total'], {'long': None})
        self.assertEqual(row['capacity'], {'valid': 256, 'over': None})
        self.assertEqual(row['memory'], {'valid': drm.MAX_BYTES})
        self.assertIsNone(parse_fdinfo(fdinfo(client='１２')))
        self.assertIsNone(parse_fdinfo(fdinfo(client=over)))

    def test_engine_counters_do_not_repeat_decimal_validation(self):
        raw = fdinfo(extra=''.join(f'drm-engine-e{i}: {i} ns\n' for i in range(32)))
        with patch.object(drm, '_uint', wraps=drm._uint) as uint:
            result = parse_fdinfo(raw)
        self.assertEqual(result['time'], {f'e{i}':i for i in range(32)})
        uint.assert_called_once_with('4')
