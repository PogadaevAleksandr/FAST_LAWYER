# -*- coding: utf-8 -*-
"""Проверка: фактическая схема БД совпадает с ER-схемой проекта.

Запуск:
    docker compose exec backend python manage.py check_er

Команда сверяет:
  * таблицы и поля, показанные на ER-слайде;
  * связи и их кардинальность (FK, OneToOne, M2M);
  * ограничения (частичный unique-индекс и уникальность отзыва);
  * регистрацию моделей в админке Django.

Лишние поля и технические таблицы не считаются ошибкой: ER-слайд
показывает логическое ядро, а не полный дамп PostgreSQL.
"""

from django.apps import apps
from django.contrib import admin
from django.core.management.base import BaseCommand
from django.db import connection

# Таблицы и поля, которые видны на ER-слайде.
EXPECTED_TABLES = {
    'accounts_user': {
        'id', 'username', 'email', 'role', 'is_lawyer',
        'diploma_status', 'category_id',
    },
    'core_category': {
        'id', 'name', 'keywords', 'base_success_rate', 'required_docs',
    },
    'core_service': {
        'id', 'name', 'duration_minutes', 'base_price',
    },
    'core_timeslot': {
        'id', 'lawyer_id', 'service_id', 'start_time', 'end_time', 'is_booked',
    },
    'core_appointment': {
        'id', 'client_id', 'lawyer_id', 'service_id', 'slot_id',
        'status', 'outcome', 'outcome_document',
        'outcome_verified', 'outcome_confirmed_by_client',
    },
    'core_review': {
        'id', 'appointment_id', 'rating', 'comment', 'created_at',
        'client_id', 'lawyer_id',
    },
    'accounts_user_categories': {
        'user_id', 'category_id',
    },
}

# (app, model, field, app, to_model, тип)
EXPECTED_RELATIONS = [
    ('accounts', 'User', 'category', 'core', 'Category', 'fk'),
    ('accounts', 'User', 'categories', 'core', 'Category', 'm2m'),
    ('accounts', 'User', 'diploma_reviewer', 'accounts', 'User', 'fk'),
    ('core', 'TimeSlot', 'lawyer', 'accounts', 'User', 'fk'),
    ('core', 'TimeSlot', 'service', 'core', 'Service', 'fk'),
    ('core', 'Appointment', 'client', 'accounts', 'User', 'fk'),
    ('core', 'Appointment', 'lawyer', 'accounts', 'User', 'fk'),
    ('core', 'Appointment', 'service', 'core', 'Service', 'fk'),
    ('core', 'Appointment', 'slot', 'core', 'TimeSlot', 'fk'),
    ('core', 'Appointment', 'outcome_verified_by', 'accounts', 'User', 'fk'),
    ('core', 'Review', 'appointment', 'core', 'Appointment', 'o2o'),
    ('core', 'Review', 'client', 'accounts', 'User', 'fk'),
    ('core', 'Review', 'lawyer', 'accounts', 'User', 'fk'),
]

EXPECTED_ADMIN = {
    'User', 'Category', 'Service', 'TimeSlot', 'Appointment', 'Review',
}

PARTIAL_INDEX = 'unique_active_appointment_per_slot'


class Command(BaseCommand):
    help = 'Сверяет фактическую схему БД с ER-схемой проекта'

    def handle(self, *args, **options):
        errors = []
        self.stdout.write(self.style.MIGRATE_HEADING(
            'Проверка ER-схемы: БД ↔ модели ↔ админка'
        ))
        self.stdout.write('')

        self._check_tables(errors)
        self._check_relations(errors)
        self._check_constraints(errors)
        self._check_admin(errors)

        self.stdout.write('')
        if errors:
            self.stdout.write(self.style.ERROR(
                f'ИТОГ: найдено расхождений — {len(errors)}'
            ))
            for error in errors:
                self.stdout.write(self.style.ERROR(f'  ✗ {error}'))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            'ИТОГ: проект соответствует ER-схеме презентации'
        ))

    # --- таблицы и поля -------------------------------------------------
    def _check_tables(self, errors):
        actual_tables = set(connection.introspection.table_names())
        checked = 0
        info = []
        with connection.cursor() as cursor:
            for table, expected_columns in EXPECTED_TABLES.items():
                if table not in actual_tables:
                    errors.append(f'таблица {table} отсутствует в БД')
                    continue
                description = connection.introspection.get_table_description(
                    cursor, table
                )
                actual_columns = {column.name for column in description}
                missing = expected_columns - actual_columns
                if missing:
                    errors.append(
                        f'{table}: нет полей {", ".join(sorted(missing))}'
                    )
                else:
                    checked += 1
                extra = actual_columns - expected_columns
                if extra:
                    info.append(f'{table}: +{len(extra)} служ. полей')
        if checked == len(EXPECTED_TABLES):
            self.stdout.write(self.style.SUCCESS(
                f'[OK] Таблицы и поля: {checked}/{len(EXPECTED_TABLES)} '
                'совпадают со слайдом'
            ))
        if info:
            self.stdout.write(
                '     На слайде не показаны служебные поля: '
                + '; '.join(info)
            )

    # --- связи ----------------------------------------------------------
    def _check_relations(self, errors):
        checked = 0
        for app1, model1, field_name, app2, model2, kind in EXPECTED_RELATIONS:
            try:
                model = apps.get_model(app1, model1)
                target = apps.get_model(app2, model2)
            except LookupError as exc:
                errors.append(f'не найдена модель: {exc}')
                continue
            try:
                field = model._meta.get_field(field_name)
            except Exception:
                errors.append(f'{model1}.{field_name}: поле не найдено')
                continue

            if field.related_model is not target:
                errors.append(
                    f'{model1}.{field_name}: ссылается на '
                    f'{field.related_model.__name__}, а не на {model2}'
                )
                continue

            if kind == 'fk' and not (field.many_to_one and not field.one_to_one):
                errors.append(f'{model1}.{field_name}: ожидался FK, а не O2O')
                continue
            if kind == 'o2o' and not field.one_to_one:
                errors.append(f'{model1}.{field_name}: ожидался OneToOne')
                continue
            if kind == 'm2m' and not field.many_to_many:
                errors.append(f'{model1}.{field_name}: ожидалась M:N')
                continue
            checked += 1

        if checked == len(EXPECTED_RELATIONS):
            self.stdout.write(self.style.SUCCESS(
                f'[OK] Связи: {checked}/{len(EXPECTED_RELATIONS)} '
                'совпадают по типу и цели'
            ))

        # Ключевая проверка кардинальности из слайда.
        slot = apps.get_model('core', 'Appointment')._meta.get_field('slot')
        if slot.one_to_one:
            errors.append(
                'Appointment.slot оформлен как OneToOne — на слайде 1:N'
            )
        else:
            self.stdout.write(self.style.SUCCESS(
                '[OK] TimeSlot → Appointment: 1:N (FK, не OneToOne)'
            ))

        review = apps.get_model('core', 'Review')._meta.get_field('appointment')
        if review.one_to_one:
            self.stdout.write(self.style.SUCCESS(
                '[OK] Appointment → Review: 1:1 (OneToOne)'
            ))

    # --- ограничения ----------------------------------------------------
    def _check_constraints(self, errors):
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT indexdef FROM pg_indexes '
                'WHERE tablename = %s AND indexname = %s',
                ['core_appointment', PARTIAL_INDEX],
            )
            row = cursor.fetchone()
            if not row:
                errors.append(
                    f'в БД нет индекса {PARTIAL_INDEX}'
                )
            else:
                definition = row[0]
                has_where = 'WHERE' in definition.upper()
                has_cancelled = 'cancelled' in definition
                if has_where and has_cancelled:
                    self.stdout.write(self.style.SUCCESS(
                        '[OK] Частичный unique-индекс активной записи на слот'
                    ))
                else:
                    errors.append(
                        'индекс есть, но без условия status <> cancelled'
                    )

            constraints = connection.introspection.get_constraints(
                cursor, 'core_review'
            )
        unique_review = any(
            item['unique'] and item['columns'] == ['appointment_id']
            for item in constraints.values()
        )
        if unique_review:
            self.stdout.write(self.style.SUCCESS(
                '[OK] Review.appointment уникален: один отзыв на запись'
            ))
        else:
            errors.append('нет unique-ограничения на Review.appointment')

    # --- админка --------------------------------------------------------
    def _check_admin(self, errors):
        registered = {
            model.__name__ for model in admin.site._registry
        }
        missing = EXPECTED_ADMIN - registered
        if missing:
            errors.append(
                'не зарегистрированы в админке: '
                + ', '.join(sorted(missing))
            )
        else:
            self.stdout.write(self.style.SUCCESS(
                f'[OK] Админка: {len(EXPECTED_ADMIN)}/{len(EXPECTED_ADMIN)} '
                'моделей зарегистрированы'
            ))
