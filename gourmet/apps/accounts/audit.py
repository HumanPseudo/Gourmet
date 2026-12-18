from .models import AuditLog
from .net import client_ip


def log_audit(request, action, target="", detail="", tenant=None):
    user = (
        request.user
        if getattr(request, "user", None) and request.user.is_authenticated
        else None
    )
    tenant = (
        tenant
        or getattr(request, "tenant", None)
        or (getattr(user, "tenant", None) if user else None)
    )
    AuditLog.objects.create(
        tenant=tenant,
        user=user,
        action=action,
        target=target,
        detail=detail,
        ip=client_ip(request) or None,
    )
