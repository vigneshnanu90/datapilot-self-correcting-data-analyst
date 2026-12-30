"""Shared test tools. Model replies are scripted here, and nothing contacts a provider."""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(ROOT / "backend"))

from agent_framework import BaseChatClient, ChatResponse, Message  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.ai import verification  # noqa: E402
from app.ai.contracts import AnalysisSpec, ScriptResult  # noqa: E402
from app.ai.sandbox import Outcome, SandboxUnavailable  # noqa: E402
from app.ai.team import ModelPlan  # noqa: E402
from app.services import config, intake  # noqa: E402

QUESTION = "Which category dropped most in September vs August, and which region drove it?"
CSV = (FIXTURES / "sales_example.csv").read_bytes()
MEASURE = {"op": "revenue", "value": None, "units": "units", "unit_price": "unit_price", "discount": "discount"}
SPEC = {"kind": "compare", "measure": MEASURE, "dimension": "category", "contributors": ["region", "product"], "filters": [], "date_column": "order_date",
        "baseline": {"start": "2026-08-01", "end": "2026-08-31"}, "current": {"start": "2026-09-01", "end": "2026-09-30"}, "direction": "decrease"}


# A second file with other headers, a semicolon, percent signs, a currency, a return, missing cells and other months.
ORDERS = (FIXTURES / "shop_orders.csv").read_bytes()
ORDERS_EXPECTED = json.loads((FIXTURES / "shop_orders_expected.json").read_text(encoding="utf-8"))
ORDERS_QUESTION = "Which department lost the most revenue in May 2026 vs April 2026, and which territory drove it?"
ORDERS_SPEC = {"kind": "compare", "measure": {"op": "revenue", "value": None, "units": "Qty", "unit_price": "Price Each", "discount": "Rebate"},
               "dimension": "Department", "contributors": ["Territory"], "filters": [], "date_column": "Sold On",
               "baseline": {"start": "2026-04-01", "end": "2026-04-30"}, "current": {"start": "2026-05-01", "end": "2026-05-31"}, "direction": "decrease"}


def facts_for(spec=SPEC, data=CSV, question=QUESTION):
    profile = intake.describe(data)
    return verification.calculate(intake.records(data, profile), AnalysisSpec.model_validate(spec), profile, question), profile


def good_result(facts):
    """A result that agrees with the independent calculation."""
    claims = [{"metric": m, "group": [{"column": c, "value": v} for c, v in g], "period": p, "unit": u, "denominator": d,
               "value": None if value is None else float(value)} for (m, g, p, u, d), value in facts.expected.items()]
    return {"schema": 1, "claims": claims, "charts": [c.model_dump() for c in facts.charts]}


def script(spec=SPEC, data=CSV, question=QUESTION):
    facts, profile = facts_for(spec, data, question)
    plan = AnalysisSpec.model_validate(spec).model_dump(mode="json")
    plan["delimiter"] = profile["delimiter"]
    plan["date_format"] = next((c["format"] for c in profile["columns"] if c["name"] == plan["date_column"]), None)
    plan["points"] = [c["name"] for c in profile["columns"] if c.get("scale") == "points"]
    plan["rate"] = facts.rate
    texts = [{k: getattr(c, k) for k in ("id", "type", "title", "x_label", "y_label", "unit")} | {"series": [s.name for s in c.series]}
             | ({"categories": c.categories} if c.type == "line" else {"count": len(c.categories)}) for c in facts.charts]
    source = (FIXTURES / "reference_analysis.py").read_text(encoding="utf-8")
    return source.replace("PLAN = {}", f"PLAN = {plan!r}").replace("TEXTS = []", f"TEXTS = {texts!r}")


class ScriptedClient(BaseChatClient):
    """Returns prepared replies and keeps what the model would have received."""

    def __init__(self, role, script_):
        super().__init__()
        self.role, self.script = role, script_

    def _inner_get_response(self, *, messages, stream=False, options=None, **_):
        async def answer():
            self.script.seen.append((self.role, "\n".join(m.text for m in messages) + str((options or {}).get("instructions") or ""), dict(options or {})))
            if self.script.delay:
                await asyncio.sleep(self.script.delay)
            replies = self.script.replies[self.role]
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
            if isinstance(reply, Exception):
                raise reply
            return ChatResponse(messages=[Message(role="assistant", contents=[reply if isinstance(reply, str) else json.dumps(reply)])],
                                usage_details={"input_token_count": 1000, "output_token_count": 200} if self.script.usage else None)
        return answer()


def plan_reply(spec=SPEC, supported=True, explanation=""):
    return {"supported": supported, "explanation": explanation, "steps": ["Compare the two months.", "Rank the categories."], "spec": spec if supported else None}


def code_reply(source="print(1)", revised=None, note="Script written."):
    return {"source": source, "note": note, "revised_spec": revised}


def review_reply(decision="approved", feedback="The result answers the question."):
    return {"decision": decision, "feedback": feedback}


class Script:
    """Replies for each role. The last reply of a role repeats."""

    def __init__(self, planner=None, coder=None, reviewer=None, delay=0, usage=True, price="0.01"):
        self.replies = {"planner": planner or [plan_reply()], "coder": coder or [code_reply()], "reviewer": reviewer or [review_reply()]}
        self.seen, self.delay, self.usage = [], delay, usage
        self.plan = ModelPlan(lambda role: ScriptedClient(role, self), "scripted-test-model", Decimal(price), Decimal(price))

    @property
    def calls(self):
        return [role for role, _, _ in self.seen]


class FakeSandbox:
    """Returns prepared outcomes for workflow tests. Real containers are covered in test_sandbox.py."""

    def __init__(self, *outcomes, available=True):
        self.outcomes, self.available, self.runs = list(outcomes), available, 0

    def check(self):
        if not self.available:
            raise SandboxUnavailable

    def run(self, source, csv_path, columns):
        self.check()
        self.runs += 1
        if not self.outcomes:
            return ok()
        return self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]


def ok(change=None, facts=None):
    result = good_result(facts or facts_for()[0])
    if change:
        change(result)
    return Outcome("ok", result=ScriptResult.model_validate(result))


class Database:
    """A disposable database with a random name next to the configured one."""

    def __init__(self, name=None):
        base = config.database_url()
        self.name = name or f"datapilot_test_{uuid.uuid4().hex[:12]}"
        self.admin = create_engine(base, isolation_level="AUTOCOMMIT")
        with self.admin.connect() as db:
            if name:
                db.execute(text(f'drop database if exists "{name}" with (force)'))
            db.execute(text(f'create database "{self.name}"'))
        self.url = base.set(database=self.name)
        self.migrate("head")

    def migrate(self, revision):
        settings = Config(str(ROOT / "backend" / "alembic.ini"))
        settings.attributes["url"] = self.url
        command.upgrade(settings, revision)

    def drop(self):
        with self.admin.connect() as db:
            db.execute(text(f'drop database "{self.name}" with (force)'))
        self.admin.dispose()


class DatabaseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = Database()
        cls.addClassCleanup(cls.database.drop)
        folder = tempfile.TemporaryDirectory(prefix="datapilot-test-")
        cls.addClassCleanup(folder.cleanup)
        cls.data_dir = Path(folder.name)
