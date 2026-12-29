"""Three model-backed Microsoft Agent Framework agents behind the spending ledger."""
import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from agent_framework import Agent
from pydantic import ValidationError

from app.ai import budget, prompts
from app.ai.contracts import CoderOutput, PlannerOutput, ReviewerOutput

SECONDS = 90
ROLES = {"planner": (prompts.PLANNER, PlannerOutput), "coder": (prompts.CODER, CoderOutput), "reviewer": (prompts.REVIEWER, ReviewerOutput)}


class Stop(RuntimeError):
    """End the run with a code and a message for the user."""

    def __init__(self, code, message):
        super().__init__(code)
        self.code, self.message = code, message


@dataclass(frozen=True)
class ModelPlan:
    """How to create a chat client for a role, and what it costs."""
    client: Callable[[str], Any]
    name: str
    price_input: Decimal
    price_output: Decimal


def live_plan(live):
    """OpenAI Responses API with one attempt per call, so no retry stays uncounted."""
    from agent_framework.openai import OpenAIChatClient
    from openai import AsyncOpenAI

    def create(_role, **options):
        return OpenAIChatClient(live.name, async_client=AsyncOpenAI(api_key=(live.key), max_retries=0, timeout=SECONDS, **options))
    return ModelPlan(create, live.name, live.price_input, live.price_output)


class Team:
    def __init__(self, plan: ModelPlan, ledger, run_id):
        self.ledger, self.run_id = ledger, run_id
        self.agents = {role: Agent(client=plan.client(role), name=role, instructions=text, default_options={
            "response_format": schema, "store": False, "max_tokens": budget.OUTPUT_TOKENS[role]}) for role, (text, schema) in ROLES.items()}

    async def ask(self, role, message):
        instructions, schema = ROLES[role]
        size = len((instructions + message + json.dumps(schema.model_json_schema())).encode())
        try:
            call = await asyncio.to_thread(self.ledger.reserve, self.run_id, role, size)
        except budget.LimitReached as error:
            raise Stop("cost_limit", str(error)) from None
        usage = {}
        try:
            async with asyncio.timeout(SECONDS):
                response = await self.agents[role].run(message)
            usage = response.usage_details or {}
        except ValidationError:
            raise Stop("model_refused", f"The {role} gave an answer that does not follow its format.") from None
        except Exception as error:
            # The adapter wraps answers that were cut off or do not follow the schema.
            if isinstance(error.__cause__, ValidationError):
                raise Stop("model_refused", f"The {role} gave an answer that does not follow its format.") from None
            # Provider errors can repeat request content, so only the fact is kept.
            raise Stop("model_error", f"The model did not answer the {role}.") from None
        finally:
            await asyncio.shield(asyncio.to_thread(self.ledger.settle, call, usage.get("input_token_count"), usage.get("output_token_count")))
        try:
            return schema.model_validate_json(response.text)
        except ValidationError:
            raise Stop("model_refused", f"The {role} gave an answer that does not follow its format.") from None
