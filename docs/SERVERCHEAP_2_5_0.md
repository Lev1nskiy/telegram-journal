# Ручная установка 2.5.0 RC

**Production deployment не выполнялся. Требуется завершённый успешный CI точного финального head PR #15.** Команды ниже — процедура только по отдельному поручению владельца, после сверки полного финального SHA и всех его статусов в [Draft PR #15](https://github.com/Lev1nskiy/telegram-journal/pull/15). Если VPS пока на 2.4.7, сначала установите исправленную [2.4.8](SERVERCHEAP_2_4_8.md) по её отдельной процедуре. Прямой 2.4.7→2.5.0 запрещён baseline gate. Поддерживается только точный baseline 2.4.8 `495ae861b228b8e67467dfb6037b2fac3e10bc11`. Изменённый вручную код требует отдельной проверки, обход checksum запрещён.

Сначала войдите по SSH, заменив имя и адрес своими. Не публикуйте пароль, токен, приватный SSH-ключ или приватный age identity.

```bash
ssh USER@SERVER
```

Проверьте текущую службу без pager.

```bash
sudo systemctl status telegram-journal.service --no-pager
```

```bash
sudo systemctl cat telegram-journal.service --no-pager
```

Подготовьте **проверенную опубликованную** ветку в пользовательском каталоге. `FINAL_COMMIT_SHA` заменяется полным SHA из итогового отчёта [PR #15](https://github.com/Lev1nskiy/telegram-journal/pull/15), чьи QA и systemd завершились успешно. Не используйте промежуточный head только потому, что другая версия прошла CI.

```bash
git clone --branch release/servercheap-2.5.0 https://github.com/Lev1nskiy/telegram-journal.git telegram-journal-250
```

```bash
cd telegram-journal-250
```

```bash
git checkout --detach FINAL_COMMIT_SHA
```

```bash
git rev-parse HEAD
```

```bash
sha256sum --quiet -c SHA256SUMS
```

Скопируйте точное дерево в новый root-owned stage. Если `/opt/telegram-journal-releases/2.5.0` уже существует, остановитесь и проверьте его отдельно; не накладывайте файлы поверх неизвестной копии. Проверьте все родительские каталоги: root-owned должен быть не только каталог версии, но и `/opt/telegram-journal-releases`, `/opt`. У них не должно быть права записи для группы и остальных. Не меняйте владельца существующих общих каталогов вслепую: сначала выясните их назначение. Подготовка `/opt` в CI разрешена только на одноразовой тестовой VM.

```bash
namei -l /opt/telegram-journal-releases
```

Создание нового каталога релизов:

```bash
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases
```

```bash
sudo install -d -m 755 /opt/telegram-journal-releases/2.5.0
```

```bash
git archive FINAL_COMMIT_SHA | sudo tar --no-same-owner -xf - -C /opt/telegram-journal-releases/2.5.0
```

```bash
sudo chown -R root:root /opt/telegram-journal-releases/2.5.0
```

```bash
sudo find /opt/telegram-journal-releases/2.5.0 -type d -exec chmod 755 {} +
```

```bash
sudo find /opt/telegram-journal-releases/2.5.0 -type f -exec chmod 644 {} +
```

Требуются установленные age, Python 3.12/venv, свободное место и существующая учётная запись journal. Перед запуском убедитесь, что приватный age identity, соответствующий публичному `age1...`, сохранён отдельно и доступен вам для восстановления. Установщику передаётся только публичный recipient. Настройки systemd с `JOURNAL_BROADCAST_ADMINS`, token и Voice сохраняются.

```bash
sudo bash /opt/telegram-journal-releases/2.5.0/ops/install_candidate.sh age1PUBLIC_RECIPIENT FINAL_COMMIT_SHA
```

Установщик проверяет baseline и ресурсы, создаёт отдельный защищённый runtime 2.5.0, устанавливает pinned ONNX/tokenizer в /opt/journal-search-models и проверяет модель от journal до остановки старой службы, выполняет тесты, создаёт зашифрованный согласованный backup, останавливает службу, копирует проверенный код, мигрирует профили и запускает службу. После проверки PID, баннера версии, health и manifest root-помощник создаёт подписанное DEPLOYMENT_VERIFIED. **Это может запустить одно объявление подходящим пользователям**, если объявления не отключены в панели. Старую версию нельзя считать новой установкой только по изменению VERSION.

Проверьте результат.

```bash
sudo systemctl status telegram-journal.service --no-pager
```

```bash
sudo journalctl -u telegram-journal.service -n 100 --no-pager
```

```bash
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.5.0/ops/check_health.py /opt/telegram-journal/app/.journal-health.json
```

```bash
sudo ls -l /var/lib/telegram-journal-deployments
```

В боте проверьте `/version`, `/search`, `/search_status`, задачи, `/broadcast` и аудиторию. Семантический индекс после установки строится фоном; PARTIAL/BUILDING означает неполную выдачу. Не объявляйте отсутствие результатов при незавершённом индексе доказательством потери архива. Нулевые получатели имеют отдельный статус и причины; это не успешная массовая доставка. API_ACCEPTED не подтверждает прочтение.

## Ошибка и откат

Ошибки до финального receipt запускают предусмотренный установщиком отказ/возврат проверенного кода; повреждённый rollback descriptor оставляет службу остановленной. Если не удался только финальный receipt, здоровый кандидат остаётся установленным, команда возвращает ошибку, объявление не считается созданным. Проверьте журналы и права root-owned путей. Не отключайте проверку подписи/manifest и не создавайте JSON вручную.

Путь `release-…/code` берётся из **фактического вывода установщика**. Команда отката меняет код и unit drop-ins, отменяет производные поисковые работы и карточки, сохраняет текущие базы и исходные ключи. Новые пользовательские данные не заменяются старым backup. Ledger автоматического объявления остаётся, поэтому повторное обновление той же версии не рассылает объявление ещё раз.

```bash
sudo bash /opt/telegram-journal-releases/2.5.0/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/release-ACTUAL/code
```

Восстановление зашифрованных данных — отдельная операция с предварительным расшифрованием в изолированный каталог и проверкой ключей/SQLite. Не распаковывайте архив поверх работающей базы. Подготовленный одноразовый systemd workflow проверяет настоящий encrypt/decrypt/restore и сохранение Deployment-ключа; его результат должен быть получен до установки.

## Проверка модели и текущего дерева

После установки проверьте доступность модели без сетевого запроса и без чтения архива:

```bash
sudo runuser -u journal -- /opt/journal-runtime-2.5.0/bin/python -I /opt/telegram-journal-releases/2.5.0/ops/check_search_model.py
```

```bash
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.5.0/ops/release_files.py validate --source /opt/telegram-journal/app
```

```bash
namei -l /opt/journal-search-models/e5-small-int8/model.onnx
```

Веса и tokenizer публичные; файлы 0644, каталоги 0755, владелец root. Нет записи для journal/group/world. Не применяйте chmod777 и не переносите stage в домашний каталог. Для плохого uid/mode установленный guard сообщает точный недоверенный компонент; сначала исправляется назначение и доверенность конкретного пути, guard не отключается.

Проверьте реальный age backup и его sidecar SHA из вывода установщика; путь не угадывайте. Приватный age identity не передаётся в чат. Возврат на 2.4.8 сохраняет текущие базы, keys, transcripts и оба release announcement ledger. Для возвращения к 2.5.0 используется тот же проверенный stage/SHA; производный индекс строится заново, повторного объявления той же версии быть не должно.

Дополнительный idle target350MiB не достигнут; перед ручным запуском требуется фактически достаточная память VPS. Порог смыслового поиска не гарантирует точность. Клиентские/production/реальные ASR проверки остаются NOT_TESTED, хотя изолированный real-systemd цикл пройден для указанных в QA SHA.
