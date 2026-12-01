"""Conservative action clauses: separate deadlines; no implicit time propagation."""

import re


def clauses(text):
    if not isinstance(text, str):
        return [text]
    if len(text) > 6000:
        return []
    if re.search(
        r'[«»"“”]|\b(?:сказал|сказала|спросил|спросила|цитирую|цитата)\b', text, re.I
    ):
        return [text]
    if len(text) > 1200:
        sentences = re.split(r"(?<=[.!?;])\s+", text)
        if len(sentences) > 12 or any(len(v) > 1200 for v in sentences):
            return []
        parts = [clause for sentence in sentences for clause in clauses(sentence)]
        return parts if len(parts) <= 12 else []
    # Corrections replace a superseded deadline; uncertain corrections require confirmation.
    text = re.sub(
        r"\b(\d{1,2}:\d{2})\s*[,—-]?\s*(?:нет|точнее|то есть)\s*[,—-]?\s*(\d{1,2}:\d{2})",
        r"\2",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\b(сегодня|завтра|послезавтра)\s*[,—-]?\s*(?:нет|точнее|то есть)\s*[,—-]?\s*(сегодня|завтра|послезавтра)\b",
        r"\2",
        text,
        flags=re.I,
    )
    from journal_nlp import morphology, normalize

    conjunctions = re.split(r"\s+и\s+", text, flags=re.I)
    if (1 < len(conjunctions) <= 6
            and not re.search(r"\b(?:если|предположим|допустим|мечтаю|шутка)\b",text,re.I)):
        def predicate(part):
            tokens=re.findall(r"[а-я]+",normalize(part))
            return any((v:=morphology(word)) and v[0][1] == "VERB"
                       for word in tokens)
        # Do not split objects ("документы и билеты"), quotations or negation from its action.
        from memory_eligibility import evidence, exclusion
        hard_exclusion = exclusion(text) in {
            "COURTESY_WITHOUT_DELIVERABLE", "HABIT_OR_GENERAL_RULE",
            "WISH_OR_HYPOTHESIS", "THIRD_PARTY_OBLIGATION",
        }
        if all(predicate(part) for part in conjunctions) and not hard_exclusion:
            return [piece for part in conjunctions for piece in clauses(part)]
    parts = re.split(
        r"\s*(?:;|,?\s+потом\s+|,?\s+затем\s+|[,.;]\s+(?:а|но|зато)\s+)\s*",
        text,
        flags=re.I,
    )
    if not 1 < len(parts) <= 6:
        return [text]
    from journal_nlp import morphology, normalize

    actions = []
    for part in parts:
        tokens = re.findall(r"[а-я]+", normalize(part))
        if not any(
            (p := morphology(w)) and p[0][1] in ("VERB", "INFN") for w in tokens
        ):
            from memory_eligibility import uncertain_intention

            if not uncertain_intention(part):
                return [text]
        actions.append(part)
    return actions
