# Карта интерфейса

|Группа|Путь и поведение|
|---|---|
|Главная, подключение, справка, версия, статус|Личный текстовый экран, включая отдельный ControlPlane|
|Задачи, напоминания, массовые операции, настройки и сводка|Карточки ju, ввод и подтверждения родного обработчика|
|Поиск, фильтры, диалоги, файлы и страницы|Сессии ds или ju, перед выдачей повторная проверка доступа|
|Story Insights и документы|Кнопки sl, отдельный защищённый сценарий входа|
|Рассылки|/broadcast, jbm и jbc, подтверждение ревизии и аудитории|
|Публикации|jbp редактирует конкретную доставленную публикацию|
|События|Правки, удаления, история версий, уведомления задач, сводки и истории остаются самостоятельными карточками|
|Вложения|Скачивания, экспорт и медиапредпросмотр отправляются отдельно|

## Реестр команд

|Команда|Раздел|Обработчик|Очистка без параметров|
|---|---|---|---|
|/start|Информация|owner|да|
|/connect|Информация|owner|да|
|/stories|Информация|owner|да|
|/login|Информация|owner|нет|
|/stories_off|Информация|owner|нет|
|/consent|Информация|owner|да|
|/help|Информация|owner|да|
|/dialogs|Архив|archive|да|
|/search|Поиск|search|да|
|/search_status|Поиск|search|да|
|/search_next|Поиск|search|да|
|/search_stop|Поиск|search|да|
|/files|Файлы|search|да|
|/files_chat|Файлы|search|да|
|/files_next|Файлы|search|да|
|/files_stop|Файлы|search|да|
|/archive_status|Архив|archive|нет|
|/archive_export|Архив|archive|нет|
|/archive_export_csv|Архив|archive|нет|
|/reminders|Memory|ui|да|
|/tasks|Memory|ui|да|
|/tasks_clear|Memory|ui|да|
|/settings|Настройки|ui|да|
|/briefing|Настройки|ui|да|
|/task_done|Memory|memory|нет|
|/task_cancel|Memory|memory|нет|
|/task_delete|Memory|memory|нет|
|/task_confirm|Memory|memory|нет|
|/task_due|Memory|memory|нет|
|/task_edit|Memory|memory|нет|
|/memory_context|Memory|memory|нет|
|/voice_status|Voice|voice|да|
|/timezone|Memory|memory|да|
|/privacy|Приватность|owner|да|
|/archive_privacy|Приватность|archive|да|
|/archive_delete|Приватность|archive|нет|
|/runtime_status|Информация|runtime|да|
|/version|Информация|owner|да|

Очистка также касается точных /broadcast, /broadcast_history, /broadcast_settings, /broadcast_audience и /broadcast_diagnostics при показе панели администратору. Запросы с аргументами, обычный ввод, пересылки, ответы, личные медиа и Business исключены. Операции с содержимым используют собственные подтверждения.
