# SPDX-License-Identifier: MIT
import unittest
from qml_test_result import crash_target, inspect_result, valid_case


class QuickTestResultTests(unittest.TestCase):
    CASE = "ControlCenterActions::test_bluetooth_battery_is_optional_and_does_not_change_actions"
    PASS = "PASS   : Marshmallow::" + CASE + "()\n"
    TOTALS = "Totals: 3 passed, 0 failed, 0 skipped, 0 blacklisted, 2ms\n"

    def test_normal_and_targeted_pass(self):
        self.assertEqual(inspect_result(0, self.PASS + self.TOTALS), [])
        self.assertEqual(inspect_result(0, self.PASS + self.TOTALS, [self.CASE]), [])
        self.assertEqual(inspect_result(0, self.PASS.replace("()", "(row 1)") + self.TOTALS, [self.CASE]), [])

    def test_crash_is_not_a_missing_suite(self):
        failures = inspect_result(-11, self.PASS + "Received signal 11 (SIGSEGV)\n")
        self.assertTrue(any("SIGSEGV" in failure for failure in failures))
        self.assertTrue(any("interrupted" in failure for failure in failures))
        self.assertFalse(any("did not execute" in failure for failure in failures))

    def test_crash_with_totals_cannot_pass(self):
        self.assertTrue(inspect_result(-11, self.PASS + self.TOTALS, [self.CASE]))
        self.assertTrue(inspect_result(1, self.PASS + self.TOTALS, [self.CASE]))
        self.assertTrue(inspect_result(0, self.PASS.replace("PASS", "FAIL!") + self.TOTALS))

    def test_missing_or_skipped_case_cannot_pass(self):
        for output in (self.TOTALS, self.PASS.replace("PASS", "SKIP") + self.TOTALS,
                       self.PASS.replace(self.CASE, self.CASE + "_other") + self.TOTALS):
            self.assertIn(f"Requested test did not report PASS: {self.CASE}",
                          inspect_result(0, output, [self.CASE]))

    def test_warnings_and_empty_output_still_fail(self):
        for prefix in ("QWARN :", "file:", "qrc:"):
            self.assertTrue(inspect_result(0, self.PASS + prefix + " warning\n" + self.TOTALS))
        self.assertTrue(inspect_result(0, ""))

    def test_selector_rejects_options_and_non_test_functions(self):
        self.assertTrue(valid_case(self.CASE))
        for case in ("--help", "test_case", "Test::initTestCase", "Test::test_a; echo hi", "A::test_a\nB::test_b"):
            self.assertFalse(valid_case(case))


    def test_crash_target_uses_actual_failing_case_not_last_pass(self):
        for name in ("test_custom_timer_seconds_and_invalid_input",
                     "test_display_confirmation_keyboard_defaults_to_revert_and_restores_focus",
                     "test_bluetooth_battery_is_optional_and_does_not_change_actions"):
            case = "ControlCenterActions::" + name
            output = ("[accessibility]\n" + self.TOTALS + "[controls]\n" + self.PASS
                      + "Received signal 11 (SIGSEGV), code 1, at instruction address 0x1234\n"
                      + "         " + case + " function time: 170ms, total time: 6214ms\n"
                      + "FAIL: Qt Quick Test terminated by SIGSEGV (exit -11).\n")
            self.assertEqual(crash_target(output), ("controls", case))

    def test_accessibility_crash_target(self):
        case = "ShellAccessibility::test_keyboard"
        self.assertEqual(crash_target("[accessibility]\nReceived signal 6 (SIGABRT)\n"
                                     + case + " function time: 1ms, total time: 2ms\n"),
                         ("accessibility", case))

    def test_crash_target_requires_signal_and_matching_suite(self):
        timing = self.CASE + " function time: 1ms, total time: 2ms\n"
        fatal = "Received signal 11 (SIGSEGV)\n"
        for output in ("[controls]\n" + self.PASS + self.TOTALS,
                       "[controls]\n" + timing,
                       "[controls]\n" + fatal,
                       "[accessibility]\n" + fatal + timing,
                       "[controls]\n" + fatal + "[other]\n" + timing,
                       "[controls]\n" + fatal + timing.replace("test_", "init_"),
                       "[controls]\n" + fatal + timing.replace(" function", ";echo function")):
            with self.subTest(output=output):
                self.assertIsNone(crash_target(output))


if __name__ == "__main__":
    unittest.main()
