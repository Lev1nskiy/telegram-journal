# Zero-Cost Report 2.5.7 RC

## Итог

**Дополнительные расходы: 0 рублей.** Платные LLM/embedding API, подписки, платные базы данных, мониторинг, дополнительные серверы и повышение тарифа VPS не подключались; автоматический переход на платный тариф Groq исключён существующими privacy/attestation/limit механизмами.

## Использованные бесплатные компоненты

| Компонент | Условия | Использование |
|---|---|---|
| Python 3.12 stdlib + существующие pinned зависимости | open source, без новых runtime-зависимостей | Memory 2.0, Search intent, отчёты, gate, kit |
| `intfloat/multilingual-e5-small` (`e5-small-int8`) | MIT, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, SHA-256 `dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88` (model.onnx) и `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39` (tokenizer.json) | локальный CPU ONNX Deep Search; веса не коммитятся в Git, скачиваются с проверкой SHA |
| espeak-ng (`espeakng-loader==0.2.4`) + ffmpeg (только authoring Voice fixtures) | open source; не runtime-зависимость бота и не локальный ASR | 200 синтетических OGG; не включает платные сервисы |
| GitHub Actions (`ubuntu-24.04` hosted) | существующий бесплатный CI проекта; pinned actions только чтение | Linux regression/memory/lifecycle/performance/flaky30/security gate |
| Локальные Windows-прогоны | без внешних API | portable regression, memory/search/voice/soak/security проверки |
| Groq Free tier | существующие бесплатные лимиты `10 RPM / 100 RPD / 1800 ASH / 7200 ASD`, ZDR attestation | реальные внешние запросы в 2.5.7 **не выполнялись** (0 расходов); Live QA остаётся владельцу |

## Контроль отсутствия скрытых расходов

- Новые зависимости не добавлены в `requirements.lock`/`requirements-nlp.lock`; `espeakng-loader`/`imageio-ffmpeg` использованы только вне runtime (authoring fixtures) и не входят в SBOM runtime.
- Модель E5 уже была частью поисковой архитектуры 2.5.x; её revision/лицензия/SHA-256 зафиксированы в `search_models.json` и `SBOM_257.cdx.json`; никаких платных embedding API нет.
- Внешний текстовый LLM отключён по умолчанию и в тестах использован только mock transport; Groq ASR в автоматических проверках не вызывался. Отсутствие немедленного списания не трактуется как гарантия будущих условий — актуальные Free/ZDR условия должен подтвердить владелец перед реальным Voice Live QA.
