"""Routing on the real Microsoft Agent Framework engine. Model replies are scripted."""
import asyncio
import copy
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from unittest import mock

from sqlalchemy import func, select

from support import CSV, QUESTION, SPEC, DatabaseCase, FakeSandbox, Script, code_reply, facts_for, ok, plan_reply, review_reply

from app.ai import budget, report, workflow
from app.ai.sandbox import Outcome
from app.models import AgentMessage, Artifact, ModelCall, Run, RunEvent
from app.models.database import connect
from app.services import intake
from app.services.runs import RunService

ERROR = Outcome("script_error", "KeyError in line 3: 'revenue'")


class WorkflowCase(DatabaseCase):
    def setUp(self):
        self.engine, self.sessions = connect(self.database.url)
        self.addCleanup(self.engine.dispose)
        # Routing does not depend on pixels. Real charts are drawn in test_verification.py and test_api.py.
        drawing = mock.patch.object(report, "png", return_value=b"\x89PNG placeholder")
        drawing.start()
        self.addCleanup(drawing.stop)
        with self.sessions.begin() as db:
            db.query(ModelCall).delete()

    def play(self, script, sandbox, question=QUESTION):
        service = RunService(self.sessions, self.data_dir, sandbox, script.plan)
        session = service.new_session(uuid.uuid4().hex)
        run_id, _ = service.create(session, uuid.uuid4(), question, "sales.csv", CSV, intake.describe(CSV))

        async def go():
            service.start(run_id)
            await service.tasks[run_id]
        asyncio.run(go())
        self.session, self.service, self.run_id = session, service, run_id
        with self.sessions() as db:
            self.messages = [(m.role, m.kind) for m in db.scalars(select(AgentMessage).where(AgentMessage.run_id == run_id).order_by(AgentMessage.seq))]
            self.events = [e.payload for e in db.scalars(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq))]
            self.artifacts = db.scalar(select(func.count()).select_from(Artifact).where(Artifact.run_id == run_id))
        status = service.status(session, run_id)
        self.check(status)
        return status

    def check(self, status):
        """Rules that hold for every run."""
        kinds = [e["type"] for e in self.events]
        self.assertEqual(kinds[0], "start")
        self.assertEqual(sum(k in ("approved", "failed") for k in kinds), 1)
        self.assertIn(kinds[-1], ("approved", "failed"))
        self.assertLessEqual(len(self.messages), 12)
        self.assertEqual(status["message_count"], len(self.messages))
        for a, b in zip(self.events, self.events[1:]):
            self.assertEqual(b["from"], a["to"], (a, b))
        if status["status"] == "failed":
            self.assertIsNone(status["report"])
            self.assertEqual(self.artifacts, 0)


class Routing(WorkflowCase):
    def test_direct_approval(self):
        status = self.play(Script(), FakeSandbox())
        self.assertEqual(status["status"], "approved")
        self.assertEqual([r for r, _ in self.messages], ["planner", "coder", "executor", "reviewer"])
        self.assertEqual(status["report"]["headline"], "Electronics fell 32.67%.")
        self.assertEqual([e["from"] for e in status["report"]["events"]], ["planner", "coder", "executor", "reviewer"])
        self.assertEqual(len(status["report"]["charts"]), 2)

    def test_error_goes_back_to_the_coder(self):
        script = Script(coder=[code_reply("bad"), code_reply("good")])
        self.assertEqual(self.play(script, FakeSandbox(ERROR, ok()))["status"], "approved")
        self.assertEqual([r for r, _ in self.messages], ["planner", "coder", "executor", "coder", "executor", "reviewer"])
        repair = [text for role, text, _ in script.seen if role == "coder"][1]
        self.assertIn("KeyError in line 3: 'revenue'", repair)
        self.assertEqual([e["attempt"] for e in self.events if e["type"] == "error"], [1])

    def test_model_rejection_goes_back_to_the_coder(self):
        script = Script(reviewer=[review_reply("rejected", "Explain APPROVED values better."), review_reply()])
        self.assertEqual(self.play(script, FakeSandbox())["status"], "approved")
        self.assertEqual([r for r, _ in self.messages], ["planner", "coder", "executor", "reviewer", "coder", "executor", "reviewer"])

    def test_wrong_association_overrules_a_model_approval(self):
        def swap(result):
            rows = [c for c in result["claims"] if c["metric"] == "current" and len(c["group"]) == 1]
            rows[0]["value"], rows[1]["value"] = rows[1]["value"], rows[0]["value"]

        def period(result):
            next(c for c in result["claims"] if c["metric"] == "current")["period"] = "2026-08-01..2026-08-31"

        def denominator(result):
            next(c for c in result["claims"] if c["metric"] == "contribution")["denominator"] = "total"

        def chart(result):
            result["charts"][0]["series"][0]["values"][0] = 1.0
        for change in (swap, period, denominator, chart):
            with self.subTest(change.__name__):
                script = Script(reviewer=[review_reply("approved")])
                self.assertEqual(self.play(script, FakeSandbox(ok(change), ok()))["status"], "approved")
                self.assertEqual([k for r, k in self.messages if r == "reviewer"], ["rejected", "approved"])
                self.assertIn("Correct these findings", [t for r, t, _ in script.seen if r == "coder"][1])

    def test_wrong_period_in_the_plan_is_corrected(self):
        wrong = {**SPEC, "baseline": {"start": "2026-07-01", "end": "2026-07-31"}}
        script = Script(planner=[plan_reply(wrong)], coder=[code_reply(), code_reply(revised=SPEC)])
        status = self.play(script, FakeSandbox(ok(facts=facts_for(wrong)[0]), ok()))
        self.assertEqual(status["status"], "approved")
        self.assertIn("7,500 in August 2026", status["report"]["answer"])
        self.assertEqual([k for r, k in self.messages if r == "reviewer"], ["rejected", "approved"])

    def test_impossible_plan_is_repaired_without_running_code(self):
        script = Script(planner=[plan_reply({**SPEC, "dimension": "customer_name"})], coder=[code_reply(), code_reply(revised=SPEC)])
        sandbox = FakeSandbox()
        self.assertEqual(self.play(script, sandbox)["status"], "approved")
        self.assertEqual(sandbox.runs, 1)
        self.assertNotIn("customer_name", json.dumps(self.events))

    def test_approval_on_message_twelve(self):
        # 1 plan, 4 failed attempts with 2 messages each, then code, run and approval.
        self.assertEqual(self.play(Script(), FakeSandbox(ERROR, ERROR, ERROR, ERROR, ok()))["status"], "approved")
        self.assertEqual(len(self.messages), 12)

    def test_rejection_on_message_twelve_and_no_thirteenth(self):
        script = Script(reviewer=[review_reply("rejected", "Not yet.")])
        status = self.play(script, FakeSandbox(ERROR, ERROR, ERROR, ERROR, ok()))
        self.assertEqual((status["status"], status["failure"]["code"], len(self.messages)), ("failed", "message_limit", 12))
        self.assertEqual(self.messages[-1], ("reviewer", "rejected"))
        self.assertEqual(len(script.seen), 7)

    def test_endless_errors_stop_at_twelve(self):
        script = Script()
        status = self.play(script, FakeSandbox(ERROR))
        self.assertEqual((status["failure"]["code"], len(self.messages), len(script.seen)), ("message_limit", 12, 7))

    def test_missing_sandbox_ends_the_run(self):
        status = self.play(Script(), FakeSandbox(available=False))
        self.assertEqual((status["failure"]["code"], len(self.messages)), ("sandbox_unavailable", 2))

    def test_model_problems_end_the_run_without_details(self):
        for reply, code in ((RuntimeError("key sk-secret and Asha"), "model_error"), ("I refuse, APPROVED", "model_refused"), ({"decision": "maybe", "feedback": ""}, "model_refused")):
            with self.subTest(code):
                status = self.play(Script(reviewer=[reply]), FakeSandbox())
                self.assertEqual(status["failure"]["code"], code)
                self.assertNotIn("secret", json.dumps(status))
                self.assertEqual(len(self.messages), 3)

    def test_unsupported_questions(self):
        status = self.play(Script(planner=[plan_reply(supported=False, explanation="Forecasts are not possible.")]), FakeSandbox())
        self.assertEqual((status["failure"]["code"], self.messages), ("unsupported_question", [("planner", "declined")]))
        self.assertIn("Forecasts are not possible", status["failure"]["message"])

    def test_requests_to_the_model(self):
        script = Script(coder=[code_reply("bad"), code_reply()])
        self.play(script, FakeSandbox(ERROR, ok()))
        for role, text, options in script.seen:
            self.assertIs(options.get("store"), False)
            self.assertEqual(options.get("max_tokens"), budget.OUTPUT_TOKENS[role])
            for word in ("Test Person", "customer", "2026-08-03,"):
                self.assertNotIn(word, text)
        planner = next(t for r, t, _ in script.seen if r == "planner")
        for word in ("South", "Earbuds", "7500"):
            self.assertNotIn(word, planner)

    def test_time_limit(self):
        before, workflow.RUN_SECONDS = workflow.RUN_SECONDS, 0.5
        self.addCleanup(setattr, workflow, "RUN_SECONDS", before)
        self.assertEqual(self.play(Script(delay=2), FakeSandbox())["failure"]["code"], "run_timeout")


class Spending(WorkflowCase):
    def ledger(self, price=Decimal("1")):
        return budget.Ledger(self.sessions, "scripted-test-model", price, price)

    def new_run(self):
        service = RunService(self.sessions, self.data_dir, FakeSandbox(), None)
        return service.create(service.new_session(uuid.uuid4().hex), uuid.uuid4(), QUESTION, "a.csv", CSV, intake.describe(CSV))[0]

    def test_calls_are_settled(self):
        self.play(Script(), FakeSandbox())
        with self.sessions() as db:
            calls = db.scalars(select(ModelCall)).all()
        self.assertEqual([(c.status, c.input_tokens) for c in calls], [("settled", 1000)] * 3)
        self.assertTrue(all(c.actual_usd <= c.reserved_usd for c in calls))

    def test_missing_usage_keeps_the_reservation(self):
        self.play(Script(usage=False), FakeSandbox())
        with self.sessions() as db:
            self.assertEqual({(c.status, c.actual_usd) for c in db.scalars(select(ModelCall))}, {("uncertain", None)})

    def test_run_limit_stops_before_the_call(self):
        script = Script(price="12")
        status = self.play(script, FakeSandbox())
        self.assertEqual((status["failure"]["code"], len(script.seen)), ("cost_limit", 1))

    def reserve_together(self, ledger, runs):
        def one(run_id):
            try:
                return ledger.reserve(run_id, "reviewer", 1000)
            except budget.LimitReached:
                return None
        with ThreadPoolExecutor(8) as pool:
            return [r for r in pool.map(one, runs) if r]

    def test_parallel_reservations_stay_under_both_limits(self):
        ledger = self.ledger(Decimal("20"))
        each = ledger.highest("reviewer", 1000)
        run_id = self.new_run()
        self.assertEqual(len(self.reserve_together(ledger, [run_id] * 8)), int(budget.RUN_LIMIT / each))
        with self.sessions.begin() as db:
            db.query(ModelCall).delete()
            db.add(ModelCall(run_id=None, role="coder", model="m", reserved_usd=budget.TOTAL_LIMIT - 2 * each - Decimal("0.01")))
        self.assertEqual(len(self.reserve_together(ledger, [self.new_run() for _ in range(8)])), 2)
        with self.sessions() as db:
            self.assertLessEqual(db.scalar(select(func.sum(ModelCall.reserved_usd))), budget.TOTAL_LIMIT)

    def test_deleting_data_does_not_reset_the_total(self):
        self.play(Script(), FakeSandbox())
        self.service._delete_session(self.session)
        with self.sessions() as db:
            self.assertEqual([c.run_id for c in db.scalars(select(ModelCall))], [None] * 3)


if __name__ == "__main__":
    unittest.main()
