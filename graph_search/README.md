# API поиска

Сервис читает Neo4j и возвращает JSON. Поиск: проверка параметров → Cypher с параметрами → измерения с условиями и источниками. Загрузчики работают отдельно; RAG вызывает эти же HTTP-адреса.

## Запуск

Из корня проекта, после импорта обоих наборов данных:

```bash
docker compose up -d --build --wait --wait-timeout 180 graph_search
curl http://localhost:8000/health
```

Для разработки без контейнера API (Neo4j уже запущена):

```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn graph_search.main:app --reload --no-access-log
```

Пароль и настройки подключения берутся из текущего `.env` или окружения. В Compose API использует `bolt://neo4j:7687`, при локальном запуске — адрес из `.env`. До завершения импортов `/health`, `/properties` и `/measurements` возвращают 503. Порт 8000 опубликован только на localhost.

## Запросы

| Адрес | Результат |
|---|---|
| `GET /health` | Готовность базы и статусы импортов |
| `GET /properties` | Коды свойств, доступные единицы и число измерений |
| `GET /capabilities` | Схема фильтров, свойства, среды и ограничения для RAG |
| `GET /measurements` | Измерения по фильтрам |

```bash
curl http://localhost:8000/properties
curl -G http://localhost:8000/measurements --data-urlencode 'q=Tween'
curl -G http://localhost:8000/measurements \
  --data-urlencode 'property=cmc' --data-urlencode 'unit=mol/L' \
  --data-urlencode 'value_max=0.001' --data-urlencode 'medium=water' \
  --data-urlencode 'temperature_min=20' --data-urlencode 'temperature_max=30'
```

Фильтры необязательны и объединяются через «И»:

| Параметр | Значение |
|---|---|
| `q` | Подстрока в названии образца, его компонентов, позиции каталога или сообщённом имени лабораторного образца; без учёта регистра |
| `property`, `unit` | Точный код свойства и единица из `/properties` |
| `value_min`, `value_max` | Включительные границы значения; требуют `property` и `unit` |
| `medium` | Точное название среды без учёта регистра |
| `temperature_min`, `temperature_max` | Включительные границы температуры, °C |
| `limit`, `offset` | Размер страницы (1–100, по умолчанию 20) и смещение (от 0) |

Ответ: `{"items": [...], "limit": 20, "offset": 0, "has_more": false, "applied_filters": {...}}`. Одна запись — одно измерение; порядок по ID. Следующая страница: увеличить `offset` на `limit`. Запрос без совпадений возвращает 200 и пустой `items`. `applied_filters` показывает принятые параметры, включая размер страницы.

В записи есть `measurement_uid`, `sample` (может быть `null`), `components`, `sample_name_reported`, `property_code`, `value`, `unit`, `normalization_status`, `is_calculated`, `record_kind`, списки `conditions`, `sources`, `catalog_evidence`, `reported_values` и `source_locator`. `name_matches` объясняет, по какому имени найден результат: `sample`, `component`, `catalog` или `reported_sample`. У каждой связи с каталогом сохранены тип соответствия, указатель источника и ID исходной строки.

Все `Measurement` участвуют в поиске, включая расчётные и записи без признака расчёта. Отбора по качеству или статусу нормализации нет; статусы возвращаются для проверки. `Summary` и `ParameterSet` — отдельные сущности, в выдачу измерений не включены. Единицы не конвертируются. Пропуски не заполняются; отсутствующее значение не проходит заданный числовой фильтр. Все фильтры условий должны выполняться на одном узле `Condition`.

Поиск по названию каталога может вернуть измерение аналога/семейства: проверять `catalog_evidence[].match_type` и `reference_match_type`. Синонимы и сходство молекул здесь не реализованы. Обработку естественного языка выполняет отдельный RAG.

## Валидация и логи

`validation.py` содержит черновые правила: конечные числа, порядок границ, обязательные свойство/единица для диапазона. Проверяется существование кода свойства и указанной для него единицы. Типы и ограничения длины/страницы заданы в `models.py`. Неизвестные параметры отклоняются. Химическую достоверность измерений эти проверки не устанавливают.

Некорректный запрос `?value_max=abc` → HTTP 422:

```json
{"detail":[{"loc":["query","value_max"],"msg":"Ожидается конечное число, например 0.001","type":"float_parsing"}]}
```

Недоступная база → 503 с сообщением. Логи пишутся в stdout/stderr: запуск, остановка, путь, статус и время запроса; для поиска — имена фильтров и число результатов. Значения фильтров и пароль не логируются. Посмотреть: `docker compose logs -f graph_search`; уровень задаётся `LOG_LEVEL` (по умолчанию `INFO`).

## Файлы и проверки

`main.py` — HTTP и логи; `models.py` — форматы; `validation.py` — проверки; `search.py` — подготовка параметров и страницы; `queries.py` — Cypher с комментариями по этапам; `db.py` — подключение. Общие `requirements.txt` и `.dockerignore` находятся в корне. В образ копируются только `graph_search/` и зависимости, без данных и `.env`.

```bash
.venv/bin/python -m unittest discover -s tests -v
NEO4J_SEARCH_INTEGRATION=1 .venv/bin/python -m unittest discover -s tests -p test_live_search.py -v
```

Первая команда проверяет API без базы, вторая — поиск на текущем графе только чтением. Тест импорта `test_live_import.py` включается отдельно и для проверки API не нужен.
