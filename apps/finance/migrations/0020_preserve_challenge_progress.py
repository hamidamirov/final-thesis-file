from math import ceil

from django.db import migrations
from django.utils import timezone


def backfill_tasks(apps, schema_editor):
    Enrollment = apps.get_model("finance", "UserChallenge")
    Task = apps.get_model("finance", "ChallengeTask")
    db = schema_editor.connection.alias
    for entry in Enrollment.objects.using(db).select_related("challenge").iterator():
        frequency = entry.challenge.task_frequency
        entry.start_date = timezone.localdate(entry.started_at)
        entry.task_frequency = frequency
        entry.total_tasks = max(1, ceil(entry.challenge.duration_days / (7 if frequency == "weekly" else 1)))
        entry.save(using=db, update_fields=["start_date", "task_frequency", "total_tasks"])
        Task.objects.using(db).bulk_create([
            Task(enrollment_id=entry.pk, position=i, completed_at=entry.completed_at)
            for i in range(1, entry.total_tasks + 1)
        ], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [("finance", "0019_savingchallenge_task_frequency_and_more")]
    operations = [migrations.RunPython(backfill_tasks, migrations.RunPython.noop)]
