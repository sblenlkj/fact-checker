# Fact Checker — актуальный план: Homework 2

**Обновлено:** 25 ноября 2026. **Статус:** проектирование ДЗ2 после рабочего baseline ДЗ1. Это **план действий**, не список выполненных функций. Подробности реализации и контракты находятся только в `docs/hw2/`.

## 1. Зачем это делаем

Цель текущего этапа — получить воспроизводимый Fact Checker HTTP-сервис с долговременным состоянием и HITL, одновременно изучая LangGraph orchestration, параллельный fan-out и передачу **типизированных данных** между агентными ролями.

**Принцип приоритета:** сначала баллы/требования преподавателя и рабочее восстановление состояния, затем добровольные архитектурные эксперименты и оформление карточек. Не заменять реализацию новыми обзорами GitHub.

## 2. Канонические документы HW2

- [README — карта документов и статус](../hw2/README.md)
- [ARCHITECTURE — сервисная инфраструктура, альтернативы и API](../hw2/ARCHITECTURE.md)
- [APPLICATION — граф, контракты, evidence registry, Finalizer и UI](../hw2/APPLICATION.md)
- [HOMEWORK_REQUIREMENTS — требования курса и проверочные сценарии](../hw2/HOMEWORK_REQUIREMENTS.md)

**Операционный список задач:** [TODO.md](TODO.md). Не дублируем подробные схемы, API-таблицы или Pydantic-модели в этой папке.

## 3. Этапы реализации (порядок и критерии перехода)

| Шаг | Что сделать | Условие завершения |
|---|---|---|
| **0. Runtime feasibility** | Проверить LangGraph Agent Server build/start/SDK/interrupt/checkpoint/лицензию. Если недоступен — выбрать own FastAPI/worker + Postgres checkpointer. | Выбран **рабочий** путь, сохраняемый thread и resume проверены |
| **1. Domain models + mocks** | Три набора данных компаний, единые capabilities и tools с `company_id` из runtime context; типизированные Claim/Plan/Verdict/Evidence/ReportView | Unit tests контрактов и evidence IDs; baseline ДЗ1 не сломан |
| **2. LangGraph workflow** | Planner (extract/group/ask_user), approve interrupt, динамический fan-out 1–3 Company Fact Checker, Aggregator, отдельный Finalizer | E2E: 1/2/3 компании, resume, корректные IDs, понятная карточка |
| **3. HTTP/BFF + persistence** | sessions/runs/confirm/SSE, Postgres metadata, idempotency/ownership/concurrency, retries/errors | Проверки через HTTP; restart без потери state |
| **4. Минимальный UI** | Чат, план с approve/reject/comment, прогресс, отчёт с EvidenceBlocks по клику | UI показывает те же гарантированные доменные данные, что API |
| **5. Защита + пять сценариев** | Prompt injection из tool output, service failure, HTTP repeat/409, HITL и restart, runner `scripts/run_hw2_scenarios.py` | Все 5 запускаются из Compose-окружения и фиксируют assertions |
| **6. Финальная сдача** | README запуска, ключи через env, известные ограничения, демонстрация, проверка критериев | Сценарии реально выполнены, статус и артефакты задокументированы |

Это **логические этапы**; некоторые задачи можно делать параллельно после выбора runtime.

## 4. Основные архитектурные решения — не переносить сюда код

- Делим не по tools или длине, а **по компаниям**: на входе 1–3 компании, один worker на компанию.
- Planner может уточнять у пользователя. Перед запуском workers обязательно показываем `VerificationPlan` и проводим HITL.
- У workers `company_id` в runtime context; LLM-facing tool schema его не содержит. Сервисы общие.
- Worker возвращает структуру `CompanyResult` с `ClaimVerdict` и `EvidenceBlock`; ссылки по `evidence_ids`, не по свободному тексту.
- Aggregator — deterministic, Finalizer — отдельный presentation agent, не меняющий факты; frontend раскрывает блоки без нового LLM.
- **Persistence**: основной вариант — Agent Server + Postgres/Redis, fallback — LangGraph `compile(checkpointer=PostgresSaver/AsyncPostgresSaver)` под FastAPI/worker.
- **Оценочный риск:** нужно доказать действие с последствиями, не только кнопки согласования плана. Кандидат — idempotent persisted `verification_job`, запасной вариант — `publish_report`.
- О правильности маршрутизации `company_id` orchestrator договорились как об учебном предположении; отдельный защитный слой не разрабатываем.

Детали — строго в [APPLICATION](../hw2/APPLICATION.md) и [ARCHITECTURE](../hw2/ARCHITECTURE.md).

## 5. Что считается обязательным, а что отложено

**По ДЗ2 из конспекта лекции:** HTTP-сервис и persistent sessions (3 балла), отдельный HITL с последствиями (2), injection через результат tool (3), пять запускных сценариев (2); дедлайн **06.12.2026 23:59**. Сверить с оригиналом при необходимости. Техническая декларация не заменяет проверку.

**Наш осознанный дополнительный объём:** Planner, 1–3 subagents, Finalizer, карточки, observability; выполнять в пределах срока, упрощать UI прежде чем жертвовать persistence/HITL/injection.

**Отложенные исследования:** FIRE (новизна evidence и stopping), iterative query generation, open-web benchmark, Deep Agents-vs-StateGraph, MCP для всех сервисов, мультимодальность. Не входят в критический путь HW2.

## 6. Материалы, сохранённые для истории

- [repositories.md](repositories.md) — завершённый обзор семи GitHub-проектов; архив идей, не текущий список на исследование.
- [datasets.md](datasets.md) — прежние бенчмарки и идея 15+ сценариев; **не подменяет пять сценариев конкретно ДЗ2**.
- [archive/hw2-2026-11-25](archive/hw2-2026-11-25) — предыдущие черновики HW2 (содержимое сохранено без удаления).

**Не считать** старые записи о двух ветвях по типу данных или «двух субагентах только для сложного запроса» актуальной архитектурой: теперь динамически 1–3 компании и одинаковые workers.
