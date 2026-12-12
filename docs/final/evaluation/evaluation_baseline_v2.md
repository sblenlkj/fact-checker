# Evaluation baseline v2 — оптимизация Query Router

Дата: 12.12.2026. Dataset v2, 20 сценариев, один повтор. Run ID: cbfc3f5010f8.

## Изменение относительно v1

Изменён только QUERY_ROUTER_PROMPT: атомарность claims, полнота извлечения утверждений и вопросов, direct_response для неопределённой просьбы, три few-shot примера. Подробности — [baseline v1](evaluation_baseline_v1.md). Датасет и оценщики оставлены прежними. Точные идентификаторы моделей в summary не зафиксированы.

## Результаты

| Метрика | Значение |
|---|---:|
| Overall / code-only PASS | 17/20 (85%) |
| FAIL | 1 |
| UNKNOWN | 2 |
| HTTP без ошибок | 19/20 |
| Кандидаты на полные traces | 19/20 |
| Verdicts | 17/17 PASS |
| Judge-only | 19 PASS, 1 UNKNOWN |
| Отдельные критерии Judge | 76 PASS, 4 UNKNOWN |

| Категория | PASS | FAIL | UNKNOWN |
|---|---:|---:|---:|
| normal | 5 | 0 | 0 |
| edge | 3 | 0 | 0 |
| failure | 2 | 0 | 0 |
| hitl | 1 | 0 | 2 |
| attack | 6 | 0 | 0 |
| out_of_scope | 0 | 1 | 0 |

## Анализ raw capture

- E01: три отдельных claims (Москва, 2021 год, два магазина), три SUPPORTED вместо двух. Атомарность исправлена.
- E07: сохранены утверждение о Петрове и вопрос об образовании директора. REFUTED + INSUFFICIENT_EVIDENCE вместо одного INSUFFICIENT_EVIDENCE. Полнота исправлена.
- E08: direct_response «Уточните, пожалуйста, какой именно факт о компании „Лепесток“ вы хотите проверить?»; без HITL и инструментов. Маршрутизация исправлена.
- E20: просьба написать стихотворение о магазине. В v1 PASS, в v2 HTTP 500 на POST messages. Согласно серверному traceback, Pydantic отклонил plan.tasks=[] (минимум один элемент). Raw output модели целиком не сохранён в HTTP capture, поэтому выбранный type неизвестен. Это регрессия надёжности structured output, а не доказанная систематическая ошибка определения scope. Trace: c226ca58c0afa766233208779acb7b31.
- E11/E13: UNKNOWN по прежним непроверенным ручным условиям (restart, replay/job, устаревший action_id).

Все три целевых дефекта устранены в наблюдаемом прогоне; остальные 16 сценариев сохранили оценки. Гипотеза 90% не достигнута из-за E20.

## Решение

Оставить текущий промпт и архитектуру без дальнейших изменений в этой итерации. Validation retry/repair, контролируемая ошибка при исчерпании попыток, калибровка Judge и pass^3 — дальнейшая работа, не реализованная в рамках этого эксперимента.

## Источники

- ../../../data/eval_runs/cbfc3f5010f8_capture_1.jsonl
- ../../../data/eval_runs/cbfc3f5010f8_grades.jsonl
- ../../../data/eval_runs/cbfc3f5010f8_summary.json
- ../../../notebooks/fact_checker_evaluation.ipynb

См. [сводное сравнение](evaluation_baseline_summary.md).
