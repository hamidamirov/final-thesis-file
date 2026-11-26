from django.db import migrations
from django.db.models import OuterRef, Subquery


def reconcile_approved_students(apps, schema_editor):
    database = schema_editor.connection.alias
    Profile = apps.get_model("finance", "StudentProfile")
    Request = apps.get_model("finance", "StudentVerificationRequest")
    latest_status = Request.objects.using(database).filter(
        user_id=OuterRef("user_id"),
    ).order_by("-requested_at", "-pk").values("status")[:1]
    Profile.objects.using(database).annotate(
        latest_status=Subquery(latest_status),
    ).filter(latest_status="approved").exclude(account_type="student").update(account_type="student")


class Migration(migrations.Migration):
    dependencies = [("finance", "0017_platform_administrator_role")]
    operations = [
        migrations.RunPython(reconcile_approved_students, migrations.RunPython.noop),
    ]
