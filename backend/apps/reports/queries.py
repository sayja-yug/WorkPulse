"""Validated filters for dashboard and attendance reports."""
from rest_framework import serializers

from common.pagination import SmallResultsSetPagination
from common.query import PageQuery


class ReportPage(PageQuery):
    branch = serializers.UUIDField(required=False)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=SmallResultsSetPagination.max_page_size,
        default=SmallResultsSetPagination.page_size,
    )


class DateRange(serializers.Serializer):
    branch = serializers.UUIDField(required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs.get('date_from') and attrs.get('date_to') and attrs['date_from'] > attrs['date_to']:
            raise serializers.ValidationError({'date_to': 'Choose an end date on or after the start date.'})
        return attrs


class PunchQuery(DateRange, ReportPage):
    download = serializers.ChoiceField(choices=['csv'], required=False)


class WorkforceQuery(ReportPage):
    group = serializers.ChoiceField(choices=['active', 'present', 'absent', 'on_leave'], default='active')


class BankQuery(ReportPage):
    branches_only = serializers.BooleanField(default=False)


class PersonalQuery(serializers.Serializer):
    include = serializers.ChoiceField(choices=['attendance'], required=False)
