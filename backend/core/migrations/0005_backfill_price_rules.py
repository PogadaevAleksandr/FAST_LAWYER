from decimal import Decimal

from django.db import migrations

DEFAULT_PRICES = (
    ('консультац', Decimal('1500')),
    ('представительств', Decimal('8000')),
    ('суд', Decimal('8000')),
    ('составлен', Decimal('3000')),
    ('документ', Decimal('3000')),
    ('исков', Decimal('3000')),
    ('претенз', Decimal('3000')),
    ('жалоб', Decimal('3000')),
    ('заявлен', Decimal('3000')),
    ('ходатайств', Decimal('3000')),
    ('договор', Decimal('3000')),
)
DEFAULT_SERVICE_PRICE = Decimal('2000')


def price_for(service):
    name = (service.name or '').lower()
    for fragment, price in DEFAULT_PRICES:
        if fragment in name:
            return price
    return DEFAULT_SERVICE_PRICE


def backfill_price_rules(apps, schema_editor):
    """Создаёт недостающие цены для всех пар «категория — услуга».

    Без этого юристы из категорий, которые не входили в demo-набор,
    не могли принимать записи: API отвечал 400 «цена не настроена».
    """
    Category = apps.get_model('core', 'Category')
    Service = apps.get_model('core', 'Service')
    PriceRule = apps.get_model('core', 'PriceRule')

    existing = set(PriceRule.objects.values_list('category_id', 'service_id'))
    to_create = []
    for category in Category.objects.all():
        for service in Service.objects.all():
            if (category.id, service.id) in existing:
                continue
            to_create.append(PriceRule(
                category=category,
                service=service,
                base_rate=price_for(service),
            ))
    PriceRule.objects.bulk_create(to_create)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0004_unique_price_rule'),
    ]

    operations = [
        migrations.RunPython(backfill_price_rules, noop),
    ]
