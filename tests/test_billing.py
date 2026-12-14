from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.db import IntegrityError, transaction

from apps.consultations.models import EndedBy, SessionBillingRecord, SessionStatus
from apps.consultations.services import bill_session
from apps.wallets.models import WalletTransaction, WalletTransactionType
from tests.base import BillingAPITestCase


class PerMinuteBillingTests(BillingAPITestCase):

    def test_partial_minute_is_not_billed(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(seconds=59)
        response = self.bill(sid)

        self.assertEqual(response.data["newly_billed_minutes"], 0)
        self.assertEqual(self.balance_of(), Decimal("300.00"))

    def test_end_settles_all_due_minutes_then_completes(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=3, seconds=10)  # no billing call in between
        response = self.client.post(f"/api/sessions/{sid}/end/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "completed")
        self.assertEqual(response.data["billed_minutes"], 3)
        self.assertEqual(Decimal(response.data["total_billed_amount"]), Decimal("150.00"))
        self.assertEqual(response.data["actual_duration_seconds"], 190)
        self.assertEqual(self.balance_of(), Decimal("150.00"))

    def test_unpayable_minute_during_end_ends_session_as_system(self):
        self.fund(self.customer, "290.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=6)  # minute 6 is due, but only 40 is left
        response = self.client.post(f"/api/sessions/{sid}/end/")

        self.assertEqual(response.data["status"], "completed")
        self.assertEqual(response.data["ended_by"], EndedBy.SYSTEM)
        self.assertEqual(response.data["billed_minutes"], 5)
        self.assertEqual(self.balance_of(), Decimal("40.00"))

    def test_exact_balance_for_last_minute_then_system_end(self):
        self.fund(self.customer, "250.00")  # exactly five minutes
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=6)
        self.bill(sid)

        session = self.get_session(sid)
        self.assertEqual(session.status, SessionStatus.COMPLETED)
        self.assertEqual(session.billed_minutes, 5)
        self.assertEqual(self.balance_of(), Decimal("0.00"))

    def test_scheduled_billing_command_ends_broke_sessions(self):
        self.fund(self.customer, "290.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=6)
        out = StringIO()
        call_command("bill_active_sessions", stdout=out)

        session = self.get_session(sid)
        self.assertEqual(session.status, SessionStatus.COMPLETED)
        self.assertEqual(session.ended_by, EndedBy.SYSTEM)
        self.assertEqual(self.balance_of(), Decimal("40.00"))
        self.assertIn("ended 1 session(s)", out.getvalue())

    def test_scheduled_billing_command_is_idempotent(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=2)
        call_command("bill_active_sessions", stdout=StringIO())
        call_command("bill_active_sessions", stdout=StringIO())

        self.assertEqual(self.get_session(sid).billed_minutes, 2)
        self.assertEqual(self.balance_of(), Decimal("200.00"))

    def test_billing_service_direct_call_is_idempotent(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.clock.advance(minutes=1)
        first = bill_session(sid)
        second = bill_session(sid)

        self.assertEqual(first.newly_billed_minutes, 1)
        self.assertEqual(second.newly_billed_minutes, 0)
        self.assertEqual(self.balance_of(), Decimal("250.00"))

    def test_database_rejects_duplicate_minute_record(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)
        self.clock.advance(minutes=1)
        self.bill(sid)

        # Bypass the service and try to insert a second charge for minute 1 directly.
        extra_tx = WalletTransaction.objects.create(
            wallet=self.customer.wallet,
            tx_type=WalletTransactionType.SESSION_BILLING,
            amount=Decimal("50.00"),
            balance_before=Decimal("250.00"),
            balance_after=Decimal("200.00"),
            reference="dup-check",
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionBillingRecord.objects.create(
                session_id=sid,
                minute_number=1,
                amount=Decimal("50.00"),
                wallet_transaction=extra_tx,
            )
