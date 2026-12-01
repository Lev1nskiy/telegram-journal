# 2.4.6 UI security delta

UI tokens/state are encrypted per profile, scoped, retention-bounded and revisioned. Every task/source is authorized again on interaction and actual dispatch. Multi-dialog queued snapshots are purged when any linked source is revoked or task data changes. Source HTML and links are escaped/whitelisted; callback data is byte-bounded. No source bodies are copied into UI session state. Installer/runtime remain root-owned, tests/migration unprivileged, original key files unchanged. Rollback strips new UI outbox metadata before old code resumes. These are implementation/test results, not an independent external audit. [QA](QA_2_4_6.md).

> Дополнение 2.4.5 RC: [Memory Precision](MEMORY_PRECISION_2_4_5.md), [Voice architecture](VOICE_ARCHITECTURE_2_4_5.md), [release report](RELEASE_2_4_5.md). Ниже — сохранённая базовая архитектура 2.4.4. Локальный текстовый NLP не использует облако; обычная речь передаётся Groq только после отдельных разрешений и Free/ZDR pre-flight.

# Безопасность 2.4.3

Приложение работает как journal, root исполняет только системный Python -I и защищённые source/runtime с проверенными родителями, файлами и symlink destinations. Старый доступный journal runtime от root не запускается. Кандидат/тесты не получают живые секреты; unittest запускается от journal. Права runtime читаемы при umask 077, запись остаётся root. Публичные замены используют directory descriptors, O_NOFOLLOW и fsync; undo проверяется до применения. [Аудит установщика](AUDIT_2_4_3.md).

Границы: официальный Telegram update → проверенный владелец → отдельный профиль/ключ → политика хранения → scoped job → правильный private recipient. Registry HMAC cid нельзя переназначить другому владельцу. Owner-only команды не принимают чужой chat_id или group sender. Новые connection snapshots сохраняют rights и user_chat_id; право mark-as-read не подменяет право получать Business Updates.

Контент/вложения/новый dialog registry зашифрованы Fernet, идентичности HMAC. WAL/secure_delete и сроки сохранены. Глобальный реестр user_id и часть operational metadata доступны оператору; это не схема шифрования против root. Ключи остаются в HOME службы, токен в приватном окружении/файле. Базы/ключи/логи не публикуются. Возврат старого DB snapshot может потерять события/вернуть прежние разрешения — штатный rollback меняет только код и runtime drop-ins.

Отключение соединения отменяет scoped выдачи, результаты загрузки отбрасываются; свежий GET не перекрывает более новое событие отключения. HTTP Bot API не выдаёт recipients, поэтому исключение отдельного чата без отдельного факта нельзя гарантированно обнаружить. Ранее принятый HTTP-запрос может завершиться после отзыва. /archive_delete удаляет собственный архив и прекращает хранение, explicit blocked автоматически не снимается. Прежние закрытые backups и уже отправленные копии не удаляются этим действием.

Probe и EventInspector сохраняют прежнюю изоляцию тестового чата, ограничение данных и сессии. Protected/ephemeral содержимое минимизируется в durable transport и не скачивается обычным архивом. Внешняя AI-обработка/новая Mini App не добавлены. Будущий web-интерфейс потребует отдельной проверки Telegram initData и авторизации каждого ресурса.

Full root/systemd/age, живые recipients и длительная нагрузка остаются QA. Общей жёсткой дисковой квоты/квоты регистраций пока нет. Приватного канала для security report нет: реальные секреты и переписку не размещать в публичных Issues.

## Дополнение 2.4.4

Task payload зашифрован существующим профильным Fernet, source/identity/owner lookup HMAC. Активность/expiry — операционные метаданные. Callback проверяет private owner, bot origin, ID и revision; ACK не содержит внутреннего routing marker при отправке в Telegram. Help/menu не расширяют права команд. Загрузка модели — только bounded checksummed JSON без выполнения объектов. CPU-код работает в ограниченных worker pools; сообщения не публикуются в логи/dataset. Новые триггеры privacy действуют даже при code rollback; зашифрованная scheduled-проекция совместима с 2.4.3. Отдельный QA/security проход выполнен тем же разработчиком, не является независимым внешним аудитом. Полного privileged install/decrypt-restore на VPS не выполнялось.
