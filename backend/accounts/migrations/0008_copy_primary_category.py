from django.db import migrations


def copy_primary_category(apps, schema_editor):
    """Основная специализация становится первой в наборе практик.

    Без этого у существующих юристов ManyToMany остался бы пустым,
    и фильтр каталога по категории перестал бы их находить.
    """
    User = apps.get_model('accounts', 'User')
    for user in User.objects.filter(is_lawyer=True, category__isnull=False):
        user.categories.add(user.category_id)


def reverse(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for user in User.objects.filter(is_lawyer=True):
        user.categories.clear()


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0007_user_bio_user_categories'),
    ]

    operations = [
        migrations.RunPython(copy_primary_category, reverse),
    ]
