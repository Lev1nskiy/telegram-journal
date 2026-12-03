# Ручной деплой без GitHub Actions

Сейчас NO_GO: команды ниже описывают процедуру после допуска, на VPS в этой работе они не запускались. Не выдавать подготовленный сценарий за проверенный реальный install/rollback. Продуктовые пороги качества verifier не позволяет отменить одной строкой approval.

## Однократная подготовка доверия

На компьютере разработки владелец независимо просматривает ops/verify_local_release.py и ops/manual_deploy.sh. На существующий VPS передаются проверенные копии этих двух файлов, готовый REVIEW_PACKAGE и его exact SHA. Закрытые ключи, Telegram tokens и пользовательские базы в пакет не входят.

На VPS под администратором, из каталога с проверенными двумя файлами:

```bash
sudo install -d -o root -g root -m 755 /usr/local/lib/telegram-journal
sudo install -o root -g root -m 644 verify_local_release.py /usr/local/lib/telegram-journal/verify_local_release.py
sudo install -o root -g root -m 755 manual_deploy.sh /usr/local/lib/telegram-journal/manual_deploy.sh
sudo install -d -o root -g root -m 700 /etc/telegram-journal
```

Verifier использует только стандартную библиотеку Python; дополнительных ключей подписи, GitHub токена, сервисов или runner не требуется. Нельзя автоматически брать policy из review.json пакета: владелец сначала сверяет источник, SHA, hashes и реальные отчёты. review.json — подсказка для проверки, а не разрешение.

Владелец создаёт `/etc/telegram-journal/local-release-policy.json` через `sudoedit`, задаёт root:root/0600. Все родители root-owned без group/world write. Пример структуры, значения SHA/digest заменить проверенными вручную:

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

Шесть продуктовых gates встроены в verifier и не удаляются пустым required_gates: regression, baseline_regression, manifest, memory_compatibility, nlp_quality, deep_search_quality. Внешнее одобрение связывает canonical JSON payload, архив и каждый отчёт; изменение любого результата требует нового независимого одобрения. Срок evidence до семи дней по умолчанию, максимум 14 дней по формату.

## Подготовка пакета и установка после GO

На VPS, под администратором, установить переменные по независимо проверенным значениям:

```bash
release_sha=REVIEWED_40_HEX_SHA
archive_sha=REVIEWED_ARCHIVE_SHA256
incoming=/root/journal-release-upload
stage=/opt/telegram-journal-releases/2.5.1.1
bundle=/var/lib/telegram-journal-release-evidence/$release_sha
```

incoming содержит source.zip, evidence.json и reports из пакета. До распаковки проверить hash source.zip против независимо проверенного archive_sha:

```bash
printf '%s  %s\n' "$archive_sha" "$incoming/source.zip" | sha256sum -c -
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases
sudo install -d -o root -g root -m 755 "$stage"
sudo install -d -o root -g root -m 700 /var/lib/telegram-journal-release-evidence "$bundle"
```

Stage должен быть новым и пустым; существующий релиз не перезаписывать. После hash-проверки оригинального git archive:

```bash
sudo /usr/bin/python3 -m zipfile -e "$incoming/source.zip" "$stage"
sudo cp -a "$incoming/source.zip" "$incoming/evidence.json" "$incoming/reports" "$bundle/"
sudo chown -R root:root "$stage" "$bundle"
sudo chmod -R go-w "$stage" "$bundle"
sudo /usr/bin/python3 -I /usr/local/lib/telegram-journal/verify_local_release.py --stage "$stage" --archive "$bundle/source.zip" --evidence "$bundle/evidence.json" --reports "$bundle/reports" --commit "$release_sha"
```

Любой NO_GO/NOT_VERIFIED обязательного gate, повреждение пакета или неправильный SHA блокирует установку. Не редактировать evidence для обхода отказа.

Только после PASS внешнего verifier и согласованного окна установки:

```bash
sudo /bin/bash /usr/local/lib/telegram-journal/manual_deploy.sh "$stage" "$bundle" "$release_sha" AGE_PUBLIC_RECIPIENT
sudo systemctl is-active telegram-journal.service
sudo /usr/bin/python3 "$stage/ops/deployment_status.py" --json
```

Установщик проверяет точный baseline 2.5.1, защищённые пути и ресурсы, готовит immutable runtime, выполняет smoke, создаёт зашифрованную резервную копию, миграцию, запуск и recovery gate. При сбое сохраняет диагностику и применяет прежние guards rollback, не удаляет оригинальные ключи/данные. Runtime `/opt/journal-runtime-2.5.1.1`. Автоматическое объявление отключено.

Для разрешённого возврата к точному baseline используется выданный установщиком Code rollback directory:

```bash
sudo /bin/bash "$stage/ops/install_candidate.sh" --rollback /var/backups/telegram-journal-code/EXACT_BACKUP/code
```

Это операция восстановления, а не тест на production. Сначала проверить путь, backup и диагностику; неизвестные состояния доставки не превращаются в повторную отправку. Описание backup/recovery и шифрования сохраняется в прежних инструкциях.
