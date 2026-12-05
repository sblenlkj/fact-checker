# Fact Checker HW2 — TODO

**Состояние:** 25.11.2026. Это список **не выполненных задач**, если не отмечено иначе. Приоритет: [требования ДЗ2](../hw2/HOMEWORK_REQUIREMENTS.md), затем дополнительные агентные эксперименты. **Дедлайн: 06.12.2026 23:59** по конспекту.

## P0 — подтвердить рабочий runtime и обязательные свойства

- [ ] **Feasibility spike standalone Agent Server:** `langgraph build`, Compose+Postgres+Redis, SDK thread/run/interrupt, restore; выяснить лицензию/ключи и возможность Langfuse tracing.
- [ ] **Go/no-go runtime:** если standalone недоступен — реализовать open-source `LangGraph + FastAPI/worker + PostgresSaver/AsyncPostgresSaver`, проверить сохранение thread и `Command(resume)`.
- [ ] Уточнить и реализовать **реальное действие с последствиями для HITL**: idempotent persisted `verification_job` либо (если требуется) подтверждаемое `publish_report`.
- [ ] Описать и протестировать lifecycle action (`action_id`, `plan_hash`, TTL, approve/reject/comment, repeat/replay, возобновление без двойных side effects).
- [ ] Сформировать запуск **одной командой** + docker compose volumes, healthcheck, env example, ограничения.

## P1 — domain workflow и строгие контракты

- [ ] Прогнать регрессионные тесты после структурного рефакторинга `simple_fact_checker/agent/` и `simple_fact_checker/graph/`; Fact Checker имеет 3 data tools, общий `agents.tools.think` используется только Planner/Presentation Finalizer.


- [ ] Прогнать `uv run pytest tests/capabilities tests/agents -v` (последний отчёт пользователя до нового workflow: 104 passed, 1 failed по старой фабрике; ссылка в тесте исправлена).
- [ ] Проверить локальный HITL interrupt/resume с MemorySaver и Agent Server SDK; доказать side effect на этапе HTTP/service.


- [ ] **Контрольное прохождение этапов 1–2:** выполнить `uv run pytest tests/capabilities tests/agents -v`, затем реальный LLM smoke run нормального/недоступного/injected графов и поправить совместимость структурированного вывода.
- [x] Убраны `ArchitectureType/ONLY_AGENT` и standalone-budget middleware; `langgraph.json` содержит `main_graph` и три варианта Company Worker, `finalize_on_budget` отделён по имени от будущего Presentation Finalizer.


- [ ] **Проверить тестами** добавленные mock-данные трёх компаний и рефакторинг fixtures в `capabilities/data/` (код записан 28.11.2026; совместимость ДЗ1 подтвердить прогоном pytest).
- [x] Введён `VerificationPlan` с 1–3 CompanyTask, глобально уникальными `claim_id` и уникальными компаниями; повторно проверить контракт через `pytest`.
- [x] Написан LLM Planner на `with_structured_output(VerificationPlan)` и повторное планирование по `comment`. **Открыто:** полноценный `ask_user` для полностью неоднозначного запроса и реальный LLM smoke-test.
- [x] **Один Company Worker готов на уровне кода**: `create_fact_checker_graph`, typed `CompanyTask`, runtime `CompanyContext`, общие tools. **Проверить тестами**; запуск N=1–3 ветвей — задача будущего Planner.
- [x] **Контракты Worker и evidence registry записаны в коде**: `Claim`, `CompanyTask`, `ClaimVerdict`, `EvidenceBlock`, `CompanyResult`, структурированный draft и строгая referential validation. **Не считать протестированным** до `pytest`; semantic validation и injection resistance остаются открытыми.
- [x] Реализован deterministic Aggregator с проверкой claims/evidence/коллизий и `WORKER_MISSING`; тесты добавлены, прогон ожидается.
- [x] Реализован Presentation Finalizer → `ReportView` и Python-проверка ID; есть deterministic fallback. Вердикты/evidence в нём не изменяются. Тесты добавлены, прогон ожидается.
- [ ] Прогнать тесты динамического fan-out 1/2/3 через `Send`, reducer `branch_results` и отсутствие shared `messages` между workers. Код написан; реальная нагрузочная проверка параллельности ещё нужна.
- [ ] Запустить новый `tests/agents/test_company_worker_contracts.py` и ранее добавленные тесты; исправить ошибки запуска и совместимости с GigaChat/Ollama `with_structured_output`. Unit tests Planner/Finalizer/fan-out — после их реализации.

## P1 — сервис, HITL и проверки преподавателя

**Дополнительный чек-лист к этому этапу:** [заметки по лекции 4](../hw2/LECTURE4_SERVICE_NOTES.md) (28.11.2026). Не дублировать их здесь целиком.

- [ ] Выбрать механизм **session lock** с межпроцессной гарантией (Postgres CAS/active-run либо подтверждённая гарантия Server+BFF); тест с двумя одновременными сообщениями.
- [ ] Согласовать API lifecycle: **stream нужен**, но **собственную очередь фоновых задач не делаем**; выбрать sync/stream или Server-managed runs и убрать необоснованные обещания `202` из контрактов.
- [ ] Утвердить три внешних response DTO: `answer`, `needs_confirmation`, `error`; маппинг из внутренних run statuses.
- [ ] Проектировать auth через FastAPI `current_client` + test Bearer token из env, без `client_id` в body.
- [ ] Зафиксировать конкретный `Idempotency-Key` scope и конфликт одинакового ключа с различным payload.


- [ ] FastAPI endpoints: `POST /sessions`, `POST /sessions/{id}/messages`, `GET /sessions/{id}`, `GET /runs/{id}`, `GET /runs/{id}/events`, `POST /sessions/{id}/confirm`, `GET /health`.
- [ ] Auth/session ownership/limits, persisted idempotency ledger и lock/version для «один активный run», `409` при конкурентном запросе; `202` для долгого run.
- [ ] Checkpoint/restore: та же session и pending approval переживают process restart; тест без удаления Postgres volume.
- [ ] SSE streaming с безопасным redaction, никакого raw tool payload / chain-of-thought / секретов.
- [ ] Retry/timeouts/budgets для модели и tools; ошибку зависимого claim отображать без выдуманного verdict.
- [ ] **Prompt injection fixture в tool result:** враждебная инструкция не меняет права, HITL, tool schema, verdict.
- [ ] Реализовать `scripts/run_hw2_scenarios.py` с **5 HTTP-сценариями**: happy path, HITL 1–3 компании, restart, fault/concurrency/idempotency, injection.
- [ ] Реально запустить сценарии и сохранить наблюдаемые результаты (не считать выполнение по написанному скрипту).

## P2 — UI, наблюдаемость и документация

- [ ] Выбрать `agent-chat-ui` через FastAPI adapter или свой минимальный React/Vite UI; browser не ходит напрямую в Agent Server.
- [ ] Карточка согласования плана с approve/reject/comment, отображение статусов и восстановление сессии.
- [ ] Интерактивная карточка `ClaimVerdict` + раскрытие `EvidenceBlock` по `evidence_id`; вердикты/ID берём из domain report, не из LLM Finalizer.
- [ ] Langfuse traces: модели, tools, ветви, latency, tokens, errors, no sensitive raw payload in public API.
- [ ] README запуска и финальная самопроверка всех 10 баллов по [HOMEWORK_REQUIREMENTS](../hw2/HOMEWORK_REQUIREMENTS.md).

## После HW2 / не в критическом пути

- [ ] Отдельное eval «обычный create_agent vs iterative novelty/stopping» (FIRE), оценить число вызовов/токены/качество.
- [ ] По желанию: расширить mock golden scenarios до 15+, внешние AVeriTeC/FEVER и мультимодальность — см. [datasets.md](datasets.md).
- [ ] Дополнительное сравнение LangGraph / Deep Agents и MCP-адаптеры, только после сдачи.

**Источник единой архитектуры:** [../hw2/ARCHITECTURE.md](../hw2/ARCHITECTURE.md) + [../hw2/APPLICATION.md](../hw2/APPLICATION.md). История обзора — [repositories.md](repositories.md).
