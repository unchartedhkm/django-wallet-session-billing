from django.conf import settings
from django.db import models
from django.db.models import Q


class SessionStatus(models.TextChoices):
    UNASSIGNED = "unassigned", "Unassigned"
    ASSIGNED = "assigned", "Assigned"
    ACCEPTED_BY_PROVIDER = "accepted_by_provider", "Accepted by provider"
    IN_PROGRESS = "in_progress", "In progress"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


class EndedBy(models.TextChoices):
    USER = "user", "User"
    PROVIDER = "provider", "Provider"
    SYSTEM = "system", "System"


class ConsultationSession(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="customer_sessions"
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="provider_sessions",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=32, choices=SessionStatus.choices, default=SessionStatus.UNASSIGNED
    )
    # Copied from the provider's rate on assignment and frozen once the session starts.
    per_minute_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    billed_minutes = models.PositiveIntegerField(default=0)
    total_billed_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    actual_duration_seconds = models.PositiveIntegerField(default=0)
    ended_by = models.CharField(max_length=20, choices=EndedBy.choices, null=True, blank=True)
    end_reason = models.CharField(max_length=255, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            # At most one in-progress session per user, enforced by the database.
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status=SessionStatus.IN_PROGRESS),
                name="one_in_progress_session_per_user",
            ),
        ]

    def __str__(self):
        return f"Session(id={self.pk}, status={self.status})"


class SessionBillingRecord(models.Model):
    """One row per billed minute. The unique constraint stops a minute being charged twice."""

    session = models.ForeignKey(
        ConsultationSession, on_delete=models.PROTECT, related_name="billing_records"
    )
    minute_number = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    wallet_transaction = models.OneToOneField(
        "wallets.WalletTransaction", on_delete=models.PROTECT, related_name="billing_record"
    )
    billed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["session_id", "minute_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "minute_number"], name="unique_minute_per_session"
            ),
        ]
