"""Отбор кандидатов до финального лимита; RRF не является доказательством релевантности."""
from search_model import ModelUnavailable

def reply_chain(index,source,now,depth=2):
    """До двух подтверждённых reply-источников в одном разрешённом диалоге."""
    data=source['data']
    # Старый производный envelope намеренно содержал лишь поля фильтров,
    # без CID/message_id/reply_to_message_id. Восстанавливаем их из текущего
    # HMAC-проверенного источника только для bounded rerank pool, без rebuild.
    if 'business_connection_id' not in data or 'message_id' not in data:
        live=index.read_source(source['version'],now)
        if not live or live['scope']!=source['scope'] or live['digest']!=source.get('digest'):return []
        data=live['data']
    anchor=data['sent_at'];visited={source['version']};chain=[]
    for _ in range(min(depth,2)):
        parent=data.get('reply_to_message_id')
        if type(parent) is not int or parent<=0:break
        identity=index.store.index(('ja_message',source['owner'],data['business_connection_id'],source['chat'],parent))
        row=index.db.execute('SELECT latest FROM ja_messages WHERE identity=?',(identity,)).fetchone()
        previous=index.read_source(row[0],now) if row else None
        if (not previous or previous['scope']!=source['scope'] or previous['version'] in visited
                or not previous.get('semantic_text','').strip()
                or not 0<=anchor-previous['data']['sent_at']<=300
                or (previous['data'].get('edited_at') or previous['data']['sent_at'])>data['sent_at']):
            break
        chain.append(previous);visited.add(previous['version']);data=previous['data']
    return list(reversed(chain))


def context_text(index,source,now):
    chain=reply_chain(index,source,now)
    if not chain:return source['semantic_text'][:2048],False
    budget=2048//(len(chain)+1)
    return '\n'.join(item['semantic_text'][:budget] for item in [*chain,source]),True

def select(index,query,values,*,topic=None):
    if topic is not None:
        # Exact keeps precedence. Topical results use ordered lexical evidence
        # and cosine, followed by the bounded and independently verified replies.
        protected=[]
        topical=[]
        for value in values:
            lex=value['lexical']
            if lex is not None and lex[0]<=1:
                protected.append(value)
                continue
            if not value.get('topic_evidence'):
                continue
            context=value['source'].get('topic_context')
            if context:
                value['contextual']=True
                value['context_excerpt']='Контекст ответа:\n'+context
            topical.append(value)
        topical.sort(key=lambda v:(-v['topic_evidence'],v['semantic_order']))
        accepted=protected+topical
        return accepted,dict(relevance_engine=3,relevance_state='TOPIC_HYBRID',
                             candidates=len(values),accepted=len(accepted),
                             semantic_pool_limit=200,semantic_rerank_limit=32)
    from search_reranker import shared
    reranker=shared();semantic=[];protected=[]
    for value in values:
        # Exact/morph/fuzzy остаются самостоятельным доказательством совпадения.
        if value['lexical'] is not None:protected.append(value);continue
        source=value['source']
        if source.get('semantic_text','').strip():semantic.append(value)
    selected=[];state='E5_BASELINE'
    if reranker:
        try:
            # CPU бюджет: не более 20 semantic-only кандидатов; lexical не обрезается.
            bounded=semantic[:20];contexts=[context_text(index,v['source'],query.requested_at) for v in bounded]
            scores=reranker.scores(query.query,[v[0] for v in contexts])
            for value,score,(text,contextual) in zip(bounded,scores,contexts):
                if score>=reranker.spec['threshold']:
                    value['relevance_score']=score;value['contextual']=contextual
                    if contextual:value['context_excerpt']='Контекст ответа:\n'+text
                    selected.append(value)
            selected.sort(key=lambda v:-v['relevance_score']);state='CROSS_ENCODER'
        except (ModelUnavailable,OSError,ValueError,KeyError,ImportError,RuntimeError):state='RERANKER_FALLBACK'
    if state!='CROSS_ENCODER':
        # Исследование показало, что произвольное .9 почти обнуляет recall.
        # Без прошедшего gate reranker сохраняем проверенный baseline retrieval.
        threshold=float(index.encoder.spec.get('final_threshold',index.encoder.spec.get('threshold',.825)))
        selected=[v for v in semantic if v['semantic'] is not None and v['semantic']>=threshold]
    return protected+selected,dict(relevance_engine=3,relevance_state=state,candidates=len(values),accepted=len(protected)+len(selected),semantic_pool_limit=200,semantic_rerank_limit=20)
