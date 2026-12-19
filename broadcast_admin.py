"""Нативная административная панель рассылок; только личный чат администратора."""
from datetime import datetime
from html import escape
import re
import time
from zoneinfo import ZoneInfo

from broadcast_audience import CATEGORIES
from journal_broadcast import attach_post_views
from release_announcements import MODES, build_announcement_views, load_notes

STATE_LABELS = {"DRAFT": "Черновик", "RUNNING": "Отправляется", "SCHEDULED": "Запланирована",
                "PAUSED": "Пауза", "CANCELLED": "Отменена", "COMPLETED": "Завершена",
                "PARTIAL": "Завершена с ошибками", "FAILED": "Ошибка",
                "COMPLETED_WITH_ZERO_RECIPIENTS": "Нет подходящих получателей"}
STATE_GLYPHS = {"DRAFT": "✏️", "RUNNING": "▶️", "SCHEDULED": "🕓", "PAUSED": "⏸",
                "CANCELLED": "✖️", "COMPLETED": "✅", "PARTIAL": "⚠️",
                "FAILED": "❌", "COMPLETED_WITH_ZERO_RECIPIENTS": "○"}
MODE_LABELS = {"compact": "Кратко", "standard": "Стандарт", "detailed": "Подробно"}
EXCLUSION_LABELS = {"NO_ACTIVE_CONNECTION": "Без активного подключения", "NOTIFICATION_DISABLED": "Отключили категорию",
                    "BOT_BLOCKED": "Бот заблокирован", "PRIVATE_CHAT_UNAVAILABLE": "Личный чат недоступен",
                    "PLATFORM_RESTRICTED": "Ограничены платформой", "PROFILE_INCOMPLETE": "Неполные профили",
                    "DELIVERY_UNKNOWN": "Доставка неизвестна"}
SECTION_META = {"active": ("▶️", "Активные кампании", "forward"),
                "scheduled": ("🕓", "Запланированные", "calendar"),
                "history": ("🗂", "История рассылок", "history"),
                "stats": ("📊", "Все кампании", "statistics")}


def _format_moscow(stamp):
    return datetime.fromtimestamp(stamp, ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")


def menu_button(owner, label, page, offset=0):
    return {"text": label, "callback_data": f"jbm:{owner}:{page}:{offset}"}


def campaign_button(owner, label, campaign, action):
    data = f"jbc:{owner}:{campaign['id']}:{campaign['revision']}:{action}"
    if len(data.encode()) > 64:
        raise ValueError("Слишком длинный идентификатор действия")
    return {"text": label, "callback_data": data}


def campaign_keyboard(manager, campaign, owner, *, preview_view=None):
    button = lambda label, action: campaign_button(owner, label, campaign, action)
    state = campaign["state"]
    mode = campaign.get("announcement_mode")
    due = campaign.get("due") or 0
    rows = []
    if state == "DRAFT":
        if preview_view in ("short", "full") and campaign.get("post_views"):
            rows += [[button("↑ Свернуть" if preview_view == "full" else "↓ Подробнее",
                             "collapse" if preview_view == "full" else "expand")]]
        if campaign.get("generated"):
            rows += [[button(("✓ " if item == mode else "○ ") + MODE_LABELS[item], item)
                      for item in ("compact", "standard", "detailed")]]
        if campaign.get("payload"):
            confirm_label = "✅ Запланировать отправку" if due > time.time() else "✅ Подтвердить отправку"
            rows += [[button(confirm_label, "confirm")],
                     [button("✏️ Изменить текст", "edit"), button("🔗 URL-кнопка", "button")],
                     [button("🕓 Расписание", "schedule"), button("🔄 Аудитория", "refresh")]]
    elif state in ("RUNNING", "SCHEDULED"):
        rows += [[button("⏸ Пауза", "pause"), button("🔄 Обновить", "status")]]
    elif state == "PAUSED":
        rows += [[button("▶️ Продолжить", "resume"), button("🔄 Обновить", "status")]]
    if state in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "COMPLETED_WITH_ZERO_RECIPIENTS") and campaign.get("payload"):
        rows += [[button("🔄 Повторить рассылку", "resend")]]
    if state not in STATE_LABELS or state in ("DRAFT", "RUNNING", "SCHEDULED", "PAUSED"):
        rows += [[button("✖️ Отменить", "cancel"), menu_button(owner, "‹ Назад", "home")]]
    else:
        rows += [[menu_button(owner, "‹ Назад", "home")]]
    return rows


def settings(manager):
    value = manager.store.get("jb_admin_settings")
    value = value if isinstance(value, dict) else {}
    return {"automatic_announcements": value.get("automatic_announcements", True) is True,
            "announcement_mode": value.get("announcement_mode", "standard") if value.get("announcement_mode", "standard") in MODES else "standard",
            "revision": value.get("revision", 0)}


async def card(manager, owner, text, keyboard, *, message_id=None, icon="broadcast"):
    payload = {"text": text, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
               "reply_markup": {"inline_keyboard": keyboard}, "_journal_icon": icon}
    if type(message_id) is int:
        payload["message_id"] = message_id
        await manager.enqueue(owner, "editMessageText", payload)
        return
    await manager.enqueue(owner, "sendMessage", payload)


async def home(manager, owner, *, message_id=None):
    manager.admin(owner)
    counts = dict(manager.db.execute("SELECT state,count(*) FROM jb_campaigns JOIN jb_owners ON id=campaign WHERE admin IN (0,?) GROUP BY state",(owner,)))
    active = counts.get("RUNNING", 0) + counts.get("PAUSED", 0)
    scheduled = counts.get("SCHEDULED", 0)
    drafts = counts.get("DRAFT", 0)
    done = sum(counts.get(item, 0) for item in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "COMPLETED_WITH_ZERO_RECIPIENTS"))
    cfg = settings(manager)
    auto_state = "вкл" if cfg["automatic_announcements"] else "выкл"
    mode_label = MODE_LABELS[cfg["announcement_mode"]]
    text = "\n".join([
        "📢 <b>Рассылки</b>",
        "<i>Управление объявлениями, обновлениями и аудиторией</i>",
        "",
        "<blockquote><b>Сводка</b>",
        f"Активных: <b>{active}</b> · Запланировано: <b>{scheduled}</b>",
        f"Черновиков: <b>{drafts}</b> · В истории: <b>{done}</b>",
        f"Автообъявления: <b>{auto_state}</b> · {mode_label}</blockquote>",
    ])
    button = lambda label, page: menu_button(owner, label, page)
    await card(manager, owner, text,
        [[button("➕ Создать", "create"), button("🚀 Обновление", "update")],
         [button("▶️ Активные", "active"), button("🕓 Запланированные", "scheduled")],
         [button("🗂 История", "history"), button("📊 Статистика", "stats")],
         [button("👥 Аудитория", "audience"), button("⚙️ Настройки", "settings")]],
        message_id=message_id, icon="broadcast")


async def audience(manager, owner, refresh=False, *, message_id=None):
    manager.admin(owner)
    data = await manager.audience.snapshot("updates", refresh=refresh)
    blocks = [
        "👥 <b>Аудитория</b> · Обновления",
        "",
        "\n".join([
            "<blockquote><b>Охват</b>",
            f"Подходят сейчас: <b>{data['eligible']}</b>",
            f"Профилей: {data['profiles']} · активных: {data['active_profiles']}",
            f"Подключений: {data['connections']}</blockquote>",
        ]),
    ]
    excluded = [f"• {EXCLUSION_LABELS[k]}: {v}" for k, v in data["excluded"].items() if v]
    if excluded:
        blocks += ["", "<blockquote><b>Исключены</b>\n" + "\n".join(excluded) + "</blockquote>"]
    await card(manager, owner, "\n".join(blocks),
               [[menu_button(owner, "🔄 Проверить подключения", "refresh")],
                [menu_button(owner, "‹ Назад", "home")]],
               message_id=message_id, icon="contacts")


async def detail(manager, owner, ident, *, message_id=None):
    campaign = manager.get(owner, ident)
    stats = manager.stats(owner, ident)
    counts = stats["counts"]
    state_label = escape(STATE_LABELS.get(campaign["state"], campaign["state"]))
    subtitle = f"<b>{state_label}</b> · {CATEGORIES[campaign['category']]}"
    if campaign.get("version"):
        subtitle += " · " + escape(campaign["version"])
    blocks = [f"📢 <b>Кампания</b> · <code>{ident}</code>", subtitle]
    if campaign["due"]:
        blocks.append("🕓 Срок: <b>" + _format_moscow(campaign["due"]) + "</b>")
    blocks += [
        "",
        "\n".join([
            "<blockquote><b>Доставка</b>",
            f"Получателей: <b>{stats['total']}</b> · принято API: <b>{counts.get('API_ACCEPTED', 0)}</b>",
            f"В очереди: {counts.get('PENDING', 0) + counts.get('RETRY', 0)} · пропущено: {counts.get('SKIPPED', 0)}",
            f"Ошибок: {counts.get('FAILED', 0)} · неопределённых: {counts.get('UNKNOWN_DELIVERY', 0)}",
            f"Попыток: {stats['attempts']} · повторов: {stats['retries']} · {stats['seconds']:.0f} с</blockquote>",
        ]),
    ]
    rate="нет данных" if stats["rate"] is None else f"{stats['rate']:.1f}%"
    processed=sum(v for k,v in counts.items() if k not in ("PENDING","RETRY","SENDING","QUEUED"))
    audience=stats['audience']
    blocks.extend(["",f"Профилей {audience.get('profiles','—')} · доступно {audience.get('eligible','—')} · запланировано {stats['total']}",
        f"Блокировка подтверждена Telegram у {stats['errors'].get('bot_blocked',0)} получателей",
        f"Обработано {processed} из {stats['total']} · принято API {counts.get('API_ACCEPTED',0)}",
        f"Уникальных раскрытий {stats['unique']} · доля {rate}",
        f"Всего раскрытий {stats['expanded']} · повторных {stats['repeat']} · сворачиваний {stats['collapsed']}"])
    diag = []
    if stats["errors"]:
        diag.append("• Причины: " + ", ".join(escape(k) + ": " + str(v) for k, v in sorted(stats["errors"].items())))
    if stats["http_codes"]:
        diag.append("• HTTP: " + ", ".join(str(k) + ": " + str(v) for k, v in sorted(stats["http_codes"].items())))
    if diag:
        blocks += ["", "<blockquote><b>Диагностика</b>\n" + "\n".join(diag) + "</blockquote>"]
    blocks += ["", "<i>API_ACCEPTED означает принятие Telegram API, не прочтение.</i>"]
    await card(manager, owner, "\n".join(blocks), campaign_keyboard(manager, campaign, owner),
               message_id=message_id, icon="broadcast")


async def listing(manager, owner, page, offset=0, *, message_id=None):
    manager.admin(owner)
    where = {"active": "state IN ('RUNNING','PAUSED')", "scheduled": "state='SCHEDULED'",
             "history": "state IN ('COMPLETED','PARTIAL','FAILED','CANCELLED','COMPLETED_WITH_ZERO_RECIPIENTS')",
             "stats": "1=1"}[page]
    raw_rows = manager.db.execute("SELECT id,state FROM jb_campaigns WHERE " + where + " ORDER BY rowid DESC").fetchall()
    visible = []
    for ident, state in raw_rows:
        try:
            campaign = manager.get(owner, ident)
        except PermissionError:
            continue
        visible.append((ident, state, campaign))
    total = len(visible)
    page_rows = visible[offset:offset + 10]
    has_next = total > offset + 10
    keys = []
    for ident, state, campaign in page_rows:
        prefix = STATE_GLYPHS.get(state, "•")
        keys.append([campaign_button(owner, f"{prefix} {ident} · {STATE_LABELS.get(state, state)}", campaign, "status")])
    nav = []
    if offset:
        nav.append(menu_button(owner, "‹ Назад", page, max(0, offset - 10)))
    if has_next:
        nav.append(menu_button(owner, "Далее ›", page, offset + 10))
    if nav:
        keys.append(nav)
    keys.append([menu_button(owner, "‹ Назад", "home")])
    glyph, title, icon = SECTION_META[page]
    if page_rows:
        header = f"{glyph} <b>{title}</b> · {total}"
        if offset or has_next:
            header += f" · стр. {offset // 10 + 1}"
        text = header + "\n<i>Выбери кампанию, чтобы открыть статус и действия.</i>"
    else:
        text = f"{glyph} <b>{title}</b>\n\n<blockquote>Здесь пока пусто.</blockquote>"
    await card(manager, owner, text, keys, message_id=message_id, icon=icon)


async def show_settings(manager, owner, *, message_id=None):
    manager.admin(owner)
    value = settings(manager)
    revision = value["revision"]
    auto = value["automatic_announcements"]
    mode = value["announcement_mode"]
    toggle = menu_button(owner, ("✓ " if auto else "○ ") + "Автообъявления: " + ("вкл" if auto else "выкл"),
                         "auto0" if auto else "auto1", revision)
    text = "\n".join([
        "⚙️ <b>Настройки рассылок</b>",
        "",
        "<blockquote><b>Текущие параметры</b>",
        "Автообъявления: <b>" + ("Включены" if auto else "Выключены") + "</b>",
        "Формат по умолчанию: <b>" + MODE_LABELS[mode] + "</b></blockquote>",
        "",
        "<i>Автообъявления создаются только после доверенного подтверждения установки.</i>",
    ])
    await card(manager, owner, text,
               [[toggle], [menu_button(owner, ("✓ " if item == mode else "○ ") + MODE_LABELS[item], "mode" + item, revision)
                           for item in ("compact", "standard", "detailed")],
                [menu_button(owner, "‹ Назад", "home")]],
               message_id=message_id, icon="settings")


def _clear_pending_input(manager, owner, *, cancel_empty_draft=False):
    pending_content = manager.store.get("broadcast_input", owner)
    ident = pending_content["id"] if isinstance(pending_content, dict) else pending_content
    with manager.db:
        manager.store.forget("jb_admin_input", owner)
        if pending_content:
            manager.store.forget("broadcast_input", owner)
    if cancel_empty_draft and isinstance(ident, str):
        try:
            draft = manager.get(owner, ident)
        except ValueError:
            draft = None
        if draft and draft["state"] == "DRAFT" and not draft.get("payload"):
            manager.cancel(owner, ident)


async def announce(manager, owner, version=None, *, message_id=None):
    notes = load_notes(version=version)
    mode = settings(manager)["announcement_mode"]
    campaign = manager.create(owner, "updates", version=notes["version"])
    short_payload, full_payload = build_announcement_views(notes, mode)
    initial = "full" if mode == "detailed" and full_payload is not None else "short"
    payload, post_views = attach_post_views(campaign["id"], short_payload, full_payload, initial=initial)
    campaign.update(method="sendMessage", payload=payload, generated=True, announcement_mode=mode)
    if post_views:
        campaign["post_views"] = post_views
    manager.save(campaign)
    previous = manager.db.execute("SELECT data FROM jb_campaigns WHERE id<>? AND state<>'DRAFT'", (campaign["id"],))
    warn = ("Объявление этой версии уже запускалось. Новое подтверждение создаст повторную рассылку, "
            "включая получивших её ранее. Автоматическая кампания при этом не перезапускается."
            if any(manager.store.unpack(row[0]).get("version") == notes["version"] for row in previous) else None)
    if type(message_id) is int:
        await manager.preview(owner, campaign["id"], message_id=message_id, notice=warn)
        return
    await manager.preview(owner, campaign["id"])
    if warn:
        await manager.say(owner, "⚠️ " + warn)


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
        if type(pending.get("message_id")) is int:
            await manager.preview(owner, pending["id"], message_id=pending["message_id"])
        else:
            await manager.say(owner, "Ввод отменён. Черновик сохранён.")
        return True
    if not mine and (not pending or text.startswith("/")):
        return False
    try:
        manager.admin(owner)
        if query:
            msg_id = (query.get("message") or {}).get("message_id")
            if data.startswith("jbm:"):
                match = re.fullmatch(r"jbm:(\d+):([a-z0-9]+):(\d{1,8})", data)
                if not match or int(match[1]) != owner:
                    raise ValueError("Кнопка принадлежит другому администратору")
                page, offset = match[2], int(match[3])
                if page in ("home", "active", "scheduled", "history", "stats", "audience", "refresh", "settings", "update", "create"):
                    _clear_pending_input(manager, owner, cancel_empty_draft=True)
                if page == "home":
                    await home(manager, owner, message_id=msg_id)
                elif page in ("active", "scheduled", "history", "stats"):
                    await listing(manager, owner, page, offset, message_id=msg_id)
                elif page in ("audience", "refresh"):
                    await audience(manager, owner, page == "refresh", message_id=msg_id)
                elif page == "settings":
                    await show_settings(manager, owner, message_id=msg_id)
                elif page == "update":
                    await announce(manager, owner, message_id=msg_id)
                elif page == "create":
                    create_text = "\n".join([
                        "➕ <b>Новая рассылка</b>",
                        "",
                        "<blockquote>Выбери категорию получателей, чтобы подготовить черновик.</blockquote>",
                    ])
                    create_keys = [[menu_button(owner, title, "new" + key)] for key, title in CATEGORIES.items()]
                    create_keys.append([menu_button(owner, "‹ Назад", "home")])
                    await card(manager, owner, create_text, create_keys, message_id=msg_id, icon="update")
                elif page.startswith("new") and page[3:] in CATEGORIES:
                    _clear_pending_input(manager, owner, cancel_empty_draft=True)
                    campaign = manager.create(owner, page[3:])
                    saved_input = {"id": campaign["id"], "message_id": msg_id} if type(msg_id) is int else campaign["id"]
                    with manager.db:
                        manager.store.put(saved_input, "broadcast_input", owner, expires_at=int(time.time()) + 1800)
                    prompt_text = "\n".join([
                        f"✏️ <b>Черновик</b> · <code>{campaign['id']}</code>",
                        "Категория: " + CATEGORIES[page[3:]],
                        "",
                        "<blockquote>Отправь следующим сообщением текст, фото, видео или документ.</blockquote>",
                        "",
                        "<i>/cancel — отменить ввод.</i>",
                    ])
                    await card(manager, owner, prompt_text, [[menu_button(owner, "‹ Назад", "create")]],
                               message_id=msg_id, icon="edit")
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
                    await show_settings(manager, owner, message_id=msg_id)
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
                    _clear_pending_input(manager, owner)
                    await manager.confirm(owner, ident, revision)
                    await detail(manager, owner, ident, message_id=msg_id)
                elif action == "pause":
                    manager.pause(owner, ident, revision)
                    await detail(manager, owner, ident, message_id=msg_id)
                elif action == "resume":
                    manager.resume(owner, ident, revision)
                    await detail(manager, owner, ident, message_id=msg_id)
                elif action == "cancel":
                    _clear_pending_input(manager, owner)
                    manager.cancel(owner, ident, revision)
                    await detail(manager, owner, ident, message_id=msg_id)
                elif action == "status":
                    await detail(manager, owner, ident, message_id=msg_id)
                elif action == "back":
                    if campaign["state"] != "DRAFT":
                        raise ValueError("Действие недоступно")
                    _clear_pending_input(manager, owner)
                    await manager.preview(owner, ident, message_id=msg_id)
                elif action in ("expand", "collapse") and campaign["state"] == "DRAFT" and campaign.get("post_views"):
                    _clear_pending_input(manager, owner)
                    await manager.preview(owner, ident, message_id=msg_id,
                                          preview_view="full" if action == "expand" else "short")
                elif action == "resend":
                    if campaign["state"] not in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "COMPLETED_WITH_ZERO_RECIPIENTS") or not campaign.get("payload"):
                        raise ValueError("Повтор доступен только для завершённой кампании с содержимым")
                    resend_text = "\n".join([
                        f"⚠️ <b>Повторная рассылка</b> · <code>{ident}</code>",
                        "",
                        "<blockquote>Будет создан новый ручной черновик для текущей аудитории. Получившие сообщение ранее могут получить его снова; неопределённая доставка также может дать дубль.</blockquote>",
                        "",
                        "<i>После создания потребуются предпросмотр и отдельное подтверждение.</i>",
                    ])
                    await card(manager, owner, resend_text,
                               [[campaign_button(owner, "✅ Создать повторный черновик", campaign, "duplicate")],
                                [campaign_button(owner, "‹ Назад", campaign, "status")]],
                               message_id=msg_id, icon="warning")
                elif action == "duplicate":
                    duplicate = manager.duplicate(owner, ident, revision)
                    await manager.preview(owner, duplicate["id"], message_id=msg_id)
                elif action == "refresh":
                    _clear_pending_input(manager, owner)
                    await manager.audience.snapshot(campaign["category"], refresh=True)
                    await manager.preview(owner, ident, message_id=msg_id)
                elif action in ("edit", "schedule", "button"):
                    if campaign["state"] != "DRAFT":
                        raise ValueError("Изменять можно только неотправленный черновик")
                    with manager.db:
                        if action == "edit":
                            saved_input = {"id": ident, "message_id": msg_id} if type(msg_id) is int else ident
                            manager.store.put(saved_input, "broadcast_input", owner, expires_at=int(time.time()) + 1800)
                        else:
                            manager.store.put({"id": ident, "mode": action, "revision": revision, "message_id": msg_id},
                                              "jb_admin_input", owner, expires_at=int(time.time()) + 1800)
                    prompts = {
                        "edit": f"✏️ <b>Редактирование</b> · <code>{ident}</code>\n\n<blockquote>Отправь новое содержимое: текст, фото, видео или документ.</blockquote>\n\n<i>/cancel — отменить ввод.</i>",
                        "schedule": f"🕓 <b>Расписание</b> · <code>{ident}</code>\n\n<blockquote>Введи дату и время (МСК), например: <code>завтра в 15:00</code></blockquote>\n\n<i>/cancel — отменить ввод.</i>",
                        "button": f"🔗 <b>URL-кнопка</b> · <code>{ident}</code>\n\n<blockquote>Введи подпись и ссылку через черту:\n<code>Подробнее | https://example.org</code></blockquote>\n\n<i>/cancel — отменить ввод.</i>",
                    }
                    await card(manager, owner, prompts[action],
                               [[campaign_button(owner, "‹ Назад", campaign, "back")]],
                               message_id=msg_id,
                               icon={"edit": "edit", "schedule": "calendar", "button": "source"}[action])
                elif action in MODES and campaign.get("generated") and campaign["state"] == "DRAFT":
                    _clear_pending_input(manager, owner)
                    short_payload, full_payload = build_announcement_views(load_notes(version=campaign["version"]), action)
                    existing_urls = [
                        row for row in ((campaign.get("payload") or {}).get("reply_markup") or {}).get("inline_keyboard") or []
                        if not any(isinstance(b, dict) and str(b.get("callback_data", "")).startswith("jbp:") for b in row)
                    ]
                    if existing_urls:
                        for p in (short_payload, full_payload):
                            if p is not None:
                                p.setdefault("reply_markup", {})["inline_keyboard"] = [list(r) for r in existing_urls]
                    initial = "full" if action == "detailed" and full_payload is not None else "short"
                    payload, post_views = attach_post_views(ident, short_payload, full_payload, initial=initial)
                    campaign.update(payload=payload, announcement_mode=action, revision=revision + 1)
                    if post_views:
                        campaign["post_views"] = post_views
                    else:
                        campaign.pop("post_views", None)
                    campaign.pop("previewed", None)
                    manager.save(campaign)
                    await manager.preview(owner, ident, message_id=msg_id)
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
            target_mid = pending.get("message_id")
            with manager.db:
                manager.store.forget("jb_admin_input", owner)
            await manager.preview(owner, pending["id"], message_id=target_mid)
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
