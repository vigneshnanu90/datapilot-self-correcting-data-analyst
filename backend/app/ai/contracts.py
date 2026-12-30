"""Typed agent outputs and the result format of generated scripts."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ROLES = ("planner", "coder", "executor", "reviewer")
MESSAGE_LIMIT = 12
MONTH = "@month"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Measure(Strict):
    op: Literal["revenue", "sum", "sum_abs", "mean", "count"]
    value: str | None = Field(description="Number column for sum, sum_abs or mean")
    units: str | None = Field(description="Quantity column for revenue")
    unit_price: str | None = Field(description="Price column for revenue")
    discount: str | None = Field(description="Discount fraction column for revenue, if there is one")


class Period(Strict):
    start: date = Field(description="First day, inclusive")
    end: date = Field(description="Last day, inclusive")

    def __str__(self):
        return f"{self.start}..{self.end}"


class Filter(Strict):
    column: str
    value: str


class Condition(Strict):
    """Keeps rows whose number compares as stated. There are no free expressions."""
    column: str = Field(description="Number column")
    op: Literal["=", "!=", "<", "<=", ">", ">="]
    value: float = Field(strict=True, description="Number to compare with. Rates are fractions, so 10% is 0.1")


class AnalysisSpec(Strict):
    kind: Literal["compare", "breakdown"]
    measure: Measure
    dimension: str = Field(description="Column to rank, or @month")
    contributors: list[str] = Field(description="Up to two columns that split the change of the first ranked group")
    filters: list[Filter]
    date_column: str | None
    baseline: Period | None = Field(description="Earlier period of a comparison")
    current: Period | None = Field(description="Later period of a comparison, or the only period of a breakdown")
    direction: Literal["decrease", "increase", "highest", "lowest"]
    # Plans stored before these fields existed have no value for them.
    show: int | None = Field(None, description="The number in a request such as top 5, 0 for all groups or a complete ranking, otherwise null")
    conditions: list[Condition] | None = Field(None, description="Comparisons of number columns that every used row has to meet, otherwise null")


class PlannerOutput(Strict):
    supported: bool
    explanation: str
    steps: list[str]
    spec: AnalysisSpec | None


class CoderOutput(Strict):
    source: str = Field(description="Complete analysis.py")
    note: str = Field(description="One sentence about what was written or changed, without numbers")
    revised_spec: AnalysisSpec | None = Field(description="Only when the plan itself has to change")


class ReviewerOutput(Strict):
    decision: Literal["approved", "rejected"]
    feedback: str


class Group(Strict):
    column: str
    value: str


class Claim(Strict):
    metric: Literal["baseline", "current", "change", "pct_change", "contribution", "total", "share", "rank"]
    group: list[Group] = Field(max_length=2)
    period: str = Field(max_length=60)
    unit: Literal["value", "percent", "rank"]
    denominator: Literal["baseline", "group_change", "total"] | None
    value: float | None


class Series(Strict):
    name: str = Field(max_length=200)
    values: list[float | None] = Field(max_length=60)


class Chart(Strict):
    id: str = Field(max_length=40)
    type: Literal["bar", "line"] = "bar"
    title: str = Field(max_length=300)
    x_label: str = Field(max_length=200)
    y_label: str = Field(max_length=200)
    unit: str = Field(max_length=60)
    categories: list[str] = Field(max_length=60)
    series: list[Series] = Field(max_length=4)


class ScriptResult(Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    version: Literal[1] = Field(alias="schema")
    claims: list[Claim] = Field(max_length=2000)
    charts: list[Chart] = Field(max_length=4)
