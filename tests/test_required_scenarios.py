"""The six scenarios required by the assignment brief, one test each."""
from decimal import Decimal

from apps.consultations.models import EndedBy, SessionStatus
from apps.wallets.models import RechargeStatus, RechargeTransaction, WalletTransaction, WalletTransactionType
from tests.base import BillingAPITestCase, money


class RequiredScenarioTests(BillingAPITestCase):

    # 1. Insufficient balance: less than 5 minutes of balance cannot start a session.
    def test_1_insufficient_balance_cannot_start_session(self):
        self.fund(self.customer, "240.00")  # 4.8 minutes at 50/min
        sid = self.new_accepted_session()

        response = self.start(sid)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "insufficient_balance")
        self.assertEqual(self.get_session(sid).status, SessionStatus.ACCEPTED_BY_PROVIDER)
        self.assertEqual(self.balance_of(), Decimal("240.00"))

    # 2. Happy path: recharge -> create -> accept -> start -> bill 2 minutes -> end.
    def test_2_happy_path_bills_two_minutes_and_ends(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=2)
        billed = self.bill(sid)
        self.assertEqual(billed.status_code, 200)
        self.assertEqual(billed.data["newly_billed_minutes"], 2)
        self.assertEqual(money(billed.data["amount_charged"]), Decimal("100.00"))
        self.assertEqual(self.balance_of(), Decimal("200.00"))

        ended = self.client.post(f"/api/sessions/{sid}/end/")
        self.assertEqual(ended.status_code, 200)
        self.assertEqual(ended.data["status"], "completed")
        self.assertEqual(ended.data["ended_by"], "user")
        self.assertEqual(ended.data["billed_minutes"], 2)
        self.assertEqual(money(ended.data["total_billed_amount"]), Decimal("100.00"))

        self.assertEqual(self.balance_of(), Decimal("200.00"))
        debits = WalletTransaction.objects.filter(
            wallet__user=self.customer, tx_type=WalletTransactionType.SESSION_BILLING
        )
        self.assertEqual(debits.count(), 2)
        self.assertEqual(sum(tx.amount for tx in debits), Decimal("100.00"))

    # 3. Balance runs out: the session ends automatically, the wallet stays non-negative,
    #    and the ending reason is recorded.
    def test_3_balance_runs_out_ends_session_automatically(self):
        self.fund(self.customer, "290.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=5)
        self.assertEqual(self.bill(sid).data["newly_billed_minutes"], 5)
        self.assertEqual(self.balance_of(), Decimal("40.00"))

        # Minute 6 is due but only 40 is left, so the session must end.
        self.clock.advance(minutes=1)
        response = self.bill(sid)

        self.assertEqual(response.status_code, 200)
        session = self.get_session(sid)
        self.assertEqual(session.status, SessionStatus.COMPLETED)
        self.assertEqual(session.ended_by, EndedBy.SYSTEM)
        self.assertEqual(session.end_reason, "Insufficient Balance")
        self.assertEqual(session.billed_minutes, 5)
        self.assertEqual(session.actual_duration_seconds, 360)
        self.assertGreaterEqual(self.balance_of(), Decimal("0"))
        self.assertEqual(self.balance_of(), Decimal("40.00"))

    # 4. Invalid state transition: ending a session before it has started returns 400.
    def test_4_invalid_transition_returns_400(self):
        sid = self.new_accepted_session()

        response = self.client.post(f"/api/sessions/{sid}/end/")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "invalid_state_transition")
        self.assertEqual(self.get_session(sid).status, SessionStatus.ACCEPTED_BY_PROVIDER)

    # 5. Duplicate recharge callback: the same successful callback processed twice credits once.
    def test_5_duplicate_recharge_callback_credits_wallet_once(self):
        self.as_user(self.customer)
        created = self.client.post("/api/wallet/recharges/", {"amount": "500.00"}, format="json")
        reference = created.data["reference"]

        first = self.send_webhook(reference, "success")
        second = self.send_webhook(reference, "success")

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.data["already_processed"])
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["already_processed"])
        self.assertEqual(self.balance_of(), Decimal("500.00"))
        self.assertEqual(
            WalletTransaction.objects.filter(reference=reference).count(), 1
        )
        self.assertEqual(
            RechargeTransaction.objects.get(reference=reference).status, RechargeStatus.SUCCESS
        )

    # 6. Duplicate billing: triggering billing repeatedly for the same minute never double-charges.
    def test_6_duplicate_billing_does_not_double_charge(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=2)
        self.assertEqual(self.bill(sid).data["newly_billed_minutes"], 2)
        self.assertEqual(self.bill(sid).data["newly_billed_minutes"], 0)
        self.assertEqual(self.bill(sid).data["newly_billed_minutes"], 0)

        self.clock.advance(seconds=30)  # still inside minute 3's window, not yet due
        self.assertEqual(self.bill(sid).data["newly_billed_minutes"], 0)

        self.assertEqual(self.balance_of(), Decimal("200.00"))
        self.assertEqual(self.get_session(sid).billed_minutes, 2)
        self.assertEqual(self.get_session(sid).billing_records.count(), 2)
