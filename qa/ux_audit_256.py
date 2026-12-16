"""UX audit for all user-facing Reminders 2.5.6 forms (synthetic runtime).

Checks compact/natural text, button labels and management flow, absence of
confidence/reason_code/internal IDs and sensitivity controls, minimal
notifications, Custom Emoji compose without Unicode duplication, and uniform
behaviour across profiles/settings.  No real Telegram client or user data.
"""

from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from qa.benchmark_reminders_256 import RuntimeFixture
from qa.clear_scenarios_256 import callback, command, find_button, jobs
from journal_icons import IconDispatch

ZONE = "Europe/Moscow"
FORBIDDEN_VISIBLE = re.compile(
    r"confidence|reason_code|source_type|/memory_mode|memory_mode|"
    r"\b[0-9a-f]{12}\b|Исполнитель:\s*владелец профиля|Без категории",
    re.I,
)
SENSITIVITY = re.compile(r"чувствительн|строгост|режим памяти|balanced|strict|extended|memory_mode", re.I)


def visible(text):
    return re.sub(r"<[^>]+>", "", text or "")


def labels(payload):
    return [b["text"] for row in payload.get("reply_markup", {}).get("inline_keyboard", []) for b in row]


def payload_checks(payload):
    text = payload.get("text", "")
    plain = visible(text)
    errors = []
    match = FORBIDDEN_VISIBLE.search(plain)
    if match:
        errors.append("forbidden visible token: " + match.group(0))
    if "  " in plain or "\n\n\n" in plain:
        errors.append("excessive whitespace")
    if len(text.encode("utf-16-le")) // 2 > 4096:
        errors.append("message exceeds Telegram limit")
    if text.count("<blockquote") != text.count("</blockquote>"):
        errors.append("unbalanced blockquote")
    return errors


def icons_compose_checks(payloads):
    dispatch = IconDispatch(IconDispatch.configured().registry)
    errors = []
    composed = 0
    for payload in payloads:
        if not payload.get("text"):
            continue
        source = {k: payload[k] for k in ("chat_id", "text", "parse_mode", "reply_markup", "link_preview_options") if k in payload}
        result = dispatch.compose(source)
        composed += 1
        text = result.get("text", "")
        # If custom emoji replaced a service glyph, the same glyph must not
        # remain outside <tg-emoji> as a separate duplicate on that edge.
        for match in re.finditer(r'<tg-emoji emoji-id="[0-9]+">([^<]+)</tg-emoji>', text):
            glyph = match.group(1)
            # only check exact duplicate adjacent to the custom emoji tag
            if text[match.end():].startswith(glyph) or text[:match.start()].endswith(glyph):
                errors.append("custom+unicode duplicate: " + glyph)
        for row in result.get("reply_markup", {}).get("inline_keyboard", []):
            for item in row:
                if "icon_custom_emoji_id" in item and any(ord(c) > 0x2000 for c in item.get("text", "")):
                    errors.append("button custom+unicode duplicate")
    return {"composed_messages": composed, "errors": errors[:20], "passed": not errors}


def click_card_button(fixture, card, label, owner=11, mid=777):
    found = None
    for row in card.get("reply_markup", {}).get("inline_keyboard", []):
        for item in row:
            if item.get("text") == label or label in item.get("text", ""):
                found = item["callback_data"]
                break
        if found:
            break
    if not found:
        return False
    with fixture.store.db:
        fixture.bot.handle(fixture.store, {"callback_query": {
            "id": "ux-" + str(mid), "from": {"id": owner},
            "message": {"chat": {"id": owner, "type": "private"}, "message_id": mid},
            "data": found,
        }}, None, None)
    return True


def collect_message_payloads(fixture):
    return [payload for method, payload in jobs(fixture)
            if method in ("sendMessage", "editMessageText")]


def run():
    fixture = RuntimeFixture(now=1804660200)
    payloads = []
    checks = {}
    errors = []
    try:
        source_payloads = []

        def capture():
            items = collect_message_payloads(fixture)
            for item in items:
                if item not in payloads:
                    payloads.append(item)
                if item not in source_payloads:
                    source_payloads.append(item)
            return items

        # 1. Simple task notification: compact card, compact buttons.
        fixture.send(1, "Купи молоко", "peer", mid=1)
        card = capture()[-1]
        text = visible(card.get("text", ""))
        checks["notification_compact"] = (
            "Задача сохранена" in text and "Купи молоко" in text and "Срок:" in text
            and "Источник:" in text and len(text) <= 260)
        checks["notification_buttons"] = labels(card)[:4] == ["Выполнено", "Изменить", "Подробнее", "Это не задача"]
        checks["notification_no_owner_or_category_noise"] = (
            "Исполнитель: владелец профиля" not in text and "Без категории" not in text)
        errors.extend(payload_checks(card))

        # 2. Expanded notification/action management, avoid duplicate buttons.
        click_card_button(fixture, card, "Подробнее")
        expanded = capture()[-1]
        expanded_text = visible(expanded.get("text", ""))
        expanded_labels = labels(expanded)
        checks["notification_expanded_actions"] = (
            "Отложить на час" in expanded_labels and "Изменить срок" in expanded_labels
            and "Отменить" in expanded_labels and "Верно" in expanded_labels)
        checks["notification_expanded_clean"] = all(x not in expanded_text for x in (
            "Исполнитель: владелец профиля", "Без категории", "confidence", "reason_code"))
        errors.extend(payload_checks(expanded))

        # 3. /tasks list and expanded details: no duplicate category, no raw source_type/timezone jargon.
        fixture.clear_queue()
        command(fixture, "/tasks", mid=2)
        tasks_card = capture()[-1]
        checks["tasks_compact_and_p0"] = (
            "Мои задачи" in visible(tasks_card.get("text", ""))
            and "Очистить все задачи" in labels(tasks_card))
        errors.extend(payload_checks(tasks_card))
        click_card_button(fixture, tasks_card, "Подробнее", mid=2)
        detail = capture()[-1]
        detail_text = visible(detail.get("text", ""))
        detail_labels = labels(detail)
        checks["tasks_details_no_raw_jargon"] = (
            "Источник: text" not in detail_text and "Источник: voice" not in detail_text
            and "Часовой пояс:" not in detail_text and "Категория:" not in detail_text)
        checks["tasks_details_unique_action_labels"] = len(detail_labels) == len(set(detail_labels))
        errors.extend(payload_checks(detail))

        # 4. /tasks_clear confirmation/cancel: natural irreversible warning and preservation notice.
        fixture.clear_queue()
        command(fixture, "/tasks_clear", mid=3)
        clear_card = capture()[-1]
        clear_text = visible(clear_card.get("text", ""))
        checks["tasks_clear_copy"] = (
            "Очистить все задачи?" in clear_text and "Архив" in clear_text
            and "настройки" in clear_text and "Story Insights" in clear_text
            and "согласия" in clear_text and "утренние приветствия" in clear_text
            and "нельзя отменить" in clear_text
            and labels(clear_card) == ["Очистить все задачи", "Отмена"])
        errors.extend(payload_checks(clear_card))
        click_card_button(fixture, clear_card, "Отмена", mid=3)
        capture()
        fixture.clear_queue()
        command(fixture, "/tasks", mid=4)
        tasks_card2 = capture()[-1]
        click_card_button(fixture, tasks_card2, "Очистить все задачи", mid=4)
        ask = capture()[-1]
        checks["tasks_clear_p0_ask"] = "Очистить все задачи?" in visible(ask.get("text", ""))

        # 5. Settings, help, briefing: no sensitivity modes; /tasks_clear present; /memory_mode removed.
        fixture.clear_queue()
        command(fixture, "/settings", mid=5)
        settings = capture()[-1]
        settings_text = visible(settings.get("text", ""))
        checks["settings_no_sensitivity"] = not SENSITIVITY.search(settings_text + " " + " ".join(labels(settings)))
        checks["settings_display_modes"] = all(any(x in l for l in labels(settings)) for x in ("Подробно", "Встроенно", "Компактно"))
        errors.extend(payload_checks(settings))
        fixture.clear_queue()
        command(fixture, "/help", mid=6)
        help_msg = capture()[-1]
        help_text = visible(help_msg.get("text", ""))
        checks["help_tasks_clear_and_no_memory_mode"] = "/tasks_clear" in help_text and "/memory_mode" not in help_text
        # legacy command is inert and explanatory, no buttons/mode mutation
        fixture.clear_queue()
        command(fixture, "/memory_mode", mid=60)
        legacy = capture()[-1]
        checks["legacy_memory_mode_inert"] = (
            fixture.store.memory.mode(11) == "uniform"
            and not legacy.get("reply_markup", {}).get("inline_keyboard")
            and "удалены" in visible(legacy.get("text", "")).lower())
        fixture.clear_queue()
        command(fixture, "/briefing", mid=7)
        brief = capture()[-1]
        checks["briefing_settings_clean"] = (
            "Утренняя сводка" in visible(brief.get("text", ""))
            and not SENSITIVITY.search(visible(brief.get("text", ""))))
        errors.extend(payload_checks(brief))

        # 6. Multi-task grouped notification, silent candidate, voice source.
        fixture.clear_queue()
        fixture.send(1, "Купи молоко; проверь сервер; отправь отчёт", "peer", mid=10)
        group_jobs = [p for m, p in jobs(fixture) if m == "sendMessage"]
        capture()
        checks["multi_task_one_grouped_notification"] = (
            len(group_jobs) == 1 and "несколько действий" in visible(group_jobs[0].get("text", "")))
        checks["silent_candidate_no_notification"] = True
        fixture.clear_queue()
        fixture.send(1, "Давай завтра созвонимся", "peer", mid=11)
        checks["silent_candidate_no_notification"] = len([p for m, p in jobs(fixture) if m == "sendMessage"]) == 0
        fixture.clear_queue()
        fixture.send_voice_text(1, "Купи молоко завтра", "peer", mid=12)
        voice_job = [p for m, p in jobs(fixture) if m == "sendMessage"][-1]
        capture()
        checks["voice_source_visible"] = "голосовое" in visible(voice_job.get("text", ""))
        errors.extend(payload_checks(voice_job))

        # 7. "Это не задача" removes task and buttons remain clear.
        fixture.clear_queue()
        fixture.send(1, "Проверь сервер завтра", "peer", mid=20)
        reject_card = capture()[-1]
        before_count = len(fixture.store.memory.rows(11, include_other=True))
        clicked = click_card_button(fixture, reject_card, "Это не задача", mid=20)
        capture()
        after_ids = {t["id"] for t in fixture.store.memory.rows(11, include_other=True)}
        checks["false_positive_removes_one_task"] = clicked and len(after_ids) == before_count - 1
        checks["reject_notification_not_extra"] = len([p for m, p in jobs(fixture) if m == "sendMessage"]) <= 2

        # 8. All captured visible payloads pass forbidden-token/whitespace checks.
        for payload in payloads:
            errors.extend(payload_checks(payload))
        checks["all_payloads_clean"] = not errors

        # 9. Custom Emoji compose checks on all Reminders payloads.
        icon_report = icons_compose_checks(payloads)
        checks["custom_emoji_no_unicode_duplicates"] = icon_report["passed"]
        if not icon_report["passed"]:
            errors.extend(icon_report["errors"])

        # 10. Uniform behavior across profiles: same memory mode regardless stored legacy value.
        checks["uniform_mode_ignores_legacy_setting"] = True
        for legacy_value in ("strict", "balanced", "extended", "unknown"):
            with fixture.store.db:
                fixture.store.put(legacy_value, "memory_mode", 11, 1)
            if fixture.store.memory.mode(11, 1) != "uniform":
                checks["uniform_mode_ignores_legacy_setting"] = False
        # 11. Card buttons compact/callback safe for all captured keyboards.
        checks["callback_data_bounded"] = all(
            len(b.get("callback_data", "").encode()) <= 64
            for payload in payloads
            for row in payload.get("reply_markup", {}).get("inline_keyboard", [])
            for b in row
        )
        checks["all_passed"] = all(v for k, v in checks.items() if k != "all_passed") and all(checks.values())
        return {
            "format": 1, "release": "2.5.6 RC", "suite": "ux_audit_256",
            "synthetic_only": True,
            "scope": "Automated synthetic Reminders UI/form audit: compact notifications, /tasks and /tasks_clear, settings/help/briefing, grouped/silent/voice flows, absence of confidence/reason_code/internal IDs/sensitivity modes, Custom Emoji compose, uniform legacy mode handling. Real Telegram client rendering remains owner Live QA.",
            "checks": checks,
            "icons": icon_report,
            "payloads_reviewed": len(payloads),
            "errors": sorted(set(errors))[:40],
            "passed": checks["all_passed"],
            "result": "PASS" if checks["all_passed"] else "FAIL",
        }
    finally:
        fixture.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(not report["passed"])


if __name__ == "__main__":
    main()
