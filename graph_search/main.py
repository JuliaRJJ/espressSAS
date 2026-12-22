"""Public search endpoints served by the main FastAPI application."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from fastapi import HTTPException, Response
from . import queries
from .export import workbook
from .models import SearchPage, SearchParams
from .search import GraphSearch, health

router = APIRouter(tags=['search'])


def get_search(request: Request):
    return request.app.state.search


Search = Annotated[GraphSearch, Depends(get_search)]


@router.get('/search/health')
def get_health(search: Search):
    result = health(search.db)
    return JSONResponse(status_code=200 if result['status'] == 'ready' else 503,
                        content=result)


@router.get('/properties')
def get_properties(search: Search):
    return {'items': search.properties()}


@router.get('/measurements', response_model=SearchPage)
def get_measurements(params: Annotated[SearchParams, Query()], search: Search):
    return search.measurements(params)


@router.get('/capabilities')
def get_capabilities(search: Search):
    return search.capabilities()


@router.get('/explore')
def explore(params: Annotated[SearchParams, Query()], search: Search):
    return search.measurements(params, summary=True)


@router.get('/samples')
def samples(params: Annotated[SearchParams, Query()], search: Search):
    return search.measurements(params.model_copy(update={'distinct_samples': True}), summary=True)


def first(rows):
    if not rows:
        raise HTTPException(404, 'Запись не найдена')
    return rows[0]


@router.get('/samples/{uid}')
def sample(uid: str, search: Search):
    return search.profile(uid)


@router.get('/samples/{uid}/measurements')
def sample_page(uid: str, params: Annotated[SearchParams, Query()], search: Search):
    return search.measurements(params.model_copy(update={'sample': uid, 'distinct_samples': False}), summary=True)


@router.get('/samples/{uid}/properties')
def sample_properties(uid: str, search: Search):
    search.require_ready()
    return search.db.read(queries.SAMPLE_PROPERTIES, {'id': uid})


@router.get('/samples/{uid}/sources')
def sample_sources(uid: str, search: Search):
    search.require_ready()
    return search.db.read(queries.SAMPLE_SOURCES, {'id': uid})


@router.get('/sources/{uid}/samples')
def related(uid: str, search: Search, offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100)):
    search.require_ready()
    return search.db.read(queries.RELATED, {'id': uid, 'offset': offset, 'limit': limit})


@router.get('/measurements/{uid}')
def measurement(uid: str, search: Search):
    return first(search.measurements(SearchParams(uid=uid))['items'])


@router.get('/compounds/{uid}')
def compound(uid: str, search: Search):
    search.require_ready()
    data = first(search.db.read('MATCH (c:Compound {uid:$id}) RETURN properties(c) AS data',
                                {'id': uid}))['data']
    data.pop('fingerprint_base64', None)
    return data


@router.get('/compounds/{uid}/structure.png')
def structure(uid: str, search: Search):
    from io import BytesIO
    from rdkit import Chem
    from rdkit.Chem import Draw
    smiles = compound(uid, search).get('canonical_smiles')
    molecule = Chem.MolFromSmiles(smiles) if smiles else None
    if not molecule or not molecule.GetNumAtoms():
        raise HTTPException(404, 'Структура недоступна')
    buf = BytesIO()
    Draw.MolToImage(molecule, size=(760, 320)).save(buf, format='PNG')
    return Response(buf.getvalue(), media_type='image/png', headers={'Cache-Control': 'private,max-age=3600'})


@router.get('/export')
def export_page(params: Annotated[SearchParams, Query()], search: Search):
    return workbook(search.measurements(params)['items'])
