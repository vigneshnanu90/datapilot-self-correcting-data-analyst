"""The real OpenAI client and Agent Framework adapter, connected to a simulated network. Nothing leaves this computer."""
import asyncio
import json
import unittest
import uuid
from decimal import Decimal

import httpx2
from openai import DefaultAsyncHttpxClient

from support import plan_reply

from app.ai import budget
from app.ai.contracts import AnalysisSpec
from app.ai.team import ModelPlan, Stop, Team, live_plan
from app.services.config import LiveModel


class Ledger:
    def __init__(self):
        self.settled = []

    def reserve(self, *_):
        return uuid.uuid4()

    def settle(self, _, read, written):
        self.settled.append((read, written))


def answer(text, status="completed"):
    return {"id": "resp_1", "object": "response", "created_at": 1, "status": status, "model": "any-model", "error": None, "tools": [], "tool_choice": "auto",
            "parallel_tool_calls": True, "metadata": {}, "instructions": None, "temperature": 1, "top_p": 1,
            "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
            "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": status, "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "usage": {"input_tokens": 900, "output_tokens": 300, "total_tokens": 1200, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 200}}}


class Provider(unittest.TestCase):
    def ask(self, status, body):
        self.requests, ledger = [], Ledger()

        def network(request):
            self.requests.append((str(request.url), json.loads(request.content)))
            return httpx2.Response(status, json=body)
        live = live_plan(LiveModel("k-9", "any-model", Decimal(1), Decimal(1)))

        async def go():
            async with DefaultAsyncHttpxClient(transport=httpx2.MockTransport(network)) as http:
                plan = ModelPlan(lambda role: live.client(role, http_client=http), live.name, live.price_input, live.price_output)
                return await Team(plan, ledger, uuid.uuid4()).ask("planner", "Question: Which category?")
        try:
            return asyncio.run(go())
        finally:
            self.settled = ledger.settled

    def test_request_and_typed_answer(self):
        result = self.ask(200, answer(json.dumps(plan_reply())))
        self.assertIsInstance(result.spec, AnalysisSpec)
        self.assertEqual(self.settled, [(900, 300)])
        url, body = self.requests[0]
        self.assertEqual((url, body["model"], body["store"], body["max_output_tokens"]),
                         ("https://api.openai.com/v1/responses", "any-model", False, budget.OUTPUT_TOKENS["planner"]))
        self.assertFalse(body.get("tools"))
        form = body["text"]["format"]
        self.assertEqual((form["type"], form["strict"]), ("json_schema", True))
        self.strict(form["schema"])

    def strict(self, node):
        """Rules of the provider for strict output schemas."""
        if isinstance(node, list):
            for item in node:
                self.strict(item)
        elif isinstance(node, dict):
            if node.get("type") == "object":
                self.assertIs(node["additionalProperties"], False)
                self.assertEqual(set(node["required"]), set(node["properties"]))
            if "$ref" in node:
                self.assertEqual(set(node), {"$ref"})
            self.assertNotIn("default", node)
            for item in node.values():
                self.strict(item)

    def test_failures_are_not_repeated(self):
        for status, body, code in ((500, {"error": {"message": "k-9"}}, "model_error"), (429, {"error": {"message": "slow"}}, "model_error"),
                                   (200, answer('{"supported": tr', "incomplete"), "model_refused")):
            with self.subTest(status), self.assertRaises(Stop) as stop:
                self.ask(status, body)
            self.assertEqual((stop.exception.code, len(self.requests), len(self.settled)), (code, 1, 1))
            self.assertNotIn("k-9", stop.exception.message)


if __name__ == "__main__":
    unittest.main()
