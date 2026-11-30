> Дополнение 2.4.5 RC: [Memory Precision](MEMORY_PRECISION_2_4_5.md), [Voice architecture](VOICE_ARCHITECTURE_2_4_5.md), [release report](RELEASE_2_4_5.md). Ниже — сохранённая базовая архитектура 2.4.4. Локальный текстовый NLP не использует облако; обычная речь передаётся Groq только после отдельных разрешений и Free/ZDR pre-flight.

# Штатное меню Telegram

`CommandMenu` использует [getMyCommands](https://core.telegram.org/bots/api#getmycommands), [setMyCommands](https://core.telegram.org/bots/api#setmycommands), [getChatMenuButton](https://core.telegram.org/bots/api#getchatmenubutton), [setChatMenuButton](https://core.telegram.org/bots/api#setchatmenubutton), MenuButtonCommands. Mini App не требуется.

При запуске `serve()` создаёт фоновую reconcile-задачу. Проверяется существующее меню в default/all_private_chats для default/ru/en; запись происходит только при отличии. Для обратившегося private-пользователя дополнительно исправляются scope chat и наблюдённый двухбуквенный язык, затем устанавливается commands button. Известные более узкие области корректируются без безусловного deleteMyCommands. Перечислить все ранее заданные произвольные языки Telegram не позволяет: ненаблюдавшиеся overrides могут потребовать проверки оператором.

Одновременно до 2 регистраций, до 32 запущенных задач, bounded LRU 2048 пар профиль/язык. До 3 попыток при временных ошибках, пауза ограничена 30 с; 400/401/403 прекращают регистрацию. Ошибка логируется только кодом и не завершает runtime. После исчерпания попыток повтор возможен при перезапуске процесса. Не выполняются непрерывные setMyCommands на каждый update.

Список /help, синтаксис, меню и routing используют один реестр. Команда без обязательных аргументов даёт понятный формат и /dialogs либо /tasks для своих ID. Внутренняя диагностика/Probe/legacy-offer в меню отсутствуют, старые обработчики совместимости сохранены. Callback допускается только из private-чата владельца, от сообщения этого бота в async runtime, по существующей активной задаче и актуальной revision.

Автоматические тесты проверяют реестр, все публичные dispatch paths, идемпотентность, язык/scopes и ошибки методов. Фактический вид кнопки, кэш клиента и работа `/` на iOS/Android/Desktop требуют Live QA. Смена на глобальный callback_query_mode=inline не выполняется; inline-only callbacks без private message намеренно отвергаются.
