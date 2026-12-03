# Откат 2.5.1

Модель отдельно: sudo systemctl stop telegram-journal-llm.service. Main Journal продолжает baseline; недоступность socket открывает fallback/circuit, архив не затрагивается. Для постоянного отключения задать JOURNAL_INTELLIGENCE_MODE=BASELINE в прежнем защищённом environment службы при плановом рестарте. Не удалять model tree, пока нужна диагностика; автоматической очистки нет.

Код откатывается на точный baseline b0. Использовать только Code rollback directory, напечатанный установщиком, не произвольный backup. Команда: sudo bash /opt/telegram-journal-releases/2.5.1/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/ИМЯ_ИЗ_ОТЧЁТА/code.

После остановки main проверяются control/SENDING/UNKNOWN и частично выполненные admin эффекты. При неопределённой доставке откат запрещён: старый код может повторить эффект. Не очищать ledger для обхода. Сначала выяснить исход на сторонеTelegram и сохранить evidence. После полного preflight отменяются только новые ожидающие briefing/deep-search карточки и производные intelligence jobs, которых старый код не понимает. Обычные очереди, архив, задачи, cursor и оригинальные ключи сохраняются. Старые systemd runtime/drop-in восстанавливаются из защищённого undo набора.

Database restore — отдельная аварийная операция из проверенного age backup после offline проверки ключей/integrity; code rollback сам базы назад не перематывает. Стенд обязан доказать backup decrypt/restore и повторный upgrade. Production restore здесь не выполнялся.
