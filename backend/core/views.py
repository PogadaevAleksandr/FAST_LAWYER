import re
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, ProtectedError, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .competence import (
    calculate_competence,
    confirmed_court_cases,
    court_case_q,
    recalculate_competence_for_lawyers,
)
from .expiry import expire_overdue_appointments
from .models import Appointment, Category, Review, Service, TimeSlot
from .permissions import IsAdminOrReadOnly, IsApprovedLawyer, IsSlotOwnerOrAdmin
from .serializers import (
    AppointmentSerializer,
    CategorySerializer,
    ReviewSerializer,
    ServiceSerializer,
    TimeSlotSerializer,
)
from .documents import (
    parse_documents_payload,
    store_uploaded_files,
    validate_files,
)
from .utils import (
    add_working_days,
    analyze_problem,
    calculate_court_price,
    calculate_final_price,
    default_price_for_service,
    score_categories,
    score_documents,
    update_lawyer_rating,
)

User = get_user_model()

# Судебные услуги требуют фиксировать исход дела (win/loss).
COURT_SERVICE_PATTERN = re.compile(r'суд|представительств', re.IGNORECASE)


def is_court_service(service):
    if not service:
        return False
    if getattr(service, 'service_type', None) == 'court':
        return True
    return bool(COURT_SERVICE_PATTERN.search(service.name or ''))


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


def court_too_early_message(instance):
    """Текст ошибки, если судебное действие пытаются выполнить раньше даты суда."""
    if instance.scheduled_date and timezone.localdate() < instance.scheduled_date:
        date_text = instance.scheduled_date.strftime('%d.%m.%Y')
        return (
            'Нельзя подтвердить проведение суда до даты заседания. '
            f'Дата суда: {date_text}'
        )
    return None


LAWYER_ACTIVE_APPOINTMENT_LIMIT = 5
ACTIVE_APPOINTMENT_EXCLUDED = [
    'cancelled', 'expired', 'completed', 'paid',
]


def service_payload(service):
    """Данные услуги для публичных карточек юриста и каталога."""
    category = getattr(service, 'category', None)
    return {
        'id': service.id,
        'name': service.name,
        'category': category.id if category else None,
        'category_name': category.name if category else '',
        'duration_minutes': service.duration_minutes,
        'price': str(service.base_price or default_price_for_service(service)),
        'base_price': str(service.base_price),
        'service_type': service.service_type,
        'service_type_label': service.get_service_type_display(),
        'min_hours': str(service.min_hours),
        'hourly_rate': str(service.hourly_rate),
        'deadline_days': service.deadline_days,
    }


def _log_change(appointment, user, action, details=''):
    """Запись в историю изменений Appointment: кто, когда, что изменил."""
    log = list(appointment.change_log or [])
    log.append({
        'action': action,
        'details': details,
        'at': timezone.now().isoformat(),
        'by': getattr(user, 'username', '') or 'system',
        'user_id': getattr(user, 'id', None),
    })
    appointment.change_log = log


def _notify(appointment, audience, text):
    """Уведомление роли (email/push-заглушка, доступно через API)."""
    items = list(appointment.notifications or [])
    items.append({
        'audience': audience,
        'text': text,
        'status': appointment.status,
        'at': timezone.now().isoformat(),
    })
    appointment.notifications = items


def _required_doc_names(service, lawyer=None):
    category = getattr(service, 'category', None)
    if not category and lawyer is not None:
        category = getattr(lawyer, 'category', None)
    if not category:
        return []
    names = []
    for item in category.required_docs or []:
        if isinstance(item, dict):
            status = item.get('status')
            if status == 'not_required':
                continue
            required = item.get('required', status == 'required')
            if not required:
                continue
            name = (item.get('name') or item.get('word') or '').strip()
        else:
            name = str(item or '').strip()
        if name:
            names.append(name)
    return names


def _validate_documents_completeness(documents, service, lawyer=None):
    required = _required_doc_names(service, lawyer)
    if not required:
        return []
    provided = {
        str(item.get('name') or '').strip()
        for item in documents or [] if isinstance(item, dict)
    }
    return [
        f'Не загружен обязательный документ: «{name}».'
        for name in required if name not in provided
    ]

OUTCOME_LABELS = {
    'win': 'Выиграно',
    'loss': 'Проиграно',
    'settled': 'Мировое соглашение',
}


def _history_entry(status, user, reason=''):
    """Одна запись аудита: кто и когда сменил статус."""
    return {
        'status': status,
        'label': STATUS_LABELS.get(status, status),
        'at': timezone.now().isoformat(),
        'by': getattr(user, 'username', '') or 'system',
        'reason': (reason or '').strip(),
    }


def _append_status(appointment, status, user, reason=''):
    history = list(appointment.status_history or [])
    history.append(_history_entry(status, user, reason))
    appointment.status_history = history


class CategoryViewSet(viewsets.ModelViewSet):
    """Категории права. Чтение публичное, изменение — только админ."""
    queryset = Category.objects.all().order_by('name')
    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrReadOnly]


class ServiceViewSet(viewsets.ModelViewSet):
    """Услуги. Чтение публичное, изменение — только админ."""
    serializer_class = ServiceSerializer
    permission_classes = [IsAdminOrReadOnly]

    def get_queryset(self):
        qs = Service.objects.select_related('category').order_by('name')
        category = self.request.query_params.get('category')
        if category:
            qs = qs.filter(category_id=category)
        return qs


class TimeSlotViewSet(viewsets.ModelViewSet):
    """Свободные слоты юриста.

    - GET публичный, можно фильтровать: ?lawyer=, ?service=, ?is_booked=,
      ?upcoming=true, ?date=YYYY-MM-DD;
    - создавать/удалять слот может только юрист с одобренным дипломом;
    - занятый слот удалить нельзя.
    """
    serializer_class = TimeSlotSerializer

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [permissions.AllowAny()]
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [permissions.IsAuthenticated(), IsApprovedLawyer(), IsSlotOwnerOrAdmin()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        expire_overdue_appointments()
        qs = TimeSlot.objects.filter(is_archived=False).select_related(
            'lawyer', 'service', 'lawyer__category'
        ).order_by('start_time')
        params = self.request.query_params

        lawyer_id = params.get('lawyer')
        service_id = params.get('service')
        is_booked = params.get('is_booked')
        upcoming = params.get('upcoming')
        date = params.get('date')

        if lawyer_id:
            qs = qs.filter(lawyer_id=lawyer_id)
        if service_id:
            qs = qs.filter(service_id=service_id)
        if is_booked is not None:
            qs = qs.filter(is_booked=is_booked.lower() == 'true')
        if upcoming and upcoming.lower() == 'true':
            qs = qs.filter(start_time__gte=timezone.now())
        if date:
            qs = qs.filter(start_time__date=date)

        # День, занятый судебным заседанием, целиком скрывает обычные слоты
        # этого юриста — записаться на консультацию в такой день нельзя.
        court_days = list(
            Appointment.objects.filter(
                service__service_type='court',
                scheduled_date__isnull=False,
            ).exclude(status__in=['cancelled', 'expired'])
            .values_list('lawyer_id', 'scheduled_date')
        )
        if court_days:
            hidden = Q()
            for lawyer_id, day in court_days:
                hidden |= Q(lawyer_id=lawyer_id, start_time__date=day)
            qs = qs.exclude(hidden)
        return qs

    def perform_create(self, serializer):
        serializer.save(lawyer=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.is_booked:
            raise ValidationError({'detail': 'Занятый слот нельзя редактировать.'})
        serializer.save()

    def perform_destroy(self, instance):
        now = timezone.now()
        if instance.is_booked and instance.end_time >= now:
            raise ValidationError({'detail': 'Нельзя удалить слот, на который уже записались.'})
        # Прошедшие слоты и слоты с историей записей (отменённых/просроченных)
        # скрываем, не удаляя физически: записи клиентов продолжают на них ссылаться.
        has_appointments = Appointment.objects.filter(slot=instance).exists()
        if has_appointments:
            instance.is_archived = True
            instance.save(update_fields=['is_archived'])
            return
        try:
            instance.delete()
        except ProtectedError:
            instance.is_archived = True
            instance.save(update_fields=['is_archived'])


class AppointmentViewSet(viewsets.ModelViewSet):
    """Записи на консультацию — центральная сущность проекта.

    Сценарий: клиент бронирует свободный слот → юрист подтверждает →
    после консультации завершает (для судебных дел — с исходом) →
    клиент оставляет отзыв.
    """
    serializer_class = AppointmentSerializer

    def get_permissions(self):
        if self.action in (
            'create', 'list', 'retrieve', 'cancel', 'review', 'pay',
            'update_documents',
        ):
            return [permissions.IsAuthenticated()]
        if self.action in (
            'update', 'partial_update', 'confirm', 'complete',
            'court_done', 'set_hours', 'start_work', 'mark_ready',
            'court_clients', 'record_court_case',
        ):
            return [permissions.IsAuthenticated(), IsApprovedLawyer()]
        return [permissions.IsAdminUser()]

    def get_queryset(self):
        expire_overdue_appointments()
        qs = Appointment.objects.select_related(
            'client', 'lawyer', 'service', 'slot'
        ).order_by('-created_at')
        user = self.request.user

        if user.is_staff or user.role == 'admin':
            pass
        elif user.is_lawyer:
            qs = qs.filter(lawyer=user)
        else:
            qs = qs.filter(client=user)

        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    def _block_court_day_slots(self, lawyer, day):
        """Автоблокировка всех слотов юриста на дату суда."""
        day_start = timezone.make_aware(datetime.combine(day, time.min))
        day_end = day_start + timedelta(days=1)
        return TimeSlot.objects.filter(
            lawyer=lawyer, is_archived=False,
            start_time__lt=day_end, start_time__gte=day_start,
        ).update(is_booked=True)

    def _release_court_day_slots(self, appointment):
        """Освобождает слоты даты суда, не занятые другими активными записями."""
        if not appointment.scheduled_date:
            return
        day = appointment.scheduled_date
        day_start = timezone.make_aware(datetime.combine(day, time.min))
        day_end = day_start + timedelta(days=1)
        slots = TimeSlot.objects.filter(
            lawyer_id=appointment.lawyer_id, is_archived=False,
            start_time__lt=day_end, start_time__gte=day_start, is_booked=True,
        )
        for slot in slots:
            other = Appointment.objects.filter(slot=slot).exclude(
                pk=appointment.pk,
            ).exclude(status__in=['cancelled', 'expired']).exists()
            if not other:
                slot.is_booked = False
                slot.save(update_fields=['is_booked'])

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        if request.user.is_lawyer or request.user.role == 'admin':
            return Response(
                {'detail': 'Записываться на консультацию может только клиент.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        lawyer_id = request.data.get('lawyer')
        service_id = request.data.get('service')
        slot_id = request.data.get('slot')

        try:
            lawyer = User.objects.get(
                id=lawyer_id, is_lawyer=True, diploma_status='approved'
            )
        except User.DoesNotExist:
            raise ValidationError({'lawyer': 'Юрист не найден или ещё не подтверждён.'})

        if lawyer.id == request.user.id:
            raise ValidationError({
                'lawyer': 'Нельзя записаться на консультацию к самому себе.'
            })

        try:
            service = Service.objects.select_related('category').get(id=service_id)
        except Service.DoesNotExist:
            raise ValidationError({'service': 'Услуга не существует.'})

        # Контроль активной нагрузки юриста (лимит 5 задач).
        active_count = Appointment.objects.filter(
            lawyer=lawyer,
        ).exclude(status__in=ACTIVE_APPOINTMENT_EXCLUDED).count()
        if active_count >= LAWYER_ACTIVE_APPOINTMENT_LIMIT:
            return Response(
                {'detail': (
                    f'У юриста уже {active_count} активных задач — '
                    f'лимит {LAWYER_ACTIVE_APPOINTMENT_LIMIT}. '
                    'Выберите другого специалиста или запишитесь позже.'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        service_type = getattr(service, 'service_type', 'consultation') or 'consultation'

        # Документы и объём в страницах + валидация загружаемых файлов.
        raw_docs = request.data.get('documents')
        docs_provided = raw_docs not in (None, '') or bool(request.FILES)
        parsed_docs, doc_errors = parse_documents_payload(raw_docs)
        uploads = []
        for field in ('files', 'documents_files', 'document_files'):
            uploads.extend(request.FILES.getlist(field))
        file_errors = []
        file_metas = []
        if uploads:
            from .documents import validate_uploaded_file
            for upload in uploads:
                errors, meta = validate_uploaded_file(upload)
                file_errors.extend(errors)
                file_metas.append(meta)
        doc_errors.extend(file_errors)
        if docs_provided and not doc_errors:
            doc_errors.extend(
                _validate_documents_completeness(parsed_docs, service, lawyer)
            )
        if doc_errors:
            raise ValidationError({'documents': doc_errors})

        total_pages = sum(int(item.get('pages') or 0) for item in parsed_docs)
        if not parsed_docs and file_metas:
            total_pages = sum(int(meta.get('pages') or 0) for meta in file_metas)
        estimated_price = calculate_final_price(service, pages=total_pages)
        base_success = lawyer.category.base_success_rate if lawyer.category else 0.5
        predicted_success = round(min(max(base_success * lawyer.success_score, 0), 1), 4)
        category = service.category or lawyer.category

        def finalize_documents(appointment):
            stored = store_uploaded_files(appointment, uploads, request.user)
            docs = [dict(item) for item in parsed_docs]
            for item in stored:
                for row in docs:
                    if row.get('name') == item.get('name'):
                        row.update(item)
                        break
                else:
                    docs.append(item)
            # Если загружены файлы без списка documents — добавляем их метаданные.
            if not docs and stored:
                docs = stored
            if docs:
                appointment.documents = docs
                appointment.save(update_fields=['documents'])
            return docs

        # ---------- Представительство в суде: день целиком, без слота ----------
        if service_type == 'court':
            raw_date = request.data.get('court_date') or request.data.get('scheduled_date')
            scheduled_date = parse_date(str(raw_date)) if raw_date else None
            if not scheduled_date:
                msg = 'Выберите дату судебного заседания.'
                raise ValidationError({'court_date': msg, 'scheduled_date': msg})
            if scheduled_date < timezone.localdate():
                msg = 'Нельзя выбрать прошедшую дату суда.'
                raise ValidationError({'court_date': msg, 'scheduled_date': msg})
            case_number = (request.data.get('case_number') or '').strip()
            already_busy = Appointment.objects.filter(
                lawyer=lawyer,
                service__service_type='court',
                scheduled_date=scheduled_date,
            ).exclude(status__in=['cancelled', 'expired']).exists()
            if already_busy:
                msg = 'Эта дата уже занята судебным заседанием.'
                raise ValidationError({'court_date': msg, 'scheduled_date': msg})

            appointment = Appointment.objects.create(
                client=request.user,
                lawyer=lawyer,
                service=service,
                category=category,
                appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
                slot=None,
                scheduled_date=scheduled_date,
                court_date=scheduled_date,
                case_number=case_number,
                estimated_price=estimated_price,
                predicted_success=predicted_success,
                status='awaiting_court',
                status_history=[_history_entry('awaiting_court', request.user)],
            )
            _log_change(appointment, request.user, 'created', 'Создана запись на суд')
            _notify(appointment, 'lawyer', 'Новая запись на представительство в суде.')
            appointment.save(update_fields=['change_log', 'notifications'])
            self._block_court_day_slots(lawyer, scheduled_date)
            finalize_documents(appointment)
            return Response(
                self.get_serializer(appointment).data,
                status=status.HTTP_201_CREATED,
            )

        # ---------- Составление документа: без слота, срок от Service ----------
        if service_type == 'document':
            task_description = (request.data.get('task_description') or '').strip()
            deadline_days = service.deadline_days or 3
            due_date = add_working_days(timezone.localdate(), deadline_days)

            appointment = Appointment.objects.create(
                client=request.user,
                lawyer=lawyer,
                service=service,
                category=category,
                slot=None,
                task_description=task_description,
                due_date=due_date,
                estimated_price=estimated_price,
                predicted_success=predicted_success,
                status='accepted',
                status_history=[_history_entry('accepted', request.user)],
            )
            _log_change(
                appointment, request.user, 'created',
                f'Документ создан: страниц {total_pages}, цена {estimated_price}',
            )
            _notify(appointment, 'lawyer', 'Новый заказ на составление документа.')
            appointment.save(update_fields=['change_log', 'notifications'])
            finalize_documents(appointment)
            return Response(
                self.get_serializer(appointment).data,
                status=status.HTTP_201_CREATED,
            )

        # ---------- Консультация: слот, как и раньше ----------
        slot = TimeSlot.objects.select_for_update().filter(
            id=slot_id, lawyer=lawyer, is_booked=False, is_archived=False
        ).first()
        if not slot:
            raise ValidationError({'slot': 'Слот уже занят или не существует.'})
        if slot.service_id != service.id:
            raise ValidationError({'slot': 'Слот относится к другой услуге.'})
        if slot.start_time < timezone.now():
            raise ValidationError({'slot': 'Нельзя записаться на прошедшее время.'})

        if Appointment.objects.filter(
            lawyer=lawyer,
            service__service_type='court',
            scheduled_date=timezone.localtime(slot.start_time).date(),
        ).exclude(status__in=['cancelled', 'expired']).exists():
            raise ValidationError({
                'slot': 'Эта дата занята судебным заседанием. Выберите другой день.',
            })

        slot.is_booked = True
        slot.save(update_fields=['is_booked'])

        appointment = Appointment.objects.create(
            client=request.user,
            lawyer=lawyer,
            service=service,
            category=category,
            slot=slot,
            estimated_price=estimated_price,
            predicted_success=predicted_success,
            status='pending',
            status_history=[_history_entry('pending', request.user)],
        )
        _log_change(appointment, request.user, 'created', 'Создана запись на консультацию')
        _notify(appointment, 'lawyer', 'Новая заявка на консультацию.')
        appointment.save(update_fields=['change_log', 'notifications'])
        finalize_documents(appointment)
        return Response(
            self.get_serializer(appointment).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        """PATCH статуса: юрист подтверждает или отменяет заявку."""
        instance = self.get_object()
        if request.user != instance.lawyer:
            return Response(
                {'detail': 'Только назначенный юрист может обработать заявку.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if instance.status != 'pending':
            return Response(
                {'detail': 'Заявка уже обработана.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        new_status = request.data.get('status')
        if new_status not in ('confirmed', 'cancelled'):
            return Response(
                {'detail': 'Допустимы статусы confirmed или cancelled.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = (request.data.get('reason') or '').strip()
        instance.status = new_status
        if new_status == 'confirmed':
            instance.first_response_at = timezone.now()
            if instance.final_price is None:
                instance.final_price = instance.estimated_price
            _notify(instance, 'client', 'Запись подтверждена юристом.')
        else:
            instance.cancellation_reason = reason
            self._release_slot(instance)
            if getattr(instance.service, 'service_type', None) == 'court':
                self._release_court_day_slots(instance)
            _notify(instance, 'client', 'Заявка отклонена юристом.')
        _append_status(instance, new_status, request.user, reason)
        _log_change(instance, request.user, f'status:{new_status}', reason)
        instance.save()
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        """Юрист подтверждает заявку."""
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response({'detail': 'Это не ваша заявка.'}, status=status.HTTP_403_FORBIDDEN)
        if instance.status != 'pending':
            return Response(
                {'detail': 'Подтвердить можно только заявку в статусе «Ожидает».'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.slot_id and instance.slot.start_time <= timezone.now():
            expire_overdue_appointments()
            return Response(
                {'detail': 'Время консультации уже прошло — запись нельзя подтвердить.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.status = 'confirmed'
        instance.first_response_at = timezone.now()
        # Цена фиксируется при переходе в confirmed.
        if instance.final_price is None:
            instance.final_price = instance.estimated_price
        _append_status(instance, 'confirmed', request.user)
        _log_change(instance, request.user, 'status:confirmed', 'Цена зафиксирована')
        _notify(instance, 'client', 'Запись подтверждена. Цена зафиксирована.')
        instance.save(update_fields=[
            'status', 'first_response_at', 'status_history', 'final_price',
            'change_log', 'notifications',
        ])
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """Отмена записи клиентом, юристом или администратором.

        Слот снова становится свободным — на него может записаться другой клиент.
        """
        instance = self.get_object()
        user = request.user
        if not (user.is_staff or user.id in (instance.client_id, instance.lawyer_id)):
            return Response({'detail': 'Нет доступа к этой записи.'}, status=status.HTTP_403_FORBIDDEN)
        cancellable = ('pending', 'confirmed', 'accepted', 'awaiting_court')
        if instance.status not in cancellable:
            return Response(
                {'detail': 'Эту запись уже нельзя отменить.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.slot_id and instance.slot.start_time < timezone.now():
            return Response(
                {'detail': 'Встреча уже началась — отмена недоступна.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = (request.data.get('reason') or '').strip()
        with transaction.atomic():
            instance.status = 'cancelled'
            instance.cancellation_reason = reason
            self._release_slot(instance)
            if getattr(instance.service, 'service_type', None) == 'court':
                self._release_court_day_slots(instance)
            _append_status(instance, 'cancelled', user, reason)
            _log_change(instance, user, 'status:cancelled', reason)
            _notify(instance, 'lawyer' if user.id == instance.client_id else 'client',
                    'Запись отменена.')
            instance.save(update_fields=[
                'status', 'cancellation_reason', 'status_history',
                'change_log', 'notifications',
            ])
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        """Юрист завершает консультацию.

        Для консультаций исход не нужен. Для судебных услуг исход
        win/loss обязателен — он влияет на рейтинг компетентности.
        """
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response({'detail': 'Только юрист может завершить запись.'},
                            status=status.HTTP_403_FORBIDDEN)
        if instance.status != 'confirmed' or not instance.slot_id:
            return Response({'detail': 'Завершить можно только подтверждённую запись.'},
                            status=status.HTTP_400_BAD_REQUEST)

        # Нельзя закрыть запись до начала встречи: это защищает от
        # фиктивных «завершений» и накрутки процента побед.
        if instance.slot.start_time > timezone.now():
            return Response(
                {'detail': (
                    'Завершить запись можно только после наступления времени '
                    'встречи. До встречи запись можно отменить.'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        outcome = request.data.get('outcome')
        if outcome in ('', None):
            outcome = None
        if outcome is not None and outcome not in ('win', 'loss', 'settled'):
            return Response(
                {'outcome': 'Исход должен быть win, loss или settled.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if is_court_service(instance.service) and outcome is None:
            return Response(
                {'outcome': 'Для судебного дела укажите исход: win, loss или settled.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        document = request.FILES.get('outcome_document')
        # Судебный исход подтверждается только документом: без него
        # администратор не сможет проверить, выиграно дело или проиграно.
        if is_court_service(instance.service) and not document and not instance.outcome_document:
            return Response(
                {'outcome_document': (
                    'Приложите документ об исходе дела (решение суда, '
                    'постановление или иной судебный акт).'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        instance.status = 'completed'
        update_fields = ['status', 'status_history']
        if outcome:
            instance.outcome = outcome
            update_fields.append('outcome')
            # Новый исход всегда требует проверки администратором.
            instance.outcome_verified = False
            instance.outcome_verified_by = None
            instance.outcome_verified_at = None
            instance.outcome_verification_note = ''
            update_fields += [
                'outcome_verified', 'outcome_verified_by',
                'outcome_verified_at', 'outcome_verification_note',
            ]
        if document:
            instance.outcome_document = document
            update_fields.append('outcome_document')
        _append_status(instance, 'completed', request.user, outcome or '')
        _log_change(instance, request.user, 'status:completed', outcome or '')
        _notify(instance, 'client', 'Работа завершена — можно оставить отзыв.')
        update_fields += ['change_log', 'notifications']
        instance.save(update_fields=update_fields)
        update_lawyer_rating(instance.lawyer)
        return Response(self.get_serializer(instance).data)

    # ---------- Представительство в суде ----------

    @action(detail=False, methods=['get'], url_path='court-clients')
    def court_clients(self, request):
        """Клиенты, с которыми у юриста уже были записи.

        Нужны для формы фиксации прошедшего судебного дела: запись
        судебного дела всегда привязана к существующему клиенту.
        """
        clients = User.objects.filter(
            client_appointments__lawyer=request.user,
        ).distinct().order_by('username')
        return Response([
            {
                'id': client.id,
                'username': client.username,
                'full_name': client.get_full_name() or client.username,
            }
            for client in clients
        ])

    @action(detail=False, methods=['post'], url_path='record-court-case')
    @transaction.atomic
    def record_court_case(self, request):
        """Юрист фиксирует прошедшее судебное дело и отправляет исход на проверку.

        Создаёт завершённую запись типа court_case без слота. Исход и
        документ сохраняются, но outcome_verified=False — в рейтинг и индекс
        компетентности дело попадёт только после проверки администратором.
        """
        outcome = (request.data.get('outcome') or '').strip().lower()
        if outcome not in OUTCOME_LABELS:
            return Response(
                {'outcome': 'Укажите исход дела: win, loss или settled.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_date = request.data.get('court_date') or request.data.get('scheduled_date')
        court_date = parse_date(str(raw_date)) if raw_date else None
        if not court_date:
            return Response(
                {'court_date': 'Укажите дату судебного заседания.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if court_date > timezone.localdate():
            return Response(
                {'court_date': (
                    'Зафиксировать можно только прошедшее судебное дело: '
                    'дата суда не может быть в будущем.'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_client = request.data.get('client')
        client = None
        if raw_client not in (None, ''):
            try:
                client_id = int(raw_client)
            except (TypeError, ValueError):
                client_id = None
            queryset = User.objects.filter(
                is_lawyer=False, is_staff=False, is_superuser=False,
            )
            if client_id is not None:
                client = queryset.filter(pk=client_id).first()
            else:
                client = queryset.filter(username=str(raw_client)).first()
        if not client:
            return Response(
                {'client': 'Выберите клиента, по делу которого прошёл суд.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        document = (
            request.FILES.get('outcome_document')
            or request.FILES.get('document')
        )
        if not document:
            return Response(
                {'outcome_document': (
                    'Приложите документ об исходе дела (решение суда, '
                    'постановление или иной судебный акт).'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_hours = request.data.get('worked_hours')
        if raw_hours in (None, ''):
            raw_hours = request.data.get('hours')
        hours = None
        if raw_hours not in (None, ''):
            try:
                hours = Decimal(str(raw_hours).replace(',', '.'))
            except (InvalidOperation, TypeError, ValueError):
                hours = None
            if hours is None or hours <= 0:
                return Response(
                    {'worked_hours': 'Укажите количество отработанных часов больше нуля.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            hours = hours.quantize(Decimal('0.01'))

        service = Service.objects.filter(
            service_type=Service.SERVICE_TYPE_COURT,
        ).order_by('id').first()
        if not service:
            service = Service.objects.create(
                name='Представительство в суде',
                category=request.user.category,
                duration_minutes=120,
                base_price=Decimal('14000'),
                service_type=Service.SERVICE_TYPE_COURT,
                min_hours=Decimal('2'),
                hourly_rate=Decimal('5000'),
                deadline_days=3,
            )

        if hours is not None:
            price = calculate_court_price(service, hours)
        else:
            price = calculate_final_price(service)
        lawyer = request.user
        base_success = lawyer.category.base_success_rate if lawyer.category else 0.5
        predicted_success = round(min(max(base_success * lawyer.success_score, 0), 1), 4)
        category = service.category or lawyer.category
        case_number = (request.data.get('case_number') or '').strip()[:100]

        appointment = Appointment.objects.create(
            client=client,
            lawyer=lawyer,
            service=service,
            category=category,
            appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
            slot=None,
            scheduled_date=court_date,
            court_date=court_date,
            case_number=case_number,
            status='completed',
            estimated_price=price,
            final_price=price,
            worked_hours=hours,
            predicted_success=predicted_success,
            outcome=outcome,
            outcome_document=document,
            outcome_verified=False,
            status_history=[_history_entry(
                'completed', lawyer,
                f'{OUTCOME_LABELS[outcome]} · ожидает проверки администратором',
            )],
        )
        _log_change(
            appointment, lawyer, 'court_case_recorded',
            f'Судебное дело зафиксировано: {OUTCOME_LABELS[outcome]}'
            + (f', № {case_number}' if case_number else ''),
        )
        _notify(
            appointment, 'admin',
            'Юрист зафиксировал прошедшее судебное дело — проверьте исход по документу.',
        )
        _notify(
            appointment, 'client',
            'Судебное дело завершено — результат ожидает проверки администратором.',
        )
        appointment.save(update_fields=['change_log', 'notifications'])
        update_lawyer_rating(lawyer)
        return Response(
            self.get_serializer(appointment).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='court-done')
    def court_done(self, request, pk=None):
        """Юрист отмечает, что судебное заседание проведено."""
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response(
                {'detail': 'Только назначенный юрист может отметить суд.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if getattr(instance.service, 'service_type', None) != 'court':
            return Response(
                {'detail': 'Действие доступно только для представительства в суде.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.status != 'awaiting_court':
            return Response(
                {'detail': 'Отметить суд можно только для записи «Ожидает суда».'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        too_early = court_too_early_message(instance)
        if too_early:
            return Response(
                {'detail': too_early},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.status = 'court_done'
        _append_status(instance, 'court_done', request.user)
        instance.save(update_fields=['status', 'status_history'])
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'], url_path='set-hours')
    def set_hours(self, request, pk=None):
        """Юрист вводит отработанные часы — итоговая цена пересчитывается."""
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response(
                {'detail': 'Только назначенный юрист может указать часы.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if getattr(instance.service, 'service_type', None) != 'court':
            return Response(
                {'detail': 'Действие доступно только для представительства в суде.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.status != 'court_done':
            return Response(
                {'detail': 'Часы можно указать после отметки «Суд проведён».'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        too_early = court_too_early_message(instance)
        if too_early:
            return Response(
                {'detail': too_early},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_hours = request.data.get('worked_hours')
        if raw_hours in (None, ''):
            raw_hours = request.data.get('hours')
        try:
            hours = Decimal(str(raw_hours).replace(',', '.'))
        except (InvalidOperation, TypeError, ValueError):
            hours = None
        if hours is None or hours <= 0:
            return Response(
                {'worked_hours': 'Укажите количество отработанных часов больше нуля.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        hours = hours.quantize(Decimal('0.01'))

        final_price = calculate_court_price(instance.service, hours)
        instance.worked_hours = hours
        instance.final_price = final_price
        instance.status = 'price_calculated'
        _append_status(
            instance, 'price_calculated', request.user,
            f'{hours} ч · итого {final_price} ₽',
        )
        instance.save(update_fields=[
            'worked_hours', 'final_price', 'status', 'status_history',
        ])
        return Response(self.get_serializer(instance).data)

    # ---------- Составление документа ----------

    @action(detail=True, methods=['post'], url_path='start-work')
    def start_work(self, request, pk=None):
        """Юрист берёт документ в работу: «Принята» → «В работе»."""
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response(
                {'detail': 'Только назначенный юрист может взять задачу в работу.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if getattr(instance.service, 'service_type', None) != 'document':
            return Response(
                {'detail': 'Действие доступно только для составления документа.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.status != 'accepted':
            return Response(
                {'detail': 'Взять в работу можно только запись «Принята».'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.status = 'in_progress'
        _append_status(instance, 'in_progress', request.user)
        instance.save(update_fields=['status', 'status_history'])
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'], url_path='mark-ready')
    def mark_ready(self, request, pk=None):
        """Документ готов: «В работе» → «Готово»."""
        instance = self.get_object()
        if instance.lawyer_id != request.user.id:
            return Response(
                {'detail': 'Только назначенный юрист может отметить готовность.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if getattr(instance.service, 'service_type', None) != 'document':
            return Response(
                {'detail': 'Действие доступно только для составления документа.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.status != 'in_progress':
            return Response(
                {'detail': 'Отметить готовность можно только для записи «В работе».'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.status = 'ready'
        _append_status(instance, 'ready', request.user)
        instance.save(update_fields=['status', 'status_history'])
        return Response(self.get_serializer(instance).data)

    # ---------- Оплата ----------

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        """Клиент оплачивает рассчитанную судебную запись или готовый документ."""
        instance = self.get_object()
        user = request.user
        if not (user.is_staff or user.id == instance.client_id):
            return Response(
                {'detail': 'Оплатить запись может только её клиент.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        service_type = getattr(instance.service, 'service_type', None)
        allowed = (
            (service_type == 'court' and instance.status == 'price_calculated')
            or (service_type == 'document' and instance.status == 'ready')
        )
        if not allowed:
            return Response(
                {'detail': 'Оплатить можно только рассчитанную или готовую запись.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        instance.status = 'paid'
        _append_status(instance, 'paid', user)
        instance.save(update_fields=['status', 'status_history'])
        return Response(self.get_serializer(instance).data)

    @action(
        detail=False, methods=['get'],
        permission_classes=[permissions.IsAdminUser],
        url_path='outcome-review',
    )
    def outcome_review(self, request):
        """Исходы дел, которые администратор проверяет по документу.

        Параметр ?verification=pending|approved|rejected позволяет
        отфильтровать очередь проверки.
        """
        queryset = self.get_queryset().filter(
            status='completed', outcome__isnull=False,
        ).filter(
            court_case_q(),
        ).select_related('outcome_verified_by')

        verification = request.query_params.get('verification')
        if verification == 'pending':
            queryset = queryset.filter(outcome_verified=False)
        elif verification == 'approved':
            queryset = queryset.filter(outcome_verified=True)
        elif verification == 'rejected':
            queryset = queryset.filter(
                outcome_verified=False, outcome_verification_note__gt='',
            )

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(
        detail=True, methods=['post'],
        permission_classes=[permissions.IsAdminUser],
        url_path='verify-outcome',
    )
    def verify_outcome(self, request, pk=None):
        """Администратор проверяет исход по документу.

        decision=approve — исход подтверждён и идёт в статистику;
        decision=reject  — исход отклонён (остаётся в истории, но не считается).
        Можно передать outcome=win|loss, если документ доказывает другой исход.
        """
        instance = self.get_object()
        if instance.status != 'completed' or not instance.outcome:
            return Response(
                {'detail': 'Проверять можно только завершённое дело с исходом.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        decision = (request.data.get('decision') or '').strip().lower()
        if decision not in ('approve', 'reject'):
            return Response(
                {'decision': 'Укажите решение: approve или reject.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if decision == 'approve' and not instance.outcome_document:
            return Response(
                {'detail': (
                    'Нельзя подтвердить исход без документа. '
                    'Запросите у юриста решение суда или отклоните исход.'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )

        corrected = (request.data.get('outcome') or '').strip()
        if corrected:
            if corrected not in ('win', 'loss', 'settled'):
                return Response(
                    {'outcome': 'Исход должен быть win, loss или settled.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            instance.outcome = corrected

        note = (request.data.get('note') or '').strip()
        approved = decision == 'approve'
        instance.outcome_verified = approved
        instance.outcome_verified_by = request.user
        instance.outcome_verified_at = timezone.now()
        instance.outcome_verification_note = note
        _append_status(
            instance,
            'outcome_verified' if approved else 'outcome_rejected',
            request.user,
            f"{OUTCOME_LABELS.get(instance.outcome, instance.outcome)}"
            + (f' · {note}' if note else ''),
        )
        instance.save(update_fields=[
            'outcome', 'outcome_verified', 'outcome_verified_by',
            'outcome_verified_at', 'outcome_verification_note', 'status_history',
        ])
        update_lawyer_rating(instance.lawyer)
        if instance.appointment_type == Appointment.APPOINTMENT_TYPE_COURT_CASE:
            # Индекс компетентности пересчитывается только после проверки
            # исхода администратором (подтверждение или отклонение).
            calculate_competence(instance.lawyer)
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Клиент оценивает завершённую консультацию: 1–5 звёзд."""
        instance = self.get_object()
        if instance.client_id != request.user.id:
            return Response({'detail': 'Оценить может только клиент этой записи.'},
                            status=status.HTTP_403_FORBIDDEN)
        if instance.status not in ('completed', 'accepted', 'ready', 'paid'):
            return Response(
                {'detail': (
                    'Отзыв можно оставить только по завершённой записи '
                    '(статус «Проведена» или «Принята»).'
                )},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if hasattr(instance, 'review'):
            return Response({'detail': 'Отзыв уже оставлен.'}, status=status.HTTP_400_BAD_REQUEST)

        serializer = ReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        anonymous = bool(request.data.get('is_anonymous'))
        serializer.save(
            appointment=instance,
            client=request.user,
            lawyer=instance.lawyer,
            is_anonymous=anonymous,
            # Отзыв публикуется только после модерации администратором.
            moderation_status='pending',
        )
        instance.outcome_confirmed_by_client = True
        _notify(instance, 'admin', 'Новый отзыв ожидает модерации.')
        instance.save(update_fields=['outcome_confirmed_by_client', 'notifications'])
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    # ---------- Документы, история, цена ----------

    @action(detail=True, methods=['post'], url_path='documents')
    def update_documents(self, request, pk=None):
        """Клиент/юрист меняет список документов и объём до confirmed.

        Пересчитывает цену по единой формуле и пишет изменения в change_log.
        """
        instance = self.get_object()
        user = request.user
        if not (
            user.is_staff or user.id in (instance.client_id, instance.lawyer_id)
        ):
            return Response({'detail': 'Нет доступа к этой записи.'},
                            status=status.HTTP_403_FORBIDDEN)
        if instance.status in ('confirmed', 'completed', 'paid', 'cancelled', 'expired'):
            return Response(
                {'detail': 'Менять документы можно только до подтверждения записи.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        parsed, errors = parse_documents_payload(request.data.get('documents'))
        raw_docs = request.data.get('documents')
        if raw_docs not in (None, ''):
            errors.extend(
                _validate_documents_completeness(parsed, instance.service, instance.lawyer)
            )
        uploads = []
        for field in ('files', 'documents_files', 'document_files'):
            uploads.extend(request.FILES.getlist(field))
        if uploads:
            _, file_errors = validate_files(uploads)
            errors.extend(file_errors)
        if errors:
            return Response({'documents': errors}, status=status.HTTP_400_BAD_REQUEST)

        total_pages = sum(int(item.get('pages') or 0) for item in parsed)
        new_price = calculate_final_price(instance.service, pages=total_pages)
        old_price = instance.estimated_price
        docs = list(parsed)
        if uploads:
            stored = store_uploaded_files(instance, uploads, user)
            for item in stored:
                for row in docs:
                    if row.get('name') == item.get('name'):
                        row.update(item)
                        break
                else:
                    docs.append(item)
        instance.documents = docs
        instance.estimated_price = new_price
        if getattr(instance.service, 'service_type', None) == 'document':
            instance.due_date = add_working_days(
                timezone.localdate(), instance.service.deadline_days or 3,
            )
        _log_change(
            instance, user, 'documents_updated',
            f'Страниц: {total_pages}; цена: {old_price} → {new_price}',
        )
        _notify(instance, 'lawyer', 'Клиент обновил документы и объём работы.')
        instance.save(update_fields=[
            'documents', 'estimated_price', 'due_date', 'change_log',
            'notifications',
        ])
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'], url_path='override-price')
    def override_price(self, request, pk=None):
        """Ручное изменение цены — только администратор с комментарием."""
        instance = self.get_object()
        comment = (request.data.get('comment') or '').strip()
        if not comment:
            return Response(
                {'comment': 'Комментарий причины обязателен для ручного изменения цены.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        raw = request.data.get('final_price')
        try:
            new_price = Decimal(str(raw)).quantize(Decimal('0.01'))
        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {'final_price': 'Укажите корректную итоговую стоимость.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if new_price < 0:
            return Response(
                {'final_price': 'Стоимость не может быть отрицательной.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        old_price = instance.final_price
        instance.final_price = new_price
        _log_change(
            instance, request.user, 'price_override',
            f'{old_price} → {new_price}. Причина: {comment}',
        )
        _append_status(
            instance, instance.status, request.user,
            f'Ручное изменение цены: {new_price} ₽. {comment}',
        )
        _notify(instance, 'client', f'Стоимость записи изменена администратором: {new_price} ₽.')
        instance.save(update_fields=[
            'final_price', 'change_log', 'status_history', 'notifications',
        ])
        return Response(self.get_serializer(instance).data)

    # ---------- Модерация отзывов (администратор) ----------

    @action(
        detail=False, methods=['get'],
        permission_classes=[permissions.IsAdminUser],
        url_path='pending-reviews',
    )
    def pending_reviews(self, request):
        reviews = Review.objects.filter(
            moderation_status='pending',
        ).select_related('client', 'lawyer', 'appointment').order_by('-created_at')
        return Response(ReviewSerializer(reviews, many=True).data)

    @action(
        detail=True, methods=['post'],
        permission_classes=[permissions.IsAdminUser],
        url_path='moderate-review',
    )
    def moderate_review(self, request, pk=None):
        instance = self.get_object()
        review = getattr(instance, 'review', None)
        if not review:
            return Response({'detail': 'У этой записи нет отзыва.'},
                            status=status.HTTP_404_NOT_FOUND)
        decision = (request.data.get('decision') or '').strip().lower()
        if decision not in ('approve', 'reject'):
            return Response({'decision': 'Укажите решение: approve или reject.'},
                            status=status.HTTP_400_BAD_REQUEST)
        review.moderation_status = 'approved' if decision == 'approve' else 'rejected'
        review.save(update_fields=['moderation_status'])
        update_lawyer_rating(instance.lawyer)
        return Response(ReviewSerializer(review).data)

    @staticmethod
    def _release_slot(appointment):
        if appointment.slot_id and appointment.slot.is_booked:
            appointment.slot.is_booked = False
            appointment.slot.save(update_fields=['is_booked'])


class LawyersListView(APIView):
    """Публичный каталог юристов, отсортированный по рейтингу."""
    permission_classes = [AllowAny]

    def get(self, request):
        queryset = User.objects.filter(
            is_lawyer=True, diploma_status='approved'
        ).select_related('category').prefetch_related('categories').annotate(
            cases=Count(
                'lawyer_appointments',
                filter=Q(
                    lawyer_appointments__status='completed',
                    lawyer_appointments__outcome__isnull=False,
                    lawyer_appointments__outcome_verified=True,
                ) & court_case_q('lawyer_appointments__'),
                distinct=True,
            ),
            reviews_count=Count(
                'reviews_received',
                filter=Q(reviews_received__moderation_status='approved'),
                distinct=True,
            ),
            avg_rating=Avg(
                'reviews_received__rating',
                filter=Q(reviews_received__moderation_status='approved'),
            ),
        )

        category_id = request.query_params.get('category')
        if category_id:
            # Юрист-универсал виден во всех своих категориях, а не только
            # в основной (category).
            queryset = queryset.filter(
                Q(category_id=category_id) | Q(categories__id=category_id)
            ).distinct()

        queryset = queryset.order_by('-success_score', '-cases')

        # Для подбора замены: только юристы, у которых есть будущие
        # незанятые слоты. Клиент не попадает в тупик «нет свободного времени».
        if request.query_params.get('has_slots') in ('1', 'true', 'yes'):
            queryset = queryset.filter(
                timeslot__is_booked=False,
                timeslot__is_archived=False,
                timeslot__start_time__gte=timezone.now(),
            ).distinct()

        # Стоимость и параметры услуг хранятся прямо в услуге.
        services = [
            service_payload(service)
            for service in Service.objects.all().order_by('name')
        ]

        data = []
        for lawyer in queryset:
            wins = confirmed_court_cases(lawyer).filter(outcome='win').count()
            losses = confirmed_court_cases(lawyer).filter(outcome='loss').count()
            avatar_url = None
            if lawyer.avatar:
                avatar_url = request.build_absolute_uri(lawyer.avatar.url)

            practice = list(lawyer.categories.all())
            if lawyer.category and all(c.id != lawyer.category_id for c in practice):
                practice.insert(0, lawyer.category)

            data.append({
                'id': lawyer.id,
                'username': lawyer.username,
                'full_name': lawyer.get_full_name() or lawyer.username,
                'avatar': avatar_url,
                'bio': lawyer.bio,
                'address': lawyer.address,
                'category': (
                    {'id': lawyer.category.id, 'name': lawyer.category.name}
                    if lawyer.category else None
                ),
                'categories': [
                    {'id': cat.id, 'name': cat.name} for cat in practice
                ],
                'services': services,
                'is_new': lawyer.cases < 3,
                'rating': round(lawyer.success_score * 100) if lawyer.cases >= 3 else None,
                'success_score': round(lawyer.success_score, 4),
                # Процент побед = win / total_cases. None, если дел с исходом ещё нет.
                'win_rate': round(wins / lawyer.cases * 100) if lawyer.cases else None,
                'success_rate': round(wins / lawyer.cases * 100) if lawyer.cases else None,
                'wins_count': wins,
                'losses_count': losses,
                'cases_count': lawyer.cases,
                'avg_rating': round(lawyer.avg_rating, 1) if lawyer.avg_rating else None,
                'reviews_count': lawyer.reviews_count,
                # Индекс компетентности по подтверждённым судебным делам
                # (консультации не учитываются).
                'competence_score': float(lawyer.competence_score),
                'competence_percent': round(float(lawyer.competence_score) * 100),
                'competence_total_cases': lawyer.competence_total_cases,
                'competence_wins': lawyer.competence_wins,
            })
        return Response(data)


class LawyerDetailView(APIView):
    """Публичный профиль юриста: специализации, статистика и отзывы."""
    permission_classes = [AllowAny]

    def get(self, request, pk):
        lawyer = User.objects.filter(
            is_lawyer=True, diploma_status='approved'
        ).select_related('category').prefetch_related('categories').filter(pk=pk).first()
        if not lawyer:
            return Response(
                {'detail': 'Юрист не найден или не прошёл проверку.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        # В публичную статистику попадают только проверенные
        # администратором судебные дела (консультации не учитываются).
        appointments = confirmed_court_cases(lawyer)
        total = appointments.filter(outcome__isnull=False).count()
        wins = appointments.filter(outcome='win').count()
        losses = appointments.filter(outcome='loss').count()
        review_items = lawyer.reviews_received.filter(
            moderation_status='approved',
        ).select_related('client').order_by('-created_at')
        avg_rating = review_items.aggregate(a=Avg('rating'))['a']

        practice = list(lawyer.categories.all())
        if lawyer.category and all(c.id != lawyer.category_id for c in practice):
            practice.insert(0, lawyer.category)

        services = [
            service_payload(service)
            for service in Service.objects.all().order_by('name')
        ]

        avatar_url = request.build_absolute_uri(lawyer.avatar.url) if lawyer.avatar else None
        return Response({
            'id': lawyer.id,
            'username': lawyer.username,
            'full_name': lawyer.get_full_name() or lawyer.username,
            'avatar': avatar_url,
            'bio': lawyer.bio,
            'address': lawyer.address,
            'category': (
                {'id': lawyer.category.id, 'name': lawyer.category.name}
                if lawyer.category else None
            ),
            'categories': [{'id': c.id, 'name': c.name} for c in practice],
            'services': services,
            'is_new': total < 3,
            'success_score': round(lawyer.success_score, 4),
            'win_rate': round(wins / total * 100) if total else None,
            'wins_count': wins,
            'losses_count': losses,
            'cases_count': total,
            'avg_rating': round(avg_rating, 1) if avg_rating else None,
            'reviews_count': review_items.count(),
            'competence_score': float(lawyer.competence_score),
            'competence_percent': round(float(lawyer.competence_score) * 100),
            'competence_total_cases': lawyer.competence_total_cases,
            'competence_wins': lawyer.competence_wins,
            'reviews': ReviewSerializer(review_items[:20], many=True).data,
        })


class AnalyzeProblemView(APIView):
    """Бесплатный разбор проблемы: категория права + чек-лист документов."""
    permission_classes = [AllowAny]

    def post(self, request):
        text = (request.data.get('text') or '').strip()
        if len(text) < 10:
            return Response(
                {'detail': 'Опишите проблему подробнее (минимум 10 символов).'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        categories = list(Category.objects.values(
            'id', 'name', 'keywords', 'base_success_rate', 'required_docs'
        ))
        result = analyze_problem(text, categories)

        # Топ-3 категорий с вероятностью совпадения для прозрачного выбора.
        scored = score_categories(text, categories)
        total_score = sum(row[0] for row in scored) or 0
        top_categories = []
        for score, cat, _hits in scored[:3]:
            probability = round(score / total_score * 100) if total_score else 0
            top_categories.append({
                'id': cat['id'],
                'name': cat['name'],
                'probability': probability,
            })
        if top_categories and top_categories[0]['probability'] < 60:
            result['manual_selection_required'] = True
            result.setdefault(
                'message',
                'Уверенность ниже 60% — выберите категорию права вручную.',
            )
        else:
            result.setdefault('manual_selection_required', False)
        result['top_categories'] = top_categories

        if not result.get('category') and not result.get('need_amount'):
            result['category'] = {'id': None, 'name': 'Не определена', 'required_docs': []}
            result.setdefault('confidence', 0)
            result.pop('success_rate', None)
            result.setdefault(
                'message',
                'Не удалось определить категорию. Опишите ситуацию подробнее '
                'или выберите специалиста вручную.',
            )
        return Response(result)


class ScoreDocumentsView(APIView):
    """Взвешенная оценка готовности документов по чек-листу категории.

    Клиент отмечает, какие документы уже есть, и получает процент
    готовности с учётом веса каждого документа из админки.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        category_id = request.data.get('category')
        if not category_id:
            return Response(
                {'category': 'Укажите категорию права.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        category = Category.objects.filter(pk=category_id).first()
        if not category:
            return Response(
                {'category': 'Категория не найдена.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        provided = request.data.get('documents') or []
        if not isinstance(provided, list):
            return Response(
                {'documents': 'Передайте список названий документов.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Клиент может прислать чек-лист под конкретную проблему
        # (базовый пакет + специфичные документы). Если его нет —
        # используем общий чек-лист категории из базы.
        checklist = request.data.get('checklist')
        if isinstance(checklist, list) and checklist:
            docs_source = checklist
        else:
            docs_source = category.required_docs

        result = score_documents(docs_source, provided)
        result['category'] = {'id': category.id, 'name': category.name}
        return Response(result)


class ValidateDocumentsView(APIView):
    """Проверка загружаемых документов до отправки формы записи.

    Принимает файлы (files / documents_files) и/или documents (JSON),
    возвращает список ошибок и метаданные файлов.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        uploads = []
        for field in ('files', 'documents_files', 'document_files'):
            uploads.extend(request.FILES.getlist(field))
        errors = []
        metas = []
        if uploads:
            file_errors, raw_metas = validate_files(uploads)
            errors.extend(file_errors)
            metas = [
                {key: value for key, value in meta.items() if key != 'upload'}
                for meta in raw_metas
            ]
        parsed, parse_errors = parse_documents_payload(request.data.get('documents'))
        errors.extend(parse_errors)
        return Response({
            'valid': not errors,
            'errors': errors,
            'documents': parsed,
            'files': metas,
        }, status=status.HTTP_200_OK if not errors else status.HTTP_400_BAD_REQUEST)


class AdminStatsView(APIView):
    """Короткий dashboard для администратора (бонус к MVP)."""
    permission_classes = [permissions.IsAdminUser]

    def get(self, request):
        appointments = Appointment.objects.all()
        by_status = {
            row['status']: row['total']
            for row in appointments.values('status').annotate(total=Count('id'))
        }
        completed = appointments.filter(status='completed')
        return Response({
            'users_total': User.objects.count(),
            'clients_total': User.objects.filter(role='client').count(),
            'lawyers_total': User.objects.filter(is_lawyer=True).count(),
            'pending_diplomas': User.objects.filter(
                is_lawyer=True, diploma_status='pending'
            ).count(),
            'appointments_total': appointments.count(),
            'appointments_by_status': by_status,
            'completed_total': completed.count(),
            'outcomes_pending': completed.filter(
                outcome__isnull=False, outcome_verified=False,
            ).count(),
            'estimated_revenue': completed.aggregate(s=Sum('estimated_price'))['s'] or 0,
            'avg_review': round(
                Review.objects.aggregate(a=Avg('rating'))['a'] or 0, 2
            ),
        })
