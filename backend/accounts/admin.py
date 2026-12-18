from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils import timezone
from django.utils.html import format_html
from .models import User

@admin.register(User)
class CustomUserAdmin(UserAdmin):

    # 1. НАСТРОЙКА ФОРМЫ СОЗДАНИЯ (add_fieldsets)
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': (
                'username', 'email', 'password1', 'password2',
                'role', 'is_lawyer', 'is_verified', 'category', 'categories',
                'bio', 'address', 'avatar', 'diploma_file', 'diploma_status'
            ),
        }),
    )

    # 2. НАСТРОЙКА ФОРМЫ РЕДАКТИРОВАНИЯ (fieldsets)
    fieldsets = UserAdmin.fieldsets + (
        (u'Юридическая информация', {
            'fields': (
                'role',
                'is_lawyer',
                'is_verified',
                'success_score',
                'category',
                'categories',
                'bio',
                'address',
                'avatar',
                'diploma_file',
                'diploma_hash',
                'diploma_status',
                'diploma_reviewer'
            ),
        }),
    )

    # 3. ЧТО ВИДНО В СПИСКЕ ПОЛЬЗОВАТЕЛЕЙ
    # ← ДОБАВЛЕНО: diploma_link — клик по нему открывает скан диплома
    list_display = (
        'username', 'email', 'role', 'is_lawyer',
        'is_verified', 'diploma_status', 'diploma_link',
        'category', 'success_score'
    )

    # 4. ФИЛЬТРЫ СПРАВА
    list_filter = ('role', 'is_lawyer', 'is_verified', 'diploma_status', 'category')

    search_fields = ['username', 'email']

    # ← ДОБАВЛЕНО: массовые действия для модерации
    actions = ['approve_diplomas', 'reject_diplomas']

    # 5. ССЫЛКА НА ДИПЛОМ В СПИСКЕ
    # ← ДОБАВЛЕННЫЙ БЛОК
    @admin.display(description='Диплом')
    def diploma_link(self, obj):
        if obj.diploma_file:
            return format_html(
                '<a href="{}" target="_blank">Открыть скан</a>',
                obj.diploma_file.url
            )
        return '—'

    # 6. ДЕЙСТВИЯ МОДЕРАЦИИ
    # ← ДОБАВЛЕННЫЙ БЛОК. Важно: обновляем ОБА флага синхронно —
    # каталог клиентов смотрит на is_verified, кабинет юриста — на diploma_status
    @admin.action(description='Одобрить диплом (выбранным юристам)')
    def approve_diplomas(self, request, queryset):
        updated = queryset.filter(role='lawyer', is_lawyer=True).update(
            diploma_status='approved',
            is_verified=True,
            diploma_reviewer=request.user,
        )
        self.message_user(request, f'Одобрено юристов: {updated}')

    @admin.action(description='Отклонить диплом (выбранным юристам)')
    def reject_diplomas(self, request, queryset):
        updated = queryset.filter(role='lawyer', is_lawyer=True).update(
            diploma_status='rejected',
            is_verified=False,
            diploma_reviewer=request.user,
        )
        self.message_user(request, f'Отклонено юристов: {updated}')

    # 7. ОГРАНИЧЕНИЕ ПРАВ (чтобы юрист не подтвердил сам себя
    #    и не поднял себе рейтинг)
    def get_readonly_fields(self, request, obj=None):
        readonly = super().get_readonly_fields(request, obj)

        if request.user.is_lawyer and obj and obj.id == request.user.id:
            readonly += ('is_verified', 'diploma_status', 'diploma_reviewer',
                         'success_score', 'role', 'is_lawyer')

        return readonly
