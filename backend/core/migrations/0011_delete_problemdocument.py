# -*- coding: utf-8 -*-
"""Удаляет таблицу документов проблем.

Логика документов перенесена полностью в код (core/problem_docs.py),
поэтому отдельная модель и таблица в базе больше не нужны.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_problemdocument'),
    ]

    operations = [
        migrations.DeleteModel(
            name='ProblemDocument',
        ),
    ]
