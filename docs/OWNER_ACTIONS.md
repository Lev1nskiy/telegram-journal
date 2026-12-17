# Owner Actions — 2.5.7.1 RC

Статус: `READY_TO_DEPLOY` (техническая готовность), `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`, production не изменён.

1. **Проверить комплект:** `dist/2.5.7.1/` — `SHA256SUMS`, `verify_kit.py`, `evidence.json`, `review.json` (`owner_approval=PENDING`, `deployment=NOT_DEPLOYED`), `INSTALL.md`, `ROLLBACK.md`, `reports/` (36 документов). Точный SHA зафиксирован в `evidence.json`; не подменять его другим SHA.
2. **Одобрить установку:** отдельно разрешить установку точного SHA ветки `opencode/2.5.7.1` на production. Агент не устанавливает production и не создаёт `DEPLOYMENT_VERIFIED`.
3. **Одна команда установки (Windows PowerShell; sudo-пароль ввести в терминале, не в чат):**
   используется готовая SSH-команда из итогового отчёта владельцу (без плейсхолдеров в итоговом отчёте; точный путь wrapper `/home/journaladmin/rc2571-deploy-<short>.sh` фиксируется в STAGING_REPORT/evidence.json). Скрипт на VPS проверяет staging и делает preflight/backup до остановки/install/migrate×2/health/auto-rollback.
4. **Откат при необходимости:** готовая SSH-команда отката приведена в итоговом отчёте/ROLLBACK.md; перед плановым откатом отозвать сеансы Story Insights в Telegram; `installed.json` не перезаписывается; при неоднозначных доставках откат блокируется.
5. **Live QA:** выполнить чек-лист LIVE_QA_PLAN.md на контролируемом тестовом диалоге (20 exact / 20 typo / 20 semantic / 20 context / **30 no-answer** / 10 negation / 10 numbers-dates; memory/archive/voice/security/story; реальные WER/CER только при подтверждённых Free/ZDR/attestation).
6. **Суточное наблюдение:** `sudo bash /opt/telegram-journal-releases/2.5.7.1/ops/observe_2571.sh --app /opt/telegram-journal/app --output /home/journaladmin/observe-2571.jsonl --interval 300 --duration 86400`; `OBSERVATION_COMPLETE` только после фактических 86400 c. Не рассылать пользовательское объявление автоматически; публикация — после подтверждения установки/решения владельца.
7. **Отдельные решения:** реальный Groq ASR QA (подтверждение бесплатного тарифа/ZDR/attestation/ключа), VPS hardening (root/UFW/AppArmor/systemd/обновления), синхронизация Google Drive Workspace.
