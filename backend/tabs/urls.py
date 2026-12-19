from django.urls import path

from .views import (
    TabDetailView,
    TabGuestSearchView,
    TabListView,
    TabPaymentProofView,
    TabPaymentView,
)

urlpatterns = [
    path("businesses/<int:business_id>/tabs/", TabListView.as_view(), name="tab-list"),
    path(
        "businesses/<int:business_id>/tabs/guests/",
        TabGuestSearchView.as_view(),
        name="tab-guests",
    ),
    path(
        "businesses/<int:business_id>/tabs/<int:tab_id>/",
        TabDetailView.as_view(),
        name="tab-detail",
    ),
    path(
        "businesses/<int:business_id>/tabs/<int:tab_id>/payments/",
        TabPaymentView.as_view(),
        name="tab-payment",
    ),
    path(
        "businesses/<int:business_id>/tabs/<int:tab_id>/payments/<int:payment_id>/proof/",
        TabPaymentProofView.as_view(),
        name="tab-payment-proof",
    ),
]
