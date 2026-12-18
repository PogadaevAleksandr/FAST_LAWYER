"""Демо-данные для защиты проекта.

Запуск:
    python manage.py seed_demo

Команда идемпотентна: повторный запуск не создаёт дубликаты.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User
from core.competence import calculate_competence
from core.models import Appointment, Category, Review, Service, TimeSlot
from core.problem_data_fixes import fix_category_keywords
from core.utils import add_working_days, update_lawyer_rating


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
    {
        'name': 'Консультация',
        'duration_minutes': 30,
        'base_price': '1500',
        'service_type': 'consultation',
    },
    {
        'name': 'Составление документа',
        'duration_minutes': 60,
        'base_price': '4000',
        'service_type': 'document',
        'deadline_days': 3,
    },
    {
        'name': 'Представительство в суде',
        'duration_minutes': 120,
        'base_price': '14000',
        'service_type': 'court',
        'min_hours': '2',
        'hourly_rate': '5000',
    },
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
    help = (
        'Создаёт демо-категории, услуги, юристов и клиентов. '
        'Свободные слоты не генерируются — юрист создаёт их сам в кабинете.'
    )

    def handle(self, *args, **options):
        categories = self._create_categories()
        services = self._create_services(categories)

        admin = self._create_user(
            'admin', 'admin@fastlawyer.local', 'admin12345',
            role='admin', is_staff=True, is_superuser=True,
        )
        lawyer = self._create_user(
            'lawyer', 'lawyer@fastlawyer.local', 'lawyer12345',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=categories['Семейное право'],
            address='г. Киров, ул. Ленина, д. 102, оф. 305',
        )
        if not lawyer.address:
            lawyer.address = 'г. Киров, ул. Ленина, д. 102, оф. 305'
            lawyer.save(update_fields=['address'])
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

        # Свободные слоты намеренно не создаются: расписание публикует
        # только сам юрист в своём кабинете.
        self._create_demo_history(client, lawyer, services)
        self._create_demo_court_case(client, lawyer, admin, services)
        self._create_pending_request(client, lawyer, services)

        self.stdout.write(self.style.SUCCESS(
            '\nДемо-данные готовы.\n'
            '  Администратор: admin / admin12345\n'
            '  Юрист (одобрен): lawyer / lawyer12345\n'
            '  Юрист (на проверке): lawyer_new / lawyer12345\n'
            '  Клиент: client / client12345\n'
            'Свободные слоты не созданы — войдите юристом и добавьте их в кабинете.\n'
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

            fix_category_keywords(category)

            result[category.name] = category
        return result

    def _create_services(self, categories):
        result = {}
        for payload in SERVICES:
            defaults = {
                'category': categories.get(payload.get('category')),
                'duration_minutes': payload['duration_minutes'],
                'base_price': Decimal(payload['base_price']),
                'service_type': payload.get('service_type', 'consultation'),
                'min_hours': Decimal(payload.get('min_hours', '2')),
                'hourly_rate': Decimal(payload.get('hourly_rate', '0')),
                'deadline_days': payload.get('deadline_days', 3),
            }
            service, created = Service.objects.get_or_create(
                name=payload['name'],
                defaults=defaults,
            )
            if not created:
                changed = [
                    field for field, value in defaults.items()
                    if getattr(service, field) != value
                ]
                if changed:
                    for field in changed:
                        setattr(service, field, defaults[field])
                    service.save(update_fields=changed)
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

    def _create_demo_court_case(self, client, lawyer, admin, services):
        """Завершённое подтверждённое судебное дело для индекса компетентности.

        Консультации в индекс не входят, поэтому для наглядной демонстрации
        добавляем судебное дело с проверенным исходом.
        """
        if not Appointment.objects.filter(
            lawyer=lawyer,
            appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
            status='completed',
        ).exists():
            start = timezone.now() - timedelta(days=10)
            Appointment.objects.create(
                client=client,
                lawyer=lawyer,
                service=services['Представительство в суде'],
                appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
                slot=None,
                court_date=(start - timedelta(days=2)).date(),
                case_number='2-1234/2026',
                status='completed',
                estimated_price=Decimal('14000'),
                final_price=Decimal('14000'),
                predicted_success=0.6,
                outcome='win',
                outcome_verified=True,
                outcome_verified_by=admin,
                outcome_verified_at=start,
                outcome_verification_note='Демо-решение суда проверено.',
                first_response_at=start - timedelta(days=3),
            )
        calculate_competence(lawyer)

    def _create_pending_request(self, client, lawyer, services):
        """Одна демо-заявка на составление документа для кабинета юриста."""
        service = services['Составление документа']
        deadline_days = service.deadline_days or 3
        due_date = add_working_days(timezone.localdate(), deadline_days)
        task_text = 'Составить исковое заявление о расторжении брака.'
        history = [{
            'status': 'accepted',
            'label': 'Принята',
            'at': timezone.now().isoformat(),
            'by': client.username,
            'reason': '',
        }]

        # Старая демо-заявка на документ создавалась со слотом и статусом
        # «Ожидает». Переводим её в новый сценарий без слота.
        legacy = Appointment.objects.filter(
            client=client,
            lawyer=lawyer,
            service__service_type='document',
            status='pending',
            slot__isnull=False,
        )
        for old in legacy:
            old_slot = old.slot
            old.slot = None
            old.status = 'accepted'
            old.task_description = task_text
            old.due_date = due_date
            old.estimated_price = Decimal('4000')
            old.status_history = history
            old.save(update_fields=[
                'slot', 'status', 'task_description', 'due_date',
                'estimated_price', 'status_history',
            ])
            if old_slot and not Appointment.objects.filter(slot=old_slot).exists():
                old_slot.is_archived = True
                old_slot.save(update_fields=['is_archived'])

        if Appointment.objects.filter(
            lawyer=lawyer,
            service__service_type='document',
        ).exclude(status__in=['cancelled', 'expired']).exists():
            return
        Appointment.objects.create(
            client=client,
            lawyer=lawyer,
            service=service,
            slot=None,
            status='accepted',
            task_description=task_text,
            due_date=due_date,
            estimated_price=Decimal('4000'),
            predicted_success=0.6,
            status_history=history,
        )
