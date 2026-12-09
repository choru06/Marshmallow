import random
import unittest
from unittest.mock import patch

from apps.native import calculation_notebook as core
from apps.native.calculation_notebook import evaluate_notebook, validate_notebook_source, notebook_report, NotebookEvaluator


class NotebookTests(unittest.TestCase):
    def rows(self, source):
        result = evaluate_notebook(source)
        self.assertFalse(result['error'])
        return result['rows']

    def test_sequential_calculation_and_comments(self):
        rows = self.rows('# 프로젝트 비용\nprice = 1,200\ncount = 3\n$price*$count # 합계\n$ans*(1-10%)\n$2 + $3')
        self.assertEqual([r['result'] for r in rows], ['', '1200', '3', '3600', '3240', '1203'])
        self.assertEqual(rows[1]['name'], 'price')

    def test_negative_reference_and_scientific(self):
        rows = self.rows('x=-2\n3*$x\n1e3+$ans\n(５０％)*$3')
        self.assertEqual([r['result'] for r in rows], ['-2', '-6', '994', '497'])

    def test_errors_do_not_use_stale_results(self):
        rows = self.rows('x=3\nx=1/0\n$x\n$ans\n$1\nans=5\n$ans\n2+2')
        self.assertEqual([r['kind'] for r in rows], ['result', 'error', 'error', 'error', 'result', 'error', 'error', 'result'])
        self.assertEqual(rows[4]['result'], '3')
        self.assertEqual(rows[-1]['result'], '4')

    def test_invalid_syntax_and_unsafe_compatibility_characters(self):
        rows = self.rows('x=2\n1$x\n$x2\n2²\n①+2\n__import__("os")\n1e999\n1e120*10\n2**3\n$99\n1,2\n$0')
        self.assertEqual([r['kind'] for r in rows], ['result'] + ['error'] * 11)

    def test_fullwidth_and_blank_lines(self):
        rows = self.rows('x＝２\n\n# 메모\n＄x＋３')
        self.assertEqual([r['kind'] for r in rows], ['result', 'note', 'note', 'result'])
        self.assertEqual(rows[-1]['result'], '5')

    def test_limits_and_independent_documents(self):
        self.assertTrue(evaluate_notebook('x' * 16385)['error'])
        self.assertTrue(evaluate_notebook('\n' * 128)['error'])
        self.assertEqual(len(self.rows('\n' * 127)), 128)
        self.assertEqual(self.rows('1' * 129)[0]['kind'], 'error')
        self.assertEqual(self.rows('x=1/3\n$x+$x+$x+$x+$x')[1]['kind'], 'error')
        self.rows('x=5')
        self.assertEqual(self.rows('$x')[0]['kind'], 'error')

    def test_korean_names_and_labelled_won_literals(self):
        rows = self.rows('택배비 3500원 + 상품 12900원\n상품 = 12,900원\n수량 = 3\n$상품 * $수량 + 3500원\n$ans')
        self.assertEqual([r['result'] for r in rows], ['16400', '12900', '3', '42200', '42200'])
        self.assertEqual(rows[1]['name'], '상품')
        invalid = self.rows('수량 3\n1원2\n1,2원\n$상품 300원\n1원 원\n$1한글\n1e3원')
        self.assertTrue(all(r['kind'] == 'error' for r in invalid))

    def test_source_validation_and_report(self):
        source = '# 비용\n가격 = 1,200원\n$가격 * 3\n1/0\n'
        report = notebook_report(source)
        self.assertIn('가격 = 1,200원    = 1200', report)
        self.assertIn('$가격 * 3    = 3600', report)
        self.assertIn('1/0    [오류]', report)
        self.assertTrue(report.endswith('\n'))
        for invalid in ('a' * 16385, '\n' * 128, '\x00', '\ud800'):
            with self.assertRaises(ValueError):
                validate_notebook_source(invalid)

    def test_incremental_reuses_prefix_and_replays_error_state(self):
        from unittest.mock import patch
        from apps.native.calculation_notebook import calculate
        evaluator = NotebookEvaluator()
        prefix = 'x=3\n$x*2\nx=1/0\n$x\n# note\n$2'
        evaluator.evaluate(prefix+'\n2+2')
        source = prefix+'\n$ans+1'
        with patch('apps.native.calculation_notebook.calculate', wraps=calculate) as compute:
            actual = evaluator.evaluate(source)
            self.assertEqual(compute.call_count, 1)
        self.assertEqual(actual, evaluate_notebook(source))
        self.assertEqual(actual['rows'][-1]['result'], '7')
        actual['rows'][1]['result'] = 'poison'
        self.assertEqual(evaluator.evaluate(source), evaluate_notebook(source))

    def test_incremental_edits_and_invalid_limits_match_fresh_evaluation(self):
        evaluator = NotebookEvaluator()
        other = NotebookEvaluator()
        for source in ('x=3\n$x\n$ans', 'x=3\n# note\n$x\n$2', 'x=1/0\n$x\n$ans',
                       'x=2\nx=3\n$x', 'x=2\n$x', 'x'*16385, '\n'*128, '$x', 'x=7\n$x', ''):
            with self.subTest(source=source[:40]):
                self.assertEqual(evaluator.evaluate(source), evaluate_notebook(source))
        self.assertEqual(other.evaluate('$x'), evaluate_notebook('$x'))

    def test_comment_and_width_edits_reuse_semantically_identical_prefix(self):
        from unittest.mock import patch
        from apps.native.calculation_notebook import calculate
        evaluator = NotebookEvaluator()
        source = 'x=2 # old\n$x*3\n$ans+1\n1/0\n$ans'
        evaluator.evaluate(source)
        changed = 'x＝２ # new\n$x*3\n$ans+1\n1/0\n$ans'
        with patch('apps.native.calculation_notebook.calculate', wraps=calculate) as compute:
            actual = evaluator.evaluate(changed)
            self.assertEqual(compute.call_count, 0)
        self.assertEqual(actual, evaluate_notebook(changed))
        self.assertEqual(evaluator.evaluate(changed.replace('２', '３')),
                         evaluate_notebook(changed.replace('２', '３')))


class MovedExpressionsTests(unittest.TestCase):
    def test_insert_and_reorder_independent_rows_without_recalculation(self):
        evaluator = core.NotebookEvaluator()
        evaluator.evaluate('a=2+3\nb=7*9\nc=1/0\nd=17/2')
        with patch.object(core, 'calculate', wraps=core.calculate) as calculate:
            actual = evaluator.evaluate('# header\nd=17/2\na=2+3\nc=1/0\nb=7*9')
        self.assertEqual([r['result'] for r in actual['rows']], ['', '8.5', '5', '', '63'])
        self.assertEqual(actual['rows'][3]['error'], '0으로 나눌 수 없습니다.')
        self.assertEqual(calculate.call_count, 0)

    def test_duplicate_expansions_share_work_but_references_are_revalidated(self):
        evaluator = core.NotebookEvaluator()
        source = 'a=2+3\nb=2+3\n$a*2\n$b*2\na=1/0\n$a\n$ans\n1/0'
        with patch.object(core, 'calculate', wraps=core.calculate) as calculate:
            actual = evaluator.evaluate(source)
        self.assertEqual([r['kind'] for r in actual['rows']], ['result']*4 + ['error']*4)
        self.assertEqual([r['result'] for r in actual['rows']], ['5','5','10','10','','','',''])
        self.assertEqual(calculate.call_count, 3)
        self.assertEqual(actual, core.evaluate_notebook(source))

    def test_random_structural_edits_and_snapshot_retirement(self):
        rng = random.Random(1907)
        evaluator = core.NotebookEvaluator()
        pool = ['a=3', 'a=4', '$a*3', '$1+1', '$ans/3', '7/3', '1/0', 'ans=4', '# note', '', 'b=2', '$b']
        rows = pool[:]
        for _ in range(2000):
            at = rng.randrange(len(rows)+1)
            if at == len(rows) or (len(rows)<100 and rng.random()<0.3):
                rows.insert(at,rng.choice(pool))
            elif rng.random()<0.4:
                rows.pop(at)
            else:
                rows[at] = rng.choice(pool)
            source = '\n'.join(rows)
            self.assertEqual(evaluator.evaluate(source), core.evaluate_notebook(source))
        evaluator.evaluate('123456789+987654321\n2+3')
        evaluator.evaluate('2+3')
        with patch.object(core, 'calculate', wraps=core.calculate) as calculate:
            evaluator.evaluate('123456789+987654321')
        self.assertEqual(calculate.call_count, 1)
