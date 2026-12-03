# Fast Deployment Pipeline V1

Три уровня: полная CI-регрессия и runtime stands; preflight/smoke перед остановкой; recovery/health/receipt после запуска. Backup age, оригинальные ключи, immutable runtime, root-owned stage, baseline sidecar, flock и rollback guard не пропускаются.

VERIFIED_FAST разрешён только после `ops/ci_evidence.py`: GitHub HTTPS подтверждает exact SHA, repository ID, baseline/profile, workflow ID/path/hash, producer hashes, actual required jobs, artifact digest, реальный test count, PASS outcomes и отсутствие skip. Для production BASELINE дополнительно обязателен завершённый full systemd stand того же SHA.

FULL_LOCAL запускает весь текущий unittest набор. Он использует только защищённый cache ранее онлайн-проверенного CI evidence того же SHA/manifest/policy; отсутствие специализированного CI не заменяется локальными тестами. Изменение политики аннулирует cache. JSON рядом с архивом и env-флаг не разрешают skip.

На быстром пути выполняются 36 настоящих smoke tests и проверка реального E5. Полный и fast stands разнесены: fast зависит от завершённых CI/full, не от собственного незавершённого run. Сравнение стоимости — по tests phase защищённого журнала, а не по общему времени скачивания весов.
