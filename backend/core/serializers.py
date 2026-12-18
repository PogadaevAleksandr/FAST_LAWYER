import re
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from accounts.serializers import SimpleUserSerializer
from .documents import attachment_url
from .expiry import EXPIRED_NOTIFICATION
from .models import Appointment, Category, Review, Service, TimeSlot
from .utils import default_price_for_service

COURT_SERVICE_PATTERN = re.compile(r'суд|представительств', re.IGNORECASE)

STATUS_LABELS = {
    'pending': 'Ожидает',
    'confirmed': 'Подтверждена',
    'completed': 'Проведена',
    'cancelled': 'Отменено',
    'expired': 'Просрочена',
    'awaiting_court': 'Ожидает суда',
    'court_done': 'Суд проведён',
    'price_calculated': 'Цена рассчитана',
    'paid': 'Оплачено',
    'accepted': 'Принята',
    'in_progress': 'В работе',
    'ready': 'Готово',
    'outcome_verified': 'Исход подтверждён',
    'outcome_rejected': 'Исход отклонён',
}


def is_court_service(service):
    """Новый тип «Представительство в суде» или старая услуга-суд по названию."""
    if not service:
        return False
    if getattr(service, 'service_type', None) == 'court':
        return True
    return bool(COURT_SERVICE_PATTERN.search(service.name or ''))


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
    service_type_label = serializers.SerializerMethodField()
    category_name = serializers.ReadOnlyField(source='category.name')

    class Meta:
        model = Service
        fields = (
            'id', 'name', 'category', 'category_name', 'duration_minutes',
            'base_price', 'service_type', 'service_type_label',
            'min_hours', 'hourly_rate', 'deadline_days',
        )
        read_only_fields = ('id', 'service_type_label', 'category_name')

    def get_service_type_label(self, obj):
        return obj.get_service_type_display()

    def validate_duration_minutes(self, value):
        if value <= 0:
            raise serializers.ValidationError('Длительность услуги должна быть больше нуля.')
        return value

    def validate_base_price(self, value):
        if value <= 0:
            raise serializers.ValidationError('Стоимость должна быть больше нуля.')
        return value

    def validate(self, attrs):
        service_type = attrs.get(
            'service_type', getattr(self.instance, 'service_type', 'consultation'),
        )
        if service_type == 'court':
            min_hours = attrs.get(
                'min_hours', getattr(self.instance, 'min_hours', 0),
            )
            hourly_rate = attrs.get(
                'hourly_rate', getattr(self.instance, 'hourly_rate', 0),
            )
            if min_hours is None or min_hours <= 0:
                raise serializers.ValidationError({
                    'min_hours': 'Минимум часов должен быть больше нуля.',
                })
            if hourly_rate is None or hourly_rate <= 0:
                raise serializers.ValidationError({
                    'hourly_rate': 'Ставка за час сверх минимума должна быть больше нуля.',
                })
        if service_type == 'document':
            deadline_days = attrs.get(
                'deadline_days', getattr(self.instance, 'deadline_days', 0),
            )
            if not deadline_days or deadline_days <= 0:
                raise serializers.ValidationError({
                    'deadline_days': 'Срок исполнения должен быть больше нуля рабочих дней.',
                })
        return attrs


class TimeSlotSerializer(serializers.ModelSerializer):
    lawyer_username = serializers.ReadOnlyField(source='lawyer.username')
    service_name = serializers.ReadOnlyField(source='service.name')
    service_type = serializers.ReadOnlyField(source='service.service_type')
    price = serializers.SerializerMethodField()
    is_past = serializers.SerializerMethodField()

    class Meta:
        model = TimeSlot
        fields = (
            'id', 'lawyer', 'service', 'start_time', 'end_time',
            'is_booked', 'is_past', 'lawyer_username', 'service_name',
            'service_type', 'price',
        )
        read_only_fields = (
            'id', 'lawyer', 'is_booked', 'is_past', 'lawyer_username',
            'service_name', 'service_type', 'price',
        )
        extra_kwargs = {'end_time': {'required': False}}

    def get_price(self, obj):
        return obj.service.base_price or default_price_for_service(obj.service)

    def get_is_past(self, obj):
        # «Просроченность» не хранится в базе: она вычисляется при выдаче,
        # поэтому статус слота всегда актуален без фоновых задач.
        return obj.end_time < timezone.now()

    def validate(self, attrs):
        """Длительность слота равна длительности услуги, слот в будущем,
        интервалы одного юриста не пересекаются. end_time можно не
        передавать — он вычисляется из Service.duration_minutes."""
        start_time = attrs.get('start_time', getattr(self.instance, 'start_time', None))
        end_time = attrs.get('end_time', getattr(self.instance, 'end_time', None))
        service = attrs.get('service', getattr(self.instance, 'service', None))

        if service and getattr(service, 'service_type', 'consultation') != 'consultation':
            raise serializers.ValidationError({
                'service': 'Слоты можно создавать только для услуги «Консультация».',
            })

        if start_time and service and not end_time:
            end_time = start_time + timedelta(minutes=service.duration_minutes)
            attrs['end_time'] = end_time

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
        if request and 'lawyer' in request.data:
            try:
                sent_lawyer = int(request.data.get('lawyer'))
            except (TypeError, ValueError):
                sent_lawyer = None
            if sent_lawyer != request.user.id:
                raise serializers.ValidationError({
                    'lawyer': 'Слот можно создать и изменить только для себя.'
                })
        lawyer = getattr(self.instance, 'lawyer', None) or (request.user if request else None)
        if lawyer and start_time:
            slot_date = timezone.localtime(start_time).date()
            court_busy = Appointment.objects.filter(
                lawyer=lawyer,
                service__service_type='court',
                scheduled_date=slot_date,
            ).exclude(status__in=['cancelled', 'expired']).exists()
            if court_busy:
                raise serializers.ValidationError({
                    'start_time': (
                        'Эта дата занята судебным заседанием. '
                        'Выберите другую дату для слота.'
                    )
                })
        if lawyer and start_time and end_time:
            overlap = TimeSlot.objects.filter(
                lawyer=lawyer, is_archived=False,
                start_time__lt=end_time, end_time__gt=start_time,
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
    client_username = serializers.SerializerMethodField()
    moderation_status_label = serializers.SerializerMethodField()
    appointment = serializers.IntegerField(source='appointment_id', read_only=True)

    class Meta:
        model = Review
        fields = (
            'id', 'appointment', 'rating', 'comment', 'created_at',
            'client_username', 'is_anonymous', 'moderation_status',
            'moderation_status_label',
        )
        read_only_fields = (
            'id', 'appointment', 'created_at', 'client_username',
            'moderation_status', 'moderation_status_label',
        )

    def get_client_username(self, obj):
        if getattr(obj, 'is_anonymous', False):
            return 'Аноним'
        return getattr(obj.client, 'username', '') if obj.client_id else ''

    def get_moderation_status_label(self, obj):
        return obj.get_moderation_status_display()

    def validate_rating(self, value):
        if not isinstance(value, int) or not 1 <= value <= 5:
            raise serializers.ValidationError('Оценка — целое число от 1 до 5.')
        return value


class AppointmentSerializer(serializers.ModelSerializer):
    client_username = serializers.ReadOnlyField(source='client.username')
    lawyer_username = serializers.ReadOnlyField(source='lawyer.username')
    lawyer_full_name = serializers.SerializerMethodField()
    service_name = serializers.ReadOnlyField(source='service.name')
    service_type = serializers.ReadOnlyField(source='service.service_type')
    service_duration_minutes = serializers.ReadOnlyField(source='service.duration_minutes')
    status_label = serializers.SerializerMethodField()
    slot_start_time = serializers.SerializerMethodField()
    slot_end_time = serializers.SerializerMethodField()
    is_court_case = serializers.SerializerMethodField()
    review = ReviewSerializer(read_only=True)
    outcome_document_url = serializers.SerializerMethodField()
    outcome_verified_by_username = serializers.ReadOnlyField(
        source='outcome_verified_by.username'
    )
    notification = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    documents = serializers.SerializerMethodField()
    lawyer_rating = serializers.SerializerMethodField()
    lawyer_reviews_count = serializers.SerializerMethodField()
    review_invitation = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = (
            'id', 'client', 'lawyer', 'service', 'slot', 'status', 'status_label',
            'service_type', 'appointment_type', 'court_date', 'case_number',
            'estimated_price', 'final_price', 'worked_hours',
            'scheduled_date', 'due_date', 'task_description', 'predicted_success',
            'first_response_at', 'outcome', 'outcome_confirmed_by_client',
            'is_court_case', 'cancellation_reason', 'status_history', 'created_at',
            'client_username', 'lawyer_username', 'lawyer_full_name',
            'service_name', 'service_duration_minutes',
            'slot_start_time', 'slot_end_time', 'review',
            'outcome_document', 'outcome_document_url', 'outcome_verified',
            'outcome_verified_by', 'outcome_verified_by_username',
            'outcome_verified_at', 'outcome_verification_note', 'notification',
            'category', 'category_name', 'documents', 'change_log',
            'notifications', 'lawyer_rating', 'lawyer_reviews_count',
            'review_invitation',
        )
        read_only_fields = (
            'id', 'client', 'lawyer', 'slot', 'created_at', 'is_court_case',
            'client_username', 'lawyer_username', 'lawyer_full_name',
            'service_name', 'service_type', 'service_duration_minutes',
            'appointment_type', 'court_date', 'case_number',
            'status_label', 'slot_start_time', 'slot_end_time',
            'outcome', 'first_response_at', 'outcome_confirmed_by_client',
            'estimated_price', 'final_price', 'predicted_success',
            'worked_hours', 'scheduled_date', 'due_date', 'task_description',
            'cancellation_reason', 'status_history', 'outcome_document_url',
            'outcome_verified', 'outcome_verified_by',
            'outcome_verified_by_username', 'outcome_verified_at',
            'outcome_verification_note', 'category', 'category_name',
            'documents', 'change_log', 'notifications', 'lawyer_rating',
            'lawyer_reviews_count', 'review_invitation',
        )

    def get_category(self, obj):
        category = obj.category or getattr(obj.service, 'category', None)
        if not category:
            lawyer = obj.lawyer
            category = getattr(lawyer, 'category', None) if lawyer else None
        if not category:
            return None
        return {'id': category.id, 'name': category.name}

    def get_category_name(self, obj):
        category = self.get_category(obj)
        return category['name'] if category else ''

    def get_documents(self, obj):
        request = self.context.get('request')
        result = []
        for item in obj.documents or []:
            if not isinstance(item, dict):
                continue
            row = dict(item)
            if row.get('file_path'):
                row['file_url'] = attachment_url(request, row['file_path'])
                if not request:
                    row.pop('file_path', None)
            result.append(row)
        return result

    def get_lawyer_rating(self, obj):
        lawyer = obj.lawyer
        if not lawyer:
            return None
        from django.db.models import Avg
        value = lawyer.reviews_received.filter(
            moderation_status='approved',
        ).aggregate(a=Avg('rating'))['a']
        return round(value, 1) if value else None

    def get_lawyer_reviews_count(self, obj):
        if not obj.lawyer_id:
            return 0
        return obj.lawyer.reviews_received.filter(
            moderation_status='approved',
        ).count()

    def get_review_invitation(self, obj):
        """Приглашение оставить отзыв через 24–48 часов после завершения."""
        if obj.status not in ('completed', 'accepted', 'paid'):
            return None
        if hasattr(obj, 'review'):
            return None
        completed_at = obj.created_at
        for entry in obj.status_history or []:
            if entry.get('status') in ('completed', 'accepted', 'paid'):
                try:
                    from django.utils.dateparse import parse_datetime
                    parsed = parse_datetime(entry.get('at') or '')
                    if parsed:
                        completed_at = parsed
                except Exception:
                    pass
        elapsed = timezone.now() - completed_at
        if timedelta(hours=24) <= elapsed <= timedelta(hours=72):
            return {
                'due': True,
                'message': 'Работа завершена. Оставьте отзыв о юристе — это займёт минуту.',
            }
        return None

    def get_status_label(self, obj):
        return STATUS_LABELS.get(obj.status, obj.status)

    def get_lawyer_full_name(self, obj):
        lawyer = obj.lawyer
        if not lawyer:
            return ''
        return lawyer.get_full_name() or lawyer.username

    def get_slot_start_time(self, obj):
        return obj.slot.start_time if obj.slot_id and obj.slot else None

    def get_slot_end_time(self, obj):
        return obj.slot.end_time if obj.slot_id and obj.slot else None

    def get_is_court_case(self, obj):
        service = obj.service
        if not service:
            return False
        if getattr(service, 'service_type', None) == 'court':
            return True
        return bool(COURT_SERVICE_PATTERN.search(service.name or ''))

    def get_notification(self, obj):
        if obj.status == 'expired':
            return EXPIRED_NOTIFICATION
        return None

    def get_outcome_document_url(self, obj):
        if not obj.outcome_document:
            return None
        request = self.context.get('request')
        url = obj.outcome_document.url
        return request.build_absolute_uri(url) if request else url
