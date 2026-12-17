> **Исторический документ 2.4.5.** Семидневный TTL подтверждения условий Groq был внутренним
> решением 2.4.5 и пересмотрен в 2.5.6.1 RC на событийную политику v2 без календарного TTL;
> см. [ATTESTATION_AUDIT_2561.md](ATTESTATION_AUDIT_2561.md) и [VOICE_RECOVERY_GUIDE.md](VOICE_RECOVERY_GUIDE.md).

> Исторический документ 2.4.5. Для текущей 2.4.5.1 используйте [релиз](RELEASE_2_4_5_1.md), [установку](SERVERCHEAP_2_4_5_1.md) и [Live QA](LIVE_QA_2_4_5_1.md). Старые команды обновления не применяются к новому кандидату.

# Установка и откат 2.4.5 RC · ServerCheap

Команды подготовлены для Ubuntu 24.04 / Python 3.12, journal, `/opt/telegram-journal/app`, службы `telegram-journal`. В этой разработке VPS не изменён. Выполнять только после отдельного решения владельца о развёртывании. Финальный SHA берётся из проверенного PR/отчёта; не устанавливать произвольный изменившийся head.

## Обновление кода с работающей 2.4.4

1. Сохранить публичный age recipient существующего резервирования. Приватный age key и ключи Journal не менять.
2. Скачать репозиторий обычным публичным HTTPS без входа в веб-сессию:

```bash
git clone --single-branch --branch release/servercheap-2.4.5 https://github.com/Lev1nskiy/telegram-journal.git /tmp/journal-245-source
cd /tmp/journal-245-source
git rev-parse HEAD
```

Сверить полный SHA с итоговым отчётом/PR. Далее присвоить именно этот SHA переменной `JOURNAL_RELEASE_SHA`; команда `git archive` использует его, а не изменяемое имя ветки.

```bash
JOURNAL_RELEASE_SHA='ПОЛНЫЙ_ПРОВЕРЕННЫЙ_SHA'
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases/2.4.5
git archive "$JOURNAL_RELEASE_SHA" | sudo tar -x -C /opt/telegram-journal-releases/2.4.5
sudo chown -R root:root /opt/telegram-journal-releases/2.4.5
sudo chmod -R go-w /opt/telegram-journal-releases/2.4.5
cd /opt/telegram-journal-releases/2.4.5
sha256sum --quiet -c SHA256SUMS
```

Если каталог релиза уже существует с другими файлами — использовать новый пустой root-owned каталог, не смешивать сборки. Альтернатива clone — приложенный release ZIP: распаковать в новый каталог, проверить SHA ZIP из отчёта, затем SHA256SUMS, владельца/права всего дерева.

3. Установщик требует исходные публичные файлы точного `f44c0e8dcf81a42925dff6a8d8a60084db692fd7`; изменённая установка будет отклонена до остановки. Не подменять baseline только ради обхода отказа.

```bash
sudo systemctl show telegram-journal -p User -p WorkingDirectory -p ActiveState -p MainPID
sudo bash /opt/telegram-journal-releases/2.4.5/ops/install_candidate.sh 'ВАШ_СУЩЕСТВУЮЩИЙ_age1_PUBLIC_RECIPIENT'
```

До остановки выполняются проверка полного baseline, защищённого дерева/runtime, установка pinned runtime `/opt/journal-runtime-2.4.5`, непривилегированные тесты и age backup приложения/ключей/config. После контролируемой остановки — public-code install, совместимое создание таблиц при открытии профиля, systemd ExecStart/Description и проверка устойчивого запуска. Writable `.venv` journal не исполняется root.

4. Сохранить напечатанный точный путь `Code rollback directory`. Проверить:

```bash
sudo systemctl status telegram-journal --no-pager
sudo journalctl -u telegram-journal -n 40 --no-pager
sudo systemctl show telegram-journal -p Description -p ExecStart -p MainPID -p NRestarts
sudo -u journal /opt/journal-runtime-2.4.5/bin/python /opt/telegram-journal/app/ops/check_health.py /opt/telegram-journal/app/.journal-health.json
```

Ожидаемый баннер: `Журнал 2.4.5 RC. Бот запущен.` `/version` показывает 2.4.5 RC, `/memory_mode` — STRICT. Без ключа/настройки Voice отключён, текстовый Journal работает. Существующий Cronitor/UFW/Fail2ban не изменяются.

## Безопасная настройка Groq

Сначала выполнить [Groq pre-flight](GROQ_PREFLIGHT_2_4_5.md). Аккаунт этой разработкой не проверен. Не добавлять платёжный метод и не выбирать Developer; локальные лимиты не заменяют реальный Free tier.

Получить ключ только в [официальной консоли](https://console.groq.com/keys). Не отправлять его в Telegram, этот чат или GitHub. В Data Controls включить ZDR, проверить Limits и Billing правильной организации.

```bash
sudo install -d -o root -g root -m 700 /etc/telegram-journal
sudo test -e /etc/telegram-journal/voice.env || sudo install -o root -g root -m 600 /opt/telegram-journal-releases/2.4.5/ops/voice.env.example /etc/telegram-journal/voice.env
sudoedit /etc/telegram-journal/voice.env
date +%s
```

В редакторе установить `GROQ_API_KEY` приватно, `VOICE_ENABLED=1`, `VOICE_ZDR_VERIFIED=1`, `VOICE_FREE_TIER_VERIFIED_AT` равным показанному целому UNIX-времени. В env нельзя писать shell-подстановку `$(date ...)`: systemd её не выполняет. Остальные консервативные лимиты оставить из примера либо уменьшить под фактическую квоту. Значения выше hard ceiling отключают Voice, а не расширяют расходы. Проверку тарифа/ZDR обновлять раз в семь суток; при истечении Voice останавливается.

```bash
sudo install -d -o root -g root -m 755 /etc/systemd/system/telegram-journal.service.d
sudo tee /etc/systemd/system/telegram-journal.service.d/20-journal-voice.conf >/dev/null <<'UNIT'
[Service]
EnvironmentFile=-/etc/telegram-journal/voice.env
UNIT
sudo chmod 600 /etc/telegram-journal/voice.env
sudo systemctl daemon-reload
sudo systemctl restart telegram-journal
```

После перезапуска `/voice_status`. Включать ничего не нужно: с 2.4.5.1 Memory и распознавание голосовых работают постоянно во всех доступных диалогах. Перед первым тестовым голосовым подождать следующую секунду: старые сообщения той же секунды не импортируются. Для каждой последующей записи отдельная команда не нужна.

Ограничение конкретного чата: убрать доступ бота в Telegram → Автоматизация чатов либо `/archive_delete ID_чата`. При отсутствии ключа, недействительном ключе, истечении проверки либо 429 основное приложение продолжает работать. Изменение ключа/конфигурации требует перезапуска; ключ не выводить командами диагностики.

## Откат к исходной 2.4.4

```bash
sudo bash /opt/telegram-journal-releases/2.4.5/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/ТОЧНЫЙ_КАТАЛОГ_ИЗ_УСТАНОВЩИКА/code
```

Использовать точный напечатанный каталог. После остановки непривилегированный `prepare_rollback_245.py` отменяет незавершённые облачные задания и включает совместимый источник cleanup для нескольких частей сообщения. Существующие задачи/напоминания не удаляются, ключи и базы не заменяются. Возвращаются старый код/runtime/drop-ins; не запускаются два polling-процесса. Проверить баннер 2.4.4, Health, `/tasks`, `/reminders`.

Дополнительные поля/таблицы остаются совместимыми; при возвращении 2.4.5 режим совместимого rollback cleanup выключается. До запуска старого кода нельзя просто переключать Python без подготовленного шага: старый обработчик удаления не знает несколько задач из одного message_id. Полное восстановление данных из age backup — отдельная аварийная процедура, только при подтверждённой потере данных; code-only rollback её не выполняет.

Меню Telegram не является частью SQLite: после отката старый старт согласует registry 2.4.4, новые кнопки могут стать недоступны. Квоты провайдера общие; реальный benchmark не запускать параллельно с Journal на независимых локальных счётчиках. После аварийного восстановления старого полного backup локальные квоты могут быть устаревшими: оставить Voice выключенным на сутки или отдельно согласовать актуальное использование.

Full root/systemd/age decrypt-restore на вашем VPS в этой среде НЕ ВЫПОЛНЯЛСЯ. Синтетическая миграция, old-code read, rollback cleanup и public-code undo проверены автоматикой; это не замена первому контролируемому установочному прогону.
