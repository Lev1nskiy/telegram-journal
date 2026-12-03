# Безопасность runner и evidence

journalrunner не получает sudo, docker/lxd/incus-admin, production SSH/Telegram/encryption keys или реальные переписки. Actions checkout закреплён SHA, persist-credentials=false, права токена contents:read; upload-artifact закреплён SHA. Модельный cache содержит только публичные сверенные SHA256 assets. Secrets и содержимое переменных авторизации в отчёты не выводятся.

Внешняя root-owned CI policy сохраняется вне релиза; каждый родитель, policy, token и cache проверяются на root ownership, отсутствие symlink и group/world write. Запрещены пересчёт доверия самим релизом и принятие локального JSON PASS вместо GitHub HTTPS metadata/artifact digest.

Проверяются exact SHA/repository/workflow identity и revision, hashes producer scripts, обязательные jobs и steps, provenance отчёта, manifest, expiry и artifact digest. Дополнительные workflow проходят такую же проверку runner provenance. kind github-hosted отвергает self-hosted labels. kind self-hosted-persistent разрешён исключительно для NONPRIVILEGED и требует точный id/name плюс labels. Production VERIFIED_FAST/FULL_LOCAL отвергают persistent evidence.

Для self-hosted-disposable одного label недостаточно: внешняя root policy закрепляет runner id/name, публичный Ed25519 ключ и разрешённые template digests. Подписанный permit связан с конкретным SHA/run/repository и VM boot/machine id, сроком до двух часов. Повторное использование для другого запуска, коммита, машины или просроченного разрешения блокируется. Этот контракт проверяется тестами; инфраструктура одноразового административного запуска ещё требует подготовки владельцем. Не выдавать это за выполненные install/isolation gates.

Сигналы отмены и runtime deadline ограничивают жизнь тестовых процессов. Не запускать одновременно другие нагрузки вручную: concurrency GitHub не управляет посторонними процессами VM. При подозрении на компрометацию остановить runner, отозвать его регистрацию и восстановить VM из доверенного образа; результаты до расследования не считать доказательством допуска.
