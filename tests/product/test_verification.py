"""Numbers have to be right and have to belong to the right thing."""
import copy
import json
import unittest
from decimal import Decimal

from support import CSV, FIXTURES, MEASURE, QUESTION, SPEC, facts_for, good_result

from app.ai import report, verification
from app.ai.contracts import AnalysisSpec, ScriptResult
from app.services import intake

BREAKDOWN = {"kind": "breakdown", "measure": MEASURE, "dimension": "category", "contributors": [], "filters": [], "date_column": "order_date",
             "baseline": None, "current": {"start": "2026-09-01", "end": "2026-09-30"}, "direction": "highest"}


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts, cls.profile = facts_for()

    def findings(self, change=None, facts=None):
        facts = facts or self.facts
        result = copy.deepcopy(good_result(facts))
        if change:
            change(result)
        return verification.result_findings(ScriptResult.model_validate(result), facts)

    def claim(self, result, metric, *values):
        return next(c for c in result["claims"] if c["metric"] == metric and [g["value"] for g in c["group"]] == list(values))

    def test_hand_calculated_values(self):
        winner, (old, new, change) = self.facts.ranked[0]
        self.assertEqual((winner, old, new, change), ("Electronics", 7500, 5050, -2450))
        self.assertEqual([g for g, _ in self.facts.ranked], ["Electronics", "Home", "Fashion"])
        part, _, _, moved, share = self.facts.splits["region"][0]
        self.assertEqual((part, moved, round(share, 2)), ("South", -2250, Decimal("91.84")))
        self.assertEqual(self.findings(), [])

    def test_right_number_on_wrong_category(self):
        def swap(r):
            a, b = self.claim(r, "current", "Electronics"), self.claim(r, "current", "Home")
            a["value"], b["value"] = b["value"], a["value"]
        found = " ".join(self.findings(swap))
        self.assertIn("The value for current of category=Electronics", found)
        self.assertIn("It belongs to current of category=Home", found)

    def test_wrong_region_product_and_metric(self):
        for metric, names in (("change", ("Electronics", "South")), ("current", ("Electronics", "Earbuds X2")), ("contribution", ("Electronics", "North"))):
            with self.subTest(metric):
                self.assertTrue(self.findings(lambda r: self.claim(r, metric, *names).update(value=123.45)))
        self.assertIn("change", " ".join(self.findings(lambda r: self.claim(r, "baseline", "Home").update(metric="change"))))

    def test_wrong_period(self):
        found = " ".join(self.findings(lambda r: self.claim(r, "current", "Electronics").update(period="2026-08-01..2026-08-31")))
        self.assertIn("The period of current for category=Electronics is wrong", found)
        self.assertIn("Missing: current of category=Electronics", found)

    def test_wrong_denominator_and_unit(self):
        found = " ".join(self.findings(lambda r: self.claim(r, "contribution", "Electronics", "South").update(denominator="total")))
        self.assertIn("The denominator of contribution", found)
        # The share of the overall change instead of the change of the group.
        self.assertTrue(self.findings(lambda r: self.claim(r, "contribution", "Electronics", "South").update(value=-2250 / -2162 * 100)))
        # Divided by the later month instead of the earlier one.
        self.assertTrue(self.findings(lambda r: self.claim(r, "pct_change", "Electronics").update(value=-2450 / 5050 * 100)))
        self.assertIn("unit", " ".join(self.findings(lambda r: self.claim(r, "pct_change", "Home").update(unit="value"))))

    def test_wrong_rank_missing_duplicate_and_unknown(self):
        self.assertTrue(self.findings(lambda r: self.claim(r, "rank", "Electronics").update(value=2)))
        self.assertIn("Missing", " ".join(self.findings(lambda r: r["claims"].remove(self.claim(r, "rank", "Home")))))
        self.assertIn("twice", " ".join(self.findings(lambda r: r["claims"].append(r["claims"][0]))))
        found = " ".join(self.findings(lambda r: self.claim(r, "rank", "Home")["group"][0].update(value="asha@example.com")))
        self.assertIn("not part of this analysis", found)
        self.assertNotIn("asha", found)

    def test_misleading_charts(self):
        def values(r):
            r["charts"][0]["series"][1]["values"][0] = 7400

        def order(r):
            r["charts"][0]["categories"].reverse()

        def swapped(r):
            s = r["charts"][0]["series"]
            s[0]["name"], s[1]["name"] = s[1]["name"], s[0]["name"]
        for change, word in ((values, "plotted values"), (order, "categories"), (swapped, "series"), (lambda r: r["charts"].pop(), "exactly"),
                             (lambda r: r["charts"][0].update(title="Profit doubled"), "title"), (lambda r: r["charts"][1].update(unit="$"), "unit")):
            with self.subTest(word):
                self.assertIn(word, " ".join(self.findings(change)))

    def test_rounding_is_accepted_but_not_a_different_value(self):
        self.assertEqual(self.findings(lambda r: self.claim(r, "pct_change", "Electronics").update(value=-32.67)), [])
        self.assertTrue(self.findings(lambda r: self.claim(r, "pct_change", "Electronics").update(value=-32.7)))

    def test_zero_baseline_has_no_percentage(self):
        data = b"day,shop,sales\n" + b"2026-08-01,A,0\n2026-09-01,A,50\n2026-08-02,B,100\n2026-09-02,B,120\n" * 5
        spec = {**SPEC, "measure": {**dict.fromkeys(MEASURE), "op": "sum", "value": "sales"}, "dimension": "shop", "contributors": [], "date_column": "day", "direction": "increase"}
        facts, _ = facts_for(spec, data, "Which shop grew most in September vs August?")
        self.assertIsNone(next(v for k, v in facts.expected.items() if k[0] == "pct_change" and k[1] == (("shop", "A"),)))
        self.assertIn("There is no percentage", report.compose(facts)[1])
        self.assertEqual(self.findings(facts=facts), [])

    def test_breakdown_trend_mean_and_filter(self):
        facts, _ = facts_for(BREAKDOWN, question="Which category had the highest revenue in September?")
        self.assertEqual(facts.ranked[0], ("Electronics", 5050))
        months, _ = facts_for({**BREAKDOWN, "dimension": "@month", "current": None}, question="Which month was best?")
        self.assertEqual({g for g, _ in months.ranked}, {"2026-07", "2026-08", "2026-09"})
        mean, _ = facts_for({**BREAKDOWN, "measure": {**dict.fromkeys(MEASURE), "op": "mean", "value": "units"}})
        self.assertFalse(any(k[0] == "share" for k in mean.expected))
        south, _ = facts_for({**BREAKDOWN, "filters": [{"column": "region", "value": " south"}]})
        self.assertEqual(dict(south.ranked), {"Electronics": 2750, "Home": 1900})
        with self.assertRaises(verification.Unsupported) as error:
            facts_for({**BREAKDOWN, "filters": [{"column": "region", "value": "Atlantis"}]})
        self.assertNotIn("Atlantis", str(error.exception))
        for f in (facts, months, mean, south):
            self.assertEqual(self.findings(facts=f), [])

    def test_missing_cells_are_left_out_and_reported(self):
        facts, _ = facts_for(data=CSV + b"2026-09-30,South,Electronics,Earbuds X2,,100,0,Test Person 90\n")
        self.assertEqual((facts.left_out, facts.ranked[0][1][1]), (1, 5050))
        self.assertIn("1 row without a needed value was left out", report.compose(facts)[1])

    def test_missing_period_is_explained(self):
        spec = {**SPEC, "baseline": {"start": "2026-10-01", "end": "2026-10-31"}, "current": {"start": "2026-11-01", "end": "2026-11-30"}}
        with self.assertRaisesRegex(verification.Unsupported, "October 2026.*2026-07-10 to 2026-09-25"):
            facts_for(spec)


class Plans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = intake.describe(CSV)

    def plan(self, question=QUESTION, base=SPEC, **changes):
        spec = AnalysisSpec.model_validate({**base, **changes})
        return verification.spec_errors(spec, self.profile), verification.plan_findings(question, spec, self.profile)

    def test_good_plan(self):
        self.assertEqual(self.plan(), ([], []))

    def test_wrong_periods_dimension_and_direction(self):
        july = {"start": "2026-07-01", "end": "2026-07-31"}
        self.assertIn("calendar months", self.plan(baseline=july)[1][0])
        self.assertIn("calendar months", self.plan(current={"start": "2026-09-01", "end": "2026-09-29"})[1][0])
        self.assertIn("region", self.plan(contributors=["product"])[1][0])
        self.assertIn("direction", self.plan(direction="increase")[1][0])
        self.assertTrue(self.plan(base=BREAKDOWN)[1])
        self.assertTrue(self.plan("Which category sold least last month?", BREAKDOWN)[1])
        self.assertTrue(self.plan("Best category last month?", BREAKDOWN, current=july)[1])

    def test_impossible_plans(self):
        for change in ({"dimension": "customer_name"}, {"dimension": "unknown"}, {"dimension": "units"}, {"contributors": ["category"]},
                       {"baseline": SPEC["current"], "current": SPEC["baseline"]}, {"date_column": None}, {"dimension": "@month"},
                       {"measure": {**MEASURE, "units": "region"}}, {"measure": {**MEASURE, "unit_price": "units"}}):
            with self.subTest(str(change)):
                self.assertTrue(self.plan(**change)[0])


class Answers(unittest.TestCase):
    def test_answer_uses_verified_values_only(self):
        facts, _ = facts_for()
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Electronics fell 32.67%.")
        for part in ("7,500", "5,050", "2,450", "South", "91.84%", "not why", "units of the file"):
            self.assertIn(part, answer)

    def test_currency_comes_from_data_or_question(self):
        self.assertIn("₹7,500", report.compose(facts_for(question=QUESTION + " Amounts are in rupees.")[0])[1])
        self.assertIn("$7,500", report.compose(facts_for(data=CSV.replace(b",100,", b",$100,").replace(b",200,", b",$200,").replace(b",50,0", b",$50,0")
                                                         .replace(b",60,0.1", b",$60,0.1").replace(b",20,0,", b",$20,0,"))[0])[1])

    def test_no_decline(self):
        spec = {**SPEC, "filters": [{"column": "category", "value": "Fashion"}]}
        self.assertIn("No category had a decline", report.compose(facts_for(spec)[0])[1])

    def test_charts_are_drawn_from_verified_values(self):
        facts, _ = facts_for()
        heights = [[round(p.get_height(), 6) for p in c] for c in report.figure(facts.charts[0]).axes[0].containers]
        self.assertEqual(heights, [s.values for s in facts.charts[0].series])
        self.assertEqual([report.file_name(c) for c in facts.charts], ["category_trend.png", "region_breakdown.png"])
        self.assertTrue(report.png(facts.charts[0]).startswith(b"\x89PNG"))
        falling = report.figure(facts.charts[1])
        falling.canvas.draw()
        axes = falling.axes[0]
        self.assertIn("0", [t.get_text() for t in axes.texts])
        self.assertTrue(all(t.get_window_extent().y1 < axes.title.get_window_extent().y0 for t in axes.texts))
        odd = facts.charts[0].model_copy(update={"title": r"$\frac{1}{0}$ and _x^", "categories": ["$a$", "b" * 90, "c"]})
        self.assertTrue(report.png(odd))


if __name__ == "__main__":
    unittest.main()
