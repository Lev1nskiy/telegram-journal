"""Реальные ONNX/SQLite/Fernet замеры слоя индекса; только синтетические источники."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import platform
import resource
import sqlite3
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cryptography.fernet import Fernet
from search_model import OnnxEncoder,file_sha256
from qa.research_search_250 import fetch
import search_model
import bot_22_experimental as bot
from search_contracts import parse_query
from search_providers import HybridSearchProvider


def model(folder):
    registry=json.loads((ROOT/'search_models.json').read_text())
    spec=registry['models'][registry['selected']]
    for name,item in spec['files'].items():fetch(item['url'],folder/name,item['sha256'])
    encoder=OnnxEncoder(spec,folder)
    # Только этот измерительный процесс: hash-checked scratch assets.
    # Защищённые root-owned assets проверяет отдельный настоящий systemd QA.
    search_model._shared=encoder
    return encoder


def open_account(path,key):
    account=bot.open_profile(path,key)
    with account.store.db:
        account.store.put(11,'owner');account.store.put(True,'conn','benchmark')
        account.store.put({'mode':'active','cid':'benchmark','since':0,'days':30},'ja_policy',11,22)
    return account


def seed(store,count):
    """Bulk fixture минует admission cap, но сохраняет настоящий формат/HMAC/шифрование.

    100k измеряет индекс, а не обещает поднятие штатного лимита ja_versions=50k.
    """
    db=store.db;now=int(time.time());scope=store.archive.scope(11,22)
    for start in range(0,count,500):
        with db:
            for number in range(start,min(start+500,count)):
                mid=number+1
                data=dict(business_connection_id='benchmark',chat_id=22,message_id=mid,sender_id=22,
                    sender_name='Synthetic',sender_username=None,message_type='text',
                    message_text=f'Синтетический архив. Обсудим оплату сервера и встречу у вокзала. Номер REF-{mid:06d}.',
                    media_type=None,media_path=None,file_id=None,file_unique_id=None,reply_to_message_id=None,
                    sent_at=now,edited_at=None,is_edited=False,is_ephemeral=None,archive_status='recorded',text_entities=[])
                identity=store.index(('ja_message',11,'benchmark',22,mid))
                observation=store.pack(dict(created_at=now,updated_at=now,business_connection_id='benchmark',chat_id=22,message_id=mid))
                ident=db.execute('INSERT INTO ja_messages(scope,identity,sent_sort,retain_until,observation) VALUES(?,?,?,?,?)',
                    (scope,identity,now,now+30*86400,observation)).lastrowid
                original={k:v for k,v in data.items() if k!='text_entities' or v}
                revision=store.index(('ja_version',json.dumps(original,sort_keys=True)))
                version=db.execute("INSERT INTO ja_versions(msg,revision,data,availability) VALUES(?,?,?,'text_only')",
                    (ident,revision,store.pack(data))).lastrowid
                db.execute('UPDATE ja_messages SET latest=?,latest_at=? WHERE id=?',(version,now,ident))


def update_source(store,version):
    data=store.unpack(store.db.execute('SELECT data FROM ja_versions WHERE id=?',(version,)).fetchone()[0])
    data['message_text']+=' Добавлена синтетическая правка.'
    original={k:v for k,v in data.items() if k!='text_entities' or v}
    with store.db:store.db.execute('UPDATE ja_versions SET data=?,revision=? WHERE id=?',
        (store.pack(data),store.index(('ja_version',json.dumps(original,sort_keys=True))),version))


def drain(index,now=None):
    indexed=0;loops=0;start=time.perf_counter()
    while True:
        batch=index.claim(now)
        if not batch:
            active=index.db.execute("SELECT count(*) FROM js_jobs WHERE state IN ('PENDING','RETRY','RUNNING')").fetchone()[0]
            if index.store.get('js_discovered') and not active:break
        for source in batch:
            vectors=index.encoder.encode(source['chunks'],batch_size=4)
            if index.complete(source,vectors,now):indexed+=1
        loops+=1
        if loops%2500==0:print('INDEX_PROGRESS '+str(indexed),flush=True)
        if loops>500000:raise RuntimeError('INDEX_DID_NOT_CONVERGE')
    failed=index.db.execute("SELECT count(*) FROM js_jobs WHERE state='FAILED'").fetchone()[0]
    if failed:raise RuntimeError('INDEX_FAILED_JOBS')
    return dict(indexed=indexed,seconds=time.perf_counter()-start)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size',type=int,choices=(100,1000,10000,50000,100000))
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--crash',action='store_true')
    args=parser.parse_args();args.work.mkdir(parents=True,exist_ok=True)
    path=args.work/'profile.sqlite3';key_path=args.work/'synthetic.key'
    if args.crash:
        account=open_account(path,key_path.read_bytes())
        work=account.store.search.index.claim()
        if not work:raise RuntimeError('CRASH_FIXTURE_NOT_CLAIMED')
        os._exit(77)
    import numpy as np
    import psutil
    process=psutil.Process()
    encoder=model(args.work/'model')
    baseline_rss=process.memory_info().rss;cpu_start=time.process_time();io_before=process.io_counters()._asdict()
    cold=time.perf_counter();encoder.load();cold=time.perf_counter()-cold
    loaded_rss=process.memory_info().rss
    key=Fernet.generate_key();key_path.write_bytes(key);key_path.chmod(0o600)
    account=open_account(path,key);store=account.store;index=store.search.index
    start=time.perf_counter();seed(store,args.size);seed_seconds=time.perf_counter()-start
    assert index.read_source(1) and index.read_source(args.size)
    initial=drain(index)
    assert store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0]==args.size
    indexed_rss=process.memory_info().rss
    disk_initial=sum(v.stat().st_size for v in args.work.glob('profile.sqlite3*'))
    page_count=store.db.execute('PRAGMA page_count').fetchone()[0];page_size=store.db.execute('PRAGMA page_size').fetchone()[0]
    latencies=[];semantic_latencies=[]
    for number in [1,args.size//2,args.size]*10:
        query=parse_query(11,f'REF-{number:06d}',now=time.time())
        provider=HybridSearchProvider(index)
        start=time.perf_counter();hits=provider.search(query);latencies.append(time.perf_counter()-start)
        assert hits and index.read_source(hits[0].source_version)['data']['message_id']==number
    for _ in range(15):
        query=parse_query(11,'--semantic договорённость о встрече на железнодорожной станции',now=time.time())
        start=time.perf_counter();HybridSearchProvider(index).search(query);semantic_latencies.append(time.perf_counter()-start)
    start=time.perf_counter();update_source(store,args.size);incremental=drain(index);incremental_total=time.perf_counter()-start
    # Настоящий abrupt exit после durable claim, затем восстановление SQLite/WAL.
    update_source(store,args.size);account.close()
    child=subprocess.run([sys.executable,__file__,'--crash','--work',str(args.work)],capture_output=True)
    if child.returncode!=77:raise RuntimeError('CRASH_FIXTURE_FAILED')
    start=time.perf_counter();account=open_account(path,key);store=account.store;index=store.search.index
    lease=store.db.execute("SELECT max(lease) FROM js_jobs WHERE state='RUNNING'").fetchone()[0]
    assert lease is not None
    recovered=drain(index,now=lease+1);recovery_seconds=time.perf_counter()-start
    start=time.perf_counter();index.rebuild();rebuilt=drain(index);rebuild_total=time.perf_counter()-start
    assert store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0]==args.size
    start=time.perf_counter()
    with store.db:store.db.execute('DELETE FROM ja_messages WHERE id>?',(args.size-10,))
    deletion=time.perf_counter()-start
    assert store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0]==args.size-10
    backup=args.work/'restored.sqlite3'
    start=time.perf_counter()
    with sqlite3.connect(backup) as target:store.db.backup(target)
    restored=open_account(backup,key)
    assert restored.store.search.index.read_source(1)
    assert restored.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0]==args.size-10
    restored.close();restore_seconds=time.perf_counter()-start
    io_after=process.io_counters()._asdict()
    def percentiles(values):return {key:float(np.quantile(values,q)) for key,q in (('p50',.5),('p95',.95),('p99',.99))}
    model_cpu=next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),'unknown')
    result=dict(format=1,source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
        source_size=args.size,production_archive_admission_cap=50000,fixture='synthetic bulk sources; actual HMAC/Fernet/SQLite/index queue/model; 100k is index-layer stress, not a raised archive cap',
        platform=platform.platform(),cpu_model=model_cpu,cpu_count=psutil.cpu_count(),threads=1,
        model_id=encoder.model_id,model=encoder.spec,seed_seconds=seed_seconds,initial=initial,
        incremental=incremental,incremental_total_seconds=incremental_total,rebuild=rebuilt,rebuild_total_seconds=rebuild_total,
        recovery=dict(method='child os._exit(77) after durable lease; real SQLite reopen; lease clock advanced',seconds=recovery_seconds,work=recovered),
        deletion_seconds=deletion,sqlite_backup_restore_seconds=restore_seconds,
        latency=percentiles(latencies),semantic_latency=percentiles(semantic_latencies),
        rss_before=baseline_rss,rss_model_loaded=loaded_rss,rss_after_index=indexed_rss,
        peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,cpu_seconds=time.process_time()-cpu_start,
        io_delta={k:io_after[k]-io_before[k] for k in io_after},disk_profile_including_wal=disk_initial,
        sqlite_logical_bytes=page_count*page_size,model_bytes=sum(v['size'] for v in encoder.spec['files'].values()),
        result='PASS',production='NOT_TOUCHED',live_telegram='NOT_TESTED')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_bytes((json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode())
    account.close()
    print('BENCHMARK_RESULT '+json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
