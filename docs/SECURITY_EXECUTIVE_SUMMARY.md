# Telegram Journal — краткий итог ночного security-аудита (2.5.6.1)

Дата: 2026-12-17. Ветка: `opencode/security-hardening` (отдельно от
`opencode/2.5.6.1`; production не изменялся). Основание: `2.5.6.1 RC`,
коммит `aaeae82b03f7459d23830505e24dd7257c3af161`.

## Что сделано

- Проведён сквозной аудит авторизации и межпрофильной изоляции, Telegram
  ingress/callbacks, файлов и медиа, SQLite/шифрования, Task Manager и
  очистки задач, LLM/Prompt Injection, Voice/Groq, Story Insights/Vault,
  Broadcast Manager, Recovery, deployment/release-скриптов, GitHub Actions,
  systemd и production-инфраструктуры (read-only).
- Подтверждено и исправлено **8** проблем безопасности:
  - **2 High (P1)**: подавление очереди ingress чужим Business-сообщением с
    owner-командой; падение/застревание ingress на некорректных Telegram
    payload/callback;
  - **4 Medium (P2)**: квадратичный ReDoS в разборе whitespace;
    необработанные ошибки callback action; Supply Chain hardening GitHub
    Actions; проверка remote LLM URL;
  - **2 Low (P3)**: неограниченный рост истёкших task tombstones/feedback;
    наследование proxy-окружения аварийным notifier.
- Первичная гипотеза о same-second watermark (TJ-SEC-2026-003) признана
  **false positive** после проверки контракта и Linux memory gate: новое
  сообщение с новым `message_id` в ту же секунду допускается продуктовым
  контрактом, а replay очищенного источника блокируется tombstone. Попытка
  ужесточить проверку до `stamp <= watermark` уронила `qa/clear_mass_256.py`
  и была откатана; тест теперь проверяет блокировку replay старого источника.
- Добавлен отдельный **Security Regression Suite**: 61 тест
  (`qa/test_security_regression_2561.py`) и бесплатный статический
  **Security Gate** (`qa/security_gate_2561.py`, workflow
  `.github/workflows/security-gate-2561.yml`).
- Linux CI на точном чистом SHA ветки: security gate (manifest, security
  suite, static gate, pip-audit) PASS; native Linux regression 1494/1494
  PASS, memory gates PASS, lifecycle rehearsal PASS (Ubuntu 24.04, Python
  3.12; artifacts привязаны к `GITHUB_SHA`).
- Подготовлен **SBOM CycloneDX 1.5** (`docs/SBOM_2561.cdx.json`, 47
  компонентов: Python-зависимости и закреплённые GitHub Actions).
- Подготовлен опциональный systemd hardening drop-in
  (`ops/telegram-journal-hardened.conf`); **на production он не применялся**.

## Таблица находок

| Критичность | Найдено | Исправлено | Осталось (подтверждённые) |
|---|---:|---:|---:|
| Critical | 0 | 0 | 0 |
| High | 2 | 2 | 0 |
| Medium | 4 | 4 | 0 |
| Low | 2 | 2 | 0 |

Отдельно: **2 false positive** после ручной проверки — TJ-SEC-2026-003
(документированная граница watermark, см. выше) и TJ-SEC-2026-010
(срабатывания Bandit B608/B310/B103).

Остаточные риски и непроверенные области ведутся как `NOT_VERIFIED` (без
статуса `ACCEPTED_RISK` от имени владельца): внешние Groq ZDR/тариф
подтверждаются только владельцем; реальный Telegram/Groq Live QA не
выполнялся; применение systemd hardening на production и production-права
root-каталогов нельзя было проверить без sudo/записи; общий лимит числа
профилей остаётся эксплуатационным ограничением.

## Что важно владельцу

1. **Production сейчас**: `2.5.6.1 RC` в состоянии
   `INSTALLED_PENDING_LIVE_QA`; этот аудит его не менял, `DEPLOYMENT_VERIFIED`
   не создавался, массовые уведомления не отправлялись.
2. **Перед деплоем security-кандидата** Linux regression/memory/lifecycle,
   manifest и security gate уже PASS на точном SHA ветки; всё ещё нужны
   отдельное решение владельца, штатный backup/rollback и реальный Live QA
   по регламенту. Production не изменялся.
3. **Бесплатные действия на VPS** (по желанию владельца, не автоматически):
   установить 41 ожидающее обновление Ubuntu; применить проверенный
   hardening drop-in после lifecycle-репетиции; убрать устаревшие drop-in
   файлы старых версий после проверки.
4. **Не требуется** возвращать еженедельный TTL attestation, покупать
   платные сервисы или ослаблять privacy-гейты.

Детали: [полный отчёт](SECURITY_AUDIT_REPORT.md),
[модель угроз](THREAT_MODEL.md),
[реестр находок](SECURITY_FINDINGS.json),
[QA-отчёт](SECURITY_QA_REPORT.md),
[инфраструктура](SECURITY_INFRASTRUCTURE_REPORT.md),
[план нулевой стоимости](SECURITY_COST_ZERO_PLAN.md),
[приватность](SECURITY_PRIVACY_REPORT.md),
[реагирование](SECURITY_INCIDENT_RESPONSE.md),
[матрица покрытия](SECURITY_COVERAGE_MATRIX.md).
