"""Web form, RAG and graph search in a single FastAPI process."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal
from uuid import uuid4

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
from .research import Research

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("app")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    context: str | None = Field(default=None, max_length=64)
    question: str = Field(min_length=1, max_length=2000)


class ResearchAnswer(BaseModel):
    research: Literal[True]
    status: Literal["answered", "empty"]
    answer: str
    answer_mode: Literal["template"]
    context: str
    plan: dict
    filters: dict
    summary: dict
    items: list[dict]
    notes: list[dict]
    predictions: list[dict]
    routes: dict
    has_more: bool
    warnings: list[str]


class Answer(BaseModel):
    status: Literal["answered", "empty", "clarification"]
    answer: str
    introduction: str = ""
    summary: dict = {}
    suggestions: list[str] = []
    context: str | None = None
    plan: SearchPlan
    filters: dict
    items: list[dict]
    has_more: bool
    warnings: list[str]
    answer_mode: Literal["llm", "template", "none"]


@asynccontextmanager
async def lifespan(app):
    db = GraphStore()
    try:
        app.state.search = GraphSearch(db)
        app.state.pipeline = Pipeline(search=app.state.search)
        app.state.research = Research(db)
        app.state.study_lock = Lock()
        app.state.lock = Lock()
        yield
    finally:
        db.close()


app = FastAPI(title="SAS RAG", version="0.1.0", lifespan=lifespan)
app.include_router(router)
app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
app.add_exception_handler(RequestValidationError, validation_error)


async def database_error(request: Request, exc):
    logger.exception("database_error path=%s", request.url.path)
    return JSONResponse(
        status_code=503,
        content={
            "detail": "База данных недоступна или запрос не выполнен. Повторите позже.",
        },
    )


for error in (Neo4jError, ServiceUnavailable, SessionExpired):
    app.add_exception_handler(error, database_error)


@app.middleware("http")
async def log_request(request: Request, call_next):
    start = perf_counter()
    request_id = uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request id=%s path=%s status=%s duration_ms=%.1f",
        request_id,
        request.scope.get("route").path
        if request.scope.get("route")
        else request.url.path,
        response.status_code,
        (perf_counter() - start) * 1000,
    )
    return response


@app.get("/")
def form():
    return FileResponse(ROOT / "web/index.html")


@app.get("/health")
def health(request: Request):
    pipeline = request.app.state.pipeline
    pipeline.search.require_ready()
    try:
        if not pipeline.llm.available():
            raise HTTPException(
                503, "Модель не найдена в Ollama; проверьте OLLAMA_MODEL"
            )
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"status": "ready", "model": pipeline.llm.model}


@app.post("/ask", response_model=Answer | ResearchAnswer)
def ask(body: Question, request: Request):
    return retrieve(body, request, True)


def retrieve(body, request, narrate):
    research = request.app.state.research
    try:
        with request.app.state.study_lock:
            result = research.search(body.question, body.context)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if result is not None:
        return ResearchAnswer.model_validate(result)
    if not request.app.state.lock.acquire(blocking=False):
        raise HTTPException(429, "Модель ещё обрабатывает запрос. Повторите позже.")
    try:
        result = (
            request.app.state.pipeline.run(body.question)
            if narrate
            else request.app.state.pipeline.run(body.question, narrate=False)
        )
        ids = list(
            dict.fromkeys(
                r["sample"]["uid"] for r in result["items"] if r.get("sample")
            )
        )
        if ids:
            with request.app.state.study_lock:
                result["context"] = research.remember({"names": []}, ids)
        return result
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        request.app.state.lock.release()


@app.get("/samples/{uid}/routes")
def sample_routes(uid: str, request: Request):
    study = request.app.state.research
    s = study.samples.get(uid)
    return [study.routes[i] for i in s["routes"]] if s else []


@app.get("/research/{token}/xlsx")
def export_study(token: str, request: Request):
    from graph_search.export import study_workbook

    data = request.app.state.research.exports.get(token)
    if not data:
        raise HTTPException(404, "Повторите поиск для экспорта.")
    return study_workbook(*data[:2], data[4])


@app.post("/research/{token}/explain")
def explain(token: str, request: Request):
    """Ollama selects only verified facts, no generated numerical values."""
    import json

    data = request.app.state.research.exports.get(token)
    if not data:
        raise HTTPException(404, "Повторите поиск для пояснения.")
    groups, _, lead, notes, _ = data
    choices = list(notes)
    if groups:
        first = groups[0]
        if first["stats"] and len(first["stats"]) == 1:
            a = first["stats"][0]
            choices.append(
                f"В первой позиции ({first['name']}) диапазон {a['code']} от {a['min']:g} до {a['max']:g} {a['unit']}."
            )
        if first["routes"]:
            choices.append("Для первой позиции доступны источники маршрутов синтеза.")
    choices.append(
        "Для проверки откройте подробности и сравните условия в исходных записях."
    )
    if not request.app.state.lock.acquire(blocking=False):
        raise HTTPException(429, "Модель занята. Повторите позже.")
    try:
        schema = {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "enum": list(range(len(choices)))}
            },
            "required": ["index"],
            "additionalProperties": False,
        }
        text = (
            lead
            + " Выбери индекс самой полезной оговорки для исследователя. "
            + json.dumps(dict(enumerate(choices)), ensure_ascii=False)
        )
        result = json.loads(
            request.app.state.pipeline.llm.chat(
                [{"role": "user", "content": text}], schema
            )
        )
        return {"answer": lead + " " + choices[result["index"]]}
    except (LLMError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(
            503, "Пояснение модели недоступно. Данные поиска сохранены."
        ) from exc
    finally:
        request.app.state.lock.release()


@app.post("/query")
def query(body: Question, request: Request):
    import json
    from fastapi.responses import StreamingResponse
    from .narrative import packet, narrative

    state = request.app.state
    try:
        import re

        if re.search(
            r"самый эффективн|самый лучший|наиболее эффективн", body.question, re.I
        ) and not re.search("мфн|ккм|стабильн|совместим", body.question, re.I):
            raise HTTPException(
                422,
                "Выберите критерий эффективности. Можно сравнить МФН, ККМ или совместимость с водой.",
            )
        result = retrieve(body, request, False)
    except HTTPException as error:
        if error.status_code != 422:
            raise
        result = dict(
            status="clarification",
            answer=error.detail,
            summary={},
            filters={},
            items=[],
            warnings=[],
            plan={},
            context=body.context,
        )
    if isinstance(result, BaseModel):
        result = result.model_dump()

    def line(obj):
        return json.dumps(obj, ensure_ascii=False) + "\n"

    def events():
        yield line({"result": result})
        try:
            facts, actions = packet(body.question, result, state.research)
            if not state.lock.acquire(timeout=15):
                yield line({"unavailable": True})
                return
            try:
                for event in narrative(state.pipeline.llm, facts, actions):
                    yield line(event)
            finally:
                state.lock.release()
        except Exception:
            logger.exception("Narrative generation failed")
            yield line({"unavailable": True})

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@app.get("/samples/{uid}/related")
def related_samples(uid: str, request: Request):
    return request.app.state.search.db.read(
        """
    MATCH (s:Sample {uid:$uid})-[:HAS_COMPONENT]->(c)<-[:HAS_COMPONENT]-(other:Sample)
    WHERE s<>other RETURN DISTINCT other.uid AS uid,other.name AS name,c.name AS component ORDER BY name
    """,
        {"uid": uid},
    )


@app.get("/chemistry/{uid}")
def structure_info(uid: str, request: Request):
    from graph_search.chemistry import evidence

    return evidence(request.app.state.research, uid)


@app.get("/samples/{uid}/similar")
def similar(uid: str, request: Request):
    from graph_search.chemistry import similarity

    samples = request.app.state.research.samples
    if uid not in samples:
        raise HTTPException(404, "Образец не найден")
    return [
        dict(**samples[i], similarity=score)
        for i, score in list(similarity(samples, uid).items())[:10]
    ]


@app.get("/measurements/{uid}/details")
def record_details(uid: str, request: Request):
    rows = request.app.state.search.db.read(
        """
    MATCH (m {uid:$uid}) WHERE m:Measurement OR m:Summary OR m:ParameterSet
    RETURN properties(m) AS measurement,
    [(m)-[:HAS_CONDITION]->(c)|properties(c)] AS conditions,
    [(m)-[:HAS_REPORTED_VALUE]->(v)|properties(v)] AS reported,
    [(m)-[:REPORTED_IN]->(s)|properties(s)] AS sources,
    [(s:Sample)-[:HAS_MEASUREMENT]->(m)|properties(s)] AS samples,
    [(m)<-[:HAS_MEASUREMENT]-(:Sample)-[r:HAS_COMPONENT]->(c)|c{.uid,.name,.formula,.cas,.canonical_smiles,.inchikey,fraction:r.fraction,fraction_kind:r.fraction_kind}] AS components,
    [(e:CatalogEntry)-[r:HAS_EVIDENCE]->(m)|e{.name,.uid,match:r.match_type,reference_match_type:r.reference_match_type,source_url:r.source_url,source_locator:r.source_locator,raw_record_uid:r.raw_record_uid}] AS catalog
    """,
        {"uid": uid},
    )
    if not rows:
        raise HTTPException(404, "Измерение не найдено")
    return rows[0]
