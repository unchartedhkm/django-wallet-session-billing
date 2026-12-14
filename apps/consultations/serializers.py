from rest_framework import serializers

from apps.consultations.models import ConsultationSession


class SessionSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(read_only=True)
    provider_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = ConsultationSession
        fields = [
            "id",
            "user_id",
            "provider_id",
            "status",
            "per_minute_cost",
            "started_at",
            "ended_at",
            "billed_minutes",
            "total_billed_amount",
            "actual_duration_seconds",
            "ended_by",
            "end_reason",
            "created_at",
        ]
        read_only_fields = fields


class AssignSessionSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(min_value=1)


class BillingResultSerializer(serializers.Serializer):
    session = SessionSerializer()
    newly_billed_minutes = serializers.IntegerField()
    amount_charged = serializers.DecimalField(max_digits=12, decimal_places=2)
