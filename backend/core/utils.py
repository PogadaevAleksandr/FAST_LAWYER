import re

from .problem_docs import enrich_analysis

# ============================================================
# CORE UTILS — СКОРИНГ ПРОБЛЕМ ПО ВСЕМ КАТЕГОРИЯМ БАЗЫ
# Архитектура:
#   1. Спец-обработчики (ущерб, банковская кража, мошенничество,
#      здоровье, семья, ДТП, перепланировка, банкротство)
#   2. Простые перехваты (SIMPLE_OVERRIDES) — таблица слов → категория
#   3. Уровень кражи: развилка по сумме (ст. 7.27 КоАП vs ст. 158 УК)
#   4. Взвешенный скоринг по реестру RULES (вес: strong=5, medium=1,
#      keywords из базы=3) — покрывает все 29 категорий.
#      Категория выбирается только при сумме баллов >= SCORING_THRESHOLD (5).
# Конвенция: слово со '*' — основа («алимент*» = алименты, алиментных),
# без '*' — точное слово («муж» не матчит «мужчина»).
# ============================================================


# ---------- БАЗОВЫЕ ХЕЛПЕРЫ ----------

# Латиница, визуально совпадающая с кириллицей. В базе встречаются имена
# вроде «Cемейное право» с латинской C — без замены правило не находится.
CONFUSABLES = str.maketrans({
    'c': 'с', 'o': 'о', 'e': 'е', 'a': 'а', 'p': 'р',
    'x': 'х', 'y': 'у', 'k': 'к', 'm': 'м', 't': 'т',
    'h': 'н', 'b': 'в',
})


def normalize_text(value):
    """Нижний регистр, ё→е, латиница-двойники→кириллица, лишние пробелы."""
    text = (value or '').lower().replace('ё', 'е')
    text = text.translate(CONFUSABLES)
    return re.sub(r'\s+', ' ', text).strip()


def hit(word, text):
    """'алимент*' — основа слова, 'муж' — точное слово."""
    word = normalize_text(word)
    text = normalize_text(text)
    base = re.escape(word.rstrip('*'))
    pattern = r'\b' + base + (r'\w*' if word.endswith('*') else r'\b')
    return re.search(pattern, text) is not None


def any_hit(words, text):
    return any(hit(w, text) for w in words)


from datetime import timedelta
from decimal import Decimal

# Базовые цены по названию услуги. Нужны, если у услуги не задана
# собственная стоимость (Service.base_price равна нулю).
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


def default_price_for_service(service):
    """Цена-фолбэк, если у услуги не заполнена базовая стоимость."""
    name = (getattr(service, 'name', '') or '').lower()
    for fragment, price in DEFAULT_PRICES:
        if fragment in name:
            return price
    return DEFAULT_SERVICE_PRICE


def add_working_days(start_date, days):
    """Дата через N рабочих дней (суббота и воскресенье пропускаются)."""
    current = start_date
    added = 0
    days = max(0, int(days or 0))
    while added < days:
        current += timedelta(days=1)
        if current.weekday() < 5:
            added += 1
    return current


# Нормативpages: 5 страниц документа = 1 час работы.
PAGES_PER_HOUR = Decimal('5')


def calculate_hours_from_pages(documents):
    """H_calc = сумма страниц / 5 (норматив 5 стр./час)."""
    pages = Decimal('0')
    for item in documents or []:
        if not isinstance(item, dict):
            continue
        try:
            pages += Decimal(str(item.get('pages') or 0))
        except Exception:
            continue
    return (pages / PAGES_PER_HOUR) if pages > 0 else Decimal('0')


def calculate_final_price(service, pages=0, worked_hours=None):
    """Единая формула: final = max(base_price, H_final * hourly_rate),
    где H_final = max(H_calc, min_hours), H_calc = страницы / 5
    (для суда H_calc = отработанные часы).
    Если ставка не задана, действует фиксированная base_price.
    """
    base = Decimal(service.base_price or default_price_for_service(service))
    min_hours = Decimal(str(getattr(service, 'min_hours', 0) or 0))
    rate = Decimal(str(getattr(service, 'hourly_rate', 0) or 0))
    try:
        pages_value = Decimal(str(pages or 0))
    except Exception:
        pages_value = Decimal('0')
    if worked_hours is not None and pages_value <= 0:
        try:
            calc = Decimal(str(worked_hours))
        except Exception:
            calc = Decimal('0')
    else:
        calc = pages_value / PAGES_PER_HOUR
    final_hours = max(calc, min_hours)
    if rate > 0:
        price = max(base, final_hours * rate)
    else:
        price = base
    return price.quantize(Decimal('0.01'))


def calculate_court_price(service, worked_hours):
    """Итог по представительству по единой формуле от Service."""
    return calculate_final_price(service, worked_hours=worked_hours)


def normalize_keywords(kw):
    """Принимает и список, и строку 'развод, алименты' — отдаёт чистый список."""
    if isinstance(kw, str):
        return [normalize_text(k) for k in kw.split(',') if k.strip()]
    return [normalize_text(k) for k in (kw or []) if str(k).strip()]


def keyword_entries(kw):
    """Слова скоринга с весами.

    Поддерживает старый формат (строка/список строк) и новый из админки:
    [{'word': 'развод', 'weight': 5}, ...]. Вес по умолчанию — 3.
    """
    if isinstance(kw, str):
        items = [part for part in kw.split(',') if part.strip()]
    else:
        items = kw or []

    result = []
    for item in items:
        if isinstance(item, dict):
            word = item.get('word') or item.get('name') or ''
            try:
                weight = int(item.get('weight', SCORE_KEYWORD))
            except (TypeError, ValueError):
                weight = SCORE_KEYWORD
        else:
            word = str(item)
            weight = SCORE_KEYWORD
        word = normalize_text(word)
        if word:
            result.append((word, max(1, min(10, weight))))
    return result


def document_entries(docs):
    """Чек-лист документов с весами, статусом и этапом.

    Поддерживает старый формат (список строк) и новый из админки:
    [{'name': 'Паспорт', 'weight': 5, 'status': 'required',
      'stage': 'pre_trial'}, ...].
    """
    if isinstance(docs, str):
        items = [part for part in docs.split(',') if part.strip()]
    else:
        items = docs or []

    result = []
    for item in items:
        if isinstance(item, dict):
            name = (item.get('name') or item.get('word') or '').strip()
            try:
                weight = int(item.get('weight', SCORE_KEYWORD))
            except (TypeError, ValueError):
                weight = SCORE_KEYWORD
            status = item.get('status')
            if status not in ('required', 'optional', 'not_required'):
                status = 'required' if item.get('required', True) else 'optional'
            stage = item.get('stage') or 'pre_trial'
            hint = item.get('hint', '')
        else:
            name = str(item).strip()
            weight = SCORE_KEYWORD
            status = 'required'
            stage = 'pre_trial'
            hint = ''
        if name:
            result.append({
                'name': name,
                'weight': max(1, min(10, weight)),
                'required': status == 'required',
                'status': status,
                'stage': stage,
                'hint': hint,
            })
    return result


def score_documents(docs, provided):
    """Оценивает готовность документов по весам.

    Документы со статусом ``not_required`` не входят в знаменатель и не
    считаются недостающими: они просто не нужны в этой ситуации.
    Обязательные (``required``) документы блокируют готовность, а
    желательные (``optional``) только влияют на процент.
    """
    entries = document_entries(docs)
    provided_norm = {normalize_text(name) for name in (provided or []) if name}
    total_weight = sum(
        item['weight'] for item in entries if item['status'] != 'not_required'
    )
    got_weight = 0
    details, missing, missing_required = [], [], []

    for item in entries:
        is_provided = normalize_text(item['name']) in provided_norm
        if item['status'] == 'not_required':
            details.append({**item, 'provided': is_provided})
            continue
        if is_provided:
            got_weight += item['weight']
        else:
            missing.append(item['name'])
            if item['status'] == 'required':
                missing_required.append(item['name'])
        details.append({**item, 'provided': is_provided})

    score = round(got_weight / total_weight * 100) if total_weight else 0
    return {
        'score': score,
        'total_weight': total_weight,
        'matched_weight': got_weight,
        'documents': details,
        'missing': missing,
        'missing_required': missing_required,
        'ready': total_weight > 0 and not missing_required,
    }


def find_category(categories, *roots):
    """Ищет категорию по любому из корней имени (в сегменте после «:» или «/»)."""
    for root in roots:
        root = normalize_text(root)
        for c in categories:
            name = normalize_text(c['name'])
            for seg in re.split(r'[:/.]', name):
                if root in seg.strip():
                    return c
    return None


# ============================================================
# РЕЕСТР ПРАВИЛ — ПОКРЫВАЕТ ВСЕ 29 КАТЕГОРИЙ БАЗЫ.
# Ключ — фрагмент имени категории. strong = 3 балла, medium = 1.
# Keywords из базы (вес 2) дополняют правила: менеджер расширяет
# словарь без правки кода.
# ============================================================
RULES = {
    'возмещение вреда здоровью': {
        'strong': ['вред здоровью', 'моральный вред', 'возмещение вреда',
                   'компенсация вреда', 'травмпункт', 'госпитализац*'],
        'medium': ['травм*', 'ушиб*', 'перелом*', 'сотрясение*', 'ожог*',
                   'укус*', 'собак*', 'врач*'],
    },
    'защита прав потребителей': {
        'strong': ['вернуть деньги', 'возврат товар*', 'некачес*',
                   'не работает', 'сломался', 'сломалась', 'брак', 'гаранти*',
                   'маркетплейс*', 'бракованн*', 'туроператор*',
                   'туристическ*', 'путевк*'],
        'medium': ['магазин*', 'продавец*', 'покупк*', 'купил*', 'заказал*',
                   'доставк*', 'не достави', 'обмен', 'врач*', 'поликлиника',
                   'больница', 'медицин*', 'полис', 'навязали', 'товар*',
                   'озон*', 'wildberries*', 'вайлдберриз*', 'яндекс маркет*',
                   'авито*', 'отел*', 'гостиниц*', 'отдых*', 'круиз*'],
    },
    'корпоративные споры': {
        'strong': ['корпоративн*', 'доля в уставном', 'вывел актив*',
                   'вывела актив*', 'общее собрание участник*'],
        'medium': ['партнер*', 'совет директоров', 'акционер*'],
    },
    'проверки и лиценз': {
        'strong': ['потребнадзор', 'пожарн*', 'налоговая проверк*',
                   'трудовая инспекц*', 'внепланов'],
        'medium': ['проверк*', 'лицензи*', 'инспекц*'],
    },
    'ликвидация и банкротство': {
        'strong': ['ликвидац*', 'закрыть ип', 'закрыть ооо'],
        'medium': ['конкурсн*', 'кредитор*'],
    },
    'угон': {
        'strong': ['угнал*', 'увели машину'],
        'medium': ['автомобиль', 'машин*'],
    },
    'общие споры': {
        'strong': ['возмещение ущерба'],
        'medium': ['ущерб', 'контрагент*'],
    },
    'надлежащий истец': {
        'strong': ['надлежащий истец', 'процессуальн*'],
        'medium': ['иск', 'истец', 'ответчик', 'подсудность', 'суд*'],
    },
    'обжалование действий': {
        'strong': ['превышение полномочий', 'злоупотреблен*', 'коррупц*',
                   'требует взятку', 'взяли взятку'],
        'medium': ['чиновник*', 'полицейский', 'участковый', 'должностн*'],
    },
    'тяжкими последствиями': {
        'strong': ['насмерть', 'погиб', 'тяжкий вред', 'тяжкие телесн*'],
        'medium': ['сбил', 'наезд', 'смерть'],
    },
    'побои': {
        'strong': ['побои', 'избил*', 'ударил*', 'драка*', 'сломал нос',
                   'сломал челюст*', 'сломали нос', 'сломали челюст*', 'пробил голов*'],
        'medium': ['подрался', 'насилие', 'сотрясение*'],
    },
    'кража': {
        'strong': ['украл*', 'своровал*', 'кража', 'обокрали', 'взломал*'],
        'medium': ['пропал', 'ограбили', 'хищение', 'воровство'],
    },
    'мошенничество': {
        'strong': ['мошеннич*', 'обманул*', 'аферист', 'кинул*', 'фишинг', 'код из смс'],
        'medium': ['представили', 'позвонил*', 'перевел деньги', 'перевела деньги',
                   'отправил деньги', 'отправила деньги', 'не отвечает'],
    },
    'бизнес и налоги': {
        'strong': ['виза и налоги', 'визы и налоги', 'визами и налогами',
                   'уклонение от налог*', 'не платил налог*', 'не платила налог*',
                   'черная зарплата', 'черная заработная'],
        'medium': ['виза', 'виз*', 'налог*', 'фнс', 'декларац*',
                   'банк*', 'счет', 'списан*'],
    },
    'должностн': {
        'strong': ['взятк*', 'коррупц*', 'превышение полномочий',
                   'злоупотреблен*', 'требует взятку', 'взяли взятку'],
        'medium': ['чиновник*', 'полицейский', 'участковый', 'должностн*'],
    },
    'ипотечн': {
        'strong': ['ипотек*', 'очередь на квартиру', 'материнский капитал'],
        'medium': ['банк*', 'кредит*', 'заемщик*', 'залог*', 'застройщик*'],
    },
    'наследственн': {
        'strong': ['наследств*', 'завещани*', 'нотариус*', 'вступить в наследство'],
        'medium': ['наследник*', 'наследодател*', 'доля в наследстве'],
    },
    'наркотик': {
        'strong': ['наркотик*', 'марихуан*', 'мефедрон*', 'героин*', 'закладк*'],
        'medium': ['хранение', 'сбыт', 'полиц*', 'обыск*'],
    },
    'обжалование штрафов': {
        'strong': ['обжаловать штраф', 'постановление гибдд', 'обжаловать постановлен*',
                   'арестовали счет', 'исполнительное производств*'],
        'medium': ['обжаловать', 'штраф', 'постановлен*', 'пристав*'],
    },
    'общественный порядок': {
        'strong': ['угрожа*', 'не пуска*'],
        'medium': ['шум', 'шумит', 'громкая музыка', 'полиц*', 'сосед*', 'крич*'],
    },
    'миграция': {
        'strong': ['гражданств*', 'вид на жительств*', 'рвп', 'патент на работу',
                   'регистрац иностранц*'],
        'medium': ['мигрант*', 'въезд', 'выезд', 'загранпаспорт', 'виза'],
    },
    'мелкое хищение': {
        'strong': [],
        'medium': [],  # ловится Уровнем 4 по сумме (до 2500 руб.)
    },
    'земельное право': {
        'strong': ['межеван*', 'самозахват', 'захватил*', 'кадастров*'],
        'medium': ['земельн*', 'участок', 'снт', 'днп', 'дач*'],
    },
    'потребительские споры': {
        'strong': ['некачественн услуг*', 'услуга не оказан', 'услугу не оказали'],
        'medium': ['услуг*', 'исполнител*', 'сервисн*', 'подрядчик*', 'ремонт'],
    },
    'движение': {  # работает и с «Дорожное движение», и с опечаткой «Гражданское движение»
        'strong': ['лишили прав', 'лишение прав', 'лишение водительских',
                   'нетрезв*', 'пьяный за рул*', 'забрали права',
                   'дтп', 'сбил*', 'наезд*', 'авария', 'аварии', 'аварию',
        'аварией', 'аварий', 'столкновен*',
                   'попал в аварию', 'попала в аварию'],
        'medium': ['гибдд', 'дпс', 'инспектор', 'остановил*', 'штраф гибдд',
                   'машин*', 'автомобил*', 'авто', 'пешеход*', 'водител*',
                   'осаго', 'каско', 'эвакуатор*', 'парковк*'],
    },
    'регистрация бизнеса': {
        'strong': ['открыть ип', 'открыть ооо', 'регистрац бизнес',
                   'регистрация ип', 'регистрация ооо', 'зарегистрировать ип'],
        'medium': ['регистрац*', 'устав', 'учредител*', 'самозанят*', 'ип', 'ооо'],
    },
    'интеллектуальная собственность': {
        'strong': ['товарный знак', 'авторские права', 'плагиат', 'патент на изобретение'],
        'medium': ['патент*', 'авторск*', 'интеллектуальн*', 'логотип'],
    },
    'банкротство': {
        'strong': ['списать долг*', 'личное банкротств*', 'долги по кредит*',
                   'микрозайм', 'коллектор*'],
        'medium': ['банкротств*', 'банкрот', 'обанкрот*'],
    },
    'договорные споры': {
        'strong': ['неисполнен договор', 'нарушение условий', 'расторгнуть договор',
                   'претензия по договор', 'неустойк*'],
        'medium': ['договор*', 'подряд*', 'заказчик*', 'поставк*', 'расписка',
                   'контрагент*', 'сделка', 'займ', 'процент'],
    },
    'семейное право': {
        'strong': ['развод*', 'развест*', 'алимент*', 'раздел имуществ*',
                   'брачный договор', 'лишение родительск*',
                   'установление отцовств*'],
        'medium': ['опек*', 'муж', 'жена', 'женой', 'жену', 'жене', 'жены',
                   'супруг*', 'ребен*', 'сын', 'дочь',
                   'свекровь', 'теща', 'тёща', 'тесть', 'загс', 'бывш*',
                   'поделить', 'делит*', 'дележ'],
    },
    'трудовое право': {
        'strong': ['уволил*', 'увольнен*', 'не платят зарплату', 'задерживают зарплату',
                   'сокращен*', 'трудовой договор'],
        'medium': ['работодател*', 'начальник*', 'зарплат*', 'отпуск', 'декрет',
                   'переработк*', 'работа'],
    },
    'жилищное право': {
        'strong': ['выписать', 'высели*', 'перепланировк*', 'жкх', 'залил*',
                   'затопил*', 'застройщик*', 'дду', 'долев*'],
        'medium': ['квартир*', 'жиль*', 'квартплат*', 'тсж', 'капремонт',
                   'прописк*', 'управляющ*', 'аренд*', 'ремонт'],
    },
}

# Исключения: фрагмент не матчит сегмент, содержащий слово из списка
RULE_EXCLUDES = {
    'банкротство': ['ликвидац*'],
}

CIVIL_ROOTS = ('общие споры', 'договорн')  # фолбэк гражданских перехватов


def _rule_for(name_lower):
    """Возвращает (ключ, правило) для имени категории или (None, None)."""
    segments = [s.strip() for s in re.split(r'[:/]', normalize_text(name_lower))]
    for frag, rule in RULES.items():
        for seg in segments:
            if frag in seg and not any(
                    hit(ex, seg) for ex in RULE_EXCLUDES.get(frag, [])):
                return frag, rule
    return None, None


# ============================================================
# СЛОЖНЫЕ ПЕРЕХВАТЫ (спец-обработчики)
# ============================================================

DAMAGE_WORDS = [
    'поцарапал*', 'вмятина', 'уехали', 'скрылся', 'разбил*', 'затопил*',
    'залил*', 'испортил*', 'помяли', 'осаго', 'возмещение ущерба', 'заливает',
]


def _sp_damage(t, categories):
    """Ущерб имуществу: затопил/поцарапал/разбил. Жилье → жилищное, иначе общие."""
    if not any_hit(DAMAGE_WORDS, t):
        return None
    # ДТП важнее «помяли/разбили»: им занимается отдельный обработчик.
    vehicle = any_hit(['машин*', 'авто', 'автомобил*', 'водител*'], t)
    if any_hit(['дтп', 'сбил*', 'наезд*', 'столкновен*'], t) or (
            vehicle and any_hit(['авария', 'аварии', 'аварию',
                                  'аварией', 'аварий'], t)):
        return None
    is_housing = (bool(re.search(r'\bук\b', t)) or any_hit(['тсж', 'жкх', 'управляющ*'], t)
                  or any_hit(['квартир*', 'жиль*'], t))
    if is_housing:
        cat = find_category(categories, 'жилищн')
        if cat:
            return _format_response(cat, 99)
    cat = find_category(categories, *CIVIL_ROOTS)
    if cat:
        return _format_response(cat, 99)
    return None


def _sp_bank_fraud(t, categories):
    """Списания с карт и счетов: подписки → потребители, ошибки → общие,
    обман → мошенничество, иначе кража. Кредитные списания не кража."""
    if not (re.search(r'банк|карт|счет|сбербанк|втб|списали', t)
            and re.search(r'украли|украл|списали|похитили|снял|сняли|потратил|деньги', t)):
        return None
    if any_hit(['кредит*', 'займ*', 'ипотек*'], t):
        return None  # списание по кредиту — не кража
    if any_hit(['подписк*'], t):
        cat = find_category(categories, 'потребител')
        if cat:
            return _format_response(cat, 99)
    if any_hit(['ошибочно зачисл', 'заблокирован*', 'заморожен*'], t):
        cat = find_category(categories, *CIVIL_ROOTS)
        if cat:
            return _format_response(cat, 99)
    if any_hit(['представились', 'позвонили', 'обманули', 'код из смс', 'развели'], t):
        cat = find_category(categories, 'мошенничество')
        if cat:
            return _format_response(cat, 99)
    cat = find_category(categories, 'кража')
    if cat:
        return _format_response(cat, 99)
    return None


FRAUD_WORDS = [
    'мошеннич*', 'обманул*', 'кинул*', 'фишинг', 'вымогательств*',
    'перевел деньги', 'перевела деньги', 'отправил деньги', 'отправила деньги',
    'не отвечает', 'не присылает', 'сбережени*',
]
MISTAKE_WORDS = ['не тому', 'ошибся', 'ошибочно', 'по ошибке', 'вернуть обратно']


def _sp_general_fraud(t, categories):
    if any_hit(MISTAKE_WORDS, t):
        return None
    if any_hit(FRAUD_WORDS, t):
        cat = find_category(categories, 'мошенничество')
        if cat:
            return _format_response(cat, 99)
    return None


def _sp_mistake(t, categories):
    if not any_hit(MISTAKE_WORDS, t):
        return None
    cat = find_category(categories, *CIVIL_ROOTS)
    if cat:
        return _format_response(cat, 99)
    return None


HEALTH_WORDS = [
    'вред здоровью', 'травм*', 'ушиб*', 'перелом*', 'сотрясение*', 'ожог*',
    'укус*', 'рана', 'раны', 'рану', 'порез*', 'травмпункт', 'госпитализац*',
]


def _sp_health(t, categories):
    """Укус животного → возмещение вреда здоровью; иные травмы → побои."""
    if not any_hit(HEALTH_WORDS, t):
        return None
    if any_hit(['укус*', 'собак*', 'животн*'], t):
        cat = find_category(categories, 'возмещение вреда') or find_category(categories, 'побои')
    else:
        cat = find_category(categories, 'побои') or find_category(categories, 'возмещение вреда')
    if not cat:
        cat = find_category(categories, 'общие споры')
    if cat:
        return _format_response(cat, 99)
    return None


def _sp_medical(t, categories):
    """Медицинские услуги как потребительские споры (после health: укус животного важнее)."""
    if any_hit(['врач*', 'поликлиника', 'больница', 'медицин*', 'полис', 'пациент'], t):
        cat = find_category(categories, 'потребител')
        if cat:
            return _format_response(cat, 99)
    return None


FAMILY_WORDS = [
    'алимент*', 'развод*', 'развест*', 'развелся', 'развелась', 'опек*',
    'попечительство', 'лишение родительск*', 'раздел имуществ*', 'раздел',
    'брачный договор', 'место жительства', 'порядок общения',
    'установление отцовств*', 'супруг*', 'муж', 'жена', 'женой', 'жену',
    'жене', 'жены', 'свидетельство о браке',
    'органы опеки', 'несовершеннолетн*', 'бывш*', 'поделить', 'делит*', 'дележ',
    'свекровь', 'теща', 'тёща', 'тесть', 'свекор', 'зять', 'невестка',
    'сын', 'дочь', 'ребен*',
]


def _sp_family(t, categories):
    """Семейные споры. Защиты: покупки, корпоративные споры, насилие, ДТП."""
    if not any_hit(FAMILY_WORDS, t):
        return None
    # «муж сбил человека» — это ДТП, а не семейный спор.
    if any_hit(['дтп', 'сбил*', 'наезд*', 'авария', 'аварии', 'аварию',
        'аварией', 'аварий', 'столкновен*',
                'пешеход*', 'гибдд'], t):
        return None
    if any_hit(['купил*', 'приобрел*', 'заказал*', 'товар*', 'магазин*'], t):
        return None  # покупки — не семья
    # Приватизация жилья и спор о праве пользования — жилищное право.
    if any_hit(['приватизац*', 'утративш* право пользования',
                'право пользования жилым'], t):
        return None
    # Отпуск по уходу за ребёнком — трудовой спор.
    if any_hit(['отпуск* по уходу', 'недостаток кадров',
                'обязать предоставить отпуск'], t):
        return None
    if any_hit(['корпоративн*', 'доля в уставном', 'вывел актив*'], t):
        return None  # бизнес-доля — не семейный спор
    if any_hit(['ударил*', 'избил*', 'побои', 'драка*', 'насилие', 'убил'], t):
        return None  # насилие важнее семейного контекста → побои
    cat = find_category(categories, 'сем')
    if cat:
        return _format_response(cat, 99)
    return None


def _sp_eviction(t, categories):
    """Выписка/выселение: только при упоминании жилища, иначе уйдет в семейное."""
    if not any_hit(['выписать', 'выписка', 'высели*', 'прописк*', 'снятие с регистрационного'], t):
        return None
    if any_hit(['квартир*', 'жиль*', 'дом', 'муниципаль*'], t):
        cat = find_category(categories, 'жилищн')
        if cat:
            return _format_response(cat, 99)
    return None


def _sp_dtp(t, categories):
    """ДТП и происшествия с машиной: важнее семейного и имущественного контекста."""
    accident = any_hit([
        'дтп', 'сбил*', 'наезд*', 'авария', 'аварии', 'аварию',
        'аварией', 'аварий', 'столкновен*',
        'попал в аварию', 'попала в аварию', 'пешеход*',
    ], t)
    if not accident:
        return None

    is_light = any_hit(['легкий вред', 'без вреда', 'незначительный вред', 'легкие травмы'], t)
    is_insurance = any_hit(['осаго', 'страховка', 'каско'], t)
    heavy = any_hit(['насмерть', 'погиб*', 'тяжкий вред', 'смерт'], t)

    # Тяжкие последствия: отдельная категория, если она есть в базе.
    if heavy and not is_light:
        cat = find_category(categories, 'тяжкими') or find_category(categories, 'движение')
    else:
        cat = find_category(categories, 'движение') or find_category(categories, 'тяжкими')

    if not cat:
        return None
    confidence = 95 if is_light else 99
    if is_insurance and not heavy:
        confidence = 95
    return _format_response(cat, confidence)


def _sp_replan(t, categories):
    """Перепланировка: квартира → жилищное; дача/участок → земельное; дом → общие."""
    if not any_hit(['перепланировк*', 'перестроить', 'перестройка'], t):
        return None
    if any_hit(['квартир*'], t):
        cat = find_category(categories, 'жилищн')
        if cat:
            return _format_response(cat, 99)
    if any_hit(['дач*', 'садовый дом', 'участок', 'снт', 'днп'], t):
        cat = find_category(categories, 'земельн') or find_category(categories, 'общие споры')
        if cat:
            return _format_response(cat, 95)
        return None
    cat = find_category(categories, 'общие споры') or find_category(categories, 'земельн')
    if cat:
        return _format_response(cat, 95)
    return None


def _sp_bankruptcy(t, categories):
    """Личное банкротство: точное совпадение сегмента «банкротство»,
    чтобы не цеплять «Ликвидацию и банкротство»."""
    if not any_hit(['банкротств*', 'обанкрот*', 'списать долг*', 'признать банкротом'], t):
        return None
    for c in categories:
        for seg in re.split(r'[:/]', c['name'].lower()):
            if seg.strip() == 'банкротство':
                return _format_response(c, 99)
    return None


# ============================================================
# ПРОСТЫЕ ПЕРЕХВАТЫ: слова → категория (проверяются по порядку)
# ============================================================
SIMPLE_OVERRIDES = [
    {'name': 'УБИЙСТВО', 'words': ['убил', 'убийство', 'лишил жизни', 'зарезал', 'застрелил'],
     'match': ['побои'], 'fallback': ['уголовн'], 'conf': 99},
    {'name': 'УГОН', 'words': ['угнал', 'угон', 'угнали', 'увели машину'],
     'match': ['угон'], 'conf': 99},
    {'name': 'МОШЕННИК', 'words': ['аферист', 'мошенник'],
     'match': ['мошенничество'], 'conf': 99},
    {'name': 'НАСЛЕДСТВО', 'words': ['наследств*', 'наследник*', 'завещани*', 'нотариус'],
     'match': ['наслед'], 'conf': 99},
    {'name': 'НЕНАДЛЕЖАЩИЙ ИСТЕЦ', 'words': ['ненадлежащий истец', 'ненадлежащ*'],
     'match': ['общие споры'], 'conf': 90},
    {'name': 'ЛИШЕНИЕ ПРАВ', 'words': ['лишили прав', 'лишение прав', 'забрали права',
                                       'пьяный за рул'],
     'match': ['движение'], 'conf': 99},
    {'name': 'ДТП', 'words': ['дтп', 'сбил*', 'наезд*', 'авария', 'аварии', 'аварию',
        'аварией', 'аварий', 'столкновен*', 'пешеход*'],
     'match': ['движение'], 'conf': 99},
    {'name': 'МИГРАЦИЯ', 'words': ['вид на жительство', 'гражданство', 'рвп',
                                   'патент на работу', 'мигрант'],
     'match': ['миграция'], 'conf': 99},
    {'name': 'РАБОТА', 'words': ['устроился на работу', 'приняли на работу',
                                 'уволили', 'увольнение'],
     'match': ['трудовое'], 'conf': 99},
    {'name': 'ПРИСТАВЫ', 'words': ['пристав', 'арестовали счет', 'исполнительное производство'],
     'match': ['обжалование штрафов'], 'conf': 95},
    {'name': 'УГРОЗЫ', 'words': ['угрожает', 'угрожают', 'угрозы'],
     'match': ['общественн'], 'conf': 95},
    {'name': 'ШУМ', 'words': ['шумит', 'громкая музыка'],
     'match': ['общественн'], 'conf': 95},
    {'name': 'ПОЛИЦИЯ', 'words': ['полиция', 'полицию', 'протокол'],
     'match': ['общественн'], 'conf': 95},
    {'name': 'НАРКОТИКИ', 'words': ['наркотик*', 'марихуана', 'мефедрон', 'героин', 'закладка'],
     'match': ['наркотик'], 'fallback': ['уголовн'], 'conf': 99},
]


# ============================================================
# ПАРСИНГ СУММЫ И УРОВЕНЬ КРАЖИ
# ============================================================

def parse_amount(text):
    text_no_spaces = re.sub(r'(\d)\s+(\d)', r'\1\2', text)
    numbers = re.findall(r'\d+', text_no_spaces)
    amounts = [int(n) for n in numbers if len(n) < 8]
    if 'тысяч' in text.lower() or 'тыс' in text.lower():
        amounts = [a * 1000 for a in amounts]
    return max(amounts) if amounts else 0


THEFT_WORDS = [
    'украл*', 'своровал*', 'кража', 'хищение', 'воровство',
    'сгорел', 'сгорела', 'сгорело', 'съел', 'съела', 'вынес',
    'вынесла', 'вытащил*', 'похитил*', 'стащил*', 'краден*',
]


def _sp_theft(t, categories, max_amount):
    """Развилка по сумме: до 2500 руб. без отягчающих — мелкое хищение
    (ст. 7.27 КоАП), выше или с отягчающими — кража (ст. 158 УК)."""
    if not any_hit(THEFT_WORDS, t):
        return None
    if any_hit(['логотип', 'товарный знак', 'авторские права', 'патент*'], t):
        return None  # интеллектуальная собственность — не кража
    is_from_bag = bool(re.search(r'из сумки|из кармана|из одежды|из рюкзака', t))
    is_aggravating = is_from_bag or any_hit(['взломал*', 'вскрыл*'], t)

    if max_amount == 0 and not is_aggravating:
        return _need_amount_response()
    if max_amount == 0 or max_amount >= 2500 or is_aggravating:
        cat = find_category(categories, 'кража')
        if cat:
            return _format_response(cat, 99)
    else:
        cat = find_category(categories, 'мелкое хищение')
        if cat:
            return _format_response(cat, 99)
    return None


# ============================================================
# ФОРМАТЫ ОТВЕТА
# ============================================================

def _format_response(category, confidence, score=None, matched_keywords=None,
                     low_confidence=False):
    data = {
        'category': {
            'id': category['id'],
            'name': category['name'],
            'required_docs': document_entries(category.get('required_docs', [])),
        },
        'confidence': confidence,
        'success_rate': int(category.get('base_success_rate', 0.5) * 100),
    }
    if score is not None:
        data['score'] = score
        data['matched_keywords'] = matched_keywords or []
    if low_confidence:
        data['low_confidence'] = True
        data['message'] = ('Категория определена приблизительно. Проверьте её '
                           'и при необходимости выберите вручную.')
    return data


def _need_amount_response():
    return {
        'need_amount': True,
        'question': 'Какова стоимость похищенного (в рублях)? Сумма определяет, '
                    'будет ли это мелким хищением или уголовным делом.',
        'category': None,
        'confidence': 0,
        'success_rate': 50,
        'required_docs': [],
    }


def score_to_confidence(score):
    if score >= 15:
        return 90
    if score >= 10:
        return 85
    if score >= 5:
        return 75
    return 65


# Веса скоринга. Порог 5 означает: одного сильного совпадения достаточно,
# а два ключевых слова из админки дают 3 + 3 = 6.
SCORE_STRONG = 5
SCORE_MEDIUM = 1
SCORE_KEYWORD = 3
SCORING_THRESHOLD = 5


def score_categories(text, categories):
    """Взвешенный скоринг по RULES + keywords базы. Возвращает [(score, cat, hits)]."""
    t = normalize_text(text)
    scored = []
    for cat in categories:
        frag, rule = _rule_for(cat['name'])
        score, hits = 0, []
        if rule:
            for w in rule['strong']:
                if hit(w, t):
                    score += SCORE_STRONG
                    hits.append(w)
            for w in rule['medium']:
                if hit(w, t):
                    score += SCORE_MEDIUM
                    hits.append(w)
        for kw, weight in keyword_entries(cat.get('keywords')):
            if kw and kw in t:
                score += weight
                hits.append(kw)
        if score > 0:
            scored.append((score, cat, hits))
    scored.sort(key=lambda x: -x[0])
    return scored


# ============================================================
# ГЛАВНАЯ ФУНКЦИЯ
# ============================================================

def analyze_problem(text, categories):
    """Разбор ситуации: категория, тип проблемы и документы.

    Сначала определяется категория права, затем результат дополняется
    типом проблемы и двумя списками документов (базовый и специфичный).
    """
    result = _analyze_raw(text, categories)
    return enrich_analysis(result, text)


def _analyze_raw(text, categories):
    t = normalize_text(text)
    max_amount = parse_amount(text)

    for handler in (_sp_damage, _sp_bank_fraud, _sp_general_fraud, _sp_mistake,
                    _sp_eviction, _sp_dtp, _sp_health, _sp_medical):
        resp = handler(t, categories)
        if resp:
            return resp

    for rule in SIMPLE_OVERRIDES:
        if any_hit(rule['words'], t):
            cat = find_category(categories, *rule['match'])
            if not cat and rule.get('fallback'):
                cat = find_category(categories, *rule['fallback'])
            if cat:
                return _format_response(cat, rule['conf'])

    for handler in (_sp_family, _sp_replan, _sp_bankruptcy):
        resp = handler(t, categories)
        if resp:
            return resp

    resp = _sp_theft(t, categories, max_amount)
    if resp:
        return resp

    # УРОВЕНЬ 5. Взвешенный скоринг по всем категориям
    scored = score_categories(text, categories)
    if not scored:
        # Совсем нет совпадений — отдаём общую гражданско-правовую категорию,
        # чтобы клиент не остался без списка документов и юристов.
        general = find_category(categories, 'общие споры')
        if general:
            return _format_response(
                general, 50, score=0, matched_keywords=[], low_confidence=True,
            )
        return {
            'category': None,
            'confidence': 0,
            'required_docs': [],
            'message': 'Мы не смогли точно определить категорию. Пожалуйста, '
                       'опишите проблему подробнее или выберите категорию вручную.',
        }

    best_score, best_match, hits = scored[0]

    # Слабые совпадения (ниже порога) не отбрасываем: лучше показать
    # наиболее вероятную категорию с пометкой, чем пустой экран.
    if best_score < SCORING_THRESHOLD:
        return _format_response(
            best_match, score_to_confidence(best_score),
            score=best_score, matched_keywords=hits, low_confidence=True,
        )

    return _format_response(
        best_match, score_to_confidence(best_score),
        score=best_score, matched_keywords=hits,
    )


# ============================================================
# АУДИТ ПОКРЫТИЯ: какие категории из базы не имеют правил
# ============================================================

def audit_rule_coverage(categories):
    """Запуск в shell: audit_rule_coverage(list(Category.objects.values('name', 'keywords')))"""
    missing = []
    for cat in categories:
        name = cat['name']
        frag, rule = _rule_for(name.lower())
        kws = normalize_keywords(cat.get('keywords'))
        if not frag and not kws:
            missing.append(name)
            print(f'[X] {name}: нет правила и нет keywords — категория мертва для скоринга')
        elif not frag:
            print(f'[!] {name}: нет правила, но есть {len(kws)} keywords — работает (вес 2)')
        elif not kws:
            print(f'[!] {name}: правило есть, keywords пустые — дополните в админке')
        else:
            print(f'[OK] {name}: правило + {len(kws)} keywords')
    return missing


# ============================================================
# САМОТЕСТ: по одной фразе на каждую из 29 категорий
# ============================================================

SELF_TEST_CASES = [
    ('муж подал на развод, хочет делить имущество', 'семейное'),
    ('сосед затопил квартиру, ремонту конец', 'жилищн'),
    ('работодатель не платит зарплату два месяца', 'трудовое'),
    ('контрагент нарушил условия договора поставки', 'договорн'),
    ('хочу списать долги по кредитам через банкротство', 'банкротств'),
    ('закрываем ооо, нужна ликвидация фирмы', 'ликвидац'),
    ('пришла внеплановая проверка пожарной инспекции', 'проверк'),
    ('партнер вывел активы из компании', 'корпоративн'),
    ('угнали машину от подъезда', 'угон'),
    ('требую возмещение ущерба за разбитую машину', 'общие'),
    ('суд говорит, что я ненадлежащий истец', 'общие'),
    ('чиновник требует взятку за разрешение', 'должностн'),
    ('водитель сбил пешехода насмерть', 'тяжкими'),
    ('муж сбил человека на машине', 'движение'),
    ('попал в дтп, помяли крыло', 'движение'),
    ('сосед ударил меня и сломал нос', 'побои'),
    ('украли кошелек с сумкой, в нем 5000 рублей', 'кража'),
    ('мошенники обманули, я перевел деньги на чужую карту', 'мошеннич'),
    ('проблема с визами и налогами', 'бизнес и налоги'),
    ('не платил налоги, теперь черная зарплата раскрыта', 'бизнес и налоги'),
    ('приставы арестовали счет за неоплаченный штраф', 'обжалование штрафов'),
    ('в полиции составили протокол и требуют объяснения', 'общественн'),
    ('нужен вид на жительство', 'миграция'),
    ('сосед украл мою дрель, она стоит 2000 рублей', 'мелкое хищение'),
    ('сосед захватил часть участка, нужно межевание', 'земельн'),
    ('подрядчик сделал ремонт некачественно, услугу не оказали', 'защита прав'),
    ('у меня забрали права за пьянку', 'движение'),
    ('открываю бизнес, нужна регистрация ип', 'регистрац'),
    ('конкурент скопировал наш товарный знак и логотип', 'интеллектуальн'),
    ('купил телефон, он сломался, магазин не возвращает деньги', 'защита прав'),
    ('собака укусила ребенка, кто платит за лечение', 'возмещение вреда'),
]


def run_self_test(categories):
    """Прогон батареи по реальным категориям базы.
    В shell: run_self_test(list(Category.objects.values(
        'id', 'name', 'keywords', 'base_success_rate', 'required_docs')))"""
    cats = [dict(c) for c in categories]
    ok = 0
    for text, expected in SELF_TEST_CASES:
        resp = analyze_problem(text, cats)
        name = normalize_text((resp.get('category') or {}).get('name', ''))
        passed = normalize_text(expected) in name
        ok += passed
        print(('PASS' if passed else 'FAIL'), '|', text, '→', name or 'fallback')
    print(f'Итог: {ok}/{len(SELF_TEST_CASES)}')
    return ok == len(SELF_TEST_CASES)


# ============================================================
# РЕЙТИНГ КОМПЕТЕНТНОСТИ ЮРИСТА
# 60% — исходы дел (win/loss), 40% — клиентские оценки (1–5 звёзд).
# Неподтверждённые клиентом исходы весят 0.5. Рейтинг сглаживается
# к 0.5 (prior): новичок не взлетает с одной победы, один злой клиент
# не обрушивает рейтинг.
# ============================================================

def update_lawyer_rating(lawyer, prior_weight=5):
    """Пересчитывает success_score после завершения записи или нового отзыва.

    Сервис не подключён к судебным базам, поэтому исход дела фиксирует юрист,
    а достоверность проверяет администратор по документу. Непроверенный или
    отклонённый исход полностью исключается из рейтинга: он не попадает ни
    в числитель, ни в знаменатель и не может ни поднять, ни размыть оценку.
    """
    from .competence import confirmed_court_cases

    # В рейтинг идут только подтверждённые судебные дела. Старые
    # консультации с исходом не должны искажать оценку юриста.
    appts = confirmed_court_cases(lawyer)
    n = appts.count()
    wins = sum(1 for a in appts if a.outcome == 'win')
    outcome_score = (wins + 0.5 * prior_weight) / (n + prior_weight)

    # В рейтинг идут только опубликованные (прошедшие модерацию) отзывы.
    reviews = list(lawyer.reviews_received.filter(moderation_status='approved'))
    if reviews:
        k = len(reviews)
        # Взвешенное среднее: свежие отзывы чуть весомее старых.
        ordered = sorted(reviews, key=lambda r: r.created_at)
        weights = list(range(1, k + 1))
        weighted_avg = sum(r.rating * w for r, w in zip(ordered, weights)) / sum(weights)
        client_score = (weighted_avg - 1) / 4
        client_score = (client_score * k + 0.5 * 3) / (k + 3)
        # Бонус за позитивные комментарии (до +0.1).
        positive = [
            r for r in reviews
            if r.rating >= 4 and len((r.comment or '').strip()) >= 5
        ]
        bonus = min(0.1, 0.02 * len(positive))
        client_score = min(1.0, max(0.0, client_score + bonus))
    else:
        client_score = 0.5

    lawyer.success_score = round(0.6 * outcome_score + 0.4 * client_score, 4)
    lawyer.save(update_fields=['success_score'])
