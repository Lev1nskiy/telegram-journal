# Откат 2.5.1.1 в 2.5.1

Поддерживается только точный ранее установленный baseline 2.5.1, сохранённый текущим installer code-backup. Не используйте произвольный git reset или каталог другого deployment.

```bash
sudo bash /opt/telegram-journal-releases/2.5.1.1/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/release-XXXXXXXX/code
```

Нужен реальный path из успешной попытки; placeholder не копировать буквально. Проверяются root-owned backup/parents, baseline sidecar и остановленный процесс. `prepare_rollback_2511.py` делает read-only preflight всех профилей и блокирует SENDING/UNKNOWN. Не требуется вручную удалять durable inbox, очереди или ключи.

Новая версия и 2.5.1 совместимы по архиву, задачам, Morning Briefing и UI queues. Производный search index пересоздаётся старым кодом по compatibility hash. age backup с исходными ключами сохраняется отдельно; фактическое decrypt/restore проверяется на disposable stand.

После неудачного recovery автоматический возврат кода не обходится: кандидат может остаться остановленным для разбора UNKNOWN. Сначала status.json/recovery.json и журнал, затем отдельное решение владельца. Повторная отправка неоднозначной доставки запрещена.
