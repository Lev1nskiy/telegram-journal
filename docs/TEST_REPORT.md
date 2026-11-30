# QA 2.4.4 RC

30.11.2026, Python 3.12.3. Baseline точного 3b3fbfc: 100 PASS / 0 FAIL / 0 SKIP, 15.356 с. Финальная кандидатная сборка в новом runtime только с requirements.lock: 138 PASS / 0 FAIL / 0 SKIP, 16.407 с. scikit-learn в этом окружении отсутствует; production inference и все unittest работают без него.

100 прежних тестов сохранены; 38 новых unittest покрывают морфологию/отрицания/исполнителя/время, задачи без срока, источник, контекст/перенос/отмену, edit timestamp, replay, restart, terminal states, старый privacy-trigger, task delete, timezone, callback owner/revision/origin, меню/языки/ошибки регистрации и конкурентность. Одно прежнее ожидание числа уведомлений адаптировано: три scheduled notices + отдельное peer joint-plan предложение, с явной проверкой его типа; проверки доступа/изоляции не ослаблены. Fixture public manifest дополнен обязательными файлами новой сборки.

Отдельные прогоны, не включённые в число unittest:

- Настоящие два профиля 2.4.3: прежние encrypted rows байт-в-байт, owners, разные оригинальные keys, mappings, denials/retention, settings, scheduled reminders, cursor, outbox и inbox сохраняются; старый код читает результат, потреблённый при code rollback reminder не отправляется заново после возврата. PASS.
- 160 synthetic dialogue variants: PASS; Temporal 41/41: PASS. Classifier/intent metrics и первоначальная ошибка challenge отдельно раскрыты в NLP_EVALUATION.md.
- Paired Runtime/HTTPX load 2/5/10/25/50/100, медленный A 45 с, короткий soak: завершены, SQLite integrity PASS. Task load 2–100: правильное число задач/уведомлений, изоляция PASS.
- Python syntax, shell syntax, undefined-name static check, pinned dependency installation, code-only undo tests, исходные пределы/секреты: проверены. SHA256SUMS проверяется после окончательной упаковки.

Проверка QA/security выполнена тем же разработчиком, не независимым внешним аудитом. Найдены и исправлены: неоднозначность числительного «три», orphan task при topic confirmation, относительное время правки от edit_date, совместимость dict settings, очищение новых задач старым /memory_off, callback ACK за длинной очередью. Первоначальные scores не заменены молча на успешные.

NOT RUN: живой Telegram 2.4.4, меню на iOS/Android/Desktop, реальный ServerCheap deploy/systemd/age/decrypt-restore, многодневное наблюдение. Пользовательский Live QA 2.4.3 не объявляется новым QA. [Протокол](LIVE_QA_2_4_4.md).

Релиз остаётся RC. Внешняя доставка exactly-once не доказана, общая дисковая квота не реализована, качественные ограничения языка и измеренные burst задержки перечислены в RISKS.md. Не использовать синтетический score как гарантию поведения живых личных диалогов.
