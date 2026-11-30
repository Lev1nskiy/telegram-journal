# ServerCheap: установка 2.4.4 RC

Цель: Ubuntu 24.04, Python 3.12, пользователь journal, `/opt/telegram-journal/app`, systemd telegram-journal.service, прежний root-owned runtime 2.4.3. Настройки Cronitor/UFW/Fail2ban и age сохраняются. Эти команды выполняются оператором после отдельного разрешения на production-обновление; разработка VPS не изменяла.

## Подготовка

Сначала получи точный опубликованный SHA из Pull Request/итогового отчёта и замени `REVIEWED_SHA` ниже на 40-символьный SHA. В `AGE_PUBLIC_RECIPIENT` вставь существующий публичный age1... recipient, а не приватный ключ. Оба значения должны быть проверены до запуска. Токен и ключи заново не вводятся.

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p User -p WorkingDirectory -p ExecStart -p NRestarts
sudo journalctl -u telegram-journal -n 40 --no-pager
df -h /opt /var/backups
free -h
sudo install -d -m 755 /opt/telegram-journal-releases
sudo git clone --branch release/servercheap-2.4.4 --single-branch https://github.com/Lev1nskiy/telegram-journal.git /opt/telegram-journal-releases/2.4.4
sudo git -C /opt/telegram-journal-releases/2.4.4 checkout --detach REVIEWED_SHA
sudo chown -R root:root /opt/telegram-journal-releases/2.4.4
sudo find /opt/telegram-journal-releases/2.4.4 -type d -exec chmod 755 {} +
sudo find /opt/telegram-journal-releases/2.4.4 -type f -exec chmod 644 {} +
cd /opt/telegram-journal-releases/2.4.4
sudo sha256sum --quiet -c SHA256SUMS
sudo bash ops/install_candidate.sh AGE_PUBLIC_RECIPIENT
```

Если каталог уже существует, не удаляй его вслепую: используй другой заранее проверенный staging-путь или проверь его HEAD/изменения. `git clone` без sudo в journal-writable каталоге не является доверенным root-stage. SHA256SUMS обеспечивает целостность относительно проверенного Git SHA, но не заменяет доверие к источнику.

## Что делает установщик

Fail-closed проверяет root ownership и все родители/symlink destinations, systemd User/WorkingDirectory и полный baseline 2.4.3. Создаёт `/opt/journal-runtime-2.4.4`, ставит pinned runtime dependencies; не использует writable `.venv` как root. Запускает полный unittest от journal без живого токена. Снимок конфигурации/данных/ключей шифруется age. Служба останавливается контролируемо, сохраняются undo-код/drop-ins, устанавливаются проверенные public files и новый ExecStart/Description. Проверяются banner, неизменный PID и активность; при ошибке фаза называется явно, кандидат останавливается перед recovery.

## После установки

```bash
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p NRestarts -p User -p WorkingDirectory -p ExecStart -p Description
sudo journalctl -u telegram-journal -n 80 --no-pager
sudo /usr/bin/python3 -I /opt/telegram-journal/app/ops/check_health.py /opt/telegram-journal/app/.journal-health.json
```

В Telegram: `/version` должен показать 2.4.4 RC; `/help`, кнопка меню, `/tasks`, `/reminders`, `/runtime_status`. Далее [Live QA](LIVE_QA_2_4_4.md). Вторая копия polling с тем же токеном не запускается. Сохрани путь undo, публичный commit SHA и информацию об age backup. Показатели PID/RAM/NRestarts старой версии не используются как доказательство текущего здоровья.

[Откат](ROLLBACK_2_4_4.md). Full systemd/age/decrypt-restore требует проверки непосредственно на VPS и доверенной машине; локальные синтетические тесты этого не заменяют.
