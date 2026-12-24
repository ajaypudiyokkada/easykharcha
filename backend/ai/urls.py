from django.urls import path

from .views import (
    EkSetupApplyView,
    EkSetupForDishesView,
    EkSetupView,
    MenuScanCreateView,
    MenuScanDetailView,
    RecipeFromSpeechView,
    RecipeSuggestionView,
)

urlpatterns = [
    path(
        "businesses/<int:business_id>/ai/menu-scans/",
        MenuScanCreateView.as_view(),
        name="ai-menu-scan-create",
    ),
    path(
        "businesses/<int:business_id>/ai/menu-scans/<int:scan_id>/",
        MenuScanDetailView.as_view(),
        name="ai-menu-scan-detail",
    ),
    path(
        "businesses/<int:business_id>/ai/ek-setup/for-dishes/",
        EkSetupForDishesView.as_view(),
        name="ai-ek-setup-for-dishes",
    ),
    path(
        "businesses/<int:business_id>/ai/menu-scans/<int:scan_id>/ek-setup/",
        EkSetupView.as_view(),
        name="ai-ek-setup",
    ),
    path(
        "businesses/<int:business_id>/ai/menu-scans/<int:scan_id>/ek-setup/apply/",
        EkSetupApplyView.as_view(),
        name="ai-ek-setup-apply",
    ),
    path(
        "businesses/<int:business_id>/ai/recipe-from-speech/",
        RecipeFromSpeechView.as_view(),
        name="ai-recipe-from-speech",
    ),
    path(
        "businesses/<int:business_id>/ai/recipe-suggestions/",
        RecipeSuggestionView.as_view(),
        name="ai-recipe-suggestions",
    ),
]
