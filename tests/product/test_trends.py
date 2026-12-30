"""Time series are not rankings: months are complete and in calendar order, categories are ranked and limited."""
import copy
import csv
import json
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from support import MEASURE, SPEC, FakeSandbox, Script, code_reply, facts_for, good_result, ok, plan_reply, review_reply, script
from test_workflow import WorkflowCase

from app.ai import prompts, report, verification
from app.ai.contracts import AnalysisSpec, ScriptResult
from app.ai.sandbox import DockerSandbox
from app.services import intake

QUESTION = ("Which month in 2026 generated the highest net revenue? Calculate net revenue using units × unit_price × (1 − discount), including negative "
            "quantities as returns. Compare all 12 months, rank them by net revenue, and display the monthly revenue trend in a chart.")
RETAIL = os.getenv("DATAPILOT_RETAIL_CSV")


def period(start, end):
    return {"start": start, "end": end}


YEAR = period("2026-01-01", "2026-12-31")
MONTHS = {**SPEC, "kind": "breakdown", "dimension": "@month", "contributors": [], "baseline": None, "current": YEAR, "direction": "highest"}
CITIES = {**MONTHS, "dimension": "city", "current": None, "date_column": None}


def table(rows):
    """rows holds (date, city, units). Every unit costs 100 without a discount."""
    return "\n".join(["order_date,city,units,unit_price,discount", *(f"{d},{c},{u},100,0" for d, c, u in rows)]).encode()


def year(year_=2026, skip=(), sign=1):
    """Units differ by month, and the order of the values is not the order of the calendar."""
    return [(f"{year_}-{m:02}-{day:02}", f"City {day % 3}", sign * ((m * 5) % 13 + 1)) for m in range(1, 13) if m not in skip for day in (3, 9, 15, 27)]


def cities(count):
    return table([(f"2026-01-{d:02}", f"Town {i:03}", i + 1) for i in range(count) for d in range(1, 6)])


def trend(rows=None, question="", **changes):
    return facts_for({**MONTHS, **changes}, table(rows or year()), question)


class Checks(unittest.TestCase):
    def findings(self, facts, change=None):
        result = copy.deepcopy(good_result(facts))
        if change:
            change(result)
        return verification.result_findings(ScriptResult.model_validate(result), facts)


class MonthlyTrends(Checks):
    def test_all_months_are_ranked_and_charted_in_calendar_order(self):
        facts, _ = trend()
        chart, = facts.charts
        self.assertEqual((chart.id, chart.type, chart.categories), ("trend", "line", [f"2026-{m:02}" for m in range(1, 13)]))
        self.assertEqual(chart.title, "Revenue by month, 2026")
        self.assertEqual(len([k for k in facts.required if k[0] == "rank"]), 12)
        shown = report.table(facts)
        self.assertEqual((shown["columns"], len(shown["rows"])), (["Rank", "Month", "Revenue", "Share"], 12))
        self.assertEqual([r[0] for r in shown["rows"]], [str(i) for i in range(1, 13)])
        self.assertEqual(shown["rows"][0][1:3], ["May 2026", "5,200"])
        self.assertEqual(self.findings(facts), [])

    def test_table_and_chart_use_the_same_values(self):
        facts, _ = trend()
        chart = dict(zip(facts.charts[0].categories, facts.charts[0].series[0].values))
        rows = {r[1]: r[2] for r in report.table(facts)["rows"]}
        self.assertEqual({report.label(facts, m): report.amount(Decimal(str(v)), facts.unit) for m, v in chart.items()}, rows)

    def test_answer_names_highest_lowest_and_total(self):
        headline, answer, _ = report.compose(trend()[0])
        self.assertEqual(headline, "May 2026 is highest.")
        for part in ("May 2026 had the highest revenue in 2026: 5,200", "The lowest was August 2026 with 800", "All 12 months together make"):
            self.assertIn(part, answer)
        headline, answer, _ = report.compose(trend(direction="lowest")[0])
        self.assertEqual(headline, "August 2026 is lowest.")
        self.assertIn("The highest was May 2026 with 5,200", answer)

    def test_wrong_order_values_and_type(self):
        facts, _ = trend()

        def reverse(r):
            r["charts"][0]["categories"].reverse()
            r["charts"][0]["series"][0]["values"].reverse()

        def ranked(r):
            c = r["charts"][0]
            pairs = sorted(zip(c["categories"], c["series"][0]["values"]), key=lambda p: -p[1])[:10]
            c["categories"], c["series"][0]["values"] = [p[0] for p in pairs], [p[1] for p in pairs]

        def swap(r):
            v = r["charts"][0]["series"][0]["values"]
            v[1], v[5] = v[5], v[1]
        for change, words in ((reverse, "all months in calendar order"), (ranked, "all months in calendar order"), (swap, "wrong for 2026-02, 2026-06"),
                              (lambda r: r["charts"][0].update(type="bar"), "type has to be 'line'")):
            with self.subTest(words, change=change.__name__):
                self.assertIn(words, " ".join(self.findings(facts, change)))
        self.assertIn("Missing", " ".join(self.findings(facts, lambda r: r["claims"].pop())))

    def test_several_years_stay_in_calendar_order(self):
        rows = year(2026) + year(2025, sign=2) + year(2024)
        for current in (None, period("2024-01-01", "2026-12-31")):
            facts, _ = trend(rows, current=current)
            months = facts.charts[0].categories
            self.assertEqual((len(months), months), (36, sorted(months)))
            self.assertEqual((months[0], months[11:13], months[-1]), ("2024-01", ["2024-12", "2025-01"], "2026-12"))
            self.assertEqual(len(report.table(facts)["rows"]), 36)
            self.assertEqual(self.findings(facts), [])
        self.assertIn("January 2024 to December 2026", facts.charts[0].title)
        part, _ = trend(rows, current=period("2025-11-01", "2026-02-28"))
        self.assertEqual(part.charts[0].categories, ["2025-11", "2025-12", "2026-01", "2026-02"])

    def test_too_many_months_are_refused_and_not_cut(self):
        rows = [r for y in range(2021, 2027) for r in year(y)]
        self.assertEqual(len(trend(rows, current=period("2022-01-01", "2026-12-31"))[0].charts[0].categories), 60)
        with self.assertRaisesRegex(verification.Unsupported, "up to 60 months, and this one has 72"):
            trend(rows, current=None)

    def test_missing_months_are_open_and_named(self):
        for current in (YEAR, None):
            facts, _ = trend(year(skip=(4, 9)), current=current)
            chart = facts.charts[0]
            self.assertEqual((len(chart.categories), facts.gaps), (12, ["2026-04", "2026-09"]))
            self.assertEqual([c for c, v in zip(chart.categories, chart.series[0].values) if v is None], facts.gaps)
            self.assertEqual(len(report.table(facts)["rows"]), 10)
            self.assertIn("no usable rows for April 2026, September 2026", report.compose(facts)[1])
            self.assertEqual(self.findings(facts), [])

            def zero(r):
                r["charts"][0]["series"][0]["values"][3] = 0
            self.assertIn("2026-04 has no rows, so the value has to be null", " ".join(self.findings(facts, zero)))
        # The end of the year is missing too, and stays part of the requested period.
        self.assertEqual(trend(year(skip=(11, 12)))[0].gaps, ["2026-11", "2026-12"])

    def test_returns_and_negative_months(self):
        rows = [r for r in year() if r[0][5:7] != "03"] + [("2026-03-05", "City 1", 2), ("2026-03-06", "City 1", -9), ("2026-05-20", "City 2", -4)]
        facts, _ = trend(rows)
        self.assertEqual((dict(facts.ranked)["2026-03"], dict(facts.ranked)["2026-05"]), (-700, 4800))
        self.assertEqual(facts.ranked[-1][0], "2026-03")
        answer = report.compose(facts)[1]
        self.assertIn("The lowest was March 2026 with -700", answer)
        # Shares of a total with negative parts would mislead.
        self.assertNotIn("of the total", answer)
        self.assertNotIn("Share", report.table(facts)["columns"])
        self.assertTrue(report.png(facts.charts[0]).startswith(b"\x89PNG"))

    def test_drawing(self):
        facts, _ = trend(year(skip=(4,)))
        figure = report.figure(facts.charts[0])
        axes = figure.axes[0]
        self.assertEqual(len(axes.containers), 0)
        drawn = axes.lines[0].get_ydata()
        self.assertEqual([None if v != v else v for v in drawn], facts.charts[0].series[0].values)
        self.assertEqual([t.get_text() for t in axes.texts], ["5,200", "800"])
        self.assertEqual([t.get_text() for t in axes.get_xticklabels()][:2], ["Jan 2026", "Feb 2026"])
        self.assertEqual(report.file_name(facts.charts[0]), "month_trend.png")
        for rows in (year()[:4], [r for y in range(2022, 2027) for r in year(y)]):
            self.assertTrue(report.png(trend(rows, current=None)[0].charts[0]).startswith(b"\x89PNG"))

    def test_monthly_rates_are_percentages(self):
        data = b"order_date,city,units,unit_price,discount\n" + b"".join(b"2026-%02d-0%d,A,1,1,0.%02d\n" % (m, d, m) for m in range(1, 13) for d in range(1, 6))
        facts, _ = facts_for({**MONTHS, "measure": {**dict.fromkeys(MEASURE), "op": "mean", "value": "discount"}}, data, "")
        self.assertEqual(report.table(facts)["rows"][0], ["1", "December 2026", "12%"])
        self.assertEqual([t.get_text() for t in report.figure(facts.charts[0]).axes[0].texts], ["12%", "1%"])
        self.assertNotIn("together", report.compose(facts)[1])


class Rankings(Checks):
    def ranking(self, count=24, **changes):
        return facts_for({**CITIES, **changes}, cities(count), "")[0]

    def test_ten_by_default_without_a_table(self):
        facts = self.ranking()
        chart, = facts.charts
        self.assertEqual((chart.type, len(chart.categories), facts.listed, report.table(facts)), ("bar", 10, 10, None))
        self.assertTrue(chart.title.endswith("(top 10 of 24)"))
        self.assertEqual(self.findings(facts), [])

    def test_top_n(self):
        facts = self.ranking(show=5)
        self.assertEqual((len(facts.charts[0].categories), len(report.table(facts)["rows"])), (5, 5))
        self.assertIn("(top 5 of 24)", facts.charts[0].title)
        self.assertIn("top 5 of 24", report.table(facts)["title"])
        self.assertEqual(len(self.ranking(show=15).charts[0].categories), 15)
        self.assertEqual(self.ranking(count=4, show=15).listed, 4)
        lowest = self.ranking(show=3, direction="lowest")
        self.assertEqual((lowest.ranked[0][0], lowest.charts[0].title[-16:]), ("Town 000", "(lowest 3 of 24)"))

    def test_complete_ranking(self):
        facts = self.ranking(show=0)
        self.assertEqual((len(facts.charts[0].categories), len(report.table(facts)["rows"])), (24, 24))
        self.assertEqual(len([k for k in facts.required if k[0] == "rank"]), 24)
        # The table is complete, the chart stays readable and says what it shows.
        long = self.ranking(count=80, show=0)
        self.assertEqual((len(report.table(long)["rows"]), len(long.charts[0].categories)), (80, 30))
        self.assertIn("(top 30 of 80)", long.charts[0].title)

        def cut(r):
            r["claims"] = [c for c in r["claims"] if c["group"][0]["value"] != "Town 000"]
        self.assertIn("Missing: total of city=Town 000", " ".join(self.findings(long, cut)))

    def test_too_long_is_refused_and_not_cut(self):
        with self.assertRaisesRegex(verification.Unsupported, "ranking of 120 groups is too long"):
            self.ranking(count=120, show=0)
        self.assertEqual(self.ranking(count=120).listed, 10)

    def test_comparison_with_top_n(self):
        rows = [(f"2026-0{8 + n}-0{d}", f"Town {i}", 5 + n * i) for i in range(12) for n in (0, 1) for d in range(1, 6)]
        facts, _ = facts_for({**SPEC, "dimension": "city", "contributors": [], "direction": "increase", "show": 3}, table(rows), "")
        shown = report.table(facts)
        self.assertEqual((shown["columns"], len(shown["rows"]), len(facts.charts[0].categories)), (["Rank", "city", "August 2026", "September 2026", "Change"], 3, 3))
        self.assertEqual(shown["rows"][0], ["1", "Town 11", "2,500", "8,000", "5,500"])
        self.assertEqual(self.findings(facts), [])


class Plans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = intake.describe(table(year()))

    def findings(self, question, base=MONTHS, **changes):
        plan = AnalysisSpec.model_validate({**base, **changes})
        self.assertEqual(verification.spec_errors(plan, self.profile), [])
        return " ".join(verification.plan_findings(question, plan, self.profile))

    def test_requested_length(self):
        for text, want in (("Top 5 cities by revenue", 5), ("the three highest months", 3), ("Show the bottom ten cities", 10), ("Rank all cities by revenue", 0),
                           ("Give me the complete city ranking", 0), ("Show a full revenue table", 0), ("Which city has the highest sales", None),
                           ("highest 10% of cities", None), ("Best city in 2026", None), ("Rank all cities and name the top 3", None), (QUESTION, None)):
            self.assertEqual(verification.requested(text), want, text)

    def test_length_in_the_plan(self):
        self.assertEqual(self.findings("Top 5 cities by revenue", CITIES, show=5), "")
        self.assertIn("show has to be 5", self.findings("Top 5 cities by revenue", CITIES))
        self.assertIn("show has to be 0", self.findings("Rank all cities by revenue", CITIES, show=5))
        self.assertEqual(self.findings("Rank all months by revenue"), "")
        self.assertIn("direction", self.findings("Show the bottom 5 cities", CITIES, show=5))

    def test_months_need_the_month_dimension_and_the_whole_period(self):
        self.assertEqual(self.findings(QUESTION), "")
        self.assertEqual(self.findings(QUESTION, current=None), "")
        self.assertIn("dimension has to be @month", self.findings("Which month was best?", CITIES))
        self.assertEqual(self.findings("Which city was best in monthly sales?", CITIES), "")
        self.assertIn("from 2026-01-01 to 2026-12-31", self.findings(QUESTION, current=period("2026-03-01", "2026-12-31")))
        self.assertEqual(self.findings("Monthly revenue trend from March to June 2026", current=period("2026-03-01", "2026-06-30")), "")
        self.assertIn("first to the second month", self.findings("Monthly revenue trend from March to June 2026", current=period("2026-03-01", "2026-05-31")))
        self.assertEqual(self.findings("Which month since March 2026 was best?", current=period("2026-03-01", "2026-12-31")), "")

    def test_plans_stored_before_show_existed(self):
        old = {k: v for k, v in CITIES.items() if k != "show"}
        self.assertIsNone(AnalysisSpec.model_validate(old).show)


class Agents(WorkflowCase):
    """The failed run with scripted replies."""

    def play_months(self, script_, *changes, rows=None):
        data = table(rows or year())
        facts, _ = facts_for(MONTHS, data, QUESTION)
        with mock.patch("test_workflow.CSV", data):
            return self.play(script_, FakeSandbox(*(ok(c, facts) for c in changes)), QUESTION)

    def test_ranking_and_trend_are_approved_together(self):
        script_ = Script(planner=[plan_reply(MONTHS)])
        status = self.play_months(script_, None)
        self.assertEqual((status["status"], len(self.messages)), ("approved", 4))
        self.assertEqual((len(status["report"]["ranking"]["rows"]), len(status["report"]["charts"])), (12, 1))
        coder = next(t for r, t, _ in script_.seen if r == "coder")
        self.assertIn('"type": "line"', coder)
        self.assertIn(json.dumps([f"2026-{m:02}" for m in range(1, 13)]), coder)
        self.assertNotIn("5200", coder)
        reviewer = next(t for r, t, _ in script_.seen if r == "reviewer")
        for part in ("Ranking table for the user", "12 | August 2026 | 800", "May 2026 had the highest", '"type": "line"'):
            self.assertIn(part, reviewer)
        self.assertNotIn("top 10", reviewer)

    def test_a_top_ten_chart_is_sent_back(self):
        def old(r):
            c = r["charts"][0]
            c["categories"], c["series"][0]["values"] = c["categories"][:10], c["series"][0]["values"][:10]
        status = self.play_months(Script(planner=[plan_reply(MONTHS)]), old, None)
        self.assertEqual((status["status"], [k for r, k in self.messages if r == "reviewer"]), ("approved", ["rejected", "approved"]))

    def test_loop_detection_still_works(self):
        script_ = Script(planner=[plan_reply(MONTHS)], reviewer=[review_reply("rejected", "Two months are missing.")])
        status = self.play_months(script_, None)
        self.assertEqual((status["failure"]["code"], len(self.messages)), ("correction_loop", 7))

    def test_reports_without_a_table(self):
        self.assertIsNone(self.play(Script(), FakeSandbox())["report"]["ranking"])

    def test_long_trends_are_not_hidden_from_the_reviewer(self):
        rows = [r for y in range(2022, 2027) for r in year(y)]
        facts, _ = trend(rows, current=None)
        text = prompts.review_request(QUESTION, facts.spec, facts, report.compose(facts)[1], [])
        self.assertIn("more values were checked in the same way", text)
        ranking = text.split("Ranking table for the user")[1].split("</data>")[0]
        self.assertEqual(sum(ranking.count(f" {y} | ") for y in range(2022, 2027)), 60)
        self.assertIn('"2026-12"]', text)
        self.assertLess(len(text.encode()), 30_000)


class Docker(Checks):
    def test_saved_script_repeats_the_result(self):
        for name, spec, data in (("months", MONTHS, table(year(skip=(4,)))), ("cities", {**CITIES, "show": 15}, cities(24))):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "data.csv"
                path.write_bytes(data)
                source = script(spec, data, "")
                first, second = (DockerSandbox().run(source, path, []) for _ in range(2))
                self.assertEqual(first.code, "ok", first.message)
                self.assertEqual(first.result, second.result)
                self.assertEqual(verification.result_findings(first.result, facts_for(spec, data, "")[0]), [])


@unittest.skipUnless(RETAIL, "Set DATAPILOT_RETAIL_CSV to the path of DataPilot-Retail-2026.csv")
class Retail(Checks):
    """Expected values are added up here without application code."""

    @classmethod
    def setUpClass(cls):
        cls.data = Path(RETAIL).read_bytes()
        cls.totals, cls.returns = {}, 0
        for r in csv.DictReader(cls.data.decode("utf-8-sig").splitlines()):
            month = r["order_date"][:7]
            cls.totals[month] = cls.totals.get(month, 0) + Decimal(r["units"]) * Decimal(r["unit_price"]) * (1 - Decimal(r["discount"]))
            cls.returns += Decimal(r["units"]) < 0
        cls.facts, cls.profile = facts_for(MONTHS, cls.data, QUESTION)

    def test_known_answers(self):
        self.assertEqual((self.totals["2026-11"], self.totals["2026-06"], sum(self.totals.values())),
                         (Decimal("13174934.60"), Decimal("6591484.70"), Decimal("89439875.55")))
        self.assertGreater(self.returns, 0)
        self.assertEqual(dict(self.facts.ranked), self.totals)
        self.assertEqual((self.facts.ranked[0][0], self.facts.ranked[-1][0], self.facts.left_out), ("2026-11", "2026-06", 0))
        self.assertEqual(verification.plan_findings(QUESTION, self.facts.spec, self.profile), [])

    def test_report(self):
        headline, answer, _ = report.compose(self.facts)
        self.assertEqual(headline, "November 2026 is highest.")
        for part in ("13,174,934.60", "The lowest was June 2026 with 6,591,484.70", "All 12 months together make 89,439,875.55"):
            self.assertIn(part, answer)
        rows = report.table(self.facts)["rows"]
        self.assertEqual(len(rows), 12)
        self.assertLessEqual({"February 2026", "June 2026"}, {r[1] for r in rows})
        chart = self.facts.charts[0]
        self.assertEqual(chart.categories, sorted(self.totals))
        self.assertEqual(chart.series[0].values, [float(self.totals[m]) for m in sorted(self.totals)])

    def test_script_in_docker_agrees(self):
        outcome = DockerSandbox().run(script(MONTHS, self.data, QUESTION), Path(RETAIL), [])
        self.assertEqual(outcome.code, "ok", outcome.message)
        self.assertEqual(verification.result_findings(outcome.result, self.facts), [])


if __name__ == "__main__":
    unittest.main()
