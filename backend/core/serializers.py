import re
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from accounts.serializers import SimpleUserSerializer
from .models import Appointment, Category, PriceRule, Review, Service, TimeSlot
from .utils import default_price_for_service

COURT_SERVICE_PATTERN = re.compile(r'суд|представительств', re.IGNORECASE)


class CategorySerializer(serializers.ModelSerializer):
    lawyers_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ('id', 'name', 'keywords', 'base_success_rate', 'required_docs', 'lawyers_count')
        read_only_fields = ('id', 'lawyers_count')

    def get_lawyers_count(self, obj):
        primary = obj.lawyers.filter(is_lawyer=True, diploma_status='approved')
        extra = obj.multi_lawyers.filter(is_lawyer=True, diploma_status='approved')
        return (primary | extra).distinct().count()

    def validate_keywords(self, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(',') if item.strip()]
        return value

    def validate_required_docs(self, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(',') if item.strip()]
        return value


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ('id', 'name', 'duration_minutes')
        read_only_fields = ('id',)

    def validate_duration_minutes(self, value):
        if value <= 0:
            raise serializers.ValidationError('Длительность услуги должна быть больше нуля.')
        return value


class PriceRuleSerializer(serializers.ModelSerializer):
    category_name = serializers.ReadOnlyField(source='category.name')
    service_name = serializers.ReadOnlyField(source='service.name')

    class Meta:
        model = PriceRule
        fields = ('id', 'category', 'service', 'base_rate', 'category_name', 'service_name')
        read_only_fields = ('id',)

    def validate_base_rate(self, value):
        if value <= 0:
            raise serializers.ValidationError('Стоимость должна быть больше нуля.')
        return value


class TimeSlotSerializer(serializers.ModelSerializer):
    lawyer_username = serializers.ReadOnlyField(source='lawyer.username')
    service_name = serializers.ReadOnlyField(source='service.name')
    price = serializers.SerializerMethodField()
    is_past = serializers.SerializerMethodField()

    class Meta:
        model = TimeSlot
        fields = (
            'id', 'lawyer', 'service', 'start_time', 'end_time',
            'is_booked', 'is_past', 'lawyer_username', 'service_name', 'price',
        )
        read_only_fields = (
            'id', 'lawyer', 'is_booked', 'is_past', 'lawyer_username', 'service_name', 'price',
        )

    def get_price(self, obj):
        if not obj.lawyer.category_id:
            return default_price_for_service(obj.service)
        rule = PriceRule.objects.filter(
            category=obj.lawyer.category, service=obj.service
        ).first()
        return rule.base_rate if rule else default_price_for_service(obj.service)

    def get_is_past(self, obj):
        # «Просроченность» не хранится в базе: она вычисляется при выдаче,
        # поэтому статус слота всегда актуален без фоновых задач.
        return obj.end_time < timezone.now()

    def validate(self, attrs):
        """Длительность слота равна длительности услуги, слот в будущем,
        интервалы одного юриста не пересекаются."""
        start_time = attrs.get('start_time', getattr(self.instance, 'start_time', None))
        end_time = attrs.get('end_time', getattr(self.instance, 'end_time', None))
        service = attrs.get('service', getattr(self.instance, 'service', None))

        if start_time and end_time:
            if end_time <= start_time:
                raise serializers.ValidationError({
                    'end_time': 'Время окончания должно быть позже времени начала.'
                })
            if start_time < timezone.now():
                raise serializers.ValidationError({
                    'start_time': 'Нельзя создавать слот на прошедшее время.'
                })

        if start_time and end_time and service:
            duration = end_time - start_time
            expected = timedelta(minutes=service.duration_minutes)
            if duration != expected:
                raise serializers.ValidationError({
                    'end_time': (
                        f"Длительность слота ({int(duration.total_seconds() // 60)} мин) "
                        f"должна совпадать с длительностью услуги «{service.name}» "
                        f"({service.duration_minutes} мин)."
                    )
                })

        request = self.context.get('request')
        lawyer = getattr(self.instance, 'lawyer', None) or (request.user if request else None)
        if lawyer and start_time and end_time:
            overlap = TimeSlot.objects.filter(
                lawyer=lawyer, start_time__lt=end_time, end_time__gt=start_time
            ).select_related('service')
            if self.instance:
                overlap = overlap.exclude(pk=self.instance.pk)
            conflict = overlap.order_by('start_time').first()
            if conflict:
                local_start = timezone.localtime(conflict.start_time)
                local_end = timezone.localtime(conflict.end_time)
                raise serializers.ValidationError({
                    'start_time': (
                        'Этот интервал пересекается со слотом '
                        f'{local_start:%d.%m.%Y %H:%M}–{local_end:%H:%M} '
                        f'(«{conflict.service.name}»). Выберите другое время.'
                    )
                })
        return attrs


class ReviewSerializer(serializers.ModelSerializer):
    client_username = serializers.ReadOnlyField(source='client.username')

    class Meta:
        model = Review
        fields = ('id', 'rating', 'comment', 'created_at', 'client_username')
        read_only_fields = ('id', 'created_at', 'client_username')

    def validate_rating(self, value):
        if not isinstance(value, int) or not 1 <= value <= 5:
            raise serializers.ValidationError('Оценка — целое число от 1 до 5.')
        return value


class AppointmentSerializer(serializers.ModelSerializer):
    client_username = serializers.ReadOnlyField(source='client.username')
    lawyer_username = serializers.ReadOnlyField(source='lawyer.username')
    service_name = serializers.ReadOnlyField(source='service.name')
    slot_start_time = serializers.ReadOnlyField(source='slot.start_time')
    slot_end_time = serializers.ReadOnlyField(source='slot.end_time')
    is_court_case = serializers.SerializerMethodField()
    review = ReviewSerializer(read_only=True)
    outcome_document_url = serializers.SerializerMethodField()
    outcome_verified_by_username = serializers.ReadOnlyField(
        source='outcome_verified_by.username'
    )

    class Meta:
        model = Appointment
        fields = (
            'id', 'client', 'lawyer', 'service', 'slot', 'status',
            'estimated_price', 'predicted_success', 'first_response_at', 'outcome',
            'outcome_confirmed_by_client', 'is_court_case', 'cancellation_reason',
            'status_history', 'created_at', 'client_username', 'lawyer_username',
            'service_name', 'slot_start_time', 'slot_end_time', 'review',
            'outcome_document', 'outcome_document_url', 'outcome_verified',
            'outcome_verified_by', 'outcome_verified_by_username',
            'outcome_verified_at', 'outcome_verification_note',
        )
        read_only_fields = (
            'id', 'client', 'lawyer', 'slot', 'created_at', 'is_court_case',
            'client_username', 'lawyer_username', 'service_name',
            'slot_start_time', 'slot_end_time',
            'outcome', 'first_response_at', 'outcome_confirmed_by_client',
            'estimated_price', 'predicted_success', 'cancellation_reason',
            'status_history', 'outcome_document_url', 'outcome_verified',
            'outcome_verified_by', 'outcome_verified_by_username',
            'outcome_verified_at', 'outcome_verification_note',
        )

    def get_is_court_case(self, obj):
        return bool(obj.service and COURT_SERVICE_PATTERN.search(obj.service.name or ''))

    def get_outcome_document_url(self, obj):
        if not obj.outcome_document:
            return None
        request = self.context.get('request')
        url = obj.outcome_document.url
        return request.build_absolute_uri(url) if request else url
