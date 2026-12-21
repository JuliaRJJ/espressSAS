"""Local web form and /ask. Ollama stays on the Mac; graph search is separate."""
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from llm.client import LLMError
from llm.schemas import SearchPlan
from .pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', override=False)
logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(),
                    format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger('rag')


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)


class Answer(BaseModel):
    status: Literal['answered', 'empty', 'clarification']
    answer: str
    plan: SearchPlan
    filters: dict
    items: list[dict]
    has_more: bool
    warnings: list[str]
    answer_mode: Literal['llm', 'template', 'none']


@asynccontextmanager
async def lifespan(app):
    app.state.pipeline = Pipeline()
    app.state.lock = Lock()
    logger.info('rag_started')
    yield
    logger.info('rag_stopped')


app = FastAPI(title='SAS RAG', version='0.1.0', lifespan=lifespan)


@app.middleware('http')
async def log_request(request: Request, call_next):
    start = perf_counter()
    response = await call_next(request)
    logger.info('request path=%s status=%s duration_ms=%.1f', request.url.path,
                response.status_code, (perf_counter() - start) * 1000)
    return response


@app.get('/')
def form():
    return FileResponse(ROOT / 'web/index.html')


@app.get('/health')
def health(request: Request):
    pipeline = request.app.state.pipeline
    pipeline.search.get('/health')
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
