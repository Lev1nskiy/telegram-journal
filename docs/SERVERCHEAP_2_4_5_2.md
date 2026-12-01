# ServerCheap: контролируемое обновление до 2.4.5.2 RC

Не выполнять эти команды автоматически. Production GO не выдан; сначала закрыть [readiness](DEPLOYMENT_READINESS_2_4_5_2.md) и отдельное решение владельца. Сборка подготовлена для Ubuntu24.04/Python3.12, journal, /opt/telegram-journal/app, baseline runtime /opt/journal-runtime-2.4.5.1.

## Проверка

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p User -p WorkingDirectory -p ExecStart -p Description
sudo systemctl cat telegram-journal
sudo journalctl -u telegram-journal -n 30 --no-pager
df -h /opt /var/backups
python3 --version
command -v age
```

Ожидается один polling, журнал2.4.5.1 RC, authentic files ebf1f93. Нужен сохранённый private age identity вне VPS; публичный recipient хранится /etc/journal-backup.recipient. Не выводить секреты в чат.

## Точный commit и защищённый staging

Подставить полный SHA из PR/итогового отчёта. Ни ветка без SHA, ни текст VERSION не доказывают происхождение.

```bash
RELEASE_SHA=PASTE_FULL_PUBLISHED_SHA
git clone --branch release/servercheap-2.4.5.2 --single-branch https://github.com/Lev1nskiy/telegram-journal.git ~/telegram-journal-2452
cd ~/telegram-journal-2452
git checkout --detach "$RELEASE_SHA"
sha256sum -c SHA256SUMS
git archive --format=tar "$RELEASE_SHA" -o /tmp/telegram-journal-2452-code.tar
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases/2.4.5.2
sudo tar --no-same-owner -xf /tmp/telegram-journal-2452-code.tar -C /opt/telegram-journal-releases/2.4.5.2
sudo chown -R root:root /opt/telegram-journal-releases/2.4.5.2
sudo chmod -R u=rwX,go=rX /opt/telegram-journal-releases/2.4.5.2
```

Stage должен быть новым/пустым; не смешивать разные сборки. /opt/telegram-journal/.venv и writable journal runtime не запускаются root. Установщик проверяет root ownership и writable bits всех родителей/stage/runtime до Python.

## Установка после отдельного решения

```bash
sudo bash /opt/telegram-journal-releases/2.4.5.2/ops/install_candidate.sh "$(sudo cat /etc/journal-backup.recipient)"
```

Фазы: доверенные пути/flock → manifest + все файлы authentic baseline2451 → ресурсы → root-owned runtime2452/dependencies → tests как journal без секретов → age backup → stop/PID0 → files/undo → migration как journal → systemd runtime/Description → banner/PID stability/health/manifest. Конфигурация, ключи, Groq, Cronitor/UFW/Fail2ban не заменяются. Сохранить Code rollback directory из вывода.

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p NRestarts -p ExecStart -p Description
sudo journalctl -u telegram-journal --since '10 minutes ago' --no-pager
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.4.5.2/ops/check_health.py /opt/telegram-journal/app/.journal-health.json
```

Ожидается runtime /opt/journal-runtime-2.4.5.2 и Description/version2.4.5.2 RC. Не запускать bot.py вручную вторым процессом. Затем [Live QA](LIVE_QA_2_4_5_2.md). Без рабочего бесплатного/ZDR ключа Voice lane недоступен, основной Journal продолжает работать. Новых per-module разрешений нет.
