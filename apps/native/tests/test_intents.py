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


if __name__ == "__main__":
    unittest.main()
