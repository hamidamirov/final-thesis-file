from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0026_final_defense_content")]
    operations = [migrations.AlterField(
        model_name="accountverification", name="purpose",
        field=models.CharField(max_length=8, choices=[
            ("login", "Login"), ("admin", "Admin sign-in"),
            ("deletion", "Account deletion"), ("email", "Email change"),
            ("student", "Student verification"),
        ]),
    )]
