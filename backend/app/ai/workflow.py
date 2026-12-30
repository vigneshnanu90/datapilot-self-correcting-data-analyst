"""The analysis workflow on the Microsoft Agent Framework engine."""
import asyncio
from dataclasses import dataclass, field
from typing import Any, Never

from agent_framework import Case, Default, Executor, WorkflowBuilder, WorkflowContext, handler

from app.ai import followup, prompts, report, verification
from app.ai.contracts import MESSAGE_LIMIT, AnalysisSpec
from app.ai.sandbox import SandboxUnavailable
from app.ai.team import Stop, Team
from app.services import intake

RUN_SECONDS = 600
LIMIT_TEXT = f"The agents used all {MESSAGE_LIMIT} messages without an approved result."


@dataclass
class Turn:
    """What travels between executors. kind decides the route."""
    role: str
    kind: str
    text: str = ""


@dataclass
class Job:
    """State of one run. It is never shared between runs."""
    question: str
    profile: dict
    data: bytes
    csv_path: Any
    recorder: Any
    team: Team
    sandbox: Any
    parent: dict | None = None
    rows: list = field(default_factory=list)
    count: int = 0
    attempts: int = 0
    failures: int = 0
    spec: AnalysisSpec | None = None
    source: str = ""
    problem: str = ""
    findings: list = field(default_factory=list)
    rejections: list = field(default_factory=list)
    facts: Any = None
    text: tuple = ()
    stop: Stop | None = None

    @property
    def full(self):
        return self.count >= MESSAGE_LIMIT


class Role(Executor):
    """Runs one role and stores its message together with the matching Film Room event."""

    def __init__(self, name, job, act):
        super().__init__(id=name)
        self.job, self.act = job, act

    @handler
    async def go(self, turn: Turn, ctx: WorkflowContext[Turn]) -> None:
        job = self.job
        try:
            kind, summary, content, target = await self.act(job)
        except Stop as stop:
            job.stop = stop
            await ctx.send_message(Turn(self.id, "stopped"))
            return
        job.count += 1
        last = job.full and kind != "approved"
        if last and not job.stop:
            job.stop = Stop("message_limit", LIMIT_TEXT)
        event = None
        if not last and not job.stop and kind not in ("approved", "declined"):
            shown = {"error": "error", "rejected": "rejected"}.get(kind, "handoff")
            attempt = job.failures if kind == "error" else max(1, job.attempts)
            event = {"type": shown, "from": self.id, "to": target, "message": summary[:600], "attempt": attempt}
        await asyncio.to_thread(job.recorder.message, job.count, self.id, kind, max(1, job.attempts), summary[:600], content, event)
        await ctx.send_message(Turn(self.id, kind, summary))


class Finish(Executor):
    def __init__(self, name):
        super().__init__(id=name)

    @handler
    async def go(self, turn: Turn, ctx: WorkflowContext[Never, str]) -> None:
        await ctx.yield_output(self.id)


async def plan(job):
    await asyncio.to_thread(job.recorder.event, {"type": "start", "from": "planner", "to": "planner", "message": "Reading the question and the columns.", "attempt": 1})
    out = await job.team.ask("planner", prompts.describe(job.profile, job.question) + prompts.earlier(job.parent))
    if not out.supported or out.spec is None:
        text = "This question cannot be calculated and checked with this file. " + out.explanation[:300]
        job.stop = Stop("unsupported_question", text)
        return "declined", text, {"explanation": out.explanation[:600]}, "planner"
    job.spec = out.spec
    job.findings = [] if verification.spec_errors(out.spec, job.profile) else verification.plan_findings(job.question, out.spec, job.profile)
    steps = "\n".join(f"{i}. {s[:120]}" for i, s in enumerate(out.steps[:6], 1)) or "Plan ready."
    return "ok", steps, {"steps": out.steps[:6], "spec": out.spec.model_dump(mode="json")}, "coder"


async def code(job):
    charts = job.facts.charts if job.facts else []
    if not charts and not verification.spec_errors(job.spec, job.profile):
        # Only titles and labels are taken from these facts. Values never reach the Coder this way.
        try:
            charts = (await calculated(job, job.spec)).charts
        except verification.Unsupported as error:
            if not job.findings:
                raise Stop("unsupported_question", str(error)) from None
    message = prompts.code_request(job.profile, job.question, job.spec, charts, job.parent, job.source, job.problem, job.findings[:12])
    out = await job.team.ask("coder", message)
    if len(out.source) > 30_000:
        raise Stop("model_refused", "The Coder wrote a script that is too long.")
    if out.revised_spec:
        job.spec, job.facts = out.revised_spec, None
    job.source = out.source
    lines = len(out.source.splitlines())
    return "ok", out.note.strip()[:300] or f"analysis.py with {lines} lines.", {"source": out.source, "revised_spec": out.revised_spec.model_dump(mode="json") if out.revised_spec else None}, "executor"


async def calculated(job, spec):
    if not job.rows:
        job.rows = await asyncio.to_thread(intake.records, job.data, job.profile)
    return await asyncio.to_thread(verification.calculate, job.rows, spec, job.profile, job.question)


async def execute(job):
    job.attempts += 1
    job.problem, job.findings = "", []

    def failed(code, text):
        job.failures += 1
        job.problem = text
        return "error", text, {"code": code}, "coder"
    errors = verification.spec_errors(job.spec, job.profile)
    if errors:
        job.findings = ["Plan: " + e for e in errors]
        return failed("bad_plan", "The plan cannot be calculated. " + errors[0])
    plan_problems = verification.plan_findings(job.question, job.spec, job.profile)
    try:
        job.facts = await calculated(job, job.spec)
    except verification.Unsupported as error:
        if not plan_problems:
            raise Stop("unsupported_question", str(error)) from None
        job.findings = plan_problems
        return failed("bad_plan", str(error))
    try:
        outcome = await asyncio.to_thread(job.sandbox.run, job.source, job.csv_path, list(intake.visible(job.profile)))
    except SandboxUnavailable:
        raise Stop("sandbox_unavailable", "The Docker sandbox is not available, so no code was run. Start Docker Desktop and build the sandbox image.") from None
    if outcome.code != "ok":
        return failed(outcome.code, outcome.message)
    job.findings = (plan_problems + verification.source_findings(job.source, job.spec)
                    + await asyncio.to_thread(verification.result_findings, outcome.result, job.facts))
    done = [AnalysisSpec.model_validate(s) for s in (job.parent or {}).get("specs", ())]
    question = await asyncio.to_thread(followup.suggest, job.facts, job.rows, job.profile, done)
    job.text = report.compose(job.facts, question)
    count = len(outcome.result.claims)
    return "ok", f"The script ran and returned {count} values and {len(outcome.result.charts)} charts.", {"claims": count, "findings": job.findings[:40]}, "reviewer"


def going_in_circles(job):
    """True if this rejection was seen before and another round cannot be expected to help."""
    state = job.spec.model_dump_json(), tuple(sorted(job.findings))
    same = [i for i, (old, _) in enumerate(job.rejections) if old == state]
    job.rejections.append((state, job.source))
    if not same:
        return False
    if not job.findings:
        return True  # The answer follows from the plan alone, so the same verified answer was rejected again.
    came_back = same[-1] != len(job.rejections) - 2
    return came_back or job.rejections[same[-1]][1] == job.source or len(same) > 1


async def review(job):
    message = prompts.review_request(job.question, job.spec, job.facts, job.text[1], job.findings[:12])
    out = await job.team.ask("reviewer", message)
    content = {"model_decision": out.decision, "findings": job.findings[:40], "feedback": out.feedback[:600]}
    if out.decision == "approved" and not job.findings:
        await publish(job)
        return "approved", "The values, periods, percentages and charts match an independent recalculation.", content | {"ranking": report.table(job.facts)}, "reviewer"
    # An open finding overrules a model approval.
    text = " ".join(job.findings[:3]) if job.findings else out.feedback.strip() or "The answer does not fit the question."
    if going_in_circles(job):
        reason = ("The values passed the independent check, but the Reviewer rejected the same answer twice, and new code cannot change it."
                  if not job.findings else "The same correction was needed again, so the agents were going in circles.")
        job.stop = Stop("correction_loop", f"{reason} The analysis was stopped without an approved result. Last objection: {text[:300]}")
    elif not job.findings:
        # The Coder must not "repair" values that are right.
        job.findings = [f"Reviewer: {text[:600]} The values match the independent recalculation, so keep their numbers, units and scale. "
                        "If the plan does not answer the question, set revised_spec."]
    return "rejected", text, content, "coder"


async def publish(job):
    charts = [(report.file_name(c), c.title, await asyncio.to_thread(report.png, c)) for c in job.facts.charts]
    job.recorder.prepare(job.text, charts, job.source, job.spec.model_dump(mode="json"))


def build(job):
    planner, coder, executor, reviewer = (Role(n, job, a) for n, a in (("planner", plan), ("coder", code), ("executor", execute), ("reviewer", review)))
    approved, failed = Finish("approved"), Finish("failed")

    def is_(kind):
        return lambda turn: turn.kind == kind and (kind == "approved" or not job.full and not job.stop)
    return (WorkflowBuilder(start_executor=planner, max_iterations=MESSAGE_LIMIT * 2 + 4)
            .add_switch_case_edge_group(planner, [Case(condition=is_("ok"), target=coder), Default(target=failed)])
            .add_switch_case_edge_group(coder, [Case(condition=is_("ok"), target=executor), Default(target=failed)])
            .add_switch_case_edge_group(executor, [Case(condition=is_("error"), target=coder), Case(condition=is_("ok"), target=reviewer), Default(target=failed)])
            .add_switch_case_edge_group(reviewer, [Case(condition=is_("approved"), target=approved), Case(condition=is_("rejected"), target=coder), Default(target=failed)])
            .build())


async def run(job):
    """Return after exactly one terminal event was stored."""
    try:
        async with asyncio.timeout(RUN_SECONDS):
            outputs = (await build(job).run(Turn("user", "question"))).get_outputs()
        stop = None if outputs == ["approved"] else job.stop or Stop("internal_error", "The analysis stopped because of an internal error.")
    except TimeoutError:
        stop = Stop("run_timeout", "The analysis took too long and was stopped.")
    except Exception:
        stop = Stop("internal_error", "The analysis stopped because of an internal error.")
    if stop:
        await asyncio.to_thread(job.recorder.fail, stop.code, stop.message)
    return stop
