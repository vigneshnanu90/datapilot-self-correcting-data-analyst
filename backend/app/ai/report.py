"""Answer text and final charts, made only from independently calculated values."""
import io
import re
from decimal import ROUND_HALF_UP, Decimal

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

from app.ai.contracts import MONTH
from app.ai.verification import Facts, month_label

COLORS = ("#c9a27e", "#d95b14")


def amount(value, unit):
    if value is None:
        return "no value"
    number = Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    text = f"{abs(number):,.2f}".removesuffix(".00")
    sign = "-" if number < 0 else ""
    if unit in ("rows", "file units"):
        return f"{sign}{text}" + (" rows" if unit == "rows" else "")
    return f"{sign}{unit}{text}"


def percentage(value):
    return f"{abs(Decimal(value)).quantize(Decimal('0.01'), ROUND_HALF_UP)}%"


def verb(change):
    return "fell" if change < 0 else "rose"


def compose(facts: Facts):
    """Return headline, answer and suggested question."""
    spec = facts.spec
    text = comparison(facts) if spec.kind == "compare" else ranking(facts)
    headline, parts, question = text
    if facts.unit == "file units":
        parts.append("Amounts use the units of the file.")
    if facts.left_out:
        parts.append(f"{facts.left_out:,} row{'s' if facts.left_out != 1 else ''} without a needed value {'were' if facts.left_out != 1 else 'was'} left out.")
    if spec.filters:
        parts.append("Only rows with " + " and ".join(f"{f.column} {f.value}" for f in spec.filters) + " are included.")
    return headline, " ".join([*parts, f"Suggested next question: {question}"]), question


def comparison(facts):
    spec, unit, name = facts.spec, facts.unit, facts.name
    old_name, new_name = month_label(spec.baseline), month_label(spec.current)
    winner, (old, new, change) = facts.ranked[0]
    word = "decline" if spec.direction == "decrease" else "increase"
    follow = next((c for c in reversed(spec.contributors)), None)
    question = (f"Which {follow} in {winner} had the biggest {name.lower()} {'drop' if word == 'decline' else 'increase'} in {new_name} vs {old_name}?"
                if follow else f"Which {spec.dimension} had the highest {name.lower()} in {new_name}?")
    if change is None or change == 0 or (change > 0) == (spec.direction == "decrease"):
        parts = [f"No {spec.dimension} had a {word} in {name.lower()} from {old_name} to {new_name}."]
        if change is not None:
            parts.append(f"The closest is {winner}, from {amount(old, unit)} to {amount(new, unit)}.")
        return f"No {spec.dimension} had a {word}.", parts, question
    share = None if not old else change / old * 100
    headline = f"{winner} {verb(change)} {percentage(share)}." if share is not None else f"{winner} {verb(change)} by {amount(abs(change), unit)}."
    ties = [g for g, v in facts.ranked[1:] if v[2] == change]
    first = f"{winner} had the largest {name.lower()} {word}: {amount(old, unit)} in {old_name} to {amount(new, unit)} in {new_name}, {'down' if change < 0 else 'up'} {amount(abs(change), unit)}"
    parts = [first + (f" ({percentage(share)})." if share is not None else f". There is no percentage, because {old_name} was zero.")]
    if ties:
        parts.append(f"{', '.join(ties)} had the same change.")
    for column in spec.contributors:
        part, _, _, moved, rate = facts.splits[column][0]
        parts.append(f"By {column}, {part} accounted for {amount(abs(moved), unit)} of the {amount(abs(change), unit)} {word} ({percentage(rate)}).")
        if rate > 100:
            parts.append(f"Other {column} values moved the other way.")
    if spec.contributors:
        parts.append("These shares show where the change happened, not why.")
    return headline, parts, question


def ranking(facts):
    spec, unit, name = facts.spec, facts.unit, facts.name
    when = f"in {month_label(spec.current)}" if spec.current else "over all dates"
    winner, value = facts.ranked[0]
    group = "month" if spec.dimension == MONTH else spec.dimension
    share = next((v for k, v in facts.expected.items() if k[0] == "share" and k[1] == ((spec.dimension, winner),)), None)
    first = f"{winner} had the {spec.direction} {name.lower()} {when}: {amount(value, unit)}"
    # A share of a sum with negative parts would mislead.
    whole = share is not None and all(v >= 0 for _, v in facts.ranked)
    parts = [first + (f", {percentage(share)} of the total." if whole else ".")]
    ties = [g for g, v in facts.ranked[1:] if v == value]
    if ties:
        parts.append(f"{', '.join(ties)} had the same value.")
    if len(facts.ranked) > 1:
        g, v = facts.ranked[1]
        parts.append(f"Next is {g} with {amount(v, unit)}.")
    return f"{winner} is {spec.direction}.", parts, f"How did {name.lower()} by {group} change between the last two months?" if group != "month" else "Which category had the highest revenue?"


def file_name(chart):
    stem = re.sub(r"[^a-z0-9]+", "_", chart.x_label.lower()).strip("_") or "chart"
    return f"{stem[:40]}_{chart.id}.png"


def figure(chart):
    """Draw exactly the values of a verified chart specification."""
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
        axes.bar_label(bars, [("no value" if v is None else f"{v:,.2f}".removesuffix(".00")) for v in series.values], fontsize=8, padding=2)
    long = max((len(c) for c in chart.categories), default=0)
    axes.set_xticks(list(places), [c if len(c) <= 28 else c[:27] + "…" for c in chart.categories], rotation=30 if long > 10 and len(chart.categories) > 4 else 0,
                    ha="right" if long > 10 and len(chart.categories) > 4 else "center", parse_math=False)
    axes.set_title(chart.title, parse_math=False, fontsize=11, wrap=True)
    axes.set_xlabel(chart.x_label, parse_math=False)
    axes.set_ylabel(chart.y_label, parse_math=False)
    axes.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.10g}"))
    axes.axhline(0, color="#444", linewidth=0.8)
    axes.margins(y=0.14)
    axes.spines[["top", "right"]].set_visible(False)
    if count > 1:
        axes.legend(frameon=False)
    return fig


def png(chart):
    target = io.BytesIO()
    figure(chart).savefig(target, format="png", metadata={"Title": chart.title, "Software": None})
    return target.getvalue()
