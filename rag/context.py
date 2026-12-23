"""The model composes an introduction from verified clauses, never invents measurements."""
import json
from collections import Counter

from llm.prompts import ANSWER_PROMPT


def introduction(llm, question, rows, summary, filters):
    shown = Counter(r['sample']['uid'] for r in rows if r['sample'])
    total = summary.get('total', len(rows))
    count = summary.get('samples', len(shown))
    topic = {'cmc': ' ККМ', 'oil_water_ift': ' межфазного натяжения',
             'air_water_tension_at_cmc': ' поверхностного натяжения при ККМ'}.get(filters.get('property'), '')
    lo, hi = filters.get('temperature_min'), filters.get('temperature_max')
    if lo is not None and hi is not None:
        topic += f' при {lo:g} °C' if lo == hi else f' при {lo:g}–{hi:g} °C'
    noun = 'измерений'
    if total % 10 == 1 and total % 100 != 11:
        noun = 'измерение'
    elif total % 10 in (2, 3, 4) and total % 100 not in (12, 13, 14):
        noun = 'измерения'
    lead = f'По запросу нашлось {total} {noun}{topic}.'
    if total == 1:
        lead = f'Нашлось одно измерение{topic}.'
    if count > 1:
        lead += f' Подходящих образцов ПАВ — {count}.'
    if filters.get('distinct_samples') and count > 0:
        lead += ' Для каждого образца показываю по одному примеру.'
    elif total > len(rows):
        lead += f' Показываю первые {len(rows)}.'
    names = {r['sample']['uid']: r['sample']['name'] for r in rows if r['sample']}
    if filters.get('q') and names:
        lead += ' В выборке — ' + ', '.join(n for n in names.values() if n) + '.'
    for uid, n in shown.most_common(1) if not filters.get("distinct_samples") else []:
        matching = summary.get('matching', {}).get(uid, n)
        if matching > n:
            lead += f' Для {names[uid]} подходит {matching} из {summary.get("totals", {}).get(uid, matching)}. Ещё {matching-n} можно раскрыть в карточке.'
    notes = []
    conditions = [c for r in rows for c in r['conditions']]
    if len({c.get('additives_raw') for c in conditions if c.get('additives_raw')}) > 1:
        notes.append('В записях различаются добавки. Перед сравнением значений проверьте состав среды.')
    if len({c.get('medium') for c in conditions}) > 1:
        notes.append('В выборке встречаются разные среды. Для сравнения можно оставить одну среду.')
    if len({r['unit'] for r in rows}) > 1:
        notes.append('В таблицах встречаются разные единицы. Сравнивайте значения в одинаковых единицах.')
    if any(r['is_calculated'] for r in rows):
        notes.append('Есть расчётные значения. Они отмечены в деталях измерений.')
    if any(r['catalog_evidence'] for r in rows):
        notes.append('Проверьте тип связи с каталогом в деталях перед использованием данных.')
    if any(r['is_calculated'] is None for r in rows):
        notes.append('Для части записей не указано, было ли значение рассчитано.')
    if not notes:
        notes.append('Раскройте строку измерения, чтобы проверить условия и исходную запись.')
    actions = ['Раскройте строку, чтобы увидеть исходные значения.']
    if any(r['sources'] for r in rows):
        actions.append('Хотите посмотреть источники этих данных?')
    if (count if filters.get('distinct_samples') else total) > len(rows):
        actions.append('Хотите посмотреть следующие результаты?')
    if names:
        actions.append('Хотите посмотреть другие свойства образца?')
    choices = {'opening': [lead, lead.replace('По запросу нашлось', 'В базе нашлось')],
               'note': notes, 'follow_up': actions}
    schema = {'type': 'object', 'additionalProperties': False, 'required': list(choices),
              'properties': {key: {'type': 'string', 'enum': list(dict.fromkeys(values))}
                             for key, values in choices.items()}}
    payload = {'question': question, 'choices': choices}
    draft = json.loads(llm.chat([{'role': 'system', 'content': ANSWER_PROMPT},
                                 {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}], schema))
    if not isinstance(draft, dict) or set(draft) != set(choices) or any(
            draft[k] not in choices[k] for k in choices):
        raise ValueError('Unverified summary')
    return ' '.join(draft[k] for k in choices)


def profile_fact(info, question, intent):
    """Keep identifier and quantity lookups independent of model knowledge."""
    name = info['sample']['name'] or info['sample']['uid']
    if intent == 'sources':
        return f"Для {name} в графе указано источников: {len(info['sources'])}."
    if intent == 'properties':
        codes = [p['code'] for p in info['properties']]
        return f"{name} — " + (', '.join(codes) if codes else 'нет записанных свойств') + '.'
    if intent != 'compound':
        return ''
    fields = [('масс', 'molecular_weight', 'молекулярная масса', ' г/моль'),
              ('формул', 'formula', 'формула', ''), ('cas', 'cas', 'CAS', ''),
              ('smiles', 'canonical_smiles', 'SMILES', '')]
    for token, key, label, unit in fields:
        if token in question.casefold():
            values = []
            for item in info['components']:
                value = item.get(key)
                if value is not None:
                    text = str(value).replace('.', ',') if key == 'molecular_weight' else str(value)
                    values.append(f"{item.get('name') or name} — {label} {text}{unit}")
            return '. '.join(values) + '.' if values else f'Для {name} в базе нет данных по полю «{label}».'
    return ''
