# Архитектура Fact Checker

**Назначение:** зафиксировать организацию репозитория и границы ответственности, которые можно развивать и потенциально переиспользовать в других агентных проектах. Это **проектное правило**, а не утверждение о том, что все компоненты уже реализованы.

**Референс:** [Oil & Gas Analyst](https://github.com/sblenlkj/oil-gas-analyst), прежде всего [docs/architecture.md](https://github.com/sblenlkj/oil-gas-analyst/blob/main/docs/architecture.md), `capabilities/forecasting`, `adapters/inbound/langgraph_agent` и `entrypoints/langgraph_agent.py`. Идеи адаптированы к Fact Checker: здесь агент находится в отдельном `agents/`, а не в inbound adapters.

## 1. Принцип

Строим систему **вокруг возможностей (capabilities)**, а не вокруг фреймворка, способа запуска или конкретного агента.

`capabilities` намеренно объединяет части domain и application: доменные модели/правила, прикладные операции/сервисы и, **если нужны**, порты для внешних зависимостей. Мы не вводим отдельные слои domain/application ради чистоты схемы.

Основные ограничения:
- Сервисные операции должны оставаться доступны без LangChain/LangGraph, MCP, FastAPI и конкретного LLM.
- Агенты оркестрируют возможности и предоставляют их как tools; бизнес-правила не дублируются в промптах или инструментах.
- Внешние реализации зависимостей при наличии порта размещаем в adapters; сама capability зависит от **контракта порта**, не от конкретного адаптера.
- `entrypoints` — место создания объектов и соединения зависимостей (composition root), а не место бизнес-операций.
- Создаём только те абстракции, за которыми сейчас есть конкретная задача. Порты и адаптеры **опциональны**, особенно для in-memory прототипа.

## 2. Каталоги и ответственность

### `capabilities/`

Автономные прикладные возможности, например `company_knowledge`, `financial_data`, `converter`. Каждая может содержать:
- `models.py` — модели запросов, результатов и значимых данных;
- `data.py` — фиксированные in-memory данные для простого baseline;
- `service.py` — операции и бизнес-правила;
- `exceptions.py` — ожидаемые ошибки своей области;
- `port.py` — интерфейс к внешнему источнику **только если он действительно нужен**.

`capabilities/base_exceptions.py` может содержать общий базовый тип ожидаемой ошибки, если он помогает единообразно транслировать ошибки на границе tools. Capability **raise-ит** typed exception и не обязана возвращать LangChain `ToolMessage` или агентный `ToolResult`.

### `adapters/`

Реализации границ с внешним миром:
- `outbound/` — конкретные LLM-провайдеры, tracing/observability, DB-клиенты, внешние API, когда они появятся;
- `inbound/` — возможные будущие MCP / HTTP / другие способы доступа к capabilities.

**На текущем этапе inbound adapters нет.** Tool-обёртки одного агента пока находятся в `agents/simple_fact_checker/tools.py`. Это осознанное упрощение, а не запрет на будущий перенос. Если у capability появится настоящий порт (например, `FinancialDataRepository`), SQLite/HTTP реализация будет находиться в adapter или в выделенном инфраструктурном модуле; выбор места внутри `adapters/outbound` уточняется при реализации.

### `agents/`

Конкретные агентные приложения и их orchestration:
- `agent.py` — внутренний `create_agent`, инструменты и middleware контроля бюджета;
- `graph.py` — внешний `StateGraph` с conditional routing и отдельным LLM-узлом финализации;
- `tools.py` — фабрика `create_tools(app)` создаёт LLM-visible инструменты с примитивными аргументами и замыканиями на сервисы; ожидаемые ошибки обрабатывает `ToolErrorMiddleware` в агенте;
Сервисы создаются в `capabilities/bootstrap.py` (`App` / `create_app()`), а `agents/` получает готовый контейнер при сборке.

Агент может зависеть от LangChain/LangGraph. Capability — нет. По мере роста можно добавить другие агенты рядом с `simple_fact_checker/`, не меняя организацию сервисов.

**Сервисы не равны agent state.** В текущем варианте объекты сервисов захватываются замыканиями инструментов при сборке агента; сообщения, шаги и checkpoint-данные относятся к agent state. Для будущих динамических request-scoped зависимостей можно вновь исследовать LangChain runtime context.

### `core/`

Небольшой общий технический код: настройки, логирование, действительно общие вспомогательные типы. Не хранить здесь доменную логику, сервисы компании или специфические инструменты агента. Текущий `core/config.py` уже использует provider-specific settings; стиль настройки описан в [`rules/CONFIG_STYLE.md`](rules/CONFIG_STYLE.md).

### `entrypoints/`

Composition root: прочитать настройки, создать зависимости и outbound adapters, собрать `App`, LLM и внешний граф. CLI сейчас отсутствует; entrypoint не выполняет orchestration или проверку фактов.

## 3. Существующий каркас

```text
src/fact_checker/
├── adapters/
│   └── outbound/
│       ├── llm/
│       │   ├── gigachat.py
│       │   └── ollama.py
│       └── observability/
│           └── langfuse.py
├── agents/
│   └── simple_fact_checker/
│       ├── agent.py
│       ├── graph.py
│       ├── prompts.py
│       └── tools.py
├── capabilities/
│   ├── bootstrap.py
│   ├── base_exceptions.py
│   ├── company_knowledge/
│   │   ├── data.py
│   │   ├── exceptions.py
│   │   ├── models.py
│   │   ├── service.py
│   │   └── unavailable_service.py
│   ├── financial_data/
│   │   ├── data.py
│   │   ├── exceptions.py
│   │   ├── models.py
│   │   └── service.py
│   └── converter/
│       ├── data.py
│       ├── exceptions.py
│       ├── models.py
│       └── service.py
├── core/
│   ├── config.py
│   └── logger.py
└── entrypoints/
    ├── langgraph_dev.py
    └── simple_fact_checker.py
```

Сейчас три in-memory capabilities, `create_agent`, tools через замыкания, общий prompt и внешний `StateGraph` реализованы; CLI удалён. LangGraph Dev экспортирует четыре варианта через entrypoint без дополнительных hosting-графов. Наличие кода не означает, что выполнена end-to-end проверка на реальном LLM-провайдере. Идеи fan-out и multi-agent остаются будущими исследованиями.

## 4. Направление зависимостей

```text
entrypoints (создание и связывание объектов)
   ├── adapters/outbound  (конкретные провайдеры)
   └── agents             (агент + tool adapters)
          │
          └── capabilities (модели, сервисы, исключения, при нужде ports)
                    ▲
                    └── outbound adapters реализуют ports

core — небольшие общие технические механизмы
```

Точнее: *capability* использует абстракцию порта; **entrypoint внедряет** конкретную реализацию адаптера. Прямого импорта конкретного адаптера из capability не должно быть. При отсутствии внешней зависимости capability может просто реализовать in-memory сервис без порта.

## 5. Ошибки и tool boundary

```text
LLM tool call → schema validation → tool wrapper → capability service
                                                 ├── result
                                                 └── raise typed exception
                      ← normalized result / readable error
```

- Ошибки предметной области — в `capabilities/<name>/exceptions.py`; общий базовый тип — в `capabilities/base_exceptions.py`, если нужен.
- Tool пропускает **ожидаемые** capability exceptions, а `ToolErrorMiddleware` преобразует их в структурированное сообщение для LLM (`code`, безопасный `message`, `retryable`).
- Неожиданные исключения логируются на границе исполнения без выдачи traceback модели.
- Пустой результат и отсутствие данных не всегда являются ошибкой: это часть контракта конкретной операции.
- Retry зависит от категории сбоя и идемпотентности; tool/agent loop обязан быть ограничен.
- Провайдеры/ключи/права/request scope не должны выбираться LLM-аргументами.

## 6. Эволюция архитектуры

1. **ДЗ1:** in-memory capabilities, три tool-обёртки, один простой агент, централизованная сборка и понятные ошибки.
2. **Реальные источники:** добавляем ports там, где требуется подмена реализации, и outbound adapters для SQL/HTTP/банковских сервисов.
3. **Новые интерфейсы:** добавляем inbound MCP/API как альтернативные способы использовать те же capabilities, не заставляя их зависеть от агентного фреймворка.
4. **Другие агенты / orchestrations:** дополнительные каталоги в `agents/`, custom LangGraph или Deep Agents по реальной необходимости.

Это не обещания реализации в рамках ДЗ1. Конкретный scope первого агента — в [SIMPLE_FACT_CHECKER.md](SIMPLE_FACT_CHECKER.md).

## 7. Подход к поддержке этого документа

Здесь сохраняем **устойчивые правила устройства проекта и ответственности слоёв**. Текущие tool schemas, сценарии ДЗ и временные моки живут в документации конкретного агента; требования курса — в `docs/hw1/`. При появлении реальной зависимости обновлять соответствующий раздел вместо создания дублирующих «архитектурных правил».
