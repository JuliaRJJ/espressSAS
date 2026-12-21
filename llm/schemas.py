"""Edit these contracts to change the JSON expected from the model."""
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class Filters(Contract):
    # Required nullable fields make omissions visible instead of supplying hidden defaults.
    q: str | None = Field(description='Необязательный фильтр по явно названному веществу/продукту. Без названия ищем по всем веществам: null. Не свойство и не число результатов.', min_length=1, max_length=200)
    property: str | None = Field(description='Код одного свойства из capabilities, например cmc для ККМ; иначе null.')
    unit: str | None = Field(description='Явно указанная единица значения, например mol/L; без преобразования; иначе null.')
    value_min: float | None = Field(description='Нижняя включительная граница значения свойства; иначе null.')
    value_max: float | None = Field(description='Верхняя включительная граница: не выше 0,001 mol/L означает 0.001; иначе null.')
    medium: str | None = Field(description='Только отдельно заданная среда из capabilities, например water для «в воде»; иначе null. «Нефть–вода» в названии свойства не задаёт medium.')
    temperature_min: float | None = Field(description='Нижняя граница температуры, °C; иначе null.')
    temperature_max: float | None = Field(description='Верхняя граница температуры, °C; иначе null.')
    limit: int = Field(description='Число результатов: по умолчанию 3, слово три означает 3.', ge=1, le=100)


class SearchPlan(Contract):
    action: Literal['search', 'clarify']
    filters: Filters | None
    clarification: str | None
    reason: Literal['missing_threshold', 'missing_unit', 'ambiguous_property', 'multiple_properties',
                    'unsupported_condition', 'synthesis', 'unsupported_operation', 'invalid_request'] | None

    @model_validator(mode='after')
    def consistent_action(self):
        if self.action == 'search' and (self.filters is None or self.clarification is not None or self.reason is not None):
            raise ValueError('search требует filters, clarification=null и reason=null')
        if self.action == 'clarify' and (not self.clarification or self.filters is not None or self.reason is None):
            raise ValueError('clarify требует reason, вопрос уточнения и filters=null')
        return self


class EvidenceAnswer(Contract):
    measurement_uid: str
    text: str = Field(min_length=1, max_length=1500)


class AnswerDraft(Contract):
    results: list[EvidenceAnswer] = Field(min_length=1, max_length=5)


def validate_clarification(text: str):
    text = text.casefold()
    if re.search(r'не найден|нет в базе|отсутствует в базе', text):
        raise ValueError('Наличие вещества определяет только поиск; передай незнакомое название в q и action=search')
    if re.search(r'(?:укажите|назовите|указать|назвать)\s+(?:явно\s+)?'
                 r'(?:(?:конкретн\w*|точн\w*)\s+)?(?:названи\w*\s+)?'
                 r'(?:веществ\w*|образ(?:ец|ц\w*)|пав\b|пава\b|продукт\w*|эмульгатор\w*)', text):
        raise ValueError('Название вещества необязательно: q=null ищет по всем веществам. '
                         'Выполни поиск, если остальные условия поддерживаются; иначе уточни только реальное ограничение.')


def validate_filters(filters: Filters, question: str, capabilities: dict):
    """Structural and simple grounding checks, not a proof of semantic correctness."""
    props = {p['code']: p for p in capabilities['properties']}
    if filters.property is not None and filters.property not in props:
        raise ValueError('Неизвестный код свойства')
    if filters.unit and filters.property and filters.unit not in props[filters.property]['units']:
        raise ValueError('Единица не поддерживается для этого свойства')
    if filters.medium and filters.medium.lower() not in [s.lower() for s in capabilities['media']]:
        raise ValueError('Неизвестная среда')
    numeric = [filters.value_min, filters.value_max, filters.temperature_min, filters.temperature_max]
    for lo, hi in ((numeric[0], numeric[1]), (numeric[2], numeric[3])):
        if lo is not None and hi is not None and lo > hi:
            raise ValueError('Нижняя граница превышает верхнюю')
    if any(v is not None for v in numeric[:2]) and (not filters.property or not filters.unit):
        raise ValueError('Для диапазона значений нужны property и unit')
    text = question.casefold()
    if filters.q:
        q = filters.q.casefold()
        if q not in text or q in ('один', 'два', 'три', 'четыре', 'пять', 'ккм', 'вода'):
            raise ValueError('q должно содержать явно названное вещество, а не число или свойство')
        text = text.replace(q, '')  # Digits in product names are not numeric filters.
    text = re.sub(r'(?<=\d)[–—-](?=\d)', ' ', text)
    numbers = [float(s.replace(',', '.')) for s in re.findall(
        r'(?<![\w.])[+-]?\d+(?:[.,]\d+)?(?:e[+-]?\d+)?(?![\w.])', text)]
    matches = lambda a, b: math.isclose(a, b, rel_tol=1e-8, abs_tol=0)
    if any(not any(matches(v, n) for n in numbers) for v in numeric if v is not None):
        raise ValueError('Модель добавила числовое ограничение, которого нет в вопросе')
    # A default page size must not accidentally "explain" a lost property threshold.
    explicit_count = re.search(rf'(?<!\w){filters.limit}\s+(?:измерен|результат|запис|пример)', text)
    accounted = numeric + ([filters.limit] if explicit_count else [])
    if any(not any(matches(n, v) for v in accounted if v is not None) for n in numbers):
        raise ValueError('Не все числа вопроса учтены в фильтрах; требуется уточнение')
