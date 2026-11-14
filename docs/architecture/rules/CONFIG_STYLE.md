# Config Style — переиспользуемые правила конфигурации Python/AI-agent приложений

**Тип:** инженерный шаблон + правила принятия решений, а не спецификация одного проекта.  
**Стек примеров:** Python 3.12+, Pydantic v2, `pydantic-settings`, LangChain/LangGraph.  
**Цель:** по этому документу можно попросить coding agent: «Создай конфигурацию приложения в этом стиле».

> [!IMPORTANT]
> Разделяй **settings** (значения и их валидация), **runtime wiring** (создание SDK-клиентов, моделей, агентов) и **environment-based instrumentation** (например, LangSmith). Не создавай SDK-клиентов внутри Pydantic settings.

## 1. Базовые договорённости

1. **Один `core/config.py`** для настроек небольшого или среднего приложения. Не делить настройки по файлам только потому, что появилось несколько классов. При реальном росте сложности можно пересмотреть.
2. **Один публичный агрегатор `Settings` / `AppSettings`** — единственная точка входа для кода приложения: `settings = get_settings()`.
3. **Небольшие независимые классы провайдеров:** `GigaChatSettings`, `OllamaSettings`, `OpenAISettings`, `LangfuseSettings`, `TavilySettings` и т. п. Классы содержат только поля своего провайдера.
4. **Разделение «какая интеграция выбрана» и «какие у неё параметры».** Агрегатор содержит `llm_kind`, `tracing_enabled`, `tracing_kind` и другие селекторы. Провайдерские настройки не смешиваются с селекторами.
5. **Автоматическая инициализация в `model_post_init()`.** Клиенту не нужно отдельно вызывать `load_llm_settings()`, `load_tracing_settings()` и т. д.
6. **`PrivateAttr` для производных объектов** и публичный `@property` для чтения. Это не входные поля из env; они не должны заполняться напрямую через пользовательские данные.
7. **Явная логика:** `if kind == ... / elif kind == ... / else: raise ValueError(...)`. Не использовать неявный `else` как выбор провайдера по умолчанию. Не кэшировать и не переиспользовать локально объект провайдера «ради оптимизации», если это не обоснованное требование.
8. **Fail fast:** при включённой интеграции обязателен её `kind`, а нужные credentials должны проверяться при создании соответствующего `*Settings`. Выключенные интеграции не требуют ключей.
9. **Секреты типизировать как `SecretStr`.** Не логировать и не добавлять секреты в трассировки или `repr`. Конкретный адаптер использует `.get_secret_value()` только при передаче SDK.
10. **Без ненужного «универсального фреймворка конфигов».** Не нужны регистрационные таблицы, динамический импорт, DI-контейнеры и фабрики для двух-трёх явных вариантов.

## 2. Слои ответственности

```text
.env / process environment
        |
        v
core/config.py
  BaseSettings + optional common _EnvSettings
  Provider-specific settings
  AppSettings:
     selectors (llm_kind / enabled / kind)
     model_post_init() -> provider settings
     PrivateAttr + read-only property
        |
        v
entrypoint / composition root
  settings = get_settings()
  selects provider adapter and constructs SDK clients
  creates application services and agent
        |
        v
adapters/outbound/{llm,observability,search,...}
```

`core/config.py` не импортирует `ChatOllama`, `GigaChat`, `CallbackHandler`, engine SQLAlchemy, FastAPI, LangGraph и другие runtime-объекты. Отдельные адаптеры принимают **узкий класс настроек** (`GigaChatSettings`, `OllamaSettings`), а не весь `AppSettings`, если им не нужен весь агрегатор.

## 3. Канонический пример: один файл `config.py`

Это **скелет**, а не полный готовый проект. Имена, модельные значения, обязательность полей и набор провайдеров меняются под задачу.

```python
from functools import lru_cache
from typing import Any, Literal

from pydantic import PrivateAttr, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class _EnvSettings(BaseSettings):
    # Необязательный вспомогательный класс для общего dotenv-пути.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class GigaChatSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="GIGACHAT_")

    credentials: SecretStr
    scope: str = "GIGACHAT_API_PERS"
    model: str = "GigaChat-2-Pro"
    embeddings_model: str = "Embeddings"
    verify_ssl_certs: bool = False  # Только если сознательно нужно в данной среде!


class OllamaSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="OLLAMA_")

    api_key: SecretStr  # Обязательный для выбранной здесь cloud-конфигурации
    base_url: str = "https://ollama.com"
    model: str = "gpt-oss:20b-cloud"
    temperature: float = 0.0


class LangfuseSettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="LANGFUSE_")

    public_key: SecretStr
    secret_key: SecretStr
    base_url: str = "https://cloud.langfuse.com"


class TavilySettings(_EnvSettings):
    model_config = SettingsConfigDict(env_prefix="TAVILY_")

    api_key: SecretStr


LLMSettings = GigaChatSettings | OllamaSettings


class AppSettings(_EnvSettings):
    llm_kind: Literal["gigachat", "ollama"] = "gigachat"

    embeddings_enabled: bool = False
    embeddings_kind: Literal["gigachat"] | None = None

    tracing_enabled: bool = False
    tracing_kind: Literal["langfuse"] | None = None

    internet_search_enabled: bool = False
    internet_search_kind: Literal["tavily"] | None = None

    _llm_settings: LLMSettings = PrivateAttr()
    _embeddings_settings: GigaChatSettings | None = PrivateAttr(default=None)
    _tracing_settings: LangfuseSettings | None = PrivateAttr(default=None)
    _internet_search_settings: TavilySettings | None = PrivateAttr(default=None)

    def model_post_init(self, __context: Any) -> None:
        if self.llm_kind == "gigachat":
            self._llm_settings = GigaChatSettings()
        elif self.llm_kind == "ollama":
            self._llm_settings = OllamaSettings()
        else:
            raise ValueError(f"Unsupported LLM kind: {self.llm_kind}")

        if self.embeddings_enabled:
            if self.embeddings_kind == "gigachat":
                self._embeddings_settings = GigaChatSettings()
            else:
                raise ValueError(
                    "EMBEDDINGS_KIND must be 'gigachat' when embeddings are enabled"
                )

        if self.tracing_enabled:
            if self.tracing_kind == "langfuse":
                self._tracing_settings = LangfuseSettings()
            else:
                raise ValueError(
                    "TRACING_KIND must be 'langfuse' when tracing is enabled"
                )

        if self.internet_search_enabled:
            if self.internet_search_kind == "tavily":
                self._internet_search_settings = TavilySettings()
            else:
                raise ValueError(
                    "INTERNET_SEARCH_KIND must be 'tavily' when search is enabled"
                )

    @property
    def llm_settings(self) -> LLMSettings:
        return self._llm_settings

    @property
    def embeddings_settings(self) -> GigaChatSettings | None:
        return self._embeddings_settings

    @property
    def tracing_settings(self) -> LangfuseSettings | None:
        return self._tracing_settings

    @property
    def internet_search_settings(self) -> TavilySettings | None:
        return self._internet_search_settings


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    return AppSettings()
```

### Важные пояснения к скелету

- **`_EnvSettings` необязателен.** Он лишь централизует `env_file`, `extra`, encoding. Можно наследоваться непосредственно от `BaseSettings` и указывать `SettingsConfigDict` в каждом классе. Не превращать этот класс в сложную иерархию.
- `env_prefix="GIGACHAT_"` означает, например, что поле `credentials` ищет `GIGACHAT_CREDENTIALS`. Аналогично `OLLAMA_API_KEY`, `LANGFUSE_PUBLIC_KEY` и т. д.
- `model_post_init` вызывается Pydantic автоматически. `get_settings()` обычно кешируется **для процесса**, чтобы не читать env многократно. Для тестов можно создавать `AppSettings()` заново и при необходимости делать `get_settings.cache_clear()`.
- Поля с `| None` нужны **на уровне отключаемой интеграции в агрегаторе**, а не как способ сделать обязательные credentials «необязательными». Для cloud Ollama в этом шаблоне `api_key` обязателен; **локальный Ollama может работать без API key**, и в таком проекте контракт должен быть другим.
- Если одновременно включены GigaChat LLM и GigaChat embeddings, допустимы два независимых `GigaChatSettings()`; искусственно разделять состояние/кешировать экземпляры не нужно.
- Пример намеренно повторяет текущую **публичную структуру**. Если нужна зависимая валидация при `model_validate`, отличающиеся dotenv-файлы или строгая проверка дополнительных входных значений, адаптировать конструкцию и покрыть тестами.
- `verify_ssl_certs=False` — отражение некоторых dev-интеграций, **не рекомендуемое универсальное значение**: по умолчанию для новых проектов оставлять TLS-проверку включённой.

## 4. Правила обязательности и ошибок

| Условие | Ожидаемое поведение |
| --- | --- |
| `LLM_KIND=gigachat` | Создать `GigaChatSettings`, проверить `GIGACHAT_CREDENTIALS` |
| `LLM_KIND=ollama` | Создать `OllamaSettings`, проверить выбранные обязательные поля |
| `TRACING_ENABLED=false` | `tracing_settings is None`; ключи Langfuse не нужны |
| `TRACING_ENABLED=true`, `TRACING_KIND` отсутствует | Ошибка конфигурации **при старте** |
| `TRACING_KIND=langfuse` и tracing включён | Создать `LangfuseSettings`, проверить оба ключа |
| `INTERNET_SEARCH_ENABLED=false` | `internet_search_settings is None` |
| `INTERNET_SEARCH_ENABLED=true`, `INTERNET_SEARCH_KIND` отсутствует | Ошибка конфигурации **при старте** |
| `EMBEDDINGS_ENABLED=true`, `EMBEDDINGS_KIND` отсутствует | Ошибка конфигурации **при старте** |

`Literal` уже ограничивает допустимые значения `kind` при создании Pydantic-модели. Явные ветки `else: raise` полезны для читаемости и защиты при развитии кода, но реальное сообщение об ошибке может возникнуть ещё раньше, на этапе валидации `Literal`.

Не подменять ошибку включённого tracing «тихим выключением», если отсутствует один из обязательных ключей.

## 5. Dotenv и секреты

**Предпочтительная раскладка:**

```text
.env                    # конфигурация приложения + секреты (gitignored)
.env.example            # только имена, примеры значений и пустые ключи
.env.langsmith          # отдельный dev overlay для LangSmith (gitignored)
.env.langsmith.example  # безопасный шаблон LangSmith
.gitignore
```

Минимальный `.gitignore`:

```gitignore
.env*
!.env.example
!.env.langsmith.example
```

**Разница между чтением dotenv и установкой переменных окружения:** `BaseSettings(env_file=".env")` читает файл для **своей модели**; сам по себе он **не экспортирует** эти значения в `os.environ`. Для SDK, которые непосредственно читают `os.environ`, требуется окружение процесса, `load_dotenv()` или механизм загрузки окружения в runtime (например, `langgraph.json`).

Давать `env_file` на уровне общего базового класса удобно. При программном выборе файла через `_env_file` помнить, что создание отдельных `GigaChatSettings()` / `OllamaSettings()` не наследует автоматически `_env_file` из `AppSettings`; выбранный путь надо передать им явно или использовать единый источник. Приоритет: переменные окружения процесса обычно выше dotenv.

Секреты не включать в README, примеры, unit-test snapshots, исключения и telemetry. Если секрет уже отслеживается Git, новый `.gitignore` не удаляет его из истории — требуется отдельно прекратить отслеживание и при необходимости ротировать.

## 6. Chat model / embeddings: какие параметры и куда

**`Settings` лишь описывает параметры.** В `adapters/outbound/llm/` создаются конкретные LangChain chat-модели; они получают соответствующие provider settings.

| Провайдер / адаптер | Типичные переменные | Параметры SDK / назначение |
| --- | --- | --- |
| **GigaChat** (`langchain-gigachat`) | `GIGACHAT_CREDENTIALS`, `GIGACHAT_SCOPE`, `GIGACHAT_MODEL`, `GIGACHAT_VERIFY_SSL_CERTS` | `GigaChat(credentials=..., scope=..., model=..., verify_ssl_certs=...)` |
| **Ollama / Ollama Cloud** (`langchain-ollama`) | `OLLAMA_MODEL`, `OLLAMA_BASE_URL`, `OLLAMA_API_KEY`, `OLLAMA_TEMPERATURE` | `ChatOllama(model=..., base_url=..., temperature=...)`; при требовании токена — `client_kwargs`/headers согласно используемой версии интеграции |
| **OpenAI (ChatGPT models via API)**, если добавляем провайдера | `OPENAI_API_KEY`, `OPENAI_MODEL`, опционально `OPENAI_BASE_URL`, `OPENAI_TEMPERATURE` | Обычно `langchain_openai.ChatOpenAI(model=..., api_key=..., ...)`. Не путать подписку ChatGPT и API credentials; температурный параметр поддерживается не всеми моделями одинаково |
| **GigaChat embeddings** | `GIGACHAT_CREDENTIALS`, `GIGACHAT_EMBEDDINGS_MODEL` | Использовать GigaChat provider settings, но создавать **отдельный embeddings-клиент** в outbound adapter; не путать настройки chat model и embeddings model |

**Пример границы адаптера:**

```python
def create_gigachat_chat_model(settings: GigaChatSettings):
    return GigaChat(
        credentials=settings.credentials.get_secret_value(),
        scope=settings.scope,
        model=settings.model,
        verify_ssl_certs=settings.verify_ssl_certs,
    )
```

Должно быть так: `create_gigachat_chat_model(settings: GigaChatSettings)`, **не** `create_gigachat_chat_model(settings: AppSettings)` со знанием обо всех интеграциях.

Имена параметров внешних SDK, особенно cloud authorization, могут меняться: сверять с установленной версией библиотек. По мере развития модели можно разделить `GigaChatChatSettings` и `GigaChatEmbeddingsSettings`, только если возникнут разные контракты.

## 7. Observability: два независимых канала

### 7.1. LangSmith — отдельное окружение, без `LangSmithSettings`

**Принцип:** у LangChain/LangGraph есть встроенная автоматическая отправка traces в LangSmith при соответствующих переменных **окружения работающего процесса**. Дополнительный `LangSmithSettings`, `langsmith_enabled`, `CallbackHandler` для стандартного LangSmith tracing обычно **не нужны**.

```dotenv
# .env.langsmith.example
LANGSMITH_TRACING=false
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=my-agent-project
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
```

**Как включить:** выставить `LANGSMITH_TRACING=true` и действительный `LANGSMITH_API_KEY`; `PROJECT` задаёт целевой проект.

**Как выключить:** выставить **`LANGSMITH_TRACING=false`** (либо удалить переменную там, где отсутствие означает выключенное tracing). Просто удалить ключ API при `TRACING=true` — не корректный переключатель.

**Для LangGraph Studio / `langgraph dev`:**

```json
{
  "dependencies": ["."],
  "graphs": {
    "agent": "./src/my_app/entrypoints/agent.py:agent"
  },
  "env": ".env.langsmith"
}
```

При запуске сервер загружает указанное env-окружение; граф и tools не должны самостоятельно включать LangSmith в коде.

**Для обычного CLI/pytest/сервиса** необходимо, чтобы `LANGSMITH_*` были доступны **именно Python-процессу**, а не только записаны в файле. Можно использовать переменные shell, настройки процесса/deployment или явно загрузить dotenv на старте. `BaseSettings`, читающий только `.env`, не включает это автоматически.

LangSmith можно запустить одновременно с Langfuse, если этого требует эксперимент, но обычно лучше сначала проверить, какие события идут в каждый backend и нет ли нежелательного двойного экспорта/стоимости.

Документация: [LangSmith tracing](https://docs.langchain.com/langsmith/trace-with-langchain), [LangGraph application config](https://docs.langchain.com/langsmith/cli).

### 7.2. Langfuse — отдельная provider integration

```dotenv
# .env.example (когда выбран Langfuse)
TRACING_ENABLED=true
TRACING_KIND=langfuse
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

- `TRACING_ENABLED` и `TRACING_KIND` — **переменные нашего приложения**, а не стандартные флаги Langfuse SDK.
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` — параметры Langfuse. `BASE_URL` зависит от Cloud-региона или self-hosted адреса: пример выше — EU, для US — `https://us.cloud.langfuse.com`.
- Если интеграция включена, валидировать оба ключа через `LangfuseSettings`; затем создать callback handler на **границе outbound-адаптера** и прикрепить его к нужному агентному запуску.

```python
from langfuse.langchain import CallbackHandler

handler = CallbackHandler()
result = agent.invoke(input_data, config={"callbacks": [handler]})
```

Либо аналогичный `graph.with_config({"callbacks": [handler]})` при подходящем graph API. **Одного `LANGFUSE_*` в dotenv недостаточно**, чтобы автоматически трассировать произвольные LangChain вызовы — требуется интеграция handler/инструментирование.

**Нюанс:** Langfuse SDK может читать `LANGFUSE_*` непосредственно из окружения, а Pydantic `LangfuseSettings` — из dotenv. Нужен единый источник: либо обеспечить env процесса, либо передать SDK параметры явно через поддерживаемую API-конфигурацию. Не предполагать, что чтение Pydantic само экспортировало значения в SDK.

Документация: [Langfuse + LangChain](https://langfuse.com/integrations/frameworks/langchain), [Langfuse tracing](https://langfuse.com/docs/observability/get-started).

### 7.3. Phoenix и другие системы — расширение, не placeholder-инфраструктура

При добавлении Phoenix расширяем `tracing_kind: Literal["langfuse", "phoenix"] | None`, создаём `PhoenixSettings` с реально необходимыми полями и добавляем явную ветку в `model_post_init`. Подключение callback/OTel instrumentation — отдельно в outbound adapter.

Сначала проверить способы интеграции и возможность одновременного экспорта в конкретных SDK. **Не утверждать**, что Phoenix использует те же ключи, endpoint или handler API, что Langfuse.

## 8. Проверки до принятия конфига

- `LLM_KIND` меняется **без изменения Python-кода**, ненужные credentials другого LLM не требуются.
- Включённый provider без обязательного ключа падает **при старте**, выключенный — нет.
- `enabled=true` без `kind` для отключаемого provider вызывает явную ошибку.
- `settings.llm_settings` доступен сразу после `AppSettings()`, без ручного `load_*()`.
- `settings.tracing_settings is None`, если tracing отключён.
- Настройки из `.env` корректно переопределяются окружением процесса.
- `SecretStr` не показывает реальные ключи в repr/log.
- LangSmith с `LANGSMITH_TRACING=false` не отправляет автоматические traces при обычном запуске; при `true` проверить, что ключ доступен процессу.
- Langfuse подключён callback handler-ом (если используется); его credentials доступны SDK, а не только Pydantic-объекту.
- `.env` и `.env.langsmith` не попадают в Git, `*.example` не содержат секретов.
- Проверить установленную версию Pydantic и SDK, запустить тесты и минимальный smoke-test создания модели/одного запроса. **Наличие класса не означает проверенную интеграцию.**

## 9. Шаблон задачи для coding agent

> Создай/адаптируй `core/config.py` по правилам этого документа. Оставь один файл. Введи независимые provider-specific `BaseSettings` классы с `env_prefix`; один `AppSettings` с `kind`/ `enabled` селекторами, private attributes, явным `model_post_init` и read-only properties. Включённые интеграции валидируй eagerly, отключённые не требуют credentials. Не добавляй вызовы SDK в settings и не меняй обязательность ключей без основания. Подготовь `.env.example`, при использовании LangGraph Studio — `.env.langsmith.example`. Не клади секреты в Git. LangSmith оставь environment-based, Langfuse/Phoenix подключай отдельно через outbound observability adapters. Не переписывай код приложения вне заявленного scope. Проверь 2–3 позитивных/негативных конфигурационных сценария.

---

**Граница переносимости:** этот файл — правила стиля и пример, а не неизменяемая библиотека. Адаптируй обязательность параметров под локальный/cloud provider, transport, требования безопасности и используемую версию SDK; не копируй случайные значения из прототипа без проверки.
