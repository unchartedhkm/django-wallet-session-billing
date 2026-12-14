"""Consultation session lifecycle and per-minute billing.

Every mutating function runs in one database transaction and locks the session row
(and, where money moves, the wallet row) with SELECT ... FOR UPDATE.

Billing rule: minute N is billable once the session has been running for N * 60 seconds.
Minutes are charged in order, each at most once. When the next due minute cannot be paid,
the session is ended by the system and the wallet is left untouched.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.common.exceptions import (
    ActiveSessionExists,
    DomainError,
    InsufficientBalance,
    PermissionDeniedError,
)
from apps.consultations.models import ConsultationSession, EndedBy, SessionBillingRecord, SessionStatus
from apps.consultations.state_machine import next_status
from apps.wallets.models import WalletTransactionType
from apps.wallets.services import apply_balance_change, lock_wallet

END_REASON_INSUFFICIENT_BALANCE = "Insufficient Balance"
SECONDS_PER_MINUTE = 60


@dataclass
class BillingResult:
    session: ConsultationSession
    newly_billed_minutes: int
    amount_charged: Decimal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _lock_session(session_id: int) -> ConsultationSession:
    return ConsultationSession.objects.select_for_update().get(pk=session_id)


def _require_owner(session: ConsultationSession, user: User) -> None:
    if session.user_id != user.id:
        raise PermissionDeniedError("Only the session's user can perform this action.")


def _require_assigned_provider(session: ConsultationSession, user: User) -> None:
    if session.provider_id is None or session.provider_id != user.id:
        raise PermissionDeniedError("Only the session's assigned provider can perform this action.")


def _require_participant(session: ConsultationSession, user: User) -> None:
    if user.id not in (session.user_id, session.provider_id):
        raise PermissionDeniedError("Only the session's participants can perform this action.")


def _elapsed_seconds(session: ConsultationSession, now) -> int:
    return max(0, int((now - session.started_at).total_seconds()))


def _charge_minute(session: ConsultationSession, wallet, minute_number: int) -> Decimal:
    """Debit the wallet for one minute and record it. Caller holds the locks."""
    cost = session.per_minute_cost
    wallet_tx = apply_balance_change(
        wallet,
        -cost,
        WalletTransactionType.SESSION_BILLING,
        reference=f"session:{session.pk}:minute:{minute_number}",
    )
    SessionBillingRecord.objects.create(
        session=session,
        minute_number=minute_number,
        amount=cost,
        wallet_transaction=wallet_tx,
    )
    session.billed_minutes = minute_number
    session.total_billed_amount += cost
    return cost


def _system_end(session: ConsultationSession, now, elapsed: int) -> None:
    session.status = next_status(session.status, "system_end")
    session.ended_at = now
    session.ended_by = EndedBy.SYSTEM
    session.end_reason = END_REASON_INSUFFICIENT_BALANCE
    session.actual_duration_seconds = elapsed
    session.save()


def _settle_due_minutes(session: ConsultationSession, wallet, now) -> tuple[int, Decimal, bool]:
    """Charge every due minute that has not been billed yet, in order.

    Returns (minutes_billed, amount_charged, ended_by_system).
    Expects the session and wallet to be locked by the caller.
    """
    elapsed = _elapsed_seconds(session, now)
    due_minutes = elapsed // SECONDS_PER_MINUTE
    billed = 0
    charged = Decimal("0")

    for minute in range(session.billed_minutes + 1, due_minutes + 1):
        if SessionBillingRecord.objects.filter(session=session, minute_number=minute).exists():
            # Defensive only: billed_minutes should already have advanced past this minute.
            session.billed_minutes = minute
            continue
        if wallet.balance < session.per_minute_cost:
            _system_end(session, now, elapsed)
            return billed, charged, True
        charged += _charge_minute(session, wallet, minute)
        billed += 1

    session.actual_duration_seconds = elapsed
    session.save()
    return billed, charged, False


# ---------------------------------------------------------------------------
# Lifecycle actions
# ---------------------------------------------------------------------------

def create_session(user: User) -> ConsultationSession:
    return ConsultationSession.objects.create(user=user, status=SessionStatus.UNASSIGNED)


@transaction.atomic
def assign_session(session_id: int, user: User, provider_id: int) -> ConsultationSession:
    session = _lock_session(session_id)
    _require_owner(session, user)
    target = next_status(session.status, "assign")

    try:
        provider = User.objects.get(pk=provider_id, role=Role.PROVIDER)
    except User.DoesNotExist:
        raise DomainError("Provider not found.", code="invalid_provider")
    if provider.per_minute_rate is None:
        raise DomainError("This provider has not set a per-minute rate.", code="invalid_provider")

    session.provider = provider
    session.per_minute_cost = provider.per_minute_rate  # quoted now, frozen at start
    session.status = target
    session.save()
    return session


@transaction.atomic
def accept_session(session_id: int, user: User) -> ConsultationSession:
    session = _lock_session(session_id)
    _require_assigned_provider(session, user)
    session.status = next_status(session.status, "accept")
    session.save()
    return session


@transaction.atomic
def start_session(session_id: int, user: User) -> ConsultationSession:
    session = _lock_session(session_id)
    _require_owner(session, user)
    target = next_status(session.status, "start")

    # Lock the wallet before checking for another active session. Concurrent starts by the
    # same user therefore run one at a time.
    wallet = lock_wallet(session.user_id)

    if (
        ConsultationSession.objects.filter(user_id=user.id, status=SessionStatus.IN_PROGRESS)
        .exclude(pk=session.pk)
        .exists()
    ):
        raise ActiveSessionExists("You already have an active session in progress.")

    required = settings.SESSION_MIN_BALANCE_MINUTES * session.per_minute_cost
    if wallet.balance < required:
        raise InsufficientBalance(
            f"Insufficient balance to start. Need at least {required} "
            f"({settings.SESSION_MIN_BALANCE_MINUTES} minutes at {session.per_minute_cost}/min), "
            f"have {wallet.balance}."
        )

    session.status = target
    session.started_at = timezone.now()
    try:
        with transaction.atomic():
            session.save()
    except IntegrityError:
        raise ActiveSessionExists("You already have an active session in progress.")
    return session


@transaction.atomic
def bill_session(session_id: int) -> BillingResult:
    """Charge any minutes that have become due. Safe to call repeatedly."""
    session = _lock_session(session_id)
    next_status(session.status, "bill")  # only in_progress sessions can be billed
    wallet = lock_wallet(session.user_id)
    now = timezone.now()

    billed, charged, _ = _settle_due_minutes(session, wallet, now)
    return BillingResult(session=session, newly_billed_minutes=billed, amount_charged=charged)


@transaction.atomic
def end_session(session_id: int, user: User) -> ConsultationSession:
    """End a call on request from its user or its provider.

    Unbilled due minutes are charged first. If the wallet cannot cover them, the session
    ends as a system end (insufficient balance) instead.
    """
    session = _lock_session(session_id)
    _require_participant(session, user)
    next_status(session.status, "end")  # validates in_progress
    wallet = lock_wallet(session.user_id)
    now = timezone.now()

    _, _, ended_by_system = _settle_due_minutes(session, wallet, now)
    if ended_by_system:
        return session

    session.status = SessionStatus.COMPLETED
    session.ended_at = now
    session.ended_by = EndedBy.USER if user.id == session.user_id else EndedBy.PROVIDER
    session.end_reason = (
        "Ended by user" if session.ended_by == EndedBy.USER else "Ended by provider"
    )
    session.save()
    return session


@transaction.atomic
def cancel_session(session_id: int, user: User) -> ConsultationSession:
    session = _lock_session(session_id)
    _require_participant(session, user)
    session.status = next_status(session.status, "cancel")
    is_owner = user.id == session.user_id
    session.ended_by = EndedBy.USER if is_owner else EndedBy.PROVIDER
    session.end_reason = "Cancelled by user" if is_owner else "Cancelled by provider"
    session.ended_at = timezone.now()
    session.save()
    return session
