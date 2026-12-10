from collections import defaultdict
from decimal import Decimal
from .categories import main_category


def totals(entries):
    income = sum((entry.amount for entry in entries if entry.type == "income"), Decimal("0.00"))
    expenses = sum((entry.amount for entry in entries if entry.type == "expense"), Decimal("0.00"))
    return income, expenses


def category_totals(entries, kind):
    values = defaultdict(lambda: Decimal("0.00"))
    for entry in entries:
        if entry.type == kind:
            values[main_category(entry.category)] += entry.amount
    rows = [{"category": name, "total": value} for name, value in values.items()]
    rows.sort(key=lambda row: (-row["total"], row["category"]))
    maximum = max(values.values(), default=Decimal("0"))
    for row in rows:
        row["bar_width"] = round(float(row["total"] / maximum * 100), 1) if maximum else 0
    return rows
