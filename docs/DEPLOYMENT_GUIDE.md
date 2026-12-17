# Deployment Guide 2.5.7.1 RC

> Актуально для 2.5.7.1 RC: [DEPLOYMENT_REPORT.md](DEPLOYMENT_REPORT.md), [STAGING_REPORT.md](STAGING_REPORT.md), [MIGRATION_REPORT.md](MIGRATION_REPORT.md), [ROLLBACK_REPORT.md](ROLLBACK_REPORT.md), [OWNER_ACTIONS.md](OWNER_ACTIONS.md), [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md), [OBSERVATION_PLAN.md](OBSERVATION_PLAN.md). Установка: `ops/install_2571.sh` поддерживает 2.5.6.2→2.5.7.1 и 2.5.7→2.5.7.1, backup+verify до остановки, migrate ×2, auto-rollback, `INSTALLED_PENDING_LIVE_QA`; production не изменяется без разрешения владельца.

> Актуально для 2.5.7 RC: [DEPLOYMENT_PLAN.md](DEPLOYMENT_PLAN.md), [OWNER_ACTIONS.md](OWNER_ACTIONS.md), [ROLLBACK_REPORT.md](ROLLBACK_REPORT.md), [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md). Установка 2.5.7 выполняется `ops/install_257.sh` (backup+verify до остановки службы, migrate_257 ×2, health/recovery/SQLite/Vault/queues/smoke, auto-rollback, `INSTALLED_PENDING_LIVE_QA`); production не изменяется без разрешения владельца. Ниже сохранена историческая инструкция 2.5.6.1.

# Руководство по контролируемой установке Telegram Journal 2.5.6.1 RC

Дата: 2026-12-17. Ветка: `opencode/2.5.6.1`. Production baseline: `2.5.6 RC`
(`3c16574977740fe870be5c12ec802b8aec743c02`, manifest
`ffe15f59c102b8452e1493fabbd11dab273bdce809b0a52d1ebf9604c87df905`).

Установка выполняется **только владельцем** после проверки артефактов, резервной
копии, условий Groq и отдельного разрешения на точный SHA. Автоматический
деплой, массовая рассылка и создание `DEPLOYMENT_VERIFIED` до Live QA
запрещены. Команды приведены для Linux VPS (Ubuntu 24.04, production-путь
`/opt/telegram-journal/app`). Секреты не передаются в чат и не попадают в отчёт;
пароль sudo вводится только владельцем в терминале.

**Важно:** публичный запуск Story Insights остаётся заблокированным до
юридической оценки (см. [LEGAL_COMPLIANCE_REPORT.md](LEGAL_COMPLIANCE_REPORT.md)).
Установка hotfix не означает юридическое одобрение и не отменяет ограничения
2.5.6.

## 1. Предварительные условия

1. Получите отдельное разрешение владельца на установку конкретного SHA
   ветки `opencode/2.5.6.1`, проверьте чистоту дерева:
   `git rev-parse HEAD`, `git status --porcelain=v1`.
2. Проверьте комплект `dist/2.5.6.1`:
   ```bash
   cd dist/2.5.6.1
   python3 verify_kit.py
   sha256sum --strict -c SHA256SUMS
   ```
   Убедитесь, что `evidence.json`/`review.json` относятся к этому SHA, а
   `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`, Live QA/реальный Groq —
   `NOT_VERIFIED` (если владелец ещё не подтвердил обратное). При несовпадении
   SHA/хешей остановитесь.
3. Проверьте production (только чтение):
   ```bash
   systemctl show telegram-journal.service --no-pager \
     -p Description -p ActiveState -p SubState -p NRestarts -p MainPID -p ExecStart
   sudo /usr/bin/python3 -I /opt/telegram-journal/app/ops/check_health.py \
     /opt/telegram-journal/app/.journal-health.json
   sudo cat /var/lib/telegram-journal-deployments/installed.json
   ```
   Ожидается работающая `2.5.6 RC`, `installed.json` с baseline `2.5.5.2 RC`
   (он **не перезаписывается** до Live QA/отдельного решения владельца).
4. Убедитесь, что нет незавершённой предыдущей контролируемой операции и
   достаточно места для backup/stage/runtime/rollback.
5. Проверьте условия Groq по
   [VOICE_PROVIDER_POLICY_2561.md](VOICE_PROVIDER_POLICY_2561.md). Attestation
   policy v2 событийная (без еженедельного TTL) и обновляется только после
   фактической проверки консоли владельцем (см.
   [VOICE_RECOVERY_GUIDE.md](VOICE_RECOVERY_GUIDE.md)); успешный ASR не
   доказывает ZDR/Free Plan.
6. Для Story Insights при плановом откате/обновлении отзовите сеанс
   (`/stories_off` или Telegram → Устройства).

## 2. Резервная копия и stage

1. Создайте зашифрованную age-копию **до** остановки службы штатным
   `ops/backup_application.py` с проверенным публичным age recipient; убедитесь,
   что файл `application-*.tar.gz.age` и `.sha256` созданы и проверены:
   ```bash
   sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
     /opt/telegram-journal-releases/2.5.6.1/ops/deployment_receipt_2511.py \
     --verify-backup /var/backups/telegram-journal/<backup>.tar.gz.age
   ```
   Зашифрованный backup должен также включать `/etc/telegram-journal/voice.env`,
   `voice-attestation.json`, ключи профилей и `installed.json` — штатная
   процедура backup приложения сохраняет защищённые файлы.
2. Распакуйте `source.zip` (ZIP comment = commit) в защищённый root-owned
   stage `/opt/telegram-journal-releases/2.5.6.1` с правами без записи для
   группы/остальных; проверьте `ops/release_files.py validate`.
3. Подготовьте отдельный runtime `/opt/journal-runtime-2.5.6.1` (venv из
   `requirements.lock`/`requirements-nlp.lock`, владелец root, только чтение для
   службы) и убедитесь, что `ops/release_files.py validate` проходит.

## 3. Установка кода и миграция

Порядок обязателен: backup → проверка → остановка службы → код → миграция →
systemd drop-in → запуск → Health/Recovery.

```bash
set -euo pipefail
umask 077
stage=/opt/telegram-journal-releases/2.5.6.1
runtime=/opt/journal-runtime-2.5.6.1
app=/opt/telegram-journal/app
unit=telegram-journal.service
work=/var/backups/telegram-journal-code/rc2561-$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$work"
```

1. Сохраните текущий код/системные файлы и `installed.json` в `$work` (штатный
   rollback-каталог создаётся установщиком; не удаляйте `$work` до завершения
   Live QA/отката).
2. Остановите службу и убедитесь, что `MainPID == 0`:
   ```bash
   sudo systemctl stop "$unit"
   test "$(systemctl show "$unit" -p MainPID --value)" = 0
   ```
3. Установите файлы кандидата в `/opt/telegram-journal/app` через
   `ops/release_files.py install --source "$stage" --app "$app" --previous "$work/code"`
   (или штатный установщик, создающий `rollback.json` и сохраняющий `before`/
   `installed` хеши). Не копируйте файлы вручную поверх базы/ключей.
4. Выполните аддитивную миграцию/сверку дважды (идемпотентность):
   ```bash
   sudo -u journal "$runtime/bin/python" -I "$stage/ops/migrate_2561.py" --app "$app"
   sudo -u journal "$runtime/bin/python" -I "$stage/ops/migrate_2561.py" --app "$app"
   ```
   Скрипт вызывает `migrate_256` и `reconcile_task_state()` для каждого
   профиля; задачи/архив/настройки/Story/согласия не удаляются.
5. Обновите systemd drop-in
   `/etc/systemd/system/telegram-journal.service.d/zzz-2.5.6.1.conf`:
   `ExecStart` должен указывать на
   `/opt/journal-runtime-2.5.6.1/bin/python /opt/telegram-journal/app/bot_22_experimental.py`,
   `Description=Telegram Journal 2.5.6.1 RC`, `User=journal`,
   `WorkingDirectory=/opt/telegram-journal/app`. Выполните
   `systemctl daemon-reload`.
6. Запустите службу `sudo systemctl start telegram-journal.service`.

## 4. Проверка после запуска

1. `systemctl show telegram-journal.service -p ActiveState -p SubState -p NRestarts`
   — `active/running`, `NRestarts=0`.
2. `check_health.py /opt/telegram-journal/app/.journal-health.json` — exit 0,
   `HEALTHY/READY`, `reasons=[]`, `inbox=0`; в `/runtime_status` проверьте
   `subsystem_status.voice` и `degraded_subsystems`.
3. Убедитесь, что в журнале нет ошибок запуска, миграции и утечек секретов.
4. Подготовленный controlled deployment-скрипт 2.5.6.1 после установки и
   миграции обновляет operator-attestation штатной командой
   `ops/voice_attestation.py confirm` на основании фактического подтверждения
   владельца, затем запускает `ops/voice_real_qa.py` (официальный
   `GET /openai/v1/models` + один синтетический OGG), синтетические TMSC-
   проверки в изолированном temp-каталоге, Health/Recovery и deployment smoke
   (см. `docs/VOICE_RECOVERY_GUIDE.md`). Ключ и реальные голосовые не
   печатаются и не передаются.
5. Зафиксируйте обезличенный отчёт об установке: точный SHA, SHA-256
   `source.zip`, факт backup/rollback, Health/Recovery, Voice состояние,
   `installed.json` не изменён до Live QA. Статус — `INSTALLED_PENDING_LIVE_QA`
   (не `DEPLOYMENT_VERIFIED`).
6. `ops/deployment_receipt_2511.py` поддерживает `2.5.6.1 RC` и может создать
   signed receipt после проверки; **не запускайте его для production до
   завершения Live QA и отдельного решения владельца**, чтобы не создать
   `DEPLOYMENT_VERIFIED` преждевременно.

## 5. Откат

При любом сбое — [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md). Не перетирайте новые
базы старым снимком; откат кода возвращает `2.5.6 RC`, сохраняя данные.
