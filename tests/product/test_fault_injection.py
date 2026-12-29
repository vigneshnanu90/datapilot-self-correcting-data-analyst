"""Rehearsal of the self-correction test. The provider is simulated, the fault and Docker are real."""
import asyncio
import json
import unittest
import uuid
from decimal import Decimal

import httpx2
from openai import DefaultAsyncHttpxClient
from sqlalchemy import select

from fault_injection import FirstScriptFault
from support import ORDERS, ORDERS_QUESTION, ORDERS_SPEC, DatabaseCase, code_reply, plan_reply, review_reply, script
from test_provider import answer

from app.ai.sandbox import DockerSandbox
from app.ai.team import ModelPlan, live_plan
from app.models import AgentMessage
from app.models.database import connect
from app.services import intake
from app.services.config import LiveModel
from app.services.runs import RunService


class SelfCorrection(DatabaseCase):
    def test_real_error_is_repaired(self):
        engine, sessions = connect(self.database.url)
        self.addCleanup(engine.dispose)
        good, asked = script(ORDERS_SPEC, ORDERS, ORDERS_QUESTION), []

        def provider(request):
            body = json.loads(request.content)
            form = json.dumps(body["text"])
            role = "coder" if "revised_spec" in form else "planner" if "steps" in form else "reviewer"
            asked.append((role, json.dumps(body["input"], ensure_ascii=False)))
            reply = {"planner": plan_reply(ORDERS_SPEC), "coder": code_reply(good), "reviewer": review_reply()}[role]
            return httpx2.Response(200, json=answer(json.dumps(reply)))
        fault = FirstScriptFault(httpx2.MockTransport(provider), ["Price Each"], "Unit Cost")
        live = live_plan(LiveModel("k-9", "any-model", Decimal(1), Decimal(1)))
        plan = ModelPlan(lambda role: live.client(role, http_client=DefaultAsyncHttpxClient(transport=fault)), live.name, live.price_input, live.price_output)
        service = RunService(sessions, self.data_dir, DockerSandbox(), plan)
        session = service.new_session(uuid.uuid4().hex)
        run_id, _ = service.create(session, uuid.uuid4(), ORDERS_QUESTION, "shop_orders.csv", ORDERS, intake.describe(ORDERS))

        async def go():
            service.start(run_id)
            await service.tasks[run_id]
        asyncio.run(go())
        with sessions() as db:
            messages = [(m.role, m.kind, m.summary) for m in db.scalars(select(AgentMessage).where(AgentMessage.run_id == run_id).order_by(AgentMessage.seq))]
        self.assertEqual([m[:2] for m in messages], [("planner", "ok"), ("coder", "ok"), ("executor", "error"), ("coder", "ok"), ("executor", "ok"), ("reviewer", "approved")])
        error = messages[2][2]
        # The cleaned message may name the wrong column, because the Coder's own script contains it.
        self.assertRegex(error, r"^KeyError in line \d+: 'Unit Cost'$")
        role, request = asked[2]
        self.assertEqual(role, "coder")
        self.assertIn("It failed: KeyError", request)
        self.assertIn("Unit Cost", request)
        self.assertNotIn("Unit Cost", fault.scripts[1])
        self.assertEqual(service.status(session, run_id)["report"]["headline"], "Garden fell 36.40%.")


if __name__ == "__main__":
    unittest.main()
