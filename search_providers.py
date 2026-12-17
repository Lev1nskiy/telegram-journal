"""Лексический fallback, локальный cosine и RRF без смешения разных шкал."""
import heapq
import re
import time

from cryptography.fernet import InvalidToken
from archive_search import SCAN_LIMIT, MAX_RESULTS
from search_contracts import SearchResult
from search_matching import rank
from search_intent import rank_query
from search_model import ModelUnavailable
from search_topics import REPLY, topic_for


def matches(source, query):
    filters = query.filters
    data = source['data']
    if filters.chat is not None and source['chat'] != filters.chat:
        return False
    stamp = data['sent_at']
    if filters.after is not None and stamp < filters.after or filters.before is not None and stamp >= filters.before:
        return False
    if filters.direction and (data['sender_id'] == query.owner) != (filters.direction == 'outgoing'):
        return False
    medium = data.get('media_type') or 'text'
    if filters.media and medium != filters.media:
        return False
    if filters.links and not re.search(r'https?://|www\.|t\.me/',source['text'],re.I):
        return False
    if filters.edited and not data.get('is_edited'):
        return False
    if filters.versions == 'latest' and source['version'] != source['latest']:
        return False
    if filters.transcript and not source.get('transcript'):
        return False
    if filters.attachment and (medium == 'text' or (source['availability']=='stored') != (filters.attachment=='stored')):
        return False
    return True


class LexicalSearchProvider:
    def __init__(self, index):
        self.index = index
        self.partial = False

    def search(self, query):
        condition, args = 'm.retain_until>?', [query.requested_at]
        if query.filters.chat is not None:
            if not self.index.archive.access.allowed(query.owner, query.filters.chat):
                return []
            condition += ' AND m.scope=?'
            args.append(self.index.archive.scope(query.owner,query.filters.chat))
        rows = self.index.db.execute(f'''SELECT v.id FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
            WHERE {condition} ORDER BY m.sent_sort DESC,m.id DESC,v.id DESC LIMIT ?''',[*args,SCAN_LIMIT+1]).fetchall()
        self.partial = len(rows)>SCAN_LIMIT
        result = []
        for (version,) in rows[:SCAN_LIMIT]:
            source = self.index.read_source(version,query.requested_at)
            if source and matches(source,query):
                score = rank_query(query.query,source['text'],source['folded'],mode='exact' if query.search_mode=='exact' else 'hybrid')
                if score is not None:
                    result.append(dict(source=source,lexical=score))
        result.sort(key=lambda hit:(*hit['lexical'],-hit['source']['data']['sent_at'],-hit['source']['version']))
        return result[:MAX_RESULTS*2]


class SemanticSearchProvider:
    def __init__(self,index):
        self.index=index
        self.exact=[]

    def search(self,query):
        index=self.index
        self.exact=[]
        vector=index.encoder.encode([query.query],query=True,batch_size=1)[0]
        threshold=float(index.encoder.spec.get('threshold',.8))
        gate_enabled=bool(index.encoder.spec.get('relevance_gate'))
        gate_floor=float(index.encoder.spec.get('gate_candidate_floor',.70)) if gate_enabled else threshold
        topic=topic_for(query,index.encoder.spec)
        replies=[]
        queue=[]; exact=[]; corrupt=[]; allowed_scopes={}
        folded=__import__('archive_search').normalize(query.query)
        terms=folded.split()
        for row in index.rows(query.requested_at):
            try:
                scope=row[1]
                if scope not in allowed_scopes:
                    allowed_scopes[scope]=index.archive.access.allowed_scope(scope)
                if not allowed_scopes[scope]:continue
                item=index.decode(row,query.requested_at,owner=query.owner,scope_allowed=True)
                if item is None:
                    continue
                source,vectors=item
                if not matches(source,query):
                    continue
                # Все индексированные точные совпадения защищены от вытеснения
                # семантикой, включая числа/артикулы за пределами lexical window.
                if folded in source['folded'] or all(term in source['folded'] for term in terms):
                    score=rank_query(query.query,source['text'],source['folded'],mode='exact')
                    if score is not None:
                        priority=(-score[0],-score[1],source['data']['sent_at'],source['version'])
                        entry=(priority,score,source)
                        if len(exact)<MAX_RESULTS*2:heapq.heappush(exact,entry)
                        elif priority>exact[0][0]:heapq.heapreplace(exact,entry)
                content=source.get('semantic_text','').strip()
                if not content:continue
                score=float((vectors@vector).max())
                if topic:
                    evidence=topic.score(content)
                    if not evidence and len(content)<=80 and REPLY.fullmatch(content):
                        entry=(source['data']['sent_at'],source['version'],score,source)
                        if len(replies)<32:heapq.heappush(replies,entry)
                        elif entry[:2]>replies[0][:2]:heapq.heapreplace(replies,entry)
                    if evidence:
                        self.push(queue,score,evidence,source)
                elif score>=gate_floor:
                    self.push(queue,score,0,source)
            except (InvalidToken,ValueError,KeyError,TypeError,OverflowError):
                if len(corrupt)<32:
                    corrupt.append(row[0])
        if corrupt and getattr(index,'readonly_query',False):index.query_corrupt=corrupt
        if corrupt and not getattr(index,'readonly_query',False):
            with index.db:
                index.db.executemany('DELETE FROM js_documents WHERE version=?',[(v,) for v in corrupt])
                for version in corrupt:
                    if index.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0]<512:
                        index.db.execute('INSERT OR IGNORE INTO js_jobs(version) VALUES (?)',(version,))
                index.store.put('INDEX_REPAIR','js_error')
        self.exact=[dict(source=source,lexical=score) for _,score,source in sorted(exact,reverse=True)]
        if topic and replies:
            from search_relevance_v3 import context_text
            for _,_,score,source in replies:
                content,linked=context_text(index,source,query.requested_at)
                if linked and topic.score(content):
                    self.push(queue,score,1,{**source,'topic_context':content})
        return [dict(source=source,semantic=score,topic_evidence=evidence)
                for evidence,score,_,source in sorted(queue,reverse=True)]

    @staticmethod
    def push(queue,score,evidence,source):
        item=(evidence,score,-source['version'],source)
        if len(queue)<MAX_RESULTS*2:
            heapq.heappush(queue,item)
        elif item[:3]>queue[0][:3]:
            heapq.heapreplace(queue,item)


class HybridSearchProvider:
    def __init__(self,index):
        self.index=index
        self.lexical=LexicalSearchProvider(index)
        self.semantic=SemanticSearchProvider(index)
        self.status={}

    def search(self,query):
        if query.owner!=self.index.owner():
            return []
        if query.filters.chat is not None and not self.index.archive.access.allowed(query.owner,query.filters.chat):
            self.status={'state':'ERROR','reason':'SCOPE_UNAVAILABLE'}
            return []
        lexical=self.lexical.search(query) if query.search_mode!='semantic' else []
        semantic=[]; reason=None
        if query.search_mode not in ('exact','lexical'):
            try:
                semantic=self.semantic.search(query)
                if query.search_mode=='hybrid':
                    combined={h['source']['version']:h for h in lexical}
                    combined.update({h['source']['version']:h for h in self.semantic.exact})
                    lexical=sorted(combined.values(),key=lambda h:(*h['lexical'],-h['source']['data']['sent_at'],-h['source']['version']))
            except (ModelUnavailable,MemoryError,ImportError,OSError,RuntimeError) as exc:
                reason=str(exc) if isinstance(exc,ModelUnavailable) else 'MODEL_UNAVAILABLE'
        self.status=self.index.diagnostics(query.owner)
        if reason:
            self.status.update(state='MODEL_UNAVAILABLE',reason=reason)
        if query.search_mode in ('exact','lexical') or reason:
            self.status['lexical_window_partial']=self.lexical.partial
        fused={}
        weight=float(self.index.encoder.spec.get('semantic_rrf_weight',.7))
        for name,hits,factor in (('lexical',lexical,1.),('semantic',semantic,weight)):
            for position,hit in enumerate(hits,1):
                source=hit['source']; version=source['version']
                value=fused.setdefault(version,dict(source=source,score=0.,lexical=None,semantic=None,lexical_order=None,semantic_order=None))
                value[name]=hit[name]
                value[name+'_order']=position
                value['score']+=factor/(60+position)
                if name=='semantic':value['topic_evidence']=hit['topic_evidence']
        def order(value):
            lex=value['lexical']
            tier=lex[0] if lex is not None and lex[0]<=1 else 2
            return (tier,-value['score'],-value['source']['data']['sent_at'],-value['source']['version'])
        best={}
        for value in sorted(fused.values(),key=order):
            best.setdefault(value['source']['ident'],value)
        from search_relevance_v3 import select
        topic=topic_for(query,self.index.encoder.spec) if not reason else None
        accepted,relevance=select(self.index,query,list(best.values()),topic=topic)
        self.status.update(relevance)
        results=[]
        for value in accepted[:min(MAX_RESULTS,query.limit)]:
            source=value['source']; lex=value['lexical']
            if lex:
                filename=source['data'].get('file_name')
                if filename and rank(query.query,filename,__import__('archive_search').normalize(filename)) is not None:
                    reason='Совпадение имени файла'
                else:
                    reason=('Точное совпадение' if lex[0]<=1 else 'Морфологическое совпадение'
                            if lex[0]==2 else 'Раскладка или похожее написание')
            elif value.get('contextual'):
                reason='Контекстное совпадение'
            elif self.status.get('relevance_state')=='TOPIC_HYBRID':
                reason='Совпадение по теме'
            elif self.status.get('relevance_state')=='CROSS_ENCODER':
                reason='Семантическое совпадение'
            elif self.status.get('relevance_state')=='ADAPTIVE_GATE':
                reason='Смысловое совпадение'
            else:
                reason='Дополнительный результат по смыслу'
            results.append(SearchResult(source_id=source['ident'],source_version=source['version'],
                source_type=source['data'].get('media_type') or 'text',source_scope=source['scope'],
                source_timestamp=source['data']['sent_at'],excerpt=value.get('context_excerpt') or (source['text'] if reason=='Совпадение имени файла' else source.get('semantic_text') or source['text']),
                lexical_rank=value['lexical_order'],semantic_rank=value['semantic_order'],
                final_rank=value['score'],match_reason=reason,availability=source['availability'],
                navigation_reference=source['version']))
        return results
