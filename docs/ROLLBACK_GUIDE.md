# Руководство по откату Telegram Journal 2.5.6.1 RC → 2.5.6 RC

Дата: 2026-12-17. Ветка: `opencode/2.5.6.1`. Baseline отката: production
`2.5.6 RC` (`3c16574977740fe870be5c12ec802b8aec743c02`).

Откат возвращает код, systemd-конфигурацию и `installed.json`/rollback-каталог
предыдущей версии, сохраняя новые базы и пользовательские данные. Не
восстанавливайте старый полный снимок VPS поверх новых сообщений без отдельного
решения владельца: это может потерять сообщения после снимка. Откат применим из
`INSTALLED_PENDING_LIVE_QA` и после `DEPLOYMENT_VERIFIED`.

## 1. Перед откатом

1. Зафиксируйте состояние: версию/SHA, `systemctl show
   telegram-journal.service`, `.journal-health.json`, `/runtime_status`,
   `installed.json`, путь к `RC2561_ROLLBACK_DIR`, путь к age-копии, журналы.
2. Если Story Insights подключён, отзовите сеанс: `/stories_off` или Telegram →
   **Настройки → Устройства** → завершить **Journal Story Insights**. При аварии
   завершите сеанс через «Устройства» в любом случае.
3. Проверьте `$work/code/rollback.json` и `$work/installed.json`. Не удаляйте их
   до завершения отката. Если сработала защита от неоднозначной доставки
   (`ROLLBACK_BLOCKED_UNKNOWN_DELIVERY`), не обходите её: зафиксируйте
   `BLOCKED`, сохраните данные/журналы и разберитесь с доставкой.
4. Read-only guard:
   ```bash
   runuser -u journal -- /opt/journal-runtime-2.5.6.1/bin/python -IB \
     /opt/telegram-journal-releases/2.5.6.1/ops/prepare_rollback_2511.py \
     --app /opt/telegram-journal/app --previous-version "2.5.6 RC"
   ```
   Он допускает `2.5.6 RC` и `2.5.6.1 RC`, проверяет отсутствие
   `SENDING`/`UNKNOWN` в `jr_sends`/`jr_control` и не меняет данные.

## 2. Откат кода

Команды выполняются из защищённой root-сессии или через `sudo` (пароль вводит
только владелец). Замените `$work` на фактический `RC2561_ROLLBACK_DIR`.

```bash
set -euo pipefail
umask 077
stage=/opt/telegram-journal-releases/2.5.6.1
runtime_old=/opt/journal-runtime-2.5.6
runtime_new=/opt/journal-runtime-2.5.6.1
app=/opt/telegram-journal/app
unit=telegram-journal.service
work=/var/backups/telegram-journal-code/rc2561-XXXXXXXX
receipt=/var/lib/telegram-journal-deployments/installed.json

test -f "$work/code/rollback.json"
test -f "$work/installed.json"

sudo systemctl stop "$unit"
test "$(systemctl show "$unit" -p MainPID --value)" = 0

# Read-only guard: не пропускает откат при неоднозначной доставке.
runuser -u journal -- "$runtime_new/bin/python" -IB \
  "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version "2.5.6 RC"

# Восстановление кода по rollback.json (новые файлы удаляются, изменённые
# возвращаются, базы/ключи/секреты не затрагиваются).
"$runtime_new/bin/python" -I "$stage/ops/release_files.py" rollback \
  --app "$app" --previous "$work/code"
"$runtime_new/bin/python" -I "$stage/ops/release_files.py" validate --source "$app"

# Вернуть drop-in 2.5.6 RC и убрать drop-in 2.5.6.1.
dropin_dir=/etc/systemd/system/telegram-journal.service.d
rm -f "$dropin_dir/zzz-2.5.6.1.conf"
# Убедитесь, что zzz-2.5.6.conf (или предыдущий drop-in) на месте и указывает
# на /opt/journal-runtime-2.5.6/bin/python.
test -f "$dropin_dir/zzz-2.5.6.conf"
systemctl daemon-reload
systemctl start "$unit"
```

Примечание: если откат выполняется через штатный установщик/скрипт hotfix,
используйте его проверенную процедуру `rollback`, которая уже реализует эти
шаги; команды выше приведены для ручного контроля.

## 3. Проверка после отката

1. `systemctl show "$unit" -p ActiveState -p SubState -p NRestarts` —
   `active/running`, `NRestarts=0`.
2. `sudo /usr/bin/python3 -I /opt/telegram-journal/app/ops/check_health.py
   /opt/telegram-journal/app/.journal-health.json` — exit 0, `HEALTHY/READY`,
   `reasons=[]`, `inbox=0`.
3. `/version` показывает `2.5.6 RC`; `/runtime_status` отвечает, в журнале нет
   ошибок запуска.
4. Проверьте, что новые сообщения/задачи/база и ключи сохранены; миграция
   2.5.6.1 аддитивна и не удаляет задачи, сервер 2.5.6 RC продолжает читать
   данные.
5. Зафиксируйте обезличенный отчёт об откате: причина, точный SHA до/после,
   backup, `RC2561_ROLLBACK_DIR`, Health/Recovery. Секреты и пользовательские
   данные в отчёт не включайте. Статус отката — не `DEPLOYMENT_VERIFIED` для
   2.5.6.1.

## 4. Ограничения

- `installed.json` и события deployment после отката должны соответствовать
  фактически установленной версии; не подменяйте `DEPLOYMENT_VERIFIED` вручную.
- Старый age-снимок содержит данные на момент backup; его полное восстановление
  — отдельная операция с риском потери более новых сообщений.
- После отката штатный deployment-rollback возвращает прежние `voice.env` и
  sidecar attestation из rollback-каталога. Если на 2.5.6 RC подтверждение
  было старым/истёкшим по прежней политике, голосовые могут быть недоступны;
  это ожидаемое поведение privacy-гейтов, а не повод их обходить.
