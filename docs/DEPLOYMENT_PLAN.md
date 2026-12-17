# Deployment Plan 2.5.7 RC

## Текущее состояние

- Production: **не изменялся**, `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`. Предыдущий production baseline — `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`), manifest SHA-256 `8e1f4ce1dd491f1119e8f535c003784e36ec66f796f8ea89b297af218312e210`.
- Комплект `dist/2.5.7/` собирается из точного опубликованного SHA: `source.zip` (ZIP comment = commit), `manifest.json`, `evidence.json`, `review.json`, `SHA256SUMS`, `verify_kit.py`, `INSTALL.md`, `ROLLBACK.md`, `USER_ANNOUNCEMENT.md`, 30 отчётов в `reports/`.
- Staging на VPS (непривилегированная staging-область `/home/journaladmin/rc257-kit-<sha>` + обёртка `rc257-deploy-<sha>.sh`) проверяется отдельно до production-установки; production не затрагивается.

## Предусловия и порядок установки

1. Владелец проверяет `review.json`/`evidence.json`, отдельно разрешает установку точного SHA и условия Groq Free/ZDR (для реального Voice Live QA).
2. Готовая одна SSH-команда для Windows PowerShell запускает root-обёртку из staging; пароль sudo владелец вводит непосредственно в терминале (не в чате, не в скрипте). Обёртка проверяет staging SHA-256/`verify_kit.py`, делает preflight (root-ownened пути, age recipient, старый runtime, `/etc/telegram-journal/story.json` 0600, активную службу, текущий manifest baseline, диск ≥1 GiB, память ≥256 MiB, staging распаковку в `/opt/telegram-journal-releases/2.5.7`).
3. Backup: до остановки службы создаётся и проверяется зашифрованный `application-*.tar.gz.age`; `RC257_ROLLBACK_DIR` и backup фиксируются в выводе; `installed.json` не перезаписывается.
4. Установка: остановка службы → `ops/release_files.py install` с полным code-only undo descriptor → проверка manifest → `ops/migrate_257.py` дважды (идемпотентность) → drop-in `zzz-2.5.7.conf` (`Description=Telegram Journal 2.5.7 RC`, runtime `/opt/journal-runtime-2.5.7/bin/python`) → запуск → Health/Recovery Gate → стабильность 10 c `MainPID`/`NRestarts=0` → SQLite/Vault quick_check → очереди/outbox → deployment smoke → отчёт `result.json` со статусом `INSTALLED_PENDING_LIVE_QA`.
5. При критическом сбое автоматический `restore` останавливает службу, возвращает код 2.5.6.2, проверяет baseline manifest, drop-in, Health/Recovery и печатает `RC257_ROLLED_BACK`; при неоднозначных доставках rollback блокируется до разбора.
6. После технической установки владелец выполняет [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md) и 24-часовое наблюдение; только затем возможно `DEPLOYMENT_VERIFIED`.

## Запреты

Не изменять production до отдельного разрешения; не отправлять массовые объявления; не менять SSH/firewall/systemd hardening/Ubuntu/ключи в рамках установки приложения; не обходить root-проверки и не запрашивать пароль sudo в чате. Инфраструктурная защита VPS — отдельно согласуемое направление.
