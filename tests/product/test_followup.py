"""Suggested questions extend the analysis and can be answered from the same file."""
import unittest

from support import CSV, ORDERS, ORDERS_SPEC, ROOT, SPEC

from app.ai import followup, report, verification
from app.ai.contracts import AnalysisSpec
from app.services import intake

EXAMPLE = (ROOT / "frontend/assets/example.csv").read_bytes()


class Followup(unittest.TestCase):
    def suggest(self, spec, data=CSV, earlier=()):
        profile, plan = intake.describe(data), AnalysisSpec.model_validate(spec)
        rows = intake.records(data, profile)
        facts = verification.calculate(rows, plan, profile, "")
        return followup.suggest(facts, rows, profile, [AnalysisSpec.model_validate(s) for s in earlier])

    def test_unused_column_comes_first(self):
        spec = {**SPEC, "contributors": ["region"]}
        for data in (CSV, EXAMPLE):
            self.assertEqual(self.suggest(spec, data), "Which product in Electronics had the biggest revenue drop in September 2026 vs August 2026?")
        self.assertEqual(self.suggest(ORDERS_SPEC, ORDERS), "Which Brand in Garden had the biggest revenue drop in May 2026 vs April 2026?")

    def test_discount_or_quantity_when_every_column_was_answered(self):
        self.assertEqual(self.suggest(SPEC), "Which product in Electronics had the biggest increase in average discount in September 2026 vs August 2026?")
        flat = CSV.replace(b",0.05,", b",0,")
        self.assertEqual(self.suggest(SPEC, flat), "Which product in Electronics had the biggest drop in total units in September 2026 vs August 2026?")

    def test_a_conversation_does_not_go_in_circles(self):
        first = {**SPEC, "contributors": ["region"]}
        second = {**SPEC, "dimension": "product", "contributors": [], "filters": [{"column": "category", "value": "Electronics"}]}
        question = self.suggest(second, earlier=[first])
        self.assertNotRegex(question, r"Which (region|category|product)\b.*revenue drop")
        self.assertTrue(question)

    def test_other_kinds_of_answers(self):
        ranking = {**SPEC, "kind": "breakdown", "contributors": [], "baseline": None, "direction": "highest"}
        self.assertEqual(self.suggest(ranking), "Which product in Electronics had the highest revenue in September 2026?")
        months = {**ranking, "dimension": "@month", "current": None}
        self.assertEqual(self.suggest(months), "Which product had the highest revenue in August 2026?")
        # Nothing declined, so no question about a decline.
        self.assertNotIn("drop", self.suggest({**SPEC, "contributors": [], "filters": [{"column": "category", "value": "Fashion"}]}))

    def test_small_fractions_stay_visible(self):
        self.assertEqual([report.plain(v) for v in ("0.025", "0.5", "0", "0.00001", "7500", "12.345", "-0.05")],
                         ["0.025", "0.50", "0", "0", "7,500", "12.35", "-0.05"])

    def test_answer_without_a_question(self):
        profile = intake.describe(CSV)
        facts = verification.calculate(intake.records(CSV, profile), AnalysisSpec.model_validate(SPEC), profile, "")
        self.assertNotIn("Suggested", report.compose(facts)[1])


if __name__ == "__main__":
    unittest.main()
