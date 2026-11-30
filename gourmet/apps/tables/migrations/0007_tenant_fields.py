import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("tables", "0006_tablelayout_tablelayoutitem"),
    ]

    operations = [
        migrations.AddField(model_name="table", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="tables", to="accounts.tenant")),
        migrations.AddField(model_name="tablelayout", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="table_layouts", to="accounts.tenant")),
        migrations.AlterField(model_name="table", name="code", field=models.CharField(max_length=30, verbose_name="Table code")),
        migrations.AddConstraint(model_name="table", constraint=models.UniqueConstraint(fields=("tenant", "code"), name="tables_table_tenant_code_uniq")),
    ]
