# Telegram Journal 2.4.6 RC — Notification UI 2.0 & Task Manager V1

Base: published `release/servercheap-2.4.5.2`, SHA `636a20cb88a427b392017191150339fd00016f6a`, PR #11. New branch: `release/servercheap-2.4.6`. Publication commit is recorded by GitHub/PR and the delivery checksum; no self-referential SHA is embedded in its own source manifest.

Implemented: detailed/default, inline and compact notification modes; exact deterministic text/format diff; original send/edit/observed-deletion times; retained version history and paging; encrypted per-profile appearance; one-card Task Manager, counters, priority/category, complete/snooze/edit/cancel/confirm and source attribution; Search/File navigation using the existing engine; centralized renderer; stale/replayed callback rejection; dispatch-time access checks and UI-aware migration/rollback. No independent task scheduler, external diff service, Mini App or new module-consent flow.

See [Notification UI specification](NOTIFICATION_UI_2.md), [QA and limitations](QA_2_4_6.md), [ServerCheap procedure](SERVERCHEAP_2_4_6.md). Source/keys/archives are not uploaded from production. Automated tests and synthetic migration do not establish real Telegram client acceptance. The owner's instruction removes the wait for Live QA; it does not relabel NOT_TESTED scenarios as PASS.

Safe rollout remains a separate decision. Neither this branch nor PR #11 is automatically merged. The production VPS is unchanged. After this UI release, the existing Event Storage/Media/long-duration stabilization roadmap remains available for separately scoped work; it is not implemented merely by documenting it here.
