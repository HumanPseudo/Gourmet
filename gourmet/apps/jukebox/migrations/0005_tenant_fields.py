import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("jukebox", "0004_remove_jukeboxqueueitem_jukebox_jukeb_statu_1f8e81_idx"),
    ]

    operations = [
        migrations.AddField(model_name="jukeboxqueueitem", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="jukebox_queue", to="accounts.tenant")),
    ]
