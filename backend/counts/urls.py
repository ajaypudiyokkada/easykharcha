from django.urls import path

from .spot_views import SpotCheckView
from .views import (
    CountDetailView,
    CountFormView,
    CountHistoryView,
    CountLinesView,
    CountListCreateView,
    CountRemindView,
    CountSheetPhotoView,
    CountsTodayStatusView,
    SkipOpeningView,
    TodayView,
)

urlpatterns = [
    path(
        "businesses/<int:business_id>/counts/spot/",
        SpotCheckView.as_view(),
        name="count-spot",
    ),
    path(
        "businesses/<int:business_id>/counts/form/",
        CountFormView.as_view(),
        name="count-form",
    ),
    path(
        "businesses/<int:business_id>/counts/today/",
        CountsTodayStatusView.as_view(),
        name="count-today-status",
    ),
    path(
        "businesses/<int:business_id>/counts/skip-opening/",
        SkipOpeningView.as_view(),
        name="count-skip-opening",
    ),
    path(
        "businesses/<int:business_id>/counts/remind/",
        CountRemindView.as_view(),
        name="count-remind",
    ),
    path(
        "businesses/<int:business_id>/counts/history/",
        CountHistoryView.as_view(),
        name="count-history",
    ),
    path(
        "businesses/<int:business_id>/counts/<int:count_id>/sheet-photo/",
        CountSheetPhotoView.as_view(),
        name="count-sheet-photo",
    ),
    path(
        "businesses/<int:business_id>/counts/<int:count_id>/lines/",
        CountLinesView.as_view(),
        name="count-lines",
    ),
    path(
        "businesses/<int:business_id>/counts/<int:count_id>/",
        CountDetailView.as_view(),
        name="count-detail",
    ),
    path(
        "businesses/<int:business_id>/counts/",
        CountListCreateView.as_view(),
        name="count-list",
    ),
    path("businesses/<int:business_id>/today/", TodayView.as_view(), name="today"),
]
