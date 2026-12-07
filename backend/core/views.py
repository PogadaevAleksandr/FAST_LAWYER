import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    Appointment, Category, ProblemDocument, Review, Service, TimeSlot,
)
from .problem_docs import STATUS_OVERRIDES, _category_key
from .permissions import IsAdminOrReadOnly, IsApprovedLawyer, IsSlotOwnerOrAdmin
from .serializers import (
    AppointmentSerializer,
    CategorySerializer,
    ReviewSerializer,
    ServiceSerializer,
    TimeSlotSerializer,
)
from .utils import (
    analyze_problem,
    default_price_for_service,
    score_documents,
    update_lawyer_rating,
)

User = get_user_model()

# Судебные услуги требуют фиксировать исход дела (win/loss).
COURT_SERVICE_PATTERN = re.compile(r'суд|представительств', re.IGNORECASE)


def is_court_service(service):
    return bool(service and COURT_SERVICE_PATTERN.search(service.name or ''))


STATUS_LABELS = {
    'pending': 'Ожидает',
    'confirmed': 'Подтверждено',
    'completed': 'Завершено',
    'cancelled': 'Отменено',
    'outcome_verified': 'Исход подтверждён',
    'outcome_rejected': 'Исход отклонён',
}

OUTCOME_LABELS = {'win': 'Выиграно', 'loss': 'Проиграно'}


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
    queryset = Service.objects.all().order_by('name')
    serializer_class = ServiceSerializer
    permission_classes = [IsAdminOrReadOnly]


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
        qs = TimeSlot.objects.select_related('lawyer', 'service', 'lawyer__category').order_by('start_time')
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
        return qs

    def perform_create(self, serializer):
        serializer.save(lawyer=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.is_booked:
            raise ValidationError({'detail': 'Занятый слот нельзя редактировать.'})
        serializer.save()

    def perform_destroy(self, instance):
        if instance.is_booked:
            raise ValidationError({'detail': 'Нельзя удалить слот, на который уже записались.'})
        instance.delete()


class AppointmentViewSet(viewsets.ModelViewSet):
    """Записи на консультацию — центральная сущность проекта.

    Сценарий: клиент бронирует свободный слот → юрист подтверждает →
    после консультации завершает (для судебных дел — с исходом) →
    клиент оставляет отзыв.
    """
    serializer_class = AppointmentSerializer

    def get_permissions(self):
        if self.action in ('create', 'list', 'retrieve', 'cancel', 'review'):
            return [permissions.IsAuthenticated()]
        if self.action in ('update', 'partial_update', 'confirm', 'complete'):
            return [permissions.IsAuthenticated(), IsApprovedLawyer()]
        return [permissions.IsAdminUser()]

    def get_queryset(self):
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
            service = Service.objects.get(id=service_id)
        except Service.DoesNotExist:
            raise ValidationError({'service': 'Услуга не существует.'})

        # Блокируем строку слота, чтобы два клиента не заняли его одновременно
        slot = TimeSlot.objects.select_for_update().filter(
            id=slot_id, lawyer=lawyer, is_booked=False
        ).first()
        if not slot:
            raise ValidationError({'slot': 'Слот уже занят или не существует.'})
        if slot.service_id != service.id:
            raise ValidationError({'slot': 'Слот относится к другой услуге.'})
        if slot.start_time < timezone.now():
            raise ValidationError({'slot': 'Нельзя записаться на прошедшее время.'})

        estimated_price = service.base_price or default_price_for_service(service)

        slot.is_booked = True
        slot.save(update_fields=['is_booked'])

        base_success = lawyer.category.base_success_rate if lawyer.category else 0.5
        predicted_success = round(min(max(base_success * lawyer.success_score, 0), 1), 4)

        appointment = Appointment.objects.create(
            client=request.user,
            lawyer=lawyer,
            service=service,
            slot=slot,
            estimated_price=estimated_price,
            predicted_success=predicted_success,
            status_history=[_history_entry('pending', request.user)],
        )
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
        else:
            instance.cancellation_reason = reason
            self._release_slot(instance)
        _append_status(instance, new_status, request.user, reason)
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
        instance.status = 'confirmed'
        instance.first_response_at = timezone.now()
        _append_status(instance, 'confirmed', request.user)
        instance.save(update_fields=['status', 'first_response_at', 'status_history'])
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
        if instance.status not in ('pending', 'confirmed'):
            return Response(
                {'detail': 'Эту запись уже нельзя отменить.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if instance.slot.start_time < timezone.now():
            return Response(
                {'detail': 'Встреча уже началась — отмена недоступна.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = (request.data.get('reason') or '').strip()
        with transaction.atomic():
            instance.status = 'cancelled'
            instance.cancellation_reason = reason
            self._release_slot(instance)
            _append_status(instance, 'cancelled', user, reason)
            instance.save(update_fields=['status', 'cancellation_reason', 'status_history'])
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
        if instance.status != 'confirmed':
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
        if outcome is not None and outcome not in ('win', 'loss'):
            return Response({'outcome': 'Исход должен быть win или loss.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if is_court_service(instance.service) and outcome is None:
            return Response({'outcome': 'Для судебного дела укажите исход: win или loss.'},
                            status=status.HTTP_400_BAD_REQUEST)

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
        instance.save(update_fields=update_fields)
        update_lawyer_rating(instance.lawyer)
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
            if corrected not in ('win', 'loss'):
                return Response(
                    {'outcome': 'Исход должен быть win или loss.'},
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
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Клиент оценивает завершённую консультацию: 1–5 звёзд."""
        instance = self.get_object()
        if instance.client_id != request.user.id:
            return Response({'detail': 'Оценить может только клиент этой записи.'},
                            status=status.HTTP_403_FORBIDDEN)
        if instance.status != 'completed':
            return Response({'detail': 'Оценку можно оставить только после завершения.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if hasattr(instance, 'review'):
            return Response({'detail': 'Отзыв уже оставлен.'}, status=status.HTTP_400_BAD_REQUEST)

        serializer = ReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(
            appointment=instance,
            client=request.user,
            lawyer=instance.lawyer,
        )
        instance.outcome_confirmed_by_client = True
        instance.save(update_fields=['outcome_confirmed_by_client'])
        update_lawyer_rating(instance.lawyer)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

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
                ),
                distinct=True,
            ),
            reviews_count=Count('reviews_received', distinct=True),
            avg_rating=Avg('reviews_received__rating'),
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
                timeslot__start_time__gte=timezone.now(),
            ).distinct()

        # Стоимость услуг хранится прямо в услуге — одна цена для всех.
        services = [
            {
                'id': service.id,
                'name': service.name,
                'duration_minutes': service.duration_minutes,
                'price': str(service.base_price or default_price_for_service(service)),
            }
            for service in Service.objects.all().order_by('name')
        ]

        data = []
        for lawyer in queryset:
            wins = lawyer.lawyer_appointments.filter(
                status='completed', outcome='win', outcome_verified=True
            ).count()
            losses = lawyer.lawyer_appointments.filter(
                status='completed', outcome='loss', outcome_verified=True
            ).count()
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

        # В публичную статистику попадают только исходы, проверенные
        # администратором по документу.
        appointments = lawyer.lawyer_appointments.filter(
            status='completed', outcome_verified=True,
        )
        total = appointments.filter(outcome__isnull=False).count()
        wins = appointments.filter(outcome='win').count()
        losses = appointments.filter(outcome='loss').count()
        review_items = lawyer.reviews_received.select_related('client').order_by('-created_at')
        avg_rating = review_items.aggregate(a=Avg('rating'))['a']

        practice = list(lawyer.categories.all())
        if lawyer.category and all(c.id != lawyer.category_id for c in practice):
            practice.insert(0, lawyer.category)

        services = [
            {
                'id': service.id,
                'name': service.name,
                'duration_minutes': service.duration_minutes,
                'price': str(service.base_price or default_price_for_service(service)),
            }
            for service in Service.objects.all().order_by('name')
        ]

        avatar_url = request.build_absolute_uri(lawyer.avatar.url) if lawyer.avatar else None
        return Response({
            'id': lawyer.id,
            'username': lawyer.username,
            'full_name': lawyer.get_full_name() or lawyer.username,
            'avatar': avatar_url,
            'bio': lawyer.bio,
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
            'reviews': ReviewSerializer(review_items[:20], many=True).data,
        })


def _document_payload(doc):
    return {
        'name': doc.name,
        'weight': doc.weight,
        'required': doc.status == 'required',
        'status': doc.status,
        'stage': doc.stage,
        'is_common': doc.is_common,
        'hint': doc.hint,
    }


def _apply_db_documents(result):
    """Подменяет документы из кода на сохранённые в ProblemDocument.

    Если таблица ещё не заполнена (sync не запускался), результат из
    problem_docs остаётся как есть — приложение продолжает работать.
    """
    category = result.get('category')
    if not category or not category.get('id'):
        return
    base_rows = list(
        ProblemDocument.objects.filter(category__isnull=True)
        .order_by('order', 'id')
    )
    if not base_rows:
        return

    documents = result.get('documents') or {}
    specific = documents.get('specific') or []
    problem = result.get('problem_type')
    if problem:
        rows = list(
            ProblemDocument.objects.filter(
                category_id=category['id'], problem_key=problem['key'])
            .order_by('order', 'id')
        )
        if rows:
            specific = [_document_payload(row) for row in rows]

    base = [_document_payload(row) for row in base_rows]
    # Базовый пакет хранится без категории, но статус отдельных документов
    # зависит от категории (например, госпошлина в трудовых спорах).
    overrides = STATUS_OVERRIDES.get(_category_key(category.get('name')) or '', {})
    for doc in base:
        status = overrides.get(doc['name'])
        if status:
            doc['status'] = status
            doc['required'] = status == 'required'
    result['documents'] = {
        'base': base,
        'specific': specific,
        'note': documents.get('note'),
    }
    result['category']['required_docs'] = [
        {
            'name': item['name'],
            'weight': item.get('weight', 5),
            'required': item.get('status', 'required') == 'required',
            'status': item.get('status', 'required'),
            'stage': item.get('stage', 'pre_trial'),
            'is_common': bool(item.get('is_common')),
            'hint': item.get('hint', ''),
        }
        for item in base + specific
    ]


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
        _apply_db_documents(result)

        if not result.get('category') and not result.get('need_amount'):
            result['category'] = {'id': None, 'name': 'Не определена', 'required_docs': []}
            result.setdefault('confidence', 0)
            result.setdefault('success_rate', 50)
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
