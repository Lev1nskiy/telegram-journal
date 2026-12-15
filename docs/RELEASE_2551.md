# Telegram Journal 2.5.5.1 RC

Хотфикс к установленной 2.5.5 RC (`3266e29099a6873053cc36ed3e444fcc79c2ecc9`, манифест `e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3`). Ветка OpenCode — `opencode/2.5.5.1`, публикация без merge в `main` и без изменения ветки Codex `release/servercheap-2.5.5`. Production не изменяется до отдельного допуска владельца.

Состав исправления ограничен двумя направлениями:

1. **P0: самостоятельная безопасная авторизация Story Insights с 2FA** через пользовательский интерфейс без SSH, VPS и серверного терминала.
2. **P1: единое оформление Custom Emoji из набора [tgiosicons](https://t.me/addemoji/tgiosicons)** без одновременного показа Custom Emoji и дублирующей Unicode-иконки.

## 1. Авторизация Story Insights с 2FA

### Техническое ограничение Telegram

Официальный [QR-вход Telegram](https://core.telegram.org/api/qr-login) создаёт новый `auth_key` у того клиента, который показывает QR. После подтверждения QR официальным приложением при включённой двухэтапной проверке этот клиент обязан выполнить [SRP-проверку](https://core.telegram.org/api/srp) (`account.getPassword` → `auth.checkPassword`) своим `InputCheckPasswordSRP`. У Telegram нет официального механизма делегировать 2FA другому приложению или получить серверный MTProto-сеанс через OIDC/Telegram Login. Официальные приложения не экспортируют сессию, passkey сторонних приложений запрещены сервером (RP ID только `telegram.org`), а Bot API и Business-подключение не дают `stories.getStoryViewsList`: этот метод доступен только пользовательскому сеансу.

Поэтому полностью завершить 2FA только внутри официального приложения и передать готовую сессию на сервер нельзя. Безопасная альтернатива — подтверждение SRP в **собственном интерфейсе Journal**, не имитирующем Telegram и не собирающем пароль на сервере.

### Реализация

- `/login` показывает QR. Если Telegram требует 2FA, ожидающий `auth_key` сохраняется в зашифрованном `Vault` (AES-GCM, привязка к владельцу и боту), а в личный чат отправляется защищённое сообщение со ссылкой на `/story-auth/`.
- Токен ссылки имеет 128 бит энтропии, передаётся в `#fragment` (не попадает в URL-запросы и журналы), хранится только как HMAC, действует 10 минут и одноразов для успешного входа. Сообщение с ссылкой отправляется с `protect_content=True` и удаляется после успеха, отмены, исчерпания попыток или истечения срока.
- Страница открывается только по HTTPS. Пароль вводится в браузере пользователя и **не передаётся на сервер**: JavaScript с WebCrypto (PBKDF2-HMAC-SHA512 100000 итераций, SRP 6a) вычисляет `A` и `M1`, а на сервер уходит только `InputCheckPasswordSRP`. Пароль не хранится, не логируется и отсутствует в переписке.
- Сервер проверяет владельца после `auth.checkPassword`, ограничивает попытки (5), срок challenge (180 с), отклоняет повтор и подмену токена/профиля, завершает ожидающий сеанс при отмене, истечении, несовпадении аккаунта и исчерпании попыток, а после успеха автоматически переводит профиль в наблюдение.
- Старый пользовательский сценарий `/login_2fa` с серверным терминалом удалён из пользовательских сообщений. `/login_2fa` отвечает пояснением и не создаёт запрос. Административный `ops/story_login.py` не является пользовательским сценарием.
- Для работы 2FA серверу нужен HTTPS-origin. Installer `ops/install_2551.sh` отказывает установке без валидного `auth_origin` в `/etc/telegram-journal/story.json` и проверяет, что HTTP-сервер подтверждения запущен.

### Настройка HTTPS для подтверждения 2FA

В `/etc/telegram-journal/story.json` (root:root 0600, существующие `api_id`, `api_hash`, `key` не пересоздавать) добавить:

```json
{
  "auth_origin": "https://journal.example.org",
  "auth_listen": "127.0.0.1:8787"
}
```

`auth_origin` — только `https://host[:port]` без пути, параметров и пользователя. При `auth_listen` на loopback приложение слушает обычный HTTP, а TLS завершает доверенный reverse proxy, который проксирует `/story-auth/` на `127.0.0.1:8787`; порт 8787 не должен быть доступен извне. Для прямого TLS добавить `"auth_cert"` и `"auth_key"` с путями к сертификату и закрытому ключу (root, без чтения другими) и указать внешний адрес в `auth_listen`; установщик проверит наличие файлов и требует TLS для не-loopback адреса. Переменные `JOURNAL_STORY_AUTH_ORIGIN`, `JOURNAL_STORY_AUTH_LISTEN`, `JOURNAL_STORY_AUTH_CERT`, `JOURNAL_STORY_AUTH_KEY` поддерживаются в коде, но установщик проверяет поля `story.json`.

### Что видит пользователь

`/stories` — статус и срок; `/login` — согласие, QR и при необходимости защищённая страница 2FA; `/stories_off` — отмена/отзыв. Страница объясняет, что пароль обрабатывается локально, показывает подсказку Telegram, сообщает об ошибке пароля с остатком попыток, об истечении/отмене и подтверждает запуск Story Insights. Пароли и коды в чат не отправляются.

## 2. Custom Emoji и визуальная согласованность

Причина дефектов 2.5.5 RC:

- преобразователь `journal_icons.py` обрабатывал только узкий список заголовков и кнопок с захардкоженным regex; остальные сообщения оставались Unicode-only, а часть — получала Custom Emoji;
- для кнопок `icon_custom_emoji_id` ставился без удаления Unicode-префикса, если эмодзи не входил в старый regex или отличался от `FALLBACK`, поэтому Telegram показывал иконку кнопки и Unicode-эмодзи одновременно.

Исправление:

- `journal_icons.py` — единый реестр и единый преобразователь: иконки из `ios_icons.json` применяются к служебным строкам сообщений (включая `<b>`/`<strong>` и маркированные строки), не затрагивая пользовательский текст внутри `blockquote`, `code`, `pre`, `a`, и к кнопкам `inline_keyboard`/`keyboard` по действию callback.
- Unicode-эмодзи на краях подписи кнопки удаляются при применении Custom Emoji; selection-маркеры `✓`/`○` преобразуются в CHECK/EMPTY. `callback_data` не меняется.
- Поддержаны `icon_custom_emoji_id` для inline- и reply-кнопок в пределах актуального Bot API. Если Telegram отклоняет Custom Emoji (400 `custom_emoji_rejected`, включая ошибки прав/идентификатора), отправляется исходный Unicode-payload после проверки допуска; декоратор отключается на 6 часов. Таймаут не повторяется.
- Внутренний текст `<tg-emoji>` — валидная альтернатива из поля `emoji` каталога; она не отображается рядом с Custom Emoji в клиентах Telegram, а используется в уведомлениях/неподдерживающих местах по правилам Bot API.
- Аудит шаблонов: заголовки, уведомления об изменениях/удалениях, поиск/архив, задачи и приоритеты, утренняя сводка, рассылки, настройки, файлы, ошибки, системные аварийные сообщения. Набор `tgiosicons` не заменялся.

Живая визуальная проверка на iOS, Android, Windows и macOS в этом цикле не выполнялась: статус `emoji_clients` остаётся `NOT_VERIFIED` до реального просмотра сообщений в Telegram.

## 3. Совместимость и данные

Сохранены Journal, Memory, Task Manager, Voice Intelligence V2, Story Insights, Smart Digest V2, поиск, архив, экспорт, настройки, Custom Emoji, backup/migration/rollback/Health/Recovery и подписанные Deployment Events. Миграции 2.5.5.1 не добавляют изменений схемы БД: используется существующий `ops/migrate_251.py`. Сессии Story хранятся в отдельном зашифрованном хранилище и не попадают в application backup. Ранее авторизованные профили продолжают работать без повторного входа: режим `watch` и формат `Vault` совместимы.

## 4. Проверки и готовность

Локальные проверки выполняются в заявленной области; Windows-прогон — `PORTABLE_FUNCTIONAL`, он не заменяет Linux/systemd/lifecycle. Для 2.5.5.1 обязательны те же релизные gates: `regression`, `memory`, `lifecycle`, `manifest`, `story_live`; `emoji_clients`, `voice_quality`, `digest_quality` — `NOT_VERIFIED` в согласованном `deferred_noncritical`.

- Регрессия авторизации 2FA: `qa/test_story_auth_2551.py` — QR+2FA, SRP-вектор против Telethon, неверный пароль и лимит попыток, истечение, отмена, подмена/чужой аккаунт, два профиля, перезапуск, HTTP-заголовки/лимиты, отсутствие секретов в хранилище.
- Иконки: `qa/test_icons_2551.py`, `qa/test_icons_252.py`, `qa/test_unicode_252.py`.
- Полный переносимый прогон: `qa/local_qa_2511.py`.

**Фактический статус на момент подготовки:** исходники и тесты 2.5.5.1 RC подготовлены в ветке `opencode/2.5.5.1`; production не изменён. Локальный регрессионный прогон в переносимой области (`PORTABLE_FUNCTIONAL`, Windows) проходит 694/694 без skip; отчёты Linux/systemd/lifecycle и реальная Live QA авторизации с 2FA и визуальная проверка Custom Emoji требуют действий владельца после допуска. До этого `story_live` на новом коммите, `emoji_clients`, а также невыполненные Linux-гейты имеют статус `NOT_VERIFIED`. По правилам [AGENTS.md](../AGENTS.md) это не позволяет объявлять `READY_TO_DEPLOY` без независимого закрытия gate. Решение владельца оформляется внешней root-owned policy `/etc/telegram-journal/release-2551-approval.json` (0600); шаблон не является подписью.

## 5. Сборка, установка и возврат

Команды выполняются в чистой копии с полной историей; `SHA256SUMS` генерируется из Git blobs:

```bash
set -euo pipefail
sha=$(git rev-parse HEAD)
python tools/release_manifest.py generate --tree "$sha" --output SHA256SUMS
python tools/release_manifest.py verify --archive --root . --output ../manifest.json
git archive --format=zip -o ../source.zip "$sha"
```

После допуска владельца и подготовки `/etc/telegram-journal/release-2551-approval.json` и `/etc/telegram-journal/story.json`:

```bash
stage=/opt/telegram-journal-releases/2.5.5.1
sudo /bin/bash "$stage/ops/install_2551.sh" install "${AGE_RECIPIENT:?нужен публичный получатель age}"
systemctl show telegram-journal.service --no-pager -p Description,ActiveState,SubState,NRestarts
cat /var/lib/telegram-journal-deployments/installed.json
sudo /bin/bash "$stage/ops/install_2551.sh" rollback "${RC2551_ROLLBACK_DIR:?каталог этой установки}"
```

Установщик сохраняет порядок: внешний допуск → проверка целостности и конфигурации → зашифрованный backup с проверкой → остановка службы → код и `ops/migrate_251.py` → Health/Recovery → подписанное событие с `previous_version=2.5.5 RC` и `--no-announcement`. При сбое `restore` возвращает код 2.5.5, старый `installed.json` и запускает службу. Перед плановым откатом отзовите Story-сессии; после отката проверьте Health/Recovery и «Устройства» в Telegram.
