"""Validated query parameters shared by v1 endpoints."""
from calendar import monthrange
from datetime import date

from rest_framework import serializers

from .pagination import StandardResultsSetPagination


class MonthQuery(serializers.Serializer):
    month = serializers.RegexField(
        r'^[0-9]{4}-(0[1-9]|1[0-2])$', required=False, trim_whitespace=False,
        help_text='Calendar month (YYYY-MM) in the business timezone.',
        error_messages={'invalid': 'Use a valid month in YYYY-MM format.'},
    )

    def validate_month(self, value):
        try:
            return date.fromisoformat(value + '-01')
        except ValueError:
            raise serializers.ValidationError('Use a valid month in YYYY-MM format.')


class PageQuery(serializers.Serializer):
    page = serializers.RegexField(
        r'^(last|[1-9][0-9]{0,17})$', required=False, trim_whitespace=False,
        error_messages={'invalid': 'Use a positive page number or last.'},
    )
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=StandardResultsSetPagination.max_page_size,
        default=StandardResultsSetPagination.page_size,
    )

    def validate_page_size(self, value):
        # DRF IntegerField also accepts "2.0", which the paginator silently ignores.
        if not str(self.initial_data.get('page_size', value)).isdecimal():
            raise serializers.ValidationError('Use a whole number for page size.')
        return value


class LedgerQuery(MonthQuery, PageQuery):
    pass


def validated_query(request, query_class):
    params = request.query_params
    query = query_class(data=params.dict() if hasattr(params, 'dict') else params)
    query.is_valid(raise_exception=True)
    return query.validated_data


def filter_month(rows, field, first):
    if first is None:
        return rows
    last = first.replace(day=monthrange(first.year, first.month)[1])
    return rows.filter(**{f'{field}__range': (first, last)})
