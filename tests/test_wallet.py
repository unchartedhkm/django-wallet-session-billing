from decimal import Decimal

from apps.accounts.models import Role
from apps.wallets.models import RechargeStatus, RechargeTransaction, WalletTransaction
from apps.wallets.services import apply_balance_change
from apps.common.exceptions import InsufficientBalance
from apps.wallets.models import WalletTransactionType
from tests.base import BillingAPITestCase, make_user, money


class WalletTests(BillingAPITestCase):

    def test_new_wallet_starts_at_zero(self):
        response = self.client.get("/api/wallet/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(money(response.data["balance"]), Decimal("0"))

    def test_recharge_is_pending_until_callback_arrives(self):
        response = self.client.post("/api/wallet/recharges/", {"amount": "150.00"}, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], RechargeStatus.PENDING)
        self.assertTrue(response.data["reference"])
        self.assertEqual(self.balance_of(), Decimal("0"))

        self.send_webhook(response.data["reference"], "success")
        self.assertEqual(self.balance_of(), Decimal("150.00"))

    def test_failed_callback_does_not_credit_wallet(self):
        created = self.client.post("/api/wallet/recharges/", {"amount": "100.00"}, format="json")

        response = self.send_webhook(created.data["reference"], "failed")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], RechargeStatus.FAILED)
        self.assertEqual(self.balance_of(), Decimal("0"))

    def test_conflicting_callback_after_success_is_rejected(self):
        created = self.client.post("/api/wallet/recharges/", {"amount": "100.00"}, format="json")
        self.send_webhook(created.data["reference"], "success")

        response = self.send_webhook(created.data["reference"], "failed")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "conflicting_callback")
        self.assertEqual(self.balance_of(), Decimal("100.00"))
        self.assertEqual(
            RechargeTransaction.objects.get(reference=created.data["reference"]).status,
            RechargeStatus.SUCCESS,
        )

    def test_webhook_rejects_wrong_secret(self):
        created = self.client.post("/api/wallet/recharges/", {"amount": "100.00"}, format="json")

        response = self.send_webhook(created.data["reference"], "success", secret="wrong")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.balance_of(), Decimal("0"))

    def test_webhook_unknown_reference_returns_404(self):
        response = self.send_webhook("rch_does_not_exist", "success")
        self.assertEqual(response.status_code, 404)

    def test_webhook_rejects_unknown_status(self):
        created = self.client.post("/api/wallet/recharges/", {"amount": "100.00"}, format="json")
        response = self.send_webhook(created.data["reference"], "pending")
        self.assertEqual(response.status_code, 400)

    def test_recharge_amount_must_be_positive(self):
        for amount in ["0", "-5.00"]:
            response = self.client.post("/api/wallet/recharges/", {"amount": amount}, format="json")
            self.assertEqual(response.status_code, 400, amount)

    def test_provider_cannot_recharge(self):
        self.as_user(self.provider)
        response = self.client.post("/api/wallet/recharges/", {"amount": "100.00"}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_transaction_ledger_lists_recharge(self):
        self.fund(self.customer, "75.00")
        self.as_user(self.customer)

        response = self.client.get("/api/wallet/transactions/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        entry = response.data[0]
        self.assertEqual(entry["tx_type"], WalletTransactionType.RECHARGE)
        self.assertEqual(money(entry["balance_before"]), Decimal("0"))
        self.assertEqual(money(entry["balance_after"]), Decimal("75.00"))

    def test_wallet_never_goes_negative(self):
        self.fund(self.customer, "30.00")
        wallet = self.customer.wallet
        with self.assertRaises(InsufficientBalance):
            apply_balance_change(
                wallet, Decimal("-50.00"), WalletTransactionType.SESSION_BILLING, reference="x-1"
            )
        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("30.00"))
        self.assertFalse(WalletTransaction.objects.filter(reference="x-1").exists())

    def test_wallet_routes_are_customer_only(self):
        provider = make_user("another-provider", role=Role.PROVIDER, rate="10.00")
        self.as_user(provider)
        self.assertEqual(self.client.get("/api/wallet/").status_code, 403)
