"""A script like the one the Coder writes. PLAN is filled in by the tests."""
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

PLAN = {}
TEXTS = []
source = sys.argv[1] if len(sys.argv) > 1 else "data.csv"
target = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
measure, dimension = PLAN["measure"], PLAN["dimension"]
frame = pd.read_csv(source, sep=PLAN["delimiter"], dtype=str, keep_default_na=False, encoding="utf-8-sig")
frame.columns = [c.strip() for c in frame.columns]
frame = frame.apply(lambda c: c.str.strip())
MISSING = {"", "na", "n/a", "null", "none", "nan", "-"}


def numbers(name):
    text = frame[name].where(~frame[name].str.lower().isin(MISSING))
    percent = text.str.endswith("%", na=False)
    clean = text.str.replace(r"[^0-9.\-]", "", regex=True)
    values = pd.to_numeric(clean)
    return values.where(~percent & (name not in PLAN["points"]), values / 100)


for item in PLAN["filters"]:
    frame = frame[frame[item["column"]].str.casefold() == item["value"].casefold()]
matched = pd.Series(True, index=frame.index)
for item in PLAN["conditions"] or []:
    cells, limit = numbers(item["column"]), item["value"]
    known = cells.notna()
    meets = {"=": cells == limit, "!=": cells != limit, "<": cells < limit, "<=": cells <= limit, ">": cells > limit, ">=": cells >= limit}[item["op"]]
    frame, matched = frame[known], (matched & meets)[known]
used = [n for n in (measure["value"], measure["units"], measure["unit_price"], measure["discount"]) if n]
if measure["op"] == "revenue":
    amount = numbers(measure["units"]) * numbers(measure["unit_price"])
    if measure["discount"]:
        amount = amount * (1 - numbers(measure["discount"]))
elif measure["op"] == "count":
    amount = pd.Series(1.0, index=frame.index)
else:
    amount = numbers(measure["value"])
    if measure["op"] == "sum_abs":
        amount = amount.abs()
if measure["op"] == "mean":
    frame, amount = frame[matched].copy(), amount[matched]
else:
    amount = amount.where(matched, 0)
frame = frame.assign(_amount=amount)
if PLAN["date_column"]:
    text = frame[PLAN["date_column"]]
    frame["_date"] = pd.to_datetime(text.where(~text.str.lower().isin(MISSING)), format=PLAN["date_format"])
    if PLAN["current"] or dimension == "@month":
        frame = frame[frame["_date"].notna()]
if dimension == "@month":
    frame["@month"] = frame["_date"].dt.strftime("%Y-%m")
groups = [dimension, *PLAN["contributors"]]
frame = frame[frame["_amount"].notna() & (frame[groups] != "").all(axis=1)]
claims, tables = [], {}


def period(part):
    return f"{part['start']}..{part['end']}"


def claim(metric, group, when, unit, value, denominator=None):
    value = None if value is None or pd.isna(value) else float(value)
    claims.append({"metric": metric, "group": [{"column": c, "value": v} for c, v in group], "period": when, "unit": unit,
                   "denominator": denominator, "value": value})


def between(part):
    days = frame["_date"].dt.normalize()
    return frame[(days >= pd.Timestamp(part["start"])) & (days <= pd.Timestamp(part["end"]))]


PLACES = 12 if PLAN["rate"] else 6  # floats differ in the last digits, equal totals still share a rank
how = "mean" if measure["op"] == "mean" else "sum"
if PLAN["baseline"]:
    before, after = period(PLAN["baseline"]), period(PLAN["current"])
    both = f"{before}>{after}"
    old, new = between(PLAN["baseline"]), between(PLAN["current"])

    def compare(a, b, column):
        table = pd.concat([a.groupby(column)["_amount"].agg(how).rename("old"), b.groupby(column)["_amount"].agg(how).rename("new")], axis=1)
        table = table if how == "mean" else table.fillna(0)
        table["change"] = (table["new"] - table["old"]).round(9)
        return table.rename_axis("name").reset_index()

    table = compare(old, new, dimension)
    table["key"] = table["change"].round(PLACES) * (1 if PLAN["direction"] == "decrease" else -1)
    table = table.sort_values(["key", "name"], na_position="last").reset_index(drop=True)
    table["rank"] = table["key"].rank(method="min", na_option="bottom")
    for i, r in table.iterrows():
        g = [(dimension, r["name"])]
        claim("baseline", g, before, "value", r["old"])
        claim("current", g, after, "value", r["new"])
        claim("change", g, both, "value", r["change"])
        claim("pct_change", g, both, "percent", r["change"] / r["old"] * 100 if r["old"] else None, "baseline")
        claim("rank", g, both, "rank", r["rank"])
    winner = table.iloc[0]
    tables["trend"] = (table["name"], [table["old"], table["new"]])
    for n, column in enumerate(PLAN["contributors"]):
        part = compare(old[old[dimension] == winner["name"]], new[new[dimension] == winner["name"]], column)
        part["share"] = part["change"] / winner["change"] * 100 if winner["change"] else None
        part["key"] = -part["share"].fillna(0).astype(float).round(9)
        part = part.sort_values(["key", "name"])
        for _, r in part.iterrows():
            g = [(dimension, winner["name"]), (column, r["name"])]
            claim("baseline", g, before, "value", r["old"])
            claim("current", g, after, "value", r["new"])
            claim("change", g, both, "value", r["change"])
            claim("contribution", g, both, "percent", r["share"], "group_change")
        if n == 0:
            tables["breakdown"] = (part["name"], [part["change"]])
else:
    when = period(PLAN["current"]) if PLAN["current"] else "all"
    part = between(PLAN["current"]) if PLAN["current"] else frame
    table = part.groupby(dimension)["_amount"].agg(how).rename("total").rename_axis("name").reset_index()
    table["key"] = table["total"].round(PLACES) * (-1 if PLAN["direction"] == "highest" else 1)
    table = table.sort_values(["key", "name"]).reset_index(drop=True)
    table["rank"] = table["key"].rank(method="min")
    whole = table["total"].sum()
    for i, r in table.iterrows():
        g = [(dimension, r["name"])]
        claim("total", g, when, "value", r["total"])
        claim("rank", g, when, "rank", r["rank"])
        if how == "sum":
            claim("share", g, when, "percent", r["total"] / whole * 100 if whole else None, "total")
    tables["ranking"] = tables["trend"] = (table["name"], [table["total"]])

charts = []
for text in TEXTS:
    names, values = tables[text["id"]]
    line = text["type"] == "line"
    if line:  # calendar order, and a month without rows stays empty
        values = [pd.Series(list(v), index=list(names), dtype=float).reindex(text["categories"]) for v in values]
    names = text["categories"] if line else list(names[:text["count"]])
    series = [{"name": n, "values": [None if pd.isna(x) else float(x) for x in v[:len(names)]]} for n, v in zip(text["series"], values)]
    charts.append({k: v for k, v in text.items() if k != "count"} | {"categories": names, "series": series})
    frame_ = pd.DataFrame({s["name"]: s["values"] for s in series}, index=names, dtype=float)
    axes = frame_.plot(kind=text["type"], title=text["title"], rot=20, **({"marker": "o"} if line else {}))
    axes.set_xlabel(text["x_label"])
    axes.set_ylabel(text["y_label"])
    plt.tight_layout()
    plt.savefig(target / f"{text['id']}.png")
    plt.close()
(target / "result.json").write_text(json.dumps({"schema": 1, "claims": claims, "charts": charts}), encoding="utf-8")
