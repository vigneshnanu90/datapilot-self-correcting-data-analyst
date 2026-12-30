"""Suggest a next question that the same file can answer and that this conversation has not answered yet."""
import calendar
import re
from datetime import date

from app.ai.contracts import MONTH, AnalysisSpec
from app.ai.verification import Unsupported, calculate, leaders, limits, measure_name, month_label, plan_findings, rates_of, spec_errors
from app.services import intake

PRODUCT = re.compile(r"(?i)product|item|article|sku|model|brand|service")


def suggest(facts, rows, profile, earlier=()):
    """Every candidate is calculated first, so the question has an answer with at least two groups."""
    done = [*earlier, facts.spec]
    for spec in candidates(facts, profile):
        if any(answered(spec, d) for d in done):
            continue
        question = ask(spec, rates_of(profile))
        if spec_errors(spec, profile) or plan_findings(question, spec, profile):
            continue
        try:
            ranked = calculate(rows, spec, profile, question).ranked
        except Unsupported:
            continue
        if len(ranked) > 1 and (spec.kind == "breakdown" or moved(ranked, spec)):
            return question
    return ""


def moved(ranked, spec):
    change = ranked[0][1][2]
    return change is not None and (change < 0 if spec.direction == "decrease" else change > 0)


def answered(new, old):
    """A narrower filter alone does not make a question new."""
    if (new.kind, new.measure, new.conditions or []) != (old.kind, old.measure, old.conditions or []):
        return False
    if (new.baseline, new.current) != (old.baseline, old.current):
        return False
    return new.dimension in (old.dimension, *old.contributors)


def candidates(facts, profile):
    spec = facts.spec
    winner = facts.ranked[0][0]
    fixed = [f.column for f in spec.filters]
    columns = [n for n, c in intake.visible(profile).items() if c["groupable"] and n not in fixed]
    others = sorted((n for n in columns if n != spec.dimension), key=lambda n: not PRODUCT.search(n))
    inside = {"filters": [*(f.model_dump() for f in spec.filters), {"column": spec.dimension, "value": winner}], "contributors": []}

    def change(**new):
        return AnalysisSpec.model_validate({**spec.model_dump(), "show": None, **new})
    # With several winners a closer look at the first one by name would be arbitrary.
    single = len(leaders(facts)) == 1
    if spec.kind == "compare" and single and moved(facts.ranked, spec):
        for column in others:
            yield change(dimension=column, **inside)
        for measure, direction in drivers(spec):
            for column in others:
                yield change(dimension=column, measure=measure, direction=direction, **inside)
            yield change(measure=measure, direction=direction, contributors=[])
    if spec.kind == "breakdown" and single and spec.dimension != MONTH:
        for column in others:
            yield change(dimension=column, **inside)
    if spec.kind == "breakdown" and single and spec.dimension == MONTH:
        year, month = map(int, winner.split("-"))
        for column in others:
            yield change(dimension=column, current=whole(year, month))
    dates = next((c for c in profile["columns"] if c["type"] == "date" and c["name"] == spec.date_column), None) or next((c for c in profile["columns"] if c["type"] == "date"), None)
    rank = {"kind": "breakdown", "baseline": None, "contributors": [], "direction": "highest"}
    if dates:
        last = date.fromisoformat(dates["last"])
        before = (last.year - (last.month == 1), last.month - 1 or 12)
        for column in [spec.dimension] * (spec.dimension != MONTH) + others:
            if spec.kind == "breakdown":
                yield change(kind="compare", dimension=column, contributors=[], direction="decrease", date_column=dates["name"], baseline=whole(*before), current=whole(last.year, last.month))
        yield change(**rank | {"dimension": MONTH, "current": None, "date_column": dates["name"]})
    for column in columns:
        yield change(**rank | {"dimension": column, "current": None})


def drivers(spec):
    """Discounts and quantities can explain a change in revenue."""
    if spec.measure.op != "revenue":
        return
    empty = {"units": None, "unit_price": None, "discount": None}
    if spec.measure.discount:
        yield {"op": "mean", "value": spec.measure.discount} | empty, "increase" if spec.direction == "decrease" else "decrease"
    yield {"op": "sum", "value": spec.measure.units} | empty, spec.direction


def whole(year, month):
    return {"start": date(year, month, 1), "end": date(year, month, calendar.monthrange(year, month)[1])}


def ask(spec, rates=()):
    name = measure_name(spec).lower()
    group = "month" if spec.dimension == MONTH else spec.dimension.replace("_", " ")
    scope = f" in {' and '.join(f.value for f in spec.filters)}" if spec.filters else ""
    only = limits(spec, rates)
    scope += f" for rows with {' and '.join(only)}" if only else ""
    if spec.kind == "breakdown":
        when = f" in {month_label(spec.current)}" if spec.current else ""
        return f"Which {group}{scope} had the {spec.direction} {name}{when}?"
    word = "drop" if spec.direction == "decrease" else "increase"
    what = f"{name} {word}" if spec.measure.op == "revenue" else f"{word} in {name}"
    return f"Which {group}{scope} had the biggest {what} in {month_label(spec.current)} vs {month_label(spec.baseline)}?"
