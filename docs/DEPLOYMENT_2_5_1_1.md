> Актуальное решение владельца: [простой локальный процесс](SIMPLE_RELEASE_PROCESS.md), [ручной деплой без Actions](LOCAL_DEPLOYMENT.md). Обязательные инфраструктурные требования ниже относятся к историческому CI пути; новый LOCAL_VERIFIED использует независимое внешнее одобрение, без GitHub API. Продуктовые quality gates и статус NO_GO сохраняются.

# Ручная установка кандидата

Текущий допуск смотрите в `DEPLOYMENT_READINESS_2_5_1_1.md`: пока NO_GO, production не обновлять. Ни одна команда установки в этой работе на VPS не запускалась.

После закрытия gates владелец просматривает exact commit и manifest, подготавливает отдельный защищённый stage `/opt/telegram-journal-releases/2.5.1.1`. Stage и каждый родитель root-owned, без group/world write; рекурсивный chmod всего /opt не нужен. Установщик откажется до release Python при недоверенном пути. Код приложения остаётся `/opt/telegram-journal/app`; новый immutable runtime — `/opt/journal-runtime-2.5.1.1`.

Обязателен точный baseline 2.5.1 `8e2b0a0...`, оригинальные ключи и публичный age recipient. Trust policy/token устанавливаются отдельно по `DEPLOYMENT_EVIDENCE_TRUST.md`.

Пример синтаксиса после допуска (SHA/recipient берутся из проверенного пакета):

```bash
sudo bash /opt/telegram-journal-releases/2.5.1.1/ops/install_candidate.sh AGE_PUBLIC_RECIPIENT REVIEWED_40_HEX_SHA --ci-evidence /etc/telegram-journal/ci-evidence.json
```

Для FULL_LOCAL сначала нужна онлайн-верификация evidence с сохранением защищённого cache; затем тот же вызов без двух последних аргументов. Backup/recovery/receipt и отсутствие announcements обязательны в обоих режимах.


## Собственный CI journal-ci

См. [инструкцию runner](SELF_HOSTED_RUNNER.md), [архитектуру](CI_ARCHITECTURE.md), [безопасность](RUNNER_SECURITY.md) и [диагностику](RUNNER_TROUBLESHOOTING.md). Непривилегированный QA на journal-ci не заменяет LLM isolation и реальный FULL_LOCAL/VERIFIED_FAST install/rollback в одноразовом административном стенде. До новых exact-SHA артефактов текущие проверки NOT_VERIFIED; итоговый продуктовый статус NO_GO сохраняется. Production deployment и merge не выполняются. Существующие команды ручного деплоя применимы только после независимого допуска всех обязательных gates.
