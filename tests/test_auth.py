from decimal import Decimal

from django.test import override_settings
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from tests.base import FAST_HASHERS, PASSWORD, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuthTests(APITestCase):

    def test_register_customer_creates_wallet(self):
        response = self.client.post(
            "/api/auth/register/",
            {"username": "new-user", "password": PASSWORD, "role": "USER"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="new-user")
        self.assertEqual(user.role, Role.USER)
        self.assertTrue(hasattr(user, "wallet"))

    def test_register_provider_requires_rate(self):
        response = self.client.post(
            "/api/auth/register/",
            {"username": "doc", "password": PASSWORD, "role": "PROVIDER"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("per_minute_rate", response.data)

    def test_register_user_cannot_have_rate(self):
        response = self.client.post(
            "/api/auth/register/",
            {"username": "u2", "password": PASSWORD, "role": "USER", "per_minute_rate": "10.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_register_provider_with_rate(self):
        response = self.client.post(
            "/api/auth/register/",
            {"username": "doc2", "password": PASSWORD, "role": "PROVIDER", "per_minute_rate": "42.50"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.get(username="doc2").per_minute_rate, Decimal("42.50"))

    def test_jwt_login_and_authenticated_wallet_access(self):
        make_user("jwt-user")

        token = self.client.post(
            "/api/auth/token/", {"username": "jwt-user", "password": PASSWORD}, format="json"
        )
        self.assertEqual(token.status_code, 200)

        response = self.client.get(
            "/api/wallet/", HTTP_AUTHORIZATION=f"Bearer {token.data['access']}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["balance"], "0.00")

    def test_protected_endpoints_require_authentication(self):
        self.assertEqual(self.client.get("/api/wallet/").status_code, 401)
        self.assertEqual(self.client.get("/api/sessions/").status_code, 401)

    def test_bad_password_is_rejected(self):
        make_user("someone")
        response = self.client.post(
            "/api/auth/token/", {"username": "someone", "password": "wrong"}, format="json"
        )
        self.assertEqual(response.status_code, 401)
