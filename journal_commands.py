"""One public registry drives Telegram menus, help, syntax and dispatch."""

from dataclasses import dataclass
import asyncio
import re
from collections import OrderedDict


@dataclass(frozen=True)
class Command:
    name: str
    description: str
    handler: str
    syntax: str = ""
    category: str = "Информация"
    menu: bool = True
    access: str = "profile_owner"


COMMANDS = tuple(
    Command(*row)
    for row in (
        ("start", "Начать работу с Journal", "owner", "", "Информация"),
        ("connect", "Как подключить и проверить Journal", "owner"),
        ("stories", "Просмотры своих историй", "owner"),
        ("login", "Войти через Telegram", "owner"),
        ("stories_off", "Отозвать серверный сеанс", "owner"),
        ("help", "Справка по функциям", "owner", "", "Информация"),
        ("dialogs", "Обнаруженные диалоги", "archive", "", "Архив"),
        ("search", "Поиск и выбор диалога", "search", "[имя или @тег и запрос]", "Поиск"),
        ("search_status", "Состояние смыслового индекса", "search", "", "Поиск"),
        ("search_next", "Следующие результаты поиска", "search", "", "Поиск"),
        ("search_stop", "Закончить поиск", "search", "", "Поиск"),
        ("files", "Каталог сохранённых файлов", "search", "[ID_чата] [тип]", "Файлы"),
        ("files_chat", "Файлы выбранного диалога", "search", "", "Файлы"),
        ("files_next", "Следующая страница файлов", "search", "", "Файлы"),
        ("files_stop", "Закрыть каталог файлов", "search", "", "Файлы"),
        ("archive_status", "Состояние архива диалога", "archive", "ID_чата", "Архив"),
        (
            "archive_export",
            "Экспорт архива ZIP",
            "archive",
            "[ID_чата] [страница]",
            "Архив",
        ),
        (
            "archive_export_csv",
            "Экспорт архива CSV",
            "archive",
            "[ID_чата] [страница]",
            "Архив",
        ),
        ("reminders", "Мои запланированные напоминания", "ui", "", "Memory"),
        ("tasks", "Задачи и управление ими", "ui", "", "Memory"),
        ("settings", "Настройки и внешний вид", "ui", "", "Настройки"),
        ("briefing", "Утренняя сводка", "ui", "", "Настройки"),
        ("task_done", "Выполнить задачу", "memory", "ID", "Memory"),
        ("task_cancel", "Отменить задачу", "memory", "ID", "Memory"),
        ("task_delete", "Удалить сохранённую задачу", "memory", "ID", "Memory"),
        ("task_confirm", "Подтвердить предложенную задачу", "memory", "ID", "Memory"),
        (
            "task_due",
            "Назначить или изменить срок",
            "memory",
            "ID новый срок",
            "Memory",
        ),
        ("task_edit", "Изменить текст задачи", "memory", "ID новый текст", "Memory"),
        (
            "memory_context",
            "Настроить окно контекста",
            "memory",
            "ID_чата [сообщения часы]",
            "Memory",
        ),
        ("memory_mode", "Точность Memory: strict/balanced/extended", "memory", "[режим] [ID_чата]", "Memory"),
        (
            "voice_status",
            "Статус распознавания голосовых",
            "voice",
            "",
            "Voice",
        ),
        ("timezone", "Часовой пояс новых задач", "memory", "[Europe/Moscow]", "Memory"),
        ("privacy", "Конфиденциальность и хранение", "archive", "", "Приватность"),
        (
            "archive_delete",
            "Удалить архив и прекратить хранение",
            "archive",
            "ID_чата",
            "Приватность",
        ),
        ("runtime_status", "Состояние моей очереди", "runtime", "", "Информация"),
        ("version", "Версия Telegram Journal", "owner", "", "Информация"),
    )
)
REGISTRY = {c.name: c for c in COMMANDS}


def menu():
    return [
        {"command": c.name, "description": c.description} for c in COMMANDS if c.menu
    ]


def onboarding(summary="", *, stories=False):
    return (
        "Как подключить Telegram Journal\n"
        + (summary + "\n\n" if summary else "\n")
        + "1. Открой настройки Telegram → Telegram Business → Автоматизация чатов (Чат-боты). "
        "Если раздел недоступен, проверь доступ к Telegram Business и версию приложения.\n"
        "2. Добавь этого бота по его @имени. Выбери только нужные личные чаты и сохрани настройки.\n"
        "3. Дождись сообщения о подключении. Попроси прислать новое сообщение в выбранном чате и проверь /dialogs. "
        "Если чата нет, проверь исключения и подключение через /connect.\n\n"
        "Journal сохраняет доступные новые сообщения и версии. Обычный срок — 30 дней. "
        "Правки собеседника и удаления приходят сюда. Для обычных голосовых используется Groq. "
        "Управление данными и удаление архива — /privacy.\n"
        "Поиск — /search, вложения — /files. Поручения и обещания попадают в /tasks. "
        "Там можно уточнить срок, завершить задачу или нажать «Это не задача». "
        "Справка — /help. Истории — /stories.\n"
        "Например, «Когда появится время, проверь смету» и следом «Завтра в 15:00». Проверь срок в /tasks.\n"
        + ("Story Insights входит в Journal по умолчанию и подключается через официальный QR-код Telegram "
        "только для аккаунтов без включённой двухфакторной аутентификации. Доступ Business не даёт списка просмотров. "
        "Вход /login создаёт на сервере Journal пользовательский сеанс Telegram с широкими правами. "
        "После подтверждения в Telegram проверка своих историй начнётся автоматически. "
        "Для аккаунтов с двухфакторной аутентификацией подключение недоступно; Journal не запрашивает облачный пароль "
        "и не просит отключать защиту. Отзыв — /stories_off." if stories else
        "Серверный вход /login для историй пока недоступен. Для архива и задач он не нужен. Пароли и коды в чат не отправляйте.")
    )


def help_text(*, stories=False):
    result = [onboarding(stories=stories), "\nJournal · команды"]
    for category in dict.fromkeys(c.category for c in COMMANDS):
        result.append("\n" + category)
        result.extend(
            f"/{c.name} {c.syntax} — {c.description}"
            for c in COMMANDS
            if c.category == category
        )
    result.append(
        "\nID_чата: /dialogs. Управление задачами: /tasks. Доступ меняется в настройках Telegram."
    )
    return "\n".join(result)


def dispatch(store, owner, text, owner_handler):
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return False
    command = (
        REGISTRY.get(parts[0].removeprefix("/")) if parts[0].startswith("/") else None
    )
    if not command:
        return False
    if store.get("owner") != owner:
        return True
    if command.name == "help":
        store.say(owner, help_text(stories=bool(getattr(store,"stories",None))))
        return True
    if command.syntax and not command.syntax.startswith("[") and len(parts) == 1:
        store.say(
            owner,
            f"Формат: /{command.name} {command.syntax}\n"
            + (
                "ID диалога — /dialogs."
                if "ID_чата" in command.syntax
                else "ID задачи — /tasks или /reminders."
            ),
        )
        return True
    if command.handler in ("owner", "runtime"):
        owner_handler(store, owner, text)
        return True
    handler = getattr(store, command.handler, None)
    if handler and handler.command(owner, text):
        return True
    store.say(owner, f"Формат: /{command.name} {command.syntax}".strip())
    return True


class CommandMenu:
    """Bounded background reconciliation. Telegram API failure never stops polling."""

    def __init__(self, api, error_type):
        self.api, self.error = api, error_type
        self.gate = asyncio.Semaphore(2)
        self.seen = OrderedDict()
        self.running = set()

    async def sync(self, chat=None, language_code=None):
        async with self.gate:
            scopes = (
                [{"type": "chat", "chat_id": chat}]
                if chat
                else [{"type": "default"}, {"type": "all_private_chats"}]
            )
            desired = menu()
            for scope in scopes:
                for language in dict.fromkeys(("", "ru", "en", language_code or "")):
                    existing = await self.api.call(
                        "getMyCommands", scope=scope, language_code=language
                    )
                    if existing != desired:
                        await self.api.call(
                            "setMyCommands",
                            commands=desired,
                            scope=scope,
                            language_code=language,
                        )
            params = {"chat_id": chat} if chat else {}
            current = await self.api.call("getChatMenuButton", **params)
            if current != {"type": "commands"}:
                await self.api.call(
                    "setChatMenuButton", menu_button={"type": "commands"}, **params
                )

    async def reconcile(self, chat=None, language_code=None):
        for attempt in range(3):
            try:
                await self.sync(chat, language_code)
                return True
            except self.error as exc:
                print(f"commands: registration_deferred code={exc.code}", flush=True)
                if exc.code in (400, 401, 403):
                    return False
                if attempt < 2:
                    await asyncio.sleep(min(30, max(1, exc.retry)))
        return False

    def ensure(self, owner, language_code=None):
        language_code = (language_code or "")[:2].lower()
        if not re.fullmatch("[a-z]{2}", language_code):
            language_code = ""
        key = (owner, language_code)
        if key in self.seen or len(self.running) >= 32:
            return
        self.seen[key] = True
        if len(self.seen) > 2048:
            self.seen.popitem(last=False)
        task = asyncio.create_task(self.reconcile(owner, language_code))
        self.running.add(task)
        task.add_done_callback(self.running.discard)

    async def close(self):
        for task in self.running:
            task.cancel()
        await asyncio.gather(*self.running, return_exceptions=True)
