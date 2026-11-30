"""Deterministic factored synthetic corpus; no profile/archive/Telegram input.

21,000 rows are not 21,000 independently authored conversations. Whole semantic
construction families are assigned to a split, including all their paraphrases.
"""

from pathlib import Path
import hashlib, json, random, sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_nlp_dataset import ACTIONS

ROOT = Path(__file__).resolve().parents[1]
# Entire semantic groups below stay together. Held-out groups are harder than a random split.
FAMILIES = {
    "uncertain_epistemic": (
        "negative",
        "train",
        [
            "Хз, {future} ли {obj}",
            "Фиг знает, получится ли {inf} {obj}",
            "Пока не решил, буду ли {inf} {obj}",
            "Не уверен, хочу ли {inf} {obj}",
        ],
    ),
    "uncertain_cognition": (
        "negative",
        "validation",
        [
            "Я еще подумаю про {obj}",
            "Может потом попробую {inf} {obj}",
            "Как-нибудь попробую {inf} {obj}",
            "Я прикину, стоит ли {inf} {obj}",
        ],
    ),
    "uncertain_uncommitted": (
        "negative",
        "test",
        [
            "Погляжу потом, что там про {obj}",
            "Не уверена, надо ли {inf} {obj}",
            "Пока не решила, что делать с {obj}",
            "Сам не знаю, буду ли {inf} {obj}",
        ],
    ),
    "past_report": (
        "negative",
        "train",
        [
            "Вчера пришлось {inf} {obj}",
            "Раньше я уже пытался {inf} {obj}",
            "Мы это успели {inf} {obj}",
            "Когда-то было важно {inf} {obj}",
        ],
    ),
    "habit": (
        "negative",
        "train",
        [
            "У нас принято {inf} {obj} каждую неделю",
            "Обычно мы любим {inf} {obj}",
            "Каждый раз приходится {inf} {obj}",
            "Всегда требуется {inf} {obj}",
        ],
    ),
    "wish": (
        "negative",
        "train",
        [
            "Вот бы нам {inf} {obj}",
            "Мечтаю однажды {inf} {obj}",
            "Было бы здорово {inf} {obj}",
            "Если бы получилось {inf} {obj}",
        ],
    ),
    "reported_quote": (
        "negative",
        "train",
        [
            "Он сказал: «{imp} {obj}»",
            "Она попросила: {imp} {obj}",
            "Я спросил его: {imp} {obj}?",
            "Цитата из инструкции: {imp} {obj}",
        ],
    ),
    "past_weather": (
        "negative",
        "validation",
        [
            "У дома дождь шел весь вечер {topic}",
            "На улице стало холодно {topic}",
            "Снег закончился еще утром {topic}",
            "Ветер сегодня сильный {topic}",
        ],
    ),
    "current_state": (
        "negative",
        "test",
        [
            "Сейчас мы просто сидим дома {topic}",
            "Мы сейчас едем на автобусе {topic}",
            "У нас все работает {topic}",
            "Работаем потихоньку {topic}",
        ],
    ),
    "courtesy": (
        "negative",
        "train",
        [
            "Спокойной ночи, отдыхайте {topic}",
            "Ну ладно, кушайте и отдыхайте {topic}",
            "Берегите себя {topic}",
            "Не переживай из-за {obj}",
        ],
    ),
    "process_description": (
        "negative",
        "validation",
        [
            "Чтобы {inf} {obj}, каждый раз нужно открыть меню",
            "В этом интерфейсе надо постоянно {inf} {obj}",
            "По инструкции необходимо {inf} {obj} каждый раз",
            "Тут требуется обычно {inf} {obj}",
        ],
    ),
    "third_person": (
        "negative",
        "test",
        [
            "Он должен {inf} {obj} завтра",
            "Она собирается {inf} {obj} вечером",
            "Им нужно {inf} {obj} в пятницу",
            "Петя будет {inf} {obj} через час",
        ],
    ),
    "negation": (
        "negative",
        "train",
        [
            "Не надо {inf} {obj}",
            "Не нужно {inf} {obj}",
            "Я не буду {inf} {obj}",
            "Не мог бы ты не {inf} {obj}?",
        ],
    ),
    "status_question": (
        "negative",
        "validation",
        [
            "Ты уже закончил {inf} {obj}?",
            "Почему ты решил {inf} {obj}?",
            "Где можно {inf} {obj}?",
            "Когда они будут {inf} {obj}?",
        ],
    ),
    "generic_question": (
        "negative",
        "test",
        [
            "Как вообще лучше {inf} {obj}?",
            "Зачем людям {inf} {obj}?",
            "Почему здесь нельзя {inf} {obj}?",
            "Ты знаешь, как {inf} {obj}?",
        ],
    ),
    "preferences": (
        "negative",
        "train",
        [
            "Люблю иногда {inf} {obj}",
            "Мы такое любим {topic}",
            "Нравится просто обсуждать {obj}",
            "Ненавижу регулярно {inf} {obj}",
        ],
    ),
    "banter": (
        "negative",
        "validation",
        [
            "Ахаха, сейчас бы {inf} {obj}",
            "Представь себе {obj}",
            "Скажи честно, как тебе {obj}",
            "Шутка: {imp} {obj}",
        ],
    ),
    "conditional": (
        "negative",
        "test",
        [
            "Если бы ты мог {inf} {obj}, было бы интересно",
            "Например, можно было бы {inf} {obj}",
            "Представим, что надо {inf} {obj}",
            "Возможно когда-нибудь попробуем {inf} {obj}",
        ],
    ),
    "support": (
        "negative",
        "train",
        [
            "Держитесь там {topic}",
            "Все наладится {topic}",
            "Улыбайся, все хорошо {topic}",
            "Стараемся как можем {topic}",
        ],
    ),
    "immediate": (
        "negative",
        "train",
        [
            "Уже едим {topic}",
            "Мы сейчас ужинаем {topic}",
            "Только что вышли {topic}",
            "Прямо сейчас отдыхаем {topic}",
        ],
    ),
    "facts": (
        "negative",
        "test",
        [
            "В этом месяце {topic}",
            "У меня есть {obj}",
            "Сегодня обсуждали {obj}",
            "Вчера было очень много разговоров про {obj}",
        ],
    ),
    "direct": (
        "positive",
        "train",
        [
            "{imp} {obj}",
            "Пожалуйста, {imp} {obj}",
            "{imp} {obj} завтра",
            "{imp} {obj} в пятницу в 18:00",
        ],
    ),
    "polite": (
        "positive",
        "validation",
        [
            "Не мог бы ты {inf} {obj}?",
            "Не могла бы ты {inf} {obj} завтра?",
            "Мог бы ты {inf} {obj}?",
            "Не могли бы вы {inf} {obj} вечером?",
        ],
    ),
    "ability": (
        "positive",
        "test",
        [
            "Сможешь {inf} {obj} завтра?",
            "Можешь {inf} {obj}?",
            "Будь добр, {imp} {obj}",
            "Прошу {inf} {obj} до конца дня",
        ],
    ),
    "protective": (
        "positive",
        "train",
        [
            "Не забудь {inf} {obj}",
            "Пж не забудь {inf} {obj} завтра",
            "Не забыть {inf} {obj}",
            "Не забудьте {inf} {obj} в пятницу",
        ],
    ),
    "owner_promise": (
        "positive",
        "test",
        [
            "Я {future} {obj} завтра",
            "Я точно {future} {obj} через час",
            "Завтра я {future} {obj}",
            "Сегодня вечером я {future} {obj}",
        ],
    ),
    "owner_explicit": (
        "positive",
        "validation",
        [
            "Напомни мне {inf} {obj} через час",
            "Напомни завтра {inf} {obj}",
            "Напомни {inf} {obj}",
            "Напомни мне {inf} {obj} в 19:00",
        ],
    ),
    "personal_need": (
        "positive",
        "train",
        [
            "Мне нужно {inf} {obj} завтра",
            "Я должен {inf} {obj}",
            "Мне необходимо {inf} {obj}",
            "Мне надо {inf} {obj} до конца дня",
        ],
    ),
    "delegated_away": (
        "negative",
        "train",
        ["{imp} {obj} завтра пожалуйста", "Можешь {inf} {obj} вечером?"],
    ),
    "peer_promise": (
        "negative",
        "validation",
        ["Я {future} {obj} завтра вечером", "Я лично {future} {obj} в пятницу"],
    ),
    "joint_invitation": (
        "ambiguous",
        "train",
        [
            "Давай обсудим {obj} завтра",
            "Давай вместе попробуем {inf} {obj}",
            "Давай созвонимся по поводу {obj}",
            "Давай завтра обсудим {obj}",
        ],
    ),
    "joint_time": (
        "ambiguous",
        "test",
        [
            "Нам нужно {inf} {obj} до среды",
            "Мы должны {inf} {obj} в пятницу",
            "Давай закажем {obj} на субботу",
        ],
    ),
    "need_unknown": (
        "ambiguous",
        "validation",
        [
            "Нужно {inf} {obj} завтра",
            "Надо {inf} {obj} в 18:00",
            "Необходимо {inf} {obj} через час",
        ],
    ),
    "incomplete": (
        "ambiguous",
        "train",
        ["Сможешь {inf}?", "Пожалуйста {inf}", "Давай {inf} {obj} после работы"],
    ),
}
TOPICS = [
    "после поездки",
    "на вокзале",
    "около магазина",
    "в институте",
    "в гостях",
    "на даче",
    "в понедельник",
    "во время перерыва",
    "с утра",
    "после ужина",
    "перед занятием",
    "в отделе",
    "у подъезда",
    "в библиотеке",
    "в офисе",
    "на встрече",
    "в парке",
    "в мастерской",
    "на кухне",
    "в коридоре",
]
# Compose independent domain details, not just punctuation copies. Object grammar intentionally stays bounded.
CONTEXT = [
    "для учебного проекта",
    "для ремонта",
    "для поездки",
    "для клиента",
    "по рабочему проекту",
    "для семинара",
    "для доставки",
    "для семейной встречи",
    "для бухгалтерии",
    "для переезда",
    "для лаборатории",
    "для презентации",
    "для нового сотрудника",
    "для архива",
    "для заявки",
    "для публикации",
    "для тренировки",
    "для курса",
    "для проверки",
    "для запуска",
]


def build():
    pools = {k: [] for k in ("negative", "positive", "ambiguous")}
    seen = set()
    for family, (label, split, templates) in FAMILIES.items():
        for n, template in enumerate(templates):
            for ai, (imp, inf, future, obj) in enumerate(ACTIONS):
                for ci, detail in enumerate(CONTEXT):
                    extended = obj + " " + detail
                    text = template.format(
                        imp=imp,
                        inf=inf,
                        future=future,
                        obj=extended,
                        topic=TOPICS[(ai + ci) % len(TOPICS)],
                    )
                    role = (
                        "owner"
                        if family
                        in (
                            "owner_promise",
                            "owner_explicit",
                            "personal_need",
                            "delegated_away",
                        )
                        else "peer"
                    )
                    token = (text.casefold(), role)
                    if token in seen:
                        continue
                    seen.add(token)
                    intent = (
                        "commitment"
                        if family == "owner_promise"
                        else "explicit_reminder"
                        if family == "owner_explicit"
                        else "instruction"
                        if label == "positive"
                        else "joint_plan"
                        if family.startswith("joint")
                        else "ambiguous"
                        if label == "ambiguous"
                        else "conversation"
                    )
                    row = {
                        "id": hashlib.sha256(
                            (family + str(n) + str(ai) + str(ci)).encode()
                        ).hexdigest()[:16],
                        "family": family,
                        "split": split,
                        "text": text,
                        "role": role,
                        "label": label,
                        "intent": intent,
                        "assignee": "owner"
                        if label == "positive"
                        else "joint"
                        if family.startswith("joint")
                        else "unknown",
                        "action": inf + " " + extended if label != "negative" else None,
                        "temporal_expression": "завтра" if "завтра" in text else None,
                        "context_dependency": label == "ambiguous",
                        "expected_decision": "create"
                        if label == "positive"
                        else "suggest"
                        if label == "ambiguous"
                        else "ignore",
                    }
                    pools[label].append(row)
    rng = random.Random(245)
    rows = []
    uncertainty = [r for r in pools["negative"] if r["family"].startswith("uncertain_")]
    pools["negative"] = [
        r for r in pools["negative"] if not r["family"].startswith("uncertain_")
    ]
    rng.shuffle(uncertainty)
    rows += uncertainty[:1000]
    for label, count in (("negative", 14000), ("positive", 4000), ("ambiguous", 2000)):
        rng.shuffle(pools[label])
        assert len(pools[label]) >= count, (label, len(pools[label]))
        rows += pools[label][:count]
    rng.shuffle(rows)
    return rows


if __name__ == "__main__":
    rows = build()
    p = ROOT / "nlp/v2"
    p.mkdir(exist_ok=True)
    (p / "dataset-v2.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    from collections import Counter

    report = {
        "version": "synthetic-v2",
        "license": "CC0-1.0",
        "rows": len(rows),
        "labels": dict(Counter(r["label"] for r in rows)),
        "splits": dict(Counter(r["split"] for r in rows)),
        "families": dict(Counter(r["family"] for r in rows)),
        "independent_natural_conversations": False,
        "limitation": "Factored synthetic constructions across 20 actions and 20 domains. Not 21000 independent natural utterances; no live-quality guarantee.",
    }
    (p / "dataset-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(report, ensure_ascii=False))
