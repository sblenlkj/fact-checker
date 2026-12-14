# Архитектура Fact Checker

Актуальный обзор реализации ДЗ2 на 12 декабря 2026 г. Источник истины — код в `src/fact_checker/`. Документ описывает реализованную систему, а не планы дальнейшего развития. Требования сдачи: [HOMEWORK_2_REQUIREMENTS.md](HOMEWORK_2_REQUIREMENTS.md).

## 1. Назначение и границы

Система принимает текст с утверждениями о компании «Лепесток», выделяет проверяемые claims, предлагает план пользователю, после подтверждения собирает свидетельства через инструменты и формирует структурированный отчёт. Источники — контролируемые демонстрационные данные, а не независимый веб-поиск. Текущий HTTP workflow работает с одной компанией; прежний многокомпанейный workflow сохранён для экспериментов.

Сервисная оболочка организована по Ports & Adapters. Агентное ядро реализовано на LangChain и LangGraph. Это две разные области ответственности: application управляет пользовательскими операциями, agents — процессом проверки фактов.

## 2. Карта репозитория

Сокращённое дерево (без __init__.py и вспомогательных файлов):

```text
src/fact_checker/
├── entrypoints/
│   ├── fastapi.py                 # Composition Root HTTP
│   └── langgraph_dev.py           # отдельный исследовательский запуск
├── api/                           # входной HTTP-адаптер
│   ├── app.py
│   ├── dependencies.py
│   ├── security.py
│   ├── settings.py
│   ├── routers/                   # auth, health, sessions
│   └── schemas/                   # HTTP DTO
├── application/
│   ├── errors.py
│   ├── ports/                     # graph, store, password
│   └── services/                  # auth_service, session_service
├── adapters/outbound/
│   ├── graph/langgraph_adapter.py
│   ├── persistence/sqlite_store.py
│   ├── security/argon2.py
│   ├── llm/                       # gigachat, ollama
│   └── observability/langfuse.py
├── agents/
│   ├── main_graph/
│   │   ├── verification_workflow.py
│   │   ├── aggregator.py
│   │   └── legacy_workflow.py
│   ├── planner/                   # query_planner, contracts, agent
│   ├── simple_fact_checker/
│   │   ├── agent/                 # tool-calling agent, tools, context
│   │   └── graph/                 # worker graph, evidence, contracts
│   ├── presentation_finalizer/
│   └── tools.py
├── capabilities/
│   ├── bootstrap.py
│   ├── companies_catalog.py
│   ├── company_knowledge/
│   ├── financial_data/
│   ├── converter/
│   ├── data/
│   ├── base_exceptions.py
│   └── prompt_injection_checker.py
└── core/                          # config, logger

tests/                             # offline unit/integration tests
docs/                              # требования, архитектура, история
data/                              # локальные SQLite при запуске
```

## 3. Направление зависимостей

```mermaid
flowchart TD
    E["entrypoints/fastapi.py: сборка"] --> API["api: HTTP"]
    E --> A["application: services"]
    E --> AD["outbound adapters"]
    API --> A
    A --> P["application: ports"]
    AD -. реализуют .-> P
    AD --> G["agents: LangGraph workflow"]
    AD --> DB["SQLite / Argon2 / LLM"]
    G --> C["capabilities"]
    C --> D["demo fixtures"]
```

Стрелки показывают основные зависимости, а не последовательность HTTP-вызовов. Composition Root знает конкретные реализации. Application services зависят от собственных Protocol-контрактов, не от FastAPI, sqlite3 или LangGraph. Адаптеры структурно реализуют Protocol, наследование от него не обязательно. Agent layer сознательно зависит от LangChain/LangGraph; независимость application от фреймворка не означает независимость всего проекта.

## 4. Composition Root: entrypoints/fastapi.py

[Исходный файл](../../src/fact_checker/entrypoints/fastapi.py).

- `GraphFactory = Callable[[BaseCheckpointSaver], CompiledStateGraph]` — контракт функции создания графа, не отдельный класс.
- `create_graph(checkpointer)` выбирает модель GigaChat/Ollama по core settings, создаёт capabilities через их create_app() с выбранным fixture_mode и компилирует verification workflow с переданным checkpointer. Provider-specific импорты отложены до вызова.
- `bootstrap(settings, graph_factory)` — context manager с явными обязательными зависимостями. Создаёт SQLiteStore, Argon2PasswordHasher, открывает SqliteSaver, вызывает фабрику и оборачивает граф в LangGraphAdapter. Собирает AuthService и SessionService в ApiContainer.
- `production_bootstrap()` передаёт ApiSettings() и create_graph. Настройки читаются при старте lifespan, не при простом импорте модуля.
- `app = create_api_app(bootstrap=production_bootstrap)` создаёт FastAPI.

В api/app.py lifespan входит в bootstrap, сохраняет контейнер в app.state.container, удерживает его на протяжении работы сервера и при shutdown закрывает ресурс SqliteSaver. Граф компилируется один раз на lifespan, а не на каждый HTTP-запрос. Фабрика нужна для тестовой подмены графа: тесты передают детерминированный StateGraph с настоящим SqliteSaver, без внешней LLM.

Не путать две фабрики: api/app.py создаёт HTTP-приложение; capabilities/bootstrap.py создаёт набор предметных сервисов App. Это разные контейнеры.

## 5. HTTP-адаптер: api/

app.py регистрирует routers, lifespan и обработчики прикладных исключений. dependencies.py получает контейнер и текущего пользователя через Bearer JWT. security.py выпускает и проверяет JWT (HS256, issuer, sub, iat, exp). settings.py хранит настройки HTTP-сервиса и пути двух баз. schemas/ — Pydantic DTO транспорта; routers/ преобразуют входные данные в вызовы application services.

| Метод и путь | Назначение |
|---|---|
| GET /health | Проверка доступности HTTP-сервера |
| POST /auth/register | Регистрация |
| POST /auth/login | OAuth2 password form, выдача JWT |
| GET /auth/me | Текущий пользователь |
| POST /sessions | Создание сессии |
| GET /sessions/{session_id} | Текущий снимок состояния |
| POST /sessions/{session_id}/messages | Начало проверки |
| POST /sessions/{session_id}/confirm | approve / reject / comment |

Все session endpoints требуют аутентификации. Прикладные ошибки NotFound, Conflict, InvalidCredentials отображаются в 404, 409, 401; неожиданные исключения — в общий 500 без traceback в ответе. GET session не является API полной истории переписки.

## 6. Application Layer

### Порты

| Порт | Ответственность | Реализация |
|---|---|---|
| StorePort | Пользователи, сессии, блокировки, jobs | SQLiteStore |
| GraphPort | invoke, resume, get_state | LangGraphAdapter |
| PasswordPort | hash, verify | Argon2PasswordHasher |

В ports/graph.py находятся Confirmation (dataclass), PendingAction, SessionState и SessionSnapshot (TypedDict). SessionSnapshot добавляет session_id к состоянию графа. Вложенные plan/report/view пока словари. HTTP SessionResponse — отдельная Pydantic-модель, не импортируется application.

### AuthService

[Исходный файл](../../src/fact_checker/application/services/auth_service.py).

register хеширует пароль через PasswordPort и сохраняет пользователя через StorePort; authenticate проверяет credentials и возвращает идентификатор и имя без хеша; get_user проверяет существование пользователя. JWT остаётся в HTTP-адаптере.

### SessionService

[Исходный файл](../../src/fact_checker/application/services/session_service.py).

- create_session: создаёт запись с владельцем, ещё не запускает граф.
- snapshot: проверяет владельца, читает состояние через GraphPort, добавляет session_id.
- send_message: берёт блокировку сессии, проверяет отсутствие незавершённого запуска, вызывает graph.invoke и возвращает новый snapshot.
- confirm: под блокировкой проверяет ожидающее действие и action_id, наличие комментария для comment. Уточнения маршрутизируются через direct_response, а verification содержит готовый к подтверждению план. При approve создаёт durable verification_job, затем вызывает graph.resume. При исключении помечает job failed, при нормальном возврате — completed. Reject и comment не создают job.

Статус job completed означает нормальное завершение вызова графа, а не истинность всех проверяемых утверждений.

## 7. LangGraphAdapter: граница application и агентного runtime

[Исходный файл](../../src/fact_checker/adapters/outbound/graph/langgraph_adapter.py).

Адаптер принимает уже скомпилированный CompiledStateGraph. Он не выбирает LLM, не строит граф и не владеет временем жизни checkpointer.

```python
# Application
self.graph.resume(session_id, decision)

# Адаптер: концептуально тот же вызов в терминах LangGraph
self.graph.invoke(
    Command(resume=payload),
    config={"configurable": {"thread_id": session_id}},
)
```

invoke передаёт original_text; resume сериализует Confirmation в payload без None; get_state читает StateSnapshot, проверяет наличие interrupt в tasks и формирует SessionState. Пустое состояние означает created; awaiting_confirmation с interrupt — needs_confirmation; отсутствие ожидаемого interrupt — error; остальные run_status сейчас отображаются в answer. final_report и report_view становятся report и view; direct_response становится message. Pydantic TypeAdapter сериализует и валидирует результат. Внутренние worker_messages наружу не выдаются.

Именно здесь session_id превращается в thread_id. Это позволяет SessionService не знать про Command, RunnableConfig и StateSnapshot.

## 8. Агентное ядро

[Основной workflow](../../src/fact_checker/agents/main_graph/verification_workflow.py).

```mermaid
flowchart TD
    S([START]) --> P[query_router]
    P -->|verification| H[review_plan: interrupt]
    P -->|direct_response| E([END])
    H -->|comment| P
    H -->|reject| E([END])
    H -->|approve| W[company_worker]
    W --> F[presentation_finalizer]
    F --> E
```

| Узел | Реализация и роль |
|---|---|
| query_router | planner/query_planner.py: один structured LLM call без инструментов; RouterResult содержит VerificationAction с QueryPlan либо DirectResponse с message. Условное ребро направляет только verification в HITL. |
| review_plan | interrupt с планом, action_id, plan_hash; валидация решения, максимум три раунда review |
| company_worker | вложенный worker graph с CompanyTask и CompanyContext; при исключении возвращает недостаточно данных |
| presentation_finalizer | принимает CompanyResult напрямую, сохраняет его как final_report и формирует ReportView |

Отдельная вершина Aggregator удалена из однофирменного графа. Проверки company_id, покрытия claims, уникальности и ссылочной целостности evidence выполняются на границе worker; порядок claims восстанавливается по плану. AggregatedReport и aggregator.py сохранены для legacy workflow. HTTP report теперь содержит company_id, claims, evidence вместо results и evidence_registry.

Router создаёт новый action_id и SHA-256 plan_hash только для verification. Комментарий возвращает управление router, который заново выбирает действие. Reject завершает граф без worker. Approve запускает worker. Состояние VerificationWorkflowState хранит исходный текст, router_action, direct_response, план, feedback, review_count, action_id, plan_hash, decision, worker_messages, company_result, final_report, report_view, run_status. При каждом новом результате Router сбрасывает данные предыдущей ветки. DirectResponse завершается со статусом completed без action, плана и отчёта; Worker и Finalizer не запускаются. Старый многокомпанейный workflow не изменён.

### Company Worker: вложенный граф и агент

`agents/simple_fact_checker/graph/graph.py` — внешний worker StateGraph. Он создаёт внутренний tool-calling агент через `agent/agent.py` (LangChain create_agent).

```mermaid
flowchart TD
    S([START]) --> R[agent: retrieval loop]
    R -->|бюджет исчерпан| B[finalize_on_budget]
    R -->|структурированная задача| V[build_company_result]
    R -->|legacy message-only| E([END])
    B --> E
    V --> E
```

Middleware считает model calls и останавливает внутренний цикл при достижении лимита; ToolErrorMiddleware переводит ошибки capabilities в структурированный JSON. Для структурированной задачи при исчерпании бюджета дополнительный LLM-вызов не выполняется, возвращается INSUFFICIENT_EVIDENCE. Для старого message-only режима предусмотрена отдельная финализация.

evidence_service.py собирает ToolMessage только от известных инструментов, сопоставляет tool_call_id, проверяет company_id для company-aware источников, дедуплицирует evidence по стабильным идентификаторам. LLM формирует VerificationDraft, Python проверяет полноту claims, отсутствие лишних/повторных claim_id и выдуманных evidence_id. Supported/refuted требуют ссылку на существующее свидетельство. Это ссылочная, а не полная семантическая проверка достоверности.

### Контекст и инструменты

CompanyContext передаётся при вызове worker и далее во внутренний агент. Инструменты в agent/tools.py извлекают company_id из runtime, а не из LLM tool arguments. Для прямых legacy-вызовов без контекста существует default company. При структурированной задаче worker проверяет совпадение CompanyTask.company_id и runtime context.

Три инструмента: get_company_info (overview, leadership, products), get_financial_data (revenue/expenses за месяцы 2025 года), convert_currency (RUB/USD по демонстрационному курсу). Они адаптируют типизированные capabilities к LLM-facing JSON. Общий agents/tools.py содержит необязательный think tool; он не входит в список этих трёх инструментов и не является долговременной памятью.

## 9. Capabilities и защита

capabilities — предметные операции, независимые от HTTP и агентного цикла. bootstrap.py собирает App с CompanyCatalog, CompanyKnowledgeService, FinancialDataService, CurrencyConverterService. data/ содержит демонстрационные fixtures для Лепестка, Арбора и Бистро «Соль». models.py и exceptions.py задают контракты и ошибки конкретных сервисов.

Два взаимоисключающих тестовых режима create_app: недоступность company knowledge и prompt injection. В режиме инъекции создаётся изолированная копия данных, заменяется только lepestok/overview.

Защита расположена на границе capability, а не в основном графе:

```text
CompanyKnowledgeService.get_info
  -> @prompt_injection_guard
  -> NFKC + regex signatures
  -> PromptInjectionDetected
  -> ToolErrorMiddleware
  -> ToolMessage: error.code = PROMPT_INJECTION_DETECTED
  -> collect_evidence: [] + security error
  -> INSUFFICIENT_EVIDENCE
```

Guard проверяет строковое поле content возвращаемого объекта и выбрасывает исключение до передачи подозрительных данных агенту. Ошибка non-retryable. При security rejection весь набор свидетельств отбрасывается, даже если были другие успешные tool calls. Query Planner дополнительно инструктируется считать пользовательский текст и feedback недоверенными данными.

Ограничение: regex guard — сигнатурная защита конкретной capability, не универсальный семантический классификатор и не гарантия безопасности всех входов. В ветке budget exhausted код ошибки заменяется на BUDGET_EXHAUSTED, хотя вердикт остаётся недостаточным.

## 10. Persistence и полный HTTP-сценарий

Две независимые базы:

| База | Владелец | Данные |
|---|---|---|
| data/app.sqlite3 | SQLiteStore | users (Argon2 hash), sessions (owner, busy), verification_jobs (unique action_id, plan_hash, status) |
| data/checkpoints.sqlite3 | LangGraph SqliteSaver | checkpoints исполнения по thread_id |

SQLiteStore сам создаёт таблицы, использует параметризованный SQL, отдельные соединения и транзакции. Блокировка mutating-операций — атомарный UPDATE busy=0 -> busy=1 с освобождением в finally. При старте busy сбрасывается, поэтому поддерживается один Uvicorn worker.

```mermaid
sequenceDiagram
    participant U as HTTP client
    participant API as FastAPI
    participant S as SessionService
    participant DB as SQLiteStore
    participant G as LangGraphAdapter / graph
    participant CP as SqliteSaver
    U->>API: POST /sessions
    API->>S: create_session(user_id)
    S->>DB: create_session
    API-->>U: session_id
    U->>API: POST /sessions/id/messages
    API->>S: send_message
    S->>DB: lock + ownership
    S->>G: invoke(session_id, text)
    G->>CP: checkpoint + interrupt
    G-->>S: pending state
    API-->>U: needs_confirmation + action
    U->>API: POST /sessions/id/confirm (approve)
    API->>S: confirm
    S->>DB: create_job
    S->>G: resume(session_id, decision)
    G->>CP: restore + persist
    G-->>S: completed state
    S->>DB: job completed
    API-->>U: answer + report + view
```

После штатного перезапуска при сохранении обеих баз и JWT secret можно восстановить ожидающий interrupt по тому же session_id. Job — запись подтверждённого запуска, не очередь и не фоновый worker. Между двумя SQLite нет общей атомарной транзакции: авария между create_job и resume может заблокировать повторное подтверждение. Это известное ограничение, а не реализованный механизм exactly-once.

## 11. Конфигурация, запуск, наблюдаемость

core/config.py — настройки LLM и прочих провайдеров; core/logger.py — общий logger. api/settings.py — отдельные FACT_CHECKER_ настройки HTTP. LLM adapters в adapters/outbound/llm/ создают модели GigaChat/Ollama. Langfuse adapter подключается в entrypoints/langgraph_dev.py при включённом tracing; HTTP bootstrap пока его не подключает.

```bash
uv sync
# заполнить .env по .env.example, включая FACT_CHECKER_JWT_SECRET
uv run python -m fact_checker.entrypoints.fastapi
```

Swagger: http://127.0.0.1:8000/docs.

LangGraph Dev — отдельная точка входа для экспериментов с worker, обычным и заражённым verification workflow, legacy_graph и тестовыми вариантами. Она не используется HTTP bootstrap и не заменяет проверку HTTP persistence.

## 12. Тестирование и текущие ограничения

```bash
uv run pytest tests -q
uv run pytest tests/api -v
```

Пользователь подтвердил прохождение регрессии после удаления Aggregator и добавления fixture_mode. Первый normal HTTP-прогон с реальной LLM завершился ожидаемыми SUPPORTED и REFUTED; см. HTTP_API.md. API-тесты используют TestClient, настоящие SQLite и SqliteSaver, детерминированный тестовый граф; проверяют auth, ownership, interrupt, пересоздание приложения, approve/reject и повторное подтверждение. Это не полноценный тест перезапуска отдельного процесса с реальной LLM. Тесты capabilities и agents проверяют контракты, контекст, обработку ошибок, защиту и свидетельства.

Открытые ограничения текущей реализации:

- HTTP bootstrap выбирает fixtures через FACT_CHECKER_FIXTURE_MODE (normal, unavailable, injected). Для смены режима требуется перезапуск; используйте отдельные базы для каждого режима.
- Нет подтверждённого сквозного прогона пяти обязательных HTTP-сценариев с реальной моделью в рамках этой ревизии.
- Нет атомарного восстановления между job и checkpoint, отдельной очереди, полного API истории или request timeout.
- Промежуточные run_status после аварии могут отображаться как answer; лимит comment проверяется в графе и пока не отображается отдельной прикладной ошибкой.
- Проверка evidence references не доказывает семантическую правильность вердикта; regex guard не покрывает все виды инъекций.

## 13. Рекомендуемый порядок чтения кода

1. entrypoints/fastapi.py — создание зависимостей и lifecycle.
2. api/app.py, dependencies.py, routers/sessions.py — вход HTTP и auth.
3. application/services/session_service.py и ports/graph.py — use cases и контракт.
4. adapters/outbound/graph/langgraph_adapter.py — перевод прикладных вызовов в LangGraph.
5. agents/main_graph/verification_workflow.py — orchestration и HITL.
6. agents/simple_fact_checker/graph/graph.py, agent/agent.py, agent/tools.py — вложенный worker и retrieval loop.
7. capabilities/bootstrap.py, prompt_injection_checker.py, evidence_service.py (в worker graph) — данные, защита, проверяемость.
8. adapters/outbound/persistence/sqlite_store.py и tests/api/test_api.py — persistence и проверка поведения.

Документ следует обновлять при изменении границ слоёв, контрактов или workflow. Исторические планы и архивные реализации не следует принимать за текущую архитектуру.

## Сериализация состояния и Presentation Finalizer

В актуальном VerificationWorkflowState поля plan, company_result, final_report и report_view содержат JSON-совместимые словари, полученные через model_dump(mode="json"). На входе предметных операций модели восстанавливаются через model_validate(). Это устраняет необходимость регистрации этих собственных классов для новых checkpoints основного графа. LangChain messages сохраняют штатные типы. Вложенный Company Worker компилируется без собственного checkpointer и пока сохраняет типизированный CompanyResult на своей выходной границе; legacy workflow сохраняет прежний контракт. Совместимость вложенного исполнения со строгим MessagePack необходимо проверить реальным прогоном.

Presentation Finalizer использует один вызов model.with_structured_output(ReportView).invoke с SystemMessage, HumanMessage и RunnableConfig, без create_agent, think и агентного цикла. Payload содержит claim_id, text, verdict и explanation. Валидация идентификаторов и детерминированный fallback сохранены. ReportView и вложенные контракты имеют docstring для JSON Schema. Общий Finalizer поддерживает также legacy AggregatedReport.

Старые checkpoints не мигрируются автоматически. Для проверки использовать новую checkpoint-базу и LANGGRAPH_STRICT_MSGPACK=true. Регрессия после данного изменения ещё не подтверждена.
