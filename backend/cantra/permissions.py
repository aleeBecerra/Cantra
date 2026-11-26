from rest_framework.permissions import BasePermission, SAFE_METHODS

from .services import ADMIN_GROUP, STAFF_GROUP, user_has_role


class CantraPermission(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser or user_has_role(user, ADMIN_GROUP):
            return True

        action = getattr(view, 'action', None)
        if action in {'list', 'retrieve', 'today', 'execute', 'history'}:
            return user_has_role(user, STAFF_GROUP)
        if action == 'partial_update' and getattr(view, 'basename', '') == 'activities':
            return False
        return False


class AdminOnly(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and (user.is_superuser or user_has_role(user, ADMIN_GROUP))
        )


class CantraAuthenticated(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and (
                user.is_superuser
                or user_has_role(user, ADMIN_GROUP)
                or user_has_role(user, STAFF_GROUP)
            )
        )


class AuthenticatedReadOnly(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if not (
            user.is_superuser
            or user_has_role(user, ADMIN_GROUP)
            or user_has_role(user, STAFF_GROUP)
        ):
            return False
        return request.method in SAFE_METHODS or user.is_superuser or user_has_role(
            user, ADMIN_GROUP
        )
