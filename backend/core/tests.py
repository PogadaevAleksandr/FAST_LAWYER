import tempfile
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
from core.expiry import EXPIRED_NOTIFICATION
from core.models import Appointment, Category, Service, TimeSlot


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MVPFlowTestCase(APITestCase):
    """Сквозные проверки основного сценария и разграничения прав."""

    def setUp(self):
        self.category = Category.objects.create(
            name='Семейное право',
            keywords=['развод', 'алименты'],
            base_success_rate=0.6,
            required_docs=['Паспорт', 'Свидетельство о браке'],
        )
        self.consultation = Service.objects.create(
            name='Консультация', duration_minutes=30, base_price=Decimal('2000'),
        )
        self.court = Service.objects.create(
            name='Представительство в суде', duration_minutes=120,
            base_price=Decimal('2000'),
        )

        self.lawyer = User.objects.create_user(
            username='lawyer', password='pass12345', email='lawyer@test.local',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=self.category,
        )
        self.unapproved_lawyer = User.objects.create_user(
            username='lawyer_pending', password='pass12345', email='pending@test.local',
            role='lawyer', is_lawyer=True, diploma_status='pending',
            category=self.category,
        )
        self.other_lawyer = User.objects.create_user(
            username='lawyer_other', password='pass12345', email='other@test.local',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=self.category,
        )
        self.client_user = User.objects.create_user(
            username='client', password='pass12345', email='client@test.local', role='client',
        )
        self.other_client = User.objects.create_user(
            username='client2', password='pass12345', email='client2@test.local', role='client',
        )
        self.admin = User.objects.create_user(
            username='admin', password='pass12345', email='admin@test.local',
            role='admin', is_staff=True, is_superuser=True,
        )

        start = timezone.now() + timedelta(days=1)
        self.slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=start, end_time=start + timedelta(minutes=30),
        )

    # ---------- helpers ----------

    def _book(self, client=None, slot=None):
        self.client.force_authenticate(client or self.client_user)
        return self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': (slot or self.slot).service_id,
            'slot': (slot or self.slot).id,
        }, format='json')

    def _create_appointment(self, service=None):
        service = service or self.consultation
        start = timezone.now() + timedelta(days=2)
        slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=service, start_time=start,
            end_time=start + timedelta(minutes=service.duration_minutes),
        )
        response = self._book(slot=slot)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return Appointment.objects.get(pk=response.data['id'])

    def _make_slot_past(self, appointment):
        """Сдвигает слот в прошлое: запись уже состоялась."""
        appointment.refresh_from_db()
        start = timezone.now() - timedelta(hours=2)
        TimeSlot.objects.filter(pk=appointment.slot_id).update(
            start_time=start,
            end_time=start + timedelta(minutes=appointment.service.duration_minutes),
        )
        appointment.refresh_from_db()
        return appointment

    # ---------- публичная часть ----------

    def test_public_catalog_contains_only_approved_lawyers(self):
        response = self.client.get('/api/lawyers/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usernames = {item['username'] for item in response.data}
        self.assertIn('lawyer', usernames)
        self.assertIn('lawyer_other', usernames)
        self.assertNotIn('lawyer_pending', usernames)

    def test_lawyer_catalog_can_filter_by_free_slots(self):
        response = self.client.get(
            f'/api/lawyers/?category={self.category.id}&has_slots=1',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usernames = {item['username'] for item in response.data}
        self.assertIn('lawyer', usernames)
        self.assertNotIn('lawyer_other', usernames)

    def test_public_lawyers_hide_private_contacts(self):
        response = self.client.get('/api/auth/users/lawyers/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data)
        card = response.data[0]
        self.assertNotIn('email', card)
        self.assertNotIn('diploma_file', card)
        self.assertIn('avg_rating', card)

    def test_lawyer_catalog_exposes_win_rate_and_service_prices(self):
        start = timezone.now() + timedelta(days=10)
        for offset, outcome in enumerate(('win', 'loss')):
            slot = TimeSlot.objects.create(
                lawyer=self.lawyer,
                service=self.court,
                start_time=start + timedelta(days=offset),
                end_time=start + timedelta(days=offset, minutes=30),
            )
            Appointment.objects.create(
                client=self.client_user,
                lawyer=self.lawyer,
                service=self.court,
                slot=slot,
                status='completed',
                outcome=outcome,
                outcome_verified=True,
                estimated_price=Decimal('2000'),
                predicted_success=0.6,
            )

        response = self.client.get(f'/api/lawyers/?category={self.category.id}')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        card = next(item for item in response.data if item['username'] == 'lawyer')
        self.assertEqual(card['cases_count'], 2)
        self.assertEqual(card['win_rate'], 50)
        self.assertEqual(card['wins_count'], 1)
        self.assertEqual(card['losses_count'], 1)
        self.assertEqual(
            {service['name'] for service in card['services']},
            {'Консультация', 'Представительство в суде'},
        )
        self.assertTrue(all('price' in service for service in card['services']))

    def test_analyze_problem_returns_category(self):
        response = self.client.post(
            '/api/analyze/',
            {'text': 'Муж подал на развод и хочет разделить имущество'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['category']['name'], 'Семейное право')
        self.assertIn('success_rate', response.data)

    def test_analyze_requires_description(self):
        response = self.client.post('/api/analyze/', {'text': 'суд'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_scoring_handles_latin_category_names_and_returns_score(self):
        """Латинская C в названии категории не должна ломать поиск правила."""
        from core.utils import analyze_problem, score_categories

        categories = [
            {
                'id': 1,
                'name': 'Cемейное право',  # латинская C, как в базе
                'keywords': [],
                'base_success_rate': 0.6,
                'required_docs': ['Паспорт'],
            },
        ]
        result = analyze_problem('муж подал на развод', categories)
        scored = score_categories('муж подал на развод', categories)

        self.assertEqual(result['category']['id'], 1)
        self.assertTrue(scored)
        self.assertGreaterEqual(scored[0][0], 5)
        self.assertTrue(any(h.startswith('развод') for h in scored[0][2]))

    def test_scoring_returns_low_confidence_instead_of_fallback(self):
        """Слабое совпадение отдаёт категорию с пометкой, а не пустой ответ."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 2,
                'name': 'Уголовное право:Должностные преступления(Коррупция)',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
        ]
        result = analyze_problem('чиновник ведёт себя странно', categories)

        self.assertEqual(result['category']['id'], 2)
        self.assertTrue(result['low_confidence'])
        self.assertIn('message', result)

    def test_scoring_of_corruption_and_business_taxes(self):
        from core.utils import analyze_problem

        categories = [
            {
                'id': 3,
                'name': 'Уголовное право:Должностные преступления(Коррупция)',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
            {
                'id': 4,
                'name': 'Административное право:Бизнес и налоги',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
            {
                'id': 5,
                'name': 'Гражданское право:Общие споры',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
        ]

        corruption = analyze_problem('чиновник требует взятку за разрешение', categories)
        taxes = analyze_problem('проблема с визами и налогами', categories)

        self.assertEqual(corruption['category']['id'], 3)
        self.assertEqual(taxes['category']['id'], 4)

    def test_scoring_dtp_beats_family_context(self):
        """«муж сбил человека» — ДТП, а не семейное право из-за слова «муж»."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 10,
                'name': 'Семейное право',
                'keywords': [{'word': 'развод', 'weight': 5}],
                'base_success_rate': 0.74,
                'required_docs': [],
            },
            {
                'id': 11,
                'name': 'Дорожное движение',
                'keywords': [{'word': 'дтп', 'weight': 5}],
                'base_success_rate': 0.57,
                'required_docs': [],
            },
        ]
        result = analyze_problem('муж сбил человека на машине что мне делать?', categories)

        self.assertEqual(result['category']['id'], 11)
        self.assertGreaterEqual(result['confidence'], 90)

    def test_analyze_returns_problem_type_and_two_doc_lists(self):
        """Разбор возвращает тип проблемы, базовый пакет и специфичные документы."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 1,
                'name': 'Дорожное движение',
                'keywords': [],
                'base_success_rate': 0.57,
                'required_docs': [
                    {'name': 'Протокол ГИБДД', 'weight': 5, 'required': True},
                ],
            },
        ]
        result = analyze_problem('попал в ДТП на машине', categories)

        self.assertEqual(result['problem_type']['key'], 'dtp')
        self.assertEqual(result['documents']['base'], [])
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Извещение о ДТП', specific)
        self.assertIsNone(result['documents']['note'])
        # В чек-лист попадают документы по проблеме, включая паспорт.
        checklist = [doc['name'] for doc in result['category']['required_docs']]
        self.assertIn('Паспорт', checklist)
        self.assertIn('Извещение о ДТП', checklist)

    def test_apartment_dispute_gets_property_documents(self):
        """Для спора о квартире нужны ЕГРН и правоустанавливающий документ."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 1,
                'name': 'Семейное право',
                'keywords': [],
                'base_success_rate': 0.74,
                'required_docs': [],
            },
        ]
        result = analyze_problem(
            'раздел квартиры после развода, есть дети', categories,
        )

        self.assertEqual(result['problem_type']['key'], 'property')
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Паспорт', specific)
        self.assertIn('Свидетельство о браке или о расторжении брака', specific)
        self.assertIn('Свидетельства о рождении детей', specific)
        self.assertIn('Выписка ЕГРН на квартиру', specific)
        self.assertIn('Правоустанавливающий документ на квартиру', specific)

    def test_analyze_without_problem_type_returns_general_and_note(self):
        """Если тип проблемы не определён — общий список категории и пометка."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 2,
                'name': 'Семейное право',
                'keywords': [],
                'base_success_rate': 0.74,
                'required_docs': [
                    {'name': 'Свидетельство о браке', 'weight': 5, 'required': True},
                ],
            },
        ]
        result = analyze_problem('у меня есть свидетельство о браке', categories)

        self.assertIsNone(result['problem_type'])
        self.assertIn('примерный', result['documents']['note'])
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertEqual(specific, ['Свидетельство о браке'])

    def test_repair_gets_repair_documents_not_goods(self):
        """Некачественный ремонт — это работы, а не товар: без чека и талона."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 16,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [
                    {'name': 'Чек или договор', 'weight': 5, 'required': True},
                    {'name': 'Гарантийный талон', 'weight': 4, 'required': True},
                ],
            },
        ]
        result = analyze_problem(
            'подрядчик сделал некачественный ремонт квартиры, брак в работе',
            categories,
        )

        self.assertEqual(result['problem_type']['key'], 'repair_quality')
        self.assertEqual(result['problem_type']['title'], 'Некачественный ремонт')
        self.assertNotIn('туризм', result['problem_type']['title'])
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Договор', specific)
        self.assertIn('Фото/видео дефекта', specific)
        self.assertNotIn('Гарантийный талон', specific)
        self.assertNotIn('Чек', specific)

        # В чек-листе оценки тоже не должно быть товарных документов.
        checklist = [doc['name'] for doc in result['category']['required_docs']]
        self.assertNotIn('Гарантийный талон', checklist)
        self.assertNotIn('Чек', checklist)

    def test_tourism_quality_is_separate_from_repair(self):
        """Туристическая услуга не должна называться ремонтом."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 16,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [],
            },
        ]
        result = analyze_problem(
            'туроператор испортил отдых, отель не соответствует договору',
            categories,
        )

        self.assertEqual(result['problem_type']['key'], 'tourism_quality')
        self.assertEqual(
            result['problem_type']['title'], 'Некачественная туристическая услуга',
        )
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Договор на туристическую услугу', specific)
        self.assertNotIn('Фото/видео дефекта', specific)

    def test_misspelled_poor_repair_is_consumer_protection(self):
        """Опечатка в «некачественный» не должна уводить ремонт в жилищное право."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 4,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [],
            },
            {
                'id': 3,
                'name': 'Жилищное право',
                'keywords': [],
                'base_success_rate': 0.6,
                'required_docs': [],
            },
        ]
        result = analyze_problem('сделали некачесвенны ремонт', categories)

        self.assertEqual(result['category']['id'], 4)
        self.assertEqual(result['problem_type']['key'], 'repair_quality')
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Договор', specific)
        self.assertIn('Фото/видео дефекта', specific)
        self.assertNotIn('Гарантийный талон', specific)
        self.assertNotIn('Акт о заливе', specific)

    def test_goods_defect_still_uses_goods_documents(self):
        """Товар с браком по-прежнему получает товарные документы."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 16,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [],
            },
        ]
        result = analyze_problem('купил телефон, он сломался, брак', categories)

        self.assertEqual(result['problem_type']['key'], 'consumer_defect')
        specific = [doc['name'] for doc in result['documents']['specific']]
        self.assertIn('Гарантийный талон', specific)

    def test_marketplace_defect_gets_its_own_documents(self):
        """Брак с маркетплейса — отдельный пакет документов с этапами."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 16,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [],
            },
        ]
        result = analyze_problem(
            'купил на маркетплейсе бракованный товар, продавец не отвечает',
            categories,
        )

        self.assertEqual(result['problem_type']['key'], 'marketplace_defect')
        docs = {
            doc['name']: doc
            for doc in result['documents']['specific']
        }
        self.assertEqual(
            docs['Чек/выписка банка/скрин заказа']['stage'], 'pre_trial',
        )
        self.assertEqual(docs['Претензия (текст + подтверждение направления)']
                         ['status'], 'required')
        self.assertEqual(docs['Заключение экспертизы']['stage'], 'trial')
        self.assertEqual(docs['Заключение экспертизы']['status'], 'optional')
        self.assertEqual(
            docs['Расчёт требований (сумма возврата/неустойки)']['stage'],
            'trial',
        )
        self.assertEqual(result['documents']['base'], [])
        # Паспорт включён в документы самой проблемы.
        passport = next(
            doc for doc in result['documents']['specific']
            if doc['name'] == 'Паспорт'
        )
        self.assertTrue(passport['is_common'])
        self.assertEqual(passport['stage'], 'pre_trial')

    def test_marketplace_without_defect_is_not_a_defect_case(self):
        """Проблема с доставкой на маркетплейсе не становится спором о браке."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 16,
                'name': 'Защита прав потребителей',
                'keywords': [],
                'base_success_rate': 0.79,
                'required_docs': [],
            },
        ]
        result = analyze_problem(
            'проблемы с онлайн-заказом на маркетплейсе, не привезли посылку',
            categories,
        )

        self.assertNotEqual(result['problem_type']['key'], 'marketplace_defect')

    def test_unknown_problem_gets_general_category(self):
        """Без совпадений возвращается общая категория, если она есть в базе."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 6,
                'name': 'Гражданское право:Общие споры',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
        ]
        result = analyze_problem('нужен совет по непонятной ситуации', categories)

        self.assertEqual(result['category']['id'], 6)
        self.assertTrue(result['low_confidence'])

    # ---------- основной сценарий ----------

    def test_booking_confirm_complete_review_flow(self):
        response = self._book()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        appointment_id = response.data['id']

        self.slot.refresh_from_db()
        self.assertTrue(self.slot.is_booked)

        # Второй клиент не может занять тот же слот
        second = self._book(client=self.other_client)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(self.lawyer)
        confirm = self.client.post(f'/api/appointments/{appointment_id}/confirm/')
        self.assertEqual(confirm.status_code, status.HTTP_200_OK)
        self.assertEqual(confirm.data['status'], 'confirmed')

        # Завершать можно только после начала консультации.
        self._make_slot_past(Appointment.objects.get(pk=appointment_id))
        complete = self.client.post(
            f'/api/appointments/{appointment_id}/complete/', {'outcome': 'win'}, format='json',
        )
        self.assertEqual(complete.status_code, status.HTTP_200_OK)
        self.assertEqual(complete.data['status'], 'completed')

        self.client.force_authenticate(self.client_user)
        review = self.client.post(
            f'/api/appointments/{appointment_id}/review/',
            {'rating': 5, 'comment': 'Спасибо!'},
            format='json',
        )
        self.assertEqual(review.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Appointment.objects.get(pk=appointment_id).outcome_confirmed_by_client
        )

        # Повторный отзыв запрещён
        again = self.client.post(
            f'/api/appointments/{appointment_id}/review/', {'rating': 4}, format='json',
        )
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)

    def test_booking_uses_service_base_price(self):
        """Цена записи берётся прямо из услуги, без отдельной модели цены."""
        self.consultation.base_price = Decimal('2500')
        self.consultation.save(update_fields=['base_price'])

        response = self._book()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        appointment = Appointment.objects.get(pk=response.data['id'])
        self.assertEqual(appointment.estimated_price, Decimal('2500'))
        self.assertTrue(appointment.slot.is_booked)

        slots = self.client.get(f'/api/time-slots/?lawyer={self.lawyer.id}')
        self.assertEqual(slots.status_code, status.HTTP_200_OK)

    def test_booking_falls_back_to_default_price_when_service_price_is_zero(self):
        """Если цена услуги не заполнена, запись создаётся по фолбэку."""
        self.consultation.base_price = Decimal('0')
        self.consultation.save(update_fields=['base_price'])

        response = self._book()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        appointment = Appointment.objects.get(pk=response.data['id'])
        self.assertEqual(appointment.estimated_price, Decimal('1500'))

    def test_cannot_complete_before_slot_start(self):
        """Завершить запись до начала консультации нельзя — защита от накрутки."""
        appointment = self._create_appointment()
        self.client.force_authenticate(self.lawyer)
        confirm = self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self.assertEqual(confirm.status_code, status.HTTP_200_OK)

        early = self.client.post(
            f'/api/appointments/{appointment.id}/complete/',
            {'outcome': 'win'}, format='json',
        )
        self.assertEqual(early.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('наступления', str(early.data))
        self.assertIn('встречи', str(early.data))

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertIsNone(appointment.outcome)

        # Отменить запись заранее юрист по-прежнему может.
        cancel = self.client.post(
            f'/api/appointments/{appointment.id}/cancel/', {'reason': 'Не состоялась'},
            format='json',
        )
        self.assertEqual(cancel.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel.data['status'], 'cancelled')

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_court_case_requires_outcome_and_document(self):
        appointment = self._create_appointment(service=self.court)
        self.client.force_authenticate(self.lawyer)
        self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self._make_slot_past(appointment)

        without_outcome = self.client.post(f'/api/appointments/{appointment.id}/complete/')
        self.assertEqual(without_outcome.status_code, status.HTTP_400_BAD_REQUEST)

        without_document = self.client.post(
            f'/api/appointments/{appointment.id}/complete/',
            {'outcome': 'loss'}, format='json',
        )
        self.assertEqual(without_document.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('outcome_document', without_document.data)

        document = SimpleUploadedFile(
            'decision.pdf', b'%PDF-1.4 court decision', content_type='application/pdf',
        )
        with_outcome = self.client.post(
            f'/api/appointments/{appointment.id}/complete/',
            {'outcome': 'loss', 'outcome_document': document},
            format='multipart',
        )
        self.assertEqual(with_outcome.status_code, status.HTTP_200_OK)
        self.assertEqual(with_outcome.data['outcome'], 'loss')
        self.assertTrue(with_outcome.data['outcome_document_url'])

    def test_slot_past_status_is_computed_on_output(self):
        """«Просроченность» не хранится в базе — только вычисляется в API."""
        past_start = timezone.now() - timedelta(days=1)
        past_slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=past_start, end_time=past_start + timedelta(minutes=30),
        )

        detail = self.client.get(f'/api/time-slots/{past_slot.id}/')
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertTrue(detail.data['is_past'])
        # В базе нет поля «просрочен» — только флаг занятости.
        self.assertFalse(past_slot.is_booked)
        self.assertFalse(
            any(field.name == 'is_past' for field in TimeSlot._meta.get_fields())
        )

        future = self.client.get(f'/api/time-slots/{self.slot.id}/')
        self.assertFalse(future.data['is_past'])

    def test_past_slot_is_not_offered_and_cannot_be_booked(self):
        past_start = timezone.now() - timedelta(days=1)
        past_slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=past_start, end_time=past_start + timedelta(minutes=30),
        )

        # В список «сегодня и позже» прошедший слот не попадает.
        upcoming = self.client.get(
            f'/api/time-slots/?lawyer={self.lawyer.id}&upcoming=true',
        )
        ids = [item['id'] for item in upcoming.data['results']]
        self.assertNotIn(past_slot.id, ids)
        self.assertIn(self.slot.id, ids)

        # И забронировать его нельзя, даже зная id.
        response = self._book(slot=past_slot)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('slot', response.data)

    def test_cancel_releases_slot_for_another_client(self):
        appointment = self._create_appointment()

        self.client.force_authenticate(self.client_user)
        cancel = self.client.post(f'/api/appointments/{appointment.id}/cancel/')
        self.assertEqual(cancel.status_code, status.HTTP_200_OK)

        self.slot.refresh_from_db()
        self.assertFalse(self.slot.is_booked)
        self.assertEqual(
            Appointment.objects.get(pk=appointment.id).status, 'cancelled',
        )

        # Освободившийся слот снова доступен
        response = self._book(client=self.other_client)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_lawyer_declines_pending_with_reason_and_history(self):
        """Юрист отклоняет заявку с причиной; причина видна клиенту,
        а в истории остаётся, кто и когда это сделал."""
        appointment = self._create_appointment()

        self.client.force_authenticate(self.lawyer)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/cancel/',
            {'reason': 'Нет свободного времени на этой неделе'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'cancelled')
        self.assertEqual(
            response.data['cancellation_reason'],
            'Нет свободного времени на этой неделе',
        )

        stored = Appointment.objects.get(pk=appointment.id)
        self.assertEqual(stored.status, 'cancelled')
        history = stored.status_history
        self.assertEqual(history[0]['status'], 'pending')
        self.assertEqual(history[-1]['status'], 'cancelled')
        self.assertEqual(history[-1]['by'], 'lawyer')
        self.assertEqual(
            history[-1]['reason'], 'Нет свободного времени на этой неделе',
        )

        # Слот снова свободен и доступен другому клиенту.
        self.slot.refresh_from_db()
        self.assertFalse(self.slot.is_booked)

    def test_lawyer_profile_endpoint_is_public(self):
        self.lawyer.bio = 'Веду семейные и трудовые споры более 10 лет.'
        self.lawyer.address = 'г. Киров, ул. Ленина, д. 102, оф. 305'
        self.lawyer.save(update_fields=['bio', 'address'])
        self.lawyer.categories.set([self.category])

        response = self.client.get(f'/api/lawyers/{self.lawyer.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['username'], 'lawyer')
        self.assertIn('10 лет', response.data['bio'])
        self.assertEqual(
            response.data['address'],
            'г. Киров, ул. Ленина, д. 102, оф. 305',
        )

        listed = self.client.get('/api/lawyers/')
        card = next(row for row in listed.data if row['id'] == self.lawyer.id)
        self.assertEqual(card['address'], 'г. Киров, ул. Ленина, д. 102, оф. 305')

        # Юрист может сам изменить адрес в кабинете.
        self.client.force_authenticate(self.lawyer)
        patched = self.client.patch(
            '/api/auth/me/',
            {'address': 'г. Киров, ул. Московская, д. 15, оф. 210'},
            format='json',
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK)
        self.assertEqual(
            patched.data['address'], 'г. Киров, ул. Московская, д. 15, оф. 210',
        )
        self.lawyer.refresh_from_db()
        self.assertEqual(
            self.lawyer.address, 'г. Киров, ул. Московская, д. 15, оф. 210',
        )
        self.assertEqual(
            [item['name'] for item in response.data['categories']],
            ['Семейное право'],
        )
        self.assertIn('reviews', response.data)

        missing = self.client.get('/api/lawyers/999999/')
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_lawyer_universal_visible_in_extra_category(self):
        """Юрист с несколькими категориями находится по каждой из них."""
        extra = Category.objects.create(
            name='Трудовое право',
            keywords=['зарплата'],
            base_success_rate=0.6,
        )
        self.lawyer.categories.set([self.category, extra])

        response = self.client.get(f'/api/lawyers/?category={extra.id}')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usernames = {item['username'] for item in response.data}
        self.assertIn('lawyer', usernames)

    def test_scoring_prefers_inheritance_over_housing(self):
        """«Квартира» в наследственном споре не должна тянуть жилищное право."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 1,
                'name': 'Наследственное право',
                'keywords': [],
                'base_success_rate': 0.6,
                'required_docs': [],
            },
            {
                'id': 2,
                'name': 'Жилищное право',
                'keywords': [],
                'base_success_rate': 0.6,
                'required_docs': [],
            },
            {
                'id': 3,
                'name': 'Гражданское право:Общие споры',
                'keywords': [],
                'base_success_rate': 0.5,
                'required_docs': [],
            },
        ]

        result = analyze_problem(
            'квартира досталась по наследству, нужно вступить в права', categories,
        )

        self.assertEqual(result['category']['id'], 1)

    # ---------- права доступа ----------

    def test_client_cannot_create_slot_or_confirm(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': (timezone.now() + timedelta(days=3)).isoformat(),
            'end_time': (timezone.now() + timedelta(days=3, minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        appointment = self._create_appointment()
        response = self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unapproved_lawyer_cannot_create_slots(self):
        self.client.force_authenticate(self.unapproved_lawyer)
        start = timezone.now() + timedelta(days=3)
        response = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': start.isoformat(),
            'end_time': (start + timedelta(minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_stale_lawyer_role_can_create_slot(self):
        """Юрист со старым role='client' всё равно может создавать слоты."""
        User.objects.filter(pk=self.lawyer.pk).update(role='client')
        stale = User.objects.get(pk=self.lawyer.pk)
        self.assertTrue(stale.is_lawyer)
        self.assertEqual(stale.role, 'client')  # обходим автосинхронизацию в save()

        self.client.force_authenticate(stale)
        start = timezone.now() + timedelta(days=4)
        response = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': start.isoformat(),
            'end_time': (start + timedelta(minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['lawyer'], stale.id)

    def test_lawyer_creates_slot_only_for_self(self):
        """Даже если в запросе указан другой юрист, слот создаётся от своего имени."""
        self.client.force_authenticate(self.lawyer)
        start = timezone.now() + timedelta(days=5)
        response = self.client.post('/api/time-slots/', {
            'lawyer': self.other_lawyer.id,
            'service': self.consultation.id,
            'start_time': start.isoformat(),
            'end_time': (start + timedelta(minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('lawyer', response.data)
        self.assertFalse(TimeSlot.objects.filter(start_time=start).exists())

    def test_admin_cannot_create_slot_via_api(self):
        """Администратор не публикует слоты за юриста — это делает только сам юрист."""
        self.client.force_authenticate(self.admin)
        start = timezone.now() + timedelta(days=5)
        response = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': start.isoformat(),
            'end_time': (start + timedelta(minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_lawyer_cannot_delete_foreign_slot(self):
        self.client.force_authenticate(self.other_lawyer)
        response = self.client.delete(f'/api/time-slots/{self.slot.id}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(TimeSlot.objects.filter(pk=self.slot.id).exists())

    def test_foreign_client_cannot_read_appointment(self):
        appointment = self._create_appointment()
        self.client.force_authenticate(self.other_client)
        response = self.client.get(f'/api/appointments/{appointment.id}/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_moderation_and_stats(self):
        self.client.force_authenticate(self.admin)
        pending = self.client.get('/api/auth/users/pending-diplomas/')
        self.assertEqual(pending.status_code, status.HTTP_200_OK)
        self.assertIn(
            self.unapproved_lawyer.username,
            [item['username'] for item in pending.data],
        )

        approve = self.client.post(
            f'/api/auth/users/{self.unapproved_lawyer.id}/verify-diploma/',
            {'status': 'approved'}, format='json',
        )
        self.assertEqual(approve.status_code, status.HTTP_200_OK)
        self.unapproved_lawyer.refresh_from_db()
        self.assertEqual(self.unapproved_lawyer.diploma_status, 'approved')
        self.assertTrue(self.unapproved_lawyer.is_verified)

        stats = self.client.get('/api/admin/stats/')
        self.assertEqual(stats.status_code, status.HTTP_200_OK)
        self.assertIn('appointments_by_status', stats.data)

    def test_client_cannot_moderate_or_view_stats(self):
        self.client.force_authenticate(self.client_user)
        self.assertEqual(
            self.client.get('/api/auth/users/pending-diplomas/').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get('/api/admin/stats/').status_code,
            status.HTTP_403_FORBIDDEN,
        )


    # ---------- проверка исхода администратором ----------

    def _complete_court_appointment(self, document=None, outcome='win'):
        if document is None:
            document = SimpleUploadedFile(
                'decision.pdf', b'%PDF-1.4 court decision',
                content_type='application/pdf',
            )
        appointment = self._create_appointment(service=self.court)
        self.client.force_authenticate(self.lawyer)
        self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self._make_slot_past(appointment)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/complete/',
            {'outcome': outcome, 'outcome_document': document},
            format='multipart',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        appointment.refresh_from_db()
        return appointment

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_outcome_stays_pending_until_admin_approves(self):
        """Юрист завершил судебное дело, но в статистику оно попадёт
        только после проверки администратором."""
        appointment = self._complete_court_appointment()
        self.assertFalse(appointment.outcome_verified)

        self.lawyer.refresh_from_db()
        # Непроверенный исход не участвует в рейтинге: остаётся нейтральный 0.5.
        self.assertEqual(self.lawyer.success_score, 0.5)

        catalog = self.client.get(f'/api/lawyers/?category={self.category.id}')
        card = next(item for item in catalog.data if item['username'] == 'lawyer')
        self.assertEqual(card['cases_count'], 0)
        self.assertIsNone(card['win_rate'])

        self.client.force_authenticate(self.admin)
        review = self.client.get('/api/appointments/outcome-review/?verification=pending')
        self.assertEqual(review.status_code, status.HTTP_200_OK)
        self.assertIn(appointment.id, [item['id'] for item in review.data])

        approve = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'approve', 'note': 'Решение суда проверено'},
            format='json',
        )
        self.assertEqual(approve.status_code, status.HTTP_200_OK)
        self.assertTrue(approve.data['outcome_verified'])
        self.assertEqual(approve.data['outcome_verified_by_username'], 'admin')

        appointment.refresh_from_db()
        self.assertTrue(appointment.outcome_verified)
        self.assertEqual(
            appointment.status_history[-1]['status'], 'outcome_verified',
        )

        catalog = self.client.get(f'/api/lawyers/?category={self.category.id}')
        card = next(item for item in catalog.data if item['username'] == 'lawyer')
        self.assertEqual(card['cases_count'], 1)
        self.assertEqual(card['win_rate'], 100)

        self.lawyer.refresh_from_db()
        # После подтверждения победы рейтинг уже учитывает исход.
        self.assertGreater(self.lawyer.success_score, 0.5)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_lawyer_can_attach_outcome_document(self):
        document = SimpleUploadedFile(
            'decision.pdf', b'%PDF-1.4 test decision', content_type='application/pdf',
        )
        appointment = self._complete_court_appointment(document=document)

        self.assertTrue(appointment.outcome_document)
        self.client.force_authenticate(self.admin)
        review = self.client.get('/api/appointments/outcome-review/?verification=pending')
        item = next(row for row in review.data if row['id'] == appointment.id)
        self.assertIsNotNone(item['outcome_document_url'])
        self.assertTrue(item['outcome_document_url'].endswith('.pdf'))

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_admin_can_reject_outcome_with_reason(self):
        appointment = self._complete_court_appointment()
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'reject', 'note': 'Документ не подтверждает победу'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data['outcome_verified'])
        self.assertEqual(
            response.data['outcome_verification_note'],
            'Документ не подтверждает победу',
        )
        appointment.refresh_from_db()
        self.assertEqual(
            appointment.status_history[-1]['status'], 'outcome_rejected',
        )

        catalog = self.client.get(f'/api/lawyers/?category={self.category.id}')
        card = next(item for item in catalog.data if item['username'] == 'lawyer')
        self.assertEqual(card['cases_count'], 0)

        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.success_score, 0.5)
        self.assertEqual(
            self.lawyer.lawyer_appointments.filter(outcome_verified=True).count(),
            0,
        )

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_only_admin_can_verify_outcome(self):
        appointment = self._complete_court_appointment()
        self.client.force_authenticate(self.lawyer)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'approve'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_admin_cannot_approve_outcome_without_document(self):
        """Даже администратор не подтверждает победу без документа."""
        appointment = self._complete_court_appointment()
        appointment.outcome_document = None
        appointment.save(update_fields=['outcome_document'])

        self.client.force_authenticate(self.admin)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'approve'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        appointment.refresh_from_db()
        self.assertFalse(appointment.outcome_verified)

    # ---------- индекс компетентности по судебным делам ----------

    def _make_court_case(self, outcome, verified=True, **extra):
        defaults = {
            'client': self.client_user,
            'lawyer': self.lawyer,
            'service': self.court,
            'appointment_type': Appointment.APPOINTMENT_TYPE_COURT_CASE,
            'status': 'completed',
            'outcome': outcome,
            'outcome_verified': verified,
            'estimated_price': Decimal('8000'),
            'predicted_success': 0.5,
        }
        defaults.update(extra)
        return Appointment.objects.create(**defaults)

    def test_competence_formula_uses_bayesian_smoothing(self):
        from core.competence import calculate_competence

        self._make_court_case('win')
        self._make_court_case('win')
        self._make_court_case('loss')

        score = calculate_competence(self.lawyer)
        # (wins + k) / (total + 2*k) = (2 + 3) / (3 + 6) = 5/9 = 0.556
        self.assertEqual(score, Decimal('0.556'))
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_score, Decimal('0.556'))
        self.assertEqual(self.lawyer.competence_total_cases, 3)
        self.assertEqual(self.lawyer.competence_wins, 2)

    def test_competence_ignores_consultations_unverified_and_settled(self):
        from core.competence import calculate_competence

        # Консультация с подтверждённой победой не входит в расчёт.
        self._make_court_case(
            'win', appointment_type=Appointment.APPOINTMENT_TYPE_CONSULTATION,
            service=self.consultation,
        )
        # Непроверенный исход не входит.
        self._make_court_case('win', verified=False)
        # Мировое соглашение входит в общее число дел, но не в победы.
        self._make_court_case('settled')
        self._make_court_case('loss')

        score = calculate_competence(self.lawyer)
        self.assertEqual(score, Decimal('0.375'))  # (0 + 3) / (2 + 6)
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_total_cases, 2)
        self.assertEqual(self.lawyer.competence_wins, 0)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_competence_recalculated_on_admin_verification(self):
        appointment = Appointment.objects.create(
            client=self.client_user,
            lawyer=self.lawyer,
            service=self.court,
            appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
            status='completed',
            outcome='win',
            outcome_verified=False,
            outcome_document='outcome_documents/decision.pdf',
            estimated_price=Decimal('8000'),
            predicted_success=0.5,
        )
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_total_cases, 0)
        self.assertEqual(self.lawyer.competence_score, Decimal('0.500'))

        self.client.force_authenticate(self.admin)
        approve = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'approve', 'note': 'Проверено'},
            format='json',
        )
        self.assertEqual(approve.status_code, status.HTTP_200_OK)
        self.lawyer.refresh_from_db()
        # (1 + 3) / (1 + 6) = 4/7 = 0.571
        self.assertEqual(self.lawyer.competence_score, Decimal('0.571'))
        self.assertEqual(self.lawyer.competence_total_cases, 1)
        self.assertEqual(self.lawyer.competence_wins, 1)

        reject = self.client.post(
            f'/api/appointments/{appointment.id}/verify-outcome/',
            {'decision': 'reject', 'note': 'Отклонено'},
            format='json',
        )
        self.assertEqual(reject.status_code, status.HTTP_200_OK)
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_score, Decimal('0.500'))
        self.assertEqual(self.lawyer.competence_total_cases, 0)
        self.assertEqual(self.lawyer.competence_wins, 0)

    def test_court_case_created_without_slot_and_exposes_competence(self):
        court_service = Service.objects.create(
            name='Представительство в суде', duration_minutes=120,
            base_price=Decimal('8000'), service_type='court',
        )
        court_date = (timezone.localdate() + timedelta(days=5)).isoformat()
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': court_service.id,
            'court_date': court_date,
            'case_number': 'А40-12345/2026',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['appointment_type'], 'court_case')
        self.assertEqual(response.data['case_number'], 'А40-12345/2026')
        self.assertEqual(response.data['court_date'], court_date)
        self.assertIsNone(response.data['slot'])
        appointment = Appointment.objects.get(pk=response.data['id'])
        self.assertIsNone(appointment.slot_id)
        self.assertEqual(
            appointment.appointment_type, Appointment.APPOINTMENT_TYPE_COURT_CASE,
        )

        # Старые/консультационные записи по умолчанию — consultation.
        consult = self._create_appointment()
        self.assertEqual(consult.appointment_type, 'consultation')

        self._make_court_case('win')
        self._make_court_case('win')
        from core.competence import calculate_competence
        calculate_competence(self.lawyer)

        catalog = self.client.get(f'/api/lawyers/?category={self.category.id}')
        card = next(item for item in catalog.data if item['username'] == 'lawyer')
        self.assertEqual(card['competence_total_cases'], 2)
        self.assertEqual(card['competence_wins'], 2)
        # (2 + 3) / (2 + 6) = 0.625 → 62% при округлении round().
        self.assertEqual(card['competence_percent'], 62)

        profile = self.client.get(f'/api/lawyers/{self.lawyer.id}/')
        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(profile.data['competence_total_cases'], 2)
        self.assertEqual(profile.data['competence_percent'], 62)

    # ---------- автопросрочка неподтверждённых записей ----------

    def test_free_slot_with_cancelled_appointment_is_archived_on_delete(self):
        """Свободный слот с историей записей скрывается, а не падает с 500."""
        appointment = self._create_appointment()
        slot_id = appointment.slot_id
        self.client.force_authenticate(self.lawyer)
        cancel = self.client.post(
            f'/api/appointments/{appointment.id}/cancel/',
            {'reason': 'Не получилось'},
            format='json',
        )
        self.assertEqual(cancel.status_code, status.HTTP_200_OK)
        self.assertFalse(appointment.slot.is_booked)

        response = self.client.delete(f'/api/time-slots/{slot_id}/')

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        archived = TimeSlot.objects.get(pk=slot_id)
        self.assertTrue(archived.is_archived)
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        listed = self.client.get(f'/api/time-slots/?lawyer={self.lawyer.id}')
        self.assertNotIn(slot_id, [row['id'] for row in listed.data['results']])

    def test_lawyer_can_delete_past_slot_with_appointment_history(self):
        """Юрист может удалить прошедший слот из кабинета, история записи сохраняется."""
        appointment = self._create_appointment()
        self.client.force_authenticate(self.lawyer)
        self.assertEqual(
            self.client.post(f'/api/appointments/{appointment.id}/confirm/').status_code,
            status.HTTP_200_OK,
        )
        self._make_slot_past(appointment)
        slot_id = appointment.slot_id

        response = self.client.delete(f'/api/time-slots/{slot_id}/')

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(TimeSlot.objects.get(pk=slot_id).is_archived)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(appointment.slot_id, slot_id)
        listed = self.client.get(f'/api/time-slots/?lawyer={self.lawyer.id}')
        self.assertNotIn(slot_id, [row['id'] for row in listed.data['results']])

    def test_lawyer_can_delete_plain_past_slot(self):
        start = timezone.now() - timedelta(days=2)
        past_slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=start, end_time=start + timedelta(minutes=30),
        )
        self.client.force_authenticate(self.lawyer)

        response = self.client.delete(f'/api/time-slots/{past_slot.id}/')

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(TimeSlot.objects.filter(pk=past_slot.id).exists())

    def test_pending_appointment_expires_after_24h_releases_slot_and_notifies_client(self):
        """Pending-запись старше 24 ч: статус «Просрочена», слот свободен, есть уведомление."""
        appointment = self._create_appointment()
        slot = appointment.slot
        self.assertTrue(slot.is_booked)

        Appointment.objects.filter(pk=appointment.pk).update(
            created_at=timezone.now() - timedelta(hours=25),
        )

        # Просрочка срабатывает автоматически при обращении к API.
        self.client.force_authenticate(self.client_user)
        response = self.client.get('/api/appointments/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rows = response.data.get('results', response.data)
        item = next(row for row in rows if row['id'] == appointment.id)
        self.assertEqual(item['status'], 'expired')
        self.assertEqual(item['notification'], EXPIRED_NOTIFICATION)
        self.assertIn('24', item['notification'])

        appointment.refresh_from_db()
        slot.refresh_from_db()
        self.assertEqual(appointment.status, 'expired')
        self.assertFalse(slot.is_booked)
        self.assertEqual(appointment.status_history[-1]['status'], 'expired')
        self.assertEqual(appointment.status_history[-1]['label'], 'Просрочена')
        self.assertEqual(appointment.status_history[-1]['by'], 'system')

        # Освободившийся слот можно снова забронировать другому клиенту.
        rebook = self._book(client=self.other_client, slot=slot)
        self.assertEqual(rebook.status_code, status.HTTP_201_CREATED)

        # Просроченную запись уже нельзя подтвердить.
        self.client.force_authenticate(self.lawyer)
        confirm = self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self.assertEqual(confirm.status_code, status.HTTP_400_BAD_REQUEST)

    def test_pending_appointment_expires_when_slot_time_has_passed(self):
        """Неподтверждённая консультация после начала времени просрочивается,
        даже если с момента создания прошло меньше 24 часов."""
        appointment = self._create_appointment()
        slot = appointment.slot
        self._make_slot_past(appointment)

        self.client.force_authenticate(self.lawyer)
        response = self.client.get('/api/appointments/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rows = response.data.get('results', response.data)
        item = next(row for row in rows if row['id'] == appointment.id)
        self.assertEqual(item['status'], 'expired')
        self.assertEqual(item['notification'], EXPIRED_NOTIFICATION)

        appointment.refresh_from_db()
        slot.refresh_from_db()
        self.assertEqual(appointment.status, 'expired')
        self.assertFalse(slot.is_booked)

        confirm = self.client.post(f'/api/appointments/{appointment.id}/confirm/')
        self.assertEqual(confirm.status_code, status.HTTP_400_BAD_REQUEST)

    def test_expiry_command_skips_fresh_and_confirmed_appointments(self):
        fresh = self._create_appointment()
        confirmed = self._create_appointment()
        self.client.force_authenticate(self.lawyer)
        self.assertEqual(
            self.client.post(f'/api/appointments/{confirmed.id}/confirm/').status_code,
            status.HTTP_200_OK,
        )

        old = timezone.now() - timedelta(hours=25)
        Appointment.objects.filter(pk=confirmed.pk).update(created_at=old)

        call_command('expire_appointments')

        fresh.refresh_from_db()
        confirmed.refresh_from_db()
        self.assertEqual(fresh.status, 'pending')
        self.assertTrue(fresh.slot.is_booked)
        self.assertEqual(confirmed.status, 'confirmed')
        self.assertTrue(confirmed.slot.is_booked)

    def test_expiry_command_expires_only_records_older_than_24h(self):
        appointment = self._create_appointment()
        Appointment.objects.filter(pk=appointment.pk).update(
            created_at=timezone.now() - timedelta(hours=25),
        )

        call_command('expire_appointments')

        appointment.refresh_from_db()
        appointment.slot.refresh_from_db()
        self.assertEqual(appointment.status, 'expired')
        self.assertFalse(appointment.slot.is_booked)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ServiceTypesTestCase(APITestCase):
    """Три типа услуг: консультация, представительство в суде, документ."""

    def setUp(self):
        self.category = Category.objects.create(
            name='Семейное право',
            keywords=['развод', 'алименты'],
            base_success_rate=0.6,
            required_docs=['Паспорт'],
        )
        self.consultation = Service.objects.create(
            name='Консультация', duration_minutes=30,
            base_price=Decimal('1500'), service_type='consultation',
        )
        self.court = Service.objects.create(
            name='Представительство в суде', duration_minutes=120,
            base_price=Decimal('14000'), service_type='court',
            min_hours=Decimal('2'), hourly_rate=Decimal('5000'),
        )
        self.document = Service.objects.create(
            name='Составление документа', duration_minutes=60,
            base_price=Decimal('4000'), service_type='document',
            deadline_days=3,
        )
        self.lawyer = User.objects.create_user(
            username='lawyer', password='pass12345', email='lawyer@test.local',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=self.category,
        )
        self.client_user = User.objects.create_user(
            username='client', password='pass12345',
            email='client@test.local', role='client',
        )
        self.other_client = User.objects.create_user(
            username='client2', password='pass12345',
            email='client2@test.local', role='client',
        )
        self.admin = User.objects.create_user(
            username='admin', password='pass12345',
            email='admin@test.local', role='admin',
            is_staff=True, is_superuser=True,
        )

    def _court_payload(self, scheduled_date):
        return {
            'lawyer': self.lawyer.id,
            'service': self.court.id,
            'scheduled_date': scheduled_date.isoformat(),
        }

    def _document_payload(self, text='Составить исковое заявление'):
        return {
            'lawyer': self.lawyer.id,
            'service': self.document.id,
            'task_description': text,
        }

    # ---------- Консультация ----------

    def test_consultation_keeps_slot_flow_and_status_labels(self):
        start = timezone.now() + timedelta(days=1)
        slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=start, end_time=start + timedelta(minutes=30),
        )
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.consultation.id,
            'slot': slot.id,
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], 'pending')
        self.assertEqual(response.data['status_label'], 'Ожидает')
        self.assertEqual(response.data['service_type'], 'consultation')
        self.assertEqual(response.data['service_duration_minutes'], 30)
        self.assertEqual(response.data['estimated_price'], '1500.00')
        self.assertEqual(
            response.data['lawyer_full_name'],
            self.lawyer.get_full_name() or self.lawyer.username,
        )
        self.assertIsNotNone(response.data['slot_start_time'])
        self.assertEqual(response.data['slot_end_time'], slot.end_time)

        slot.refresh_from_db()
        self.assertTrue(slot.is_booked)

        self.client.force_authenticate(self.lawyer)
        confirm = self.client.post(f"/api/appointments/{response.data['id']}/confirm/")
        self.assertEqual(confirm.status_code, status.HTTP_200_OK)
        self.assertEqual(confirm.data['status'], 'confirmed')
        self.assertEqual(confirm.data['status_label'], 'Подтверждена')

        # Завершение после начала консультации.
        past = timezone.now() - timedelta(hours=1)
        TimeSlot.objects.filter(pk=slot.pk).update(
            start_time=past, end_time=past + timedelta(minutes=30),
        )
        complete = self.client.post(f"/api/appointments/{response.data['id']}/complete/")
        self.assertEqual(complete.status_code, status.HTTP_200_OK)
        self.assertEqual(complete.data['status'], 'completed')
        self.assertEqual(complete.data['status_label'], 'Проведена')

    def test_slots_are_created_only_for_consultation(self):
        self.client.force_authenticate(self.lawyer)
        start = timezone.now() + timedelta(days=5)
        for service in (self.court, self.document):
            response = self.client.post('/api/time-slots/', {
                'service': service.id,
                'start_time': start.isoformat(),
                'end_time': (start + timedelta(minutes=60)).isoformat(),
            }, format='json')
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('service', response.data)

    # ---------- Представительство в суде ----------

    def test_court_booking_uses_date_without_slot_and_hides_day(self):
        court_date = timezone.localdate() + timedelta(days=10)
        court_start = timezone.make_aware(datetime.combine(court_date, time(10, 0)))
        TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=court_start, end_time=court_start + timedelta(minutes=30),
        )

        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            '/api/appointments/', self._court_payload(court_date), format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], 'awaiting_court')
        self.assertEqual(response.data['status_label'], 'Ожидает суда')
        self.assertEqual(response.data['service_type'], 'court')
        self.assertIsNone(response.data['slot'])
        self.assertIsNone(response.data['slot_start_time'])
        self.assertEqual(response.data['scheduled_date'], court_date.isoformat())
        self.assertEqual(response.data['estimated_price'], '14000.00')
        self.assertIsNone(response.data['final_price'])
        self.assertEqual(response.data['status_history'][-1]['status'], 'awaiting_court')

        # День суда целиком скрывает обычные слоты этого юриста.
        slots = self.client.get(
            f'/api/time-slots/?lawyer={self.lawyer.id}'
            f'&service={self.consultation.id}&date={court_date.isoformat()}',
        )
        self.assertEqual(slots.status_code, status.HTTP_200_OK)
        self.assertEqual(list(slots.data['results']), [])

        # Прямая попытка записаться на слот в день суда тоже запрещена.
        hidden_slot = TimeSlot.objects.get(
            lawyer=self.lawyer, service=self.consultation,
            start_time__date=court_date,
        )
        direct = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.consultation.id,
            'slot': hidden_slot.id,
        }, format='json')
        self.assertEqual(direct.status_code, status.HTTP_400_BAD_REQUEST)

        # Юрист не может создать слот на день суда.
        self.client.force_authenticate(self.lawyer)
        another_start = court_start + timedelta(hours=2)
        create_slot = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': another_start.isoformat(),
            'end_time': (another_start + timedelta(minutes=30)).isoformat(),
        }, format='json')
        self.assertEqual(create_slot.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('start_time', create_slot.data)

        # Вторая судебная запись на ту же дату запрещена.
        self.client.force_authenticate(self.other_client)
        duplicate = self.client.post(
            '/api/appointments/', self._court_payload(court_date), format='json',
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('scheduled_date', duplicate.data)

    def test_court_booking_validates_date(self):
        self.client.force_authenticate(self.client_user)
        missing = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id, 'service': self.court.id,
        }, format='json')
        self.assertEqual(missing.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('scheduled_date', missing.data)

        past = timezone.localdate() - timedelta(days=1)
        past_response = self.client.post(
            '/api/appointments/', self._court_payload(past), format='json',
        )
        self.assertEqual(past_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('scheduled_date', past_response.data)

    def test_court_status_flow_and_price_calculation(self):
        court_date = timezone.localdate()
        self.client.force_authenticate(self.client_user)
        created = self.client.post(
            '/api/appointments/', self._court_payload(court_date), format='json',
        )
        appointment_id = created.data['id']

        # Нельзя указать часы до отметки «Суд проведён».
        self.client.force_authenticate(self.lawyer)
        too_early = self.client.post(
            f'/api/appointments/{appointment_id}/set-hours/',
            {'worked_hours': '4'}, format='json',
        )
        self.assertEqual(too_early.status_code, status.HTTP_400_BAD_REQUEST)

        # Другой юрист не может отметить суд.
        self.client.force_authenticate(self.admin)
        admin_done = self.client.post(f'/api/appointments/{appointment_id}/court-done/')
        self.assertEqual(admin_done.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.lawyer)
        done = self.client.post(f'/api/appointments/{appointment_id}/court-done/')
        self.assertEqual(done.status_code, status.HTTP_200_OK)
        self.assertEqual(done.data['status'], 'court_done')
        self.assertEqual(done.data['status_label'], 'Суд проведён')

        invalid = self.client.post(
            f'/api/appointments/{appointment_id}/set-hours/',
            {'worked_hours': '0'}, format='json',
        )
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)

        # Единая формула: final = max(base_price, max(часы, min_hours) * hourly_rate).
        # 4 часа: max(14000, max(4, 2) * 5000) = 20000.
        hours = self.client.post(
            f'/api/appointments/{appointment_id}/set-hours/',
            {'worked_hours': '4'}, format='json',
        )
        self.assertEqual(hours.status_code, status.HTTP_200_OK)
        self.assertEqual(hours.data['status'], 'price_calculated')
        self.assertEqual(hours.data['status_label'], 'Цена рассчитана')
        self.assertEqual(hours.data['worked_hours'], '4.00')
        self.assertEqual(hours.data['final_price'], '20000.00')

        # В пределах минимума итог равен базовой цене.
        appointment = Appointment.objects.get(pk=appointment_id)
        from core.utils import calculate_court_price
        self.assertEqual(
            calculate_court_price(appointment.service, Decimal('1.5')),
            Decimal('14000.00'),
        )
        self.assertEqual(
            calculate_court_price(appointment.service, Decimal('2')),
            Decimal('14000.00'),
        )

        # Оплатить может только клиент записи.
        self.client.force_authenticate(self.other_client)
        foreign_pay = self.client.post(f'/api/appointments/{appointment_id}/pay/')
        # Чужая запись скрыта из queryset клиента — отвечаем 404.
        self.assertEqual(foreign_pay.status_code, status.HTTP_404_NOT_FOUND)

        self.client.force_authenticate(self.client_user)
        pay = self.client.post(f'/api/appointments/{appointment_id}/pay/')
        self.assertEqual(pay.status_code, status.HTTP_200_OK)
        self.assertEqual(pay.data['status'], 'paid')
        self.assertEqual(pay.data['status_label'], 'Оплачено')

        # Повторная оплата невозможна.
        again = self.client.post(f'/api/appointments/{appointment_id}/pay/')
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)

        stored = Appointment.objects.get(pk=appointment_id)
        statuses = [entry['status'] for entry in stored.status_history]
        self.assertEqual(statuses, [
            'awaiting_court', 'court_done', 'price_calculated', 'paid',
        ])

    def test_court_done_and_hours_rejected_before_court_date(self):
        court_date = timezone.localdate() + timedelta(days=5)
        self.client.force_authenticate(self.client_user)
        created = self.client.post(
            '/api/appointments/', self._court_payload(court_date), format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        appointment_id = created.data['id']
        expected = (
            'Нельзя подтвердить проведение суда до даты заседания. '
            f'Дата суда: {court_date.strftime("%d.%m.%Y")}'
        )

        self.client.force_authenticate(self.lawyer)
        done = self.client.post(f'/api/appointments/{appointment_id}/court-done/')
        self.assertEqual(done.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(done.data['detail'], expected)
        appointment = Appointment.objects.get(pk=appointment_id)
        self.assertEqual(appointment.status, 'awaiting_court')

        # Даже если статус уже «Суд проведён», часы до даты суда ввести нельзя.
        Appointment.objects.filter(pk=appointment_id).update(status='court_done')
        hours = self.client.post(
            f'/api/appointments/{appointment_id}/set-hours/',
            {'worked_hours': '3'}, format='json',
        )
        self.assertEqual(hours.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(hours.data['detail'], expected)
        appointment.refresh_from_db()
        self.assertIsNone(appointment.final_price)
        self.assertIsNone(appointment.worked_hours)

    # ---------- Составление документа ----------

    def test_document_booking_calculates_due_date_and_status_flow(self):
        from core.utils import add_working_days

        today = timezone.localdate()
        expected_due = add_working_days(today, self.document.deadline_days)
        self.assertGreater(expected_due, today)
        self.assertLess(expected_due.weekday(), 5)

        self.client.force_authenticate(self.client_user)
        created = self.client.post(
            '/api/appointments/', self._document_payload('Составить иск о разводе'),
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['status'], 'accepted')
        self.assertEqual(created.data['status_label'], 'Принята')
        self.assertEqual(created.data['service_type'], 'document')
        self.assertIsNone(created.data['slot'])
        self.assertIsNone(created.data['slot_start_time'])
        self.assertEqual(created.data['task_description'], 'Составить иск о разводе')
        self.assertEqual(created.data['due_date'], expected_due.isoformat())
        self.assertEqual(created.data['estimated_price'], '4000.00')
        appointment_id = created.data['id']

        # Документ не блокирует слоты и дни: слот на сегодня/завтра остаётся свободным.
        slot_start = timezone.now() + timedelta(days=1)
        slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=slot_start, end_time=slot_start + timedelta(minutes=30),
        )
        slots = self.client.get(f'/api/time-slots/?lawyer={self.lawyer.id}')
        self.assertEqual(slots.status_code, status.HTTP_200_OK)
        self.assertIn(slot.id, [item['id'] for item in slots.data['results']])
        slot.refresh_from_db()
        self.assertFalse(slot.is_booked)

        # Нельзя перевести документ в работу до принятия? Принята -> В работе -> Готово.
        self.client.force_authenticate(self.lawyer)
        start_work = self.client.post(
            f'/api/appointments/{appointment_id}/start-work/',
        )
        self.assertEqual(start_work.status_code, status.HTTP_200_OK)
        self.assertEqual(start_work.data['status'], 'in_progress')
        self.assertEqual(start_work.data['status_label'], 'В работе')

        # Оплатить раньше готовности нельзя.
        self.client.force_authenticate(self.client_user)
        early_pay = self.client.post(f'/api/appointments/{appointment_id}/pay/')
        self.assertEqual(early_pay.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(self.lawyer)
        ready = self.client.post(f'/api/appointments/{appointment_id}/mark-ready/')
        self.assertEqual(ready.status_code, status.HTTP_200_OK)
        self.assertEqual(ready.data['status'], 'ready')
        self.assertEqual(ready.data['status_label'], 'Готово')

        self.client.force_authenticate(self.client_user)
        pay = self.client.post(f'/api/appointments/{appointment_id}/pay/')
        self.assertEqual(pay.status_code, status.HTTP_200_OK)
        self.assertEqual(pay.data['status'], 'paid')

        stored = Appointment.objects.get(pk=appointment_id)
        self.assertEqual(
            [entry['status'] for entry in stored.status_history],
            ['accepted', 'in_progress', 'ready', 'paid'],
        )

    def test_document_booking_does_not_require_task_description(self):
        """Документ оформляется без описания задачи: срок и цена в карточке."""
        self.client.force_authenticate(self.client_user)
        created = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id, 'service': self.document.id,
        }, format='json')
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['status'], 'accepted')
        self.assertEqual(created.data['status_label'], 'Принята')
        self.assertEqual(created.data['task_description'], '')
        self.assertIsNone(created.data['slot'])
        self.assertIsNotNone(created.data['due_date'])
        stored = Appointment.objects.get(pk=created.data['id'])
        self.assertEqual(stored.task_description, '')

    def test_add_working_days_skips_weekends(self):
        from core.utils import add_working_days
        friday = datetime(2026, 12, 18).date()
        self.assertEqual(add_working_days(friday, 1), datetime(2026, 12, 21).date())
        self.assertEqual(add_working_days(friday, 3), datetime(2026, 12, 23).date())

    def test_legacy_court_service_counts_in_competence_and_rating(self):
        from core.competence import calculate_competence
        from core.utils import update_lawyer_rating

        # Старая судебная запись: appointment_type ещё consultation,
        # но услуга относится к суду — она должна учитываться.
        Appointment.objects.create(
            client=self.client_user,
            lawyer=self.lawyer,
            service=self.court,
            appointment_type=Appointment.APPOINTMENT_TYPE_CONSULTATION,
            status='completed',
            outcome='win',
            outcome_verified=True,
            estimated_price=Decimal('14000'),
            predicted_success=0.5,
        )
        # Старая консультация с исходом учитываться не должна.
        Appointment.objects.create(
            client=self.client_user,
            lawyer=self.lawyer,
            service=self.consultation,
            appointment_type=Appointment.APPOINTMENT_TYPE_CONSULTATION,
            status='completed',
            outcome='win',
            outcome_verified=True,
            estimated_price=Decimal('1500'),
            predicted_success=0.5,
        )

        score = calculate_competence(self.lawyer)
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_total_cases, 1)
        self.assertEqual(self.lawyer.competence_wins, 1)
        self.assertEqual(score, Decimal('0.571'))

        update_lawyer_rating(self.lawyer)
        self.lawyer.refresh_from_db()
        # Одно судебное дело: (1 + 2.5) / (1 + 5) = 0.5833; отзывов нет (0.5).
        # 0.6 * 0.5833 + 0.4 * 0.5 = 0.55.
        self.assertEqual(self.lawyer.success_score, 0.55)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_lawyer_records_past_court_case_and_admin_verification_updates_rating(self):
        # Клиент появляется в списке для формы после первой записи к юристу.
        Appointment.objects.create(
            client=self.client_user,
            lawyer=self.lawyer,
            service=self.consultation,
            status='completed',
            estimated_price=Decimal('1500'),
            predicted_success=0.5,
        )
        self.client.force_authenticate(self.lawyer)
        clients = self.client.get('/api/appointments/court-clients/')
        self.assertEqual(clients.status_code, status.HTTP_200_OK)
        self.assertIn(self.client_user.id, [row['id'] for row in clients.data])

        initial_success = self.lawyer.success_score
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.competence_total_cases, 0)

        document = SimpleUploadedFile(
            'decision.pdf', b'%PDF-1.4 court decision',
            content_type='application/pdf',
        )
        past_date = (timezone.localdate() - timedelta(days=3)).isoformat()
        created = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': past_date,
            'case_number': '2-777/2026',
            'outcome': 'win',
            'worked_hours': '4',
            'outcome_document': document,
        }, format='multipart')

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['appointment_type'], 'court_case')
        self.assertEqual(created.data['status'], 'completed')
        self.assertEqual(created.data['status_label'], 'Проведена')
        self.assertEqual(created.data['outcome'], 'win')
        self.assertFalse(created.data['outcome_verified'])
        self.assertEqual(created.data['case_number'], '2-777/2026')
        self.assertEqual(created.data['court_date'], past_date)
        self.assertEqual(created.data['service_type'], 'court')
        self.assertEqual(created.data['final_price'], '20000.00')
        self.assertIsNone(created.data['slot'])
        self.assertIsNotNone(created.data['outcome_document_url'])

        # До проверки администратором исход и документ не влияют на рейтинг.
        self.lawyer.refresh_from_db()
        self.assertEqual(self.lawyer.success_score, initial_success)
        self.assertEqual(self.lawyer.competence_total_cases, 0)
        self.assertEqual(self.lawyer.competence_score, Decimal('0.500'))

        self.client.force_authenticate(self.admin)
        pending = self.client.get('/api/appointments/outcome-review/?verification=pending')
        self.assertIn(created.data['id'], [row['id'] for row in pending.data])
        approved = self.client.post(
            f"/api/appointments/{created.data['id']}/verify-outcome/",
            {'decision': 'approve', 'note': 'Решение суда проверено'},
            format='json',
        )
        self.assertEqual(approved.status_code, status.HTTP_200_OK)
        self.assertTrue(approved.data['outcome_verified'])

        self.lawyer.refresh_from_db()
        self.assertGreater(self.lawyer.success_score, initial_success)
        self.assertEqual(self.lawyer.competence_total_cases, 1)
        self.assertEqual(self.lawyer.competence_wins, 1)
        # (1 + 3) / (1 + 2*3) = 4/7 = 0.571.
        self.assertEqual(self.lawyer.competence_score, Decimal('0.571'))

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_record_court_case_validation_and_permissions(self):
        past_date = (timezone.localdate() - timedelta(days=1)).isoformat()
        future_date = (timezone.localdate() + timedelta(days=1)).isoformat()
        document = lambda name='decision.pdf': SimpleUploadedFile(
            name, b'%PDF-1.4 court decision', content_type='application/pdf',
        )

        self.client.force_authenticate(self.client_user)
        denied = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': past_date,
            'outcome': 'win',
            'outcome_document': document(),
        }, format='multipart')
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.lawyer)
        no_document = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': past_date,
            'outcome': 'win',
        }, format='multipart')
        self.assertEqual(no_document.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('outcome_document', no_document.data)

        future = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': future_date,
            'outcome': 'loss',
            'outcome_document': document(),
        }, format='multipart')
        self.assertEqual(future.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('court_date', future.data)

        bad_client = self.client.post('/api/appointments/record-court-case/', {
            'client': self.admin.id,
            'court_date': past_date,
            'outcome': 'loss',
            'outcome_document': document(),
        }, format='multipart')
        self.assertEqual(bad_client.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('client', bad_client.data)

        bad_outcome = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': past_date,
            'outcome': 'draw',
            'outcome_document': document(),
        }, format='multipart')
        self.assertEqual(bad_outcome.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('outcome', bad_outcome.data)

        self.assertEqual(Appointment.objects.filter(
            appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
        ).count(), 0)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_record_court_case_creates_court_service_when_missing(self):
        self.court.delete()
        self.assertFalse(Service.objects.filter(service_type='court').exists())
        document = SimpleUploadedFile(
            'decision.pdf', b'%PDF-1.4 court decision',
            content_type='application/pdf',
        )
        self.client.force_authenticate(self.lawyer)
        response = self.client.post('/api/appointments/record-court-case/', {
            'client': self.client_user.id,
            'court_date': (timezone.localdate() - timedelta(days=2)).isoformat(),
            'outcome': 'settled',
            'outcome_document': document,
        }, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['service_type'], 'court')
        self.assertEqual(response.data['outcome'], 'settled')
        self.assertTrue(Service.objects.filter(service_type='court').exists())

    # ---------- Каталог услуг ----------

    def test_services_api_exposes_type_and_pricing_fields(self):
        response = self.client.get('/api/services/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rows = response.data['results'] if isinstance(response.data, dict) else response.data
        by_name = {item['name']: item for item in rows}
        court = by_name['Представительство в суде']
        self.assertEqual(court['service_type'], 'court')
        self.assertEqual(court['min_hours'], '2.00')
        self.assertEqual(court['hourly_rate'], '5000.00')
        document = by_name['Составление документа']
        self.assertEqual(document['service_type'], 'document')
        self.assertEqual(document['deadline_days'], 3)
        consult = by_name['Консультация']
        self.assertEqual(consult['service_type'], 'consultation')

        # Профиль юриста и каталог юристов тоже отдают параметры услуг.
        profile = self.client.get(f'/api/lawyers/{self.lawyer.id}/')
        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        profile_services = {item['name']: item for item in profile.data['services']}
        self.assertEqual(profile_services['Представительство в суде']['service_type'], 'court')

    def test_service_serializer_validates_court_and_document_fields(self):
        self.client.force_authenticate(self.admin)
        bad_court = self.client.post('/api/services/', {
            'name': 'Суд без ставки', 'duration_minutes': 60,
            'base_price': '10000', 'service_type': 'court',
            'min_hours': '2', 'hourly_rate': '0',
        }, format='json')
        self.assertEqual(bad_court.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('hourly_rate', bad_court.data)

        bad_doc = self.client.post('/api/services/', {
            'name': 'Документ без срока', 'duration_minutes': 60,
            'base_price': '3000', 'service_type': 'document',
            'deadline_days': 0,
        }, format='json')
        self.assertEqual(bad_doc.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('deadline_days', bad_doc.data)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AuthTestCase(APITestCase):
    def test_public_signup_always_creates_client(self):
        response = self.client.post('/api/auth/users/', {
            'username': 'newuser',
            'email': 'new@test.local',
            'password': 'strongpass123',
            'role': 'admin',
            'is_lawyer': True,
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(username='newuser')
        self.assertEqual(user.role, 'client')
        self.assertFalse(user.is_lawyer)
        self.assertFalse(user.is_staff)

    def test_login_returns_role(self):
        User.objects.create_user(
            username='client', password='pass12345', email='c@test.local', role='client',
        )
        response = self.client.post('/api/auth/token/', {
            'username': 'client', 'password': 'pass12345',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['role'], 'client')
        self.assertIn('access', response.data)

    def test_login_returns_lawyer_for_stale_role(self):
        """is_lawyer главнее устаревшего role='client' в ответе на логин."""
        user = User.objects.create_user(
            username='nata', password='pass12345', email='nata@test.local',
            role='lawyer', is_lawyer=True, diploma_status='approved',
        )
        User.objects.filter(pk=user.pk).update(role='client')

        response = self.client.post('/api/auth/token/', {
            'username': 'nata', 'password': 'pass12345',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['role'], 'lawyer')
        self.assertTrue(response.data['is_lawyer'])


class SeedDemoTestCase(APITestCase):
    """Демо-данные не генерируют свободные слоты автоматически."""

    def test_seed_demo_does_not_generate_free_slots(self):
        from io import StringIO

        call_command('seed_demo', stdout=StringIO())

        lawyer = User.objects.get(username='lawyer')
        free_future = TimeSlot.objects.filter(
            lawyer=lawyer,
            is_booked=False,
            start_time__gte=timezone.now(),
        )
        self.assertFalse(free_future.exists())
        # Для истории и заявки демо-слоты заняты, а не предлагаются клиентам.
        self.assertTrue(
            TimeSlot.objects.filter(lawyer=lawyer, is_booked=True).exists()
        )

        # Повторный запуск не создаёт свободных слотов тоже.
        call_command('seed_demo', stdout=StringIO())
        self.assertFalse(free_future.exists())


class CategoryScoringTestCase(APITestCase):
    """Скоринг слов и документов, настраиваемый в админке категорий."""

    def test_keyword_entries_support_weights_and_legacy_strings(self):
        from core.utils import keyword_entries

        entries = keyword_entries([
            {'word': 'развод', 'weight': 7},
            'алименты',
            {'word': 'брак', 'weight': 99},
        ])

        self.assertEqual(entries[0], ('развод', 7))
        self.assertEqual(entries[1], ('алименты', 3))
        # Вес ограничен диапазоном 1–10.
        self.assertEqual(entries[2], ('брак', 10))

    def test_document_score_uses_weights_and_required_flag(self):
        from core.utils import score_documents

        docs = [
            {'name': 'Паспорт', 'weight': 5, 'required': True},
            {'name': 'Чек', 'weight': 1, 'required': False},
        ]
        result = score_documents(docs, ['Паспорт'])

        self.assertEqual(result['score'], 83)
        self.assertEqual(result['matched_weight'], 5)
        self.assertEqual(result['total_weight'], 6)
        self.assertEqual(result['missing'], ['Чек'])
        self.assertEqual(result['missing_required'], [])
        self.assertTrue(result['ready'])

    def test_not_required_documents_are_excluded_from_scoring(self):
        """Документ со статусом not_required не входит в знаменатель."""
        from core.utils import score_documents

        docs = [
            {'name': 'Паспорт', 'weight': 5, 'status': 'required'},
            {'name': 'Госпошлина', 'weight': 7, 'status': 'not_required'},
            {'name': 'Доверенность', 'weight': 3, 'status': 'optional'},
        ]
        result = score_documents(docs, ['Паспорт', 'Доверенность'])

        self.assertEqual(result['total_weight'], 8)
        self.assertEqual(result['matched_weight'], 8)
        self.assertEqual(result['score'], 100)
        self.assertNotIn('Госпошлина', result['missing'])
        self.assertTrue(result['ready'])

    def test_only_problem_documents_are_returned(self):
        """Базовый пакет отключён: остаются только документы по проблеме."""
        from core.utils import analyze_problem

        categories = [
            {
                'id': 1,
                'name': 'Семейное право',
                'keywords': [],
                'base_success_rate': 0.74,
                'required_docs': [],
            },
        ]
        result = analyze_problem('развод и раздел имущества', categories)

        self.assertEqual(result['documents']['base'], [])
        self.assertTrue(result['documents']['specific'])
        self.assertTrue(result['category_note'])

    def test_documents_are_built_from_code_without_db_model(self):
        """Логика документов живёт в problem_docs.py, отдельной модели нет."""
        from core import models as core_models

        self.assertFalse(hasattr(core_models, 'ProblemDocument'))
        self.assertEqual(
            sorted(
                name for name, value in vars(core_models).items()
                if isinstance(value, type)
                and issubclass(value, core_models.models.Model)
                and value is not core_models.models.Model
            ),
            ['Appointment', 'Category', 'Review', 'Service', 'TimeSlot'],
        )

        Category.objects.create(
            name='Трудовое право',
            keywords=[{'word': 'увольнение', 'weight': 5}],
            required_docs=[],
        )

        response = self.client.post(
            '/api/analyze/', {'text': 'меня незаконно уволили с работы'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        documents = response.data['documents']
        self.assertEqual(documents['base'], [])
        names = [doc['name'] for doc in documents['specific']]
        self.assertIn('Паспорт', names)
        self.assertIn('Трудовой договор', names)
        self.assertNotIn('Документ об уплате госпошлины', names)
        checklist = [doc['name'] for doc in response.data['category']['required_docs']]
        self.assertIn('Паспорт', checklist)
        self.assertIn('Трудовой договор', checklist)

    def test_score_documents_endpoint(self):
        category = Category.objects.create(
            name='Семейное право',
            keywords=[{'word': 'развод', 'weight': 5}],
            required_docs=[
                {'name': 'Паспорт', 'weight': 5, 'required': True},
                {'name': 'Свидетельство о браке', 'weight': 3, 'required': True},
                {'name': 'Чек', 'weight': 1, 'required': False},
            ],
        )

        response = self.client.post('/api/analyze/documents/', {
            'category': category.id,
            'documents': ['Паспорт', 'Чек'],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['score'], 67)
        self.assertEqual(
            response.data['missing_required'], ['Свидетельство о браке'],
        )
        self.assertFalse(response.data['ready'])

    def test_admin_parser_reads_weighted_lines(self):
        from core.admin import parse_docs_text, parse_keywords_text

        self.assertEqual(
            parse_keywords_text('развод | 5\nалименты\n\n# комментарий'),
            [
                {'word': 'развод', 'weight': 5},
                {'word': 'алименты', 'weight': 3},
            ],
        )
        self.assertEqual(
            parse_docs_text('Паспорт | 5 | обязательный\nЧек | 1 | нет'),
            [
                {'name': 'Паспорт', 'weight': 5, 'required': True},
                {'name': 'Чек', 'weight': 1, 'required': False},
            ],
        )


class ProblemDataFixesTestCase(APITestCase):
    """Проверка новых ключевых слов, документов и целевой уверенности."""

    CATEGORY_NAMES = [
        'Семейное право',
        'Трудовое право',
        'Жилищное право',
        'Защита прав потребителей',
        'Дорожное движение',
        'Наследственное право',
    ]

    def setUp(self):
        for name in self.CATEGORY_NAMES:
            Category.objects.create(
                name=name, keywords=[], base_success_rate=0.6,
                required_docs=[],
            )
        call_command('fix_problems_data', verbosity=0)

    def _analyze(self, text):
        response = self.client.post(
            '/api/analyze/', {'text': text}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def _docs(self, data):
        return {doc['name']: doc for doc in data['documents']['specific']}

    def test_fix_problems_data_removes_false_leave_and_is_idempotent(self):
        housing = Category.objects.get(name='Жилищное право')
        housing.keywords = [{'word': 'отпуск', 'weight': 3}]
        housing.save(update_fields=['keywords'])
        labor = Category.objects.get(name='Трудовое право')
        labor.keywords = [{'word': 'отпуск', 'weight': 3}]
        labor.save(update_fields=['keywords'])

        call_command('fix_problems_data', verbosity=0)
        housing.refresh_from_db()
        labor.refresh_from_db()

        housing_words = [item['word'] for item in housing.keywords]
        self.assertNotIn('отпуск', housing_words)
        self.assertIn('ук не реагирует', housing_words)
        self.assertIn('трещины', housing_words)
        self.assertIn('отпуск', [item['word'] for item in labor.keywords])

        first = list(housing.keywords)
        call_command('fix_problems_data', verbosity=0)
        housing.refresh_from_db()
        self.assertEqual(housing.keywords, first)

    def test_online_order_keywords_docs_and_hint(self):
        data = self._analyze('посылка не пришла')
        self.assertEqual(data['category']['name'], 'Защита прав потребителей')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'online_order')
        self.assertIn('0,5%', data['problem_type']['hint'])
        self.assertIn('23.1', data['problem_type']['hint'])

        docs = self._docs(data)
        expected = {
            'Паспорт': (1, True),
            'Чек/квитанция об оплате или предоплате': (4, True),
            'Трек-номер отправления': (5, True),
            'Скриншот заказа с обещанной датой доставки': (3, True),
            'Переписка с продавцом/службой доставки': (3, True),
            'Заявление на розыск (если было)': (4, False),
            'Претензия продавцу/перевозчику': (5, True),
        }
        for name, (weight, required) in expected.items():
            self.assertIn(name, docs)
            self.assertEqual(docs[name]['weight'], weight)
            self.assertEqual(docs[name]['required'], required)
        self.assertNotIn('Гарантийный талон', docs)
        self.assertNotIn('Заключение сервисного центра', docs)

    def test_will_dispute_keywords_and_docs(self):
        data = self._analyze('оспаривание завещания в суде')
        self.assertEqual(data['category']['name'], 'Наследственное право')
        self.assertGreaterEqual(data['confidence'], 80)
        self.assertEqual(data['problem_type']['key'], 'will_dispute')

        docs = self._docs(data)
        self.assertNotIn('Свидетельство о праве на наследство', docs)
        self.assertEqual(
            docs['Исковое заявление об оспаривании завещания']['weight'], 5,
        )
        self.assertEqual(
            docs['Доказательства недееспособности/принуждения '
                 '(медзаключения, переписка, свидетели)']['weight'], 4,
        )
        self.assertEqual(docs['Квитанция об оплате госпошлины']['weight'], 2)

    def test_alimony_keywords_and_docs(self):
        data = self._analyze('взыскание алиментов на ребёнка')
        self.assertEqual(data['category']['name'], 'Семейное право')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'alimony')

        docs = self._docs(data)
        self.assertEqual(
            docs['Исковое заявление / заявление о судебном приказе']['weight'],
            5,
        )
        self.assertEqual(
            docs['Свидетельство об установлении отцовства (если брака '
                 'не было)']['weight'], 2,
        )
        self.assertEqual(
            docs['Справка о регистрации ребёнка по месту жительства']['weight'],
            2,
        )

    def test_uk_negligence_keywords_and_docs(self):
        data = self._analyze('УК не реагирует на жалобы')
        self.assertEqual(data['category']['name'], 'Жилищное право')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'uk_negligence')

        docs = self._docs(data)
        expected = {
            'Паспорт': (1, True),
            'Выписка из ЕГРН или договор соцнайма': (2, True),
            'Копия жалобы в УК с отметкой о приёме или почтовая квитанция': (
                4, True,
            ),
            'Ответ УК или подтверждение его отсутствия': (3, True),
            'Фото/видеофиксация проблемы': (3, True),
            'Акт осмотра/замера (при наличии)': (2, False),
            'Скриншоты переписки в приложении/диспетчерской': (2, True),
        }
        for name, (weight, required) in expected.items():
            self.assertIn(name, docs)
            self.assertEqual(docs[name]['weight'], weight)
            self.assertEqual(docs[name]['required'], required)

    def test_ddu_delay_keywords_docs_and_no_false_leave(self):
        data = self._analyze('застройщик не сдал квартиру в срок')
        self.assertEqual(data['category']['name'], 'Жилищное право')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'ddu_delay')

        matched = ' '.join(data.get('matched_keywords') or []).lower()
        self.assertNotIn('отпуск', matched)
        self.assertNotIn('отпу', matched)

        docs = self._docs(data)
        self.assertEqual(
            docs['Расчёт неустойки (цена ДДУ × 1/300 ставки ЦБ × дни '
                 'просрочки × 2)']['weight'], 4,
        )
        self.assertEqual(docs['Платёжные документы по ДДУ']['weight'], 3)
        self.assertEqual(
            docs['Уведомление о готовности к приёмке / акт осмотра '
                 '(при наличии)']['weight'], 3,
        )

    def test_ddu_defects_keywords_docs_and_hint(self):
        data = self._analyze('в новостройке трещины в стенах')
        self.assertEqual(data['category']['name'], 'Жилищное право')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'ddu_defects')
        self.assertIn('5 лет', data['problem_type']['hint'])
        self.assertIn('214', data['problem_type']['hint'])

        docs = self._docs(data)
        expected = {
            'Паспорт': (1, True),
            'ДДУ': (5, True),
            'Акт приёма-передачи': (4, True),
            'Акт осмотра с фиксацией дефектов': (5, True),
            'Фото/видео дефектов с датами': (4, True),
            'Заключение строительно-технической экспертизы (при наличии)': (
                5, False,
            ),
            'Претензия застройщику с доказательством вручения': (4, True),
        }
        for name, (weight, required) in expected.items():
            self.assertIn(name, docs)
            self.assertEqual(docs[name]['weight'], weight)
            self.assertEqual(docs[name]['required'], required)

    def test_consumer_defect_keywords_docs(self):
        data = self._analyze('телефон сломался на гарантии')
        self.assertEqual(data['category']['name'], 'Защита прав потребителей')
        self.assertGreaterEqual(data['confidence'], 85)
        self.assertEqual(data['problem_type']['key'], 'consumer_defect')

        docs = self._docs(data)
        self.assertEqual(
            docs['Копия претензии с отметкой о вручении / почтовая квитанция']
            ['weight'],
            3,
        )

    def test_consumer_forced_subscription_keywords_docs(self):
        data = self._analyze('навязали платную подписку')
        self.assertEqual(data['category']['name'], 'Защита прав потребителей')
        self.assertGreaterEqual(data['confidence'], 90)
        self.assertEqual(
            data['problem_type']['key'], 'consumer_forced_subscription',
        )

        docs = self._docs(data)
        self.assertEqual(
            docs['Доказательства навязывания (скриншоты экрана, '
                 'автопродление)']['weight'], 4,
        )
        self.assertEqual(docs['Переписка с поддержкой']['weight'], 3)

    def test_undefined_category_has_no_success_rate(self):
        data = self._analyze('щщщщщщщщщщщщ')
        self.assertIsNone(data['category'].get('id'))
        self.assertNotIn('success_rate', data)

    def test_thirty_problem_phrases_have_category_type_and_docs(self):
        """30 новых фраз: верная категория, тип проблемы и полный пакет."""
        passport = 'Паспорт'
        cases = [
            (
                'Товар пришёл с браком, хочу вернуть деньги',
                'Защита прав потребителей', 'consumer_defect',
                ['Чек', 'Гарантийный талон',
                 'Заключение сервисного центра', 'Претензия продавцу',
                 'Копия претензии с отметкой о вручении / почтовая '
                 'квитанция'],
            ),
            (
                'Не доставили заказ в срок, требую компенсацию',
                'Защита прав потребителей', 'online_order',
                ['Чек/квитанция об оплате или предоплате',
                 'Трек-номер отправления',
                 'Скриншот заказа с обещанной датой доставки',
                 'Переписка с продавцом/службой доставки',
                 'Заявление на розыск (если было)',
                 'Претензия продавцу/перевозчику'],
            ),
            (
                'Отказали в возврате товара надлежащего качества '
                'в течение 14 дней',
                'Защита прав потребителей', 'return_goods',
                ['Чек', 'Подтверждение товарного вида (фото, ярлыки)',
                 'Претензия'],
            ),
            (
                'Навязали платную подписку при оформлении услуги',
                'Защита прав потребителей',
                'consumer_forced_subscription',
                ['Договор', 'Выписка по допуслуге', 'Претензия',
                 'Доказательства навязывания (скриншоты экрана, '
                 'автопродление)', 'Переписка с поддержкой'],
            ),
            (
                'Списали деньги за автопродление без уведомления',
                'Защита прав потребителей',
                'consumer_forced_subscription',
                ['Договор', 'Выписка по допуслуге', 'Претензия',
                 'Доказательства навязывания (скриншоты экрана, '
                 'автопродление)', 'Переписка с поддержкой'],
            ),
            (
                'Услуга оказана некачественно, результат не соответствует '
                'заявленному',
                'Защита прав потребителей', 'service_quality',
                ['Договор на оказание услуги', 'Чек/выписка об оплате',
                 'Документы о результате услуги (фото/видео, акты)',
                 'Переписка с исполнителем',
                 'Заключение эксперта о недостатках',
                 'Претензия исполнителю с доказательством вручения'],
            ),
            (
                'В договоре есть пункт, по которому мне отказывают '
                'в возврате средств',
                'Защита прав потребителей', 'contract_refund',
                ['Договор с условием о возврате', 'Чек/выписка об оплате',
                 'Переписка с контрагентом',
                 'Требование (претензия) о возврате средств',
                 'Доказательства направления претензии'],
            ),
            (
                'Продавец не предоставил полную информацию о товаре, '
                'из‑за этого купил неподходящий',
                'Защита прав потребителей', 'consumer_info',
                ['Чек/скриншот заказа',
                 'Скриншоты страницы сайта/описания товара',
                 'Фото полученного товара и маркировки',
                 'Переписка с продавцом', 'Претензия продавцу'],
            ),
            (
                'Застройщик просрочил сдачу квартиры, хочу неустойку',
                'Жилищное право', 'ddu_delay',
                ['ДДУ', 'Претензия с доказательством вручения',
                 'Переписка',
                 'Расчёт неустойки (цена ДДУ × 1/300 ставки ЦБ × дни '
                 'просрочки × 2)',
                 'Платёжные документы по ДДУ',
                 'Уведомление о готовности к приёмке / акт осмотра '
                 '(при наличии)'],
            ),
            (
                'В квартире по ДДУ обнаружены строительные дефекты, '
                'застройщик не устраняет',
                'Жилищное право', 'ddu_defects',
                ['ДДУ', 'Акт приёма-передачи',
                 'Акт осмотра с фиксацией дефектов',
                 'Фото/видео дефектов с датами',
                 'Заключение строительно-технической экспертизы '
                 '(при наличии)',
                 'Претензия застройщику с доказательством вручения',
                 'Гарантийное письмо застройщика',
                 'Требование об устранении недостатков'],
            ),
            (
                'УК не реагирует на заявки, коммунальные услуги '
                'оказываются с перебоями',
                'Жилищное право', 'uk_negligence',
                ['Выписка из ЕГРН или договор соцнайма',
                 'Копия жалобы в УК с отметкой о приёме или почтовая '
                 'квитанция',
                 'Ответ УК или подтверждение его отсутствия',
                 'Фото/видеофиксация проблемы',
                 'Акт осмотра/замера (при наличии)',
                 'Скриншоты переписки в приложении/диспетчерской',
                 'Жалоба в ГЖИ/орган жилищного надзора',
                 'Ответ/предписание ГЖИ'],
            ),
            (
                'Тур отменили, деньги не возвращают',
                'Защита прав потребителей', 'tourism_quality',
                ['Договор на туристическую услугу', 'Чек/выписка об оплате',
                 'Фото/видео и акты', 'Переписка с туроператором',
                 'Претензия'],
            ),
            (
                'При оформлении кредита навязали страховку, хочу '
                'отказаться и вернуть деньги',
                'Защита прав потребителей', 'imposed_insurance',
                ['Кредитный договор', 'Договор страхования',
                 'Заявление об отказе от страховки',
                 'Чек/выписка об оплате страховой премии',
                 'Переписка с банком/страховой',
                 'Претензия в банк/страховую компанию'],
            ),
            (
                'Скрытые комиссии в выписке по счёту, не предупреждали '
                'при заключении договора',
                'Защита прав потребителей', 'hidden_fees',
                ['Договор с банком/организацией', 'Выписка по счёту',
                 'Тарифы и условия обслуживания',
                 'Переписка с банком/поддержкой',
                 'Претензия о возврате удержанных сумм'],
            ),
            (
                'Исполнитель нарушил сроки выполнения работ, хочу '
                'расторгнуть договор и вернуть аванс',
                'Защита прав потребителей', 'service_deadline',
                ['Договор на выполнение работ/услуг',
                 'Чек/выписка об оплате аванса',
                 'Переписка и акты выполненных работ',
                 'Претензия с требованием вернуть аванс',
                 'Расчёт неустойки и убытков'],
            ),
            (
                'Ремонт по гарантии сделали некачественно, дефект остался',
                'Защита прав потребителей', 'warranty_repair',
                ['Чек/квитанция об оплате', 'Гарантийный талон',
                 'Квитанция/акт приёма товара в ремонт',
                 'Заключение сервисного центра',
                 'Фото/видео дефекта после ремонта',
                 'Переписка с продавцом/сервисным центром',
                 'Претензия продавцу с доказательством вручения'],
            ),
            (
                'Отказали в гарантийном ремонте, ссылаясь на нарушение '
                'правил эксплуатации',
                'Защита прав потребителей', 'warranty_repair',
                ['Чек/квитанция об оплате', 'Гарантийный талон',
                 'Квитанция/акт приёма товара в ремонт',
                 'Заключение сервисного центра',
                 'Фото/видео дефекта после ремонта',
                 'Переписка с продавцом/сервисным центром',
                 'Претензия продавцу с доказательством вручения'],
            ),
            (
                'Цена на кассе оказалась выше, чем на ценнике',
                'Защита прав потребителей', 'price_mismatch',
                ['Чек', 'Фото ценника', 'Фото объявления о цене',
                 'Претензия продавцу'],
            ),
            (
                'Продали товар с истёкшим сроком годности',
                'Защита прав потребителей', 'expired_goods',
                ['Чек', 'Фото упаковки со сроком годности',
                 'Товар/упаковка', 'Претензия продавцу'],
            ),
            (
                'Не могу отключить услугу, поддержка не отвечает',
                'Защита прав потребителей', 'service_cancellation',
                ['Договор об оказании услуг',
                 'Заявление на отключение услуги',
                 'Переписка с поддержкой', 'Чек/выписка об оплате',
                 'Претензия исполнителю'],
            ),
            (
                'На сайте одни характеристики товара, в реальности — другие',
                'Защита прав потребителей', 'consumer_info',
                ['Чек/скриншот заказа',
                 'Скриншоты страницы сайта/описания товара',
                 'Фото полученного товара и маркировки',
                 'Переписка с продавцом', 'Претензия продавцу'],
            ),
            (
                'Отказали в обмене технически сложного товара с недостатком',
                'Защита прав потребителей', 'consumer_defect',
                ['Чек', 'Гарантийный талон',
                 'Заключение сервисного центра', 'Претензия продавцу',
                 'Копия претензии с отметкой о вручении / почтовая '
                 'квитанция'],
            ),
            (
                'Исполнитель не предоставил отчёт о выполненных работах',
                'Защита прав потребителей', 'service_report',
                ['Договор на выполнение работ/услуг',
                 'Чек/выписка об оплате',
                 'Требование о предоставлении отчёта',
                 'Переписка с исполнителем', 'Претензия исполнителю'],
            ),
            (
                'В отеле номер не соответствует описанию и фото на сайте',
                'Защита прав потребителей', 'tourism_quality',
                ['Договор на туристическую услугу', 'Чек/выписка об оплате',
                 'Фото/видео и акты', 'Переписка с туроператором',
                 'Претензия'],
            ),
            (
                'Перевозчик задержал рейс, из‑за этого пропустил '
                'стыковочный',
                'Защита прав потребителей', 'flight_delay',
                ['Авиабилет/маршрут-квитанция', 'Договор перевозки',
                 'Справка перевозчика о задержке рейса',
                 'Посадочный талон', 'Документы о расходах и убытках',
                 'Претензия перевозчику'],
            ),
            (
                'Не возвращают депозит за аренду, хотя имущество '
                'не повреждено',
                'Жилищное право', 'rent_deposit',
                ['Договор аренды/найма жилья',
                 'Акт приёма-передачи имущества',
                 'Платёжные документы о внесении депозита',
                 'Фото состояния имущества при выселении',
                 'Переписка с арендодателем',
                 'Претензия арендодателю'],
            ),
            (
                'В чеке лишние позиции, которых я не заказывал',
                'Защита прав потребителей', 'receipt_extra_items',
                ['Чек', 'Скриншот заказа', 'Выписка по счёту/карте',
                 'Фото/переписка с продавцом', 'Претензия продавцу'],
            ),
            (
                'Отказали в обслуживании без объяснения причин',
                'Защита прав потребителей', 'service_refusal',
                ['Договор/публичная оферта', 'Чек/подтверждение оплаты',
                 'Видео/аудиозапись или данные свидетелей',
                 'Жалоба/претензия', 'Переписка с организацией'],
            ),
            (
                'На сайте нет контактов продавца (юр. адрес, телефон, email)',
                'Защита прав потребителей', 'seller_contacts',
                ['Скриншоты страницы сайта', 'Чек/квитанция об оплате',
                 'Договор/оферта', 'Переписка с продавцом', 'Претензия'],
            ),
            (
                'Прислали не тот товар, продавец отказывается менять',
                'Защита прав потребителей', 'wrong_item',
                ['Чек/скриншот заказа',
                 'Фото полученного товара и упаковки',
                 'Переписка с продавцом',
                 'Документы об отправке/возврате товара',
                 'Претензия продавцу'],
            ),
        ]

        for text, category, key, docs in cases:
            with self.subTest(text=text):
                data = self._analyze(text)
                self.assertEqual(data['category']['name'], category)
                self.assertGreaterEqual(data['confidence'], 65)
                self.assertIsNotNone(data['problem_type'])
                self.assertEqual(data['problem_type']['key'], key)
                specific = self._docs(data)
                self.assertEqual(
                    list(specific.keys()),
                    [passport] + docs,
                )


    def test_forty_eight_problem_phrases_have_category_type_and_docs(self):
        """48 новых фраз: верная категория, тип проблемы и полный пакет."""
        cases = [
            (
                'Штраф за проезд на красный по камере: на момент фиксации сигнала светофора не было видно из‑за грузовика — есть запись с регистратора',
                'Дорожное движение', 'camera_fine',
                ['Паспорт', 'Постановление о штрафе', 'Фото/видеоматериалы с камеры', 'Запись видеорегистратора', 'Схема места нарушения', 'Жалоба на постановление', 'Документы на ТС и водительское удостоверение', 'Ходатайство о просмотре записи/истребовании материалов'],
            ),
            (
                'Лишили прав за отказ от медосвидетельствования, но сотрудник ДПС не разъяснил последствия — прошу отменить постановление',
                'Дорожное движение', 'rights_medical_exam',
                ['Паспорт', 'Постановление суда/протокол об административном правонарушении', 'Протокол об отстранении от управления ТС', 'Протокол/акт отказа от медосвидетельствования', 'Видеозапись/аудиозапись оформления', 'Жалоба на постановление (в течение 10 дней)', 'Ходатайство о вызове сотрудника ДПС', 'Документы на ТС и водительское удостоверение', 'Медицинские документы (если есть)'],
            ),
            (
                'В европротоколе ошибочно признал вину: не разобрался в схеме, позже нашёл доказательства своей правоты',
                'Дорожное движение', 'europrotocol_dispute',
                ['Паспорт', 'Европротокол (извещение о ДТП)', 'Фото/видео с места ДТП', 'Запись видеорегистратора', 'Схема ДТП', 'Объяснения/переписка со второй стороной', 'Заключение эксперта/трасологическая экспертиза', 'Заявление/жалоба в страховую или ГИБДД', 'Документы на ТС'],
            ),
            (
                'Не могу сдать экзамен на возврат прав: в МРЭО отказывают в записи, ссылаясь на отсутствие мест',
                'Дорожное движение', 'rights_exam',
                ['Паспорт', 'Водительское удостоверение/решение о лишении прав', 'Медицинская справка формы 003-В/у', 'Документы об оплате госпошлины', 'Заявление на запись и отказ МРЭО', 'Переписка/жалоба в ГИБДД/МВД', 'Документы об окончании обучения (если требуется)', 'Жалоба в прокуратуру/суд'],
            ),
            (
                'Автомобиль эвакуировали с места для инвалидов, хотя у меня есть справка и знак — требую отмены штрафа и возврата средств',
                'Дорожное движение', 'evacuation_disabled',
                ['Паспорт', 'Постановление об эвакуации/штрафе', 'Протокол о задержании ТС', 'Акт приёма-передачи ТС на штрафстоянку', 'Справка об инвалидности', 'Фото знака «Инвалид» и парковочного места', 'Чек об оплате эвакуации и штрафстоянки', 'Жалоба на постановление', 'Заявление о возврате денежных средств'],
            ),
            (
                'Страховая занижает выплату по ОСАГО: независимая экспертиза показала бóльшую сумму ущерба',
                'Дорожное движение', 'osago',
                ['Паспорт', 'Полис ОСАГО/КАСКО', 'Извещение о ДТП', 'Постановление/справка ГИБДД о ДТП', 'Отчёт независимой экспертизы', 'Заключение/расчёт страховой компании', 'Заявление о страховой выплате', 'Переписка со страховой', 'Претензия страховщику', 'Документы на ТС и водительское удостоверение', 'Чеки/расчёт ущерба'],
            ),
            (
                'Получил несколько штрафов за одно и то же нарушение (разные камеры на коротком участке) — прошу аннулировать дубли',
                'Дорожное движение', 'duplicate_fines',
                ['Паспорт', 'Все постановления о штрафах', 'Фото/видео с камер', 'Маршрут/схема участка', 'Документы на ТС и водительское удостоверение', 'Жалобы на каждое постановление', 'Ходатайство об объединении/отмене дублей', 'Ответ ГИБДД/ЦАФАП'],
            ),
            (
                'Отказали в регистрации авто из‑за нечитаемого VIN: есть заключение экспертизы о его сохранности — прошу пересмотреть решение',
                'Дорожное движение', 'vin_registration',
                ['Паспорт', 'Заявление о регистрации ТС', 'Отказ МРЭО/ГИБДД в регистрации', 'Заключение экспертизы о сохранности VIN', 'Документы на автомобиль (ПТС/СТС/ДКП)', 'Фото таблички VIN', 'Документы об оплате госпошлины', 'Заявление/жалоба на отказ', 'Исковое заявление/жалоба в суд'],
            ),
            (
                'УК начисляет плату за вывоз ТКО, хотя я не проживаю в квартире и предоставил справку о временной регистрации по другому адресу',
                'Жилищное право', 'uk',
                ['Паспорт', 'Заявления в УК с отметкой о принятии', 'Фото проблемы', 'Квитанции ЖКУ', 'Выписка ЕГРН или договор соцнайма', 'Квитанции ЖКУ за спорный период', 'Справка о временной регистрации/непроживании', 'Заявление о перерасчёте и ответ УК'],
            ),
            (
                'Соседи сделали перепланировку, из‑за которой в моей квартире появилась трещина — прошу обязать вернуть исходное состояние',
                'Жилищное право', 'neighbor_replan',
                ['Паспорт', 'Выписка ЕГРН и документы на свою квартиру', 'Акт осмотра/заключение строительно-технической экспертизы', 'Фото/видео трещин и повреждений', 'Обращение в УК и ГЖИ', 'Выписка ЕГРН/план перепланировки соседей (при наличии)', 'Претензия соседям', 'Исковое заявление об устранении нарушений'],
            ),
            (
                'Отказывают в постановке на учёт как нуждающийся в жилье: не учитывают долю в аварийной квартире',
                'Жилищное право', 'housing_queue',
                ['Паспорт', 'Заявление о постановке на учёт нуждающихся в жилье', 'Решение/ответ об отказе в постановке на учёт', 'Выписка ЕГРН о правах на жилые помещения', 'Акт обследования/справка о непригодности жилья', 'Справка о регистрации и составе семьи', 'Справка о доходах', 'Жалоба/исковое заявление об оспаривании отказа'],
            ),
            (
                'Арендодатель досрочно расторгает договор без оснований и не возвращает залог — прошу защитить права нанимателя',
                'Жилищное право', 'lease_termination',
                ['Паспорт', 'Договор аренды/найма жилья', 'Акт приёма-передачи имущества', 'Документы об оплате и внесении залога', 'Уведомление/требование арендодателя о расторжении', 'Переписка с арендодателем', 'Фото состояния имущества при выселении', 'Претензия арендодателю', 'Исковое заявление о защите прав нанимателя'],
            ),
            (
                'Застройщик не устраняет недостатки по гарантийному письму уже 6 месяцев — прошу взыскать неустойку и обязать исправить дефекты',
                'Жилищное право', 'ddu_defects',
                ['Паспорт', 'ДДУ', 'Акт приёма-передачи', 'Акт осмотра с фиксацией дефектов', 'Фото/видео дефектов с датами', 'Заключение строительно-технической экспертизы (при наличии)', 'Претензия застройщику с доказательством вручения', 'Гарантийное письмо застройщика', 'Требование об устранении недостатков'],
            ),
            (
                'В подъезде не меняют перегоревшие лампы и не убирают мусор 3 недели — прошу составить жалобу в ГЖИ',
                'Жилищное право', 'uk_negligence',
                ['Паспорт', 'Выписка из ЕГРН или договор соцнайма', 'Копия жалобы в УК с отметкой о приёме или почтовая квитанция', 'Ответ УК или подтверждение его отсутствия', 'Фото/видеофиксация проблемы', 'Акт осмотра/замера (при наличии)', 'Скриншоты переписки в приложении/диспетчерской', 'Жалоба в ГЖИ/орган жилищного надзора', 'Ответ/предписание ГЖИ'],
            ),
            (
                'Соседи держат в квартире 10 кошек, запах и насекомые распространяются по этажу — прошу обязать привести жильё в санитарное состояние',
                'Жилищное право', 'neighbor_sanitary',
                ['Паспорт', 'Выписка ЕГРН/документы на квартиру', 'Акт УК/ГЖИ об антисанитарии', 'Фото/видео и показания свидетелей', 'Заключение СЭС/Роспотребнадзора', 'Обращения в УК, ГЖИ и полицию', 'Заявление в суд об устранении нарушений'],
            ),
            (
                'При приватизации отказали из‑за отсутствия согласия бывшего супруга, который 15 лет не проживает в квартире — прошу признать его утратившим право пользования',
                'Жилищное право', 'privatization_dispute',
                ['Договор соцнайма или ордер', 'Выписка ЕГРН/технический паспорт', 'Справка о зарегистрированных лицах', 'Свидетельство о браке/расторжении брака', 'Решение об отказе в приватизации', 'Доказательства непроживания бывшего супруга (акты, квитанции, свидетели)', 'Заявление о приватизации', 'Исковое заявление о признании утратившим право пользования'],
            ),
            (
                'Товар (смартфон) перестал заряжаться на 10‑й день, продавец настаивает на экспертизе за мой счёт — прошу разъяснить порядок действий',
                'Защита прав потребителей', 'consumer_defect',
                ['Паспорт', 'Чек', 'Гарантийный талон', 'Заключение сервисного центра', 'Претензия продавцу', 'Копия претензии с отметкой о вручении / почтовая квитанция'],
            ),
            (
                'Отказался от тура за 2 недели, туроператор возвращает только 30 % стоимости — прошу взыскать полную сумму или обосновать удержание',
                'Защита прав потребителей', 'tourism_quality',
                ['Паспорт', 'Договор на туристическую услугу', 'Чек/выписка об оплате', 'Фото/видео и акты', 'Переписка с туроператором', 'Претензия'],
            ),
            (
                'В чеке пробили товар, который я не брал, на кассе отказали в возврате — прошу помочь составить претензию',
                'Защита прав потребителей', 'receipt_extra_items',
                ['Паспорт', 'Чек', 'Скриншот заказа', 'Выписка по счёту/карте', 'Фото/переписка с продавцом', 'Претензия продавцу'],
            ),
            (
                'Онлайн‑курс не соответствует описанию: лекций меньше, материалы устаревшие — прошу вернуть деньги',
                'Защита прав потребителей', 'service_quality',
                ['Паспорт', 'Договор на оказание услуги', 'Чек/выписка об оплате', 'Документы о результате услуги (фото/видео, акты)', 'Переписка с исполнителем', 'Заключение эксперта о недостатках', 'Претензия исполнителю с доказательством вручения'],
            ),
            (
                'Сервисный центр не уложился в 45‑дневный срок ремонта и не уведомил о продлении — прошу заменить товар или вернуть средства',
                'Защита прав потребителей', 'warranty_repair',
                ['Паспорт', 'Чек/квитанция об оплате', 'Гарантийный талон', 'Квитанция/акт приёма товара в ремонт', 'Заключение сервисного центра', 'Фото/видео дефекта после ремонта', 'Переписка с продавцом/сервисным центром', 'Претензия продавцу с доказательством вручения'],
            ),
            (
                'При покупке автомобиля навязали “пакет допуслуг” на 200 000 ₽ — прошу расторгнуть договоры и вернуть деньги',
                'Защита прав потребителей', 'imposed_addon_services',
                ['Паспорт', 'Договор купли-продажи автомобиля', 'Кредитный договор (если есть)', 'Договор на пакет дополнительных услуг', 'Чек/выписка об оплате допуслуг', 'Заявление об отказе от дополнительных услуг', 'Оферта/переписка с продавцом', 'Претензия о расторжении договоров и возврате денег'],
            ),
            (
                'Маркетплейс отменил заказ из‑за “ошибки в цене”, хотя я уже оплатил — прошу обязать передать товар по заявленной стоимости',
                'Защита прав потребителей', 'marketplace_cancel',
                ['Паспорт', 'Скриншот заказа и цены на сайте', 'Чек/подтверждение оплаты', 'Переписка с продавцом/маркетплейсом', 'Правила/оферта маркетплейса', 'Требование о передаче товара', 'Претензия продавцу/маркетплейсу'],
            ),
            (
                'В кафе подали блюдо с посторонним предметом (кусочек пластика) — прошу взыскать компенсацию морального вреда',
                'Защита прав потребителей', 'food_foreign_object',
                ['Паспорт', 'Чек/заказ/подтверждение оплаты', 'Фото/видео блюда и постороннего предмета', 'Меню/скриншот заказа', 'Обращение в кафе/книга отзывов и предложений', 'Медицинские документы (если был вред здоровью)', 'Переписка с организацией', 'Претензия исполнителю', 'Исковое заявление о компенсации морального вреда'],
            ),
            (
                'Нотариус требует документы, которые невозможно получить (архив уничтожен при пожаре) — прошу разъяснить альтернативные способы подтверждения прав',
                'Наследственное право', 'notary_documents',
                ['Паспорт', 'Свидетельство о смерти', 'Документы о родстве', 'Запросы в архив и ответы (справка об уничтожении архива)', 'Справки ЗАГС/повторные свидетельства', 'Иные доказательства (выписки, свидетели)', 'Заявление нотариусу', 'Жалоба/заявление об установлении факта'],
            ),
            (
                'Наследники получили имущество, но вместе с ним — долги наследодателя, о которых не знали — прошу разъяснить порядок отказа или ограничения ответственности',
                'Наследственное право', 'debts',
                ['Паспорт', 'Свидетельство о смерти', 'Долговые документы: расписка, договор', 'Справка о счетах наследодателя', 'Свидетельство о праве на наследство', 'Документы о родстве', 'Кредитные договоры/решения суда о долгах', 'Заявление об отказе от наследства (если применимо)', 'Расчёт стоимости наследственного имущества', 'Возражение/претензия кредитору'],
            ),
            (
                'Завещание составлено в пользу постороннего лица, есть основания считать, что наследодатель страдал деменцией — прошу назначить посмертную психиатрическую экспертизу',
                'Наследственное право', 'will_dispute',
                ['Паспорт', 'Завещание с отметкой нотариуса', 'Свидетельство о смерти', 'Документы о родстве', 'Мед. документы о состоянии наследодателя', 'Исковое заявление об оспаривании завещания', 'Доказательства недееспособности/принуждения (медзаключения, переписка, свидетели)', 'Квитанция об оплате госпошлины', 'Ходатайство о назначении посмертной психиатрической экспертизы', 'Медицинская карта и выписки наследодателя'],
            ),
            (
                'Имущество находится в другой стране, местный нотариус отказывает в признании российского свидетельства о наследстве — прошу разъяснить порядок легализации',
                'Наследственное право', 'foreign_estate',
                ['Паспорт', 'Свидетельство о праве на наследство РФ', 'Документы на зарубежное имущество', 'Апостиль/легализация документов', 'Нотариально заверенный перевод', 'Обращение к иностранному нотариусу и ответ', 'Документы о родстве и смерти', 'Консульские документы', 'Исковые документы иностранного суда'],
            ),
            (
                'Один из наследников фактически принял наследство (проживал в квартире, оплачивал счета), но не обращался к нотариусу — прошу установить факт принятия в судебном порядке',
                'Наследственное право', 'factual',
                ['Паспорт', 'Свидетельство о смерти', 'Доказательства пользования имуществом: квитанции ЖКУ, ремонт', 'Документы о родстве', 'Справка о регистрации по месту жительства', 'Квитанции об оплате ЖКУ и договоры на ремонт', 'Документы на имущество', 'Справка нотариуса об отсутствии наследственного дела', 'Заявление в суд об установлении факта принятия наследства'],
            ),
            (
                'В наследственную массу не включили имущество, оформленное на третье лицо, но купленное на деньги наследодателя — прошу оспорить сделку',
                'Наследственное право', 'estate_third_party',
                ['Паспорт', 'Свидетельство о смерти', 'Документы о родстве', 'Доказательства покупки на деньги наследодателя (выписки, расписки, договоры)', 'Договор/сделка на третье лицо', 'Выписка ЕГРН/документы на имущество', 'Банковские выписки наследодателя', 'Исковое заявление о признании сделки недействительной и включении имущества в наследство', 'Заключение эксперта/свидетельские показания'],
            ),
            (
                'Нотариус удерживает документы “до погашения долгов”, хотя я не являюсь должником — прошу обязать выдать свидетельство',
                'Наследственное право', 'notary_withhold',
                ['Паспорт', 'Свидетельство о смерти', 'Документы о родстве', 'Заявление о выдаче свидетельства о праве на наследство', 'Постановление/решение нотариуса об отказе', 'Документы о долгах и отсутствии задолженности', 'Выписки банков/реестры имущества', 'Жалоба в нотариальную палату', 'Заявление в суд об обязании выдать свидетельство'],
            ),
            (
                'Наследник — несовершеннолетний, опекун отказывается подавать заявление — прошу разъяснить порядок защиты прав ребёнка',
                'Наследственное право', 'minor_heir',
                ['Паспорт', 'Свидетельство о рождении несовершеннолетнего', 'Свидетельство о смерти наследодателя', 'Документы о родстве', 'Документы об опеке/попечительстве', 'Заявление нотариусу о принятии наследства', 'Согласие/решение органа опеки', 'Обращение в органы опеки и прокуратуру', 'Исковое заявление/жалоба'],
            ),
            (
                'Супруг скрывает доходы через ИП, алименты начисляют с минимальной зарплаты — прошу установить выплаты в твёрдой денежной сумме',
                'Семейное право', 'alimony',
                ['Паспорт', 'Свидетельство о рождении ребёнка', 'Справка о доходах ответчика', 'Подтверждение расходов на ребёнка', 'Исковое заявление / заявление о судебном приказе', 'Свидетельство об установлении отцовства (если брака не было)', 'Справка о регистрации ребёнка по месту жительства', 'Выписка из ЕГРИП/ЕГРЮЛ на ответчика', 'Документы о доходах ИП и банковских счетах', 'Ходатайство об истребовании доказательств', 'Расчёт задолженности по алиментам'],
            ),
            (
                'Бывший партнёр угрожает забрать ребёнка, если я не откажусь от алиментов — прошу разъяснить порядок фиксации угроз и защиты родительских прав',
                'Семейное право', 'parental_threats',
                ['Паспорт', 'Свидетельство о рождении ребёнка', 'Свидетельство о браке/расторжении брака', 'Доказательства угроз (скриншоты, аудио, видео, свидетели)', 'Заявление в полицию/КДН', 'Обращение в органы опеки', 'Исковое заявление об определении места жительства и порядка общения', 'Заявление о запрете выезда ребёнка', 'Судебное решение об алиментах'],
            ),
            (
                'Хочу заключить брачный договор уже в браке, супруг отказывается — прошу разъяснить возможность одностороннего обращения в суд',
                'Семейное право', 'marriage_contract',
                ['Паспорта сторон', 'Свидетельство о браке', 'Проект брачного договора', 'Документы на имущество', 'Выписки ЕГРН, ПТС, справки о счетах', 'Справка о доходах/бизнесе супругов', 'Переписка/отказ супруга от заключения договора', 'Исковое заявление/требование об урегулировании разногласий'],
            ),
            (
                'Ребёнок старше 10 лет хочет жить со мной, но суд оставил с матерью без учёта его мнения — прошу подготовить апелляцию',
                'Семейное право', 'residence',
                ['Паспорт', 'Свидетельство о рождении', 'Характеристика жилищных условий', 'Свидетели', 'Решение суда первой инстанции', 'Апелляционная жалоба', 'Заключение органов опеки', 'Акт обследования жилищных условий', 'Справка о доходах истца', 'Заключение психолога/мнение ребёнка'],
            ),
            (
                'Супруг оформил кредит на семейные нужды, но после развода отказывается делить долг — прошу признать его общим',
                'Семейное право', 'shared_debt',
                ['Паспорт', 'Свидетельство о браке/расторжении брака', 'Кредитный договор', 'Выписка по кредиту и платежам', 'Доказательства расходования на семью (чеки, договоры)', 'Справка о доходах', 'Документы о разделе имущества', 'Исковое заявление о признании долга общим'],
            ),
            (
                'Бывший супруг препятствует вывозу ребёнка на лечение за границу — прошу обязать дать нотариальное согласие',
                'Семейное право', 'child_travel_consent',
                ['Паспорт', 'Свидетельство о рождении ребёнка', 'Свидетельство о браке/расторжении брака', 'Медицинские документы/направление на лечение', 'Договор с клиникой', 'Переписка/отказ супруга', 'Заявление о выдаче нотариального согласия', 'Исковое заявление/разрешение на выезд', 'Документы о гражданстве/визах'],
            ),
            (
                'Хочу лишить родительских прав из‑за систематического уклонения от алиментов и отсутствия контакта с ребёнком — прошу разъяснить доказательную базу',
                'Семейное право', 'parental_rights_termination',
                ['Паспорт', 'Свидетельство о рождении ребёнка', 'Свидетельство о браке/расторжении брака', 'Исполнительный лист/постановление о задолженности по алиментам', 'Расчёт задолженности по алиментам', 'Доказательства отсутствия контакта (акты, справки школы/сада, свидетели)', 'Характеристика жилищных условий и доходов истца', 'Заключение органов опеки', 'Исковое заявление о лишении родительских прав'],
            ),
            (
                'Супруг признан недееспособным, хочу расторгнуть брак в упрощённом порядке — прошу разъяснить процедуру',
                'Семейное право', 'divorce',
                ['Свидетельство о браке', 'Свидетельства о рождении детей', 'Паспорта сторон', 'Решение суда о признании супруга недееспособным', 'Документы о назначении опекуна', 'Заявление о расторжении брака в ЗАГС/иск'],
            ),
            (
                'Работодатель перевёл на другую должность без согласия, ссылаясь на “производственную необходимость” — прошу признать перевод незаконным',
                'Трудовое право', 'transfer',
                ['Паспорт', 'Трудовой договор', 'Должностная инструкция', 'Приказ/уведомление о переводе', 'Дополнительное соглашение (если подписывалось)', 'Заявление о несогласии с переводом/переписка', 'Расчётные листки за период', 'Справка о доходах', 'Исковое заявление о признании перевода незаконным'],
            ),
            (
                'Не оплачивают сверхурочные: табель учёта рабочего времени не ведётся, переработки фиксирую в личном журнале — прошу разъяснить порядок взыскания',
                'Трудовое право', 'overtime',
                ['Паспорт', 'Табель учёта рабочего времени', 'График отпусков', 'Переписка', 'Трудовой договор', 'Должностная инструкция/график работы', 'Личный журнал учёта переработок', 'Служебные записки/уведомления о привлечении к работе', 'Расчётные листки', 'Выписка по карте', 'Расчёт недоплаты и заявление/иск'],
            ),
            (
                'Отказали в отпуске по уходу за ребёнком отцу, ссылаясь на “недостаток кадров” — прошу обязать предоставить отпуск',
                'Трудовое право', 'parental_leave',
                ['Паспорт', 'Свидетельство о рождении ребёнка', 'Заявление о предоставлении отпуска по уходу', 'Приказ/письменный отказ работодателя', 'Трудовой договор', 'Справка о составе семьи/документы второго родителя', 'Переписка с работодателем', 'Исковое заявление/жалоба в ГИТ', 'Расчётный листок'],
            ),
            (
                'При увольнении не выдали трудовую книжку и не произвели расчёт — прошу взыскать компенсацию за задержку',
                'Трудовое право', 'settlement',
                ['Паспорт', 'Приказ об увольнении', 'Расчётный листок', 'Выписка по карте', 'Трудовая книжка/СТД-Р', 'Заявление о выдаче/пересылке трудовой книжки', 'Уведомление о необходимости получить трудовую книжку', 'Справка о доходах (2-НДФЛ)', 'Расчёт компенсации за задержку', 'Исковое заявление'],
            ),
            (
                'Объявили простой по вине работодателя, но платят 2/3 оклада — прошу разъяснить право на полную компенсацию',
                'Трудовое право', 'downtime',
                ['Паспорт', 'Трудовой договор', 'Приказ об объявлении простоя', 'Акты/уведомления о простое', 'Расчётные листки', 'Табель учёта рабочего времени', 'Справка о среднем заработке', 'Заявление/претензия работодателю', 'Исковое заявление/жалоба в ГИТ'],
            ),
            (
                'Работодатель требует пройти медосмотр за свой счёт — прошу разъяснить, кто должен оплачивать',
                'Трудовое право', 'medical_exam',
                ['Паспорт', 'Трудовой договор', 'Должностная инструкция/список должностей', 'Направление на медосмотр', 'Договор с медцентром и чеки об оплате', 'Локальный нормативный акт о медосмотрах', 'Письменное требование/переписка с работодателем', 'Заявление о возмещении расходов/претензия', 'Жалоба в ГИТ/иск'],
            ),
            (
                'Сокращают должность, но предлагают вакансии в другом городе — прошу разъяснить право на отказ и размер выходного пособия',
                'Трудовое право', 'redundancy',
                ['Паспорт', 'Трудовой договор', 'Приказ/уведомление о сокращении', 'Список предложенных вакансий', 'Заявление об отказе от перевода/вакансий', 'Справка о доходах за 12 месяцев/расчётные листки', 'Расчёт выходного пособия', 'Документы о составе семьи/преимущественном праве', 'Исковое заявление/жалоба в ГИТ'],
            ),
            (
                'Не индексируют зарплату 3 года, хотя в коллективном договоре это предусмотрено — прошу обязать произвести перерасчёт',
                'Трудовое право', 'salary_indexation',
                ['Паспорт', 'Трудовой договор', 'Коллективный договор/локальный акт об индексации', 'Расчётные листки за период', 'Справка о доходах/выписка по карте', 'Заявление о перерасчёте', 'Ответ работодателя/переписка', 'Расчёт недоначисленной индексации', 'Исковое заявление/жалоба в ГИТ'],
            ),
        ]

        for text, category, key, docs in cases:
            with self.subTest(text=text):
                data = self._analyze(text)
                self.assertEqual(data['category']['name'], category)
                self.assertGreaterEqual(data['confidence'], 65)
                self.assertIsNotNone(data['problem_type'])
                self.assertEqual(data['problem_type']['key'], key)
                specific = self._docs(data)
                self.assertEqual(list(specific.keys()), docs)


@override_settings(
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    MEDIA_ROOT=tempfile.mkdtemp(),
)
class WorkflowEnhancementsTestCase(APITestCase):
    """Новые требования: категории, цена, документы, слоты, отзывы."""

    def setUp(self):
        self.category = Category.objects.create(
            name='Семейное право',
            keywords=['развод', 'алименты'],
            base_success_rate=0.6,
            required_docs=['Паспорт', 'Свидетельство о браке'],
        )
        self.other_category = Category.objects.create(
            name='Трудовое право',
            keywords=['увольнение', 'зарплата'],
            base_success_rate=0.7,
            required_docs=['Паспорт', 'Трудовая книжка'],
        )
        self.consultation = Service.objects.create(
            name='Консультация', duration_minutes=30,
            base_price=Decimal('1500'), service_type='consultation',
            category=self.category,
        )
        self.consultation_other = Service.objects.create(
            name='Консультация — трудовое право', duration_minutes=45,
            base_price=Decimal('2500'), service_type='consultation',
            category=self.other_category,
        )
        self.court = Service.objects.create(
            name='Представительство в суде', duration_minutes=120,
            base_price=Decimal('14000'), service_type='court',
            min_hours=Decimal('2'), hourly_rate=Decimal('5000'),
            category=self.category,
        )
        self.document = Service.objects.create(
            name='Составление документа', duration_minutes=60,
            base_price=Decimal('4000'), service_type='document',
            deadline_days=3, min_hours=Decimal('1'),
            hourly_rate=Decimal('1000'), category=self.category,
        )
        self.lawyer = User.objects.create_user(
            username='lawyer', password='pass12345', email='lawyer@test.local',
            role='lawyer', is_lawyer=True, is_verified=True,
            diploma_status='approved', category=self.category,
        )
        self.client_user = User.objects.create_user(
            username='client', password='pass12345',
            email='client@test.local', role='client',
        )
        self.admin = User.objects.create_user(
            username='admin', password='pass12345',
            email='admin@test.local', role='admin',
            is_staff=True, is_superuser=True,
        )

    # ---------- Единая формула цены ----------

    def test_unified_price_formula(self):
        from core.utils import calculate_final_price

        # 5 страниц = 1 час; min_hours=1; 1 * 1000 < base 4000.
        self.assertEqual(
            calculate_final_price(self.document, pages=5), Decimal('4000.00'),
        )
        # 30 страниц = 6 часов; 6 * 1000 = 6000 > 4000.
        self.assertEqual(
            calculate_final_price(self.document, pages=30), Decimal('6000.00'),
        )
        # Суд: 4 часа > min_hours=2; 4 * 5000 = 20000 > 14000.
        self.assertEqual(
            calculate_final_price(self.court, worked_hours=4), Decimal('20000.00'),
        )
        # Меньше минимума: max(1, 2) * 5000 = 10000 < base 14000.
        self.assertEqual(
            calculate_final_price(self.court, worked_hours=1), Decimal('14000.00'),
        )

    def test_document_booking_with_pages_calculates_price_and_due_date(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.document.id,
            'task_description': 'Исковое заявление',
            'documents': [
                {'name': 'Паспорт', 'pages': 10},
                {'name': 'Свидетельство о браке', 'pages': 20},
            ],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['estimated_price'], '6000.00')
        self.assertEqual(len(response.data['documents']), 2)
        self.assertEqual(response.data['category']['id'], self.category.id)
        self.assertEqual(response.data['category_name'], 'Семейное право')
        self.assertIsNotNone(response.data['due_date'])
        self.assertTrue(response.data['change_log'])
        self.assertTrue(response.data['notifications'])
        # Прослеживаемость: рейтинг юриста и счётчик отзывов в карточке записи.
        self.assertIn('lawyer_rating', response.data)
        self.assertIn('lawyer_reviews_count', response.data)

    def test_documents_checklist_blocks_incomplete_upload(self):
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.document.id,
            'documents': [{'name': 'Паспорт', 'pages': 2}],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('documents', response.data)
        self.assertTrue(any(
            'Свидетельство о браке' in err for err in response.data['documents']
        ))

    def test_validate_documents_endpoint(self):
        bad = SimpleUploadedFile(
            'virus.exe', b'MZ test', content_type='application/octet-stream',
        )
        response = self.client.post(
            '/api/appointments/validate-documents/', {'files': [bad]},
            format='multipart',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['valid'])
        self.assertTrue(response.data['errors'])

        pdf = SimpleUploadedFile(
            'doc.pdf',
            b'%PDF-1.4 /Type /Page /Type /Page /Type /Page end',
            content_type='application/pdf',
        )
        ok = self.client.post(
            '/api/appointments/validate-documents/', {'files': [pdf]},
            format='multipart',
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertTrue(ok.data['valid'])
        self.assertEqual(ok.data['files'][0]['pages'], 3)

    def test_update_documents_recalculates_price_and_logs(self):
        appointment = Appointment.objects.create(
            client=self.client_user, lawyer=self.lawyer,
            service=self.document, status='accepted',
            estimated_price=Decimal('4000'), predicted_success=0.5,
        )
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/documents/',
            {
                'documents': [
                    {'name': 'Паспорт', 'pages': 25},
                    {'name': 'Свидетельство о браке', 'pages': 25},
                ],
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # 50 страниц = 10 часов * 1000 = 10000.
        self.assertEqual(response.data['estimated_price'], '10000.00')
        self.assertEqual(response.data['change_log'][-1]['action'], 'documents_updated')
        self.assertEqual(response.data['change_log'][-1]['by'], 'client')

        Appointment.objects.filter(pk=appointment.pk).update(status='confirmed')
        locked = self.client.post(
            f'/api/appointments/{appointment.id}/documents/',
            {'documents': [
                {'name': 'Паспорт', 'pages': 5},
                {'name': 'Свидетельство о браке', 'pages': 5},
            ]},
            format='json',
        )
        self.assertEqual(locked.status_code, status.HTTP_400_BAD_REQUEST)

    def test_override_price_only_admin_with_comment(self):
        appointment = Appointment.objects.create(
            client=self.client_user, lawyer=self.lawyer,
            service=self.consultation, status='confirmed',
            estimated_price=Decimal('1500'), final_price=Decimal('1500'),
            predicted_success=0.5,
        )
        self.client.force_authenticate(self.client_user)
        denied = self.client.post(
            f'/api/appointments/{appointment.id}/override-price/',
            {'final_price': '1000', 'comment': 'скидка'}, format='json',
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.admin)
        no_comment = self.client.post(
            f'/api/appointments/{appointment.id}/override-price/',
            {'final_price': '1000'}, format='json',
        )
        self.assertEqual(no_comment.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('comment', no_comment.data)

        ok = self.client.post(
            f'/api/appointments/{appointment.id}/override-price/',
            {'final_price': '1000', 'comment': 'Льготная стоимость'},
            format='json',
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertEqual(ok.data['final_price'], '1000.00')
        self.assertEqual(ok.data['change_log'][-1]['action'], 'price_override')
        self.assertIn('Льготная стоимость', ok.data['change_log'][-1]['details'])

    # ---------- Категории и услуги ----------

    def test_services_are_split_by_category(self):
        self.client.force_authenticate(self.admin)
        created = self.client.post('/api/services/', {
            'name': 'Подготовка искового заявления',
            'category': self.other_category.id,
            'duration_minutes': 60,
            'base_price': '5000',
            'service_type': 'document',
            'deadline_days': 5,
            'hourly_rate': '1200',
            'min_hours': '1',
        }, format='json')
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['category'], self.other_category.id)
        self.assertEqual(created.data['category_name'], 'Трудовое право')

        self.client.force_authenticate(None)
        filtered = self.client.get(f'/api/services/?category={self.other_category.id}')
        self.assertEqual(filtered.status_code, status.HTTP_200_OK)
        items = filtered.data['results'] if isinstance(filtered.data, dict) else filtered.data
        ids = {item['id'] for item in items}
        self.assertIn(self.consultation_other.id, ids)
        self.assertNotIn(self.consultation.id, ids)

    def test_analyze_returns_top3_and_manual_selection_below_60(self):
        # Одинаковые ключевые слова в двух категориях дают 50/50.
        Category.objects.create(
            name='Категория А', keywords=[{'word': 'нейросеть', 'weight': 3}],
            required_docs=[],
        )
        Category.objects.create(
            name='Категория Б', keywords=[{'word': 'нейросеть', 'weight': 3}],
            required_docs=[],
        )
        response = self.client.post(
            '/api/analyze/', {'text': 'нейросеть нейросеть нейросеть'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertLessEqual(len(response.data['top_categories']), 3)
        self.assertEqual(len(response.data['top_categories']), 2)
        for item in response.data['top_categories']:
            self.assertIn('probability', item)
            self.assertIn('name', item)
        self.assertTrue(response.data['manual_selection_required'])

    # ---------- Слоты и суд ----------

    def test_slot_end_time_is_auto_calculated_from_service(self):
        self.client.force_authenticate(self.lawyer)
        start = timezone.now() + timedelta(days=2)
        response = self.client.post('/api/time-slots/', {
            'service': self.consultation.id,
            'start_time': start.isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        from django.utils.dateparse import parse_datetime
        self.assertEqual(
            parse_datetime(response.data['end_time']),
            start + timedelta(minutes=30),
        )

    def test_court_blocks_slots_and_cancel_releases_them(self):
        court_date = timezone.localdate() + timedelta(days=7)
        court_start = timezone.make_aware(datetime.combine(court_date, time(10, 0)))
        slot = TimeSlot.objects.create(
            lawyer=self.lawyer, service=self.consultation,
            start_time=court_start, end_time=court_start + timedelta(minutes=30),
        )
        self.client.force_authenticate(self.client_user)
        created = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.court.id,
            'scheduled_date': court_date.isoformat(),
        }, format='json')
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        slot.refresh_from_db()
        self.assertTrue(slot.is_booked)

        # Клиентский подбор не видит заблокированный слот.
        listed = self.client.get(
            f'/api/time-slots/?lawyer={self.lawyer.id}'
            f'&service={self.consultation.id}&is_booked=false',
        )
        self.assertNotIn(slot.id, [item['id'] for item in listed.data['results']])

        cancelled = self.client.post(
            f"/api/appointments/{created.data['id']}/cancel/",
            {'reason': 'Суд перенесён'}, format='json',
        )
        self.assertEqual(cancelled.status_code, status.HTTP_200_OK)
        slot.refresh_from_db()
        self.assertFalse(slot.is_booked)

    # ---------- Лимит активных записей ----------

    def test_active_appointments_limit_per_lawyer(self):
        for _ in range(5):
            Appointment.objects.create(
                client=self.client_user, lawyer=self.lawyer,
                service=self.document, status='accepted',
                estimated_price=Decimal('4000'), predicted_success=0.5,
            )
        self.client.force_authenticate(self.client_user)
        response = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.document.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('лимит', response.data['detail'])

        # Отменённые записи не считаются активными.
        Appointment.objects.filter(lawyer=self.lawyer).update(status='cancelled')
        ok = self.client.post('/api/appointments/', {
            'lawyer': self.lawyer.id,
            'service': self.document.id,
        }, format='json')
        self.assertEqual(ok.status_code, status.HTTP_201_CREATED)

    # ---------- Отзывы: модерация и анонимность ----------

    def test_review_moderation_anonymity_and_invitation(self):
        appointment = Appointment.objects.create(
            client=self.client_user, lawyer=self.lawyer,
            service=self.consultation, status='completed',
            estimated_price=Decimal('1500'), predicted_success=0.5,
        )
        Appointment.objects.filter(pk=appointment.pk).update(
            created_at=timezone.now() - timedelta(hours=30),
        )

        self.client.force_authenticate(self.client_user)
        detail = self.client.get(f'/api/appointments/{appointment.id}/')
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(detail.data['review_invitation'])

        created = self.client.post(
            f'/api/appointments/{appointment.id}/review/',
            {'rating': 5, 'comment': 'Отличная работа, всё понятно',
             'is_anonymous': True},
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['moderation_status'], 'pending')
        self.assertTrue(created.data['is_anonymous'])
        self.assertEqual(created.data['client_username'], 'Аноним')

        # До модерации отзыв не попадает в публичный профиль.
        self.client.force_authenticate(None)
        profile = self.client.get(f'/api/lawyers/{self.lawyer.id}/')
        self.assertEqual(profile.data['reviews_count'], 0)

        # Администратор видит отзыв в очереди модерации.
        self.client.force_authenticate(self.admin)
        pending = self.client.get('/api/appointments/pending-reviews/')
        self.assertEqual(pending.status_code, status.HTTP_200_OK)
        self.assertTrue(any(
            item['comment'] == 'Отличная работа, всё понятно'
            for item in pending.data
        ))

        moderate = self.client.post(
            f'/api/appointments/{appointment.id}/moderate-review/',
            {'decision': 'approve'}, format='json',
        )
        self.assertEqual(moderate.status_code, status.HTTP_200_OK)
        self.assertEqual(moderate.data['moderation_status'], 'approved')

        self.client.force_authenticate(None)
        profile = self.client.get(f'/api/lawyers/{self.lawyer.id}/')
        self.assertEqual(profile.data['reviews_count'], 1)
        self.assertEqual(profile.data['avg_rating'], 5.0)
        self.assertEqual(profile.data['reviews'][0]['client_username'], 'Аноним')

    def test_review_blocked_for_not_completed_appointment(self):
        appointment = Appointment.objects.create(
            client=self.client_user, lawyer=self.lawyer,
            service=self.consultation, status='in_progress',
            estimated_price=Decimal('1500'), predicted_success=0.5,
        )
        self.client.force_authenticate(self.client_user)
        response = self.client.post(
            f'/api/appointments/{appointment.id}/review/',
            {'rating': 4, 'comment': 'Пока рано'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
