"""Опциональный локальный inference вне profile locks; только shadow в 2.5.1."""
import asyncio,json,os,time
from pathlib import Path
from collections import Counter,deque
import httpx
from intelligence_contracts import SYSTEM_PROMPT,PROMPT_REVISION,schema,validate,public_context


class LocalProvider:
    def __init__(self,spec,socket_path='/run/telegram-journal-llm/inference.sock',*,transport=None):
        self.spec=spec;self.mock_transport=transport is not None
        if transport is None and str(socket_path)!='/run/telegram-journal-llm/inference.sock':raise ValueError('LOCAL_SOCKET_REQUIRED')
        self.socket_path=Path(socket_path)
        if not str(socket_path).startswith('/run/telegram-journal-llm/') and transport is None:raise ValueError('LOCAL_SOCKET_REQUIRED')
        self.client=httpx.AsyncClient(base_url='http://localhost',transport=transport or httpx.AsyncHTTPTransport(uds=str(socket_path),retries=0),
                                     timeout=10,trust_env=False,limits=httpx.Limits(max_connections=1,max_keepalive_connections=1))

    async def infer(self,context,deadline):
        if not 0<deadline-time.time()<=30:raise ValueError('REQUEST_DEADLINE_INVALID')
        if not self.mock_transport:
            import stat,pwd
            info=self.socket_path.lstat();parent=self.socket_path.parent.lstat()
            expected=pwd.getpwnam('journal-llm').pw_uid
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=expected or info.st_mode&0o007 or stat.S_ISLNK(parent.st_mode) or parent.st_mode&0o027:raise ValueError('UNTRUSTED_LOCAL_SOCKET')
        payload=public_context(context);encoded=json.dumps(payload,ensure_ascii=False)
        if len(encoded.encode())>12288:raise ValueError('CONTEXT_RESOURCE_LIMIT')
        request={'model':self.spec['id'],'messages':[{'role':'system','content':SYSTEM_PROMPT},{'role':'user','content':encoded}],
            'temperature':0,'max_tokens':192,'stream':False,'chat_template_kwargs':{'enable_thinking':False},
            'response_format':{'type':'json_schema','json_schema':{'name':'context_analysis','strict':True,'schema':schema(context['allowed_refs'],context.get('task_refs',()))}}}
        compact=self.spec.get('contract')=='compact_frame_v3'
        if compact:
            from intelligence_compact import PROMPT,schema as compact_schema
            request['messages'][0]['content']=PROMPT;request['max_tokens']=96
            request['response_format']['json_schema']['schema']=compact_schema(context)
        async with asyncio.timeout(max(.001,deadline-time.time())):
            async with self.client.stream('POST','/v1/chat/completions',json=request) as response:
                response.raise_for_status();chunks=[];size=0
                async for raw in response.aiter_bytes():
                    size+=len(raw)
                    if size>65536:raise ValueError('OUTPUT_RESOURCE_LIMIT')
                    chunks.append(raw)
            data=json.loads(b''.join(chunks));content=data['choices'][0]['message']['content']
            if not isinstance(content,str) or len(content.encode())>8192:raise ValueError('OUTPUT_RESOURCE_LIMIT')
            if compact:
                from intelligence_compact import proposal
                return proposal(json.loads(content),context)
            return validate(json.loads(content),context)

    async def close(self):await self.client.aclose()


class IntelligenceRuntime:
    def __init__(self,runtime):
        self.r=runtime;self.active=None;self.position=0;self.after={};self.counts=Counter();self.latency=deque(maxlen=256)
        self.failures=0;self.open_until=0.;self.state='DISABLED';self.provider=None;self.model=None;self.queues={}
        requested=os.environ.get('JOURNAL_INTELLIGENCE_MODE','BASELINE').upper()
        self.mode=requested if requested in ('BASELINE','SHADOW') else 'BASELINE'
        if requested not in ('BASELINE','SHADOW'):self.state='DEGRADED';self.counts['unapproved_active_mode']+=1
        if self.mode!='SHADOW':return
        try:
            path=Path(os.environ.get('JOURNAL_INTELLIGENCE_REGISTRY','/opt/journal-intelligence-2.5.1/intelligence_models.json'))
            import stat
            for entry in (*reversed(path.absolute().parents),path.absolute()):
                info=entry.lstat()
                if stat.S_ISLNK(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('UNTRUSTED_REGISTRY')
            registry=json.loads(path.read_text(encoding='utf-8'));selected=registry.get('selected')
            spec=next(v for v in registry['models'] if v['id']==selected)
            if spec.get('status')!='SHADOW_VALIDATED' or len(spec.get('sha256',''))!=64:raise ValueError('MODEL_NOT_VALIDATED')
            self.model=spec['id'];self.provider=LocalProvider({**spec,'id':'local'});self.state='STARTING'
        except Exception:self.state='UNAVAILABLE';self.counts['model_unavailable']+=1

    def schedule_many(self,owners):
        if self.mode!='SHADOW' or not self.provider or not owners or self.r.stopping.is_set():return
        if self.active and not self.active.done() or time.time()<self.open_until:return
        for n in range(len(owners)):
            index=(self.position+n)%len(owners);owner=owners[index]
            if self.after.get(owner,0)>time.time():continue
            self.position=(index+1)%len(owners);self.active=self.r.spawn(self.process(owner));return

    async def process(self,owner):
        snapshot=None;proposal=None;reason='FALLBACK';start=time.monotonic()
        try:
            snapshot=await self.r.profile_work(owner,lambda a:a.store.intelligence.claim())
            if not snapshot:self.after[owner]=time.time()+2;return
            from intelligence_router import route
            category,baseline=route(snapshot['context']);self.counts['route_'+category]+=1
            if category in ('FAST_PATH','NO_ACTION','AMBIGUOUS'):
                reason=category;return
            self.state='BUSY'
            # Owner lock и SQLite work уже завершены. Никаких asyncio/thread
            # executor wrappers вокруг синхронного CPU inference в main bot.
            deadline=min(snapshot['expires'],time.time()+15)
            proposal=await self.provider.infer(snapshot['context'],deadline)
            reason='SHADOW_VALIDATED';self.state='READY';self.failures=0;self.counts['shadow_completed']+=1
        except asyncio.CancelledError:raise
        except Exception as error:
            self.failures+=1;self.counts['fallback']+=1
            self.counts['invalid_output' if isinstance(error,(ValueError,KeyError,TypeError)) else 'timeout' if isinstance(error,(TimeoutError,httpx.TimeoutException)) else 'provider_failure']+=1
            self.state='DEGRADED'
            if self.failures>=3:self.open_until=time.time()+60;self.counts['circuit_open']+=1
        finally:
            if snapshot:
                try:
                    good=await self.r.profile_work(owner,lambda a:a.store.intelligence.finish(snapshot,proposal,reason))
                    if not good:self.counts['stale_result']+=1
                except Exception:self.counts['finalization_deferred']+=1
                self.latency.append(time.monotonic()-start)
            self.after[owner]=time.time()+.1

    def snapshot(self):
        values=sorted(self.latency)
        return dict(mode=self.mode,state=self.state,model=self.model,prompt_revision=PROMPT_REVISION,
            in_flight=int(bool(self.active and not self.active.done())),global_concurrency=1,per_profile_queue_limit=16,queue_size=sum(v['count'] for v in self.queues.values()),queue_age_upper_bound=max((v['oldest_age_upper_bound'] for v in self.queues.values()),default=0),sampled_profiles=len(self.queues),
            circuit='OPEN' if time.time()<self.open_until else 'CLOSED',counts=dict(self.counts),
            latency_p95=values[int((len(values)-1)*.95)] if values else None,automatic_task_mutation=False)

    async def close(self):
        if self.active and not self.active.done():
            self.active.cancel();await asyncio.gather(self.active,return_exceptions=True)
        if self.provider:await self.provider.close()
