"""Custom pagination classes."""
from rest_framework.pagination import PageNumberPagination


class StandardResultsSetPagination(PageNumberPagination):
    """Standard pagination for list endpoints."""
    extra_properties = {}
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100

    def get_paginated_response_schema(self, schema):
        return {
            'type': 'object',
            'properties': {
                'count': {'type': 'integer'},
                'next': {'type': 'string', 'nullable': True},
                'previous': {'type': 'string', 'nullable': True},
                'results': schema,
                **self.extra_properties,
            },
        }


class SmallResultsSetPagination(PageNumberPagination):
    """Smaller page size for lightweight lists."""
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 50


class LargeResultsSetPagination(PageNumberPagination):
    """Larger page size for reporting views."""
    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 200



def optional_data_page(request, rows):
    """Preserve array responses for clients that don't request pagination."""
    from .query import PageQuery, validated_query
    validated_query(request, PageQuery)
    if 'page' not in request.query_params and 'page_size' not in request.query_params:
        return rows, {}
    paginator = StandardResultsSetPagination()
    page = paginator.paginate_queryset(rows, request)
    return page, {
        'count': paginator.page.paginator.count,
        'next': paginator.get_next_link(),
        'previous': paginator.get_previous_link(),
    }
