# Авторизация Story Insights с 2FA: исследование официальных механизмов 2.5.5.1 RC

Дата: 2026-12-16. Ветка OpenCode: `opencode/2.5.5.1`. Документ дополняет
[аудит безопасности](SECURITY_AUDIT_2551.md) и фиксирует результат обязательного
исследования владельца: этап A (официальные механизмы Telegram) и этап B
(Telegram Mini App). Вывод: **безопасной серверной авторизации с 2FA без сбора
облачного пароля или извлечения сессии официального клиента в текущем Telegram
API нет**. Функциональность P0 не достигнута; подменять её декоративным Mini App
или небезопасным обходом запрещено. Статус релиза — **NO_GO / BLOCKED**.

## 1. Что требуется по P0

Пользователь должен самостоятельно подключить Story Insights:

- без SSH, терминала, VPS и администратора;
- без отключения 2FA и без ослабления защиты;
- без установки дополнительных приложений;
- без передачи облачного пароля боту или сторонней форме;
- без отправки кодов в чат и ручного экспорта сессий;
- без постоянного открытого приложения;
- с круглосуточной работой на сервере и самостоятельным отзывом.

Story Insights читает собственные истории и списки просмотров через
`stories.getStoryViewsList`/`stories.getStoriesViews`. Это методы MTProto для
пользовательской сессии: официальная документация
[stories.getStoriesViews](https://core.telegram.org/method/stories.getStoriesViews)
прямо указывает «Only users can use this method». Bot API не имеет методов
получения списка просмотров или статистики просмотров историй.

## 2. Матрица официальных механизмов (этап A)

| Механизм | 2FA | Самостоятельное подключение | Сессия MTProto на сервере | Story Insights | Безопасность/ограничения | Итог |
|---|---|---|---|---|---|---|
| MTProto QR Login (`auth.exportLoginToken` → `auth.acceptLoginToken` → `auth.checkPassword`) | Требует SRP-пароль на ожидающем клиенте | Да, для аккаунтов без 2FA | Да, для аккаунтов без 2FA | Да | При 2FA официальное приложение подтверждает QR, но ожидающий `auth_key` получает `SESSION_PASSWORD_NEEDED`; `auth.acceptLoginToken` не содержит полей пароля/SRP и не может передать SRP-доказательство | Работает только без 2FA |
| TDLib | Та же последовательность `authorizationStateWaitPassword` / `auth.checkPassword` | Да, если 2FA нет | Да | Да | TDLib — клиентская библиотека, а не отдельное официальное делегирование 2FA; серверный TDLib с 2FA также требует пароль/SRP | Не решает 2FA |
| Telegram OAuth / OIDC / Login Widget / Native SDK | Да, вход в Telegram уже пройден | Да | **Нет** | **Нет** | Возвращает `id_token` JWT и OIDC `access_token` с claims (`sub`, `id`, `name`, `phone_number`); scopes: `openid`, `profile`, `phone`, `telegram:bot_access`, `ton:wallet`. Это идентификация для сайта/бота, но не MTProto `auth_key`; `telegram:bot_access` не даёт прав пользователя на `stories.getStoryViewsList` | Не даёт сессию и доступ к просмотрам |
| Telegram Passkeys (`auth.initPasskeyLogin` / `finishPasskeyLogin`) | **Всё равно требует 2FA-пароль** | Ограниченно | Только после пароля | Только после пароля | Официальная документация: «если у пользователя настроен 2FA-пароль, его всё равно придётся ввести при входе с passkey». Сервер запрещает RP ID, отличный от `telegram.org`; сторонние приложения и Mini App не могут использовать passkey | Не решает 2FA и недоступно стороннему приложению |
| Telegram Business API / Business-бот | Не применяется | Да, подключение business-аккаунта | Нет пользовательской сессии | **Нет** | Право `can_manage_stories` позволяет только публиковать, редактировать и удалять истории (`postStory`, `editStory`, `deleteStory`, `repostStory`). Объект `Story` в Bot API содержит только `chat` и `id`; методов списка просмотров/статистики нет | Не даёт данные Story Insights |
| Telegram Stories API (MTProto) | Требует пользовательскую сессию | Только через вход пользователя | Да | Да | `stories.getStoryViewsList` и `stories.getStoriesViews` — user-only; ботовые аккаунты и Bot API их не заменяют | Зависит от пользовательской авторизации |
| Подтверждение через доверенное устройство | Не обходит 2FA | Да | Только без 2FA | Да | `auth.acceptLoginToken(token:bytes)` подтверждает QR-токен; `account.changeAuthorizationSettings(confirmed=true)` подтверждает антифрод-уведомление о новой сессии, но не снимает `password_pending`. Метода «доверенное устройство передаёт SRP-доказательство другому клиенту» в схеме нет | Не решает 2FA |
| `auth.importWebTokenAuthorization` / `tgWebAuthToken` | Обходит пароль только для web-клиента Telegram | Нет для стороннего сервера | Токен импортируется как web-login | Косвенно, если получить токен | Это **web-only login** от официальных Telegram-сайтов: в схеме есть только `importWebTokenAuthorization` и `cancelWebTokenAuthorization`, но нет `exportWebTokenAuthorization`. Сервер выдаёт URL с `tgWebAuthToken` через URL-auth для официальных web-доменов из `url_auth_domains` (`web.telegram.org`, `web.t.me`, `k.t.me`, `z.t.me`, `a.t.me`); сторонний домен в этот список добавить нельзя. Извлечение токена/сессии из официального web-клиента запрещено правилами | Не является API делегирования стороннему серверу |
| `auth.importAuthorization` / `exportAuthorization` | Не применимо | Нет | Перенос существующей сессии между DC | Косвенно | Требует уже авторизованную сессию; получение её из официального клиента означало бы кражу/экспорт данных авторизации | Запрещено и не является входом |
| Future auth tokens, email-коды | Не обходят 2FA | Нет для 2FA | Нет | Нет | Официальная документация: при 2FA даже совпавший `future_auth_token` возвращает `SESSION_PASSWORD_NEEDED`; email-код заменяет SMS-код, но не 2FA | Не решает 2FA |
| Firebase SMS / Firebase PNV (`auth.initFirebasePnvLogin`, `finishFirebasePnvLogin`) | Не документировано как обход 2FA | Нет | Не для стороннего web/Mini App | Нет | Экспериментальные методы слоя 233 для официальных мобильных приложений/Google digital credential; требуют официального приложения и Google-инфраструктуры, не являются документированным официальным делегированием для сервера/Mini App. Обход 2FA запрещён | Неприменимо и небезопасно |
| Восстановление пароля (`auth.requestPasswordRecovery` / `auth.recoverPassword`) | Меняет пароль, требует код восстановления | Частично | Да, но с изменением пароля | Да | Не является входом: требует настроенного recovery email, кода и новых настроек пароля. Сбор кодов/смена облачного пароля через сторонний интерфейс ослабляют контроль пользователя; не все аккаунты имеют recovery email | Отклонено |
| Временное отключение 2FA + QR | Нарушает «без отключения 2FA» | — | — | — | Ослабляет защиту аккаунта на время входа; запрещено владельцем | Отклонено |

### Ключевые сигнатуры официальной схемы (слой 233)

Источник: официальный репозиторий `TelegramOrg/Telegram-web-k`, коммит
`9d427e76a688569596e495ab43873bf05513c45e`, файл
`src/scripts/out/schema.json` (SHA-256
`aec7d7ed66ce21a75aa36606327ecc709a82085f104b7202fa318d29873ae7d5`):

- `auth.acceptLoginToken#e894ad4d token:bytes = Authorization` — только токен;
  ни пароля, ни SRP-полей, ни ссылки на ожидающий `auth_key` другого клиента.
- `auth.checkPassword#d18b4d16 password:InputCheckPasswordSRP = auth.Authorization`
  — SRP-доказательство вычисляется из облачного пароля клиентом, владеющим
  ожидающим `auth_key`; `InputCheckPasswordSRP` содержит `srp_id`, `A`, `M1`.
- `auth.exportLoginToken#b7e085fe api_id:int api_hash:string except_ids:Vector<long>`
  и `auth.importLoginToken#95ac5ce4 token:bytes` не переносят SRP-доказательство.
- `auth.importWebTokenAuthorization#2db873a9 api_id:int api_hash:string web_auth_token:string`
  и `auth.cancelWebTokenAuthorization#490dada1 web_auth_token:string`; метода выдачи `web_auth_token`
  (`exportWebTokenAuthorization` или аналога) в схеме нет.
- `auth.finishPasskeyLogin#9857ad07 credential:InputPasskeyCredential ... = auth.Authorization`;
  при 2FA сервер возвращает `SESSION_PASSWORD_NEEDED` (см. официальную
  документацию passkeys).
- `stories.getStoryViewsList` и `stories.getStoriesViews` существуют только как
  пользовательские методы; методов `bots.*` для просмотров историй нет.

Дополнительные официальные источники:

- [QR-вход](https://core.telegram.org/api/qr-login) — `auth.acceptLoginToken` и
  повторный `auth.exportLoginToken`; подтверждение QR не заменяет 2FA.
- [Авторизация и 2FA/SRP](https://core.telegram.org/api/auth) — при 2FA нужен
  `auth.checkPassword` с `InputCheckPasswordSRP`; future auth token при 2FA
  также возвращает `SESSION_PASSWORD_NEEDED`.
- [Passkeys](https://core.telegram.org/api/passkeys) — RP ID только
  `telegram.org`; при 2FA пароль всё равно обязателен.
- [Telegram Login/OIDC](https://core.telegram.org/bots/telegram-login) —
  `id_token` JWT и OIDC claims/scopes, без MTProto-сессии.
- [URL-авторизация](https://core.telegram.org/api/url-authorization) и
  [конфигурация](https://core.telegram.org/api/config) — `url_auth_domains`
  содержит только официальные web-домены Telegram.
- [Mini Apps](https://core.telegram.org/bots/webapps) — `initData` и события
  `web_app_*` не дают MTProto-сессии или API ввода 2FA.
- [Bot API](https://core.telegram.org/bots/api) — story-методы только
  `postStory`/`editStory`/`deleteStory`/`repostStory`, `Story` содержит `chat`
  и `id`; методов просмотров нет.
- Telegram Desktop, коммит `e2bbd07c99f0675793e95684e63dbfeb146500ad`:
  комментарий в коде подтверждает, что `tgWebAuthToken` помещает в URL сервер
  для текущего пользователя при URL-auth, а ссылка с чужим токеном входила бы
  в аккаунт отправителя; это подтверждает направление web-login, а не выдачу
  сессии стороннему серверу.

## 3. Этап B: Telegram Mini App

Mini App исследован как резервный вариант, включая не только `initData`, но и
все доступные официальные механизмы взаимодействия с Telegram:

1. **`initData`** — HMAC-подписанные данные о пользователе и сессии Mini App.
   Они позволяют серверу проверить Telegram ID и защититься от подмены
   пользователя/повтора запросов, но не создают MTProto `auth_key` и не дают
   доступа к `stories.getStoryViewsList`.
2. **OAuth для Mini App** — событие `oauth_request` и подтверждение
   `oauth_result_confirmed` реализуют OIDC Authorization Code Flow. Сервер
   получает `code`, обменивает его на `id_token`/`access_token` с теми же
   scopes (`openid`, `profile`, `phone`, `telegram:bot_access`, `ton:wallet`),
   а не MTProto-сессию. `telegram:bot_access` относится к сообщениям бота, а не к
   пользовательским историям.
3. **JS-мостик Mini App** — официальный Telegram Web K (`components/webApp.tsx`,
   `src/types.d.ts`, коммит `9d427e...`) содержит только `web_app_*` события:
   тема/безопасные зоны, кнопки, `openLink`/`openTelegramLink`, `openInvoice`,
   `shareToStory`, `requestPhone`, `requestChat`, `requestWriteAccess`,
   `invokeCustomMethod`, `biometry`-информацию, хранилища и т.п. Событий
   получения MTProto-сессии, ввода облачного пароля, подписи SRP или чтения
   просмотров историй нет. Флаг `same_origin` в `webViewResultUrl` только
   фиксирует origin моста WebView; он не даёт доступа к origin
   `web.telegram.org` или MTProto-ключу.
4. **Passkeys в Mini App** — WebAuthn требует RP ID `telegram.org`; Mini App
   работает на origin домена приложения. Сервер запрещает другие RP ID, а при
   2FA всё равно требует пароль. Даже гипотетический passkey не решает задачу.
5. **Авторизация внутри официального клиента** — кнопка/ссылка `tg://login?token=...`
   может подтвердить QR-токен на уже авторизованном устройстве, но, как и QR,
   оставляет ожидающий серверный `auth_key` с `SESSION_PASSWORD_NEEDED`.
6. **Инфраструктура** — для Mini App нужны публичный HTTPS-домен, TLS и reverse
   proxy. На production VPS сейчас нет 80/443, домена, сертификата и активного
   reverse proxy; подготовка потребовала бы отдельного разрешения владельца.
   Но даже после создания HTTPS Mini App не получит пользовательскую сессию:
   без официального делегирования 2FA/сессии он останется декоративной
   оболочкой, что запрещено постановкой.

**Итог этапа B:** Mini App может быть только интерфейсом управления уже
существующим подключением или подтверждения личности через OIDC; он не может
самостоятельно завершить MTProto-авторизацию аккаунта с 2FA. Поэтому в 2.5.5.1
RC Mini App не добавлялся: это не решило бы P0 и создало бы видимость работающей
авторизации без неё.

## 4. Воспроизводимое техническое доказательство

Добавлены:

- снимок официальной схемы и документационных фактов:
  `qa/fixtures/telegram_auth_limits_2551.json`;
- воспроизводимый проверяльщик `qa/verify_auth_limits_2551.py`;
- политика-регрессия `qa/test_auth_policy_2551.py` (входит в общий regression).

Команды проверки:

```bash
python qa/verify_auth_limits_2551.py --offline --output reports/auth-limits.json
python qa/verify_auth_limits_2551.py --online \
  --bot-api-html /path/to/saved-core-bots-api.html \
  --output reports/auth-limits-online.json
```

Онлайн-режим скачивает закреплённый коммит официального репозитория
`TelegramOrg/Telegram-web-k` и сверяет SHA-256 схемы и все сигнатуры;
`--bot-api-html` сверяет сохранённую официальную страницу Bot API (SHA-256
загруженной страницы `623e468132570c4550643dd80f8a9477f50c94e6cacd942a766e2534afd20450`)
на наличие только story-методов `postStory/editStory/deleteStory/repostStory`,
отсутствие `getStoryViewsList`/статистики просмотров и поля `Story(chat,id)`.

Фактический результат 2026-12-16 на закреплённых источниках:

- `--offline`: **PASS**, 20/20 проверок, слой 233, SHA-256 схемы
  `aec7d7ed66ce21a75aa36606327ecc709a82085f104b7202fa318d29873ae7d5`;
- `--online --bot-api-html ...`: **PASS**, 22/22 проверок; онлайн-схема
  совпала по SHA-256 и сигнатурам, Bot API-факты совпали с сохранённой
  официальной страницей.

Проверка не заменяет Live QA и не использует реальные аккаунты/секреты; она
фиксирует объективное ограничение протокола и защищает релиз от возврата
небезопасных обходов.

## 5. Ближайшая безопасная альтернатива

Сейчас безопасно работает:

- `/login` — официальный QR-вход для аккаунтов **без 2FA**;
- при 2FA — безопасный отказ: ожидающий сеанс закрывается, профиль удаляется,
  пароль/коды не запрашиваются, 2FA не ослабляется;
- `/login_2fa` отключён; веб-страницы/HTTP-endpoints для пароля отсутствуют;
- `/stories_off` и отзыв через «Устройства» Telegram.

Для аккаунтов с 2FA ближайшая безопасная альтернатива, не собирающая пароль на
сервере, — **локальный доверенный компонент/официальный клиент на устройстве
пользователя**, который выполняет 2FA и мониторинг locally, не передавая
облачный пароль и пользовательскую сессию на сервер Journal. Это отдельный
продукт: он требует установки локального ПО (или функции самого официального
клиента Telegram, которой сейчас нет), отдельной модели угроз, обновлений и
решения владельца; в 2.5.5.1 RC он не реализован, чтобы не нарушить P0 «без
установки дополнительных приложений» и «без постоянного открытого приложения».

## 6. Необходимые продуктовые изменения для разблокировки

Без одного из следующих решений задача P0 объективно не имеет безопасного
решения в текущем Telegram API:

1. **Разрешить локальный доверенный компонент/официальный клиент** (рекомендуется
   как безопасная альтернатива): изменить требования «без установки
   дополнительных приложений» и «круглосуточно на сервере»; определить
   поддерживаемые платформы, подпись/обновления локального компонента,
   локальное хранение сессии, доставку уведомлений (локально или через
   ограниченный серверный ingest без облачного пароля) и отдельный аудит.
   Даже в этом варианте облачный пароль не должен передаваться на сервер.
2. **Изменение на стороне Telegram**: официальный механизм делегирования
   MTProto-авторизации с 2FA для зарегистрированных сторонних приложений
   (аналог OAuth/Mini App, но с выдачей ограниченной пользовательской сессии)
   либо официальный Bot API/Stories API метод чтения списка просмотров своих
   историй. Это не входит в возможности проекта и требует запроса в Telegram.
3. **Изменение продуктового объёма**: оставить серверный Story Insights только
   для аккаунтов без 2FA, а для 2FA-аккаунтов показывать статистику только в
   официальном приложении Telegram. Это не выполняет P0 в текущей формулировке,
   но честно и безопасно.
4. **Если выбран Mini App**: до реализации нужны домен (ориентировочно
   10–15 USD/год у регистратора, точная стоимость зависит от зоны), бесплатный
   TLS Let's Encrypt, reverse proxy и открытие 443 на VPS (сейчас на production
   нет 80/443/домена/TLS; изменения production — только с отдельного
   разрешения). Но Mini App не решит 2FA без пункта 2; тратить ресурсы на него
   до этого нецелесообразно.

## 7. Что это означает для `READY_TO_DEPLOY`

P0-цель «самостоятельная серверная авторизация с 2FA» **не достигнута**;
безопасного официального механизма для неё нет. Live QA с реальным 2FA-аккаунтом
не проводилась, визуальная проверка Custom Emoji в реальных клиентах не
проводилась. Поэтому корректный статус — **NO_GO / BLOCKED**, а не
`READY_TO_DEPLOY`. После решения владельца по пунктам 1–3 и появления
безопасного механизма потребуются новая реализация, отдельный аудит, Live QA на
точном коммите (2FA и без 2FA, два профиля, отзыв, истечение, перезапуск),
визуальная проверка и повторный релизный комплект.
