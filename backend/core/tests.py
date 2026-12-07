import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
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
                service=self.consultation,
                start_time=start + timedelta(days=offset),
                end_time=start + timedelta(days=offset, minutes=30),
            )
            Appointment.objects.create(
                client=self.client_user,
                lawyer=self.lawyer,
                service=self.consultation,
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

        self.assertEqual(result['problem_type']['key'], 'defective')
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
        self.lawyer.save(update_fields=['bio'])
        self.lawyer.categories.set([self.category])

        response = self.client.get(f'/api/lawyers/{self.lawyer.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['username'], 'lawyer')
        self.assertIn('10 лет', response.data['bio'])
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


class DemoScheduleTestCase(APITestCase):
    """Демо-расписание не должно содержать пересекающихся слотов."""

    def test_demo_schedule_has_no_overlaps(self):
        from core.management.commands.seed_demo import (
            DEMO_SLOT_SCHEDULE, SERVICES,
        )

        durations = {name: duration for name, duration, _ in SERVICES}
        intervals = sorted(
            (hour * 60 + minute, hour * 60 + minute + durations[name])
            for hour, minute, name in DEMO_SLOT_SCHEDULE
        )
        for (_, end), (next_start, _) in zip(intervals, intervals[1:]):
            self.assertLessEqual(
                end, next_start,
                'Слоты в DEMO_SLOT_SCHEDULE пересекаются',
            )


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

    def test_sync_problem_documents_fills_database(self):
        """Команда синхронизации заполняет ProblemDocument, API берёт их из БД."""
        from django.core.management import call_command
        from core.models import ProblemDocument

        Category.objects.create(
            name='Трудовое право',
            keywords=[{'word': 'увольнение', 'weight': 5}],
            required_docs=[],
        )
        call_command('sync_problem_documents', verbosity=0)

        self.assertFalse(ProblemDocument.objects.filter(category__isnull=True).exists())
        self.assertTrue(ProblemDocument.objects.filter(problem_key='dismissal').exists())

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
