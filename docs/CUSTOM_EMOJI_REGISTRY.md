# EmojiRegistry и tgiosicons

В реестре используются семантические ключи SEARCH, FILES, ARCHIVE, MEMORY, TASKS, SETTINGS, EXPORT, BACK, SUCCESS, ERROR, WARNING и остальные ключи journal_icons.py. Для каждого доступны Unicode, назначение и статус фактического идентификатора.

`tools/fetch_ios_icons_252.py` обращается к getStickerSet и получает превью через getFile. После визуального выбора файл назначения передаётся через `--mapping`, и getCustomEmojiStickers подтверждает выбранные ID. Runtime загружает проверенный JSON из `JOURNAL_ICON_CATALOG`. Команда `--from-running-service` читает выбранный токен действующего local systemd процесса. Токен остаётся в памяти программы и передаётся по HTTPS только Telegram. Иллюстрации остаются в приватном комплекте для просмотра.

AUTO и IOS пробуют оформление на штатном сообщении при наличии реестра. STANDARD использует Unicode. Однозначный отказ Telegram из-за иконки переключает выдачу на прежний payload и временно отключает иконки до повторной пробы. Таймаут и неопределённость сохраняют исходный процесс подтверждения доставки. [Telegram Bot API](https://core.telegram.org/bots/api) · [Набор](https://t.me/addemoji/tgiosicons)

Статус в текущей среде — NOT_VERIFIED. Для получения метаданных нужен авторизованный Bot API через защищённое окружение или существующий VPS.
