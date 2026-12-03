# Планирование утренней сводки

Используется maintenance существующего центрального runtime, без таймера/потока на каждого пользователя. jmb_daily хранит HMAC identity(owner, local_date), статус, queue id, deadline, settings revision; текста задач там нет. Постановка queue и receipt атомарна в SQLite. Максимум500 outbox jobs перед добавлением, priority40, общий Bot API rate limiter и существующие senders.

Перед фактическим SENDING карточка заново строится по текущим задачам и проверяется enabled/revision/local_date/day/window. Изменённая настройка инвалидирует прежний job. Next slot вычисляется календарно по timezone и выбранным дням; для DST используется round-trip и fold0, календарный receipt не даёт повторить осенний час. Окно обрезается локальной полуночью; вчерашние сводки не догоняются.

API accepted → SENT. Известный429 → тот же job/receipt, retry_after. Timeout/network/broken response → UNKNOWN без автоматического повтора. Удаление job не уничтожает дневной receipt. После простоя отправляется только текущий допустимый день; старые jobs EXPIRED, receipts сохраняются35дней. Никакой зависимости от LLM и нового хранилища задач.

При подготовке карточки Runtime.build завершает короткую транзакцию создания UI-сессий до возврата в event loop и до HTTP. Это обязательно для primary-профиля, который разделяет файл SQLite с центральной очередью. Регрессия PrimaryBriefingTest воспроизводит открытый write transaction и проверяет доставку без остановки main Runtime.
