# Phase II — systemd hardening profile (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Статус production: **hardening drop-in не применялся**. Production остаётся
на `2.5.6.1 RC` с существующим drop-in `zzz-2.5.6.1.conf`.

## 1. Фактическое состояние production (read-only)

- `telegram-journal.service`: active/running, `NRestarts=0`, запуск от
  пользователя `journal`, `ProtectSystem=strict`, `ProtectHome=yes`,
  `PrivateTmp=yes`, `NoNewPrivileges=yes`, `UMask=0077`,
  `StateDirectory=telegram-journal-stories`.
- `CapabilityBoundingSet` фактически полный; отсутствуют ограничения
  kernel/control-group/SUID/realtime/address-family и memory limits.
- `systemd-analyze security`: `8.3 EXPOSED`.
- Фактическое потребление: cgroup `MemoryCurrent≈603–615 MiB`, RSS≈608 MiB,
  `TasksCurrent=11`. Ранее снятый срез ~134 MiB устарел: после 2.5.6.1
  потребление выросло, поэтому прежние лимиты 512/768 MiB были бы опасны.

## 2. Изменения подготовленного профиля `ops/telegram-journal-hardened.conf`

Профиль сохраняет обязательные для работы `LoadCredential` и
`StateDirectory`, добавляет ограничения:

| Директива | Значение | Назначение |
|---|---|---|
| `MemoryHigh` | `1024M` | мягкий порог выше фактических ~608 MiB |
| `MemoryMax` | `1536M` | жёсткий предел с запасом на пики/миграцию |
| `MemorySwapMax` | `0` | не вытеснять чувствительные данные в swap |
| `CapabilityBoundingSet` | пусто | убрать все capabilities у процесса |
| `AmbientCapabilities` | пусто | не выдавать capabilities |
| `NoNewPrivileges` | `yes` | запрет повышения привилегий |
| `ProtectSystem` / `ProtectHome` | `strict` / `yes` | read-only системные пути |
| `ProtectKernelTunables/Modules/Logs` | `yes` | защита ядра |
| `ProtectControlGroups` | `yes` | защита cgroup-иерархии |
| `RestrictSUIDSGID` / `RestrictRealtime` | `yes` | запрет SUID/SGID и realtime |
| `RestrictAddressFamilies` | `AF_UNIX AF_INET AF_INET6` | только необходимые семейства |
| `SystemCallArchitectures` | `native` | без 32-bit syscall ABI |
| `LockPersonality` / `MemoryDenyWriteExecute` | `yes` | базовое усиление |
| `PrivateDevices` | `yes` | без доступа к устройствам |
| `LoadCredential=journal-story:/etc/telegram-journal/story.json` | безусловно | требует наличия `story.json` (как release drop-in) |
| `StateDirectory=telegram-journal-stories`, `StateDirectoryMode=0700` | сохранено | Vault остаётся в защищённом каталоге |

`LoadCredential` указывает на root-only `story.json`; если файл отсутствует
или права неверны, unit не стартует. Поэтому перед применением обязательна
репетиция на изолированном стенде/копии и проверка наличия файла.

## 3. Проверки

- `qa/security_gate_2562.py --level fast` — проверка `systemd_hardening_profile`
  PASS (наличие ключевых директив, отсутствие опасных послаблений).
- Linux lifecycle rehearsal 2.5.6.2 применяет отдельный release drop-in
  (`ExecStart` на runtime 2.5.6.2 и `LoadCredential`), а не полный hardening
  profile; изолированная установка/health/rollback/reinstall проверяется в CI
  (`rc2562.yml`, артефакт lifecycle). Результат на точном SHA фиксируется в
  `evidence.json` (`lifecycle`).
- `systemd-analyze security` на production после применения не запускался и
  остаётся `NOT_VERIFIED`.

## 4. Порядок безопасного применения (только по решению владельца)

1. Отдельное разрешение владельца на точный SHA и изменение systemd.
2. Резервная копия текущих drop-in (`systemctl cat`, файлы в
   `/etc/systemd/system/telegram-journal.service.d/`), фиксация `installed.json`
   как есть.
3. Проверить `systemd-analyze verify` и `systemctl show` на копии/стенде;
   убедиться в наличии `/etc/telegram-journal/story.json` (0600 root) и
   `StateDirectory`.
4. Применить drop-in, `daemon-reload`, restart, проверить active/running,
   `NRestarts=0`, `HEALTHY/READY`, `MemoryCurrent` ниже `MemoryHigh=1024M`,
   `CapabilityBoundingSet` пуст, `systemd-analyze security` улучшился.
5. При проблеме — удалить drop-in, `daemon-reload`, restart; откат кода не
   требуется. `MemorySwapMax=0` и `MemoryMax=1536M` при риске OOM
   пересматриваются владельцем по факту наблюдения.

## 5. Остаточный риск

До применения профиля production сохраняет расширенные capabilities и
оценку `8.3 EXPOSED`. Это не remote-exploit само по себе, но увеличивает
последствия компрометации процесса `journal`. Статус: `NOT_VERIFIED`
(применение), рекомендация — отдельным решением после репетиции.
