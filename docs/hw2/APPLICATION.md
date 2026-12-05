# HW2 — Application / Domain workflow и межагентные контракты

**Статус:** согласованная основа доменного дизайна + открытые вопросы к реализации (25.11.2026). Классы ниже **проектные**, не отражают готовый код. Runtime и HTTP-инфраструктура — [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Предметная задача и три агентные роли

Пользователь присылает произвольно перемешанные фактические утверждения об **одной, двух или трёх компаниях**. Не делим по длине текста или типу tools. **Три LLM-роли**: отдельный Planner/Orchestrator, 1–3 экземпляра **одного** Company Fact Checker, отдельный Finalizer/Presentation Agent. Между workers и Finalizer есть **детерминированный Aggregator**, не дополнительный агент.

```mermaid
flowchart TD
    U["User: смешанные claims"] --> P["Planner / Orchestrator"]
    P --> DEC{"Нужно уточнение?"}
    DEC -->|"да"| Q["Ask user"] --> P
    DEC -->|"нет"| V["Validation: 1–3 company groups, claim IDs"]
    V --> HITL["HITL: approve / reject / comment"]
    HITL -->|"comment"| P
    HITL -->|"reject"| STOP["Cancelled"]
    HITL -->|"approve"| JOB["Commit verification_job (idempotent)"]
    JOB --> FAN["Fan-out by company"]
    FAN --> W1["Fact Checker: company A"]
    FAN --> W2["Fact Checker: company B"]
    FAN --> W3["Fact Checker: company C"]
    W1 --> AGG["Aggregator (Python)"]
    W2 --> AGG
    W3 --> AGG
    AGG --> FIN["Finalizer / Presentation Agent"]
    FIN --> UI["ReportView + domain data → UI cards"]
```

Число ветвей динамическое: 1/2/3 по количеству согласованных компаний.

**Стадия 1 — Planner.** Извлекает атомарные проверяемые claims из текста (желательно одним structured-output LLM-вызовом, если уточнение не нужно), назначает стабильные `claim_id`, группирует по `company_id` и формирует `VerificationPlan`. Может запросить уточнение при неоднозначности. Возможные операции `think`, `ask_user`, `submit_plan/dispatch` — **не принято**, будут ли они LLM-facing tools, или структурированный ответ + LangGraph routing. В любом случае Planner **не запускает** workers до серверного HITL; модель не должна обходить `interrupt`. Комментарий пользователя пересобирает план и требует нового одобрения.

**Стадия 2 — Worker.** По одной компании получает только её claims и проверяет их через доступные предметные tools, возвращая структурированные verdicts + EvidenceBlocks. Worker не видит других компаний, не выбирает и не валидирует company ID. Принимаем **предположение учебного эксперимента: orchestrator правильно маршрутизирует claims**, без дополнительных company-mismatch checks. Нужны данные трёх компаний в существующих capabilities.

**Стадия 3 — Aggregator + Finalizer.** Aggregator связывает `claim_id` с результатами, объединяет evidence registry, проверяет полноту и ссылочную целостность; Finalizer получает валидированные доменные данные и пишет **только presentation structure** (заголовки, краткие объяснения, порядок). Не пересматривает факты, суммы, verdicts и доказательства. Frontend рендерит карточки по IDs.

### Источник синтетических данных (рефакторинг 28.11.2026)

Синтетические fixtures сведены в `src/fact_checker/capabilities/data/`: `companies.py`, `company_knowledge.py`, `financial_data.py`, `converter.py`. Отдельных констант для старого «Лепестка» больше нет: профили и финансовые данные индексированы единственным верхним ключом `company_id`. `companies_catalog.py` содержит только типы/методы `Company` и `CompanyCatalog`; **`bootstrap.py`** создаёт каталог и общие сервисы из fixtures. Для `get_info`/`get_data` старые запросы без `company_id` по умолчанию обращаются к `lepestok`; runtime-инструменты получают scope из `CompanyContext`. Это изменение кода, но прогон тестов на локальном Mac ещё требуется.

### Реализован Company Worker (28.11.2026; тестовый прогон ожидается)

В `agents/simple_fact_checker` оставлен **один графовый вариант** (`create_fact_checker_graph`) с внутренним `create_agent` и `ToolErrorMiddleware`. Убраны `ONLY_AGENT` и standalone middleware. Граф принимает `task: CompanyTask` и отдельный `CompanyContext(company_id)` через runtime context; прежний вызов `messages` сохранён как совместимость с ДЗ1. Строгий worker-режим требует совпадающий явный company context. При выполнении `task` маршрут — `agent → build_company_result → END`, при исчерпании лимита — `agent → finalize_on_budget → END`. Название `finalize_on_budget` **не обозначает** будущий глобальный Presentation Finalizer.

Рабочие Pydantic-модели (в отличие от исходных эскизов ниже) теперь находятся в `agents/simple_fact_checker/graph/contracts.py`: `Claim`, `CompanyTask`, `EvidenceBlock`, `ClaimVerdict`, `CompanyResult`, `VerificationDraft`. Реестр evidence формируется **кодом** в `graph/evidence_service.py` из настоящих `ToolMessage`; успешные ответы tools имеют источник, payload и глобально устойчивый ID вида `ev_<hash>` (хеш от company ID, tool name и нормализованного payload). Ошибочные ответы tools не становятся доказательствами; `think` больше не входит в инструменты Company Worker. Отдельный `model.with_structured_output(VerificationDraft)` формирует проект вердиктов; Python проверяет покрытие утверждений, дублирование и все ссылки `evidence_ids`. Любая ошибка генерации/валидации ведёт к `INSUFFICIENT_EVIDENCE`, не к выдуманному `SUPPORTED`. На ветке `finalize_on_budget` задачи получают `INSUFFICIENT_EVIDENCE` без дополнительного LLM-вызова. Проверка ссылок **не является** доказательством смысловой правильности вердикта и не гарантирует устойчивость к prompt injection; эти тесты ещё нужны.

Лимит рекурсии задаётся дефолтной конфигурацией графа (80) с возможностью override вызывающим кодом; внутренний узел больше не поднимает низкий лимит через `max(..., 80)`. Зарегистрированы три варианта LangGraph Dev: `graph`, `graph_unavailable`, `graph_prompt_injected`. Offline-тесты добавлены, но **на локальном Mac ещё не запущены**. Базовая `messages`-совместимость остаётся временно, пока не переведём все entrypoints и тесты на `CompanyTask`.

### Готова первая версия общего LangGraph workflow (28.11.2026; тесты ожидаются)

Реализованы отдельные модули:
- `agents/planner/agent.py` + `planner/contracts.py`: Planner формирует `VerificationPlan` через `model.with_structured_output`, использует `CompanyCatalog`. Python валидирует 1–3 CompanyTask, уникальность компаний и `claim_id`.
- `agents/aggregator/service.py`: **детерминированный** Aggregator, без LLM. Проверяет coverage, IDs, принадлежность evidence своему worker и коллизии. При отсутствующем branch возвращает `INSUFFICIENT_EVIDENCE / WORKER_MISSING`.
- `agents/presentation_finalizer/agent.py` + `contracts.py`: отдельный **LLM presentation agent**, выдающий только `ReportView` (`title`, секции, карточки с `claim_id`). Результат Python проверяет на точное покрытие ID. Ошибка → детерминированный fallback. Сырые tool outputs и реестр evidence в prompt этого агента не передаются.
- `agents/main_graph/graph.py`: общий `StateGraph` с узлами `planner → review_plan (interrupt) → dispatch (Send 1–3) → company_worker → aggregator → presentation_finalizer`. `branch_results` используют list reducer; в начале нового плана они сбрасываются через `Overwrite([])` (чтобы повторный запрос в том же thread не смешал результаты). Каждый Send получает только свой `CompanyTask`, worker — явный `CompanyContext(company_id)`, общих `messages` между ветвями нет.

**HITL:** `interrupt()` выдаёт `{kind: "plan_approval", action_id, plan_hash, plan, allowed_decisions}`; `Command(resume={"action_id": "...", "decision": "approve" | "reject" | "comment", "comment": ...})`. `approve` запускает fan-out, `reject` завершает, `comment` возвращает к Planner (до 3 версий плана). Для локального запуска требуется checkpointer и постоянный `thread_id`; Agent Server предполагается настроить отдельно. Пока **нет** HTTP auth, ownership/TTL/idempotency ledger и подтверждённого внешнего side effect, который требует преподаватель: это отдельный сервисный этап.

**Entrypoints:** `langgraph.json` содержит `main_graph` (основной) и отдельно `graph`, `graph_unavailable`, `graph_prompt_injected` для прямого теста Company Worker. Добавлен `tests/agents/test_main_graph.py` с проверками 1/2/3 ветвей, approve/reject/comment, частичного отказа, fallback и contract guards. Файлы созданы; запуск тестов и smoke-тест с реальным `ToolStrategy` / `with_structured_output` **ещё не подтверждены**.

### Уточнение архитектуры: Planner / Presentation Finalizer (28.11.2026)

**Окончательное решение:** оба компонента являются самостоятельными агентами через `create_agent(tools=[think], response_format=ToolStrategy(Schema))`. У `Planner` итоговая схема `VerificationPlan`, у `Presentation Finalizer` — `ReportView`. При необходимости модель вызывает `think(note)` несколько раз, затем выбирает специальный structured-output tool, который LangChain создаёт из Pydantic-схемы. Это завершает agent loop и возвращает `result["structured_response"]`; вручную писать `submit_verification_plan` / `submit_report_view` с `return_direct=True` больше не нужно.

Внешний workflow читает только валидированный `structured_response`, а не последний текст LLM. Pydantic-валидация внутри `ToolStrategy` может запускать исправление ошибок моделью; затем выполняются наши дополнительные проверки целостности. Для Presentation Finalizer плохая структура или неверные `claim_id` приводят к детерминированному fallback. Здесь **ToolStrategy — не одиночный `model.with_structured_output`**: `create_agent` сохраняет цикл tool calls.

**Aggregator не агент** и не использует LLM. Он находится в `agents/main_graph/aggregator.py`; главный граф — `agents/main_graph/graph.py`. Planner и Presentation Finalizer находятся в своих подпапках внутри `agents/`.

**Статус:** код и офлайн-заглушки для Pydantic-as-tool обновлены, но тесты на Mac и реальное поведение GigaChat/Ollama с `ToolStrategy` ещё необходимо проверить.

### Рефакторинг структуры Company Worker и общего инструмента `think` (28.11.2026)

`agents/simple_fact_checker/` разделён по ответственности на **`agent/`** и **`graph/`**:

- `agent/agent.py`: `create_simple_fact_checker`, middleware бюджеты/tool errors; `agent/tools.py`: только три data tools (`get_company_info`, `get_financial_data`, `convert_currency`); `agent/context.py`: `CompanyContext`; `agent/prompts.py`: системный prompt инструментария; `agent/constants.py`: лимит вызовов модели.
- `graph/graph.py`: внешний StateGraph и вершины `agent → build_company_result / finalize_on_budget`; `graph/contracts.py`: `Claim`, `CompanyTask`, `CompanyResult`, `EvidenceBlock`, `ClaimVerdict`, `VerificationDraft`; `graph/evidence_service.py`: детерминированный сбор evidence из ToolMessage, формирование stable IDs, валидация draft-вердиктов; `graph/prompts.py`: structured verdict и budget finalization prompts; `graph/constants.py`: значение по умолчанию для recursion limit.
- Общий `agents/tools.py` содержит **один переиспользуемый инструмент `think(note: str)`**, подключённый в Planner и Presentation Finalizer. Внутри Company Fact Checker `think` больше нет: он проверяет факты только через три data tools.
- Все активные импорты entrypoints/workflow/tests приведены к новым путям. `evidence_service` — **чистая детерминированная логика**, а не БД или внешний сервис; его место в graph/ объясняется тем, что он преобразует tool history в доменный `CompanyResult`.

Это архитектурная организация конкретного учебного проекта; не является автоматическим глобальным шаблоном для всех агентов. После рефакторинга `pytest` необходимо запустить на локальном Mac; здесь доступен только файловый коннектор.

## 2. Что передаётся между стадиями

| Граница | Передача | Не передаём вместо контракта |
|---|---|---|
| User → Planner | original text + каталог известных компаний | Готовые выводы |
| Planner → review | `VerificationPlan` с атомарными `Claim` и стабильными IDs | Одну строку свободного текста |
| Review → dispatch | только approved immutable plan | Произвольный `dispatch` из LLM |
| Dispatch → worker | в **state/input** `claim_id + text`; в **runtime context** `company_id` | `company_id` как LLM-facing tool argument |
| Worker → Aggregator | `CompanyResult`: `ClaimVerdict` + `EvidenceBlock` | Полную историю tool сообщений как единственный результат |
| Aggregator → Finalizer | единый доменный результат + реестр evidence | Просьбу заново судить о доказанности |
| Finalizer → UI | `ReportView` с отсылками по `claim_id`; доменные данные остаются отдельными | HTML/JS, выдуманные evidence IDs |

**Runtime context и сервисы:** ранее в ДЗ1 сервисы привязывались замыканиями к одной компании; теперь **общие экземпляры** сервисов видят данные всех трёх компаний, а tools извлекают `company_id` из `runtime.context` текущего worker и передают сервисам. Например LLM вызывает `get_financial_data(metric="revenue", start_month=3, end_month=3)`, а реализация инструмента внутри выполняет `financial_service.get_data(company_id=runtime.context.company_id, ...)`. Параметра `company_id` в схеме tool для LLM **нет**.

## 3. Базовые Pydantic-контракты

Это **черновик**: при реализации уточнить импорты LangGraph, значения полей, типизацию payload, reducer semantics и format of pending approval.

```python
from typing import Any, Literal
from pydantic import BaseModel, Field

Verdict = Literal["SUPPORTED", "REFUTED", "INSUFFICIENT_EVIDENCE"]

class Claim(BaseModel):
    claim_id: str
    company_id: str
    text: str
    # Позже: исходный span/цитата, verifiable и reason.

class CompanyTask(BaseModel):
    company_id: str
    claims: list[Claim]

class VerificationPlan(BaseModel):
    tasks: list[CompanyTask] = Field(min_length=1, max_length=3)
    clarification_question: str | None = None

class EvidenceBlock(BaseModel):
    evidence_id: str
    source: str
    title: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)

class ClaimVerdict(BaseModel):
    claim_id: str
    verdict: Verdict
    explanation: str
    evidence_ids: list[str] = Field(default_factory=list)
    error_code: str | None = None

class CompanyResult(BaseModel):
    company_id: str
    claims: list[ClaimVerdict]
    evidence: list[EvidenceBlock]

# Выход финального presentation-агента. НЕ содержит новых
# verdict/evidence_ids; эти поля берёт frontend из доменной модели.
class ClaimCard(BaseModel):
    claim_id: str
    heading: str
    short_explanation: str

class CompanySection(BaseModel):
    company_id: str
    heading: str
    cards: list[ClaimCard]

class ReportView(BaseModel):
    title: str
    sections: list[CompanySection]
```

**Согласование разных черновиков:** в раннем проекте `ClaimVerdict` содержал `company_id` и `evidence_summary`; в новом варианте компания привязана контейнером `CompanyResult`, evidence вынесены в реестр и связаны через `evidence_ids`. Это наш **текущий базовый проект контракта**; не дублировать содержимое блока в каждом вердикте. Поддерживать `claim_id` сквозным, `company_id` на уровне плана/результата и runtime context worker.

## 4. Evidence registry — заимствуем принцип, не реализацию AgentFact

**Каждый worker создаёт отдельные EvidenceBlocks** (данные и provenance) и ClaimVerdicts (решения, ссылки по `evidence_ids`). Один evidence block может поддерживать несколько claims. ID уникальны в масштабе **всего отчёта**, включая параллельные workers и возможные restart/retry (например UUID или namespace+стабильный идентификатор). Нельзя начинать нумерацию с нуля в каждой ветви без namespace.

Aggregator **кодом** проверяет, что:
- каждый `claim_id` из approved plan имеет ровно один итог либо явный непроверенный verdict;
- у каждого evidence ID есть зарегистрированный блок и нет коллизий;
- никакой worker не перезаписывает чужие результаты; при частичном отказе другие ветви остаются;
- суммы и конвертации вычисляются capability, а не самим LLM.

Непроверенные/ошибочные claims могут получать `INSUFFICIENT_EVIDENCE` и `error_code`. Пустой tool result и технический отказ различаются. Конкретный способ persistence `EvidenceBlock` и стабильность ID при retries ещё решить.

## 5. Финальная карточка и разделение domain/UI

Пример **иллюстративный, не реальные показатели**:

```text
┌────────────────────────────────────────────────────────────────────┐
│ Компания «Лепесток»                               [SUPPORTED]       │
│ Утверждение: выручка в марте 2025 года > 10 млн руб.               │
│                                                                    │
│ Объяснение Worker: по полученным данным превышение — 2,4 млн руб.  │
│                                                                    │
│ [EV-003] Финансы — март 2025                 [Раскрыть evidence]     │
│          Выручка: 12,4 млн руб.; FinancialDataService              │
└────────────────────────────────────────────────────────────────────┘
```

UI связывает `ReportView.sections[].cards[].claim_id` с конкретным `ClaimVerdict`, откуда берёт **вердикт и ссылки на EvidenceBlocks**. Нажатие/hover по evidence ID раскрывает `title`, `summary`, числовые значения и источник. Можно группировать по компании, подсвечивать статус, раскрывать дополнительные сведения. **Не нужно повторно вызывать LLM**, чтобы показать доказательство.

**Finalizer / Presentation Agent** — отдельный агент после Aggregator, не Planner и не повторный Fact Checker. Его prompt ограничен подготовкой UI-текста и `ReportView`. Domain report остаётся immutable; deterministic validation проверяет принадлежность карточек ожидаемым `claim_id/company_id`, а UI не использует verdict и IDs, выдуманные моделью. Если Finalizer падает, возможно fallback на детерминированный `ReportView` (решить при реализации).

## 6. State, бюджеты и тестируемые инварианты

Планируемый graph state: `messages`, `original_text`, `claims`, `plan`, `pending_approval(action_id,plan_hash,expires_at)`, `branch_results`, `evidence_registry`, `final_report`, `report_view`, `run_status`, budgets/deadline. Решение по reducers и конфликтам параллельных записей — до реализации.

**Контроль:** cap 1–3 компаний; уникальные IDs и полное покрытие; единственная точка merge; branch-local memory/outputs; model/tool budgets и timeout; защита от prompt injection через tool data. Система **не должна** выдавать убедительный verdict при недостатке evidence.

HITL двух видов: (a) Planner может запросить уточнение; (b) пользователь утверждает конкретный `VerificationPlan` перед создаваемым/запускаемым `verification_job`. Это разные действия. Confirm/revise — через backend, обязательное согласование нельзя заменить ответом LLM.

## 7. Решения после обзора внешних репозиториев

- **FactAgent:** атомаризация claims и structured output; не копировать многоуровневый supervisor ради стадий, являющихся обычными LLM-вызовами.
- **FIRE:** адаптивный retrieval и **семантическое обнаружение повторяющихся queries/evidence** (SentenceTransformer) — референс для будущего эксперимента, **не обязательная функциональность HW2**.
- **AgentFact:** evidence IDs, выбор доказательств и explanation layer; но их `str(context)`, текстовые IDs и повторное изменение veracity в explainer не подходят. **Сохраняем принцип, а не код.**
- **Iterative Question Generation:** следующий вопрос по текущим evidence/stance и сравнительный eval; без добавления в основной runtime.
- **Fact Checker Agent (faisalimam1):** narrow tool wrapper, deterministic provenance/citation checks, недоверенные tool results.
- **Multi Agent Fact Checker и прочие из группы A:** не копируем архитектуру ради большего числа LLM-ролей.

История и ссылки — [../plan/repositories.md](../plan/repositories.md).

## 8. Открытые решения

1. Нужно ли Planner реальное tool calling (`think`, `ask_user`, `dispatch`) или достаточно одного structured-output LLM и graph routing? В обоих случаях корректный HITL — кодом.
2. `EvidenceBlock.data`: словарь MVP или typed union `FinancialEvidence | CompanyEvidence | CurrencyEvidence`?
3. Генерировать ли один `ReportView` агентом всегда или для простых результатов хватит шаблона? Где deterministic fallback?
4. Показать `ReportView` с domain data единым ответом или раздельными endpoints?
5. Как вычислять IDs, хранить evidence и делать повторное исполнение идемпотентным?
6. Нужен ли эксперимент «обычный create_agent vs explicit continue/finalize/novelty» после сдачи HW2?

**Не включать в MVP без отдельного решения:** мультимодальность, обширные веб-бенчмарки, отдельного Query Critic, многократный supervisor loop и защиту от неверного company routing (принятое предположение корректности).
