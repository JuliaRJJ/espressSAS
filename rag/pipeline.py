"""Two model calls with a validated, read-only graph search between them."""
import json
import logging
import re
from time import perf_counter

from pydantic import ValidationError

from llm.client import LLMError, Ollama
from llm.prompts import ANSWER_PROMPT, PLAN_PROMPT
from llm.schemas import AnswerDraft, SearchPlan, validate_clarification, validate_filters
from .client import GraphSearch

logger = logging.getLogger('rag')
MAX_RESULTS = 5
CLARIFICATIONS = {
    'missing_threshold': 'Укажите числовой порог и единицу вместо «низкая/высокая». Например, для ККМ: не выше 0,001 mol/L.',
    'missing_unit': 'В каких единицах задано значение свойства? Укажите единицу вместе с числовой границей.',
    'multiple_properties': 'Поиск по нескольким свойствам одновременно пока не поддерживается. Какое одно свойство искать? Можно отправить отдельный запрос для каждого.',
    'unsupported_condition': 'Фильтры по солёности, pH и расчётности пока не поддерживаются. Можно искать по названию, одному свойству, диапазону значений, среде и температуре. Выполнить поиск без неподдерживаемых условий?',
    'synthesis': 'Поиск маршрутов синтеза, реагентов и условий получения пока не реализован. Можно найти измерения свойств этого ПАВа. Какое свойство искать?',
    'unsupported_operation': 'Этот вид запроса пока не поддерживается: доступны измерения одного свойства без сравнения, прогнозов, агрегатов и пересчёта единиц. Какое свойство и условия измерения искать? Границы диапазонов включительные.',
    'invalid_request': 'Не удалось однозначно разобрать условия. Укажите нужное свойство или температуру, единицы и числовые границы. Название вещества необязательно.',
}


def clarification_message(reason, capabilities):
    if reason == 'ambiguous_property':
        choices = [p.get('name') or p['code'] for p in capabilities['properties']
                   if p['code'] in ('cmc', 'oil_water_ift', 'air_water_tension_at_cmc')]
        return 'Какое свойство искать? ' + ('Доступны, например: ' + '; '.join(choices) + '.' if choices else 'Укажите его название.')
    return CLARIFICATIONS[reason]


def display_name(row):
    return (row.get('sample') or {}).get('name') or row.get('sample_name_reported') or row['measurement_uid']


def evidence_line(row, property_name=None):
    """Deterministic fallback: values always come from the graph."""
    name = display_name(row)
    value = format(row['value'], '.8g') if row['value'] is not None else 'не указано'
    conditions = []
    for c in row['conditions']:
        temperature = f"{c['temperature_c']:g} °C" if c.get('temperature_c') is not None else 'температура не указана'
        conditions.append(f"{c.get('medium') or 'среда не указана'}, {temperature}")
    conditions = ', '.join(conditions) or 'условия не указаны'
    flag = {True: 'расчётное', False: 'признак расчёта: false', None: 'признак расчёта не указан'}[row['is_calculated']]
    matches = sorted({' / '.join(filter(None, (e.get('match_type'), e.get('reference_match_type')))) or 'не указан'
                      for e in row['catalog_evidence']})
    catalogue = '; соответствие каталогу: ' + ', '.join(matches) if matches else ''
    label = property_name or row['property_code']
    if row['value'] is None:
        value = 'нормализованное значение не указано'
    return f"{name}: {label} = {value} {row['unit'] or ''}; {conditions}; {flag}{catalogue} [{row['measurement_uid']}]"


class Pipeline:
    def __init__(self, llm=None, search=None):
        self.llm = llm or Ollama()
        self.search = search or GraphSearch()

    def plan(self, question, capabilities):
        schema = SearchPlan.model_json_schema()
        messages = [
            {'role': 'system', 'content': PLAN_PROMPT + '\nCapabilities: ' +
             json.dumps({k: capabilities[k] for k in ('properties', 'media', 'unsupported')}, ensure_ascii=False) +
             '\nJSON Schema: ' + json.dumps(schema, ensure_ascii=False)},
            {'role': 'user', 'content': question},
        ]
        # One bounded repair for malformed JSON or filters that fail grounding checks.
        for attempt in range(2):
            raw = self.llm.chat(messages, schema)
            try:
                plan = SearchPlan.model_validate_json(raw)
                if plan.action == 'search':
                    validate_filters(plan.filters, question, capabilities)
                else:
                    validate_clarification(plan.clarification)
                    plan.clarification = clarification_message(plan.reason, capabilities)
                return plan
            except (ValidationError, ValueError) as exc:
                logger.warning('plan_rejected attempt=%s type=%s', attempt + 1, type(exc).__name__)
                messages.extend([{'role': 'assistant', 'content': raw},
                                 {'role': 'user', 'content': 'Исправь план по исходному вопросу. Ошибка: ' + str(exc)[:500]}])
        return SearchPlan(action='clarify', filters=None, reason='invalid_request',
                          clarification=CLARIFICATIONS['invalid_request'])

    def run(self, question):
        start = perf_counter()
        capabilities = self.search.get('/capabilities')
        plan = self.plan(question, capabilities)
        result = {'status': 'clarification', 'answer': plan.clarification or '', 'plan': plan.model_dump(),
                  'filters': {}, 'items': [], 'has_more': False, 'warnings': [], 'answer_mode': 'none'}
        if plan.action == 'clarify':
            return result
        filters = plan.filters.model_dump(exclude_none=True)
        filters['limit'] = min(filters['limit'], MAX_RESULTS)
        page = self.search.get('/measurements', filters)
        result.update(status='answered', filters=page['applied_filters'], items=page['items'], has_more=page['has_more'])
        if plan.filters.limit > MAX_RESULTS:
            result['warnings'].append(f'За один запрос в ответ включается не более {MAX_RESULTS} измерений.')
        rows = page['items']
        if not rows:
            result.update(status='empty', answer='По указанным условиям измерения не найдены.', answer_mode='template')
            return result
        # Bound context size; complete source records remain in result['items'].
        facts = [{k: row[k] for k in ('measurement_uid', 'sample', 'sample_name_reported',
                  'property_code', 'value', 'unit', 'normalization_status', 'is_calculated')}
                 for row in rows]
        property_names = {p['code']: p.get('name') or p['code'] for p in capabilities['properties']}
        for fact, row in zip(facts, rows):
            fact['display_name'] = display_name(row)
            fact['property_name'] = property_names.get(row['property_code'], row['property_code'])
            fact['display_value'] = format(row['value'], '.8g') if row['value'] is not None else 'не указано'
            fact['conditions'] = [{k: c.get(k) for k in ('medium', 'temperature_c')} for c in row['conditions']]
            fact['catalog_evidence'] = [{k: e.get(k) for k in ('name', 'match_type', 'reference_match_type')}
                                        for e in row['catalog_evidence'][:5]]
        ids = {row['measurement_uid'] for row in rows}
        schema = AnswerDraft.model_json_schema()
        schema['properties']['results'].update(minItems=len(rows), maxItems=len(rows))
        schema['$defs']['EvidenceAnswer']['properties']['measurement_uid']['enum'] = sorted(ids)
        try:
            raw = self.llm.chat([
                {'role': 'system', 'content': ANSWER_PROMPT},
                {'role': 'user', 'content': json.dumps({'question': question, 'has_more': page['has_more'],
                                                       'measurements': facts}, ensure_ascii=False)},
            ], schema)
            draft = AnswerDraft.model_validate_json(raw)
            descriptions = {entry.measurement_uid: entry.text for entry in draft.results}
            if set(descriptions) != ids or len(draft.results) != len(ids):
                raise ValueError('Invalid evidence references')
            for row in facts:
                required = (row['display_name'], row['property_name'], row['display_value'],
                            row['unit'] or '', f"[{row['measurement_uid']}]")
                if not all(value in descriptions[row['measurement_uid']] for value in required):
                    raise ValueError('Missing evidence name, property, value, unit or reference')
            answer = '\n'.join(descriptions[row['measurement_uid']] for row in rows)
            cited = re.findall(r'\[((?:legacy|pav96):[^\]]+)\]', answer)
            if any(uid not in ids for uid in cited):
                raise ValueError('Invented evidence reference')
            result.update(answer=answer, answer_mode='llm')
        except (LLMError, ValidationError, ValueError) as exc:
            logger.warning('answer_fallback reason=%s', str(exc) if type(exc) is ValueError else type(exc).__name__)
            result.update(answer='\n'.join(evidence_line(row, property_names.get(row['property_code']))
                                          for row in rows), answer_mode='template')
            result['warnings'].append('Ответ модели не прошёл проверку или недоступен; показаны данные графа.')
        if result['has_more']:
            result['answer'] += '\nПоказана часть найденных измерений.'
        logger.info('pipeline returned=%s answer_mode=%s duration_ms=%.1f', len(rows), result['answer_mode'],
                    (perf_counter() - start) * 1000)
        return result
