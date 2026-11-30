import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("inventory", "0001_initial"),
    ]

    operations = [
        migrations.AddField(model_name="inventoryitem", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="inventory_items", to="accounts.tenant")),
        migrations.AlterField(model_name="inventoryitem", name="name", field=models.CharField(max_length=200)),
        migrations.AddConstraint(model_name="inventoryitem", constraint=models.UniqueConstraint(fields=("tenant", "name"), name="inventory_item_tenant_name_uniq")),
    ]
