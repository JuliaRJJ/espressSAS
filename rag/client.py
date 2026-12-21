"""The RAG service talks to graph search only through its public HTTP API."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler

from fastapi import HTTPException


class GraphSearch:
    def __init__(self):
        self.url = os.getenv('SEARCH_API_URL', 'http://127.0.0.1:8000').rstrip('/')
        self.http = build_opener(ProxyHandler({}))

    def get(self, path, params=None):
        url = self.url + path + ('?' + urlencode(params) if params else '')
        try:
            with self.http.open(url, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            raise HTTPException(503, 'Графовый поиск не готов или отклонил запрос') from exc
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            raise HTTPException(503, 'Сервис графового поиска недоступен') from exc
