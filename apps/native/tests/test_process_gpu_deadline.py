"""NVIDIA query deadline includes launch and suspended time."""
import stat
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch
from apps.native import process_gpu as gpu

class GpuDeadlineTests(unittest.TestCase):
    def setUp(self):
        binary=MagicMock()
        binary.stat.return_value=Mock(st_uid=0,st_mode=stat.S_IFREG|0o755)
        binary.__str__.return_value=sys.executable
        self.enterContext(patch.object(gpu,'SMI',binary))
        self.clock=[10.0]
        self.enterContext(patch.object(gpu.time,'clock_gettime',side_effect=lambda _:self.clock[0]))
    def run_child(self, phase):
        real=subprocess.Popen
        children=[]
        def spawn(*args,**kwargs):
            child=real(*args,**kwargs)
            children.append(child)
            if phase=='spawn': self.clock[0]+=60
            if phase=='wait':
                original=child.wait
                def wait(*a,**kw):
                    result=original(*a,**kw)
                    self.clock[0]+=60
                    return result
                child.wait=wait
            return child
        with patch.object(gpu.subprocess,'Popen',side_effect=spawn):
            result=gpu._run_smi(('-c','print("fixture")'))
        self.assertEqual(len(children),1)
        self.assertIsNotNone(children[0].poll())
        self.assertTrue(children[0].stdout.closed)
        self.assertFalse(gpu._smi_gate.locked())
        return result
    def test_spawn_crosses_deadline(self):self.assertIsNone(self.run_child('spawn'))
    def test_exit_crosses_deadline(self):self.assertIsNone(self.run_child('wait'))
    def test_normal_query(self):self.assertEqual(self.run_child(None),'fixture\n')
    def test_clock_failure_no_spawn(self):
        with patch.object(gpu.time,'clock_gettime',side_effect=OSError('clock unavailable')),patch.object(gpu.subprocess,'Popen') as spawn:
            self.assertIsNone(gpu._run_smi(()))
            spawn.assert_not_called()
        self.assertFalse(gpu._smi_gate.locked())
