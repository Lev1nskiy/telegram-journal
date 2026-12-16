# Telegram Journal 2.5.6 RC — Reminders Intelligence Overhaul

Дата подготовки: 2026-12-16. Ветка: `opencode/2.5.6`. Базовая линия: `6bfc861935fdf96cf27e2ce03a4bb41660963674` (docs-коммит после production 2.5.5.2 RC). Production 2.5.5.2 RC **не изменялся**; `DEPLOYMENT_VERIFIED` для 2.5.6 не создавался.

## 1. Состав релиза

1. **Reminders Engine 2.0** (`reminders_engine.py`): единые решения `IGNORE/CREATE_TASK/UPDATE_TASK/COMPLETE_TASK/CANCEL_TASK/DEFER_DECISION`, TTL 1800 c для `DEFER_DECISION`, side-effect-free контракт, маппинг исполнителей, hybrid merge с LLM.
2. **Единое поведение без режимов**: пользовательские `strict/balanced/extended` и `/memory_mode` удалены; `classify` сохраняет аргумент `mode` только для API-совместимости и всегда работает единообразно.
3. **Качество распознавания**: структурные исключения приветствий/пожеланий/шуток/сарказма/бытовых реплик/немедленных просьб/вопросов/цитат/обрывков; 30 скриншотных примеров — 0 ложных задач для обеих ролей; контрастные пары 300/300.
4. **Исполнитель**: `OWNER/COUNTERPART/JOINT/THIRD_PARTY/UNKNOWN`; владелец не назначается по умолчанию; задачи других лиц не попадают в «Мои задачи».
5. **Temporal Intelligence 2.0**: разговорные сроки, диапазоны, условные сроки, переносы/уточнения/отмены, расчёт от времени сообщения, `Europe/Moscow` по умолчанию, отсутствие выдуманного точного времени.
6. **Context Engine 2.0**: ограниченный контекст, reply/автор/адресат/время, TTL, изоляция owner/chat/cid, multi-task extraction, linking и ambiguous binding.
7. **Voice Task Intelligence**: существующая транскрипция после аудита идёт в тот же pipeline; 200 голосовых сценариев — 100% accuracy/parity.
8. **LLM Integration** (`reminders_llm.py`): строгий JSON Schema, сообщения как недоверенные данные, защита от prompt injection, минимальный контекст без ID/секретов/архивов, явное согласие для внешнего провайдера, HTTPS, bounded timeout/size, безопасный fallback, запрет LLM на запись в БД/уведомления. Внешний провайдер по умолчанию отключён и не проверялся на реальных лимитах (`NOT_VERIFIED`).
9. **Anti-Spam Engine**: идемпотентность, `memory_seen`/`action_key`/`group_key`, tombstones, watermark, одна групповая карточка для задач из одного сообщения, тихие кандидаты, однократное просроченное напоминание, 100/100 сценариев, 0 дублей/утечек/восстановлений.
10. **UI 2.0**: компактная карточка «Задача сохранена / действие / срок / источник», кнопки `[Выполнено] [Изменить] [Подробнее] [Это не задача]`, второстепенные действия в раскрываемом меню, без «Исполнитель: владелец профиля» и «Без категории»; `/tasks` с группировкой по срокам, пагинацией, массовыми действиями, помощником очистки и P0-кнопкой «Очистить все задачи».
11. **Полная очистка задач**: `/tasks_clear` в реестре, подтверждение, атомарная транзакция, generation ID/watermark, отмена очередей/напоминаний, сохранение архива/настроек/Story/согласий/утренних приветствий; защита от восстановления старых задач; 30/30 сценариев `CLEAR-001..030`.
12. **Cleanup Assistant**: выявляет вероятно ошибочные старые задачи без автоудаления; «Это не задача» реально удаляет задачу, отменяет доставки, ставит tombstone и обновляет диагностику.
13. **Morning Digest 2.0**: ежедневное приветствие 07:00 МСК сохраняется независимо от наличия/очистки задач; пустой и заполненный варианты без дублей.
14. **Миграция 2.5.6**: аддитивная, идемпотентная, без автоочистки; `ops/migrate_256.py`; старые задачи/данные/настройки сохраняются; rollback не восстанавливает удалённые задачи/отменённые напоминания.
15. **Benchmark Suite и Shadow Mode**: 4040 labeled (≥3000), 500 scenarios, 200 voice, 300 contrast pairs, 300 executor, 300 temporal, 200 multi-task, 200 clarifications, 100 anti-spam, 50 cleanup; splits development/calibration/validation/held-out; синтетика; фактические метрики 1.0/целевые пороги пройдены; baseline-сравнение 2.5.5.2 сохранено.
16. **Документация**: `REMINDERS_BASELINE_AUDIT_256`, `REMINDERS_ARCHITECTURE_256`, `REMINDERS_INTELLIGENCE_256`, `REMINDERS_BENCHMARK_256`, `REMINDERS_CONTEXT_ENGINE_256`, `REMINDERS_LLM_INTEGRATION_256`, `REMINDERS_PRIVACY_256`, `REMINDERS_ANTI_SPAM_256`, `REMINDERS_TASK_CLEAR_256`, `REMINDERS_MIGRATION_256`, `REMINDERS_UX_AUDIT_256`, `REMINDERS_SHADOW_REPORT_256`, `REMINDERS_PERFORMANCE_256`, `RELEASE_256`, `QA_256`, `LIVE_QA_256`; обновлены README/CHANGELOG/COMMAND_REGISTRY/DEPLOYMENT_GUIDE/ROLLBACK_GUIDE.

## 2. Фактические проверки

- Portable Windows regression: **758 тестов**, 0 fail/errors/skip — отчёт `dist/2.5.6/reports/regression-portable-windows.json` (738 прежних + 20 новых 2.5.6; включает 30 CLEAR-сценариев).
- Benchmark: все 10 наборов PASS; `docs/qa-256/benchmark-256.json`. Ключевые фактические метрики: held-out precision 1.0 (TP 425/FP 0/FN 0/TN 512), подъём recall 1.0, recall отложенных поручений 1.0 (125), casual FP 0.0 (0/412), contrast 1.0, executor 1.0, temporal 1.0, multi-task F1 1.0 (TP 596), scenarios 500/500, clarifications 200/200, voice 200/200 + parity 1.0, anti-spam 100/100 (0 дублей/утечек), cleanup 50/50 (0 восстановлений).
- `CLEAR-001..030`: 30/30 PASS (`docs/qa-256/clear-scenarios-256.json`).
- Manifest/archive: `tools/release_manifest.py verify --archive --root .` — PASS на точном финальном SHA; `source.zip` comment = commit, SHA-256 в `dist/2.5.6/evidence.json`.
- Kit integrity: `dist/2.5.6/verify_kit.py` — PASS; точные SHA в evidence/review.
- Backup/restore/rollback: код-откат и additive migration проверены на синтетических профилях и существующих lifecycle/upgrade/rollback тестах; production не изменялся.

## 3. Статус готовности

**NO_GO до завершения Live QA владельцем и независимого допуска.** Причины:
- Live QA 2.5.6 в реальных клиентах Telegram (UI-кнопки, компактная карточка, `/tasks_clear`, помощник очистки, утренняя сводка 07:00 МСК, голосовые) владельцем не выполнялась — `NOT_VERIFIED`;
- Linux CI/нативная регрессия на точном финальном SHA и lifecycle-репетиция в изолированном Linux-окружении требуют отдельного запуска/подтверждения; Windows-прогон даёт только `PORTABLE_FUNCTIONAL`;
- внешний LLM-провайдер не проверялся (по умолчанию выключен, работает детерминированный fallback);
- юридические вопросы из `docs/LEGAL_COMPLIANCE_REPORT.md` остаются открытыми.

`dist/2.5.6/evidence.json` и `review.json` фиксируют фактические PASS/NOT_VERIFIED и `NO_GO`; `DEPLOYMENT_VERIFIED` для 2.5.6 не создавался. Production остаётся на 2.5.5.2 RC (`77b4933`), не изменён.
