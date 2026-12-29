from rest_framework import serializers
from .models import Notification, NotificationPreference


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = '__all__'
        read_only_fields = ['id', 'user', 'business', 'created_at', 'updated_at']


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationPreference
        fields = '__all__'
        read_only_fields = ['id', 'user', 'business', 'created_at', 'updated_at']
        validators = []

    def validate_event_type(self, value):
        return value.strip().upper()

    def validate(self, attrs):
        request = self.context['request']
        event = attrs.get('event_type', getattr(self.instance, 'event_type', None))
        channel = attrs.get('channel', getattr(self.instance, 'channel', NotificationPreference.Channel.IN_APP))
        matches = NotificationPreference.objects.filter(user=request.user, business=request.business,
                                                        channel=channel, event_type=event)
        if self.instance:
            matches = matches.exclude(pk=self.instance.pk)
        if matches.exists():
            raise serializers.ValidationError({'event_type': 'A preference already exists for this channel and event.'})
        return attrs
