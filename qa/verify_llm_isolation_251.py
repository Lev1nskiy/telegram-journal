"""Настоящий systemd/UID/UDS/OOM на одноразовом runner. Backend синтетический,
его ответы не измеряют качество модели. Основной Runtime и outbox настоящие.
"""
import argparse,asyncio,json,os,pwd,shutil,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

SERVER=r'''#!/usr/bin/python3
import json,socket,time
blocked={}
for path in ('/opt/telegram-journal/private','/root/private'):
 try:open(path).read();blocked[path]=False
 except OSError:blocked[path]=True
try:
 s=socket.socket(socket.AF_INET);s.connect(('127.0.0.1',9));blocked['network']=False
except OSError:blocked['network']=True
server=socket.socket(socket.AF_UNIX);server.bind('/run/telegram-journal-llm/inference.sock');server.listen(1)
while True:
 conn,_=server.accept();data=b''
 while b'\r\n\r\n' not in data:data+=conn.recv(4096)
 header,body=data.split(b'\r\n\r\n',1)
 size=int(next(v.split(b':')[1] for v in header.split(b'\r\n') if v.lower().startswith(b'content-length:')))
 while len(body)<size:body+=conn.recv(4096)
 if b'FORCE_OOM' in body:
  payload=[]
  while True:payload.append(bytearray(4*1024*1024))
 if b'HANG' in body:time.sleep(300)
 value=dict(schema_version=1,intent='DIRECT_TASK',decision='SUGGEST',assignee_role='ACCOUNT_OWNER',action='Купи молоко',temporal_expression='завтра',source_refs=['m1'],task_ref=None,requires_confirmation=True)
 raw=json.dumps({'choices':[{'message':{'content':json.dumps(value)}}],'isolation':blocked}).encode()
 conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '+str(len(raw)).encode()+b'\r\nConnection: close\r\n\r\n'+raw);conn.close()
'''


def run(*args):return subprocess.check_output([str(v) for v in args],text=True).strip()


async def verify(output):
    if os.geteuid()!=0 or os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':raise ValueError('DISPOSABLE_HOSTED_RUNNER_REQUIRED')
    folder=Path('/opt/journal-intelligence-2.5.1');app=Path('/opt/telegram-journal');unit=Path('/etc/systemd/system/telegram-journal-llm.service')
    if any(p.exists() for p in (folder,app,unit)):raise ValueError('EXISTING_INSTALLATION_REFUSED')
    run('groupadd','--system','journal-llm-client');run('useradd','--system','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','--gid','journal-llm-client','journal-llm')
    os.umask(0o022);folder.mkdir();app.mkdir(mode=0o700);(app/'private').write_text('synthetic');Path('/root/private').write_text('synthetic')
    server=folder/'backend-fixture.py';server.write_bytes(SERVER.encode());server.chmod(0o755)
    source=(ROOT/'ops/telegram-journal-llm.service').read_text()
    source='\n'.join('ExecStart=/usr/bin/python3 -I '+str(server) if v.startswith('ExecStart=') else 'Restart=no' if v.startswith('Restart=') else v for v in source.splitlines())+'\n'
    unit.write_text(source);unit.chmod(0o644);run('systemctl','daemon-reload');run('systemctl','start',unit.name)
    import httpx
    from cryptography.fernet import Fernet
    from unittest.mock import patch
    import bot_22_experimental as bot
    from journal_runtime import Runtime
    from intelligence_runtime import LocalProvider
    from qa.test_concurrency import FakeAPI,direct
    socket=Path('/run/telegram-journal-llm/inference.sock')
    deadline=time.monotonic()+10
    while not socket.exists():
        if time.monotonic()>deadline:raise ValueError('SOCKET_START_TIMEOUT')
        await asyncio.sleep(.1)
    info=socket.stat();assert info.st_uid==pwd.getpwnam('journal-llm').pw_uid and info.st_mode&0o777==0o660
    context=dict(messages=[dict(ref='m1',role='peer',text='Купи молоко завтра')],allowed_refs=['m1'],task_refs=[],timestamp=int(time.time()))
    provider=LocalProvider({'id':'local'});report={'format':1,'source_commit':run('git','-c','safe.directory='+str(ROOT),'-C',ROOT,'rev-parse','HEAD'),'backend':'synthetic HTTP UDS; no model quality claim','checks':{},'production':'NOT TOUCHED'}
    try:
        result=await provider.infer(context,time.time()+5);assert result['action']=='Купи молоко'
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=str(socket)),trust_env=False) as client:
            probe=(await client.post('http://localhost/probe',json={})).json()['isolation'];assert all(probe.values())
        report['checks']['uid_socket_archive_home_network']={'result':'PASS','socket_mode':'0660','denied':probe}
        api=FakeAPI();keys={}
        with tempfile.TemporaryDirectory() as temporary,patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
            r=Runtime(bot,Path(temporary)/'journal-99.sqlite3',Fernet.generate_key(),99,api);running=asyncio.create_task(r.run());latencies=[]
            async def command(ident):
                start=time.monotonic();before=len(api.sent);assert r.ingest([direct(ident,ident,'/version')])
                while len(api.sent)==before:
                    if time.monotonic()-start>3:raise ValueError('CONTROL_PLANE_LATENCY_EXCEEDED')
                    await asyncio.sleep(.01)
                latencies.append(time.monotonic()-start)
            try:
                hanging={**context,'messages':[dict(ref='m1',role='peer',text='HANG')]}
                inference=asyncio.create_task(provider.infer(hanging,time.time()+15));await asyncio.sleep(.2)
                await command(101)
                run('systemctl','kill','--kill-whom=main','--signal=KILL',unit.name)
                result=await asyncio.gather(inference,return_exceptions=True);assert isinstance(result[0],Exception)
                await command(102);assert not r.stopping.is_set()
                report['checks']['sigkill_inference_control_alive']={'result':'PASS','control_seconds':latencies.copy()}
                # Для отдельной OOM-инъекции мягкий throttle равен hard limit:
                # иначе MemoryHigh замедляет рост раньше OOM до request deadline.
                run('systemctl','reset-failed',unit.name);run('systemctl','set-property','--runtime',unit.name,'MemoryMax=64M','MemoryHigh=64M');run('systemctl','start',unit.name)
                await asyncio.sleep(.5)
                await provider.close();provider=LocalProvider({'id':'local'})
                await provider.infer(context,time.time()+5)
                oom={**context,'messages':[dict(ref='m1',role='peer',text='FORCE_OOM')]}
                result=await asyncio.gather(provider.infer(oom,time.time()+10),return_exceptions=True);assert isinstance(result[0],Exception)
                await command(103)
                until=time.monotonic()+5
                while time.monotonic()<until and run('systemctl','show',unit.name,'-p','Result','--value')!='oom-kill':await asyncio.sleep(.1)
                output.parent.mkdir(parents=True,exist_ok=True)
                (output.parent/'sidecar.log').write_text(run('journalctl','-u',unit.name,'--no-pager','-n','70'))
                properties=run('systemctl','show',unit.name,'-p','Result','-p','ActiveState','-p','MemoryMax','-p','MemoryPeak')
                (output.parent/'properties.txt').write_text(properties)
                assert run('systemctl','show',unit.name,'-p','Result','--value')=='oom-kill',properties
                report['checks']['actual_cgroup_oom_control_alive']={'result':'PASS','unit_result':'oom-kill','control_seconds':latencies[-1]}
            finally:
                r.stopping.set();await asyncio.wait_for(running,25)
    finally:await provider.close()
    report['result']='PASS';report['not_verified']=['real-model mixed load on 3.8GiB VPS','120-minute intelligence activation soak']
    output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();asyncio.run(verify(a.output))
