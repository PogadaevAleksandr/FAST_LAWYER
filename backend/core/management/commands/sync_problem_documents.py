# -*- coding: utf-8 -*-
"""Заполняет ProblemDocument данными из core.problem_docs.

Запускается при старте контейнера после seed_demo. Команду можно
вызывать повторно: она пересоздаёт справочник документов.
"""

from django.core.management.base import BaseCommand

from core.models import Category, ProblemDocument
from core.problem_docs import (
    BASE_DOCUMENTS,
    PROBLEM_TYPES,
    _apply_overrides,
    _category_key,
    add_passport,
)


class Command(BaseCommand):
    help = 'Синхронизирует справочник ProblemDocument с типовыми проблемами'

    def handle(self, *args, **options):
        ProblemDocument.objects.all().delete()

        created = 0

        # Общий пакет: category=None, problem_key=''.
        for order, doc in enumerate(BASE_DOCUMENTS):
            ProblemDocument.objects.create(
                category=None,
                problem_key='',
                name=doc['name'],
                hint=doc.get('hint', ''),
                status=doc['status'],
                stage=doc['stage'],
                weight=doc['weight'],
                order=order,
                is_common=bool(doc.get('is_common')),
            )
            created += 1

        # Документы под каждую проблему каждой категории.
        for category in Category.objects.all():
            key = _category_key(category.name)
            if key not in PROBLEM_TYPES:
                continue
            for problem in PROBLEM_TYPES[key]:
                docs = add_passport(
                    _apply_overrides(problem['docs'], category.name)
                )
                for order, doc in enumerate(docs):
                    ProblemDocument.objects.create(
                        category=category,
                        problem_key=problem['key'],
                        name=doc['name'],
                        hint=doc.get('hint', ''),
                        status=doc['status'],
                        stage=doc['stage'],
                        weight=doc['weight'],
                        order=order,
                        is_common=bool(doc.get('is_common')),
                    )
                    created += 1

        self.stdout.write(self.style.SUCCESS(
            f'Документы проблем синхронизированы: {created}'
        ))
