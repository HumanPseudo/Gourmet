from django.db import migrations


def drop_plaintext_tokens(apps, schema_editor):
    """Stored keys were plain tokens; keys are now SHA-256 hashes. Old tokens
    cannot be converted safely, so API clients must log in again."""
    apps.get_model("accounts", "AuthToken").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0008_branding_and_cost_alert")]

    operations = [
        migrations.RunPython(drop_plaintext_tokens, migrations.RunPython.noop),
    ]
