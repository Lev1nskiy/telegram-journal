# Изменения реестра 2.5.5.2 RC

Единственный источник — `journal_commands.COMMANDS`; он используется `/help`, меню Telegram и dispatch. В 2.5.5.2 RC:

- `/privacy` — полная Политика обработки и защиты персональных данных Story Insights (а не справка об архиве);
- `/consent` — статус согласия и полное Согласие на обработку персональных данных Story Insights;
- `/archive_privacy` — прежняя справка о хранении и удалении архива;
- `/login` — экран подключения Story Insights с документами и кнопкой «Даю согласие»; без согласия QR не создаётся;
- `/stories` — статус Story Insights; `/stories_off` — отключение и отзыв согласия.

Документы доступны до авторизации, после отключения и без профиля. Тексты команд и кнопок обновлены по [UX_COPY_AUDIT.md](UX_COPY_AUDIT.md); формат Journal-уведомлений об изменении/удалении и напоминания не менялись.

# 2.4.6 registry update

`/settings` is a real public owner-only handler for Appearance. `/tasks` opens all active tasks in a native manager; `/reminders` starts with scheduled tasks. Existing explicit lifecycle commands remain compatible with previously known task IDs. New cards recommend ID-free button actions; they do not expose internal IDs. Registry/help/menu reflect actual handlers. Search/File manager navigation uses the existing search engine and short-lived isolated presentation sessions; `/search` and `/files` commands remain supported.

# Команды 2.4.5.2 RC

Реестр/handlers/menu сохранены без новых публичных команд. /search и /search_next теперь ранжируют exact/normalized/morph/fuzzy внутри ограниченного окна. /tasks показывает независимые actions без срока и silent confirmations, /reminders — scheduled. Семантического search и новых module permission commands нет.

Ниже — совместимый реестр2451.

# Реестр команд 2.4.5.1 RC

Единственный источник — `journal_commands.COMMANDS`; он используется /help, штатным Telegram-меню и dispatch. 28 публичных команд, все доступны только владельцу текущего профиля. Диалог/задача дополнительно проверяются по scope. Memory и Voice постоянны: отдельных permits/activation callbacks нет. Legacy `/memory_on`, `/memory_off`, `/voice_on`, `/voice_off`, `/voice_allow`, `/voice_revoke` не меняют состояние.

| Команда и синтаксис | Описание | Обработчик |
|---|---|---|
| `/start ` | Начать работу с Journal | owner |
| `/help ` | Справка по функциям | owner |
| `/dialogs ` | Обнаруженные диалоги | archive |
| `/search [ID_чата] запрос` | Поиск по архиву | search |
| `/search_next ` | Следующие результаты поиска | search |
| `/search_stop ` | Закончить поиск | search |
| `/files [ID_чата] [тип]` | Каталог сохранённых файлов | search |
| `/files_next ` | Следующая страница файлов | search |
| `/files_stop ` | Закрыть каталог файлов | search |
| `/archive_status ID_чата` | Состояние архива диалога | archive |
| `/archive_export ID_чата [страница]` | Экспорт архива ZIP | archive |
| `/archive_export_csv ID_чата [страница]` | Экспорт архива CSV | archive |
| `/reminders ` | Мои запланированные напоминания | memory |
| `/tasks ` | Задачи без срока и предложения | memory |
| `/task_done ID` | Выполнить задачу | memory |
| `/task_cancel ID` | Отменить задачу | memory |
| `/task_delete ID` | Удалить сохранённую задачу | memory |
| `/task_confirm ID` | Подтвердить предложенную задачу | memory |
| `/task_due ID новый срок` | Назначить или изменить срок | memory |
| `/task_edit ID новый текст` | Изменить текст задачи | memory |
| `/memory_context ID_чата [сообщения часы]` | Настроить окно контекста | memory |
| `/memory_mode [режим] [ID_чата]` | Точность Memory: strict/balanced/extended | memory |
| `/voice_status ` | Статус распознавания голосовых | voice |
| `/timezone [Europe/Moscow]` | Часовой пояс новых задач | memory |
| `/privacy ` | Конфиденциальность и хранение | archive |
| `/archive_delete ID_чата` | Удалить архив и прекратить хранение | archive |
| `/runtime_status ` | Состояние моей очереди | runtime |
| `/version ` | Версия Telegram Journal | owner |

Меню регистрируется идемпотентно официальными get/setMyCommands и setChatMenuButton; ошибка сети не останавливает основной runtime. Диагностика оператора и Probe не публикуются в меню. Динамические /file_ID и /forget_ID остаются совместимыми ссылками. `/memory_mode` меняет чувствительность, а не доступ к модулю. `/voice_status` не активирует и не разрешает передачу аудио, а сообщает техническое состояние.
