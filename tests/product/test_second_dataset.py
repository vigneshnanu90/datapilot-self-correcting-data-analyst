"""shop_orders.csv against answers that were added up without application code. See fixtures/make_orders.py."""
import asyncio
import unittest

from support import FIXTURES, ORDERS, ORDERS_EXPECTED, ORDERS_QUESTION, ORDERS_SPEC, facts_for, script

from app.ai import prompts, report, verification
from app.ai.sandbox import DockerSandbox
from app.services import intake


class SecondDataset(unittest.TestCase):
    def test_drop(self):
        want = ORDERS_EXPECTED["drop"]
        facts, _ = facts_for(ORDERS_SPEC, ORDERS, ORDERS_QUESTION)
        winner, (old, new, change) = facts.ranked[0]
        self.assertEqual((winner, float(old), float(new), float(change)), (want["department"], want["april"], want["may"], want["change"]))
        part, _, _, moved, share = facts.splits["Territory"][0]
        self.assertEqual((part, float(moved)), (want["territory"], want["territory_change"]))
        self.assertAlmostEqual(float(share), want["territory_percent"], 5)
        self.assertEqual(facts.left_out, 2)
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Garden fell 36.40%.")
        for text in ("€2,030", "€1,291", "€739", "Coast accounted for €889", "120.30%", "Other Territory values moved the other way", "2 rows"):
            self.assertIn(text, answer)

    def test_increase_from_nothing_has_no_percentage(self):
        facts, _ = facts_for({**ORDERS_SPEC, "direction": "increase"}, ORDERS, "")
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, f"Toys rose by €{ORDERS_EXPECTED['increase']['may']:.0f}.")
        self.assertIn("April 2026 was zero", answer)

    def test_ranking_of_another_column(self):
        want = ORDERS_EXPECTED["top_territory_may"]
        spec = {**ORDERS_SPEC, "kind": "breakdown", "dimension": "Territory", "contributors": [], "baseline": None, "direction": "highest"}
        facts, _ = facts_for(spec, ORDERS, "")
        self.assertEqual((facts.ranked[0][0], float(facts.ranked[0][1])), (want["territory"], want["revenue"]))
        self.assertIn(f"{want['share']:.2f}%", report.compose(facts)[1])

    def test_script_in_docker_agrees(self):
        facts, _ = facts_for(ORDERS_SPEC, ORDERS, ORDERS_QUESTION)
        outcome = asyncio.run(asyncio.to_thread(DockerSandbox().run, script(ORDERS_SPEC, ORDERS, ORDERS_QUESTION), FIXTURES / "shop_orders.csv", []))
        self.assertEqual(outcome.code, "ok", outcome.message)
        self.assertEqual(verification.result_findings(outcome.result, facts), [])

    def test_mail_addresses_are_withheld(self):
        message = prompts.describe(intake.describe(ORDERS), ORDERS_QUESTION)
        self.assertNotIn("Client", message)
        self.assertNotIn("example.com", message)
        self.assertIn("1 more columns are withheld", message)


if __name__ == "__main__":
    unittest.main()
