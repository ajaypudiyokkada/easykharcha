from django.urls import path

from .views import PublicBillView, webhook

urlpatterns = [
    path("public/bills/<str:token>/", PublicBillView.as_view(), name="public-bill"),
    path("whatsapp/webhook/", webhook, name="whatsapp-webhook"),
]
