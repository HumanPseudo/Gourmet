import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("orders", "0009_orderitem_selected_options"),
    ]

    operations = [
        migrations.AddField(model_name="order", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="orders", to="accounts.tenant")),
        migrations.AddField(model_name="dailyclose", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="daily_closes", to="accounts.tenant")),
    ]
