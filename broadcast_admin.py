"""Нативная административная панель рассылок; только личный чат администратора."""
from datetime import datetime, timezone
from html import escape
import re
import time

from broadcast_audience import CATEGORIES
from release_announcements import MODES, generate, load_notes

STATE_LABELS = {"DRAFT": "Черновик", "RUNNING": "Отправляется", "SCHEDULED": "Запланирована",
                "PAUSED": "Пауза", "CANCELLED": "Отменена", "COMPLETED": "Завершена",
                "PARTIAL": "Завершена с ошибками", "FAILED": "Ошибка",
                "COMPLETED_WITH_ZERO_RECIPIENTS": "Нет подходящих получателей"}


def menu_button(owner, label, page, offset=0):
    return {"text": label, "callback_data": f"jbm:{owner}:{page}:{offset}"}


def campaign_button(owner, label, campaign, action):
    data = f"jbc:{owner}:{campaign['id']}:{campaign['revision']}:{action}"
    if len(data.encode()) > 64:
        raise ValueError("Слишком длинный идентификатор действия")
    return {"text": label, "callback_data": data}


def campaign_keyboard(manager, campaign, owner):
    button = lambda label, action: campaign_button(owner, label, campaign, action)
    state = campaign["state"]
    rows = []
    if state == "DRAFT":
        if campaign.get("payload"):
            rows += [[button("✅ Подтвердить", "confirm"), button("✏️ Редактировать", "edit")],
                     [button("🕓 Запланировать", "schedule"), button("🔄 Аудитория", "refresh")],
                     [button("🔗 URL-кнопка", "button")]]
        if campaign.get("generated"):
            rows += [[button("Кратко", "compact"), button("Стандарт", "standard"), button("Подробно", "detailed")]]
    elif state in ("RUNNING", "SCHEDULED"):
        rows += [[button("⏸ Пауза", "pause"), button("🔄 Прогресс", "status")]]
    elif state == "PAUSED":
        rows += [[button("▶️ Продолжить", "resume"), button("🔄 Прогресс", "status")]]
    if state in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "COMPLETED_WITH_ZERO_RECIPIENTS") and campaign.get("payload"):
        rows += [[button("Повторить вручную…", "resend")]]
    if state not in STATE_LABELS or state in ("DRAFT", "RUNNING", "SCHEDULED", "PAUSED"):
        rows += [[button("✖️ Отменить", "cancel")]]
    rows += [[menu_button(owner, "‹ Рассылки", "home")]]
    return rows


def settings(manager):
    value = manager.store.get("jb_admin_settings")
    value = value if isinstance(value, dict) else {}
    return {"automatic_announcements": value.get("automatic_announcements", True) is True,
            "announcement_mode": value.get("announcement_mode", "standard") if value.get("announcement_mode", "standard") in MODES else "standard",
            "revision": value.get("revision", 0)}


async def card(manager, owner, text, keyboard):
    await manager.enqueue(owner, "sendMessage", {"text": text, "parse_mode": "HTML",
                           "reply_markup": {"inline_keyboard": keyboard}})


async def home(manager, owner):
    manager.admin(owner)
    button = lambda label, page: menu_button(owner, label, page)
    await card(manager, owner, "<b>📢 Рассылки</b>\nСоздавай объявления, проверяй аудиторию и управляй отправкой.",
        [[button("➕ Создать", "create"), button("🚀 Обновление", "update")],
         [button("▶️ Активные", "active"), button("🕓 Запланированные", "scheduled")],
         [button("🗂 История", "history"), button("📊 Статистика", "stats")],
         [button("👥 Аудитория", "audience"), button("⚙️ Настройки", "settings")]])


async def audience(manager, owner, refresh=False):
    manager.admin(owner)
    data = await manager.audience.snapshot("updates", refresh=refresh)
    labels = {"NO_ACTIVE_CONNECTION": "Без подключения", "NOTIFICATION_DISABLED": "Отключили категорию",
              "BOT_BLOCKED": "Бот заблокирован", "PRIVATE_CHAT_UNAVAILABLE": "Личный чат недоступен",
              "PLATFORM_RESTRICTED": "Ограничены платформой", "PROFILE_INCOMPLETE": "Неполные профили",
              "DELIVERY_UNKNOWN": "Доставка неизвестна"}
    lines = ["<b>👥 Аудитория · Обновления</b>", f"Профилей: {data['profiles']}",
             f"С активным подключением: {data['active_profiles']}", f"Подключений: {data['connections']}",
             f"📨 Подходят: {data['eligible']}"]
    lines += [f"{labels[k]}: {v}" for k, v in data["excluded"].items() if v]
    await card(manager, owner, "\n".join(lines), [[menu_button(owner, "🔄 Проверить подключения", "refresh")],
                                                [menu_button(owner, "‹ Рассылки", "home")]])


async def detail(manager, owner, ident):
    campaign = manager.get(owner, ident)
    stats = manager.stats(owner, ident)
    counts = stats["counts"]
    lines = ["<b>📢 Кампания " + ident + "</b>", escape(STATE_LABELS.get(campaign["state"], campaign["state"])),
             "Категория: " + CATEGORIES[campaign["category"]], f"Получателей: {stats['total']}",
             f"📨 Принято Telegram API: {counts.get('API_ACCEPTED', 0)}",
             f"Ожидают: {counts.get('PENDING', 0) + counts.get('RETRY', 0)}",
             f"⚠️ Ошибок: {counts.get('FAILED', 0)} · неопределённых: {counts.get('UNKNOWN_DELIVERY', 0)}",
             f"Пропущено: {counts.get('SKIPPED', 0)} · попыток: {stats['attempts']}",
             f"Повторов: {stats['retries']}",
             f"⏱ {stats['seconds']:.0f} с", "API_ACCEPTED означает принятие API, не прочтение."]
    if stats["errors"]:
        lines.append("Причины: " + ", ".join(escape(k) + ": " + str(v) for k, v in sorted(stats["errors"].items())))
    if stats["http_codes"]:
        lines.append("HTTP: " + ", ".join(str(k) + ": " + str(v) for k, v in sorted(stats["http_codes"].items())))
    if campaign["due"]:
        lines.append("Срок: " + datetime.fromtimestamp(campaign["due"], timezone.utc).strftime("%d.%m.%Y %H:%M UTC"))
    await card(manager, owner, "\n".join(lines), campaign_keyboard(manager, campaign, owner))


async def listing(manager, owner, page, offset=0):
    manager.admin(owner)
    where = {"active": "state IN ('RUNNING','PAUSED')", "scheduled": "state='SCHEDULED'",
             "history": "state IN ('COMPLETED','PARTIAL','FAILED','CANCELLED','COMPLETED_WITH_ZERO_RECIPIENTS')",
             "stats": "1=1"}[page]
    rows = manager.db.execute("SELECT id,state FROM jb_campaigns WHERE " + where + " ORDER BY rowid DESC LIMIT 11 OFFSET ?", (offset,)).fetchall()
    keys = []
    visible = 0
    for ident, state in rows:
        try:
            campaign = manager.get(owner, ident)
        except PermissionError:
            continue
        if visible >= 10:
            break
        visible += 1
        keys.append([campaign_button(owner, ident + " · " + STATE_LABELS.get(state, state), campaign, "status")])
    nav = []
    if offset:
        nav.append(menu_button(owner, "‹ Назад", page, max(0, offset - 10)))
    if len(rows) > 10:
        nav.append(menu_button(owner, "Далее ›", page, offset + 10))
    if nav:
        keys.append(nav)
    keys.append([menu_button(owner, "‹ Рассылки", "home")])
    await card(manager, owner, "<b>🗂 Кампании</b>\n" + ("Выбери кампанию." if rows else "Здесь пока пусто."), keys)


async def show_settings(manager, owner):
    manager.admin(owner)
    value = settings(manager)
    revision = value["revision"]
    toggle = menu_button(owner, "Автообъявления: " + ("вкл" if value["automatic_announcements"] else "выкл"),
                         "auto0" if value["automatic_announcements"] else "auto1", revision)
    await card(manager, owner, "<b>⚙️ Настройки рассылок</b>\nРежим объявления: " + value["announcement_mode"]
               + "\nАвтообъявления создаются только после доверенного подтверждения установки.",
               [[toggle], [menu_button(owner, label, "mode" + mode, revision) for label, mode in
                  (("Кратко", "compact"), ("Стандарт", "standard"), ("Подробно", "detailed"))],
                [menu_button(owner, "‹ Рассылки", "home")]])


async def announce(manager, owner, version=None):
    notes = load_notes(version=version)
    mode = settings(manager)["announcement_mode"]
    campaign = manager.create(owner, "updates", version=notes["version"])
    campaign.update(method="sendMessage", payload=generate(notes, mode), generated=True, announcement_mode=mode)
    manager.save(campaign)
    await manager.preview(owner, campaign["id"])
    previous = manager.db.execute("SELECT data FROM jb_campaigns WHERE id<>? AND state<>'DRAFT'", (campaign["id"],))
    if any(manager.store.unpack(row[0]).get("version") == notes["version"] for row in previous):
        await manager.say(owner, "⚠️ Объявление этой версии уже запускалось. Новое подтверждение создаст повторную рассылку, включая получивших её ранее. Автоматическая кампания при этом не перезапускается.")


async def handle(manager, update):
    from journal_accounts import Accounts
    if not isinstance(update, dict):
        return False
    message = update.get("message") if isinstance(update.get("message"), dict) else {}
    query = update.get("callback_query") if isinstance(update.get("callback_query"), dict) else {}
    owner = Accounts.private_sender(message) if message else Accounts.callback_sender(query, manager.runtime.bot_id)
    text = message.get("text") if isinstance(message.get("text"), str) else ""
    data = query.get("data") if isinstance(query.get("data"), str) else ""
    commands = text.split()
    command = commands[0] if commands else ""
    mine = command in ("/broadcast_history", "/broadcast_audience", "/broadcast_diagnostics", "/broadcast_settings",
                       "/broadcast_pause", "/broadcast_resume", "/announce_update") or text == "/broadcast"
    mine = mine or data.startswith(("jbm:", "jbc:"))
    pending = manager.store.get("jb_admin_input", owner) if owner in manager.admins else None
    if pending and command == "/cancel":
        with manager.db:
            manager.store.forget("jb_admin_input", owner)
        await manager.say(owner, "Ввод отменён. Черновик сохранён.")
        return True
    if not mine and (not pending or text.startswith("/")):
        return False
    try:
        manager.admin(owner)
        if query:
            if data.startswith("jbm:"):
                match = re.fullmatch(r"jbm:(\d+):([a-z0-9]+):(\d{1,8})", data)
                if not match or int(match[1]) != owner:
                    raise ValueError("Кнопка принадлежит другому администратору")
                page, offset = match[2], int(match[3])
                if page == "home":
                    await home(manager, owner)
                elif page in ("active", "scheduled", "history", "stats"):
                    await listing(manager, owner, page, offset)
                elif page in ("audience", "refresh"):
                    await audience(manager, owner, page == "refresh")
                elif page == "settings":
                    await show_settings(manager, owner)
                elif page == "update":
                    await announce(manager, owner)
                elif page == "create":
                    await card(manager, owner, "<b>➕ Новая рассылка</b>\nВыбери категорию.",
                               [[menu_button(owner, title, "new" + key)] for key, title in CATEGORIES.items()])
                elif page.startswith("new") and page[3:] in CATEGORIES:
                    campaign = manager.create(owner, page[3:])
                    with manager.db:
                        manager.store.put(campaign["id"], "broadcast_input", owner, expires_at=int(time.time()) + 1800)
                    await manager.say(owner, "Отправь текст, фото, видео или документ. /cancel — отменить ввод.")
                elif page.startswith("mode") or page in ("auto0", "auto1"):
                    value = settings(manager)
                    if value["revision"] != offset:
                        raise ValueError("Настройки уже изменились. Открой их заново.")
                    if page.startswith("mode") and page[4:] in MODES:
                        value["announcement_mode"] = page[4:]
                    elif page in ("auto0", "auto1"):
                        value["automatic_announcements"] = page == "auto1"
                    else:
                        raise ValueError("Неизвестная настройка")
                    value["revision"] += 1
                    with manager.db:
                        manager.store.put(value, "jb_admin_settings")
                    await show_settings(manager, owner)
                else:
                    raise ValueError("Раздел недоступен")
            else:
                match = re.fullmatch(r"jbc:(\d+):([0-9a-f]{12}):(\d{1,10}):([a-z]+)", data)
                if not match or int(match[1]) != owner:
                    raise ValueError("Кнопка принадлежит другому администратору")
                ident, revision, action = match[2], int(match[3]), match[4]
                campaign = manager.get(owner, ident)
                if campaign["revision"] != revision:
                    raise ValueError("Кнопка устарела. Обнови карточку кампании.")
                if action == "confirm":
                    await manager.confirm(owner, ident, revision)
                    await detail(manager, owner, ident)
                elif action == "pause":
                    manager.pause(owner, ident, revision)
                    await detail(manager, owner, ident)
                elif action == "resume":
                    manager.resume(owner, ident, revision)
                    await detail(manager, owner, ident)
                elif action == "cancel":
                    manager.cancel(owner, ident, revision)
                    await detail(manager, owner, ident)
                elif action == "status":
                    await detail(manager, owner, ident)
                elif action == "resend":
                    if campaign["state"] not in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "COMPLETED_WITH_ZERO_RECIPIENTS") or not campaign.get("payload"):
                        raise ValueError("Повтор доступен только для завершённой кампании с содержимым")
                    await card(manager, owner, "⚠️ <b>Повторная рассылка</b>\nБудет создан новый ручной черновик для текущей аудитории. Получившие сообщение ранее могут получить его снова; неопределённая доставка также может дать дубль. Затем потребуются предпросмотр и отдельное подтверждение.",
                               [[campaign_button(owner, "Создать повторный черновик", campaign, "duplicate")],
                                [campaign_button(owner, "Назад", campaign, "status")]])
                elif action == "duplicate":
                    duplicate = manager.duplicate(owner, ident, revision)
                    await manager.preview(owner, duplicate["id"])
                elif action == "refresh":
                    await manager.audience.snapshot(campaign["category"], refresh=True)
                    await manager.preview(owner, ident)
                elif action in ("edit", "schedule", "button"):
                    if campaign["state"] != "DRAFT":
                        raise ValueError("Изменять можно только неотправленный черновик")
                    with manager.db:
                        if action == "edit":
                            manager.store.put(ident, "broadcast_input", owner, expires_at=int(time.time()) + 1800)
                        else:
                            manager.store.put({"id": ident, "mode": action, "revision": revision}, "jb_admin_input", owner, expires_at=int(time.time()) + 1800)
                    await manager.say(owner, {"edit": "Отправь новое содержимое.", "schedule": "Введи дату и время (МСК), например завтра в 15:00.", "button": "Введи подпись | https://адрес"}[action])
                elif action in MODES and campaign.get("generated") and campaign["state"] == "DRAFT":
                    campaign.update(payload=generate(load_notes(version=campaign["version"]), action), announcement_mode=action,
                                    revision=revision + 1)
                    campaign.pop("previewed", None)
                    manager.save(campaign)
                    await manager.preview(owner, ident)
                else:
                    raise ValueError("Действие недоступно")
        elif command == "/announce_update":
            await announce(manager, owner, " ".join(commands[1:]) or None)
        elif command == "/broadcast":
            await home(manager, owner)
        elif command in ("/broadcast_pause", "/broadcast_resume"):
            if len(commands) != 2:
                raise ValueError("Укажи ID кампании")
            getattr(manager, "pause" if command.endswith("pause") else "resume")(owner, commands[1])
            await detail(manager, owner, commands[1])
        elif command == "/broadcast_history":
            await listing(manager, owner, "history")
        elif command in ("/broadcast_audience", "/broadcast_diagnostics"):
            await detail(manager, owner, commands[1]) if len(commands) > 1 else await audience(manager, owner)
        elif command == "/broadcast_settings":
            await show_settings(manager, owner)
        elif pending:
            campaign = manager.get(owner, pending["id"])
            if campaign["state"] != "DRAFT" or campaign["revision"] != pending["revision"]:
                raise ValueError("Черновик изменился. Открой его заново.")
            if pending["mode"] == "schedule":
                from journal_nlp import temporal
                value = temporal(text, int(time.time()), "Europe/Moscow")
                if not value.due or value.precision not in ("exact", "deadline"):
                    raise ValueError("Нужна однозначная дата и время")
                manager.schedule(owner, pending["id"], value.due)
            else:
                label, url = text.split("|", 1)
                manager.add_button(owner, pending["id"], label.strip(), url.strip())
            with manager.db:
                manager.store.forget("jb_admin_input", owner)
            await manager.preview(owner, pending["id"])
    except (ValueError, PermissionError, OSError) as exc:
        if owner:
            await manager.say(owner, str(exc) if not isinstance(exc, OSError) else "Release Notes недоступны. Проверь сборку релиза.")
    finally:
        if query and isinstance(query.get("id"), str):
            try:
                await manager.runtime.api.call("answerCallbackQuery", callback_query_id=query["id"])
            except manager.runtime.bot.ApiError as error:
                if error.code==401:raise
                manager.runtime.metrics.count('callback_expired')
    return True
