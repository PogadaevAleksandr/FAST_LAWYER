from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from .models import Category, Service, PriceRule, TimeSlot, Appointment

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    """
    Админка для категорий юристов.
    """
    list_display = ('name', 'base_success_rate')
    search_fields = ('name',)
    list_display_links = ('name',)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    """
    Админка для услуг.
    ПОЛЕ 'base_price' УДАЛЕНО из list_display, так как его нет в модели Service.
    """
    list_display = ('name', 'duration_minutes')
    search_fields = ('name',)
    list_display_links = ('name',)


@admin.register(PriceRule)
class PriceRuleAdmin(admin.ModelAdmin):
    """
    Админка для правил ценообразования.
    """
    list_display = ('category', 'service', 'base_rate')
    search_fields = ('category__name', 'service__name')
    list_filter = ('category', 'service')
    list_select_related = ('category', 'service')
    list_display_links = ('category', 'service')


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


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    """
    Админка для записей на прием.
    ПОЛЯ 'created' УДАЛЕНЫ из list_display, ordering и list_filter.
    """
    # Удалено поле 'created', так как его нет в модели Appointment
    list_display = (
        'id', 'client_link', 'lawyer_link', 'status',
        'outcome', 'outcome_verified', 'outcome_document_link',
    )
    
    search_fields = (
        'client__username', 'client__email', 
        'lawyer__username', 'lawyer__email',
        'id'
    )
    
    # Удалено 'created' из фильтров
    list_filter = ('status', 'outcome', 'outcome_verified', 'lawyer', 'client') 
    
    list_select_related = ('client', 'lawyer')
    
    # Удалено 'created' из сортировки
    ordering = ('-id',) # Сортируем по ID как по дате создания (чем больше ID, тем новее)
    
    list_display_links = ('id', 'client_link')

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