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
