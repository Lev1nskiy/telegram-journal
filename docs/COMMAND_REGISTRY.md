# Изменения реестра 2.5.6.1 RC

Состав команд не расширялся: новых пользовательских команд нет. В 2.5.6.1 RC:

- `/version` возвращает `2.5.6.1 RC` (динамически из `VERSION`);
- `/voice_status` (только владелец профиля) показывает понятное состояние
  (`доступны` без календарного срока подтверждения, причина недоступности и
  действие), счётчики профиля, дату подтверждения условий Groq и не раскрывает
  ключ/ID/текст;
- `/runtime_status` дополнен `subsystem_status.voice` и
  `degraded_subsystems`; деградация Voice не меняет основной
  `HEALTHY/READY`/`reasons`;
- `/tasks`, `/reminders`, массовые действия и помощник очистки используют
  единый список активных задач; старые кнопки отвечают «Эта задача больше не
  активна.», пустой bulk — «Нет активных задач для массовых действий.»;
- команды `/tasks_clear`, `/task_*`, `/settings`, `/help`, `/privacy`,
  `/consent`, `/archive_privacy`, Story Insights и Reminders 2.5.6 сохранены
  без изменения смысла; `/memory_mode` по-прежнему отсутствует.

# Изменения реестра 2.5.6 RC

Единственный источник — `journal_commands.COMMANDS`; он используется `/help`, меню Telegram и dispatch. В 2.5.6 RC:

- добавлена `/tasks_clear` («Очистить все активные задачи», handler `ui`, категория `Memory`); команда показывает подтверждение и не очищает задачи без него;
- удалена `/memory_mode` и пользовательские режимы `strict/balanced/extended`; legacy-вызов обрабатывается нейтральным ответом без смены поведения;
- `/tasks` открывает менеджер с группировкой по срокам, пагинацией, массовыми действиями, помощником очистки и P0-кнопкой «Очистить все задачи»;
- `/reminders`, `/task_done`, `/task_cancel`, `/task_delete`, `/task_confirm`, `/task_due`, `/task_edit`, `/timezone`, `/memory_context`, `/briefing`, `/voice_status`, `/privacy`, `/consent` и команды Story Insights сохранены; `/task_* ID` остаются совместимыми, кнопки карточек не требуют ввода ID;
- изменён формат карточки задачи: «Задача сохранена / действие / срок / источник», кнопки `[Выполнено] [Изменить] [Подробнее] [Это не задача]`, без строк «Исполнитель: владелец профиля» и «Без категории».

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
| `/tasks_clear` | Очистить все активные задачи (с подтверждением) | ui |
| `/voice_status ` | Статус распознавания голосовых | voice |
| `/timezone [Europe/Moscow]` | Часовой пояс новых задач | memory |
| `/privacy ` | Конфиденциальность и хранение | archive |
| `/archive_delete ID_чата` | Удалить архив и прекратить хранение | archive |
| `/runtime_status ` | Состояние моей очереди | runtime |
| `/version ` | Версия Telegram Journal | owner |

Меню регистрируется идемпотентно официальными get/setMyCommands и setChatMenuButton; ошибка сети не останавливает основной runtime. Диагностика оператора и Probe не публикуются в меню. Динамические /file_ID и /forget_ID остаются совместимыми ссылками. В 2.5.6 `/memory_mode` удалена, поведение задач единообразно; `/tasks_clear` меняет только активные задачи после подтверждения. `/voice_status` не активирует и не разрешает передачу аудио, а сообщает техническое состояние.
