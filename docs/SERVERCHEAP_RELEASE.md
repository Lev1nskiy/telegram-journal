# Обновление ServerCheap до 2.4.2 RC

Цель: Ubuntu 24.04 LTS, Python 3.12.3, `journal`, `/opt/telegram-journal/app`, `telegram-journal.service`, текущий runtime `/opt/journal-runtime-2.4.1`, исходники `49c4bfae84ef6653a949220cd22d50b9b8b1722a`. Пакет не обновляет VPS сам; команды ниже выполняются после отдельного решения владельца.

## Windows PowerShell

Скачай ZIP и sidecar SHA-256 из поставки. Подставь действительный адрес VPS и своего SSH-администратора вместо примеров.

```powershell
$Vps = "YOUR_VPS_HOST"
$Admin = "YOUR_SSH_ADMIN"
Get-FileHash .\telegram-journal-2.4.2-rc.zip -Algorithm SHA256
Get-Content .\telegram-journal-2.4.2-rc.zip.sha256
scp .\telegram-journal-2.4.2-rc.zip "${Admin}@${Vps}:/tmp/"
ssh "${Admin}@${Vps}"
```

## Ubuntu: подготовка

Не запускать прежний установщик 2.4.1 от root. Новый установщик требует защищённую root-копию релиза и создаёт отдельный root-owned runtime. Приложение продолжает работать под `journal`.

```sh
unzip /tmp/telegram-journal-2.4.2-rc.zip -d /tmp/journal-unpack-242
sudo install -d -m 755 /opt/telegram-journal-releases/2.4.2
sudo cp -R /tmp/journal-unpack-242/journal-release-2.4.2/. /opt/telegram-journal-releases/2.4.2/
sudo chown -R root:root /opt/telegram-journal-releases
sudo find /opt/telegram-journal-releases -type d -exec chmod 755 {} +
sudo find /opt/telegram-journal-releases -type f -exec chmod 644 {} +
cd /opt/telegram-journal-releases/2.4.2
sha256sum -c SHA256SUMS
```

Все родительские каталоги, код релиза и root-runtime должны принадлежать root и быть недоступны группе/остальным для записи. Установщик проверяет это до Python-кода. Не пытайся обходить отказ через chmod 777 или запуск пользовательской `.venv` от root. Для стандартного venv нужен установленный Ubuntu `python3-venv`, для бэкапа — `age`. Приватный age-ключ остаётся у владельца копии.

Существующие рабочие файлы проверяются по опубликованным хешам 2.4.1. Если сервер изменяли вручную, сначала сравнить изменения; не подменять baseline-хеши ради прохождения проверки.

## Применение

Вместо `PUBLIC_AGE_RECIPIENT` используй свой публичный `age1...` recipient.

```sh
sudo env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash --noprofile --norc \
  /opt/telegram-journal-releases/2.4.2/ops/install_candidate.sh 'PUBLIC_AGE_RECIPIENT'
```

Скрипт проверяет кандидат и baseline, создаёт `/opt/journal-runtime-2.4.2` системным Python и устанавливает lock-зависимости в защищённое окружение. Существующую runtime 2.4.1 не использует как root. Тесты запускаются от `journal` с очищенной средой. Затем создаёт приватную age-копию приложения, всех профилей/ключей и выбранной systemd-конфигурации. Venv не включается, его зависимости воспроизводимы по lock.

Служба останавливается; непустая новая inbox блокирует замену/откат, исходящие очереди не выбрасываются. Публичные файлы заменяются, сохраняется комплект code rollback. Добавляется только drop-in `99-journal-runtime.conf`: новый ExecStart и TimeoutStopSec=90. Существующие EnvironmentFile, Cronitor и прочие настройки службы остаются. Установщик ждёт строку версии, active и стабильный PID. Ошибка после остановки вызывает попытку возврата кода и прежнего runtime drop-in.

Сохрани напечатанный `Code rollback directory`, age-файл и его sidecar. Расшифровку age и восстановление проверь на своей машине до использования копии как единственной защиты. Живую SQLite в чат/Git не передавать.

## Проверка

```sh
sudo systemctl is-active telegram-journal
sudo systemctl show telegram-journal -p MainPID -p NRestarts -p MemoryCurrent
sudo -u journal /usr/bin/python3 -I /opt/telegram-journal-releases/2.4.2/ops/check_health.py \
  /opt/telegram-journal/app/.journal-health.json
```

Health: exit 0 — свежий heartbeat без внутренней неисправности; 1 — fault/stale/backlog; 2 — внешняя недоступность polling Telegram. Health обновляется каждые 5 с, считается устаревшим после 20 с. Он дополняет проверку systemd. Оператор root может читать агрегаты из файла; обычный пользователь бота получает только свою очередь через `/runtime_status`.

Для существующего Cronitor использовать health exit status в уже настроенном проверочном скрипте: 0 даёт healthy лишь вместе с active unit; 1 — fail; 2 — отдельно отметить внешнюю сеть/API, не отправлять ложный healthy. Ключ телеметрии остаётся в существующем приватном окружении. Cron/timer и Telegram не изменяются автоматически. Root-cron запускает защищённую копию checker с `/usr/bin/python3 -I`, не код из writable app или venv.

В Telegram выполнить [LIVE_QA_2_4_2](LIVE_QA_2_4_2.md). Затем при необходимости [ROLLBACK_2_4_2](ROLLBACK_2_4_2.md). Старые базы не удалять; новые ключи вместо прежних не создавать. UFW, Fail2ban и SSH сборка не перенастраивает.

Полный installer/root/systemd/age прогон на VPS при подготовке не выполнен. Автоматические тесты и синтетическая миграция описаны в [релизном отчёте](RELEASE_2_4_2.md).
