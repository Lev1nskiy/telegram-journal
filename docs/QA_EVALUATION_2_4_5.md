# QA, NLP & ASR · 2.4.5 RC · 01.12.2026

## Автоматическая регрессия

Execution workspace Linux, Python 3.12.14; это не действующий VPS и не повтор исторического серверного Python 3.12.3. Точный baseline f44c0e8: **138 PASS / 0 FAIL / 0 SKIP**, 17.634 с. Финальный runtime только с requirements.lock: **199 PASS / 0 FAIL / 0 SKIP**, 24.620 с. По сравнению с исходной 2.4.4 добавлен 61 тестовый метод. Scikit-learn, TTS и ASR runtime для этих unittest не установлены.

Сохранены прежние сценарии; ожидание 4 notices адаптировано к 3 в STRICT: определённые задачи всё ещё уведомляют, peer joint-plan proposal остаётся в списке без push. В menu fixture добавлен реальный voice-handler, public manifest — обязательные новые runtime-модули. Проверки изоляции/секретов не ослаблялись, неудобные сценарии не удалялись.

Новые проверки: вежливые/будущие вопросы и регистр, общие hard exclusions во всех режимах, неопределённость и независимая просьба в другой части, past/present ambiguity, дательные третьи лица, отрицания/цитаты, false context confirm/cancel/move, cap/rate limits предложений, несколько действий и удаление всех частей, rollback source anchors, составные числительные/часы/минуты. Отдельно HTTPX multipart ru/Ogg, auth/429/5xx/timeout/redirect/response bounds, malformed quality, rolling quota/restart/atomic parallel reserve, permissions/revoke/deletion/TTL, encrypted voice jobs/reclaim lease, source time/author, задержанный multimodal context и bounded concurrent voice.

Настоящие Runtime/account workers проверены с остановленным mock-ASR: другой профиль отвечает /version, создаёт текстовую задачу, получает наступившее напоминание и ZIP export. Два профиля имеют два одновременных voice-запроса; 429 учитывает потраченный резерв, invalid key отключает только Voice. API-контракты проверены эмулятором, не облаком.

Миграция: PASS: authentic f44c0e8; 2 encrypted profiles; original tables, owners, keys, tasks, reminders, queues and cursor unchanged; old-code read and return; SQLite integrity OK. Дополнительные source cleanup/rollback tests сохраняют несколько задач из одного сообщения; helper отменяет только незавершённые облачные задания. Проверены прежний код и возврат, original keys/owners/queues/cursor и SQLite integrity. Рабочие базы сервера не открывались.

## Датасет и модель

Synthetic V2: **21000** строк: 15000 отрицательных, 4000 положительных, 2000 неоднозначных. Train/validation/test: 9608/5526/5866. Отдельно ровно 1000 uncertainty-примеров. Разделение по целым semantic construction families; приватной переписки/скриншотов/Telegram ID в corpus нет.

Это factored corpus из ограниченных семейств, действий и доменных деталей, **не 21000 независимых естественных разговоров**. Большой размер не устраняет шаблонность. Нужен отдельный вручную проверенный и заранее замороженный natural-style holdout. Приватные пользовательские Live QA реплики проверялись локально, публичные фикстуры — синтетические аналоги.

Stage-A TF-IDF + Logistic Regression обучен воспроизводимым train_memory_v2.py. Threshold grid использует только validation, score не калиброван как вероятность. Multiclass weighted F1 на test: **0.7464**. Кандидат не показал достаточного validation precision/recall для замены admission; его safe JSON/IDF/weights/SHA сохранены, в production он не включён. Выбран обязательный semantic gate поверх морфологии и прежнего ограниченного inference. Неконтролируемого обучения по feedback нет.

| Версия / split | Auto precision | Auto recall | Auto F1 | Suggestion precision | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---|
| 2.4.4 / validation | 0.8839 | 0.6243 | 0.7318 | 0.4260 | 708 / 93 / 426 / 4299 |
| 2.4.4 / test | 1.0000 | 1.0000 | 1.0000 | 0.6354 | 1162 / 0 / 0 / 4704 |
| 2.4.5 / validation | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1134 / 0 / 0 / 4392 |
| 2.4.5 / test | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1162 / 0 / 0 / 4704 |

Assignee accuracy положительных: 1.0000; indirect-request recall: 1.0000. Формулировки пропусков вежливых просьб сосредоточены в validation-family polite, поэтому нельзя читать хороший baseline test как опровержение реального дефекта. Confusion matrices Stage A находятся отдельно в evaluation.json; это другая классификационная задача, не task precision.

Исходные неуспешные hardening-прогоны сохранены: runtime-hardening-initial.json и runtime-validation-before-predicate-fix.json, comparison/evaluation-before-runtime-hardening.json. После исправления найденных ошибок этот corpus и load являются **development/regression**, не независимым unseen test. Приведённые 1.0 не гарантируют живую точность. Метрики предложений считают полезным как positive, так и ambiguous gold; их recall отдельно не заявлен.

## ASR: что не проверено

18 собственных synthetic Ogg/Opus: 16 русских TTS + тишина и шум, CC0; один голос, не diverse live speech. Manifest содержит reference/role/action annotations/time/source SHA. HTTPX mock возвращает заранее заданный результат: это проверяет интеграцию, не распознавание тишины.

Реальный Groq: **NOT RUN**, ключ и проверенный Free/ZDR аккаунт отсутствуют. WER, CER, фактические Russian ASR task P/R/F1/assignee/time, latency и сравнение Turbo/Large V3 **не измерены**. benchmark_cloud_asr.py требует явного разрешающего флага, pre-flight и только checked-in synthetic bytes; агрегирует WER/CER/action matching и assignee, temporal consistency с reference parser (не независимый temporal gold). Нет выдуманных ASR результатов.

Полный root/systemd/age decrypt-restore, новое меню на устройствах, живой Telegram 2.4.5, длительная эксплуатация и полнота Search/ZIP/CSV/медиа **NOT RUN**. QA/security review выполнен тем же разработчиком, не независимым внешним аудитором. [Live QA](LIVE_QA_2_4_5.md).

Дополнительная проверка тестового стенда: `verify_upgrade_245.py` подменяет только `Path.home()` внутри изолированного subprocess, чтобы production `key_for()` создавал два настоящих файла ключей в временном каталоге. Непустой набор из ровно двух ключей проверяется явно; сравнение пустых glob-наборов больше невозможно. После этого исправления миграционный прогон повторён и прошёл. Действительные ключи оператора не используются.
