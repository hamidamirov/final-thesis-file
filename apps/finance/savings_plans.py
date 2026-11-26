"""Decimal savings recommendations, calculated from current balances and dates."""
from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_CEILING

from django.utils import timezone


def savings_plan(goal, today=None):
    today = today or timezone.localdate()
    remaining = max(Decimal("0"), goal.target_amount - goal.saved_amount)
    progress = min(100, max(0, round(goal.saved_amount / goal.target_amount * 100))) if goal.target_amount > 0 else 0
    status = "Completed" if not remaining else "Expired" if goal.target_date and goal.target_date < today else "Active"
    periods = None
    if goal.target_date and status != "Expired":
        days = max(0, (goal.target_date - today).days)
        if goal.plan_frequency == "daily":
            periods = max(1, days)
        elif goal.plan_frequency == "weekly":
            periods = max(1, (days + 6) // 7)
        else:
            months = max(0, (goal.target_date.year - today.year) * 12 + goal.target_date.month - today.month)
            year, month0 = divmod(today.year * 12 + today.month - 1 + months, 12)
            anniversary = date(year, month0 + 1, min(today.day, monthrange(year, month0 + 1)[1]))
            periods = max(1, months + (anniversary < goal.target_date))
    recommended = ((remaining / periods).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
                   if periods else Decimal("0.00") if not remaining else None)
    return {"remaining_amount": remaining, "progress_percent": progress, "plan_status": status,
            "periods_remaining": periods, "recommended_amount": recommended}
