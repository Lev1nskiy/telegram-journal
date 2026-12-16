# Контролируемая установка 2.5.5.1 RC на production

Статус: **подготовлено, не утверждено и не установлено**. Production остаётся
на 2.5.5 RC. Этот документ описывает отдельный режим допуска для случая, когда
владелец решил использовать существующий production-бот, текущий VPS и реальные
тестовые аккаунты, а не отдельный стенд.

## 1. Зачем нужен отдельный режим

Обычный `ops/install_2551.sh install` требует `READY_TO_DEPLOY`: все
обязательные gates, включая реальные QR Login, изоляцию, Story Live и Custom
Emoji, уже имеют `PASS`. Но эти проверки требуют настоящего бота и настоящих
аккаунтов. Отдельный тестовый бот и локальный стенд отменены владельцем.

Режим `install-controlled` решает только эту последовательность:

1. Устанавливается точный кандидат при подтверждённом backup.
2. Владелец проходит Live QA на production-боте и реальных аккаунтах.
3. Только после `PASS` создаётся подписанное событие `DEPLOYMENT_VERIFIED`.
4. При любом провале или истечении окна выполняется откат на 2.5.5 RC.

Режим не ослабляет обычный `install`: для него по-прежнему нужны все gates
`PASS` и policy `READY_TO_DEPLOY`. Непроведённые проверки не получают `PASS`.

## 2. Что проверяет установщик

Для `install-controlled` используется отдельный root-owned файл:

`/etc/telegram-journal/release-2551-controlled-approval.json` (root:root, 0600).

Policy должна содержать:

- `status="CONTROLLED_INSTALL_2551"`, `mode="install_then_live_qa"`;
- точные `baseline`, `commit`, `manifest_sha256`, `evidence_sha256`;
- `story_enabled=true`, `story_scope="qr_no_2fa_only"`;
- `memory_gate="PASS"`, `linux_qa="PASS"`;
- `rollback_on_failure=true`, `no_announcement=true`;
- будущие `live_qa_deadline` и `expires_at`, причём
  `live_qa_deadline <= expires_at`;
- `pending_live_qa` — ровно десять реальных gates;
- `deferred_noncritical=["digest_quality","voice_quality"]`.

Evidence на момент установки должна честно содержать:

- `PASS` для regression, memory, lifecycle, manifest, security, backup, restore,
  migration, rollback, reinstall;
- `NOT_VERIFIED` для `qr_login`, `qr_login_2fa`, `account_isolation`,
  `qr_expiration`, `authorization_cancellation`, `authorization_revocation`,
  `restart_recovery`, `story_live`, `story_delivery`, `emoji_clients`;
- `NOT_VERIFIED` только для двух разрешённых необязательных проверок.

Установщик проверяет `source.zip` по `SHA256SUMS`, ZIP comment, точное
совпадение распакованного stage и отсутствие подмены evidence. Backup
создаётся и проверяется до остановки службы. При ошибке установки, миграции,
Health/Recovery или готовности Story Insights срабатывает автоматический откат.

До завершения Live QA установщик **не** создаёт `DEPLOYMENT_VERIFIED` и не
обновляет `installed.json`. В каталоге отката остаётся
`controlled.json` с точным commit, backup, policy hash и списком ожидающих
gates. Это позволяет отличить установленный кандидат от подтверждённого
релиза.

## 3. Предварительные условия

### 3.1. Story config

На production сейчас отсутствует `/etc/telegram-journal/story.json`. Без него
установщик 2.5.5.1 не начнёт установку. Владелец создаёт файл один раз, лично
на VPS, с существующими `api_id`/`api_hash` зарегистрированного приложения.
Секреты не передаются в чат и не попадают в отчёт.

```bash
sudo /usr/bin/python3 - <<'PY'
import base64, getpass, json, os, secrets
api_id = int(input("api_id: ").strip())
api_hash = getpass.getpass("api_hash: ").strip().lower()
if api_id <= 0 or len(api_hash) != 32 or any(c not in "0123456789abcdef" for c in api_hash):
    raise SystemExit("нужен положительный api_id и 32 hex-символа api_hash")
path = "/etc/telegram-journal/story.json"
os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as output:
    json.dump({"api_id": api_id, "api_hash": api_hash,
               "key": base64.b64encode(secrets.token_bytes(32)).decode()}, output)
print(path)
PY
```

Если файл уже существует, не пересоздавайте его и не меняйте `key`: это
повредит уже сохранённые Story-профили. Проверьте владельца и режим:

```bash
sudo stat -c '%U:%G %a %n' /etc/telegram-journal/story.json
```

Ожидается `root:root 600`.

### 3.2. Публичный age-получатель

Нужен существующий публичный `age1...` получатель, соответствующий приватному
ключу владельца. Приватный ключ не загружается на сервер и не печатается.
Публичный ключ можно сохранить в локальном файле вне репозитория; в командах
он передаётся только как аргумент установщика.

### 3.3. Тестовые аккаунты

- **A** — без 2FA, может публиковать story; используется для успешного QR
  Login и Story Insights.
- **B** — с включённой 2FA; используется только для безопасного отказа.
- **C** — без 2FA; зритель story A.

Личный чат с production-ботом должен быть открыт у A и B. Первый `/start`
создаёт отдельный профиль; production-владелец и его данные не заменяются.
Пароли, коды, QR и сессии не отправляются в чат и не сохраняются в отчётах.

## 4. Установка

Все команды ниже выполняет владелец в своём терминале на VPS. Агент не
запрашивает sudo-пароль и не меняет sudoers/SSH.

### 4.0. Загрузить и разложить комплект

Локальный каталог `dist/2.5.5.1` — это review-комплект; внутри лежит
`source.zip` с точным исходным деревом. Загрузите содержимое каталога целиком
(scp/WinSCP) в `/tmp/rc2551-review` пользователем `journaladmin`. Секреты в
загрузку не входят.

На VPS разложите **новые** каталоги. Если хотя бы один уже существует,
остановитесь и проверьте его происхождение, не перезаписывайте:

```bash
set -euo pipefail
review=/opt/telegram-journal-releases/2.5.5.1-review
stage=/opt/telegram-journal-releases/2.5.5.1
sudo test ! -e "$review"
sudo test ! -e "$stage"
sudo install -d -m 0755 -o root -g root "$review" "$stage"
sudo cp -a /tmp/rc2551-review/. "$review"/
sudo /usr/bin/python3 -m zipfile -e "$review/source.zip" "$stage"/
sudo chown -R root:root "$review" "$stage"
sudo find "$review" "$stage" -type d -exec chmod 755 {} +
sudo find "$review" "$stage" -type f -exec chmod 644 {} +
sudo rm -rf /tmp/rc2551-review
```

`stage` обязан побайтно совпадать с `source.zip` — это проверяет установщик до
backup. `review` — только kit для `verify_kit.py`; код из него не запускается.
Установщик отклонит symlink, файл не root и каталог с записью для group/other.

### 4.1. Проверить комплект и stage

```bash
cd /opt/telegram-journal-releases/2.5.5.1-review
python3 verify_kit.py
sha256sum --strict -c SHA256SUMS
```

`verify_kit.py` до Live QA обязан показывать `NO_GO` и честные
`NOT_VERIFIED`. Если он показывает `PASS` для непроведённых gates, установку
не начинать.

### 4.2. Создать policy

Подставьте будущие сроки в Unix time. Пример на 6 часов Live QA и 2 часа
запаса:

```bash
sudo /usr/bin/python3 - <<'PY'
import hashlib, json, os, time
from pathlib import Path
bundle = Path("/opt/telegram-journal-releases/2.5.5.1-review")
evidence_raw = (bundle / "evidence.json").read_bytes()
e = json.loads(evidence_raw)
now = int(time.time())
deadline = now + 6 * 3600
expires = deadline + 2 * 3600
pending = ["qr_login", "qr_login_2fa", "account_isolation", "qr_expiration",
           "authorization_cancellation", "authorization_revocation",
           "restart_recovery", "story_live", "story_delivery", "emoji_clients"]
p = {
    "format": 1,
    "release_version": "2.5.5.1 RC",
    "baseline": e["baseline"],
    "commit": e["commit"],
    "manifest_sha256": e["manifest_sha256"],
    "evidence_sha256": hashlib.sha256(evidence_raw).hexdigest(),
    "status": "CONTROLLED_INSTALL_2551",
    "mode": "install_then_live_qa",
    "story_enabled": True,
    "story_scope": "qr_no_2fa_only",
    "memory_gate": "PASS",
    "linux_qa": "PASS",
    "deferred_noncritical": ["digest_quality", "voice_quality"],
    "pending_live_qa": pending,
    "live_qa_deadline": deadline,
    "expires_at": expires,
    "rollback_on_failure": True,
    "no_announcement": True,
    "owner_approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
    "note": "Владелец разрешил контролируемую установку с последующим Live QA; при провале — откат."
}
path = Path("/etc/telegram-journal/release-2551-controlled-approval.json")
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as output:
    json.dump(p, output, ensure_ascii=False, indent=2)
print(path)
print("live_qa_deadline", deadline)
print("expires_at", expires)
PY
```

Проверьте, что policy принадлежит root и режим 0600:

```bash
sudo stat -c '%U:%G %a %n' /etc/telegram-journal/release-2551-controlled-approval.json
```

### 4.3. Запустить установку

```bash
read -r -p 'Публичный age1-получатель: ' AGE_RECIPIENT
sudo /bin/bash /opt/telegram-journal-releases/2.5.5.1/ops/install_2551.sh \
  install-controlled "${AGE_RECIPIENT:?нужен публичный age1-получатель}"
```

Сохраните из вывода:

- `RC2551_ROLLBACK_DIR=...`;
- `RC2551_BACKUP=...`;
- `RC2551_CONTROLLED_PENDING=...`.

Успешный результат — только `RC2551_CONTROLLED_INSTALLED`. Строка
`RC2551_DEPLOYED` или `DEPLOYMENT_VERIFIED` на этом шаге означала бы ошибку
режима и требует немедленной остановки и проверки.

### 4.4. Проверить Health/Recovery

```bash
systemctl show telegram-journal.service --no-pager \
  -p Description -p ActiveState -p SubState -p NRestarts -p MainPID
sudo /usr/bin/python3 -I /opt/telegram-journal/app/ops/check_health.py \
  /opt/telegram-journal/app/.journal-health.json
sudo cat /opt/telegram-journal/app/.journal-health.json
```

Ожидается `active/running`, `NRestarts=0`, Health `HEALTHY/READY`, пустые
`reasons`, `story_insights.enabled=true`, `story_insights.running=true`.
Если это не так — немедленный откат по разделу 6, Live QA не начинать.

## 5. Live QA

Проходить [LIVE_QA_2551.md](LIVE_QA_2551.md) на точном установленном SHA.
Проверки выполняются на production-боте и реальных аккаунтах A/B/C; отдельный
бот не нужен. Фиксируются только булевы результаты и агрегаты, без ID, имён,
QR, текстов сообщений и содержимого переписки.

До завершения окна `live_qa_deadline` запрещено:

- создавать `DEPLOYMENT_VERIFIED`;
- объявлять `READY_TO_DEPLOY` или `DEPLOYMENT_VERIFIED`;
- отправлять массовое объявление;
- переносить `PASS` из предыдущего коммита.

Если проверка не проведена, она остаётся `NOT_VERIFIED`.

## 6. Откат

Откат обязателен при любом `FAIL`, отсутствии результата к дедлайну, ошибке
Health/Recovery, подозрении на cross-profile mixup или изменении настроек
безопасности аккаунта. Перед плановым откатом отзовите Story-сеансы в
Telegram → **Настройки → Устройства**.

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.5.5.1/ops/install_2551.sh \
  rollback "${RC2551_ROLLBACK_DIR:?каталог этой установки}"
systemctl show telegram-journal.service --no-pager \
  -p Description -p ActiveState -p SubState -p NRestarts
```

После отката проверьте Health/Recovery, `installed.json` (снова 2.5.5 RC) и
«Устройства». Новые базы не перетираются старым снимком. Если откат заблокирован
неоднозначной доставкой, не обходите защиту: зафиксируйте `BLOCKED` и
разбирайтесь по `ROLLBACK.md`.

Откат работает и до финального receipt, и после него: установщик принимает
`installed.json` как на baseline, так и на новый SHA, а затем обязательно
сверяет байты приложения с manifest из каталога отката. После успешного
`restore` ожидающий маркер переименовывается в `controlled.rolled-back.json`.

## 7. Завершение после успешного Live QA

1. Агент обновляет `evidence.json`, `review.json` и `SHA256SUMS` только по
   фактическим результатам, пересобирает kit и повторно проверяет его.
   `verify_kit.py` из pre-Live-QA комплекта для финального комплекта не
   переиспользуется: он намеренно требует `NO_GO` и `NOT_VERIFIED`.
2. Владелец загружает финальный `evidence.json`/`review.json`/`SHA256SUMS`/
   `verify_kit.py` в review-каталог и проверяет kit. Если в финальном
   `evidence.json` все обязательные gates уже `PASS`, `verify_kit.py` должен
   требовать `READY_TO_DEPLOY` и не должен принимать старые `NOT_VERIFIED`.
3. Только после этого создаётся подписанное событие `DEPLOYMENT_VERIFIED`.
   Коммит берётся из финального `evidence.json`, а не вписывается в документ
   вручную: документ входит в тот же коммит и не может содержать собственный
   SHA:

```bash
RC2551_COMMIT=$(/usr/bin/python3 -I -c \
  'import json,sys; print(json.load(open(sys.argv[1]))["commit"])' \
  /opt/telegram-journal-releases/2.5.5.1-review/evidence.json)
sudo /opt/journal-runtime-2.5.5.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.5.1/ops/deployment_receipt_2511.py \
  --app /opt/telegram-journal/app \
  --backup "${RC2551_BACKUP:?путь backup}" \
  --commit "${RC2551_COMMIT:?точный SHA из evidence}" \
  --previous-version '2.5.5 RC' --environment production --no-announcement
```

4. Проверить `installed.json`, новый `event-*.json` и Health/Recovery.
5. Переименовать ожидающий маркер, чтобы состояние было однозначным:

```bash
sudo mv "${RC2551_ROLLBACK_DIR:?}/controlled.json" \
  "${RC2551_ROLLBACK_DIR}/controlled.finalized.json"
```

6. Зафиксировать `DEPLOYMENT_VERIFIED` только после успешного события.

## 8. Ограничения

- Обычный `install` без всех gates `PASS` остаётся запрещён.
- Контролируемый режим не делает не проведённую проверку `PASS`.
- Автоматическое объявление не отправляется.
- Production не изменяется до отдельного подтверждения владельца.
- Секреты, QR, сессии, ID и тексты сообщений не публикуются.
