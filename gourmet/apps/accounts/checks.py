from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, register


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
