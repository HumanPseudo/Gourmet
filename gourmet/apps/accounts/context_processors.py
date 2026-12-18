from __future__ import annotations

import re
from typing import Any

from django.conf import settings

from .models import FONT_PAIRS

HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
DEFAULT_FONT_PAIR = "clasica"


def _fonts(key: str) -> dict[str, Any]:
    """Google Fonts URL and CSS families for a pair from the closed list."""
    _, display, body = FONT_PAIRS.get(key) or FONT_PAIRS[DEFAULT_FONT_PAIR]
    families = dict.fromkeys([display, body, "IBM Plex Mono"])
    query = "&".join(
        "family="
        + name.replace(" ", "+")
        + (":wght@400;500" if name == "IBM Plex Mono" else ":wght@400;500;600;700")
        for name in families
    )
    return {
        "url": f"https://fonts.googleapis.com/css2?{query}&display=swap",
        "display": display,
        "body": body,
        "custom": key in FONT_PAIRS and key != DEFAULT_FONT_PAIR,
    }


def branding(request):
    """Name, logo, colour, fonts and favicon of the current tenant."""
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        user = getattr(request, "user", None)
        tenant = getattr(user, "tenant", None)
    if tenant is None:
        return {
            "brand": {
                "name": settings.BUSINESS_NAME or "Gourmet",
                "fonts": _fonts(DEFAULT_FONT_PAIR),
            }
        }
    logo_url = tenant.logo.url if tenant.logo else ""
    return {
        "brand": {
            "name": tenant.business_name or tenant.name,
            "logo_url": logo_url,
            "favicon_url": logo_url,
            # Re-checked here because the value is written into a <style> block.
            "accent": tenant.accent_color
            if HEX_COLOR.fullmatch(tenant.accent_color or "")
            else "",
            "fonts": _fonts(tenant.font_pair),
            "transfer_qr_url": tenant.transfer_qr.url if tenant.transfer_qr else "",
            "transfer_info": tenant.transfer_info,
        }
    }


def branches(request):
    """Active branch and, for company-wide staff, the branches to switch to."""
    from .branch_views import branch_context

    return branch_context(request)
