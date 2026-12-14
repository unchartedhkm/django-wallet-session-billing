from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCustomer, IsProvider
from apps.consultations import services
from apps.consultations.models import ConsultationSession
from apps.consultations.serializers import (
    AssignSessionSerializer,
    BillingResultSerializer,
    SessionSerializer,
)


def visible_sessions(user):
    """Sessions a user participates in. Anyone else gets a 404."""
    return ConsultationSession.objects.filter(Q(user=user) | Q(provider=user))


class SessionListCreateView(generics.ListCreateAPIView):
    serializer_class = SessionSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsCustomer()]
        return [IsAuthenticated()]

    def get_queryset(self):
        return visible_sessions(self.request.user)

    def create(self, request, *args, **kwargs):
        session = services.create_session(request.user)
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)


class SessionDetailView(generics.RetrieveAPIView):
    serializer_class = SessionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return visible_sessions(self.request.user)


class SessionActionMixin:
    """Load a session the requester participates in, or return 404."""

    def get_session(self, pk):
        return get_object_or_404(visible_sessions(self.request.user), pk=pk)


class SessionAssignView(SessionActionMixin, APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request, pk):
        session = self.get_session(pk)
        body = AssignSessionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        session = services.assign_session(session.pk, request.user, body.validated_data["provider_id"])
        return Response(SessionSerializer(session).data)


class SessionAcceptView(SessionActionMixin, APIView):
    permission_classes = [IsAuthenticated, IsProvider]

    def post(self, request, pk):
        session = self.get_session(pk)
        session = services.accept_session(session.pk, request.user)
        return Response(SessionSerializer(session).data)


class SessionStartView(SessionActionMixin, APIView):
    permission_classes = [IsAuthenticated, IsCustomer]

    def post(self, request, pk):
        session = self.get_session(pk)
        session = services.start_session(session.pk, request.user)
        return Response(SessionSerializer(session).data)


class SessionBillView(SessionActionMixin, APIView):
    """Trigger billing for any minutes that have become due. Idempotent within a minute."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        session = self.get_session(pk)
        result = services.bill_session(session.pk)
        return Response(
            BillingResultSerializer(
                {
                    "session": result.session,
                    "newly_billed_minutes": result.newly_billed_minutes,
                    "amount_charged": result.amount_charged,
                }
            ).data
        )


class SessionEndView(SessionActionMixin, APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        session = self.get_session(pk)
        session = services.end_session(session.pk, request.user)
        return Response(SessionSerializer(session).data)


class SessionCancelView(SessionActionMixin, APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        session = self.get_session(pk)
        session = services.cancel_session(session.pk, request.user)
        return Response(SessionSerializer(session).data)
