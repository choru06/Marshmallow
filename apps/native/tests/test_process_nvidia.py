import unittest
from unittest.mock import patch
from apps.native import process_nvidia as nv
from apps.native.process_nvidia import parse_mapping, parse_pmon, sample_nvidia_process

MAP = '0, 00000000:01:00.0, GPU-12345678-1234-1234-1234-123456789abc\n'
HEADER = '# gpu pid type sm mem enc dec fb command\n# Idx # C/G % % % % MB name\n'
IDENTITY = dict(pid=42, uid=1000, name='worker', startTicks=1, device=2, inode=3)


class NvidiaProcessTests(unittest.TestCase):
    def test_unrelated_rows_do_not_allocate_field_maps(self):
        mapping = nv.parse_mapping(MAP)
        text = HEADER + ''.join(f'0 {pid} C 99 99 99 99 999 private name\n' for pid in range(100, 150))
        text += '0 42 G 50 0 - 2 512 worker\n'
        with patch.object(nv, 'dict', wraps=dict, create=True) as construct:
            result = nv.parse_pmon(text, 42, mapping)
        self.assertLessEqual(construct.call_count, 2)
        self.assertEqual(result, [{'pci': '0000:01:00.0', 'type': 'G',
                                   'metrics': {'sm': 50, 'mem': 0, 'enc': None, 'dec': 2},
                                   'framebuffer': 512, 'unit': 'MB'}])
        self.assertNotIn('private', repr(result))
        for bad in ('1 999 C 0 0 0 0 0 other\n', '0 invalid C 0 0 0 0 0 other\n', '0 999 C\n'):
            self.assertIsNone(nv.parse_pmon(text + bad, 42, mapping))

    def test_mapping(self):
        self.assertEqual(parse_mapping(MAP)[0][0], '0000:01:00.0')
        self.assertIsNone(parse_mapping(MAP+MAP))
        self.assertIsNone(parse_mapping('0, nonsense, GPU-12345678-1234-1234-1234-123456789abc'))
        self.assertIsNone(parse_mapping(MAP.replace('GPU-', 'MIG-')))

    def test_graphics_and_compute_and_privacy(self):
        rows = parse_pmon(HEADER+'0 99 C 99 99 99 99 999 secret name\n0 42 G 50 0 - 2 512 worker\n', 42, parse_mapping(MAP))
        self.assertEqual(rows, [{'pci':'0000:01:00.0','type':'G','metrics':{'sm':50,'mem':0,'enc':None,'dec':2},'framebuffer':512,'unit':'MB'}])
        self.assertNotIn('secret', repr(rows))
        self.assertEqual(parse_pmon(HEADER+'0 42 C 0 0 0 0 0 worker\n',42,parse_mapping(MAP))[0]['framebuffer'],0)

    def test_reordered_columns(self):
        text='# gpu pid type fb sm jpg command\n# Idx # C/G MiB % % name\n0 42 C+G 128 12 4 worker\n'
        row=parse_pmon(text,42,parse_mapping(MAP))[0]
        self.assertEqual((row['framebuffer'],row['unit'],row['metrics']), (128,'MiB',{'sm':12,'jpg':4}))

    def test_bad_header_duplicate_and_unknown(self):
        mapping=parse_mapping(MAP)
        self.assertIsNone(parse_pmon('0 42 G 10 20 0 0 100 worker',42,mapping))
        self.assertIsNone(parse_pmon(HEADER+'0 42 G 1 2 3 4 5 worker\n0 42 C 1 2 3 4 5 worker',42,mapping))
        self.assertIsNone(parse_pmon(HEADER+'1 42 G 1 2 3 4 5 worker',42,mapping))
        self.assertEqual(parse_pmon(HEADER+'0 42 G 101 - - - - worker',42,mapping)[0]['metrics']['sm'],None)
        self.assertEqual(parse_pmon(HEADER+'0 - - - - - - - -',42,mapping),[])
        self.assertIsNone(parse_pmon(HEADER.replace('MB name','% name')+'0 42 G 1 2 3 4 5 worker',42,mapping))

    def test_identity_and_namespace_fail_closed(self):
        with patch('apps.native.process_nvidia.initial_pid_view',return_value=False), patch('apps.native.process_nvidia._run_smi') as run:
            self.assertEqual(sample_nvidia_process(IDENTITY)['status'],'unavailable');run.assert_not_called()
        with patch('apps.native.process_nvidia.initial_pid_view',return_value=True), patch('apps.native.process_nvidia._identity_matches',return_value=False), patch('apps.native.process_nvidia._run_smi') as run:
            self.assertEqual(sample_nvidia_process(IDENTITY)['status'],'unavailable');run.assert_not_called()

    def test_query_mapping_change_and_identity_change(self):
        output=HEADER+'0 42 G 1 2 3 4 5 worker\n'
        with patch('apps.native.process_nvidia.initial_pid_view',return_value=True), patch('apps.native.process_nvidia._identity_matches',return_value=True), patch('apps.native.process_nvidia._run_smi',side_effect=[MAP,output,MAP.replace('01:00','02:00')]):
            self.assertEqual(sample_nvidia_process(IDENTITY)['status'],'unavailable')
        with patch('apps.native.process_nvidia.initial_pid_view',return_value=True), patch('apps.native.process_nvidia._identity_matches',side_effect=[True,False]), patch('apps.native.process_nvidia._run_smi',side_effect=[MAP,output,MAP]):
            self.assertEqual(sample_nvidia_process(IDENTITY)['status'],'unavailable')

    def test_success_empty_and_command_failure(self):
        for output, status in [(HEADER+'0 42 G 1 2 3 4 5 worker\n','ok'),(HEADER+'0 - - - - - - - -','empty'),(None,'unavailable')]:
            with patch('apps.native.process_nvidia.initial_pid_view',return_value=True), patch('apps.native.process_nvidia._identity_matches',return_value=True), patch('apps.native.process_nvidia._run_smi',side_effect=[MAP,output,MAP]):
                result=sample_nvidia_process(IDENTITY)
                self.assertEqual(result['status'],status)
                self.assertEqual(bool(result['devices']),status=='ok')
