"""Diagnostic partition must not silently omit, overlap or invert stages."""
from copy import deepcopy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from profile_native_startup_stages import StageCollector, stage_metrics, POINTS, SPANS


class StageTests(unittest.TestCase):
    def trace(self):
        return {'points': dict(child_start=20, native_main=30, root_hook=90),
                'spans': {'make_host': [[40,60]], 'follow_shell': [[62,70]],
                          'create_engine': [[72,80]], 'app_host_init': [[41,55]],
                          'theme_snapshot': [[50,54],[64,68]], 'shared_module_source': [[42,44],[45,47]]}}

    def test_outer_partition_and_nested_totals(self):
        value = stage_metrics(self.trace(), 10, 91)
        self.assertAlmostEqual(sum(value['outer_ms'].values()), 81e-6)
        self.assertEqual(value['outer_ms']['engine_return_to_root_hook'], 10e-6)
        self.assertEqual(value['nested_inclusive']['theme_snapshot'], dict(count=2, ms=8e-6))
        self.assertEqual(value['nested_inclusive']['files_host_init'], dict(count=0, ms=0))

    def test_invalid_stage_trace_rejected(self):
        for key in ('make_host','follow_shell','create_engine'):
            trace=self.trace(); del trace['spans'][key]
            with self.assertRaises(ValueError): stage_metrics(trace,10,91)
        for key, intervals in (('make_host',[[40,60],[40,60]]), ('follow_shell',[[59,70]]),
                               ('theme_snapshot',[[50,54],[53,56]]), ('theme_snapshot',[[59,64]]),
                               ('theme_snapshot',[[True,54]]), ('unexpected',[[40,41]])):
            trace=self.trace(); trace['spans'][key]=intervals
            with self.assertRaises(ValueError): stage_metrics(trace,10,91)
        with self.assertRaises(ValueError): stage_metrics(self.trace(),10,89)

    def frame(self, key):
        return SimpleNamespace(f_globals={'__name__':key[0]}, f_code=SimpleNamespace(co_qualname=key[1]))

    def test_collector_matches_names_and_stops_at_root(self):
        clock=iter(range(10,100)).__next__
        collector=StageCollector(clock)
        frames={name:self.frame(key) for key,name in {**POINTS,**SPANS}.items()}
        collector.event(frames['child_start'],'call',None)
        collector.event(self.frame(('unknown','main')),'call',None)
        collector.event(frames['native_main'],'call',None)
        for name in ('make_host','follow_shell','create_engine'):
            collector.event(frames[name],'call',None)
            collector.event(frames[name],'return',None)
        with patch.object(sys,'setprofile') as stop:
            collector.event(frames['root_hook'],'call',None)
            stop.assert_called_once_with(None)
        result=collector.report()
        self.assertEqual(set(result['spans']),{'make_host','follow_shell','create_engine'})
        self.assertEqual(result['points']['native_main'],11)
        stage_metrics(result,9,30)

    def test_unmatched_or_duplicate_trace_fails_closed(self):
        collector=StageCollector()
        frame=self.frame(('apps.native.host','make_host'))
        collector.event(frame,'return',None)
        with self.assertRaises(ValueError): collector.report()
        collector=StageCollector()
        collector.event(frame,'call',None)
        with self.assertRaises(ValueError): collector.report()


if __name__ == '__main__':
    unittest.main()
