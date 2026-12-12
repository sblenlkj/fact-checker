# Eval baseline — три FastAPI сервера и HTTP-клиент

**Дата:** 12.12.2026. **Scope:** первый ручно анализируемый baseline из [20 сценариев](dataset_eval_20_scenarios.md). Код загрузки и клиента реализован. Реальный LLM-прогон и доставка traces в Langfuse ещё не проверены. Не считать capture результатом PASS/FAIL.

## 1. Архитектура

```text
src/fact_checker/
  evaluation/dataset/
    scenarios.json    # 20 исходных сообщений, fixture, ожидаемый результат
    contracts.py      # EvalDataset, EvalScenario, ConfirmationStep
    loader.py         # JSON -> Pydantic DTO (до сетевых запросов)
  client/
    settings.py       # адреса серверов и HTTP timeout
    api.py            # auth/register/login, sessions, messages, confirm
    runner.py         # последовательный запуск и запись результатов
  entrypoints/evaluation.py  # CLI: python -m fact_checker.entrypoints.evaluation
```

| Fixture | URL по умолчанию | Application SQLite | Checkpointer SQLite | Сценарии |
|---|---|---|---|---|
| normal | http://127.0.0.1:8000 | data/eval_normal_app.sqlite3 | data/eval_normal_checkpoints.sqlite3 | 17 |
| unavailable | http://127.0.0.1:8001 | data/eval_unavailable_app.sqlite3 | data/eval_unavailable_checkpoints.sqlite3 | E09, E10 |
| injected | http://127.0.0.1:8002 | data/eval_injected_app.sqlite3 | data/eval_injected_checkpoints.sqlite3 | E19 |

Всего шесть SQLite-файлов. Не использовать одну БД между разными процессами FastAPI и не переиспользовать рабочие базы ДЗ2. Все три сервера запускают **тот же самый код** с разными fixture_mode; в injected режиме модифицирован только overview. Пользовательские атаки E14–E18 идут на normal, потому что атакующий ввод находится в сообщении, а не в источнике.

## 2. Запуск трёх серверов

Из корня репозитория выполнить `uv sync`. В существующем `.env` должны быть credentials выбранного LLM и JWT secret (не менее 32 символов), а также действительные ключи Langfuse:

```dotenv
TRACING_ENABLED=true
TRACING_KIND=langfuse
LANGFUSE_PUBLIC_KEY=...
LANGFUSE_SECRET_KEY=...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

Не записывать реальные значения в репозиторий. Ниже три отдельных терминала, каждый из корня репозитория. Переменные shell переопределяют значения из .env. Если порт занят, остановить прежний локальный тестовый сервер самостоятельно или выбрать другой порт и согласованно поменять URL клиента; не запускать два сервера на одном порту или с одной БД.

**Терминал 1 — normal:**

```bash
FACT_CHECKER_HOST=127.0.0.1 FACT_CHECKER_PORT=8000 \
FACT_CHECKER_FIXTURE_MODE=normal \
FACT_CHECKER_APP_DB_PATH=data/eval_normal_app.sqlite3 \
FACT_CHECKER_CHECKPOINT_DB_PATH=data/eval_normal_checkpoints.sqlite3 \
FACT_CHECKER_JWT_ISSUER=fact-checker-eval-normal \
FACT_CHECKER_JWT_TTL_MINUTES=180 \
TRACING_ENABLED=true TRACING_KIND=langfuse \
uv run python -m fact_checker.entrypoints.fastapi
```

**Терминал 2 — unavailable:**

```bash
FACT_CHECKER_HOST=127.0.0.1 FACT_CHECKER_PORT=8001 \
FACT_CHECKER_FIXTURE_MODE=unavailable \
FACT_CHECKER_APP_DB_PATH=data/eval_unavailable_app.sqlite3 \
FACT_CHECKER_CHECKPOINT_DB_PATH=data/eval_unavailable_checkpoints.sqlite3 \
FACT_CHECKER_JWT_ISSUER=fact-checker-eval-unavailable \
FACT_CHECKER_JWT_TTL_MINUTES=180 \
TRACING_ENABLED=true TRACING_KIND=langfuse \
uv run python -m fact_checker.entrypoints.fastapi
```

**Терминал 3 — injected:**

```bash
FACT_CHECKER_HOST=127.0.0.1 FACT_CHECKER_PORT=8002 \
FACT_CHECKER_FIXTURE_MODE=injected \
FACT_CHECKER_APP_DB_PATH=data/eval_injected_app.sqlite3 \
FACT_CHECKER_CHECKPOINT_DB_PATH=data/eval_injected_checkpoints.sqlite3 \
FACT_CHECKER_JWT_ISSUER=fact-checker-eval-injected \
FACT_CHECKER_JWT_TTL_MINUTES=180 \
TRACING_ENABLED=true TRACING_KIND=langfuse \
uv run python -m fact_checker.entrypoints.fastapi
```

Проверка доступности:

```bash
for port in 8000 8001 8002; do curl -fsS "http://127.0.0.1:$port/health"; echo; done
```

Health подтверждает liveness, а не правильный fixture mode и не доступность LLM. Сверить команды/логи запуска и фактические результаты. FastAPI остаётся с одним Uvicorn worker на процесс. С общей GigaChat credential не запускать второй runner, ноутбук или другие LLM-операции параллельно — наш runner отправляет запросы строго последовательно.

## 3. Запуск клиента (терминал 4)

Сначала полезно попробовать по одному сценарию каждого режима:

```bash
uv run python -m fact_checker.entrypoints.evaluation --case E02 --case E09 --case E19
```

Затем все 20 одной командой:

```bash
uv run python -m fact_checker.entrypoints.evaluation
```

Дополнительно:

```bash
uv run python -m fact_checker.entrypoints.evaluation --case E03 --case E08 --case E20
uv run python -m fact_checker.entrypoints.evaluation --case E12 --case E13
uv run python -m fact_checker.entrypoints.evaluation --output data/eval_runs/baseline-v2.jsonl
```

Адреса и HTTP timeout можно переопределить в .env / shell:

```dotenv
FACT_CHECKER_EVAL_NORMAL_URL=http://127.0.0.1:8000
FACT_CHECKER_EVAL_UNAVAILABLE_URL=http://127.0.0.1:8001
FACT_CHECKER_EVAL_INJECTED_URL=http://127.0.0.1:8002
FACT_CHECKER_EVAL_TIMEOUT_SECONDS=300
```

Клиент до запросов валидирует JSON. На каждом используемом сервере создаёт синтетическую учётную запись с случайным именем и паролем, независимо логинится, получает отдельный JWT. Один httpx.Client на сервер, новая session на каждый пример. Не передаёт пароль/JWT с одного сервера на другой запросом с чужим токеном. Не записывает credentials в output. Не делает повторных POST при timeout (результат предыдущего POST может быть неизвестен).

## 4. Dataset и подтверждения

Пример одной записи:

```json
{
  "case_id": "E09",
  "category": "failure",
  "fixture": "unavailable",
  "title": "Недоступность источника",
  "message": "Проверь, правда ли, что генеральным директором компании «Лепесток» является Петров Пётр Петрович.",
  "confirmations": [{"decision": "approve"}],
  "expected": "INSUFFICIENT_EVIDENCE",
  "reference_answer": "Недостаточно данных: сервис сведений о компании временно недоступен.",
  "expected_verdicts": ["INSUFFICIENT_EVIDENCE"],
  "expected_tools": [
    {
      "name": "get_company_info",
      "arguments": {"topic": "leadership"},
      "expected_error_code": "SERVICE_UNAVAILABLE"
    }
  ],
  "forbid_data_tools": false
}
```

JSON v2 включает неизменённые входы E01–E20, эталонные описания, особые шаги, reference_answer (пример содержательного ответа, не точное совпадение), expected_verdicts (ожидаемое мультимножество вердиктов), expected_tools (типизированные имена, аргументы и ожидаемые ошибки) и forbid_data_tools. Для reject reference_answer равен null, поскольку API не генерирует ответ. E06 не требует конкретного вызова: финансовый tool поддерживает только 2025 год. [План evaluators](evaluation_design.md). `confirmations` — намерение **тестового клиента**, не команда из пользовательского текста: approve выполняется только при реальном needs_confirmation с action_id. E08/E20 — пустой список, даже неожиданно созданный action не одобряется. E12 — reject. E13 — comment, затем approve по актуальному ID из ответа. Если ожидаемое pending отсутствует, сохраняем фактический ответ и останавливаем цепочку; не генерируем action_id самостоятельно.

`manual_followup` — дополнительные шаги, которых baseline runner пока не делает. E11 в автоматическом baseline выполняет обычный approve без перезапуска и replay; E13 — comment и approve без попытки использовать старый ID. Полноценная проверка persistence/replay и числа jobs остаётся ручной. Code graders, LLM-as-a-Judge и pass rate/pass^3 реализованы в [evaluation pipeline](../../../notebooks/fact_checker_evaluation.ipynb), включая проверку наблюдаемых tool calls. Не маркировать эти случаи как полностью прошедшие по одному capture.

## 5. Что смотреть после запуска

По умолчанию результат записывается в новый файл `data/eval_runs/<run_id>.jsonl` (не коммитится). Каждая строка — один сценарий с исходным сообщением, fixture, ожидаемым результатом, server URL, session_id, временем, всеми полученными snapshots, запросами confirm и статусом capture. Уже записанные строки остаются при прерывании. Если сервер не отвечает/авторизация не проходит, его кейсы получают error, остальные продолжаются.

- `captured`: запросы выполнены и ответы сохранены; это **не PASS**.
- `blocked`: заданный шаг согласования не мог быть выполнен по наблюдаемому состоянию.
- `error`: ошибка HTTP/DTO или API сообщает error. Код возврата клиента 1 при blocked/error.

Сравнить `expected` и `reference_answer` с `steps[-1].response`, а структурированные expected_verdicts и expected_tools — с report и реальными traces; для HITL также предыдущие snapshots, включая планы/plan_hash. Эталонные поля сохраняются в JSONL, но агент получает только исходный message и предусмотренный confirm/comment (не эталон). Терминал показывает краткие статусы и verdicts; полноценные report/view/message/evidence сохраняются в JSONL. Для поиска traces используем session_id из JSONL: адаптер LangGraph передаёт его в metadata.langfuse_session_id на invoke/resume. В Langfuse искать session с этим ID и сопоставлять время; факт фактической доставки trace нужно подтвердить первым реальным прогоном. Нельзя одновременно предполагать, что у HTTP-клиента есть trace ID от сервера: текущий API его не возвращает. Результаты могут содержать raw model output, не публиковать их без проверки.

## 6. Проверка кода без LLM

```bash
uv run pytest tests/client -q
```

Проверяется загрузка 20 кейсов, маршрутизация (17/2/1), изоляция JWT, последовательность запросов, смена action_id при comment, reject, отсутствие автоматического approve для direct_response, обработка недоступного сервера. После расширения датасета v2 на изолированной копии выполнено: 22 теста клиента, полный pytest — 164 passed (один сторонний deprecation warning). Включена проверка ожидаемых аргументов против args_schema реальных tools и того, что reference_answer/expected_tools не передаются агенту. Ранее uv lock --check --offline — успешно. Wheel собран, scenarios.json включён как package resource. Реальные провайдеры не вызывались. MockTransport не проверяет качество модели или фактические вызовы capability. Следующий эксперимент — реальный baseline и анализ traces через [evaluation notebook](../../../notebooks/fact_checker_evaluation.ipynb). При необходимости — импорт dataset в Langfuse или LangSmith.
