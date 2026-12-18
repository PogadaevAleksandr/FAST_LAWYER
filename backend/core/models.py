from decimal import Decimal

from django.db import models
# from accounts.models import User   # УДАЛЕНО: циклический импорт


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    keywords = models.JSONField(default=list, help_text="Массив слов для скоринга")
    base_success_rate = models.FloatField(default=0.5)
    required_docs = models.JSONField(default=list, help_text="Чек-лист документов (FR-203)")

    def __str__(self):
        return self.name


class Service(models.Model):
    SERVICE_TYPE_CONSULTATION = 'consultation'
    SERVICE_TYPE_COURT = 'court'
    SERVICE_TYPE_DOCUMENT = 'document'
    SERVICE_TYPE_CHOICES = [
        (SERVICE_TYPE_CONSULTATION, 'Консультация'),
        (SERVICE_TYPE_COURT, 'Представительство в суде'),
        (SERVICE_TYPE_DOCUMENT, 'Составление документа'),
    ]

    name = models.CharField(max_length=100)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='services', verbose_name='Категория права',
    )
    duration_minutes = models.IntegerField()
    # Цена хранится прямо в услуге — отдельная модель цены больше не нужна.
    base_price = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        verbose_name='Базовая стоимость',
    )
    service_type = models.CharField(
        max_length=20, choices=SERVICE_TYPE_CHOICES,
        default=SERVICE_TYPE_CONSULTATION,
        verbose_name='Тип услуги',
    )
    # Представительство в суде: минимум часов входит в base_price,
    # часы сверх минимума оплачиваются по hourly_rate.
    min_hours = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('2.00'),
        verbose_name='Минимум часов',
    )
    hourly_rate = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        verbose_name='Ставка за час сверх минимума',
    )
    # Составление документа: срок исполнения в рабочих днях.
    deadline_days = models.PositiveIntegerField(
        default=3, verbose_name='Срок исполнения, рабочих дней',
    )

    def __str__(self):
        return self.name


class TimeSlot(models.Model):
    # Уникальность активного свободного слота обеспечивается ограничением
    # unique_active_slot_interval (is_archived=false AND is_booked=false).
    # 'accounts.User' строкой — чтобы не было циклического импорта
    lawyer = models.ForeignKey('accounts.User', on_delete=models.CASCADE)
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    is_booked = models.BooleanField(default=False)
    # Удалённый юристом слот скрывается из кабинета и каталога, но остаётся
    # в базе, если на него ссылаются записи клиентов (история не теряется).
    is_archived = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['lawyer', 'start_time', 'end_time'],
                condition=models.Q(is_archived=False, is_booked=False),
                name='unique_active_slot_interval',
            ),
        ]

    def __str__(self):
        return f"{self.lawyer.username} - {self.start_time.strftime('%d.%m %H:%M')}"


class Appointment(models.Model):
    APPOINTMENT_TYPE_CONSULTATION = 'consultation'
    APPOINTMENT_TYPE_COURT_CASE = 'court_case'
    APPOINTMENT_TYPE_CHOICES = [
        (APPOINTMENT_TYPE_CONSULTATION, 'Консультация'),
        (APPOINTMENT_TYPE_COURT_CASE, 'Судебное дело'),
    ]

    client = models.ForeignKey(
        'accounts.User', on_delete=models.PROTECT, related_name='client_appointments'
    )
    lawyer = models.ForeignKey(
        'accounts.User', on_delete=models.PROTECT, related_name='lawyer_appointments'
    )
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='appointments', verbose_name='Категория права',
    )
    # Слот есть только у консультации. Представительство в суде
    # занимает день целиком, а составление документа не занимает время.
    slot = models.ForeignKey(
        TimeSlot, on_delete=models.PROTECT, null=True, blank=True,
    )

    # Тип записи: консультация или судебное дело. Только судебные дела
    # участвуют в расчёте индекса компетентности юриста.
    appointment_type = models.CharField(
        max_length=20,
        choices=APPOINTMENT_TYPE_CHOICES,
        default=APPOINTMENT_TYPE_CONSULTATION,
        verbose_name='Тип записи',
    )
    # Для судебного дела: дата заседания и номер дела. Слот не используется.
    court_date = models.DateField(
        null=True, blank=True, verbose_name='Дата суда',
    )
    case_number = models.CharField(
        max_length=100, blank=True, default='', verbose_name='Номер дела',
    )

    status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Ожидает'),
            ('confirmed', 'Подтверждена'),
            ('completed', 'Проведена'),
            ('cancelled', 'Отменено'),
            ('expired', 'Просрочена'),
            ('awaiting_court', 'Ожидает суда'),
            ('court_done', 'Суд проведён'),
            ('price_calculated', 'Цена рассчитана'),
            ('paid', 'Оплачено'),
            ('accepted', 'Принята'),
            ('in_progress', 'В работе'),
            ('ready', 'Готово'),
        ],
        default='pending'
    )

    estimated_price = models.DecimalField(max_digits=10, decimal_places=2)
    predicted_success = models.FloatField()

    # --- Представительство в суде ---
    scheduled_date = models.DateField(
        null=True, blank=True, verbose_name='Дата суда',
    )
    worked_hours = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        verbose_name='Отработано часов',
    )
    final_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        verbose_name='Итоговая стоимость',
    )

    # --- Составление документа ---
    task_description = models.TextField(
        blank=True, verbose_name='Описание задачи',
    )
    due_date = models.DateField(
        null=True, blank=True, verbose_name='Готово к',
    )

    first_response_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(
        max_length=10,
        choices=[
            ('win', 'Выиграно'),
            ('loss', 'Проиграно'),
            ('settled', 'Мировое соглашение'),
        ],
        null=True,
        blank=True
    )
    # Клиент подтвердил исход, выставленный юристом (защита рейтинга от накрутки)
    outcome_confirmed_by_client = models.BooleanField(default=False)

    # Документ, которым юрист подтверждает исход (решение суда и т.п.).
    outcome_document = models.FileField(
        upload_to='outcome_documents/', null=True, blank=True,
        verbose_name='Документ об исходе дела',
    )

    # Проверка исхода администратором по документу. Только проверенный
    # исход попадает в публичную статистику побед.
    outcome_verified = models.BooleanField(
        default=False, verbose_name='Исход проверен администратором',
    )
    outcome_verified_by = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='verified_outcomes',
    )
    outcome_verified_at = models.DateTimeField(null=True, blank=True)
    outcome_verification_note = models.TextField(blank=True)

    # Причина отмены/отклонения — клиент видит, почему заявка закрыта.
    cancellation_reason = models.TextField(blank=True)

    # Документы и объём в страницах: список словарей
    # [{'name': ..., 'pages': N, 'file_name': ..., 'version': N, 'uploaded_by': id}].
    documents = models.JSONField(default=list, blank=True)
    # История изменений записи (документы, объём, цена до confirmed и т.п.).
    change_log = models.JSONField(default=list, blank=True)
    # Уведомления ролям при смене статуса (email/push-заглушка в API).
    notifications = models.JSONField(default=list, blank=True)

    # Аудит статусов: [{'status': ..., 'at': ISO, 'by': username, 'reason': ...}]
    status_history = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # Один слот — максимум одна активная запись. Отменённые и
            # просроченные записи не мешают освободившийся слот перебронировать.
            models.UniqueConstraint(
                fields=['slot'],
                condition=~models.Q(status__in=['cancelled', 'expired']),
                name='unique_active_appointment_per_slot',
            ),
        ]

    def __str__(self):
        return f"Заявка #{self.id} - {self.client.username} -> {self.lawyer.username}"


class Review(models.Model):
    """Отзыв клиента о работе юриста по завершённой записи (1–5 звёзд)."""
    # OneToOne: один отзыв на запись — повторная оценка невозможна
    appointment = models.OneToOneField(
        Appointment, on_delete=models.CASCADE, related_name='review'
    )
    client = models.ForeignKey(
        'accounts.User', on_delete=models.CASCADE, related_name='reviews_given'
    )
    lawyer = models.ForeignKey(
        'accounts.User', on_delete=models.CASCADE, related_name='reviews_received'
    )
    rating = models.IntegerField(
        choices=[(i, str(i)) for i in range(1, 6)],
        help_text="Оценка от 1 до 5"
    )
    comment = models.TextField(blank=True)
    is_anonymous = models.BooleanField(
        default=False, verbose_name='Анонимный отзыв',
    )
    moderation_status = models.CharField(
        max_length=10,
        choices=[
            ('pending', 'На модерации'),
            ('approved', 'Опубликован'),
            ('rejected', 'Отклонён'),
        ],
        default='approved',
        verbose_name='Модерация',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['appointment'], name='one_review_per_appointment')
        ]

    def __str__(self):
        return f"Отзыв #{self.id}: {self.rating}★ от {self.client.username} к {self.lawyer.username}"


