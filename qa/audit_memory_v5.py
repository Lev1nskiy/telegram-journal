"""Отдельный синтетический контроль двух ролей и минимальных пар, без обучения."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from journal_nlp import classify
from qa.benchmark_memory_2511 import metrics


def corpus():
    for action, command, report, obj in (
        ("продлить", "продли", "продлил", "пропуск"),
        ("оплатить", "оплати", "оплатил", "абонемент"),
        ("проверить", "проверь", "проверил", "накладную"),
        ("заказать", "закажи", "заказал", "фильтр"),
        ("отправить", "отправь", "отправил", "реквизиты"),
        ("подписать", "подпиши", "подписал", "заявление"),
        ("забрать", "забери", "забрал", "посылку"),
        ("заполнить", "заполни", "заполнил", "анкету"),
        ("подготовить", "подготовь", "подготовил", "презентацию"),
        ("согласовать", "согласуй", "согласовал", "макет"),
    ):
        yield "owner", f"Мне предстоит {action} {obj}", True
        yield "owner", f"Не забыть {action} {obj}", True
        yield "peer", f"Как освободишься, {command} {obj}", True
        yield "peer", f"Когда сможешь, {command} {obj}", True
        yield "owner", f"Вчера я уже {report} {obj}", False
        yield "peer", f"Он мне рассказывал, как {report} {obj}", False
        yield "peer", f"Мне предстоит {action} {obj}", False
        yield "owner", f"Как освободишься, {command} {obj}", False
        yield "peer", f"Ты уже успел {action} {obj}?", False
    for request in ("Дай воды", "Подай вилку", "Передай перец", "Открой окно", "Закрой дверь",
                    "Включи чайник", "Выключи свет", "Передай салфетку", "Дай пульт", "Подай ложку"):
        yield "peer", request, False
        yield "peer", f"Не забудь завтра в 09:00 {request.lower()}", True


def run():
    rows = list(corpus())
    checks = []
    for index, (role, text, expected) in enumerate(rows):
        result = classify(text, role, mode="strict")
        checks.append(dict(id=index, expected=expected, action=result.decision in ("create", "suggest"),
                           assignee=result.assignee, reason=result.reason))
    scores = metrics(checks)
    passed = (scores["precision"] >= .95 and scores["recall"] >= .90 and scores["false_positive_rate"] <= .01
              and all(c["assignee"] == "owner" for c in checks if c["expected"] and c["action"]))
    return dict(source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                working_tree_dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
                corpus_sha256=hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest(),
                metrics=scores, checks=checks, quality_gate="PASS" if passed else "NO_GO")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report["metrics"], report["corpus_sha256"])
    sys.exit(report["quality_gate"] != "PASS")
