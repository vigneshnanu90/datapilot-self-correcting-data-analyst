"""SIMULATED MODEL. Starts the real application with scripted agent replies, for browser tests and demonstrations.

The workflow, database, event stream, Docker sandbox, verification and files are real. The replies of Planner, Coder and
Reviewer are written below, so this shows nothing about the quality of a language model. It uses the database
datapilot_simulated, which is created again at every start, on the configured database server.
"""
import json
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import uvicorn
from agent_framework import BaseChatClient, ChatResponse, Message

from support import CSV, FIXTURES, QUESTION, SPEC, Database, code_reply, plan_reply, review_reply, script

from app.ai.team import ModelPlan
from app.main import create_app
from app.services.config import Settings

DISCOUNTS = {**SPEC, "dimension": "product", "contributors": [], "filters": [{"column": "category", "value": "Electronics"}], "direction": "increase",
             "measure": {"op": "mean", "value": "discount", "units": None, "unit_price": None, "discount": None}}
MONTHS = {**SPEC, "kind": "breakdown", "dimension": "@month", "contributors": [], "baseline": None, "direction": "highest",
          "current": {"start": "2026-01-01", "end": "2026-12-31"}}
RETURNS = {**MONTHS, "dimension": "category", "show": 0, "conditions": [{"column": "units", "op": "<", "value": 0}],
           "measure": {"op": "sum_abs", "value": "units", "units": None, "unit_price": None, "discount": None}}
MISSING = "import sys\nimport pandas as pd\nframe = pd.read_csv(sys.argv[1])\nprint(frame['revenue'].sum())\n"
SWAP = """
import json, sys
from pathlib import Path
path = Path(sys.argv[2]) / "result.json"
result = json.loads(path.read_text())
rows = [c for c in result["claims"] if c["metric"] in ("current", "total") and len(c["group"]) == 1]
rows[0]["value"], rows[1]["value"] = rows[1]["value"], rows[0]["value"] + (rows[0]["value"] == rows[1]["value"])
path.write_text(json.dumps(result))
"""


def reply(role, message):
    question = re.search(r"Question: (.*)", message)[1]
    spec = DISCOUNTS if "average discount" in question else MONTHS if "Which month" in question else RETURNS if "returned units" in question else SPEC
    data = (FIXTURES / "returns_example.csv").read_bytes() if spec is RETURNS else CSV
    if role == "planner":
        if "forecast" in question.lower():
            return plan_reply(supported=False, explanation="Forecasts are not possible.")
        return {**plan_reply(spec), "steps": ["Compare revenue in August and September.", "Rank the groups by decline.", "Split the largest decline."]}
    if role == "reviewer":
        good = message.rstrip().endswith("Findings:\nnone")
        return review_reply() if good else review_reply("rejected", "Correct the findings.")
    if "endless" in question.lower() or "It failed: " not in message and "Correct these findings" not in message:
        return code_reply(MISSING, note="First script. It sums the revenue column.")
    good = script(spec, data, question)
    if "It failed: " in message:
        return code_reply(good + SWAP, note="Revenue is now calculated from units, price and discount.")
    return code_reply(good, note="Every value is attached to its own group again.")


class SimulatedClient(BaseChatClient):
    def __init__(self, role):
        super().__init__()
        self.role = role

    def _inner_get_response(self, *, messages, stream=False, options=None, **_):
        async def answer():
            text = json.dumps(reply(self.role, "\n".join(m.text for m in messages)))
            return ChatResponse(messages=[Message(role="assistant", contents=[text])], usage_details={"input_token_count": 1, "output_token_count": 1})
        return answer()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8010
    database = Database("datapilot_simulated")
    with tempfile.TemporaryDirectory(prefix="datapilot-simulated-", ignore_cleanup_errors=True) as folder:
        settings = Settings(database.url, Path(folder), ("localhost", "127.0.0.1"), ())
        plan = ModelPlan(SimulatedClient, "simulated-no-provider", Decimal("0.000001"), Decimal("0.000001"))
        print(f"SIMULATED MODEL. Open http://localhost:{port}. Example question: {QUESTION}", flush=True)
        uvicorn.run(create_app(settings, model_plan=plan), host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=3)
