# Ручная установка 2.5.1

Сначала изучить DEPLOYMENT_READINESS_2_5_1.md. Агент не выполнял production-развёртывание. Поддерживается только точный2.5.0.3 b0d5127d3c65f4829d13eb1e2936aa97c111e33b; смешанный код отклоняется до остановки службы.

Из проверенного git-коммита собрать git archive, отдельно записать полный40-символьный RELEASE_COMMIT и SHA-256 архива. На VPS передать архив и метаданные безопасным способом. Секретный GitHub token не писать в команды/репозиторий. SHA файла сравнить с комплектом release-evidence до распаковки. Далее от имени оператора:

```bash
sudo install -d -o root -g root -m 0755 /opt/telegram-journal-releases /opt/telegram-journal-releases/2.5.1
sudo tar --extract --gzip --file /tmp/telegram-journal-2.5.1.tar.gz --directory /opt/telegram-journal-releases/2.5.1 --no-same-owner --no-same-permissions
sudo chown -R root:root /opt/telegram-journal-releases/2.5.1
sudo chmod -R u+rwX,go+rX,go-w /opt/telegram-journal-releases/2.5.1
cd /opt/telegram-journal-releases/2.5.1
sudo /usr/bin/sha256sum --quiet -c SHA256SUMS
read -r RELEASE_SHA < /tmp/RELEASE_COMMIT
[[ $RELEASE_SHA =~ ^[0-9a-f]{40}$ ]] || exit 1
read -r -p 'Публичный age1... получатель резервной копии: ' AGE_RECIPIENT
sudo bash /opt/telegram-journal-releases/2.5.1/ops/install_candidate.sh "$AGE_RECIPIENT" "$RELEASE_SHA"
```

Установщик проверяет root/non-writable release и всех родителей до запускаPython; защищённый runtime /opt/journal-runtime-2.5.1; полный набор тестов до service stop; original keys; age backup; code replacement; добавочная migration; HealthV4 gate; signed receipt без объявления. LLM installer не вызывается. Установщик не включает HYBRID/CONTEXT_ACTIVE и не загружает generative weights.

Postcheck: systemctl show telegram-journal.service -p ActiveState -p MainPID -p NRestarts; sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.5.1/ops/check_health.py /opt/telegram-journal/app/.journal-health.json; journalctl -u telegram-journal.service -n60 --no-pager. В Telegram: /version,/runtime_status,/help,/briefing preview, поиск/контекст/источник, обычные уведомления/Voice. Не отправлять владельцам объявление до отдельной проверки.

Опциональный LLM: отдельный ops/install_intelligence_251.py проверяет SHADOW_VALIDATED и installation gates в root registry. Нынешний selected=null обязан отказать до изменений. Не редактировать статус вручную для обхода. Сервис сначала проверяется отдельно; основной unit не перезапускается установщиком LLM. Полная активация в этой версии не поддерживается.
