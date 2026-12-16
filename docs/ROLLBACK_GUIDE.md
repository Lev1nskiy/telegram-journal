# Руководство по откату Telegram Journal 2.5.6 RC

Дата: 2026-12-16. Ветка: `opencode/2.5.6`.

Откат возвращает код, systemd-конфигурацию и `installed.json` предыдущей версии, сохраняя новые базы и пользовательские данные. Не восстанавливайте старый полный снимок VPS поверх новых сообщений без отдельного решения владельца: это может потерять сообщения, полученные после снимка. Откат применим и до создания `DEPLOYMENT_VERIFIED`, и после него.

## 1. Перед откатом

Статусы: `READY_TO_DEPLOY` — только техническая готовность комплекта (для 2.5.6 автоматические gates PASS на точном SHA); `INSTALLED_PENDING_LIVE_QA` — контролируемая установка выполнена, Live QA ещё не завершена; `DEPLOYMENT_VERIFIED` — только после успешного Live QA и отдельного решения владельца. Откат применяется и из `INSTALLED_PENDING_LIVE_QA`, и после `DEPLOYMENT_VERIFIED`. Для 2.5.6 production не изменялся, установка не выполнялась, `DEPLOYMENT_VERIFIED` не создавался.

1. Зафиксируйте текущее состояние: версию/SHA, `systemctl show telegram-journal.service`, `.journal-health.json`, `installed.json`, путь к `RC256_ROLLBACK_DIR`, путь к age-резервной копии и журналы.
2. Если Story Insights подключён, отзовите его сеанс: `/stories_off` в чате с ботом или вручную в Telegram → **Настройки → Устройства**, завершив сеанс **Journal Story Insights**. При аварии завершите сеанс через «Устройства» в любом случае.
3. Проверьте `$work/code/rollback.json` и `$work/installed.json`, сохранённые при установке. Не удаляйте их до завершения отката. Если откат заблокирован проверкой неоднозначной доставки (`ROLLBACK_BLOCKED_UNKNOWN_DELIVERY`), не обходите защиту: зафиксируйте `BLOCKED` и разберитесь с доставкой, сохраняя данные и журналы.

## 2. Откат кода 2.5.6 → baseline 2.5.5.2 RC

Замените `/opt/telegram-journal-releases/2.5.6` на фактический stage, а `$work` — на сохранённый `RC256_ROLLBACK_DIR`. Команды выполняются из защищённой root-сессии или через `sudo`.

```bash
set -euo pipefail
umask 077
stage=/opt/telegram-journal-releases/2.5.6
runtime=/opt/journal-runtime-2.5.6
app=/opt/telegram-journal/app
unit=telegram-journal.service
work=/var/backups/telegram-journal-code/rc256-XXXXXXXX
receipt=/var/lib/telegram-journal-deployments/installed.json

test -f "$work/code/rollback.json"
test -f "$work/installed.json"

systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]

# Read-only guard: не пропускает откат при неоднозначной доставке.
runuser -u journal -- "$runtime/bin/python" -IB \
  "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version '2.5.5.2 RC'

/usr/bin/python3 -I "$stage/ops/release_files.py" rollback \
  --app "$app" --previous "$work/code"
/usr/bin/python3 -I "$stage/ops/release_files.py" validate --source "$app"

drop=/etc/systemd/system/telegram-journal.service.d/zzz-2.5.6.conf
if [[ -f $drop ]]; then
  rm -f "$drop"
  systemctl daemon-reload
fi

install -m 644 "$work/installed.json" "$receipt.rc256-tmp"
mv -T "$receipt.rc256-tmp" "$receipt"

systemctl start "$unit"
systemctl show "$unit" --no-pager \
  -p Description -p ActiveState -p SubState -p NRestarts -p MainPID -p ExecStart
/usr/bin/python3 -IB "$stage/ops/recovery_gate_2503.py" \
  --app "$app" --unit "$unit" --output "$work/health-restored.json"
/usr/bin/python3 -I -c 'import json,sys; sys.exit(json.load(open(sys.argv[1])).get("fully_recovered") is not True)' "$work/health-restored.json"
/usr/bin/python3 -I "$app/ops/check_health.py" "$app/.journal-health.json"
```

Ожидается `active/running`, `NRestarts=0`, Health `HEALTHY/READY`, пустые `reasons`, описание службы baseline (`Telegram Journal 2.5.5.2 RC`), `installed.json` с baseline 2.5.5.2 RC и отсутствие сеанса **Journal Story Insights** в Telegram → Устройства. Проверьте Journal, Memory, задачи и напоминания. Если откат или Health не удался, не запускайте повторную установку до разбора журналов; при необходимости обратитесь к сохранённому age-backup, но не перетирайте новые данные старым снимком автоматически.

## 3. Данные и совместимость

- Миграция 2.5.6 аддитивна и идемпотентна; при откате старые задачи, архив, настройки, Story Insights и согласия сохраняются. Удалённые кнопкой/командой `/tasks_clear` задачи и отменённые напоминания не восстанавливаются: строки `jm_tasks` отсутствуют, очередь удалена, а `memory_seen`/tombstones блокируют повторное создание старым `LegacyMemory`. Новые служебные таблицы (`jm_tombstones`, `jm_diagnostics`, `jm_clear_log`, `jm_feedback`) старый код игнорирует.

- Таблица согласий `consents` в `/var/lib/telegram-journal-stories/profiles.sqlite` не удаляется: старый код 2.5.5.2 RC её игнорирует, а повторное обновление сможет снова использовать совместимую схему. Не откатывайте `profiles.sqlite` к старой копии без отдельного решения владельца.
- Профили `watch` без согласия при запуске 2.5.6 переводились в паузу и не обрабатывались; при откате старый код может снова обрабатывать сохранённые `watch`-профили. Если владелец не хочет обработки, до отката или сразу после него отзовите сеансы Story Insights через «Устройства» и выполните `/stories_off` (либо удалите профиль штатной процедурой). Не оставляйте активный сеанс Journal Story Insights без необходимости.
- Откат применим к ручной установке по [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md). Если до этого в production оставался незавершённый controlled-режим 2.5.5.1, его откат выполняется отдельно по [CONTROLLED_DEPLOY_2551.md](CONTROLLED_DEPLOY_2551.md) командой `install_2551.sh rollback`; не используйте для 2.5.5.1 скрипт `prepare_rollback_2511.py` с `--previous-version '2.5.5.1 RC'` — этот baseline им не поддерживается.
- Полный снимок VPS может потерять сообщения и изменения, полученные после снимка; восстановление старого снимка — отдельная операция с решением владельца, а не обычный откат кода.
- После отката не создавайте `DEPLOYMENT_VERIFIED` для неустановленной/откатанной версии и не отправляйте массовые уведомления; зафиксируйте фактические версию/SHA, Health/Recovery, сохранённые `RC256_ROLLBACK_DIR`/`installed.json` и причину отката без секретов и персональных данных.
