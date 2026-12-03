# Ручной выпуск 2.5.1.1 RC на действующий VPS

Команды рассчитаны на администратора VPS и проверенный комплект. Рабочий каталог приложения — /opt/telegram-journal/app. Stage /opt/telegram-journal-releases/2.5.1.1 и его родители должны принадлежать root и быть защищены от записи группой и остальными. Независимое одобрение привязывает точный SHA и отчёты к политике владельца на VPS.

## 1. Передать комплект

На Windows под своей учётной записью. Подставьте уже проверенный SSH-адрес, путь к комплекту и порт. Проверьте SHA-256 до отправки.

```powershell
$journalZip = 'REVIEWED_LOCAL_ZIP_PATH'
$journalServer = 'USER@SERVER'
$journalSshPort = 22
$journalZipSha = 'REVIEWED_OUTER_ZIP_SHA256'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $journalZip).Hash -ine $journalZipSha) { throw 'SHA-256 комплекта не совпал' }
scp -o StrictHostKeyChecking=yes -P $journalSshPort $journalZip "${journalServer}:telegram-journal-REVIEWED_40_HEX_SHA.zip"
if ($LASTEXITCODE) { throw 'Передача не завершилась' }
ssh -o StrictHostKeyChecking=yes -p $journalSshPort $journalServer
```

## 2. Снять исходное состояние и распаковать проверенный пакет

На VPS под SSH-пользователем. Оставьте эту сессию открытой и обеспечьте доступ к VPS для наблюдения. Путь upload выводится командой.

```bash
release_sha=REVIEWED_40_HEX_SHA
upload="$HOME/telegram-journal-$release_sha.zip"
stat -c '%s bytes %n' "$upload"
sudo -v
sudo systemctl is-active telegram-journal.service
sudo systemctl show telegram-journal.service -p User -p WorkingDirectory -p MainPID -p NRestarts -p ActiveState -p SubState -p MemoryCurrent -p CPUUsageNSec -p CPUQuotaPerSecUSec -p MemoryMax -p MemorySwapMax
sudo journalctl -u telegram-journal.service -p err --since '-30 min' --no-pager
df -h /opt /var/backups /var/lib
free -h
nproc
date --iso-8601=seconds
printf 'Путь к переданному файлу: %s\n' "$upload"
sudo -i
```

Ниже команды в открытой root-сессии на VPS. Подставьте абсолютный путь из предыдущего вывода. Ошибка проверки прерывает блок. Разберите её до продолжения, сохраняя существующие каталоги и данные.

```bash
set -euo pipefail
umask 077
release_sha=REVIEWED_40_HEX_SHA
outer_sha=REVIEWED_OUTER_ZIP_SHA256
archive_sha=REVIEWED_SOURCE_ZIP_SHA256
upload='/HOME_OF_SSH_USER/telegram-journal-REVIEWED_40_HEX_SHA.zip'
app=/opt/telegram-journal/app
unit=telegram-journal.service
incoming=/root/telegram-journal-upload-$release_sha
stage=/opt/telegram-journal-releases/2.5.1.1
bundle=/var/lib/telegram-journal-release-evidence/$release_sha
test "$(id -u)" = 0
test "$(systemctl show "$unit" -p WorkingDirectory --value)" = "$app"
test "$(systemctl show "$unit" -p User --value)" = journal
command -v age
test -f "$upload"
mkdir -m 700 "$incoming"
install -m 600 "$upload" "$incoming/release.zip"
printf '%s  %s\n' "$outer_sha" "$incoming/release.zip" | sha256sum -c -
/usr/bin/python3 -I -m zipfile -e "$incoming/release.zip" "$incoming/package"
package=$incoming/package
printf '%s  %s\n' "$archive_sha" "$package/source.zip" | sha256sum -c -

secure_directory() {
  local target=$1 owner mode
  if [[ ! -e $target && ! -L $target ]]; then
    mkdir -m "$2" "$target"
  fi
  [[ -d $target && ! -L $target ]]
  read -r owner mode < <(stat -c '%u %a' "$target")
  [[ $owner == 0 ]]
  (( (8#$mode & 8#022) == 0 ))
}
for parent in / /opt /var /var/lib /usr /usr/local /usr/local/lib /etc; do
  test -d "$parent"
  secure_directory "$parent" 755
done
secure_directory /opt/telegram-journal-releases 755
secure_directory /var/lib/telegram-journal-release-evidence 700
mkdir -m 755 "$stage"
mkdir -m 700 "$bundle"
( umask 022; /usr/bin/python3 -I -m zipfile -e "$package/source.zip" "$stage" )
install -m 600 "$package/source.zip" "$package/evidence.json" "$bundle/"
cp -R "$package/reports" "$bundle/"
(cd "$app"; sha256sum --strict --quiet -c "$stage/ops/baseline_2_5_1.sha256")
```

Последняя команда сверяет опубликованный baseline 2.5.1 8e2b0a05ad1534a458f28e1da5236ced8a5c69fd. При несовпадении нужен отдельный разбор фактической версии. Если каталог stage уже занят, остановитесь и проверьте его принадлежность предыдущей установке.

## 3. Проверить независимый допуск

Владелец открывает проверенный SHA в Draft PR №20, сверяет отчёты и отдельно просматривает ops/verify_local_release.py и ops/manual_deploy.sh. Для нового формата ранжирования требуется актуальная проверенная копия verifier. Политика находится отдельно от комплекта и изменяется только после независимого решения владельца. При отсутствии допуска команда verifier завершится ошибкой.

После ревью подготовьте файлы в той же root-сессии. Существующую политику просмотрите перед внесением изменений.

```bash
secure_directory /usr/local/lib/telegram-journal 755
secure_directory /etc/telegram-journal 700
trust=/usr/local/lib/telegram-journal
policy=/etc/telegram-journal/local-release-policy.json
for path in "$trust/verify_local_release.py" "$trust/manual_deploy.sh" "$policy"; do
  test ! -L "$path"
done
install -o root -g root -m 644 "$stage/ops/verify_local_release.py" "$trust/verify_local_release.py"
install -o root -g root -m 755 "$stage/ops/manual_deploy.sh" "$trust/manual_deploy.sh"
editor "$policy"
chown root:root "$policy"
chmod 600 "$policy"
```

Пример содержимого политики для отдельно проверенного SHA и canonical evidence digest.

```json
{
  "repository": "Lev1nskiy/telegram-journal",
  "approved_commits": ["REVIEWED_40_HEX_SHA"],
  "approved_evidence_sha256": "REVIEWED_CANONICAL_EVIDENCE_SHA256",
  "minimum_tests": 500,
  "max_age_seconds": 604800,
  "required_gates": []
}
```

Семь проверок встроены в verifier. Это regression, baseline_regression, manifest, memory_compatibility, memory_acceptance, nlp_quality и deep_search_quality. Замена evidence, архива или отчёта требует новой проверки и решения владельца. Evidence действует семь суток с момента создания.

```bash
/usr/bin/python3 -I "$trust/verify_local_release.py" --stage "$stage" --archive "$bundle/source.zip" --evidence "$bundle/evidence.json" --reports "$bundle/reports" --commit "$release_sha"
/usr/bin/python3 -I "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup /var/backups/telegram-journal-code
```

## 4. Установить в согласованное окно

Только после успешной проверки, подтверждения ресурсов и допуска владельца. Подставьте уже используемый публичный age recipient. Снимок создаёт штатный установщик. Перед остановкой службы он сверяет SHA-256 и формат снимка, затем применяет миграции, запускает systemd и проверяет recovery.

```bash
recipient='AGE_PUBLIC_RECIPIENT'
test "${recipient#age1}" != "$recipient"
deploy_started=$(date --iso-8601=seconds)
install_exit=0
/bin/bash "$trust/manual_deploy.sh" "$stage" "$bundle" "$release_sha" "$recipient" || install_exit=$?
printf 'Код установщика: %s\n' "$install_exit"
/usr/bin/python3 -I "$stage/ops/deployment_status.py" --json
```

Продолжайте QA для успешной попытки с вашим commit, verified_backup, rollback_directory, HEALTHY и READY. AVAILABLE_DEGRADED, несовпадение SHA, ошибка установки или отсутствие снимка требуют диагностики перед дальнейшими действиями.

## 5. Проверить службу, копию и продуктовые сценарии

Снимите показатели сразу после recovery и повторите блок после тестовых действий. Проверьте стабильность MainPID и NRestarts, динамику очередей, CPU и память. Журнал ошибок смотрите на VPS и сохраняйте только обезличенные выводы.

```bash
systemctl is-active "$unit"
systemctl show "$unit" -p MainPID -p NRestarts -p ActiveState -p SubState -p MemoryCurrent -p CPUUsageNSec -p CPUQuotaPerSecUSec -p MemoryMax -p MemorySwapMax
journalctl -u "$unit" --since "$deploy_started" -p err --no-pager
runuser -u journal -- /usr/bin/python3 -I -c 'import json,sys; h=json.load(open(sys.argv[1])); print(json.dumps({k:h.get(k) for k in ("state","readiness","reasons","inbox","oldest_age")},ensure_ascii=False)); raise SystemExit(not (h.get("state")=="HEALTHY" and h.get("readiness")=="READY" and not h.get("reasons")))' "$app/.journal-health.json"
/usr/bin/python3 -I "$stage/ops/deployment_status.py" --json
```

Подставьте точный verified_backup из статуса попытки. Установщик уже сверил снимок до остановки службы. Эта повторная проверка читает зашифрованный файл на VPS.

```bash
verified_backup='/var/backups/telegram-journal/application-EXACT_TIMESTAMP.tar.gz.age'
/opt/journal-runtime-2.5.1.1/bin/python -I "$stage/ops/deployment_receipt_2511.py" --verify-backup "$verified_backup"
```

На доверенной машине владельца с уже имеющимся ключом age проверьте чтение копии. Укажите путь к защищённой локальной копии самого зашифрованного файла и к ключу. Рабочая база при этом не изменяется.

```bash
set -o pipefail
age --decrypt -i "$age_identity" "$verified_backup" | tar -tzf - >/dev/null
```

Проверьте /version и /runtime_status, затем пройдите таблицу Journal, Memory, Voice, Deep Search, Tasks, Files, Export, Health, Recovery и изоляции в [QA_2_5_1_1.md](QA_2_5_1_1.md). Отдельно сверьте известную запись владельца и единичность событий. Используйте синтетические данные тестовых аккаунтов. Допуск фиксируется после фактических результатов, включая проверку ресурсов и ошибок.

## 6. Восстановить при критическом сбое

Сначала определите, что сделал установщик. Сохраните status.json, recovery.json и защищённый диагностический журнал. Состояние RUNNING или UNKNOWN_FINAL требует проверки процесса. Не запускайте параллельную попытку.

Если требуется кодовый откат, установите точный rollback_directory из отчёта той же попытки. Штатный preflight отката блокирует опасные SENDING/UNKNOWN; при отказе разберите доставку с сохранением данных.

```bash
rollback_code='/var/backups/telegram-journal-code/EXACT_BACKUP/code'
/bin/bash "$stage/ops/install_candidate.sh" --rollback "$rollback_code"
systemctl is-active "$unit"
systemctl show "$unit" -p MainPID -p NRestarts -p ActiveState -p SubState
journalctl -u "$unit" -p err --since '-15 min' --no-pager
```

Подтвердите исходную версию через /version и состояние через /runtime_status. Кодовый откат сохраняет текущие базы и ключи. Для восстановления данных из age-снимка требуется отдельное решение владельца с учётом принятых после снимка событий. См. [ROLLBACK_2_5_1_1.md](ROLLBACK_2_5_1_1.md).
