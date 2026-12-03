"""Экспериментальные read-only интерфейсы будущих этапов; не исполняют решения."""
from intelligence_contracts import validate
from intelligence_context import ContextBuilder


class EvidenceAdapter:
    def __init__(self,store):self.store=store;self.builder=ContextBuilder(store)
    def proposal(self,snapshot,value):
        if not self.builder.valid(snapshot):raise ValueError('STALE_OR_REVOKED_CONTEXT')
        checked=validate(value,snapshot['context'])
        return dict(experimental=True,automatic_mutation=False,proposal=checked,
                    evidence_digest=snapshot['digest'],expires=snapshot['expires'])


class MemoryV4Adapter(EvidenceAdapter):
    def preview(self,snapshot,value):
        result=self.proposal(snapshot,value);ref=value.get('task_ref')
        result['expected_task_revision']=snapshot['tasks'].get(ref) if ref else None
        result['application']='REQUIRES_EXPLICIT_CONFIRMATION_AND_LIFECYCLE_VALIDATION'
        return result


class DeepSearchV3Adapter(EvidenceAdapter):
    def candidates(self,snapshot):
        if not self.builder.valid(snapshot):return []
        # Только уже разрешённые источники. Алгоритм поиска V2 не изменяется.
        return [dict(ref=ref,text=message['text']) for ref in snapshot['references']
                for message in snapshot['context']['messages'] if message['ref']==ref][:10]


class SmartFollowUpAdapter(EvidenceAdapter):
    def preview(self,snapshot,value):
        result=self.proposal(snapshot,value)
        result['question']=('Уточни, к какой задаче относится сообщение и какой срок ты имеешь в виду?'
                            if value['decision']=='ABSTAIN' else None)
        result['delivery']='DISABLED'
        return result


class AdaptiveContextLearningAdapter(EvidenceAdapter):
    def record(self,snapshot,label):
        if label not in ('HELPFUL','NOT_HELPFUL','WRONG_LINK','WRONG_ASSIGNEE'):raise ValueError('FEEDBACK_LABEL_INVALID')
        if not self.builder.valid(snapshot):return False
        owner=snapshot['owner'];key=('ji_feedback',owner,snapshot['source'])
        with self.store.db:
            self.store.put(dict(label=label,digest=snapshot['digest'],training=False),*key,expires_at=int(snapshot['expires']))
            self.store.archive.track_cache(key,owner,snapshot['chat'])
            self.store.db.executemany('INSERT OR IGNORE INTO ji_evidence VALUES (?,?)',
                [(version,self.store.index(key)) for version,digest in snapshot['references'].values()])
        return True
