# Fact Checker

Небольшой учебный AI-агент для проверки утверждений по доступным внутренним данным. Сценарии — утверждения о вымышленной компании "Лепесток": кто ею руководит, какие у неё показатели и соответствуют ли числовые заявления данным с учётом валюты и фиксированного учебного курса.

Агент проверяет утверждения, вызывает необходимые инструменты и возвращает для каждого утверждения вердикт **SUPPORTED**, **REFUTED** или **INSUFFICIENT_EVIDENCE** с кратким объяснением. Если один сервис (инструмент) недоступен, остальные проверки продолжаются.

## Как устроен проект

- `src/fact_checker/capabilities/` — данные и три сервиса: сведения о компании, финансы за 2025 год, конвертация RUB/USD; `bootstrap.py` собирает контейнер `App`. `company_knowledge/unavailable_service.py` имитирует отказ.
- `src/fact_checker/agents/simple_fact_checker/` — `tools.py` (три предметных инструмента и необязательный `think`), `prompts.py` (инструкции), `agent.py` (`create_agent` и middleware), `graph.py` (внешний `StateGraph` и финализация по лимиту).
- `src/fact_checker/adapters/outbound/` — LLM-провайдеры (gigachat и ollama cloud) и Langfuse как вариант трессировки.
- `src/fact_checker/core/` — конфигурация и логирование.
- `src/fact_checker/entrypoints/langgraph_dev.py` и `langgraph.json` — четыре конфигурации для LangGraph Dev / LangSmith Studio.

Сервисы передаются инструментам через замыкания при сборке агента. Внешние источники, веб-поиск и базы данных не используются.

Папочка `docs` содержит мои заметки - они не обязательно аккуратно оформлены.

## Запуск в LangGraph Dev

Требуются Python 3.12+ и uv. Настройте `.env` по образцу `.env.example`: выберите `LLM_KIND` (`gigachat` или `ollama`) и укажите учётные данные выбранного провайдера. Для LangSmith можно использовать `.env.langsmith` по образцу `.env.langsmith.example`.

```bash
uv sync
uv run langgraph dev --config langgraph.json
```

Откройте LangSmith Studio по адресу, который выведет LangGraph Dev, выберите граф и отправьте запрос.

| Graph ID | Архитектура | Company Knowledge |
| --- | --- | --- |
| `only_agent` | Один `create_agent`, финализация через middleware | Работает |
| `graph` | Внешний `StateGraph` + `create_agent` | Работает |
| `only_agent_unavailable` | Один `create_agent` | Выбрасывает `SERVICE_UNAVAILABLE` |
| `graph_unavailable` | Внешний `StateGraph` + `create_agent` | Выбрасывает `SERVICE_UNAVAILABLE` |

**Трассировка.** Для LangSmith настройте `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` в `.env.langsmith`. Дополнительно можно отправлять трассы в Langfuse: включите `TRACING_ENABLED=true`, `TRACING_KIND=langfuse` и задайте `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` в `.env`.

## Демонстрационные сценарии

Тестовые данные: директор «Лепестка» — **Иванов Иван Иванович**, выручка марта 2025 года — **1 850 000 RUB**, выручка января–марта — **4 400 000 RUB**, курс — **90 RUB за 1 USD**. Вызовы ниже ожидаемые: модель может выбирать другой порядок и пропускать необязательный `think`.

### 1. Подтверждение факта

> Генеральный директор компании «Лепесток» — Иванов Иван Иванович.

Ожидаемый вызов: `get_company_info(topic="leadership")`. Итог: **SUPPORTED**. В конфигурации `*_unavailable`: **INSUFFICIENT_EVIDENCE**, поскольку источник о компании недоступен.

### 2. Опровержение числового утверждения

> Выручка компании в марте 2025 года составляла 2 000 000 рублей.

Ожидаемый вызов: `get_financial_data(metric="revenue", start_month=3, end_month=3)`. Итог: **REFUTED**, фактически 1 850 000 RUB. Работает также в `*_unavailable`, поскольку финансовый сервис доступен.

### 3. Несколько утверждений и конвертация

> Директор компании — Иванов Иван Иванович, выручка за первый квартал 2025 года равна 4 400 000 рублей, и это больше 50 000 долларов.

Ожидаемые вызовы: необязательный `think` для плана, затем `get_company_info(topic="leadership")`, `get_financial_data(metric="revenue", start_month=1, end_month=3)`, `convert_currency(amount=4400000.0, from_currency="RUB", to_currency="USD")`.

Ожидаемые результаты: **SUPPORTED** для директора и выручки; **REFUTED** для суммы свыше 50 000 USD (получается 48 888,89 USD). В `*_unavailable` директор — **INSUFFICIENT_EVIDENCE**, но две финансовые проверки завершаются независимо.

### 4. Полностью недоступная проверка

> Правда ли, что компания «Лепесток» продаёт комнатные растения?

Ожидаемый вызов: `get_company_info(topic="products")`. В обычном варианте — **SUPPORTED**; в `*_unavailable` — **INSUFFICIENT_EVIDENCE** с сообщением, что сейчас невозможно подтвердить утверждение из-за недоступности сервиса.

Для независимых прогонов создавайте новый thread в Studio. Результаты и последовательность tool calls можно сравнить в LangSmith, при включении интеграции — также в Langfuse.

Дополнительная архитектурная документация: [Simple Fact Checker](docs/architecture/SIMPLE_FACT_CHECKER.md).
