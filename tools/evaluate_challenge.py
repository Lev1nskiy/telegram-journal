"""Frozen small hand-authored challenge, excluded from all training."""

from pathlib import Path
import sys, json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_nlp import classify
from tools.evaluate_nlp import measure

root = Path(__file__).resolve().parents[1]
positive = [
    ("peer", "Перепаяй разъём"),
    ("peer", "Отформатируй флешку"),
    ("peer", "Прополощи полотенце"),
    ("peer", "Продезинфицируй стол"),
    ("peer", "Согласуйте макет с дизайнером"),
    ("peer", "Разберись с ошибкой в сборке"),
    ("peer", "Скинь пж файл"),
    ("peer", "Глянь репу завтра в 19:00"),
    ("peer", "Чекни сервер"),
    ("peer", "Закинь доки"),
    ("peer", "Отпиши ему"),
    ("peer", "Заедь после пар за документами"),
    ("peer", "Пж не забудь скинуть файл"),
    ("peer", "Будь добр, забери заказ"),
    ("peer", "Сможешь отправить файл завтра?"),
    ("peer", "Не мог бы ты передать документы?"),
    ("peer", "Оплатишь интернет завтра?"),
    ("owner", "Я завтра отправлю отчёт"),
    ("owner", "Мне надо оплатить интернет"),
    ("owner", "Напомни мне проверить сервер через час"),
]
# Unknown time is a proposal; evaluate intent separately from scheduling admission.
negative = [
    ("peer", "Я завтра подготовлю презентацию"),
    ("owner", "Отправь мне документы"),
    ("peer", "Представь себе"),
    ("peer", "Скажи честно"),
    ("peer", "Не покупай молоко"),
    ("peer", "Я уже отправил отчёт"),
    ("peer", "Он должен отправить документ"),
    ("peer", "Я сказал ему: купи хлеб"),
    ("peer", "Забей, ничего делать не нужно"),
    ("peer", "Может быть когда-нибудь сходим"),
    ("owner", "Я люблю мороженое"),
    ("owner", "Я читаю книгу"),
    ("owner", "Я только что закончил отчёт"),
    ("peer", "Если бы можно было завтра всё переделать"),
    ("peer", "Купи самолёт, шутка"),
    ("peer", "У меня три кота"),
    ("peer", "Как дела?"),
    ("peer", "Всё круто, спасибо"),
    ("peer", "Давай созвонимся в пятницу"),
    ("peer", "Не нужно никому писать"),
]
rows = [
    {"role": r, "text": t, "expected_auto_intent": gold}
    for gold, items in ((True, positive), (False, negative))
    for r, t in items
]
results = []
for r in rows:
    d = classify(r["text"], r["role"])
    results.append(
        {
            **r,
            "intent": d.intent,
            "assignee": d.assignee,
            "decision": d.decision,
            "actual_auto_intent": d.decision == "create",
        }
    )
report = {
    "synthetic_only": True,
    "not_training_data": True,
    "size": len(rows),
    "metrics": measure(
        [r["expected_auto_intent"] for r in results],
        [r["actual_auto_intent"] for r in results],
    ),
    "results": results,
    "limitations": "Small manually authored challenge; unknown times require separate scheduling confirmation.",
}
(root / "nlp/challenge-evaluation-v1.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n"
)
print(json.dumps(report["metrics"], indent=2))
print(
    json.dumps(
        [r for r in results if r["actual_auto_intent"] != r["expected_auto_intent"]],
        ensure_ascii=False,
        indent=2,
    )
)
