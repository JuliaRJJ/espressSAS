"""Graph search and response pagination, independent of LLMs."""
import logging

from fastapi import HTTPException

from . import queries
from .names import resolve, variants
from .models import SearchParams
from .validation import validate_search
from .queries import MEDIA, IMPORT_STATUS, MEASUREMENTS, PROPERTIES, REQUIRED_IMPORTS


def health(db):
    imports = db.read(IMPORT_STATUS)
    states = {row['uid']: row['status'] for row in imports}
    ready = all(states.get(uid) == 'complete' for uid in REQUIRED_IMPORTS)
    return {'status': 'ready' if ready else 'not_ready', 'imports': imports}


def require_ready(db):
    if health(db)['status'] != 'ready':
        raise HTTPException(503, detail='Импорты не завершены; поиск пока недоступен')


def measurements(db, params: SearchParams, summary=False):
    parameters = params.model_dump(exclude={'limit'})
    for field in ('q', 'medium'):
        if parameters[field] is not None:
            parameters[field] = parameters[field].lower()
    candidates = resolve(db, params.q)
    parameters.update(ids=[s['uid'] for s in candidates], exact=any(s['hit'] for s in candidates),
                      variants=variants(params.q) if params.q else [], fetch=params.limit + 1)
    rows = db.read(queries.SAMPLES if params.distinct_samples else MEASUREMENTS, parameters)
    applied = params.model_dump(exclude_none=True)
    if not params.distinct_samples:
        applied.pop('distinct_samples')
    result = {'items': rows[:params.limit], 'limit': params.limit,
            'offset': params.offset, 'has_more': len(rows) > params.limit,
            'applied_filters': applied}
    if summary:
        counts = db.read(queries.COUNTS, parameters)
        by_id = {r['uid']: r['n'] for r in counts if r['uid']}
        visible = {(r['sample'] or {}).get('uid') for r in result['items']}
        totals = db.read("""
            MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m)
            WHERE s.uid IN $visible RETURN s.uid AS uid, count(DISTINCT m) AS n
        """, {'visible': list(visible - {None})}) if visible else []
        result['summary'] = dict(totals={r['uid']: r['n'] for r in totals}, total=sum(r['n'] for r in counts), samples=len(by_id),
            matching={k:v for k,v in by_id.items() if k in visible},
            candidates=candidates[:10], candidate_count=len(candidates))
    return result


class GraphSearch:
    """Shared validation and graph access for RAG and HTTP routes."""

    def __init__(self, db):
        self.db = db

    def require_ready(self):
        require_ready(self.db)

    def properties(self):
        self.require_ready()
        return self.db.read(PROPERTIES)

    def measurements(self, params: SearchParams, summary=False):
        validate_search(params)
        self.require_ready()
        if params.property:
            validate_search(params, self.db.read(PROPERTIES))
        result = measurements(self.db, params, summary)
        logging.getLogger('app.search').info(
            'search fields=%s returned=%s has_more=%s',
            list(params.model_dump(exclude_none=True, exclude={'limit', 'offset'})),
            len(result['items']), result['has_more'])
        return result

    def capabilities(self):
        return {
            'filters': SearchParams.model_json_schema(),
            'properties': self.properties(),
            'media': [r['medium'] for r in self.db.read(MEDIA)],
            'range_bounds': 'inclusive', 'name_search': 'exact_alias_then_substring',
            'calculated_values': 'included',
            'unsupported': ['multiple_properties', 'aggregates', 'structure_similarity',
                            'unit_conversion', 'document_search'],
        }

    def profile(self, uid):
        self.require_ready()
        rows = self.db.read(queries.SAMPLE_INFO, {'id': uid})
        if not rows:
            raise HTTPException(404, 'Образец не найден')
        data = rows[0]
        data['properties'] = self.db.read(queries.SAMPLE_PROPERTIES, {'id': uid})
        data['sources'] = self.db.read(queries.SAMPLE_SOURCES, {'id': uid})
        return data
