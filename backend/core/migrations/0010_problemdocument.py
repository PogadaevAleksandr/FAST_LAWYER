# -*- coding: utf-8 -*-
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_appointment_unique_active_appointment_per_slot'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProblemDocument',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('problem_key', models.CharField(
                    blank=True, default='', help_text='Пусто — базовый пакет документов.',
                    max_length=50, verbose_name='Ключ типа проблемы')),
                ('name', models.CharField(max_length=255, verbose_name='Документ')),
                ('hint', models.CharField(blank=True, default='', max_length=255,
                                          verbose_name='Подсказка')),
                ('status', models.CharField(
                    choices=[('required', 'Обязательный'),
                             ('optional', 'Желательный'),
                             ('not_required', 'Не требуется')],
                    default='required', max_length=20,
                    verbose_name='Статус документа')),
                ('stage', models.CharField(
                    choices=[('pre_trial', 'Досудебный'),
                             ('trial', 'Судебный'),
                             ('post_trial', 'После суда')],
                    default='pre_trial', max_length=20, verbose_name='Этап')),
                ('is_common', models.BooleanField(
                    default=False, help_text='Нужен для всех категорий.',
                    verbose_name='Общий документ')),
                ('weight', models.PositiveSmallIntegerField(default=5,
                                                            verbose_name='Вес')),
                ('order', models.PositiveSmallIntegerField(default=0,
                                                           verbose_name='Порядок')),
                ('category', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name='problem_documents', to='core.category',
                    verbose_name='Категория')),
            ],
            options={
                'verbose_name': 'Документ проблемы',
                'verbose_name_plural': 'Документы проблем',
                'ordering': ['order', 'id'],
                'unique_together': {('category', 'problem_key', 'name')},
            },
        ),
    ]
