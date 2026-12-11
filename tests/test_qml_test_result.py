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


class QuickTestCrashTargetTests(unittest.TestCase):
    SIGNAL = "Received signal 11 (SIGSEGV), code 1, at instruction address 0x123, accessing address 0x0\n"
    CURRENT = "ControlCenterActions::test_bluetooth_pairing_hidden_without_daemon_capability"
    PREVIOUS = QuickTestResultTests.CASE

    def crash(self, case):
        return self.SIGNAL + "         " + case + " function time: 0ms, total time: 1306ms\n"

    def test_current_crash_not_previous_pass_is_targeted(self):
        output = ("[accessibility]\n" + QuickTestResultTests.TOTALS + "[controls]\n" +
                  QuickTestResultTests.PASS + self.crash(self.CURRENT))
        self.assertEqual(crash_target(output), ("controls", self.CURRENT))

    def test_previous_crash_and_accessibility_are_supported(self):
        self.assertEqual(crash_target("[controls]\n" + self.crash(self.PREVIOUS)),
                         ("controls", self.PREVIOUS))
        case = "ShellAccessibility::test_keyboard_focus_ring_tracks_high_contrast"
        self.assertEqual(crash_target("[accessibility]\n" + self.crash(case)), ("accessibility", case))

    def test_last_identified_crash_survives_later_suite_output(self):
        output = ("[controls]\n" + self.crash(self.PREVIOUS) + "[controls]\n" +
                  self.crash(self.CURRENT) + "[accessibility]\n" + QuickTestResultTests.TOTALS)
        self.assertEqual(crash_target(output), ("controls", self.CURRENT))

    def test_ordinary_failure_and_unattributed_crash_never_guess(self):
        for output in (QuickTestResultTests.PASS + self.crash(self.CURRENT),
                       "[controls]\nFAIL!  : " + self.CURRENT + "()\n",
                       "[controls]\n" + self.SIGNAL + "unrelated output\n" + self.crash(self.CURRENT).splitlines()[1],
                       "[controls]\n" + QuickTestResultTests.PASS + self.SIGNAL + "[accessibility]\n" + self.crash(self.CURRENT).splitlines()[1],
                       "[other]\n" + self.crash(self.CURRENT)):
            with self.subTest(output=output):
                self.assertIsNone(crash_target(output))

    def test_malformed_or_option_selectors_are_never_dispatched(self):
        for case in ("--help", "ControlCenterActions::cleanupTestCase",
                     "ControlCenterActions::test_x;echo", "ControlCenterActions::test_x $(id)",
                     "ControlCenterActions::test_한글"):
            with self.subTest(case=case):
                self.assertIsNone(crash_target("[controls]\n" + self.crash(case)))


if __name__ == "__main__":
    unittest.main()
