from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.accounts.serializers import MeSerializer, ProviderListSerializer, RegisterSerializer
from apps.wallets.services import get_or_create_wallet


class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if user.role == Role.USER:
            get_or_create_wallet(user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class ProviderListView(generics.ListAPIView):
    """Providers that have a rate set, so customers can choose one to assign."""

    serializer_class = ProviderListSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return User.objects.filter(role=Role.PROVIDER, per_minute_rate__isnull=False).order_by("id")
