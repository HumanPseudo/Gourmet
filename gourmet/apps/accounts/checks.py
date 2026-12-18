from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(deploy=True)
def wildcard_allowed_hosts(app_configs, **kwargs):
    if "*" in settings.ALLOWED_HOSTS:
        return [
            Error(
                "ALLOWED_HOSTS contains '*'.",
                hint="List the real domains; tenants are resolved from the host.",
                id="gourmet.E001",
            )
        ]
    return []


@register(Tags.database, deploy=True)
def tenantless_rows(app_configs, databases=None, **kwargs):
    """Every business row must belong to a tenant before going live.

    Runs with ``check --deploy --database default`` (production entrypoint).
    """
    if not databases:
        return []
    from .tenancy import tenant_scoped_models, tenantless_queryset

    errors = []
    for model in tenant_scoped_models():
        count = tenantless_queryset(model).count()
        if count:
            errors.append(
                Error(
                    f"{count} {model._meta.label} rows have no tenant.",
                    hint="Assign them to a tenant or delete them before deploying.",
                    obj=model,
                    id="gourmet.E002",
                )
            )
    return errors
