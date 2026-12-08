import unittest
from apps.native.intents import CalculatorSession, Rejected


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.time = 100.0
        self.calc = CalculatorSession(lambda: self.time)

    def check(self, code, call, *args):
        with self.assertRaises(Rejected) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, code)

    def open(self):
        return self.calc.open()["sessionId"]

    def prepare(self, session, expr="2+3", revision=None):
        return self.calc.prepare(session, self.calc.revision if revision is None else revision,
                                 "calculator.preview", {"expression": expr})

    def test_default_denied_and_redacted_observation(self):
        self.calc.edit("12345")
        self.calc.evaluate()
        self.check("session-closed", self.calc.hello)
        session = self.open()
        info = self.calc.hello()
        self.assertFalse(info["capabilities"]["semanticAct"])
        self.assertFalse(info["capabilities"]["externalIO"])
        observation = self.calc.observe(session)
        self.assertNotIn("12345", str(observation))
        self.assertTrue(all(node["valueRedacted"] for node in observation["nodes"]))
        self.assertTrue(all(not node["actions"] for node in observation["nodes"]))
        self.assertEqual(self.calc.observe(session, observation["revision"])["kind"], "delta")
        self.check("wrong-session", self.calc.observe, "another")
        self.check("invalid-revision", self.calc.observe, session, True)

    def test_preview_accept_consumption(self):
        self.calc.edit("9")
        session = self.open()
        before = self.calc.state()
        response = self.prepare(session)
        proposal = self.calc.pending()
        self.assertNotIn("id", response)
        self.assertNotIn(proposal["id"], str(response))
        self.assertEqual(self.calc.state(), before)
        self.check("approval-pending", self.prepare, session)
        self.check("stale-revision", self.calc.accept, proposal["id"], True)
        self.check("proposal-unavailable", self.calc.accept, "forged", self.calc.revision)
        self.assertEqual(self.calc.accept(proposal["id"], proposal["baseRevision"])["status"], "completed")
        self.assertEqual(self.calc.state(), {"expression": "2+3", "answer": "5", "error": ""})
        self.check("proposal-unavailable", self.calc.accept, proposal["id"], proposal["baseRevision"])

    def test_percent_preview_uses_same_calculator_and_approval(self):
        self.calc.edit("9")
        session = self.open()
        before = self.calc.state()
        self.check("invalid-calculation", self.prepare, session, "10%%")
        response = self.prepare(session, "200×(1-15%)")
        proposal = self.calc.pending()
        self.assertEqual(response["status"], "approval-required")
        self.assertEqual(proposal["answer"], "170")
        self.assertEqual(self.calc.state(), before)
        self.calc.accept(proposal["id"], proposal["baseRevision"])
        self.assertEqual(self.calc.state(), {"expression": "200×(1-15%)", "answer": "170", "error": ""})

    def test_human_edit_revokes_pending_and_replay(self):
        session = self.open()
        self.prepare(session)
        proposal = self.calc.pending()
        self.calc.edit("6*7")
        self.assertIsNone(self.calc.pending())
        self.check("proposal-unavailable", self.calc.accept, proposal["id"], proposal["baseRevision"])
        self.check("stale-revision", self.prepare, session, "1+1", proposal["baseRevision"])
        self.assertEqual(self.calc.state()["expression"], "6*7")

    def test_expiry_reject_close(self):
        session = self.open()
        self.prepare(session)
        first = self.calc.pending()
        self.time += 120
        self.check("proposal-unavailable", self.calc.accept, first["id"], first["baseRevision"])
        self.prepare(session)
        second = self.calc.pending()
        self.calc.reject(second["id"])
        self.assertIsNone(self.calc.pending())
        self.time += 180
        self.check("session-closed", self.calc.observe, session)
        new = self.open()
        self.assertNotEqual(new, session)
        self.check("wrong-session", self.calc.observe, session)
        self.calc.close()
        self.check("session-closed", self.calc.hello)

    def test_strict_tools_and_arguments(self):
        session = self.open()
        for name in ("approval.accept", "shell.exec", "notes.read", "calculator.apply"):
            self.check("unknown-tool", self.calc.prepare, session, self.calc.revision, name, {})
        for args in ({"expression":"2+2", "approved":True}, {}, [], {"expression":None}):
            self.check("invalid-fields" if args != {"expression":None} else "invalid-expression",
                       self.calc.prepare, session, self.calc.revision, "calculator.preview", args)
        for expr in ("2;print(1)", "2\n+3", "1\u202e+2", "1"*129, "1/0", "1e999"):
            with self.assertRaises(Rejected):
                self.prepare(session, expr)
        self.assertIsNone(self.calc.pending())

    def test_composition_invalidates_preview(self):
        session = self.open()
        self.prepare(session)
        proposal = self.calc.pending()
        self.calc.set_composing(True)
        self.assertIsNone(self.calc.pending())
        self.check("user-editing", self.prepare, session)
        self.check("user-editing", self.calc.accept, proposal["id"], proposal["baseRevision"])
        self.calc.set_composing(False)
        self.prepare(session)
        self.assertIsNotNone(self.calc.pending())

    def test_history_falls_back_to_full(self):
        session = self.open()
        old = self.calc.revision
        for i in range(20):
            self.calc.edit(str(i))
        self.assertEqual(self.calc.observe(session, old)["kind"], "full")
        self.assertEqual(self.calc.observe(session, self.calc.revision - 1)["kind"], "delta")


class CalculationHistoryTests(unittest.TestCase):
    def setUp(self):
        self.calc = CalculatorSession()

    def evaluate(self, expression):
        self.calc.edit(expression)
        return self.calc.evaluate()

    def test_success_only_newest_first_and_deduplicated(self):
        self.assertEqual(self.calc.calculation_history(), [])
        self.evaluate("2+3")
        first = self.calc.calculation_history()[0]
        self.evaluate("1/0")
        self.evaluate("3*4")
        self.evaluate("2+3")
        self.assertEqual(self.calc.calculation_history(), [first, {
            "id": first["id"] + 1, "expression": "3*4", "answer": "12"}])
        self.assertEqual(CalculatorSession().calculation_history(), [])

    def test_bounded_history_clear_and_stale_ids(self):
        for i in range(21):
            self.evaluate(str(i))
        rows = self.calc.calculation_history()
        self.assertEqual(len(rows), 20)
        self.assertEqual([row["expression"] for row in rows], [str(i) for i in range(20, 0, -1)])
        stale = rows[-1]["id"] - 1
        with self.assertRaises(Rejected):
            self.calc.reuse_calculation(stale, True)
        rows[0]["answer"] = "forged"
        self.assertEqual(self.calc.calculation_history()[0]["answer"], "20")
        state = self.calc.state()
        self.calc.clear_calculation_history()
        self.assertEqual(self.calc.state(), state)
        self.assertEqual(self.calc.calculation_history(), [])
        self.evaluate("7")
        self.assertGreater(self.calc.calculation_history()[0]["id"], rows[0]["id"])
        with self.assertRaises(Rejected):
            self.calc.reuse_calculation(rows[0]["id"], True)

    def test_history_snapshot_isolates_list_and_all_record_fields(self):
        for i in range(20):
            self.evaluate(str(i))
        expected = self.calc.calculation_history()
        snapshot = self.calc.calculation_history()
        for entry in snapshot:
            entry.update(id=-1, expression="changed", answer="forged")
        snapshot.reverse()
        snapshot.clear()
        self.assertEqual(self.calc.calculation_history(), expected)
        self.calc.reuse_calculation(expected[-1]["id"], True)
        self.assertEqual(self.calc.state()["expression"], "0")

    def test_reuse_expression_or_result_clears_stale_output_and_approval(self):
        self.evaluate("2+3")
        row = self.calc.calculation_history()[0]
        session = self.calc.open()["sessionId"]
        self.calc.prepare(session, self.calc.revision, "calculator.preview", {"expression": "8*8"})
        self.calc.reuse_calculation(row["id"], True)
        self.assertEqual(self.calc.state(), {"expression": "5", "answer": "", "error": ""})
        self.assertIsNone(self.calc.pending())
        self.assertEqual(self.calc.calculation_history(), [row])
        self.calc.reuse_calculation(row["id"], False)
        self.assertEqual(self.calc.state()["expression"], "2+3")
        self.assertEqual(self.calc.evaluate()["text"], "5")
        self.calc.reuse_calculation(row["id"], False)
        self.assertEqual(self.calc.state()["answer"], "")
        self.calc.set_composing(True)
        with self.assertRaises(Rejected):
            self.calc.reuse_calculation(row["id"], True)
        self.assertEqual(self.calc.state()["expression"], "2+3")

    def test_reused_entries_stay_within_visible_grammar(self):
        from apps.native.intents import VISIBLE_CHARS
        self.evaluate("２００×１０％\t")
        self.evaluate(" 2 + 3 ")
        rows = self.calc.calculation_history()
        # Full-width digits, em spaces and tabs are stored in their visible form.
        self.assertEqual([(row["expression"], row["answer"]) for row in rows],
                         [("2 + 3", "5"), ("200×10%", "20")])
        for row in rows:
            for use_answer in (False, True):
                self.calc.reuse_calculation(row["id"], use_answer)
                self.assertLessEqual(set(self.calc.state()["expression"]), VISIBLE_CHARS)

    def test_grouped_local_history_reuse_does_not_expand_model_allowlist(self):
        result = self.evaluate("１，９２０ × １，０８０")
        self.assertEqual(result["text"], "2073600")
        row = self.calc.calculation_history()[0]
        self.assertEqual(row["expression"], "1,920 × 1,080")
        self.assertEqual(row["answer"], "2073600")
        self.calc.reuse_calculation(row["id"], False)
        self.assertEqual(self.calc.evaluate()["text"], "2073600")
        self.assertEqual(self.calc.calculation_history(), [row])
        self.calc.reuse_calculation(row["id"], True)
        self.assertEqual(self.calc.state()["expression"], "2073600")
        self.assertFalse(self.evaluate("1,2")["ok"])
        self.assertEqual(self.calc.calculation_history(), [row])
        session = self.calc.open()["sessionId"]
        with self.assertRaises(Rejected):
            self.calc.prepare(session, self.calc.revision, "calculator.preview",
                              {"expression": "1,920 × 1,080"})
        self.assertIsNone(self.calc.pending())
        self.assertNotIn("1,920", str(self.calc.observe(session)))

    def test_only_approved_ai_calculation_is_recorded_and_history_stays_private(self):
        self.evaluate("314159+1")
        session = self.calc.open()["sessionId"]
        self.calc.prepare(session, self.calc.revision, "calculator.preview", {"expression": "200*10%"})
        self.assertEqual(len(self.calc.calculation_history()), 1)
        proposal = self.calc.pending()
        self.calc.reject(proposal["id"])
        self.assertEqual(len(self.calc.calculation_history()), 1)
        self.calc.prepare(session, self.calc.revision, "calculator.preview", {"expression": "200*10%"})
        proposal = self.calc.pending()
        self.calc.accept(proposal["id"], proposal["baseRevision"])
        self.assertEqual(self.calc.calculation_history()[0]["answer"], "20")
        self.assertNotIn("314159", str(self.calc.observe(session)))
        self.assertNotIn("200*10%", str(self.calc.observe(session)))
        self.assertNotIn("history", str(self.calc.hello()["tools"]))
        self.calc.close()
        self.assertEqual(len(self.calc.calculation_history()), 2)


if __name__ == "__main__":
    unittest.main()
