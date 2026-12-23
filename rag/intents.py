"""Recognise explicit identifiers and simple card requests without guessing missing filters."""
import re

from llm.schemas import SearchPlan

CARD = re.compile(
    r'(?:(?:покажи|найди|выведи|какие|какая|какой|каковы)\s+)?'
    r'(?P<subject>расскажи|карточк[ау]|информаци[яю]|свойства|источники|публикации|'
    r'молекулярная масса|молекулярную массу|состав|синонимы|структура|структуру|формула|формулу|cas|smiles)'
    r'(?:\s+известны)?\s+(?:(?:у|про|для|по|о|об)\s+)?(?:ПАВ\s+)?(?P<name>.+)', re.I)
PRODUCT = re.compile(r'(?<!\w)(?:tween|твин|полисорбат|polysorbate)[ ‐‑–-]*\d+\b|\b\d{2,7}-\d{2}-\d\b', re.I)
DOI = re.compile(r'10\.\d{4,9}/[^\s?]+', re.I)


def direct_plan(question):
    text = question.strip().rstrip('?.! ')
    card = CARD.fullmatch(text)
    intent, name = None, None
    if card and not re.search(r'\b(?:при|не|ниже|выше|от|до|в|сравни|синтез\w*)\b|[<>°]', card['name'], re.I):
        name = card['name'].strip(' «»"')
        subject = card['subject'].casefold()
        if subject in ('источники', 'публикации'):
            intent = 'sources'
        elif subject == 'свойства':
            intent = 'properties'
        elif subject.startswith(('расскажи', 'карточк', 'информаци')):
            intent = 'profile'
        else:
            intent = 'compound'
    elif PRODUCT.fullmatch(text):
        intent, name = 'profile', text
    elif DOI.fullmatch(text) or re.fullmatch(
            r'(?:(?:покажи|найди|какие) )?(?:ещ[ёе] )?(?:другие )?(?:пав|образцы|вещества)(?:ы)?'
            r'(?: изучались)? (?:из|в|по) (?:(?:этой )?(?:стать[ие]|публикации|источника) )?(?:doi[: ]+)?'
            r'10\.\d{4,9}/\S+', text, re.I):
        intent = 'samples'
    if not intent or (name is not None and not 0 < len(name) <= 200):
        return None
    return SearchPlan(action='search', intent=intent, filters={
        'q': name, 'property': None, 'unit': None, 'medium': None,
        'temperature_min': None, 'temperature_max': None,
        'value_min': None, 'value_max': None, 'limit': 10}, clarification=None, reason=None)


def align_filters(plan, question, capabilities):
    f = plan.filters
    codes = {p['code'].casefold(): p for p in capabilities['properties']}
    if f.property and f.property.casefold() in codes:
        prop = codes[f.property.casefold()]
        f.property = prop['code']
        if 'mol/L' in prop['units'] and (f.unit or '').casefold() in ('моль/л','mol/l','м','m'):
            f.unit='mol/L'
        if 'M' in prop['units'] and (f.unit or '').casefold() in ('моль/л', 'mol/l', 'м'):
            f.unit = 'M'
    if f.unit and f.value_min is None and f.value_max is None:
        explicit = r'(?<!\w)(?:M|М|mol/l|моль/л)(?!\w)' if f.unit in ('M','mol/L') else re.escape(f.unit)
        if not re.search(explicit, question, re.I):
            f.unit = None
    product = PRODUCT.search(question)
    if product and not PRODUCT.search(question, product.end()):
        f.q = product.group()
    if re.search(r'\bккм\b', question, re.I) and not f.property:
        raise ValueError('Укажи свойство ККМ')
    if re.search(r'(?:\d+|три|пять|десять)\s+(?:различных\s+)?(?:пав|образц|веществ)', question, re.I):
        plan.intent = 'samples'
    elif re.search(r'\bизмерен', question, re.I):
        plan.intent = 'measurements'
    if plan.intent in ('profile','compound','properties','sources') and not f.q:
        raise ValueError('Для карточки укажи явно названное вещество')
