from rest_framework.permissions import BasePermission

from apps.accounts.models import Role


class IsCustomer(BasePermission):
    message = "Only users with the USER role can perform this action."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == Role.USER)


class IsProvider(BasePermission):
    message = "Only users with the PROVIDER role can perform this action."

    def has_permission(self, request, view):
        return bool(
            request.user and request.user.is_authenticated and request.user.role == Role.PROVIDER
        )
