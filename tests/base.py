"""Shared test scaffolding: a controllable clock, user factories, and API helpers."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.wallets.models import Wallet

PASSWORD = "Str0ng-Passw0rd!"


class FakeClock:
    """Replaces django.utils.timezone.now so billing time can be advanced deterministically."""

    def __init__(self):
        self.now = timezone.now().replace(microsecond=0)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


def make_user(username, role=Role.USER, rate=None):
    kwargs = {"role": role}
    if role == Role.PROVIDER:
        kwargs["per_minute_rate"] = Decimal(str(rate))
    return User.objects.create_user(username=username, password=PASSWORD, **kwargs)


def money(value):
    """DRF renders decimals as strings; convert back for exact comparisons."""
    return Decimal(str(value))


FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class BillingAPITestCase(APITestCase):
    """Base class: controlled clock, one customer, one provider at 50.00/min."""

    def setUp(self):
        self.clock = FakeClock()
        patcher = mock.patch("django.utils.timezone.now", new=self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.customer = make_user("customer")
        self.provider = make_user("provider", role=Role.PROVIDER, rate="50.00")
        self.as_user(self.customer)

    # -- auth / state helpers -------------------------------------------------

    def as_user(self, user):
        self.client.force_authenticate(user=user)

    def balance_of(self, user=None):
        wallet, _ = Wallet.objects.get_or_create(user=user or self.customer)
        return wallet.balance

    def send_webhook(self, reference, status, secret=None):
        return self.client.post(
            "/api/wallet/recharges/webhook/",
            {"reference": reference, "status": status},
            format="json",
            headers={"X-Webhook-Secret": secret or settings.MOCK_WEBHOOK_SECRET},
        )

    def fund(self, user, amount):
        """Create a recharge through the API and complete it via a successful webhook."""
        self.as_user(user)
        created = self.client.post("/api/wallet/recharges/", {"amount": str(amount)}, format="json")
        assert created.status_code == 201, created.data
        callback = self.send_webhook(created.data["reference"], "success")
        assert callback.status_code == 200, callback.data
        return created.data["reference"]

    def new_accepted_session(self, customer=None, provider=None):
        """Create -> assign -> accept. Returns the session id; leaves the session accepted."""
        customer = customer or self.customer
        provider = provider or self.provider

        self.as_user(customer)
        created = self.client.post("/api/sessions/")
        assert created.status_code == 201, created.data
        sid = created.data["id"]

        assigned = self.client.post(
            f"/api/sessions/{sid}/assign/", {"provider_id": provider.id}, format="json"
        )
        assert assigned.status_code == 200, assigned.data

        self.as_user(provider)
        accepted = self.client.post(f"/api/sessions/{sid}/accept/")
        assert accepted.status_code == 200, accepted.data
        self.as_user(customer)
        return sid

    def start(self, sid):
        self.as_user(self.customer)
        return self.client.post(f"/api/sessions/{sid}/start/")

    def start_session(self, sid):
        response = self.start(sid)
        assert response.status_code == 200, response.data
        return response

    def bill(self, sid, user=None):
        self.as_user(user or self.customer)
        return self.client.post(f"/api/sessions/{sid}/bill/")

    def get_session(self, sid):
        from apps.consultations.models import ConsultationSession

        return ConsultationSession.objects.get(pk=sid)
