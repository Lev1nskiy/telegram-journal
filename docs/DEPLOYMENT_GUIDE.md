# Руководство по ручной установке Telegram Journal 2.5.6 RC

Дата: 2026-12-16. Ветка: `opencode/2.5.6`.

Установка выполняется **только владельцем вручную** после проверки артефактов, резервной копии и юридических условий. Автоматический деплой, массовая рассылка и создание `DEPLOYMENT_VERIFIED` до Live QA и отдельного допуска запрещены. Команды приведены для Linux VPS (Ubuntu 24.04, production-путь `/opt/telegram-journal/app`). Все команды выполняются из защищённой root-сессии или через `sudo`; секреты не передаются в чат и не попадают в отчёт.

**Важно:** публичный запуск Story Insights остаётся заблокированным до юридической оценки правового основания обработки сведений о зрителях, уведомления Роскомнадзора, локализации и трансграничной передачи (см. [LEGAL_COMPLIANCE_REPORT.md](LEGAL_COMPLIANCE_REPORT.md)). Установка не означает юридическое одобрение.

## 1. Предварительные условия

1. Проверьте ветку, чистоту дерева и точный SHA релиза (`git rev-parse HEAD`). Зафиксируйте SHA в журнале установки.
2. Проверьте контрольные суммы и манифест:

```bash
cd /path/to/telegram-journal-2.5.6
sha256sum --strict -c SHA256SUMS
python3 tools/release_manifest.py verify --archive --root .
```

Если используется готовый комплект `dist/2.5.6`, дополнительно выполните `python3 verify_kit.py` из его каталога. Финальный комплект проверяет `READY_TO_DEPLOY` (техническая готовность: Windows portable + Linux CI regression/memory/lifecycle + manifest/kit PASS на точном SHA), но **не** является разрешением на установку: `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`, Live QA владельцем `NOT_VERIFIED`, внешний LLM/живой ASR `NOT_VERIFIED`. Не запускайте установку без отдельного разрешения владельца, проверки backup/rollback и доступа к production; при несогласованном статусе или несовпадении SHA остановитесь.

3. Проверьте службу и отсутствие незавершённой контролируемой установки предыдущей версии:

```bash
systemctl show telegram-journal.service --no-pager \
  -p Description -p ActiveState -p SubState -p NRestarts -p MainPID -p ExecStart
sudo /usr/bin/python3 -I /opt/telegram-journal/app/ops/check_health.py \
  /opt/telegram-journal/app/.journal-health.json
sudo cat /var/lib/telegram-journal-deployments/installed.json
```

Если в production остался незавершённый controlled-режим 2.5.5.1 RC (`/root/rc2551-state.env`, запись `controlled.json` в каталоге отката), сначала выполните штатный откат по [CONTROLLED_DEPLOY_2551.md](CONTROLLED_DEPLOY_2551.md) и убедитесь, что служба вернулась на baseline 2.5.5.2 RC, Health `HEALTHY/READY`, а `installed.json` снова соответствует 2.5.5.2 RC. Не устанавливайте 2.5.6 поверх неподтверждённого 2.5.5.1.

4. Проверьте конфигурацию Story Insights и публичный age-получатель:

```bash
sudo stat -c '%U:%G %a %n' /etc/telegram-journal/story.json
```

Ожидается `root:root 600`. Не пересоздавайте файл и не меняйте `key` у существующего файла: это повредит сохранённые Story-профили. Нужен существующий публичный `age1...` получатель; приватный ключ на сервер не загружается. Убедитесь, что на дисках достаточно места для stage, runtime, резервной копии и отката.

## 2. Stage, runtime и резервная копия до остановки службы

Все команды ниже выполняйте с `set -euo pipefail`. Замените `/path/to/telegram-journal-2.5.6` на фактический путь к проверенному исходному дереву.

```bash
set -euo pipefail
umask 077
stage=/opt/telegram-journal-releases/2.5.6
runtime=/opt/journal-runtime-2.5.6
app=/opt/telegram-journal/app
unit=telegram-journal.service
source_dir=/path/to/telegram-journal-2.5.6

sudo test ! -e "$stage"
sudo test ! -e "$runtime"
sudo install -d -m 0755 -o root -g root "$stage"
git -C "$source_dir" archive --format=tar HEAD | sudo tar -xf - -C "$stage"
sudo chown -R root:root "$stage"
sudo find "$stage" -type d -exec chmod 755 {} +
sudo find "$stage" -type f -exec chmod 644 {} +

( umask 022; sudo /usr/bin/python3 -m venv "$runtime" )
( umask 022; sudo env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -IB \
    -m pip install --disable-pip-version-check -r "$stage/requirements.lock" )
( umask 022; sudo env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -IB \
    -m pip install --disable-pip-version-check --no-deps --require-hashes \
    -r "$stage/requirements-story.lock" )
sudo env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -IB \
  "$stage/ops/search_model_assets.py" --registry "$stage/search_models.json"
sudo env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -IB "$stage/ops/check_search_model.py"
sudo runuser -u journal -- "$runtime/bin/python" -IB -c 'import telethon, segno'
sudo runuser -u journal -- "$runtime/bin/python" -IB "$stage/ops/deployment_smoke.py"
```

Создайте и проверьте зашифрованную резервную копию **до остановки службы**:

```bash
read -r -p 'Публичный age1-получатель: ' AGE_RECIPIENT
[[ $AGE_RECIPIENT =~ ^age1[a-z0-9]{58}$ ]]
sudo /usr/bin/python3 -I "$stage/ops/preflight_2451.py" \
  --app "$app" --stage "$stage" --backup /var/backups/telegram-journal-code
backup_out=$(sudo env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -IB \
  "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$AGE_RECIPIENT")
printf '%s\n' "$backup_out"
backup=$(printf '%s\n' "$backup_out" | grep -E '^/var/backups/telegram-journal/application-[^/]+\.tar\.gz\.age$' | tail -n 1)
sudo "$runtime/bin/python" -IB "$stage/ops/deployment_receipt_2511.py" --verify-backup "$backup"
```

Сохраните путь `backup`, его `.sha256` и вывод команды. Дополнительно сохраните защищённую копию `/var/lib/telegram-journal-stories/profiles.sqlite` и `/etc/telegram-journal/story.json` в месте, доступном только владельцу; не помещайте секреты в Git, чат и общие каталоги. Application backup по существующей архитектуре не включает содержимое `Vault` Story Insights.

## 3. Остановка, установка кода и systemd

```bash
work=$(sudo mktemp -d /var/backups/telegram-journal-code/rc256-XXXXXXXX)
echo "RC256_ROLLBACK_DIR=$work"
sudo cp /var/lib/telegram-journal-deployments/installed.json "$work/installed.json"
printf '%s\n' "$backup" | sudo tee "$work/backup" >/dev/null

sudo systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
sudo /usr/bin/python3 -I "$stage/ops/release_files.py" install \
  --source "$stage" --app "$app" --previous "$work/code"
sudo /usr/bin/python3 -I "$stage/ops/release_files.py" validate --source "$app"
sudo runuser -u journal -- "$runtime/bin/python" -IB "$stage/ops/migrate_256.py" --app "$app"
# 2.5.6 migration is additive/idempotent: existing tasks are NOT auto-cleared;
# tombstones/diagnostics/clear log are added lazily without rewriting archive/settings/consents.
```

Проверьте, что drop-in ещё не существует, создайте отдельный drop-in (не перезаписывая предыдущие):

```bash
drop=/etc/systemd/system/telegram-journal.service.d/zzz-2.5.6.conf
sudo test ! -e "$drop"
sudo test ! -L "$drop"
sudo tee "$drop" >/dev/null <<'EOF'
[Unit]
Description=Telegram Journal 2.5.6 RC
[Service]
LoadCredential=journal-story:/etc/telegram-journal/story.json
StateDirectory=telegram-journal-stories
StateDirectoryMode=0700
ExecStart=
ExecStart=/opt/journal-runtime-2.5.6/bin/python /opt/telegram-journal/app/bot_22_experimental.py
EOF
sudo chmod 644 "$drop"
sudo systemctl daemon-reload
sudo systemctl start "$unit"
```

Проверьте Health/Recovery и готовность Story Insights:

```bash
systemctl show "$unit" --no-pager \
  -p Description -p ActiveState -p SubState -p NRestarts -p MainPID -p ExecStart
sudo /usr/bin/python3 -IB "$stage/ops/recovery_gate_2503.py" \
  --app "$app" --unit "$unit" --output "$work/health.json"
sudo /usr/bin/python3 -I -c 'import json,sys; sys.exit(json.load(open(sys.argv[1])).get("fully_recovered") is not True)' "$work/health.json"
sudo /usr/bin/python3 -I "$app/ops/check_health.py" "$app/.journal-health.json"
sudo /usr/bin/python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1]))["story_insights"]; sys.exit(not (d.get("enabled") is True and d.get("running") is True))' "$app/.journal-health.json"
```

Ожидается `active/running`, `NRestarts=0`, `Description=Telegram Journal 2.5.6 RC`, Health `HEALTHY/READY`, пустые `reasons`, `story_insights.enabled=true`, `running=true`. Если Health не восстановился или Story Insights не готов, остановитесь и выполните откат по [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md); Live QA не начинайте.

## 4. Статусы, Live QA и фиксация результата

Различайте статусы:
- **`READY_TO_DEPLOY`** — техническая готовность комплекта (автоматические gates PASS на точном SHA); не разрешение на деплой и не подтверждение Live QA.
- **`INSTALLED_PENDING_LIVE_QA`** — состояние после контролируемой установки на согласованный профиль до завершения Live QA владельцем. В этом состоянии `DEPLOYMENT_VERIFIED` не создаётся, массовые объявления не отправляются; при сбое установки/Health/Story выполняется штатный rollback по [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md).
- **`DEPLOYMENT_VERIFIED`** — только после успешного Live QA, закрытия юридических условий и отдельного решения владельца.

Порядок:
1. Владелец проходит короткий практический чек-лист [LIVE_QA_256.md](LIVE_QA_256.md) на точном SHA в реальном клиенте Telegram и согласованных тестовых/боевых профилях по своему решению. Фиксируются только булевы результаты и агрегаты, без ID, имён, QR, сессий и текстов переписки.
2. Автоматические проверки фиксируются в [QA_256.md](QA_256.md) и итоговом комплекте; непроведённые проверки остаются `NOT_VERIFIED`. Синтетика не заменяет Live QA.
3. До завершения Live QA, закрытия юридических блокеров и отдельного решения владельца `DEPLOYMENT_VERIFIED` не создаётся. `installed.json` до этого момента может оставаться на baseline 2.5.5.2 RC — это ожидаемо для ручной установки; эксплуатационный статус после установки — `INSTALLED_PENDING_LIVE_QA`, не `DEPLOYMENT_VERIFIED`.
4. Только после успешного Live QA и отдельного допуска владельца создайте подписанное событие `DEPLOYMENT_VERIFIED` (без автоматического объявления). `ops/deployment_receipt_2511.py` поддерживает версию `2.5.6 RC` (исправлено и проверено изолированным regression-тестом `qa/test_deployment_256.py` и lifecycle-репетицией с `environment=test`; production-receipt при этом не создавался):

```bash
sudo "$runtime/bin/python" -IB "$stage/ops/deployment_receipt_2511.py" \
  --app "$app" \
  --backup "$backup" \
  --commit "$(git -C "$source_dir" rev-parse HEAD)" \
  --previous-version '2.5.5.2 RC' \
  --environment production --no-announcement
```

Проверьте `installed.json`, новый `event-*.json` в `/var/lib/telegram-journal-deployments`, Health/Recovery и `/version` в боте. Не редактируйте `installed.json`, отчёты и `SHA256SUMS` вручную. Массовое объявление автоматически не отправляется.

## 5. Что сохранить после установки

- точный commit SHA, `source_sha256`, `manifest_sha256`, вывод Health/Recovery;
- путь `RC256_ROLLBACK_DIR`, содержимое `$work/installed.json`, `$work/backup`, путь к age-копии и её `.sha256`;
- журнал службы `journalctl -u telegram-journal.service` и обезличенные результаты Live QA;
- для отката или разбора — [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md).
