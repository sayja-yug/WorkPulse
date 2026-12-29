"""Reusable mixins for tenant-scoped views."""
from rest_framework import status
from rest_framework.response import Response

from common.query import PageQuery, validated_query
from common.permissions import IsBusinessMember, TenantAccessPermission


class TenantQuerySetMixin:
    """Automatically filter querysets by the current business.

    All tenant-scoped viewsets should use this mixin.
    """

    def get_queryset(self):
        qs = super().get_queryset()
        business = getattr(self.request, 'business', None)
        return qs.filter(business=business) if business else qs.none()


class TenantCreateMixin:
    def perform_create(self, serializer):
        serializer.save(business=self.request.business)


class TenantViewSetMixin(TenantQuerySetMixin, TenantCreateMixin):
    """Combined tenant mixin for standard viewsets."""

    def get_permissions(self):
        permissions = super().get_permissions()
        permissions.append(IsBusinessMember())
        permissions.append(TenantAccessPermission())
        return permissions


class SuccessResponseMixin:
    """Wrap successful responses in a consistent format."""

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if (
            isinstance(response, Response)
            and status.is_success(response.status_code)
            and response.status_code not in (204, 205)
            and not (isinstance(response.data, dict) and ('success' in response.data or 'results' in response.data))
        ):
            response.data = {'success': True, 'data': response.data}
        return response


class PrivateResponseMixin:
    def finalize_response(self, *args, **kwargs):
        response = super().finalize_response(*args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        return response


class PrivateListMixin(PrivateResponseMixin):
    def list(self, request, *args, **kwargs):
        validated_query(request, PageQuery)
        return super().list(request, *args, **kwargs)
