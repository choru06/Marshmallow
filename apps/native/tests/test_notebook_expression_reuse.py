import random
import unittest
from unittest.mock import patch

from apps.native import calculation_notebook as core


class NotebookReuseTests(unittest.TestCase):
    def test_independent_suffix_reuses_only_exact_expansion(self):
        evaluator = core.NotebookEvaluator()
        before = 'a=2\nb=$a*3\nc=7/3\nd=$c+1\n$2+1\n1/0'
        after = before.replace('a=2', 'a=4')
        evaluator.evaluate(before)
        expected = core.evaluate_notebook(after)
        with patch.object(core, 'calculate', wraps=core.calculate) as calculate:
            self.assertEqual(evaluator.evaluate(after), expected)
            self.assertEqual(calculate.call_count, 3)

    def test_reference_shift_and_error_replay(self):
        evaluator = core.NotebookEvaluator()
        sources = ['a=2\nb=$1+3\n$ans+4\n1/0\n$ans\n$a',
                   '# header\na=2\nb=$1+3\n$ans+4\n1/0\n$ans\n$a',
                   'a=4\na=1/0\n$a\n$1\n$2\n1/0',
                   'a=4\na=2\n$a\n$1\n$2\n1/0', 'ans=2\n$ans', '', '1/0']
        for source in sources:
            expected = core.evaluate_notebook(source)
            actual = evaluator.evaluate(source)
            self.assertEqual(actual, expected)
            if actual['rows']:
                actual['rows'][0]['result'] = '999'
            self.assertEqual(evaluator.evaluate(source), expected)
            self.assertEqual(len(evaluator._calculations), len(expected['rows']))
        self.assertEqual(evaluator.evaluate('x'*16385)['rows'], [])
        self.assertEqual(evaluator._calculations, ())

    def test_seeded_edit_sequences(self):
        rng = random.Random(57)
        evaluator = core.NotebookEvaluator()
        pool = ['a=1', 'a=2', '$a/3', 'b=$ans', '1/0', '1e999', '1,000원', 'Ａ=2',
                '$1+2', '$2', 'a=bad', 'ans=3', '# note', '', '４＋５', '($a+3)%', 'b=2', '$b']
        lines = ['a=1', '$a', 'b=3']
        for _ in range(1500):
            at = rng.randrange(len(lines)+1)
            if at == len(lines) or (len(lines)<128 and rng.randrange(3)==0):
                lines.insert(at,rng.choice(pool))
            elif rng.randrange(3)==0:
                lines.pop(at)
            else:
                lines[at] = rng.choice(pool)
            source = '\n'.join(lines[:128])
            self.assertEqual(evaluator.evaluate(source),core.evaluate_notebook(source))
            self.assertLessEqual(len(evaluator._calculations),128)

    def test_no_deleted_expression_retained(self):
        evaluator = core.NotebookEvaluator()
        evaluator.evaluate('123456789+987654321\n2+3')
        evaluator.evaluate('2+3')
        self.assertEqual([entry[0] for entry in evaluator._calculations if entry], ['2+3'])
        evaluator.evaluate('2+3 # comment')
        self.assertEqual([entry[0] for entry in evaluator._calculations if entry], ['2+3'])


if __name__ == '__main__':
    unittest.main()
