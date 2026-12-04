"""Final semantic admission shared by rules, ML, legacy/context and voice sources.

No user text is logged. Reason codes describe decisions, never probabilities.
"""

import re
from dataclasses import replace

MODES = ("strict", "balanced", "extended")
SOCIAL = {
    "беречь",
    "отдыхать",
    "отдохнуть",
    "ужинать",
    "кушать",
    "есть",
    "спать",
    "улыбаться",
    "стараться",
    "радоваться",
    "переживать",
    "наслаждаться",
    "держаться",
    "жить",
    "любить",
}
STATE = {
    "идти",
    "ехать",
    "работать",
    "валить",
    "светить",
    "дуть",
    "болеть",
    "чувствовать",
    "знать",
    "думать",
    "понимать",
    "мочь",
    "хотеть",
    "уметь",
    "казаться",
    "становиться",
    "быть",
}


def evidence(text):
    from journal_nlp import normalize, morphology

    from memory_pragmatics import semantic_text
    t = normalize(semantic_text(text))
    tokens = re.findall(r"[а-яa-z0-9]+", t)[:120]
    from journal_nlp import contextual_analysis
    parsed = [(i,p) for i,w in enumerate(tokens) if (p:=contextual_analysis(w,tokens[i-1] if i else None))]
    verbs = [(i, p) for i, p in parsed if p[1] in ("VERB", "INFN")]
    nouns = {p[0] for _, p in parsed if p[1] == "NOUN"}
    # Substantivized document/object names can tie with adjectives (e.g. накладная).
    for word in tokens:
        variants=morphology(word)
        if variants and variants[0][1]=="ADJF":
            nouns.update(p[0] for p in variants if p[1]=="NOUN" and p[-1]>=0.15)
    time_hint = bool(
        re.search(
            r"\b(?:завтра|послезавтра|сегодня|через|вечер\w*|утр\w*|днем|понедельник\w*|вторник\w*|сред[уы]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|недел\w*|дедлайн|до обеда|после обеда|после пар|после работы)\b|\d{1,2}:\d{2}",
            t,
        )
    )
    return t, tokens, verbs, nouns, time_hint


def uncertain_intention(text):
    t, tokens, verbs, nouns, dated = evidence(text)

    if re.search(
        r"\b(?:хз|фиг знает|фиг его знает|не уверен|не уверена|пока не решил|пока не решила|как-нибудь|может потом|кто его знает|сам не знаю|вряд ли|не обещаю|сомневаюсь)\b",
        t,
    ):
        return "UNCERTAIN_INTENTION"
    cognition = [
        p
        for _, p in verbs
        if p[0]
        in (
            "подумать",
            "думать",
            "обдумать",
            "прикинуть",
            "решить",
            "посмотреть",
            "поглядеть",
            "попробовать",
            "постараться",
            "попытаться",
        )
        and p[3] == "1per"
        and p[5] == "futr"
    ]
    if cognition and not nouns:
        return "NON_COMMITTAL_RESPONSE"
    if (
        cognition
        and all(
            p[0]
            in (
                "подумать",
                "думать",
                "обдумать",
                "прикинуть",
                "решить",
                "посмотреть",
                "поглядеть",
            )
            or p[1] == "INFN"
            for _, p in verbs
        )
        and not re.search(r"\b(?:обещаю|обязуюсь|точно|до \d|к \d)\b", t)
    ):
        return "UNCONFIRMED_COMMITMENT"
    return None


def exclusion(text):
    from journal_nlp import CONVERSATIONAL

    from memory_pragmatics import exclusion as pragmatic_exclusion
    pragmatic = pragmatic_exclusion(text)
    if pragmatic:
        return pragmatic
    t, tokens, verbs, nouns, dated = evidence(text)
    reporting = any(p[0] in {'сказать','написать','спросить','попросить','процитировать','цитировать'}
                    and p[1]=='VERB' and p[2]!='impr' for _,p in verbs)
    if reporting and (':' in t or re.search(r'[«»"“”]',t)):
        return 'REPORTED_SPEECH_NOT_NEW_TASK'
    if (any(w in ('я','мы') for w in tokens)
            and verbs and all(p[1]=='VERB' and p[5] in ('past','pres') and p[2]!='impr' for _,p in verbs)
            and not re.search(r'\b(?:напомни|прошу|обещаю|обязуюсь)\b',t)):
        return 'PRESENT_OR_PAST_REPORT'
    if re.fullmatch(r'(?:ну\s+)?(?:давай(?:те)?[,! ]*\s*)?(?:до связи|до скорого|до встречи)[!. ]*',t):
        return 'SOCIAL_FAREWELL'
    # Attention-getting imperatives need a concrete complement or scheduled action.
    if (verbs and all(p[0] in {'слушать','слышать','смотреть'} for _,p in verbs)
            and not nouns and not dated):
        return 'DISCOURSE_WITHOUT_ACTION_TARGET'
    if not tokens or len(t) > 1200 or t.startswith("/"):
        return "NO_ACTION_TEXT"
    uncertainty = uncertain_intention(text)
    if uncertainty:
        return uncertainty
    if CONVERSATIONAL.search(t):
        return "CONVERSATIONAL_FORMULA"
    if re.search(
        r"\b(?:вот бы|было бы здорово|хорошо бы нам|мечтаю|мечтаем|если бы|представим)\b",
        t,
    ):
        return "WISH_OR_HYPOTHESIS"
    if re.search(
        r"\b(?:каждый раз|всегда|обычно|постоянно|вообще|по привычке)\b", t
    ) and not re.search(r"\b(?:напомни|не забудь|прошу|пожалуйста)\b", t):
        return "HABIT_OR_GENERAL_RULE"
    if re.search(
        r"^\s*(?:ему|ей|им|он|она|они)\b.*\b(?:нужно|надо|необходимо|долж\w*|будет|будут)\b",
        t,
    ):
        return "THIRD_PARTY_OBLIGATION"
    from journal_nlp import morphology
    named_obligation = re.match(r"^\s*([^,.;:!?]{1,96})\s+(?:должен|должна|должны|обязан|обязана|обязаны)\b", t)
    if named_obligation and not any(p[2]=="impr" for _,p in verbs):
        subject = re.findall(r"[а-яa-z]+", named_obligation[1])
        temporal_subjects = {"утро","вечер","ночь","день","понедельник","вторник","среда","четверг",
                             "пятница","суббота","воскресенье","неделя","месяц","год","час","минута","срок"}
        if not {"я","мы","ты","вы","мне","нам","вам","тебе"}.intersection(subject) and any(
            (analyses:=morphology(word)) and analyses[0][1]=="NOUN" and analyses[0][0] not in temporal_subjects
            for word in subject
        ):
            return "THIRD_PARTY_OBLIGATION"
    habitual_quantifier = any((v:=morphology(word)) and v[0][0]=="каждый" for word in tokens)
    recurring_period = bool(nouns & {"день","утро","вечер","ночь","неделя","месяц","год"})
    explicit_action = re.search(r"\b(?:напомни|не забудь|прошу|пожалуйста)\b",t)
    personal_deadline = re.search(r"\b(?:завтра|послезавтра|через|до пятницы|до понедельника)\b|\d{1,2}:\d{2}",t)
    if habitual_quantifier and recurring_period and not explicit_action and not personal_deadline:
        if not any(p[2]=="impr" for _,p in verbs):
            return "HABIT_OR_GENERAL_RULE"
    time_nouns = {
        "день",
        "ночь",
        "утро",
        "вечер",
        "время",
        "понедельник",
        "вторник",
        "среда",
        "четверг",
        "пятница",
        "суббота",
        "воскресенье",
        "неделя",
        "месяц",
        "год",
        "здоровье",
        "нерв",
        "сила",
    }
    if (
        any(p[0] in SOCIAL for _, p in verbs)
        and not nouns - time_nouns
        and not re.search(r"\b(?:напомни|не забудь)\b", t)
    ):
        return "COURTESY_WITHOUT_DELIVERABLE"
    if verbs and all(p[0] in SOCIAL | STATE for _, p in verbs) and not dated:
        return "SOCIAL_OR_PRESENT_STATE"
    if (
        any(p[0] in SOCIAL for _, p in verbs)
        and not dated
        and not nouns - {"ночь", "день", "вечер", "время", "дело"}
    ):
        return "COURTESY_WITHOUT_DELIVERABLE"
    return None


def eligibility(text, role, decision, mode="balanced", confirmed=False):
    """Never promote a rejected intention. Explicit UI actions bypass automatic NLP."""
    from journal_nlp import temporal, Decision

    mode = mode if mode in MODES else "strict"
    reason = exclusion(text)
    if reason:
        return Decision(reason=reason)
    if decision.decision not in ("create", "suggest"):
        return decision
    t, tokens, verbs, nouns, dated = evidence(text)

    # Классификатор может только снять автоматическое поручение. Явное
    # напоминание и подтверждённое действие не теряются из-за бытовой лексики.
    if (not confirmed and decision.intent in ('instruction','request')
            and decision.reason!='EXPLICIT_INDIRECT_REQUEST'
            and not re.search(r'\b(?:напомни|напомните|не забудь|не забудьте|я прошу|я поручаю)\b',t)):
        from language_understanding_v4 import non_actionable
        if non_actionable(text,role):
            return Decision(reason='CONVERSATIONAL_NON_OBLIGATION_V4')

    def reject(code):
        return Decision(reason=code)

    finite = [(i, p) for i, p in verbs if p[1] == "VERB"]
    if (
        finite
        and not confirmed
        and decision.intent not in ("explicit_reminder", "request")
        and decision.reason != "EXPLICIT_JOINT_AGREEMENT"
    ):
        index, predicate = finite[0]
        from journal_nlp import morphology

        variants = morphology(tokens[index])
        if any(
            w in ("я", "мы", "он", "она", "они", "вы", "ты") for w in tokens[:index]
        ) and any(p[5] == "past" for p in variants):
            return reject("CURRENT_OR_PAST_REPORT")
        if (
            predicate[5] in ("past", "pres")
            and any(
                w in ("я", "мы", "он", "она", "они", "вы", "ты") for w in tokens[:index]
            )
            and predicate[2] != "impr"
        ):
            return reject("CURRENT_OR_PAST_REPORT")
        if predicate[5] == "past" and re.search(
            r"\b(?:только что|уже|вчера|раньше)\b", t
        ):
            return reject("COMPLETED_REPORT_NOT_INSTRUCTION")
    if decision.assignee not in ("owner", "joint", "unknown"):
        return reject("NOT_OWNER_TASK")
    meeting = bool(
        nouns & {"созвон", "встреча", "совещание", "собеседование", "прием", "занятие"}
    ) and (dated or confirmed)
    if not verbs and decision.intent != "explicit_reminder" and not meeting:
        return reject("NO_CONCRETE_ACTION")
    if decision.intent == "joint_plan":
        future = any(
            p[3] == "1per" and p[4] == "plur" and p[5] == "futr" for _, p in verbs
        )
        invitation = "давай" in tokens or "давайте" in tokens
        practical = any(p[0] not in SOCIAL | STATE for _, p in verbs)
        if not (practical or meeting) or not (
            confirmed
            or decision.reason == "EXPLICIT_JOINT_AGREEMENT"
            or meeting
            or invitation
            or future
            and dated
            or re.search(r"\bнам (?:нужно|надо)\b", t)
            and (dated or mode == "extended")
        ):
            return reject("NO_JOINT_AGREEMENT")
    if decision.intent == "commitment":
        finite = [p for _, p in verbs if p[1] == "VERB"]
        if (
            finite
            and finite[0][5] != "futr"
            and finite[0][0] not in ("обещать", "обязаться")
        ):
            return reject("UNCONFIRMED_COMMITMENT")
        if not nouns and not any(
            w in ("мне", "ему", "ей", "нам", "ним", "ней") for w in tokens
        ):
            return reject("MISSING_CONCRETE_ACTION" if dated else "VAGUE_FUTURE_ACTION")
        if not any(p[5] == "futr" and p[3] == "1per" for _, p in verbs):
            return reject("NO_FUTURE_COMMITMENT")
        if all(p[0] in SOCIAL | STATE for _, p in verbs) and not dated:
            return reject("STATE_NOT_COMMITMENT")
    if decision.intent == "obligation":
        anchored = bool(re.search(r"\b(?:мне|нам|я|мы|тебе|ты|должен|должна)\b", t))
        if not anchored and not dated and not confirmed:
            return reject("UNASSIGNED_NECESSITY")
    # Missing object/action remains a silent candidate only in explicitly wider modes.
    if (
        decision.decision == "suggest"
        and decision.reason.startswith("missing")
        and mode == "strict"
    ):
        return reject("INSUFFICIENT_ACTION_CONTEXT")
    if (
        decision.decision == "create"
        and decision.intent in ("instruction", "request")
        and not nouns
        and not any(
            w in ("ему", "ей", "мне", "нам", "ним", "ней", "туда") for w in tokens
        )
        and len(tokens) < 2
    ):
        return reject("NO_ACTION_TARGET")
    return replace(
        decision, reason=decision.reason or "ACTIONABLE_" + decision.intent.upper()
    )


def time_fragment(text):
    """A date inside an unrelated sentence is not a deadline clarification."""
    from journal_nlp import normalize, NUMBERS, WEEKDAYS, MONTHS

    from russian_time import remove_clock_spans
    original = normalize(text)
    t = remove_clock_spans(original)
    words = re.findall(r"[а-яa-z]+", t)
    allowed = (
        set(NUMBERS)
        | set(WEEKDAYS)
        | set(MONTHS)
        | {
            "в",
            "во",
            "до",
            "к",
            "ко",
            "на",
            "через",
            "после",
            "не",
            "позднее",
            "ранее",
            "завтра",
            "сегодня",
            "послезавтра",
            "утром",
            "утра",
            "вечером",
            "вечера",
            "вечеру",
            "днем",
            "дня",
            "день",
            "ночью",
            "ночи",
            "полчаса",
            "час",
            "часа",
            "часов",
            "минут",
            "минуту",
            "минуты",
            "неделю",
            "недели",
            "дней",
            "два",
            "конца",
            "конец",
            "месяца",
            "следующей",
            "следующий",
            "следующего",
            "этой",
            "этом",
            "неделе",
            "выходных",
            "обеда",
            "пяти",
            "лучше",
            "нет",
            "хотя",
            "перенеси",
            "перенос",
            "переносим",
            "срок",
            "теперь",
            "давай",
            "давайте",
        }
    )
    return bool(original) and (bool(words) or t != original) and all(w in allowed for w in words)


def context_admissible(text, intent):
    from journal_nlp import normalize

    t = normalize(text)
    if exclusion(text):
        return False
    if intent == "confirmation":
        if re.fullmatch(r"(?:я )?(?:беру|возьму) (?:это )?на себя[.! ]*|(?:я )?займусь этим[.! ]*|это на мне[.! ]*",t):
            return True
        return bool(
            re.fullmatch(
                r"(?:да(?:,? (?:давай|договорились))?|хорошо|ок(?:ей)?|ладно|согласен|согласна|подтверждаю|договорились|подходит|сделаю)(?:\s+по\s+[а-я0-9 -]+)?[.! ]*",
                t,
            )
        )
    if intent in ("cancel", "complete"):
        return "?" not in t and not re.search(
            r"\b(?:вчера|раньше|было|были|бы|обычно|каждый|он|она|они)\b", t
        )
    return True
