"""Настоящий Runtime/SQLite/E5, 1/5/10/25/50 профилей; только mock внешних API."""
import argparse,asyncio,json,os,resource,sys,tempfile,time
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime
from qa.test_concurrency import FakeAPI,direct,event
from qa.benchmark_search_250 import model
from qa.search_fixture_250 import drain
from qa.test_voice_intelligence import AUDIO,config,result

async def until(fn,seconds=90):
    end=time.monotonic()+seconds
    while not fn():
        if time.monotonic()>end:raise RuntimeError('PROFILE_MATRIX_TIMEOUT')
        await asyncio.sleep(.01)

async def main(a):
    encoder=model(a.work/'model');encoder.load();reports=[]
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'journal-99.sqlite3';keys={};seen={}
        class API(FakeAPI):
            async def call(self,method,**params):
                if method=='getBusinessConnection':
                    owner=int(params['business_connection_id']);return dict(id=str(owner),user={'id':owner},user_chat_id=owner,is_enabled=True)
                if method=='getUpdates':await asyncio.sleep(.05);return []
                if method=='sendMessage' and bot.VERSION in str(params.get('text','')):seen.setdefault(params['chat_id'],time.monotonic())
                return await super().call(method,**params)
        class ASR:
            async def transcribe(self,raw):await asyncio.sleep(.05);return result('Не забудь купить молоко завтра')
            async def close(self):pass
        api=API()
        async def fetch(*args):return AUDIO,'ogg'
        api.fetch=fetch
        with patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())),patch.dict(os.environ,{'GROQ_API_KEY':'synthetic','VOICE_ENABLED':'1','VOICE_ZDR_VERIFIED':'1','VOICE_FREE_TIER_VERIFIED_AT':str(int(time.time())),'JOURNAL_MORNING_BRIEFING':'1'}):
            r=Runtime(bot,path,Fernet.generate_key(),99,api);await r.voice.provider.close();r.voice.provider=ASR();r.voice.config=config()
            owners=list(range(101,151))
            async def prepare(owner):
                with r.db:r.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)',(owner,))
                def prep(account,o=owner):
                    s=account.store;now=int(time.time());chat=9000+o
                    with s.db:
                        s.put(True,'conn',str(o));s.put({'mode':'active','cid':str(o),'since':0,'days':30},'ja_policy',o,chat)
                        s.archive.access.remember(dict(id=str(o),user={'id':o},user_chat_id=o,is_enabled=True),now)
                        s.voice.config=config();s.briefing.update(o,time=datetime.now(ZoneInfo('Europe/Moscow')).strftime('%H:%M'))
                        bot.handle(s,event(o,o,1,text='Слушай, подготовь отчёт завтра'),None,None,received_at=now)
                    drain(s.search.index)
                await r.work(owner,prep)
            loop=asyncio.create_task(r.run());ident=10000;prepared=0
            try:
                for count in (1,5,10,25,50):
                    group=owners[:count]
                    for owner in group[prepared:]:await prepare(owner)
                    prepared=count;r.existing_owners.update(group);seen.clear();started={}
                    for owner in group:
                        ident+=1;assert r.ingest([event(ident,owner,ident,voice={'file_id':'synthetic','duration':5,'file_size':len(AUDIO)})])
                        ident+=1;assert r.ingest([direct(ident,owner,'/search --semantic подготовка отчёта')])
                        ident+=1;started[owner]=time.monotonic();assert r.ingest([direct(ident,owner,'/version')])
                    await until(lambda:all(owner in seen for owner in group),120)
                    latency=sorted(seen[o]-started[o] for o in group);p95=latency[int((len(latency)-1)*.95)]
                    reports.append(dict(profiles=count,control_latency_p95_seconds=p95,latencies=latency,result='PASS' if p95<=3 else 'NO_GO'))
                    print(json.dumps(reports[-1]),flush=True)
                    await until(lambda:not r.db.execute('SELECT 1 FROM jr_inbox').fetchone(),120)
                # Штатный лимит 18 запросов/мин: 91 mock-ASR не могут честно
                # завершиться за 180 секунд. Квоты не поднимаем ради теста.
                await until(lambda:r.voice.counts['completed']>=sum((1,5,10,25,50)),600)
                briefing=await r.work(101,lambda account:account.store.db.execute('SELECT count(*) FROM jmb_daily').fetchone()[0])
                assert briefing>0
            finally:r.stopping.set();await asyncio.wait_for(loop,90)
    report=dict(format=1,result='PASS' if all(v['result']=='PASS' for v in reports) else 'NO_GO',profiles=reports,voice_completed=r.voice.counts['completed'],voice_counts=dict(r.voice.counts),morning_briefing_records=briefing,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,external_services='mock',embedding='real pinned E5',llm='BASELINE disabled',production='NOT_TOUCHED')
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    if report['result']!='PASS':raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True);asyncio.run(main(p.parse_args()))
