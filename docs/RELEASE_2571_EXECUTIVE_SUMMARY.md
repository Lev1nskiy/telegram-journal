# Telegram Journal 2.5.7.1 RC — Executive Summary

**Search Intelligence & Reliability Hotfix** — техническая готовность **READY_TO_DEPLOY**, разрешение владельца **PENDING**, production **NOT_DEPLOYED** (не изменялся).

- Рабочая версия-источник: `2.5.7 RC`, SHA `a805021fcb98281419248769ed8a89caee4761cc`; production baseline: `2.5.6.2 RC`, SHA `0774083d7dea492fcc6c256dae2855ca7dc066a4`.
- Ветка: `opencode/2.5.7.1`. Точный финальный SHA привязывается в `evidence.json`/`review.json` комплекта `dist/2.5.7.1/`; отчёты не содержат самоссылающийся SHA.
- Главный результат: на замороженном независимом holdout **1000 запросов** (680 answerable, 320 no-answer) достигнуты: Correct Empty Rate **1.0000**, False Result Rate **0.0000**, Hit Rate@5 **1.0000**, Recall@5 **1.0000**, Returned Result Precision **1.0000**, MRR **1.0000**, nDCG@5 **1.0000**.
- Исправлена первопричина 2.5.7: E5 cosine 0.825 пропускал семантически близкие, но нерелевантные сообщения, а RRF/порог не проверяли релевантность и принудительно отдавали Top-K. В 2.5.7.1 добавлен локальный адаптивный relevance gate (`search_relevance_gate.py`) с hard-veto по идентификаторам/датам/отрицаниям и калиброванной гибридной оценкой; пустая выдача — валидный результат.
- Память: Precision **1.0000**, Recall **0.9777**, FPR **0.0000**, mandatory **32/32** — достижения 2.5.7 сохранены без изменений алгоритма; 12 FN проанализированы отдельно без подгонки под holdout.
- Голос: reference-transcript pipeline Precision **1.0000**, Recall **1.0000**, parity **200/200**, 200 синтетических OGG; реальный Groq ASR/WER/CER/acoustic — **NOT_VERIFIED** (внешний блокер, условия не подтверждены владельцем).
- Архив: Archive QA **63/63 PASS**; архив и поисковый индекс согласованы при удалении/редактировании/отзыве доступа.
- Безопасность: 1683 прежних security-сценария и 16 тестов 2.5.7 сохранены; добавлены **197** новых сценариев 2.5.7.1 (8 категорий, включая изоляцию поиска, индекс, gate/ReDoS/инъекции, ресурсы); Security Gate fast/release/deep — PASS (финальные артефакты в `evidence.json`).
- Производительность: бюджеты ≤+10% RAM/CPU/p95/p99 относительно 2.5.7 RC проверяются `qa/benchmark_performance_2571.py` (5..1000) и soak; дополнительные расходы **0 ₽**.
- Комплект: `dist/2.5.7.1/` (`source.zip`, `manifest.json`, `evidence.json`, `review.json`, `SHA256SUMS`, `verify_kit.py`, INSTALL/ROLLBACK/announcement, 36 отчётов/SBOM); staging на VPS проверяется отдельно; одна SSH-команда установки и одна команда отката — в итоговом отчёте и `INSTALL.md`/`ROLLBACK.md`.
- Production Live QA, 24-часовое наблюдение, реальный ASR, production root/systemd hardening и Google Drive Workspace остаются `NOT_VERIFIED` до действий владельца.
