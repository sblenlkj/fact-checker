# HW2 — Архитектура сервиса и развёртывание

**Статус:** целевая архитектура, 25.11.2026; **не реализована**. Доменный workflow и контракты — [APPLICATION.md](APPLICATION.md), требования курса — [HOMEWORK_REQUIREMENTS.md](HOMEWORK_REQUIREMENTS.md).

## 1. Цель и границы

Сделать из рабочего Fact Checker ДЗ1 воспроизводимый **HTTP-сервис с долгоживущими сессиями**, подтверждением действий, контролем ошибок и защитой от недоверенных данных. Базовый агент ДЗ1 умеет вызывать предметные tools, возвращать вердикты и обрабатывать ограниченные ошибки. Web API, durable persistence, HITL, параллельные company workers и UI — пока задачи ДЗ2.

Данные — три условные компании на базе общих mock-capabilities (профиль компании, финансовые сведения, конвертация валют). Открытый web search, MCP и внешние фактчекинговые датасеты не являются обязательными для ДЗ2.

## 2. Предпочтительный вариант: FastAPI BFF + standalone LangGraph Agent Server

```mermaid
flowchart TD
    UI["Frontend: чат, план/approve, отчётные карточки"]
    API["FastAPI BFF: public API, auth, ownership, idempotency, SSE"]
    LG["LangGraph Agent Server: threads, runs, interrupts, graph"]
    DB[("PostgreSQL: checkpoints + application metadata")]
    REDIS[("Redis: coordination / streams")]
    LLM["GigaChat / Ollama Cloud (выбор конфигом)"]
    OBS["Langfuse: traces / observability"]
    UI <-->|"HTTP + SSE"| API
    API <-->|"LangGraph SDK / private network"| LG
    LG <--> DB
    LG <--> REDIS
    LG --> LLM
    LG -.-> OBS
    API <--> DB
```

**Разделение ответственности:** браузер общается **только с FastAPI**; BFF отвечает за аутентификацию, права на сессии, публичные идентификаторы, параметры запроса, идемпотентность, конкурентность, redaction и SSE relay. Agent Server исполняет LangGraph graph, сохраняет thread/run/checkpoint, обрабатывает interrupts. FastAPI **не становится вторым оркестратором** и не дублирует agent checkpoints. PostgreSQL может быть одним экземпляром с разделёнными схемами/таблицами и установленными владельцами; Redis — не единственное хранилище долговременного состояния.

**Развёртывание:** Docker Compose поднимает frontend, FastAPI, Agent Server, PostgreSQL и Redis. Внешние LLM-коннекторы конфигурируются; ключи не попадают в git, браузер и SSE. Локальная Langfuse/внешний endpoint — уточнить на spike.

## 3. Обязательный feasibility spike до выбора runtime

Проверить **на реальных локальных установках**, а не предполагать:
1. `langgraph build` собирает image из текущего `langgraph.json`; экспорт graph и зависимости работают.
2. Agent Server стартует в Compose c Postgres/Redis; SDK создаёт thread, run, выполняет interrupt и resume.
3. Состояние переживает `docker compose down && docker compose up` **без удаления volumes**; после рестарта открывается та же сессия, доступно продолжение ожидающего HITL.
4. Фактическое лицензирование и необходимые ключи standalone (в прежних материалах указаны `LANGSMITH_API_KEY` и `LANGGRAPH_CLOUD_LICENSE_KEY`); доступность бесплатного self-hosted варианта **не считать установленной**.
5. Langfuse tracing, канал проверки лицензии и политика отправки traces совместимы с окружением.

**Go/no-go:** Agent Server — основной вариант только после успешного spike. Документация для проверки: https://docs.langchain.com/langsmith/deploy-standalone-server и https://docs.langchain.com/langsmith/data-plane.

## 4. Резервный вариант: open-source LangGraph + FastAPI/worker

Если standalone Server недоступен по лицензии или эксплуатации, **сохраняем тот же LangGraph workflow**, но исполняем его внутри собственного API/worker процесса.

```text
Frontend ──HTTP/SSE──> FastAPI ──> LangGraph compiled graph / worker
                           │                │
                           └── PostgreSQL <──┘
                                app metadata + Postgres checkpointer
```

- Для графа используем `graph.compile(checkpointer=PostgresSaver/AsyncPostgresSaver)` (подтвердить актуальные API и конфигурацию установленной версии).
- Сопоставляем `session_id` с `thread_id`; сохраняем проверку прав на API boundary и `Command(resume=...)` для HITL.
- Очередь/запуск долгих задач, семантику retries и SSE реализуем самостоятельно; **не предполагаем** идентичную функциональность и отказоустойчивость Server «из коробки».
- Redis опционален и вводится только при конкретной потребности в coordination/pub-sub. Общий Postgres checkpointer обязателен для durable sessions.
- Граф/domain models должны быть независимы от выбранного серверного адаптера.

## 5. Публичный HTTP-контракт (план)

| Endpoint | Назначение / пример ответа |
|---|---|
| `POST /sessions` | `201 {session_id}` |
| `POST /sessions/{id}/messages` | `202 {run_id,status}`; `Idempotency-Key` |
| `GET /sessions/{id}` | история, status, `pending_approval`, отчёт |
| `GET /runs/{id}` | статус run, result/error |
| `GET /runs/{id}/events` | SSE: status, safe tool summaries, needs_confirmation, answer, error |
| `POST /sessions/{id}/confirm` | отдельное `action_id`, `approve/reject/comment`; `202` или `409` |
| `GET /health` | API health |

Статусы (предварительно): `running`, `needs_confirmation`, `completed`, `failed`, `cancelled`. BFF нормализует внутренние events. **Не отдавать** сырой tool output, секреты, системные промпты или internal reasoning. При повторном открытии сессии фронтенд восстанавливает ожидание подтверждения/результаты из backend, не из локального состояния браузера.

**Backend guards:** владелец определяется сервером по токену; `session_id/thread_id` нельзя подменить для доступа к чужой сессии. Для учебного MVP возможен один тестовый bearer-token. `Idempotency-Key` возвращает предыдущий `run_id`; второй конкурентный новый run в занятую сессию — `409`. Метаданные ownership / idempotency ledger / pending-actions размещаются в Postgres, а не только памяти процесса. Межсервисные сбои и двойные запуски требуют транзакционно/идемпотентно продуманного контракта.

## 6. Persistence и параллельность

Graph state: исходный запрос, claims, `VerificationPlan`, pending approval, budgets, результаты company workers, evidence registry, агрегированный отчёт и `ReportView`. Его конкретная схема — в [APPLICATION.md](APPLICATION.md).

- **HITL:** `interrupt()` до операции с последствиями. `Command(resume=...)` только после проверки `action_id`, владельца, TTL и текущего pending state через BFF. При возобновлении прерванный узел может исполниться повторно до `interrupt`; side effect должен выполняться *после* точки подтверждения, идемпотентно.
- **Fan-out:** 1–3 ветви по компаниям; независимые branch-local updates и явный reducer/merge. Нельзя позволять ветвям перетирать общий `messages` / `final_report`.
- **Recovery:** persistent checkpoints гарантируют сохранение подтверждённого состояния после предусмотренного рестарта; **автоматический restart произвольно оборвавшегося run отдельно тестируем**.

## 7. Надёжность, observability, frontend

- Лимиты на run/branch: модельные и tool вызовы, токены, время, длина запроса. Ограниченные retry для безопасных операций, timeout, явные ошибки `MODEL_UNAVAILABLE`, `TIMEOUT`, `SERVICE_UNAVAILABLE`; без traceback в HTTP.
- Частичный сбой capability или worker даёт `INSUFFICIENT_EVIDENCE` по затронутым claims; другие результаты сохраняются. Структурированные ошибки вместо выдуманных фактов.
- Prompt injection в ответе tools — недоверенные данные; нельзя изменять разрешённые инструменты, правила или обходить HITL. Тестировать специально.
- **Frontend choice:** проверить `langchain-ai/agent-chat-ui` (https://github.com/langchain-ai/agent-chat-ui), но его прямое подключение к Agent Server может обойти наш BFF. Альтернатива — минимальный React/Vite UI, учитывающий наш HTTP API.
- UI MVP: чат, история сессий, карточка плана с approve/reject/comment, прогресс, итоговые claim/evidence cards и раскрытие доказательств, переподключение к SSE.
- Langfuse traces: orchestration, tool calls, errors, budgets, latency; выносить чувствительные данные из публичного интерфейса.

## 8. Нерешённые инфраструктурные решения

1. Доступен ли standalone Agent Server + требуемые ключи?
2. Agent Chat UI через FastAPI transport или свой React/Vite frontend?
3. Схема Postgres: общий instance с раздельными схемами или отдельные базы?
4. Реальный side effect, достаточный под требование преподавателя: сохранённый `verification_job` или отдельный `publish_report`?
5. Реализация очереди, idempotency и SSE в fallback без Server.

**Все пункты являются проектом. Код инфраструктуры ещё не написан и не проверен.**
