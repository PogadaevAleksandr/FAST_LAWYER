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
from core.models import Appointment, Category, PriceRule, Review, Service, TimeSlot
from core.utils import update_lawyer_rating


CATEGORIES = [
    {
        'name': 'Семейное право',
        'keywords': ['развод', 'алименты', 'раздел имущества', 'брак', 'ребенок'],
        'base_success_rate': 0.74,
        'required_docs': [
            'Паспорт',
            'Свидетельство о браке',
            'Свидетельство о рождении детей',
            'Справка о доходах',
        ],
    },
    {
        'name': 'Трудовое право',
        'keywords': ['увольнение', 'зарплата', 'работодатель', 'отпуск', 'трудовой договор'],
        'base_success_rate': 0.68,
        'required_docs': [
            'Трудовой договор',
            'Трудовая книжка',
            'Расчётные листки',
            'Приказ об увольнении',
        ],
    },
    {
        'name': 'Жилищное право',
        'keywords': ['квартира', 'затопили', 'жкх', 'выселение', 'ремонт', 'управляющая компания'],
        'base_success_rate': 0.61,
        'required_docs': [
            'Выписка ЕГРН',
            'Акт о заливе',
            'Фотографии повреждений',
            'Квитанции ЖКХ',
        ],
    },
    {
        'name': 'Защита прав потребителей',
        'keywords': ['товар', 'магазин', 'возврат', 'гарантия', 'услуга', 'брак'],
        'base_success_rate': 0.79,
        'required_docs': [
            'Чек или договор',
            'Гарантийный талон',
            'Претензия продавцу',
            'Фото товара',
        ],
    },
    {
        'name': 'Дорожное движение',
        'keywords': ['дтп', 'гибдд', 'права', 'штраф', 'осаго', 'автомобиль'],
        'base_success_rate': 0.57,
        'required_docs': [
            'Водительское удостоверение',
            'СТС и ПТС',
            'Протокол ГИБДД',
            'Полис ОСАГО',
        ],
    },
    {
        # Нужна для демонстрации скоринга: «квартира по наследству» —
        # это наследственное, а не жилищное право.
        'name': 'Наследственное право',
        'keywords': ['наследство', 'завещание', 'наследник', 'нотариус', 'доля в наследстве'],
        'base_success_rate': 0.66,
        'required_docs': [
            'Паспорт',
            'Свидетельство о смерти наследодателя',
            'Свидетельство о праве на наследство',
            'Завещание (при наличии)',
        ],
    },
]

SERVICES = [
    ('Консультация', 30),
    ('Составление документа', 60),
    ('Представительство в суде', 120),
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

# Цена зависит от категории права и услуги
PRICE_MATRIX = {
    'Семейное право': ['1500', '4000', '14000'],
    'Трудовое право': ['1300', '3500', '12000'],
    'Жилищное право': ['1400', '3800', '13000'],
    'Защита прав потребителей': ['1000', '3000', '10000'],
    'Дорожное движение': ['1200', '3200', '11000'],
    'Наследственное право': ['1400', '3900', '13500'],
}


class Command(BaseCommand):
    help = 'Создаёт демо-категории, услуги, юристов, клиентов и свободные слоты'

    def handle(self, *args, **options):
        categories = self._create_categories()
        services = self._create_services()
        self._create_price_rules(categories, services)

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
            'Админка Django: /admin/  |  API-статистика: /api/admin/stats/'
        ))

    def _create_categories(self):
        result = {}
        for payload in CATEGORIES:
            category, _ = Category.objects.get_or_create(
                name=payload['name'],
                defaults={
                    'keywords': payload['keywords'],
                    'base_success_rate': payload['base_success_rate'],
                    'required_docs': payload['required_docs'],
                },
            )
            result[category.name] = category
        return result

    def _create_services(self):
        result = {}
        for name, duration in SERVICES:
            service, _ = Service.objects.get_or_create(
                name=name, defaults={'duration_minutes': duration},
            )
            result[service.name] = service
        return result

    def _create_price_rules(self, categories, services):
        for category_name, prices in PRICE_MATRIX.items():
            for (service_name, _), price in zip(SERVICES, prices):
                PriceRule.objects.get_or_create(
                    category=categories[category_name],
                    service=services[service_name],
                    defaults={'base_rate': Decimal(price)},
                )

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
