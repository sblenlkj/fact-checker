# Pytest Style — короткие правила тестирования

**Назначение:** переиспользуемые соглашения о unit-тестах Python-приложений, прежде всего для небольших независимых capabilities. Это стиль тестов, а не описание конкретного проекта.

## 1. Организация

- Используем **pytest**, а не классы `unittest.TestCase` без отдельной причины.
- Тесты лежат в корневом `tests/` и группируются по проверяемым компонентам.
- **Одна capability — минимум один собственный файл** `tests/capabilities/test_<capability>.py`. Не объединять несколько capabilities в один `test_capabilities.py`.
- Если тестов одной capability стало много, выделить `tests/capabilities/<capability>/` с `test_service.py`, `test_models.py` и т. п.
- Unit-тесты бизнес-логики запускаются **без LLM, сети и реальной БД**. Интеграционные тесты вводим отдельно при появлении внешних зависимостей.

## 2. Как писать тесты

**Одна проверяемая закономерность — одна тестовая функция.** Различающиеся только входными значениями случаи объединяем через `@pytest.mark.parametrize`, а не копируем однотипные тесты.

```python
from decimal import Decimal

import pytest


@pytest.mark.parametrize(
    ("amount", "rate", "expected"),
    [
        (Decimal("10"), Decimal("2"), Decimal("20")),
        (Decimal("0"), Decimal("2"), Decimal("0")),
        (Decimal("1.5"), Decimal("2"), Decimal("3.0")),
    ],
)
def test_convert(amount: Decimal, rate: Decimal, expected: Decimal) -> None:
    assert amount * rate == expected
```

Ошибки проверяем через `pytest.raises`; для набора невалидных аргументов снова используем parametrization.

```python
@pytest.mark.parametrize("value", [-1, -10])
def test_negative_value(value: int) -> None:
    with pytest.raises(ValueError):
        validate_positive(value)
```

Здесь `validate_positive` — условная функция системы под тестом, не часть готовой библиотеки.

## 3. Практические правила

- Проверять **результат и контракт**, а не внутренние детали реализации.
- Покрывать happy path, границы, некорректный ввод, ожидаемые исключения и отсутствие данных.
- `pytest.fixture` вводить для действительно повторяющегося setup; не строить сложную сеть fixtures для простых сервисов.
- **Предпочитать явную подстановку зависимостей** через конструктор/аргумент, а не `monkeypatch` глобальных объектов. Если для unit-теста приходится патчить константу в модуле сервиса — проверить, не скрыта ли зависимость в архитектуре. `monkeypatch` допустим для переменных окружения, сторонних API или legacy-кода, когда явная инъекция неприменима или несоразмерна; это сигнал к проверке дизайна, а не автоматическое доказательство ошибки.
- Параметризация уместна для **однотипных случаев**; разные сценарии с разным смыслом лучше оставить отдельными `test_*`.
- Тесты детерминированы и не должны зависеть от порядка запуска. Нет реальных секретов и непредсказуемых внешних вызовов.

### Пример: заменить глобальный patch на constructor injection

**Нежелательно:** сервис сам импортирует глобальный `FINANCIAL_DATA`; тест использует `monkeypatch.setattr(service_module, "FINANCIAL_DATA", test_data)`.

**Предпочтительно:** источник данных передаётся в конструктор:

```python
class FinancialDataService:
    def __init__(self, data: Mapping[FinancialMetric, MonthlyData]) -> None:
        self._data = data

    def get_data(self, metric: FinancialMetric, period: Period) -> FinancialData:
        monthly = self._data.get(metric)
        # ...
```

```python
def test_missing_month() -> None:
    incomplete_data = {
        "revenue": MonthlyData(months={1: Decimal("100"), 3: Decimal("300")})
    }
    service = FinancialDataService(incomplete_data)

    with pytest.raises(FinancialPeriodNotFound):
        service.get_data("revenue", Period(start=1, end=3))
```

Каждый тест управляет своими входными данными и не затрагивает состояние других тестов. Это **dependency injection без DI-контейнера и repository port**.

## 4. На будущее: fixtures и conftest.py (пока не внедряем)

**Открытая тема для практики:** вернуться к `@pytest.fixture` и `conftest.py`, когда появятся несколько тестов с одинаковой подготовкой данных или общими зависимостями. Сейчас один небольшой словарь в одном тесте не оправдывает создание `conftest.py`.

- **Fixture** — функция с декоратором `@pytest.fixture`, предоставляющая подготовленные данные/объект тесту через аргумент с тем же именем. Pytest сам разрешает эту зависимость.
- **Fixture внутри `test_*.py`** — когда подготовка повторяется только в одном тестовом модуле.
- **`conftest.py`** (именно так, **не** `conf.test.py`) — когда fixtures разделяют несколько тестовых модулей. Они доступны тестам в каталоге и его подкаталогах без явного импорта.
- **`tests/fixtures/financial_data.py`** — возможное место для больших *наборов тестовых данных*, отдельно от pytest fixtures; не обязательно создавать оба уровня.
- **Scope** (`function` по умолчанию, `module`, `session` и др.) влияет на время жизни fixture. Для изменяемых данных по умолчанию безопаснее отдельный экземпляр на тест.

### Отложенный пример: неполные финансовые данные

Если один и тот же неполный каталог понадобится нескольким тестам:

```python
# tests/capabilities/conftest.py — только когда fixture реально общая
from decimal import Decimal

import pytest

from my_app.capabilities.financial_data.models import FinancialMetric, MonthlyData


@pytest.fixture
def incomplete_financial_data() -> dict[FinancialMetric, MonthlyData]:
    return {
        "revenue": MonthlyData(
            months={1: Decimal("100"), 3: Decimal("300")}
        )
    }
```

```python
# tests/capabilities/test_financial_data.py
def test_missing_month(
    incomplete_financial_data: dict[FinancialMetric, MonthlyData],
) -> None:
    service = FinancialDataService(incomplete_financial_data)

    with pytest.raises(FinancialPeriodNotFound):
        service.get_data("revenue", Period(start=1, end=3))
```

`my_app` здесь условное имя пакета. Этот код — **учебный вариант, не указание менять текущую реализацию**. Главное — fixture передаёт данные через конструктор; ни глобальный словарь, ни `monkeypatch` не требуются.

**Когда вернуться:** если одинаковые fixtures понадобятся 2+ тестовым модулям, если появятся общие сервисы/ресурсы с setup/teardown, либо когда будем отдельно учиться fixture scope, `yield` fixtures и управлению жизненным циклом зависимостей.

## 5. Запуск и критерий готовности

```bash
uv run pytest tests/capabilities -q
uv run pytest -q
```

`pytest` — dev-зависимость в `pyproject.toml`. Новая capability не считается проверенной без запуска её unit-тестов; создание файла с тестами само по себе не означает, что они прошли.

**Задание coding agent:** реализуй pytest unit-тесты для каждой новой capability в отдельном файле `tests/capabilities/`. Используй `@pytest.mark.parametrize` для однородных сценариев и `pytest.raises` для ошибок. Подменяй данные/зависимости через явные параметры конструктора или функции; не используй `monkeypatch` глобальных констант как основной механизм тестирования. Покрой инварианты, границы и публичное поведение; запусти тесты и сообщи результат.
