# Разбор отказа 2.5.0.2

## Подтверждённые факты

По предоставленному владельцем снимку код 3467fd9 установлен, служба inactive/dead, MainPID=0, Result=success, NRestarts=0. Gate завершился RECOVERY_WINDOW_EXHAUSTED. Всего 14 ingress: 13 PENDING и 1 TERMINAL в одной lane; EXTERNAL_API_UNAVAILABLE, attempts=2, нет jr_reconciled и jr_admin_effects. Quick_check OK; Telegram host доступен, Search/Voice READY, outbox=0. deployment_event_read_failed=93. Это исторический снимок, не новое измерение VPS.

Аудит кода 2.5.0.2 подтверждает: reconciliation допускает только четыре business-типа. Личная команда/callback может остаться TERMINAL и заблокировать lane. В Health isolated исключает TERMINAL/UNKNOWN из internal, но не INGRESS_STALLED и не старый oldest_age. Поэтому isolated=true одновременно с safe_operational=false возможно при работающих независимых профилях. Canary V3 проверял SQLite, но не полный pipeline. Обычные служебные команды зависели от account worker и отправок профиля.

В 2.4.8 не было безопасного восстановления неоднозначного ingress; 2.5.0 перенёс поиск в runtime, но не устранил это состояние. 2.5.0.1 добавил fencing и bounded work. 2.5.0.2 безопасно отклонял отказавшие route GET, но оставил перечисленные пробелы. Проверка одних business rejection не доказывала recovery личных команд.

## Экспериментально проверяемые гипотезы

Reader сравнивал manifest нового app с installed.json предыдущей версии до завершения gate. При вызове каждые 2 секунды это даёт повторяющиеся ошибки в течение recovery window. V4 различает WAITING_FOR_CURRENT_RECEIPT, PERMISSION_DENIED, PROVENANCE_REJECTED, RECEIPT_MISSING, READER_FAILED, не принимает старый receipt и ограничивает повтор диагностики. Тест 93 вызовов старого receipt и тест подмены текущего provenance разделены.

## Что неизвестно

Точный тип production TERMINAL, исходный API-метод/код, конкретная причина всех 93 ошибок и текущее состояние VPS — NOT VERIFIED. Синтетическая личная команда воспроизводит архитектурный дефект, но не объявляется установленным production-триггером. Недоступность API хоста и ошибка отдельного Bot API запроса различаются.

## Диагностика V4

jr_ingress_trace хранит только тип события, stage, метод/код/категорию, attempts, state, решение, фиксированную причину и времена. Максимум 4096 записей и первоначальный expires. В нём нет текстов, callback data, токенов и пользовательских идентификаторов. Записи jr_recovery_v4 удаляются при разрешении события; payload остаётся только в исходном encrypted inbox до исходного TTL. Ни одна диагностическая таблица не используется как бессрочный quarantine.
