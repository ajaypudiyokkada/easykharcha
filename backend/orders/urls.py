from django.urls import path

from .areas import AreaDetailView, AreaListView
from .detail import OrderDetailView
from .floor import FloorCountView, FloorDeliverView, FloorUndeliverView, FloorView
from .floor_dashboard import FloorDashboardView, OrderBillPrintedView
from .open_views import (
    KitchenNoticeDismissView,
    OpenOrdersView,
    OrderAddItemsView,
    OrderCancelView,
    OrderItemCancelView,
    OrderSettleView,
)
from .popular import PopularItemsView
from .tables import DiningTableDetailView, DiningTableListView
from .views import (
    KitchenClosedTodayView,
    KitchenCountView,
    KitchenTokenCloseView,
    KitchenTokenListView,
    KitchenTokenReopenView,
    PrepaidOrderView,
)

urlpatterns = [
    path("businesses/<int:business_id>/floor/dashboard/", FloorDashboardView.as_view()),
    path(
        "businesses/<int:business_id>/orders/<int:order_id>/bill-printed/",
        OrderBillPrintedView.as_view(),
    ),
    path("businesses/<int:business_id>/areas/", AreaListView.as_view()),
    path("businesses/<int:business_id>/areas/<int:area_id>/", AreaDetailView.as_view()),
    path("businesses/<int:business_id>/orders/open/", OpenOrdersView.as_view()),
    path("businesses/<int:business_id>/orders/<int:order_id>/items/", OrderAddItemsView.as_view()),
    path(
        "businesses/<int:business_id>/orders/<int:order_id>/items/<int:item_id>/cancel/",
        OrderItemCancelView.as_view(),
    ),
    path("businesses/<int:business_id>/orders/<int:order_id>/cancel/", OrderCancelView.as_view()),
    path("businesses/<int:business_id>/orders/<int:order_id>/settle/", OrderSettleView.as_view()),
    path(
        "businesses/<int:business_id>/kitchen/notices/<int:notice_id>/dismiss/",
        KitchenNoticeDismissView.as_view(),
    ),
    path("businesses/<int:business_id>/orders/<int:order_id>/", OrderDetailView.as_view()),
    path("businesses/<int:business_id>/floor/", FloorView.as_view()),
    path("businesses/<int:business_id>/floor/count/", FloorCountView.as_view()),
    path(
        "businesses/<int:business_id>/floor/tokens/<int:token_id>/deliver/",
        FloorDeliverView.as_view(),
    ),
    path(
        "businesses/<int:business_id>/floor/tokens/<int:token_id>/undeliver/",
        FloorUndeliverView.as_view(),
    ),
    path("businesses/<int:business_id>/tables/", DiningTableListView.as_view()),
    path("businesses/<int:business_id>/tables/<int:table_id>/", DiningTableDetailView.as_view()),
    path("businesses/<int:business_id>/orders/popular/", PopularItemsView.as_view()),
    path("businesses/<int:business_id>/orders/prepaid/", PrepaidOrderView.as_view()),
    path("businesses/<int:business_id>/kitchen/tokens/", KitchenTokenListView.as_view()),
    path("businesses/<int:business_id>/kitchen/count/", KitchenCountView.as_view()),
    path(
        "businesses/<int:business_id>/kitchen/tokens/closed-today/",
        KitchenClosedTodayView.as_view(),
    ),
    path(
        "businesses/<int:business_id>/kitchen/tokens/<int:token_id>/close/",
        KitchenTokenCloseView.as_view(),
    ),
    path(
        "businesses/<int:business_id>/kitchen/tokens/<int:token_id>/reopen/",
        KitchenTokenReopenView.as_view(),
    ),
]
