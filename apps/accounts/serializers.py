from decimal import Decimal

from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.accounts.models import Role, User


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])
    role = serializers.ChoiceField(choices=Role.choices, default=Role.USER)
    per_minute_rate = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True
    )

    class Meta:
        model = User
        fields = ["id", "username", "email", "password", "role", "per_minute_rate"]
        read_only_fields = ["id"]

    def validate(self, attrs):
        role = attrs.get("role", Role.USER)
        rate = attrs.get("per_minute_rate")
        if role == Role.PROVIDER and rate is None:
            raise serializers.ValidationError({"per_minute_rate": "Providers must set a per-minute rate."})
        if role == Role.USER and rate is not None:
            raise serializers.ValidationError({"per_minute_rate": "Only providers can set a per-minute rate."})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class MeSerializer(serializers.ModelSerializer):
    """Read the current account; providers may update their per-minute rate."""

    per_minute_rate = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True
    )

    class Meta:
        model = User
        fields = ["id", "username", "email", "role", "per_minute_rate"]
        read_only_fields = ["id", "username", "role"]

    def validate_per_minute_rate(self, value):
        user = self.instance
        if user is not None and user.role == Role.USER and value is not None:
            raise serializers.ValidationError("Only providers can set a per-minute rate.")
        if user is not None and user.role == Role.PROVIDER and value is None:
            raise serializers.ValidationError("Providers must keep a per-minute rate.")
        return value


class ProviderListSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "per_minute_rate"]
