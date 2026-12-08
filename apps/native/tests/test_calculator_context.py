"""Calculator results and bounds are independent of mutable decimal defaults."""
import decimal
import unittest
from contextlib import contextmanager

from apps.native.core import calculate


@contextmanager
def changed_defaults(**settings):
    original = decimal.DefaultContext.copy()
    try:
        for key, value in settings.items():
            setattr(decimal.DefaultContext, key, value)
        yield
    finally:
        for key in ('prec', 'rounding', 'Emin', 'Emax', 'capitals', 'clamp', 'flags', 'traps'):
            setattr(decimal.DefaultContext, key, getattr(original, key))


class CalculatorContextTests(unittest.TestCase):
    def test_rounding_and_exponent_format_are_explicit(self):
        cases = {'2/3': '0.' + '6' * 33 + '7', '1e30': '1E+30',
                 '1e-30': '1E-30', '1,920 × 1,080': '2073600'}
        with changed_defaults(rounding=decimal.ROUND_DOWN, capitals=0, clamp=1):
            for expression, expected in cases.items():
                with self.subTest(expression=expression):
                    result = calculate(expression)
                    self.assertEqual(result, dict(ok=True, text=expected, error=''))
                    self.assertEqual(calculate(result['text']), result)

    def test_default_traps_do_not_reject_ordinary_rounded_results(self):
        traps = dict(decimal.DefaultContext.traps)
        traps[decimal.Inexact] = traps[decimal.Rounded] = True
        with changed_defaults(traps=traps):
            self.assertEqual(calculate('1/3'), dict(ok=True, text='0.' + '3' * 34, error=''))
            self.assertEqual(calculate('25%')['text'], '0.25')

    def test_bounds_and_errors_remain_strict_when_defaults_disable_traps(self):
        with changed_defaults(traps=dict.fromkeys(decimal.DefaultContext.traps, False)):
            for expression in ('1e-999', '1e999', '1e-120/10', '1e120*10', '1/0', '1%%'):
                with self.subTest(expression=expression):
                    self.assertFalse(calculate(expression)['ok'])
            self.assertEqual(calculate('1e-120')['text'], '1E-120')

    def test_current_and_default_contexts_are_not_modified(self):
        with decimal.localcontext() as caller:
            caller.prec = 7
            caller.rounding = decimal.ROUND_UP
            caller.traps[decimal.Inexact] = True
            before = caller.copy()
            defaults = decimal.DefaultContext.copy()
            self.assertEqual(calculate('2/3')['text'], '0.' + '6' * 33 + '7')
            self.assertEqual(repr(caller), repr(before))
            self.assertEqual(repr(decimal.DefaultContext), repr(defaults))
