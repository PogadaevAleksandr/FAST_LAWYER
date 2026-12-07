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
    name = models.CharField(max_length=100)
    duration_minutes = models.IntegerField()
    # Цена хранится прямо в услуге — отдельная модель цены больше не нужна.
    base_price = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        verbose_name='Базовая стоимость',
    )

    def __str__(self):
        return self.name


class TimeSlot(models.Model):
    # 'accounts.User' строкой — чтобы не было циклического импорта
    lawyer = models.ForeignKey('accounts.User', on_delete=models.CASCADE)
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    is_booked = models.BooleanField(default=False)

    class Meta:
        unique_together = ('lawyer', 'start_time', 'end_time')

    def __str__(self):
        return f"{self.lawyer.username} - {self.start_time.strftime('%d.%m %H:%M')}"


class Appointment(models.Model):
    client = models.ForeignKey(
        'accounts.User', on_delete=models.PROTECT, related_name='client_appointments'
    )
    lawyer = models.ForeignKey(
        'accounts.User', on_delete=models.PROTECT, related_name='lawyer_appointments'
    )
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    slot = models.ForeignKey(TimeSlot, on_delete=models.PROTECT)

    status = models.CharField(
        max_length=10,
        choices=[
            ('pending', 'Ожидает'),
            ('confirmed', 'Подтверждено'),
            ('completed', 'Завершено'),
            ('cancelled', 'Отменено')
        ],
        default='pending'
    )

    estimated_price = models.DecimalField(max_digits=10, decimal_places=2)
    predicted_success = models.FloatField()

    first_response_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(
        max_length=10,
        choices=[
            ('win', 'Выиграно'),
            ('loss', 'Проиграно')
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

    # Аудит статусов: [{'status': ..., 'at': ISO, 'by': username, 'reason': ...}]
    status_history = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # Один слот — максимум одна активная запись. Отменённые записи
            # не мешают освободившийся слот перебронировать.
            models.UniqueConstraint(
                fields=['slot'],
                condition=~models.Q(status='cancelled'),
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
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['appointment'], name='one_review_per_appointment')
        ]

    def __str__(self):
        return f"Отзыв #{self.id}: {self.rating}★ от {self.client.username} к {self.lawyer.username}"


class ProblemDocument(models.Model):
    """Документ по конкретному типу проблемы.

    Базовый пакет хранится с пустыми category и problem_key.
    Специфичные документы привязаны к категории и ключу проблемы.

    status:
      - required     — обязателен, входит в знаменатель скоринга;
      - optional     — желателен, входит в знаменатель, но не блокирует готовность;
      - not_required — не нужен для этой ситуации, исключается из скоринга.

    stage:
      - pre_trial  — досудебный этап (претензия, сбор документов);
      - trial      — судебный этап (иск, госпошлина, копии для суда);
      - post_trial — после суда (исполнительное производство).
    """

    STATUS_CHOICES = [
        ('required', 'Обязательный'),
        ('optional', 'Желательный'),
        ('not_required', 'Не требуется'),
    ]
    STAGE_CHOICES = [
        ('pre_trial', 'Досудебный'),
        ('trial', 'Судебный'),
        ('post_trial', 'После суда'),
    ]

    category = models.ForeignKey(
        Category, on_delete=models.CASCADE, null=True, blank=True,
        related_name='problem_documents',
        verbose_name='Категория',
    )
    problem_key = models.CharField(
        max_length=50, blank=True, default='',
        verbose_name='Ключ типа проблемы',
        help_text='Пусто — базовый пакет документов.',
    )
    name = models.CharField(max_length=255, verbose_name='Документ')
    hint = models.CharField(max_length=255, blank=True, default='',
                            verbose_name='Подсказка')
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='required',
        verbose_name='Статус документа',
    )
    stage = models.CharField(
        max_length=20, choices=STAGE_CHOICES, default='pre_trial',
        verbose_name='Этап',
    )
    is_common = models.BooleanField(
        default=False, verbose_name='Общий документ',
        help_text='Нужен для всех категорий.',
    )
    weight = models.PositiveSmallIntegerField(default=5, verbose_name='Вес')
    order = models.PositiveSmallIntegerField(default=0, verbose_name='Порядок')

    class Meta:
        ordering = ['order', 'id']
        unique_together = ('category', 'problem_key', 'name')
        verbose_name = 'Документ проблемы'
        verbose_name_plural = 'Документы проблем'

    def __str__(self):
        return self.name
