from django.urls import path

from .orders import SaleOrdersDeleteView, SaleOrdersView
from .views import SaleDetailView, SaleListCreateView

urlpatterns = [
    path("businesses/<int:business_id>/sales/", SaleListCreateView.as_view(), name="sale-list"),
    path(
        "businesses/<int:business_id>/sales/orders/", SaleOrdersView.as_view(), name="sale-orders"
    ),
    path(
        "businesses/<int:business_id>/sales/orders/delete/",
        SaleOrdersDeleteView.as_view(),
        name="sale-orders-delete",
    ),
    path(
        "businesses/<int:business_id>/sales/<int:sid>/",
        SaleDetailView.as_view(),
        name="sale-detail",
    ),
]
