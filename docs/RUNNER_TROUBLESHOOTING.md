Основной процесс не требует runner: см. SIMPLE_RELEASE_PROCESS.md. Ниже только диагностика существующей необязательной VM.

# Диагностика journal-ci

После административных изменений сначала вручную запустить Runner Preflight. В report.json проверить MemAvailable >=4300 МиБ для тяжёлых проверок, disk >=5 ГБ, passwordless_sudo=false, user_cgroup_verified=true. Ожидаемые kernel значения: cpu.max = 200000 100000 (либо эквивалентное отношение 2), memory.max = 3984588800, memory.swap.max = 0.

Если нет user bus, под journalci, когда runner свободен:

```bash
runner_uid=$(id -u journalrunner)
sudo install -d -m 755 "/etc/systemd/system/user@${runner_uid}.service.d"
printf '[Service]\nDelegate=cpu memory pids\n' | sudo tee "/etc/systemd/system/user@${runner_uid}.service.d/50-journal-ci.conf" >/dev/null
sudo systemctl daemon-reload
sudo loginctl enable-linger journalrunner
sudo systemctl start "user@${runner_uid}.service"
```

Проверка под journalrunner, без sudo:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
systemd-run --user --wait --collect /usr/bin/true
free -h
df -h "$HOME"
```

Если venv недоступен, под journalci установить только пакет: `sudo apt-get update && sudo apt-get install -y python3-venv`. Повторить workflow, не менять права journalrunner.

При ACTUAL_AVAILABLE_RAM_INSUFFICIENT завершить посторонние нагрузки и проверить фактическую память VM; не уменьшать порог. При MODEL_CACHE_BUDGET дождаться свободного runner и удалить только проверенные неиспользуемые assets из ~/.cache/telegram-journal-ci/models. Повреждённые SHA256 assets скачиваются заново автоматически. Ошибка GitHub billing относится к GitHub-hosted fallback и не разрешает перенос sudo jobs на journal-ci.

cgroup-enforcement.json содержит измеренное среднее число CPU cores и nr_throttled. resource-profile.json содержит memory.peak, memory.events и memory.swap.peak. PASS требует точного профиля, наблюдаемого throttling, отсутствия OOM и swap. Порог 2,25 cores в коротком probe учитывает периоды измерения, kernel quota остаётся ровно 200%. Это не преднамеренный OOM-тест и не доказательство memory pressure на верхней границе.

После отмены проверить собственные user units: `systemctl --user list-units 'journal-ci-*'`. Останавливать только unit конкретного отменённого run: `systemctl --user stop journal-ci-RUN_ID-ATTEMPT.service`. Не использовать широкую очистку процессов/каталогов. Новые VM для привилегированных проверок не требуются. Если подходящего уже существующего изолированного Linux стенда нет, результат NOT_VERIFIED; на production разрушительные испытания не выполнять.
