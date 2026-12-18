"""gourmet URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import URLPattern, URLResolver, include, path
from django.views.generic import TemplateView

from gourmet.apps.accounts import branch_views, settings_views
from gourmet.apps.accounts.api import api
from gourmet.apps.customers.account_views import (
    accounts_overview,
    customer_balance_reminder,
    customer_credit,
    supplier_payment,
)
from gourmet.apps.customers.views import (
    customer_delete,
    customer_detail,
    customer_list,
)
from gourmet.apps.inventory.purchase_views import (
    purchase_action,
    purchase_detail,
    purchase_list,
    purchase_whatsapp,
    supplier_detail,
    supplier_list,
)
from gourmet.apps.inventory.views import (
    inventory_adjust,
    inventory_delete,
    inventory_list,
    inventory_transfer,
    movement_list,
    recipe_list,
    used_today,
)
from gourmet.apps.menu import branch_views as menu_branch_views
from gourmet.apps.orders import link_views, queue_views
from gourmet.apps.orders import views as order_views
from gourmet.apps.orders.promotion_views import (
    order_apply_coupon,
    order_confirm_promotion,
    order_redeem_points,
    order_set_customer,
    order_set_guests,
    promotion_delete,
    promotion_list,
    promotion_toggle,
)
from gourmet.apps.orders.views import (
    add_payment,
    audit_logs,
    close_order,
    close_report,
    create_order,
    dashboard,
    floor_view,
    kitchen,
    order_detail,
    order_list,
    pos,
    pos_add_items,
    pos_close,
    pos_create_order,
    pos_floor_status,
    pos_order_json,
    pos_pay,
    pos_product_options,
    pos_remove_item,
    pos_set_priority,
    pos_set_table,
    pos_update_item_status,
    print_kitchen,
    print_receipt,
    reopen_order,
    sales_csv,
    sales_pdf,
    sales_xlsx,
    split_order,
)
from gourmet.apps.payroll import views as payroll_views
from gourmet.apps.reservations.views import (
    public_reservation,
    reservation_calendar,
    reservation_cancel,
    reservation_list,
    reservation_remind,
    reservation_reminders,
)
from gourmet.apps.tables.views import (
    table_layout_create,
    table_layout_delete,
    table_layout_edit,
    table_layout_list,
    table_layout_save_positions,
)
from gourmet.health import cache_status

# Django admin: solo superadmin de plataforma
admin.site.has_permission = lambda request: bool(  # type: ignore[method-assign]
    request.user.is_active and request.user.is_superuser
)

handler400 = "gourmet.views.bad_request"
handler403 = "gourmet.views.permission_denied"
handler404 = "gourmet.views.not_found"
handler500 = "gourmet.views.server_error"

urlpatterns: list[URLPattern | URLResolver] = [
    path(f"{settings.PROJECT_NAME}-admin/", admin.site.urls),
    path("-/cache/", cache_status, name="cache_status"),
    path("-/", include("django_alive.urls")),
    path("api/", api.urls),
    path("accounts/", include("gourmet.apps.accounts.urls")),
    path(
        "",
        TemplateView.as_view(
            template_name="index.html",
            extra_context={"project_name": settings.PROJECT_NAME},
        ),
        name="index",
    ),
    path("pos/", pos, name="pos"),
    path("pos/dashboard/", dashboard, name="dashboard"),
    path("pos/create/", pos_create_order, name="pos_create_order"),
    path("pos/add-items/<uuid:order_id>/", pos_add_items, name="pos_add_items"),
    path("pos/pay/<uuid:order_id>/", pos_pay, name="pos_pay"),
    path("pos/close/<uuid:order_id>/", pos_close, name="pos_close"),
    path("pos/floor-status/", pos_floor_status, name="pos_floor_status"),
    path("pos/order-json/<uuid:order_id>/", pos_order_json, name="pos_order_json"),
    path(
        "pos/product-options/<uuid:product_id>/",
        pos_product_options,
        name="pos_product_options",
    ),
    path(
        "pos/remove-item/<uuid:order_id>/<uuid:item_id>/",
        pos_remove_item,
        name="pos_remove_item",
    ),
    path("pos/set-table/<uuid:order_id>/", pos_set_table, name="pos_set_table"),
    path("pos/kitchen/", kitchen, name="kitchen"),
    path("pos/orders/", order_list, name="order_list"),
    path("pos/orders/create/", create_order, name="create_order"),
    path("pos/orders/<uuid:order_id>/", order_detail, name="order_detail"),
    path(
        "pos/orders/<uuid:order_id>/coupon/",
        order_apply_coupon,
        name="order_apply_coupon",
    ),
    path(
        "pos/orders/<uuid:order_id>/confirm-promotion/",
        order_confirm_promotion,
        name="order_confirm_promotion",
    ),
    path(
        "pos/orders/<uuid:order_id>/guests/",
        order_set_guests,
        name="order_set_guests",
    ),
    path("pos/promotions/", promotion_list, name="promotion_list"),
    path(
        "pos/orders/<uuid:order_id>/points/",
        order_redeem_points,
        name="order_redeem_points",
    ),
    path(
        "pos/orders/<uuid:order_id>/customer/",
        order_set_customer,
        name="order_set_customer",
    ),
    path("pos/customers/", customer_list, name="customer_list"),
    path(
        "pos/customers/<uuid:customer_id>/",
        customer_detail,
        name="customer_detail",
    ),
    path(
        "pos/customers/<uuid:customer_id>/delete/",
        customer_delete,
        name="customer_delete",
    ),
    path(
        "pos/promotions/<uuid:promotion_id>/toggle/",
        promotion_toggle,
        name="promotion_toggle",
    ),
    path(
        "pos/promotions/<uuid:promotion_id>/delete/",
        promotion_delete,
        name="promotion_delete",
    ),
    path("pos/orders/<uuid:order_id>/pay/", add_payment, name="add_payment"),
    path("pos/orders/<uuid:order_id>/close/", close_order, name="close_order"),
    path("pos/orders/<uuid:order_id>/reopen/", reopen_order, name="reopen_order"),
    path("pos/orders/<uuid:order_id>/split/", split_order, name="split_order"),
    path("pos/orders/<uuid:order_id>/print/", print_receipt, name="print_receipt"),
    path(
        "pos/orders/<uuid:order_id>/print/kitchen/",
        print_kitchen,
        name="print_kitchen",
    ),
    path("pos/inventory/", inventory_list, name="inventory_list"),
    path("pos/inventory/traslado/", inventory_transfer, name="inventory_transfer"),
    path("pos/inventory/suppliers/", supplier_list, name="supplier_list"),
    path("pos/accounts/", accounts_overview, name="accounts_overview"),
    path("pos/clock/", payroll_views.clock, name="clock"),
    path("pos/staff/", payroll_views.employee_list, name="employee_list"),
    path(
        "pos/staff/<uuid:employee_id>/",
        payroll_views.employee_detail,
        name="employee_detail",
    ),
    path(
        "pos/staff/entries/<uuid:entry_id>/",
        payroll_views.time_entry_edit,
        name="time_entry_edit",
    ),
    path("pos/staff/schedule/", payroll_views.schedule, name="schedule"),
    path("pos/staff/payroll/", payroll_views.payroll, name="payroll"),
    path(
        "pos/customers/<uuid:customer_id>/credit/",
        customer_credit,
        name="customer_credit",
    ),
    path(
        "pos/customers/<uuid:customer_id>/remind-balance/",
        customer_balance_reminder,
        name="customer_balance_reminder",
    ),
    path(
        "pos/inventory/suppliers/<uuid:supplier_id>/pay/",
        supplier_payment,
        name="supplier_payment",
    ),
    path(
        "pos/inventory/suppliers/<uuid:supplier_id>/",
        supplier_detail,
        name="supplier_detail",
    ),
    path("pos/inventory/purchases/", purchase_list, name="purchase_list"),
    path(
        "pos/inventory/purchases/<uuid:po_id>/",
        purchase_detail,
        name="purchase_detail",
    ),
    path(
        "pos/inventory/purchases/<uuid:po_id>/whatsapp/",
        purchase_whatsapp,
        name="purchase_whatsapp",
    ),
    path(
        "pos/inventory/purchases/<uuid:po_id>/<str:action>/",
        purchase_action,
        name="purchase_action",
    ),
    path(
        "pos/inventory/<uuid:item_id>/adjust/",
        inventory_adjust,
        name="inventory_adjust",
    ),
    path(
        "pos/inventory/<uuid:item_id>/delete/",
        inventory_delete,
        name="inventory_delete",
    ),
    path("pos/inventory/movements/", movement_list, name="movement_list"),
    path("pos/inventory/used-today/", used_today, name="used_today"),
    path("pos/inventory/recipes/", recipe_list, name="recipe_list"),
    path("pos/close-report/", close_report, name="close_report"),
    path("pos/reports/sales.csv", sales_csv, name="sales_csv"),
    path("pos/reports/sales.xlsx", sales_xlsx, name="sales_xlsx"),
    path("pos/reports/sales.pdf", sales_pdf, name="sales_pdf"),
    path("pos/priority/<uuid:item_id>/", pos_set_priority, name="pos_set_priority"),
    path(
        "pos/orders/<uuid:order_id>/items/<uuid:item_id>/status/",
        pos_update_item_status,
        name="pos_update_item_status",
    ),
    path("pos/audit-logs/", audit_logs, name="audit_logs"),
    path(
        "pos/qr/generate/<str:table_code>/",
        order_views.generate_qr_table,
        name="generate_qr_table",
    ),
    path("pos/qr/print/", order_views.print_qr_tables, name="print_qr_tables"),
    path(
        "menu/mesa/<str:table_code>/",
        order_views.menu_public,
        name="menu_public",
    ),
    path(
        "menu/mesa/<str:table_code>/add/",
        order_views.add_to_cart,
        name="add_to_cart",
    ),
    path(
        "menu/mesa/<str:table_code>/producto/<uuid:product_id>/modal/",
        order_views.product_modal_public,
        name="product_modal_public",
    ),
    path(
        "menu/mesa/<str:table_code>/remove/",
        order_views.remove_from_cart,
        name="remove_from_cart",
    ),
    path(
        "menu/mesa/<str:table_code>/checkout/",
        order_views.checkout_qr,
        name="checkout_qr",
    ),
    path(
        "menu/mesa/<str:table_code>/pedidos/",
        order_views.customer_orders,
        name="customer_orders",
    ),
    path(
        "menu/mesa/<str:table_code>/pedido/<uuid:order_id>/",
        order_views.customer_order_status,
        name="customer_order_status",
    ),
    path(
        "menu/mesa/<str:table_code>/pedido/<uuid:order_id>"
        "/item/<uuid:item_id>/cancelar/",
        order_views.customer_cancel_item,
        name="customer_cancel_item",
    ),
    path(
        "menu/mesa/<str:table_code>/pedido/<uuid:order_id>"
        "/item/<uuid:item_id>/modificar/",
        order_views.customer_modify_item,
        name="customer_modify_item",
    ),
    # --- Nuevas ---
    path(
        "pos/table-bill/<uuid:table_id>/",
        order_views.pos_table_bill,
        name="pos_table_bill",
    ),
    path(
        "menu/mesa/<str:table_code>/pedido-nuevo/",
        order_views.customer_new_order,
        name="customer_new_order",
    ),
    path(
        "pos/to-serve/",
        order_views.pos_to_serve,
        name="pos_to_serve",
    ),
    path(
        "pos/to-serve/<uuid:order_id>/<uuid:item_id>/servir/",
        order_views.pos_serve_item,
        name="pos_serve_item",
    ),
    path(
        "pos/serve-list/",
        order_views.pos_serve_list,
        name="pos_serve_list",
    ),
    path(
        "pos/to-serve/<uuid:order_id>/<uuid:item_id>/cancelar/",
        order_views.pos_cancel_ready,
        name="pos_cancel_ready",
    ),
    path(
        "pos/to-serve/<uuid:order_id>/<uuid:item_id>/modificar/",
        order_views.pos_modify_item,
        name="pos_modify_item",
    ),
    path("pos/reservations/", reservation_list, name="reservation_list"),
    path(
        "pos/reservations/reminders/",
        reservation_reminders,
        name="reservation_reminders",
    ),
    path(
        "pos/reservations/<uuid:reservation_id>/remind/",
        reservation_remind,
        name="reservation_remind",
    ),
    path("pedir/<slug:slug>/", link_views.link_menu, name="link_menu"),
    path("pedir/<slug:slug>/agregar/", link_views.link_add, name="link_add"),
    path("pedir/<slug:slug>/quitar/", link_views.link_remove, name="link_remove"),
    path(
        "pedir/<slug:slug>/producto/<uuid:product_id>/",
        link_views.link_product_modal,
        name="link_product_modal",
    ),
    path(
        "pedir/<slug:slug>/confirmar/", link_views.link_checkout, name="link_checkout"
    ),
    path(
        "pedir/<slug:slug>/pedido/<uuid:order_id>/",
        link_views.link_order_status,
        name="link_order_status",
    ),
    path("pos/link-pedidos/", link_views.link_settings, name="link_settings"),
    path("pos/cola/", queue_views.queue_settings, name="queue_settings"),
    path("pos/configuracion/", settings_views.settings_hub, name="settings_hub"),
    path("pos/sucursal/", branch_views.switch_branch, name="switch_branch"),
    path(
        "pos/sucursal/menu/",
        menu_branch_views.branch_menu_settings,
        name="branch_menu_settings",
    ),
    path(
        "pos/configuracion/sucursales/<uuid:branch_id>/",
        settings_views.branch_update,
        name="branch_update",
    ),
    path(
        "pos/configuracion/usuarios/<uuid:user_id>/sucursal/",
        settings_views.user_branch,
        name="user_branch",
    ),
    path(
        "pos/configuracion/merma/",
        settings_views.waste_reason_add,
        name="waste_reason_add",
    ),
    path(
        "pos/configuracion/merma/<uuid:reason_id>/borrar/",
        settings_views.waste_reason_delete,
        name="waste_reason_delete",
    ),
    path("pos/configuracion/menu/", settings_views.menu_rule_add, name="menu_rule_add"),
    path(
        "pos/configuracion/menu/<uuid:rule_id>/pausar/",
        settings_views.menu_rule_toggle,
        name="menu_rule_toggle",
    ),
    path(
        "pos/configuracion/menu/<uuid:rule_id>/borrar/",
        settings_views.menu_rule_delete,
        name="menu_rule_delete",
    ),
    path("cola/<str:token>/", queue_views.queue_display, name="queue_display"),
    path("cola/<str:token>/tablero/", queue_views.queue_board, name="queue_board"),
    path("pos/link-pedidos/qr.png", link_views.link_qr, name="link_qr"),
    path("reservar/", public_reservation, name="public_reservation"),
    path(
        "reservar/<slug:slug>/",
        public_reservation,
        name="public_reservation_tenant",
    ),
    path(
        "pos/reservations/calendar/",
        reservation_calendar,
        name="reservation_calendar",
    ),
    path(
        "pos/reservations/<uuid:reservation_id>/cancel/",
        reservation_cancel,
        name="reservation_cancel",
    ),
    path("pos/floor/", floor_view, name="floor_view"),
    path("pos/floor/layouts/", table_layout_list, name="floor_layout_list"),
    path("pos/floor/layouts/new/", table_layout_create, name="floor_layout_create"),
    path(
        "pos/floor/layouts/<uuid:layout_id>/",
        table_layout_edit,
        name="floor_layout_edit",
    ),
    path(
        "pos/floor/layouts/<uuid:layout_id>/positions/",
        table_layout_save_positions,
        name="floor_layout_save_positions",
    ),
    path(
        "pos/floor/layouts/<uuid:layout_id>/delete/",
        table_layout_delete,
        name="floor_layout_delete",
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
