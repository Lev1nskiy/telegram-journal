"""Независимый публичный русский retrieval benchmark, реальные CPU ONNX-замеры."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from search_model import OnnxEncoder, file_sha256

CANDIDATES = {
    'e5-small-int8': ('intfloat/multilingual-e5-small', '614241f622f53c4eeff9890bdc4f31cfecc418b3', 'onnx/model_qint8_avx512_vnni.onnx', 384, 256),
    'e5-small-fp32': ('intfloat/multilingual-e5-small', '614241f622f53c4eeff9890bdc4f31cfecc418b3', 'onnx/model.onnx', 384, 256),
    'e5-base-int8': ('intfloat/multilingual-e5-base', 'd128750597153bb5987e10b1c3493a34e5a4502a', 'onnx/model_qint8_avx512_vnni.onnx', 768, 256),
    'minilm-int8': ('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42', 'onnx/model_quint8_avx2.onnx', 384, 128),
}

NEGATIVE = [
    'Какой пароль я придумал для домашнего роутера?', 'Где лежит запасной ключ от моего гаража?',
    'Когда мы с тобой записались в парикмахерскую?', 'Пришли номер моего вчерашнего заказа суши',
    'Где бухгалтер оставила счёт за хостинг телеграм-бота?', 'В каком голосовом обсуждали нашу презентацию?',
    'Во сколько мы договорились встретиться возле вокзала?', 'Кому я одолжил зарядку от ноутбука?',
    'Какие билеты мы выбрали на пятничный концерт?', 'Где в переписке ссылка на наш макет в Figma?',
    'Какой у меня промокод доставки пиццы?', 'Кто обещал забрать мой чемодан в аэропорту?',
    'Какой артикул у заказанного чехла для моего телефона?', 'Когда друг вернёт мои наушники?',
    'Куда мы решили поехать на новогодние каникулы?', 'Где указан код от нашей переговорной?',
    'Какой логин выдали стажёру в рабочем чате?', 'Найди мой договор с фотографом на свадьбу',
    'Сколько стоит моя бронь номера на две ночи?', 'Куда курьер привёз потерянный рюкзак?',
    'Во сколько завтра встречаемся у центрального входа?', 'Кто прислал мне ссылку на оплату сервера?',
    'Какое кафе мы выбрали для обеда в субботу?', 'Какой дедлайн у нашего дизайна лендинга?',
    'В каком сообщении я скидывал номер таксиста?', 'Найди квитанцию об оплате моей квартиры',
    'Какой размер кроссовок я попросил заказать?', 'Где наш список покупок к празднику?',
    'Кто должен забрать посылку из постамата?', 'Найди вчерашнее голосовое про ремонт кухни',
    'Где обещанный мне файл с расписанием занятий?', 'Какую сумму мы согласовали с монтажёром?',
    'Куда мы перенесли встречу с заказчиком?', 'Какие правки клиент просил внести в логотип?',
    'Где ссылка на наш закрытый репозиторий?', 'Какой срок доставки у моего нового монитора?',
    'Кто записал меня на экскурсию по городу?', 'Что сосед написал про оплату парковки?',
    'Какую тему мы выбрали для совместного доклада?', 'Найди адрес моего пункта выдачи',
]


def fetch(url, target, checksum=None):
    if __import__('os').environ.get('JOURNAL_CI_MODEL_CACHE') and checksum:
        from qa.ci_asset_cache_2511 import materialize
        return materialize(url,target,checksum)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or checksum and file_sha256(target) != checksum:
        temporary = target.with_suffix(target.suffix + '.partial')
        with urllib.request.urlopen(url, timeout=120) as source, temporary.open('wb') as dest:
            for block in iter(lambda: source.read(1024*1024), b''):
                dest.write(block)
        if checksum and file_sha256(temporary) != checksum:
            raise ValueError('PUBLIC_ASSET_CHECKSUM')
        temporary.replace(target)
    return file_sha256(target)


def prepare_model(name, folder):
    repo, revision, graph, dimension, length = CANDIDATES[name]
    with urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true', timeout=60) as stream:
        meta = json.load(stream)
    files = {v['rfilename']: v for v in meta['siblings']}
    e5 = name.startswith('e5-')
    spec = dict(id=name, repository=repo, revision=revision, license=meta['cardData']['license'],
                dimension=dimension, pooling='mean', max_tokens=length,
                query_prefix='query: ' if e5 else '', passage_prefix='passage: ' if e5 else '',
                tokenizer_version=revision, files={})
    for source, local in ((graph, 'model.onnx'), ('tokenizer.json', 'tokenizer.json')):
        checksum = (files[source].get('lfs') or {}).get('sha256')
        url = f'https://huggingface.co/{repo}/resolve/{revision}/{source}'
        actual = fetch(url, folder/local, checksum)
        spec['files'][local] = dict(source=source, url=url, sha256=actual, size=(folder/local).stat().st_size)
    return spec


def prepare_data(folder):
    provenance = []
    for repo, revision, names in (
        ('kaengreg/rus-scifact', '75b33d32f2f13f058d0598d6d78f0c3d3afc03d9', ('corpus.jsonl', 'queries.jsonl')),
        ('kaengreg/rus-scifact-qrels', '5e0c312c9fb7304a2dc91ec7fd648b3ace5c329f', ('train.tsv', 'test.tsv')),
    ):
        for name in names:
            url = f'https://huggingface.co/datasets/{repo}/resolve/{revision}/{name}'
            digest = fetch(url, folder/name)
            provenance.append(dict(repository=repo, revision=revision, name=name, sha256=digest))
    corpus = [json.loads(v) for v in (folder/'corpus.jsonl').read_text(encoding='utf-8').splitlines()]
    queries = {str(v['_id']): v['text'] for v in map(json.loads, (folder/'queries.jsonl').read_text(encoding='utf-8').splitlines())}
    qrels = {}
    split = {}
    for name in ('train', 'test'):
        ids = []
        for row in csv.DictReader((folder/(name+'.tsv')).open(encoding='utf-8'), delimiter='\t'):
            qid, did = row['query-id'], row['corpus-id']
            if int(row['score']) > 0:
                qrels.setdefault(qid, set()).add(did)
                ids.append(qid)
        split[name] = sorted(set(ids))
    return corpus, queries, qrels, split, provenance


class LexicalEvaluation:
    """Тот же rank 2.4.8; inverted shortlist исключает только невозможные совпадения."""
    def __init__(self, texts):
        from archive_search import normalize
        from search_matching import tokens, forms
        self.texts, self.folded = texts, [normalize(t) for t in texts]
        self.words = {}
        self.lemmas = {}
        for ident, text in enumerate(self.folded):
            for word in set(tokens(text)):
                self.words.setdefault(word, set()).add(ident)
        for word, docs in self.words.items():
            for lemma in forms(word):
                self.lemmas.setdefault(lemma, set()).update(docs)

    def rank(self, query):
        from archive_search import normalize
        from search_matching import rank, tokens, forms
        from rapidfuzz.distance import DamerauLevenshtein
        folded = normalize(query)
        candidates = {i for i, text in enumerate(self.folded) if folded in text or all(t in text for t in folded.split())}
        requested = list(dict.fromkeys(tokens(folded)))
        sets = []
        for term in requested:
            docs = set().union(*(self.lemmas.get(form, set()) for form in forms(term)))
            if len(term) >= 4:
                cutoff = 2 if len(term) >= 9 else 1
                for word, ids in self.words.items():
                    if abs(len(word)-len(term)) <= cutoff:
                        distance = DamerauLevenshtein.distance(term, word, score_cutoff=cutoff)
                        if distance <= cutoff and distance/len(term) <= (.25 if len(term) == 4 else .2):
                            docs.update(ids)
            sets.append(docs)
        if sets:
            candidates.update(set.intersection(*sets))
        joined = ''.join(requested)
        if 1 < len(requested) and len(joined) <= 32:
            candidates.update(set().union(*(self.lemmas.get(form, set()) for form in forms(joined))))
        values = []
        for ident in candidates:
            score = rank(query, self.texts[ident], self.folded[ident])
            if score is not None:
                values.append((score, ident))
        return [i for score, i in sorted(values)], {i: score for score, i in values}


def metrics(results, ids, relevant):
    values = {k: [] for k in ('recall1', 'recall5', 'recall10', 'precision5', 'mrr10', 'ndcg10')}
    for hits, qid in zip(results, ids):
        gold = relevant[qid]
        gains = [int(ident in gold) for ident in hits[:10]]
        for n in (1, 5, 10):
            values['recall'+str(n)].append(sum(gains[:n])/len(gold))
        values['precision5'].append(sum(gains[:5])/5)
        values['mrr10'].append(next((1/(n+1) for n, g in enumerate(gains) if g), 0))
        dcg = sum(g/math.log2(n+2) for n, g in enumerate(gains))
        ideal = sum(1/math.log2(n+2) for n in range(min(10, len(gold))))
        values['ndcg10'].append(dcg/ideal if ideal else 0)
    return {k: statistics.mean(v) for k, v in values.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=CANDIDATES, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    import numpy as np
    import psutil
    args.output.parent.mkdir(parents=True, exist_ok=True)
    spec = prepare_model(args.model, args.work/'model')
    corpus, queries, qrels, split, provenance = prepare_data(args.work/'data')
    assert len(corpus) >= 5000 and len(split['train']) >= 300 and len(split['test']) >= 300
    doc_ids = [str(v['_id']) for v in corpus]
    texts = [(v.get('title', '')+'\n'+v['text']).strip() for v in corpus]
    dev, test, control = split['train'][:200], split['test'][:300], split['train'][200:300]
    ids = dev + test + control
    encoder = OnnxEncoder(spec, args.work/'model')
    process = psutil.Process()
    start = time.perf_counter(); cpu = time.process_time()
    idle_before = process.memory_info().rss
    encoder.load()
    cold = time.perf_counter()-start
    idle_loaded = process.memory_info().rss
    start = time.perf_counter()
    matrix = encoder.encode(texts, batch_size=8)
    indexing = time.perf_counter()-start
    query_start = time.perf_counter()
    vectors = encoder.encode([queries[i] for i in ids]+NEGATIVE, query=True, batch_size=8)
    query_batch = time.perf_counter()-query_start
    similarity = vectors @ matrix.T
    semantic_orders = np.argsort(-similarity, axis=1)[:, :100]
    print('EMBEDDINGS_READY '+args.model, flush=True)
    lexical = LexicalEvaluation(texts)
    lex_orders, lex_scores = [], []
    for n, query in enumerate([queries[i] for i in ids]+NEGATIVE):
        order, scores = lexical.rank(query)
        lex_orders.append(order); lex_scores.append(scores)
        if n % 100 == 0:
            print('LEXICAL '+str(n), flush=True)
    # Порог выбирается только на dev и первой половине отрицательных запросов.
    thresholds = np.arange(.3, .951, .025)
    best = None
    for threshold in thresholds:
        orders = [[doc_ids[int(i)] for i in semantic_orders[n] if similarity[n,i] >= threshold] for n in range(len(dev))]
        recall = metrics(orders, dev, qrels)['recall5']
        false_positive = float(np.mean(similarity[len(ids):len(ids)+20].max(axis=1) >= threshold))
        candidate = (recall - .5*false_positive, -false_positive, -threshold)
        if best is None or candidate > best[0]:
            best = (candidate, float(threshold))
    threshold = best[1]
    semantic = [[int(i) for i in semantic_orders[n] if similarity[n,i] >= threshold] for n in range(len(vectors))]
    hybrids = {}
    for weight in (.5, .7, 1.):
        orders = []
        for n, sem in enumerate(semantic):
            scores = {i: weight/(60+rank) for rank, i in enumerate(sem, 1)}
            for rank, ident in enumerate(lex_orders[n], 1):
                scores[ident] = scores.get(ident, 0)+1/(60+rank)
            order = sorted(scores, key=lambda i: (0 if lex_scores[n].get(i, (9,))[0] <= 1 else 1, -scores[i], i))
            orders.append(order[:100])
        hybrids[weight] = orders
    weight = max(hybrids, key=lambda w: metrics([[doc_ids[i] for i in h] for h in hybrids[w][:len(dev)]], dev, qrels)['ndcg10'])
    result = dict(format=1, source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
                  model=spec, corpus_size=len(corpus), dev_queries=len(dev), test_queries=len(test), control_queries=len(control),
                  provenance=provenance, threshold=threshold, semantic_rrf_weight=weight,
                  note='Публичные научные тексты, не частная переписка. Выбор порога и fusion только на dev. Lexical shortlist сохраняет старую функцию rank; отдельно измерять продуктовый runtime.')
    for label, begin, end in (('dev',0,len(dev)),('test',len(dev),len(dev)+len(test)),('control',len(dev)+len(test),len(ids))):
        result[label] = {}
        for mode, orders in (('baseline_full',lex_orders),('semantic',semantic),('hybrid',hybrids[weight])):
            result[label][mode] = metrics([[doc_ids[i] for i in order] for order in orders[begin:end]], ids[begin:end], qrels)
    result['negative_holdout'] = {mode: sum(bool(h) for h in orders[len(ids)+20:])/20 for mode,orders in
                                  (('baseline_full',lex_orders),('semantic',semantic),('hybrid',hybrids[weight]))}
    timings = []
    for qid in test[:30]:
        now = time.perf_counter(); q = encoder.encode([queries[qid]], query=True); scores = matrix @ q[0]; np.argpartition(scores,-10)[-10:]
        timings.append(time.perf_counter()-now)
    result['resources'] = dict(platform=platform.platform(), python=platform.python_version(), threads=1,
        cold_seconds=cold, idle_before_rss=idle_before, idle_loaded_rss=idle_loaded, peak_rss=process.memory_info().peak_wset if os.name=='nt' else __import__('resource').getrusage(__import__('resource').RUSAGE_SELF).ru_maxrss*1024,
        model_bytes=spec['files']['model.onnx']['size'], tokenizer_bytes=spec['files']['tokenizer.json']['size'],
        vector_bytes=matrix.nbytes, indexing_seconds=indexing, documents_per_second=len(texts)/indexing,
        query_batch_seconds=query_batch, cpu_seconds=time.process_time()-cpu,
        latency_p50=float(np.quantile(timings,.5)), latency_p95=float(np.quantile(timings,.95)), latency_p99=float(np.quantile(timings,.99)))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('RESEARCH_RESULT '+json.dumps(result,ensure_ascii=False),flush=True)


if __name__ == '__main__':
    main()
