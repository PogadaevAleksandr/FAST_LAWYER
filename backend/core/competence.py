"""Индекс компетентности юриста по подтверждённым судебным делам.

Формула байесовского сглаживания:
    score = (wins + k) / (total + 2*k), k = 3.

Учитываются только записи appointment_type='court_case' со статусом
completed, заполненным исходом и outcome_verified=True. Консультации
(appointment_type='consultation') в расчёт не входят. Пересчёт вызывается
при проверке исхода администратором.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q

COMPETENCE_PRIOR_K = 3
ZERO = Decimal('0')


def court_case_q(prefix=''):
    """Условие «это судебное дело», а не консультация.

    Учитывает и новые дела (appointment_type='court_case'), и старые
    судебные записи, созданные до появления appointment_type, когда тип
    определялся только услугой «Представительство в суде».
    """
    return (
        Q(**{f'{prefix}appointment_type': 'court_case'})
        | Q(**{f'{prefix}service__service_type': 'court'})
        | Q(**{f'{prefix}service__name__icontains': 'суд'})
        | Q(**{f'{prefix}service__name__icontains': 'представительств'})
    )


def confirmed_court_cases(lawyer=None):
    """Подтверждённые администратором судебные дела с исходом."""
    from .models import Appointment

    queryset = Appointment.objects.filter(
        status='completed',
        outcome__isnull=False,
        outcome_verified=True,
    ).filter(court_case_q())
    if lawyer is not None:
        queryset = queryset.filter(lawyer=lawyer)
    return queryset


def calculate_competence(lawyer):
    """Пересчитывает и сохраняет индекс компетентности юриста."""
    queryset = confirmed_court_cases(lawyer)
    total = queryset.count()
    wins = queryset.filter(outcome='win').count()
    k = Decimal(COMPETENCE_PRIOR_K)
    score = (Decimal(wins) + k) / (Decimal(total) + 2 * k)
    lawyer.competence_score = score.quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
    lawyer.competence_total_cases = total
    lawyer.competence_wins = wins
    lawyer.save(update_fields=[
        'competence_score', 'competence_total_cases', 'competence_wins',
    ])
    return lawyer.competence_score


def recalculate_competence_for_lawyers(lawyer_ids):
    """Пересчитывает индекс для набора юристов (например, после admin action)."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    ids = {lawyer_id for lawyer_id in lawyer_ids if lawyer_id}
    if not ids:
        return
    for lawyer in User.objects.filter(pk__in=ids):
        calculate_competence(lawyer)
