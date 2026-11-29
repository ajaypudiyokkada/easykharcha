from django.urls import path

from .views import (
    StockCountImportConfirmView,
    StockCountImportCreateView,
    StockCountImportDetailView,
    StockCountImportEvaluateView,
    StockCountImportMappingView,
    StockCountImportPhotoView,
    StockCountTemplateView,
)

urlpatterns = [
    path(
        "businesses/<int:business_id>/stock-count-imports/",
        StockCountImportCreateView.as_view(),
        name="stock-count-import-create",
    ),
    path(
        "businesses/<int:business_id>/stock-count-imports/<int:import_id>/",
        StockCountImportDetailView.as_view(),
        name="stock-count-import-detail",
    ),
    path(
        "businesses/<int:business_id>/stock-count-imports/<int:import_id>/mapping/",
        StockCountImportMappingView.as_view(),
        name="stock-count-import-mapping",
    ),
    path(
        "businesses/<int:business_id>/stock-count-imports/<int:import_id>/evaluate/",
        StockCountImportEvaluateView.as_view(),
        name="stock-count-import-evaluate",
    ),
    path(
        "businesses/<int:business_id>/stock-count-imports/<int:import_id>/confirm/",
        StockCountImportConfirmView.as_view(),
        name="stock-count-import-confirm",
    ),
    path(
        "businesses/<int:business_id>/stock-count-imports/<int:import_id>/photo/",
        StockCountImportPhotoView.as_view(),
        name="stock-count-import-photo",
    ),
    path(
        "businesses/<int:business_id>/stock-count-template/",
        StockCountTemplateView.as_view(),
        name="stock-count-template",
    ),
]
