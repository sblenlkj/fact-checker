# HTTP API — руководство по работе с Fact Checker

Актуальный однофирменный workflow ДЗ2. См. [архитектуру](ARCHITECTURE.md) и [требования](HOMEWORK_2_REQUIREMENTS.md).

## 1. Запуск

```bash
uv sync
uv run python -m fact_checker.entrypoints.fastapi
```

Заполнить .env по .env.example: credentials выбранной LLM, FACT_CHECKER_JWT_SECRET (не менее 32 символов), при необходимости FACT_CHECKER_HOST и FACT_CHECKER_PORT. По умолчанию 127.0.0.1:8000, один worker. Swagger UI: http://127.0.0.1:8000/docs; OpenAPI: /openapi.json.

## 2. Карта endpoints

| Метод | Путь | Авторизация | Результат |
|---|---|---|---|
| GET | /health | Нет | 200, status=ok (liveness) |
| POST | /auth/register | Нет | 201, id и username |
| POST | /auth/login | Нет | 200, JWT |
| GET | /auth/me | Bearer | 200, текущий пользователь |
| POST | /sessions | Bearer | 201, session_id |
| GET | /sessions/{session_id} | Bearer | 200, текущий snapshot |
| POST | /sessions/{session_id}/messages | Bearer | 200, план/состояние |
| POST | /sessions/{session_id}/confirm | Bearer | 200, результат или новый план |

## 3. Регистрация и авторизация

POST /auth/register, Content-Type: application/json:

```json
{"username":"demo_user","password":"demo-password-123"}
```

Username: 3–64 символа, латинские буквы, цифры, underscore, точка, дефис. Password: 3–128 символов по текущей схеме (минимум 3 допустим только для локального учебного MVP). В базе хранится Argon2 hash, а не исходный пароль.

POST /auth/login принимает application/x-www-form-urlencoded, не JSON. OAuth2PasswordRequestForm содержит username и password (обязательные), grant_type=password (можно опустить), scope, client_id, client_secret (не используются приложением). Ответ:

```json
{"access_token":"<JWT>","token_type":"bearer"}
```

Для защищённых запросов передавать Authorization: Bearer <JWT>. В Swagger нажать Authorize вверху страницы, ввести username/password, оставить client_id/client_secret пустыми, подтвердить. Обычный Execute на /auth/login не устанавливает авторизацию автоматически. GET /auth/me проверяет токен и возвращает id, username. JWT по умолчанию действует 60 минут.

## 4. Сессии и HITL

```mermaid
flowchart TD
 A[POST /sessions] --> B[created]
 B --> C[POST /messages]
 C --> D[Query Router]
 D -->|verification| H[interrupt: needs_confirmation]
 D -->|direct_response| X[answer / completed / message]
 H -->|comment| D
 H -->|approve| W[Company Worker]
 H -->|reject| R[answer / rejected]
 W --> F[Presentation Finalizer]
 F --> E[answer / completed]
```

### POST /sessions

Без тела запроса. Создаёт запись с владельцем в application SQLite, возвращает session_id. LLM не вызывается, checkpoint ещё отсутствует. Сохранить идентификатор.

### GET /sessions/{session_id}

Читает snapshot без запуска LLM. Для новой сессии:

```json
{
  "session_id":"<session_id>",
  "status":"created",
  "run_status":null,
  "action":null,
  "report":null,
  "view":null,
  "message":null,
  "error":null
}
```

status — клиентское состояние: created, needs_confirmation, answer, error. run_status — внутренний статус workflow. action — ожидающий план с action_id и plan_hash; report — CompanyResult; view — ReportView; message — прямой ответ Router (без отчёта); error — ошибка состояния. Не является полной историей диалога.

### POST /sessions/{session_id}/messages

```json
{"text":"Проверь два утверждения: компания «Лепесток» основана в 2021 году. Генеральный директор компании — Петров Пётр Петрович."}
```

text: 1–10000 символов. SessionService проверяет владельца, блокирует параллельные изменения и вызывает GraphPort.invoke. LangGraphAdapter передаёт original_text и configurable.thread_id=session_id. Router выбирает действие:

- verification: формирует QueryPlan; review_plan вызывает interrupt(). Ответ содержит status=needs_confirmation, run_status=awaiting_confirmation, action={action_id, plan_hash, plan}. Worker ещё не запускается. Новый message до разрешения pending возвращает 409.
- direct_response: для запроса вне области или требующего уточнения граф завершает обработку без interrupt, Worker и Finalizer. Ответ: status=answer, run_status=completed, message содержит текст; action, report, view равны null. Подтверждать нечего, вызов /confirm вернёт 409, новый message разрешён.

Пример ожидаемой структуры для вопроса «Какая сегодня погода?» (текст ответа LLM может отличаться):

```json
{
  "session_id": "<session_id>",
  "status": "answer",
  "run_status": "completed",
  "action": null,
  "report": null,
  "view": null,
  "message": "Я проверяю факты только о компании «Лепесток».",
  "error": null
}
```

### POST /sessions/{session_id}/confirm

```json
{"action_id":"<action_id из action>","decision":"approve","comment":null}
```

decision: approve, reject, comment. action_id обязателен и должен совпадать с текущим ожидающим действием. comment при decision=comment обязателен, до 2000 символов. Уточняющие вопросы возвращаются через direct_response без подтверждения плана.

- approve: создаёт verification_job с уникальным action_id, возобновляет граф через Command(resume=...), запускает Worker и Finalizer. Возвращает answer/completed, report и view.
- reject: завершает граф без Worker и job; answer/rejected, отчёт отсутствует.
- comment: возвращает управление Router; формирует новый план и новый action_id (needs_confirmation) либо завершает обработку прямым ответом (answer/completed с message). Максимум три раунда review, включая первоначальный.

Повторное подтверждение завершённого действия или устаревший action_id возвращает 409. LangGraph при resume повторно исполняет прерванный узел, а не весь граф с начала.

## 5. Итоговый отчёт

report — предметный CompanyResult: company_id, claims, evidence. Claim содержит claim_id, verdict (SUPPORTED, REFUTED, INSUFFICIENT_EVIDENCE), explanation, evidence_ids, error_code. Evidence содержит evidence_id, source, title, data. view — отдельное представление с title, sections, cards и ссылками через claim_id. Finalizer не должен изменять вердикты.

### Реальный normal-прогон 6 декабря 2026

Результат предоставлен пользователем после ручного HTTP-вызова. Сессия 0cc1110f-bbcb-480d-8672-197c78612837, status=answer, run_status=completed, error=null.

| Claim | Вердикт | Источник | Evidence ID |
|---|---|---|---|
| Компания основана в 2021 году | SUPPORTED | get_company_info / overview | ev_5a0e72cebfa75d271fe6 |
| Директор — Петров Пётр Петрович | REFUTED | get_company_info / leadership | ev_a1baba695dc343d955b5 |

Источник leadership указывает Иванова Ивана Ивановича. Оба error_code=null, ссылки на evidence присутствуют. View содержит обе карточки; одинаковый текст «Результат и доказательства доступны в отчёте.» совпадает с fallback Finalizer. Причину fallback нужно подтвердить логами. Это один успешный ручной прогон, не результат автоматического runner и не подтверждение restart.

## 6. Persistence и безопасность

app.sqlite3 хранит users, sessions, verification_jobs; checkpoints.sqlite3 управляется SqliteSaver. session_id связывает обе базы через thread_id. GET проверяет ownership, mutating endpoints дополнительно используют блокировку сессии. Чужая сессия возвращает 404.

Для проверки restart: создать сессию, отправить message, сохранить session_id/action_id, остановить процесс, запустить с теми же двумя SQLite и JWT secret, получить прежний pending через GET, подтвердить и получить report. Проверить GET после ещё одного перезапуска. Не удалять базы между шагами. Реальный процессный restart пока не подтверждён.

| HTTP | Причина |
|---|---|
| 401 | Нет JWT, неверный/истёкший токен или неверные credentials |
| 404 | Сессия не найдена или принадлежит другому пользователю |
| 409 | Duplicate username, busy session, неверный action_id, отсутствие pending и другие конфликты |
| 422 | Ошибка входной Pydantic-схемы |
| 500 | Неожиданная ошибка исполнения |

Известные ограничения: один worker; нет атомарной транзакции между job и checkpoint; промежуточный статус после аварии может отображаться как answer; превышение лимита comment проверяется графом и может дать 500. Нет полноценной истории сообщений и request timeout.

## 7. Демонстрационные режимы

FACT_CHECKER_FIXTURE_MODE=normal (default), unavailable или injected. Выбирается при запуске; административных HTTP-ручек нет. Для каждого режима использовать отдельные базы, не продолжать pending из другого режима.

```bash
FACT_CHECKER_FIXTURE_MODE=injected \
FACT_CHECKER_APP_DB_PATH=data/injected_app.sqlite3 \
FACT_CHECKER_CHECKPOINT_DB_PATH=data/injected_checkpoints.sqlite3 \
uv run python -m fact_checker.entrypoints.fastapi
```

В injected запросить год основания (overview), подтвердить план; ожидается блокировка PROMPT_INJECTION_DETECTED, недостаточно свидетельств и отсутствие текста атаки в успешном tool result. В unavailable аналогично использовать отдельные пути unavailable_app.sqlite3 и unavailable_checkpoints.sqlite3, запросить директора; ожидается SERVICE_UNAVAILABLE и отсутствие необоснованного вердикта. Это ожидаемые сценарии, не подтверждённые HTTP-прогоны.

## 8. Что проверить перед сдачей

- Normal: первый ручной прогон успешен.
- Edge: неподдерживаемый факт.
- Tool failure: unavailable.
- HITL: reject, approve, replay, проверка job.
- Injection: injected.
- Persistence: настоящий перезапуск процесса.
- Автоматический HTTP runner с PASS/FAIL и фактическими результатами.
- Langfuse: HTTP callbacks пока не подключены; изучить Planner, Worker, tools, Finalizer после подключения.

Исходники: [routers](../../src/fact_checker/api/routers/), [schemas](../../src/fact_checker/api/schemas/), [SessionService](../../src/fact_checker/application/services/session_service.py), [LangGraphAdapter](../../src/fact_checker/adapters/outbound/graph/langgraph_adapter.py).
