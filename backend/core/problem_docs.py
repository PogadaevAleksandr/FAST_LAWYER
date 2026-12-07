# -*- coding: utf-8 -*-
"""Типовые проблемы по категориям и документы под каждую проблему.

После определения категории права модуль определяет тип проблемы
(например, «Залив квартиры» внутри «Жилищного права») и возвращает
два списка документов:

1. базовый (общий) пакет;
2. специфичные документы под конкретную проблему.

У документа есть:
  * status — required / optional / not_required;
  * stage  — pre_trial / trial / post_trial;
  * weight — важность 1..10.

Документы со статусом not_required не входят в знаменатель скоринга.
Документы судебного этапа не показываются на досудебном этапе.
"""

import re

CONFUSABLES = str.maketrans({
    'c': 'с', 'o': 'о', 'e': 'е', 'a': 'а', 'p': 'р',
    'x': 'х', 'y': 'у', 'k': 'к', 'm': 'м', 't': 'т',
    'h': 'н', 'b': 'в',
})


def _norm(value):
    text = (value or '').lower().replace('ё', 'е')
    text = str(text).translate(CONFUSABLES)
    return re.sub(r'\s+', ' ', text).strip()


def _hit(word, text):
    """Слово со '*' — основа; звёздочка может стоять в любом слове фразы."""
    word = _norm(word)
    text = _norm(text)
    base = re.escape(word).replace(r'\*', r'\w*')
    pattern = r'\b' + base + r'\b'
    return re.search(pattern, text) is not None


def _any_hit(words, text):
    return any(_hit(word, text) for word in words)


# ============================================================
# ДОКУМЕНТЫ
# ============================================================

def _doc(name, weight=5, status='required', stage='pre_trial', hint=None,
         is_common=False):
    item = {
        'name': name,
        'weight': weight,
        'status': status,
        'required': status == 'required',
        'stage': stage,
        'is_common': is_common,
    }
    if hint:
        item['hint'] = hint
    return item


# Общий базовый пакет отключён: в проекте показываем только документы,
# привязанные к конкретной проблеме. Список оставлен пустым, чтобы
# скоринг и API не добавляли лишние документы.
BASE_DOCUMENTS = []

# Паспорт не выносим в отдельный базовый блок, а включаем в документы
# каждой проблемы — он нужен для идентификации заявителя.
PASSPORT_DOCUMENT = _doc(
    'Паспорт', weight=1, status='required', stage='pre_trial',
    hint='Основной документ, удостоверяющий личность.', is_common=True,
)


def add_passport(docs):
    """Добавляет паспорт в список документов проблемы, если его там нет."""
    for item in docs:
        if 'паспорт' in _norm(item.get('name', '')):
            return list(docs)
    return [dict(PASSPORT_DOCUMENT), *docs]

# Документы, которые по закону не нужны в конкретной категории.
STATUS_OVERRIDES = {
    'трудовое право': {
        'Документ об уплате госпошлины': 'not_required',
    },
    # Потребитель по иску о защите прав освобождён от госпошлины
    # при цене иска до 1 млн рублей.
    'защита прав потребителей': {
        'Документ об уплате госпошлины': 'not_required',
    },
}


# ============================================================
# ТИПОВЫЕ ПРОБЛЕМЫ ПО КАТЕГОРИЯМ
# ============================================================

PROBLEM_TYPES = {
    'защита прав потребителей': [
        {
            'key': 'defective',
            'title': 'Товар ненадлежащего качества (брак)',
            'words': ['брак*', 'сломал*', 'гаранти*', 'дефект*', 'товар*',
                      'не работает товар', 'вернуть товар'],
            'docs': [
                _doc('Чек', weight=3),
                _doc('Гарантийный талон', weight=3),
                _doc('Заключение сервисного центра', weight=3,
                     status='optional'),
                _doc('Претензия продавцу', weight=3, status='optional'),
            ],
        },
        {
            'key': 'marketplace_defect',
            'title': 'Бракованный товар с маркетплейса',
            # Маркеры площадки усиливают тип только при наличии дефекта,
            # чтобы «проблема с доставкой» не стала спором о браке.
            'markers': [
                'маркетплейс*', 'озон*', 'wildberries*', 'вайлдберриз*',
                'яндекс маркет*', 'яндексмаркет*', 'авито*', 'пункт выдачи*',
            ],
            'words': ['брак*', 'дефект*', 'сломал*', 'не работает',
                      'некачес*', 'товар*'],
            'docs': [
                _doc('Чек/выписка банка/скрин заказа', weight=5,
                     hint='Подтверждение покупки.'),
                _doc('Фото/видео брака, акт осмотра', weight=5,
                     hint='Акт осмотра — при наличии.'),
                _doc('Переписка с продавцом/маркетплейсом', weight=3,
                     hint='Доказательство обращения.'),
                _doc('Претензия (текст + подтверждение направления)',
                     weight=5, hint='Досудебное урегулирование.'),
                _doc('Заключение экспертизы', weight=3, status='optional',
                     stage='trial',
                     hint='Если проводилась; подтверждает производственный дефект.'),
                _doc('Расчёт требований (сумма возврата/неустойки)', weight=3,
                     stage='trial', hint='Для иска.'),
            ],
        },
        {
            'key': 'return_goods',
            'title': 'Возврат товара надлежащего качества (14 дней)',
            'words': ['14 дн*', 'четырнадцать дн*', 'вернуть товар*',
                      'возврат товара', 'обменять товар*', 'надлежащего качества'],
            'docs': [
                _doc('Чек', weight=3),
                _doc('Подтверждение товарного вида (фото, ярлыки)', weight=3),
                _doc('Претензия', weight=3, status='optional'),
            ],
        },
        {
            'key': 'refund_service',
            'title': 'Отказ вернуть деньги за услугу',
            'words': ['вернуть деньг*', 'отказ* вернуть', 'возврат денег за услуг*',
                      'отказались вернуть', 'расторгнуть договор'],
            'docs': [
                _doc('Договор на услугу', weight=3),
                _doc('Чек/выписка об оплате', weight=3),
                _doc('Претензия с доказательством вручения', weight=3),
            ],
        },
        {
            'key': 'online_order',
            'title': 'Проблемы с онлайн-заказом',
            'words': ['онлайн-заказ*', 'интернет-заказ*', 'маркетплейс*',
                      'скриншот заказ*', 'посылк*', 'доставк*', 'пункт выдачи'],
            'docs': [
                _doc('Скриншот заказа', weight=3),
                _doc('Выписка банка об оплате', weight=3),
                _doc('Переписка с поддержкой', weight=3, status='optional'),
            ],
        },
        {
            'key': 'imposed_services',
            'title': 'Навязанные услуги',
            'words': ['навязанн*', 'допуслуг*', 'дополнительн* услуг*',
                      'навязали'],
            'docs': [
                _doc('Договор', weight=3),
                _doc('Выписка по допуслуге', weight=3),
                _doc('Претензия', weight=3, status='optional'),
            ],
        },
        {
            'key': 'tourism_quality',
            'title': 'Некачественная туристическая услуга',
            'words': ['турист*', 'туризм*', 'тур*', 'путевк*', 'туроператор*',
                      'отел*', 'гостиниц*', 'поездк*', 'отдых*', 'круиз*'],
            'docs': [
                _doc('Договор на туристическую услугу', weight=3),
                _doc('Чек/выписка об оплате', weight=3),
                _doc('Фото/видео и акты', weight=3),
                _doc('Переписка с туроператором', weight=3, status='optional'),
                _doc('Претензия', weight=3, status='optional'),
            ],
        },
        {
            'key': 'repair_quality',
            'title': 'Некачественный ремонт',
            'words': ['ремонт*', 'подрядчик*', 'исполнител*', 'некачес*',
                      'отделочн*', 'строительн*', 'смет*'],
            'docs': [
                _doc('Договор', weight=3),
                _doc('Фото/видео дефекта', weight=3),
                _doc('Акты и переписка с исполнителем', weight=3,
                     status='optional'),
            ],
        },
    ],
    'трудовое право': [
        {
            'key': 'dismissal',
            'title': 'Незаконное увольнение',
            'words': ['уволил*', 'увольнен*', 'сокращен*', 'восстанов* на работ*'],
            'docs': [
                _doc('Трудовой договор', weight=5),
                _doc('Приказ об увольнении', weight=5),
                _doc('Трудовая книжка/СТД-Р', weight=3),
                _doc('Акты и объяснительные', weight=3, status='optional'),
            ],
        },
        {
            'key': 'salary',
            'title': 'Невыплата зарплаты',
            'words': ['зарплат*', 'не платят', 'задержк*', 'долг по зарплат*',
                      'не выплачива*'],
            'docs': [
                _doc('Трудовой договор', weight=5),
                _doc('Расчётные листки/выписка по карте', weight=5),
                _doc('Переписка с руководством', weight=3, status='optional'),
            ],
        },
        {
            'key': 'forced',
            'title': 'Принуждение к увольнению «по собственному»',
            'words': ['принужд*', 'заставля* увол*', 'по собственному',
                      'давление*'],
            'docs': [
                _doc('Трудовой договор', weight=5),
                _doc('Записи разговоров/переписка с давлением', weight=5),
                _doc('Свидетельские показания', weight=3, status='optional'),
            ],
        },
        {
            'key': 'informal',
            'title': 'Работа без оформления',
            'words': ['без оформлен*', 'неофициальн*', 'без трудового договора',
                      'работал* без договора'],
            'docs': [
                _doc('Доказательства трудовых отношений: пропуск, переписка, '
                     'переводы', weight=5),
                _doc('Выписка банка о поступлениях', weight=3),
            ],
        },
        {
            'key': 'overtime',
            'title': 'Переработки, отказ в отпуске',
            'words': ['переработк*', 'сверхурочн*', 'отказ* в отпуск*',
                      'не пускают в отпуск'],
            'docs': [
                _doc('Табель учёта рабочего времени', weight=5),
                _doc('График отпусков', weight=3, status='optional'),
                _doc('Переписка', weight=3, status='optional'),
            ],
        },
        {
            'key': 'settlement',
            'title': 'Расчёт при увольнении',
            'words': ['расчёт при увольнении', 'расчет при увольнении',
                      'не рассчитали', 'не выплатили расчёт'],
            'docs': [
                _doc('Приказ об увольнении', weight=5),
                _doc('Расчётный листок', weight=5),
                _doc('Выписка по карте', weight=3),
            ],
        },
    ],
    'семейное право': [
        {
            'key': 'divorce',
            'title': 'Расторжение брака',
            'words': ['развод*', 'развест*', 'расторгнуть брак', 'расторжен* брак*'],
            'docs': [
                _doc('Свидетельство о браке', weight=5),
                _doc('Свидетельства о рождении детей', weight=3,
                     hint='При наличии детей.'),
            ],
        },
        {
            'key': 'property',
            'title': 'Раздел имущества',
            'words': ['раздел* имуществ*', 'поделить имуществ*', 'совместно нажит*',
                      'дележ*', 'раздел* квартир*', 'поделить квартир*',
                      'спор* о квартир*', 'квартир*'],
            'docs': [
                _doc('Свидетельство о браке или о расторжении брака', weight=5,
                     hint='Подтверждает брачные отношения или их прекращение.'),
                _doc('Свидетельства о рождении детей', weight=3,
                     status='optional', hint='Если есть дети.'),
                _doc('Выписка ЕГРН на квартиру', weight=5,
                     hint='Подтверждает право собственности и характеристики объекта.'),
                _doc('Правоустанавливающий документ на квартиру', weight=5,
                     hint='ДКП, договор дарения, наследство, приватизация.'),
                _doc('Документы на другое имущество: ПТС, договоры', weight=3,
                     status='optional'),
                _doc('Кредитный договор по ипотеке', weight=3,
                     status='optional'),
            ],
        },
        {
            'key': 'alimony',
            'title': 'Алименты',
            'words': ['алимент*', 'содержани* ребенк*', 'содержани* детей',
                      'не платит алимент*'],
            'docs': [
                _doc('Свидетельство о рождении ребёнка', weight=5),
                _doc('Справка о доходах ответчика', weight=3),
                _doc('Подтверждение расходов на ребёнка', weight=3,
                     status='optional'),
            ],
        },
        {
            'key': 'residence',
            'title': 'Место жительства ребёнка',
            'words': ['место жительства ребенк*', 'местожительство',
                      'с кем будет жить ребенок', 'порядок общения'],
            'docs': [
                _doc('Свидетельство о рождении', weight=5),
                _doc('Характеристика жилищных условий', weight=3,
                     status='optional'),
                _doc('Свидетели', weight=3, status='optional'),
            ],
        },
        {
            'key': 'paternity',
            'title': 'Установление отцовства',
            'words': ['установлен* отцовств*', 'отцовств*', 'ДНК'],
            'docs': [
                _doc('Свидетельство о рождении', weight=5),
                _doc('ДНК-экспертиза', weight=5, stage='trial',
                     hint='Для суда.'),
            ],
        },
        {
            'key': 'marriage_contract',
            'title': 'Брачный договор',
            'words': ['брачн* договор*', 'брачный контракт'],
            'docs': [
                _doc('Паспорта сторон', weight=1),
                _doc('Документы на имущество', weight=3),
            ],
        },
    ],
    'жилищное право': [
        {
            'key': 'uk',
            'title': 'Споры с УК (услуги, тарифы)',
            'words': ['управляющ* компани*', 'ук', 'тсж', 'тариф*',
                      'начислен*', 'жкх'],
            'docs': [
                _doc('Заявления в УК с отметкой о принятии', weight=5),
                _doc('Фото проблемы', weight=3),
                _doc('Квитанции ЖКУ', weight=2, status='optional'),
            ],
        },
        {
            'key': 'flood',
            'title': 'Залив квартиры',
            'words': ['затопил*', 'залил*', 'заливает', 'протечк*', 'потоп'],
            'docs': [
                _doc('Акт о заливе', weight=5),
                _doc('Оценка ущерба', weight=3),
                _doc('Фото', weight=3),
                _doc('Документы на квартиру', weight=3),
            ],
        },
        {
            'key': 'developer',
            'title': 'Застройщик срывает сроки',
            'words': ['застройщик*', 'срыв* срок*', 'сдач* дом*', 'дду'],
            'docs': [
                _doc('ДДУ', weight=5),
                _doc('Претензия с доказательством вручения', weight=3),
                _doc('Переписка', weight=3, status='optional'),
            ],
        },
        {
            'key': 'defects',
            'title': 'Дефекты в новостройке',
            'words': ['дефект* новостройк*', 'недостатк* квартир*',
                      'приёмк* квартир*', 'осмотр квартиры'],
            'docs': [
                _doc('ДДУ', weight=5),
                _doc('Акт осмотра с дефектами', weight=5),
                _doc('Фото/видео', weight=3),
                _doc('Строительная экспертиза', weight=3, status='optional'),
            ],
        },
        {
            'key': 'replan',
            'title': 'Перепланировка',
            'words': ['перепланировк*', 'переустройств*', 'перестроить'],
            'docs': [
                _doc('Выписка ЕГРН', weight=5),
                _doc('Техпаспорт', weight=3),
                _doc('Проект перепланировки', weight=5, stage='trial',
                     hint='Для суда.'),
            ],
        },
        {
            'key': 'overpay',
            'title': 'Возврат переплаты за ЖКУ',
            'words': ['переплат*', 'перерасчёт*', 'перерасчет*', 'вернуть за жку'],
            'docs': [
                _doc('Квитанции за спорный период', weight=5),
                _doc('Акт сверки с УК', weight=3),
                _doc('Заявления о перерасчёте', weight=3, status='optional'),
            ],
        },
    ],
    'дорожное движение': [
        {
            'key': 'osago',
            'title': 'Выплаты по ОСАГО занижены',
            'words': ['осаго', 'каско', 'страхов*', 'выплат*', 'занижен*',
                      'недоплат*'],
            'docs': [
                _doc('Извещение о ДТП', weight=5),
                _doc('Отчёт независимой экспертизы', weight=5),
                _doc('Расчёт/отказ страховой', weight=3),
            ],
        },
        {
            'key': 'dtp',
            'title': 'Спор о виновнике ДТП',
            'words': ['виновник*', 'дтп', 'столкновен*', 'авари*', 'сбил*',
                      'наезд*', 'пешеход*'],
            'docs': [
                _doc('Извещение о ДТП', weight=5),
                _doc('Постановление ГИБДД', weight=3),
                _doc('Фото с места', weight=3, status='optional'),
            ],
        },
        {
            'key': 'car_defects',
            'title': 'Авто с дефектами/залогом',
            'words': ['залог*', 'реестр залог*', 'дефект* авто',
                      'птс', 'авто с дефект*'],
            'docs': [
                _doc('Договор купли-продажи', weight=5),
                _doc('Отчёт по реестру залогов', weight=5),
                _doc('ПТС', weight=3),
            ],
        },
        {
            'key': 'fine',
            'title': 'Оспаривание штрафа',
            'words': ['штраф*', 'цафap*', 'цафан*', 'камера', 'обжаловать штраф'],
            'docs': [
                _doc('Постановление о штрафе', weight=5),
                _doc('Фото нарушения из ЦАФАП', weight=3),
                _doc('Запись видеорегистратора', weight=3, status='optional'),
            ],
        },
        {
            'key': 'rights',
            'title': 'Лишение прав',
            'words': ['лишили прав', 'лишение прав', 'забрали права',
                      'водительск* удостоверен*', 'пьяный за рул*'],
            'docs': [
                _doc('Постановление суда', weight=5),
                _doc('Протокол инспектора', weight=3),
                _doc('Доказательства', weight=3, status='optional'),
            ],
        },
        {
            'key': 'car_deal',
            'title': 'Расторжение сделки по авто',
            'words': ['расторгнуть сделк*', 'расторжение сделк*', 'дкп',
                      'акт приёма-передачи авто', 'вернуть машину продавцу'],
            'docs': [
                _doc('ДКП', weight=5),
                _doc('Акт приёма-передачи', weight=3),
                _doc('Диагностика', weight=3, status='optional'),
            ],
        },
    ],
    'наследственное право': [
        {
            'key': 'term',
            'title': 'Восстановление срока принятия наследства',
            'words': ['восстанов* срок', 'пропустил* срок', 'пропущен* срок',
                      'фактически принял*', 'шесть месяц*'],
            'docs': [
                _doc('Свидетельство о смерти', weight=5),
                _doc('Документы о родстве', weight=5),
                _doc('Справка о последнем месте жительства', weight=3),
                _doc('Доказательства уважительности пропуска срока', weight=5),
            ],
        },
        {
            'key': 'will',
            'title': 'Оспаривание завещания',
            'words': ['оспорить завещани*', 'недействительн* завещани*',
                      'поддел* завещани*'],
            'docs': [
                _doc('Завещание с отметкой нотариуса', weight=5),
                _doc('Свидетельство о смерти', weight=5),
                _doc('Документы о родстве', weight=5),
                _doc('Мед. документы о состоянии наследодателя', weight=3,
                     status='optional'),
            ],
        },
        {
            'key': 'factual',
            'title': 'Фактическое принятие наследства',
            'words': ['фактическ* принят*', 'пользуюсь имуществом',
                      'принял* наследство фактически'],
            'docs': [
                _doc('Свидетельство о смерти', weight=5),
                _doc('Доказательства пользования имуществом: квитанции ЖКУ, '
                     'ремонт', weight=5),
                _doc('Документы о родстве', weight=5),
            ],
        },
        {
            'key': 'division',
            'title': 'Раздел наследственного имущества',
            'words': ['раздел* наследств*', 'поделить наследств*',
                      'доля в наследств*', 'спор* наследник*'],
            'docs': [
                _doc('Свидетельство о праве на наследство', weight=5),
                _doc('Документы на имущество', weight=5),
                _doc('Документы о родстве', weight=5),
            ],
        },
        {
            'key': 'debts',
            'title': 'Взыскание денег с наследников',
            'words': ['взыска* с наследник*', 'долг наследодател*',
                      'расписк* наследодател*'],
            'docs': [
                _doc('Свидетельство о смерти', weight=5),
                _doc('Долговые документы: расписка, договор', weight=5),
                _doc('Справка о счетах наследодателя', weight=3,
                     status='optional'),
            ],
        },
    ],
}

CATEGORY_FRAGMENTS = {
    'защита прав потребителей': ('потребител',),
    'трудовое право': ('трудов',),
    'семейное право': ('семейн',),
    'жилищное право': ('жилищн',),
    'дорожное движение': ('дорожн', 'движен'),
    'наследственное право': ('наследственн', 'наследств'),
}

CATEGORY_NOTES = {
    'защита прав потребителей': (
        'Досудебный порядок по закону не обязателен, но без претензии суд '
        'может уменьшить штраф (50% от присуждённого по п. 6 ст. 13 ЗоЗПП). '
        'Госпошлина при защите прав потребителей не платится.'
    ),
    'трудовое право': (
        'Критичны сроки: на восстановление на работе — 1 месяц (ст. 392 ТК РФ), '
        'на зарплатные споры — 1 год. Госпошлина не платится.'
    ),
    'семейное право': (
        'Госпошлина платится; при разделе имущества — по цене иска. '
        'Пошлина и расчёты появляются только на судебном этапе.'
    ),
    'жилищное право': (
        'Почти везде обязателен досудебный документ — заявление или претензия '
        'в УК с отметкой о принятии. Без него суд может оставить иск без '
        'рассмотрения.'
    ),
    'дорожное движение': (
        'Для ОСАГО обязательна претензия страховщику (ст. 16.1 Закона об ОСАГО). '
        'На жалобу по штрафу — 10 дней.'
    ),
    'наследственное право': (
        'Стандартный срок принятия наследства — 6 месяцев со смерти. '
        'Роль досудебного документа играет заявление нотариусу.'
    ),
}


def _category_key(category_name):
    name = _norm(category_name)
    if name in PROBLEM_TYPES:
        return name
    for key, fragments in CATEGORY_FRAGMENTS.items():
        if any(fragment in name for fragment in fragments):
            return key
    return None


def detect_problem_type(text, category_name):
    """Возвращает тип проблемы категории или None."""
    key = _category_key(category_name)
    if not key:
        return None

    best, best_score = None, 0
    for problem in PROBLEM_TYPES[key]:
        score = sum(1 for word in problem['words'] if _hit(word, text))
        # Маркеры площадки (маркетплейс, Озон, Wildberries) дают приоритет,
        # но только если в тексте есть признаки самой проблемы.
        markers = problem.get('markers') or []
        if score and any(_hit(marker, text) for marker in markers):
            score += 10
        if score > best_score:
            best, best_score = problem, score
    return best


def _as_checklist(items):
    """Приводит документы к формату чек-листа с учётом статуса и этапа."""
    result = []
    for item in items:
        status = item.get('status')
        if status not in ('required', 'optional', 'not_required'):
            status = 'required' if item.get('required', True) else 'optional'
        result.append({
            'name': item['name'],
            'weight': item.get('weight', 5),
            'required': status == 'required',
            'status': status,
            'stage': item.get('stage') or 'pre_trial',
            'is_common': bool(item.get('is_common')),
            'hint': item.get('hint', ''),
        })
    return result


def _general_documents(category):
    docs = category.get('required_docs') if category else []
    result = []
    for item in docs or []:
        if isinstance(item, dict):
            name = (item.get('name') or item.get('word') or '').strip()
            weight = item.get('weight', 5)
            status = item.get('status')
            if status not in ('required', 'optional', 'not_required'):
                status = 'required' if item.get('required', True) else 'optional'
            stage = item.get('stage') or 'pre_trial'
            hint = item.get('hint', '')
        else:
            name = str(item).strip()
            weight = 5
            status = 'required'
            stage = 'pre_trial'
            hint = ''
        if name:
            result.append({
                'name': name,
                'weight': weight,
                'required': status == 'required',
                'status': status,
                'stage': stage,
                'is_common': False,
                'hint': hint,
            })
    return result


def _apply_overrides(items, category_name):
    """Помечает документы, которые не нужны в конкретной категории."""
    key = _category_key(category_name) or ''
    overrides = STATUS_OVERRIDES.get(key, {})
    result = []
    for item in items:
        doc = dict(item)
        status = overrides.get(doc['name'])
        if status:
            doc['status'] = status
            doc['required'] = status == 'required'
        result.append(doc)
    return result


def _dedupe(items, seen):
    result = []
    for item in items:
        key = _norm(item['name'])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def enrich_analysis(result, text):
    """Добавляет тип проблемы, этап и два списка документов в результат."""
    if not result:
        return result

    category = result.get('category')
    if not category or not category.get('id'):
        if result.get('need_amount'):
            return result
        result['documents'] = {
            'base': BASE_DOCUMENTS,
            'specific': [],
            'note': ('Категорию и тип проблемы определить не удалось. '
                     'Список примерный и требует уточнения у юриста.'),
        }
        result['problem_type'] = None
        result['category_note'] = ''
        result['category'] = {
            'id': None,
            'name': 'Не определена',
            'required_docs': _as_checklist(BASE_DOCUMENTS),
        }
        result.setdefault(
            'message',
            'Не удалось определить категорию. Опишите ситуацию подробнее '
            'или выберите специалиста вручную.',
        )
        return result

    category_name = category.get('name', '')
    problem = detect_problem_type(text, category_name)
    general = _general_documents(category)

    if problem:
        specific = add_passport(_apply_overrides(problem['docs'], category_name))
        note = None
    else:
        specific = general
        note = ('Тип проблемы определить не удалось, поэтому список документов '
                'примерный и требует уточнения у юриста.')

    base = _apply_overrides(BASE_DOCUMENTS, category_name)
    base_names = {_norm(item['name']) for item in base}
    specific = _dedupe(specific, base_names)

    result['documents'] = {'base': base, 'specific': specific, 'note': note}
    result['problem_type'] = (
        {'key': problem['key'], 'title': problem['title']} if problem else None
    )
    result['category_note'] = CATEGORY_NOTES.get(
        _category_key(category_name) or '', ''
    )

    result['category']['required_docs'] = _as_checklist(base + specific)
    return result
