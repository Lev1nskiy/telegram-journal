"""Reproducible synthetic corpus. Entire construction families are held out."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = [
    ("сделай", "сделать", "сделаю", "презентацию"),
    ("купи", "купить", "куплю", "молоко"),
    ("проверь", "проверить", "проверю", "сервер"),
    ("отправь", "отправить", "отправлю", "отчёт"),
    ("подготовь", "подготовить", "подготовлю", "документы"),
    ("оплати", "оплатить", "оплачу", "интернет"),
    ("забери", "забрать", "заберу", "заказ"),
    ("напиши", "написать", "напишу", "письмо"),
    ("закажи", "заказать", "закажу", "билеты"),
    ("загрузи", "загрузить", "загружу", "архив"),
    ("скачай", "скачать", "скачаю", "файл"),
    ("закончи", "закончить", "закончу", "проект"),
    ("принеси", "принести", "принесу", "книгу"),
    ("забронируй", "забронировать", "забронирую", "номер"),
    ("обнови", "обновить", "обновлю", "приложение"),
    ("распечатай", "распечатать", "распечатаю", "договор"),
    ("перепроверь", "перепроверить", "перепроверю", "расчёт"),
    ("согласуй", "согласовать", "согласую", "план"),
    ("отредактируй", "отредактировать", "отредактирую", "текст"),
    ("упакуй", "упаковать", "упакую", "посылку"),
]
# Families share neither their wrapper construction nor its paraphrases across splits.
FAMILIES = [
    ("train", "{x}", "завтра в 18:00"),
    ("train", "{x}, пожалуйста", "через пять минут"),
    ("train", "срочно: {x}", "в пятницу вечером"),
    ("train", "{x}, это важно", ""),
    ("train", "пожалуйста, {x}", "послезавтра"),
    ("train", "{x}; благодарю", "через час"),
    ("train", "сегодня просьба: {x}", "до конца дня"),
    ("validation", "по нашему плану — {x}", "15 декабря"),
    ("validation", "по возможности сегодня: {x}", "завтра после обеда"),
    ("test", "по поводу обсуждения: {x}", "через два дня вечером"),
    ("test", "маленькая организационная просьба: {x}", "к пяти вечера"),
    ("test", "возвращаюсь к делу, {x}", "после работы"),
]
KINDS = (
    "instruction",
    "request",
    "commitment",
    "peer_commitment",
    "delegation",
    "explicit_reminder",
    "joint_plan",
    "obligation",
    "third_party",
    "negation",
    "quote",
    "hypothetical",
    "uncertain",
    "conversation",
    "cancel",
    "complete",
    "reschedule",
    "confirmation",
)


def build():
    rows = []
    for f, (split, wrapper, date) in enumerate(FAMILIES):
        for k, kind in enumerate(KINDS):
            for a, (imperative, infinitive, future, obj) in enumerate(ACTIONS):
                role = (
                    "owner"
                    if kind
                    in ("commitment", "delegation", "explicit_reminder", "obligation")
                    else "peer"
                )
                phrases = {
                    "instruction": f"{imperative} {obj} {date}",
                    "request": f"сможешь {infinitive} {obj} {date}?",
                    "commitment": f"я {future} {obj} {date}",
                    "peer_commitment": f"я {future} {obj} {date}",
                    "delegation": f"{imperative} {obj} {date}",
                    "explicit_reminder": f"напомни мне {infinitive} {obj} {date}",
                    "joint_plan": f"давай обсудим {obj} {date}",
                    "obligation": f"мне нужно {infinitive} {obj} {date}",
                    "third_party": f"он должен {infinitive} {obj} {date}",
                    "negation": f"не надо {infinitive} {obj} {date}",
                    "quote": f"я сказал ему: «{imperative} {obj} {date}»",
                    "hypothetical": f"если бы можно было {infinitive} {obj} {date}",
                    "uncertain": f"может быть когда-нибудь {infinitive} {obj}",
                    "conversation": f"мне нравится {obj}, интересная история",
                    "cancel": f"отбой, {infinitive} {obj} не нужно",
                    "complete": f"готово, вопрос про {obj} закрыт",
                    "reschedule": f"переносим обсуждение про {obj} на {date or 'четверг'}",
                    "confirmation": "да, договорились",
                }
                text = wrapper.format(x=phrases[kind]).strip()
                intent = {
                    "peer_commitment": "commitment",
                    "quote": "quote_or_hypothetical",
                    "hypothetical": "quote_or_hypothetical",
                }.get(kind, kind)
                assignee = (
                    "owner"
                    if kind
                    in (
                        "instruction",
                        "request",
                        "commitment",
                        "explicit_reminder",
                        "obligation",
                    )
                    else "peer"
                    if kind in ("peer_commitment", "delegation")
                    else "joint"
                    if kind == "joint_plan"
                    else "third_party"
                    if kind == "third_party"
                    else "unknown"
                )
                decision = (
                    "create"
                    if assignee == "owner"
                    else "suggest"
                    if assignee == "joint"
                    else "context"
                    if kind in ("cancel", "complete", "reschedule", "confirmation")
                    else "ignore"
                )
                # A request for an action without a time is still a task; unknown times need clarification.
                if decision == "create" and date == "после работы":
                    decision = "suggest"
                row = {
                    "id": f"syn1-{f:02}-{k:02}-{a:02}",
                    "version": 1,
                    "group": f"construction-{f}",
                    "split": split,
                    "text": text,
                    "role": role,
                    "intent": intent,
                    "assignee": assignee,
                    "action": f"{infinitive} {obj}",
                    "temporal_expression": date
                    if kind
                    not in (
                        "conversation",
                        "cancel",
                        "complete",
                        "uncertain",
                        "confirmation",
                    )
                    else "",
                    "context_dependency": kind
                    in ("cancel", "complete", "reschedule", "confirmation"),
                    "expected_decision": decision,
                }
                # Identical confirmation strings are intentionally collapsed within each family.
                if not any(r["text"] == text and r["role"] == role for r in rows):
                    rows.append(row)
    path = ROOT / "nlp/dataset-v1.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(
        json.dumps(
            {
                "rows": len(rows),
                "splits": {
                    s: sum(r["split"] == s for r in rows)
                    for s in ("train", "validation", "test")
                },
            }
        )
    )


if __name__ == "__main__":
    build()
