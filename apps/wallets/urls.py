from django.urls import path

from apps.wallets.views import (
    RechargeListCreateView,
    RechargeWebhookView,
    WalletDetailView,
    WalletTransactionListView,
)

urlpatterns = [
    path("", WalletDetailView.as_view(), name="wallet-detail"),
    path("transactions/", WalletTransactionListView.as_view(), name="wallet-transactions"),
    path("recharges/", RechargeListCreateView.as_view(), name="wallet-recharges"),
    path("recharges/webhook/", RechargeWebhookView.as_view(), name="wallet-recharge-webhook"),
]
