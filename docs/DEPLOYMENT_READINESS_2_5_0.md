# Готовность 2.5.0 RC

Кандидат предназначен для review в [Draft PR #15](https://github.com/Lev1nskiy/telegram-journal/pull/15). Merge/auto-merge и production deployment не выполнены. Окончательный автоматический статус — завершённые Actions точного head PR; незавершённый или failed workflow блокирует передачу как автоматически проверенного кандидата.

| Категория | Состояние и доказательство |
|---|---|
| 2.4.8 P0 | Закрыт до начала 2.5.0, 495ae86/PR14, Linux+systemd PASS |
| Implemented | Local semantic/hybrid/exact, encrypted index/jobs, incremental lifecycle, native UI/filters, Core contracts |
| Locally tested | Переносимые search/model unit; AST/Bash/manifest Git/checkout/archive. Это не полный Linux QA |
| Published | Отдельная ветка250 и Draft15; каждый head имеет собственный CI |
| Linux CI tested | Whole baseline + whole candidate, integrity/upgrade/rollback/reupgrade/namespace19/age; ссылки в QA |
| Real-systemd tested | Genuine248→250→248→250, pinned actual model/query, два объявления без дубля, четыре age backups/restore, health |
| Production deployed | НЕТ. Последняя подтверждённая владельцем версия247 |
| Live tested | НЕТ: реальные клиенты/ASR/production archive/доставка не проверены |
| Planned | Follow-up, Document Intelligence/OCR, Digest, Group Agent, Mini App; порядок не изменён |

Модель выбрана по четырём фактическим прогонам. Independent Recall@5 0.6182 ниже желаемых 0.85; no-answer FPR на маленьком holdout 4/20. Дополнительный idle-memory target350MiB не достигнут. Эти известные ограничения не скрываются green CI: CI проверяет корректность измерения и технические инварианты, а не превращает целевые показатели в достигнутые. На 10k measured hybrid p95<2с; 100k stress значительно медленнее, штатный archive cap50k сохранён. Контролируемый RC не является безусловным production sign-off.

До ручной установки требуется завершённый exact-head CI, review кода/notes/поставки, согласованный memory budget VPS, публичный age recipient с сохранённым приватным identity и authentic baseline248. Если VPS остаётся на247, сначала применить проверенный248 по его инструкции; прямой обход baseline250 запрещён. Веса устанавливаются root helper и прогреваются от journal до остановки старой службы. Rollback сохраняет текущие базы/ключи и ledger, удаляя только производный индекс и новые поисковые карточки.

Полноценная русская документация и raw эксперименты находятся в репозитории. Workspace синхронизируется только после чтения актуальных документов и по фактическим результатам; статус отдельно фиксируется в итоговом отчёте, без копирования личных архивов, токенов и адресов инфраструктуры.
