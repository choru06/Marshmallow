"""Korean explicit won scales retain decimal and reference semantics."""
import unittest
from unittest.mock import patch

from apps.native import calculation_notebook as notebook


class WonScaleTests(unittest.TestCase):
    def rows(self, source):
        result = notebook.evaluate_notebook(source)
        self.assertFalse(result['error'])
        return result['rows']

    def test_explicit_scales_and_fullwidth_forms(self):
        for index, unit in enumerate(('십', '백', '천', '만', '십만', '백만', '천만', '억', '십억', '백억', '천억', '조'), 1):
            with self.subTest(unit=unit):
                self.assertEqual(self.rows('2' + unit + '원')[0]['result'], str(2 * 10**index))
        rows = self.rows('1,234.5만원\n２．５ 만 원\n0.0001만원\n0원\n1,200원')
        self.assertEqual([row['result'] for row in rows], ['12345000', '25000', '1', '0', '1200'])

    def test_precedence_labels_references_and_report(self):
        source = '모델 = 2.5만원\n렌더 1.2만원 + $모델\n100만원/2만원\n2만원%\n-$모델 + 3만원\n$ans'
        self.assertEqual([r['result'] for r in self.rows(source)], ['25000','37000','50','200','5000','5000'])
        self.assertIn('모델 = 2.5만원    = 25000', notebook.notebook_report(source))

    def test_ambiguous_or_malformed_literals_remain_errors(self):
        for source in ('1만 2천원', '1억 2만원', '1만', '1,2만원', '1e3만원', '1만원2',
                       '1만원원', '$1만원', '1만만원', '1억만원', '①만원', '1만원 2만원',
                       '1,000,00만원', '1.2.3만원', '1원2만원', '1만원e3'):
            with self.subTest(source=source):
                self.assertEqual(self.rows(source)[0]['kind'], 'error')

    def test_incremental_edits_invalidate_dependents_and_preserve_unchanged_work(self):
        evaluator = notebook.NotebookEvaluator()
        before = '가격 = 2만원\n$가격*3\n2+3'
        evaluator.evaluate(before)
        after = before.replace('2만원','3만원')
        with patch.object(notebook, 'calculate', wraps=notebook.calculate) as calculate:
            result = evaluator.evaluate(after)
            self.assertEqual(calculate.call_count, 2)
        self.assertEqual(result, notebook.evaluate_notebook(after))
        self.assertEqual([r['result'] for r in result['rows']], ['30000','90000','5'])
        self.assertEqual(evaluator.evaluate('가격 = 1만 2천원\n$가격'), notebook.evaluate_notebook('가격 = 1만 2천원\n$가격'))
