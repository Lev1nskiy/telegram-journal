# Notification UI 2.0 — 2.4.6 RC

## Implemented behavior

`journal_diff.py` compares exact source text, not normalized NLP text. It uses extended grapheme clusters (`regex` `\X`), word anchors and RapidFuzz Levenshtein opcodes, with a second grapheme alignment inside small replacements. The result reconstructs both source strings exactly. There is no LLM, fuzzy text rewriting or external service in the diff path. The initial difflib candidate was rejected during the repeated-text benchmark because its Python alignment was too slow; the release uses the existing RapidFuzz dependency.

`journal_renderer.py` owns native view models, escaping, quotes, formatting, pagination, edit/deletion/task views and the compatibility renderer used by existing Search/File/Export notifications. `journal_ui.py` owns encrypted sessions and authorized actions. Business handlers supply version IDs, not HTML templates. Memory/Voice share the task notification renderer and existing scheduler.

| Mode | Visible content |
|---|---|
| detailed (default) | Complete available old/new text in separately timed expandable quotes, exact changes, change-operation count |
| inline | Unchanged text once; deletions struck out; additions bold and underlined |
| compact | Separate changed runs marked −/+; expand returns to complete detailed content |

Mode buttons, Collapse/Expand, History, version navigation, comparison and page navigation edit the existing **text notification**. Media attachments continue through the existing encrypted media sender as separate attachments; this release does not replace them with caption-based cards. Therefore the card path uses `editMessageText` and a conservative 4096 UTF-16-unit budget; it does not claim an exercised `editMessageCaption` path. No image-generated cards, widgets or Mini App.

A notification identifies the author and username once. It shows original send and edit times. Deleted messages show **“Удаление зарегистрировано”**, the observed event time, not a guaranteed deletion timestamp. There are no archive/message/task internal IDs in the new notification cards. Search commands and historical command syntax can still use IDs for explicit operations.

## Formatting and Unicode

Telegram source entity offsets are checked against valid UTF-16 codepoint boundaries. Whitelisted inline entities are stored inside the existing encrypted version payload; arbitrary user/Telegram objects are not copied. Text, caption, bold, italic, underline, strikethrough, spoiler, code/pre and safe text links are supported. Link protocols are restricted to HTTP(S), mailto and tg. Custom-emoji identity and text-mention user objects are not archived as extra UI metadata; ordinary Unicode emoji remain intact.

HTML spans are independently closed. Code/pre styling is flattened only in highlighted diff spans because code entities cannot overlap diff emphasis. Source blockquote/expandable-blockquote styling is represented by italic within the card's outer quote: Telegram does not support nested blockquotes. These transformations affect presentation, not stored text or entity comparison. Arbitrary text colors are not used.

Pagination retains all available text. Each detailed page contains up to 1100 UTF-16 units per side, other text views up to 2400. Page counts and boundaries are explicit. A pathological single grapheme longer than a page budget is split at codepoint boundaries to preserve content and API validity; combining marks may look detached in this extreme case. History loads only retained authorized versions, sorted by original revision time and record ID as a tie-breaker. Unavailable old text is explicitly marked. Pre-upgrade source formatting was not stored and is labelled unavailable rather than reconstructed.

## State and authorization

`notification_display_mode` is encrypted per profile and survives restart. `/settings` opens Appearance. A card's temporary mode is separate from this global preference. Default is detailed for unset/invalid preferences.

Random 12-hex opaque card tokens, profile binding, private callback chat, card revision, originating bot-message binding after first interaction, task revision, current NativeAccess and retention guard every action. Telegram's existing ingress validation additionally checks callbacks originate from this bot. Replayed callbacks acknowledge staleness without mutating tasks. Task state and scheduler updates use the existing SQLite transaction and revision mechanism.

Sessions last at most 24 hours and never beyond source retention; Search UI state is at most five minutes. Profile UI metadata is capped at 2000 sessions. Old cards can become stale; `/tasks` or a fresh command opens a new card. No private message bodies are duplicated into UI sessions: archive cards store version IDs; task cards store task IDs; result cards store at most three version IDs. Search query/cursor state remains encrypted in the existing bounded Search mechanism.

Multi-dialog queued views carry all source deadlines/access facts and are checked again at actual dispatch in synchronous and async transports. `ju_delivery` links snapshots to scopes/tasks for purge on revoke, task deletion or task changes. `ju_sessions` supports bounded cleanup and rollback. These metadata tables do not replace archive or task storage. A 400 response for a missing/already-identical edit does not create a misleading new media-error notification. Once Telegram has accepted an outbound message, a later access change cannot retract that delivered copy; no stronger delivery guarantee is claimed.

## Task Manager V1

`/tasks` opens one manager card with active/today/overdue counters and five tasks per page. `/reminders` starts with scheduled tasks. Navigation: Today, All tasks, Summary, Search, Files, Settings. Expanded actions: Complete, Snooze, Edit, Cancel; suggestions also have Confirm. Standalone task notification controls support the same lifecycle and retain false-positive feedback separately from cancellation.

Priority symbols are **explicit user metadata**: high 🔴, normal/default 🟡, low 🟢. They are not an inferred assertion about importance. Overdue status is separately written beside the deadline. Category defaults to “Без категории”. Edit accepts new text, `срок: завтра в 17:00`, `приоритет: высокий|обычный|низкий`, or `категория: Работа`; `/cancel` cancels input. The dedicated deadline control also accepts a deadline without the prefix. A pending edit expires in ten minutes, checks task revision again, and does not survive navigation into an unrelated operation.

Search/Files navigation reuses `ArchiveSearch` with an optional presentation sink and separate encrypted short-lived cursor. The scan/ranking/download authorization algorithms are retained. Search input and result pagination edit the same card; file download is a distinct explicit attachment request. Search snippets remain snippets, not a claim that a complete archive export is displayed.

## Verification boundaries

Unit/integration tests validate HTML structure, UTF-16 budgets, reconstruction, emoji/combining clusters, format/caption changes, all modes, history, restart, owner isolation, revoke/retention, duplicate/stale callbacks, task ID/scheduler consistency, transport metadata stripping and native navigation. Raw evidence is under `docs/qa-246/`.

**iOS, Android, Desktop, light/dark themes, actual Bot API rendering and real Groq ASR are NOT_TESTED in this release.** The owner explicitly waived waiting for Live QA. This is a development/review decision, not conversion of these scenarios to PASS. Approved private design references were inspected, not included in the public source bundle. No production VPS was accessed or changed.

Official references checked 2026-12-01: [Bot API formatting](https://core.telegram.org/bots/api#formatting-options), [MessageEntity](https://core.telegram.org/bots/api#messageentity), [InlineKeyboardButton](https://core.telegram.org/bots/api#inlinekeyboardbutton), [editMessageText](https://core.telegram.org/bots/api#editmessagetext), [RapidFuzz alignment](https://rapidfuzz.github.io/RapidFuzz/Usage/distance/Levenshtein.html#opcodes), [regex package](https://pypi.org/project/regex/).
