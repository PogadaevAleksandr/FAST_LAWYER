from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models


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

    # Индекс компетентности по подтверждённым судебным делам:
    # score = (wins + k) / (total + 2*k), k = 3.
    competence_score = models.DecimalField(
        max_digits=4, decimal_places=3, default=Decimal('0.500'),
        verbose_name='Индекс компетентности по судебным делам',
    )
    competence_total_cases = models.PositiveIntegerField(
        default=0, verbose_name='Подтверждённых судебных дел',
    )
    competence_wins = models.PositiveIntegerField(
        default=0, verbose_name='Выигранных подтверждённых дел',
    )

    # Основная специализация (только для юристов). Используется для цены
    # и прогноза успеха, но каталог ищет юриста по всем categories.
    category = models.ForeignKey(
        'core.Category',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='lawyers'
    )

    # Дополнительные специализации: юрист-универсал виден в нескольких
    # категориях, а не только в основной.
    categories = models.ManyToManyField(
        'core.Category',
        blank=True,
        related_name='multi_lawyers',
        verbose_name='Категории практики',
    )

    bio = models.TextField(blank=True, verbose_name='О себе')
    address = models.CharField(
        max_length=255, blank=True, default='',
        verbose_name='Адрес приёма',
        help_text='Например: г. Киров, ул. Ленина, д. 102, оф. 305',
    )

    # FileField, а не ImageField: проект не требует Pillow, а фото — необязательно.
    avatar = models.FileField(upload_to='avatars/', null=True, blank=True, verbose_name="Фото профиля")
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

    def save(self, *args, **kwargs):
        """Держим role и is_lawyer согласованными.

        Старые аккаунты могли получить is_lawyer=True без role='lawyer'
        (поле role появилось позже). Из-за этого юрист видел кабинет клиента.
        """
        if self.is_lawyer and self.role == 'client':
            self.role = 'lawyer'
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'role'}
        elif not self.is_lawyer and self.role == 'lawyer':
            self.role = 'client'
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'role'}

        super().save(*args, **kwargs)

    def __str__(self):
        return self.username
