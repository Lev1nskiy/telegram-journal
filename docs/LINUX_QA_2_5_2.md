# Изолированная репетиция 2.5.2 RC на Ubuntu

Сценарий рассчитан на существующий Ubuntu 24.04 с systemd. Он использует подставные ключ, профили, сообщения и получателя age. Пишет только в новый `/var/lib/telegram-journal-qa/run-*`. Отдельный transient unit ограничивает CPU и память, закрывает сеть, production-каталоги и шины systemd. Сценарий проверяет подлинный baseline, отказ на writable stage, зашифрованную копию и восстановление SQLite, реальную замену файлов, миграцию, отказ отката при `UNKNOWN`, обратную замену и сохранность ключа, источника и задачи. В отчёте указан объём репетиции. Проверка полного установщика, recovery рабочего systemd и ресурсный профиль оцениваются отдельно.

## PowerShell

В каталоге распакованного release-пакета прочитайте точный SHA и SHA-256 источников из ранее проверенного evidence. `baseline.zip` должен быть результатом `git archive --format=zip` для `d657f9832db406037db7f5b0130f4a9e967584d2`. Передайте только исходники и синтетический сценарий в новом каталоге пользователя, используя сохранённый ключ хоста.

```powershell
$vps = Read-Host 'Проверенное SSH-подключение к VPS'
if ($vps -notmatch '^(?:[a-zA-Z0-9_.-]+@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { throw 'Неверное SSH-имя' }
$release = (Get-Content -LiteralPath evidence.json -Raw | ConvertFrom-Json).payload
if ($release.commit -notmatch '^[a-f0-9]{40}$' -or
    (Get-FileHash -LiteralPath source.zip -Algorithm SHA256).Hash -ne $release.archive_sha256) { throw 'Исходники не совпали' }
$upload = "tj-qa-$($release.commit.Substring(0, 12))"
ssh -o StrictHostKeyChecking=yes $vps "umask 077; mkdir -- $upload"
if ($LASTEXITCODE -ne 0) { throw 'Папка загрузки не создана' }
scp -o StrictHostKeyChecking=yes source.zip baseline.zip "${vps}:$upload/"
if ($LASTEXITCODE -ne 0) { throw 'Передача прервана' }
$release | Select-Object commit, archive_sha256
Get-FileHash -LiteralPath baseline.zip -Algorithm SHA256
```

## Ubuntu

Сначала создайте отдельное окружение QA с зафиксированными зависимостями релиза под обычным SSH-пользователем. Используйте доверенную копию `requirements.lock` из сверенного `source.zip`. Стендовые модули требуют не менее Python 3.12 и штатные утилиты `age`, `age-keygen`, `sha256sum`, `systemd-run`. Подготовка зависимостей выполняется вне sandbox. Если этих средств или свободной памяти нет, оставьте проверку `NOT_VERIFIED`.

```bash
read -r -p '12 первых знаков SHA кандидата: ' short
read -r -p 'Проверенный SHA-256 source.zip: ' source_hash
[[ $short =~ ^[a-f0-9]{12}$ && $source_hash =~ ^[a-f0-9]{64}$ ]] || exit 1
printf '%s  %s\n' "$source_hash" "$HOME/tj-qa-$short/source.zip" | sha256sum --strict -c - || exit 1
unzip -p "$HOME/tj-qa-$short/source.zip" requirements.lock > "$HOME/tj-qa-requirements.lock" || exit 1
python3 -m venv "$HOME/tj-qa-venv"
"$HOME/tj-qa-venv/bin/python" -m pip install --disable-pip-version-check -r "$HOME/tj-qa-requirements.lock"
```

Выполните блок под `sudo -i` в Bash. Введите отдельно сверенные SHA, суммы, абсолютные пути загрузки и изолированного окружения. Код из пользовательского окружения не запускается с полными root-привилегиями. Сначала будет создан отдельный unit с пустым набором Linux capabilities и файловой изоляцией. Перед прогоном сверяйте свободную память, чтобы не создавать конкуренцию рабочей службе.

```bash
set -Eeuo pipefail
umask 077
read -r -p 'Полный SHA кандидата: ' candidate
read -r -p 'Проверенный SHA-256 source.zip: ' source_hash
read -r -p 'Проверенный SHA-256 baseline.zip: ' baseline_hash
read -r -p 'Абсолютный путь к папке tj-qa-…: ' upload
read -r -p 'Абсолютный путь к папке tj-qa-venv: ' venv
[[ $candidate =~ ^[a-f0-9]{40}$ && $source_hash =~ ^[a-f0-9]{64}$ && $baseline_hash =~ ^[a-f0-9]{64}$ ]]
[[ $upload == /home/*/tj-qa-"${candidate:0:12}" && $venv == /home/*/tj-qa-venv ]]
command -v age age-keygen systemd-run sha256sum unzip >/dev/null
systemctl --no-pager is-active telegram-journal.service
free -m
awk '/^MemAvailable:/ { found=1; ok=$2>=768*1024 } END { exit !(found && ok) }' /proc/meminfo
root=/var/lib/telegram-journal-qa
if [[ ! -e $root && ! -L $root ]]; then mkdir -m 700 -- "$root"; fi
test -d "$root" && test ! -L "$root" && test "$(stat -c '%u:%a' "$root")" = '0:700'
work=$(mktemp -d "$root/run-XXXXXXXX")
install -m 600 -- "$upload/source.zip" "$upload/baseline.zip" "$work/"
printf '%s  %s\n' "$source_hash" "$work/source.zip" "$baseline_hash" "$work/baseline.zip" | sha256sum --strict -c -
unzip -p "$work/source.zip" qa/linux_release_252.py > "$work/rehearse.py"
unit="telegram-journal-qa-$(tr -d - </proc/sys/kernel/random/uuid).service"
printf 'Отчёты %s\n' "$work"
systemd-run --unit="$unit" --collect --wait --pipe --working-directory="$work" \
  --property=ProtectSystem=strict --property=ProtectHome=read-only --property=PrivateTmp=yes \
  --property=PrivateNetwork=yes --property=PrivateDevices=yes --property=ProtectProc=invisible \
  --property=ProtectKernelTunables=yes --property=ProtectKernelModules=yes --property=ProtectControlGroups=yes \
  --property=NoNewPrivileges=yes --property=CapabilityBoundingSet= --property=RestrictSUIDSGID=yes \
  --property=RestrictAddressFamilies=AF_UNIX --property=CPUQuota=40% --property=MemoryMax=384M \
  --property=MemorySwapMax=0 --property=TasksMax=32 --property=RuntimeMaxSec=600 \
  --property="ReadWritePaths=$work" \
  --property='InaccessiblePaths=-/root -/opt/telegram-journal -/opt/telegram-journal-releases -/etc/telegram-journal -/etc/default/telegram-journal -/etc/systemd/system/telegram-journal.service -/etc/systemd/system/telegram-journal.service.d -/var/backups/telegram-journal -/var/backups/telegram-journal-code -/var/lib/telegram-journal-deployments -/run/systemd/private -/run/dbus/system_bus_socket -/run/user' \
  --setenv=SYSTEMD_PAGER=cat --setenv=PYTHONUTF8=1 \
  "$venv/bin/python" -I "$work/rehearse.py" --work "$work" --commit "$candidate" --archive-sha256 "$source_hash"
cat "$work/linux-rehearsal-252.json"
systemctl --no-pager is-active telegram-journal.service
```

В evidence переносите фактический результат с SHA и ссылкой на отчёт. `PASS` в `linux-rehearsal-252.json` подтверждает перечисленные компоненты. Для `linux_release=PASS` владелец дополнительно сверяет полный Linux lifecycle с isolated systemd, production wrapper и recovery. Сам сценарий не создаёт политику допуска и не запускает рабочий установщик с положительным допуском. Ресурсный профиль измеряется отдельным прогоном с `CPUQuota=200%`, `MemoryMax=3800M` и `MemorySwapMax=0` в условиях, в которых ему доступен полный лимит без риска для рабочей службы.
