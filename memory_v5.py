"""Отбор задач и уточнений. Личные примеры остаются в профиле владельца."""
import re

from journal_nlp import Decision, normalize, morphology
from memory_eligibility import SOCIAL, STATE, evidence, exclusion

# Короткая просьба с конкретным бытовым объектом относится к текущему
# моменту только без срока, обещания, дополнительного действия или важности.
IMMEDIATE = {
    "подать": {"соль", "перец", "вода", "салфетка", "стакан", "ложка", "вилка", "пульт"},
    "передать": {"соль", "перец", "салфетка", "ложка", "вилка", "пульт"},
    "дать": {"вода", "стакан", "соль", "ложка", "салфетка", "пульт"},
    "открыть": {"окно", "дверь", "форточка"},
    "закрыть": {"окно", "дверь", "форточка"},
    "включить": {"свет", "лампа", "чайник"},
    "погасить": {"свет", "лампа"},
    "принести": {"вода", "стакан", "ложка", "салфетка", "пульт"},
    "выключить": {"свет", "лампа", "чайник"},
}
DEFER = re.compile(r"\b(?:потом|позже|как (?:сможешь|освободишься)|когда (?:сможешь|освободишься)|на днях|после|перед|к вечеру|обязательно|важно|не забудь|напомни|с утра|когда вернешься)\b")
COMMIT = re.compile(r"^(?:мне бы не забыть|мне (?:еще )?предстоит|мне (?:еще )?(?:надо|нужно) будет|мне (?:важно|необходимо)|не забыть|надо не забыть|я (?:обещаю|обязуюсь))\s+(.+)$")
REQUEST = re.compile(r"^(?:(?:как|когда) (?:сможешь|освободишься|вернешься|выйдешь|будет (?:время|минутка))|на днях|чуть позже)[, ]+\s*(.+)$")


def refine(text, role, decision, mode, confirmed):
    if confirmed or not isinstance(text, str) or not text or len(text) > 1200:
        return decision
    t = normalize(text).strip(" .!")
    if decision.intent in ("complete", "cancel", "reschedule") and uncertain_change(t):
        return Decision(reason="NEGATED_OR_UNCERTAIN_CHANGE")
    if decision.decision in ("create", "suggest"):
        if role == "peer" and decision.intent in ("instruction", "request"):
            _, words, verbs, nouns, dated = evidence(text)
            direct = len(verbs) == 1 and verbs[0][1][2] == "impr"
            modal = (len(verbs) == 2 and verbs[0][1][0] == "мочь" and verbs[0][1][3] == "2per"
                     and verbs[0][1][5] == "pres" and verbs[1][1][1] == "INFN")
            objects = nouns - {"минутка"} if "на минутку" in t else nouns
            if (not dated and not DEFER.search(t) and len(words) <= 7 and (direct or modal)
                    and objects and objects <= IMMEDIATE.get(verbs[-1][1][0], set())
                    and not re.search(r"\d|[,;]\s*\w+\s+\w+|(?:^| )(?:до|через|на|для|затем) ", t.replace("на минутку", ""))):
                return Decision(reason="IMMEDIATE_LOCAL_REQUEST")
        return decision
    if role not in ("owner", "peer") or mode not in ("strict", "balanced", "extended") or decision.decision != "ignore":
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
    if owner and re.fullmatch(r"я (?:уже )?[а-я]+л[а]? [а-яa-z-]+", t):
        forms = morphology(t.split()[-2])
        if forms and forms[0][5] == "past" and forms[0][0] not in STATE | SOCIAL:
            return "MATCH_COMPLETION"
    return None


def matching_action(text, body):
    verb = morphology(normalize(text).strip(" .!").split()[-2])[0][0]
    return any(form[0] == verb for _, form in evidence(body)[2])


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
