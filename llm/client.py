"""Small Ollama HTTP client; independent of FastAPI and Neo4j."""
import json
import logging
import os
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

logger = logging.getLogger('rag')


class LLMError(Exception):
    pass


class Ollama:
    def __init__(self):
        self.url = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
        self.model = os.getenv('OLLAMA_MODEL', 'qwen3.5:9b')
        self.timeout = float(os.getenv('LLM_TIMEOUT', '180'))
        self.context = int(os.getenv('OLLAMA_CONTEXT', '8192'))
        self.http = build_opener(ProxyHandler({}))

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        request = Request(self.url + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            with self.http.open(request, timeout=self.timeout if body else 5) as response:
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            logger.warning('ollama_request_failed type=%s', type(exc).__name__)
            raise LLMError('Ollama недоступна или вернула некорректный ответ') from exc

    def available(self):
        return any(m.get('name') == self.model for m in self.request('/api/tags').get('models', []))

    def chat(self, messages, schema):
        start = perf_counter()
        result = self.request('/api/chat', {
            'model': self.model, 'messages': messages, 'format': schema,
            'stream': False, 'think': False, 'keep_alive': '5m',
            'options': {'temperature': 0, 'num_ctx': self.context, 'num_predict': 1024},
        })
        logger.info('llm model=%s duration_ms=%.1f tokens=%s', self.model,
                    (perf_counter() - start) * 1000, result.get('eval_count'))
        if result.get('done_reason') == 'length' or not result.get('message', {}).get('content'):
            raise LLMError('Модель не завершила ответ; сократите запрос')
        return result['message']['content']

    def stream(self, messages, schema):
        """Read structured Ollama output without buffering an entire answer."""
        body = json.dumps(dict(model=self.model, messages=messages, format=schema,
                              think=False, stream=True, options=dict(num_ctx=self.context,
                              num_predict=1400, temperature=0.25))).encode()
        req = Request(self.url+'/api/chat', data=body,headers={'Content-Type':'application/json'})
        try:
            with self.http.open(req, timeout=self.timeout) as response:
                for line in response:
                    packet=json.loads(line)
                    if packet.get('error'):
                        raise LLMError('Ошибка генерации')
                    yield packet.get('message',{}).get('content','')
                    if packet.get('done'):
                        return
        except (OSError,ValueError) as exc:
            raise LLMError('Модель недоступна') from exc
