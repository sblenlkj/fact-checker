# Agent Structure — разбиение agent / graph

**Статус:** рабочее предпочтение, сформулировано на основе Fact Checker, 28.11.2026. Не является обязательной формой для каждого LangChain-агента.

## 1. Именование модулей

Для автономного agent-компонента рассматриваем такие файлы:

| Файл | Назначение |
|---|---|
| `agent.py` | Фабрика `create_agent(...)`, подключение tools, middleware и structured-response стратегии |
| `tools.py` | Tools, специфичные для данного агента (либо их фабрика с внедрёнными capabilities) |
| `prompts.py` | System prompt, правила взаимодействия и примеры, **без бизнес-логики** |
| `contracts.py` | Типизированные входы/выходы и Pydantic-модели, проверка инвариантов |
| `context.py` | Типизированный runtime context, **если он нужен** |
| `constants.py` | Именованные константы, относящиеся к агенту (например, лимиты) |

**Предпочитаем название `contracts.py`**, а не `schemas.py` или `models.py`, для публичных и межкомпонентных контрактов агента (input/output/state/result). Это **наше соглашение**, а не требование фреймворка. При этом `models.py` вполне уместен для моделей конкретной capability или внутреннего домена; `schema` остаётся корректным термином для формата данных.

**Не создаём файлы ради заполнения шаблона.** В простом Planner могут быть только `agent.py` и `contracts.py`. `prompts.py` и `constants.py` выделяем, когда это помогает читаемости или повторному использованию.

## 2. Agent и graph — разные области ответственности

Если `create_agent` сам завершает задачу, отдельная графовая обвязка не обязательна. Например, Planner и Presentation Finalizer используют `create_agent(..., tools=[think], response_format=ToolStrategy(...))` без собственного `graph/`.

Если агент участвует в **дополнительном внешнем StateGraph**, разделяем:

```text
agents/<component>/
├── agent/
│   ├── agent.py        # Tool-calling loop и middleware
│   ├── tools.py        # LLM-facing tools
│   ├── prompts.py      # Инструкции внутреннего агента
│   ├── contracts.py    # Только если у агентной части есть собственные контракты
│   ├── context.py      # Runtime context, если он нужен
│   └── constants.py    # Лимиты именно агента
└── graph/
    ├── graph.py        # StateGraph, nodes, edges, routing
    ├── contracts.py    # Graph state / task / result
    ├── prompts.py      # Prompts исключительно графовых LLM-узлов
    ├── constants.py    # Recursion limit и другие лимиты графа
    └── ...             # Сервисы/модули только при реальной обязанности
```

Здесь под `graph` понимаем **внешнюю обвязку**. Важно: `create_agent` сам использует LangGraph; наличие папки `agent/` не означает, что внутри нет графа.

## 3. Где должны находиться контракты и обработка evidence

Размещаем модель **там, где находится владелец контракта**, а не всё подряд в одной папке. Пример Fact Checker:

- `agent/context.py`: `CompanyContext` используется внутренними tools и runtime.
- `graph/contracts.py`: `CompanyTask`, `ClaimVerdict`, `EvidenceBlock`, `CompanyResult`, `VerificationDraft` описывают вход/выход внешнего Worker graph.
- `graph/evidence_service.py`: детерминированное извлечение доказательств из `ToolMessage`, ID и проверка ссылок. Это **обычный Python-сервис**, не LLM-агент и не внешнее хранилище.

Если одни и те же контракты позже начнут использовать независимые компоненты, можно вынести их в выделенный общий модуль. Не делать этого заранее.

## 4. Main graph — уровень приложения

У проекта может быть главный `StateGraph`, который организует несколько самостоятельных агентов, HITL и fan-out. В Fact Checker он назван **`agents/main_graph/`**, чтобы не смешивать `agent`, `graph` и `workflow` в названиях пакетов:

```text
agents/
├── tools.py                         # Общие tools (только реально переиспользуемые)
├── planner/                         # Самостоятельный агент
├── simple_fact_checker/
│   ├── agent/                       # Внутренний агент Worker
│   └── graph/                       # Внешний граф Worker
├── presentation_finalizer/          # Самостоятельный агент
└── main_graph/
    ├── graph.py                     # Общий StateGraph, HITL, fan-out
    └── aggregator.py                # Детерминированная агрегация, НЕ агент
```

Слово `workflow` остаётся полезным **описательным понятием**; здесь договорились не использовать его как название отдельного пакета для главного графа.

## 5. Инструменты и вызов structured output

- Tools, специфичные для агента, располагаем рядом с агентом, а не в графовой обвязке.
- Переиспользуемый `think(note)` в данном проекте находится в `agents/tools.py` и используется Planner / Presentation Finalizer; он **не нужен** Company Worker, который оставляет только свои три data tools.
- `response_format=ToolStrategy(Contract)` позволяет оставить agent loop и получить валидированный `structured_response`. В Fact Checker этот механизм применён к Planner и Presentation Finalizer. Не нужно путать его с одиночным вызовом `model.with_structured_output(...)`.

## 6. Проверки и оговорки

Это структура кода, а не доказательство качества. При переносе модулей проверяем импорты, LangGraph exports, тесты и provider smoke tests. Архитектурная красота не заменяет end-to-end проверки.

**Открытые вопросы:** насколько крупным должен стать агент, прежде чем выделять подпапки; где хранить действительно общие Pydantic-контракты; должны ли `context.py` и лимиты жить в agent- или graph-уровне при нескольких потребителях; как организовывать async вызовы вложенных графов.
