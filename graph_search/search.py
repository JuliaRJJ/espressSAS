"""Graph search and response pagination, independent of LLMs."""
from fastapi import HTTPException

from .models import SearchParams
from .queries import IMPORT_STATUS, MEASUREMENTS, PROPERTIES, REQUIRED_IMPORTS


def health(db):
    imports = db.read(IMPORT_STATUS)
    states = {row['uid']: row['status'] for row in imports}
    ready = all(states.get(uid) == 'complete' for uid in REQUIRED_IMPORTS)
    return {'status': 'ready' if ready else 'not_ready', 'imports': imports}


def require_ready(db):
    if health(db)['status'] != 'ready':
        raise HTTPException(503, detail='Импорты не завершены; поиск пока недоступен')


def measurements(db, params: SearchParams):
    parameters = params.model_dump(exclude={'limit'})
    for field in ('q', 'medium'):
        if parameters[field] is not None:
            parameters[field] = parameters[field].lower()
    rows = db.read(MEASUREMENTS, {**parameters, 'fetch': params.limit + 1})
    return {'items': rows[:params.limit], 'limit': params.limit,
            'offset': params.offset, 'has_more': len(rows) > params.limit,
            'applied_filters': params.model_dump(exclude_none=True)}
