import hmac

from django.conf import settings
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCustomer
from apps.wallets.models import RechargeTransaction, WalletTransaction
from apps.wallets.serializers import (
    RechargeCreateSerializer,
    RechargeSerializer,
    RechargeWebhookSerializer,
    WalletSerializer,
    WalletTransactionSerializer,
)
from apps.wallets.services import create_recharge, get_or_create_wallet, process_recharge_callback


class WalletDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get(self, request):
        wallet = get_or_create_wallet(request.user)
        return Response(WalletSerializer(wallet).data)


class WalletTransactionListView(generics.ListAPIView):
    serializer_class = WalletTransactionSerializer
    permission_classes = [IsAuthenticated, IsCustomer]

    def get_queryset(self):
        return WalletTransaction.objects.filter(wallet__user=self.request.user).order_by("-id")


class RechargeListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def get_queryset(self):
        return RechargeTransaction.objects.filter(user=self.request.user)

    def get_serializer_class(self):
        if self.request.method == "POST":
            return RechargeCreateSerializer
        return RechargeSerializer

    def create(self, request, *args, **kwargs):
        serializer = RechargeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recharge = create_recharge(request.user, serializer.validated_data["amount"])
        return Response(RechargeSerializer(recharge).data, status=status.HTTP_201_CREATED)


class RechargeWebhookView(APIView):
    """Mock payment-provider callback. Authenticated by a shared secret header, not JWT."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        provided = request.headers.get("X-Webhook-Secret", "")
        if not hmac.compare_digest(provided, settings.MOCK_WEBHOOK_SECRET):
            raise PermissionDenied("Invalid webhook secret.")

        serializer = RechargeWebhookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recharge, already_processed = process_recharge_callback(**serializer.validated_data)
        return Response(
            {
                "reference": recharge.reference,
                "status": recharge.status,
                "already_processed": already_processed,
            },
            status=status.HTTP_200_OK,
        )
