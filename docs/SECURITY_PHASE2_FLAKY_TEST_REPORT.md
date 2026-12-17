# Phase II — отчёт о flaky-тестах (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Production не изменялся. Все проверки синтетические, без сети и реальных
данных.

## 1. Проблема

В предыдущих прогонах наблюдались нестабильные таймауты в тестах
конкурентности/доставки (`qa.test_concurrency`, `qa.test_delivery_251`),
связанные с ожиданием завершения ingress по polling-циклу. В Phase II
добавлена детерминированная синхронизация `Runtime.wait_ingress_idle` /
`ingress_waiters` и уведомление при каждом `ingress_recovery.resolve`, что
убирает зависимость от случайных задержек.

## 2. Процедура проверки

`qa/repeat_flaky_phase2.py --iterations 30` запускает в новом процессе Python
набор `qa.test_concurrency` + `qa.test_delivery_251` 30 раз подряд, с
таймаутом 180 c на итерацию; результат каждой итерации (tests_run,
failures, errors, skipped, seconds) пишется в JSON.

- Workflow: `.github/workflows/phase2-qa-2562.yml`, job `flaky30`,
  артефакт `phase2-flaky30-2562` (`flaky30.json`).
- Критерий PASS: 30/30 итераций `ok=true`, 0 fail/errors/skip.
- Локально на Windows (portable): целевые наборы `test_concurrency`,
  `test_delivery_251`, `test_broadcast_automation_256`,
  `test_broadcast_admin_248`, Phase II regressions и RR34 — PASS
  (`PORTABLE_FUNCTIONAL`; не заменяет Linux CI).

## 3. Статус на точном SHA

Промежуточный CI-прогон на SHA `244ab17f4329` запустил job `flaky30`;
его результат не переносится на финальный SHA. На SHA `6bcef7a` job
`flaky30` технически завершился FAIL, но в каждой из 30 итераций тесты
прошли (`Ran 17 tests ... OK`, ~24–25 c): ошибка была только в обёртке
`qa/repeat_flaky_phase2.py` — в `CODE` отсутствовал `import json`, поэтому
печать итогового JSON падала с `NameError`. Импорт добавлен; поведение
тестов не менялось. Итог финального прогона на точном SHA фиксируется в
`evidence.json` (`checks.flaky30`) и артефакте `phase2-flaky30-2562`;
релизный комплект не собирается, если `flaky30` не `PASS` (проверка
`tools/build_security_kit_2562.py`).

## 4. Если итерация падает

1. Не перезапускать «до зелёного» и не подменять результат: сохранить
   `flaky30.json` и stderr упавшей итерации (только синтетические данные).
2. Воспроизвести модуль локально: `python -m unittest qa.test_concurrency
   qa.test_delivery_251` и определить, таймаут это или функциональная ошибка.
3. При функциональной ошибке — исправить причину, добавить минимальную
   регрессию, повторить 30 итераций и полный Linux regression.
4. Пока 30/30 не подтверждены на точном SHA, статус `flaky30` —
   `NOT_VERIFIED`, а не PASS.
