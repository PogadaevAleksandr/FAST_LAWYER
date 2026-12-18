# -*- coding: utf-8 -*-
"""Применяет исправления данных проблем и категорий одной командой.

Запуск:
    python manage.py fix_problems_data
"""
from django.core.management.base import BaseCommand

from core.models import Category
from core.problem_data_fixes import fix_category_keywords


class Command(BaseCommand):
    help = ('Обновляет ключевые слова категорий и чистит ложные совпадения '
            'в данных проблем')

    def handle(self, *args, **options):
        updated = []
        checked = 0
        for category in Category.objects.all().order_by('id'):
            checked += 1
            if fix_category_keywords(category):
                updated.append(category.name)

        self.stdout.write(self.style.SUCCESS(
            f'Проверено категорий: {checked}. Обновлено: {len(updated)}.'
        ))
        for name in updated:
            self.stdout.write(f'  - {name}')
        self.stdout.write(
            'Ключевые слова и документы типовых проблем хранятся в '
            'core/problem_docs.py и применяются при пересборке backend.'
        )

