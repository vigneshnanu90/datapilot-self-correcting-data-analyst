"""Creates the small demonstration file. August electronics 7,500, September 5,050, South loses 2,250."""
import csv
from pathlib import Path

ROWS = [
    # date, region, category, product, units, unit price, discount, customer
    ("2026-08-03", "South", "Electronics", "Earbuds X2", 20, 100, 0), ("2026-08-12", "South", "Electronics", "Smartwatch Lite", 15, 200, 0),
    ("2026-08-20", "North", "Electronics", "Earbuds X2", 15, 100, 0), ("2026-08-28", "West", "Electronics", "Smartwatch Lite", 5, 200, 0),
    ("2026-09-02", "South", "Electronics", "Earbuds X2", 10, 100, 0.05), ("2026-09-15", "South", "Electronics", "Smartwatch Lite", 9, 200, 0),
    ("2026-09-18", "North", "Electronics", "Earbuds X2", 13, 100, 0), ("2026-09-25", "West", "Electronics", "Smartwatch Lite", 5, 200, 0),
    ("2026-08-05", "South", "Home", "Lamp", 40, 50, 0), ("2026-08-25", "North", "Home", "Kettle", 20, 60, 0.1),
    ("2026-09-05", "South", "Home", "Lamp", 38, 50, 0), ("2026-09-25", "North", "Home", "Kettle", 22, 60, 0.1),
    ("2026-08-09", "West", "Fashion", "Scarf", 60, 20, 0), ("2026-09-09", "West", "Fashion", "Scarf", 75, 20, 0),
    ("2026-07-10", "South", "Electronics", "Earbuds X2", 30, 100, 0), ("2026-07-11", "North", "Home", "Lamp", 30, 50, 0),
    ("2026-07-14", "West", "Fashion", "Scarf", 50, 20, 0),
]
HEADER = ("order_date", "region", "category", "product", "units", "unit_price", "discount", "customer_name")

if __name__ == "__main__":
    with (Path(__file__).parent / "sales_example.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows([*r, f"Test Person {i:02}"] for i, r in enumerate(ROWS, 1))
