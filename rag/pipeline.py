"""Two model calls with a validated, read-only graph search between them."""
import json
import logging
from time import perf_counter

from pydantic import ValidationError

from llm.client import LLMError, Ollama
from llm.prompts import PLAN_PROMPT
from .context import introduction, profile_fact
from .intents import align_filters, direct_plan, DOI
from llm.schemas import SearchPlan, validate_clarification, validate_filters
from graph_search.models import SearchPage, SearchParams

logger = logging.getLogger('rag')
MAX_RESULTS = 10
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
                   if p['code'] in ('CMC', 'IFT_oil_water', 'AW_ST_CMC')]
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
    def __init__(self, search, llm=None):
        self.llm = llm or Ollama()
        self.search = search

    def plan(self, question, capabilities):
        schema = SearchPlan.model_json_schema()
        messages = [
            {'role': 'system', 'content': PLAN_PROMPT + '\nCapabilities: ' +
             json.dumps({'properties': {p['code']: p['units'] for p in capabilities['properties']},
                         'media': capabilities['media']}, ensure_ascii=False) +
             '\nJSON Schema: ' + json.dumps(schema, ensure_ascii=False)},
            {'role': 'user', 'content': question},
        ]
        # One bounded repair for malformed JSON or filters that fail grounding checks.
        for attempt in range(2):
            raw = self.llm.chat(messages, schema)
            try:
                plan = SearchPlan.model_validate_json(raw)
                if plan.action == 'search':
                    align_filters(plan, question, capabilities)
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
        capabilities = self.search.capabilities()
        doi = DOI.search(question)
        direct = direct_plan(question)
        if doi and not direct:
            question = (question[:doi.start()] + question[doi.end():]).strip()
        plan = direct or self.plan(question, capabilities)
        result = {'status': 'clarification', 'answer': plan.clarification or '', 'plan': plan.model_dump(),
                  'filters': {}, 'items': [], 'has_more': False, 'warnings': [], 'answer_mode': 'none'}
        if plan.action == 'clarify':
            return result
        filters = plan.filters.model_dump(exclude_none=True)
        filters['limit'] = min(filters['limit'], MAX_RESULTS)
        if doi:
            filters['source'] = doi.group().rstrip('.,')
        if plan.intent != 'measurements':
            filters['distinct_samples'] = True
        params = SearchParams.model_validate(filters)
        query_started = perf_counter()
        raw_page = self.search.measurements(params, summary=True)
        page = SearchPage.model_validate(raw_page).model_dump(mode='json')
        result['summary'] = raw_page.get('summary', {})
        logger.info('retrieval intent=%s matches=%s samples=%s duration_ms=%.1f', plan.intent,
                    result['summary'].get('total'), result['summary'].get('samples'),
                    (perf_counter()-query_started)*1000)
        result['suggestions'] = []
        result.update(status='answered', filters=page['applied_filters'], items=page['items'], has_more=page['has_more'])
        if plan.filters.limit > MAX_RESULTS:
            result['warnings'].append(f'За один запрос в ответ включается не более {MAX_RESULTS} измерений.')
        rows = page['items']
        focus = ''
        if plan.intent in ('profile', 'compound', 'properties', 'sources'):
            candidates = result['summary'].get('candidates', [])
            ids = [row['sample']['uid'] for row in rows if row['sample']]
            if not rows and params.q:
                ids = [s['uid'] for s in candidates[:params.limit]]
            profiles = {uid: self.search.profile(uid) for uid in ids}
            result['summary']['profiles'] = profiles
            if len(profiles) == 1:
                focus = profile_fact(next(iter(profiles.values())), question, plan.intent)
            if profiles and not rows and not any((params.property, params.medium, params.unit,
                                                   params.temperature_min is not None, params.temperature_max is not None)):
                result.update(status='answered', answer=focus or 'Образец найден. Привязанных измерений пока нет.',
                              answer_mode='template')
                return result
        if not rows:
            if params.q and result['summary'].get('candidates'):
                result['warnings'].append('Название найдено. Откройте карточку, чтобы проверить другие свойства и условия.')
            result.update(status='empty', answer='По указанным условиям измерения не найдены.', answer_mode='template')
            return result
        property_names = {p['code']: p.get('name') or p['code'] for p in capabilities['properties']}
        result['answer'] = '\n'.join(evidence_line(row, property_names.get(row['property_code'])) for row in rows)
        sample = next((r['sample'] for r in rows if r['sample']), None)
        if sample:
            result['suggestions'] = [f"Какие свойства известны для {sample['name']}?",
                                     f"Покажи источники для {sample['name']}"]
        try:
            result['introduction'] = introduction(self.llm, question, rows, result['summary'], filters)
            result['answer_mode'] = 'llm'
        except (LLMError, ValueError):
            result.update(answer_mode='template', introduction=f'Показываю измерения из базы ({len(rows)}).')
            result['warnings'].append('Вступление модели недоступно. Данные и источники получены из графа.')
        if focus:
            result['introduction'] = focus + '\n' + result['introduction']
            result['answer'] = focus + '\n' + result['answer']
        if result['has_more']:
            result['answer'] += '\nПоказана часть найденных измерений.'
        logger.info('pipeline returned=%s answer_mode=%s duration_ms=%.1f', len(rows), result['answer_mode'],
                    (perf_counter() - start) * 1000)
        return result
