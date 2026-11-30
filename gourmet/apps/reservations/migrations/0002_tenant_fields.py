import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("reservations", "0001_initial"),
    ]

    operations = [
        migrations.AddField(model_name="reservation", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="reservations", to="accounts.tenant")),
    ]
