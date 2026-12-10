from django.db import migrations

CHALLENGES = [
 ("Track one small purchase each day", "Record one everyday purchase and consider whether you would buy it again. Mark one task each day for a week.", 7, "daily"),
 ("Weekly transport savings review", "Once a week, compare your transport costs and identify one realistic way to reduce them. Complete four weekly reviews.", 28, "weekly"),
]
TIPS = [
 ("Plan for irregular student expenses", "Set aside a small amount for semester books, travel and annual fees so these costs do not surprise your monthly budget."),
 ("Compare the full subscription cost", "Check the yearly cost of monthly subscriptions and cancel services you no longer use before the next renewal."),
 ("Build a small emergency cushion", "Choose an affordable savings goal for unexpected essentials. Small regular contributions can be easier to maintain than a large one-off amount."),
 ("Check prices before student discounts", "Compare the final price after a student discount with other available prices. A discount is useful only when the purchase fits your needs and budget."),
]

def add_content(apps, schema_editor):
    db = schema_editor.connection.alias
    Challenge = apps.get_model("finance", "SavingChallenge")
    Tip = apps.get_model("finance", "FinancialTip")
    for title, description, days, frequency in CHALLENGES:
        if not Challenge.objects.using(db).filter(title=title).exists():
            Challenge.objects.using(db).create(title=title, description=description, duration_days=days, task_frequency=frequency)
    for title, content in TIPS:
        if not Tip.objects.using(db).filter(title=title).exists():
            Tip.objects.using(db).create(title=title, category="Student life", content=content)

class Migration(migrations.Migration):
    dependencies = [("finance", "0025_exact_decimal_validation")]
    operations = [migrations.RunPython(add_content, migrations.RunPython.noop)]
