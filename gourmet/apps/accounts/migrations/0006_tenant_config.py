from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="domain",
            field=models.CharField(blank=True, db_index=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="tenant",
            name="business_name",
            field=models.CharField(blank=True, default="", max_length=150),
        ),
        migrations.AddField(
            model_name="tenant",
            name="business_nit",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
        migrations.AddField(
            model_name="tenant",
            name="auto_close_minutes",
            field=models.PositiveIntegerField(default=30),
        ),
    ]
