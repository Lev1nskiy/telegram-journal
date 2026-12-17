# Phase II — отчёт о нулевой стоимости (Zero-Cost Security)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Все работы Phase II выполнены без платных сервисов, API, LLM, мониторинга,
подписок и новых серверов. Production VPS не масштабировался и не изменялся.
Использованы только локальные бесплатные инструменты и GitHub Actions в
публичном репозитории в пределах бесплатной квоты.

## 1. Использованные бесплатные инструменты

| Инструмент | Назначение | Стоимость |
|---|---|---|
| Python 3.12 stdlib / unittest | 1622 Phase II + 61 Phase I security-сценария, regression | 0 |
| Bandit 1.9.4 | статический анализ root/ops/tools (133 предупреждения) | 0 |
| pip-audit 2.10.1 | аудит lock-файлов зависимостей | 0 |
| собственный `security_gate_2562.py` | AST/secrets/workflows/deps/SBOM/coverage gate | 0 |
| CycloneDX SBOM (JSON) | инвентаризация 47 компонентов | 0 |
| GitHub Actions (public repo) | Linux regression, memory, lifecycle, Security Gate, flaky30, performance | 0 (free tier) |
| read-only SSH | диагностика VPS без изменений | 0 |
| синтетические HTTPX MockTransport/локальные SQLite | нагрузочные и функциональные проверки без сети | 0 |

Платные Groq/LLM/мониторинг/новые VM/подписки **не подключались**.

## 2. Меры Phase II и их стоимость

| Мера | Угроза | Стоимость | RAM/CPU/диск | Риск регрессии | Решение |
|---|---|---|---|---|---|
| `minimize` до control/owner + безопасный `ControlPlane.enqueue` | fatal DoS protected control | 0 | без роста | низкий, регрессии F1 | Внедрено |
| Отклонение mixed update envelopes | owner/lane mismatch | 0 | без роста | низкий | Внедрено |
| DNS public-check + pinned backend + bounded stream + strict UDS | SSRF/утечка ключа/DoS | 0 | минимальный CPU на DNS (кэшируется соединением) | средний, тесты F3 | Внедрено, LLM выключен по умолчанию |
| `hardened_opener` (no proxy/no redirect) + bounded sync response | токен через proxy/redirect | 0 | без роста | низкий, тесты F4 | Внедрено |
| Voice breaker probe release + policy v2 env fail-closed | вечный HALF_OPEN / fail-open scope | 0 | без роста | низкий, RR34 | Внедрено |
| Broadcast owner check + listing filter | cross-admin доступ | 0 | без роста | низкий, F5 | Внедрено |
| `clear_all_tasks` полный owner-scope + `BEGIN IMMEDIATE` | неполная очистка/гонка | 0 | без роста | низкий, F6 | Внедрено |
| Edge-case guards (`injection_flags`, archive text, MediaBudget, notifier) | падения/некорректный учёт | 0 | без роста | низкий | Внедрено |
| Security Gate 2.0 fast/release/deep + 3 workflow | повторяемость проверок | 0 | минуты CI | низкий | Внедрено |
| SBOM CycloneDX 1.5 | инвентаризация зависимостей | 0 | ~КБ | 0 | Внедрено |
| `ops/install_2562.sh` с auto-rollback | безопасная установка | 0 | минуты установки | средний (требует репетиции/разрешения) | Подготовлено, не применялось на production |
| Systemd hardened profile (1024/1536 MiB) | последствия компрометации | 0 | ограничение памяти; без ухудшения при ~608 MiB | средний до репетиции | Подготовлено, не применено |
| 16 `noble-updates` Ubuntu | уязвимости системных пакетов | 0 | короткое окно apt | средний | Предложено владельцу |
| Root preflight прав `/etc`/`/opt` | локальная ошибка прав | 0 | 0 | 0 | Предложено владельцу |
| Глобальная квота профилей | массовая регистрация | 0 | ограничение роста | меняет продуктовую модель | Не внедрялось, решение владельца |

## 3. Ограничения и честные статусы

- Экономия не достигается за счёт ослабления безопасности: privacy-гейты,
  attestation policy v2, fail-closed проверки и шифрование сохранены.
- GitHub Actions бесплатны для публичного репозитория; при переводе в private
  лимиты минут нужно учитывать отдельно (это не менялось).
- Реальный Groq ASR/Live QA и внешний LLM не запускались; финансовых затрат
  нет, статус `NOT_VERIFIED` до действий владельца.
- Production не изменялся; `installed.json` и `DEPLOYMENT_VERIFIED` не
  затрагивались.
