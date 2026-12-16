"""Conservative action clauses: separate deadlines; no implicit time propagation."""

import re


def legacy_clauses(text):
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
        parts = [clause for sentence in sentences for clause in legacy_clauses(sentence)]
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
    from memory_eligibility import exclusion

    whole_reason = exclusion(text)
    if whole_reason == "PAST_NARRATION_NO_INDEPENDENT_ACTION":
        return [text]

    conjunctions = re.split(r"\s+и\s+", text, flags=re.I)
    if (1 < len(conjunctions) <= 6
            and not re.search(r"\b(?:если|предположим|допустим|мечтаю|шутка)\b",text,re.I)):
        def predicate(part):
            tokens=re.findall(r"[а-я]+",normalize(part))
            return any((v:=morphology(word)) and v[0][1] == "VERB"
                       for word in tokens)
        # Do not split objects ("документы и билеты"), quotations or negation from its action.
        hard_exclusion = whole_reason in {
            "COURTESY_WITHOUT_DELIVERABLE", "HABIT_OR_GENERAL_RULE",
            "WISH_OR_HYPOTHESIS", "THIRD_PARTY_OBLIGATION",
        }
        if all(predicate(part) for part in conjunctions) and not hard_exclusion:
            return [piece for part in conjunctions for piece in legacy_clauses(part)]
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

from dataclasses import dataclass
import hashlib


@dataclass(frozen=True)
class Segment:
    text: str
    start: int
    end: int
    binding: str = 'local'
    shared_expression: str = ''


def segments(text):
    """Finite independent predicates; preserve goals, quotes and shared hypothetical scope."""
    if not isinstance(text,str):return [Segment(text,0,0)]
    if len(text)>6000:return []
    if len(text)>1200:
        # Preserve the established sentence/length resource contract for transcripts.
        return [Segment(v,0,len(text)) for v in legacy_clauses(text)]
    from journal_nlp import morphology,normalize
    from memory_eligibility import exclusion
    whole_reason = exclusion(text)
    if whole_reason in ('REPORTED_SPEECH_NOT_NEW_TASK', 'PAST_NARRATION_NO_INDEPENDENT_ACTION'):
        return [Segment(text,0,len(text))]
    if re.search(r'[«»"“”]|\b(?:сказал|сказала|спросил|спросила|попросил|попросила|цитирую|цитата|если|предположим|допустим|шутка)\b',text,re.I):
        return [Segment(text,0,len(text))]
    # Only an explicit all-items scope may distribute a deadline.
    header=re.match(r'^(.*?)\b(?:выполни(?:те)?|сделай(?:те)?)\s+все\s+(?:(?:три|две|четыре|пять|\d+)\s+)?(?:задачи|поручения|пункты)\s*[:—-]\s*',text,re.I)
    shared=header[1].strip() if header else ''
    offset=header.end() if header else 0;body=text[offset:]
    # Keep indefinite hyphen particles attached: pymorphy guesses standalone
    # 'нибудь' as an imperative and would detach uncertainty from its predicate.
    words=list(re.finditer(r'[а-яёa-z]+(?:-(?:нибудь|либо|то))?',body,re.I));predicates=[]
    for word_index,token in enumerate(words):
        analyses=morphology(normalize(token[0]))
        if not analyses:continue
        from journal_nlp import contextual_analysis
        previous_word=normalize(words[word_index-1][0]) if word_index else None
        if word_index and re.search(r"[\d,;.!]",body[words[word_index-1].end():token.start()]):previous_word=None
        p=contextual_analysis(normalize(token[0]),previous_word)
        if (p[1] in ('NOUN','ADJF') and predicates and previous_word not in ('в','на','к','по','за','до','после','перед','для')
                and len(re.findall(r'[а-яa-z]+',body[predicates[-1].end():token.start()],re.I))>=1):
            p=contextual_analysis(normalize(token[0]),None)
        if p[0] in {'давать','мочь','хотеть','забыть','попробовать','постараться'}:continue
        # Ambiguous past/imperative forms such as 'пришли' need predicate-position
        # evidence; prefer an imperative only when a concrete following object exists.
        if (p[1]=='VERB' and p[5]=='past' and word_index+1<len(words)
                and (word_index==0 or predicates)):
            following=morphology(normalize(words[word_index+1][0]))
            if following and following[0][1] in ('NOUN','NPRO','ADJF'):
                p=next((v for v in analyses if v[1]=='VERB' and v[2]=='impr'),p)
        if p[1]=='VERB' and (p[2]=='impr' or p[5]=='futr' and p[3] in ('1per','2per')):
            predicates.append(token)
    prefix_cut=None
    if predicates:
        before=body[:predicates[0].start()]
        punctuation=list(re.finditer(r'[,;.!]',before))
        if punctuation:
            candidate=before[:punctuation[-1].start()].strip()
            from memory_eligibility import exclusion as prefix_exclusion
            following=before[punctuation[-1].end():].strip().lower()
            first=morphology(normalize(predicates[0][0]))[0]
            if (candidate and prefix_exclusion(candidate) and not re.match(r'(?:что|чтобы|как)\b',following)
                    and (before[punctuation[-1].start()]==';' or first[2]=='impr')):
                prefix_cut=punctuation[-1].end()
    if len(predicates)<2 and prefix_cut is None:
        if whole_reason in {'UNCERTAIN_INTENTION','UNCERTAIN_COMMITMENT',
                               'NON_COMMITTAL_RESPONSE','UNCONFIRMED_COMMITMENT'}:
            # 'не обещаю, но отправлю' is one hedged proposition. Legacy comma/но
            # splitting must not turn the second half into a firm commitment.
            return [Segment(text,0,len(text))]
        return [Segment(v,0,len(text)) for v in legacy_clauses(text)]
    if whole_reason in ('COURTESY_WITHOUT_DELIVERABLE','HABIT_OR_GENERAL_RULE','WISH_OR_HYPOTHESIS','THIRD_PARTY_OBLIGATION'):
        return [Segment(text,0,len(text))]
    boundaries=[0]+([prefix_cut] if prefix_cut else []);explicit_boundaries=[True] if prefix_cut else []
    previous=predicates[0]
    # An initial date with a coordinated action group scopes both actions unless
    # a later clause supplies its own date/time. Never distribute a trailing date.
    leading_date=re.match(r'^\s*(сегодня|завтра|послезавтра)\s+(?!в\s|к\s|до\s)',body,re.I)
    if not shared and leading_date and re.search(r'\s+и\s+',body,re.I):
        tail=body[leading_date.end():]
        if not re.search(r'\b(?:сегодня|завтра|послезавтра|через|в\s+\d|к\s+\d|до\s+\d)\b|\d{1,2}:\d{2}',tail,re.I):
            shared=leading_date[1]
    temporal_start=re.compile(r'\b(?:сегодня|завтра|послезавтра|через|(?:до|после|к|в|на)\s+(?=\d|утр|вечер|обед|работ|пар|следующ|понедельник|вторник|сред|четверг|пятниц|суббот|воскресень|один|два|две|три|пят|шест|сем|восем|девят|десят))\b',re.I)
    for current in predicates[1:]:
        between=body[previous.end():current.start()]
        previous_lemma=morphology(normalize(previous[0]))[0][0]
        # Movement to a shop plus acquisition is one goal when connected by 'и'.
        # A comma/потом or independent deadline makes it an explicit separate step.
        if (previous_lemma in {'сходить','пойти','зайти','заехать'}
                and re.fullmatch(r'\s+в\s+магазин\s+и\s+',between,re.I)
                and morphology(normalize(current[0]))[0][0] in {'купить','взять'}):
            continue
        # Infinitival purpose/condition is not an independent task.
        if re.search(r'\b(?:чтобы|ради того чтобы|что)\b',between,re.I):continue
        marks=list(re.finditer(r'[,;.!]|\b(?:и|а|но|зато|потом|затем)\b',between,re.I))
        if marks:
            marker=marks[-1];cut=previous.end()+marker.end();explicit=True
        else:
            cut=current.start();explicit=False
            temporal=list(temporal_start.finditer(between))
            if temporal:cut=previous.end()+temporal[-1].start()
        # A trailing subject belongs to the following action, never to the previous assignee.
        subject=re.search(r'\b(?:я|ты|он|она|мы|они|не)\s*$',between,re.I)
        if subject:cut=min(cut,previous.end()+subject.start())
        if cut>boundaries[-1]:boundaries.append(cut);explicit_boundaries.append(explicit)
        previous=current
    boundaries.append(len(body))
    if len(boundaries)-1>12:return []
    ambiguous=not shared and not any(explicit_boundaries) and bool(re.search(r'\b(?:сегодня|завтра|послезавтра|через|утром|вечером|днем|в\s+(?:\d|три|два|пять|час)|к\s+\d)|\d{1,2}:\d{2}',body,re.I))
    result=[]
    for start,end in zip(boundaries,boundaries[1:]):
        raw_piece=body[start:end]
        trimmed=raw_piece.lstrip(' ,;.!')
        actual_start=start+len(raw_piece)-len(trimmed)
        fragment=trimmed.rstrip(' ,;.!')
        fragment=re.sub(r'\s+\b(?:и|а|но|зато|потом|затем)\s*$','',fragment,flags=re.I).rstrip()
        fragment=re.sub(r'^(?:также|ещё|еще)\s+','',fragment,flags=re.I).lstrip()
        if not fragment:continue
        actual_end=actual_start+len(fragment)
        if shared and not re.match(r'^'+re.escape(shared)+r'\b',fragment,re.I):fragment=shared+' '+fragment
        result.append(Segment(fragment,actual_start+offset,actual_end+offset,'shared' if shared else 'ambiguous' if ambiguous else 'local',shared))
    return result


def clauses(text):
    return [s.text for s in segments(text)]


def action_key(text,stamp,zone):
    from journal_nlp import normalize,temporal,action_text
    body=normalize(action_text(text,temporal(text,stamp,zone)))
    body=re.sub(r'[^\w]+',' ',body).strip()
    return hashlib.sha256(body.encode()).hexdigest()[:24]
