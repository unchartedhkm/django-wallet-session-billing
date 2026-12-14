"""Wallet operations. All money movement happens here, inside database transactions.

Locking rule used across the project: lock a session first, then its wallet.
Locking in one consistent order prevents deadlocks.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.common.exceptions import DomainError, InsufficientBalance, NotFoundError
from apps.wallets.models import (
    RechargeStatus,
    RechargeTransaction,
    Wallet,
    WalletTransaction,
    WalletTransactionType,
)


def get_or_create_wallet(user):
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


def lock_wallet(user_id):
    """Return the user's wallet row locked with SELECT ... FOR UPDATE (creating it if missing)."""
    Wallet.objects.get_or_create(user_id=user_id)
    return Wallet.objects.select_for_update().get(user_id=user_id)


def apply_balance_change(wallet, delta, tx_type, reference):
    """Move money on a locked wallet and append a ledger row.

    `delta` is signed: positive credits, negative debits. Raises InsufficientBalance
    rather than let the balance go negative.
    """
    before = wallet.balance
    after = before + delta
    if after < 0:
        raise InsufficientBalance("Insufficient wallet balance.")
    wallet.balance = after
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        tx_type=tx_type,
        amount=abs(delta),
        balance_before=before,
        balance_after=after,
        reference=reference,
    )


def create_recharge(user, amount: Decimal) -> RechargeTransaction:
    return RechargeTransaction.objects.create(user=user, amount=amount)


@transaction.atomic
def process_recharge_callback(reference: str, status: str):
    """Apply a mock payment callback. Safe to call any number of times.

    Returns (recharge, already_processed). The wallet is credited only on the first
    transition from `pending` to `success`.
    """
    try:
        recharge = RechargeTransaction.objects.select_for_update().get(reference=reference)
    except RechargeTransaction.DoesNotExist:
        raise NotFoundError("Unknown recharge reference.")

    if recharge.status == status:
        # Same callback again (duplicate delivery): acknowledge without side effects.
        return recharge, True

    if recharge.status != RechargeStatus.PENDING:
        raise DomainError(
            f"Recharge is already '{recharge.status}'; conflicting callback '{status}' rejected.",
            code="conflicting_callback",
        )

    recharge.status = status
    recharge.completed_at = timezone.now()

    if status == RechargeStatus.SUCCESS:
        wallet = lock_wallet(recharge.user_id)
        apply_balance_change(
            wallet,
            recharge.amount,
            WalletTransactionType.RECHARGE,
            reference=recharge.reference,
        )

    recharge.save(update_fields=["status", "completed_at", "updated_at"])
    return recharge, False
