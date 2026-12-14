from decimal import Decimal

from rest_framework import serializers

from apps.wallets.models import RechargeTransaction, Wallet, WalletTransaction


class WalletSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Wallet
        fields = ["user_id", "balance", "updated_at"]


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = ["id", "tx_type", "amount", "balance_before", "balance_after", "reference", "created_at"]


class RechargeCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )


class RechargeSerializer(serializers.ModelSerializer):
    class Meta:
        model = RechargeTransaction
        fields = ["id", "amount", "reference", "status", "created_at", "completed_at"]


class RechargeWebhookSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=64)
    status = serializers.ChoiceField(choices=["success", "failed"])
