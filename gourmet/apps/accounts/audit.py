from .models import AuditLog


def log_audit(request, action, target="", detail=""):
    user = (
        request.user
        if getattr(request, "user", None) and request.user.is_authenticated
        else None
    )
    tenant = getattr(request, "tenant", None) or (
        getattr(user, "tenant", None) if user else None
    )
    AuditLog.objects.create(
        tenant=tenant,
        user=user,
        action=action,
        target=target,
        detail=detail,
        ip=request.META.get("REMOTE_ADDR"),
    )
