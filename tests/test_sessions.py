from decimal import Decimal

from apps.consultations.models import ConsultationSession, EndedBy, SessionStatus
from apps.accounts.models import Role
from tests.base import BillingAPITestCase, make_user, money


class SessionStateMachineTests(BillingAPITestCase):

    def test_only_one_in_progress_session_per_user(self):
        self.fund(self.customer, "600.00")
        first = self.new_accepted_session()
        self.start_session(first)
        second = self.new_accepted_session()

        response = self.start(second)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "active_session_exists")
        self.assertEqual(self.get_session(second).status, SessionStatus.ACCEPTED_BY_PROVIDER)

    def test_start_requires_exactly_five_minutes_when_balance_is_just_enough(self):
        self.fund(self.customer, "250.00")  # exactly 5 x 50
        sid = self.new_accepted_session()
        self.assertEqual(self.start(sid).status_code, 200)
        self.assertEqual(self.get_session(sid).status, SessionStatus.IN_PROGRESS)

    def test_provider_cannot_create_session(self):
        self.as_user(self.provider)
        response = self.client.post("/api/sessions/")
        self.assertEqual(response.status_code, 403)

    def test_user_cannot_accept_session(self):
        sid = self.new_accepted_session()
        # Roll back to assigned so the accept endpoint is reachable, then try as the user.
        ConsultationSession.objects.filter(pk=sid).update(status=SessionStatus.ASSIGNED)
        self.as_user(self.customer)

        response = self.client.post(f"/api/sessions/{sid}/accept/")

        self.assertEqual(response.status_code, 403)

    def test_other_provider_cannot_see_or_accept_session(self):
        other_provider = make_user("other-provider", role=Role.PROVIDER, rate="30.00")
        sid = self.new_accepted_session()
        self.as_user(other_provider)

        self.assertEqual(self.client.get(f"/api/sessions/{sid}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/sessions/{sid}/accept/").status_code, 404)

    def test_provider_cannot_start_session(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.as_user(self.provider)

        response = self.client.post(f"/api/sessions/{sid}/start/")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.get_session(sid).status, SessionStatus.ACCEPTED_BY_PROVIDER)

    def test_cannot_assign_to_a_non_provider(self):
        self.as_user(self.customer)
        sid = self.client.post("/api/sessions/").data["id"]

        response = self.client.post(
            f"/api/sessions/{sid}/assign/", {"provider_id": self.customer.id}, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "invalid_provider")

    def test_cannot_start_before_provider_accepts(self):
        self.fund(self.customer, "300.00")
        self.as_user(self.customer)
        sid = self.client.post("/api/sessions/").data["id"]
        self.client.post(f"/api/sessions/{sid}/assign/", {"provider_id": self.provider.id}, format="json")

        response = self.start(sid)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "invalid_state_transition")

    def test_per_minute_cost_is_fixed_once_session_starts(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        # The provider raises their rate mid-session.
        self.as_user(self.provider)
        self.client.patch("/api/auth/me/", {"per_minute_rate": "80.00"}, format="json")
        self.as_user(self.customer)

        self.clock.advance(minutes=2)
        self.bill(sid)

        session = self.get_session(sid)
        self.assertEqual(session.per_minute_cost, Decimal("50.00"))
        self.assertEqual(self.balance_of(), Decimal("200.00"))

    def test_provider_can_end_session(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)

        self.as_user(self.provider)
        response = self.client.post(f"/api/sessions/{sid}/end/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "completed")
        self.assertEqual(response.data["ended_by"], EndedBy.PROVIDER)

    def test_user_cancel_before_start_charges_nothing(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()

        response = self.client.post(f"/api/sessions/{sid}/cancel/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "cancelled")
        self.assertEqual(self.balance_of(), Decimal("300.00"))
        self.assertEqual(self.start(sid).status_code, 400)

    def test_cannot_bill_or_end_a_completed_session(self):
        self.fund(self.customer, "300.00")
        sid = self.new_accepted_session()
        self.start_session(sid)
        self.client.post(f"/api/sessions/{sid}/end/")

        self.assertEqual(self.bill(sid).status_code, 400)
        self.assertEqual(self.client.post(f"/api/sessions/{sid}/end/").status_code, 400)

    def test_session_is_hidden_from_unrelated_users(self):
        sid = self.new_accepted_session()
        stranger = make_user("stranger")
        self.as_user(stranger)

        self.assertEqual(self.client.get(f"/api/sessions/{sid}/").status_code, 404)
        self.assertEqual(self.client.get("/api/sessions/").data, [])

    def test_participants_see_session_in_listings(self):
        sid = self.new_accepted_session()

        self.as_user(self.customer)
        self.assertEqual([s["id"] for s in self.client.get("/api/sessions/").data], [sid])
        self.as_user(self.provider)
        self.assertEqual([s["id"] for s in self.client.get("/api/sessions/").data], [sid])

    def test_provider_list_only_shows_rated_providers(self):
        self.as_user(self.customer)
        response = self.client.get("/api/providers/")
        self.assertEqual(response.status_code, 200)
        usernames = [p["username"] for p in response.data]
        self.assertIn("provider", usernames)
        self.assertEqual(money(response.data[0]["per_minute_rate"]), Decimal("50.00"))
