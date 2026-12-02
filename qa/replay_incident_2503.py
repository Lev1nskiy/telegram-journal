"""Один неизменный сценарий на подлинных 2.5.0.2 и кандидате V4."""
import argparse
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch


async def replay(root,expected):
    sys.path.insert(0,str(root))
    import bot_22_experimental as bot
    from journal_runtime import Runtime
    from qa.test_concurrency import FakeAPI,direct,event
    from cryptography.fernet import Fernet
    with tempfile.TemporaryDirectory() as folder:
        keys={};api=FakeAPI()
        with patch.object(bot,'key_for',side_effect=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
            r=Runtime(bot,Path(folder)/'journal-99.sqlite3',Fernet.generate_key(),99,api)
            with r.db:
                for owner in (11,22,33,44,55):r.db.execute('INSERT INTO journal_accounts VALUES (?,0)',(owner,))
            for owner in (11,22,33,44,55):await r.work(owner,lambda a:None)
            # 318 исторических: 305 обработаны и 13 остаются; ещё одно новое = total14.
            batch=[event(1000+n,(11,22,33,44,55)[n%5],1000+n,text='Синтетическое событие') for n in range(305)]
            assert r.ingest(batch,observed=time.time()-14400)
            task=asyncio.create_task(r.run())
            try:
                deadline=time.monotonic()+30
                while r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]:
                    assert time.monotonic()<deadline;await asyncio.sleep(.01)
                assert r.ingest([direct(1305,11,'/version')],observed=time.time()-14400)
                with r.db:
                    r.db.execute("UPDATE jr_ingress SET state='TERMINAL',reason='EXTERNAL_API_UNAVAILABLE' WHERE id=1305")
                    r.db.execute('UPDATE jr_inbox SET attempts=2 WHERE id=1305')
                assert r.ingest([direct(1306+n,11,'/settings') for n in range(12)],observed=time.time()-14400)
                assert r.ingest([direct(1318,11,'/settings')])
                before=r.central.get('cursor');expiry=dict(r.db.execute('SELECT id,expires FROM jr_inbox'))
                assert r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==14
                started=time.monotonic();deadline=started+8
                while r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0] and time.monotonic()<deadline:await asyncio.sleep(.02)
                remaining=r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]
                assert r.central.get('cursor')==before
                if expected=='baseline':
                    assert remaining==14,'Baseline unexpectedly recovered; regression premise invalid'
                    assert r.db.execute('SELECT state FROM jr_ingress WHERE id=1305').fetchone()==('TERMINAL',)
                else:
                    assert remaining==0,'V4 did not recover real blocked private lane'
                    for ident,expires in expiry.items():assert r.db.execute('SELECT expires FROM jr_ingress_outcomes WHERE id=?',(ident,)).fetchone()==(expires,)
                assert r.db.execute('PRAGMA integrity_check').fetchone()==('ok',)
                return {'result':'PASS','source_behavior':'FAIL' if remaining else 'PASS','expected':expected,
                    'initial_historical':318,'completed_before_fault':305,'historical_remaining':13,'total_inbox_before':14,
                    'remaining':remaining,'accounts':5,'seconds':time.monotonic()-started,'cursor_ttl_integrity':'PASS',
                    'production_event_type':'NOT VERIFIED; private command is synthetic reproducer'}
            finally:
                r.stopping.set();await task


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--expect',choices=('baseline','candidate'),required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    report=asyncio.run(replay(a.root.resolve(),a.expect));a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report))
