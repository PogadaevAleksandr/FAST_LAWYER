from django.db import migrations


def sync_lawyer_roles(apps, schema_editor):
    """Приводим role в соответствие с is_lawyer у старых аккаунтов.

    Поле role появилось позже флага is_lawyer, поэтому у части юристов
    осталось role='client'. Из-за этого они попадали в кабинет клиента
    и не могли создавать слоты.
    """
    User = apps.get_model('accounts', 'User')
    User.objects.filter(is_lawyer=True).exclude(role='admin').update(role='lawyer')
    User.objects.filter(is_lawyer=False, role='lawyer').update(role='client')


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_alter_user_role'),
    ]

    operations = [
        migrations.RunPython(sync_lawyer_roles, noop),
    ]
