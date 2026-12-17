# Rollback Report — 2.5.7.1 RC

- **Автоматический rollback:** при критическом сбое `ops/install_2571.sh` останавливает службу, запускает `prepare_rollback_2511.py --previous-version <фактическая предыдущая версия>`, восстанавливает code-only undo descriptor (`release_files.py rollback`), проверяет manifest фактической предыдущей версии (`2.5.6.2` или `2.5.7`), удаляет новый drop-in `zzz-zz-2.5.7.1.conf`, сохраняет `installed.json`, проверяет Health/Recovery. Rollback привязан к фактическому baseline, а не к жёстко заданному номеру.
- **Плановый rollback:** `sudo /bin/bash /opt/telegram-journal-releases/2.5.7.1/ops/install_2571.sh rollback <RC2571_ROLLBACK_DIR>` (или через VPS wrapper `rollback`); `RC2571_ROLLBACK_DIR` печатается установщиком; wrapper хранит marker `rc2571-latest`.
- **Сохранение данных:** code rollback возвращает только код/конфиг, сохраняя текущие БД, архив, задачи, настройки, feedback и ключи; полное восстановление старого снимка — отдельная операция и может потерять новые события, поэтому не выполняется автоматически.
- **Story Insights:** перед плановым откатом владелец отзывает сеансы Story Insights в Telegram (при аварии — через «Устройства»).
- **Проверки:** Linux lifecycle rehearsal выполняет rollback guard (UNKNOWN delivery отказан), rollback, validate/bytes, runtime Health/Recovery, reinstall для обоих baseline; артефакт `rc2571-lifecycle`.
- **Ограничение:** production rollback не выполнялся; статус production — NOT_DEPLOYED.
