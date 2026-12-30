"""Independent calculation with decimal arithmetic. It shares no code with generated scripts."""
import calendar
import operator
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext

from app.ai.contracts import MONTH, AnalysisSpec, Chart, ScriptResult, Series
from app.services import intake

TOP = 10  # ranked groups without a request for another number
LISTED = 100  # longest ranking on request
BARS = 30  # readable bars in one chart
TREND_MONTHS = 60
CONDITIONS = 4
COMPARE = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
WORDS = {"=": "equal to", "!=": "other than", "<": "below", "<=": "of at most", ">": "above", ">=": "of at least"}
TOLERANCE = Decimal("0.005")
# Rates are calculated as fractions, where 0.005 would hide half a percentage point.
FRACTION = "fraction"
FRACTION_TOLERANCE = TOLERANCE / 100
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
    elif m.op in ("sum", "sum_abs", "mean"):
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
    conditions = spec.conditions or []
    for c in conditions:
        need(c.column, "number", "A condition")
    if len({(c.column, c.op, c.value) for c in conditions}) != len(conditions) or len(conditions) > CONDITIONS:
        errors.append(f"Use up to {CONDITIONS} different conditions.")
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
    if spec.show is not None and spec.show < 0:
        errors.append("show is null, 0 for all groups, or a positive number.")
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


NUMBERS = {w: i for i, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)} | {"fifteen": 15, "twenty": 20}
COUNT = r"(\d{1,3}|" + "|".join(NUMBERS) + r")"
RANKED = r"(?:top|bottom|best|worst|highest|lowest|largest|smallest|biggest|strongest|weakest)"
TOP_N = re.compile(rf"(?i)\b{RANKED}\s+{COUNT}\b(?!\s*%|\s+percent|[.,]\d)|\b{COUNT}\s+{RANKED}\b")
EVERY = re.compile(r"(?i)\brank(?:ing)?\s+(?:of\s+)?(?:all|every|each)\b|\b(?:complete|full|entire)\s+(?:\w+\s+){0,3}(?:ranking|list|table)\b")
MONTHLY = re.compile(r"(?i)\b(?:which|what)\s+months?\b|\bmonthly\b|\b(?:by|per|each|every)\s+month\b|\bmonth[ -]by[ -]month\b|\ball\s+\w+\s+months\b")


def requested(question):
    """The length of the ranking that the question states: a number, 0 for all, or None if it does not say."""
    top = TOP_N.search(question)
    if bool(top) == bool(EVERY.search(question)):
        return None
    word = (top[1] or top[2]).lower() if top else "0"
    return NUMBERS.get(word) or int(word)


# "product category" and "product returns" name a category and returns. They do not ask for a split by product.
NOUNS = {"return", "returns", "sales", "revenue", "quantity", "quantities", "orders"}
ASKS = {"which", "what", "by", "per", "each", "every"}


def asked(form, words, others):
    """True if the question uses a column name on its own, and not only to describe the noun behind it."""
    for match in re.finditer(rf"\b{re.escape(form)}\b", words):
        after = words[match.end():].strip()
        before = words[:match.start()].split()
        if any(re.match(rf"{re.escape(o)}\b", after) for o in others):
            continue
        if after.split(" ")[0] in NOUNS and not (before and before[-1] in ASKS):
            continue
        return True
    return False


def forms_of(name):
    text = re.sub(r"[_\W]+", " ", name.casefold()).strip()
    return {text, text + "s", text[:-1] + "ies" if text.endswith("y") else text}


ABSOLUTE = re.compile(r"(?i)\babsolute\s+(?:quantit(?:y|ies)|values?|units)\b")
QUANTITY = re.compile(r"(?i)\b(?:absolute|total|highest|lowest|largest|smallest)\s+quantit(?:y|ies)\b|\bquantity\s+of\b|\breturned\s+units\b|\bunits\s+returned\b")
RETURNED = re.compile(r"(?i)\breturned\s+(?:units|quantit(?:y|ies)|items|products)\b|\b(?:units|items|products)\s+returned\b")
NETTED = re.compile(r"(?i)\b(?:net|includ(?:e|es|ing)|exclud(?:e|es|ing))\b")


def number_findings(question, spec, profile):
    """Compare measure and conditions with the words of the question. Equal results in one file do not make a wrong plan right."""
    found, op = [], spec.measure.op
    if op == "count" and QUANTITY.search(question):
        found.append("Plan: the question asks for a quantity. count only counts rows, so add up a quantity column with sum or sum_abs.")
    elif op == "sum" and ABSOLUTE.search(question):
        found.append("Plan: the question asks for absolute values, so measure.op has to be sum_abs.")
    conditions = spec.conditions or []
    if (RETURNED.search(question) and re.search(r"(?i)\bnegative\b", question) and not NETTED.search(question)
            and not any(c.op in ("<", "<=") and c.value <= 0 or c.op == "=" and c.value < 0 for c in conditions)):
        found.append("Plan: the question asks about rows with negative values only, so conditions has to keep just those rows, for example with < 0.")
    for c in conditions:
        if scale_of(c.column, profile) in intake.RATES and re.search(rf"(?<![\d.]){re.escape(figure(c.value))}\s*(?:%|percent\b)", question):
            found.append(f"Plan: {c.column} is compared as a fraction, so {figure(c.value)}% is {figure(c.value / 100)}.")
    return found


def month_findings(question, spec, info):
    """A monthly trend has to cover the months that the question names."""
    first, last = (spec.current.start, spec.current.end) if spec.current else (date.fromisoformat(info["first"]), date.fromisoformat(info["last"]))
    named = named_months(question)
    if len(named) == 2 and spec.current and re.search(r"(?i)\b(from|between)\b", question):
        (a, year_a), (b, year_b) = named
        if (first.month, last.month) != (a, b) or year_a not in (None, first.year) or year_b not in (None, last.year):
            return ["Plan: current has to run from the first to the second month named in the question."]
    years = [int(y) for y in re.findall(r"\b((?:19|20)\d\d)\b", question)]
    if named or not years or re.search(r"(?i)\b(q[1-4]|quarters?|half|weeks?|since|after|before|until|last|first)\b", question):
        return []
    start, end = date(min(years), 1, 1), date(max(years), 12, 31)
    whole = first == start and last == end
    data = max(start, date.fromisoformat(info["first"])), min(end, date.fromisoformat(info["last"]))
    if not whole and not (start <= first <= data[0] and data[1] <= last <= end):
        return [f"Plan: the question asks about {' and '.join(map(str, sorted(set(years))))}, so current has to run from {start} to {end}."]
    return []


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
    elif len(named) == 1 and periods and spec.dimension != MONTH and not fits(periods[-1], named[0]):
        found.append("Plan: current has to be the calendar month named in the question.")
    elif named and not periods and spec.dimension != MONTH:
        found.append("Plan: the question names a month, but the plan has no period.")
    elif len(named) == 2 and spec.kind != "compare" and re.search(r"(?i)\b(vs\.?|versus|against|compared)\b", question):
        found.append("Plan: the question compares two months.")
    info = columns.get(spec.date_column or "")
    if not named and info and re.search(r"(?i)\blast month\b", question) and periods:
        if not whole_month(periods[-1]) or periods[-1].start.isoformat()[:7] != info["last"][:7]:
            found.append("Plan: last month is the latest calendar month in the data.")
    if spec.dimension == MONTH and info:
        found += month_findings(question, spec, info)
    wanted = requested(question)
    if wanted is not None and spec.show != wanted and not (wanted == 0 and spec.dimension == MONTH and spec.show is None):
        found.append("Plan: the question asks for " + (f"{wanted} ranked groups" if wanted else "all groups") + f", so show has to be {wanted}.")
    used = {spec.dimension, *spec.contributors, *(f.column for f in spec.filters)}
    words = re.sub(r"[_\W]+", " ", question.casefold())
    mentioned = False
    names = {name: forms_of(name) for name, c in columns.items() if c["groupable"]}
    for name, c in columns.items():
        others = {f for other, forms in names.items() if other != name for f in forms}
        if not c["groupable"] or not any(asked(f, words, others) for f in names[name]):
            continue
        mentioned = True
        if name not in used:
            found.append(f"Plan: the question asks about {name}, but the plan does not use it.")
    found += number_findings(question, spec, profile)
    if (spec.kind == "breakdown" and spec.dimension != MONTH and not mentioned and MONTHLY.search(question)
            and any(c["type"] == "date" for c in columns.values())):
        found.append("Plan: the question asks about months, so dimension has to be @month.")
    down = re.search(r"\b(drop|dropped|fell|fall|fallen|decline|declined|lost|lose|decrease|decreased|shrank|down)\b", words)
    up = re.search(r"\b(grow|grew|grown|growth|increase|increased|gain|gained|rose|rise)\b", words)
    if spec.kind == "compare" and bool(down) != bool(up) and spec.direction != ("decrease" if down else "increase"):
        found.append("Plan: the direction does not fit the question.")
    if spec.kind == "breakdown" and (down or up):
        found.append("Plan: the question asks for a change, so two periods have to be compared.")
    if spec.kind == "breakdown":
        low = re.search(r"\b(lowest|least|worst|smallest|fewest|weakest|bottom)\b", words)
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
    listed: int = 0  # ranked groups that the user sees and the script has to return
    gaps: list = field(default_factory=list)  # requested months without rows
    wanted: int = 0  # length that was asked for. listed is longer if groups tie at the end
    hidden: int = 0  # groups that tie with the last listed one and do not fit
    rates: set = field(default_factory=set)  # columns whose numbers are fractions
    unclear: str = ""  # measured column that may be a rate, but does not say how it is written

    @property
    def rate(self):
        """Values are fractions of 1. Only report.py turns them into percentages."""
        return self.unit == FRACTION

    def tolerance(self, unit):
        return FRACTION_TOLERANCE if self.rate and unit == "value" else TOLERANCE


def measure_name(spec):
    m = spec.measure
    return {"revenue": "Revenue", "sum": f"Total {m.value}", "sum_abs": f"Total absolute {m.value}", "mean": f"Average {m.value}", "count": "Number of rows"}[m.op]


def scale_of(name, profile):
    return next((c.get("scale") for c in profile["columns"] if c["name"] == name), None)


def is_rate(spec, profile):
    return spec.measure.op in ("sum", "sum_abs", "mean") and scale_of(spec.measure.value, profile) in intake.RATES


def figure(value):
    """A number of the plan as text, without exponent or trailing zeros."""
    return f"{(Decimal(str(value)) or Decimal(0)).normalize():f}"


def rates_of(profile):
    return {c["name"] for c in profile["columns"] if c.get("scale") in intake.RATES}


def limits(spec, rates=()):
    """The conditions in words, for example: units below 0."""
    return [f"{c.column} {WORDS[c.op]} " + (figure(Decimal(str(c.value)) * 100) + "%" if c.column in rates else figure(c.value)) for c in spec.conditions or []]


def check_scales(spec, profile, question):
    """Stop instead of guessing where the scale decides the answer."""
    m = spec.measure
    points = re.search(r"(?i)\bpercentage[ -]points?\b|\bpp\b", question)
    column = m.discount if m.op == "revenue" else m.value if points else None
    if column and scale_of(column, profile) == "unclear":
        raise Unsupported(f"The file does not say how {column} is written: 0.10 could mean 10% or 0.10%. Write the values with a percent sign, for example 10%.")
    for c in spec.conditions or []:
        if scale_of(c.column, profile) == "unclear" and re.search(r"(?i)%|\bpercent", question):
            raise Unsupported(f"The file does not say how {c.column} is written, so it cannot be compared with a percentage. Write the values with a percent sign, for example 10%.")


def unit_of(spec, profile, question):
    if spec.measure.op == "count":
        return "rows"
    if is_rate(spec, profile):
        return FRACTION
    source = spec.measure.unit_price if spec.measure.op == "revenue" else spec.measure.value
    symbol = next((c["currency"] for c in profile["columns"] if c["name"] == source), None)
    if not symbol and spec.measure.op == "revenue" and re.search(r"(?i)₹|\brs\b|\binr\b|\brupees?\b", question):
        symbol = "₹"
    return symbol or "file units"


def month_name(year, month):
    return f"{calendar.month_name[month]} {year}"


def month_label(period):
    a, b = period.start, period.end
    if whole_month(period):
        return month_name(a.year, a.month)
    if a.day == 1 and b.day == calendar.monthrange(b.year, b.month)[1]:
        return str(a.year) if (a.year, a.month, b.month) == (b.year, 1, 12) else f"{month_name(a.year, a.month)} to {month_name(b.year, b.month)}"
    return f"{period.start} to {period.end}"


def percent(part, whole):
    return None if part is None or not whole else part / whole * 100


STEP = Decimal("1e-25")


def settle(value):
    """Averages can have endless decimals. A fixed last digit keeps equal averages equal."""
    return None if value is None else value.quantize(STEP)


def total(op, values):
    if op == "mean":
        return settle(sum(values) / len(values)) if values else None
    return sum(values, Decimal(0))


def ranks(values):
    """Competition ranks of sorted values: 1, 1, 3. Only exactly equal values share a rank."""
    found = []
    for i, v in enumerate(values):
        found.append(found[-1] if i and v == values[i - 1] else i + 1)
    return found


def result_of(facts, entry):
    """The number that decides the rank of an entry of facts.ranked."""
    return entry[1][2] if facts.spec.kind == "compare" else entry[1]


def leaders(facts):
    """Every group on rank 1."""
    best = result_of(facts, facts.ranked[0])
    return [e[0] for e in facts.ranked if result_of(facts, e) == best]


def calculate(rows, spec: AnalysisSpec, profile, question):
    with localcontext(prec=60):
        return _calculate(rows, spec, profile, question)


def _calculate(rows, spec, profile, question):
    m = spec.measure
    check_scales(spec, profile, question)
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
    facts.unclear = m.value if m.value and scale_of(m.value, profile) == "unclear" else ""
    facts.rates = rates_of(profile)
    conditions = [(c.column, COMPARE[c.op], Decimal(str(c.value))) for c in spec.conditions or []]
    kept = []
    for r in rows:
        if any((r[c] or "").casefold() != v for c, v in filters):
            continue
        # Conditions see the signed numbers of the file. Absolute values are taken afterwards.
        fails = any(r[c] is not None and not compared(r[c], v) for c, compared, v in conditions)
        required = groups if fails else [*needed, *groups, *(c for c, _, _ in conditions)]
        if any(r[n] is None for n in required) or dated and r[spec.date_column] is None:
            facts.left_out += not fails
            continue
        when = r[spec.date_column] if dated else None
        period = None
        if spec.kind == "compare":
            period = next((n for n, p in (("baseline", spec.baseline), ("current", spec.current)) if p.start <= when <= p.end), None)
            if not period:
                continue
        elif spec.current and not spec.current.start <= when <= spec.current.end:
            continue
        if fails:
            if m.op == "mean":
                continue
            # A group without a matching row stays in the ranking, and its sum is zero.
            amount = Decimal(0)
        elif m.op == "revenue":
            amount = r[m.units] * r[m.unit_price] * (1 - (r[m.discount] if m.discount else 0))
        else:
            amount = Decimal(1) if m.op == "count" else abs(r[m.value]) if m.op == "sum_abs" else r[m.value]
        group = f"{when:%Y-%m}" if spec.dimension == MONTH else r[spec.dimension]
        kept.append((period, group, r, amount))
        facts.used += not fails
    if conditions and not facts.used:
        raise Unsupported(f"The file has no rows with {' and '.join(limits(spec, facts.rates))} for this question, so there is nothing to rank.")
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


def length(facts):
    """How many ranked groups are shown. A request that is too long is refused and never shortened silently."""
    count, show = len(facts.ranked), facts.spec.show
    if show is None and facts.spec.dimension == MONTH:
        return count
    facts.wanted = min(show or count, count) if show is not None else min(TOP, count)
    if facts.wanted > LISTED:
        raise Unsupported(f"A ranking of {facts.wanted:,} groups is too long. Ask for up to {LISTED}, for example the top 20.")
    # Groups that tie with the last one belong to the list as well.
    last = result_of(facts, facts.ranked[facts.wanted - 1])
    tied = sum(result_of(facts, e) == last for e in facts.ranked[facts.wanted:])
    if facts.wanted + tied > (BARS if show is None else LISTED):
        facts.hidden = tied
        return facts.wanted
    return facts.wanted + tied


def size(facts, count):
    """Which part of the ranking is shown, for titles."""
    word = "lowest" if facts.spec.direction == "lowest" else "top"
    if count == facts.listed > facts.wanted:
        return f"{word} {facts.wanted} and ties, {count} of {len(facts.ranked)}"
    return f"{word} {count} of {len(facts.ranked)}"


def scope(facts):
    """Conditions as part of a title."""
    text = " and ".join(limits(facts.spec, facts.rates))
    return "" if not text else f", only {text}" if len(text) <= 120 else f", only rows that meet {len(facts.spec.conditions)} conditions"


def bars(facts):
    return facts.ranked[:min(facts.listed, BARS)]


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
    facts.listed = length(facts)
    places = ranks([change for _, (_, _, change) in facts.ranked])
    for i, (group, (old, new, change)) in enumerate(facts.ranked):
        g, need, rank = [(spec.dimension, group)], i < facts.listed, places[i]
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
    top = bars(facts)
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
    monthly = spec.dimension == MONTH
    facts.listed = length(facts)
    places = ranks([v for _, v in facts.ranked])
    for i, (group, value) in enumerate(facts.ranked):
        g, need, rank = [(spec.dimension, group)], monthly or i < facts.listed, places[i]
        put(facts, need, "total", g, period, "value", value=value)
        put(facts, need, "rank", g, period, "rank", value=Decimal(rank))
        if op != "mean":
            put(facts, need, "share", g, period, "percent", "total", value=percent(value, whole))
    when = month_label(spec.current) if spec.current else "all dates"
    if monthly:
        # A trend is a time series: every month of the period in calendar order. A month without rows stays open and is not zero.
        months = calendar_months(spec.current, values)
        facts.gaps = [m for m in months if m not in values]
        facts.charts.append(chart("trend", f"{facts.name} by month, {when}", "month", facts, months, [(facts.name, [values.get(m) for m in months])], "line"))
        return
    top, name = bars(facts), spec.dimension
    facts.charts.append(chart("ranking", f"{facts.name} by {name}, {when}", name, facts, [g for g, _ in top], [(facts.name, [v for _, v in top])]))


def calendar_months(period, values):
    """All months of the period as 2026-09. Without a period, from the first to the last month with rows."""
    first, last = (f"{period.start:%Y-%m}", f"{period.end:%Y-%m}") if period else (min(values), max(values))
    (year, month), (end_year, end_month) = (map(int, m.split("-")) for m in (first, last))
    count = (end_year - year) * 12 + end_month - month + 1
    if count > TREND_MONTHS:
        raise Unsupported(f"A monthly trend can cover up to {TREND_MONTHS} months, and this one has {count}. Ask about a shorter period.")
    return [f"{year + (month - 1 + i) // 12:04}-{(month - 1 + i) % 12 + 1:02}" for i in range(count)]


def chart(name, title, x, facts, categories, series, kind="bar"):
    cut = kind == "bar" and name != "breakdown" and len(facts.ranked) > len(categories)
    more = f" ({size(facts, len(categories))})" if cut else ""
    return Chart(id=name, type=kind, title=title + scope(facts) + more, x_label=x, y_label=f"{facts.name} ({facts.unit})", unit=facts.unit, categories=categories,
                 series=[Series(name=n, values=[None if v is None else float(v) for v in values]) for n, values in series])


def close(a, b, tolerance=TOLERANCE):
    if a is None or b is None:
        return a is None and b is None
    a, b = Decimal(str(a)), Decimal(str(b))
    return abs(a - b) <= max(tolerance, abs(b) * Decimal("1e-9"))


def say(k):
    metric, group, period, _, denominator = k
    where = ", ".join(f"{c}={v}" for c, v in group)
    return f"{metric} of {where} for {period}" + (f" with denominator {denominator}" if denominator else "")


KEEP = "Rates stay fractions with unit value, so 10% is 0.10. The report turns them into percentages."


def times_hundred(value, expected):
    return bool(value and expected) and close(value, expected * 100)


def explain(k, value, facts):
    """Name the wrong part of a claim. Group names from the script are repeated only if they exist in the data."""
    metric, group, period, unit, denominator = k
    if k in facts.expected:
        if facts.rate and unit == "value" and times_hundred(value, facts.expected[k]):
            return f"The value for {say(k)} is 100 times too large. {KEEP}"
        owner = next((o for o, v in facts.expected.items() if o != k and value not in (None, 0) and close(value, v, facts.tolerance(unit)) and v and o[3] == unit), None)
        text = f"The value for {say(k)} is wrong."
        return text + (f" It belongs to {say(owner)}." if owner else "")
    same = [e for e in facts.expected if e[0] == metric and e[1] == group]
    if not any(e[1] == group for e in facts.expected):
        return f"A {metric} claim names a group that is not part of this analysis."
    if not same:
        return f"The metric {metric} is not defined for {say(('group', group, 'this plan', '', None))}."
    target = same[0]
    wrong = [n for n, a, b in (("period", period, target[2]), ("unit", unit, target[3]), ("denominator", denominator, target[4])) if a != b]
    return f"The {' and '.join(wrong)} of {metric} for {', '.join(f'{c}={v}' for c, v in group)} is wrong. Expected {say(target)}, unit {target[3]}." + (
        f" {KEEP}" if facts.rate and "unit" in wrong and target[3] == "value" else "")


def source_findings(source, spec):
    """Rows with -1 give the same number counted or added up, so the values alone cannot show that absolute values are missing."""
    code = re.sub(r"#.*", "", source)
    if spec.measure.op == "sum_abs" and not re.search(r"\b(?:abs|fabs|absolute)\b", code):
        return [f"The script never takes absolute values. Add up the absolute values of {spec.measure.value}. Do not count rows."]
    return []


def result_findings(result: ScriptResult, facts: Facts):
    found, seen = [], set()
    for claim in result.claims:
        k = key(claim.metric, [(g.column, g.value) for g in claim.group], claim.period, claim.unit, claim.denominator)
        if k in seen:
            found.append("A claim appears twice.")
            continue
        seen.add(k)
        if k not in facts.expected or not close(claim.value, facts.expected[k], facts.tolerance(claim.unit)):
            found.append(explain(k, claim.value, facts))
    found += [f"Missing: {say(k)}." for k in facts.expected if k in facts.required and k not in seen]
    charts = {c.id: c for c in result.charts}
    if len(charts) != len(result.charts) or charts.keys() != {c.id for c in facts.charts}:
        found.append("Charts: expected exactly " + ", ".join(c.id for c in facts.charts) + ".")
    for want in facts.charts:
        got = charts.get(want.id)
        if not got:
            continue
        for part in ("type", "title", "x_label", "y_label", "unit"):
            if getattr(got, part) != getattr(want, part):
                found.append(f"Chart {want.id}: {part} has to be {getattr(want, part)!r}.")
        if got.categories != want.categories:
            found.append(f"Chart {want.id}: categories have to be {'all months in calendar order' if want.type == 'line' else 'the ranked groups in this order'}: {', '.join(want.categories)}.")
        elif [s.name for s in got.series] != [s.name for s in want.series]:
            found.append(f"Chart {want.id}: series have to be {', '.join(s.name for s in want.series)}.")
        else:
            for a, b in zip(got.series, want.series):
                wrong = [c for c, x, y in zip(want.categories, a.values, b.values) if not close(x, y, facts.tolerance("value"))]
                if len(a.values) != len(b.values) or wrong:
                    found.append(f"Chart {want.id}: plotted values of {b.name} are wrong" + (f" for {', '.join(wrong)}." if wrong else "."))
                    empty = [c for c, y in zip(want.categories, b.values) if y is None and c in wrong]
                    if empty:
                        found.append(f"Chart {want.id}: {', '.join(empty)} has no rows, so the value has to be null.")
    return list(dict.fromkeys(found))
