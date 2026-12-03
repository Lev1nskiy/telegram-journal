> Актуальное решение владельца: [простой локальный процесс](SIMPLE_RELEASE_PROCESS.md), [ручной деплой без Actions](LOCAL_DEPLOYMENT.md). Обязательные инфраструктурные требования ниже относятся к историческому CI пути; новый LOCAL_VERIFIED использует независимое внешнее одобрение, без GitHub API. Продуктовые quality gates и статус NO_GO сохраняются.

# Доверие CI evidence

Trust root находится вне bundle: `/etc/telegram-journal/ci-trust.json`, root-owned, без group/world write; private GitHub read token — `/etc/telegram-journal/github-actions.token`, 0600. Политика не устанавливается из релизного архива автоматически. Владелец независимо сверяет repository/workflow IDs и SHA256 workflow/producer файлов с просмотренным commit.

Evidence содержит ссылки run/artifact, SHA, baseline, profile и hash SHA256SUMS. Проверяющий получает метаданные и архив от api.github.com, проверяет digest ZIP и содержимое report.json. Authorization не пересылается на blob redirect. При недоступном API нет VERIFIED_FAST. Ошибка не печатает токен/HTTP body.

Production policy требует additional_workflows с full installation stand, его exact SHA, обязательными jobs и install/rollback/reupgrade/backup-restore checks. Test-only BASELINE_STAND не принимается в production. Кэш в `/var/lib/telegram-journal-ci` создаётся только после онлайн-проверки и привязан к policy hash/сроку.

GitHub attestations для private repositories требуют Enterprise Cloud: https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations . Наличие этого тарифа не подтверждено, поэтому выбран HTTPS metadata + protected external policy. Подписанный сторонним offline ключом QA bundle пока не реализован.


## Собственный CI journal-ci

См. [инструкцию runner](SELF_HOSTED_RUNNER.md), [архитектуру](CI_ARCHITECTURE.md), [безопасность](RUNNER_SECURITY.md) и [диагностику](RUNNER_TROUBLESHOOTING.md). Непривилегированный QA на journal-ci не заменяет LLM isolation и реальный FULL_LOCAL/VERIFIED_FAST install/rollback в одноразовом административном стенде. До новых exact-SHA артефактов текущие проверки NOT_VERIFIED; итоговый продуктовый статус NO_GO сохраняется. Production deployment и merge не выполняются. Существующие команды ручного деплоя применимы только после независимого допуска всех обязательных gates.
