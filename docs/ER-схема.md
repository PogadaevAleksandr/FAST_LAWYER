# ER-схема проекта «Быстрый юрист»

Схема описывает фактическую реализацию: 5 предметных моделей приложения
`core` (`Category`, `Service`, `TimeSlot`, `Appointment`, `Review`) и модель
аккаунта `accounts.User` — всего 13 связей.
M2M-поле `User.categories` создаёт дополнительную таблицу связи
`accounts_user_categories`.

## 1. Диаграмма

```mermaid
erDiagram
    USER {
        bigint id PK
        varchar username UK
        varchar password
        varchar email
        varchar role
        boolean is_lawyer
        boolean is_verified
        float success_score
        bigint category_id FK
        varchar bio
        varchar avatar
        varchar diploma_file
        varchar diploma_hash
        varchar diploma_status
        bigint diploma_reviewer_id FK
    }

    CATEGORY {
        bigint id PK
        varchar name UK
        json keywords
        float base_success_rate
        json required_docs
    }

    SERVICE {
        bigint id PK
        varchar name
        int duration_minutes
        decimal base_price
    }

    TIME_SLOT {
        bigint id PK
        bigint lawyer_id FK
        bigint service_id FK
        datetime start_time
        datetime end_time
        boolean is_booked
    }

    APPOINTMENT {
        bigint id PK
        bigint client_id FK
        bigint lawyer_id FK
        bigint service_id FK
        bigint slot_id FK
        varchar status
        decimal estimated_price
        float predicted_success
        datetime first_response_at
        varchar outcome
        boolean outcome_confirmed_by_client
        varchar outcome_document
        boolean outcome_verified
        bigint outcome_verified_by_id FK
        datetime outcome_verified_at
        text outcome_verification_note
        text cancellation_reason
        json status_history
        datetime created_at
    }

    REVIEW {
        bigint id PK
        bigint appointment_id FK
        bigint client_id FK
        bigint lawyer_id FK
        int rating
        text comment
        datetime created_at
    }

    CATEGORY ||--o{ USER : "основная специализация"
    CATEGORY }o--o{ USER : "дополнительные практики"
    USER ||--o{ USER : "проверяет диплом"
    USER ||--o{ TIME_SLOT : "открывает слоты"
    SERVICE ||--o{ TIME_SLOT : "задаёт длительность и цену"
    USER ||--o{ APPOINTMENT : "клиент"
    USER ||--o{ APPOINTMENT : "юрист"
    SERVICE ||--o{ APPOINTMENT : "услуга"
    TIME_SLOT ||--o{ APPOINTMENT : "время встречи"
    USER ||--o{ APPOINTMENT : "проверяет исход"
    APPOINTMENT ||--o| REVIEW : "отзыв 1:1"
    USER ||--o{ REVIEW : "автор отзыва"
    USER ||--o{ REVIEW : "получатель отзыва"
```

## 2. Связи и кардинальность

| № | Связь | Кардинальность | on_delete | Смысл |
|---|---|---|---|---|
| 1 | `User.category` → `Category` | M:1, необязательная | PROTECT | Основная специализация юриста |
| 2 | `User.categories` ↔ `Category` | M:N | — | Дополнительные практики, юрист виден в нескольких категориях |
| 3 | `User.diploma_reviewer` → `User` | M:1, необязательная | SET_NULL | Кто проверил диплом |
| 4 | `TimeSlot.lawyer` → `User` | M:1 | CASCADE | Слоты принадлежат юристу |
| 5 | `TimeSlot.service` → `Service` | M:1 | PROTECT | Услуга задаёт длительность и цену слота |
| 6 | `Appointment.client` → `User` | M:1 | PROTECT | Кто записался |
| 7 | `Appointment.lawyer` → `User` | M:1 | PROTECT | К кому записались |
| 8 | `Appointment.service` → `Service` | M:1 | PROTECT | Что за услуга |
| 9 | `Appointment.slot` → `TimeSlot` | M:1 | PROTECT | На какое время запись |
| 10 | `Appointment.outcome_verified_by` → `User` | M:1, необязательная | SET_NULL | Кто проверил исход дела |
| 11 | `Review.appointment` → `Appointment` | 1:1 | CASCADE | Один отзыв на одну запись |
| 12 | `Review.client` → `User` | M:1 | CASCADE | Автор отзыва |
| 13 | `Review.lawyer` → `User` | M:1 | CASCADE | Получатель отзыва |

Дополнительные ограничения:

- `TimeSlot`: `UNIQUE (lawyer, start_time, end_time)`.
- `Appointment`: частичный уникальный индекс
  `UNIQUE (slot) WHERE status <> 'cancelled'` —
  на один слот может быть только одна активная запись;
  отменённые записи слот не блокируют.
- `Review`: `UNIQUE (appointment)` — повторный отзыв невозможен.
- `Review.rating`: целое от 1 до 5.
- `Service.duration_minutes > 0`, `Service.base_price > 0`.
- `Appointment.status`: `pending`, `confirmed`, `completed`, `cancelled`.
- `Appointment.outcome`: `win`, `loss` или пусто.

## 3. Как это работает

### Шаг 1. Подготовка справочников

Администратор создаёт `Category` (название, keywords для скоринга,
base_success_rate, required_docs) и `Service` (название, длительность,
base_price). Юрист регистрируется, загружает диплом — создаётся `User`
с `role='lawyer'`, `is_lawyer=True`, `diploma_status='pending'`.
Администратор одобряет диплом: `diploma_status='approved'`,
`is_verified=True`, заполняется `diploma_reviewer`.

### Шаг 2. Юрист открывает слоты

Юрист создаёт `TimeSlot`:

- `lawyer` берётся из токена;
- `service` — выбранная услуга;
- `end_time - start_time` равно `service.duration_minutes`;
- `start_time` в будущем;
- интервалы слотов этого юриста не пересекаются;
- `is_booked=False`.

Создавать слоты может только юрист с одобренным дипломом
(`IsApprovedLawyer`).

### Шаг 3. Клиент описывает проблему

`POST /api/analyze/` принимает текст, скоринг определяет `Category`
и возвращает чек-лист `required_docs`. Клиент отмечает документы —
`POST /api/analyze/documents/` считает взвешенный процент готовности.
Категория и текст проблемы в `Appointment` не сохраняются: это
сценарий подбора, а не поле записи.

### Шаг 4. Подбор юриста и слота

`GET /api/lawyers/?category=<id>` возвращает только юристов
с `diploma_status='approved'`, у которых категория основная или
дополнительная. Сортировка — по `success_score`, затем по числу
проверенных дел. Параметр `?has_slots=1` оставляет только тех, у кого
есть будущие незанятые слоты — так работает блок альтернатив, если
у выбранного юриста слотов нет. `GET /api/time-slots/?lawyer=<id>&upcoming=true`
показывает свободные будущие слоты.

### Шаг 5. Бронирование

`POST /api/appointments/` выполняется в транзакции:

1. Проверяется, что пользователь — клиент, а юрист существует,
   `is_lawyer=True`, `diploma_status='approved'`.
2. `TimeSlot` блокируется через `select_for_update()` и ищется
   только свободный (`is_booked=False`) слот этого юриста.
3. Проверяется, что слот относится к выбранной услуге и не в прошлом.
4. Цена берётся из `service.base_price`; если 0 — из фолбэка
   `default_price_for_service`.
5. `predicted_success = category.base_success_rate × lawyer.success_score`.
6. `slot.is_booked = True`.
7. Создаётся `Appointment` со статусом `pending`, заполняются
   `estimated_price`, `predicted_success`, `status_history`.

Так два клиента не могут занять один слот: второй запрос увидит
`is_booked=True` или не получит блокировку.

### Шаг 6. Подтверждение юристом

`POST /api/appointments/{id}/confirm/`:

- доступно только назначенному юристу;
- только для `pending`;
- статус → `confirmed`;
- `first_response_at = now()` — метрика SLA;
- добавляется запись в `status_history`.

### Шаг 7. Завершение встречи

`POST /api/appointments/{id}/complete/`:

- только юрист записи;
- только `confirmed`;
- только после `slot.start_time`;
- для судебной услуги обязательны `outcome` (`win`/`loss`) и
  `outcome_document`;
- статус → `completed`, новый исход получает `outcome_verified=False`;
- пересчитывается `lawyer.success_score`.

### Шаг 8. Проверка исхода администратором

`GET /api/appointments/outcome-review/?verification=pending` — очередь.
`POST /api/appointments/{id}/verify-outcome/` с телом
`{"decision": "approve|reject", "note": "...", "outcome": "win|loss"}`:

- подтвердить исход без `outcome_document` нельзя;
- при `approve` → `outcome_verified=True`, фиксируются
  `outcome_verified_by`, `outcome_verified_at`, комментарий;
- при `reject` → `outcome_verified=False`, исход остаётся в истории,
  но не идёт в статистику;
- пересчитывается рейтинг юриста.

### Шаг 9. Отзыв клиента

`POST /api/appointments/{id}/review/`:

- только клиент этой записи;
- только после `completed`;
- создаётся одна `Review` (1:1) с оценкой 1–5;
- `outcome_confirmed_by_client=True`;
- рейтинг юриста пересчитывается.

### Отмена

`POST /api/appointments/{id}/cancel/` доступна клиенту, юристу и
администратору, только для `pending`/`confirmed` и только до
`slot.start_time`. Статус → `cancelled`, сохраняется
`cancellation_reason`, слот освобождается (`is_booked=False`),
добавляется запись в `status_history`.

## 4. Формула рейтинга

```text
outcome_score = (wins + 0.5 * 5) / (n + 5)          # n — проверенные исходы
client_score  = ((avg_rating - 1) / 4 * k + 0.5 * 3) / (k + 3)
success_score = 0.6 * outcome_score + 0.4 * client_score
```

В статистику и рейтинг попадают только исходы с
`outcome_verified=True`. Если данных нет, соответствующая часть
равна 0.5. В каталоге процент рейтинга показывается после трёх
проверенных дел.

## 5. Пример одной записи

| Таблица | Пример данных |
|---|---|
| `accounts_user` | id=2, username=`client`, role=`client` |
| `accounts_user` | id=3, username=`lawyer`, role=`lawyer`, diploma_status=`approved` |
| `core_category` | id=1, «Семейное право», base_success_rate=0.74 |
| `core_service` | id=1, «Консультация», 30 мин, base_price=1500.00 |
| `core_timeslot` | id=10, lawyer_id=3, service_id=1, 10:00–10:30, is_booked=True |
| `core_appointment` | id=25, client_id=2, lawyer_id=3, service_id=1, slot_id=10, status=`confirmed`, estimated_price=1500.00 |
| `core_review` | id=7, appointment_id=25, rating=5 |

## 6. Что важно на защите

- `Appointment.slot` — обычный FK (не OneToOne), потому что у слота
  может быть история: отменённые записи остаются в таблице. Двойную
  активную бронь запрещает частичный уникальный индекс
  `UNIQUE (slot) WHERE status <> 'cancelled'`
  (`unique_active_appointment_per_slot`, миграция `0009`), а транзакция
  с `select_for_update()` и флаг `is_booked` дополнительно защищают
  сценарий от гонок.
- `PriceRule` удалена: цена хранится в `Service.base_price`.
- `Review` — вспомогательная модель, но входит в пять моделей ядра.
- Исход дела не влияет на рейтинг, пока администратор не проверил
  документ.
- `PROTECT` не даёт удалить клиента, юриста, услугу или слот, если на
  них есть записи; `CASCADE` удаляет слоты вместе с юристом и отзывы
  вместе с записью.
