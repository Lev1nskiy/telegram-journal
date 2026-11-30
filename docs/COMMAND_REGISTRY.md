> Дополнение 2.4.5 RC: [Memory Precision](MEMORY_PRECISION_2_4_5.md), [Voice architecture](VOICE_ARCHITECTURE_2_4_5.md), [release report](RELEASE_2_4_5.md). Ниже — сохранённая базовая архитектура 2.4.4. Локальный текстовый NLP не использует облако; обычная речь передаётся Groq только после отдельных разрешений и Free/ZDR pre-flight.

# Реестр публичных команд 2.4.4

Единственный источник — journal_commands.COMMANDS. Реестр используется реальной dispatch(), /help и меню. Все команды требуют текущего private owner, работа с диалогом/задачей дополнительно проверяет scope. Динамические /file_ID и /forget_ID сохранены как совместимые ссылки; диагностика и Probe скрыты.

| Команда | Описание | Обработчик | Категория |
|---|---|---|---|
| `/start ` | Начать работу с Journal | owner | Информация |
| `/help ` | Справка по функциям | owner | Информация |
| `/dialogs ` | Обнаруженные диалоги | archive | Архив |
| `/search [ID_чата] запрос` | Поиск по архиву | search | Поиск |
| `/search_next ` | Следующие результаты поиска | search | Поиск |
| `/search_stop ` | Закончить поиск | search | Поиск |
| `/files [ID_чата] [тип]` | Каталог сохранённых файлов | search | Файлы |
| `/files_next ` | Следующая страница файлов | search | Файлы |
| `/files_stop ` | Закрыть каталог файлов | search | Файлы |
| `/archive_status ID_чата` | Состояние архива диалога | archive | Архив |
| `/archive_export ID_чата [страница]` | Экспорт архива ZIP | archive | Архив |
| `/archive_export_csv ID_чата [страница]` | Экспорт архива CSV | archive | Архив |
| `/reminders ` | Мои запланированные напоминания | memory | Memory |
| `/tasks ` | Задачи без срока и предложения | memory | Memory |
| `/task_done ID` | Выполнить задачу | memory | Memory |
| `/task_cancel ID` | Отменить задачу | memory | Memory |
| `/task_delete ID` | Удалить сохранённую задачу | memory | Memory |
| `/task_confirm ID` | Подтвердить предложенную задачу | memory | Memory |
| `/task_due ID новый срок` | Назначить или изменить срок | memory | Memory |
| `/task_edit ID новый текст` | Изменить текст задачи | memory | Memory |
| `/memory_on ID_чата` | Включить Memory в диалоге | memory | Memory |
| `/memory_off ID_чата` | Выключить Memory в диалоге | memory | Memory |
| `/memory_context ID_чата [сообщения часы]` | Настроить окно контекста | memory | Memory |
| `/timezone [Europe/Moscow]` | Часовой пояс новых задач | memory | Memory |
| `/privacy ` | Конфиденциальность и хранение | archive | Приватность |
| `/archive_delete ID_чата` | Удалить архив и прекратить хранение | archive | Приватность |
| `/runtime_status ` | Состояние моей очереди | runtime | Информация |
| `/version ` | Версия Telegram Journal | owner | Информация |

Всего 28 команд. Обязательные аргументы без значения показывают формат и источник собственных ID, а не чужие ID. /runtime_status обслуживается async Runtime до общего dispatch; остальные пути проверены параметризованным тестом. Описания укладываются в ограничения BotCommand, названия соответствуют допустимому алфавиту.
