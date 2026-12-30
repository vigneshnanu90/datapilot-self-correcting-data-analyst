"""Answer text, ranking table and final charts, made only from independently calculated values.

Rates arrive as fractions. This is the only place that turns them into percentages."""
import calendar
import io
import re
from decimal import ROUND_HALF_UP, Decimal

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

from app.ai.contracts import MONTH
from app.ai.verification import FRACTION, Facts, leaders, limits, month_label, month_name, ranks, result_of, scope, size

COLORS = ("#c9a27e", "#d95b14")


def plain(value):
    """Two decimals. Fractions such as a discount of 0.025 keep up to four."""
    number = Decimal(value)
    if 0 < abs(number) < 1:
        text = f"{number.quantize(Decimal('0.0001'), ROUND_HALF_UP):f}".rstrip("0")
        whole, _, part = text.partition(".")
        return f"{whole}.{part.ljust(2, '0')}" if part else "0"
    return f"{number.quantize(Decimal('0.01'), ROUND_HALF_UP):,f}".removesuffix(".00")


def amount(value, unit):
    if value is None:
        return "no value"
    text = plain(abs(Decimal(value)) * (100 if unit == FRACTION else 1))
    sign = "-" if value < 0 and text != "0" else ""
    if unit == FRACTION:
        return f"{sign}{text}%"
    if unit in ("rows", "file units"):
        return f"{sign}{text}" + (" rows" if unit == "rows" else "")
    return f"{sign}{unit}{text}"


def difference(value, unit):
    """The size of a change. Two rates differ by percentage points, never by percent."""
    if unit != FRACTION:
        return amount(abs(value), unit)
    text = plain(abs(Decimal(value)) * 100)
    return f"{text} percentage point{'' if text == '1' else 's'}"


def percentage(value):
    return f"{abs(Decimal(value)).quantize(Decimal('0.01'), ROUND_HALF_UP)}%"


def verb(change):
    return "fell" if change < 0 else "rose"


NAMED = 30


def names(items):
    """All names in one phrase. A very long list ends with the number of names that are left."""
    items = list(items)
    if len(items) > NAMED:
        return f"{', '.join(items[:NAMED])} and {len(items) - NAMED} more"
    return " and ".join([", ".join(items[:-1]), items[-1]] if len(items) > 1 else items)


def winners(facts):
    return [label(facts, g) for g in leaders(facts)]


def title_names(facts):
    """Winners for the headline, which has to stay short."""
    tied = winners(facts)
    text = names(tied)
    return text if len(tied) <= 6 and len(text) <= 120 else f"{len(tied)} groups"


def compose(facts: Facts, question=""):
    """Return headline, answer and suggested question."""
    spec = facts.spec
    headline, parts = comparison(facts) if spec.kind == "compare" else ranking(facts)
    if facts.unclear:
        parts.append(f"The file does not mark {facts.unclear} as a percentage, so its values are shown as they are.")
    elif facts.unit == "file units":
        parts.append("Amounts use the units of the file.")
    if facts.left_out:
        parts.append(f"{facts.left_out:,} row{'s' if facts.left_out != 1 else ''} without a needed value {'were' if facts.left_out != 1 else 'was'} left out.")
    if facts.hidden:
        parts.append(f"{facts.hidden:,} more tie with the last group shown and are left out of the list.")
    kept = [f"{f.column} {f.value}" for f in spec.filters] + limits(spec, facts.rates)
    if kept:
        parts.append(f"Only rows with {' and '.join(kept)} are included.")
    if spec.measure.op == "sum_abs":
        parts.append(f"Absolute values of {spec.measure.value} are added up, so negative values count as positive amounts.")
    if question:
        parts.append(f"Suggested next question: {question}")
    return headline, " ".join(parts), question


def comparison(facts):
    spec, unit, name = facts.spec, facts.unit, facts.name
    old_name, new_name = month_label(spec.baseline), month_label(spec.current)
    winner, (old, new, change) = facts.ranked[0]
    word = "decline" if spec.direction == "decrease" else "increase"
    if change is None or change == 0 or (change > 0) == (spec.direction == "decrease"):
        parts = [f"No {spec.dimension} had a {word} in {name.lower()} from {old_name} to {new_name}."]
        if change is not None:
            parts.append(f"The closest is {winner}, from {amount(old, unit)} to {amount(new, unit)}.")
        return f"No {spec.dimension} had a {word}.", parts
    tied = winners(facts)
    if len(tied) > 1:
        return tied_change(facts, tied, change, word)
    share = None if not old else change / old * 100
    # For a rate, "rose 200%" would be read as the difference.
    headline = f"{winner} {verb(change)} {percentage(share)}." if share is not None and not facts.rate else f"{winner} {verb(change)} by {difference(change, unit)}."
    first = f"{winner} had the largest {name.lower()} {word}: {amount(old, unit)} in {old_name} to {amount(new, unit)} in {new_name}, {'down' if change < 0 else 'up'} {difference(change, unit)}"
    if facts.rate:
        relative = f"Relative to {old_name}, it {verb(share)} {percentage(share)}." if old > 0 else f"There is no relative change, because {old_name} was {'zero' if not old else 'negative'}."
        parts = [first + ".", relative]
    else:
        parts = [first + (f" ({percentage(share)})." if share is not None else f". There is no percentage, because {old_name} was zero.")]
    return headline, parts + split(facts, change, word)


def tied_change(facts, tied, change, word):
    """Several groups share the largest change. None of them is the only winner."""
    spec, unit = facts.spec, facts.unit
    old_name, new_name = month_label(spec.baseline), month_label(spec.current)
    first = f"{names(tied)} share the largest {facts.name.lower()} {word} from {old_name} to {new_name}: {difference(change, unit)} each."
    values = [f"{g} went from {amount(old, unit)} to {amount(new, unit)}." for g, (old, new, _) in facts.ranked[:min(len(tied), 5)]]
    parts = split(facts, change, word)
    if parts:
        parts.insert(0, f"The split is shown for {tied[0]}, the first of them by name.")
    return f"{title_names(facts)} {verb(change)} by {difference(change, unit)} each.", [first, *values, *parts]


def split(facts, change, word):
    spec, unit, parts = facts.spec, facts.unit, []
    for column in spec.contributors:
        part, _, _, moved, rate = facts.splits[column][0]
        parts.append(f"By {column}, {part} accounted for {difference(moved, unit)} of the {difference(change, unit)} {word} ({percentage(rate)}).")
        if rate > 100:
            parts.append(f"Other {column} values moved the other way.")
    if spec.contributors:
        parts.append("These shares show where the change happened, not why.")
    return parts


def label(facts, group):
    return month_name(*map(int, group.split("-"))) if facts.spec.dimension == MONTH else group


def span(facts):
    if not facts.spec.current:
        return "over all dates"
    text = month_label(facts.spec.current)
    return f"from {text}" if " to " in text else f"in {text}"


def additive(facts):
    """Shares and a total make sense for sums without negative groups."""
    return facts.spec.kind == "breakdown" and facts.spec.measure.op != "mean" and all(v >= 0 for _, v in facts.ranked) and any(v for _, v in facts.ranked)


def months(facts):
    """Answer for a monthly trend. Every month is in the table and in the chart."""
    spec, unit, name = facts.spec, facts.unit, facts.name
    first, last = ("lowest", "highest") if spec.direction == "lowest" else ("highest", "lowest")
    value, rest = facts.ranked[0][1], facts.ranked[-1][1]
    tied, others = winners(facts), [label(facts, g) for g, v in facts.ranked if v == rest]
    whole = sum((v for _, v in facts.ranked), Decimal(0))
    share = f", {percentage(value / whole * 100)} of the total" if additive(facts) else ""
    parts = [f"{names(tied)} had the {first} {name.lower()} {span(facts)}: {amount(value, unit)}{share}{each(tied)}."]
    if rest != value:
        parts.append(f"The {last} {'was' if len(others) == 1 else 'were'} {names(others)} with {amount(rest, unit)}{each(others)}.")
    if spec.measure.op != "mean" and len(facts.ranked) > 1:
        parts.append(f"All {len(facts.ranked)} months together make {amount(whole, unit)}.")
    if facts.gaps:
        gaps = ", ".join(label(facts, m) for m in facts.gaps)
        parts.append(f"The file has no usable rows for {gaps}. {'This month is' if len(facts.gaps) == 1 else 'These months are'} left open in the chart and not ranked.")
    return heading(facts, first), parts


def each(tied):
    return " each" if len(tied) > 1 else ""


def heading(facts, word):
    return f"{title_names(facts)} {'is' if len(leaders(facts)) == 1 else 'tie for'} {word}."


def table(facts):
    """The ranking as rows of text, or None if the question did not ask for one. It uses the values of the charts."""
    spec, unit = facts.spec, facts.unit
    if spec.dimension != MONTH and spec.show is None:
        return None
    group = "Month" if spec.dimension == MONTH else spec.dimension
    count = len(facts.ranked)
    part = f"all {count}" if facts.listed == count else size(facts, facts.listed)
    if spec.kind == "compare":
        def signed(change):
            return "no value" if change is None else ("-" if change < 0 else "") + difference(change, unit)
        old_name, new_name = month_label(spec.baseline), month_label(spec.current)
        columns = ["Rank", group, old_name, new_name, "Change"]
        rows = [[g, amount(old, unit), amount(new, unit), signed(change)] for g, (old, new, change) in facts.ranked[:facts.listed]]
        title = f"{facts.name} by {spec.dimension}, {old_name} and {new_name}"
    else:
        shares = additive(facts)
        whole = sum((v for _, v in facts.ranked), Decimal(0))
        columns = ["Rank", group, facts.name] + ["Share"] * shares
        rows = [[label(facts, g), amount(v, unit)] + ([percentage(v / whole * 100)] if shares else []) for g, v in facts.ranked[:facts.listed]]
        title = f"{facts.name} by {group.lower() if spec.dimension == MONTH else group}, {month_label(spec.current) if spec.current else 'all dates'}"
    places = ranks([result_of(facts, e) for e in facts.ranked[:facts.listed]])
    return {"title": f"{title}{scope(facts)}, ranked ({part})", "columns": columns, "rows": [[str(i), *r] for i, r in zip(places, rows)]}


def ranking(facts):
    if facts.spec.dimension == MONTH:
        return months(facts)
    spec, unit, name = facts.spec, facts.unit, facts.name
    when = span(facts)
    value, tied, count = facts.ranked[0][1], winners(facts), len(facts.ranked)
    whole = sum((v for _, v in facts.ranked), Decimal(0))
    # A share of a sum with negative parts would mislead, and a total of zero has no shares.
    share = f", {percentage(value / whole * 100)} of the total" if additive(facts) else ""
    parts = [f"{names(tied)} had the {spec.direction} {name.lower()} {when}: {amount(value, unit)}{share}{each(tied)}."]
    if count > len(tied):
        g, v = facts.ranked[len(tied)]
        after = [label(facts, x) for x, y in facts.ranked if y == v]
        parts.append(f"Next {'is' if len(after) == 1 else 'are'} {names(after)} with {amount(v, unit)}{each(after)}.")
    elif count > 1:
        parts.append(f"All {count} are equal.")
    if spec.show is not None and share and count > 1:
        parts.append(f"All {count} together make {amount(whole, unit)}.")
    if spec.measure.op != "mean" and not whole and not any(v for _, v in facts.ranked):
        parts.append("There are no shares, because the total is zero.")
    return heading(facts, spec.direction), parts


def file_name(chart):
    stem = re.sub(r"[^a-z0-9]+", "_", chart.x_label.lower()).strip("_") or "chart"
    return f"{stem[:40]}_{chart.id}.png"


def display(chart):
    """The chart as the user sees it. The unit marks a converted chart, so it is never converted twice."""
    if chart.unit != FRACTION:
        return chart
    unit = "percentage points" if chart.id == "breakdown" else "%"
    series = [s.model_copy(update={"values": [None if v is None else float(Decimal(str(v)) * 100) for v in s.values]}) for s in chart.series]
    return chart.model_copy(update={"unit": unit, "y_label": chart.y_label.replace(f"({FRACTION})", f"({unit})"), "series": series})


def texts(axes, chart, sign):
    axes.set_title(chart.title, parse_math=False, fontsize=11, wrap=True)
    axes.set_xlabel(chart.x_label, parse_math=False)
    axes.set_ylabel(chart.y_label, parse_math=False)
    axes.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.10g}{sign}"))
    axes.axhline(0, color="#444", linewidth=0.8)


def line(chart):
    """A time series in calendar order. A month without rows interrupts the line."""
    fig = Figure(figsize=(9, 5.2), dpi=150, facecolor="white", layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.add_subplot()
    sign = "%" if chart.unit == "%" else ""
    values = [float("nan") if v is None else v for v in chart.series[0].values]
    axes.plot(range(len(values)), values, color=COLORS[-1], marker="o", markersize=5 if len(values) <= 24 else 3, linewidth=2)
    known = [i for i, v in enumerate(chart.series[0].values) if v is not None]
    high, low = max(known, key=lambda i: values[i]), min(known, key=lambda i: values[i])
    for i, above in ((high, True), (low, False)) if values[high] != values[low] else ((high, True),):
        # Labels at the edges grow inwards.
        side = "left" if i < len(values) * 0.1 else "right" if i >= len(values) * 0.9 and len(values) > 1 else "center"
        axes.annotate(plain(chart.series[0].values[i]) + sign, (i, values[i]), xytext=(0, 9 if above else -9), textcoords="offset points",
                      ha=side, va="bottom" if above else "top", fontsize=9)
    step = -(-len(values) // 15)
    names = [f"{calendar.month_abbr[int(c[5:])]} {c[:4]}" for c in chart.categories]
    axes.set_xticks(range(0, len(values), step), names[::step], rotation=30 if len(values) > 6 else 0, ha="right" if len(values) > 6 else "center")
    axes.set_xlim(-0.5, len(values) - 0.5)
    texts(axes, chart, sign)
    axes.margins(y=0.14)
    if values[low] >= 0:
        axes.set_ylim(bottom=0)
    axes.grid(axis="y", color="#ddd", linewidth=0.6)
    axes.set_axisbelow(True)
    axes.spines[["top", "right"]].set_visible(False)
    return fig


def figure(chart):
    """Draw exactly the values of a verified chart specification."""
    chart = display(chart)
    if chart.type == "line":
        return line(chart)
    sign = "%" if chart.unit == "%" else ""
    fig = Figure(figsize=(9, 5.2), dpi=150, facecolor="white", layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.add_subplot()
    count = len(chart.series)
    width = 0.8 / count
    places = range(len(chart.categories))
    for i, series in enumerate(chart.series):
        values = [v if v is not None else 0 for v in series.values]
        color = COLORS[-1] if count == 1 else COLORS[i % 2]
        bars = axes.bar([p + (i - (count - 1) / 2) * width for p in places], values, width * 0.94, label=series.name, color=color)
        axes.bar_label(bars, [("no value" if v is None else plain(v) + sign) for v in series.values], fontsize=8, padding=2)
    long = max((len(c) for c in chart.categories), default=0)
    axes.set_xticks(list(places), [c if len(c) <= 28 else c[:27] + "…" for c in chart.categories], rotation=30 if long > 10 and len(chart.categories) > 4 else 0,
                    ha="right" if long > 10 and len(chart.categories) > 4 else "center", parse_math=False)
    texts(axes, chart, sign)
    axes.margins(y=0.14)
    low, high = axes.get_ylim()
    if low < 0 >= high:  # room for the label of a bar without height, below the title
        axes.set_ylim(low, -low * 0.08)
    axes.spines[["top", "right"]].set_visible(False)
    if count > 1:
        axes.legend(frameon=False)
    return fig


def png(chart):
    target = io.BytesIO()
    figure(chart).savefig(target, format="png", metadata={"Title": chart.title, "Software": None})
    return target.getvalue()
