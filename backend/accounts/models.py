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
