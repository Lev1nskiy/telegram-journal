# Безопасность необязательного runner

Основной процесс больше не требует runner: см. SIMPLE_RELEASE_PROCESS.md и LOCAL_DEPLOYMENT.md. journal-ci сохраняется как необязательная существующая машина для синтетического непривилегированного QA, без sudo, production secrets и данных. Автоматический запуск PR запрещён. Ручные jobs ограничены оператором/точной веткой; ресурсные jobs сериализованы и ограничены общим user cgroup.

Labels и артефакт PASS не заменяют доверие. Persistent evidence не разрешает production VERIFIED_FAST в старом CI режиме. Новый LOCAL_VERIFIED независим от runner: внешний root-owned approval закрепляет exact SHA и digest evidence после проверки владельцем; verifier сверяет архив, stage и отчёты. Сам пакет не может установить approval. Контракт одноразового административного runner удалён как неиспользуемое усложнение. Привилегированные проверки на постоянной VM и разрушительные испытания на production не выполняются.
