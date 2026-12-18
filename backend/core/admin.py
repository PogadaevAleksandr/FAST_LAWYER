import re

from django import forms
from django.contrib import admin, messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .competence import recalculate_competence_for_lawyers
from .models import Category, Service, TimeSlot, Appointment, Review
from .utils import document_entries, keyword_entries


def _split_line(line):
    return [part.strip() for part in re.split(r'\s*[|=]\s*', line, maxsplit=2)]


def _clamp_weight(value, default=3):
    try:
        weight = int(value)
    except (TypeError, ValueError):
        weight = default
    return max(1, min(10, weight))


def parse_keywords_text(text):
    """Строки «слово | вес» → [{'word': ..., 'weight': ...}] без дублей."""
    result, seen = [], set()
    for raw in (text or '').splitlines():
        if not raw.strip() or raw.strip().startswith('#'):
            continue
        parts = _split_line(raw)
        word = parts[0]
        if not word or word.lower() in seen:
            continue
        seen.add(word.lower())
        result.append({
            'word': word,
            'weight': _clamp_weight(parts[1] if len(parts) > 1 else 3),
        })
    return result


def parse_docs_text(text):
    """Строки «документ | вес | обязательный» → список словарей."""
    result, seen = [], set()
    for raw in (text or '').splitlines():
        if not raw.strip() or raw.strip().startswith('#'):
            continue
        parts = _split_line(raw)
        name = parts[0]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        required = True
        if len(parts) > 2:
            required = parts[2].lower() not in (
                'нет', 'no', '0', 'false', 'необязательный', '-',
            )
        result.append({
            'name': name,
            'weight': _clamp_weight(parts[1] if len(parts) > 1 else 3),
            'required': required,
        })
    return result


def format_keywords_text(items):
    return '\n'.join(
        f'{word} | {weight}' for word, weight in keyword_entries(items)
    )


def format_docs_text(items):
    return '\n'.join(
        f"{item['name']} | {item['weight']} | "
        + ('обязательный' if item['required'] else 'необязательный')
        for item in document_entries(items)
    )


class CategoryAdminForm(forms.ModelForm):
    keywords_text = forms.CharField(
        required=False,
        label='Слова для скоринга',
        widget=forms.Textarea(attrs={'rows': 12, 'class': 'vLargeTextField'}),
        help_text=(
            'Одно слово на строку в формате «слово | вес». Вес от 1 до 10: '
            'чем важнее слово, тем больше баллов оно добавляет категории. '
            'Пример: «развод | 5». Без веса используется 3.'
        ),
    )
    required_docs_text = forms.CharField(
        required=False,
        label='Документы и их вес',
        widget=forms.Textarea(attrs={'rows': 12, 'class': 'vLargeTextField'}),
        help_text=(
            'Один документ на строку: «документ | вес | обязательность». '
            'Вес от 1 до 10 влияет на процент готовности. Пример: '
            '«Паспорт | 5 | обязательный». Без веса используется 3.'
        ),
    )

    class Meta:
        model = Category
        fields = ('name', 'base_success_rate')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['keywords_text'].initial = format_keywords_text(
                self.instance.keywords
            )
            self.fields['required_docs_text'].initial = format_docs_text(
                self.instance.required_docs
            )

    def clean_keywords_text(self):
        return parse_keywords_text(self.cleaned_data.get('keywords_text'))

    def clean_required_docs_text(self):
        return parse_docs_text(self.cleaned_data.get('required_docs_text'))

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.keywords = self.cleaned_data['keywords_text']
        instance.required_docs = self.cleaned_data['required_docs_text']
        if commit:
            instance.save()
        return instance


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    """Категории права: слова и документы для скоринга.

    Редактор принимает строки «слово | вес» и «документ | вес | обязательность»,
    чтобы не заполнять JSON вручную.
    """
    form = CategoryAdminForm
    list_display = (
        'name', 'base_success_rate', 'keywords_count', 'docs_count',
    )
    search_fields = ('name',)
    list_display_links = ('name',)

    def keywords_count(self, obj):
        return len(keyword_entries(obj.keywords))

    keywords_count.short_description = 'Слов'

    def docs_count(self, obj):
        return len(document_entries(obj.required_docs))

    docs_count.short_description = 'Документов'


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    """Админка для услуг: тип, цена и параметры расчёта хранятся в услуге."""
    list_display = (
        'name', 'category', 'service_type', 'duration_minutes', 'base_price',
        'min_hours', 'hourly_rate', 'deadline_days',
    )
    list_filter = ('service_type', 'category')
    search_fields = ('name',)
    list_display_links = ('name',)
    list_editable = ('base_price',)


@admin.register(TimeSlot)
class TimeSlotAdmin(admin.ModelAdmin):
    """
    Админка для управления временными слотами.
    """
    list_display = ('lawyer', 'service', 'start_time', 'is_booked')
    search_fields = ('lawyer__username', 'lawyer__email', 'service__name')
    list_filter = ('is_booked', 'lawyer', 'service')
    list_select_related = ('lawyer', 'service')
    ordering = ('start_time',)
    list_display_links = ('start_time',)
    readonly_fields = ('lawyer',)

    def has_add_permission(self, request):
        # Слоты публикует только сам юрист в личном кабинете —
        # администратор не создаёт расписание за него.
        return False


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    """
    Админка для записей на прием.
    ПОЛЯ 'created' УДАЛЕНЫ из list_display, ordering и list_filter.
    """
    # Удалено поле 'created', так как его нет в модели Appointment
    list_display = (
        'id', 'client_link', 'lawyer_link', 'service', 'status',
        'appointment_type', 'scheduled_date', 'court_date', 'case_number',
        'due_date', 'final_price',
        'outcome', 'outcome_verified', 'outcome_document_link',
    )
    
    search_fields = (
        'client__username', 'client__email', 
        'lawyer__username', 'lawyer__email',
        'id'
    )
    
    # Удалено 'created' из фильтров
    list_filter = (
        'status', 'service__service_type', 'appointment_type',
        'outcome', 'outcome_verified', 'lawyer', 'client',
    )
    
    list_select_related = ('client', 'lawyer', 'service')
    
    # Удалено 'created' из сортировки
    ordering = ('-id',) # Сортируем по ID как по дате создания (чем больше ID, тем новее)
    
    list_display_links = ('id', 'client_link')

    actions = ('approve_outcome', 'reject_outcome')

    @admin.action(description='Подтвердить исход по документу')
    def approve_outcome(self, request, queryset):
        """Подтверждает исход только у записей с приложенным документом."""
        eligible = queryset.filter(
            outcome__isnull=False, outcome_verified=False,
        ).exclude(outcome_document='').exclude(outcome_document__isnull=True)
        skipped = queryset.count() - eligible.count()
        lawyer_ids = list(
            eligible.filter(
                appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
            ).values_list('lawyer_id', flat=True)
        )
        updated = eligible.update(
            outcome_verified=True,
            outcome_verified_by=request.user,
            outcome_verified_at=timezone.now(),
            outcome_verification_note='Подтверждено администратором по документу.',
        )
        if lawyer_ids:
            recalculate_competence_for_lawyers(lawyer_ids)
        if updated:
            self.message_user(
                request,
                f'Исход подтверждён у {updated} записей. Учтён в статистике юристов.',
                messages.SUCCESS,
            )
        if skipped:
            self.message_user(
                request,
                f'{skipped} записей пропущено: нет исхода или документа об исходе.',
                messages.WARNING,
            )

    @admin.action(description='Отклонить исход (не учитывать в статистике)')
    def reject_outcome(self, request, queryset):
        to_reject = queryset.filter(outcome__isnull=False)
        lawyer_ids = list(
            to_reject.filter(
                appointment_type=Appointment.APPOINTMENT_TYPE_COURT_CASE,
            ).values_list('lawyer_id', flat=True)
        )
        updated = to_reject.update(
            outcome_verified=False,
            outcome_verified_by=request.user,
            outcome_verified_at=timezone.now(),
            outcome_verification_note='Исход отклонён администратором.',
        )
        if lawyer_ids:
            recalculate_competence_for_lawyers(lawyer_ids)
        self.message_user(
            request,
            f'Исход отклонён у {updated} записей. В статистику он не попадёт.',
            messages.WARNING,
        )

    def save_model(self, request, obj, form, change):
        # Если администратор отмечает исход подтверждённым в карточке,
        # фиксируем, кто и когда это сделал.
        if obj.outcome_verified and not obj.outcome_verified_at:
            obj.outcome_verified_by = request.user
            obj.outcome_verified_at = timezone.now()
            if not obj.outcome_verification_note:
                obj.outcome_verification_note = (
                    'Подтверждено администратором по документу.'
                )
        super().save_model(request, obj, form, change)
        if (obj.outcome_verified
                and obj.appointment_type == Appointment.APPOINTMENT_TYPE_COURT_CASE):
            recalculate_competence_for_lawyers([obj.lawyer_id])

    def client_link(self, obj):
        if obj.client:
            url = reverse("admin:accounts_user_change", args=[obj.client.pk])
            return format_html('<a href="{}" target="_blank" style="color: #337ab7;">{}</a>', url, obj.client)
        return "-"
    
    client_link.short_description = 'Клиент'
    client_link.admin_order_field = 'client__username'

    def lawyer_link(self, obj):
        if obj.lawyer:
            url = reverse("admin:accounts_user_change", args=[obj.lawyer.pk])
            return format_html('<a href="{}" target="_blank" style="color: #337ab7;">{}</a>', url, obj.lawyer)
        return "-"

    lawyer_link.short_description = 'Юрист'
    lawyer_link.admin_order_field = 'lawyer__username'

    def outcome_document_link(self, obj):
        if not obj.outcome_document:
            return '—'
        return format_html(
            '<a href="{}" target="_blank" style="color: #337ab7;">Открыть документ</a>',
            obj.outcome_document.url,
        )

    outcome_document_link.short_description = 'Документ об исходе'


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    """Отзывы клиентов.

    Только просмотр: оценка влияет на индекс компетентности, поэтому
    менять её вручную нельзя. Удалить спам-отзыв администратор может.
    """
    list_display = (
        'id', 'appointment_link', 'client_link', 'lawyer_link',
        'rating', 'is_anonymous', 'moderation_status', 'created_at',
    )
    list_filter = ('rating', 'moderation_status', 'is_anonymous', 'created_at', 'lawyer')
    actions = ('approve_reviews', 'reject_reviews')
    search_fields = (
        'client__username', 'client__email',
        'lawyer__username', 'lawyer__email',
        'comment',
    )
    list_select_related = ('appointment', 'client', 'lawyer')
    ordering = ('-created_at',)
    list_display_links = ('id',)
    readonly_fields = (
        'appointment', 'client', 'lawyer', 'rating', 'comment',
        'is_anonymous', 'moderation_status', 'created_at',
    )

    @admin.action(description='Опубликовать выбранные отзывы')
    def approve_reviews(self, request, queryset):
        from .utils import update_lawyer_rating
        lawyers = set()
        for review in queryset.select_related('lawyer'):
            review.moderation_status = 'approved'
            review.save(update_fields=['moderation_status'])
            lawyers.add(review.lawyer)
        for lawyer in lawyers:
            update_lawyer_rating(lawyer)
        self.message_user(request, f'Опубликовано отзывов: {queryset.count()}',
                          messages.SUCCESS)

    @admin.action(description='Отклонить выбранные отзывы')
    def reject_reviews(self, request, queryset):
        from .utils import update_lawyer_rating
        lawyers = set()
        for review in queryset.select_related('lawyer'):
            review.moderation_status = 'rejected'
            review.save(update_fields=['moderation_status'])
            lawyers.add(review.lawyer)
        for lawyer in lawyers:
            update_lawyer_rating(lawyer)
        self.message_user(request, f'Отклонено отзывов: {queryset.count()}',
                          messages.WARNING)

    def has_add_permission(self, request):
        # Отзыв создаётся только клиентом по завершённой записи.
        return False

    def appointment_link(self, obj):
        url = reverse(
            'admin:core_appointment_change', args=[obj.appointment_id]
        )
        return format_html(
            '<a href="{}" target="_blank" style="color: #337ab7;">#{}</a>',
            url, obj.appointment_id,
        )

    appointment_link.short_description = 'Запись'
    appointment_link.admin_order_field = 'appointment_id'

    def client_link(self, obj):
        url = reverse('admin:accounts_user_change', args=[obj.client_id])
        return format_html(
            '<a href="{}" target="_blank" style="color: #337ab7;">{}</a>',
            url, obj.client,
        )

    client_link.short_description = 'Клиент'
    client_link.admin_order_field = 'client__username'

    def lawyer_link(self, obj):
        url = reverse('admin:accounts_user_change', args=[obj.lawyer_id])
        return format_html(
            '<a href="{}" target="_blank" style="color: #337ab7;">{}</a>',
            url, obj.lawyer,
        )

    lawyer_link.short_description = 'Юрист'
    lawyer_link.admin_order_field = 'lawyer__username'

