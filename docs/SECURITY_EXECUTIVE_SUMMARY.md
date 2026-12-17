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
- Подтверждено и исправлено **9** проблем безопасности:
  - **2 High (P1)**: подавление очереди ingress чужим Business-сообщением с
    owner-командой; падение/застревание ingress на некорректных Telegram
    payload/callback;
  - **5 Medium (P2)**: обход watermark очистки задач в ту же секунду;
    квадратичный ReDoS в разборе whitespace; необработанные ошибки callback
    action; Supply Chain hardening GitHub Actions; проверка remote LLM URL;
  - **2 Low (P3)**: неограниченный рост истёкших task tombstones/feedback;
    наследование proxy-окружения аварийным notifier.
- Добавлен отдельный **Security Regression Suite**: 61 тест
  (`qa/test_security_regression_2561.py`) и бесплатный статический
  **Security Gate** (`qa/security_gate_2561.py`, workflow
  `.github/workflows/security-gate-2561.yml`).
- Подготовлен **SBOM CycloneDX 1.5** (`docs/SBOM_2561.cdx.json`, 47
  компонентов: Python-зависимости и закреплённые GitHub Actions).
- Подготовлен опциональный systemd hardening drop-in
  (`ops/telegram-journal-hardened.conf`); **на production он не применялся**.

## Таблица находок

| Критичность | Найдено | Исправлено | Осталось (подтверждённые) |
|---|---:|---:|---:|
| Critical | 0 | 0 | 0 |
| High | 2 | 2 | 0 |
| Medium | 5 | 5 | 0 |
| Low | 2 | 2 | 0 |

Остаточные риски и непроверенные области ведутся как `NOT_VERIFIED` (без
статуса `ACCEPTED_RISK` от имени владельца): внешние Groq ZDR/тариф
подтверждаются только владельцем; полный root/systemd/Vault lifecycle
проверяется в Linux CI/lifecycle на финальном SHA; production-права
root-каталогов нельзя было проверить без sudo/записи; общий лимит числа
профилей остаётся эксплуатационным ограничением.

## Что важно владельцу

1. **Production сейчас**: `2.5.6.1 RC` в состоянии
   `INSTALLED_PENDING_LIVE_QA`; этот аудит его не менял, `DEPLOYMENT_VERIFIED`
   не создавался, массовые уведомления не отправлялись.
2. **Перед деплоем security-кандидата** нужны обычные gates на точном SHA:
   Linux regression/memory/lifecycle, manifest, security gate, затем
   отдельное решение владельца и штатный backup/rollback.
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
