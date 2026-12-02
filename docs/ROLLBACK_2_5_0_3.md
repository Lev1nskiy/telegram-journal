# Откат 2.5.0.3

Автоматический возврат к известному неисправному 2.5.0.2 запрещён. При recovery gate FAIL установщик сохраняет candidate и структурированный recovery.json, останавливает службу, выводит точный путь backup и действия оператора.

Не удалять inbox, jr_sends, jr_control, account_update, jr_admin_effects, cursor и исходные ключи. UNKNOWN не превращать в PENDING вручную. Перед откатом guard проверяет все профили: SENDING/UNKNOWN обычной доставки, PENDING/SENDING/UNKNOWN служебной доставки и частичный admin запрещают переход к коду без достаточной дедупликации.

Команда ниже допустима только после отдельного анализа конкретного recovery.json и устранения неоднозначных эффектов оператором:

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.5.0.3/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/release-EXACT/code
```

Указать реальный путь из лога, не выполнять placeholder. Откат code-only не заменяет базы и ключи. Для восстановления backup использовать age identity владельца, отдельный каталог и сначала проверить целостность/дешифрование; не накладывать backup на работающую службу. Реальная процедура backup/decrypt/restore/rollback/reupgrade проверяется на одноразовых VM.
