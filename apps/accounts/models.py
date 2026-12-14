from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class Role(models.TextChoices):
    USER = "USER", "User"
    PROVIDER = "PROVIDER", "Provider"


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.USER)
    # Only providers have a rate. It is copied onto a session when the provider is assigned.
    per_minute_rate = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(role=Role.USER) | Q(role=Role.PROVIDER, per_minute_rate__gt=0),
                name="provider_requires_positive_rate",
            ),
        ]

    @property
    def is_customer(self):
        return self.role == Role.USER

    @property
    def is_provider(self):
        return self.role == Role.PROVIDER
