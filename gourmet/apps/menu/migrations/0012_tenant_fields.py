import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_tenant_multitenant"),
        ("menu", "0011_remove_product_menu_product_name_0b4e4f_idx_and_more"),
    ]

    operations = [
        migrations.AddField(model_name="category", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="categories", to="accounts.tenant")),
        migrations.AddField(model_name="producttag", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="product_tags", to="accounts.tenant")),
        migrations.AddField(model_name="product", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="products", to="accounts.tenant")),
        migrations.AddField(model_name="optiongroup", name="tenant", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="option_groups", to="accounts.tenant")),
        migrations.AlterField(model_name="category", name="name", field=models.CharField(max_length=100, verbose_name="Name")),
        migrations.AlterField(model_name="producttag", name="name", field=models.CharField(max_length=50, verbose_name="Name")),
        migrations.AlterField(model_name="producttag", name="slug", field=models.SlugField(verbose_name="Slug")),
        migrations.AlterField(model_name="optiongroup", name="name", field=models.CharField(max_length=150, verbose_name="Name")),
        migrations.AddConstraint(model_name="category", constraint=models.UniqueConstraint(fields=("tenant", "name"), name="menu_category_tenant_name_uniq")),
        migrations.AddConstraint(model_name="producttag", constraint=models.UniqueConstraint(fields=("tenant", "name"), name="menu_producttag_tenant_name_uniq")),
        migrations.AddConstraint(model_name="producttag", constraint=models.UniqueConstraint(fields=("tenant", "slug"), name="menu_producttag_tenant_slug_uniq")),
        migrations.AddConstraint(model_name="optiongroup", constraint=models.UniqueConstraint(fields=("tenant", "name"), name="menu_optiongroup_tenant_name_uniq")),
    ]
