# HW2 — Fact Checker Service

**ВШЭ · «Практическое применение агентских систем» · ДЗ2**  
**Состояние на 28 ноября 2026:** реализованы capabilities для трёх компаний, инъекционный fixture, Company Worker, Planner, Aggregator, Presentation Finalizer и первая версия общего LangGraph workflow с HITL/динамическим fan-out. Пока **не реализованы** FastAPI, долговременная БД/ownership, проверяемый внешний side effect и сервисные сценарии. Тесты workflow записаны, но их запуск ещё не подтверждён. Работающий baseline — Fact Checker из ДЗ1 (LangGraph StateGraph, `create_agent`, tools/capabilities, вердикты и отдельные error cases). Не путать проектируемые функции с уже работающим кодом.

## Запуск графов (первая версия workflow)

`langgraph.json` экспортирует **`main_graph`** — основной граф ДЗ2, и три экспорта самостоятельного Company Worker: `graph`, `graph_unavailable`, `graph_prompt_injected`. Первый принимает `{"original_text": "..."}` и останавливается на `interrupt` с планом (HITL); затем продолжение через `Command(resume={"action_id": "...", "decision": "approve"})`. `reject` завершает запрос, `comment` запускает повторное планирование. Для локального Python-вызова нужен checkpointer (например `MemorySaver`) и `config={"configurable": {"thread_id": "..."}}`. Для Agent Server нужны отдельные проверки persistence, лицензирования и SDK.

Самостоятельный Worker принимает `{"task": CompanyTask}` и `context=CompanyContext(company_id="...")`, либо старый формат `{"messages": [...]}` для совместимости. **В LangGraph Studio контекст Worker задаётся через поддерживаемый runtime context/assistant config, а не tool schema.** Основной workflow сам выбирает контекст отдельных ветвей.

Проверка после рефакторинга: `uv run pytest tests/capabilities tests/agents -v`. На момент записи **тесты нового workflow не прогнаны**; ранее пользователь получил `104 passed, 1 failed` из-за оставшегося вызова удалённого `create_company_catalog()` — тест исправлен.

## Навигация — четыре канонических документа и рабочие заметки

1. **[ARCHITECTURE.md](ARCHITECTURE.md)** — как развернуть сервис: Frontend → FastAPI BFF → LangGraph Agent Server → PostgreSQL/Redis, persistent sessions, HTTP/SSE, auth/idempotency; feasibility spike и fallback **FastAPI + LangGraph graph.compile(checkpointer=Postgres...)**.
2. **[APPLICATION.md](APPLICATION.md)** — бизнес-логика: Planner / Orchestrator → human approval → 1–3 company-scoped Fact Checker workers → deterministic Aggregator → отдельный Finalizer Agent. Pydantic-контракты, runtime context, EvidenceBlock, ClaimVerdict и ReportView для интерактивных карточек.
3. **[HOMEWORK_REQUIREMENTS.md](HOMEWORK_REQUIREMENTS.md)** — что требует преподаватель, чем мы подтверждаем выполнение каждого критерия, отдельный HITL action с последствиями, prompt injection и **пять HTTP-сценариев**.

**[LECTURE4_SERVICE_NOTES.md](LECTURE4_SERVICE_NOTES.md)** — отдельные рабочие заметки по слайдам 42–56: FastAPI DTO, авторизация, session lock, idempotency, три типа ответов, SSE, ошибки и prompt injection. Это backlog обсуждения, а не конкурирующая спецификация.

Этот README — точка входа и карта решений. **План работ и текущий TODO** находятся в [../plan/plan.md](../plan/plan.md) и [../plan/TODO.md](../plan/TODO.md).

## Идея в одном абзаце

Пользователь присылает перемешанные утверждения об **1–3 компаниях**. Planner выделяет атомарные claims, группирует их **по компании**, при неоднозначности уточняет и показывает план пользователю. После подтверждения (LangGraph `interrupt/Command(resume)`, отдельный HTTP confirm) запускается ровно **один однотипный Fact Checker на компанию**, с `company_id` в runtime context, claims в input/state и общими сервисами за tools. Workers возвращают verdicts, связанные с переиспользуемыми `EvidenceBlock` по IDs. Aggregator проверяет структурную целостность; отдельный Finalizer генерирует только оформление `ReportView`. Frontend показывает вердикты, группировку и интерактивные доказательства **без повторного LLM-вызова на раскрытие карточки**.

## Принятые границы

- Три LLM-роли: **Planner, Company Worker (1–3 экземпляра одного типа), Finalizer**. Aggregator — детерминированный Python.
- Источники — контролируемые mock capabilities, расширяем данные на три компании. Свободный веб-поиск, мультимодальность, Query Critic, отдельные агенты на каждый tool не входят в MVP.
- Утверждения/доказательства — **типизированные контракты**, не свободный текст как основной транспорт между стадиями.
- `company_id` не показываем модели как параметр tools; извлекаем из контекста исполнения worker. Считаем правильное company routing orchestrator предположением учебного эксперимента.
- Finalizer **не меняет** verdicts, финансовые значения и evidence IDs.
- Не считать согласование вычислительного плана само по себе достаточным «действием с последствиями»: требуется подтверждаемая сохраняемая операция (`verification_job` либо `publish_report` при необходимости).
- Standalone LangGraph Agent Server — **предпочтение, не гарантия**: лицензия/ключи и реальное развёртывание требуют spike. Fallback — компиляция LangGraph с Postgres checkpointer в собственном сервисе.

## Что ещё НЕ сделано

Не подтверждены лицензирование/работоспособность standalone Server, persistent sessions, API/BFF, frontend, HITL, параллельный fan-out, Finalizer, три набора mock-данных и пять исполняемых сценариев. Все утверждения о завершённости — только после запуска и тестов.

**Дедлайн из конспекта лекции:** 6 декабря 2026, 23:59. См. [требования и acceptance](HOMEWORK_REQUIREMENTS.md).

## Архив и исследовательские материалы

Старые промежуточные черновики HW2 перемещены в `../plan/archive/hw2-2026-11-25/`: они сохранены для истории, но **не являются текущими источниками архитектурных решений**. Обзор репозиториев — [../plan/repositories.md](../plan/repositories.md), идеи по датасетам — [../plan/datasets.md](../plan/datasets.md).

Важные уроки внешних проектов уже интегрированы в [APPLICATION.md](APPLICATION.md): evidence IDs/реестр (AgentFact), проверка provenance (Fact Checker Agent), оценка новизны evidence как **отложенная идея** (FIRE). Не вводим дополнительные механизмы только ради внешнего «multi-agent» названия.
