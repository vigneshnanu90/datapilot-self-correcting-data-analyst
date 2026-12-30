"""Number conditions, absolute sums and tied ranks. Expected values are written by hand or added up without application code."""
import copy
import csv
import json
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from support import MEASURE, SPEC, FakeSandbox, Script, code_reply, facts_for, good_result, ok, plan_reply, script
from test_workflow import WorkflowCase

from app.ai import followup, prompts, report, verification
from app.ai.contracts import AnalysisSpec, Condition, ScriptResult
from app.ai.sandbox import DockerSandbox
from app.services import intake

QUESTION = """Which product category recorded the highest quantity of returned units during 2026?

Consider transactions with negative units as product returns. Calculate the absolute quantity of returned units for each category, rank all five categories and show their percentage contribution to total returned units.

If multiple categories have the same highest quantity, explicitly identify all tied categories."""
RETAIL = os.getenv("DATAPILOT_RETAIL_CSV")
YEAR = {"start": "2026-01-01", "end": "2026-12-31"}
BELOW = {"column": "units", "op": "<", "value": 0}


def measure(op, value="units"):
    return {**dict.fromkeys(MEASURE), "op": op, "value": value}


RETURNS = {**SPEC, "kind": "breakdown", "measure": measure("sum_abs"), "dimension": "category", "contributors": [], "baseline": None, "current": YEAR,
           "direction": "highest", "show": 0, "conditions": [BELOW]}


def table(groups, header="order_date,category,product,units,unit_price,discount"):
    """groups maps a category to its quantities. Positive sales of 100 are added to every category."""
    rows = [header]
    for i, (name, units) in enumerate(groups.items()):
        rows += [f"2026-{1 + n % 12:02}-05,{name},Product {i % 2},{u},10,0.{n % 3}" for n, u in enumerate([100, 100, 100, *units])]
    return "\n".join(rows).encode()


# -2 -5 -10, zero, a missing quantity, and Toys without returns.
MIXED = table({"Books": [-2, -5, -10], "Home": [-1, -1, -1, -1, 0], "Sports": [-3, "", 0], "Toys": [7, 0]})
FIVE = table({c: [-2, -5] for c in ("Books", "Electronics", "Fashion", "Home", "Sports")})


class Case(unittest.TestCase):
    def facts(self, data=MIXED, question="", **changes):
        return facts_for({**RETURNS, **changes}, data, question)[0]

    def findings(self, facts, change=None):
        result = copy.deepcopy(good_result(facts))
        if change:
            change(result)
        return " ".join(verification.result_findings(ScriptResult.model_validate(result), facts))


class AbsoluteSums(Case):
    def test_returned_quantity(self):
        facts = self.facts()
        self.assertEqual(facts.ranked, [("Books", 17), ("Home", 4), ("Sports", 3), ("Toys", 0)])
        self.assertEqual((facts.used, facts.left_out), (8, 1))
        shown = report.table(facts)
        self.assertEqual(shown["rows"], [["1", "Books", "17", "70.83%"], ["2", "Home", "4", "16.67%"], ["3", "Sports", "3", "12.50%"], ["4", "Toys", "0", "0.00%"]])
        self.assertEqual(facts.charts[0].title, "Total absolute units by category, 2026, only units below 0")
        self.assertEqual((facts.charts[0].type, facts.charts[0].series[0].values), ("bar", [17, 4, 3, 0]))

    def test_unique_winner_in_the_answer(self):
        headline, answer, _ = report.compose(self.facts())
        self.assertEqual(headline, "Books is highest.")
        for part in ("17, 70.83% of the total.", "Next is Home with 4.", "All 4 together make 24.", "Only rows with units below 0 are included.",
                     "negative values count as positive amounts", "1 row without a needed value was left out"):
            self.assertIn(part, answer)

    def test_condition_comes_before_the_absolute_value(self):
        # |units| > 0 would keep the sales of 100 as well.
        self.assertEqual(self.facts(conditions=[{"column": "units", "op": ">", "value": 0}]).ranked[0], ("Toys", 307))
        self.assertEqual(dict(self.facts(conditions=None).ranked)["Books"], 317)
        self.assertEqual(dict(self.facts(conditions=None, measure=measure("sum")).ranked)["Books"], 283)

    def test_the_group_without_returns_is_the_lowest(self):
        self.assertEqual(report.compose(self.facts(direction="lowest"))[0], "Toys is lowest.")

    def test_no_returns_at_all(self):
        with self.assertRaisesRegex(verification.Unsupported, "no rows with units below 0"):
            self.facts(table({"Books": [1], "Home": [0]}))

    def test_zero_denominator(self):
        facts = self.facts(conditions=[{"column": "units", "op": "=", "value": 0}])
        self.assertTrue(all(v == 0 for _, v in facts.ranked))
        self.assertTrue(all(v is None for k, v in facts.expected.items() if k[0] == "share"))
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Books, Home, Sports and Toys tie for highest.")
        self.assertIn("There are no shares, because the total is zero.", answer)
        self.assertNotIn("Share", report.table(facts)["columns"])
        self.assertEqual(self.findings(facts), "")
        self.assertTrue(report.png(facts.charts[0]).startswith(b"\x89PNG"))

    def test_other_measures_and_months(self):
        self.assertEqual(dict(self.facts(measure=measure("count", None)).ranked), {"Home": 4, "Books": 3, "Sports": 1, "Toys": 0})
        means = dict(self.facts(measure=measure("mean")).ranked)
        self.assertEqual({k: round(v, 4) for k, v in means.items()}, {"Home": -1, "Sports": -3, "Books": Decimal("-5.6667")})
        months = self.facts(dimension="@month", show=None)
        self.assertEqual(dict(months.ranked), {"2026-01": 0, "2026-02": 0, "2026-03": 0, "2026-04": 6, "2026-05": 6, "2026-06": 11, "2026-07": 1, "2026-08": 0})
        self.assertEqual(months.gaps, [f"2026-{m:02}" for m in range(9, 13)])

    def test_comparison_of_periods(self):
        data = b"order_date,category,units\n" + b"".join(b"2026-%s,%s,%d\n" % r for r in (
            (b"08-01", b"A", -2), (b"09-01", b"A", -9), (b"08-02", b"B", 5), (b"09-02", b"B", -4), (b"08-03", b"C", 5), (b"09-03", b"C", 6), (b"08-04", b"A", 3), (b"08-05", b"B", 3)))
        facts = facts_for({**RETURNS, "kind": "compare", "direction": "increase", "baseline": SPEC["baseline"], "current": SPEC["current"]}, data, "")[0]
        self.assertEqual(facts.ranked, [("A", (2, 9, 7)), ("B", (0, 4, 4)), ("C", (0, 0, 0))])
        self.assertIsNone(facts.expected[verification.key("pct_change", [("category", "B")], "2026-08-01..2026-08-31>2026-09-01..2026-09-30", "percent", "baseline")])


class Conditions(Case):
    def kept(self, *conditions, **changes):
        return self.facts(measure=measure("count", None), conditions=[dict(zip(("column", "op", "value"), c)) for c in conditions], **changes).used

    def test_every_operator(self):
        # Quantities: 100 x12, 7, 0 x3, -1 x4, -2, -3, -5, -10 and one missing.
        for op, value, want in (("=", -1, 4), ("!=", -1, 20), ("<", -2, 3), ("<=", -2, 4), (">", 7, 12), (">=", 7, 13), ("=", 0, 3), ("<", -2.5, 3), (">", -0.5, 16)):
            with self.subTest(op=op, value=value):
                self.assertEqual(self.kept(("units", op, value)), want)

    def test_range_and_category(self):
        self.assertEqual(self.kept(("units", ">=", -5), ("units", "<", 0)), 7)
        facts = self.facts(dimension="product", filters=[{"column": "category", "value": "books"}])
        self.assertEqual(facts.ranked, [("Product 0", 17)])
        self.assertIn("Only rows with category books and units below 0 are included.", report.compose(facts)[1])

    def test_decimals_and_rates(self):
        header = "order_date,category,product,units,unit_price,"
        for name, cells, scale in (("discount", ("0.05", "0.10", "0.25"), "fraction"), ("discount", ("5%", "10%", "25%"), "sign"), ("discount pct", ("5", "10", "25"), "points")):
            data = "\n".join([header + name, *(f"2026-01-0{d},A,P,1,1.5,{c}" for c in cells for d in (1, 2))]).encode()
            facts, profile = facts_for({**RETURNS, "measure": measure("sum"), "conditions": [{"column": name, "op": ">=", "value": 0.1}]}, data, "")
            self.assertEqual((next(c["scale"] for c in profile["columns"] if c["name"] == name), facts.ranked), (scale, [("A", 4)]))
            self.assertIn(f"{name} of at least 10%", report.compose(facts)[1])

    def errors(self, *conditions):
        spec = AnalysisSpec.model_validate({**RETURNS, "conditions": [dict(zip(("column", "op", "value"), c)) for c in conditions]})
        return " ".join(verification.spec_errors(spec, intake.describe(MIXED)))

    def test_invalid_columns(self):
        self.assertEqual(self.errors(("units", "<", 0)), "")
        for column in ("category", "order_date", "nothing"):
            self.assertIn("A condition needs an available number column", self.errors((column, "<", 0)))
        self.assertIn("different conditions", self.errors(("units", "<", 0), ("units", "<", 0)))
        self.assertIn("different conditions", self.errors(*(("units", ">", n) for n in range(5))))

    def test_values_and_operators_are_typed(self):
        for change in ({"value": "0"}, {"value": "units"}, {"value": None}, {"value": True}, {"value": float("nan")}, {"value": float("inf")}, {"op": "=="}, {"op": "in"}, {"extra": 1}):
            with self.subTest(change), self.assertRaises(ValidationError):
                Condition.model_validate({**BELOW, **change})

    def test_old_plans(self):
        old = {k: v for k, v in RETURNS.items() if k not in ("conditions", "show")}
        self.assertIsNone(AnalysisSpec.model_validate(old).conditions)


class Ties(Case):
    def test_competition_ranks(self):
        self.assertEqual(verification.ranks([9, 9, 5, 5, 5, 1]), [1, 1, 3, 3, 3, 6])

    def test_two_way_tie(self):
        facts = self.facts(table({"Home": [-4, -3], "Books": [-7], "Sports": [-5], "Toys": [-1]}))
        self.assertEqual([r[:2] for r in report.table(facts)["rows"]], [["1", "Books"], ["1", "Home"], ["3", "Sports"], ["4", "Toys"]])
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Books and Home tie for highest.")
        self.assertIn("Books and Home had the highest total absolute units in 2026: 7, 35.00% of the total each.", answer)
        self.assertIn("Next is Sports with 5.", answer)

    def test_five_way_tie(self):
        facts = self.facts(FIVE)
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Books, Electronics, Fashion, Home and Sports tie for highest.")
        self.assertIn("All 5 are equal. All 5 together make 35.", answer)
        self.assertEqual({(r[0], r[2], r[3]) for r in report.table(facts)["rows"]}, {("1", "7", "20.00%")})

    def test_top_n_boundary(self):
        data = table({"A": [-9], "B": [-5], "C": [-5], "D": [-5], "E": [-1]})
        facts = self.facts(data, show=2)
        self.assertEqual([r[:2] for r in report.table(facts)["rows"]], [["1", "A"], ["2", "B"], ["2", "C"], ["2", "D"]])
        self.assertIn("(top 2 and ties, 4 of 5)", facts.charts[0].title)
        self.assertIn("top 2 and ties, 4 of 5", report.table(facts)["title"])
        # The share uses all 25 units, not only the 24 that are listed.
        self.assertEqual(report.table(facts)["rows"][0][3], "36.00%")
        self.assertEqual(self.findings(facts), "")
        self.assertEqual(self.facts(data, show=1).listed, 1)
        self.assertEqual(self.facts(data, show=4).charts[0].title[-12:], "(top 4 of 5)")

    def test_many_ties_are_counted_and_not_hidden(self):
        facts = self.facts(table({f"T{i:03}": [-1] for i in range(120)}), show=3)
        self.assertEqual((facts.listed, facts.hidden), (3, 117))
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "120 groups tie for highest.")
        self.assertIn("117 more tie with the last group shown", answer)
        self.assertIn("and 90 more had the highest", answer)

    def test_exact_values_decide(self):
        rows = [("A", "0.1"), ("A", "0.2"), ("B", "0.3"), ("C", "0.3000001")]
        data = ("order_date,category,amount\n" + "\n".join(f"2026-01-0{d},{c},{v}" for c, v in rows for d in range(1, 6))).encode()
        spec = {"conditions": None, "measure": measure("sum", "amount")}
        self.assertEqual([r[0] for r in report.table(self.facts(data, **spec))["rows"]], ["1", "2", "2"])
        # 1/3 and 2/6 are equal averages, also as a change.
        data = b"order_date,category,amount\n" + b"".join(b"2026-01-01,%s,%d\n" % (c, v) for c, vs in ((b"A", (1, 0, 0)), (b"B", (1, 1, 0, 0, 0, 0))) for v in vs)
        self.assertEqual(report.compose(self.facts(data, conditions=None, measure=measure("mean", "amount")))[0], "A and B tie for highest.")

    def test_tied_changes_and_months(self):
        rows = [f"2026-0{m}-0{d},{c},{'North' if d < 3 else 'South'},{10 if m == 8 else 10 - drop}" for c, drop in (("A", 4), ("B", 4), ("C", 1)) for m in (8, 9) for d in range(1, 6)]
        data = ("order_date,category,region,units\n" + "\n".join(rows)).encode()
        facts = facts_for({**SPEC, "measure": measure("sum"), "contributors": ["region"]}, data, "")[0]
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "A and B fell by 20 each.")
        self.assertIn("The split is shown for A, the first of them by name.", answer)
        facts = self.facts(data, conditions=None, measure=measure("sum"), dimension="@month", show=None, filters=[{"column": "category", "value": "A"}])
        self.assertIn("August 2026 is highest", report.compose(facts)[0])

    def test_suggestion_does_not_pick_one_of_the_winners(self):
        facts, profile = facts_for(RETURNS, FIVE, QUESTION)
        text = followup.suggest(facts, intake.records(FIVE, profile), profile)
        self.assertNotIn("Books", text)
        facts, profile = facts_for(RETURNS, MIXED, QUESTION)
        spec = AnalysisSpec.model_validate({**RETURNS, "show": None})
        self.assertEqual(followup.ask(spec), "Which category for rows with units below 0 had the highest total absolute units in 2026?")


class WrongResults(Case):
    def test_wrong_aggregations(self):
        facts = self.facts()
        others = {"counted rows": {"measure": measure("count", None)}, "signed sum": {"measure": measure("sum")}, "without the condition": {"conditions": None}}
        for name, change in others.items():
            with self.subTest(name):
                wrong = good_result(self.facts(**change))
                wrong["charts"] = good_result(facts)["charts"]
                found = " ".join(verification.result_findings(ScriptResult.model_validate(wrong), facts))
                self.assertIn("The value for total of category=Books", found)

    def test_wrong_claims(self):
        facts = self.facts(table({"Home": [-7], "Books": [-7], "Sports": [-5]}))

        def claim(r, metric, name):
            return next(c for c in r["claims"] if c["metric"] == metric and c["group"][0]["value"] == name)
        self.assertIn("rank of category=Home", self.findings(facts, lambda r: claim(r, "rank", "Home").update(value=2)))
        self.assertIn("rank of category=Sports", self.findings(facts, lambda r: claim(r, "rank", "Sports").update(value=2)))
        self.assertIn("share of category=Home", self.findings(facts, lambda r: claim(r, "share", "Home").update(value=50)))
        self.assertIn("total of category=Books", self.findings(facts, lambda r: claim(r, "total", "Books").update(value=-7)))
        self.assertIn("plotted values", self.findings(facts, lambda r: r["charts"][0]["series"][0]["values"].__setitem__(0, 1)))
        zero = self.facts()
        self.assertIn("Missing: total of category=Toys", self.findings(zero, lambda r: r.update(claims=[c for c in r["claims"] if c["group"][0]["value"] != "Toys"])))

    def test_script_without_absolute_values(self):
        spec = AnalysisSpec.model_validate(RETURNS)
        self.assertIn("Do not count rows", verification.source_findings("n = rows.groupby('category').size()  # abs", spec)[0])
        for good in ("x.abs().sum()", "sum(abs(v) for v in x)", "np.absolute(x)"):
            self.assertEqual(verification.source_findings(good, spec), [])
        self.assertEqual(verification.source_findings("print(1)", AnalysisSpec.model_validate(SPEC)), [])


class Plans(unittest.TestCase):
    def findings(self, question=QUESTION, data=MIXED, **changes):
        return " ".join(verification.plan_findings(question, AnalysisSpec.model_validate({**RETURNS, **changes}), intake.describe(data)))

    def test_the_right_plan_has_no_findings(self):
        # "product category" and "product returns" do not ask for a split by product.
        self.assertEqual(self.findings(), "")

    def test_wrong_plans(self):
        self.assertIn("count only counts rows", self.findings(measure=measure("count", None)))
        self.assertIn("has to be sum_abs", self.findings(measure=measure("sum")))
        for conditions in (None, [], [{**BELOW, "op": ">"}]):
            self.assertIn("conditions has to keep", self.findings(conditions=conditions))
        self.assertIn("show has to be 0", self.findings(show=None))

    def test_columns_that_are_asked_for_are_still_required(self):
        for text in ("Which product had the most returns?", "Returns by product", "Highest sales per product", "Which products and category", "Sales by category and product"):
            self.assertIn("asks about product", self.findings(text), text)
        self.assertIn("asks about category", self.findings("Which product category sold best?", dimension="product"))

    def test_net_questions_need_no_condition(self):
        for text in ("Net units by category, including negative returned units", "Which category has the highest revenue including negative quantities as returns?"):
            self.assertNotIn("conditions", self.findings(text, conditions=None, measure=measure("sum")))

    def test_percent_values_are_fractions(self):
        ten = [{"column": "discount", "op": ">", "value": 10}]
        self.assertIn("10% is 0.1", self.findings("Units by category with a discount above 10%", conditions=ten))
        self.assertNotIn("10%", self.findings("Units by category with a discount above 10%", conditions=[{**ten[0], "value": 0.1}]))


class Agents(WorkflowCase):
    def play_returns(self, script_, *outcomes, data=FIVE):
        with mock.patch("test_workflow.CSV", data):
            return self.play(script_, FakeSandbox(*outcomes), QUESTION)

    def test_failed_question_is_approved(self):
        script_ = Script(planner=[plan_reply(RETURNS)], coder=[code_reply("x.abs()")])
        status = self.play_returns(script_, ok(facts=facts_for(RETURNS, FIVE, QUESTION)[0]))
        self.assertEqual((status["status"], len(self.messages)), ("approved", 4))
        self.assertEqual(status["report"]["headline"], "Books, Electronics, Fashion, Home and Sports tie for highest.")
        self.assertEqual({r[0] for r in status["report"]["ranking"]["rows"]}, {"1"})
        coder, reviewer = (next(t for r, t, _ in script_.seen if r == role) for role in ("coder", "reviewer"))
        for part in ('"op":"sum_abs"', '"op":"<"', "Give them the amount 0", "1, 1, 3"):
            self.assertIn(part, coder)
        for part in ("share a rank", "Home and Sports had the highest", "20.00%", "Only rows with units below 0"):
            self.assertIn(part, reviewer)
        self.assertLess(max(len(t.encode()) for _, t, _ in script_.seen), 30_000)

    def test_counting_is_sent_back_although_the_values_agree(self):
        ones = table({c: [-1, -1] for c in ("Books", "Home")})
        facts = facts_for(RETURNS, ones, QUESTION)[0]
        self.assertEqual(facts.ranked, facts_for({**RETURNS, "measure": measure("count", None)}, ones, QUESTION)[0].ranked)
        status = self.play_returns(Script(planner=[plan_reply(RETURNS)], coder=[code_reply("rows.size()"), code_reply("units.abs().sum()")]), ok(facts=facts), data=ones)
        self.assertEqual((status["status"], [k for r, k in self.messages if r == "reviewer"]), ("approved", ["rejected", "approved"]))

    def test_no_returns_stop_before_the_coder(self):
        script_ = Script(planner=[plan_reply(RETURNS)])
        status = self.play_returns(script_, ok(), data=table({"Books": [1], "Home": [0]}))
        self.assertEqual((status["failure"]["code"], script_.calls), ("unsupported_question", ["planner"]))
        self.assertIn("no rows with units below 0", status["failure"]["message"])


class Docker(Case):
    def test_scripts_agree(self):
        cases = {"mixed": (RETURNS, MIXED), "ties and top N": ({**RETURNS, "show": 2}, table({"A": [-9], "B": [-5], "C": [-2, -3], "D": [-1]})),
                 "zero": ({**RETURNS, "conditions": [{"column": "units", "op": "=", "value": 0}]}, MIXED),
                 "decimals": ({**RETURNS, "measure": MEASURE, "conditions": [{"column": "discount", "op": ">=", "value": 0.1}, BELOW]}, MIXED)}
        for name, (spec, data) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "data.csv"
                path.write_bytes(data)
                outcome = DockerSandbox().run(script(spec, data, ""), path, [])
                self.assertEqual(outcome.code, "ok", outcome.message)
                self.assertEqual(verification.result_findings(outcome.result, facts_for(spec, data, "")[0]), [])


@unittest.skipUnless(RETAIL, "Set DATAPILOT_RETAIL_CSV to the path of DataPilot-Retail-2026.csv")
class Retail(Case):
    def test_known_answer(self):
        data, returned = Path(RETAIL).read_bytes(), {}
        for r in csv.DictReader(data.decode("utf-8-sig").splitlines()):
            if Decimal(r["units"]) < 0:
                returned[r["category"]] = returned.get(r["category"], 0) - Decimal(r["units"])
        self.assertEqual((returned, sum(returned.values())), (dict.fromkeys(("Books", "Electronics", "Fashion", "Home", "Sports"), 16), 80))
        facts, profile = facts_for(RETURNS, data, QUESTION)
        self.assertEqual((dict(facts.ranked), facts.used, facts.left_out), (returned, 80, 0))
        self.assertEqual(verification.plan_findings(QUESTION, facts.spec, profile), [])
        self.assertEqual(report.table(facts)["rows"], [["1", c, "16", "20.00%"] for c in sorted(returned)])
        headline, answer, _ = report.compose(facts)
        self.assertEqual(headline, "Books, Electronics, Fashion, Home and Sports tie for highest.")
        self.assertIn("All 5 together make 80.", answer)
        outcome = DockerSandbox().run(script(RETURNS, data, QUESTION), Path(RETAIL), [])
        self.assertEqual(outcome.code, "ok", outcome.message)
        self.assertEqual(verification.result_findings(outcome.result, facts), [])


if __name__ == "__main__":
    unittest.main()
