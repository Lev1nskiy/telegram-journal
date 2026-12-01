# Обновление ServerCheap до 2.4.5.1 RC

Эти действия предназначены для journaladmin на Ubuntu 24.04/Python 3.12 после отдельного решения о развёртывании. В рамках подготовки релиза рабочий VPS не изменялся. [Допуск и ограничения](DEPLOYMENT_READINESS_2_4_5_1.md).

## 1. Проверить исходное состояние

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p User -p WorkingDirectory -p ExecStart -p Description
sudo systemctl cat telegram-journal
sudo journalctl -u telegram-journal -n 30 --no-pager
df -h /opt /var/backups
python3 --version
command -v age
```

Ожидаются user journal, app `/opt/telegram-journal/app`, runtime `/opt/journal-runtime-2.4.5`, версия 2.4.5 RC, один PID и достаточно места для зашифрованного backup и нового runtime. Исходные key files должны быть в HOME приложения, доступными journal и защищёнными от остальных пользователей. Не печатайте токены и voice.env в чат. `/etc/journal-backup.recipient` содержит публичный age recipient; приватный identity должен быть доступен для аварийного восстановления отдельно от VPS.

## 2. Подготовить точный опубликованный commit

Скопируйте полный SHA из PR/итогового отчёта вместо `PASTE_FULL_PUBLISHED_SHA`. Не используйте движущуюся ветку как единственную фиксацию релиза.

```bash
RELEASE_SHA=PASTE_FULL_PUBLISHED_SHA
git clone --branch release/servercheap-2.4.5.1 --single-branch   https://github.com/Lev1nskiy/telegram-journal.git ~/telegram-journal-2451
cd ~/telegram-journal-2451
git checkout --detach "$RELEASE_SHA"
sha256sum -c SHA256SUMS
git archive --format=tar "$RELEASE_SHA" -o /tmp/telegram-journal-2451-code.tar
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases/2.4.5.1
sudo tar --no-same-owner -xf /tmp/telegram-journal-2451-code.tar   -C /opt/telegram-journal-releases/2.4.5.1
sudo chown -R root:root /opt/telegram-journal-releases/2.4.5.1
sudo chmod -R u=rwX,go=rX /opt/telegram-journal-releases/2.4.5.1
```

Используйте новый пустой staging directory. Если этот путь уже существует с другой сборкой, сначала изучите его содержимое; не объединяйте старые и новые файлы. Ничего не копируйте вручную поверх working app. Runtime пользователя journal и `/opt/telegram-journal/.venv` нельзя запускать от root.

## 3. Запустить защищённый установщик

```bash
sudo bash /opt/telegram-journal-releases/2.4.5.1/ops/install_candidate.sh   "$(sudo cat /etc/journal-backup.recipient)"
```

Фазы: доверенные пути/flock → canonical manifest и весь baseline 2.4.5 → дисковые ресурсы → новый root-owned runtime и lock dependencies → тесты без root → encrypted backup → остановка → повторная проверка места → атомарная установка файлов с undo → migration как journal → systemd → version banner/PID stability → health/manifest. Скрипт не меняет GROQ_API_KEY, voice.env, Cronitor, UFW или Fail2ban. Сбой до остановки сохраняет старый процесс; после остановки выполняется контролируемая попытка восстановления. Не запускайте ещё один installer параллельно.

## 4. Проверить результат

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p NRestarts -p Description -p ExecStart
sudo journalctl -u telegram-journal --since '10 minutes ago' --no-pager
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.4.5.1/ops/check_health.py   /opt/telegram-journal/app/.journal-health.json
```

Ожидаемые version/Description: `2.4.5.1 RC`, ExecStart `/opt/journal-runtime-2.4.5.1/bin/python /opt/telegram-journal/app/bot_22_experimental.py`. Запишите rollback directory. В Telegram проверьте `/version`, `/voice_status`, `/tasks`, `/reminders`, `/runtime_status`; затем [Live QA](LIVE_QA_2_4_5_1.md). Команды включения модулей не нужны.

Существующая защищённая настройка Groq сохраняется. Без ключа/действительной Free/ZDR-проверки голосовые не отправляются, остальные функции работают. Наличие ключа само по себе не доказывает успешный ASR: требуется реальная синтетическая запись. Не публикуйте ключ в Telegram или GitHub. [Откат](ROLLBACK_2_4_5_1.md).
