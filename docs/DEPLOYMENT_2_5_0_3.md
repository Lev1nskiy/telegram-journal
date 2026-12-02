# Ручная установка 2.5.0.3

Не запускать до PASS P0 и проверки итогового SHA в QA-отчёте. Агент production не меняет. Ни merge, ни force push не требуются.

На VPS нужен локальный checkout private репозитория, проверенный 40-символьный SHA из итогового отчёта и age recipient владельца. Не вставлять токены в команды/логи. В чистом checkout:

```bash
git fetch origin release/servercheap-2.5.0.3
release_commit=$(git rev-parse origin/release/servercheap-2.5.0.3)
# Сверить release_commit с итоговым отчётом и успешными Actions вручную.
stage=/opt/telegram-journal-releases/2.5.0.3
sudo install -d -o root -g root -m 0755 /opt/telegram-journal-releases "$stage"
git archive "$release_commit" | sudo tar --extract --directory "$stage" --no-same-owner
# git archive может дать 775; приводим только явно названное публичное дерево.
sudo chown -R root:root "$stage"
sudo find "$stage" -type d -exec chmod 0755 {} +
sudo find "$stage" -type f -exec chmod go-w {} +
sudo /usr/bin/python3 -I "$stage/ops/release_files.py" validate --source "$stage"
read -r -p 'Age recipient владельца: ' age_recipient
sudo /bin/bash "$stage/ops/install_candidate.sh" "$age_recipient" "$release_commit"
```

До копирования проверить, что stage отсутствует либо пуст и подготовлен только для этого SHA. Stage должен быть новым/отдельным для этого SHA; не накладывать архив на неизвестное содержимое. Каждый родитель до `/` root-owned и без group/world write. trusted_tree не отключать. Оригинальные production ключи не менять, не показывать агенту, не копировать в GitHub. Поддерживаются authentic 2.4.8/2.5.0/2.5.0.1/2.5.0.2, включая inactive после неуспешного gate; смешанное состояние допускается только после проверки подлинного code baseline.

Runtime: /opt/journal-runtime-2.5.0.3. Установщик делает encrypted backup, проверяет исходные ключи, сохраняет cursor/TTL/очереди, мигрирует добавочную схему и применяет gate180 с/стабильность15 с. По умолчанию объявление выключено. JOURNAL_RECOVERY_CONFIRMED не задавать до фактической проверки владельцем.

Postchecks:

```bash
sudo systemctl show telegram-journal.service -p ActiveState -p SubState -p MainPID -p Result -p NRestarts
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.5.0.3/ops/check_health.py /opt/telegram-journal/app/.journal-health.json
sudo journalctl -u telegram-journal.service -n 60 --no-pager
```

В Telegram выполнить /version, /runtime_status, /help и проверить ответы <=3 с, затем Journal/Search/Voice и уведомления на разрешённых тестовых данных. Для DEGRADED не повторять admin-команду и не сбрасывать ledger. Изучить recovery.json и безопасный jr_ingress_trace; установить исход неизвестного эффекта по стороне Telegram/кампании. При FAIL служба оставлена остановленной явно; сохранить отчёт, backup и code rollback directory. Не пытаться автоматически вернуть известный неисправный runtime.
