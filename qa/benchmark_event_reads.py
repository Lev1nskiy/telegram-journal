"""Offline microbenchmark/corruption probe on disposable synthetic archive fixtures."""
import argparse
import json
import resource
import statistics
import sys
import time
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--reads',type=int,default=1000)
    parser.add_argument('--corruption-probe',action='store_true')
    args=parser.parse_args()
    if not 1<=args.reads<=10000:
        parser.error('reads must be 1..10000')
    sys.path.insert(0,str(args.source.resolve()))
    from qa.test_dialog_archive import ArchiveTest
    fixture=ArchiveTest('test_consent_replay_edit_delete_restart_and_scope')
    fixture.setUp()
    try:
        fixture.grant();fixture.message(1,text='own synthetic first dialog')
        first=fixture.db.execute('SELECT id,latest FROM ja_messages').fetchone()
        samples=[];cpu=time.process_time()
        for _ in range(args.reads):
            started=time.perf_counter()
            assert fixture.archive.version(first[1])['message_id']==1
            samples.append((time.perf_counter()-started)*1000)
        ordered=sorted(samples)
        result={'synthetic_only':True,'version_reads':args.reads,'p50_ms':statistics.median(samples),
                'p95_ms':ordered[min(len(ordered)-1,int(len(ordered)*.95))],
                'p99_ms':ordered[min(len(ordered)-1,int(len(ordered)*.99))],
                'cpu_seconds':time.process_time()-cpu,
                'max_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024}
        if args.corruption_probe:
            fixture.grant(chat=33);fixture.message(2,chat=33,text='own synthetic second dialog');fixture.queue()
            second=fixture.db.execute('SELECT id,latest FROM ja_messages WHERE id<>?',(first[0],)).fetchone()
            original=fixture.db.execute('SELECT data FROM ja_versions WHERE id=?',(first[1],)).fetchone()[0]
            foreign=fixture.db.execute('SELECT data FROM ja_versions WHERE id=?',(second[1],)).fetchone()[0]
            fixture.db.execute('UPDATE ja_versions SET data=? WHERE id=?',(foreign,first[1]))
            try: swapped=fixture.archive.version(first[1])['chat_id']==33
            except Exception: swapped=False
            fixture.db.execute('UPDATE ja_versions SET data=? WHERE id=?',(original,first[1]))
            fixture.db.execute('UPDATE ja_messages SET latest=? WHERE id=?',(second[1],first[0]))
            fixture.db.commit()
            try:
                fixture.delete([1])
                foreign_notice=any('own synthetic second dialog' in payload.get('text','') for _,payload in fixture.queue())
            except Exception: foreign_notice=False
            result['authenticated_blob_substitution_accepted']=swapped
            result['foreign_latest_content_released']=foreign_notice
        print(json.dumps(result,sort_keys=True))
    finally:
        fixture.doCleanups()


if __name__=='__main__':
    main()
