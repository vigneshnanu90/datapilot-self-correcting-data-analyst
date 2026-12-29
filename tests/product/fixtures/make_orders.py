"""Creates shop_orders.csv, invented data of a garden and home shop, and its answers.

The answers are added up here with whole cents and plain loops. Nothing is imported from the application.
"""
import json
from fractions import Fraction
from pathlib import Path

# day, territory, department, brand, quantity, price in cents, rebate in percent
ROWS = [
    ("28-Mar-2026", "Coast", "Garden", "Alder", 90, 2500, 0), ("31-Mar-2026", "Valley", "Kitchen", "Birch", 40, 3500, 0),
    ("01-Apr-2026", "Coast", "Garden", "Alder", 40, 2500, 0), ("07-Apr-2026", "Coast", "Garden", "Birch", 30, 2000, 10),
    ("12-Apr-2026", "Valley", "Garden", "Alder", 10, 2500, 0), ("15-Apr-2026", "Highlands", "Garden", "Cedar", 8, 3000, 0),
    ("18-Apr-2026", "Coast", "Kitchen", "Cedar", 25, 1200, 0), ("21-Apr-2026", "Valley", "Kitchen", "Birch", 20, 3500, 0),
    ("24-Apr-2026", "Highlands", "Office", "Alder", 6, 15000, 0), ("30-Apr-2026", "Highlands", "Winter", "Cedar", 5, 8000, 25),
    ("01-May-2026", "Coast", "Garden", "Alder", 20, 2500, 5), ("05-May-2026", "Coast", "Garden", "Birch", 12, 2000, 10),
    ("09-May-2026", "Coast", "Garden", "Birch", -2, 2000, 0),  # returned goods
    ("11-May-2026", "Valley", "Garden", "Alder", 16, 2500, 0), ("14-May-2026", "Highlands", "Garden", "Cedar", 8, 3000, 0),
    ("16-May-2026", "Coast", "Kitchen", "Cedar", 26, 1200, 0), ("19-May-2026", "Valley", "Kitchen", "Birch", 15, 3500, 0),
    ("20-May-2026", "Valley", "Garden", "Alder", None, 2500, 0),  # quantity missing
    ("22-May-2026", "Highlands", "Office", "Alder", 7, 15000, 10), ("26-May-2026", "Coast", "Toys", "Birch", 30, 950, 0),
    ("31-May-2026", "Valley", "Toys", "Alder", 10, 1400, 0),
    (None, "Coast", "Kitchen", "Cedar", 11, 1200, 0),  # day missing
    ("02-Jun-2026", "Highlands", "Winter", "Cedar", 60, 8000, 0), ("03-Jun-2026", "Coast", "Garden", "Alder", 3, 2500, 0),
]


def revenue(month, **where):
    total = Fraction(0)
    for day, territory, department, _, quantity, cents, rebate in ROWS:
        if day and quantity is not None and day[3:6] == month and where.items() <= {"territory": territory, "department": department}.items():
            total += Fraction(quantity * cents * (100 - rebate), 10_000)
    return total


def answers():
    departments = sorted({r[2] for r in ROWS})
    territories = sorted({r[1] for r in ROWS})
    change = {d: revenue("May", department=d) - revenue("Apr", department=d) for d in departments}
    worst, best = min(change, key=change.get), max(change, key=change.get)
    parts = {t: revenue("May", department=worst, territory=t) - revenue("Apr", department=worst, territory=t) for t in territories}
    driver = min(parts, key=parts.get)
    may = {t: revenue("May", territory=t) for t in territories}
    top = max(may, key=may.get)
    return {
        "drop": {"department": worst, "april": float(revenue("Apr", department=worst)), "may": float(revenue("May", department=worst)), "change": float(change[worst]),
                 "percent": round(float(change[worst] / revenue("Apr", department=worst) * 100), 6),
                 "territory": driver, "territory_change": float(parts[driver]), "territory_percent": round(float(parts[driver] / change[worst] * 100), 6)},
        "increase": {"department": best, "april": float(revenue("Apr", department=best)), "may": float(revenue("May", department=best))},
        "top_territory_may": {"territory": top, "revenue": float(may[top]), "share": round(float(may[top] / sum(may.values()) * 100), 6)},
    }


if __name__ == "__main__":
    folder = Path(__file__).parent
    lines = ["Sold On;Territory;Department;Brand;Qty;Price Each;Rebate;Client Email"]
    for i, (day, territory, department, brand, quantity, cents, rebate) in enumerate(ROWS, 1):
        lines.append(f"{day or ''};{territory};{department};{brand};{'n/a' if quantity is None else quantity};€{cents / 100:.2f};{rebate}%;shopper{i:02}@example.com")
    # Excel writes this mark at the start of a file.
    (folder / "shop_orders.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig", newline="\n")
    (folder / "shop_orders_expected.json").write_text(json.dumps(answers(), indent=2) + "\n", encoding="utf-8", newline="\n")
