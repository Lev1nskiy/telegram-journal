"""Фактический смешанный soak; только синтетические данные и Telegram."""
import argparse,asyncio,contextlib,hashlib,json,os,resource,sqlite3,sys,tempfile,time,threading
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime,Metrics
from qa.test_concurrency import FakeAPI,direct,event

async def run(args):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);keys={}
        class API(FakeAPI):
            async def call(self,method,**params):
                if method=='getUpdates':await asyncio.sleep(.05);return []
                if method=='getBusinessConnection':
                    o=int(params['business_connection_id']);return {'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True}
                value=await super().call(method,**params)
                # Не удерживаем весь журнал синтетических отправок в памяти soak.
                if len(self.sent)>500:self.sent[:]=self.sent[-100:]
                return value
        api=API()
        with patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
            runtime=Runtime(bot,root/'journal-99.sqlite3',Fernet.generate_key(),99,api)
            runtime.broadcast.admins=frozenset((11,12))
            running=asyncio.create_task(runtime.run());ident=100;mid=0;start=time.monotonic();cpu=time.process_time();samples=[];milestones=[];rounds=0
            async def drain():
                deadline=time.monotonic()+25
                while runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]:
                    if time.monotonic()>deadline:raise RuntimeError('SOAK_INGRESS_STALLED')
                    await asyncio.sleep(.02)
            try:
                batch=[]
                for owner in range(11,17):ident+=1;batch.append(direct(ident,owner,'/start'))
                assert runtime.ingest(batch);await drain()
                while time.monotonic()-start<args.seconds:
                    mid+=1;batch=[]
                    for owner in range(11,17):
                        for kind,text in [('business_message','Задача: купить продукты завтра'),('edited_business_message','Задача: купить хлеб завтра'),('deleted_business_messages','')]:
                            ident+=1;batch.append(event(ident,owner,mid,kind,text=text,edit_date=int(time.time())))
                        ident+=1;batch.append(direct(ident,owner,'/search хлеб' if rounds%2 else '/version'))
                    owner=11+rounds%2;ident+=1
                    batch.append({'update_id':ident,'callback_query':{'id':'synthetic-'+str(ident),'from':{'id':owner},'data':f'jbm:{owner}:refresh:0','message':{'message_id':42,'chat':{'id':owner,'type':'private'},'from':{'id':99,'is_bot':True}}}})
                    assert runtime.ingest(batch);await drain();rounds+=1
                    h=runtime.health();elapsed=time.monotonic()-start
                    assert not h['inbox'] and not h['reasons'],h['reasons']
                    sample={'seconds':elapsed,'rss_mib':int(Path('/proc/self/statm').read_text().split()[1])*os.sysconf('SC_PAGE_SIZE')/1024**2,'cpu_seconds':time.process_time()-cpu,'threads':threading.active_count(),'fd':len(list(Path('/proc/self/fd').iterdir())),'tasks':len(asyncio.all_tasks()),'inbox':h['inbox'],'outbox':h.get('outbox'),'counts':h['counts']}
                    if not samples or elapsed-samples[-1]['seconds']>=60:samples.append(sample)
                    for minute in (15,30,60,120):
                        if elapsed>=minute*60 and minute not in milestones:
                            milestones.append(minute);print('SOAK_MILESTONE '+json.dumps({'minutes':minute,'actual_seconds':elapsed,'result':'PASS','sample':sample}),flush=True)
                    args.output.parent.mkdir(parents=True,exist_ok=True)
                    args.output.write_text(json.dumps({'status':'RUNNING','actual_seconds':elapsed,'cumulative_milestones_minutes':milestones,'samples':samples}),encoding='utf-8')
                    await asyncio.sleep(min(8,max(0,args.seconds-elapsed)))
            finally:
                runtime.stopping.set();stop=time.monotonic();await asyncio.wait_for(running,25);shutdown=time.monotonic()-stop
            integrity=[]
            for path in root.rglob('*.sqlite3'):
                with contextlib.closing(sqlite3.connect(path)) as db:integrity.append(db.execute('PRAGMA integrity_check').fetchone()[0])
            assert all(v=='ok' for v in integrity)
            result={'result':'PASS','actual_seconds':time.monotonic()-start,'rounds':rounds,'profiles':6,'cumulative_milestones_minutes':milestones,'samples':samples,'shutdown_seconds':shutdown,'sqlite_integrity':'PASS','coverage':['private commands','business create/edit/delete','task-bearing source text','exact search UI','two admin audience refresh','polling','outbox','health'],'not_covered':['real ASR inference in soak','real ONNX inference in soak','live Telegram'],'production':'NOT_TOUCHED'}
            args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print('SOAK_RESULT '+json.dumps({k:v for k,v in result.items() if k!='samples'}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seconds',type=int,default=7200);p.add_argument('--output',type=Path,required=True);asyncio.run(run(p.parse_args()))
