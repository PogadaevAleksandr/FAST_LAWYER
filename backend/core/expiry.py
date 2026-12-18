"""Автоматическая просрочка неподтверждённых записей.

Если юрист не подтвердил запись в течение 24 часов или время консультации
уже наступило, запись переходит в статус «Просрочена», слот освобождается,
а клиент получает уведомление. Отдельной модели уведомлений нет: текст
уведомления хранится в причине записи и отдаётся API в поле ``notification``.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Appointment

CONFIRMATION_TIMEOUT_HOURS = 24

EXPIRED_REASON = (
    'Юрист не подтвердил запись до начала консультации или в течение 24 часов.'
)

EXPIRED_NOTIFICATION = (
    'Юрист не подтвердил запись до начала консультации или в течение 24 часов. '
    'Запись переведена в статус «Просрочена», слот освобождён — вы можете '
    'выбрать другое время и записаться снова.'
)


@transaction.atomic
def expire_overdue_appointments(now=None):
    """Помечает просроченными pending-записи старше 24 часов.

    Возвращает количество записей, переведённых в статус «Просрочена».
    Слот освобождается, в историю статусов добавляется запись от system.
    """
    now = now or timezone.now()
    cutoff = now - timedelta(hours=CONFIRMATION_TIMEOUT_HOURS)
    overdue_ids = list(
        Appointment.objects.filter(status='pending').filter(
            Q(created_at__lte=cutoff)
            | Q(slot__isnull=False, slot__start_time__lte=now)
        ).values_list('id', flat=True)
    )
    if not overdue_ids:
        return 0

    expired = 0
    # of=('self',) — слот теперь необязательный (NULL для суда/документа),
    # а PostgreSQL не умеет FOR UPDATE по nullable-стороне внешнего соединения.
    appointments = (
        Appointment.objects.select_for_update(of=('self',))
        .select_related('slot')
        .filter(id__in=overdue_ids)
    )
    for appointment in appointments:
        if appointment.status != 'pending':
            continue

        appointment.status = 'expired'
        appointment.cancellation_reason = EXPIRED_REASON
        history = list(appointment.status_history or [])
        history.append({
            'status': 'expired',
            'label': 'Просрочена',
            'at': now.isoformat(),
            'by': 'system',
            'reason': EXPIRED_REASON,
        })
        appointment.status_history = history

        if appointment.slot_id and appointment.slot.is_booked:
            appointment.slot.is_booked = False
            appointment.slot.save(update_fields=['is_booked'])

        appointment.save(update_fields=[
            'status', 'cancellation_reason', 'status_history',
        ])
        expired += 1
    return expired
