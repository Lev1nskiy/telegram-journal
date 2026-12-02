"""Сравнимый полный цикл очереди: SQLite/Fernet настоящие, профили и Telegram mock.

Это не измерение ресурсов production. Скорость worker измеряется без ожидания
сетевого rate limit; плановое минимальное время отправки выводится отдельно.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import resource
import subprocess
import sys
import time


async def measure(source, count):
    from qa import test_broadcast_247 as fixtures
    from journal_broadcast import BroadcastManager
    helper = fixtures.CampaignTest()
    wall, cpu = time.perf_counter(), time.process_time()
    try:
        manager, profiles, calls, errors = helper.fixture(count)
        initialized = time.perf_counter()
        campaign = manager.create(99)
        manager.content(99, campaign['id'], {'text': 'Синтетическая нагрузочная проверка'})
        await manager.preview(99, campaign['id'])
        await manager.confirm(99, campaign['id'], manager.get(99, campaign['id'])['revision'])
        queued = time.perf_counter()
        calls.clear()
        heartbeat = []
        stopped = False
        async def foreground():
            while not stopped:
                start = time.perf_counter()
                await asyncio.sleep(0)
                heartbeat.append(time.perf_counter() - start)
        normal = asyncio.create_task(foreground())
        for index in range(count):
            await manager.step()
            await asyncio.sleep(0)
            if index == count // 2:
                # Реальная повторная инициализация менеджера на той же durable БД.
                manager = BroadcastManager(manager.runtime, {99})
        stopped = True
        await normal
        stats = manager.stats(99, campaign['id'])
        assert stats['counts'] == {'API_ACCEPTED': count}, stats
        assert len(calls) == count and len({p['chat_id'] for _, p in calls}) == count
        assert all('business_connection_id' not in payload for _, payload in calls)
        db_bytes = manager.db.execute('PRAGMA page_count').fetchone()[0] * manager.db.execute('PRAGMA page_size').fetchone()[0]
        elapsed = time.perf_counter() - wall
        return {'recipients': count, 'result': 'PASS', 'init_seconds': initialized-wall,
                'queue_seconds': queued-initialized, 'worker_seconds': time.perf_counter()-queued,
                'total_seconds': elapsed, 'cpu_seconds': time.process_time()-cpu,
                'process_peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss or None,
                'central_sqlite_logical_bytes': db_bytes, 'queue_peak': count,
                'api_accepted': count, 'unique_chats': count, 'restart_halfway': 'PASS',
                'foreground_yield_max_seconds': max(heartbeat, default=0),
                'planned_minimum_send_seconds_at_5_per_second': count/5,
                'real_network_rate_and_service_resources': 'NOT_TESTED'}
    finally:
        helper.doCleanups()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--cohorts', default='1,10,100,1000,10000')
    a=p.parse_args();source=a.source.resolve();sys.path.insert(0,str(source))
    report={'format':1,'source_commit':subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip(),
            'source_modified_from_commit':bool(subprocess.check_output(['git','-C',str(source),'diff','HEAD','--','journal_broadcast.py','broadcast_audience.py','broadcast_automation.py'])),
            'source_sha256':{name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in
                             ('journal_broadcast.py','broadcast_audience.py','broadcast_automation.py') if (source/name).exists()},
            'mode':'SQLite/Fernet in memory; mocked profiles/API; direct worker without scheduler waits',
            'environment':sys.platform, 'python':sys.version.split()[0], 'cohorts':[]}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    for count in map(int,a.cohorts.split(',')):
        if count not in (1,10,100,1000,10000):raise ValueError('Недопустимый размер аудитории')
        report['cohorts'].append(asyncio.run(measure(source,count)))
        a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
        print(count, report['cohorts'][-1]['result'], flush=True)


if __name__=='__main__':main()
