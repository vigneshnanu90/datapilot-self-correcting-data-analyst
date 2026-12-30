"""Rates are calculated as fractions and shown as percentages. The two may never be mixed up."""
import copy
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from support import CSV, MEASURE, SPEC, FakeSandbox, Script, code_reply, facts_for, good_result, ok, plan_reply, review_reply, script
from test_workflow import WorkflowCase

from app.ai import prompts, report, verification, workflow
from app.ai.contracts import AnalysisSpec, ScriptResult
from app.ai.sandbox import DockerSandbox
from app.services import intake

QUESTION = ("Which product in the Electronics category experienced the largest increase in average discount in September 2026 compared with August 2026? "
            "Show the average discount for both months and the increase in percentage points.")
EMPTY = dict.fromkeys(MEASURE)
RETAIL = os.getenv("DATAPILOT_RETAIL_CSV")


def spec(column="discount", **changes):
    return {**SPEC, "measure": {**EMPTY, "op": "mean", "value": column}, "dimension": "product", "contributors": [], "direction": "increase",
            "filters": [{"column": "category", "value": "Electronics"}], **changes}


def table(column, pairs):
    """pairs maps a product to its August and September cell."""
    lines = [f"order_date,category,product,units,unit_price,{column}"]
    for product, cells in pairs.items():
        for month, cell in zip(("08", "09"), cells):
            lines += [f"2026-{month}-{day:02},Electronics,{product},1,100,{cell}" for day in range(1, 7)]
    return "\n".join(lines).encode()


FRACTIONS = {"Alpha": ("0.10", "0.30"), "Beta": ("0.20", "0.25"), "Gamma": ("0.30", "0.10")}
SIGNS = {"Alpha": ("10%", "30%"), "Beta": ("20%", "25%"), "Gamma": ("30%", "10%")}
POINTS = {"Alpha": ("10", "30"), "Beta": ("20", "25"), "Gamma": ("30", "10")}


def rates(pairs=None, column="discount", question=QUESTION, **changes):
    return facts_for(spec(column, **changes), table(column, pairs or FRACTIONS), question)


def times_hundred(result, unit=None):
    """What the Coder did in the failed run."""
    for c in result["claims"]:
        if c["unit"] == "value":
            c["value"] = c["value"] * 100
            c["unit"] = unit or c["unit"]


class Scales(unittest.TestCase):
    def scale(self, column, *cells):
        profile = intake.describe(table(column, {"Alpha": cells[:2], "Beta": cells[2:] or cells[:2]}))
        return next(c for c in profile["columns"] if c["name"] == column)["scale"]

    def test_known_scales(self):
        self.assertEqual(self.scale("discount", "0.10", "0.30"), "fraction")
        self.assertEqual(self.scale("margin", "10%", "30%"), "sign")
        self.assertEqual(self.scale("discount_pct", "10%", "0"), "sign")
        for header in ("discount_pct", "Discount %", "conversionPercent", "margin percentage"):
            self.assertEqual(self.scale(header, "10", "0.5"), "points", header)

    def test_uncertain_scales_and_other_numbers(self):
        for header, cells in (("discount_pct", ("0.10", "0.30")), ("margin %", ("0", "1")), ("conversion_rate", ("0.02", "0.05")), ("tax rate", ("18", "20"))):
            self.assertEqual(self.scale(header, *cells), "unclear", header)
        for header in ("score", "percentile", "separate", "operation"):
            self.assertIsNone(self.scale(header, "0.10", "0.30"), header)
        self.assertIsNone(self.scale("hourly_rate", "$25", "$30"))

    def test_discounts_out_of_range_are_still_refused(self):
        for column, cell in (("discount", "10"), ("discount_pct", "120"), ("discount_pct", "-5")):
            with self.subTest(column), self.assertRaisesRegex(intake.InvalidCsv, "fractions from 0 to 1"):
                self.scale(column, cell, "20")

    def test_profiles_stored_before_scales_existed(self):
        data = table("discount_pct", POINTS)
        new = intake.describe(data)
        old = copy.deepcopy(new)
        for c in old["columns"]:
            c.pop("scale", None)
        self.assertEqual(intake.with_scales(data, old), new)
        self.assertIs(intake.with_scales(data, new), new)


class Meaning(unittest.TestCase):
    def answer(self, *args, **kwargs):
        return report.compose(rates(*args, **kwargs)[0])

    def test_every_way_of_writing_gives_the_same_fractions_and_answer(self):
        for column, pairs in (("discount", FRACTIONS), ("discount", SIGNS), ("discount_pct", POINTS)):
            with self.subTest(column, first=pairs["Alpha"]):
                facts, _ = rates(pairs, column)
                self.assertEqual(facts.ranked[0], ("Alpha", (Decimal("0.1"), Decimal("0.3"), Decimal("0.2"))))
                headline, answer, _ = report.compose(facts)
                self.assertEqual(headline, "Alpha rose by 20 percentage points.")
                self.assertIn("10% in August 2026 to 30% in September 2026, up 20 percentage points.", answer)
                self.assertIn("Relative to August 2026, it rose 200.00%.", answer)
                self.assertNotIn("units of the file", answer)

    def test_relative_change_is_a_separate_claim(self):
        facts, _ = rates()
        values = {k[0]: v for k, v in facts.expected.items() if k[1] == (("product", "Alpha"),)}
        self.assertEqual((values["change"], values["pct_change"]), (Decimal("0.2"), 200))

    def test_decrease(self):
        headline, answer, _ = self.answer(direction="decrease", question="Which product had the largest decrease in average discount in September vs August?")
        self.assertEqual(headline, "Gamma fell by 20 percentage points.")
        self.assertIn("30% in August 2026 to 10% in September 2026, down 20 percentage points.", answer)
        self.assertIn("it fell 66.67%", answer)

    def test_zero_baseline(self):
        headline, answer, _ = self.answer({"Alpha": ("0", "0.30"), "Beta": ("0.1", "0.1")})
        self.assertEqual(headline, "Alpha rose by 30 percentage points.")
        self.assertIn("0% in August 2026 to 30%", answer)
        self.assertIn("There is no relative change, because August 2026 was zero.", answer)

    def test_negative_rates(self):
        _, answer, _ = self.answer({"Alpha": ("-10%", "5%"), "Beta": ("1%", "2%")}, "margin")
        self.assertIn("-10% in August 2026 to 5% in September 2026, up 15 percentage points.", answer)
        self.assertIn("because August 2026 was negative", answer)

    def test_small_and_single_points(self):
        self.assertEqual([report.amount(Decimal(v), "fraction") for v in ("0.1", "0.125", "0.0025", "0", "-0.05", "1.5")], ["10%", "12.50%", "0.25%", "0%", "-5%", "150%"])
        self.assertEqual([report.difference(Decimal(v), "fraction") for v in ("0.01", "-0.2")], ["1 percentage point", "20 percentage points"])

    def test_uncertain_scale(self):
        pairs = {"Alpha": ("0.10", "0.30"), "Beta": ("0.20", "0.25")}
        with self.assertRaisesRegex(verification.Unsupported, "0.10 could mean 10% or 0.10%"):
            rates(pairs, "discount_pct")
        _, answer, _ = self.answer(pairs, "discount_pct", question="Which product had the largest increase in average discount pct in September vs August?")
        self.assertIn("0.10 in August 2026 to 0.30 in September 2026", answer)
        self.assertIn("does not mark discount_pct as a percentage", answer)
        self.assertNotIn("points", answer)
        # Revenue would be wrong by a factor if this were guessed.
        revenue = spec(measure={**MEASURE, "discount": "discount_pct"})
        with self.assertRaises(verification.Unsupported):
            facts_for(revenue, table("discount_pct", pairs), "Which product had the largest increase in revenue in September vs August?")

    def test_revenue_with_percentage_points(self):
        plans = [spec(measure={**MEASURE, "discount": c}) for c in ("discount", "discount_pct")]
        a, b = (facts_for(p, table(p["measure"]["discount"], v), "")[0].ranked for p, v in zip(plans, (FRACTIONS, POINTS)))
        self.assertEqual(a, b)
        self.assertEqual(dict(a)["Alpha"], (540, 420, -120))

    def test_chart_is_converted_exactly_once(self):
        chart = rates()[0].charts[0]
        self.assertEqual((chart.unit, chart.y_label, chart.series[1].values[0]), ("fraction", "Average discount (fraction)", 0.3))
        shown = report.display(chart)
        self.assertEqual((shown.unit, shown.y_label, shown.series[1].values[0]), ("%", "Average discount (%)", 30))
        self.assertIs(report.display(shown), shown)
        axes = report.figure(shown).axes[0]
        self.assertIn("30%", [t.get_text() for t in axes.texts])
        self.assertEqual(axes.get_ylabel(), "Average discount (%)")


class Agreement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts, cls.profile = rates()

    def findings(self, change=None):
        result = good_result(self.facts)
        if change:
            change(result)
        return verification.result_findings(ScriptResult.model_validate(result), self.facts)

    def test_fractions_pass_and_percentages_do_not(self):
        self.assertEqual(self.findings(), [])
        found = " ".join(self.findings(times_hundred))
        self.assertIn("100 times too large", found)
        self.assertIn("Rates stay fractions", " ".join(self.findings(lambda r: times_hundred(r, "percent"))))
        self.assertTrue(self.findings(lambda r: r["charts"][0]["series"][0]["values"].__setitem__(0, 10)))

    def test_half_a_percentage_point_is_an_error(self):
        def nudge(by):
            return lambda r: r["claims"][0].update(value=r["claims"][0]["value"] + by)
        self.assertTrue(self.findings(nudge(0.004)))
        self.assertEqual(self.findings(nudge(0.00004)), [])

    def test_reviewer_reads_what_the_verifier_checked(self):
        text = prompts.review_request(QUESTION, self.facts.spec, self.facts, report.compose(self.facts)[1], [])
        for part in ("Alpha | baseline | 2026-08-01..2026-08-31 | value | 0.1, shown as 10%", "0.3, shown as 30%", "0.2, shown as 20 percentage points",
                     "200.0% relative change", "-0.2, shown as -20 percentage points", '"y_label": "Average discount (%)"'):
            self.assertIn(part, text)
        self.assertTrue(text.endswith("Findings:\nnone"))
        self.assertIn("0.10 and 10% are the same value", prompts.REVIEWER)

    def test_coder_is_told_the_scale(self):
        text = prompts.code_request(self.profile, QUESTION, self.facts.spec, self.facts.charts)
        self.assertIn("Do not multiply them by 100", text)
        self.assertIn("rate as a fraction", text)
        self.assertIn("divide by 100", prompts.describe(intake.describe(table("discount_pct", POINTS)), QUESTION))
        revenue = AnalysisSpec.model_validate(SPEC)
        self.assertNotIn("This measure is a rate", prompts.code_request(intake.describe(CSV), "", revenue, []))

    def test_script_in_docker_agrees(self):
        for column, pairs in (("discount", FRACTIONS), ("discount_pct", POINTS)):
            with self.subTest(column), tempfile.TemporaryDirectory() as folder:
                data = table(column, pairs)
                path = Path(folder) / "rates.csv"
                path.write_bytes(data)
                outcome = DockerSandbox().run(script(spec(column), data, QUESTION), path, [])
                self.assertEqual(outcome.code, "ok", outcome.message)
                self.assertEqual(verification.result_findings(outcome.result, facts_for(spec(column), data, QUESTION)[0]), [])


class Loops(WorkflowCase):
    """The failed run: a right result is rejected for its format, "repaired" into a wrong one, and so on."""
    FEEDBACK = "The increase is not reported in percentage points."

    def play_rates(self, script_, *outcomes):
        facts, _ = rates()
        data = table("discount", FRACTIONS)
        with mock.patch("test_workflow.CSV", data):
            return self.play(script_, FakeSandbox(*(ok(change, facts) for change in outcomes)), QUESTION)

    def test_first_right_result_is_approved_with_percentages(self):
        status = self.play_rates(Script(planner=[plan_reply(spec())]), None)
        self.assertEqual((status["status"], len(self.messages)), ("approved", 4))
        self.assertIn("up 20 percentage points", status["report"]["answer"])

    def test_oscillation_ends_with_an_explanation(self):
        script_ = Script(planner=[plan_reply(spec())], coder=[code_reply(f"print({i})") for i in range(4)], reviewer=[review_reply("rejected", self.FEEDBACK)])
        status = self.play_rates(script_, None, lambda r: times_hundred(r, "percent"), None, lambda r: times_hundred(r, "percent"))
        self.assertEqual((status["status"], status["failure"]["code"], len(self.messages)), ("failed", "correction_loop", 10))
        self.assertIn("rejected the same answer twice", status["failure"]["message"])
        self.assertIn(self.FEEDBACK, status["failure"]["message"])
        self.assertEqual(self.messages[-1], ("reviewer", "rejected"))

    def test_coder_is_told_to_keep_verified_values(self):
        script_ = Script(planner=[plan_reply(spec())], reviewer=[review_reply("rejected", self.FEEDBACK), review_reply()])
        self.assertEqual(self.play_rates(script_, None)["status"], "approved")
        repair = [t for r, t, _ in script_.seen if r == "coder"][1]
        self.assertIn("Reviewer: " + self.FEEDBACK, repair)
        self.assertIn("keep their numbers, units and scale", repair)

    def test_unchanged_script_with_the_same_findings(self):
        status = self.play_rates(Script(planner=[plan_reply(spec())]), times_hundred)
        self.assertEqual((status["failure"]["code"], len(self.messages)), ("correction_loop", 7))
        self.assertIn("100 times too large", status["failure"]["message"])

    def test_wrong_values_are_never_approved(self):
        coder = [code_reply(f"print({i})") for i in range(4)]
        status = self.play_rates(Script(planner=[plan_reply(spec())], coder=coder, reviewer=[review_reply("approved")]), times_hundred)
        self.assertEqual((status["status"], status["failure"]["code"], len(self.messages)), ("failed", "correction_loop", 10))

    def test_progress_is_not_a_loop(self):
        def one(r):
            r["claims"][0]["value"] = 0.9

        def two(r):
            r["claims"][1]["value"] = 0.9
        coder = [code_reply(f"print({i})") for i in range(3)]
        status = self.play_rates(Script(planner=[plan_reply(spec())], coder=coder), one, two, None)
        self.assertEqual((status["status"], len(self.messages)), ("approved", 10))

    def test_second_try_at_the_same_finding_is_allowed(self):
        coder = [code_reply(f"print({i})") for i in range(3)]
        status = self.play_rates(Script(planner=[plan_reply(spec())], coder=coder), times_hundred, times_hundred, None)
        self.assertEqual((status["status"], len(self.messages)), ("approved", 10))

    def test_a_new_plan_is_not_a_loop(self):
        other = spec(direction="increase", filters=[])
        script_ = Script(planner=[plan_reply(other)], coder=[code_reply(), code_reply(revised=spec())],
                         reviewer=[review_reply("rejected", "Use Electronics only."), review_reply("rejected", "Use Electronics only."), review_reply()])
        facts = [facts_for(s, table("discount", FRACTIONS), QUESTION)[0] for s in (other, spec())]
        with mock.patch("test_workflow.CSV", table("discount", FRACTIONS)), mock.patch.object(verification, "plan_findings", return_value=[]):
            status = self.play(script_, FakeSandbox(ok(facts=facts[0]), ok(facts=facts[1])), QUESTION)
        self.assertEqual((status["status"], len(self.messages)), ("approved", 10))

    def test_uncertain_scale_stops_before_the_coder_is_paid(self):
        script_ = Script(planner=[plan_reply(spec("discount_pct"))])
        with mock.patch("test_workflow.CSV", table("discount_pct", FRACTIONS)):
            status = self.play(script_, FakeSandbox(), QUESTION.replace("discount", "discount_pct"))
        self.assertEqual((status["failure"]["code"], script_.calls), ("unsupported_question", ["planner"]))
        self.assertIn("percent sign", status["failure"]["message"])

    def test_limits_are_unchanged(self):
        from app.ai import budget
        from app.ai.contracts import MESSAGE_LIMIT
        self.assertEqual((MESSAGE_LIMIT, budget.RUN_LIMIT, budget.TOTAL_LIMIT, workflow.RUN_SECONDS), (12, Decimal("0.25"), Decimal("5"), 600))


@unittest.skipUnless(RETAIL, "Set DATAPILOT_RETAIL_CSV to the path of DataPilot-Retail-2026.csv")
class Retail(unittest.TestCase):
    """The file of the failed run. Expected values are added up here without application code."""

    @classmethod
    def setUpClass(cls):
        import csv
        cls.data = Path(RETAIL).read_bytes()
        cls.profile = intake.describe(cls.data)
        cls.rows = intake.records(cls.data, cls.profile)
        cls.raw = list(csv.DictReader(cls.data.decode("utf-8-sig").splitlines()))

    def facts(self, plan, question=""):
        return verification.calculate(self.rows, AnalysisSpec.model_validate(plan), self.profile, question)

    def test_failed_question(self):
        means = {}
        for r in self.raw:
            if r["category"] == "Electronics" and r["order_date"][:7] in ("2026-08", "2026-09"):
                means.setdefault((r["product"], r["order_date"][5:7]), []).append(Decimal(r["discount"]))
        means = {k: sum(v) / len(v) for k, v in means.items()}
        best = max({p for p, _ in means}, key=lambda p: means[p, "09"] - means[p, "08"])
        facts = self.facts(spec(), QUESTION)
        self.assertEqual(facts.ranked[0], (best, (means[best, "08"], means[best, "09"], means[best, "09"] - means[best, "08"])))
        self.assertEqual(best, "Earbuds X2")
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Earbuds X2 rose by 20 percentage points.")
        self.assertIn("10% in August 2026 to 30% in September 2026, up 20 percentage points", answer)

    def test_city_ranking_and_revenue(self):
        totals = {}
        for r in self.raw:
            totals[r["city"]] = totals.get(r["city"], 0) + Decimal(r["units"]) * Decimal(r["unit_price"]) * (1 - Decimal(r["discount"]))
        plan = {**SPEC, "kind": "breakdown", "dimension": "city", "contributors": [], "date_column": None, "baseline": None, "current": None, "direction": "highest"}
        facts = self.facts(plan, "Which city has the highest sales")
        self.assertEqual(dict(facts.ranked), totals)
        self.assertEqual(facts.ranked[0][0], max(totals, key=totals.get))
        self.assertEqual(facts.unit, "file units")
        answer = report.compose(facts)[1]
        self.assertNotIn("percentage point", answer)
        self.assertIn("% of the total", answer)


if __name__ == "__main__":
    unittest.main()
