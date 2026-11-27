"""Чинит демо-расписание юриста после старой версии seed_demo.

Старый сид создавал слоты на 10/12/14/16 сразу для всех услуг, поэтому
интервалы пересекались: клиенты видели несколько записей на одно время,
а юрист получал ошибку «интервал пересекается» при создании слота.

Команда удаляет будущие незабронированные слоты демо-юриста и заново
создаёт непересекающееся расписание. Записи клиентов (appointments) и
забронированные слоты не затрагиваются.

Запуск:
    python manage.py reset_demo_slots
    python manage.py reset_demo_slots --username lawyer
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from core.models import Appointment, Service, TimeSlot
from core.management.commands.seed_demo import Command as SeedDemoCommand, DEMO_SLOT_SCHEDULE


class Command(BaseCommand):
    help = 'Пересоздаёт демо-слоты без пересечений'

    def add_arguments(self, parser):
        parser.add_argument(
            '--username', default='lawyer',
            help='Логин демо-юриста (по умолчанию lawyer)',
        )

    def handle(self, *args, **options):
        username = options['username']
        lawyer = User.objects.filter(username=username, is_lawyer=True).first()
        if not lawyer:
            raise CommandError(
                f'Юрист «{username}» не найден. Сначала выполните seed_demo.'
            )

        # Слоты, на которые уже есть записи, удалять нельзя (PROTECT).
        used_slot_ids = Appointment.objects.values_list('slot_id', flat=True)
        stale = TimeSlot.objects.filter(
            lawyer=lawyer,
            is_booked=False,
            start_time__gte=timezone.now(),
        ).exclude(id__in=used_slot_ids)

        deleted, _ = stale.delete()
        self.stdout.write(f'Удалено старых слотов: {deleted}')

        services = {service.name: service for service in Service.objects.all()}
        missing = [
            name for _, _, name in DEMO_SLOT_SCHEDULE if name not in services
        ]
        if missing:
            raise CommandError(
                'Не найдены услуги: ' + ', '.join(sorted(set(missing)))
            )

        SeedDemoCommand()._create_slots(lawyer, services)
        self.stdout.write(self.style.SUCCESS('Демо-расписание пересоздано.'))
