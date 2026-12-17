"""Локальная сводка из проверяемых фрагментов. Не подаёт вывод обратно в Memory."""
import re
from collections import Counter
from html import escape

FILLER = re.compile(r"^(?:(?:э+м*|м+|ну|короче|слушай|блин|в общем|типа|значит|как бы|привет|это самое|бля(?:ть|дь)?)[ ,:—-]+)+", re.I)
RULES = (
    ('Поправка', r'отмен|вместо|перено|точнее|передум|отбой|ошиб|не надо|не нужно|не отправ|не делай|лучше не'),
    ('Договорённость', r'договорил|решили|согласова|обеща|беру на себя|я сделаю|я пришлю'),
    ('Вопрос', r'\?|не уверен|может быть|возможно|наверное|если получится'),
    ('Просьба или план', r'\b(?:нужно|надо|пожалуйста|поручи\w*|давай|сможешь|можешь|пришли|скинь|отправь|проверь|забери|позвони|сделай|напомни|купи|запиши|подготовь)\b'),
    ('Время', r'\d{1,2}[:.]\d\d|завтра|сегодня|вечером|утром|понедель|вторник|среду|четверг|пятниц|суббот|воскресен|через \d|до \d'),
    ('Факт', r'\d|готов|получил|важно|главное|итог|причин|проблем|встреч|оплат'),
)
PATTERNS = [(name,re.compile(pattern,re.I)) for name,pattern in RULES]


def summarize(text, quality='GOOD'):
    if quality != 'GOOD' or not isinstance(text,str) or not text.strip():
        return 'Речь распознана неуверенно. Сверься с записью.'
    if re.fullmatch(r'\s*(?:продолжение следует|спасибо за просмотр|субтитры[^.!?]*)[.!?… ]*',text,re.I):
        return 'Возможная заставка или шум. Сверься с записью.'
    unique = {}
    # Смена намерения в непрерывной речи даже при отсутствии пунктуации ASR.
    # Lookbehind prevents \s+ from being retried at every whitespace position
    # of a long padded message (quadratic backtracking).
    text=re.sub(r'(?<=\S)\s+(?=(?:а ещё|и ещё|нет подожди|точнее|отбой|на самом деле)\b)','\n',text,flags=re.I)
    for part in re.split(r'(?<=[.!?;])\s+|\n+|,\s+(?=(?:точнее|отбой|ещё надо|вместо этого)\b)',text, flags=re.I):
        part = FILLER.sub('',part.strip())
        tail = re.search(r'(?:блин|бля(?:дь|ть)?|э+м*)[.!?… ]*$', part, re.I)
        if tail:
            start = tail.start()
            while start > 0 and part[start - 1] in ', \t':
                start -= 1
            if start < tail.start():
                part = part[:start]
        key = ' '.join(re.findall(r'\w+',part.lower().replace('ё','е')))
        if not key or key in ('ага','спасибо','пока','ну','эм','вот','привет','блин'):continue
        label = next((name for name,rule in PATTERNS if rule.search(part)), 'Суть')
        if re.search(r'\bнет,\s+',part,re.I):label='Поправка'
        if re.search(r'\b(?:возможно|наверное|может быть|не уверен|если получится)\b',key) or '?' in part:
            label='Вопрос или предположение'
        if re.search(r'\b(?:не|нет|нельзя|без)\b',key) and label in ('Договорённость','Просьба или план'):
            label='Уточнение'
        unique.setdefault(key,(label,part,{w[:6] for w in key.split() if len(w)>3}))
    if not unique:return 'Недостаточно связной речи для вывода.'
    rows=list(unique.values())
    counts=Counter(w for _,_,terms in rows for w in terms)
    # Центральность темы по локальным векторам E5, без сетевой отправки текста.
    central=[0.0]*len(rows)
    if 4<=len(rows)<=32:
        from search_model import default_encoder,ModelUnavailable
        try:
            vectors=default_encoder().encode([part[:384] for _,part,_ in rows])
            central=(vectors@vectors.mean(axis=0)).tolist()
        except (ModelUnavailable,ImportError,OSError,ValueError):
            pass
    def score(i):
        label,part,terms=rows[i]
        return (label=='Поправка',label!='Суть',bool(re.search(r'\b(?:не|нет|нельзя)\b',part,re.I)),
                central[i],sum(counts[w]-1 for w in terms)/max(1,len(terms)),min(len(terms),9),i)
    limit=min(8,max(sum(r[0]!="Суть" for r in rows),2+len(rows)//4+len({r[0] for r in rows})//2))
    chosen=sorted(sorted(range(len(rows)),key=score,reverse=True)[:limit])
    output=[]
    for i in chosen:
        label,part,_=rows[i]
        if len(part)>480:
            output.append('Длинная фраза без пауз. Открой расшифровку.')
            continue
        output.append(label+' — '+part)
    if any(label=='Поправка' for label,_,_ in rows):
        output.insert(0,'Есть поправка. Сверь исходную формулировку перед действием.')
    if len(chosen)<len(rows):output.append('Часть подробностей осталась в расшифровке.')
    return '\n'.join(output)


def pages(text, budget=2100):
    chunks=[];current=[];size=0
    for char in text:
        encoded=escape(char)
        n=len(encoded.encode('utf-16-le'))//2
        if size+n>budget:
            chunks.append(''.join(current));current=[];size=0
        current.append(encoded);size+=n
    return chunks+[''.join(current)]


def previous_voice(search,source):
    from search_relevance_v3 import reply_chain
    import time
    sender=source['data'].get('sender_id')
    if not sender:return None
    for item in reply_chain(search.index,source,time.time()):
        if (item['chat']==source['chat'] and item['scope']==source['scope'] and item['data'].get('sender_id')==sender
                and item.get('transcript') and not item.get('deleted') and item.get('asr_quality')=='GOOD'):
            return item
