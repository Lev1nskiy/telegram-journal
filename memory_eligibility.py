"""Final semantic admission shared by rules, ML, legacy/context and voice sources.

No user text is logged. Reason codes describe decisions, never probabilities.
"""

import re
from dataclasses import replace

MODES = ("strict", "balanced", "extended")
# 2.5.6 keeps MODES only as a legacy import symbol: all profiles use one
# uniform admission contract and user-facing mode switching is removed.
UNIFORM_MODE = "uniform"
SOCIAL = {
    "беречь",
    "отдыхать",
    "отдохнуть",
    "ужинать",
    "обедать",
    "завтракать",
    "пить",
    "кушать",
    "есть",
    "поесть",
    "попить",
    "спать",
    "гулять",
    "улыбаться",
    "стараться",
    "радоваться",
    "переживать",
    "наслаждаться",
    "держаться",
    "жить",
    "любить",
    "выздоравливать",
    "выздороветь",
    "высыпаться",
    "выспаться",
    "крепиться",
    "целовать",
    "цаловать",
}
STATE = {
    "идти",
    "пойти",
    "ехать",
    "езжать",
    "ездить",
    "поехать",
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
    "пытаться",
}


def evidence(text):
    from journal_nlp import normalize, morphology

    from memory_pragmatics import semantic_text
    t = normalize(semantic_text(text))
    tokens = re.findall(r"[а-яa-z0-9]+(?:-(?:нибудь|либо|то))?", t)[:120]
    from journal_nlp import contextual_analysis
    parsed = [(i,p) for i,w in enumerate(tokens) if (p:=contextual_analysis(w,tokens[i-1] if i else None))]
    verbs = [(i, p) for i, p in parsed if p[1] in ("VERB", "INFN")]
    nouns = {p[0] for _, p in parsed if p[1] == "NOUN"}
    # Substantivized document/object names can tie with adjectives (e.g. накладная).
    for word in tokens:
        variants=morphology(word)
        if variants and variants[0][1]=="ADJF":
            nouns.update(p[0] for p in variants if p[1]=="NOUN" and p[-1]>=0.15)
    # A substantivized adjective/participle in object position after a verb is
    # a concrete object («разберу входящие», «оплачу проездной», «забронирую
    # переговорную», «отправил накладные»).
    by_index = {i: p for i, p in parsed}
    for i, p in parsed:
        if p[1] in ("ADJF", "PRTF") and i > 0:
            previous = by_index.get(i - 1)
            if previous and previous[1] in ("VERB", "INFN"):
                nouns.add(p[0])
    time_hint = bool(
        re.search(
            r"\b(?:завтра|послезавтра|сегодня|через|в\s+течение|до\s+конца|"
            r"до\s+вечера|с\s+утра|вечер\w*|утр\w*|днем|понедельник\w*|вторник\w*|"
            r"сред[уы]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|недел\w*|выходн\w*|"
            r"дедлайн|до обеда|после обеда|после пар|после работы|"
            r"пол(?:втор|трет|четверт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат)\w*|"
            r"без\s+(?:десяти|пятнадцати|четверти|пяти|двадцати)\b|"
            r"(?:к|до|после)\s+(?:пяти|шести|семи|восьми|девяти|десяти|одиннадцати|двенадцати|часу|двум|трем|четырем)\b|"
            r"января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|"
            r"час(?:а|ов)?\s+через|минут\w*)\b|\d{1,2}:\d{2}",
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
        and not (dated and nouns)
        and not re.search(r"\b(?:обещаю|обязуюсь|точно|до \d|к \d)\b", t)
    ):
        return "UNCONFIRMED_COMMITMENT"
    return None


_CLAUSE = re.compile(r"[;.!?]+|[,—](?!\s*(?:что|чтобы|как)\b)\s*")
_SUBORDINATE = re.compile(r"\b(?:что|чтобы|как|когда)\b")
_EXPLICIT_NECESSITY = re.compile(r"\b(?:нужно|надо|необходимо|должен|должна)\b")
_SOURCE_FRAME = re.compile(r"\b(?:из|с|со|от)\s+[а-яa-z]{2,}\b")
_INFO_PREDICATES = {
    "сказать", "написать", "отвечать", "ответить", "объяснить", "объяснять",
    "уточнить", "уточнять", "сообщить", "сообщать", "дать", "давать",
    "скинуть", "скидывать", "отправить", "отправлять", "закинуть", "кидать",
    "понимать", "понять", "знать", "думать", "помнить", "выяснить", "спросить",
    "спрашивать",
}
_COMMITMENT_DELIVERABLE = {
    "отправить", "отправлять", "передать", "передавать", "прислать", "присылать",
    "скинуть", "скидывать", "подготовить", "готовить", "сделать", "делать",
    "проверить", "проверять", "оплатить", "оплачивать", "забрать", "забирать",
    "позвонить", "звонить", "написать", "писать", "купить", "покупать",
    "заказать", "заказывать", "подписать", "подписывать", "провести", "проводить",
    "собрать", "собирать", "назначить", "назначать", "исправить", "исправлять",
    "загрузить", "загружать", "выполнить", "выполнять",
    "принести", "приносить", "отнести", "относить", "записать", "записывать",
    "распечатать", "распечатывать", "сверить", "сверять", "починить", "починять",
    "вынести", "выносить", "убрать", "убирать", "приготовить", "приготовлять",
    "сварить", "варить", "покормить", "кормить", "вызвать", "вызывать",
    "забронировать", "бронировать", "перевести", "переводить", "заполнить",
    "заполнять", "согласовать", "согласовывать",
    "разобрать", "разбирать", "обновить", "обновлять", "отвезти", "отвозить",
    "сдать", "сдавать", "найти", "находить", "выяснить", "выяснять",
    "попросить", "просить", "сообщить", "сообщать", "перезвонить", "получить",
    "оформить", "оформлять", "полить", "поливать", "отвезти", "отвозить",
}
_CONFIRMATION_TEXT = re.compile(
    r"(?:да(?:,? (?:давай|договорились))?|хорошо|ок(?:ей)?|ладно|согласен|согласна|подтверждаю|договорились|подходит|сделаю)(?:\s+по\s+[а-я0-9 -]+)?[.! ]*"
)


def _past_or_imperative(words, index, variants):
    """Use agreement and argument case when forms such as «пришли» collide."""
    from journal_nlp import morphology, nominal_cases

    past = next((p for p in variants if p[1] == "VERB" and p[5] == "past" and p[-1] >= .15), None)
    if past is None:
        return None
    before, after = words[:index], words[index + 1:]
    imperative = any(p[2] == "impr" and p[-1] >= .05 for p in variants)
    if not imperative:
        return past if past == variants[0] else None
    # Nouns inside a prepositional phrase ("в ближайшие дни", "по возможности")
    # are not the nominative subject of a homonymous past/imperative verb.
    prepositions = {
        "в", "во", "на", "за", "к", "ко", "по", "под", "над", "о", "об", "от",
        "до", "из", "с", "со", "у", "для", "без", "при", "через", "между",
        "перед", "после", "около", "ради", "про", "сквозь",
    }
    subject_candidates = []
    for pos, word in enumerate(before):
        window = before[max(0, pos - 3):pos]
        if any(prev in prepositions for prev in window) and not any(
            (forms := morphology(prev)) and forms[0][1] in ("VERB", "CONJ")
            for prev in window
        ):
            continue
        subject_candidates.append(word)
    nominative_before = any("nomn" in nominal_cases(word, past[4]) for word in subject_candidates)
    # An argument inside a prepositional phrase does not supply the
    # imperative's direct object or the indicative's grammatical subject.
    bare = []
    for word in after[:3]:
        forms = morphology(word)
        if forms and forms[0][1] == "PREP":
            break
        bare.append(word)
    heads = [
        word for i, word in enumerate(bare)
        if not (
            i + 1 < len(bare)
            and (forms := morphology(word)) and forms[0][1] == "ADJF"
            and (next_forms := morphology(bare[i + 1])) and next_forms[0][1] in ("NOUN", "ADJF")
        )
    ]
    after_case = [nominal_cases(word, minimum=.015) for word in heads]
    postposed = [nominal_cases(word, past[4], .015) for word in heads]
    clear_subject = any("nomn" in cases and "accs" not in all_cases for cases, all_cases in zip(postposed, after_case))
    origin = _SOURCE_FRAME.search(" ".join(before)) or (
        any("datv" in nominal_cases(word) for word in before)
        and _SOURCE_FRAME.search(" ".join(after))
    )
    if nominative_before or clear_subject or origin and any("nomn" in cases for cases in postposed):
        return past
    if past == variants[0] and not any("accs" in cases for cases in after_case):
        return past
    return next(p for p in variants if p[2] == "impr" and p[-1] >= .05)


def past_narration(text):
    """Resolve conflicting readings at the clause level before scoring an intent."""
    from journal_nlp import (
        CANCEL, DONE, INDIRECT_REQUEST, contextual_analysis, joint_agreement, morphology, polite_conditional,
    )

    if CANCEL.search(text) or DONE.search(text) or _CONFIRMATION_TEXT.fullmatch(text) or polite_conditional(text):
        # The existing lifecycle rules still confirm a completion or cancellation
        # against a matching task. This check only rejects automatic new actions.
        return False
    past_seen = independent_action = False
    for clause in _CLAUSE.split(text, maxsplit=24):
        main = _SUBORDINATE.split(clause, maxsplit=1)[0]
        words = re.findall(r"[а-яa-z0-9]+", main)[:120]
        past = action = ambiguous_action = infinitive = False
        for index, word in enumerate(words):
            variants = morphology(word)
            if not variants:
                continue
            previous = words[index - 1] if index else None
            primary = variants[0]
            reading = _past_or_imperative(words, index, variants) or contextual_analysis(word, previous)
            if reading[1] == "INFN":
                infinitive = True
            if reading[1] != "VERB":
                continue
            if reading[5] == "past":
                past = True
            elif reading[2] == "impr" or reading[5] == "futr" and reading[3] in ("1per", "2per"):
                # After a past predicate a nominal homonym cannot start a new
                # action without an independent clause, even after «и».
                if primary[1] == "VERB" and (not past or previous in ("и", "а", "но", "потом", "затем")):
                    action = True
                elif not past:
                    ambiguous_action = True
        indirect = not past and INDIRECT_REQUEST.search(clause)
        independent_action |= bool(
            indirect or action or not past and (ambiguous_action or infinitive and _EXPLICIT_NECESSITY.search(main))
        )
        past_seen |= past
        if not past and not indirect and main != clause:
            # A stand-alone quoted/subordinate action is not a request. Its
            # past form still contributes evidence of a report.
            tail = clause[len(main):]
            past_seen |= any(
                bool(forms and forms[0][1] == "VERB" and forms[0][5] == "past")
                for w in re.findall(r"[а-яa-z]+", tail)[:120]
                if (forms := morphology(w))
            )
    # An explicit agreement refers to a committed next action even though
    # the act of agreeing is grammatically in the past.
    return past_seen and not independent_action and not joint_agreement(text)


def exclusion(text):
    from journal_nlp import CONVERSATIONAL

    from memory_pragmatics import exclusion as pragmatic_exclusion
    pragmatic = pragmatic_exclusion(text)
    if pragmatic:
        return pragmatic
    t, tokens, verbs, nouns, dated = evidence(text)
    if re.search(
        r"\b(?:мне|нам|тебе|вам|ему|ей|им)\s+не\s+(?:нужно|надо|необходимо),?\s+чтобы\b",
        t,
    ):
        return "NEGATIVE_INDIRECT_REQUEST"
    reporting = any(p[0] in {'сказать','написать','спросить','попросить','процитировать','цитировать'}
                    and p[1]=='VERB' and p[2]!='impr' for _,p in verbs)
    # A colon inside a clock («11:00») is not reported speech.
    if reporting and (re.search(r':(?!\d)', t) or re.search(r'[«»"“”]',t)):
        return 'REPORTED_SPEECH_NOT_NEW_TASK'
    indirect_request = re.search(
        r"\b(?:(?:мне|нам)\s+)?(?:(?:нужно|надо|необходимо|важно)|я\s+(?:прошу|поручаю))\s*,?\s+чтобы\s+(?:ты|вы)\b",
        t,
    )
    if past_narration(t) and not indirect_request:
        return "PAST_NARRATION_NO_INDEPENDENT_ACTION"
    if (any(w in ('я','мы') for w in tokens)
            and verbs and all(p[1]=='VERB' and p[5] in ('past','pres') and p[2]!='impr' for _,p in verbs)
            and not re.search(r'\b(?:напомни|прошу|обещаю|обязуюсь)\b',t)
            and not (
                re.search(r'\bмы\s+с\s+(?:тобой|вами)\b', t)
                and re.search(
                    r'\b(?:завтра|послезавтра|сегодня|через|скоро|потом|'
                    r'в\s+(?:понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|'
                    r'на\s+следующей\s+неделе)\b',
                    t,
                )
            )):
        return 'PRESENT_OR_PAST_REPORT'
    if re.fullmatch(r'(?:ну\s+)?(?:давай(?:те)?[,! ]*\s*)?(?:до связи|до скорого|до встречи)[!. ]*',t):
        return 'SOCIAL_FAREWELL'
    # Attention-getting imperatives need a concrete complement or scheduled action.
    if (verbs and all(p[0] in {'слушать','слышать','смотреть'} for _,p in verbs)
            and not nouns and not dated):
        return 'DISCOURSE_WITHOUT_ACTION_TARGET'
    if not tokens or len(t) > 1200 or t.startswith("/"):
        return "NO_ACTION_TEXT"
    from journal_nlp import QUESTION_WORDS
    from journal_nlp import TEMPORAL_SUBORDINATE, strip_temporal_subordinate
    temporal_subordinate_action = bool(
        TEMPORAL_SUBORDINATE.search(t) and strip_temporal_subordinate(t) != t
    )
    if (
        not dated
        and not temporal_subordinate_action
        and not re.search(r"\b(?:напомни|напомните|не забудь|не забудьте|я прошу|я поручаю)\b", t)
        and any(word in QUESTION_WORDS for word in tokens)
        and any(p[0] in _INFO_PREDICATES for _, p in verbs)
    ):
        return "QUESTION_OR_INFO_REQUEST"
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

    # 2.5.6: sensitivity modes do not alter admission.
    mode = UNIFORM_MODE
    reason = exclusion(text)
    if reason:
        return Decision(reason=reason)
    if decision.decision not in ("create", "suggest"):
        return decision
    t, tokens, verbs, nouns, dated = evidence(text)

    # Классификатор может только снять автоматическое поручение. Явное
    # напоминание, подтверждённое действие и явный императив с конкретным
    # объектом и сроком не теряются из-за бытовой лексики/вежливых хвостов.
    strong_scheduled_imperative = bool(
        dated and nouns and any(p[2] == "impr" for _, p in verbs)
    )
    if (not confirmed and decision.intent in ('instruction','request')
            and decision.reason!='EXPLICIT_INDIRECT_REQUEST'
            and not strong_scheduled_imperative
            and not re.search(r'\b(?:напомни|напомните|не забудь|не забудьте|я прошу|я поручаю)\b',t)):
        from language_understanding_v4 import non_actionable
        if non_actionable(text,role):
            return Decision(reason='CONVERSATIONAL_NON_OBLIGATION_V4')

    def reject(code):
        return Decision(reason=code)

    explicit_promise_text = bool(
        re.search(r"\b(?:обещаю|обязуюсь|не забуду|запомни|напомни)\b", t)
    )
    finite = [(i, p) for i, p in verbs if p[1] == "VERB"]
    if (
        finite
        and not confirmed
        and not explicit_promise_text
        and decision.intent not in ("explicit_reminder", "request", "joint_plan")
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
        practical = any(
            p[0] not in SOCIAL | STATE and p[0] not in ("давать", "дать")
            for _, p in verbs
        )
        explicit_agreement = decision.reason == "EXPLICIT_JOINT_AGREEMENT"
        # A bare «давай/го», an unfinished phrase or a casual idea without a
        # deadline is not a joint task.  A named meeting or explicit agreement
        # still works without an invented clock.
        if not (practical or meeting) or not (
            confirmed
            or explicit_agreement
            or meeting and dated
            or dated and (practical or future or invitation)
            or re.search(r"\bнам (?:нужно|надо)\b", t) and dated
        ):
            return reject("NO_JOINT_AGREEMENT")
    if decision.intent == "commitment":
        finite = [p for _, p in verbs if p[1] == "VERB"]
        explicit_promise = explicit_promise_text
        if (
            finite
            and finite[0][5] != "futr"
            and finite[0][0] not in ("обещать", "обязаться")
            and not explicit_promise
        ):
            return reject("UNCONFIRMED_COMMITMENT")
        if not nouns and not any(
            w in ("мне", "ему", "ей", "нам", "ним", "ней", "тебе", "вам")
            for w in tokens
        ):
            return reject("MISSING_CONCRETE_ACTION" if dated else "VAGUE_FUTURE_ACTION")
        if not explicit_promise and not any(
            p[5] == "futr" and p[3] == "1per" for _, p in verbs
        ):
            return reject("NO_FUTURE_COMMITMENT")
        if all(p[0] in SOCIAL | STATE for _, p in verbs) and not explicit_promise:
            return reject("STATE_NOT_COMMITMENT")
        deliverable = bool(
            any(p[0] in _COMMITMENT_DELIVERABLE for _, p in verbs)
            and nouns
            and not re.search(r"\b(?:когда|если|бы|может|наверное|вроде|как-нибудь)\b", t)
        )
        # Casual first-person future chatter without a date/promise and without
        # a concrete deliverable action is not a task (screenshot regressions).
        if not (dated or explicit_promise or deliverable):
            return reject("UNDATED_CASUAL_COMMITMENT")
    if decision.intent == "obligation":
        anchored = bool(re.search(r"\b(?:мне|нам|я|мы|тебе|ты|должен|должна)\b", t))
        if not anchored and not dated and not confirmed:
            return reject("UNASSIGNED_NECESSITY")
    # Missing object/action stays a silent deferred candidate (no user
    # notification); it is never promoted to a confirmed task.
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
            "с",
            "со",
            "до",
            "к",
            "ко",
            "на",
            "через",
            "после",
            "не",
            "позднее",
            "ранее",
            "раньше",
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
            "перенесите",
            "перенесем",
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
        return bool(_CONFIRMATION_TEXT.fullmatch(t))
    if intent in ("cancel", "complete"):
        return "?" not in t and not re.search(
            r"\b(?:вчера|раньше|было|были|бы|обычно|каждый|он|она|они)\b", t
        )
    return True
