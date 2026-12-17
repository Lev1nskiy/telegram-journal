# PR №27 Integration Report

## Что перенесено

- Исходный PR №27 (`c9c80e1`) подготовлен на более старой версии; перенос выполнен не слепым merge, а `git cherry-pick -n c9c80e1` поверх baseline `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`) с адаптацией и последующей проверкой.
- Изменённые файлы: `dialog_archive.py` (+358 строк в diff), `journal_access.py`, `journal_accounts.py`; тесты `qa/test_dialog_archive.py` (+328 строк), `qa/test_native_access.py` (+27 строк). Всего 5 файлов, 736 вставок / 46 удалений в staged diff PR.
- Совместимость с Phase I/II: проверены ingress/runtime/Business Connection проверки, владение соединением, consent/status/limit границы; security-исправления не откатывались.

## Проверка

- PR27/Phase II/Phase I security suites: ранее 1729 тестов PASS; в 2.5.7 полный набор archive/security входит в Windows/Linux regression и отдельный [ARCHIVE_RELIABILITY_REPORT.md](ARCHIVE_RELIABILITY_REPORT.md) (tests_run 63, passed 63, failed 0, result PASS).
- Проверены: `since_cid`/`since_message_id` consent boundary, `connection_status`, `status_state`, `ja_dialog_skips`, `ja_limit_state`, атомарный cursor/transaction, отсутствие смешения owner/chat/cid, skip accounting без ложного «всё архивировано».
- Отклонённых несовместимых частей PR нет; дублирования уже реализованного функционала нет.
