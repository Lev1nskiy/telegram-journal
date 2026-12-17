"""Отбор кандидатов до финального лимита; RRF не является доказательством релевантности."""
from search_model import ModelUnavailable

GATE_SEMANTIC_POOL = 24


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


def _apply_gate(index, query, protected, selected):
    """Adaptive relevance gate for 2.5.7.1; deterministic and local-only."""
    from search_relevance_gate import assess, candidate_profile, query_profile
    profile = query_profile(query.query)
    accepted = []
    vetoed = 0
    low_confidence = 0
    semantic_taken = 0
    # Lexical exact/morphological/fuzzy matches still pass hard constraint checks
    # (identifier/date/negation conflicts), then remain protected evidence.
    for value in protected:
        source = value['source']
        text = source.get('text') or source.get('semantic_text') or ''
        candidate = candidate_profile(text)
        ok, decision, score = assess(profile, candidate, value.get('semantic') or 0.0,
                                     lexical=True)
        value['gate_decision'] = decision
        if ok:
            accepted.append(value)
        else:
            vetoed += 1
    for value in selected:
        source = value['source']
        text = source.get('text') or source.get('semantic_text') or ''
        if not text.strip():
            low_confidence += 1
            value['gate_decision'] = 'LOW_CONFIDENCE'
            continue
        semantic_taken += 1
        ok, decision, score = assess(profile, text, value.get('semantic') or 0.0,
                                     lexical=False)
        value['gate_decision'] = decision
        value['gate_score'] = round(score, 6)
        if ok:
            accepted.append(value)
        else:
            low_confidence += 1
    status = dict(
        relevance_engine=4,
        relevance_state='ADAPTIVE_GATE' if accepted else 'ADAPTIVE_EMPTY',
        candidates=len(protected) + len(selected),
        accepted=len(accepted),
        gate_pool_limit=GATE_SEMANTIC_POOL,
        gate_semantic_evaluated=semantic_taken,
        gate_vetoed=vetoed,
        gate_low_confidence=low_confidence,
        semantic_pool_limit=200,
        semantic_rerank_limit=GATE_SEMANTIC_POOL,
    )
    return accepted, status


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
    gate_enabled=bool(index.encoder.spec.get('relevance_gate'))
    from search_reranker import shared
    reranker=None if gate_enabled else shared()
    semantic=[];protected=[]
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
    if gate_enabled and state!='CROSS_ENCODER':
        floor=float(index.encoder.spec.get('gate_candidate_floor',0.70))
        ranked=sorted((v for v in semantic if v.get('semantic') is not None),
                      key=lambda v:(-float(v['semantic']),
                                    -v['source']['data']['sent_at'],-v['source']['version']))
        selected=[v for v in ranked[:GATE_SEMANTIC_POOL] if float(v['semantic'])>=floor]
        state='ADAPTIVE_GATE'
    elif state!='CROSS_ENCODER':
        # Исследование показало, что произвольное .9 почти обнуляет recall.
        # Без прошедшего gate reranker сохраняем проверенный baseline retrieval.
        threshold=float(index.encoder.spec.get('final_threshold',index.encoder.spec.get('threshold',.825)))
        selected=[v for v in semantic if v['semantic'] is not None and v['semantic']>=threshold]
    if gate_enabled:
        return _apply_gate(index,query,protected,selected)
    return protected+selected,dict(relevance_engine=3,relevance_state=state,candidates=len(values),accepted=len(protected)+len(selected),semantic_pool_limit=200,semantic_rerank_limit=20)
