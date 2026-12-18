"""Переводит неподтверждённые записи старше 24 часов в статус «Просрочена».

Запуск вручную:
    python manage.py expire_appointments

В Docker команда выполняется автоматически по расписанию (entrypoint.sh).
"""
from django.core.management.base import BaseCommand

from core.expiry import expire_overdue_appointments


class Command(BaseCommand):
    help = 'Просрочивает неподтверждённые записи старше 24 часов и освобождает слоты'

    def handle(self, *args, **options):
        expired = expire_overdue_appointments()
        if expired:
            self.stdout.write(self.style.SUCCESS(
                f'Просрочено записей: {expired}'
            ))
        else:
            self.stdout.write('Просроченных записей нет.')
