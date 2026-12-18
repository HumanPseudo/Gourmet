from __future__ import annotations

import re

from django.conf import settings

HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def branding(request):
    """Name, logo and accent colour of the current tenant for every template."""
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        user = getattr(request, "user", None)
        tenant = getattr(user, "tenant", None)
    if tenant is None:
        return {"brand": {"name": settings.BUSINESS_NAME or "Gourmet"}}
    return {
        "brand": {
            "name": tenant.business_name or tenant.name,
            "logo_url": tenant.logo.url if tenant.logo else "",
            # Re-checked here because the value is written into a <style> block.
            "accent": tenant.accent_color
            if HEX_COLOR.fullmatch(tenant.accent_color or "")
            else "",
        }
    }
