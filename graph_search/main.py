"""HTTP routes and lifecycle. Start: uvicorn graph_search.main:app."""
from contextlib import asynccontextmanager
import logging
import os
from time import perf_counter
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from neo4j.exceptions import Neo4jError, ServiceUnavailable, SessionExpired

from .db import GraphStore
from .models import SearchPage, SearchParams
from .queries import MEDIA
from .search import PROPERTIES, health, measurements, require_ready
from .validation import validate_search, validation_error

logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(),
                    format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger('search_api')


@asynccontextmanager
async def lifespan(app):
    app.state.db = GraphStore()
    logger.info('api_started')
    try:
        yield
    finally:
        app.state.db.close()
        logger.info('api_stopped')


app = FastAPI(title='SAS Search API', version='0.1.0', lifespan=lifespan,
              description='Поиск измерений в Neo4j. Все виды измерений включены.')
app.add_exception_handler(RequestValidationError, validation_error)


@app.middleware('http')
async def log_request(request: Request, call_next):
    start = perf_counter()
    response = await call_next(request)
    logger.info('request method=%s path=%s status=%s duration_ms=%.1f',
                request.method, request.url.path, response.status_code,
                (perf_counter() - start) * 1000)
    return response


async def database_error(request: Request, exc):
    logger.exception('database_error path=%s', request.url.path)
    return JSONResponse(status_code=503, content={
        'detail': 'База данных недоступна или запрос не выполнен. Повторите позже.',
    })


for error in (Neo4jError, ServiceUnavailable, SessionExpired):
    app.add_exception_handler(error, database_error)


def get_db(request: Request):
    return request.app.state.db


@app.get('/health')
def get_health(db=Depends(get_db)):
    result = health(db)
    return JSONResponse(status_code=200 if result['status'] == 'ready' else 503,
                        content=result)


@app.get('/properties')
def get_properties(db=Depends(get_db)):
    require_ready(db)
    return {'items': db.read(PROPERTIES)}


@app.get('/measurements', response_model=SearchPage)
def get_measurements(params: Annotated[SearchParams, Query()], db=Depends(get_db)):
    validate_search(params)
    require_ready(db)
    if params.property:
        validate_search(params, db.read(PROPERTIES))
    result = measurements(db, params)
    logger.info('search fields=%s returned=%s has_more=%s',
                list(params.model_dump(exclude_none=True, exclude={'limit', 'offset'})),
                len(result['items']), result['has_more'])
    return result


@app.get('/capabilities')
def get_capabilities(db=Depends(get_db)):
    require_ready(db)
    return {'filters': SearchParams.model_json_schema(),
            'properties': db.read(PROPERTIES),
            'media': [r['medium'] for r in db.read(MEDIA)],
            'range_bounds': 'inclusive', 'name_search': 'case_insensitive_substring',
            'calculated_values': 'included',
            'unsupported': ['multiple_properties', 'aggregates', 'structure_similarity',
                            'unit_conversion', 'document_search']}
