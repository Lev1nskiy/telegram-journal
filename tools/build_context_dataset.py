"""Synthetic multi-turn fixtures, separated by entire scenario family."""

from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
scenarios = [
    (
        "split_request",
        [
            ("peer", "Подготовь презентацию"),
            ("peer", "Завтра"),
            ("peer", "До пяти вечера"),
            ("owner", "Хорошо"),
        ],
        1,
        "SCHEDULED",
    ),
    (
        "joint_question",
        [
            ("peer", "Надо будет созвониться"),
            ("owner", "Когда?"),
            ("peer", "В пятницу вечером"),
            ("owner", "Хорошо"),
        ],
        1,
        "SCHEDULED",
    ),
    (
        "reschedule",
        [("peer", "Скинь отчёт завтра"), ("peer", "Хотя нет, лучше в четверг")],
        1,
        "SCHEDULED",
    ),
    (
        "cancellation",
        [("peer", "Заедь завтра за документами"), ("peer", "Отбой, уже забрали")],
        1,
        "CANCELLED",
    ),
    (
        "peer_commitment",
        [("peer", "Я завтра подготовлю презентацию"), ("owner", "Хорошо")],
        0,
        None,
    ),
    ("completion", [("peer", "Купи молоко"), ("owner", "Уже купил")], 1, "COMPLETED"),
    (
        "ambiguous",
        [("peer", "Купи молоко"), ("peer", "Проверь сервер"), ("peer", "Завтра")],
        2,
        "PENDING",
    ),
    ("negated", [("peer", "Не покупай молоко"), ("owner", "Хорошо")], 0, None),
]
rows = []
for i, (name, messages, count, status) in enumerate(scenarios):
    for variant in range(20):
        # Punctuation/spacing variants stay inside the same split; no train/test conversation reuse.
        split = "train" if i < 4 else "validation" if i < 6 else "test"
        rows.append(
            {
                "id": f"dialog-v1-{i}-{variant}",
                "group": name,
                "split": split,
                "messages": [
                    {
                        "role": r,
                        "text": t + ("." if variant % 2 else ""),
                        "delay_seconds": variant,
                    }
                    for r, t in messages
                ],
                "expected_tasks": count,
                "expected_status": status,
            }
        )
(ROOT / "nlp/dialogues-v1.jsonl").write_text(
    "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
)
print(len(rows), "synthetic dialogues; variants grouped by scenario")
