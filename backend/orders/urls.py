from django.urls import path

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
    path("businesses/<int:business_id>/tables/", DiningTableListView.as_view()),
    path("businesses/<int:business_id>/tables/<int:table_id>/", DiningTableDetailView.as_view()),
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
