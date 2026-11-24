from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """
    Кастомная модель пользователя.
    role: 'client', 'lawyer' или 'admin'.
    is_lawyer: Бизнес-флаг. Если True, юрист может управлять слотами
    и завершать записи (исходы дел).
    """
    ROLE_CHOICES = [
        ('client', 'Клиент'),
        ('lawyer', 'Юрист'),        # ✅ ДОБАВЛЕНО: иначе registration с role='lawyer' невалиден
        ('admin', 'Администратор')
    ]

    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='client')
    is_lawyer = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)
    success_score = models.FloatField(default=0.5, help_text="Индекс компетентности (Success Rate)")

    # Специализация (только для юристов)
    category = models.ForeignKey(
        'core.Category',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='lawyers'
    )

    diploma_file = models.FileField(upload_to='diplomas/', null=True, blank=True, verbose_name="Скан диплома")
    diploma_hash = models.CharField(max_length=64, blank=True, null=True)
    diploma_status = models.CharField(
        max_length=10,
        choices=[
            ('empty', 'Пусто'),
            ('pending', 'На проверке'),
            ('approved', 'Одобрено'),
            ('rejected', 'Отклонено')
        ],
        default='empty'
    )
    diploma_reviewer = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_lawyers'
    )

    def __str__(self):
        return self.username
