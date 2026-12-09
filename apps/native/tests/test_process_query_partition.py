"""Process query partitioning preserves exact results and skips needless PID work."""
import random
import unittest
from unittest.mock import patch
from apps.native import processes


def fixture():
    return [dict(pid=i, name=('Ｃａｆｅ\u0301 작업 123' if i%23==0 else 'worker-'+str(i)
                              if i%11==0 else 'render-engine'),
                 state='D' if i%7==0 else 'S') for i in range(1,4097)]


GROUPS = (('render', 'CAFÉ 작업', 'state:d render', 'state:s missing'),
          ('worker 23', 'missing 123', 'CAFÉ 작업 123'),
          ('123', '42 23', 'state:d 123'))


def reference(rows, query):
    terms = processes.search_text(query).split()
    result = []
    for row in rows:
        pid, name = str(row['pid']), processes.search_text(row['name'])
        for term in terms:
            if term.startswith('pid:'):
                if term[4:] != pid:
                    break
            elif term.startswith(('state:', '상태:')):
                if row['state'] not in processes._STATE_GROUPS.get(term.split(':',1)[1], ''):
                    break
            elif term not in name and term not in pid:
                break
        else:
            result.append(row)
    return result


class CountingPid(int):
    calls = 0

    def __str__(self):
        type(self).calls += 1
        return super().__str__()


class QueryPartitionTests(unittest.TestCase):
    def test_equivalence(self):
        rows = fixture()
        queries = [q for group in GROUPS for q in group]
        queries += ['pid:42 worker', 'pid:0042', '٤٢', '４２', '١',
                    'state:stopped', 'state:s state:d', '']
        rng = random.Random(19)
        for _ in range(250):
            queries.append(' '.join(rng.choices(
                ['render','worker','café','작업','42','123','４２','٤٢',
                 'state:d','state:s','pid:42','pid:23','missing'], k=rng.randint(1,5))))
        for query in queries:
            self.assertEqual(processes.filter_processes(iter(rows), query),
                             reference(rows, query), query)

    def test_no_pid_conversion(self):
        rows = fixture()
        observed = [dict(row, pid=CountingPid(row['pid'])) for row in rows]
        for query in ('render','state:d render','missing 123','CAFÉ 작업 123'):
            with self.subTest(query=query):
                CountingPid.calls = 0
                self.assertEqual(processes.filter_processes(observed, query), reference(rows, query))
                self.assertEqual(CountingPid.calls, 0)

    def test_numeric_fast_path(self):
        row = {'pid':123, 'name':'test', 'state':'S'}
        with patch.object(processes, 'search_text', wraps=processes.search_text) as normalize:
            self.assertEqual(processes.filter_processes([row], '23'), [row])
            self.assertEqual(normalize.call_count, 1)


if __name__ == '__main__':
    unittest.main()
