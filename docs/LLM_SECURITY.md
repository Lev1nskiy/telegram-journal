# Безопасность локального inference

LLM не получает базы, ключи, Telegram token, SQL, filesystem инструменты или Telegram tools. Передаются только повторно разрешённые сообщения и минимальные task refs. Отдельный journal-llm, nologin, Unix socket /run/telegram-journal-llm/inference.sock, каталог0750/socket0660, отдельная client group. Provider проверяет тип/владельца/права socket и защищённый root registry; удалённый endpoint не поддерживается. HTTP proxy из окружения выключен.

systemd: NoNewPrivileges, ProtectSystem=strict, ProtectHome, PrivateTmp/Devices, без capabilities, AF_UNIX only, IPAddressDeny=any, archive/config/backups недоступны. Ресурсные пределы не позволяют LLM распоряжаться главным unit. Основной установщик не вызывает LLM installer. Никаких загрузок весов из main runtime. Источники и SHA закреплены; скачивание через временный файл, ограничение размера и hash до atomic replace.

Логи не содержат production prompt/output. Development benchmark сохраняет только синтетические поля; frozen/validation raw outputs не сохраняются. Shadow предложения шифруются, TTL≤1ч и срока источника, cache связан с областью доступа; source deletion очищает mapping. Prompt injection не обходит прикладной валидатор. Реальный systemd UID/socket/network/OOM тест использует синтетический backend и отдельно маркируется: он доказывает изоляцию процесса, а не качество настоящей модели.
