"""Фактический смешанный soak; только синтетические данные и Telegram."""
import argparse,asyncio,contextlib,json,os,sqlite3,sys,tempfile,time,threading
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
if os.name == 'nt':
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime,Metrics
from qa.test_concurrency import FakeAPI,direct,event
from qa.test_voice_intelligence import AUDIO,config,result as asr_result
from qa.benchmark_search_250 import model
from voice_asr import GroqASRProvider
import httpx


def process_resources():
    if os.name == 'nt':
        import psutil
        process = psutil.Process()
        return process.memory_info().rss / 1024**2, 'windows_handles', process.num_handles()
    resident_pages = int(Path('/proc/self/statm').read_text().split()[1])
    return resident_pages * os.sysconf('SC_PAGE_SIZE') / 1024**2, 'fd', len(list(Path('/proc/self/fd').iterdir()))


async def run(args):
    encoder=model(args.work/'model');encoder.load()
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);keys={}
        class API(FakeAPI):
            sends=0
            faults=0
            async def call(self,method,**params):
                if method=='getUpdates':await asyncio.sleep(.05);return []
                if method=='getBusinessConnection':
                    o=int(params['business_connection_id']);return {'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True}
                if method in ('sendMessage','editMessageText'):
                    self.sends+=1
                    if self.sends%127==0:
                        self.faults+=1;raise bot.ApiError(429,retry=1)
                value=await super().call(method,**params)
                # Не удерживаем весь журнал синтетических отправок в памяти soak.
                if len(self.sent)>500:self.sent[:]=self.sent[-100:]
                return value
        api=API()
        async def fetch(*args):return AUDIO,'ogg'
        api.fetch=fetch
        async def asr(request):
            await asyncio.sleep(.05)
            return httpx.Response(200,json=asr_result('Купи молоко завтра'))
        with patch.dict(os.environ,{'GROQ_API_KEY':'synthetic-placeholder','VOICE_ENABLED':'1','VOICE_ZDR_VERIFIED':'1','VOICE_FREE_TIER_VERIFIED_AT':str(int(time.time()))}),patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
            runtime=Runtime(bot,root/'journal-99.sqlite3',Fernet.generate_key(),99,api)
            runtime.broadcast.admins=frozenset((11,12))
            await runtime.voice.provider.close()
            runtime.voice.provider=GroqASRProvider('synthetic-placeholder',config(),httpx.MockTransport(asr))
            restart_count=0;runtime_key=runtime.key
            running=asyncio.create_task(runtime.run());ident=100;mid=0;start=time.monotonic();cpu=time.process_time();samples=[];milestones=[];rounds=0
            async def drain():
                deadline=time.monotonic()+25
                while runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]:
                    if time.monotonic()>deadline:raise RuntimeError('SOAK_INGRESS_STALLED '+json.dumps({'health':runtime.health()['reasons'],'states':runtime.db.execute('SELECT state,reason,count(*) FROM jr_ingress x JOIN jr_inbox q ON q.id=x.id GROUP BY state,reason').fetchall()}))
                    await asyncio.sleep(.02)
            try:
                batch=[]
                for owner in range(11,17):ident+=1;batch.append(direct(ident,owner,'/start'))
                assert runtime.ingest(batch);await drain()
                # Стенд шести уже подключённых beta-профилей после миграции:
                # исходная граница обработки Voice предшествует новым тестовым событиям.
                for owner in range(11,17):
                    def prepare(account,o=owner):
                        st=account.store;now=int(time.time())
                        with st.db:
                            st.archive.access.remember({'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True},now)
                            st.put({'mode':'active','cid':str(o),'since':now-10,'days':30},'ja_policy',o,9000+o)
                            st.put(now-10,'voice_processing_epoch_2451',o)
                        st.voice.config=config()
                    await runtime.work(owner,prepare)
                while time.monotonic()-start<args.seconds:
                    mid+=1;batch=[]
                    for owner in range(11,17):
                        for kind,text in [('business_message','Задача: купить продукты завтра'),('edited_business_message','Задача: купить хлеб завтра'),('deleted_business_messages','')]:
                            ident+=1;batch.append(event(ident,owner,mid,kind,text=text,edit_date=int(time.time())))
                        ident+=1;batch.append(direct(ident,owner,'/search --semantic покупка еды' if rounds%2 else '/version'))
                    if rounds%10==0:
                        ident+=1;batch.append(event(ident,13,100000+mid,voice={'file_id':'synthetic-voice','duration':5,'file_size':len(AUDIO)}))
                    if rounds%20==0:
                        ident+=1;batch.append(direct(ident,14,'/archive_export 9014'))
                    owner=11+rounds%2;ident+=1
                    batch.append({'update_id':ident,'callback_query':{'id':'synthetic-'+str(ident),'from':{'id':owner},'data':f'jbm:{owner}:refresh:0','message':{'message_id':42,'chat':{'id':owner,'type':'private'},'from':{'id':99,'is_bot':True}}}})
                    assert runtime.ingest(batch);await drain();rounds+=1
                    if rounds%30==1:
                        manager=runtime.broadcast;campaign=manager.create(11)
                        manager.content(11,campaign['id'],{'text':'Синтетическая проверка стабильности'})
                        await manager.preview(11,campaign['id'])
                        await manager.confirm(11,campaign['id'],manager.get(11,campaign['id'])['revision'])
                    h=runtime.health();elapsed=time.monotonic()-start
                    assert not h['inbox'] and not h['reasons'],h['reasons']
                    rss, descriptor_kind, descriptors = process_resources()
                    sample={'seconds':elapsed,'rss_mib':rss,'cpu_seconds':time.process_time()-cpu,'threads':threading.active_count(),descriptor_kind:descriptors,'tasks':len(asyncio.all_tasks()),'inbox':h['inbox'],'outbox':h.get('outbox'),'counts':h['counts'],'search_batches':runtime.search.batches,'voice_completed':runtime.voice.counts['completed'],'broadcast_delivery':h['broadcast_status']['delivery'],'scheduler_liveness':h['scheduler_liveness']}
                    # Windows counts kernel handles, a different unit from Linux fd.
                    assert rss<700 and sample['threads']<64 and (descriptor_kind!='fd' or descriptors<256) and h['scheduler_liveness'],sample
                    if not samples or elapsed-samples[-1]['seconds']>=60:samples.append(sample)
                    for minute in (15,30,60,120):
                        if elapsed>=minute*60 and minute not in milestones:
                            milestones.append(minute);print('SOAK_MILESTONE '+json.dumps({'minutes':minute,'actual_seconds':elapsed,'result':'PASS','sample':sample}),flush=True)
                    args.output.parent.mkdir(parents=True,exist_ok=True)
                    args.output.write_text(json.dumps({'status':'RUNNING','actual_seconds':elapsed,'cumulative_milestones_minutes':milestones,'samples':samples}),encoding='utf-8')
                    if rounds in (40,100):
                        runtime.stopping.set();await asyncio.wait_for(running,25)
                        assert not runtime.requires_hard_exit
                        runtime=Runtime(bot,root/'journal-99.sqlite3',runtime_key,99,api)
                        runtime.broadcast.admins=frozenset((11,12))
                        await runtime.voice.provider.close()
                        runtime.voice.provider=GroqASRProvider('synthetic-placeholder',config(),httpx.MockTransport(asr))
                        for owner in range(11,17):await runtime.work(owner,lambda a:setattr(a.store.voice,'config',config()))
                        running=asyncio.create_task(runtime.run());restart_count+=1
                    await asyncio.sleep(min(8,max(0,args.seconds-elapsed)))
                actual_active=time.monotonic()-start
                for minute in (15,30,60,120):
                    if actual_active>=minute*60 and minute not in milestones:
                        milestones.append(minute);print('SOAK_MILESTONE '+json.dumps({'minutes':minute,'actual_seconds':actual_active,'result':'PASS'}),flush=True)
                assert runtime.search.batches>0 and runtime.voice.counts['completed']>0,{'search_batches':runtime.search.batches,'voice':dict(runtime.voice.counts),'ready':runtime.voice.ready(),'queues':runtime.voice.queue_counts}
                accepted=runtime.db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]
                assert accepted>=6
                if args.seconds>=900:assert restart_count==2 and api.faults>0
                voice_completed=runtime.voice.counts['completed'];search_batches=runtime.search.batches
                final_health=runtime.health()
                assert final_health['scheduler_liveness'] and final_health['inbox']==0 and final_health.get('readiness')=='READY'
            finally:
                runtime.stopping.set();stop=time.monotonic();await asyncio.wait_for(running,25);shutdown=time.monotonic()-stop
            integrity=[]
            for path in root.rglob('*.sqlite3'):
                with contextlib.closing(sqlite3.connect(path)) as db:integrity.append(db.execute('PRAGMA integrity_check').fetchone()[0])
            assert all(v=='ok' for v in integrity)
            result={'result':'PASS','restart_count':restart_count,'api_429_injected':api.faults,'counter_scope':'final runtime segment; all samples retained','actual_seconds':actual_active,'voice_completed':voice_completed,'search_batches':search_batches,'broadcast_api_accepted':accepted,'rounds':rounds,'profiles':6,'cumulative_milestones_minutes':milestones,'samples':samples,'shutdown_seconds':shutdown,'sqlite_integrity':'PASS','coverage':['private commands','business create/edit/delete','task-bearing source text','real ONNX indexing and semantic queries','Voice Groq HTTP mock with real runtime validation','archive export','mock broadcast delivery','two admin audience refresh','polling','outbox','health'],'not_covered':['real external ASR inference','live Telegram'],'production':'NOT_TOUCHED'}
            result.update(platform=sys.platform, cgroup_verification='EXTERNAL_RUNNER_REQUIRED' if os.name!='nt' else 'NOT_AVAILABLE',
                          final_readiness=final_health['readiness'], final_inbox=final_health['inbox'],
                          final_scheduler_liveness=final_health['scheduler_liveness'])
            args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print('SOAK_RESULT '+json.dumps({k:v for k,v in result.items() if k!='samples'}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seconds',type=int,default=7200);p.add_argument('--work',type=Path,default=Path('/tmp/soak-work'));p.add_argument('--output',type=Path,required=True);asyncio.run(run(p.parse_args()))
