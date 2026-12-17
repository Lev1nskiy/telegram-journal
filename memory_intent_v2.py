"""Compositional communicative-intent guard for Memory 2.0 (2.5.7 RC).

This module is a side-effect-free semantic veto used in addition to the
morphology/eligibility rules.  It is intentionally construction-oriented:
optative frames, greetings, discourse formulas, hypotheticals, reported
speech, questions, idioms and emotional/profanity-only reactions are
recognised by their clause structure rather than by a flat list of banned
sentences.  Real imperative/request/obligation clauses survive even when they
contain politeness, profanity or an adjacent optative tail.

No text is logged, stored or sent anywhere here.  The only persistent
feedback helper returns a small SHA-256 signature of normalised tokens for the
per-profile "Это не задача" guard in memory_tasks.
"""

from __future__ import annotations

from functools import lru_cache
import hashlib
import re

from journal_nlp import normalize

# Communicative categories used in diagnostics and QA reports.
CATEGORIES = (
    "task", "request", "reminder", "commitment", "obligation", "joint",
    "optative_wish", "greeting", "discourse_formula", "emotional_reaction",
    "profanity_reaction", "idiom", "sarcasm", "hypothetical", "quote",
    "reported_speech", "question", "rhetorical_question", "third_party",
    "uncertain", "negative", "lifecycle", "empty",
)

# Discourse particles and fillers.  They never create an obligation on their
# own; removing them from a clause is only used to inspect what remains.
_PARTICLES = frozenset({
    "ну", "ой", "эх", "эй", "ох", "ах", "ух", "да", "нет", "вот", "так",
    "значит", "короче", "просто", "вообще", "реально", "серьезно", "серьёзно",
    "ваще", "блин", "блять", "бля", "блядь", "пожалуйста", "плиз", "пж",
    "пжлст", "слушай", "слушайте", "слышь", "слышишь", "смотри", "глянь",
    "ладно", "ок", "окей", "ага", "угу", "хорошо", "спасибо", "заранее",
    "кстати", "честно", "например", "типа", "вроде", "как-то", "уже",
    "только", "именно", "теперь", "потом", "сейчас", "щас", "быстро",
    "срочно", "важно", "обязательно", "наконец", "кстати", "всё", "все",
    "это", "оно", "такой", "такая", "такое", "такие", "как", "какой",
    "какая", "какое", "какие", "кто", "что", "где", "когда", "куда", "зачем",
    "почему", "сколько",
})

_PROFANITY = frozenset({
    "бля", "блять", "блядь", "блин", "хуй", "хуя", "хуи", "хуйня", "хуйню",
    "нахуй", "нахер", "нахрен", "нафиг", "нафига", "пиздец", "пизда",
    "пизды", "пиздец", "ебать", "ебу", "ебал", "ебала", "ебаный", "ебаная",
    "ебаное", "ебаные", "ебись", "ебитесь", "сука", "сучка", "суки",
    "мудак", "мудаки", "мудака", "идиот", "идиотка", "идиоты", "дурак",
    "дура", "дураки", "дуры", "тварь", "твари", "говно", "говна", "дерьмо",
    "охуеть", "охуенно", "охуенная", "охуенный", "пидор", "пидорас",
    "гандон", "долбоеб", "долбоёб", "заебал", "заебала", "заебали",
    "заебись", "хрен", "хреново", "черт", "чёрт", "фиг", "фигня", "капец",
    "ппц", "жесть", "ужас", "кошмар", "позор", "стыд", "срам", "беда",
    "катастрофа", "трындец", "жуть", "мрак", "дичь", "бред", "чушь",
})

_REACTION_WORDS = frozenset({
    "ужас", "кошмар", "капец", "ппц", "жесть", "пиздец", "охуеть",
    "охуенно", "заебись", "супер", "класс", "круто", "отлично", "прекрасно",
    "восхитительно", "замечательно", "нормально", "плохо", "хорошо", "больно",
    "страшно", "смешно", "грустно", "обидно", "странно", "интересно",
    "серьезно", "серьёзно", "правда", "да ладно", "не может быть", "вау",
    "ого", "ничего себе", "трындец", "жуть", "мрак", "дичь", "бред",
})

_ACTION_MARKERS = re.compile(
    r"\b(?:купи|купите|позвони|позвоните|напомни|напомните|не\s+забудь|"
    r"не\s+забудьте|забери|заберите|отправь|отправьте|скинь|скиньте|"
    r"пришли|пришлите|оплати|оплатите|сделай|сделайте|проверь|проверьте|"
    r"закажи|закажите|подготовь|подготовьте|подпиши|подпишите|оформи|"
    r"оформите|уточни|уточните|заполни|заполните|разбери|разберите|"
    r"согласуй|согласуйте|забронируй|забронируйте|запиши|запишите|"
    r"прошу|поручаю|нужно|надо|необходимо|должен|должна|должны|"
    r"обещаю|обязуюсь|давай|давайте)\b"
)

_QUESTION_WORDS = {
    "кто", "что", "где", "куда", "откуда", "когда", "зачем", "почему",
    "как", "какой", "какая", "какое", "какие", "каком", "какую", "сколько",
    "скок", "чего", "разве", "неужели", "правда", "серьезно", "серьёзно",
}

_REQUEST_MARKERS = re.compile(
    r"\b(?:можешь|сможешь|можете|сможете|не\s+мог\s+бы|не\s+могла\s+бы|"
    r"не\s+могли\s+бы|не\s+затруднит|будь\s+добр|будь\s+добра|"
    r"будьте\s+добры|будь\s+любезен|будь\s+любезна|прошу|поручаю|"
    r"пожалуйста|плиз|пж|пжлст|напомни|напомните|не\s+забудь|"
    r"не\s+забудьте)\b"
)

_OPTATIVE_PREFIX = re.compile(
    r"^(?:(?:о|ну|ой|эх|да|вот|а|и)\s+)?(?:"
    r"дай(?:-ка)?\s+бог\b|"
    r"не\s+дай\s+бог\b|"
    r"не\s+приведи\s+(?:бог|господи)\b|"
    r"бог\s+даст\b|"
    r"боже\s+упаси\b|"
    r"(?:господи|боже)\b[,\s]+(?:помоги|спаси|помилуй|услышь|благослови|храни|дай|направь)\b|"
    r"слава\s+богу\b|"
    r"дай\s+господи\b|"
    r"чем\s+черт\s+не\s+шутит\b|"
    r"держи\s+меня\s+семеро\b|"
    r"(?:вот\s+бы|хорошо\s+бы|было\s+бы\s+здорово|так\s+бы\s+и|если\s+бы|"
    r"мечтаю|мечтаем|хочется|хотелось\s+бы|лучше\s+бы|поскорее\s+бы)\b"
    r")",
    re.I,
)

_GREETING_OR_WISH = re.compile(
    r"^(?:(?:всего\s+|всех\s+)?(?:доброго|хорошего|отличного|прекрасного|"
    r"замечательного|чудесного|удачного)\s+(?:утра|дня|вечера|выходных|"
    r"отпуска|пути|настроения)\b|"
    r"доброе\s+утро\b|"
    r"(?:спокойной|доброй|хорошей|приятной)\s+ночи\b|"
    r"приятного\s+(?:аппетита|вечера|дня|отдыха)\b|"
    r"счастливого\s+(?:пути|дня|вечера|отпуска)\b|"
    r"ни\s+пуха(?:\s*,?\s*ни\s+пера)?\b|"
    r"удачи\b|успехов\b|здоровья\b|счастья\b|благополучия\b|"
    r"с\s+(?:праздником|днем\s+рождения|днём\s+рождения|новым\s+годом|"
    r"выходными|утром|вечером)\b|"
    r"до\s+(?:свидания|скорого|встречи|завтра|вечера)\b|"
    r"хорошо\s+отдохнуть\b|отличного\s+отдыха\b|"
    r"будь\s+здоров\b|будьте\s+здоровы\b|"
    r"молодец\b|умница\b|красавчик\b)"
)

_DISCOURSE_FORMULA = re.compile(
    r"^(?:представь(?:\s+себе)?|вообрази(?:\s+себе)?|скажи(?:\s+честно)?|"
    r"послушай|слушай|слышь|смотри|знаешь(?:\s+что)?|понимаешь|видишь|"
    r"как\s+сказать|как\s+бы\s+это\s+сказать|если\s+честно|честно\s+говоря|"
    r"кстати|между\s+прочим|в\s+общем|в\s+целом|на\s+самом\s+деле|"
    r"что\s+касается|по\s+поводу|насчет|насчёт|например|допустим|"
    r"предположим|чисто\s+гипотетически|в\s+теории)\b"
)

_POLITE_FORMULA_ONLY = re.compile(
    r"^(?:(?:сделай(?:те)?|окажи(?:те)?)\s+(?:милость|одолжение|услугу)|"
    r"будь(?:те)?\s+(?:добр|добра|добры|любезен|любезна|любезны|так\s+добр|так\s+добра)|"
    r"не\s+сочти(?:те)?\s+за\s+труд|не\s+будь(?:те)?\s+в\s+обиде|"
    r"прости(?:те)?|извини(?:те)?|спасибо(?:\s+большое)?|благодарю|"
    r"пожалуйста|будьте\s+любезны)(?:[,\s!.?]+(?:пожалуйста|спасибо))?[.!? ]*$"
)

_REMINDER_NO_DELIVERABLE = re.compile(
    r"^(?:не\s+забудь(?:те)?|напомни(?:те)?(?:\s+мне)?)\s*,?\s*"
    r"(?:какой|какая|какое|какие|кто|что|где|куда|когда|зачем|почему|"
    r"сколько|как|разве|неужели)\b"
)

_HYPOTHETICAL = re.compile(
    r"^(?:допустим|предположим|вообрази(?:\s+себе)?|представь(?:\s+себе)?|"
    r"представим(?:\s+себе)?|можно\s+представить|давай(?:те)?\s+представим|"
    r"чисто\s+гипотетически|в\s+теории|словно|как\s+будто|будто|"
    r"если\s+бы|если\s+представить|например\s*,?\s*(?:если|бы))\b"
)

_REPORTING = re.compile(
    r"\b(?:сказал|сказала|сказали|говорит|говорят|говорил|говорила|просил|"
    r"просила|попросил|попросила|велел|велела|приказал|приказала|написал|"
    r"написала|сообщил|сообщила|ответил|ответила|пообещал|пообещала|"
    r"передал|передала|утверждает|спросил|спросила|цитирую|цитата|"
    r"процитировал)\b"
)

_SARCASM_OR_REACTION = re.compile(
    r"^(?:(?:ну\s+)?давай(?:те)?\s*,?\s*(?:конечно|ага|разумеется|ещё\s+чего|"
    r"еще\s+чего|рассказывай|размечтался|размечталась)|"
    r"(?:да\s*,?\s*)?конечно\s*,?\s*(?:ага|сейчас|щас|разбежался|разбежалась|"
    r"держи\s+карман|как\s+же)?|"
    r"ну\s+да\s*,?\s*(?:конечно|ага|конечно\s+же)?|"
    r"ага\s*,?\s*(?:конечно|щас|сейчас|размечтался|размечталась)?|"
    r"да\s*,?\s*ладно|да\s*,?\s*ну|"
    r"ну\s+давай\s*,?\s*(?:конечно|ага|ещё\s+чего|еще\s+чего)?)"
    r"[!.? ]*$"
)

_SEMI_QUESTION = re.compile(
    r"^(?:(?:скажи(?:те)?\s+честно|как\s+думаешь|как\s+ты\s+думаешь|"
    r"интересно|а\s+что|что\s+насчет|что\s+насчёт|как\s+насчет|как\s+насчёт|"
    r"правда\s+ли|можно\s+спросить|не\s+знаешь|а\s+как|а\s+почему|"
    r"это\s+нормально|это\s+вообще\s+нормально|так\s+и\s+должно\s+быть|"
    r"серьезно|серьёзно|правда|что\s+за|как\s+так)\b)"
)


def _clauses(text):
    """Bounded punctuation split; keeps fragments useful for veto analysis."""
    value = normalize(text)
    parts = re.split(r"[\n\r;!?]+|(?<!\d),(?!\d)|\.(?=\s|$)|…+", value)
    result = []
    for part in parts:
        clean = part.strip(" ,-—–:")
        if clean:
            result.append(clean)
    return result or ([value] if value else [])


def _words(text):
    return re.findall(r"[а-яa-z]+(?:-(?:нибудь|либо|то))?", normalize(text))


def _is_optative(clause):
    return bool(_OPTATIVE_PREFIX.match(clause.strip(" ,-—–:")))


def _has_action_evidence(clause):
    """Conservative check that a clause carries a concrete action/request.

    Neutral fragments and discourse reactions return False.  Profanity and
    particles do not remove an imperative predicate or explicit reminder.
    """
    t = normalize(clause).strip(" ,.!?;:-—–")
    if not t:
        return False
    if _ACTION_MARKERS.search(t):
        # "Не забудь, какой сегодня день" is handled by its own pattern.
        if _REMINDER_NO_DELIVERABLE.match(t):
            return False
        return True
    if re.search(r"\b(?:надо|нужно|необходимо|следует|стоит)\b", t) and not re.search(
        r"\b(?:не\s+надо|не\s+нужно|не\s+стоит)\b", t
    ):
        # "Надо бы" is a vague wish unless an explicit actor/date/action target exists.
        if not re.search(r"\b(?:мне|нам|тебе|вам|ему|ей|им)\b", t) and re.search(r"\bбы\b", t):
            return False
        return True
    # Explicit reminder/polite request verbs outside the small marker list.
    if re.search(r"\b(?:прошу|поручаю|напоминаю|требую|можешь|сможешь|"
                 r"не\s+мог\s+бы|не\s+могла\s+бы|будь\s+добр|будь\s+любезен)\b", t):
        return True
    # Imperative/future-request morphology for predicates not in the marker regex.
    from journal_nlp import morphology, contextual_analysis

    words = _words(t)
    for index, word in enumerate(words):
        analyses = morphology(word)
        if not analyses:
            continue
        previous = words[index - 1] if index else None
        selected = contextual_analysis(word, previous) if previous else analyses[0]
        if selected and selected[1] == "VERB":
            for form in analyses:
                if form[1] != "VERB":
                    continue
                # An imperative with a concrete object or explicit request.
                if form[2] == "impr" and (len(words) >= 2 or _REQUEST_MARKERS.search(t)):
                    return True
                if form[5] == "futr" and form[3] in ("1per", "2per") and len(words) >= 2:
                    return True
    return False


def clause_reason(clause):
    """Return a non-actionable reason for one clause or None if it can carry a task."""
    c = normalize(clause).strip(" ,.!?;:-—–\t\n")
    if not c:
        return "EMPTY_CLAUSE"
    words = _words(c)
    if not words:
        return "EMPTY_CLAUSE"
    if all(word in _PARTICLES or word in _PROFANITY for word in words):
        # A pure interjection/profanity/politeness fragment is neutral for the
        # context/lifecycle layer (e.g. confirmation "Хорошо" must keep
        # working), but profanity alone is a non-actionable reaction.
        if any(word in _PROFANITY for word in words):
            return "EMOTIONAL_REACTION"
        return "DISCOURSE_ONLY"
    if _OPTATIVE_PREFIX.match(c):
        return "OPTATIVE_WISH"
    if _GREETING_OR_WISH.match(c):
        return "WISH_OR_CORTESY"
    if _SARCASM_OR_REACTION.match(c):
        return "RHETORICAL_OR_SARCASTIC"
    if _POLITE_FORMULA_ONLY.match(c):
        return "INSUFFICIENT_ACTION_FORMULA"
    if _REMINDER_NO_DELIVERABLE.match(c):
        return "REMINDER_WITHOUT_DELIVERABLE"
    if re.fullmatch(r"(?:держи(?:те)?\s+меня\s+семеро|убей(?:те)?\s+меня(?:\s*,?\s*(?:какой|какая|какое|какие|как\s+же|что\s+за).*)?)[!.? ]*", c):
        return "IDIOMATIC_OR_EMOTIONAL"
    if re.search(r"\b(?:держи(?:те)?\s+меня\s+семеро|убей(?:те)?\s+меня)\b", c):
        return "IDIOMATIC_OR_EMOTIONAL"
    if re.search(r"\b(?:да\s+)?(?:пошло|пошли)\s+(?:оно|они|всё|все)\b", c):
        return "IDIOMATIC_DISMISSAL"
    # Reported speech/quotations inside a clause.
    if re.search(r"[«»\"“”]", c):
        return "REPORTED_SPEECH_NOT_NEW_TASK"
    if _REPORTING.search(c) and (re.search(r":(?!\d)", c) or re.search(r"\b(?:что|чтобы|как)\b", c)):
        return "REPORTED_SPEECH_NOT_NEW_TASK"
    if re.search(r"\b(?:пусть|пускай)\s+(?!я\b)[а-яёa-z]+(?:\s+[а-яёa-z]+){0,4}\b", c):
        return "THIRD_PARTY_OBLIGATION"
    if re.match(r"^(?:вроде(?:\s+бы)?)\b", c) and not _REQUEST_MARKERS.search(c):
        return "UNCERTAIN_INTENTION"
    if re.match(
        r"^(?:(?:короче|слушай|ну|так)[,\s]+)?"
        r"(?:расскажи(?:те)?|объясни(?:те)?|ответь(?:те)?|подскажи(?:те)?)\b", c,
    ) and not re.search(
        r"\b(?:купи|позвони|отправь|оплати|проверь|забери|подготовь|подпиши|"
        r"закажи|оформи|уточни|заполни|разбери|согласуй|забронируй|запиши|"
        r"найди|загрузи|сдай|отвези|принеси|отнеси|передай|напомни)\b", c,
    ):
        return "INFO_REQUEST_NOT_TASK"
    if _past_report_clause(c):
        return "PAST_NARRATION_NO_INDEPENDENT_ACTION"
    # Question / rhetorical / semi-question clauses without a request marker.
    if "?" in c:
        if _SEMI_QUESTION.match(c) or re.match(r"^(?:" + "|".join(sorted(_QUESTION_WORDS, key=len, reverse=True)) + r")\b", c):
            if not _REQUEST_MARKERS.search(c) and not re.search(r"\b(?:напомни|не\s+забудь|прошу|поручаю)\b", c):
                return "QUESTION_OR_RHETORICAL"
        if not _REQUEST_MARKERS.search(c) and not re.search(r"\b(?:напомни|не\s+забудь)\b", c):
            # Generic short questions/states are not silent tasks.  Modal polite
            # requests and explicit reminders were kept above.
            if not re.search(r"\b(?:купи|позвони|забери|отправь|скинь|пришли|оплати|сделай|проверь|закажи|подготовь|подпиши|оформи|уточни|заполни|разбери|согласуй|забронируй|запиши|дай|возьми|найди|узнай|спроси)\b", c):
                return "QUESTION_OR_INFO_REQUEST"
    # Sarcastic/idiomatic emotional expressions.
    if re.search(r"\b(?:держи\s+карман|когда\s+рак|после\s+дождичка|в\s+другой\s+жизни|"
                 r"разбежал(?:ся|ась)|ага\s*,?\s*щас|да\s*,?\s*конечно\s*,?\s*(?:щас|сейчас))\b", c):
        return "RHETORICAL_OR_SARCASTIC"
    # Profanity/insult-only reaction: an imperative/action predicate keeps the clause.
    non_emotional = [w for w in words if w not in _PARTICLES and w not in _PROFANITY
                     and w not in {"ты", "вы", "я", "мы", "он", "она", "они", "мне", "тебе",
                                   "вам", "его", "ее", "её", "их", "нас", "вас", "меня", "тебя"}]
    if non_emotional and all(w in _REACTION_WORDS for w in non_emotional):
        return "EMOTIONAL_REACTION"
    if not _has_action_evidence(c):
        # A clause with only an emotional/insult noun or a wish is not a task.
        if any(w in _PROFANITY or w in _REACTION_WORDS for w in words):
            return "EMOTIONAL_REACTION"
        if re.search(r"\b(?:хорошего|доброго|спокойной|удачи|успехов|приятного|счастливого)\b", c):
            return "WISH_OR_CORTESY"
    return None


def _past_report_clause(c):
    """Detect a finite past-tense verb in a clause that is not a polite request."""
    if re.search(r"\b(?:(?:не\s+)?мог(?:ла|ли)?\s+бы|можно\s+бы|хотел\s+бы|хотела\s+бы|"
                 r"хотелось\s+бы|прошу|поручаю|напомни|напоминаю)\b", c):
        return False
    if re.search(r"\bмы\b.*\b(?:договорились|условились|решили)\b", c):
        return False
    if re.search(r"\bчтобы\s+(?:ты|вы)\b", c) and re.search(
        r"\b(?:нужно|надо|необходимо|важно|прошу|поручаю)\b", c
    ):
        return False
    from journal_nlp import contextual_analysis, morphology

    past = False
    words = _words(c)
    for index, word in enumerate(words):
        selected = contextual_analysis(word, words[index - 1] if index else None)
        if not selected or selected[1] != "VERB":
            # Noun homographs such as «замок» / «печь» do not turn an
            # imperative clause («почини замок») into reported past speech.
            continue
        forms = [f for f in morphology(word) if f[1] == "VERB"]
        if not forms:
            continue
        if any(f[2] == "impr" for f in forms):
            # Homographs like «пришли» keep their imperative reading.
            continue
        if any(f[5] == "past" for f in forms):
            past = True
    return past


def exclusion(text):
    """Return a semantic veto reason for the whole message or None.

    A message containing at least one independent actionable clause is not
    vetoed as a whole; segmentation evaluates non-actionable clauses separately.
    """
    if not isinstance(text, str):
        return "NO_ACTION_TEXT"
    raw = normalize(text).strip()
    if not raw or len(raw) > 1200:
        return "NO_ACTION_TEXT"
    # Confirmations and lifecycle replies are owned by CrossMessageContext.
    if re.fullmatch(
        r"(?:да(?:(?:\s*[,!]\s*)?(?:давай|договорились|хорошо|подтверждаю)\b|[.!]|$)"
        r"|(?:хорошо|ок(?:ей)?|ладно|соглас(?:ен|на)|подтверждаю|договорились|"
        r"подходит|сделаю)(?:\s+по\s+[а-яёa-z0-9 -]+)?[.!]*)", raw,
    ):
        return None
    # Whole-text hypothetical/quote/reminder frames are binding even when they
    # contain an imperative-looking subordinate clause.
    if _HYPOTHETICAL.match(raw):
        return "HYPOTHETICAL_OR_WISH"
    if _OPTATIVE_PREFIX.match(raw):
        return "OPTATIVE_WISH"
    if _SEMI_QUESTION.match(raw) and "?" in raw:
        return "QUESTION_OR_RHETORICAL"
    if _REMINDER_NO_DELIVERABLE.match(raw):
        return "REMINDER_WITHOUT_DELIVERABLE"
    if _POLITE_FORMULA_ONLY.match(raw):
        return "INSUFFICIENT_ACTION_FORMULA"
    if _SARCASM_OR_REACTION.match(raw):
        return "RHETORICAL_OR_SARCASTIC"
    if _GREETING_OR_WISH.match(raw):
        return "WISH_OR_CORTESY"
    if (
        ":" not in raw
        and not re.search(r"[«»\"“”]", raw)
        and re.match(
            r"^(?:он|она|они|петя|маша|вася|начальник|клиент|курьер|коллега|"
            r"брат|сестра|друг|мама|папа)\b", raw,
        )
        and re.search(
            r"\b(?:должен|должна|должны|обязан\w*|нужно|надо|необходимо|"
            r"собирает\w*|планир\w*|хочет|хотят|обещ\w*|пообещ\w*|"
            r"поруч\w*|сказали|говорят|говорит)\b", raw,
        )
    ):
        return "THIRD_PARTY_OBLIGATION"
    # Reported speech without quotes still has explicit reporting + colon or
    # "что/чтобы" framing in the existing gate; handle "он сказал: ..." here
    # only when the whole message is a report and no direct address remains.
    if _REPORTING.search(raw) and (
        re.search(r":(?!\d)", raw)
        or re.search(r"[«»\"“”]", raw)
        or re.search(r"\b(?:что|чтобы|как|будто)\b", raw)
    ):
        return "REPORTED_SPEECH_NOT_NEW_TASK"
    parts = _clauses(raw)
    if not parts:
        return "NO_ACTION_TEXT"
    reasons = []
    for part in parts:
        reason = clause_reason(part)
        reasons.append((part, reason))
    actionable_clause = any(reason is None for _, reason in reasons)
    if actionable_clause:
        # If one clause is hypothetical/optative and another looks imperative,
        # keep the actionable clause only when it is not inside the same
        # framing construction.
        first_reason = next((r for _, r in reasons if r), None)
        if first_reason in ("HYPOTHETICAL_OR_WISH",) and re.match(r"^(?:допустим|предположим|если\s+бы|представь|вообрази|чисто\s+гипотетически|в\s+теории)\b", raw):
            return first_reason
        return None
    specific = next(
        (r for _, r in reasons if r and r != "DISCOURSE_ONLY"), None
    )
    first_reason = specific or next((r for _, r in reasons if r), "NO_ACTION_TEXT")
    if first_reason == "OPTATIVE_WISH":
        return "OPTATIVE_WISH"
    return first_reason


def feedback_signature(text):
    """Stable small signature for a rejected message (no body text stored)."""
    words = [w for w in re.findall(r"[а-яa-z0-9]+", normalize(text or "")) if w]
    return hashlib.sha256(" ".join(words).encode("utf-8")).hexdigest()[:32]


def feedback_body_signature(text):
    """Signature of the action body used by Task Memory feedback rows."""
    return feedback_signature(text)
