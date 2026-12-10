"""Canonical category taxonomy; old category strings remain valid records."""
EXPENSE_TREE = {
    "Food": ("Groceries", "Restaurants", "Fast Food", "Coffee"),
    "Transportation": ("Public Transport", "Fuel", "Taxi", "Car Maintenance"),
    "Education": ("Tuition Fees", "Books", "Online Courses", "Stationery"),
    "Housing": ("Rent", "Electricity", "Water", "Internet"),
    "Entertainment": ("Cinema", "Gaming", "Subscriptions", "Events"),
    "Health": ("Medicine", "Doctor", "Gym"),
    "Shopping": ("Clothes", "Electronics", "Personal Care"),
}
INCOME_TREE = {"Income": ("Salary", "Scholarship", "Family Support", "Freelance", "Part-time Job", "Other Income", "Gifts")}
CATEGORY_TREE = {**EXPENSE_TREE, **INCOME_TREE}
ALIASES = {"transport": "Transportation", "utilities": "Housing", "study grant": "Income", "yemey": "Food", "yemək": "Food", "qida": "Food"}
for parent, children in CATEGORY_TREE.items():
    for child in children:
        ALIASES[child.casefold()] = parent

def main_category(value):
    return ALIASES.get(value.casefold(), next((key for key in CATEGORY_TREE if key.casefold() == value.casefold()), value))

def budget_matches(budget, entry):
    value = budget.category.casefold()
    if value in {key.casefold() for key in CATEGORY_TREE} or value in ("yemey", "yemək", "qida", "transport", "utilities"):
        return main_category(budget.category) == main_category(entry.category)
    return value in (entry.category.casefold(), entry.subcategory.casefold())
