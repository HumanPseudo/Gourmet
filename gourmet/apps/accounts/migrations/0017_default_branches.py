"""Give every company a "Principal" branch and put its existing rows there."""

from django.db import migrations

BRANCH_OWNED = [
    ("orders", "Order"),
    ("orders", "DailyClose"),
    ("tables", "Table"),
    ("tables", "TableLayout"),
    ("reservations", "Reservation"),
    ("jukebox", "JukeboxQueueItem"),
    ("payroll", "Employee"),
]


def forwards(apps, schema_editor):
    Tenant = apps.get_model("accounts", "Tenant")
    Branch = apps.get_model("accounts", "Branch")
    for tenant in Tenant.objects.all():
        branch = Branch.objects.filter(tenant=tenant).order_by("created_at").first()
        if branch is None:
            branch = Branch.objects.create(
                tenant=tenant, name="Principal", slug="principal"
            )
        for app_label, model_name in BRANCH_OWNED:
            model = apps.get_model(app_label, model_name)
            model.objects.filter(tenant=tenant, branch__isnull=True).update(
                branch=branch
            )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0016_branch_user_branch_and_more"),
        ("orders", "0021_dailyclose_branch_order_branch"),
        ("tables", "0005_table_branch_tablelayout_branch"),
        ("reservations", "0006_reservation_branch"),
        ("jukebox", "0006_jukeboxqueueitem_branch"),
        ("payroll", "0002_employee_branch"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
