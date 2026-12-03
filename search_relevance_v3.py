"""Отбор кандидатов до финального лимита; RRF не является доказательством релевантности."""
from search_model import ModelUnavailable

def context_text(index,source,now):
    """Только явная reply-связь, тот же разрешённый диалог, прошлое ≤5 минут."""
    data=source['data'];parent=data.get('reply_to_message_id')
    if not parent:return source['semantic_text'][:2048],False
    identity=index.store.index(('ja_message',source['owner'],data['business_connection_id'],source['chat'],parent))
    row=index.db.execute('SELECT latest FROM ja_messages WHERE identity=?',(identity,)).fetchone()
    previous=index.read_source(row[0],now) if row else None
    if not previous or previous['scope']!=source['scope'] or not 0<=data['sent_at']-previous['data']['sent_at']<=300:return source['semantic_text'][:2048],False
    return (previous['semantic_text'][:1024]+'\n'+source['semantic_text'][:1024]),True

def select(index,query,values):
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
            for value,score,(_,contextual) in zip(bounded,scores,contexts):
                if score>=reranker.spec['threshold']:
                    value['relevance_score']=score;value['contextual']=contextual;selected.append(value)
            selected.sort(key=lambda v:-v['relevance_score']);state='CROSS_ENCODER'
        except (ModelUnavailable,OSError,ValueError,KeyError,ImportError,RuntimeError):state='RERANKER_FALLBACK'
    if state!='CROSS_ENCODER':
        # Исследование показало, что произвольное .9 почти обнуляет recall.
        # Без прошедшего gate reranker сохраняем проверенный baseline retrieval.
        threshold=float(index.encoder.spec.get('final_threshold',index.encoder.spec.get('threshold',.825)))
        selected=[v for v in semantic if v['semantic'] is not None and v['semantic']>=threshold]
    return protected+selected,dict(relevance_engine=3,relevance_state=state,candidates=len(values),accepted=len(protected)+len(selected),semantic_pool_limit=200,semantic_rerank_limit=20)
