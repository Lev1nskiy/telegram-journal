"""Настоящий Runtime/ONNX, четыре профиля, mock Voice/Telegram и рассылка."""
import argparse
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import resource
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cryptography.fernet import Fernet
import numpy as np
import bot_22_experimental as bot
from journal_runtime import Runtime
from qa.test_concurrency import FakeAPI,direct,event
from qa.test_voice_intelligence import AUDIO,config,result
from qa.benchmark_search_250 import model,seed,drain


async def until(fn,seconds=30):
    deadline=time.monotonic()+seconds
    while not fn():
        if time.monotonic()>deadline:raise RuntimeError('RUNTIME_FIXTURE_TIMEOUT')
        await asyncio.sleep(.01)


async def main(args):
    encoder=model(args.work/'model');encoder.load()
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);keys={};key=Fernet.generate_key();path=root/'journal-99.sqlite3'
        # Подлинный формат 50k исходников. Только массовая подготовка до запуска
        # Runtime минует admission gate; обработка/индексация выполняются штатно.
        a=bot.open_profile(path,key)
        with a.store.db:
            a.store.put(11,'owner');a.store.put(True,'conn','benchmark')
            a.store.put({'mode':'active','cid':'benchmark','since':0,'days':30},'ja_policy',11,22)
            a.store.archive.access.remember({'id':'benchmark','user':{'id':11},'user_chat_id':11,'is_enabled':True},time.time())
        seed(a.store,50000);a.close()
        class API(FakeAPI):
            async def call(self,method,**params):
                if method=='getBusinessConnection':
                    cid=params['business_connection_id'];owner=11 if cid=='benchmark' else int(cid)
                    return {'id':cid,'user':{'id':owner},'user_chat_id':owner,'is_enabled':True}
                return await super().call(method,**params)
        api=API();voice_entered=asyncio.Event();voice_release=asyncio.Event()
        class Provider:
            async def transcribe(self,raw):
                voice_entered.set();await voice_release.wait()
                return result('Купи молоко завтра')
            async def close(self):pass
        async def fetch(*args):return AUDIO,'ogg'
        api.fetch=fetch
        with patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())), patch.dict('os.environ',{
                'GROQ_API_KEY':'synthetic-placeholder','VOICE_ENABLED':'1','VOICE_ZDR_VERIFIED':'1','VOICE_FREE_TIER_VERIFIED_AT':str(int(time.time()))}):
            r=Runtime(bot,path,key,99,api);r.voice.key='synthetic-placeholder';r.voice.config=config()
            await r.voice.provider.close();r.voice.provider=Provider()
            # B/C/D регистрируются и имеют реальные разрешённые архивы.
            for owner in (12,13,14):
                with r.db:r.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)',(owner,))
                def prep(account,o=owner):
                    s=account.store;now=int(time.time());chat=9000+o
                    with s.db:
                        s.put(True,'conn',str(o));s.put({'mode':'active','cid':str(o),'since':now-10,'days':30},'ja_policy',o,chat)
                        s.archive.access.remember({'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True},now)
                        if o==12:
                            for mid in range(1,101):
                                bot.handle(s,event(mid,o,mid,text='Купи продукты для ужина и забери билеты на поезд'),None,None,received_at=now)
                        s.voice.config=config()
                    if o==12:drain(s.search.index)
                await r.work(owner,prep)
            r.existing_owners.update((12,13,14))
            run=asyncio.create_task(r.run());ident=1000;latency=[];tick_lag=[];peak_jobs=0
            async def lag():
                while not r.stopping.is_set():
                    start=time.monotonic();await asyncio.sleep(.02);tick_lag.append(max(0,time.monotonic()-start-.02))
            lag_task=asyncio.create_task(lag());started=time.monotonic();cpu=time.process_time()
            try:
                # Медленная отправка A не держит lock CPU/профилей.
                api.waits[11]=asyncio.Event()
                manager=r.broadcast;manager.admins=frozenset({11});campaign=manager.create(11)
                manager.content(11,campaign['id'],{'text':'SYNTHETIC SEARCH CONCURRENCY BROADCAST'})
                await manager.preview(11,campaign['id'])
                await manager.confirm(11,campaign['id'],manager.get(11,campaign['id'])['revision'])
                ident+=1;assert r.ingest([event(ident,13,501,voice={'file_id':'synthetic','duration':5,'file_size':len(AUDIO)})])
                await asyncio.wait_for(voice_entered.wait(),30)
                ident+=1;assert r.ingest([event(ident,14,601,text='Синтетический документ для правки')])
                commands=['/version','/help','/files','/settings','/search_status','/search --semantic покупка еды']*5
                for n,command in enumerate(commands):
                    before=len(api.sent);stamp=time.monotonic();ident+=1
                    assert r.ingest([direct(ident,12,command)])
                    await until(lambda:any(p.get('chat_id')==12 for _,_,p in api.sent[before:]))
                    latency.append(time.monotonic()-stamp)
                    peak_jobs=max(peak_jobs,len(r.tasks))
                    if n==8:
                        ident+=1;assert r.ingest([event(ident,14,601,'edited_business_message',text='Синтетический документ изменён',edit_date=int(time.time()))])
                    if n==16:
                        ident+=1;assert r.ingest([event(ident,14,601,'deleted_business_messages')])
                    await until(lambda:not r.db.execute('SELECT 1 FROM jr_inbox').fetchone())
                    # Ждём фактическую отправку очереди B, не считаем старую карточку ответом.
                    for _ in range(300):
                        queued=await r.work(12,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0])
                        if not queued and 12 not in r.sending:break
                        await asyncio.sleep(.01)
                voice_release.set();api.waits[11].set()
                await until(lambda:r.voice.counts['completed']==1)
                await until(lambda:manager.stats(11,campaign['id'])['counts'].get('API_ACCEPTED')==4)
                def verify_c(account):
                    tasks=account.store.memory.rows(13)
                    assert any(v.get('source_type')=='voice' and 'молок' in v.get('body','').lower() for v in tasks),tasks
                    assert account.store.db.execute('SELECT count(*) FROM js_transcripts').fetchone()[0]==1
                    return len(tasks)
                tasks=await r.work(13,verify_c)
                def verify_d(account):
                    s=account.store
                    # Telegram deletion remains an authorized archived source;
                    # explicit archive deletion must remove all derived material.
                    assert s.db.execute('SELECT count(*) FROM ja_messages WHERE deleted=1').fetchone()[0]==1
                    with s.db:s.db.execute('DELETE FROM ja_messages')
                    assert not s.db.execute('SELECT 1 FROM js_documents').fetchone()
                    assert not s.db.execute('SELECT 1 FROM js_jobs').fetchone()
                    return True
                await r.work(14,verify_d)
                indexed_a=await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0])
                assert 0<indexed_a<50000,indexed_a
                assert not r.metrics.counts['handler_errors'] and not r.search.failures
                def pct(values):return {f'p{p}':float(np.quantile(values,p/100)) for p in (50,95,99)}
                report=dict(format=1,result='PASS',fixture='real Runtime/SQLite/Fernet/ONNX; Telegram/ASR mocks; A50k/Bsearch/Cvoice/Dedit-delete/admin broadcast',
                    seconds=time.monotonic()-started,cpu_seconds=time.process_time()-cpu,
                    command_latency=pct(latency),event_loop_lag=pct(tick_lag),samples=len(latency),
                    interactive_p95_under_2s=pct(latency)['p95']<2,indexed_A_during_interactive=indexed_a,
                    A_full_build='measured separately by 50k resource job',voice_tasks=tasks,broadcast_api_accepted=4,
                    peak_runtime_tasks=peak_jobs,peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
                    metrics=r.metrics.snapshot(),source_commit=__import__('subprocess').check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
                    production='NOT_TOUCHED',live_telegram_groq='NOT_TESTED')
            finally:
                voice_release.set();api.waits[11].set();r.stopping.set();await asyncio.wait_for(run,60);await lag_task
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
    print('CONCURRENCY_RESULT '+json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    asyncio.run(main(p.parse_args()))
