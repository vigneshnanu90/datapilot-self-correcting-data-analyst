"""Hard spending limits. They are upper bounds and give no permission to spend."""
import uuid
from decimal import ROUND_UP, Decimal

from sqlalchemy import func, select, text

from app.models import ModelCall

RUN_LIMIT = Decimal("0.25")
TOTAL_LIMIT = Decimal("5")
INPUT_BYTES = 36_000
# Reasoning tokens count as output, so the limits leave room for them.
OUTPUT_TOKENS = {"planner": 6_000, "coder": 12_000, "reviewer": 6_000}
OVERHEAD_TOKENS = 500
CACHE_WRITE = Decimal("1.25")
LOCK = 7_240_331
MILLION = Decimal(1_000_000)
CENT = Decimal("0.000001")


class LimitReached(RuntimeError):
    pass


class Ledger:
    def __init__(self, sessions, name, price_input, price_output):
        self.sessions, self.name = sessions, name
        self.price_input, self.price_output = Decimal(price_input), Decimal(price_output)

    def highest(self, role, input_bytes):
        """A token is never shorter than one byte, so bytes are an upper bound for tokens."""
        tokens = input_bytes + OVERHEAD_TOKENS
        cost = (tokens * self.price_input * CACHE_WRITE + OUTPUT_TOKENS[role] * self.price_output) / MILLION
        return cost.quantize(CENT, ROUND_UP)

    def reserve(self, run_id: uuid.UUID, role, input_bytes):
        if input_bytes > INPUT_BYTES:
            raise LimitReached("The request to the model is too large.")
        amount = self.highest(role, input_bytes)
        with self.sessions.begin() as db:
            # One lock for all runs. Checking and reserving is a single step.
            db.execute(text("select pg_advisory_xact_lock(:n)"), {"n": LOCK})
            spent = func.coalesce(func.sum(func.coalesce(ModelCall.actual_usd, ModelCall.reserved_usd)), 0)
            whole = db.scalar(select(spent))
            this = db.scalar(select(spent).where(ModelCall.run_id == run_id))
            if this + amount > RUN_LIMIT:
                raise LimitReached("The spending limit for one run was reached.")
            if whole + amount > TOTAL_LIMIT:
                raise LimitReached("The total spending limit was reached.")
            call = ModelCall(run_id=run_id, role=role, model=self.name, reserved_usd=amount)
            db.add(call)
            db.flush()
            return call.id

    def settle(self, call_id, input_tokens, output_tokens):
        """Without usage data the full reservation stays counted."""
        with self.sessions.begin() as db:
            call = db.get(ModelCall, call_id, with_for_update=True)
            if input_tokens is None or output_tokens is None:
                call.status = "uncertain"
                return
            cost = (input_tokens * self.price_input * CACHE_WRITE + output_tokens * self.price_output) / MILLION
            call.input_tokens, call.output_tokens = input_tokens, output_tokens
            call.actual_usd, call.status = cost.quantize(CENT, ROUND_UP), "settled"
