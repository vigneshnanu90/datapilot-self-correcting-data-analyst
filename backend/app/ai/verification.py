"""Independent calculation with decimal arithmetic. It shares no code with generated scripts."""
import calendar
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.ai.contracts import MONTH, AnalysisSpec, Chart, ScriptResult, Series
from app.services import intake

TOP = 10
TOLERANCE = Decimal("0.005")
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
SHORT = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | {"sept": 9}


class Unsupported(ValueError):
    """The data cannot answer the question. The message is shown to the user."""


def spec_errors(spec: AnalysisSpec, profile):
    """Reasons why a plan cannot be calculated at all."""
    columns = intake.visible(profile)
    errors = []

    def need(name, kind, purpose):
        info = columns.get(name) if name else None
        if not info or info["type"] != kind:
            errors.append(f"{purpose} needs an available {kind} column.")

    m = spec.measure
    if m.op == "revenue":
        need(m.units, "number", "measure.units")
        need(m.unit_price, "number", "measure.unit_price")
        if m.discount:
            need(m.discount, "number", "measure.discount")
        if m.units == m.unit_price or m.discount in (m.units, m.unit_price):
            errors.append("Revenue needs different columns for units, price and discount.")
        if m.value:
            errors.append("measure.value has to be null for revenue.")
    elif m.op in ("sum", "mean"):
        need(m.value, "number", "measure.value")
    if m.op != "revenue" and (m.units or m.unit_price or m.discount):
        errors.append("units, unit_price and discount belong to revenue only.")
    if m.op == "count" and m.value:
        errors.append("measure.value has to be null for count.")
    groups = [spec.dimension, *spec.contributors, *(f.column for f in spec.filters)]
    for name in groups:
        if name == MONTH and name == spec.dimension:
            continue
        if not columns.get(name, {}).get("groupable"):
            errors.append("A group or filter uses a column that is unknown, not a category or withheld for privacy.")
    if len(set(groups[:1 + len(spec.contributors)])) != 1 + len(spec.contributors) or len(spec.contributors) > 2:
        errors.append("Use up to two contributors that differ from the dimension.")
    if len({f.column for f in spec.filters}) != len(spec.filters):
        errors.append("Use one filter per column.")
    if spec.kind == "compare":
        if not spec.baseline or not spec.current:
            errors.append("A comparison needs baseline and current.")
        elif not spec.baseline.start <= spec.baseline.end < spec.current.start <= spec.current.end:
            errors.append("baseline has to end before current starts.")
        if spec.direction not in ("decrease", "increase"):
            errors.append("A comparison uses decrease or increase.")
        if spec.dimension == MONTH:
            errors.append("@month belongs to a breakdown.")
        if m.op == "mean" and spec.contributors:
            errors.append("Averages have no contributors.")
    else:
        if spec.baseline or spec.contributors or spec.direction not in ("highest", "lowest"):
            errors.append("A breakdown has no baseline or contributors and uses highest or lowest.")
        if spec.current and spec.current.start > spec.current.end:
            errors.append("The period ends before it starts.")
    if spec.current or spec.dimension == MONTH:
        need(spec.date_column, "date", "date_column")
    return list(dict.fromkeys(errors))


def named_months(question):
    found = []
    for match in re.finditer(r"\b([A-Za-z]{3,9})\b\.?(?:\s+((?:19|20)\d\d))?", question):
        word = match[1].lower()
        month = MONTHS.get(word) or SHORT.get(word)
        # may, mar and dec can be ordinary words or codes. Only May with a capital counts.
        if month and (word != "may" or match[1] == "May"):
            item = (month, int(match[2]) if match[2] else None)
            if item not in found:
                found.append(item)
    return found


def whole_month(period):
    return (period.start.day == 1 and (period.start.year, period.start.month) == (period.end.year, period.end.month)
            and period.end.day == calendar.monthrange(period.end.year, period.end.month)[1])


def plan_findings(question, spec: AnalysisSpec, profile):
    """Compare the plan with the words of the question."""
    found = []
    columns = intake.visible(profile)
    named = named_months(question)
    periods = [p for p in (spec.baseline, spec.current) if p]

    def fits(period, item):
        return whole_month(period) and period.start.month == item[0] and item[1] in (None, period.start.year)
    if len(named) == 2 and spec.kind == "compare" and len(periods) == 2:
        if not (fits(periods[0], named[0]) and fits(periods[1], named[1])
                or fits(periods[0], named[1]) and fits(periods[1], named[0])):
            found.append("Plan: baseline and current have to be the two calendar months named in the question.")
    elif len(named) == 1 and periods and not fits(periods[-1], named[0]):
        found.append("Plan: current has to be the calendar month named in the question.")
    elif named and not periods and spec.dimension != MONTH:
        found.append("Plan: the question names a month, but the plan has no period.")
    elif len(named) == 2 and spec.kind != "compare" and re.search(r"(?i)\b(vs\.?|versus|against|compared)\b", question):
        found.append("Plan: the question compares two months.")
    info = columns.get(spec.date_column or "")
    if not named and info and re.search(r"(?i)\blast month\b", question) and periods:
        if not whole_month(periods[-1]) or periods[-1].start.isoformat()[:7] != info["last"][:7]:
            found.append("Plan: last month is the latest calendar month in the data.")
    used = {spec.dimension, *spec.contributors, *(f.column for f in spec.filters)}
    words = re.sub(r"[_\W]+", " ", question.casefold())
    for name, c in columns.items():
        text = re.sub(r"[_\W]+", " ", name.casefold()).strip()
        forms = {text, text + "s", text[:-1] + "ies" if text.endswith("y") else text}
        if c["groupable"] and name not in used and any(re.search(rf"\b{re.escape(f)}\b", words) for f in forms):
            found.append(f"Plan: the question asks about {name}, but the plan does not use it.")
    down = re.search(r"\b(drop|dropped|fell|fall|fallen|decline|declined|lost|lose|decrease|decreased|shrank|down)\b", words)
    up = re.search(r"\b(grow|grew|grown|growth|increase|increased|gain|gained|rose|rise)\b", words)
    if spec.kind == "compare" and bool(down) != bool(up) and spec.direction != ("decrease" if down else "increase"):
        found.append("Plan: the direction does not fit the question.")
    if spec.kind == "breakdown" and (down or up):
        found.append("Plan: the question asks for a change, so two periods have to be compared.")
    if spec.kind == "breakdown":
        low = re.search(r"\b(lowest|least|worst|smallest|fewest|weakest)\b", words)
        high = re.search(r"\b(highest|most|best|top|largest|biggest|strongest)\b", words)
        if bool(low) != bool(high) and spec.direction != ("lowest" if low else "highest"):
            found.append("Plan: the direction does not fit the question.")
    return found


Key = tuple


def key(metric, group, period, unit, denominator=None) -> Key:
    return metric, tuple(sorted(group)), period, unit, denominator


@dataclass
class Facts:
    spec: AnalysisSpec
    expected: dict = field(default_factory=dict)
    required: set = field(default_factory=set)
    ranked: list = field(default_factory=list)
    splits: dict = field(default_factory=dict)
    charts: list = field(default_factory=list)
    used: int = 0
    left_out: int = 0
    unit: str = "file units"
    name: str = ""


def measure_name(spec):
    m = spec.measure
    return {"revenue": "Revenue", "sum": f"Total {m.value}", "mean": f"Average {m.value}", "count": "Number of rows"}[m.op]


def unit_of(spec, profile, question):
    if spec.measure.op == "count":
        return "rows"
    source = spec.measure.unit_price if spec.measure.op == "revenue" else spec.measure.value
    symbol = next((c["currency"] for c in profile["columns"] if c["name"] == source), None)
    if not symbol and spec.measure.op == "revenue" and re.search(r"(?i)₹|\brs\b|\binr\b|\brupees?\b", question):
        symbol = "₹"
    return symbol or "file units"


def month_label(period):
    if whole_month(period):
        return f"{calendar.month_name[period.start.month]} {period.start.year}"
    return f"{period.start} to {period.end}"


def percent(part, whole):
    return None if part is None or not whole else part / whole * 100


def total(op, values):
    if op == "mean":
        return sum(values) / len(values) if values else None
    return sum(values, Decimal(0))


def calculate(rows, spec: AnalysisSpec, profile, question):
    m = spec.measure
    by_name = {c["name"]: c for c in profile["columns"]}
    filters = []
    for f in spec.filters:
        match = next((r[f.column] for r in rows if r[f.column] and r[f.column].casefold() == f.value.strip().casefold()), None)
        if match is None:
            raise Unsupported(f"The value used to filter {f.column} is not in the file.")
        filters.append((f.column, match.casefold()))
    needed = [n for n in (m.value, m.units, m.unit_price, m.discount) if n]
    groups = [g for g in (spec.dimension, *spec.contributors) if g != MONTH]
    dated = bool(spec.current) or spec.dimension == MONTH
    facts = Facts(spec, unit=unit_of(spec, profile, question), name=measure_name(spec))
    kept = []
    for r in rows:
        if any((r[c] or "").casefold() != v for c, v in filters):
            continue
        if any(r[n] is None for n in [*needed, *groups]) or dated and r[spec.date_column] is None:
            facts.left_out += 1
            continue
        when = r[spec.date_column] if dated else None
        period = None
        if spec.kind == "compare":
            period = next((n for n, p in (("baseline", spec.baseline), ("current", spec.current)) if p.start <= when <= p.end), None)
            if not period:
                continue
        elif spec.current and not spec.current.start <= when <= spec.current.end:
            continue
        if m.op == "revenue":
            amount = r[m.units] * r[m.unit_price] * (1 - (r[m.discount] if m.discount else 0))
        else:
            amount = Decimal(1) if m.op == "count" else r[m.value]
        group = f"{when:%Y-%m}" if spec.dimension == MONTH else r[spec.dimension]
        kept.append((period, group, r, amount))
    facts.used = len(kept)
    if spec.kind == "compare":
        for name, p in (("baseline", spec.baseline), ("current", spec.current)):
            if not any(k[0] == name for k in kept):
                info = by_name[spec.date_column]
                raise Unsupported(f"The file has no usable rows for {month_label(p)}. Its dates run from {info['first']} to {info['last']}.")
        compare(facts, kept)
    else:
        if not kept:
            raise Unsupported("The file has no usable rows for this question.")
        breakdown(facts, kept)
    return facts


def put(facts, needed, *args, value):
    k = key(*args)
    facts.expected[k] = value
    if needed:
        facts.required.add(k)


def compare(facts, kept):
    spec, op = facts.spec, facts.spec.measure.op
    before, after = str(spec.baseline), str(spec.current)
    both = f"{before}>{after}"

    def changes(items):
        cells = defaultdict(lambda: {"baseline": [], "current": []})
        for period, group, amount in items:
            cells[group][period].append(amount)
        result = {}
        for group, c in cells.items():
            old, new = total(op, c["baseline"]), total(op, c["current"])
            result[group] = (old, new, None if old is None or new is None else new - old)
        return result

    sign = 1 if spec.direction == "decrease" else -1
    groups = changes((p, g, a) for p, g, _, a in kept)
    facts.ranked = sorted(groups.items(), key=lambda i: (i[1][2] is None, sign * (i[1][2] or 0), i[0]))
    for rank, (group, (old, new, change)) in enumerate(facts.ranked, 1):
        g, need = [(spec.dimension, group)], rank <= TOP
        put(facts, need, "baseline", g, before, "value", value=old)
        put(facts, need, "current", g, after, "value", value=new)
        put(facts, need, "change", g, both, "value", value=change)
        put(facts, need, "pct_change", g, both, "percent", "baseline", value=percent(change, old))
        put(facts, need, "rank", g, both, "rank", value=Decimal(rank))
    winner, (_, _, moved) = facts.ranked[0]
    for column in spec.contributors:
        parts = changes((p, r[column], a) for p, g, r, a in kept if g == winner)
        order = sorted(parts.items(), key=lambda i: (-(percent(i[1][2], moved) or 0), i[0]))
        facts.splits[column] = [(name, *v, percent(v[2], moved)) for name, v in order]
        for n, (name, old, new, change, share) in enumerate(facts.splits[column], 1):
            g, need = [(spec.dimension, winner), (column, name)], n <= TOP
            put(facts, need, "baseline", g, before, "value", value=old)
            put(facts, need, "current", g, after, "value", value=new)
            put(facts, need, "change", g, both, "value", value=change)
            put(facts, need, "contribution", g, both, "percent", "group_change", value=share)
    old_name, new_name = month_label(spec.baseline), month_label(spec.current)
    top = facts.ranked[:TOP]
    facts.charts.append(chart("trend", f"{facts.name} by {spec.dimension}, {old_name} and {new_name}", spec.dimension, facts,
                              [g for g, _ in top], [(old_name, [v[0] for _, v in top]), (new_name, [v[1] for _, v in top])]))
    if spec.contributors:
        column = spec.contributors[0]
        rows = facts.splits[column][:TOP]
        facts.charts.append(chart("breakdown", f"Change in {facts.name.lower()} of {winner} by {column}, {old_name} to {new_name}",
                                  column, facts, [r[0] for r in rows], [("Change", [r[3] for r in rows])]))


def breakdown(facts, kept):
    spec, op = facts.spec, facts.spec.measure.op
    period = str(spec.current) if spec.current else "all"
    cells = defaultdict(list)
    for _, group, _, amount in kept:
        cells[group].append(amount)
    values = {g: total(op, v) for g, v in cells.items()}
    sign = -1 if spec.direction == "highest" else 1
    facts.ranked = sorted(values.items(), key=lambda i: (sign * i[1], i[0]))
    whole = sum(values.values(), Decimal(0))
    for rank, (group, value) in enumerate(facts.ranked, 1):
        g, need = [(spec.dimension, group)], rank <= TOP
        put(facts, need, "total", g, period, "value", value=value)
        put(facts, need, "rank", g, period, "rank", value=Decimal(rank))
        if op != "mean":
            put(facts, need, "share", g, period, "percent", "total", value=percent(value, whole))
    when = month_label(spec.current) if spec.current else "all dates"
    top = facts.ranked[:TOP]
    name = "month" if spec.dimension == MONTH else spec.dimension
    facts.charts.append(chart("ranking", f"{facts.name} by {name}, {when}", name, facts, [g for g, _ in top], [(facts.name, [v for _, v in top])]))


def chart(name, title, x, facts, categories, series):
    more = f" (top {TOP} of {len(facts.ranked)})" if name != "breakdown" and len(facts.ranked) > TOP else ""
    return Chart(id=name, title=title + more, x_label=x, y_label=f"{facts.name} ({facts.unit})", unit=facts.unit, categories=categories,
                 series=[Series(name=n, values=[None if v is None else float(v) for v in values]) for n, values in series])


def close(a, b):
    if a is None or b is None:
        return a is None and b is None
    a, b = Decimal(str(a)), Decimal(str(b))
    return abs(a - b) <= max(TOLERANCE, abs(b) * Decimal("1e-9"))


def say(k):
    metric, group, period, _, denominator = k
    where = ", ".join(f"{c}={v}" for c, v in group)
    return f"{metric} of {where} for {period}" + (f" with denominator {denominator}" if denominator else "")


def explain(k, value, facts):
    """Name the wrong part of a claim. Group names from the script are repeated only if they exist in the data."""
    metric, group, period, unit, denominator = k
    if k in facts.expected:
        owner = next((o for o, v in facts.expected.items() if o != k and value not in (None, 0) and close(value, v) and v and o[3] == unit), None)
        text = f"The value for {say(k)} is wrong."
        return text + (f" It belongs to {say(owner)}." if owner else "")
    same = [e for e in facts.expected if e[0] == metric and e[1] == group]
    if not any(e[1] == group for e in facts.expected):
        return f"A {metric} claim names a group that is not part of this analysis."
    if not same:
        return f"The metric {metric} is not defined for {say(('group', group, 'this plan', '', None))}."
    target = same[0]
    wrong = [n for n, a, b in (("period", period, target[2]), ("unit", unit, target[3]), ("denominator", denominator, target[4])) if a != b]
    return f"The {' and '.join(wrong)} of {metric} for {', '.join(f'{c}={v}' for c, v in group)} is wrong. Expected {say(target)}, unit {target[3]}."


def result_findings(result: ScriptResult, facts: Facts):
    found, seen = [], set()
    for claim in result.claims:
        k = key(claim.metric, [(g.column, g.value) for g in claim.group], claim.period, claim.unit, claim.denominator)
        if k in seen:
            found.append("A claim appears twice.")
            continue
        seen.add(k)
        if k not in facts.expected or not close(claim.value, facts.expected[k]):
            found.append(explain(k, claim.value, facts))
    found += [f"Missing: {say(k)}." for k in facts.expected if k in facts.required and k not in seen]
    charts = {c.id: c for c in result.charts}
    if len(charts) != len(result.charts) or charts.keys() != {c.id for c in facts.charts}:
        found.append("Charts: expected exactly " + ", ".join(c.id for c in facts.charts) + ".")
    for want in facts.charts:
        got = charts.get(want.id)
        if not got:
            continue
        for part in ("title", "x_label", "y_label", "unit"):
            if getattr(got, part) != getattr(want, part):
                found.append(f"Chart {want.id}: {part} has to be {getattr(want, part)!r}.")
        if got.categories != want.categories:
            found.append(f"Chart {want.id}: categories have to be the ranked groups in this order: {', '.join(want.categories)}.")
        elif [s.name for s in got.series] != [s.name for s in want.series]:
            found.append(f"Chart {want.id}: series have to be {', '.join(s.name for s in want.series)}.")
        else:
            for a, b in zip(got.series, want.series):
                wrong = [c for c, x, y in zip(want.categories, a.values, b.values) if not close(x, y)]
                if len(a.values) != len(b.values) or wrong:
                    found.append(f"Chart {want.id}: plotted values of {b.name} are wrong" + (f" for {', '.join(wrong)}." if wrong else "."))
    return list(dict.fromkeys(found))
