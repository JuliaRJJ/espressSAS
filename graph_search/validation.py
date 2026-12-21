"""Draft request checks. Chemical validity rules will be agreed separately."""
import logging

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .models import SearchParams

logger = logging.getLogger('search_api')


def fail(field, message, error_type='invalid_parameter'):
    logger.warning('validation_failed field=%s type=%s', field, error_type)
    raise HTTPException(422, detail=[{
        'loc': ['query', field], 'msg': message, 'type': error_type,
    }])


def validate_search(params: SearchParams, properties=None):
    for lower, upper in (('value_min', 'value_max'),
                         ('temperature_min', 'temperature_max')):
        lo, hi = getattr(params, lower), getattr(params, upper)
        if lo is not None and hi is not None and lo > hi:
            fail(lower, f'{lower} не должен превышать {upper}', 'invalid_range')
    if params.value_min is not None or params.value_max is not None:
        for field in ('property', 'unit'):
            if getattr(params, field) is None:
                fail(field, 'Для диапазона значений нужны property и unit', 'missing_filter')
    if properties is not None and params.property:
        prop = next((p for p in properties if p['code'] == params.property), None)
        if prop is None:
            fail('property', 'Неизвестное свойство; доступные коды: GET /properties', 'unknown_property')
        if params.unit and params.unit not in prop['units']:
            fail('unit', 'Такая единица отсутствует у выбранного свойства', 'unknown_unit')


async def validation_error(request: Request, exc: RequestValidationError):
    """Keep the standard 422 envelope, without echoing user input in errors/logs."""
    messages = {
        'float_parsing': 'Ожидается конечное число, например 0.001',
        'finite_number': 'Ожидается конечное число, например 0.001',
        'int_parsing': 'Ожидается целое число',
        'int_from_float': 'Ожидается целое число',
        'extra_forbidden': 'Неизвестный параметр',
        'greater_than_equal': 'Значение меньше допустимого минимума',
        'less_than_equal': 'Значение больше допустимого максимума',
        'string_too_short': 'Параметр не должен быть пустым',
        'string_too_long': 'Параметр слишком длинный',
    }
    errors = [{'loc': list(e['loc']), 'msg': messages.get(e['type'], e['msg']),
               'type': e['type']} for e in exc.errors()]
    logger.warning('validation_failed path=%s fields=%s', request.url.path,
                   [e['loc'] for e in errors])
    return JSONResponse(status_code=422, content={'detail': errors})
