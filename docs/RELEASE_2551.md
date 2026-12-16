# Telegram Journal 2.5.5.1 RC · финальный релиз

Хотфикс к установленной 2.5.5 RC (`3266e29099a6873053cc36ed3e444fcc79c2ecc9`,
манифест `e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3`).
Рабочая ветка OpenCode — `opencode/2.5.5.1`. Production не изменён до
отдельного допуска владельца. `main` и ветка Codex `release/servercheap-2.5.5`
не изменялись.

## 1. Продуктовый объём 2.5.5.1 RC

Окончательным решением владельца поддержка авторизации Story Insights для
аккаунтов с включённой двухфакторной аутентификацией исключена из обязательных
требований текущего релиза. Story Insights обслуживает только аккаунты Telegram
без 2FA через официальный **MTProto QR Login**. Исследования альтернативных
механизмов и аудит безопасности сохранены в
[AUTH_ALTERNATIVES_2551.md](AUTH_ALTERNATIVES_2551.md) и
[SECURITY_AUDIT_2551.md](SECURITY_AUDIT_2551.md) для будущих версий.

Небезопасная сторонняя веб-страница ввода облачного пароля и браузерный SRP
остаются удалёнными. В релизе нет сбора паролей, кодов или сессий через сторонний
интерфейс; `/login_2fa` отключён; `ops/story_login.py` не содержит
интерактивного ввода пароля.

### Пользовательский сценарий `/login`

1. `/login` показывает описание функции и предупреждение о совместимости **до**
   формирования QR, с кнопками **«Подключить аккаунт»** и **«Отмена»**:
   > На данный момент Story Insights поддерживает только аккаунты Telegram без включённой двухфакторной аутентификации (облачного пароля).
   >
   > Это ограничение связано с особенностями авторизации Telegram. Если на вашем аккаунте включена двухфакторная аутентификация, подключение функции недоступно.
   >
   > Telegram Journal не запрашивает и не хранит ваш облачный пароль. Мы рекомендуем сохранять действующие настройки безопасности аккаунта
2. Только после нажатия «Подключить аккаунт» создаётся ограниченная по времени
   заявка `mode=qr` и формируется официальный QR-код Telegram.
3. Пользователь сканирует QR в официальном клиенте (второй экран).
4. Journal проверяет Telegram ID владельца, отсутствие bot-аккаунта и валидность
   заявки, сохраняет сессию в зашифрованном `Vault` и автоматически включает
   режим `watch`.
5. Успешное подключение подтверждается сообщением; наблюдение работает
   круглосуточно на сервере, переживает перезапуск и не требует открытого
   приложения.
6. Кнопка «Отмена» до или после формирования QR, повторный `/login` и истечение
   QR обрабатываются безопасно: временная заявка очищается, незавершённый сеанс
   закрывается, уведомления не дублируются.

### Обработка 2FA

При `SESSION_PASSWORD_NEEDED` или подтверждённом требовании облачного пароля
Journal немедленно прекращает подключение, не запрашивает пароль или коды, не
предлагает терминал и отключение 2FA, удаляет временные данные, закрывает
незавершённую сессию и не активирует Story Insights. Существующие подключения
других пользователей не затрагиваются. Показывается сообщение:

> Подключение Story Insights недоступно.
>
> На вашем аккаунте включена двухфакторная аутентификация. В текущей версии Telegram Journal такие аккаунты не поддерживаются из-за ограничений механизма авторизации Telegram.
>
> Ваши данные и настройки безопасности не были изменены

Повторная попытка после отказа безопасна. Уже подключённый аккаунт при
последующем изменении настроек безопасности не обходит повторные требования
Telegram: при отзыве/недействительности сеанса наблюдение завершается без
повторного входа.

## 2. Custom Emoji и визуальная согласованность

Сохранены исправления `journal_icons.py` и `journal_transport.py`: единый
реестр `ios_icons.json` (`tgiosicons`, 48 назначений, 47 проверенных
идентификаторов), удаление Unicode-префиксов при применении Custom Emoji,
поддержка `icon_custom_emoji_id`, fallback при 400 `custom_emoji_rejected`,
отключение декора на 6 часов, сохранение пользовательского текста в
`blockquote`/`code`/`pre`/`a`.

Для Story Insights добавлены сопоставления callback-действий
`story.connect`/`story.cancel`/`story.revoke` и Unicode-fallback для
предупреждения, кнопок, QR-подписи, кнопки отзыва в `/stories` и сообщений
об отказе/успехе. Визуальная проверка в реальных клиентах
iOS/Android/Windows/macOS/Web (светлая и тёмная темы) входит в
[LIVE_QA_2551.md](LIVE_QA_2551.md), шаг 11; синтетический аудит и регрессии
Custom Emoji выполняются автоматически.

## 3. Mini App и интерфейс

Telegram Mini App как пользовательский интерфейс подключения и управления
Story Insights рассмотрен. На существующей production-инфраструктуре он не
развёрнут: на VPS отсутствуют домен, публичные 80/443, TLS и reverse proxy;
изменение production и приобретение/подключение домена требуют отдельного
разрешения владельца и не выполнялись. Ресурсы не приобретались, платные
сервисы не подключались.

Вместо декоративной веб-оболочки реализован полноценный интерфейс внутри
Telegram-бота: карточка предупреждения с кнопками, официальный QR с кнопкой
отмены, понятные сообщения успеха/отказа/истечения/отмены, статус и отзыв через
`/stories` и `/stories_off`, Custom Emoji из `tgiosicons`. Если владелец отдельно
одобрит Mini App, потребуются домен (ориентировочно 10–15 USD/год или
бесплатный поддомен с проверкой надёжности), бесплатный TLS Let's Encrypt,
reverse proxy, firewall, настройка BotFather и проверка `initData`; без
официального делегирования MTProto-сессии Mini App остаётся только интерфейсом
управления, а не способом обойти 2FA.

## 4. Совместимость, данные и эксплуатация

Сохранены Journal, Memory, Task Manager, Voice Intelligence V2, Story Insights,
Smart Digest V2, поиск, архив, экспорт, настройки, Custom Emoji,
backup/migration/rollback/Health/Recovery и подписанные Deployment Events.
Схема БД не менялась: `ops/migrate_251.py`. Сессии Story Insights хранятся в
отдельном зашифрованном AES-GCM `Vault` с привязкой к владельцу и ID бота и
исключены из application backup. Профили изолированы по ключу владельца;
неполные ответы Telegram не приводят к ложным уведомлениям; изначально скрытые
зрители не определяются, Stealth Mode не обходится.

## 5. Проверки и статус готовности

Актуальные правила допуска обновлены в `ops/install_2551.sh`:
обязательные checks — `regression`, `memory`, `lifecycle`, `manifest`,
`security`, `qr_login`, `qr_login_2fa`, `account_isolation`, `qr_expiration`,
`authorization_cancellation`, `authorization_revocation`, `restart_recovery`,
`story_live`, `story_delivery`, `emoji_clients`, `backup`, `restore`,
`migration`, `rollback`, `reinstall`; в `deferred_noncritical` разрешены только
`voice_quality` и `digest_quality` (при честном `NOT_VERIFIED`). Policy владельца
дополнительно требует `story_scope="qr_no_2fa_only"`, `story_enabled=true`,
`memory_gate="PASS"`, `linux_qa="PASS"` и точную привязку к commit/manifest/
evidence.

Подробные результаты автоматических проверок — в [QA_2551.md](QA_2551.md),
`dist/2.5.5.1/evidence.json` и `review.json`. Реальные user-facing gates (QR
Login без 2FA, отрицательный QR Login с 2FA, реальная изоляция профилей,
Story Insights Live QA, подтверждённая доставка уведомления, визуальная
проверка Custom Emoji) выполняются владельцем по единому сценарию
[LIVE_QA_2551.md](LIVE_QA_2551.md) на точном финальном SHA; подменять их
синтетикой запрещено. Без реального прохода они остаются `NOT_VERIFIED`, и
статус `READY_TO_DEPLOY` не присваивается.

Автоматические проверки финального кандидата выполняются на точном коммите:

- GitHub Actions workflow `.github/workflows/rc2551.yml`: jobs `regression`,
  `memory`, `lifecycle`, внутри которых также `bash -n ops/install_2551.sh`,
  `tools/release_manifest.py verify --archive --root .` и offline auth-limits
  проверка.
- Локальный переносимый regression `qa/local_qa_2511.py` в области
  `PORTABLE_FUNCTIONAL` (Windows-прогон не заменяет Linux).
- `qa/verify_auth_limits_2551.py --offline` и `--online` (закреплённая
  официальная схема слоя 233; опционально `--bot-api-html` для сохранённой
  страницы Bot API).
- Linux lifecycle CI: install, backup, backup verification/restore, migration,
  restart, ambiguous delivery guard, rollback, automatic rollback, reinstall,
  original key.
- `voice_quality` и `digest_quality` — допустимый `NOT_VERIFIED` в
  `deferred_noncritical`.

Фактические результаты (статусы, количества тестов, run/artifact IDs, точные
SHA-256 отчётов) фиксируются только в `dist/2.5.5.1/evidence.json` и
`review.json`, собранных для точного финального SHA после выполнения всех
проверок. Результаты предыдущих коммитов не переносятся.

**Итоговый статус:** до реального прохода Live QA и визуальной проверки —
**BLOCKED / NO_GO** для `READY_TO_DEPLOY`; `READY_TO_DEPLOY` возможен только
после закрытия всех реальных gates на точном коммите и внешней root-owned policy
владельца. Production при этом не изменялся.

Для выбранного владельцем пути «production-бот + текущий VPS + реальные
аккаунты» подготовлен отдельный режим `install-controlled`. Он не заменяет
`READY_TO_DEPLOY` и не присваивает `PASS` непроведённым проверкам: установка
идёт с проверенным backup, затем Live QA, затем либо подписанное
`DEPLOYMENT_VERIFIED`, либо откат. Условия и команды —
[CONTROLLED_DEPLOY_2551.md](CONTROLLED_DEPLOY_2551.md). Обычный `install`
по-прежнему требует все gates `PASS`.

## 6. Установка и возврат

Комплект: `dist/2.5.5.1/` (`source.zip` — детерминированный `git archive`
точного коммита, `SHA256SUMS`, `evidence.json`, `review.json`, `reports/`,
`INSTALL.md`, `ROLLBACK.md`, `verify_kit.py`). Проверка целостности:

```bash
python verify_kit.py
sha256sum --strict -c SHA256SUMS
```

После внешнего допуска владельца и создания policy
`/etc/telegram-journal/release-2551-approval.json` (root:root, 0600, с
`story_scope="qr_no_2fa_only"`):

```bash
set -euo pipefail
sha=$(git rev-parse HEAD)
python tools/release_manifest.py verify --archive --root . --output ../manifest.json
git archive --format=zip -o ../source.zip "$sha"
```

```bash
stage=/opt/telegram-journal-releases/2.5.5.1
sudo /bin/bash "$stage/ops/install_2551.sh" install "${AGE_RECIPIENT:?нужен публичный получатель age}"
systemctl show telegram-journal.service --no-pager -p Description,ActiveState,SubState,NRestarts
cat /var/lib/telegram-journal-deployments/installed.json
```

Если владелец выбрал контролируемую установку с последующим Live QA, вместо
`install` используется `install-controlled` и отдельная policy
`/etc/telegram-journal/release-2551-controlled-approval.json`. До завершения
Live QA `DEPLOYMENT_VERIFIED` не создаётся, а при провале выполняется откат.
Точная последовательность — [CONTROLLED_DEPLOY_2551.md](CONTROLLED_DEPLOY_2551.md).

Порядок обычного установщика: допуск → целостность → backup с проверкой →
остановка → код и `ops/migrate_251.py` → Health/Recovery → подписанное событие
`previous_version=2.5.5 RC`, `--no-announcement`. В режиме
`install-controlled` подписанное событие на этом шаге не создаётся: сначала
Live QA, затем отдельная фиксация по
[CONTROLLED_DEPLOY_2551.md](CONTROLLED_DEPLOY_2551.md). Автоматическое
объявление не отправляется; текст для публикации после отдельного разрешения
владельца — [STORY_ANNOUNCEMENT.md](STORY_ANNOUNCEMENT.md).

Перед плановым откатом отзовите Story-сессии в Telegram → **Настройки →
Устройства**. Сохраните `RC2551_ROLLBACK_DIR`; после установки:

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.5.5.1/ops/install_2551.sh rollback "${RC2551_ROLLBACK_DIR:?каталог этой установки}"
systemctl show telegram-journal.service --no-pager -p Description,ActiveState,SubState,NRestarts
```

Откат возвращает код 2.5.5 RC, конфигурацию и `installed.json`, сохраняя новые
базы; при сбое `restore` возвращает 2.5.5 RC и запускает службу. После отката
проверьте Health/Recovery и «Устройства». Не восстанавливайте старый снимок VPS
поверх новых сообщений.
