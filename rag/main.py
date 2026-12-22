"""Web form, RAG and graph search in a single FastAPI process."""
from contextlib import asynccontextmanager
import logging
import os
from uuid import uuid4
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from neo4j.exceptions import Neo4jError, ServiceUnavailable, SessionExpired
from pydantic import BaseModel, ConfigDict, Field

from graph_search.db import GraphStore
from graph_search.main import router
from graph_search.search import GraphSearch
from graph_search.validation import validation_error
from llm.client import LLMError
from llm.schemas import SearchPlan
from .pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', override=False)
logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(),
                    format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger('app')


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)


class Answer(BaseModel):
    status: Literal['answered', 'empty', 'clarification']
    answer: str
    introduction: str = ""
    summary: dict = {}
    suggestions: list[str] = []
    plan: SearchPlan
    filters: dict
    items: list[dict]
    has_more: bool
    warnings: list[str]
    answer_mode: Literal['llm', 'template', 'none']


@asynccontextmanager
async def lifespan(app):
    db = GraphStore()
    try:
        app.state.search = GraphSearch(db)
        app.state.pipeline = Pipeline(search=app.state.search)
        app.state.lock = Lock()
        yield
    finally:
        db.close()


app = FastAPI(title='SAS RAG', version='0.1.0', lifespan=lifespan)
app.include_router(router)
app.mount('/web', StaticFiles(directory=ROOT / 'web'), name='web')
app.add_exception_handler(RequestValidationError, validation_error)


async def database_error(request: Request, exc):
    logger.exception('database_error path=%s', request.url.path)
    return JSONResponse(status_code=503, content={
        'detail': 'База данных недоступна или запрос не выполнен. Повторите позже.',
    })


for error in (Neo4jError, ServiceUnavailable, SessionExpired):
    app.add_exception_handler(error, database_error)


@app.middleware('http')
async def log_request(request: Request, call_next):
    start = perf_counter()
    request_id = uuid4().hex[:12]
    response = await call_next(request)
    response.headers['X-Request-ID'] = request_id
    logger.info('request id=%s path=%s status=%s duration_ms=%.1f', request_id, request.url.path,
                response.status_code, (perf_counter() - start) * 1000)
    return response


@app.get('/')
def form():
    return FileResponse(ROOT / 'web/index.html')


@app.get('/health')
def health(request: Request):
    pipeline = request.app.state.pipeline
    pipeline.search.require_ready()
    try:
        if not pipeline.llm.available():
            raise HTTPException(503, 'Модель не найдена в Ollama; проверьте OLLAMA_MODEL')
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {'status': 'ready', 'model': pipeline.llm.model}


@app.post('/ask', response_model=Answer)
def ask(body: Question, request: Request):
    if not request.app.state.lock.acquire(blocking=False):
        raise HTTPException(429, 'Предыдущий запрос ещё обрабатывается; повторите позже')
    try:
        return request.app.state.pipeline.run(body.question)
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        request.app.state.lock.release()
