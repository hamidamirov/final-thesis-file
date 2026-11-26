from django.db import migrations


def set_weekly_frequency(apps, schema_editor):
    # Correct only the unchanged bundled weekly definition. Existing enrollment
    # snapshots and their task completions remain intact.
    apps.get_model("finance", "SavingChallenge").objects.using(schema_editor.connection.alias).filter(
        title="Make a weekly savings contribution", duration_days=28,
        description="Choose an affordable amount and add it to one of your savings goals each week for four weeks.",
    ).update(task_frequency="weekly")


class Migration(migrations.Migration):
    dependencies = [("finance", "0020_preserve_challenge_progress")]
    operations = [migrations.RunPython(set_weekly_frequency, migrations.RunPython.noop)]
