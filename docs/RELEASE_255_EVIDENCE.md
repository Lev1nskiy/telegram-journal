# Telegram Journal 2.5.5 RC — фактические доказательства

Статус: **READY_TO_DEPLOY (технические gates закрыты)**.
Production не изменялся и остаётся на 2.5.4 RC. Для установки требуется
независимое решение владельца: root-owned
`/etc/telegram-journal/release-255-approval.json` с будущим `expires_at`.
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
Production 2.5.4 оставался запущен, Story Insights был выключен.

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

`review.json` фиксирует `readiness=READY_TO_DEPLOY` и
`owner_approval=PENDING`. Шаблон политики:
`release-255-approval.example.json`; он не является подписью владельца.

## Production

Служба `telegram-journal.service` — `active/running`,
`Description=Telegram Journal 2.5.4 RC`, `MainPID=156043`, `NRestarts=0`.
Baseline: `597e323...`, manifest `09ce215f...`. Story Insights выключен.
Production-файлы, базы, ключи, systemd и release-каталоги не изменялись.
Деплой не выполнялся.

## Что осталось

1. Владелец независимо проверяет `dist/2.5.5/` и создаёт root-owned
   `release-255-approval.json` с будущим `expires_at`.
2. Уполномоченный администратор выполняет установку по
   `dist/2.5.5/INSTALL.md` и сохраняет `RC255_ROLLBACK_DIR`.
3. После установки проверяются health/recovery и фактическое поведение
   `/stories`; при отклонении используется `dist/2.5.5/ROLLBACK.md`.

До выполнения этих шагов production остаётся на 2.5.4 RC.
