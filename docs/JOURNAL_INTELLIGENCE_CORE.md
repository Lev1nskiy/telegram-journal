# Journal Intelligence Core — минимальные контракты

2.5.0 реализует общий поисковый слой и типы переиспользования, сохраняя один Account/NativeAccess/DialogArchive/Memory/Voice/Broadcast. Отдельные сервер, event bus, хранилище разрешений и NLP-система не добавляются.

| Контракт | Назначение |
|---|---|
| SourceReference | owner, scope, source_id, source_version; ссылка не выдаёт право доступа |
| ExtractedText | Текст, тип источника, expiry, версия producer; будущий извлекатель обязан проверить source |
| StructuredEvent | Ссылка, тип и observed_at; событие само по себе не разрешает рассылку |
| BackgroundJob | Ссылка, state, attempts, lease; bounded durable implementation находится в профильном модуле |
| SemanticDocument | Ссылка, версии модели и текста |
| SearchQuery/Filters/Result/Provider | Единый локальный поиск с фильтрами и доказуемым источником |
| TaskCandidate | Предложение с requires_confirmation; не создаёт автоматически новую NLP-систему |
| ContextReference | Ограниченный контекст вокруг исходника |
| NotificationPolicy | Категория и preference владельца; транспортный исход отдельно |
| ModelRegistry | Получение закреплённой спецификации, запрет неизвестных revision/license/assets |

Это типы и действующий локальный search adapter, а не полная реализация всех будущих модулей. Smart Follow-up, Document Intelligence/OCR, Digest, Group Agent и Mini App не включены. Для групп потребуются отдельные membership/roles/group-scoped storage; подстановка owner не должна открывать личный архив участника. Утверждённый порядок [Roadmap](ROADMAP.md) сохраняется.

PR #9 Event Storage проверен как отдельный Draft (`f7afa1e921f7a49bf33ddb16c6ced69647aca129` на момент аудита). Он не merged. Его идеи source binding/idempotency учитываются через действующие HMAC-проверки search adapter; новый параллельный ledger ради поиска не создаётся. Исторический аудит: [AUDIT_2_5_0](AUDIT_2_5_0.md).

Автоматические объявления используют прежние root-signed DEPLOYMENT_VERIFIED, pinned installed manifest/notes и durable ledger на окружение/версию. Новый VERSION или обычный StructuredEvent недостаточен. Установщик 2.5.0 сначала проверяет модель, тесты, backup, PID/banner/health и manifest, затем создаёт receipt. Откат сохраняет общий ключ подписи и историю объявлений. Reupgrade той же версии не должен создавать повторную кампанию.
