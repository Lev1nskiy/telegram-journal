"""Фиксированные минимальные пары. Без развёртывания моделей и доступа к переписке."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from journal_nlp import classify


def cases():
    for obj, action, command, report in (
        ("заявку", "оформить", "оформи", "оформил"),
        ("билеты", "забронировать", "забронируй", "забронировал"),
        ("накладную", "сверить", "сверь", "сверил"),
        ("лицензию", "продлить", "продли", "продлил"),
        ("взнос", "перечислить", "перечисли", "перечислил"),
        ("реестр", "обновить", "обнови", "обновил"),
        ("показания", "передать", "передай", "передал"),
        ("письмо", "отправить", "отправь", "отправил"),
        ("протокол", "подписать", "подпиши", "подписал"),
        ("квитанцию", "оплатить", "оплати", "оплатил"),
    ):
        for prefix in ("Как будет возможность, ", "Когда появится время, ", "Если не сложно, "):
            yield "peer",prefix+command+" "+obj, True
            yield "peer",prefix+"он сам "+report+" "+obj, False
        for prefix in ("Я беру на себя ", "Мне по работе нужно ", "Мне поручили "):
            yield "owner",prefix+action+" "+obj, True
            yield "peer",prefix+action+" "+obj, False
        yield "peer",f"Не забудь завтра {command} {obj}",True
        yield "owner",f"Я бы хотел {action} {obj}",False
        yield "owner",f"Я так и не {report} {obj}",False
        yield "owner",f"Я уже {report} {obj}",False
        yield "peer",f"Он сказал мне «{command} {obj}»",False
        yield "peer",f"Ты вчера {report} {obj}?",False
    for text in ("Открой рот","Закрой глаза","Подойди сюда","Посмотри сюда","Скажи привет",
                 "Дай пять","Привет","Как дела?","Обернись","Подвинься"):
        yield "peer",text,False


def run():
    tp = fp = fn = tn = 0
    misses = []
    for role, text, truth in cases():
        d = classify(text,role,mode="strict")
        actual = d.decision in ("create","suggest")
        if actual and truth and d.assignee == "owner":
            tp += 1
        elif actual and not truth:
            fp += 1
        elif truth:
            fn += 1
        else:
            tn += 1
        if actual != truth or (truth and d.assignee != "owner"):
            misses.append([role,text,d.reason])
    return dict(n=tp+fp+fn+tn,tp=tp,fp=fp,fn=fn,tn=tn,precision=tp/max(1,tp+fp),
                recall=tp/max(1,tp+fn),fpr=fp/(fp+tn),misses=misses)


if __name__=="__main__":
    report=run()
    Path(sys.argv[1]).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print({k:v for k,v in report.items() if k != "misses"})
    sys.exit(not (report["precision"]>=.95 and report["recall"]>=.85 and report["fpr"]<=.05))
