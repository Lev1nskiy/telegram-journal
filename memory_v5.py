"""Отбор задач и уточнений. Личные примеры остаются в профиле владельца."""
import re

from journal_nlp import Decision, normalize, morphology
from memory_eligibility import SOCIAL, STATE, evidence, exclusion
from memory_pragmatics import semantic_text

# Короткая просьба с конкретным бытовым объектом относится к текущему
# моменту только без срока, обещания, дополнительного действия или важности.
IMMEDIATE = {
    "подать": {"соль", "перец", "вода", "салфетка", "стакан", "ложка", "вилка", "пульт"},
    "передать": {"соль", "перец", "салфетка", "ложка", "вилка", "пульт"},
    "дать": {"вода", "стакан", "соль", "ложка", "салфетка", "пульт", "ссылка",
             "наушник", "номер", "ключ", "телефон", "карта", "деньги", "ручка",
             "зарядка"},
    "открыть": {"окно", "дверь", "форточка"},
    "закрыть": {"окно", "дверь", "форточка"},
    "включить": {"свет", "лампа", "чайник"},
    "погасить": {"свет", "лампа"},
    "подать": {"соль", "перец", "вода", "салфетка", "стакан", "ложка", "вилка", "пульт", "тарелка"},
    "принести": {"вода", "стакан", "ложка", "салфетка", "пульт"},
    "выключить": {"свет", "лампа", "чайник"},
    # Immediate physical manipulation is coordinated in the current moment,
    # not deferred work. Dated/deferred forms remain tasks.
    "вынимать": None,
    "вынямывать": None,
    "вынуть": None,
}
PREPOSITIONS = {
    "в", "во", "на", "за", "к", "ко", "по", "под", "над", "о", "об", "от", "до",
    "из", "с", "со", "у", "для", "без", "при", "через", "между", "перед", "после",
    "около", "ради", "про", "сквозь",
}
DEFER = re.compile(r"\b(?:потом|позже|как (?:сможешь|освободишься)|когда (?:сможешь|освободишься)|на днях|после|перед|к вечеру|обязательно|важно|не забудь|напомни|с утра|когда вернешься)\b")
COMMIT = re.compile(r"^(?:мне бы не забыть|мне (?:еще )?предстоит|мне (?:еще )?(?:надо|нужно) будет|мне (?:важно|необходимо)|не забыть|надо не забыть|я (?:обещаю|обязуюсь))\s+(.+)$")
REQUEST = re.compile(r"^(?:(?:как|когда) (?:сможешь|освободишься|вернешься|выйдешь|будет (?:время|минутка))|на днях|чуть позже)[, ]+\s*(.+)$")


HANDOFF = re.compile(
    r"^(?:(?:я )?беру на себя|мне (?:по работе |по проекту |еще |теперь )?(?:поручили|нужно|надо|предстоит)"
    r"|(?:это )?моя задача\s*[-—:]?|я обязуюсь)\s+(.+)$")
COURTESY = re.compile(
    r"^(?:(?:как|когда) (?:будет|появится|найдется) (?:свободное )?(?:окно|время|возможность|минутка)"
    r"|если (?:тебе |вам )?(?:не ?сложно|не трудно|удобно)|при первой возможности)"
    r"[\s,–—-]+(?:пожалуйста[, ]+)?(.+)$")
UNCLEAR = re.compile(
    r'[?«»"“”\n;]|\b(?:бы|но|вчера|раньше|когда-то|возможно|кажется|если|вряд|вроде|отказался|не|уже|ли)\b')
IMMEDIATE_SPEECH = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:(?:взгляни|глянь|смотри|посмотри|подойди|иди|повернись) (?:сюда|туда)"
    r"|(?:открой|закрой) (?:глаза|рот)|дай пять|скажи привет|обернись|подвинься)(?:,? пожалуйста)?$")


def responsibility(t, role):
    """Исполнитель определяется рамкой фразы, действие — отдельной частью."""
    own = HANDOFF.fullmatch(t)
    ask = COURTESY.fullmatch(t)
    if not (own or ask):
        return None
    body = (own or ask)[1].strip()
    if UNCLEAR.search(body) or exclusion(body):
        return None
    _, words, verbs, nouns, dated = evidence(body)
    if not nouns or len(words) > 24 or len(verbs) > 1:
        return None
    if own and role == "peer" and verbs and verbs[0][1][1]=="INFN":
        return Decision(reason="PEER_OWN_RESPONSIBILITY")
    if own and role == "owner" and not verbs and "беру на себя" in t:
        if len(nouns) >= 2 and any(n.endswith(("ние","ка","ция")) for n in nouns):
            return Decision("obligation","owner",t,.93,"create","OWNED_DELIVERABLE")
    if not verbs or verbs[0][0] > 1:
        return None
    form = verbs[0][1]
    if form[0] in STATE | SOCIAL or form[5] == "past":
        return None
    if own and role == "owner" and form[1] == "INFN":
        return Decision("obligation","owner",t,.94,"create","EXPLICIT_RESPONSIBILITY")
    if ask and role == "peer" and form[2] == "impr":
        if t.startswith("если") and not dated and (nouns <= IMMEDIATE.get(form[0], set()) or IMMEDIATE_SPEECH.fullmatch(body)):
            return Decision(reason="IMMEDIATE_LOCAL_REQUEST")
        return Decision("request","owner",t,.94,"create","COURTEOUS_ACTION")


def refine(text, role, decision, mode, confirmed):
    if confirmed or not isinstance(text, str) or not text or len(text) > 1200:
        return decision
    t = normalize(semantic_text(text)).strip(" .!")
    t = re.sub(r"^пожалуйста[,\s]+", "", t)
    if role == "peer" and IMMEDIATE_SPEECH.fullmatch(t):
        return Decision(reason="IMMEDIATE_LOCAL_REQUEST")
    if role in ("owner","peer") and decision.decision in ("ignore","create","suggest"):
        scoped = responsibility(t, role)
        if scoped and (scoped.decision == "ignore" or decision.decision == "ignore"):
            return scoped
    if decision.intent in ("complete", "cancel", "reschedule") and uncertain_change(t):
        return Decision(reason="NEGATED_OR_UNCERTAIN_CHANGE")
    if decision.decision in ("create", "suggest"):
        if role == "peer" and decision.intent in ("instruction", "request"):
            _, words, verbs, nouns, dated = evidence(text)
            direct = len(verbs) == 1 and verbs[0][1][2] == "impr"
            modal = (len(verbs) == 2 and verbs[0][1][0] == "мочь" and verbs[0][1][3] == "2per"
                     and verbs[0][1][5] == "pres" and verbs[1][1][1] == "INFN")
            objects = nouns - {"минутка"} if "на минутку" in t else nouns
            if not dated and not DEFER.search(t) and len(words) <= 7 and (direct or modal):
                predicate = verbs[-1][1][0]
                allowed = IMMEDIATE.get(predicate, set())
                work_leak = predicate in ("дать", "подать", "передать", "принести") and bool(
                    objects & {"документ", "отчет", "файл", "презентация", "договор",
                               "счет", "заявка", "заказ", "задача", "пароль", "доступ"}
                )
                prepositional_only = False
                if direct and objects and not work_leak:
                    # A noun only inside a prepositional phrase ("отметь на истории")
                    # has no direct deliverable object.
                    tokens = re.findall(r"[а-яa-z]+", t)
                    noun_heads = {word for word in tokens if (forms := morphology(word))
                                  and forms[0][1] == "NOUN"}
                    if noun_heads and not any(
                        tokens[i] in noun_heads and (i == 0 or tokens[i - 1] not in PREPOSITIONS)
                        for i in range(len(tokens))
                    ):
                        prepositional_only = True
                if (objects and (allowed is None or objects <= allowed)
                        and not work_leak
                        and not re.search(r"\d|[,;]\s*\w+\s+\w+|(?:^| )(?:до|через|на|для|затем) ", t.replace("на минутку", ""))):
                    return Decision(reason="IMMEDIATE_LOCAL_REQUEST")
                if prepositional_only and not re.search(r"\b(?:мне|нам|ему|ей|им)\b", t):
                    return Decision(reason="IMMEDIATE_LOCAL_REQUEST")
        return decision
    if role not in ("owner", "peer") or decision.decision != "ignore":
        return decision
    match = (COMMIT if role == "owner" else REQUEST).fullmatch(t)
    if not match:
        return decision
    if re.search(r'[?«»"“”\n;]|\b(?:если|может|вроде|бы|вчера|уже|никогда)\b', t.removeprefix("мне бы ")):
        return decision
    body = match[1]
    if re.search(r"\bне\b", body) or exclusion(text) or exclusion(body):
        return decision
    _, words, verbs, nouns, _ = evidence(body)
    recipient = role == "peer" and {"мне", "нам"}.intersection(words)
    if not (nouns or recipient) or not verbs or verbs[0][0] > 1 or any(v[0] in SOCIAL | STATE or v[5] == "past" for _, v in verbs):
        return decision
    predicate = verbs[0][1]
    if role == "owner" and predicate[1] == "INFN":
        return Decision("obligation", "owner", text, .94, "create", "DEFERRED_PERSONAL_OBLIGATION")
    if role == "peer" and predicate[2] == "impr":
        return Decision("request", "owner", text, .93, "create", "DEFERRED_DIRECT_REQUEST")
    return decision


def uncertain_change(t):
    return bool(re.search(
        r'[?«»"“”]|\b(?:если|бы|наверное|вероятно|кажется|видимо|может|возможно|вроде|говорит|говорил)\b'
        r'|\bне\s+(?:(?:все|совсем|полностью|было|будет|нужно|надо|хочу|стоит)\s+)?'
        r'(?:готов\w*|сдела\w*|выполн\w*|отмен\w*|отбой|перен\w*|забей)\b'
        r'|\b(?:отбой|отмен\w*)\s+не\b', t))


def lifecycle(text, owner):
    """Только утвердительные реплики. Связь с задачей проверяет CrossMessageContext."""
    t = normalize(text).strip(" .!")
    if re.search(r'[?«»"\n,;]|\b(?:если|бы|наверное|может|вчера|раньше|он|она|они|кажется|говорит|говорил)\b', t):
        return None
    if uncertain_change(t):
        return None
    cancellation = re.fullmatch(
        r"(?:(?P<topic>[а-яa-z-]+) )?(?:(?:больше|уже) не ?(?:актуал(?:ен|ьн[оаы])|требуется|нуж(?:ен|н[аыо]))|отменяем)", t)
    if cancellation:
        topic = cancellation["topic"]
        if not topic or topic == "это" or any(p[1] == "NOUN" for p in morphology(topic)):
            return "CANCEL_TASK"
    if owner and re.fullmatch(r"(?:я )?(?:уже )?(?:все )?(?:сделал[аи]?|закончил[аи]?|выполнил[аи]?|готово)", t):
        return "COMPLETE_TASK"
    if owner and completion_action(t):
        return "MATCH_COMPLETION"
    return None


def completion_action(text):
    t = normalize(text).strip(" .!")
    if not re.fullmatch(r"[а-яa-z -]+",t) or uncertain_change(t):
        return None
    _, words, verbs, nouns, dated = evidence(t)
    # «Смету» может быть формой глагола «смести».
    nouns = {forms[0][0] for word in words if (forms := morphology(word)) and forms[0][1] == "NOUN"}
    verbs = [(i, f) for i, f in verbs if morphology(words[i])[0][1] != "NOUN"]
    if dated or not nouns or len(verbs)!=1 or len(words)>7:
        return None
    _, verb = verbs[0]
    if verb[5]!="past" or verb[4]!="sing" or verb[0] in STATE | SOCIAL:
        return None
    # Без подлежащего разрешаем только краткий отчёт с явным «уже».
    if "я" not in words and ("уже" not in words or len(nouns) != 1):
        return None
    if set(words) & {"не","нет","едва","почти","якобы","только","бы","ли","он","она","они","ты","вы","мы"}:
        return None
    for word in words:
        if word in ("я","уже"):
            continue
        forms=morphology(word)
        if not forms or forms[0][1] not in ("NOUN","ADJF","VERB"):
            return None
    return verb[0]


def matching_action(text, body):
    verb = completion_action(text)
    return bool(verb and any(form[0] == verb for _, form in evidence(body)[2]))


def feedback_signal(rows, owner, chat, cid, intent, now):
    """Теневое исследование. Учитываем только действительные явные оценки."""
    votes = [row.get("feedback") for row in rows
             if row.get("owner") == owner and row.get("chat") == chat and row.get("cid") == cid
             and row.get("intent") == intent and row.get("deadline", 0) > now]
    positive = sum(v in ("correct", "correct_by_user", "confirmed_by_user") for v in votes)
    negative = votes.count("misclassified")
    if positive + negative < 5:
        return "insufficient"
    return "review" if negative > positive else "retain"
