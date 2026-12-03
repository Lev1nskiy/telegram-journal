"""Прозрачный fast/context/LLM routing поверх существующего NLP baseline."""
import re
from journal_nlp import classify
from memory_eligibility import exclusion,time_fragment

REFERENCE=re.compile(r'\b(это|этим|того|тогда|потом|раньше|позже|договорились|готово|сделал|сделала|отмени|перенес|перенеси)\b',re.I)


def route(context):
    message=context['messages'][-1];text=message['text']
    if message.get('role') not in ('owner','peer'):return 'AMBIGUOUS',None
    decision=classify(text,message['role'])
    if exclusion(text):return 'NO_ACTION',decision
    related=bool(context.get('task_refs') and (REFERENCE.search(text) or time_fragment(text)))
    if related:return 'CONTEXT_REQUIRED',decision
    if decision.decision=='create' and decision.confidence>=.95 and not context.get('task_refs'):return 'FAST_PATH',decision
    if decision.decision in ('create','suggest') or REFERENCE.search(text) or time_fragment(text):return 'LLM_REQUIRED',decision
    return 'NO_ACTION',decision
