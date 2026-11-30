from django.contrib.auth import views as auth_views
from django.urls import URLPattern, path

from .forms import EmailAuthenticationForm
from .views import (
    superadmin_dashboard,
    superadmin_select_tenant,
    superadmin_tenant_detail,
    superadmin_toggle_module,
    tenant_admin_dashboard,
)

urlpatterns: list[URLPattern] = [
    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="registration/login.html",
            authentication_form=EmailAuthenticationForm,
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("platform/", superadmin_dashboard, name="superadmin_dashboard"),
    path(
        "platform/tenants/<uuid:tenant_id>/",
        superadmin_tenant_detail,
        name="superadmin_tenant_detail",
    ),
    path(
        "platform/tenants/<uuid:tenant_id>/select/",
        superadmin_select_tenant,
        name="superadmin_select_tenant",
    ),
    path(
        "platform/tenants/<uuid:tenant_id>/modules/<str:module>/toggle/",
        superadmin_toggle_module,
        name="superadmin_toggle_module",
    ),
    path("tenant-admin/", tenant_admin_dashboard, name="tenant_admin_dashboard"),
]
