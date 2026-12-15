# Telegram Journal 2.5.5 RC — фактические доказательства

Статус: **DEPLOYMENT_VERIFIED (production)**.
2026-12-15 production обновлён с 2.5.4 RC до 2.5.5 RC. Установка
подтверждена подписанным событием `DEPLOYMENT_VERIFIED`
`67261b6b-a338-456e-8abb-603fa2be7d70`; Health/Recovery —
`HEALTHY/READY`, `reasons=[]`. Остаются ограничения: фактическая доставка
Story-уведомления и live-команды Telegram не проверялись.
Правила допуска: [RELEASE_255.md](RELEASE_255.md).

## Идентификаторы

| Параметр | Значение |
|---|---|
| Release commit | `3266e29099a6873053cc36ed3e444fcc79c2ecc9` |
| Baseline 2.5.4 | `597e32397071356cf407a097a7d24a36da617b64` |
| Manifest SHA-256 | `e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3` |
| `source.zip` SHA-256 | `605be748e7127c7d413ecea58792ee9173648e41ac196f9e9357558d40a7e749` |
| ZIP comment | `3266e29099a6873053cc36ed3e444fcc79c2ecc9` |
| `evidence.json` SHA-256 | `1644cefc19ad763127bebcddd958775a7d54e41c371c7363922aab760e005f49` |

`source.zip` — детерминированный `git archive` точного коммита. Локальная
сборка на Windows и архив на VPS совпали побайтно. `SHA256SUMS` внутри
архива совпал с манифестом коммита и проверен на VPS: PASS.

## Linux CI

Run: [49607451424](https://github.com/Lev1nskiy/telegram-journal/actions/runs/49607451424),
ветка `release/servercheap-2.5.5`, head `3266e29...`, conclusion `success`.

| Job | Результат |
|---|---|
| `verify (regression)` | 709/709, 0 fail, 0 errors, 0 skip |
| `verify (memory)` | 6/6 gates PASS: compatibility, acceptance, narration, v5, NLP, cross-message |
| `verify (lifecycle)` | 30/30 проверок PASS: install, backup, restore, migration, rollback, reinstall |

Manifest: `git_blobs=PASS`, `git_archive=PASS`, `result=PASS`, 746 записей.
GitHub runner собрал собственный ZIP из того же коммита с другим байтовым
потоком (`archive_sha256=10d64689...`); манифест внутри совпадает. Канонический
архив для Live QA и установки — `605be748...`.

## Story Live QA

Источник: `/var/lib/tj-check-Duo255D4/result.json`, SHA-256
`0fdb6e27a09227c163678ab6d5d3be398b3f974e41ace83ab9f1741b3db3a74a`.
Harness `dual.py`: SHA-256
`7e99eab3d1e656c34b507b2ae714cccf7335ba8093c61b9241532aba247d50ca`.
Использован ровно `source.zip` `605be748...`, коммит `3266e29`.
На момент Live QA production 2.5.4 оставался запущен, Story Insights был выключен.

| Профиль | Доступно | Опрошено | Unqueried | Снимки | Строк в последнем скане |
|---|---:|---:|---:|---:|---:|
| 1 | 56 | 56 | 0 | 56 | 5 012 |
| 2 | 22 | 22 | 0 | 22 | 3 213 |
| **Итого** | **78** | **78** | **0** | **78** | **8 225** |

Дополнительно: `finished=true`, `completed_phase=2`, `accounts=2`,
`mtproto=340`, `bot_calls=0`, `cross_profile_rejected=true`,
`local_revoke=2`, `logout=2`, `wall_sec=179.35`, `cpu_sec=7.06`,
`rss_peak_kib=72 184`.

Ограничение: `delivered=0` — за время прогона не появилось новых
просмотров, поэтому путь отправки уведомлений не проверялся. Это
зафиксировано в `evidence.json` и `reports/story-live-summary.json`.

## Перенесённые некритические проверки

Для `emoji_clients`, `voice_quality`, `digest_quality` допускается
`NOT_VERIFIED` при точном списке:

```json
["digest_quality", "emoji_clients", "voice_quality"]
```

Список совпадает в `evidence.json` и `review.json`. Остальные обязательные
gates — `PASS`.

## Комплект

Локальный проверенный комплект: `dist/2.5.5/`.
Архив для передачи: `dist/2.5.5-kit.zip`, SHA-256
`9ab8b900221087e6bee1ae22556d60269b6b8cb255f6a106abf16a26449e0a73`.
Внутри: `source.zip`, `evidence.json`, `review.json`, `reports/`,
`INSTALL.md`, `ROLLBACK.md`, `SHA256SUMS`, `verify_kit.py`.
Проверка: `python verify_kit.py` → `KIT_VERIFIED: PASS`.

`review.json` фиксирует состояние комплекта до установки:
`readiness=READY_TO_DEPLOY`, `owner_approval=PENDING`. Шаблон политики:
`release-255-approval.example.json`. Фактическая установка подтверждена
отдельным подписанным событием ниже; `review.json` не заменяет её.

## Production deployment

| Параметр | Значение |
|---|---|
| Deployment ID | `67261b6b-a338-456e-8abb-603fa2be7d70` |
| Время установки | 2026-12-15T20:57:58Z |
| Предыдущая версия | 2.5.4 RC |
| `installed.json` | `release_version=2.5.5 RC`, commit `3266e29...`, manifest `e18a8a67...` |
| Служба | `active/running`, `MainPID=168809`, `NRestarts=0`, `User=journal` |
| Install log | `/var/log/telegram-journal-2.5.5-install-20261215T205605Z.log` (root 0600) |
| Postcheck report | `/var/log/telegram-journal-2.5.5-postcheck-20261215T210511Z.txt` (root 0600) |
| Rollback dir | `/var/backups/telegram-journal-code/rc255-5r0X3VIK` |
| Backup | `/var/backups/telegram-journal/application-20261215T205640.968234Z.tar.gz.age` |
| Backup SHA-256 | `19134b3aed9b5c0785a911ac1a7bdd5f7e60857a23ba77cbc2b9a0aa8f1b929f` |
| Автоматический откат | не потребовался |
| Объявление | не отправлялось (`announcement_enabled=false`) |

После установки: `HEALTHY/READY`, `reasons=[]`, `healthy=true`,
`safe_operational=true`, `external_api_status=AVAILABLE`,
Story Insights `enabled=true`, `running=true`, `errors=0`.
Установщик зафиксировал Recovery Gate: `PASS`, `fully_recovered=true`,
`stable_seconds=15.736`.

Пост-проверка: `SYSTEMD_OK`, `RECEIPT_OK`, `DEPLOYMENT_EVENT_OK`,
`HEALTH_OK`, `DROPIN_OK`, `SMOKE_OK` 36/36, `ICONS_OK` 6/6,
`STORY_ADAPTIVE_OK` 8/8. В журнале текущего запуска нет фактических
error-записей: `journalctl -o json -p err` не вернул ни одной строки;
17-байтовый файл `telegram-journal-2.5.5-errors.log` содержит только
служебную строку `-- No entries --`, которая не является ошибкой.

Ключевые поля установленного receipt:

~~~json
{"environment":"production","manifest_sha256":"e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3","release_commit":"3266e29099a6873053cc36ed3e444fcc79c2ecc9","release_version":"2.5.5 RC"}
~~~

## Ограничения после установки

1. `STORY_DELIVERY=NOT_VERIFIED`: Live QA прошёл на 78 историях, но
   `delivered=0`; для проверки пути уведомлений нужен новый контролируемый
   просмотр истории разрешённым тестовым аккаунтом.
2. Live-команды `/version`, `/runtime_status`, `/tasks`, `/stories` не
   выполнялись в Telegram. Функциональные направления проверены
   синтетическим smoke-набором 36/36, иконки — 6/6, Story adaptive — 8/8.
3. `emoji_clients`, `voice_quality`, `digest_quality` остаются
   `NOT_VERIFIED` согласно `deferred_noncritical`.
4. Откат доступен штатно через сохранённый
   `RC255_ROLLBACK_DIR=/var/backups/telegram-journal-code/rc255-5r0X3VIK`;
   перед плановым откатом нужно отозвать сеансы Story Insights.
