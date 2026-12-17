# Telegram Journal 2.5.7 RC — Intelligence & Reliability Update

## Статус

- Версия: **2.5.7 RC** (Intelligence & Reliability Update); ветка `opencode/2.5.7`.
- Baseline: **2.5.6.2 RC**, commit `0774083d7dea492fcc6c256dae2855ca7dc066a4`.
- Техническая готовность комплекта: **READY_TO_DEPLOY** (подтверждается `verify_kit.py`, CI на точном SHA и evidence.json комплекта).
- Разрешение владельца: **PENDING**; production: **NOT_DEPLOYED** / не изменялся.
- Точный SHA, CI run/artifact IDs, SHA-256 комплекта и source.zip фиксируются в `dist/2.5.7/evidence.json` после публикации финального коммита; в самих отчётах SHA не подменяется локальными результатами.

## Что изменилось

| Направление | Результат | Доказательство |
|---|---|---|
| Intelligent Memory 2.0 | «Дай бог» и аналогичные конструкции больше не создают задачи; Precision/Recall/FPR на независимой выборке 1200 примеров: 100.0% / 97.77% / 0.00% | [MEMORY_QUALITY_REPORT.md](MEMORY_QUALITY_REPORT.md), [MEMORY_AB_COMPARISON.md](MEMORY_AB_COMPARISON.md) |
| Контекст/исполнители/мультизадачи/сроки | Отмена «Хотя не надо, я уже купила», «Сходи за хлебом», исполнители, «к пяти»/«после обеда»/«полвторого» | [MEMORY_ARCHITECTURE_REPORT.md](MEMORY_ARCHITECTURE_REPORT.md), регрессии `qa/test_intelligence_257.py` |
| Обратная связь «Это не задача» | Задача исключается, доставки/напоминания отменяются, повтор блокируется только в пределах owner/chat/cid по зашифрованному хешу action body | [MEMORY_FEEDBACK_REPORT.md](MEMORY_FEEDBACK_REPORT.md) |
| Архив и PR №27 | Consent boundary, статусы подключения, `ja_dialog_skips`/`ja_limit_state`, атомарный cursor; security Phase I/II сохранены | [ARCHIVE_RELIABILITY_REPORT.md](ARCHIVE_RELIABILITY_REPORT.md), [PR27_INTEGRATION_REPORT.md](PR27_INTEGRATION_REPORT.md) |
| Deep Search 2.0 | Разговорные запросы, частичное морфологическое/fuzzy-совпадение; Recall@5 100.00%, MRR 0.9708 на 340 запросах | [SEARCH_BENCHMARK_REPORT.md](SEARCH_BENCHMARK_REPORT.md) |
| Голосовые сообщения | 200 синтетических OGG + эталонные расшифровки: Precision 100.0%, Recall 100.0%, parity 200/200; реальный Groq ASR/WER/CER — NOT_VERIFIED | [VOICE_QA_REPORT.md](VOICE_QA_REPORT.md) |
| Безопасность | Security Gate 2.0 fast/release/deep расширен для NLP/поиска/embeddings/feedback/контекста/voice/архива; 1683 прежних + 16 новых security-тестов | [SECURITY_REGRESSION_REPORT.md](SECURITY_REGRESSION_REPORT.md), [SECURITY_COVERAGE_MATRIX.md](SECURITY_COVERAGE_MATRIX.md) |
| Производительность | RAM ≤ +1.48%, CPU ≤ +6.25%, p95 ≤ +3.20% (локально 5..25 профилей; полный 5..1000 — Linux CI exact SHA); soak 6.168 MiB | [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), [RESOURCE_USAGE_REPORT.md](RESOURCE_USAGE_REPORT.md) |
| Zero-cost | 0 ₽: только локальные инструменты, MIT E5 и бесплатные GitHub Actions; платные сервисы не подключались | [ZERO_COST_REPORT.md](ZERO_COST_REPORT.md) |

## Ограничения и следующий шаг

Реальный Groq ASR Live QA, production Live QA, 24-часовое наблюдение и root-проверки production требуют действий владельца и остаются `NOT_VERIFIED`. Комплект и staging проверены без остановки production; установка выполняется владельцем одной SSH-командой после отдельного разрешения. Подробнее: [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md), [DEPLOYMENT_PLAN.md](DEPLOYMENT_PLAN.md), [OWNER_ACTIONS.md](OWNER_ACTIONS.md), [RESIDUAL_RISKS.md](RESIDUAL_RISKS.md).
