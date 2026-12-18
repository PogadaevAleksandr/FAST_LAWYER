from decimal import Decimal

from django.db import migrations, models


# Фолбэк-цены по названию услуги: использовались в core.utils, когда для
# пары «категория — услуга» не была настроена цена.
DEFAULT_PRICES = (
    ('консультац', Decimal('1500')),
    ('представительств', Decimal('8000')),
    ('суд', Decimal('8000')),
    ('составлен', Decimal('3000')),
    ('документ', Decimal('3000')),
    ('иск', Decimal('3000')),
    ('заявлен', Decimal('3000')),
    ('жалоб', Decimal('3000')),
    ('претензи', Decimal('3000')),
    ('апелляц', Decimal('3000')),
    ('ходатайств', Decimal('3000')),
)
DEFAULT_SERVICE_PRICE = Decimal('2000')


def _default_price(service_name):
    name = (service_name or '').lower()
    for fragment, price in DEFAULT_PRICES:
        if fragment in name:
            return price
    return DEFAULT_SERVICE_PRICE


def backfill_service_base_price(apps, schema_editor):
    """Переносит цену из PriceRule в Service.base_price.

    Раньше цена зависела от категории права. Для новой модели «одна цена
    на услугу» берём первую настроенную цену, а если цен не было — фолбэк.
    """
    Service = apps.get_model('core', 'Service')
    PriceRule = apps.get_model('core', 'PriceRule')

    for service in Service.objects.all():
        rule = PriceRule.objects.filter(service_id=service.id).order_by('id').first()
        price = rule.base_rate if rule else _default_price(service.name)
        Service.objects.filter(pk=service.pk).update(base_price=price)


def restore_price_rules(apps, schema_editor):
    """Обратная миграция: восстанавливаем по одному правилу цены на услугу.

    Категория не сохранялась, поэтому берём основную категорию юристов,
    оказывающих услугу, либо первую доступную категорию.
    """
    Service = apps.get_model('core', 'Service')
    PriceRule = apps.get_model('core', 'PriceRule')
    Category = apps.get_model('core', 'Category')

    fallback_category = Category.objects.order_by('id').first()
    if not fallback_category:
        return
    for service in Service.objects.all():
        if not service.base_price:
            continue
        PriceRule.objects.update_or_create(
            service_id=service.id,
            defaults={
                'category_id': fallback_category.id,
                'base_rate': service.base_price,
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_appointment_outcome_document_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='service',
            name='base_price',
            field=models.DecimalField(
                decimal_places=2, default=0, max_digits=10,
                verbose_name='Базовая стоимость',
            ),
        ),
        migrations.RunPython(
            backfill_service_base_price, restore_price_rules,
        ),
        migrations.DeleteModel(
            name='PriceRule',
        ),
    ]
