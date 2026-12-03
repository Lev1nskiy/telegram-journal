"""Настоящий GGUF CPU benchmark на синтетическом корпусе, без production data."""
import argparse,contextlib,hashlib,json,os,platform,random,shutil,subprocess,sys,tarfile,tempfile,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import httpx
import psutil
from intelligence_contracts import SYSTEM_PROMPT,PROMPT_REVISION,schema,validate,public_context


def download(url,target,expected,size):
    if os.environ.get('JOURNAL_CI_MODEL_CACHE'):
        from qa.ci_asset_cache_2511 import materialize
        return materialize(url,target,expected,size)
    target=Path(target)
    if target.exists() and target.stat().st_size==size and hashlib.sha256(target.read_bytes()).hexdigest()==expected:return
    part=target.with_suffix(target.suffix+'.part');req=urllib.request.Request(url,headers={'User-Agent':'telegram-journal-research'})
    with urllib.request.urlopen(req,timeout=120) as source,part.open('wb') as stream:shutil.copyfileobj(source,stream,1024*1024)
    if part.stat().st_size!=size or hashlib.sha256(part.read_bytes()).hexdigest()!=expected:raise ValueError('ASSET_CHECKSUM_MISMATCH')
    part.replace(target)


def percentile(values,p):
    if not values:return None
    return sorted(values)[min(len(values)-1,int((len(values)-1)*p/100))]


def baseline(rows):
    from journal_nlp import classify
    results=[]
    for row in rows:
        last=row['messages'][-1];v=classify(last['text'],'owner' if last['role']=='owner' else 'peer')
        results.append({'id':row['id'],'action':v.decision in ('create','suggest'),'expected':row['expected']['action_expected'],'intent':v.intent,'assignee':v.assignee})
    return {'scope':'single-message classifier of baseline; full lifecycle separately covered by regression',**metrics(results)}


def metrics(rows):
    tp=sum(v['action'] and v['expected'] for v in rows);fp=sum(v['action'] and not v['expected'] for v in rows);fn=sum(not v['action'] and v['expected'] for v in rows)
    p=tp/(tp+fp) if tp+fp else 0;r=tp/(tp+fn) if tp+fn else 0
    return {'precision':p,'recall':r,'f1':2*p*r/(p+r) if p+r else 0,'tp':tp,'fp':fp,'fn':fn,'samples':len(rows)}


def main():
    p=argparse.ArgumentParser();p.add_argument('--model',required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--split',default='development');p.add_argument('--per-window',type=int,default=12);p.add_argument('--windows',default='512,1024,2048,4096');p.add_argument('--messages',type=int,choices=(0,3,5,10,20,30),default=0);p.add_argument('--constrained',action='store_true');a=p.parse_args()
    a.work.mkdir(parents=True,exist_ok=True);a.output.parent.mkdir(parents=True,exist_ok=True)
    registry=json.loads((ROOT/'intelligence_models.json').read_text());spec=next(v for v in registry['models'] if v['id']==a.model)
    backend=next(v for v in registry['backends'] if v['platform']=='ubuntu-x64')
    download(backend['url'],a.work/backend['filename'],backend['sha256'],backend['size'])
    binaries=a.work/'backend';binaries.mkdir(exist_ok=True)
    with tarfile.open(a.work/backend['filename']) as archive:archive.extractall(binaries,filter='data')
    executable=next(v for v in binaries.rglob('llama-server') if v.is_file());executable.chmod(0o755)
    weight=a.work/spec['filename'];url=f"https://huggingface.co/{spec['repository']}/resolve/{spec['revision']}/{spec['filename']}?download=true"
    download(url,weight,spec['sha256'],spec['size'])
    corpus=ROOT/'qa/corpus251'/('nlp-'+a.split+'.jsonl');rows=[json.loads(v) for v in corpus.read_text(encoding='utf-8').splitlines()]
    rng=random.Random(251);rng.shuffle(rows);rows=rows[:a.per_window] if a.per_window else rows
    if a.messages:
        for row in rows:
            original=row['messages'];parents=original[:-1][:a.messages-1];noise=[]
            for n in range(a.messages-len(parents)-1):noise.append(dict(ref='n'+str(n+1),role='peer',text='Сейчас обсуждаем погоду и выходные.',offset=-n-1))
            row['messages']=parents+noise+[original[-1]];row['allowed_refs']=[v['ref'] for v in row['messages']]
    reference=baseline(rows);windows=[]
    for context in map(int,a.windows.split(',')):
        port=18000+context//512;unit=f'journal-llm-bench-{os.getpid()}-{context}';log=a.work/f'server-{context}.log'
        command=[str(executable),'-m',str(weight.resolve()),'--alias','local','--host','127.0.0.1','--port',str(port),'-c',str(context),'-np','1','-t','1','-tb','1','-ngl','0','--log-disable']
        if a.constrained:
            if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':raise ValueError('DISPOSABLE_RUNNER_REQUIRED')
            command=['sudo','systemd-run','--quiet','--collect','--unit='+unit,'--uid='+__import__('getpass').getuser(),
             '-p','MemoryHigh=1536M','-p','MemoryMax=1792M','-p','MemorySwapMax=0','-p','CPUQuota=100%','-p','Nice=10','-p','OOMPolicy=stop','-p','NoNewPrivileges=yes',*command]
        started=time.monotonic();stream=log.open('wb');process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT)
        client=httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=45,trust_env=False)
        pid=None;peak=0;measurements=[]
        try:
            deadline=started+180
            while time.monotonic()<deadline:
                try:
                    if client.get('/health').status_code==200:break
                except httpx.HTTPError:pass
                time.sleep(.25)
            else:raise RuntimeError('MODEL_START_TIMEOUT')
            cold=time.monotonic()-started
            if a.constrained:pid=int(subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip())
            else:pid=process.pid
            proc=psutil.Process(pid);idle_rss=proc.memory_info().rss;cpu_before=sum(proc.cpu_times()[:2]);warm_started=time.monotonic()
            for row in rows:
                start=time.monotonic();error=None;proposal=None;usage={};timings={};parsed=None;valid=False;intent_ok=False;role_ok=False
                request={'model':'local','messages':[{'role':'system','content':SYSTEM_PROMPT},{'role':'user','content':json.dumps(public_context(row),ensure_ascii=False)}],
                  'temperature':0,'seed':251,'max_tokens':192,'stream':False,'cache_prompt':False,'chat_template_kwargs':{'enable_thinking':False},
                  'response_format':{'type':'json_schema','json_schema':{'name':'context_analysis','strict':True,'schema':schema(row['allowed_refs'],row.get('task_refs',()))}}}
                try:
                    response=client.post('/v1/chat/completions',json=request);response.raise_for_status();raw=response.json();usage=raw.get('usage',{});timings=raw.get('timings',{})
                    parsed=json.loads(raw['choices'][0]['message']['content']);proposal=validate(parsed,row);valid=True
                    intent_ok=proposal['intent']==row['expected']['intent'];role_ok=proposal['assignee_role']==row['expected']['assignee_role']
                except Exception as exc:error=type(exc).__name__+(':'+str(exc.response.status_code) if isinstance(exc,httpx.HTTPStatusError) else ':'+str(exc) if isinstance(exc,ValueError) and str(exc).isupper() else '')
                with contextlib.suppress(psutil.Error):peak=max(peak,proc.memory_info().rss)
                measurements.append({'id':row['id'],'seconds':time.monotonic()-start,'valid':valid,'intent_correct':intent_ok,'assignee_correct':role_ok,
                  'action':bool(proposal and proposal['decision']=='SUGGEST' and proposal['intent'] in ('DIRECT_TASK','INDIRECT_TASK','SELF_COMMITMENT','JOINT_AGREEMENT')),
                  'expected':row['expected']['action_expected'],'error':error,'synthetic_output':({k:v for k,v in parsed.items() if k in schema(row['allowed_refs'],row.get('task_refs',()))['required']} if isinstance(parsed,dict) and a.split=='development' else None),'usage':usage,'timings':timings})
            duration=[v['seconds'] for v in measurements]
            # VmHWM включает startup и промежуточные аллокации между ответами.
            status=Path(f'/proc/{pid}/status').read_text()
            peak=max(peak,int(next(v.split()[1] for v in status.splitlines() if v.startswith('VmHWM:')))*1024)
            cpu_seconds=sum(proc.cpu_times()[:2])-cpu_before;warm_seconds=time.monotonic()-warm_started
            ttft=None;stream_seconds=None;stream_error=None;stream_start=time.monotonic()
            try:
                probe={**request,'stream':True,'stream_options':{'include_usage':True}}
                with client.stream('POST','/v1/chat/completions',json=probe) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line.startswith('data: ') or line=='data: [DONE]':continue
                        frame=json.loads(line[6:])
                        if any(v.get('delta',{}).get('content') for v in frame.get('choices',[])) and ttft is None:ttft=time.monotonic()-stream_start
                stream_seconds=time.monotonic()-stream_start
            except Exception as exc:stream_error=type(exc).__name__
            cgroup_usage=None
            if a.constrained:
                cgroup_usage=subprocess.check_output(['systemctl','show',unit,'-p','MemoryCurrent','-p','MemoryPeak','-p','CPUUsageNSec','-p','MemorySwapCurrent'],text=True).strip()
            windows.append({'context':context,'cold_start_seconds':cold,'idle_rss_bytes':idle_rss,'peak_rss_bytes':peak,
              'warm_rss_bytes':proc.memory_info().rss,'cpu_seconds':cpu_seconds,'cpu_percent_one_core':100*cpu_seconds/max(warm_seconds,.001),'cgroup_actual':cgroup_usage,
              'stream_probe':{'ttft_seconds':ttft,'total_seconds':stream_seconds,'error':stream_error},
              'schema_valid_rate':sum(v['valid'] for v in measurements)/len(measurements),'intent_accuracy':sum(v['intent_correct'] for v in measurements)/len(measurements),
              'assignee_accuracy':sum(v['assignee_correct'] for v in measurements)/len(measurements),**metrics(measurements),
              'latency':{f'p{n}':percentile(duration,n) for n in (50,95,99)},'measurements':measurements})
        except Exception as exc:
            windows.append({'context':context,'result':'FAIL','error':type(exc).__name__,'meaning':'Старт/ресурсный отказ окна; качество не подтверждено','completed_samples':len(measurements)})
        finally:
            client.close()
            if a.constrained:subprocess.run(['sudo','systemctl','stop',unit],capture_output=True)
            elif process.poll() is None:process.terminate();process.wait(timeout=15)
            stream.close()
        report={'format':1,'result':'FAIL' if any(v.get('result')=='FAIL' for v in windows) else 'PASS','meaning':'benchmark executed; quality targets are separate','model':spec,'backend':backend,'prompt_revision':PROMPT_REVISION,
          'prompt_sha256':hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),'corpus_sha256':hashlib.sha256(corpus.read_bytes()).hexdigest(),'split':a.split,'baseline':reference,
          'context_ablation':{'messages':a.messages,'meaning':'Контролируемые синтетические off-topic вставки; не естественный длинный диалог' if a.messages else 'original corpus','evaluated_rows_sha256':hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()).hexdigest()},
          'source_commit':subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),'windows':windows,'host':{'platform':platform.platform(),'logical_cpus':psutil.cpu_count(),'ram_bytes':psutil.virtual_memory().total},
          'cgroup':{'memory_max_mib':1792,'swap_max':0,'cpu_quota_percent':100} if a.constrained else None,'production':'NOT VERIFIED','independent_label_audit':'NOT VERIFIED'}
        a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({k:v for k,v in windows[-1].items() if k!='measurements'}),flush=True)
    raise SystemExit(report['result']!='PASS')


if __name__=='__main__':main()
