"""Read and describe an uploaded CSV. Problems are explained and never guessed away."""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

from app.services import privacy

MAX_BYTES, MAX_ROWS, MAX_COLUMNS = 10 * 1024 * 1024, 200_000, 60
NULLS = {"", "na", "n/a", "null", "none", "nan", "-"}
FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y",
           "%d %B %Y", "%b %d, %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d")
PAIRS = {"%d/%m/%Y": "%m/%d/%Y", "%d-%m-%Y": "%m-%d-%Y"}
SYMBOL = r"(?:₹|\$|€|£|Rs\.?|INR|USD|EUR|GBP)"
NUMBER = re.compile(rf"^(-?)\s*({SYMBOL})?\s*(-?)((?:\d{{1,3}}(?:,\d{{2,3}})*,\d{{3}}|\d+)(?:\.\d+)?|\.\d+)\s*(%)?$", re.I)

# How a number column holds a rate. RATES are certain, and records() turns all of them into fractions.
RATES = ("fraction", "sign", "points")
POINTS_HEADER = re.compile(r"(?i)%|pct|percent(?!ile)")
RATE_HEADER = re.compile(r"(?i)\b(rate|ratio|margin|share)\b")


class InvalidCsv(ValueError):
    """The message is shown to the user and holds no cell values."""


def decode(data):
    if not data:
        raise InvalidCsv("The file is empty.")
    if len(data) > MAX_BYTES:
        raise InvalidCsv("The file is larger than 10 MB.")
    if b"\0" in data:
        raise InvalidCsv("This is not a text CSV file. Export the sheet as CSV UTF-8.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidCsv("The file is not UTF-8. Export the sheet as CSV UTF-8.") from None


def table(text):
    first = next((x for x in text.splitlines() if x.strip()), "")
    delimiter = max(",;\t|", key=lambda d: len(next(csv.reader([first], delimiter=d), [])))
    rows, lines = [], []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        for row in reader:
            if any(c.strip() for c in row):
                rows.append([c.strip() for c in row])
                lines.append(reader.line_num)
                if len(rows) > MAX_ROWS + 1:
                    raise InvalidCsv("The file has more than 200,000 rows.")
    except csv.Error:
        raise InvalidCsv(f"The CSV structure is broken near line {reader.line_num}. Check the quotes.") from None
    if len(rows) < 2:
        raise InvalidCsv("The file needs a header row and at least one data row.")
    header = rows[0]
    if len(header) < 2:
        raise InvalidCsv("Only one column was found. Separate columns with commas.")
    if len(header) > MAX_COLUMNS:
        raise InvalidCsv("The file has more than 60 columns.")
    if any(not h or len(h) > 60 or not h.isprintable() for h in header):
        raise InvalidCsv("Every column needs a header of 1 to 60 characters.")
    if len({h.casefold() for h in header}) != len(header):
        raise InvalidCsv("Two columns have the same header.")
    for row, line in zip(rows[1:], lines[1:]):
        if len(row) != len(header):
            raise InvalidCsv(f"Line {line} has {len(row)} fields, but the header has {len(header)}.")
    return header, rows[1:], lines[1:], delimiter


def number(value):
    match = NUMBER.match(value)
    if not match or match[1] and match[3]:
        return None
    amount = Decimal(match[4].replace(",", ""))
    amount = -amount if match[1] or match[3] else amount
    return amount / 100 if match[5] else amount


def discount_header(name):
    return bool(re.search(r"(?i)discount|rebate", name) and not re.search(r"(?i)amount|value|price", name))


def rate_scale(name, values, currency=None):
    """fraction: 0.10 is 10%. sign: written as 10%. points: 10 is 10%. unclear: could be either. None: not a rate."""
    if currency:
        return None
    if any(v.endswith("%") for v in values):
        return "sign"
    if POINTS_HEADER.search(name):
        # 0.5 below such a header can be half a percent or 50%. Only a value above 1 settles it.
        largest = max(abs(number(v)) for v in values)
        return "points" if largest > 1 or not largest else "unclear"
    if discount_header(name):
        return "fraction"  # describe_column accepts nothing else
    return "unclear" if RATE_HEADER.search(privacy.plain(name)) else None


def day(value, pattern):
    try:
        return datetime.strptime(value, pattern).date()
    except ValueError:
        return None


def date_format(values):
    """A format has to fit every value. Day and month may not be interchangeable."""
    fits = [f for f in FORMATS if all(day(v, f) for v in values[:50])]
    fits = [f for f in fits if all(day(v, f) for v in values)]
    for a, b in PAIRS.items():
        if a in fits and b in fits:
            return "ambiguous"
    return fits[0] if fits else None


def mostly(count, total):
    return total >= 5 and count / total >= 0.8


def label(name):
    return "One column" if privacy.person_header(name) else f"Column {name}"


def describe_column(name, cells, lines):
    filled = [(c, n) for c, n in zip(cells, lines) if c.casefold() not in NULLS]
    values = [c for c, _ in filled]
    info = {"name": name, "type": "text", "nulls": len(cells) - len(values), "distinct": len(set(values)),
            "format": None, "currency": None, "sensitive": privacy.person_header(name), "groupable": False}
    if not values:
        return info | {"type": "empty"}
    pattern = date_format(values)
    # Eight digits can be a date or a plain number. A date header decides.
    if pattern == "%Y%m%d" and not re.search(r"(?i)date|day", name):
        pattern = None
    if pattern == "ambiguous":
        raise InvalidCsv(f"{label(name)} could be day/month or month/day. Use dates like 2026-09-30.")
    if pattern:
        return info | {"type": "date", "format": pattern}
    numbers = [number(v) for v in values]
    good = sum(n is not None for n in numbers)
    if good == len(values):
        symbols = {m[2] for v in values if (m := NUMBER.match(v)) and m[2]}
        symbols = {"₹" if s.lower().startswith(("rs", "inr")) else s for s in symbols}
        if len(symbols) > 1:
            raise InvalidCsv(f"{label(name)} mixes currencies.")
        percent = {bool(NUMBER.match(v)[5]) for v in values}
        if len(percent) > 1 and any(n for n, v in zip(numbers, values) if not v.endswith("%")):
            raise InvalidCsv(f"{label(name)} mixes percentages and plain numbers.")
        currency = next(iter(symbols), None)
        scale = rate_scale(name, values, currency)
        if discount_header(name):
            if any(not 0 <= n <= (100 if scale == "points" else 1) for n in numbers):
                raise InvalidCsv(f"{label(name)} needs fractions from 0 to 1, or a percent sign. For example 0.10 or 10%.")
        info["sensitive"] |= all(abs(n) >= 10 ** 9 and n == int(n) for n in numbers)
        return info | {"type": "number", "currency": currency, "scale": scale}
    for kind, hits in (("number", [n is not None for n in numbers]),
                       ("date", [any(day(v, f) for f in FORMATS[:-1]) for v in values])):
        if kind == "date" and all(hits):
            raise InvalidCsv(f"{label(name)} mixes date formats. Use dates like 2026-09-30.")
        if mostly(sum(hits), len(values)):
            line = next(n for ok, (_, n) in zip(hits, filled) if not ok)
            raise InvalidCsv(f"{label(name)} has a value in line {line} that is not a valid {kind}.")
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    if any(privacy.person_value(v) or len(v) > 80 or not v.isprintable() for v in counts):
        info["sensitive"] = True
    elif not privacy.business_header(name):
        info["sensitive"] |= min(counts.values()) < privacy.SMALLEST_GROUP
    info["groupable"] = not info["sensitive"]
    return info


def describe(data):
    header, rows, lines, delimiter = table(decode(data))
    columns = [describe_column(h, [r[i] for r in rows], lines) for i, h in enumerate(header)]
    if delimiter == ";" and any(c["type"] == "number" and any("," in r[i] for r in rows) for i, c in enumerate(columns)):
        raise InvalidCsv("Commas inside numbers are unclear in this file. Use a point for decimals and no thousands sign.")
    for i, c in enumerate(columns):
        if c["type"] == "date":
            days = [day(r[i], c["format"]) for r in rows if r[i].casefold() not in NULLS]
            c["first"], c["last"] = min(days).isoformat(), max(days).isoformat()
    if not any(c["type"] == "number" and not c["sensitive"] for c in columns):
        raise InvalidCsv("No usable number column was found. Add a column such as units or revenue.")
    return {"rows": len(rows), "delimiter": delimiter, "columns": columns}


def with_scales(data, profile):
    """Add the scale to a profile that was stored before scales existed."""
    if all("scale" in c for c in profile["columns"] if c["type"] == "number"):
        return profile
    header, rows, _, _ = table(decode(data))

    def scaled(c):
        if c["type"] != "number" or "scale" in c:
            return c
        i = header.index(c["name"])
        return c | {"scale": rate_scale(c["name"], [r[i] for r in rows if r[i].casefold() not in NULLS], c["currency"])}
    return profile | {"columns": [scaled(c) for c in profile["columns"]]}


def records(data, profile):
    """Typed rows for the independent calculation. Missing cells are None, and every known rate is a fraction."""
    header, rows, _, _ = table(decode(data))
    kinds = {c["name"]: c for c in profile["columns"]}

    def cell(name, value):
        info = kinds[name]
        if info["type"] in ("date", "number", "empty") and value.casefold() in NULLS or not value:
            return None
        if info["type"] == "date":
            return day(value, info["format"])
        if info["type"] == "number":
            return number(value) / 100 if info.get("scale") == "points" else number(value)
        return value
    return [{h: cell(h, v) for h, v in zip(header, row)} for row in rows]


def visible(profile):
    return {c["name"]: c for c in profile["columns"] if not c["sensitive"] and c["type"] != "empty"}


def months(first: date, last: date):
    return (last.year - first.year) * 12 + last.month - first.month + 1
