"""Демо-данные для защиты проекта.

Запуск:
    python manage.py seed_demo

Команда идемпотентна: повторный запуск не создаёт дубликаты.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User
from core.models import Appointment, Category, Review, Service, TimeSlot
from core.utils import update_lawyer_rating


CATEGORIES = [
    {
        'name': 'Семейное право',
        'keywords': [
            {'word': 'развод', 'weight': 5},
            {'word': 'алименты', 'weight': 5},
            {'word': 'раздел имущества', 'weight': 4},
            {'word': 'брак', 'weight': 3},
            {'word': 'ребенок', 'weight': 3},
        ],
        'base_success_rate': 0.74,
        'required_docs': [
            {'name': 'Паспорт', 'weight': 5, 'required': True},
            {'name': 'Свидетельство о браке', 'weight': 5, 'required': True},
            {'name': 'Свидетельство о рождении детей', 'weight': 4, 'required': True},
            {'name': 'Справка о доходах', 'weight': 3, 'required': False},
        ],
    },
    {
        'name': 'Трудовое право',
        'keywords': [
            {'word': 'увольнение', 'weight': 5},
            {'word': 'зарплата', 'weight': 5},
            {'word': 'работодатель', 'weight': 4},
            {'word': 'отпуск', 'weight': 3},
            {'word': 'трудовой договор', 'weight': 4},
        ],
        'base_success_rate': 0.68,
        'required_docs': [
            {'name': 'Трудовой договор', 'weight': 5, 'required': True},
            {'name': 'Трудовая книжка', 'weight': 5, 'required': True},
            {'name': 'Расчётные листки', 'weight': 4, 'required': True},
            {'name': 'Приказ об увольнении', 'weight': 4, 'required': False},
        ],
    },
    {
        'name': 'Жилищное право',
        'keywords': [
            {'word': 'квартира', 'weight': 4},
            {'word': 'затопили', 'weight': 5},
            {'word': 'жкх', 'weight': 4},
            {'word': 'выселение', 'weight': 5},
            {'word': 'ремонт', 'weight': 3},
            {'word': 'управляющая компания', 'weight': 3},
        ],
        'base_success_rate': 0.61,
        'required_docs': [
            {'name': 'Выписка ЕГРН', 'weight': 5, 'required': True},
            {'name': 'Акт о заливе', 'weight': 5, 'required': True},
            {'name': 'Фотографии повреждений', 'weight': 3, 'required': False},
            {'name': 'Квитанции ЖКХ', 'weight': 3, 'required': False},
        ],
    },
    {
        'name': 'Защита прав потребителей',
        'keywords': [
            {'word': 'товар', 'weight': 4},
            {'word': 'магазин', 'weight': 4},
            {'word': 'возврат', 'weight': 5},
            {'word': 'гарантия', 'weight': 4},
            {'word': 'услуга', 'weight': 3},
            {'word': 'брак', 'weight': 3},
        ],
        'base_success_rate': 0.79,
        'required_docs': [
            {'name': 'Чек или договор', 'weight': 5, 'required': True},
            {'name': 'Гарантийный талон', 'weight': 4, 'required': True},
            {'name': 'Претензия продавцу', 'weight': 3, 'required': False},
            {'name': 'Фото товара', 'weight': 2, 'required': False},
        ],
    },
    {
        'name': 'Дорожное движение',
        'keywords': [
            {'word': 'дтп', 'weight': 5},
            {'word': 'сбил*', 'weight': 5},
            {'word': 'наезд*', 'weight': 5},
            {'word': 'авари*', 'weight': 5},
            {'word': 'столкновен*', 'weight': 5},
            {'word': 'гибдд', 'weight': 4},
            {'word': 'права', 'weight': 3},
            {'word': 'штраф', 'weight': 4},
            {'word': 'осаго', 'weight': 4},
            {'word': 'машин*', 'weight': 4},
            {'word': 'автомобил*', 'weight': 4},
            {'word': 'пешеход*', 'weight': 4},
            {'word': 'водител*', 'weight': 3},
        ],
        'base_success_rate': 0.57,
        'required_docs': [
            {'name': 'Водительское удостоверение', 'weight': 5, 'required': True},
            {'name': 'СТС и ПТС', 'weight': 5, 'required': True},
            {'name': 'Протокол ГИБДД', 'weight': 5, 'required': True},
            {'name': 'Полис ОСАГО', 'weight': 4, 'required': False},
        ],
    },
    {
        # Нужна для демонстрации скоринга: «квартира по наследству» —
        # это наследственное, а не жилищное право.
        'name': 'Наследственное право',
        'keywords': [
            {'word': 'наследство', 'weight': 5},
            {'word': 'завещание', 'weight': 4},
            {'word': 'наследник', 'weight': 5},
            {'word': 'нотариус', 'weight': 3},
            {'word': 'доля в наследстве', 'weight': 4},
        ],
        'base_success_rate': 0.66,
        'required_docs': [
            {'name': 'Паспорт', 'weight': 5, 'required': True},
            {'name': 'Свидетельство о смерти наследодателя', 'weight': 5, 'required': True},
            {'name': 'Свидетельство о праве на наследство', 'weight': 5, 'required': True},
            {'name': 'Завещание (при наличии)', 'weight': 2, 'required': False},
        ],
    },
]

SERVICES = [
    ('Консультация', 30, '1500'),
    ('Составление документа', 60, '4000'),
    ('Представительство в суде', 120, '14000'),
]

# Непересекающееся расписание демо-слотов на каждый день.
# Раньше слоты создавались на 10/12/14/16 для всех услуг сразу,
# из-за чего интервалы одного юриста пересекались и запись ломалась.
DEMO_SLOT_SCHEDULE = [
    (9, 0, 'Консультация'),               # 09:00–09:30
    (10, 0, 'Составление документа'),      # 10:00–11:00
    (12, 0, 'Консультация'),               # 12:00–12:30
    (13, 0, 'Представительство в суде'),   # 13:00–15:00
    (16, 0, 'Консультация'),               # 16:00–16:30
]

# Служебные «имена», которые иногда попадают в чек-лист из админки
# вместо названия документа. Такие записи чистим при запуске seed_demo.
BAD_DOC_NAMES = {
    'обязательный', 'необязательный', 'обязательно', 'необязательно',
    'true', 'false',
}


def _doc_name(item):
    if isinstance(item, dict):
        return (item.get('name') or item.get('word') or '').strip()
    return str(item or '').strip()


# Цена хранится прямо в услуге (Service.base_price), отдельный прайс не нужен.


class Command(BaseCommand):
    help = 'Создаёт демо-категории, услуги, юристов, клиентов и свободные слоты'

    def handle(self, *args, **options):
        categories = self._create_categories()
        services = self._create_services()

        admin = self._create_user(
            'admin', 'admin@fastlawyer.local', 'admin12345',
            role='admin', is_staff=True, is_superuser=True,
        )
        lawyer = self._create_user(
            'lawyer', 'lawyer@fastlawyer.local', 'lawyer12345',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=categories['Семейное право'],
        )
        # Юрист-универсал: демонстрирует поиск по нескольким категориям.
        lawyer.categories.set([
            categories['Семейное право'],
            categories['Трудовое право'],
        ])
        pending_lawyer = self._create_user(
            'lawyer_new', 'new-lawyer@fastlawyer.local', 'lawyer12345',
            role='lawyer', is_lawyer=True, is_verified=False,
            diploma_status='pending', category=categories['Трудовое право'],
        )
        pending_lawyer.categories.set([categories['Трудовое право']])
        client = self._create_user(
            'client', 'client@fastlawyer.local', 'client12345', role='client',
        )

        self._create_slots(lawyer, services)
        self._create_demo_history(client, lawyer, services)
        self._create_pending_request(client, lawyer, services)

        self.stdout.write(self.style.SUCCESS(
            '\nДемо-данные готовы.\n'
            '  Администратор: admin / admin12345\n'
            '  Юрист (одобрен): lawyer / lawyer12345\n'
            '  Юрист (на проверке): lawyer_new / lawyer12345\n'
            '  Клиент: client / client12345\n'
            'Админка Django: /django-admin/  |  API-статистика: /api/admin/stats/'
        ))

    def _create_categories(self):
        result = {}
        for payload in CATEGORIES:
            category, created = Category.objects.get_or_create(
                name=payload['name'],
                defaults={
                    'keywords': payload['keywords'],
                    'base_success_rate': payload['base_success_rate'],
                    'required_docs': payload['required_docs'],
                },
            )
            # Старые категории хранили слова и документы простыми строками.
            # Один раз переводим их в формат с весами; правки администратора
            # (уже словари) не перезаписываем.
            legacy = all(
                isinstance(item, str) for item in (category.keywords or [])
            ) and all(
                isinstance(item, str) for item in (category.required_docs or [])
            )
            if not created and legacy:
                category.keywords = payload['keywords']
                category.required_docs = payload['required_docs']
                category.save(update_fields=['keywords', 'required_docs'])

            # Чистим чек-лист от служебных записей и возвращаем недостающие
            # документы из эталонного списка (например, если из админки
            # случайно сохранилось имя «обязательный»).
            docs = category.required_docs or []
            clean_docs = []
            changed = False
            for item in docs:
                name = _doc_name(item)
                if not name or name.lower() in BAD_DOC_NAMES:
                    changed = True
                    continue
                clean_docs.append(item)

            present = {_doc_name(item).lower() for item in clean_docs}
            for item in payload['required_docs']:
                if _doc_name(item).lower() not in present:
                    clean_docs.append(item)
                    changed = True

            if changed:
                category.required_docs = clean_docs
                category.save(update_fields=['required_docs'])

            result[category.name] = category
        return result

    def _create_services(self):
        result = {}
        for name, duration, price in SERVICES:
            service, created = Service.objects.get_or_create(
                name=name,
                defaults={
                    'duration_minutes': duration,
                    'base_price': Decimal(price),
                },
            )
            if not created and service.base_price != Decimal(price):
                service.base_price = Decimal(price)
                service.save(update_fields=['base_price'])
            result[service.name] = service
        return result

    def _create_user(self, username, email, password, **extra):
        user, created = User.objects.get_or_create(
            username=username,
            defaults={'email': email, **extra},
        )
        if created:
            user.set_password(password)
            user.save()
        return user

    def _create_slots(self, lawyer, services):
        """Свободные слоты на 7 дней вперёд по непересекающемуся расписанию."""
        now = timezone.localtime()
        created = 0
        skipped = 0
        for day in range(1, 8):
            date = (now + timedelta(days=day)).date()
            for hour, minute, service_name in DEMO_SLOT_SCHEDULE:
                service = services[service_name]
                start = timezone.make_aware(
                    datetime.combine(date, time(hour=hour, minute=minute))
                )
                end = start + timedelta(minutes=service.duration_minutes)

                # Никогда не создаём слот поверх уже существующего:
                # пересечения ломают и запись, и создание новых слотов.
                if TimeSlot.objects.filter(
                    lawyer=lawyer, start_time__lt=end, end_time__gt=start,
                ).exists():
                    skipped += 1
                    continue

                _, was_created = TimeSlot.objects.get_or_create(
                    lawyer=lawyer,
                    service=service,
                    start_time=start,
                    end_time=end,
                    defaults={'is_booked': False},
                )
                created += int(was_created)
        if created:
            self.stdout.write(f'Создано свободных слотов: {created}')
        if skipped:
            self.stdout.write(f'Пропущено пересекающихся слотов: {skipped}')

    def _create_demo_history(self, client, lawyer, services):
        """Одна завершённая консультация с отзывом — чтобы рейтинг был наглядным."""
        if Appointment.objects.filter(client=client, status='completed').exists():
            return
        start = timezone.now() - timedelta(days=3)
        end = start + timedelta(minutes=30)
        slot = TimeSlot.objects.create(
            lawyer=lawyer,
            service=services['Консультация'],
            start_time=start,
            end_time=end,
            is_booked=True,
        )
        appointment = Appointment.objects.create(
            client=client,
            lawyer=lawyer,
            service=services['Консультация'],
            slot=slot,
            status='completed',
            estimated_price=Decimal('1500'),
            predicted_success=0.6,
            outcome='win',
            outcome_confirmed_by_client=True,
            # Демо-исход уже проверен администратором (документ приложен).
            outcome_verified=True,
            outcome_verified_at=start + timedelta(days=1),
            outcome_verification_note='Демо-решение суда проверено.',
            first_response_at=start - timedelta(hours=2),
        )
        Review.objects.create(
            appointment=appointment,
            client=client,
            lawyer=lawyer,
            rating=5,
            comment='Быстрая и понятная консультация, помогли подготовить документы.',
        )
        update_lawyer_rating(lawyer)

    def _create_pending_request(self, client, lawyer, services):
        """Одна заявка «Ожидает» для демонстрации кабинета юриста."""
        if Appointment.objects.filter(lawyer=lawyer, status='pending').exists():
            return
        slot = TimeSlot.objects.filter(
            lawyer=lawyer,
            service=services['Составление документа'],
            is_booked=False,
            start_time__gte=timezone.now(),
        ).order_by('start_time').first()
        if not slot:
            return
        slot.is_booked = True
        slot.save(update_fields=['is_booked'])
        Appointment.objects.create(
            client=client,
            lawyer=lawyer,
            service=slot.service,
            slot=slot,
            status='pending',
            estimated_price=Decimal('4000'),
            predicted_success=0.6,
        )
